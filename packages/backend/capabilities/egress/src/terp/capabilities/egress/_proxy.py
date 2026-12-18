"""The operator's proxy: the way out of a host whose only way out is one (ADR 0242).

On a client network the host often reaches the internet through a forward proxy and
nothing else. The deploy tool owns ``HTTPS_PROXY`` and ``NO_PROXY`` (an app may not
declare them) and sets them on the app's services where the network needs them. This
module reads exactly those two names, from a mapping the caller hands it, and nothing
else the environment holds: not the lowercase spellings, not ``HTTP_PROXY`` or
``ALL_PROXY``, which ``httpx``'s ``trust_env`` would also read. The deployment contract
reserves all eight (``refusedEnvironmentNames`` in terp-spec's resolved deployment, the
lowercase four from 0.54.0), so a release sets none of them, and reading only the two the
deploy tool sets keeps a proxy the process inherited from wherever it was started from
choosing the app's way out. A name is matched as the mapping holds it: on Linux
``https_proxy`` is another variable and is not read, while on Windows the process
environment ignores case, so there it is ``HTTPS_PROXY``.

A value that cannot be read is refused with :class:`EgressProxyConfigurationError`. Its
message is a generic sentence, because a client of the app may be shown it; the sentence
that names the variable, the entry and what to write is ``log_context["problem"]``, which
is never serialised to a client. ``HTTPS_PROXY``'s value is repeated in neither, nor in a
log line or a ``repr``: a proxy address may carry the proxy's credentials.

``create_app`` reads both values once before the app serves, through the boot check this
module registers (:func:`proxy_boot_problem`, ADR 0218), so a value the client could not
read stops a deployed process at its start rather than at its first outbound call.
"""

from __future__ import annotations

import base64
import ipaddress
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit

from terp.core.boot_checks import register_boot_check

from terp.capabilities.egress.errors import EgressProxyConfigurationError
from terp.capabilities.egress.ssrf import as_ip_literal

#: The two names read, and only these (ADR 0242).
PROXY_VARIABLE = "HTTPS_PROXY"
BYPASS_VARIABLE = "NO_PROXY"

_Network = ipaddress.IPv4Network | ipaddress.IPv6Network

#: A host name as an operator writes one: labels of letters, digits, ``-`` and ``_``.
_NAME = re.compile(r"[a-z0-9_](?:[a-z0-9_-]*[a-z0-9_])?(?:\.[a-z0-9_](?:[a-z0-9_-]*[a-z0-9_])?)*")
#: A ``NO_PROXY`` entry with a port: a name or an IPv4 address, or ``[IPv6]``, then ``:port``.
_WITH_PORT = re.compile(r"(?P<host>\[[^\]]+\]|[^:\[\]]+):(?P<port>[0-9]{1,5})")

_PROXY_FORM = (
    f"Set {PROXY_VARIABLE} to http://host:port, written http://user:password@host:port "
    "where the proxy asks for credentials, or remove it where this host reaches the "
    "internet directly."
)
_BYPASS_FORM = (
    "An entry is *, a host name (.example.com or *.example.com for a domain), an IPv4 or "
    "IPv6 address, or a network in CIDR form, each but * optionally followed by :port, with "
    "an IPv6 address or network in brackets before a port: [fd00::/8]:443. Correct the "
    "entry or remove it."
)


def _unusable(reason: str) -> EgressProxyConfigurationError:
    return EgressProxyConfigurationError(
        log_context={
            "variable": PROXY_VARIABLE,
            "problem": f"{PROXY_VARIABLE} is not a proxy address this application can use: "
            f"{reason}. {_PROXY_FORM}",
        },
    )


def _bad_entry(position: int, entry: str) -> EgressProxyConfigurationError:
    # NO_PROXY carries no credentials, so the entry itself is named, in the log context
    # only: it is the fastest way for an operator to find it, and network detail of the
    # operator's that a client of the app has no business reading.
    return EgressProxyConfigurationError(
        log_context={
            "variable": BYPASS_VARIABLE,
            "entry": position,
            "problem": f"{BYPASS_VARIABLE} entry {position} ({entry!r}) is not one this "
            f"application can read. {_BYPASS_FORM}",
        },
    )


def _host_ok(host: str) -> bool:
    return as_ip_literal(host) is not None or _NAME.fullmatch(host) is not None


def is_loopback(host: str) -> bool:
    """Whether *host* names this machine: a proxy cannot reach it, so it never carries it."""
    name = host.lower().rstrip(".")
    if name == "localhost" or name.endswith(".localhost"):
        return True
    literal = as_ip_literal(name)
    if literal is None:
        return False
    address = ipaddress.ip_address(literal)
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address.is_loopback


@dataclass(frozen=True)
class _Bypass:
    """One ``NO_PROXY`` entry, read by the grammar terp-spec states for every reader
    (``docs/proxy-variables.md``, from 0.54.0). A name matches itself and every name under
    it; a network matches an IP-literal destination inside it. A destination's name is
    never resolved to match a network, and a name never matches an IP literal: its last
    label is never all digits."""

    name: str | None = None
    network: _Network | None = None
    port: int | None = None
    every: bool = False

    def matches(self, host: str, port: int) -> bool:
        if self.every:
            return True
        if self.port is not None and self.port != port:
            return False
        if self.network is not None:
            literal = as_ip_literal(host)
            return literal is not None and ipaddress.ip_address(literal) in self.network
        name = self.name or ""
        return host == name or host.endswith("." + name)


def _parse_entry(position: int, raw: str) -> _Bypass:
    entry = raw.strip(" \t").lower()
    if entry == "*":
        return _Bypass(every=True)
    if "%" in entry:  # an IPv6 zone names an interface of one machine, no destination
        raise _bad_entry(position, entry)
    port: int | None = None
    host = entry
    with_port = _WITH_PORT.fullmatch(entry)
    if with_port is not None:
        host, port = with_port["host"], int(with_port["port"])
        if not 0 < port < 65536:
            raise _bad_entry(position, entry)
    if host.startswith("["):
        # Brackets are for IPv6 alone, as in a URL.
        try:
            network = ipaddress.ip_network(host.removeprefix("[").removesuffix("]"), strict=False)
        except ValueError:
            network = None
        if network is None or network.version != 6 or not host.endswith("]"):
            raise _bad_entry(position, entry)
        return _Bypass(network=network, port=port)
    try:
        return _Bypass(network=ipaddress.ip_network(host, strict=False), port=port)
    except ValueError:
        pass
    name = host.removeprefix("*.").removeprefix(".").removesuffix(".")
    # A last label of digits is an address written short (10.0) or a prefix (192.168.1),
    # which this grammar reads as neither: a network in CIDR form says what is meant.
    if _NAME.fullmatch(name) is None or name.rpartition(".")[2].isdigit():
        raise _bad_entry(position, entry)
    return _Bypass(name=name, port=port)


@dataclass(frozen=True)
class EgressProxy:
    """The proxy ``HTTPS_PROXY`` names, and the destinations ``NO_PROXY`` keeps from it.

    ``credentials`` is the decoded user and password from the address, sent to the
    proxy as ``Proxy-Authorization`` and kept out of ``repr``. :attr:`address` is what a
    log line may name.
    """

    host: str
    port: int
    credentials: tuple[bytes, bytes] | None = field(default=None, repr=False)
    bypass: tuple[_Bypass, ...] = ()

    @property
    def address(self) -> str:
        """``host:port``, never with credentials: the form a log line or an error names."""
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{host}:{self.port}"

    @property
    def url(self) -> str:
        """The proxy's origin as the transport dials it, without credentials."""
        return f"http://{self.address}"

    @property
    def authorization(self) -> bytes | None:
        """The ``Proxy-Authorization`` header's value, or ``None`` for an open proxy."""
        if self.credentials is None:
            return None
        return b"Basic " + base64.b64encode(self.credentials[0] + b":" + self.credentials[1])

    def carries(self, host: str, port: int) -> bool:
        """Whether an ``https`` request to *host* on *port* goes through this proxy.

        Not when *host* names this machine (the proxy's loopback is not ours), and not
        when ``NO_PROXY`` names it.
        """
        name = host.lower().rstrip(".")
        if is_loopback(name):
            return False
        return not any(entry.matches(name, port) for entry in self.bypass)


def proxy_from_environment(environ: Mapping[str, str]) -> EgressProxy | None:
    """The proxy *environ* names in ``HTTPS_PROXY``, with ``NO_PROXY``; ``None`` when unset.

    An empty ``HTTPS_PROXY`` is unset. A value without a scheme is read as ``http://``,
    as curl and httpx read it. Anything else that cannot be read is refused.
    """
    raw = environ.get(PROXY_VARIABLE, "").strip()
    if not raw:
        return None
    text = raw if "://" in raw else f"http://{raw}"
    try:
        parts = urlsplit(text)
        host = parts.hostname
        port = parts.port
        username, password = parts.username, parts.password
    except ValueError:
        # The parser's own text can quote the authority, credentials and all: not repeated.
        raise _unusable("its host or its port cannot be read") from None
    # The parser admits only letters, digits, "+", "-" and "." in a scheme, so naming it
    # cannot repeat a credential.
    scheme = parts.scheme.lower()
    if scheme != "http":
        raise _unusable(
            f"it names the {scheme} scheme, and the proxy is reached with http://: the "
            "request to the destination is sent with TLS inside the tunnel"
        )
    if not host:
        raise _unusable("it names no host")
    if not _host_ok(host):
        raise _unusable("its host is neither a host name nor an IP address")
    if port is None:
        raise _unusable("it names no port")
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        raise _unusable("it carries a path, a query or a fragment")
    credentials = None
    if username or password:
        credentials = (
            unquote(username or "").encode("utf-8"),
            unquote(password or "").encode("utf-8"),
        )
    bypass = tuple(
        _parse_entry(position, entry)
        for position, entry in enumerate(environ.get(BYPASS_VARIABLE, "").split(","), start=1)
        if entry.strip(" \t")  # the spec skips an entry of spaces and tabs only
    )
    return EgressProxy(host=host, port=port, credentials=credentials, bypass=bypass)


def proxy_setting_problem(environ: Mapping[str, str]) -> str | None:
    """What is wrong with the proxy settings in *environ*, or ``None`` where the egress client
    can read them (or none is set).

    The sentence names the variable, the ``NO_PROXY`` entry and what to write instead, and
    never repeats ``HTTPS_PROXY``'s value. It is for the operator, never for a client of the
    app: ``create_app``'s boot check logs it, and a tool run on the operator's own machine,
    such as ``terp release``, prints it before it builds a client.
    """
    try:
        proxy_from_environment(environ)
    except EgressProxyConfigurationError as exc:
        return str(exc.log_context["problem"])
    return None


def proxy_boot_problem() -> str | None:
    """The boot check (ADR 0218): what is wrong with this process's proxy settings, or ``None``.

    Run by ``create_app`` before the app serves. Outside ``ENVIRONMENT=local`` a value the
    egress client cannot read refuses the start; in local it is a warning. The sentence
    goes to the log, never to a client, so it names the ``NO_PROXY`` entry.
    """
    problem = proxy_setting_problem(os.environ)
    return None if problem is None else f"{problem} (ADR 0242)"


register_boot_check("egress_proxy", proxy_boot_problem)


__all__ = [
    "BYPASS_VARIABLE",
    "PROXY_VARIABLE",
    "EgressProxy",
    "is_loopback",
    "proxy_boot_problem",
    "proxy_from_environment",
    "proxy_setting_problem",
]
