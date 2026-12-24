"""A request that waits on a connection behind another one starts as if it came alone.

A client may write its next request before the answer to the last one is in. The server keeps it
and starts it when that answer is complete, from inside the call that sent the last part. Python
gives the new request a copy of every context variable that is set at that moment: the caller, the
tenant, the stored answer of a repeated request, and what an app keeps in variables of its own. None
of that belongs to the new request.

The requests go to a real server, once with each of its two HTTP parsers, because the server is what
starts the second one. No list of variables stands here: a request that waited has to see the names
and the values that the same request sees on a connection of its own.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import re
import socket
from collections.abc import AsyncIterator

import pytest
from fastapi import APIRouter, FastAPI, Request
from starlette.responses import PlainTextResponse, Response, StreamingResponse
from starlette.types import Send

from terp.core import (
    ControlPlane,
    ModuleSpec,
    Policy,
    RateLimit,
    SecurityConfig,
    create_app,
    get_request_id,
    idempotent_replay,
)
from terp.core._internal.middleware import RequestIdMiddleware

from .test_request_layers import Caller, _anybody, _app, _served

_PROBE = "/api/v1/probe"

#: A variable of the app's own, which nothing sets back.
_mine: contextvars.ContextVar[str] = contextvars.ContextVar("a_variable_of_the_app")


def _variables() -> dict[str, str]:
    """Every variable that is set here, by name. An object is known by its kind, not its address."""
    return {
        variable.name: re.sub(r"0x[0-9a-f]+", "0x", repr(value))
        for variable, value in contextvars.copy_context().items()
    }


@pytest.fixture
def paid() -> list[int]:
    """The payments that were carried out."""
    return []


@pytest.fixture
def seen() -> list[dict[str, str]]:
    """The variables each request for them saw."""
    return []


@pytest.fixture
def app(paid: list[int], seen: list[dict[str, str]]) -> FastAPI:
    router = APIRouter()

    async def authorized() -> None:
        _mine.set("of a repeated request")

    @router.get("/variables")
    @_anybody
    async def variables() -> Response:
        seen.append(_variables())
        return PlainTextResponse("seen")

    @router.get("/plain")
    @_anybody
    async def plain() -> Response:
        _mine.set("of a plain request")
        return PlainTextResponse("ok")

    @router.get("/often")
    @_anybody
    async def often() -> Response:
        return PlainTextResponse("ok")

    @router.get("/stream")
    @_anybody
    async def stream() -> Response:
        async def parts() -> AsyncIterator[bytes]:
            _mine.set("of a stream")
            yield b"one,"
            yield b"two"

        return StreamingResponse(parts())

    @router.get("/boom")
    @_anybody
    async def boom() -> Response:
        _mine.set("of a request that failed")
        raise RuntimeError("a bug of the app")

    @router.post("/upload")
    @_anybody
    async def upload(request: Request) -> Response:
        _mine.set("of an upload")
        return PlainTextResponse(str(len(await request.body())))

    @router.post("/orders")
    @_anybody
    @idempotent_replay(authorize=authorized)
    async def orders() -> dict[str, str]:
        return {"what": "an order"}

    @router.post("/payments")
    @_anybody
    @idempotent_replay(authorize=authorized)
    async def payments(payload: dict[str, int]) -> dict[str, int]:
        paid.append(payload["amount"])
        return {"paid": payload["amount"]}

    return create_app(
        [ModuleSpec(name="probe", router=router, policy=Policy.default())],
        control_plane=ControlPlane(
            security=SecurityConfig(
                rate_limit_overrides={f"{_PROBE}/often": RateLimit(requests=1, window_seconds=600)}
            )
        ),
    )


def _request(method: str, path: str, *headers: str, body: bytes = b"") -> bytes:
    lines = [f"{method} {_PROBE}/{path} HTTP/1.1", "Host: testserver", f"Content-Length: {len(body)}", *headers]
    return "\r\n".join([*lines, "", ""]).encode() + body


def _put(port: int, *requests: bytes) -> bytes:
    """All that comes back when *requests* are written at once. The last one asks for the end."""
    with contextlib.closing(socket.create_connection(("127.0.0.1", port), timeout=30)) as client:
        client.sendall(b"".join(requests))
        return b"".join(iter(lambda: client.recv(65536), b""))


_ORDER = _request("POST", "orders", "Idempotency-Key: order-1")

#: What goes first on the connection, and how its answer begins.
FIRST: dict[str, tuple[bytes, bytes]] = {
    "an-ordinary-answer": (_request("GET", "plain"), b"HTTP/1.1 200 "),
    "a-repeated-request": (_ORDER, b"HTTP/1.1 200 "),
    "a-refusal": (_request("GET", "often"), b"HTTP/1.1 429 "),
    "a-stream": (_request("GET", "stream"), b"HTTP/1.1 200 "),
    "an-unexpected-error": (_request("GET", "boom"), b"HTTP/1.1 500 "),
    "an-upload-in-many-pieces": (_request("POST", "upload", body=b"x" * 400_000), b"HTTP/1.1 200 "),
}


@pytest.mark.parametrize("parser", ["httptools", "h11"])
@pytest.mark.parametrize("first", FIRST)
def test_a_request_that_waited_sees_the_variables_it_sees_alone(
    first: str, parser: str, app: FastAPI, seen: list[dict[str, str]]
) -> None:
    """Behind an unexpected error too, although the server then cuts the connection before the
    answer is out: the request is carried out all the same."""
    asked = _request("GET", "variables", "X-Request-ID: second", "Connection: close")
    before, status = FIRST[first]
    with _served(app, http=parser) as port:
        _put(port, _ORDER, _request("GET", "often", "Connection: close"))
        _put(port, asked)
        answers = _put(port, before, asked)
    assert answers.startswith(status), answers[:200]
    assert (b"idempotency-replayed: true" in answers.lower()) is (first == "a-repeated-request")
    assert len(seen) == 2, "the request that waited was not carried out"
    alone, behind = seen
    assert alone["terp_request_id"] == "'second'" and _mine.name not in alone
    assert behind == alone


@pytest.mark.parametrize("parser", ["httptools", "h11"])
def test_a_request_behind_a_repeated_one_is_carried_out(
    parser: str, app: FastAPI, paid: list[int]
) -> None:
    pay = _request(
        "POST", "payments", "Content-Type: application/json", "Connection: close", body=b'{"amount": 2}'
    )
    with _served(app, http=parser) as port:
        _put(port, _ORDER, _request("GET", "plain", "Connection: close"))
        answers = _put(port, _ORDER, pay)
    assert b"idempotency-replayed: true" in answers.lower()
    assert paid == [2]
    assert answers.endswith(b'\r\n\r\n{"paid":2}')


# --------------------------------------------------------------------------- #
# What a request that was started inside another one still passes on
# --------------------------------------------------------------------------- #
def _inside_another_request() -> contextvars.Context:
    """The context a request leaves to whatever is started while its answer goes out."""
    kept: list[contextvars.Context] = []

    router = APIRouter()

    @router.get("/first")
    @_anybody
    async def first() -> Response:
        _mine.set("of the first")
        kept.append(contextvars.copy_context())
        return PlainTextResponse("ok")

    asyncio.run(Caller(f"{_PROBE}/first").asks(_app(router)))
    return kept[0]


def test_an_error_of_a_request_that_waited_reaches_the_server() -> None:
    router = APIRouter()

    @router.get("/boom")
    @_anybody
    async def boom() -> Response:
        raise RuntimeError("a bug of the app")

    async def main(context: contextvars.Context) -> Caller:
        return await asyncio.create_task(Caller(f"{_PROBE}/boom").asks(_app(router)), context=context)

    got = asyncio.run(main(_inside_another_request()))
    assert isinstance(got.raised, RuntimeError)
    assert got.status == 500


def test_a_server_that_stops_ends_a_request_that_waited() -> None:
    router, seen = APIRouter(), []

    async def main(context: contextvars.Context) -> None:
        started = asyncio.Event()

        @router.get("/long")
        @_anybody
        async def long() -> Response:
            started.set()
            try:
                await asyncio.sleep(30)
            finally:
                seen.append("stopped")
            return PlainTextResponse("ok")

        asked = asyncio.create_task(Caller(f"{_PROBE}/long").asks(_app(router)), context=context)
        await asyncio.wait_for(started.wait(), 10)
        asked.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await asked
        assert asked.cancelled() and seen == ["stopped"]

    asyncio.run(main(_inside_another_request()))


@pytest.mark.parametrize("kind", ["http", "websocket", "lifespan"])
def test_whatever_is_started_inside_a_request_begins_with_an_empty_context(kind: str) -> None:
    seen: list[tuple[str | None, bool]] = []

    async def app(_scope: object, _receive: object, send: Send) -> None:
        seen.append((get_request_id(), _mine in contextvars.copy_context()))
        await PlainTextResponse("ok")(caller.scope, caller._receive, send)

    layer = RequestIdMiddleware(app, header_name="X-Request-ID")
    caller = Caller("/", headers={"x-request-id": "second"})
    scope = {**caller.scope, "type": kind}

    async def main(context: contextvars.Context) -> None:
        await asyncio.create_task(layer(scope, caller._receive, caller._send), context=context)

    asyncio.run(main(_inside_another_request()))
    assert seen == [("second" if kind == "http" else None, False)]
