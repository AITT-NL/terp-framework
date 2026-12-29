"""One request to a composed app, inside this process, for ``backend-reads`` (ADR 0257).

:func:`ask` hands the app a request as a server hands it, with a limit on its time, and says what
came of it: the answer, the error behind it, and the hosts the app tried to reach on the way.
Nothing the app calls is reached: :func:`refuse_connections` is an audit hook that refuses each
connection, and :func:`refuse_databases` refuses every database engine but SQLite's.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import json
import logging
import sys
import uuid
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from types import TracebackType
from typing import Any

from fastapi import FastAPI

#: How long an answer that has begun may go on. An event stream never ends, and an export may take
#: minutes: both have opened by then, and this check hangs up.
_BEGUN_SECONDS = 1.0

#: How much of an answer is kept. A row's id is in the first of it; an export can be endless.
_KEPT_BYTES = 1_000_000

#: The audit events that reach outside the process, and which argument holds the address.
_OUTWARD = {
    "socket.connect": 1,
    "socket.sendto": 1,
    "socket.sendmsg": 1,
    "socket.getaddrinfo": 0,
    "socket.gethostbyname": 0,
    "socket.gethostbyaddr": 0,
    "socket.getnameinfo": 0,
}


# Overlapping requests can have identical fields. Removing one from _open_answers
# must match its own record even when the requests finish in reverse order.
@dataclass(eq=False)
class Answer:
    """What one request came to: an HTTP answer, an error, or neither within the time."""

    status: int | None = None
    body: bytes = b""
    #: The exception no handler took. Starlette raises it again after it has answered.
    unhandled: BaseException | None = None
    #: The typed error behind a refusal, which the answer itself no longer shows.
    refusal: BaseException | None = None
    #: Where that error was raised, kept because it loses its traceback once it is answered.
    refused_at: TracebackType | None = None
    hosts: list[str] = field(default_factory=list)


_answering: contextvars.ContextVar[Answer] = contextvars.ContextVar("terp_backend_reads_answer")

#: The answers now in the making. A thread that a loop or an app starts carries no context, so
#: what it does is held against each of them.
_open_answers: list[Answer] = []


def _witnesses() -> list[Answer]:
    answer = _answering.get(None)
    return list(_open_answers) if answer is None else [answer]


def _refuse(host: str) -> None:
    for answer in _witnesses():
        answer.hosts.append(host)
    raise ConnectionRefusedError(f"terp verify opens no connection while it opens the app's reads: {host}")


def refuse_connections(event: str, args: tuple[Any, ...]) -> None:
    """The audit hook: refuse whatever leaves this process, and remember where it was going."""
    place = _OUTWARD.get(event)
    if place is None or args[place] is None:
        return
    address = args[place]
    if event == "socket.getaddrinfo" and args[1] is not None:
        address = (address, args[1])
    parts = address[:2] if isinstance(address, tuple) else (address,)
    _refuse(":".join(part.decode(errors="replace") if isinstance(part, bytes) else str(part) for part in parts))


def refuse_databases() -> None:
    """Refuse every engine but SQLite's: libpq, for one, connects without Python's sockets."""
    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    def refuse(dialect: Any, _record: Any, _args: Any, options: Mapping[str, Any]) -> None:
        if dialect.name != "sqlite":
            _refuse(str(options.get("host") or dialect.name))

    event.listen(Engine, "do_connect", refuse)


class RefusalWitness(logging.Handler):
    """Notes the typed error behind each refusal, from the one record the app's envelope writes.

    The record is written inside the handler, where the error is the one being handled.
    """

    def emit(self, _record: logging.LogRecord) -> None:
        error = sys.exception()
        for answer in _witnesses():
            answer.refusal, answer.refused_at = error, getattr(error, "__traceback__", None)


@contextlib.contextmanager
def outside_requests() -> Iterator[Answer]:
    """An answer that stands for no request: it holds what the app calls while it is composed."""
    answer = Answer()
    _open_answers.append(answer)
    try:
        yield answer
    finally:
        _open_answers.remove(answer)


@contextlib.contextmanager
def witnessed() -> Iterator[Answer]:
    """An answer that stands for the request this task serves: what it calls, and why it refuses."""
    with outside_requests() as answer:
        before = _answering.set(answer)
        try:
            yield answer
        finally:
            _answering.reset(before)


def caller(turn: int) -> tuple[str, int]:
    """An address of its own for each request, so the app's limit per caller is never what answers."""
    return f"10.{turn >> 16 & 255}.{turn >> 8 & 255}.{turn & 255}", 1


async def ask(
    app: FastAPI, method: str, path: str, *, token: str | None, seconds: float, body: Any = None, turn: int = 0,
    keyed: bool = False,
) -> Answer:
    """One request, handed to the app as a server hands it, with a limit on its time. It has an
    idempotency key where it is *keyed*: some operations need one, and some refuse it."""
    answer = Answer()
    endless, gone = asyncio.Event(), asyncio.Event()
    begun: list[asyncio.TimerHandle] = []
    loop = asyncio.get_running_loop()
    headers = [(b"host", b"localhost"), (b"accept", b"*/*")]
    if token:
        headers.append((b"authorization", f"Bearer {token}".encode()))
    if method != "GET":
        headers.append((b"content-type", b"application/json"))
    if keyed:
        headers.append((b"idempotency-key", uuid.uuid4().hex.encode()))
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
        "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "",
        "headers": headers, "client": caller(turn), "server": ("localhost", 80),
    }
    request = [{"type": "http.request", "body": b"" if body is None else json.dumps(body).encode()}]

    async def receive() -> dict[str, Any]:
        if request:
            return request.pop()
        await gone.wait()
        return {"type": "http.disconnect"}

    async def send(message: Mapping[str, Any]) -> None:
        if message["type"] == "http.response.start":
            answer.status = message["status"]
            begun.append(loop.call_later(_BEGUN_SECONDS, endless.set))
            return
        if len(answer.body) < _KEPT_BYTES:
            answer.body += message.get("body", b"")
        if not message.get("more_body"):
            begun[0].cancel()  # complete; what the app still does behind it has the whole time
        await asyncio.sleep(0)  # an endless answer must not keep the loop to itself

    context = contextvars.copy_context()
    context.run(_answering.set, answer)
    _open_answers.append(answer)
    try:
        served = loop.create_task(app(scope, receive, send), context=context)
        hang_up = loop.create_task(endless.wait())
        await asyncio.wait({served, hang_up}, timeout=seconds, return_when=asyncio.FIRST_COMPLETED)
        hang_up.cancel()
        if served.done():
            answer.unhandled = None if served.cancelled() else served.exception()
        else:
            gone.set()
            await asyncio.wait({served}, timeout=1)
            served.cancel()
            await asyncio.wait({served}, timeout=1)
    finally:
        _open_answers.remove(answer)
    if answer.refusal is not None:
        answer.refusal.__traceback__ = answer.refused_at
    return answer


__all__ = [
    "Answer", "RefusalWitness", "ask", "caller", "outside_requests", "refuse_connections", "refuse_databases",
    "witnessed",
]
