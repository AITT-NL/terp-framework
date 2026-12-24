"""The limit on a request body: where it comes from, and the middleware that holds it.

The app's general limit is ``SecurityConfig.max_request_bytes``. A module declares its own for
its mount and the composition root can retune that for a deployment (ADR 0067), and a module
can have it start once the guard let the caller through (ADR 0251). There is no second limit:
the web server of the production profile passes a body of any size on. The uploads to such a
module take turns for its guard.

The error body a middleware answers with is defined here, below the middlewares that send it.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from typing import Final

from anyio import Semaphore
from anyio.lowlevel import RunVar
from starlette.requests import ClientDisconnect
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from terp.core._boot_refusals import BootError
from terp.core._request_log import CLIENT_CLOSED
from terp.core.errors import ErrorDetail
from terp.core.logging import request_id_ctx
from terp.core.module_spec import ModuleSpec
from terp.core.request_authorization import on_admitted

#: How many uploads are with a guard at one time, in an API process (ADR 0251). Each holds a
#: shared thread and a database connection there, for some milliseconds. Five is a third of the
#: 15 connections a process has by default, so many files that are sent at once leave the rest
#: to other requests.
_GUARD_TURNS: Final = 5

# The turns belong to the event loop, and an API process has one.
_guard_turns: Final[RunVar[Semaphore]] = RunVar("terp_guard_turns")


def _turns_for_the_guard() -> Semaphore:
    """The turns that uploads take for the guard, first come first served."""
    turns = _guard_turns.get(None)
    if turns is None:
        turns = Semaphore(_GUARD_TURNS)
        _guard_turns.set(turns)
    return turns


def _request_size_override_map(
    specs: Sequence[ModuleSpec], explicit: Mapping[str, int] | None
) -> dict[str, int]:
    """The mount-prefix→byte-cap map for the request-size middleware (ADR 0067).

    Each **mounted** spec's declared ``max_request_bytes`` contributes its own
    ``/api/v1/<name>`` prefix (a router-less spec is skipped — an unrouted prefix
    must never accept a bigger body). *explicit* is the composition root's
    per-deployment retuning, keyed by **module name** so a typo cannot silently
    create an unrouted allowance: an unknown name or a non-positive cap raises
    :class:`BootError` (fail closed), and an explicit entry wins over the spec's
    declared default — the same root-overrides-package precedence as every other
    composition seam.
    """
    overrides: dict[str, int] = {}
    routed = {spec.name for spec in specs if spec.router is not None}
    for spec in specs:
        if spec.max_request_bytes is not None and spec.router is not None:
            overrides[f"/api/v1/{spec.name}"] = spec.max_request_bytes
    for name, cap in (explicit or {}).items():
        if name not in routed:
            raise BootError(
                f"request_size_overrides names {name!r}, which is not a mounted "
                "module/capability; overrides are keyed by module name"
            )
        if cap <= 0:
            raise BootError(
                f"request_size_overrides[{name!r}] must be a positive byte count, got {cap!r}"
            )
        overrides[f"/api/v1/{name}"] = cap
    return overrides


def _mounts_after_guard(specs: Sequence[ModuleSpec]) -> list[str]:
    """The mounts whose own cap starts once their guard let the caller through (ADR 0251)."""
    return [f"/api/v1/{spec.name}" for spec in specs if spec.large_body_after_guard]


def _is_under(path: str, mounts: Collection[str]) -> bool:
    return any(path == mount or path.startswith(mount + "/") for mount in mounts)


def _envelope(code: str, detail: str) -> dict[str, str]:
    """A middleware-level error body matching the app's ``{code, detail, request_id}``."""
    return {"code": code, "detail": detail, "request_id": request_id_ctx.get() or "-"}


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
    details: Sequence[ErrorDetail] = (),
    extra_headers: tuple[tuple[bytes, bytes], ...] = (),
) -> None:
    """Send the uniform ``{code, detail, request_id}`` envelope from an ASGI middleware."""
    envelope: dict[str, object] = {**_envelope(code, detail)}
    if details:
        envelope["details"] = [reason.as_dict() for reason in details]
    body = json.dumps(envelope).encode("utf-8")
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
    A route that takes no body does not notice, so the guard ends the request before it:
    a client that reads the 413 may send it again.

    A client that does go away halfway is no error of the app: it is written on the
    access line as a 499, whether the app let the disconnect out or ended without an
    answer.

    The cap for a given path comes from :class:`_RequestSizeCaps` — the global
    ``max_bytes`` unless a longer mount prefix declares its own (ADR 0067). For a mount in
    *after_guard* its own cap starts when the route's guard lets the caller through, and
    whatever reads the body before that has the global one (ADR 0251).

    Requests that bring a body to such a mount take turns for its guard, since the body comes
    after it: many uploads that start together all want the guard at once. A turn ends when the
    app first asks for the body. An upload has given its database connection back by then, so
    a client that is slow to send never keeps one.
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
        self._after_guard = tuple(after_guard)
        self._caps = _RequestSizeCaps(max_bytes, overrides)
        self._before_guard = _RequestSizeCaps(
            max_bytes,
            {mount: cap for mount, cap in (overrides or {}).items() if mount not in after_guard},
        )

    def _cap_for(self, path: str) -> int:
        """The effective byte cap for *path*: its longest override prefix, else the global cap."""
        return self._caps.for_path(path)

    def _takes_a_turn(self, scope: Scope, path: str, declared: int | None) -> bool:
        """Whether the request brings a body to a mount whose cap starts after its guard."""
        if not _is_under(path, self._after_guard):
            return False
        headers = scope.get("headers", [])
        return bool(declared) or any(name == b"transfer-encoding" for name, _ in headers)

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
            if passed is not None:
                raise ClientDisconnect  # cut off before the guard ran, so the route does not
            limit = cap

        on_admitted(scope, allow_the_whole_cap)
        turn = _turns_for_the_guard() if self._takes_a_turn(scope, path, declared) else None
        seen = 0
        passed: int | None = None  # the limit the body went over
        gone = answered = False

        def give_the_turn_back() -> None:
            nonlocal turn
            if turn is not None:
                turn.release()
                turn = None

        async def counting_receive() -> Message:
            nonlocal seen, passed, gone
            give_the_turn_back()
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

        if turn is not None:
            await turn.acquire()
        try:
            await self.app(scope, counting_receive, send_unless_cut_off)
        except ClientDisconnect:
            if answered or not (passed or gone):
                raise
        finally:
            give_the_turn_back()
        if answered:
            return
        if passed is not None:
            await _send_too_large(send, passed)
        elif gone:  # nobody reads this answer; it is the status on the access line
            await Response(status_code=CLIENT_CLOSED)(scope, receive, send)
