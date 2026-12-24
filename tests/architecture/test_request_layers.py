"""What the layers around every request leave alone, and how an answer ends for the client.

``create_app`` puts a request id, an access line, the security headers, the client address and
the rate limit around every request. A route behind them answers a client that listens, one
that has gone, or one that reads half an answer, and each of the layers has to hand that on as
it is. The first part holds what a complete answer looks like: its status, its headers in their
order and its body. The rest is about an answer that is not over at once: one that breaks off,
one that is sent in parts, work that goes on after it, and a client that leaves.

A request is put to the app as a server does it, because ``TestClient`` raises the error of an
answer that broke off and has no client that leaves. The last four tests ask a real server.
"""

from __future__ import annotations

import asyncio
import contextlib
import http.client
import itertools
import logging
import os
import socket
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi import APIRouter, FastAPI, Request
from starlette.background import BackgroundTask
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import FileResponse, PlainTextResponse, Response, StreamingResponse

from terp.core import (
    ControlPlane,
    CorsPolicy,
    InMemoryIdempotencyStore,
    InMemoryThrottleStore,
    ModuleSpec,
    Policy,
    RateLimit,
    SecurityConfig,
    SecurityHeaders,
    create_app,
    get_request_id,
    route_policy,
)
from terp.core._internal.middleware import (
    ClientIpMiddleware,
    RateLimitMiddleware,
    RequestIdMiddleware,
    SecurityHeadersMiddleware,
)

from .test_structured_logs import captured

_PROBE = "/api/v1/probe"
_ORIGIN = "http://example.com"
_log = logging.getLogger("terp.probe")


class Caller:
    """One client of the app: what it sends, what it got, and whether it is still there."""

    def __init__(
        self,
        path: str,
        *,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        body: bytes = b"",
        on_part: Callable[[bytes], None] = lambda part: None,
        leaves_after: bytes | None = None,
    ) -> None:
        self.scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "root_path": "",
            "headers": [
                (name.encode(), value.encode())
                for name, value in {"host": "testserver", **(headers or {})}.items()
            ],
            "client": ("192.0.2.1", 1234),
            "server": ("testserver", 80),
            "state": {},
        }
        self.messages: list[dict[str, Any]] = []
        self.raised: Exception | None = None
        self._unread = [{"type": "http.request", "body": body, "more_body": False}]
        self._on_part, self._leaves_after = on_part, leaves_after
        self._gone = asyncio.Event()

    def leaves(self) -> None:
        self._gone.set()

    async def _receive(self) -> dict[str, Any]:
        if self._unread:
            return self._unread.pop()
        await self._gone.wait()
        return {"type": "http.disconnect"}

    async def _send(self, message: dict[str, Any]) -> None:
        self.messages.append(message)
        if message["type"] == "http.response.body" and message.get("body"):
            self._on_part(message["body"])
            if message["body"] == self._leaves_after:
                self.leaves()

    async def asks(self, app: Any) -> Caller:
        try:
            async with asyncio.timeout(10):
                await app(self.scope, self._receive, self._send)
        except Exception as escaped:
            self.raised = escaped
        return self

    @property
    def status(self) -> int:
        (start,) = [message for message in self.messages if message["type"] == "http.response.start"]
        return start["status"]

    @property
    def headers(self) -> list[tuple[str, str]]:
        (start,) = [message for message in self.messages if message["type"] == "http.response.start"]
        return [(name.decode(), value.decode()) for name, value in start["headers"]]

    @property
    def body(self) -> bytes:
        return b"".join(message.get("body", b"") for message in self.messages[1:])

    @property
    def was_told_it_is_over(self) -> bool:
        """Whether the answer got its proper end, which is all a client can go by."""
        return any(
            message["type"] == "http.response.body" and not message.get("more_body", False)
            for message in self.messages
        )


def _ask(app: Any, path: str, **request: Any) -> Caller:
    """One request, on an event loop of its own."""

    async def one() -> Caller:
        return await Caller(path, **request).asks(app)

    return asyncio.run(one())


#: A route that needs no account. The routes here are about the layers, not about the guard.
_anybody = route_policy(Policy.public_write(reason="a probe without accounts"))


def _app(router: APIRouter, *, requests: int = 100) -> FastAPI:
    """*router* behind every layer there is, with a rate limit whose clock stands still."""
    return create_app(
        [ModuleSpec(name="probe", router=router, policy=Policy.default())],
        control_plane=ControlPlane(
            security=SecurityConfig(
                cors=CorsPolicy.allow([_ORIGIN]),
                rate_limit=RateLimit(requests=requests, window_seconds=60),
                max_request_bytes=100,
            )
        ),
        throttle_store=InMemoryThrottleStore(clock=lambda: 0.0),
    )


def _events(lines: list[dict[str, Any]], *names: str) -> list[dict[str, Any]]:
    return [line for line in lines if line.get("event") in names]


# --------------------------------------------------------------------------- #
# A complete answer: its status, its headers in their order, and its body
# --------------------------------------------------------------------------- #
@pytest.fixture
def answers(tmp_path: Path) -> FastAPI:
    """One route for each kind of answer."""
    stored = tmp_path / "ten.txt"
    stored.write_bytes(b"0123456789")
    os.utime(stored, (0, 0))
    router = APIRouter()

    @router.get("/plain")
    @_anybody
    def plain() -> Response:
        return PlainTextResponse("ok")

    @router.post("/number")
    @_anybody
    def number(payload: dict[str, int]) -> Response:
        return PlainTextResponse(str(payload["a"]))

    @router.get("/me")
    def me() -> Response:
        return PlainTextResponse("somebody")

    @router.get("/file")
    @_anybody
    def file() -> Response:
        return FileResponse(stored)

    @router.get("/stream")
    @_anybody
    def stream() -> Response:
        return StreamingResponse(iter([b"one,", b"two"]), media_type="text/csv")

    @router.get("/own")
    @_anybody
    def own() -> Response:
        """A route that answers what the layers answer too."""
        chosen = {
            "X-Frame-Options": "SAMEORIGIN",
            "X-Request-ID": "of-the-route",
            "X-RateLimit-Limit": "7",
            "X-RateLimit-Remaining": "7",
            "X-RateLimit-Reset": "7",
            "Cache-Control": "max-age=60",
        }
        return PlainTextResponse("ok", headers=chosen)

    @router.get("/boom")
    @_anybody
    def boom() -> Response:
        raise RuntimeError("a bug of the app")

    return _app(router)


_JSON = {"content-type": "application/json"}

#: What each kind of answer is to a client that sent this: the status, the names of the headers
#: the app gave it, and how its body begins.
KINDS: dict[str, tuple[dict[str, Any], int, str, bytes]] = {
    "plain": ({"path": f"{_PROBE}/plain"}, 200, "content-length content-type", b"ok"),
    "stream": ({"path": f"{_PROBE}/stream"}, 200, "content-type", b"one,two"),
    "file": (
        {"path": f"{_PROBE}/file"},
        200,
        "content-type accept-ranges content-length last-modified etag",
        b"0123456789",
    ),
    "part-of-a-file": (
        {"path": f"{_PROBE}/file", "headers": {"range": "bytes=2-4"}},
        206,
        "content-type accept-ranges content-length last-modified etag content-range",
        b"234",
    ),
    "sign-in-asked": (
        {"path": f"{_PROBE}/me"},
        401,
        "content-length content-type",
        b'{"code":"authentication_required","detail":"Authentication is required.","request_id":"probe-1"}',
    ),
    "no-such-address": (
        {"path": "/api/v1/nowhere"},
        404,
        "content-length content-type",
        b'{"detail":"Not Found"}',
    ),
    "no-such-method": (
        {"path": f"{_PROBE}/plain", "method": "DELETE"},
        405,
        "allow content-length content-type",
        b'{"detail":"Method Not Allowed"}',
    ),
    "not-understood": (
        {"path": f"{_PROBE}/number", "method": "POST", "headers": _JSON, "body": b'{"a": "x"}'},
        422,
        "content-length content-type",
        b'{"detail":[{"type":"int_parsing","loc":["body","a"]',
    ),
    "not-a-number": (
        {"path": f"{_PROBE}/number", "method": "POST", "headers": _JSON, "body": b'{"a": NaN}'},
        422,
        "content-type content-length",
        b'{"code": "non_finite_number", "detail": "The request body contains NaN',
    ),
    "not-storable": (
        {"path": f"{_PROBE}/number", "method": "POST", "headers": _JSON, "body": b'{"\\u0000": 1}'},
        422,
        "content-type content-length",
        b'{"code": "value_not_storable", "detail": "This text holds a character that cannot be stored.',
    ),
    "too-large": (
        {"path": f"{_PROBE}/number", "method": "POST", "headers": {**_JSON, "content-length": "101"}},
        413,
        "content-type content-length",
        b'{"code": "request_too_large", "detail": "Request body exceeds the 100-byte limit."',
    ),
}

_PACE = [
    ("x-ratelimit-limit", "100"),
    ("x-ratelimit-remaining", "99"),
    ("x-ratelimit-reset", "60"),
]
_SECURITY = [
    (name.lower(), value) for name, value in SecurityHeaders().as_headers(include_hsts=False).items()
]
_ID = ("x-request-id", "probe-1")


def _checked(got: Caller, status: int, body: bytes) -> list[tuple[str, str]]:
    """The headers of *got*, once its status and its body are what they have to be."""
    assert (got.status, got.was_told_it_is_over) == (status, True)
    assert got.body.startswith(body), got.body
    assert dict(got.headers).get("content-length", str(len(got.body))) == str(len(got.body))
    return got.headers


@pytest.mark.parametrize("kind", KINDS)
def test_an_answer_reads_as_the_app_gave_it_with_the_layers_headers_behind_it(
    kind: str, answers: FastAPI
) -> None:
    """In this order: the app's own, the rate limit's, CORS's, the security headers, the id."""
    request, status, own, body = KINDS[kind]
    got = _ask(answers, **{**request, "headers": {**request.get("headers", {}), "x-request-id": "probe-1"}})
    assert got.raised is None, repr(got.raised)
    headers = _checked(got, status, body)
    count = len(own.split())
    assert " ".join(name for name, _ in headers[:count]) == own
    assert headers[count:] == [*_PACE, ("vary", "Origin"), *_SECURITY, _ID]


def test_the_answer_to_another_origin_carries_every_layer_too(answers: FastAPI) -> None:
    sent = {"origin": _ORIGIN, "x-request-id": "probe-1"}
    headers = _checked(_ask(answers, f"{_PROBE}/plain", headers=sent), 200, b"ok")
    assert headers[2:5] == _PACE
    assert ("access-control-allow-origin", _ORIGIN) in headers[5:8]
    assert headers[8:] == [*_SECURITY, _ID]

    asked = {**sent, "access-control-request-method": "GET"}
    preflight = _checked(_ask(answers, f"{_PROBE}/plain", method="OPTIONS", headers=asked), 200, b"OK")
    assert ("access-control-allow-origin", _ORIGIN) in preflight
    assert preflight[-len(_SECURITY) - 1 :] == [*_SECURITY, _ID]
    assert "x-ratelimit-limit" not in dict(preflight), "CORS answers it before anything is counted"


def test_a_header_of_the_route_stays_unless_it_is_the_layers_own(answers: FastAPI) -> None:
    """A route may choose how its answer is framed and cached. The id and the pace are not its to
    say: they take the place of what it said, and no name is there twice."""
    got = _ask(answers, f"{_PROBE}/own", headers={"x-request-id": "probe-1"})
    headers = _checked(got, 200, b"ok")
    assert headers[:6] == [("x-frame-options", "SAMEORIGIN"), _ID, *_PACE, ("cache-control", "max-age=60")]
    assert len(dict(headers)) == len(headers)
    assert set(_PACE) <= set(headers)


_UNEXPECTED = b'{"code":"internal_error","detail":"An unexpected error occurred.","request_id":"probe-1"}'


def test_an_unexpected_error_is_answered_through_the_layers(answers: FastAPI) -> None:
    """A browser app on another address can read it, and the server is told as well."""
    sent = {"x-request-id": "probe-1", "origin": _ORIGIN}
    with captured() as lines:
        got = _ask(answers, f"{_PROBE}/boom", headers=sent)
    assert isinstance(got.raised, RuntimeError), "the server is told as well"
    headers = _checked(got, 500, _UNEXPECTED)
    assert ("access-control-allow-origin", _ORIGIN) in headers
    assert headers[-len(_SECURITY) - 1 :] == [*_SECURITY, _ID]
    assert len(dict(headers)) == len(headers)
    (error,), (access,) = _events(lines, "error.unhandled"), _events(lines, "http.access")
    assert (error["request_id"], access["request_id"], access["http"]["status"]) == ("probe-1", "probe-1", 500)
    assert "a bug of the app" in error["exc_info"]


def test_a_second_error_of_a_request_has_a_record_of_its_own(answers: FastAPI) -> None:
    """The connection breaks while the answer to the first one is sent."""

    def breaks(part: bytes) -> None:
        raise BrokenPipeError("nobody reads this")

    with captured() as lines:
        got = _ask(answers, f"{_PROBE}/boom", on_part=breaks)
    assert isinstance(got.raised, BrokenPipeError), repr(got.raised)
    errors = _events(lines, "error.unhandled")
    assert [error["error"]["type"] for error in errors] == ["RuntimeError", "BrokenPipeError"]


class _StoreThatFails(InMemoryIdempotencyStore):
    """A store that is away when the layer gives a key back."""

    def __init__(self, error: Exception) -> None:
        super().__init__()
        self._error = error

    def release(self, key: str, lease: str) -> None:
        raise self._error


@pytest.mark.parametrize("cors", [CorsPolicy.allow([_ORIGIN]), CorsPolicy.disabled(reason="api only")])
def test_an_error_of_a_layer_is_answered_the_same_way(cors: CorsPolicy) -> None:
    """An error object can be raised more than once. Each request it ends has a record of its own,
    and only one."""
    router = APIRouter()

    @router.post("/boom")
    @_anybody
    def boom() -> Response:
        raise RuntimeError("a bug of the app")

    app = create_app(
        [ModuleSpec(name="probe", router=router, policy=Policy.default())],
        control_plane=ControlPlane(security=SecurityConfig(cors=cors)),
        idempotency_store=_StoreThatFails(ConnectionError("the store is away")),
    )
    sent = {"x-request-id": "probe-1", "origin": _ORIGIN}
    with captured() as lines:
        answered = [
            _ask(app, f"{_PROBE}/boom", method="POST", headers={**sent, "idempotency-key": key})
            for key in ("one", "two")
        ]
    for got in answered:
        assert isinstance(got.raised, ConnectionError), repr(got.raised)
        headers = _checked(got, 500, _UNEXPECTED)
        assert headers[-len(_SECURITY) - 1 :] == [*_SECURITY, _ID]
        assert ("access-control-allow-origin" in dict(headers)) is bool(cors.allow_origins)
    errors = _events(lines, "error.unhandled")
    assert [error["error"]["type"] for error in errors] == ["ConnectionError", "ConnectionError"]
    assert [line["http"]["status"] for line in _events(lines, "http.access")] == [500, 500]


def test_a_request_over_the_limit_is_answered_without_the_app() -> None:
    ran, router = [], APIRouter()

    @router.get("/counted")
    @_anybody
    def counted() -> Response:
        ran.append("counted")
        return PlainTextResponse("ok")

    app = _app(router, requests=1)
    assert _ask(app, f"{_PROBE}/counted").status == 200
    refused = _ask(app, f"{_PROBE}/counted", headers={"x-request-id": "probe-1"})
    headers = _checked(refused, 429, b'{"code":"rate_limited",')
    assert ran == ["counted"]
    assert headers == [
        ("retry-after", "60"),
        ("x-ratelimit-limit", "1"),
        ("x-ratelimit-remaining", "0"),
        ("x-ratelimit-reset", "60"),
        ("content-length", str(len(refused.body))),
        ("content-type", "application/json"),
        ("vary", "Origin"),
        *_SECURITY,
        _ID,
    ]


@pytest.mark.parametrize("kind", ["websocket", "lifespan"])
@pytest.mark.parametrize(
    ("layer", "options"),
    [
        (RequestIdMiddleware, {"header_name": "X-Request-ID"}),
        (SecurityHeadersMiddleware, {"headers": SecurityHeaders(), "include_hsts": True}),
        (ClientIpMiddleware, {"trusted_proxy_hops": 1}),
        (RateLimitMiddleware, {"limit": 1, "window": 60}),
    ],
)
def test_what_is_no_request_passes_untouched(layer: Any, options: dict[str, Any], kind: str) -> None:
    handed_on = []

    async def app(*call: Any) -> None:
        handed_on.append(call)

    async def channel(*_message: Any) -> None:
        raise AssertionError("a layer has nothing to say here")

    scope = {"type": kind}
    asyncio.run(layer(app, **options)(scope, channel, channel))
    ((handed, receive, send),) = handed_on
    assert handed is scope and scope == {"type": kind}
    assert receive is channel and send is channel


# --------------------------------------------------------------------------- #
# An answer that is not over at once
# --------------------------------------------------------------------------- #
def test_an_answer_that_breaks_off_is_not_ended_as_if_it_were_complete() -> None:
    """The status line has gone out, so the missing end is all that tells the client."""
    router = APIRouter()

    @router.get("/export")
    @_anybody
    def export() -> Response:
        def rows() -> Iterator[bytes]:
            yield b"first row"
            raise RuntimeError("the second row cannot be read")

        return StreamingResponse(rows(), media_type="text/csv")

    with captured() as lines:
        got = _ask(_app(router), f"{_PROBE}/export", headers={"x-request-id": "probe-1"})
    assert (got.status, got.body) == (200, b"first row")
    assert not got.was_told_it_is_over, got.messages
    assert isinstance(got.raised, RuntimeError), "the server is told, and cuts the connection"
    (error,), (access,) = _events(lines, "error.unhandled"), _events(lines, "http.access")
    assert (error["request_id"], error["error"]["type"]) == ("probe-1", "RuntimeError")
    assert (access["request_id"], access["http"]["status"]) == ("probe-1", 200)


def test_a_route_sees_that_its_client_has_gone() -> None:
    """A long calculation can look whether anybody still waits for it."""
    router, seen = APIRouter(), []

    async def main() -> None:
        caller = Caller(f"{_PROBE}/long")

        @router.get("/long")
        @_anybody
        async def long(request: Request) -> Response:
            # The first question gets the empty body of the request, the second gets nothing yet.
            seen.extend([await request.is_disconnected(), await request.is_disconnected()])
            caller.leaves()
            seen.append(await request.is_disconnected())
            return PlainTextResponse("for nobody")

        await caller.asks(_app(router))

    asyncio.run(main())
    assert seen == [False, False, True]


def test_no_layer_of_the_app_is_built_on_the_class_that_hides_both() -> None:
    """One is enough to end a broken answer properly and to keep the client's leaving from the route."""
    layers = [layer.cls for layer in _app(APIRouter()).user_middleware]
    assert len(layers) == 10
    assert [layer.__name__ for layer in layers if issubclass(layer, BaseHTTPMiddleware)] == []


def test_a_stream_arrives_part_by_part() -> None:
    """A part is made when the one before it has gone out, so a long export is never held in parts
    that wait."""
    router, happened = APIRouter(), []

    @router.get("/parts")
    @_anybody
    def parts() -> Response:
        async def made() -> AsyncIterator[bytes]:
            for part in (b"1", b"2", b"3"):
                happened.append(b"made " + part)
                yield part

        return StreamingResponse(made())

    got = _ask(_app(router), f"{_PROBE}/parts", on_part=lambda part: happened.append(b"sent " + part))
    assert got.body == b"123"
    assert happened == [b"made 1", b"sent 1", b"made 2", b"sent 2", b"made 3", b"sent 3"]


def test_a_stream_ends_when_its_client_leaves() -> None:
    """The generator is closed, so what it holds is given back. That happens at once, in its own
    wait, and not when Python next looks for objects nobody uses."""
    router, closed = APIRouter(), []

    @router.get("/events")
    @_anybody
    def events() -> Response:
        async def forever() -> AsyncIterator[bytes]:
            try:
                for tick in itertools.count():
                    yield f"data: {tick}\n\n".encode()
                    await asyncio.sleep(0.001)
            finally:
                closed.append("closed")

        return StreamingResponse(forever(), media_type="text/event-stream")

    async def main() -> tuple[Caller, list[str]]:
        got = await Caller(f"{_PROBE}/events", leaves_after=b"data: 3\n\n").asks(_app(router))
        return got, list(closed)

    with captured() as lines:
        got, closed_by_then = asyncio.run(main())
    assert (got.raised, got.status, closed_by_then) == (None, 200, ["closed"])
    assert _events(lines, "error.unhandled") == []


def test_the_id_is_bound_for_all_a_request_does_and_for_nothing_else() -> None:
    """Two requests at once each have their own: in the route, in the body of the stream and in
    the work that goes on after the answer."""
    router, seen = APIRouter(), []

    @router.get("/bound")
    @_anybody
    def bound(request: Request) -> Response:
        name = request.headers["x-request-id"]

        async def body() -> AsyncIterator[bytes]:
            for _ in range(3):
                seen.append((name, "body", get_request_id()))
                yield b"part"
                await asyncio.sleep(0.001)

        def afterwards() -> None:
            seen.append((name, "after", get_request_id()))

        seen.append((name, "route", get_request_id()))
        return StreamingResponse(body(), background=BackgroundTask(afterwards))

    async def main() -> None:
        app = _app(router)
        _log.info("before")
        await asyncio.gather(
            *(Caller(f"{_PROBE}/bound", headers={"x-request-id": name}).asks(app) for name in ("one", "two"))
        )
        _log.info("behind")

    with captured() as lines:
        asyncio.run(main())
    assert sorted(seen) == sorted(
        (name, where, name) for name in ("one", "two") for where in ("route", "body", "body", "body", "after")
    )
    assert [line["request_id"] for line in lines if line["logger"] == "terp.probe"] == ["-", "-"]
    assert get_request_id() is None


def test_the_id_is_given_back_in_the_task_that_asked() -> None:
    """A server may answer the next request of a connection in the same task."""
    router = APIRouter()

    @router.get("/plain")
    @_anybody
    def plain() -> Response:
        return PlainTextResponse("ok")

    async def main() -> str | None:
        app = _app(router)
        await Caller(f"{_PROBE}/plain", headers={"x-request-id": "probe-1"}).asks(app)
        return get_request_id()

    assert asyncio.run(main()) is None


def test_work_after_the_answer_that_fails_leaves_the_answer_whole() -> None:
    router = APIRouter()

    @router.get("/mails")
    @_anybody
    def mails() -> Response:
        def afterwards() -> None:
            raise RuntimeError("the mail did not go")

        return PlainTextResponse("ok", background=BackgroundTask(afterwards))

    with captured() as lines:
        got = _ask(_app(router), f"{_PROBE}/mails", headers={"x-request-id": "probe-1"})
    _checked(got, 200, b"ok")
    assert isinstance(got.raised, RuntimeError)
    (error,), (access,) = _events(lines, "error.unhandled"), _events(lines, "http.access")
    assert (error["request_id"], access["http"]["status"]) == ("probe-1", 200)


# --------------------------------------------------------------------------- #
# Asked of a real server
# --------------------------------------------------------------------------- #
@contextlib.contextmanager
def _served(app: FastAPI, *, http: str = "auto") -> Iterator[int]:
    """*app* on a server of its own, at the port this gives. *http* names the server's parser."""
    with socket.create_server(("127.0.0.1", 0)) as listening:
        server = uvicorn.Server(uvicorn.Config(app, loop="asyncio", http=http, lifespan="off", log_config=None))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listening]})
        thread.start()
        try:
            yield listening.getsockname()[1]
        finally:
            server.should_exit = True
            thread.join(timeout=30)
    assert not thread.is_alive()


def test_a_download_that_breaks_off_fails_at_the_client() -> None:
    router = APIRouter()

    @router.get("/export")
    @_anybody
    def export() -> Response:
        def rows() -> Iterator[bytes]:
            yield b"first row"
            raise RuntimeError("the second row cannot be read")

        return StreamingResponse(rows(), media_type="text/csv")

    with _served(_app(router)) as port, contextlib.closing(
        http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    ) as connection:
        connection.request("GET", f"{_PROBE}/export")
        answer = connection.getresponse()
        assert answer.status == 200
        with pytest.raises(http.client.IncompleteRead) as cut:
            answer.read()
    assert cut.value.partial == b"first row"


def test_a_route_of_a_served_app_stops_for_a_client_that_left() -> None:
    router, started, stopped = APIRouter(), threading.Event(), threading.Event()

    @router.get("/long")
    @_anybody
    async def long(request: Request) -> Response:
        started.set()
        until = time.monotonic() + 5
        while time.monotonic() < until:
            if await request.is_disconnected():
                stopped.set()
                break
            await asyncio.sleep(0.01)
        return PlainTextResponse("for nobody")

    with _served(_app(router)) as port:
        with socket.create_connection(("127.0.0.1", port), timeout=30) as client:
            client.sendall(f"GET {_PROBE}/long HTTP/1.1\r\nHost: testserver\r\n\r\n".encode())
            assert started.wait(30)
        assert stopped.wait(6), "the route never saw that its client left"


def _export(made: list[int], over: Callable[[], bool]) -> APIRouter:
    """An export as it is usually written: an ``async`` generator that works and never waits.

    It goes on until *over* says so, and for five seconds at most."""
    router = APIRouter()

    @router.get("/export")
    @_anybody
    async def export() -> Response:
        async def rows() -> AsyncIterator[bytes]:
            until = time.monotonic() + 5
            while not over() and time.monotonic() < until:
                time.sleep(0.001)
                made.append(1)
                yield b"a row,"

        return StreamingResponse(rows(), media_type="text/csv")

    @router.get("/plain")
    @_anybody
    async def plain() -> Response:
        return PlainTextResponse("ok")

    return router


def test_others_are_answered_while_an_export_runs() -> None:
    answered = threading.Event()
    with _served(_app(_export([], answered.is_set))) as port, contextlib.closing(
        http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    ) as download, contextlib.closing(http.client.HTTPConnection("127.0.0.1", port, timeout=30)) as other:
        download.request("GET", f"{_PROBE}/export")
        exported = download.getresponse()
        assert exported.read(6) == b"a row,"
        other.request("GET", f"{_PROBE}/plain")
        asked = time.monotonic()
        assert other.getresponse().read() == b"ok"
        waited = time.monotonic() - asked
        answered.set()
        exported.read()
    assert waited < 4, "the other request was answered when the export was over"


def test_an_export_stops_when_its_client_leaves() -> None:
    made: list[int] = []
    with _served(_app(_export(made, lambda: False))) as port:
        with socket.create_connection(("127.0.0.1", port), timeout=30) as client:
            client.sendall(f"GET {_PROBE}/export HTTP/1.1\r\nHost: testserver\r\n\r\n".encode())
            assert client.recv(1000)
        left = time.monotonic()
        with contextlib.closing(http.client.HTTPConnection("127.0.0.1", port, timeout=30)) as other:
            other.request("GET", f"{_PROBE}/plain")
            assert other.getresponse().read() == b"ok"
        so_far = len(made)
        time.sleep(0.2)
        assert (len(made) - so_far, time.monotonic() - left < 4) == (0, True)
