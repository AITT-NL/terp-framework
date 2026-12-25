"""A request body that reaches the API as the client sends it (ADR 0251).

The production web server passes a body on while it arrives and sets no limit of its own, so
the API meets three things a buffering proxy kept from it: a body that names no length, a body
that takes minutes, and a client that gives up halfway. And a module's own allowance is for a
caller its guard let through, as ADR 0067 meant it. Each test here puts one request to an app
piece by piece, as a server behind such a proxy hands it over, and holds what the app answers
and how much of the body it asked for.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import itertools
import json
import logging
import threading
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable, Iterator, Sequence
from pathlib import Path
from typing import Annotated, Any, BinaryIO

import anyio
import pytest
from fastapi import APIRouter, Body, FastAPI, Request
from sqlalchemy import Engine
from sqlmodel import SQLModel, create_engine, select
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import ClientDisconnect, HTTPConnection
from starlette.responses import PlainTextResponse

from terp.capabilities.files import (
    FILES_OPERATIONS,
    SCAN_CLEAN,
    SCAN_REJECTED,
    File,
    LocalFilesystemStorage,
    ScanSubject,
    module as files_module,
    register_file_scanner,
    reset_file_scanner,
    reset_storage_backend,
    set_storage_backend,
)
from terp.capabilities.files.router import upload_file
from terp.core import (
    ADMIN,
    ControlPlane,
    ModuleSpec,
    OperationCatalog,
    Policy,
    Principal,
    SecurityConfig,
    SessionDep,
    create_app,
    get_session,
    route_policy,
)
from terp.core._internal.middleware import RequestSizeLimitMiddleware
from terp.core._internal.session_guard import WriteGuardedSession

_CALLER = Principal(id=uuid.uuid4(), role=ADMIN)
_SIGNED_IN = {"authorization": "Bearer somebody"}
_KIB, _MIB = 1024, 1024 * 1024
_BOUNDARY = "terp-test-boundary"
_FORM = {"content-type": f"multipart/form-data; boundary={_BOUNDARY}"}


@dataclasses.dataclass
class Exchange:
    """What one request got back, and how much of its body the app was handed."""

    taken: int = 0
    status: int | None = None
    body: bytes = b""
    raised: Exception | None = None

    @property
    def answer(self) -> tuple[int | None, str | None]:
        """The status and the ``code`` of the error envelope, when the body is one."""
        try:
            return self.status, json.loads(self.body)["code"]
        except (ValueError, KeyError, TypeError):
            return self.status, None


async def _ask(
    app: Any,
    pieces: Sequence[bytes],
    *,
    path: str = "/",
    method: str = "POST",
    headers: dict[str, str] | None = None,
    gives_up: bool = False,
    on_receive: Callable[[], Awaitable[None] | None] = lambda: None,
) -> Exchange:
    """Put one request to *app*, its body in *pieces*: chunked, unless a header names its length.

    A client that *gives_up* goes away after its last piece, with the body unfinished. One whose
    *on_receive* is a coroutine function is slow: each piece is there when that is done.
    """
    result, left = Exchange(), list(pieces)

    async def receive() -> dict[str, Any]:
        if (arrival := on_receive()) is not None:
            await arrival
        if not left:
            return {"type": "http.disconnect"}
        piece = left.pop(0)
        result.taken += len(piece)
        return {"type": "http.request", "body": piece, "more_body": gives_up or bool(left)}

    async def send(message: dict[str, Any]) -> None:
        if message["type"] == "http.response.start":
            assert result.status is None, "a request gets one answer"
            result.status = message["status"]
        elif message["type"] == "http.response.body":
            result.body += message.get("body", b"")

    named = {"host": "testserver", **(headers or {})}
    if any(pieces) and "content-length" not in named:
        named["transfer-encoding"] = "chunked"
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(name.encode(), value.encode()) for name, value in named.items()],
        "client": ("192.0.2.1", 1234),
        "server": ("testserver", 80),
        "state": {},
    }
    try:
        await app(scope, receive, send)
    except Exception as escaped:
        result.raised = escaped
    return result


def _exchange(app: Any, pieces: Sequence[bytes], **request: Any) -> Exchange:
    """One request, on an event loop of its own."""
    return asyncio.run(_ask(app, pieces, **request))


# --------------------------------------------------------------------------- #
# A body over the limit gets the typed 413, whether or not it names its length
# --------------------------------------------------------------------------- #
async def _lets_the_disconnect_out(scope: Any, receive: Any, send: Any) -> None:
    body = await Request(scope, receive).body()
    await PlainTextResponse(f"{len(body)}")(scope, receive, send)


async def _answers_the_disconnect_itself(scope: Any, receive: Any, send: Any) -> None:
    try:
        await Request(scope, receive).body()
    except ClientDisconnect:
        await PlainTextResponse("cannot read that", status_code=400)(scope, receive, send)


async def _ends_without_an_answer(scope: Any, receive: Any, send: Any) -> None:
    while (await receive())["type"] == "http.request":
        pass


class _MiddlewareOfTheApp(BaseHTTPMiddleware):
    """What an app adds itself, a tenant resolver say: it sits between the limit and the routes."""

    async def dispatch(self, request: Request, call_next: Any) -> Any:
        return await call_next(request)


@pytest.mark.parametrize(
    "app",
    [
        _lets_the_disconnect_out,
        _MiddlewareOfTheApp(_lets_the_disconnect_out),
        _answers_the_disconnect_itself,
        _ends_without_an_answer,
    ],
    ids=["lets-it-out", "behind-a-middleware", "answers-it", "ends-silently"],
)
def test_a_body_without_a_length_gets_the_limit_s_own_answer(app: Any) -> None:
    """Whatever the app makes of the body that was cut off, the client reads why it was."""
    got = _exchange(RequestSizeLimitMiddleware(app, max_bytes=10), [b"x" * 6] * 3)
    assert got.raised is None, repr(got.raised)
    assert got.answer == (413, "request_too_large")
    assert "10-byte limit" in json.loads(got.body)["detail"]


def test_a_body_of_exactly_the_limit_passes() -> None:
    got = _exchange(RequestSizeLimitMiddleware(_lets_the_disconnect_out, max_bytes=12), [b"x" * 6] * 2)
    assert (got.status, got.body, got.raised) == (200, b"12", None)


def test_nothing_more_is_read_from_the_client_once_the_body_was_cut_off() -> None:
    """An app that goes on asking gets the same answer, and the client is left alone."""
    seen: list[str] = []

    async def goes_on_asking(scope: Any, receive: Any, send: Any) -> None:
        seen.extend([(await receive())["type"] for _ in range(5)])

    got = _exchange(RequestSizeLimitMiddleware(goes_on_asking, max_bytes=10), [b"x" * 6] * 5)
    assert seen == ["http.request", *["http.disconnect"] * 4]
    assert got.taken == 12, "the piece that went over the limit is the last one asked for"


def test_an_answer_already_under_way_is_left_alone() -> None:
    """A second status line would break the one the client is reading, so an app that began to
    answer finishes, and one that fails halfway through its answer fails as it always did."""

    async def answers_first(scope: Any, receive: Any, send: Any) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        while (await receive())["type"] == "http.request":
            pass
        await send({"type": "http.response.body", "body": b"done", "more_body": False})

    async def breaks_off_its_answer(scope: Any, receive: Any, send: Any) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await Request(scope, receive).body()

    finished = _exchange(RequestSizeLimitMiddleware(answers_first, max_bytes=10), [b"x" * 6] * 3)
    assert (finished.status, finished.body, finished.raised) == (200, b"done", None)
    broken = _exchange(RequestSizeLimitMiddleware(breaks_off_its_answer, max_bytes=10), [b"x" * 6] * 3)
    assert (broken.status, broken.body) == (200, b"") and isinstance(broken.raised, ClientDisconnect)


def test_a_failure_of_the_app_is_not_mistaken_for_the_cut_off_body() -> None:
    async def breaks(scope: Any, receive: Any, send: Any) -> None:
        while (await receive())["type"] == "http.request":
            pass
        raise RuntimeError("a bug of the app")

    got = _exchange(RequestSizeLimitMiddleware(breaks, max_bytes=10), [b"x" * 6] * 3)
    assert isinstance(got.raised, RuntimeError)
    assert got.status is None


def test_a_disconnect_that_is_not_about_this_body_goes_on() -> None:
    """Nobody left and nothing was cut off, so the app raised it for a reason of its own."""

    async def raises_it(scope: Any, receive: Any, send: Any) -> None:
        raise ClientDisconnect

    got = _exchange(RequestSizeLimitMiddleware(raises_it, max_bytes=10), [b"x" * 6])
    assert isinstance(got.raised, ClientDisconnect) and got.status is None


def _intake(**declared: Any) -> ModuleSpec:
    """A module with one route that reads its body itself and one that has FastAPI read it."""
    router = APIRouter()

    @router.post("/raw")
    async def raw(request: Request) -> dict[str, int]:
        return {"received": len(await request.body())}

    @router.post("/parsed")
    def parsed(payload: Annotated[Any, Body()]) -> dict[str, int]:
        return {"received": len(payload)}

    return ModuleSpec(name="intake", router=router, policy=Policy.default(), **declared)


def _caller(connection: HTTPConnection) -> Principal | None:
    return _CALLER if "authorization" in connection.headers else None


def _app(spec: ModuleSpec, **options: Any) -> FastAPI:
    """*spec* on an app whose general limit is 10 bytes."""
    return create_app(
        [spec],
        control_plane=ControlPlane(security=SecurityConfig(max_request_bytes=10)),
        principal_provider=_caller,
        **options,
    )


@pytest.mark.parametrize("path", ["/api/v1/intake/raw", "/api/v1/intake/parsed"])
@pytest.mark.parametrize("media_type", ["application/json", "text/plain"])
def test_both_kinds_of_body_over_the_limit_read_alike_on_a_composed_app(path: str, media_type: str) -> None:
    """Behind a proxy that streams, the length a client names is all that tells the two apart."""
    app, pieces = _app(_intake()), [b'"' + b"x" * 5, *[b"x" * 6] * 3, b'"']
    sent = {**_SIGNED_IN, "content-type": media_type}
    declared = _exchange(app, pieces, path=path, headers={**sent, "content-length": "25"})
    chunked = _exchange(app, pieces, path=path, headers=sent)
    assert declared.answer == (413, "request_too_large")
    assert chunked.answer == declared.answer, (chunked.body, repr(chunked.raised))
    assert json.loads(chunked.body)["detail"] == json.loads(declared.body)["detail"]
    assert json.loads(chunked.body)["request_id"] not in ("", "-")


@pytest.mark.parametrize(
    ("policy", "caller"),
    [(Policy.default(), _SIGNED_IN), (Policy.public_write(reason="a sign-out needs no sign-in"), {})],
    ids=["guarded", "public"],
)
def test_a_route_that_takes_no_body_is_not_run_for_one_that_was_cut_off(
    policy: Policy, caller: dict[str, str]
) -> None:
    """A client that reads a 413 may well send its request again, so nothing may have been done.
    A sign-out takes no body, but a body that says it is JSON is read all the same, before the
    route. A body that nobody reads is in nobody's way: there the route answers."""
    router, ran = APIRouter(), []

    @router.post("/end")
    @route_policy(policy)
    def end() -> dict[str, int]:
        ran.append("end")
        return {"ended": len(ran)}

    app = _app(ModuleSpec(name="intake", router=router, policy=Policy.default()))
    pieces, path = [b"5" * 6] * 3, "/api/v1/intake/end"
    cut_off = _exchange(app, pieces, path=path, headers={**caller, "content-type": "application/json"})
    assert (cut_off.answer, ran) == ((413, "request_too_large"), [])
    unread = _exchange(app, pieces, path=path, headers={**caller, "content-type": "text/plain"})
    assert (unread.status, unread.taken, ran) == (200, 0, ["end"])


# --------------------------------------------------------------------------- #
# A module's allowance is for a caller the guard let through
# --------------------------------------------------------------------------- #
#: Three requests whose body the framework reads itself, before the guard runs.
READ_BEFORE_THE_GUARD = {
    "json": ("/api/v1/intake/raw", {"content-type": "application/json"}),
    "key": ("/api/v1/intake/raw", {"content-type": "text/plain", "idempotency-key": "one"}),
    "parameter": ("/api/v1/intake/parsed", {"content-type": "text/plain"}),
}


def _after_the_guard() -> ModuleSpec:
    """The module with an allowance of 100 bytes that starts once the guard let the caller through."""
    known = {field.name for field in dataclasses.fields(ModuleSpec)}
    assert "large_body_after_guard" in known, "a module can say that its large bodies are read after the guard"
    return _intake(max_request_bytes=100, large_body_after_guard=True)


@pytest.mark.parametrize("what", READ_BEFORE_THE_GUARD)
@pytest.mark.parametrize("caller", [{}, _SIGNED_IN], ids=["unknown", "signed-in"])
def test_what_is_read_before_the_guard_keeps_the_general_limit(what: str, caller: dict[str, str]) -> None:
    path, headers = READ_BEFORE_THE_GUARD[what]
    got = _exchange(_app(_after_the_guard()), [b"5" * 5] * 20, path=path, headers={**headers, **caller})
    assert got.answer == (413, "request_too_large"), (got.body, repr(got.raised))
    assert "10-byte limit" in json.loads(got.body)["detail"], "the limit that was in force"
    assert got.taken == 15, "no more than the general limit and the piece that crossed it"


#: Two types a client gives a file that it sends as it is. The second is what `curl` says of such a
#: file when it is told nothing.
_RAW = pytest.mark.parametrize("media_type", ["text/plain", "application/x-www-form-urlencoded"])


@_RAW
def test_a_caller_the_guard_let_through_gets_the_whole_allowance(media_type: str) -> None:
    app, sent = _app(_after_the_guard()), {**_SIGNED_IN, "content-type": media_type}
    whole = _exchange(app, [b"x" * 5] * 20, path="/api/v1/intake/raw", headers=sent)
    assert (whole.status, json.loads(whole.body)) == (200, {"received": 100})
    over = _exchange(app, [b"x" * 5] * 21, path="/api/v1/intake/raw", headers=sent)
    assert over.answer == (413, "request_too_large")
    assert "100-byte limit" in json.loads(over.body)["detail"]


def test_a_deployment_s_own_number_starts_after_the_guard_too() -> None:
    app = _app(_after_the_guard(), request_size_overrides={"intake": 200})
    path, headers = READ_BEFORE_THE_GUARD["json"]
    before = _exchange(app, [b"5" * 5] * 40, path=path, headers=headers)
    assert (before.answer, before.taken) == ((413, "request_too_large"), 15)
    after = _exchange(app, [b"x" * 5] * 40, path=path, headers={**_SIGNED_IN, "content-type": "text/plain"})
    assert json.loads(after.body) == {"received": 200}


def test_a_module_s_own_smaller_number_holds_before_the_guard_as_well() -> None:
    """The general limit may be the larger of the two. It is a limit until the guard, not a grant."""
    app = _app(_after_the_guard(), request_size_overrides={"intake": 7})
    path, headers = READ_BEFORE_THE_GUARD["json"]
    got = _exchange(app, [b"5" * 5] * 2, path=path, headers=headers)
    assert got.answer == (413, "request_too_large")
    assert "7-byte limit" in json.loads(got.body)["detail"]


@pytest.mark.parametrize("after_guard", [False, True], ids=["from-the-start", "after-the-guard"])
@pytest.mark.parametrize(
    ("what", "caller"),
    [*((what, caller) for what in READ_BEFORE_THE_GUARD for caller in ({}, _SIGNED_IN)), ("handler", _SIGNED_IN)],
    ids=[*(f"{what}-{who}" for what in READ_BEFORE_THE_GUARD for who in ("unknown", "signed-in")), "handler-signed-in"],
)
def test_a_module_may_ask_for_less_than_the_general_limit(
    what: str, caller: dict[str, str], after_guard: bool
) -> None:
    """A sign-in needs no megabyte. The number of such a module holds from the first byte, for
    everybody: for what is read before its guard and for what its own route reads after it."""
    path, headers = {**READ_BEFORE_THE_GUARD, "handler": ("/api/v1/intake/raw", {"content-type": "text/plain"})}[what]
    app = _app(_intake(max_request_bytes=7, large_body_after_guard=after_guard))
    got = _exchange(app, [b"5" * 5] * 4, path=path, headers={**headers, **caller})
    assert got.answer == (413, "request_too_large"), (got.body, repr(got.raised))
    assert "7-byte limit" in json.loads(got.body)["detail"]
    assert got.taken == 10, "no more than its own number and the piece that crossed it"


@_RAW
def test_a_caller_the_guard_refuses_has_nothing_read(media_type: str) -> None:
    got = _exchange(
        _app(_after_the_guard()), [b"x" * 5] * 20, path="/api/v1/intake/raw", headers={"content-type": media_type}
    )
    assert (got.answer, got.taken) == ((401, "authentication_required"), 0)


def test_a_body_the_route_reads_itself_is_not_taken_for_a_form() -> None:
    """A module that says so gets its bytes as they are, whatever type the client gave them. On
    another module a body of that type is a form, and its texts are judged (ADR 0265). A form
    writes a zero character as %00, so a body with a zero byte is a file and no form."""
    sent = {**_SIGNED_IN, "content-type": "application/x-www-form-urlencoded"}

    def received(spec: ModuleSpec, body: bytes) -> tuple[int | None, str | None]:
        return _exchange(_app(spec), [body], path="/api/v1/intake/raw", headers=sent).answer

    assert received(_after_the_guard(), b"a=%00") == (200, None)
    assert received(_intake(), b"a=%00") == (422, "value_not_storable")
    assert received(_after_the_guard(), b"\x00%00") == (200, None)
    assert received(_intake(), b"\x00%00") == (200, None)


@pytest.mark.parametrize("what", ["json", "key"])
def test_a_module_that_does_not_ask_for_it_is_unchanged(what: str) -> None:
    """An app's own import of JSON over the general limit still arrives."""
    path, headers = READ_BEFORE_THE_GUARD[what]
    got = _exchange(
        _app(_intake(max_request_bytes=100)), [b"5" * 5] * 20, path=path, headers={**headers, **_SIGNED_IN}
    )
    assert (got.status, json.loads(got.body)) == (200, {"received": 100})


# --------------------------------------------------------------------------- #
# A client that goes away is no error of the app
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("headers", [{}, {"idempotency-key": "one"}], ids=["plain", "with-a-key"])
def test_a_client_that_gives_up_halfway_is_no_error_of_the_app(
    headers: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    """A closed browser tab is not something for an operator to look at. The access line says
    499, as it does for a client that leaves before the answer starts."""
    app = _app(_intake())
    sent = {**_SIGNED_IN, "content-type": "text/plain", **headers}
    with caplog.at_level(logging.INFO):
        got = _exchange(app, [b"x" * 5], path="/api/v1/intake/raw", headers=sent, gives_up=True)
    assert [record.getMessage() for record in caplog.records if record.levelno >= logging.ERROR] == []
    assert got.raised is None, repr(got.raised)
    (line,) = [record.getMessage() for record in caplog.records if record.name == "terp.access"]
    assert line.endswith(" 499"), line


# --------------------------------------------------------------------------- #
# The files module, which every app that stores a file mounts
# --------------------------------------------------------------------------- #
@pytest.fixture
def engine(tmp_path: Path, request: pytest.FixtureRequest) -> Iterator[Engine]:
    """A database with one connection for the whole app, so a request that keeps it is seen to.
    A test that needs more of them says how many."""
    built = create_engine(
        f"sqlite:///{tmp_path / 'app.db'}",
        connect_args={"check_same_thread": False},
        **getattr(request, "param", {"pool_size": 1, "max_overflow": 0, "pool_timeout": 5}),
    )
    SQLModel.metadata.create_all(built)
    yield built
    built.dispose()


@pytest.fixture
def stored(tmp_path: Path) -> Iterator[Path]:
    root = tmp_path / "blobs"
    set_storage_backend(LocalFilesystemStorage(root))
    yield root
    reset_storage_backend()


def _files_app(engine: Engine, **options: Any) -> FastAPI:
    """The files module on an app that looks its caller up in the database, as a sign-in does."""

    def session() -> Iterator[WriteGuardedSession]:
        with WriteGuardedSession(engine) as active:
            yield active

    def caller(connection: HTTPConnection, active: SessionDep) -> Principal | None:
        active.exec(select(File.id)).first()
        return _caller(connection)

    app = create_app(
        [files_module],
        control_plane=ControlPlane(operations=OperationCatalog(operations=FILES_OPERATIONS)),
        principal_provider=caller,
        **options,
    )
    app.dependency_overrides[get_session] = session
    return app


def _form(data: bytes, piece: int = 64 * _KIB) -> list[bytes]:
    """A form whose one part, ``file``, holds *data*, cut into pieces."""
    head = (
        f'--{_BOUNDARY}\r\nContent-Disposition: form-data; name="file"; filename="a.bin"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    )
    whole = head.encode() + data + f"\r\n--{_BOUNDARY}--\r\n".encode()
    return [whole[start : start + piece] for start in range(0, len(whole), piece)]


@pytest.mark.parametrize(
    ("method", "path", "headers"),
    [
        ("POST", "/api/v1/files/", {"content-type": "application/json"}),
        ("POST", "/api/v1/files/", {**_FORM, "idempotency-key": "one"}),
        ("PATCH", f"/api/v1/files/{uuid.uuid4()}", {"content-type": "text/plain"}),
    ],
    ids=["json", "key", "parameter"],
)
def test_the_files_allowance_is_for_an_upload_the_guard_let_through(
    engine: Engine, method: str, path: str, headers: dict[str, str]
) -> None:
    """Anything else that is sent to the module keeps the app's general limit, 1 MiB."""
    got = _exchange(_files_app(engine), _form(b"5" * 3 * _MIB), method=method, path=path, headers=headers)
    assert got.taken <= _MIB + 64 * _KIB, "no more than the general limit and the piece that crossed it"
    assert got.answer == (413, "request_too_large"), got.body[:200]


def test_an_upload_over_the_allowance_is_a_413_and_stores_nothing(engine: Engine, stored: Path) -> None:
    app = _files_app(engine, request_size_overrides={"files": 2 * _MIB})
    got = _exchange(app, _form(b"5" * 3 * _MIB), path="/api/v1/files/", headers={**_FORM, **_SIGNED_IN})
    assert got.answer == (413, "request_too_large"), (got.body[:200], repr(got.raised))
    assert f"{2 * _MIB}-byte limit" in json.loads(got.body)["detail"]
    assert not [path for path in stored.rglob("*") if path.is_file()]


def test_no_database_connection_is_held_while_an_upload_arrives(engine: Engine, stored: Path) -> None:
    """The guard has read who is calling by then. Kept through the body, that connection is
    gone for as long as the client takes, and twenty people on a slow line take them all."""
    held: list[int] = []
    got = _exchange(
        _files_app(engine),
        _form(b"5" * 3 * _MIB),
        path="/api/v1/files/",
        headers={**_FORM, **_SIGNED_IN},
        on_receive=lambda: held.append(engine.pool.checkedout()),
    )
    assert got.status == 201, got.body
    assert len(held) > 40 and set(held) == {0}
    assert json.loads(got.body)["owner_id"] == str(_CALLER.id)


def test_the_connection_goes_back_while_every_shared_thread_is_busy(engine: Engine) -> None:
    """An upload does not queue for one of them to give its connection back: it has a thread of
    its own for that."""
    held: list[int] = []

    async def receive() -> dict[str, Any]:
        held.append(engine.pool.checkedout())
        return {"type": "http.disconnect"}

    async def upload() -> None:
        threads = anyio.to_thread.current_default_thread_limiter()
        threads.total_tokens = 1
        await threads.acquire_on_behalf_of("another request")
        request = Request({"type": "http", "headers": [(b"content-type", _FORM["content-type"].encode())]}, receive)
        with WriteGuardedSession(engine) as session, anyio.move_on_after(2), contextlib.suppress(ClientDisconnect):
            session.exec(select(File.id)).first()
            held.append(engine.pool.checkedout())
            await upload_file(request, session)

    anyio.run(upload)
    assert held == [1, 0], "the body is asked for once the connection is back in the pool"


def test_other_requests_are_answered_while_a_file_is_stored(engine: Engine, stored: Path) -> None:
    """A store can take seconds: a large file, a scanner, a bucket on the network. The API runs
    every request on one event loop, so a store on that loop stops all of them."""
    storing, loop_ran = threading.Event(), threading.Event()
    answered: list[bool] = []

    class WaitsForAnotherRequest(LocalFilesystemStorage):
        def put(self, key: str, source: BinaryIO) -> None:
            storing.set()
            answered.append(loop_ran.wait(timeout=5))
            super().put(key, source)

    set_storage_backend(WaitsForAnotherRequest(stored))
    app = _files_app(engine)

    async def another_request() -> None:
        while not storing.is_set():
            await asyncio.sleep(0.01)
        loop_ran.set()

    async def beside_another_request(scope: Any, receive: Any, send: Any) -> None:
        other = asyncio.create_task(another_request())
        await app(scope, receive, send)
        other.cancel()

    got = _exchange(
        beside_another_request, _form(b"5" * 1000), path="/api/v1/files/", headers={**_FORM, **_SIGNED_IN}
    )
    assert got.status == 201, got.body
    assert answered == [True], "nothing else ran while the file was stored"


@pytest.fixture
def scanned() -> Iterator[None]:
    """The test registers a scanner; the next one has none."""
    yield
    reset_file_scanner()


def test_a_scanner_has_one_file_at_a_time(engine: Engine, stored: Path, scanned: None) -> None:
    """A scanner is usually one client with one connection to its engine, made once, and it takes
    one file at a time. So files that arrive together are stored one after the other."""
    connection, crossed = threading.Lock(), threading.Event()

    def one_connection(subject: ScanSubject) -> str:
        if not connection.acquire(blocking=False):
            crossed.set()
            raise ConnectionError("the connection has another file on it")
        try:
            crossed.wait(timeout=0.2)  # long enough for another file to get here
            with subject.open_stream() as stream:
                return SCAN_REJECTED if b"infected" in stream.read() else SCAN_CLEAN
        finally:
            connection.release()

    register_file_scanner(one_connection)
    app, files = _files_app(engine), [b"infected", b"safe", b"infected", b"safe"]

    async def together() -> list[Exchange]:
        sent = {**_FORM, **_SIGNED_IN}
        return await asyncio.gather(*(_ask(app, _form(data), path="/api/v1/files/", headers=sent) for data in files))

    got = [(each.status, json.loads(each.body).get("scan_state")) for each in asyncio.run(together())]
    assert got == [(201, SCAN_REJECTED if data == b"infected" else SCAN_CLEAN) for data in files]


async def _upload(app: FastAPI, **request: Any) -> int | None:
    """The status of one small upload, or ``None`` when its turn to be stored does not come."""
    sent = {**_FORM, **_SIGNED_IN}
    with anyio.move_on_after(10):
        return (await _ask(app, _form(b"x"), path="/api/v1/files/", headers=sent, **request)).status
    return None


def test_a_storage_adapter_is_given_one_file_at_a_time(engine: Engine, stored: Path) -> None:
    """A storage adapter of an app's own may write over one connection, so it is given the files
    that arrive together one after the other."""
    connection, crossed = threading.Lock(), threading.Event()

    class OneConnection(LocalFilesystemStorage):
        def put(self, key: str, source: BinaryIO) -> None:
            if not connection.acquire(blocking=False):
                crossed.set()
                raise ConnectionError("the connection has another file on it")
            try:
                crossed.wait(timeout=0.2)  # long enough for another file to get here
                super().put(key, source)
            finally:
                connection.release()

    set_storage_backend(OneConnection(stored))
    app = _files_app(engine)

    async def together() -> list[int | None]:
        return await asyncio.gather(*(_upload(app) for _ in range(4)))

    assert asyncio.run(together()) == [201] * 4


def test_files_that_wait_for_their_turn_take_no_thread_from_other_requests(
    engine: Engine, stored: Path, scanned: None
) -> None:
    """Nearly every other route runs in one of the shared threads, so a file that waits while
    another one is scanned waits without one."""
    scanning, answered = threading.Event(), threading.Event()
    in_time: list[bool] = []

    def slow(subject: ScanSubject) -> str:
        scanning.set()
        in_time.append(answered.wait(timeout=5))
        return SCAN_CLEAN

    register_file_scanner(slow)
    app = _files_app(engine)

    async def a_list_beside_four_uploads() -> tuple[Exchange, list[Exchange]]:
        anyio.to_thread.current_default_thread_limiter().total_tokens = 2
        sent, uploads = {**_FORM, **_SIGNED_IN}, []
        for _ in range(4):
            let_in = asyncio.Event()
            upload = _ask(app, _form(b"x"), path="/api/v1/files/", headers=sent, on_receive=let_in.set)
            uploads.append(asyncio.create_task(upload))
            await let_in.wait()
        while not scanning.is_set():
            await asyncio.sleep(0.01)
        listed = await _ask(app, [b""], method="GET", path="/api/v1/files/", headers=_SIGNED_IN)
        answered.set()
        return listed, await asyncio.gather(*uploads)

    listed, uploads = asyncio.run(asyncio.wait_for(a_list_beside_four_uploads(), timeout=20))
    assert in_time[0], "nothing else was answered while the first file was scanned"
    assert (listed.status, [each.status for each in uploads]) == (200, [201] * 4)


def test_an_upload_that_could_not_be_stored_leaves_its_turn_to_the_next(
    engine: Engine, stored: Path, scanned: None
) -> None:
    """A scanner whose engine is away for a moment costs one upload, not every one after it."""
    away = iter([True, False])

    def scanner(subject: ScanSubject) -> str:
        if next(away):
            raise ConnectionError("the engine is away")
        return SCAN_CLEAN

    register_file_scanner(scanner)
    app = _files_app(engine)

    async def one_after_the_other() -> list[int | None]:
        return [await _upload(app), await _upload(app)]

    assert asyncio.run(one_after_the_other()) == [500, 201]


def test_an_upload_that_is_cancelled_while_it_waits_leaves_its_turn_to_the_next(
    engine: Engine, stored: Path, scanned: None
) -> None:
    """An app may put a time limit on its requests, and one can end while its file waits. Nobody
    is there to take the turn it waited for, so it goes to the next file."""
    scanning, go_on = threading.Event(), threading.Event()

    def slow(subject: ScanSubject) -> str:
        scanning.set()
        go_on.wait(timeout=5)
        return SCAN_CLEAN

    register_file_scanner(slow)
    app = _files_app(engine)

    async def the_second_of_three_is_cancelled() -> list[int | None]:
        first = asyncio.create_task(_upload(app))
        while not scanning.is_set():
            await asyncio.sleep(0.01)
        let_in = asyncio.Event()
        second = asyncio.create_task(_upload(app, on_receive=let_in.set))
        await let_in.wait()
        await asyncio.sleep(0.1)  # its one small file is there, and it waits for its turn
        second.cancel()
        await asyncio.wait([second])
        go_on.set()
        return [await first, await _upload(app)]

    assert asyncio.run(the_second_of_three_is_cancelled()) == [201, 201]


# --------------------------------------------------------------------------- #
# Uploads that start together take turns for the guard
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("engine", [{"pool_size": 5, "max_overflow": 10, "pool_timeout": 2}], indirect=True)
def test_sixty_uploads_that_start_together_are_stored_beside_an_ordinary_request(
    engine: Engine, stored: Path
) -> None:
    """Somebody selects sixty files, and the app sends them all at once. The API has the threads
    and the connections it has by default. Here no file arrives before a list that was asked for
    just after them has its answer."""
    app = _files_app(engine)

    async def together() -> tuple[int | None, Counter[int | None]]:
        listed = asyncio.Event()

        async def arrives() -> None:
            with anyio.move_on_after(10):
                await listed.wait()

        async def lists() -> int | None:
            answer = await _ask(app, [b""], method="GET", path="/api/v1/files/", headers=_SIGNED_IN)
            listed.set()
            return answer.status

        sent = {**_FORM, **_SIGNED_IN}
        uploads = [_ask(app, _form(b"x"), path="/api/v1/files/", headers=sent, on_receive=arrives) for _ in range(60)]
        *files, beside = await asyncio.gather(*uploads, lists())
        return beside, Counter(each.status for each in files)

    assert asyncio.run(together()) == (200, {201: 60})


#: A module whose own number starts after its guard, on an app whose general limit is 10 bytes.
_MOUNT = "/api/v1/intake"


def _limited(app: Any) -> RequestSizeLimitMiddleware:
    return RequestSizeLimitMiddleware(app, max_bytes=10, overrides={_MOUNT: 100}, after_guard=[_MOUNT])


async def _in_time(request: Awaitable[Exchange], seconds: float = 5) -> int | None:
    """The status of *request*, or ``None`` when its turn does not come."""
    with anyio.move_on_after(seconds):
        return (await request).status
    return None


@pytest.mark.parametrize("length", [{}, {"content-length": "6"}], ids=["chunked", "declared"])
@pytest.mark.parametrize("around", [lambda app: app, _MiddlewareOfTheApp], ids=["bare", "behind-a-middleware"])
def test_uploads_that_start_together_go_through_the_guard_a_few_at_a_time(
    around: Any, length: dict[str, str]
) -> None:
    """Five of twenty are with the guard at one time, in the order they came. An upload whose
    body is asked for is past it and counts no more, however slow its client is: here no file
    arrives before all twenty are asked for. A second selection finds the same five turns."""
    entered: list[str] = []
    with_guard = most = 0

    async def guarded(scope: Any, receive: Any, send: Any) -> None:
        nonlocal with_guard, most
        entered.append(scope["path"])
        with_guard += 1
        most = max(most, with_guard)
        await asyncio.sleep(0.01)  # the guard asks the database who is calling
        with_guard -= 1
        await _lets_the_disconnect_out(scope, receive, send)

    async def twenty(app: Any) -> list[int | None]:
        asked, everybody = itertools.count(1), asyncio.Event()

        async def arrives() -> None:
            if next(asked) == 20:
                everybody.set()
            await everybody.wait()

        return await asyncio.gather(
            *(
                _in_time(_ask(app, [b"x" * 6], path=f"{_MOUNT}/{n}", headers=length, on_receive=arrives))
                for n in range(20)
            )
        )

    async def twice() -> list[int | None]:
        app = _limited(around(guarded))
        return [*await twenty(app), *await twenty(app)]

    assert (asyncio.run(twice()), most) == ([200] * 40, 5)
    assert entered == [f"{_MOUNT}/{n}" for n in range(20)] * 2


async def _refuses(scope: Any, receive: Any, send: Any) -> None:
    await PlainTextResponse("no", status_code=401)(scope, receive, send)


async def _breaks(scope: Any, receive: Any, send: Any) -> None:
    raise RuntimeError("the database is away")


async def _says_nothing(scope: Any, receive: Any, send: Any) -> None:
    return


class _Guard:
    """An app that is all guard. An upload to ``held`` stays there until *let_go* is set, and then
    ends as *end* does. Those to ``next`` are answered once five of them are there together."""

    def __init__(self, end: Callable[[Any, Any, Any], Awaitable[None]] = _refuses) -> None:
        self.entered: list[str] = []
        self.let_go, self._five = asyncio.Event(), asyncio.Event()
        self._end = end
        self.app = _limited(self)

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        who = scope["path"].rsplit("/", 1)[-1]
        self.entered.append(who)
        if who == "held":
            await self.let_go.wait()
            await self._end(scope, receive, send)
            return
        if who == "next":
            if self.entered.count(who) == 5:
                self._five.set()
            await self._five.wait()
        await PlainTextResponse("let through")(scope, receive, send)

    async def upload(self, who: str) -> Exchange:
        """One upload, of a client that sends a byte and goes away."""
        return await _ask(self.app, [b"x"], path=f"{_MOUNT}/{who}", gives_up=True)

    def five(self, who: str) -> list[asyncio.Task[Exchange]]:
        return [asyncio.create_task(self.upload(who)) for _ in range(5)]


@pytest.mark.parametrize(
    "end",
    [_refuses, _breaks, _says_nothing, _lets_the_disconnect_out, None],
    ids=["refused", "an-error", "no-answer", "the-client-left", "cancelled"],
)
def test_an_upload_that_ends_leaves_its_turn_to_the_next(end: Any) -> None:
    """However it ends: a turn that it kept would be gone for every upload after it."""

    async def five_and_the_next_five() -> tuple[list[str], list[int | None]]:
        guard = _Guard(end)
        held = guard.five("held")
        following = guard.five("next")
        await asyncio.sleep(0.05)
        entered = list(guard.entered)
        if end is None:
            for each in held:
                each.cancel()
        guard.let_go.set()
        return entered, [await _in_time(each) for each in following]

    entered, answers = asyncio.run(five_and_the_next_five())
    assert entered == ["held"] * 5, "the next five wait for their turns"
    assert answers == [200] * 5


@pytest.mark.parametrize("moment", ["while-it-waits", "as-its-turn-comes"])
def test_an_upload_that_is_cancelled_before_its_guard_leaves_its_turn_to_the_next(moment: str) -> None:
    """An app may put a time limit on its requests, and one can end while it waits in line. It gives
    back no turn that it never had: five uploads are with the guard after it, not six."""

    async def the_sixth_is_cancelled() -> tuple[list[str], list[int | None], list[str]]:
        guard = _Guard()

        async def the_first() -> None:
            await guard.upload("held")
            sixth.cancel()  # nothing ran since the first gave its turn back, to the sixth

        first = asyncio.create_task(the_first())
        held = [asyncio.create_task(guard.upload("held")) for _ in range(4)]
        sixth = asyncio.create_task(guard.upload("sixth"))
        following = guard.five("next")
        await asyncio.sleep(0.05)
        entered = list(guard.entered)
        if moment == "while-it-waits":
            sixth.cancel()
        guard.let_go.set()
        await asyncio.wait([first, *held])
        answers = [await _in_time(each) for each in following]
        later = _Guard()
        six = [asyncio.create_task(later.upload("held")) for _ in range(6)]
        await asyncio.sleep(0.05)
        entered_later = list(later.entered)
        later.let_go.set()
        await asyncio.wait(six)
        return entered, answers, entered_later

    entered, answers, entered_later = asyncio.run(the_sixth_is_cancelled())
    assert entered == ["held"] * 5, "the sixth waits for its turn"
    assert answers == [200] * 5
    assert entered_later == ["held"] * 5, "there are five turns, as before"


@pytest.mark.parametrize(
    ("method", "path", "headers", "body", "status"),
    [
        ("POST", _MOUNT, {}, b"x", None),
        ("GET", _MOUNT, {}, b"", 200),
        ("POST", f"{_MOUNT}/7/restore", {"content-length": "0"}, b"", 200),
        ("POST", f"{_MOUNT}s", {}, b"x", 200),
    ],
    ids=["an-upload", "a-list", "an-action-without-a-body", "another-module"],
)
def test_only_an_upload_waits_while_every_turn_is_taken(
    method: str, path: str, headers: dict[str, str], body: bytes, status: int | None
) -> None:
    async def beside_five_uploads() -> int | None:
        guard = _Guard()
        held = guard.five("held")
        await asyncio.sleep(0.05)
        request = _ask(guard.app, [body], method=method, path=path, headers=headers)
        answer = await _in_time(request, 5 if status else 0.2)
        guard.let_go.set()
        await asyncio.wait(held)
        return answer

    assert asyncio.run(beside_five_uploads()) == status


def test_another_event_loop_has_turns_of_its_own() -> None:
    """A server runs an app on one event loop. Tests run it on several, and some at one time."""

    async def five_here_and_one_elsewhere() -> int | None:
        guard = _Guard()
        held = guard.five("held")
        await asyncio.sleep(0.05)
        answer = await asyncio.to_thread(asyncio.run, _in_time(guard.upload("elsewhere")))
        guard.let_go.set()
        await asyncio.wait(held)
        return answer

    assert asyncio.run(five_here_and_one_elsewhere()) == 200
