"""The line a request waits in before it may check or set a password (ADR 0250).

``hashing.py`` lets a few Argon2 runs go at once and makes every other caller wait. On its own
that would trade one failure for another: a sign-in reads the account first, so it would wait
there with a database connection and a worker thread in hand, and a rush would leave none for
anybody else. So a request that is going to need a run waits here instead, on the event loop,
before its session is opened. Meanwhile it holds nothing but its place.

The line has two bounds. When it is full, or a request has waited as long as one may, the answer
is a 503 that says when to come back, and never a request that hangs.

It is the process's own, as the limit in ``hashing.py`` is: a second worker process has another.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import asynccontextmanager, suppress
from threading import Lock
from typing import Any, TypeVar

from fastapi import Request, Response
from fastapi.routing import APIRoute
from starlette.requests import ClientDisconnect

from terp.core import AppError, settings

_Endpoint = TypeVar("_Endpoint", bound=Callable[..., object])

#: How long one may wait, in seconds. On half a CPU the last of 25 people who sign in at the same
#: moment is served within about 15, and a proxy in front of an app commonly gives up after 60.
_LONGEST_WAIT = 30

#: How many requests may wait. This bounds the memory of a full line and not the wait: half a CPU
#: serves about 60 of them in that time, and a larger server some hundreds.
_PLACES = 512

#: The largest body a module with these routes takes. A request keeps its body while it waits.
MAX_BODY_BYTES = 64 * 1024


class PasswordChecksBusyError(AppError):
    """503 — the line is full, or this request has waited as long as one may."""

    status_code = 503
    code = "password_checks_busy"
    default_message = "Too many passwords are being checked at the moment. Wait a moment and try again."
    #: By then everyone who was in the line has been served or refused.
    retry_after = _LONGEST_WAIT


class _Line:
    """Who has a turn and who waits for one, over every thread and event loop of the process.

    A place is a future of the event loop its request runs on. Whose turn it is, is decided under
    the lock; the event loop only hears of it afterwards. So a request that is cancelled in
    between still passes on the turn it was given.
    """

    def __init__(self, turns: int, *, places: int = _PLACES, longest_wait: float = _LONGEST_WAIT) -> None:
        self._turns = turns
        self._places = places
        self._longest_wait = longest_wait
        self._lock = Lock()
        self._having: set[asyncio.Future[None]] = set()
        self._waiting: deque[asyncio.Future[None]] = deque()

    @asynccontextmanager
    async def turn(self, request: Request) -> AsyncIterator[bool]:
        """Wait in line for a turn and hold it. ``False`` when the client left before it came."""
        place = self._join()
        try:
            yield place.done() or await self._comes(place, request)
        finally:
            self._leave(place)

    def _join(self) -> asyncio.Future[None]:
        place = asyncio.get_running_loop().create_future()
        with self._lock:
            if len(self._having) < self._turns:
                self._having.add(place)
                place.set_result(None)
            elif len(self._waiting) < self._places:
                self._waiting.append(place)
            else:
                raise PasswordChecksBusyError(log_context={"waiting": len(self._waiting)})
        return place

    async def _comes(self, place: asyncio.Future[None], request: Request) -> bool:
        # The server cancels nothing when a client leaves: a password would be checked for nobody.
        left = asyncio.ensure_future(_left(request))
        try:
            await asyncio.wait({place, left}, timeout=self._longest_wait, return_when=asyncio.FIRST_COMPLETED)
        finally:
            left.cancel()
        if not place.done() and not left.done():
            raise PasswordChecksBusyError(log_context={"waited_seconds": self._longest_wait})
        return place.done()

    def _leave(self, place: asyncio.Future[None]) -> None:
        """Give up *place*, waiting or not, and any free turn to whoever has waited longest."""
        with self._lock:
            self._having.discard(place)
            if place in self._waiting:
                self._waiting.remove(place)
            while self._waiting and len(self._having) < self._turns:
                following = self._waiting.popleft()
                try:
                    following.get_loop().call_soon_threadsafe(following.set_result, None)
                except RuntimeError:  # its event loop has closed: nobody is waiting there any more
                    continue
                self._having.add(following)


async def _left(request: Request) -> None:
    """Return when the client has left, and at nothing else.

    The request has been read, so that is the one thing still to be heard. An app's own
    middleware may say something else though: the body again, or an error. It is not asked again
    then, for it may never wait, and the event loop would come to nothing else.
    """
    with suppress(Exception):
        if (await request.receive())["type"] == "http.disconnect":
            return
    await asyncio.Event().wait()


_line = _Line(settings.PASSWORD_HASH_CONCURRENCY)

_TAKES_A_TURN = "__terp_takes_a_turn__"


def takes_a_turn(endpoint: _Endpoint) -> _Endpoint:
    """Mark an endpoint that checks or sets a password. Its router is one of :class:`PasswordRoute`."""
    setattr(endpoint, _TAKES_A_TURN, True)
    return endpoint


class PasswordRoute(APIRoute):
    """The route class of a router that has endpoints marked :func:`takes_a_turn`.

    It wraps the whole of FastAPI's handler, because a dependency of the route would wait too
    late. The composition root puts its own dependencies first, and for a caller who sends a token
    the guard has read the database by then, and kept the connection.
    """

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handle = super().get_route_handler()
        if not getattr(self.endpoint, _TAKES_A_TURN, False):
            return handle

        async def in_turn(request: Request) -> Response:
            try:
                await request.body()  # first, so that a caller who sends slowly holds no turn
            except ClientDisconnect:
                # No body, so no password to check, and FastAPI has its own answer. It would read
                # the body again to find out, and a server need not repeat itself, so it is given
                # a request with nothing to read.
                return await handle(Request(request.scope))
            async with _line.turn(request) as came:
                # 499 is what the access log writes for a client that has gone.
                return await handle(request) if came else Response(status_code=499)

        return in_turn


__all__ = ["MAX_BODY_BYTES", "PasswordChecksBusyError", "PasswordRoute", "takes_a_turn"]
