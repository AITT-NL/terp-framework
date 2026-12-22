"""The security middleware stack installed by ``create_app`` (internal).

These ASGI / HTTP middlewares are wired exclusively by the composition root from
the application's :class:`~terp.core.security.SecurityConfig`. They live under
``_internal`` because a module may never construct or attach them itself — the
``terp.arch`` ``no_adhoc_middleware`` rule forbids it, so the security posture is
always the one central declaration.

Order (outermost → innermost), so each response — including a CORS preflight —
carries every control: request-id · access-log · security-headers · CORS · client-ip ·
rate-limit · request-size-limit · idempotency · non-finite-json · app.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import math
import re
import uuid
from collections.abc import Awaitable, Callable, Collection, Mapping
from typing import NoReturn

from fastapi import FastAPI
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from terp.core._request_log import CLIENT_CLOSED, AccessLogMiddleware
from terp.core.idempotency import IdempotencyStore, StoredResponse
from terp.core._internal.idempotency_replay import replay_response  # arch-allow-no-internal-imports: kernel middleware alone binds a stored response for guarded replay; exposing this context writer would let app modules forge replay state
from terp.core._internal.session_guard import read_only_request  # arch-allow-no-internal-imports: kernel middleware must prohibit persistence throughout replay authentication and dependencies before the route binder runs
from terp.core.logging import request_id_ctx
from terp.core.request_authorization import on_admitted
from terp.core.routing import MUTATING_METHODS
from terp.core.security import SecurityConfig, SecurityHeaders, client_ip
from terp.core.throttling import InMemoryThrottleStore, ThrottleStore

_CallNext = Callable[[Request], Awaitable[Response]]

_logger = logging.getLogger("terp.core")


def _envelope(code: str, detail: str) -> dict[str, str]:
    """A middleware-level error body matching the app's ``{code, detail, request_id}``."""
    return {"code": code, "detail": detail, "request_id": request_id_ctx.get() or "-"}


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Set the configured security headers on every response (without clobbering)."""

    def __init__(self, app: ASGIApp, *, headers: SecurityHeaders, include_hsts: bool) -> None:
        super().__init__(app)
        self._headers = headers.as_headers(include_hsts=include_hsts)

    async def dispatch(self, request: Request, call_next: _CallNext) -> Response:
        response = await call_next(request)
        for header, value in self._headers.items():
            response.headers.setdefault(header, value)
        return response


class RequestIdMiddleware(BaseHTTPMiddleware):
    """Stamp every request with a correlation id and propagate it.

    Honours a **well-formed** inbound id header (so an upstream proxy / SDK retry
    correlates the whole chain) or generates one, stashes it on ``request.state``
    and the :data:`~terp.core.logging.request_id_ctx` context var, and echoes it
    back. An inbound id is honoured only when it matches a strict length/charset
    shape — an arbitrary attacker-supplied value would otherwise flow verbatim
    into every structured log line and response header (log injection); a
    malformed id is replaced, never echoed.
    """

    _VALID_ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")

    def __init__(self, app: ASGIApp, *, header_name: str) -> None:
        super().__init__(app)
        self._header_name = header_name

    async def dispatch(self, request: Request, call_next: _CallNext) -> Response:
        inbound = request.headers.get(self._header_name)
        if inbound is None or not self._VALID_ID.fullmatch(inbound):
            request_id = uuid.uuid4().hex
        else:
            request_id = inbound
        request.state.request_id = request_id
        token = request_id_ctx.set(request_id)
        try:
            response = await call_next(request)
            response.headers[self._header_name] = request_id
            return response
        finally:
            request_id_ctx.reset(token)


def _rate_limit_key(request: Request) -> str:
    """Identify the caller for rate-limiting — the resolved client IP."""
    return client_ip(request)


class _RateLimits:
    """The effective request-rate cap for a path: a global limit plus per-prefix ones.

    *overrides* maps a path prefix to its own ``(limit, window)`` (ADR 0115): a
    request whose path equals the prefix or lives under it is counted against that
    entry instead of the global one — longest matching prefix wins, and every
    unmatched path keeps the global limit.

    The prefix comes back with the numbers because it is also the **bucket**. A
    scoped limit that shared one counter with the global one would be a second cap
    on the same tally rather than a separate allowance, so a burst of asset reads
    would still lock out a login. Returning the prefix is what keeps the counters
    apart.

    Deliberately the same shape as :class:`_RequestSizeCaps`: the platform already
    resolves one per-mount allowance by longest prefix, and a second control that
    scoped itself differently would be a second thing to learn for no reason.
    """

    def __init__(
        self, limit: int, window: int, overrides: Mapping[str, tuple[int, int]] | None = None
    ) -> None:
        self._default = ("", limit, window)
        # Longest prefix first, so the most specific declaration decides.
        self._overrides = tuple(
            sorted(
                ((prefix, *value) for prefix, value in (overrides or {}).items()),
                key=lambda item: len(item[0]),
                reverse=True,
            )
        )

    def for_path(self, path: str) -> tuple[str, int, int]:
        """``(bucket, limit, window)`` for *path* — its longest override, else global."""
        for prefix, limit, window in self._overrides:
            if path == prefix or path.startswith(prefix + "/"):
                return prefix, limit, window
        return self._default


def _forwarded_client_ip(request: Request, *, trusted_hops: int) -> str | None:
    """The client address *trusted_hops* proxies forwarded, or ``None`` if unresolvable.

    With ``h`` trusted hops, the last ``h`` entries of ``X-Forwarded-For`` were
    appended by our own proxies, so the ``h``-th entry from the right is the address
    the outermost trusted proxy saw — the real client. Anything left of it is
    client-supplied and never trusted. A missing header, too few entries, or a
    value that does not parse as an IP address resolves to ``None`` (the caller
    falls back to the direct peer — fail toward the stricter key, never toward an
    attacker-chosen one).
    """
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded is None:
        return None
    entries = [entry.strip() for entry in forwarded.split(",")]
    if len(entries) < trusted_hops:
        return None
    candidate = entries[-trusted_hops]
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


class ClientIpMiddleware(BaseHTTPMiddleware):
    """Resolve the caller's client IP once, honouring the trusted-proxy declaration.

    Stashes the resolved address on ``request.state.client_ip``, where the public
    :func:`terp.core.security.client_ip` helper (and every per-caller control built
    on it — the rate limiter, the OIDC callback throttle) reads it. With
    ``trusted_proxy_hops=0`` (the default) forwarding headers are ignored entirely:
    they are attacker-supplied absent a trust declaration. With ``h > 0`` hops the
    ``X-Forwarded-For`` entry appended by the outermost trusted proxy identifies
    the caller, so a deployment behind the shipped same-origin proxy does not
    collapse every client onto the proxy's address (one abusive caller must not
    rate-limit everyone).
    """

    def __init__(self, app: ASGIApp, *, trusted_proxy_hops: int) -> None:
        super().__init__(app)
        self._trusted_proxy_hops = trusted_proxy_hops
        self._warned_about_forwarding = False

    def _warn_once_about_an_undeclared_proxy(self) -> None:
        """Say, once, that a forwarding header arrived where no proxy was declared.

        ``trusted_proxy_hops`` defaults to ``0``, which is the only safe default —
        absent a trust declaration ``X-Forwarded-For`` is attacker-supplied. But the
        *consequence* of leaving it at zero behind a real proxy is invisible and
        severe: every caller resolves to the proxy's own address, so the rate limit
        and every other per-caller control become one shared bucket for the whole
        deployment. One visitor can then exhaust the allowance for everybody, and the
        symptom — intermittent 429s under perfectly ordinary load — does not point
        anywhere near this setting. A deployment that has met this reads it as a limit
        set too low and raises the limit, which removes the symptom and keeps the bug.

        The warning is evidence-based rather than advisory, which is what makes it
        worth having: it fires only when a request actually carried a forwarding
        header while no hops were declared — the app IS behind something and IS
        ignoring it — so a directly-exposed app never sees it. Once per process,
        because a header anyone may send must not become a log-flooding primitive.
        """
        if self._warned_about_forwarding:
            return
        self._warned_about_forwarding = True
        _logger.warning(
            "X-Forwarded-For arrived, but trusted_proxy_hops=0 and no TERP_EDGE_HOPS adds a "
            "hop, so the header is ignored and every caller is keyed on the direct peer: behind "
            "a proxy, the PROXY's address, making every per-caller control one shared bucket. "
            "Declare your own code's proxies, SecurityConfig(trusted_proxy_hops=1) for one "
            "such as a web unit's nginx. A deploy tool's own edge is never declared there: "
            "that tool sets TERP_EDGE_HOPS on the units behind it. If this app is directly "
            "exposed, the header was client-supplied and ignoring it is correct; this line "
            "will not repeat."
        )

    async def dispatch(self, request: Request, call_next: _CallNext) -> Response:
        resolved: str | None = None
        if self._trusted_proxy_hops > 0:
            resolved = _forwarded_client_ip(request, trusted_hops=self._trusted_proxy_hops)
        elif "X-Forwarded-For" in request.headers:
            self._warn_once_about_an_undeclared_proxy()
        if resolved is None:
            resolved = request.client.host if request.client is not None else "anonymous"
        request.state.client_ip = resolved
        return await call_next(request)


#: Where ``create_app`` mounts the health router (ADR 0024), which a throttle-store error
#: never refuses (ADR 0191).
_HEALTH_PREFIX = "/health"


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Reject a caller exceeding the configured request rate (HTTP 429).

    Counter state lives in the pluggable :class:`~terp.core.throttling.ThrottleStore`
    (default :class:`InMemoryThrottleStore`, per-process — the historical behaviour). A
    multi-instance deployment supplies a shared store so the limit is one global cap, not
    N× the instance count. A store error fails **closed**: the caller is rate-limited
    rather than silently waved through.

    With one exception, the health router (ADR 0191): while the store itself cannot
    answer, a request to ``/health`` is let through instead of refused as rate-limited.
    Refusing it would make liveness fail on a store outage (and an orchestrator restart a
    process that is fine), and would make readiness answer 429 where it exists to answer
    503 and name the store. While the store answers, ``/health`` is counted like any path.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        limit: int,
        window: int,
        overrides: Mapping[str, tuple[int, int]] | None = None,
        store: ThrottleStore | None = None,
    ) -> None:
        super().__init__(app)
        self._limits = _RateLimits(limit, window, overrides)
        self._store = store if store is not None else InMemoryThrottleStore()

    def _check(
        self, bucket: str, limit: int, window: int, key: str, *, health: bool = False
    ) -> tuple[bool, int, int]:
        """Register a hit; return ``(allowed, remaining, reset)``, fail-closed on error.

        The counter key carries the bucket, so a path family with its own declared
        limit gets its own tally rather than a second ceiling on a shared one. *health*
        marks a request to the health router, which a store error lets through.
        """
        try:
            count, reset = self._store.hit(f"rl:{bucket}:{key}", window)
        except Exception:
            return health, limit if health else 0, window
        if count > limit:
            return False, 0, reset
        return True, limit - count, reset

    async def dispatch(self, request: Request, call_next: _CallNext) -> Response:
        bucket, limit, window = self._limits.for_path(request.url.path)
        if limit <= 0:
            # An override may declare a path family unlimited. The production guardrail
            # refuses that config; a development app is allowed to mean it.
            return await call_next(request)
        path = request.url.path
        allowed, remaining, reset = self._check(
            bucket,
            limit,
            window,
            _rate_limit_key(request),
            health=path == _HEALTH_PREFIX or path.startswith(_HEALTH_PREFIX + "/"),
        )
        if not allowed:
            return JSONResponse(
                status_code=429,
                content=_envelope("rate_limited", "Too many requests; please retry later."),
                headers={
                    "Retry-After": str(reset),
                    "X-RateLimit-Limit": str(limit),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(reset),
                },
            )
        response = await call_next(request)
        # The headers name the limit that actually applied, not the global one: a
        # client that reads them to pace itself must be told about the bucket it is
        # in, or a scoped limit is invisible until it fires.
        response.headers["X-RateLimit-Limit"] = str(limit)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        response.headers["X-RateLimit-Reset"] = str(reset)
        return response


def _declared_length(scope: Scope) -> int | None:
    """The request's declared ``Content-Length`` as an int, or ``None`` if absent/malformed."""
    for key, value in scope.get("headers", []):
        if key == b"content-length":
            try:
                return int(value.decode("latin-1"))
            except ValueError:
                return None
    return None


async def _send_too_large(send: Send, max_bytes: int) -> None:
    await _send_json_error(
        send, 413, "request_too_large", f"Request body exceeds the {max_bytes}-byte limit."
    )


async def _send_json_error(
    send: Send,
    status: int,
    code: str,
    detail: str,
    *,
    extra_headers: tuple[tuple[bytes, bytes], ...] = (),
) -> None:
    """Send the uniform ``{code, detail, request_id}`` envelope from an ASGI middleware."""
    body = json.dumps(_envelope(code, detail)).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("latin-1")),
                *extra_headers,
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class _RequestSizeCaps:
    """The effective request-body cap for a path: a global cap plus per-mount overrides.

    *overrides* maps a path prefix (a module mount, e.g. ``/api/v1/files``) to its
    own cap (ADR 0067): a request whose path equals the prefix or lives under it
    is bounded by that cap instead of the global one — the longest matching prefix
    wins, and every unmatched path keeps the global cap (deny-by-default).

    Shared by the two middlewares that bound a body, so the documented per-mount
    allowance means the same thing to both. It used to live only on the size limiter,
    which is how the idempotency buffer came to enforce a second, fixed cap that no
    declaration could raise.
    """

    def __init__(self, max_bytes: int, overrides: Mapping[str, int] | None = None) -> None:
        self.max_bytes = max_bytes
        # Longest prefix first, so the most specific mount decides.
        self._overrides = tuple(
            sorted((overrides or {}).items(), key=lambda item: len(item[0]), reverse=True)
        )

    def for_path(self, path: str) -> int:
        """The effective byte cap for *path*: its longest override prefix, else the global cap."""
        for prefix, cap in self._overrides:
            if path == prefix or path.startswith(prefix + "/"):
                return cap
        return self.max_bytes


class RequestSizeLimitMiddleware:
    """Reject over-large request bodies before they tie up a worker.

    A declared ``Content-Length`` over the cap is refused up front with a clean
    413. A body with no declared length (chunked/streaming) is counted on the fly
    and cut off once it passes the cap, so an unbounded upload cannot exhaust the
    worker. The app then sees a client that went away, and whatever it answers, the
    client gets the same 413 (ADR 0251); only an answer already under way is left alone.

    A client that does go away halfway is no error of the app: it is written on the
    access line as a 499, whether the app let the disconnect out or ended without an
    answer.

    The cap for a given path comes from :class:`_RequestSizeCaps` — the global
    ``max_bytes`` unless a longer mount prefix declares its own (ADR 0067). For a mount in
    *after_guard* its own cap starts when the route's guard lets the caller through, and
    whatever reads the body before that has the global one (ADR 0251).
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        max_bytes: int,
        overrides: Mapping[str, int] | None = None,
        after_guard: Collection[str] = (),
    ) -> None:
        self.app = app
        self._caps = _RequestSizeCaps(max_bytes, overrides)
        self._before_guard = _RequestSizeCaps(
            max_bytes,
            {mount: cap for mount, cap in (overrides or {}).items() if mount not in after_guard},
        )

    def _cap_for(self, path: str) -> int:
        """The effective byte cap for *path*: its longest override prefix, else the global cap."""
        return self._caps.for_path(path)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        cap = self._cap_for(path)
        declared = _declared_length(scope)
        if declared is not None and declared > cap:
            await _send_too_large(send, cap)
            return

        limit = min(cap, self._before_guard.for_path(path))

        def allow_the_whole_cap() -> None:
            nonlocal limit
            limit = cap

        on_admitted(scope, allow_the_whole_cap)
        seen = 0
        passed: int | None = None  # the limit the body went over
        gone = answered = False

        async def counting_receive() -> Message:
            nonlocal seen, passed, gone
            if passed is None:
                message = await receive()
                seen += len(message.get("body", b"") or b"")
                if seen <= limit:
                    gone = message["type"] == "http.disconnect"
                    return message
                passed = limit
            return {"type": "http.disconnect"}

        async def send_unless_cut_off(message: Message) -> None:
            nonlocal answered
            if answered or passed is None:
                answered = True
                await send(message)

        try:
            await self.app(scope, counting_receive, send_unless_cut_off)
        except ClientDisconnect:
            if answered or not (passed or gone):
                raise
        if answered:
            return
        if passed is not None:
            await _send_too_large(send, passed)
        elif gone:
            await _send_json_error(
                send,
                CLIENT_CLOSED,
                "client_closed_request",
                "The client went away before it had sent the whole request.",
            )


class NonFiniteJsonMiddleware:
    """Refuse a JSON request body carrying a number that does not decode to a finite float.

    There are two ways a body gets one. It can spell ``NaN``, ``Infinity`` or
    ``-Infinity``, which JSON does not have (RFC 8259 §6) and Python's decoder accepts
    anyway. Or it can write a legal JSON number too large for a double — ``1e400`` — which
    the decoder reads as infinity without a constant ever appearing. Either way everything
    above the decoder takes the value: FastAPI hands the float to pydantic, a plain
    ``float`` field takes it, and a ``dict[str, Any]`` field carries it into the service
    untouched. Three things then go wrong:

    - A value that got in defeats the comparisons business logic is written with. Under
      IEEE 754 ``NaN > limit`` and ``NaN <= limit`` are both false, so a check that refuses
      "too large" waves it through.
    - The first place the value is encoded again, the response, refuses it — so a request
      the API accepted is answered with a 500.
    - A field that *does* reject it quotes the value back in the validation error, and
      FastAPI's renderer cannot encode that either: a 500 again, where the client was owed
      a 422 saying what was wrong.

    One refusal at the boundary closes all three for every field type, because it happens
    before anything is decoded for the route. The body is parsed strictly, and one that
    carries a non-finite number in either form is answered with a typed 422 saying which.
    The overflow is caught where the decoder turns each literal into a float, so no literal
    can reach a field without passing the check. The hook costs a Python call per fractional
    literal; decoding on the C path and then re-encoding with ``allow_nan=False`` to find an
    infinity was measured as the alternative and costs more. That is one parse per JSON body more than
    FastAPI's own; the size limiter outside this middleware already bounds the body, and the
    parse needs no prefilter to get wrong — a byte scan for ``NaN`` misses a UTF-16 body,
    which the decoder accepts all the same.

    Nothing else about the body is judged here. Malformed JSON is FastAPI's to report, in the
    shape it already reports it; a body that is not declared as JSON is not read at all; and
    a request whose client went away mid-body is handed on as it arrived.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not _declares_json(scope):
            await self.app(scope, receive, send)
            return
        buffered: list[Message] = []
        body = bytearray()
        complete = False
        while not complete:
            message = await receive()
            buffered.append(message)
            if message["type"] != "http.request":
                break
            body.extend(message.get("body", b"") or b"")
            complete = not message.get("more_body", False)
        found = _non_finite_number(bytes(body)) if complete else None
        if found is not None:
            await _send_json_error(
                send,
                422,
                "non_finite_number",
                f"The request body contains {found}. "
                "Send a finite number, or null where there is no value.",
            )
            return
        await self.app(scope, _replay_receive(buffered, receive), send)


def _declares_json(scope: Scope) -> bool:
    """Whether the request declares a body FastAPI would decode as JSON.

    The same test FastAPI applies before it calls the decoder: an ``application`` media type
    whose subtype is ``json`` or ends in ``+json``. FastAPI's strict content-type default
    (which ``create_app`` keeps) decodes nothing else as JSON, so nothing else needs refusing.
    """
    for key, value in scope.get("headers", []):
        if key == b"content-type":
            media_type = value.decode("latin-1").split(";", 1)[0].strip().lower()
            main, _, subtype = media_type.partition("/")
            return main == "application" and (subtype == "json" or subtype.endswith("+json"))
    return False


class _NonFiniteNumber(Exception):
    """Raised from the strict parse at the first number that is not finite.

    Its message is the phrase the refusal's detail completes "The request body contains"
    with, so each of the two hooks says in its own words what it found.
    """


#: How much of an overflowing literal the refusal quotes back. The body cap bounds a
#: literal only at the size of the whole body, and a detail that echoes a megabyte of
#: digits helps nobody — the leading characters are what identify the value.
_QUOTED_LITERAL_MAX = 24


def _refuse_constant(constant: str) -> NoReturn:
    raise _NonFiniteNumber(f"{constant}, which is not a JSON number")


def _refuse_overflow(literal: str) -> float:
    """Decode *literal* as the decoder would, refusing one too large for a double.

    ``parse_float`` receives every number with a fraction or an exponent, as its source
    text, and nothing else can overflow: an integer literal decodes to an exact ``int``,
    which pydantic refuses for a ``float`` field rather than rounding it to infinity. So a
    number the decoder would have turned into ``inf`` or ``-inf`` passes through here or
    nowhere.
    """
    value = float(literal)
    if math.isinf(value):
        shown = (
            literal
            if len(literal) <= _QUOTED_LITERAL_MAX
            else f"{literal[:_QUOTED_LITERAL_MAX]}…"
        )
        raise _NonFiniteNumber(f"{shown}, a number too large to represent")
    return value


def _non_finite_number(body: bytes) -> str | None:
    """What *body* carries that is not a finite number, or ``None``.

    ``parse_constant`` is the decoder's hook for exactly ``NaN``, ``Infinity`` and
    ``-Infinity``, and ``parse_float`` sees every other number that could overflow. A body
    that fails to parse for any other reason — malformed, undecodable, nested past the
    recursion limit — is not this middleware's to answer, so it reports nothing and
    FastAPI answers as it always has.
    """
    try:
        json.loads(body, parse_constant=_refuse_constant, parse_float=_refuse_overflow)
    except _NonFiniteNumber as refused:
        return str(refused)
    except (ValueError, RecursionError):
        return None
    return None


class IdempotencyMiddleware:
    """Deduplicate client-retried unsafe requests carrying an ``Idempotency-Key``.

    A request without the header passes straight through — the control is inert until
    a client opts in. With the header, the first execution's response is stored in the
    pluggable :class:`~terp.core.idempotency.IdempotencyStore` and **replayed** to a
    retry of the same key (marked ``Idempotency-Replayed: true``), so a timed-out
    client can safely retry a POST without double-executing it. Concretely:

    - The store key is scoped to **every** credential the request presents — the
      ``Authorization`` header and the ``Cookie`` header, hashed together and never
      stored raw — so one caller can never replay, or probe, another caller's
      responses. Scoping on ``Authorization`` alone left a cookie-authenticated route
      (a refresh endpoint) sharing one key across callers; see ``_store_key``.
    - The request **fingerprint** (method + path + body digest) rides the entry; a key
      reused for a different request is refused with a typed 422 rather than answering
      with a response to a request that was never made.
    - Completed responses require the composed route authorization boundary and an
      explicit replay authorizer. A denied replay retains its completed record.
    - A concurrent duplicate (the key is still executing) gets a typed 409 with
      ``Retry-After``, never a second execution.
    - Only completed non-5xx responses are stored; a crash or a 5xx releases the key so
      the retry re-executes (at-least-once, matching the platform's jobs contract).
    - The store failing on claim is **fail closed** (typed 503): without the dedup
      guarantee the mutation is refused, never silently double-executable.

    The middleware sits innermost (inside the request-size cap, so buffering the body
    for fingerprinting is bounded). Being innermost also means the stored response
    carries only the application's own headers; request-scoped headers (request id,
    rate-limit counters, security headers) are re-added fresh by the outer stack on a
    replay.

    **The buffer follows the request-size cap rather than setting a second one.**
    *max_body_bytes* and *overrides* are the same pair the size limiter gets, resolved
    the same way (:class:`_RequestSizeCaps`), so a mount that declares
    ``max_request_bytes`` raises this ceiling with it. It did not always: this cap was a
    constructor default of 1 MiB that the composition root never passed, so an endpoint
    whose declared allowance was larger accepted the body at the outer layer and then
    refused it here — the documented lever appeared to work and the request still failed.
    A body over the effective cap is refused with a typed 413 naming that cap, so an
    over-sized upload never buffers in memory. A mount whose allowance starts after the
    guard keeps the global cap here, since this buffer comes before the guard: the size
    limiter outside cuts the body off (ADR 0251).
    """

    _VALID_KEY = re.compile(r"^[A-Za-z0-9._~-]{1,128}$")

    def __init__(
        self,
        app: ASGIApp,
        *,
        store: IdempotencyStore,
        replay_ttl_seconds: int = 24 * 60 * 60,
        execution_ttl_seconds: int = 300,
        max_body_bytes: int = 1 * 1024 * 1024,
        overrides: Mapping[str, int] | None = None,
        max_stored_response_bytes: int = 256 * 1024,
        authorized_replay_routes: bool = False,
    ) -> None:
        self.app = app
        self._store = store
        self._replay_ttl = replay_ttl_seconds
        self._execution_ttl = execution_ttl_seconds
        self._caps = _RequestSizeCaps(max_body_bytes, overrides)
        self._max_stored_response_bytes = max_stored_response_bytes
        self._authorized_replay_routes = authorized_replay_routes

    @staticmethod
    def _header(scope: Scope, name: bytes) -> bytes | None:
        for key, value in scope.get("headers", []):
            if key.lower() == name:
                return value
        return None

    def _store_key(self, scope: Scope, key: str) -> str:
        """The caller-scoped store key: hash(every credential + key), never the raw pieces.

        **Both** credential headers are folded in, and the second one is not decoration.
        Scoping on ``Authorization`` alone is correct only while every authenticated
        route is bearer-authenticated; a route that authenticates by **cookie** carries
        no ``Authorization`` header at all, so two different callers hashed to one key —
        and for a route with no body and no query (the refresh endpoint this framework
        ships is exactly that shape) the request fingerprint matched as well. The second
        caller to present a given ``Idempotency-Key`` was then served the first caller's
        stored response, which on that route is their access token.

        The whole ``Cookie`` header is used rather than a named session cookie, because
        this middleware is generic and cannot know which cookie an app authenticates by.
        The cost is that an unrelated cookie changing between a request and its retry
        moves the key, so the retry re-executes instead of replaying — the same
        at-least-once outcome the contract already gives a 5xx, and the safe direction
        to be wrong in.
        """
        digest = hashlib.sha256()
        digest.update(b"terp-idempotency-key\n")
        digest.update(self._header(scope, b"authorization") or b"")
        digest.update(b"\n")
        digest.update(self._header(scope, b"cookie") or b"")
        digest.update(b"\n")
        digest.update(key.encode("ascii"))
        return digest.hexdigest()

    @staticmethod
    def _fingerprint(scope: Scope, body: bytes) -> str:
        """Bind every header/target selector without losing duplicate value order.

        A custom authorizer may select its resource by ANY header. Checking today's
        resource B and replaying yesterday's result for A would bypass it, so tracing
        headers cannot be exempted because they usually carry no authority.
        """
        headers: dict[str, list[str]] = {}
        for name, value in scope.get("headers", []):
            headers.setdefault(name.decode("latin-1").lower(), []).append(value.decode("latin-1"))
        client = scope.get("client")
        selectors = {
            "method": scope["method"].upper(),
            "path": scope.get("path", ""),
            "query": scope.get("query_string", b"").hex(),
            "body": hashlib.sha256(body).hexdigest(),
            "headers": sorted(headers.items()),
            "scheme": scope.get("scheme"),
            "server": scope.get("server"),
            "root_path": scope.get("root_path", ""),
            "raw_path": scope.get("raw_path", b"").hex(),
            "client_host": client[0] if client else None,
        }
        return hashlib.sha256(
            json.dumps(selectors, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Only mutating methods are deduplicated; the rest are naturally idempotent.
        # Upper-cased for the same reason the authority path normalises: HTTP methods
        # are case-sensitive on the wire, so a lower-case "post" would otherwise skip
        # deduplication entirely and hash to a different key than the same retry sent
        # in upper case.
        if scope["type"] != "http" or scope["method"].upper() not in MUTATING_METHODS:
            await self.app(scope, receive, send)
            return
        raw_key = self._header(scope, b"idempotency-key")
        if raw_key is None:
            await self.app(scope, receive, send)
            return
        key = raw_key.decode("latin-1")
        if not self._VALID_KEY.fullmatch(key):
            await _send_json_error(
                send,
                400,
                "invalid_idempotency_key",
                "The Idempotency-Key header must be 1-128 characters of A-Za-z0-9._~-",
            )
            return

        # Buffer the (already size-capped) body to fingerprint the request before
        # claiming the key; the buffered messages are replayed to the app verbatim.
        # The cap is this path's effective request-size cap, so a mount that declares
        # a larger max_request_bytes is not refused here after passing the outer limit.
        cap = self._caps.for_path(scope.get("path", ""))
        buffered: list[Message] = []
        body = bytearray()
        while True:
            message = await receive()
            buffered.append(message)
            if message["type"] != "http.request":
                # No complete fingerprint or dedup claim exists. In particular, a
                # body-less endpoint must not execute merely because the client
                # disconnected before we could recognize its completed key.
                return
            body.extend(message.get("body", b"") or b"")
            if len(body) > cap:
                await _send_json_error(
                    send,
                    413,
                    "idempotency_body_too_large",
                    f"Idempotent processing buffers the request body; bodies over "
                    f"{cap} bytes cannot use an Idempotency-Key.",
                )
                return
            if not message.get("more_body", False):
                break

        store_key = self._store_key(scope, key)
        fingerprint = self._fingerprint(scope, bytes(body))
        try:
            outcome = self._store.begin(
                store_key, fingerprint, ttl_seconds=self._execution_ttl
            )
        except Exception:
            # Fail closed: without the dedup claim the mutation is refused — executing
            # anyway could double-apply the very request the client marked idempotent.
            await _send_json_error(
                send,
                503,
                "idempotency_unavailable",
                "The idempotency store is unavailable; the request was not executed. "
                "Retry with the same Idempotency-Key.",
                extra_headers=((b"retry-after", b"1"),),
            )
            return

        if outcome.state == "mismatch":
            await _send_json_error(
                send,
                422,
                "idempotency_key_mismatch",
                "This Idempotency-Key was already used for a different request "
                "(method, target, headers, or body); use a fresh key per distinct request.",
            )
            return
        if outcome.state == "in_flight":
            await _send_json_error(
                send,
                409,
                "idempotency_in_flight",
                "A request with this Idempotency-Key is still executing; retry shortly.",
                extra_headers=((b"retry-after", b"1"),),
            )
            return
        if outcome.state == "replay":
            stored = outcome.response
            assert stored is not None  # the port contract for "replay"
            if not self._authorized_replay_routes:
                await _send_json_error(
                    send, 409, "idempotency_replay_not_authorized",
                    "Replay requires the composed route authorization boundary.",
                )
                return
            token = replay_response.set(stored)
            try:
                # Authentication, policy and resource dependencies run again, under
                # a write prohibition. Only the prepared endpoint wrapper can return
                # the stored response; a denial never removes the completed key.
                with read_only_request(True):
                    await self.app(scope, _replay_receive(buffered, receive), send)
            finally:
                replay_response.reset(token)
            return

        lease = outcome.lease
        assert lease is not None  # the port contract for "started"
        status: int | None = None
        response_headers: tuple[tuple[str, str], ...] = ()
        chunks = bytearray()
        storable = True
        completed = False

        async def capturing_send(message: Message) -> None:
            nonlocal status, response_headers, storable, completed
            if message["type"] == "http.response.start":
                status = message["status"]
                response_headers = tuple(
                    (name.decode("latin-1"), value.decode("latin-1"))
                    for name, value in message.get("headers", [])
                )
            elif message["type"] == "http.response.body":
                if storable:
                    chunks.extend(message.get("body", b"") or b"")
                    if len(chunks) > self._max_stored_response_bytes:
                        storable = False
                        chunks.clear()
                if not message.get("more_body", False):
                    completed = True
            await send(message)

        try:
            await self.app(scope, _replay_receive(buffered, receive), capturing_send)
        except BaseException:
            self._store.release(store_key, lease)
            raise
        if completed and storable and status is not None and status < 500:
            self._store.complete(
                store_key,
                lease,
                StoredResponse(
                    status_code=status, headers=response_headers, body=bytes(chunks)
                ),
                ttl_seconds=self._replay_ttl,
            )
        else:
            # An incomplete, over-large, or 5xx response is never replayed: drop the
            # claim so the client's retry re-executes (at-least-once).
            self._store.release(store_key, lease)


def _replay_receive(buffered: list[Message], receive: Receive) -> Receive:
    """A receive channel that replays *buffered* messages, then delegates."""
    pending = list(buffered)

    async def replay() -> Message:
        if pending:
            return pending.pop(0)
        return await receive()

    return replay


def install_security_middleware(
    app: FastAPI,
    config: SecurityConfig,
    *,
    is_local: bool,
    throttle_store: ThrottleStore,
    idempotency_store: IdempotencyStore,
    request_size_overrides: Mapping[str, int] | None = None,
    request_sizes_after_guard: Collection[str] = (),
    rate_limit_overrides: Mapping[str, tuple[int, int]] | None = None,
) -> None:
    """Attach the full security stack to *app* from its central ``SecurityConfig``.

    Added innermost-first so the resulting outer→inner order is request-id, access-log,
    security-headers, CORS, client-ip, rate-limit, request-size-limit, idempotency,
    non-finite-json.
    The access log sits just inside request-id, so its one line per request carries the
    correlation id and sees every status the stack answers with, a refusal included.
    Request-id and the security headers wrap CORS so that even a CORS preflight
    (handled and short-circuited by the CORS middleware) still carries a correlation
    id and the security headers. The client-ip resolver always attaches (it feeds
    every per-caller control via ``terp.core.security.client_ip``) and wraps the rate
    limiter, whose key it supplies. CORS and the rate limiter attach only when
    configured. The rate
    limiter keeps its counter in *throttle_store* (shared across instances when the app
    supplies one; the default is per-process). The idempotency dedup sits innermost —
    inside the request-size cap (so its body fingerprinting is bounded) and inside the
    per-request headers (so a replayed response gets fresh ones) — keeping its state in
    *idempotency_store*. The non-finite-json refusal is innermost of all, nearest the
    decode it guards and, like the idempotency buffer, inside the size cap that bounds
    what it reads. *request_size_overrides* is the
    prefix→cap map the composition root derives from each mounted spec's declared
    ``max_request_bytes`` (ADR 0067); unmatched paths keep the global cap. **Both**
    body-bounding middlewares receive it: the idempotency buffer used to carry its own
    fixed 1 MiB default that nothing here passed, so a mount raising its declared
    allowance was still refused one layer in. *request_sizes_after_guard* names the
    mounts whose cap starts once the guard let the caller through (ADR 0251).
    """
    # One declared list, installed through one call. ``add_middleware`` wraps whatever is
    # already there, so the first entry ends up nearest the app and the last outermost;
    # the order above is this list read bottom to top. Each ``Middleware(...)`` checks its
    # options against the layer's own constructor, as a direct call would.
    stack = [
        Middleware(NonFiniteJsonMiddleware),
        Middleware(
            IdempotencyMiddleware,
            store=idempotency_store,
            authorized_replay_routes=True,
            max_body_bytes=config.max_request_bytes,
            overrides=request_size_overrides,
        ),
        Middleware(
            RequestSizeLimitMiddleware,
            max_bytes=config.max_request_bytes,
            overrides=request_size_overrides,
            after_guard=request_sizes_after_guard,
        ),
    ]
    if config.rate_limit.enabled:
        stack.append(
            Middleware(
                RateLimitMiddleware,
                limit=config.rate_limit.requests,
                window=config.rate_limit.window_seconds,
                # Already merged by the composition root: each mounted spec's declared
                # rate_limit, then SecurityConfig.rate_limit_overrides on top (ADR 0138).
                overrides=dict(rate_limit_overrides or {}),
                store=throttle_store,
            )
        )
    stack.append(Middleware(ClientIpMiddleware, trusted_proxy_hops=config.trusted_proxy_hops))
    if config.cors.enabled:
        stack.append(
            Middleware(
                CORSMiddleware,
                allow_origins=list(config.cors.allow_origins),
                allow_credentials=config.cors.allow_credentials,
                allow_methods=list(config.cors.allow_methods),
                allow_headers=list(config.cors.allow_headers),
                expose_headers=list(config.cors.expose_headers),
            )
        )
    stack.append(
        Middleware(SecurityHeadersMiddleware, headers=config.headers, include_hsts=not is_local)
    )
    stack.append(Middleware(AccessLogMiddleware))
    stack.append(Middleware(RequestIdMiddleware, header_name=config.request_id_header))
    for layer in stack:
        app.add_middleware(layer.cls, *layer.args, **layer.kwargs)

__all__ = [
    "ClientIpMiddleware",
    "IdempotencyMiddleware",
    "NonFiniteJsonMiddleware",
    "RateLimitMiddleware",
    "RequestIdMiddleware",
    "RequestSizeLimitMiddleware",
    "SecurityHeadersMiddleware",
    "install_security_middleware",
]
