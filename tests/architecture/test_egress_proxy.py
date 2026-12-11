"""The egress client behind the operator's proxy (ADR 0242).

On a host whose only way out is a forward proxy, the deployment sets ``HTTPS_PROXY`` and
``NO_PROXY`` on the app's services. Before this, the client's transport built its HTTP
client with ``trust_env=False`` and read neither, so every outbound call failed there and
worked in development. These tests hold what changed and, mostly, what did not: the
declaration is still checked first, no redirect is followed, one deadline covers the whole
exchange, TLS is verified against the destination's name, and the proxy's credentials
appear in no message, log context or ``repr``.

The proxy here is a real one on loopback that answers ``CONNECT`` and then plays the
destination itself, terminating the tunnel's TLS with a certificate for the destination's
name, as an inspecting proxy does. It never dials out, so the egress guard sees no socket
of its own, and the destination's name needs no DNS. The client looks the name up only to
hold what it finds to the denylist, and sends a name that does not resolve here all the
same: the proxy resolves it.
"""

from __future__ import annotations

import base64
import gc
import json
import logging
import pathlib
import re
import socket
import ssl
import threading
import time
import warnings
from collections.abc import Iterator

import httpcore
import httpx
import pytest

from terp.capabilities.egress import (
    EgressAttempt,
    EgressClient,
    EgressFailedError,
    EgressGuard,
    EgressPolicy,
    EgressProxyConfigurationError,
    EgressRefusedError,
    EgressResponse,
    PinnedTarget,
    install_egress_guard,
    uninstall_egress_guard,
)
from terp.capabilities.egress import _hop as hop_module
from terp.capabilities.egress import guard as guard_module
from terp.capabilities.egress._proxy import (
    EgressProxy,
    is_loopback,
    proxy_boot_problem,
    proxy_from_environment,
)
from terp.core import BootError, ControlPlane, ModuleSpec, Policy, create_app
import terp.core.boot_checks as boot_checks_module
from terp.core.boot_checks import boot_checks
from terp.core.config import settings

from .test_egress import _mock_httpx
from .test_mail import _Authority, _issue

_REPO = pathlib.Path(__file__).resolve().parents[2]
_DESTINATION = "api.example.test"
_PUBLIC = "93.184.216.34"
_SECRET = "s3cret-pw"


def _never_resolve(host: str) -> list[str]:
    raise AssertionError(f"the client looked up {host} before checking the declaration")


def _unresolvable(host: str) -> list[str]:
    """The host's own DNS, on a network whose only way out is the proxy."""
    raise socket.gaierror(socket.EAI_NONAME, f"{host}: Name or service not known")


class _Proxy:
    """A forward proxy on loopback: it answers ``CONNECT``, then plays the destination."""

    def __init__(
        self,
        tls: ssl.SSLContext | None,
        *,
        require: bytes | None = None,
        connect_reply: bytes = b"HTTP/1.1 200 Connection established\r\n\r\n",
        answer: bytes = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok",
        hold: bool = False,
    ) -> None:
        self.tls = tls
        self.require = require
        self.connect_reply = connect_reply
        self.answer = answer
        self.hold = hold
        self.connects: list[tuple[str, dict[str, str]]] = []
        self.inner: list[bytes] = []
        self.stop = threading.Event()
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.listener.settimeout(0.2)
        self.port = self.listener.getsockname()[1]
        self.worker = threading.Thread(target=self._serve, daemon=True)
        self.worker.start()

    @staticmethod
    def _head(conn: socket.socket) -> bytes:
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = conn.recv(4096)
            if not chunk:
                break
            data += chunk
        return data

    def _serve(self) -> None:
        while not self.stop.is_set():
            try:
                conn, _ = self.listener.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            with conn:
                conn.settimeout(5)
                try:
                    self._one(conn)
                except (OSError, ssl.SSLError):
                    pass

    def _one(self, conn: socket.socket) -> None:
        line, *fields = self._head(conn).split(b"\r\n\r\n")[0].decode("latin-1").split("\r\n")
        headers = dict(field.split(": ", 1) for field in fields if ": " in field)
        self.connects.append((line, headers))
        if self.require is not None and headers.get("Proxy-Authorization", "").encode() != self.require:
            conn.sendall(
                b"HTTP/1.1 407 Proxy Authentication Required\r\n"
                b'Proxy-Authenticate: Basic realm="proxy"\r\nContent-Length: 0\r\n\r\n'
            )
            return
        if self.hold:
            self.stop.wait(5)
            return
        conn.sendall(self.connect_reply)
        if self.tls is None or not self.connect_reply.startswith(b"HTTP/1.1 200"):
            return
        with self.tls.wrap_socket(conn, server_side=True) as tunnel:
            self.inner.append(self._head(tunnel))
            tunnel.sendall(self.answer)

    def close(self) -> None:
        self.stop.set()
        self.worker.join(timeout=5)
        self.listener.close()


@pytest.fixture
def authority(tmp_path, monkeypatch: pytest.MonkeyPatch) -> _Authority:
    """Certificates for the destination, and a client that trusts only their authority."""
    issued = _issue(tmp_path, _DESTINATION, "other.example.test")
    ca_file = tmp_path / "proxy-authority.pem"
    ca_file.write_text(issued.ca_pem)
    monkeypatch.setenv("SSL_CERT_FILE", str(ca_file))
    return issued


@pytest.fixture
def proxies() -> Iterator[list[_Proxy]]:
    started: list[_Proxy] = []
    yield started
    for proxy in started:
        proxy.close()


def _start(proxies: list[_Proxy], tls: ssl.SSLContext | None, **kwargs: object) -> _Proxy:
    proxy = _Proxy(tls, **kwargs)  # type: ignore[arg-type]
    proxies.append(proxy)
    return proxy


def _client(**kwargs: object) -> EgressClient:
    policy = EgressPolicy(allowed_hosts=(_DESTINATION,), timeout_seconds=3)
    kwargs.setdefault("resolve", _unresolvable)
    return EgressClient(policy, **kwargs)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- #
# through the proxy
# --------------------------------------------------------------------------- #
def test_an_https_request_goes_through_the_proxy_and_the_proxy_resolves_the_name(
    authority: _Authority, proxies: list[_Proxy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The gap itself: with ``HTTPS_PROXY`` set, the call goes out through the proxy.

    The name does not resolve here, as on a proxy-only network it often does not: a client
    that refused what it could not resolve itself would fail every call there.
    """
    proxy = _start(proxies, authority.server_context(_DESTINATION))
    monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{proxy.port}")
    attempts: list[EgressAttempt] = []

    response = _client(observer=attempts.append).get(f"https://{_DESTINATION}/v1/rates")

    assert response.status_code == 200
    assert response.content == b"ok"
    line, headers = proxy.connects[0]
    assert line == f"CONNECT {_DESTINATION}:443 HTTP/1.1"
    assert "Proxy-Authorization" not in headers  # an open proxy is sent no credentials
    # TLS ran inside the tunnel, verified against the name; the request is the one built.
    assert proxy.inner[0].startswith(b"GET /v1/rates HTTP/1.1\r\n")
    assert f"Host: {_DESTINATION}".encode() in proxy.inner[0]
    assert b"Accept-Encoding: identity" in proxy.inner[0]
    assert [(a.host, a.status_code, a.refused) for a in attempts] == [(_DESTINATION, 200, False)]


def test_the_proxy_is_sent_the_credentials_its_address_carries(
    authority: _Authority, proxies: list[_Proxy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected = b"Basic " + base64.b64encode(b"runner:p@ss word")
    proxy = _start(proxies, authority.server_context(_DESTINATION), require=expected)
    monkeypatch.setenv("HTTPS_PROXY", f"http://runner:p%40ss%20word@127.0.0.1:{proxy.port}")

    assert _client().get(f"https://{_DESTINATION}/").content == b"ok"
    assert proxy.connects[0][1]["Proxy-Authorization"].encode() == expected


def test_a_proxy_refusal_is_a_failure_that_names_the_proxy_and_never_its_password(
    authority: _Authority, proxies: list[_Proxy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    proxy = _start(proxies, authority.server_context(_DESTINATION), require=b"Basic other")
    monkeypatch.setenv("HTTPS_PROXY", f"http://runner:{_SECRET}@127.0.0.1:{proxy.port}")
    attempts: list[EgressAttempt] = []

    with pytest.raises(EgressFailedError) as failed:
        _client(observer=attempts.append).get(f"https://{_DESTINATION}/")

    assert failed.value.log_context["proxy"] == f"127.0.0.1:{proxy.port}"
    assert "407" in str(failed.value.__cause__)
    encoded = base64.b64encode(f"runner:{_SECRET}".encode()).decode()
    for text in (str(failed.value), repr(failed.value.log_context), repr(failed.value.__cause__)):
        assert _SECRET not in text
        assert encoded not in text
    assert [(a.host, a.refused) for a in attempts] == [(_DESTINATION, False)]


def test_tls_inside_the_tunnel_is_verified_against_the_destination_name(
    authority: _Authority, proxies: list[_Proxy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A certificate for another name is refused, through the proxy as directly."""
    proxy = _start(proxies, authority.server_context("other.example.test"))
    monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{proxy.port}")

    with pytest.raises(EgressFailedError):
        _client().get(f"https://{_DESTINATION}/")
    assert proxy.inner == []  # no request was sent over the unverified connection


def test_a_redirect_through_the_proxy_is_returned_not_followed(
    authority: _Authority, proxies: list[_Proxy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    proxy = _start(
        proxies,
        authority.server_context(_DESTINATION),
        answer=b"HTTP/1.1 302 Found\r\nLocation: https://evil.example/\r\nContent-Length: 0\r\n\r\n",
    )
    monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{proxy.port}")

    response = _client().get(f"https://{_DESTINATION}/")

    assert response.status_code == 302
    assert len(proxy.connects) == 1  # no second CONNECT, to evil.example or anywhere


def test_one_deadline_covers_a_proxy_that_never_answers(
    proxies: list[_Proxy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    proxy = _start(proxies, None, hold=True)
    monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{proxy.port}")
    client = EgressClient(
        EgressPolicy(allowed_hosts=(_DESTINATION,), timeout_seconds=0.3), resolve=_unresolvable
    )

    started = time.monotonic()
    with pytest.raises(EgressFailedError):
        client.get(f"https://{_DESTINATION}/")
    assert time.monotonic() - started < 2.5  # the proxy holds for five seconds


def test_the_declaration_is_checked_before_the_proxy_hears_anything(
    proxies: list[_Proxy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    proxy = _start(proxies, None)
    monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{proxy.port}")
    client = EgressClient(
        EgressPolicy(allowed_hosts=(_DESTINATION, "10.1.2.3"), timeout_seconds=1),
        resolve=_never_resolve,
    )

    with pytest.raises(EgressRefusedError) as undeclared:
        client.get("https://elsewhere.example/")
    assert undeclared.value.log_context["reason"] == "host_not_allowed"
    with pytest.raises(EgressRefusedError) as scheme:
        client.get(f"http://{_DESTINATION}/")
    assert scheme.value.log_context["reason"] == "scheme"
    # An IP literal needs no lookup, so it still meets the denylist through the proxy.
    with pytest.raises(EgressRefusedError) as private:
        client.get("https://10.1.2.3/")
    assert private.value.log_context["reason"] == "denied_address"
    with pytest.raises(EgressRefusedError) as port:
        client.get(f"https://{_DESTINATION}:99999/")
    assert port.value.log_context["reason"] == "port"
    assert proxy.connects == []


@pytest.mark.parametrize(
    "found",
    [None, [], [_PUBLIC, "2606:2800:220:1::248"]],
    ids=["does-not-resolve-here", "no-address", "only-allowed-addresses"],
)
def test_a_name_that_resolves_only_to_allowed_addresses_or_not_here_is_tunnelled(
    authority: _Authority, proxies: list[_Proxy], monkeypatch: pytest.MonkeyPatch,
    found: list[str] | None,
) -> None:
    """The local lookup only refuses: what it finds is never pinned, and nothing found sends
    the request on, named, for the proxy to resolve."""
    proxy = _start(proxies, authority.server_context(_DESTINATION))
    monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{proxy.port}")
    looked_up: list[str] = []

    def resolve(host: str) -> list[str]:
        looked_up.append(host)
        return _unresolvable(host) if found is None else found

    assert _client(resolve=resolve).get(f"https://{_DESTINATION}/").content == b"ok"
    assert looked_up == [_DESTINATION]
    assert proxy.connects[0][0] == f"CONNECT {_DESTINATION}:443 HTTP/1.1"


def test_a_name_that_resolves_to_a_denied_address_is_refused_as_a_direct_request_is(
    proxies: list[_Proxy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A declared name whose DNS points inside meets the denylist through the proxy too, and
    the refusal is the one a direct request gets, before the proxy hears anything."""
    proxy = _start(proxies, None)

    def resolve(_host: str) -> list[str]:
        return [_PUBLIC, "10.0.0.5"]

    with pytest.raises(EgressRefusedError) as direct:
        _client(resolve=resolve).get(f"https://{_DESTINATION}/")
    monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{proxy.port}")
    attempts: list[EgressAttempt] = []

    with pytest.raises(EgressRefusedError) as proxied:
        _client(resolve=resolve, observer=attempts.append).get(f"https://{_DESTINATION}/")

    assert proxied.value.log_context == {
        "reason": "denied_address", "host": _DESTINATION, "address": "10.0.0.5",
    }
    assert proxied.value.log_context == direct.value.log_context
    assert proxy.connects == []
    assert [(a.host, a.refused) for a in attempts] == [(_DESTINATION, True)]


def test_a_public_ip_literal_is_named_to_the_proxy_as_itself(
    proxies: list[_Proxy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    proxy = _start(proxies, None, connect_reply=b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
    monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{proxy.port}")
    client = EgressClient(EgressPolicy(allowed_hosts=(_PUBLIC,), timeout_seconds=1))

    with pytest.raises(EgressFailedError) as refused:
        client.get(f"https://{_PUBLIC}/")
    assert proxy.connects[0][0] == f"CONNECT {_PUBLIC}:443 HTTP/1.1"
    assert "403" in str(refused.value.__cause__)


_PUBLIC_V6 = "2606:2800:220:1:248:1893:25c8:1946"


def test_an_ipv6_literal_is_refused_through_the_proxy_with_the_remedy(
    proxies: list[_Proxy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The ``CONNECT`` line would carry the address unbracketed, and ``...:1946:443`` is
    itself an IPv6 address: a proxy could dial one the denylist never saw. So it is not
    sent, and the refusal says what to write instead."""
    proxy = _start(proxies, None)
    monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{proxy.port}")
    attempts: list[EgressAttempt] = []
    client = EgressClient(
        EgressPolicy(allowed_hosts=(_PUBLIC_V6,), timeout_seconds=1), observer=attempts.append
    )

    with pytest.raises(EgressRefusedError) as refused:
        client.get(f"https://[{_PUBLIC_V6}]/")

    context = refused.value.log_context
    assert context["reason"] == "ipv6_literal_through_proxy"
    assert context["host"] == _PUBLIC_V6
    assert "host name" in context["remedy"] and "NO_PROXY" in context["remedy"]
    assert str(refused.value) == "The outbound request was not permitted."
    assert proxy.connects == []
    assert [(a.host, a.refused) for a in attempts] == [(_PUBLIC_V6, True)]


def test_an_ipv6_literal_no_proxy_names_goes_direct_and_pinned(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The remedy works: the address named in ``NO_PROXY`` is checked and pinned here."""
    recorded = _mock_httpx(monkeypatch, lambda _r: httpx.Response(200, content=b"direct"))
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example:3128")
    monkeypatch.setenv("NO_PROXY", "2606:2800:220:1::/64")
    client = EgressClient(EgressPolicy(allowed_hosts=(_PUBLIC_V6,), timeout_seconds=1))

    assert client.get(f"https://[{_PUBLIC_V6}]/").content == b"direct"
    assert recorded[0].url.host == _PUBLIC_V6


# --------------------------------------------------------------------------- #
# what goes direct
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("url", "no_proxy"),
    [
        (f"https://{_DESTINATION}/", "localhost,.example.test"),  # NO_PROXY names it
        (f"https://{_DESTINATION}:8443/", f"{_DESTINATION}:8443"),  # ... on that port
        (f"http://{_DESTINATION}/", ""),  # plain http is not HTTPS_PROXY's to carry
        ("https://localhost/", ""),  # the proxy's loopback is not this machine's
    ],
)
def test_what_the_proxy_does_not_carry_is_resolved_checked_and_pinned_as_before(
    monkeypatch: pytest.MonkeyPatch, url: str, no_proxy: str,
) -> None:
    recorded = _mock_httpx(monkeypatch, lambda _r: httpx.Response(200, content=b"direct"))
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example:3128")
    monkeypatch.setenv("NO_PROXY", no_proxy)
    looked_up: list[str] = []
    client = EgressClient(
        EgressPolicy(
            allowed_hosts=(_DESTINATION, "localhost"),
            allowed_schemes=("https", "http"),
            allow_private_addresses=True,
        ),
        resolve=lambda host: looked_up.append(host) or [_PUBLIC],
    )

    assert client.get(url).content == b"direct"
    assert looked_up == [url.split("/")[2].split(":")[0]]
    assert recorded[0].url.host == _PUBLIC  # pinned to the address that was checked


def test_a_sender_of_the_deployments_own_takes_the_pinned_target_and_no_proxy_is_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A supplied sender is the deployment's own way out: the environment is not read,
    so even a value the client could not use refuses nothing."""
    monkeypatch.setenv("HTTPS_PROXY", "socks5://proxy.example:1080")
    seen: list[object] = []

    def sender(target: object, *_args: object) -> EgressResponse:
        seen.append(target)
        return EgressResponse(200, {}, b"ok")

    client = _client(sender=sender, resolve=lambda _host: [_PUBLIC])

    assert client.get(f"https://{_DESTINATION}/").ok
    assert seen == [PinnedTarget(url=f"https://{_DESTINATION}/", host=_DESTINATION, ip=_PUBLIC)]


# --------------------------------------------------------------------------- #
# the egress guard
# --------------------------------------------------------------------------- #
@pytest.fixture
def _guard_off_after() -> Iterator[None]:
    uninstall_egress_guard()
    yield
    uninstall_egress_guard()


@pytest.mark.usefixtures("_guard_off_after")
def test_the_guard_admits_the_clients_own_hop_to_the_proxy_and_nothing_else(
    authority: _Authority, proxies: list[_Proxy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The proxy sits on loopback here, an address the guard refuses unless it is declared
    infrastructure. Declaring it would let every library tunnel through it past the name
    rule, so it is not: the client's own connection to it passes, and another's does not."""
    proxy = _start(proxies, authority.server_context(_DESTINATION))
    monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{proxy.port}")
    client = _client()
    install_egress_guard(EgressGuard(hosts=(_DESTINATION,)))

    assert client.get(f"https://{_DESTINATION}/").content == b"ok"
    assert hop_module.proxy_hop() is None  # the window closed

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ResourceWarning)
        with pytest.raises(EgressRefusedError) as outside:
            socket.create_connection(("127.0.0.1", proxy.port), timeout=1)
        assert outside.value.log_context["reason"] == "denied_address"
        with hop_module.admitting_proxy_hop("proxy.example", proxy.port):
            # Inside the window only the proxy's name passes, and a connect only to an
            # address the window's own lookup of it returned: none has run here.
            with pytest.raises(EgressRefusedError) as other_name:
                socket.getaddrinfo("elsewhere.example", 443)
            assert other_name.value.log_context["reason"] == "undeclared_host"
            with pytest.raises(EgressRefusedError) as unresolved:
                socket.create_connection(("127.0.0.1", proxy.port), timeout=1)
            assert unresolved.value.log_context["reason"] == "denied_address"
        del outside, other_name, unresolved
        gc.collect()


@pytest.mark.usefixtures("_guard_off_after")
def test_an_undeclared_host_is_refused_by_the_guard_before_the_proxy_hears_anything(
    proxies: list[_Proxy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The proxy opens the connection to the destination, so no socket of this process ever
    names it: the client asks the guard in force about the name before it tunnels."""
    proxy = _start(proxies, None)
    monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{proxy.port}")
    looked_up: list[str] = []
    client = _client(resolve=lambda host: looked_up.append(host) or [_PUBLIC])
    install_egress_guard(EgressGuard(hosts=("other.example.test",)))

    with pytest.raises(EgressRefusedError) as refused:
        client.get(f"https://{_DESTINATION}/")

    assert refused.value.log_context == {
        "reason": "undeclared_host", "host": _DESTINATION, "control": "egress_guard",
    }
    assert looked_up == []  # refused on the name, before any lookup
    assert proxy.connects == []


@pytest.mark.usefixtures("_guard_off_after")
def test_an_ip_literal_the_proxy_would_carry_meets_the_guards_address_rule(
    proxies: list[_Proxy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A policy that opens the denylist does not open the guard: a private address it does
    not declare as infrastructure is refused before the proxy is asked for it."""
    proxy = _start(proxies, None)
    monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{proxy.port}")
    client = EgressClient(
        EgressPolicy(allowed_hosts=("10.1.2.3",), allow_private_addresses=True, timeout_seconds=1)
    )
    install_egress_guard(EgressGuard(hosts=(_DESTINATION,)))

    with pytest.raises(EgressRefusedError) as refused:
        client.get("https://10.1.2.3/")

    assert refused.value.log_context == {
        "reason": "denied_address", "address": "10.1.2.3", "control": "egress_guard",
    }
    assert proxy.connects == []


@pytest.mark.usefixtures("_guard_off_after")
def test_the_window_admits_the_proxys_name_and_only_the_addresses_it_resolved_to(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Any address on the proxy's port used to pass; now only the proxy's own do."""
    monkeypatch.setattr(hop_module, "resolve_host", lambda _name: ["10.9.8.6", "fd00::5", "10.9.8.6"])
    install_egress_guard(EgressGuard())
    connect = guard_module._audit

    def refused(peer: tuple[object, ...]) -> str:
        with pytest.raises(EgressRefusedError) as caught:
            connect("socket.connect", (object(), peer))
        return caught.value.log_context["reason"]

    with hop_module.admitting_proxy_hop("Proxy.Example.", 3128) as hop:
        connect("socket.getaddrinfo", ("proxy.example", 3128, 0, 0, 0))
        assert refused(("10.9.8.6", 3128)) == "denied_address"  # before its own lookup
        assert hop.resolve() == ["10.9.8.6", "fd00::5"]
        connect("socket.connect", (object(), ("10.9.8.6", 3128)))
        connect("socket.connect", (object(), ("::ffff:10.9.8.6", 3128, 0, 0)))
        connect("socket.connect", (object(), ("fd00::5", 3128, 0, 0)))
        assert refused(("10.9.8.7", 3128)) == "denied_address"  # another address
        assert refused(("10.9.8.6", 3129)) == "denied_address"  # another port
        assert refused(("proxy.example", 3128)) == "undeclared_host"  # a name, not an address
    with pytest.raises(EgressRefusedError):
        connect("socket.getaddrinfo", ("proxy.example", 3128, 0, 0, 0))


@pytest.mark.usefixtures("_guard_off_after")
def test_the_proxys_addresses_are_tried_in_turn_and_only_they_are_dialled(
    authority: _Authority, proxies: list[_Proxy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    proxy = _start(proxies, authority.server_context(_DESTINATION))
    monkeypatch.setenv("HTTPS_PROXY", f"http://proxy.example:{proxy.port}")
    monkeypatch.setattr(hop_module, "resolve_host", lambda _name: ["192.0.2.1", "127.0.0.1"])
    dialled: list[str] = []
    real = httpcore.SyncBackend.connect_tcp

    def connect_tcp(self: httpcore.SyncBackend, host: str, port: int, **kwargs: object) -> object:
        dialled.append(host)
        if host == "192.0.2.1":
            raise httpcore.ConnectError("unreachable")
        return real(self, host, port, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", connect_tcp)
    install_egress_guard(EgressGuard(hosts=(_DESTINATION,)))

    assert _client().get(f"https://{_DESTINATION}/").content == b"ok"
    assert dialled == ["192.0.2.1", "127.0.0.1"]


# --------------------------------------------------------------------------- #
# reading HTTPS_PROXY and NO_PROXY
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("environ", [{}, {"HTTPS_PROXY": "  "}, {"https_proxy": "http://p.example:1"},
                                     {"HTTP_PROXY": "http://p.example:1"},
                                     {"ALL_PROXY": "http://p.example:1"}])
def test_only_the_uppercase_https_proxy_names_a_proxy(environ: dict[str, str]) -> None:
    """The lowercase spelling, HTTP_PROXY and ALL_PROXY are what trust_env would read beside
    it, and the deploy tool sets none of them. A name is matched as the mapping holds it, so
    this holds on Linux; on Windows the process environment ignores case."""
    assert proxy_from_environment(environ) is None


@pytest.mark.parametrize(
    ("value", "address"),
    [
        ("proxy.example:3128", "proxy.example:3128"),  # no scheme reads as http, as curl does
        ("http://Proxy.Example:3128/", "proxy.example:3128"),
        ("http://10.0.0.5:8080", "10.0.0.5:8080"),
        ("http://[fd00::5]:3128", "[fd00::5]:3128"),
    ],
)
def test_a_proxy_address_is_read(value: str, address: str) -> None:
    proxy = proxy_from_environment({"HTTPS_PROXY": value})
    assert proxy is not None
    assert proxy.address == address
    assert proxy.url == f"http://{address}"
    assert proxy.authorization is None


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        ("https://proxy.example:3128", "names the https scheme"),
        ("socks5://proxy.example:1080", "names the socks5 scheme"),
        ("http://proxy.example", "names no port"),
        ("http://:3128", "names no host"),
        ("http://proxy.example:3128/path", "path, a query or a fragment"),
        ("http://proxy.example:3128/?a=1", "path, a query or a fragment"),
        (f"http://runner:{_SECRET}@proxy.example:99999", "cannot be read"),
        (f"http://runner:{_SECRET}@proxy.example:port", "cannot be read"),
        (f"http://runner:{_SECRET}@bad_host!:3128", "neither a host name nor an IP address"),
    ],
)
def test_a_proxy_address_that_cannot_be_used_is_refused_with_the_remedy(
    value: str, reason: str,
) -> None:
    with pytest.raises(EgressProxyConfigurationError) as refused:
        proxy_from_environment({"HTTPS_PROXY": value})
    problem = refused.value.log_context["problem"]
    assert problem.startswith("HTTPS_PROXY is not a proxy address this application can use")
    assert reason in problem
    assert "http://host:port" in problem  # the remedy
    assert _SECRET not in repr(refused.value.log_context)
    # The message may reach a client, so it is the generic one and names nothing.
    assert str(refused.value) == EgressProxyConfigurationError.default_message
    assert refused.value.status_code == 500


def test_a_client_built_with_a_proxy_it_cannot_use_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HTTPS_PROXY", f"http://runner:{_SECRET}@proxy.example")
    with pytest.raises(EgressProxyConfigurationError) as refused:
        _client()
    assert "names no port" in refused.value.log_context["problem"]


def test_the_credentials_are_decoded_and_kept_out_of_the_repr() -> None:
    proxy = proxy_from_environment({"HTTPS_PROXY": f"http://runner:{_SECRET}@proxy.example:3128"})
    assert proxy is not None
    assert proxy.credentials == (b"runner", _SECRET.encode())
    assert proxy.authorization == b"Basic " + base64.b64encode(f"runner:{_SECRET}".encode())
    assert _SECRET not in repr(proxy)
    assert proxy.address == "proxy.example:3128"


#: ``NO_PROXY``'s examples, copied from terp-spec 0.54.0: ``docs/proxy-variables.md``, section
#: "NO_PROXY", "Examples". Every reader runs the same ones, and the runner holds a copy too.
#: ``test_the_copied_examples_are_the_spec_pages_own`` keeps this copy in step with the page.
_SPEC_ACCEPTED = [
    "*", "example.test", ".example.test", "*.example.test", "example.test.",
    "API.Example.Test", "host_1.example.test", "localhost", "example.test:8443", "10.1.2.3",
    "10.0.0.0/8", "10.0.0.0/8:443", "fd00::1", "fd00::/8", "[fd00::1]", "[fd00::/8]:443",
    " example.test ",
]
_SPEC_REFUSED = [
    "<local>", "10.*", "10.0", "192.168.1", ".", "*.", "exa mple.test", "a..b", "-",
    "-example.test", "example-.test", "example.test:0", "example.test:65536", "example.test:",
    "[example.test]:443", "[10.0.0.1]:443", "*.*.example.test", "*example.test", "*:443",
    "example.test/24", "10.0.0.1/33", "fe80::1%eth0", "http://proxy.example.test",
]
_SPEC_MATCHES = [
    ("*", "api.example.test", 443, True),
    ("example.test", "example.test", 443, True),
    ("example.test", "api.example.test", 443, True),
    (".example.test", "api.example.test", 443, True),
    ("*.example.test", "api.example.test", 443, True),
    ("example.test", "badexample.test", 443, False),
    ("ample.test", "api.example.test", 443, False),
    ("example.test:443", "api.example.test", 443, True),
    ("example.test:8443", "api.example.test", 443, False),
    ("10.0.0.0/8", "10.1.2.3", 443, True),
    ("10.1.2.3", "10.1.2.3", 443, True),
    ("10.0.0.0/8:443", "10.1.2.3", 8443, False),
    ("10.0.0.0/8", "api.example.test", 443, False),
    ("fd00::/8", "fd00::1", 443, True),
    ("[fd00::/8]:443", "fd00::1", 443, True),
    ("[fd00::/8]:443", "fd00::1", 8443, False),
]


def test_the_copied_examples_are_the_spec_pages_own() -> None:
    page = (_REPO / "packages" / "spec" / "docs" / "proxy-variables.md").read_text(encoding="utf-8")
    examples = json.loads(re.search(r"```json\n(.*?)\n```", page.split("### Examples", 1)[1], re.S)[1])
    assert examples["accepted"] == _SPEC_ACCEPTED
    assert examples["refused"] == _SPEC_REFUSED
    assert [tuple(case) for case in examples["matches"]] == _SPEC_MATCHES


@pytest.mark.parametrize("entry", _SPEC_ACCEPTED)
def test_a_no_proxy_entry_the_spec_accepts_is_read(entry: str) -> None:
    assert proxy_from_environment({"HTTPS_PROXY": "http://proxy.example:3128", "NO_PROXY": entry})


@pytest.mark.parametrize("entry", _SPEC_REFUSED)
def test_a_no_proxy_entry_the_spec_refuses_is_refused_with_the_accepted_forms(entry: str) -> None:
    with pytest.raises(EgressProxyConfigurationError) as refused:
        proxy_from_environment(
            {"HTTPS_PROXY": "http://proxy.example:3128", "NO_PROXY": f"ok.example,{entry}"}
        )
    problem = refused.value.log_context["problem"]
    assert problem.startswith(f"NO_PROXY entry 2 ({entry.strip().lower()!r}) is not one")
    assert "an IPv4 or IPv6 address, or a network in CIDR form" in problem
    assert "Correct the entry or remove it" in problem
    assert refused.value.log_context["entry"] == 2
    # The entry is the operator's network detail: in the log context, never the message.
    assert str(refused.value) == EgressProxyConfigurationError.default_message


@pytest.mark.parametrize(("entry", "host", "port", "matched"), _SPEC_MATCHES)
def test_a_no_proxy_entry_matches_as_the_spec_says(
    entry: str, host: str, port: int, matched: bool,
) -> None:
    proxy = proxy_from_environment({"HTTPS_PROXY": "http://proxy.example:3128", "NO_PROXY": entry})
    assert proxy is not None
    assert proxy.carries(host, port) is not matched


@pytest.mark.parametrize(
    ("no_proxy", "host", "carried"),
    [
        ("", _DESTINATION, True),
        (" other.test , ,example.test ", _DESTINATION, False),  # a list, blanks skipped
        ("\tother.test,\texample.test\t", _DESTINATION, False),
        ("", "localhost", False),  # loopback: this reader keeps it off the proxy
        ("", "app.localhost", False),
        ("", "127.0.0.1", False),
        ("", "::1", False),
        ("", "::ffff:127.0.0.1", False),
    ],
)
def test_a_no_proxy_list_and_loopback_are_read_beside_the_entries(
    no_proxy: str, host: str, carried: bool,
) -> None:
    proxy = proxy_from_environment({"HTTPS_PROXY": "http://proxy.example:3128", "NO_PROXY": no_proxy})
    assert proxy is not None
    assert proxy.carries(host, 443) is carried


def test_loopback_is_never_the_proxys_to_carry() -> None:
    assert is_loopback("LOCALHOST.")
    assert is_loopback("::ffff:127.0.0.2")
    assert not is_loopback("10.0.0.1")
    assert not is_loopback(_DESTINATION)
    assert EgressProxy(host="proxy.example", port=1).carries(_DESTINATION, 443)


# --------------------------------------------------------------------------- #
# read once, before the app serves
# --------------------------------------------------------------------------- #
@pytest.fixture
def _only_the_proxy_check(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """The registry holds this capability's check alone, in a deployed environment."""
    monkeypatch.setattr(boot_checks_module, "_checks", {"egress_proxy": proxy_boot_problem})
    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    monkeypatch.chdir(tmp_path)


def _app() -> object:
    return create_app(
        [ModuleSpec(name="probe", router=None, policy=Policy.default())],
        control_plane=ControlPlane(),
    )


def test_the_capability_registers_its_check_when_it_is_imported() -> None:
    assert boot_checks()["egress_proxy"] is proxy_boot_problem


@pytest.mark.usefixtures("_only_the_proxy_check")
def test_a_deployed_app_whose_proxy_setting_cannot_be_read_refuses_to_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An app that builds its client only when a request needs one (as OIDC does) would
    otherwise start, and fail on that request."""
    monkeypatch.setenv("HTTPS_PROXY", f"http://runner:{_SECRET}@proxy.example:3128")
    monkeypatch.setenv("NO_PROXY", "intranet.example,exa mple.test")

    with pytest.raises(BootError) as refused:
        _app()

    message = str(refused.value)
    assert message.startswith("NO_PROXY entry 2 ('exa mple.test') is not one this application")
    assert "Correct the entry or remove it" in message and "(ADR 0242)" in message
    assert _SECRET not in message


@pytest.mark.usefixtures("_only_the_proxy_check")
def test_a_readable_or_absent_proxy_setting_starts_and_local_only_warns(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    assert proxy_boot_problem() is None
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example:3128")
    monkeypatch.setenv("NO_PROXY", ".example.test,10.0.0.0/8")
    _app()

    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example")
    monkeypatch.setattr(settings, "ENVIRONMENT", "local")
    with caplog.at_level(logging.WARNING, logger="terp.core"):
        _app()
    assert "HTTPS_PROXY is not a proxy address this application can use: it names no port" in caplog.text
