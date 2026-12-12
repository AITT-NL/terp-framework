"""The seam the outbound-HTTP rule sends people to.

``no_raw_outbound_http`` refuses a raw HTTP client in application code and tells the
author to use "a declared capability with SSRF protection". This is that capability.
Everything the rule lists as a per-call-site choice — the allowlist, the SSRF check,
the timeout, the egress record — is a property of the client's :class:`EgressPolicy`
here, so a call site cannot make any of those decisions even by accident.

The order of the checks matters and is the design. A target is refused on the
declaration first (scheme, then allowlist), because those are cheap, total, and do not
touch the network: a host nobody declared never gets a DNS lookup, so a policy
violation cannot itself be used to probe what resolves. Only then is the name resolved
and every address it returns validated, and only the address that passed is connected
to — the connection is **pinned** to it, so a name that resolves safely during the
check and hostilely a millisecond later still cannot land on a private address.

On a host whose only way out is the operator's proxy (``HTTPS_PROXY``, ADR 0242) an
``https`` request is named to the proxy instead, and the proxy resolves the name and
connects. The declaration is still checked first and in the same order. Then the egress
guard in force holds the name, and the name is resolved here and every address found is
held to the denylist, so a declared name whose DNS points inside is refused as it is on a
direct request. Nothing found is pinned, because the proxy connects to the address it
finds, and a name that does not resolve here is still sent. Two cases are therefore the
proxy's own destination rules to hold, not this client's: a name only the proxy resolves
to an internal address, and a name whose DNS answers differently between the two lookups.
"""

from __future__ import annotations

import logging
import math
import os
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

from terp.capabilities.egress.errors import EgressFailedError, EgressRefusedError
from terp.capabilities.egress._proxy import EgressProxy, proxy_from_environment
from terp.capabilities.egress._transport import Deadline, DeadlineTransport
from terp.capabilities.egress.guard import check_destination
from terp.capabilities.egress.policy import EgressAttempt, EgressPolicy, Observer
from terp.capabilities.egress.ssrf import (
    PinnedTarget,
    Resolver,
    as_ip_literal,
    is_denied_address,
    resolve_host,
)


_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class EgressResponse:
    """What came back: a status, headers, and a bounded body."""

    status_code: int
    headers: Mapping[str, str]
    content: bytes

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 300


@dataclass(frozen=True)
class _Tunnelled:
    """A target the operator's proxy carries (ADR 0242): named to it, and resolved by it.

    ``host`` is the name, or the IP literal, the proxy is asked to ``CONNECT`` to and TLS
    is verified against. There is no address: this process never learns one.
    """

    url: str
    host: str
    proxy: EgressProxy


#: The transport seam: given a pinned target and the request pieces, perform the call.
#: Injectable so the whole client is testable with no network at all, and so a
#: deployment with a way out of its own replaces one function rather than
#: re-implementing the policy around it. The operator's proxy needs no sender: the
#: default transport goes through ``HTTPS_PROXY`` itself (ADR 0242).
Sender = Callable[
    [PinnedTarget, str, bytes | None, Mapping[str, str], float, int], EgressResponse
]


def send_pinned(
    target: PinnedTarget,
    method: str,
    body: bytes | None,
    headers: Mapping[str, str],
    timeout_seconds: float,
    max_response_bytes: int,
) -> EgressResponse:
    """The platform's one outbound transport: ``httpx``, pinned to a validated address.

    Public, and not because anything needed a smaller :class:`EgressClient`. A caller
    that has already done its own policy work still needs a transport, and there is one
    such caller in the platform: the webhook delivery job, whose target is a
    subscriber-supplied URL checked against this capability's own denylist and recorded
    in its own delivery log. Given no public transport, that caller writes this function
    again — and then the four things that must be right about an outbound request (no
    redirect followed, a bounded read, a pinned address, TLS verified against the name
    rather than the address) are right in as many places as there are callers, which is
    the arithmetic ``no_raw_outbound_http`` exists to stop. One transport is the whole
    claim: ``httpx.Client`` is constructed in :func:`_exchange`, which this and the
    client's path through the operator's proxy share, and nowhere else in the platform.

    A pinned target is sent directly, never through ``HTTPS_PROXY``: the caller's check of
    the address it pinned is the control, and a proxy would resolve the name again
    (ADR 0242). The webhook delivery job is that caller.

    A caller that does *not* already have a policy wants :class:`EgressClient`, which
    owns the allowlist, the SSRF check and the pinning, and then calls this.

    The request is built from the original URL, so the ``Host`` header and path are
    right and TLS is verified against the hostname through the ``sni_hostname``
    extension; then the connection is repointed to the validated IP. Redirects are never
    followed — a followed redirect is a second, unvalidated target, which would put the
    SSRF check back at the mercy of the far end.
    """
    return _exchange(
        target.url, target.host, method, body, headers, timeout_seconds, max_response_bytes,
        pin=target.ip,
    )


def _send_tunnelled(
    target: _Tunnelled,
    method: str,
    body: bytes | None,
    headers: Mapping[str, str],
    timeout_seconds: float,
    max_response_bytes: int,
) -> EgressResponse:
    """Send through the operator's proxy: ``CONNECT host:port``, then TLS to the host."""
    return _exchange(
        target.url, target.host, method, body, headers, timeout_seconds, max_response_bytes,
        proxy=target.proxy,
    )


def _exchange(
    url: str,
    host: str,
    method: str,
    body: bytes | None,
    headers: Mapping[str, str],
    timeout_seconds: float,
    max_response_bytes: int,
    *,
    pin: str | None = None,
    proxy: EgressProxy | None = None,
) -> EgressResponse:
    """The one place an ``httpx.Client`` is built: pinned to *pin*, or through *proxy*."""
    import httpx  # load the HTTP adapter only when the transport is used  # arch-allow-no-raw-outbound-http: this IS the sanctioned egress seam the rule points every other package at; it cannot reach the network through itself

    if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be finite and positive")
    if not isinstance(max_response_bytes, int) or max_response_bytes <= 0:
        raise ValueError("max_response_bytes must be a positive integer")
    deadline = Deadline(timeout_seconds)
    with httpx.Client(
        timeout=timeout_seconds, follow_redirects=False, trust_env=False,
        transport=DeadlineTransport(deadline, proxy),
    ) as client:
        request = client.build_request(
            method,
            url,
            content=body,
            headers=dict(headers),
            # Through a proxy the tunnel verifies TLS against the URL's own host, which
            # is the name; pinned, the URL is repointed below and this keeps the name.
            extensions={"sni_hostname": host} if pin is not None else {},
        )
        # Compressed input must not reach HTTPX's unbounded content decoders.
        # Request identity explicitly, and refuse a server that ignores it before
        # reading any body bytes. The same cap then bounds encoded and decoded data.
        request.headers["Accept-Encoding"] = "identity"
        if pin is not None:
            request.url = request.url.copy_with(host=pin)
        # `send(request)`, not `stream(method, url, ...)`: the request built above is the
        # one that must go out. Re-deriving it from a method and a URL silently drops the
        # body and the `sni_hostname` extension -- which would make every POST send
        # nothing and every TLS handshake verify against the pinned IP instead of the
        # hostname, i.e. break the safe half of the pinning this function exists for.
        response = client.send(request, stream=True)
        try:
            encoding = response.headers.get("content-encoding", "identity").strip().lower()
            if encoding != "identity":
                raise EgressFailedError(
                    "The upstream response used an unsupported content encoding.",
                    log_context={"host": host},
                )
            content = bytearray()
            read = 0
            for chunk in response.iter_raw():
                deadline.remaining()
                read += len(chunk)
                if read > max_response_bytes:
                    raise EgressFailedError(
                        "The upstream response was larger than this application accepts.",
                        log_context={"host": host, "limit": max_response_bytes},
                    )
                content.extend(chunk)
            deadline.remaining()
            return EgressResponse(
                status_code=response.status_code,
                headers=dict(response.headers),
                content=bytes(content),
            )
        finally:
            response.close()


class EgressClient:
    """A declared outbound HTTP client: one policy, every call held to it."""

    def __init__(
        self,
        policy: EgressPolicy,
        *,
        sender: Sender | None = None,
        resolve: Resolver | None = None,
        observer: Observer | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._policy = policy
        self._sender = sender if sender is not None else send_pinned
        # The operator's proxy belongs to the default transport (ADR 0242). A sender given
        # here is the deployment's own way out, and is handed a pinned target as before.
        # Read once, now, so a value it cannot use refuses the client rather than a call.
        self._proxy = proxy_from_environment(os.environ) if sender is None else None
        self._resolve = resolve if resolve is not None else resolve_host
        self._observer = observer
        self._clock = clock if clock is not None else time.monotonic

    @property
    def policy(self) -> EgressPolicy:
        return self._policy

    def _pin(self, url: str) -> PinnedTarget | _Tunnelled:
        """Validate *url* against the policy and the denylist, and pin its address.

        Or, where the operator's proxy carries it, name it to the proxy after the same
        declaration checks (see :meth:`_tunnelled`).
        """
        parts = urlsplit(url)
        if parts.scheme not in self._policy.allowed_schemes:
            raise EgressRefusedError(
                "The outbound request was not permitted.",
                log_context={"reason": "scheme", "scheme": parts.scheme, "url": url},
            )
        host = parts.hostname
        if not host:
            raise EgressRefusedError(
                "The outbound request was not permitted.",
                log_context={"reason": "no_host", "url": url},
            )
        if not self._policy.permits_host(host):
            raise EgressRefusedError(
                "The outbound request was not permitted.",
                log_context={"reason": "host_not_allowed", "host": host},
            )

        proxy = self._proxy_for(parts.scheme, host, url)
        if proxy is not None:
            return self._tunnelled(url, host, proxy)
        literal = as_ip_literal(host)
        if literal is not None:
            addresses = [literal]
        else:
            try:
                addresses = self._resolve(host)
            except OSError as exc:
                # The name did not resolve. Refused rather than attempted: a fallback
                # here is an ambiguous lookup at send time, which is the thing the pin
                # exists to prevent. The resolver's own message stays in the log.
                raise EgressRefusedError(
                    "The outbound request was not permitted.",
                    log_context={"reason": "unresolvable", "host": host, "cause": str(exc)},
                ) from exc
        if not addresses:
            raise EgressRefusedError(
                "The outbound request was not permitted.",
                log_context={"reason": "unresolvable", "host": host},
            )
        self._refuse_denied(host, addresses)
        return PinnedTarget(url=url, host=host, ip=addresses[0])

    def _tunnelled(self, url: str, host: str, proxy: EgressProxy) -> _Tunnelled:
        """Hold a destination the proxy carries to what this process can check, then name it.

        The proxy resolves the name and opens the connection, so the address it reaches is
        not one this process can pin (ADR 0242). Two checks come first. The egress guard in
        force holds the name, because no socket of this process will ever name it. Then the
        name is resolved here, and an address the denylist refuses is refused with the same
        ``denied_address`` as a direct request. A name that does not resolve here is still
        sent: on a network whose only way out is the proxy, outside names often do not, and
        the proxy resolves them itself.

        An IPv6 literal is not sent at all: the transport writes the ``CONNECT`` line from
        the bare address, unbracketed, and ``address:443`` is itself an IPv6 address, so a
        proxy could dial one that was never checked here.
        """
        check_destination(host)
        literal = as_ip_literal(host)
        if not self._policy.allow_private_addresses:
            try:
                addresses = [literal] if literal is not None else self._resolve(host)
            except OSError:
                addresses = []  # the proxy's to resolve
            self._refuse_denied(host, addresses)
        if literal is not None and ":" in literal:
            raise EgressRefusedError(
                "The outbound request was not permitted.",
                log_context={
                    "reason": "ipv6_literal_through_proxy",
                    "host": host,
                    "remedy": "Name the destination by a host name, or list the address in "
                    "NO_PROXY to reach it directly (ADR 0242).",
                },
            )
        return _Tunnelled(url=url, host=host, proxy=proxy)

    def _refuse_denied(self, host: str, addresses: list[str]) -> None:
        """Refuse an address inside a denied range, unless the policy opens the denylist."""
        if self._policy.allow_private_addresses:
            return
        for address in addresses:
            if is_denied_address(address):
                raise EgressRefusedError(
                    "The outbound request was not permitted.",
                    log_context={"reason": "denied_address", "host": host, "address": address},
                )

    def _proxy_for(self, scheme: str, host: str, url: str) -> EgressProxy | None:
        """The operator's proxy where it carries an ``https`` request to *host*, else ``None``.

        Only ``https``, as ``HTTPS_PROXY`` means for every client that reads it; a plain
        ``http`` destination a policy allows is reached directly.
        """
        if self._proxy is None or scheme != "https":
            return None
        try:
            port = urlsplit(url).port or 443
        except ValueError as exc:
            raise EgressRefusedError(
                "The outbound request was not permitted.",
                log_context={"reason": "port", "url": url},
            ) from exc
        return self._proxy if self._proxy.carries(host, port) else None

    def _observe(self, attempt: EgressAttempt) -> None:
        """Hand the attempt to the observer, if there is one.

        An observer that raises must not turn a completed call into a failed one, nor a
        refusal into a different error: metering is not allowed to change what happened.
        """
        if self._observer is None:
            return
        try:
            self._observer(attempt)
        except Exception:  # an observer never changes the outcome
            # Not silence: an observer that never works should be discoverable. It just
            # must not be discoverable by breaking the call it was watching.
            _log.debug("egress observer raised for %s", attempt.host, exc_info=True)

    def request(
        self,
        method: str,
        url: str,
        *,
        body: bytes | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> EgressResponse:
        """Perform one policy-checked, address-pinned, time-bounded request."""
        started = self._clock()
        deadline = Deadline(self._policy.timeout_seconds)
        try:
            target = self._pin(url)
        except EgressRefusedError:
            self._observe(
                EgressAttempt(
                    method=method.upper(),
                    host=urlsplit(url).hostname or "",
                    status_code=None,
                    duration_seconds=self._clock() - started,
                    response_bytes=0,
                    refused=True,
                )
            )
            raise

        # Where the operator's proxy carries the request, a log line names it (never its
        # credentials), so a refusal by the proxy reads as one.
        via = {"proxy": target.proxy.address} if isinstance(target, _Tunnelled) else {}
        try:
            pieces = (
                method.upper(),
                body,
                headers or {},
                deadline.remaining(),
                self._policy.max_response_bytes,
            )
            if isinstance(target, _Tunnelled):
                response = _send_tunnelled(target, *pieces)
            else:
                response = self._sender(target, *pieces)
        except EgressRefusedError:
            # The egress guard refused the connection the transport opened (ADR 0177). That
            # is the declaration saying no, so it is observed and raised as a refusal, never
            # wrapped as a failure of the far end.
            self._observe(
                EgressAttempt(
                    method=method.upper(),
                    host=target.host,
                    status_code=None,
                    duration_seconds=self._clock() - started,
                    response_bytes=0,
                    refused=True,
                )
            )
            raise
        except EgressFailedError as failed:
            # A deadline that ran out (in the local lookup, say) names nothing itself: say which
            # host, and through which proxy, never its credentials.
            failed.log_context.setdefault("host", target.host)
            for key, value in via.items():
                failed.log_context.setdefault(key, value)
            self._observe(
                EgressAttempt(
                    method=method.upper(),
                    host=target.host,
                    status_code=None,
                    duration_seconds=self._clock() - started,
                    response_bytes=0,
                    refused=False,
                )
            )
            raise
        except Exception as exc:  # every transport error is one typed failure
            self._observe(
                EgressAttempt(
                    method=method.upper(),
                    host=target.host,
                    status_code=None,
                    duration_seconds=self._clock() - started,
                    response_bytes=0,
                    refused=False,
                )
            )
            # The transport's own text names hosts, ports and paths. It goes to the log
            # with the exception chained; the client sees a written sentence.
            raise EgressFailedError(
                "An outbound request did not complete.",
                log_context={"host": target.host, "method": method.upper(), **via},
            ) from exc

        self._observe(
            EgressAttempt(
                method=method.upper(),
                host=target.host,
                status_code=response.status_code,
                duration_seconds=self._clock() - started,
                response_bytes=len(response.content),
                refused=False,
            )
        )
        return response

    def get(self, url: str, *, headers: Mapping[str, str] | None = None) -> EgressResponse:
        return self.request("GET", url, headers=headers)

    def post(
        self,
        url: str,
        *,
        body: bytes | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> EgressResponse:
        return self.request("POST", url, body=body, headers=headers)


__all__ = ["EgressClient", "EgressResponse", "Sender", "send_pinned"]
