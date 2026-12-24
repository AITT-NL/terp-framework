"""The limit on how often one caller may ask, and the middleware that holds it.

The app's general limit is ``SecurityConfig.rate_limit``. A path family can have its own beside
it, with a counter of its own (ADR 0115). The counters live in the app's
:class:`~terp.core.throttling.ThrottleStore`, which several instances may share (ADR 0036).

How a middleware changes the headers of an answer is defined here too, below the middlewares
that do it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from terp.core._request_size import _envelope
from terp.core.security import client_ip
from terp.core.throttling import InMemoryThrottleStore, ThrottleStore


def _on_start(send: Send, change: Callable[[MutableHeaders], None]) -> Send:
    """*send*, with *change* applied to the headers of the answer when it starts.

    Everything else passes as it comes: a part of the body goes out before the next is made,
    and an answer that breaks off stays without an end, so the server cuts the connection.
    """

    async def changed(message: Message) -> None:
        if message["type"] == "http.response.start":
            change(MutableHeaders(scope=message))
        await send(message)

    return changed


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


#: Where ``create_app`` mounts the health router (ADR 0024), which a throttle-store error
#: never refuses (ADR 0191).
_HEALTH_PREFIX = "/health"


class RateLimitMiddleware:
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
        self.app = app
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

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        bucket, limit, window = self._limits.for_path(request.url.path)
        if limit <= 0:
            # An override may declare a path family unlimited. The production guardrail
            # refuses that config; a development app is allowed to mean it.
            await self.app(scope, receive, send)
            return
        path = request.url.path
        allowed, remaining, reset = self._check(
            bucket,
            limit,
            window,
            _rate_limit_key(request),
            health=path == _HEALTH_PREFIX or path.startswith(_HEALTH_PREFIX + "/"),
        )
        if not allowed:
            refusal = JSONResponse(
                status_code=429,
                content=_envelope("rate_limited", "Too many requests; please retry later."),
                headers={
                    "Retry-After": str(reset),
                    "X-RateLimit-Limit": str(limit),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(reset),
                },
            )
            await refusal(scope, receive, send)
            return

        # The headers name the limit that actually applied, not the global one: a
        # client that reads them to pace itself must be told about the bucket it is
        # in, or a scoped limit is invisible until it fires.
        def name_the_limit(headers: MutableHeaders) -> None:
            headers["X-RateLimit-Limit"] = str(limit)
            headers["X-RateLimit-Remaining"] = str(remaining)
            headers["X-RateLimit-Reset"] = str(reset)

        await self.app(scope, receive, _on_start(send, name_the_limit))
