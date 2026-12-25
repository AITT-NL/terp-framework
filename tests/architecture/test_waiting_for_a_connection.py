"""A request that waits for a database connection holds no thread that the others need (ADR 0279).

Every step of a request runs in a thread and gives the thread back, while its session keeps the
connection until the end. So the requests that wait for a connection may never take the last
thread: the ones that have a connection need it for their next step. The apps here have one
connection and two threads, and get four requests in the same moment.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import threading
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from pathlib import Path
from typing import Any

import anyio
import anyio.from_thread
import anyio.to_thread
import httpx
import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, exc, text
from sqlalchemy.pool import NullPool, QueuePool
from sqlmodel import Field, SQLModel, select

from terp.core import (
    EDITOR,
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    ModuleSpec,
    Policy,
    Principal,
    SessionDep,
    WriteSessionDep,
    create_app,
    emit_disclosure,
    settings,
)
from terp.core._internal import engine as engine_module

_CALLER = Principal(id=uuid.uuid4(), role=EDITOR)
_THREADS = 2


class _Note(BaseTable, table=True):
    __tablename__ = "waiting_note"
    title: str = Field(max_length=80)


class _NoteCreate(BaseSchema):
    title: str = Field(max_length=80)


class _Notes(BaseService[_Note, _NoteCreate, BaseUpdateSchema]):
    model = _Note


def _one_connection(url: str, monkeypatch: pytest.MonkeyPatch, **pool: Any) -> Engine:
    """The process's engine, built as the platform builds it, with a pool of one connection."""
    options = {"pool_size": 1, "max_overflow": 0, "pool_timeout": 2, **pool}
    engine = engine_module._build(url, **{**engine_module._engine_options(url), **options})
    monkeypatch.setattr(engine_module, "_engine", engine)
    SQLModel.metadata.create_all(engine, tables=[_Note.__table__])
    return engine


@pytest.fixture
def engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    built = _one_connection(f"sqlite:///{tmp_path / 'app.db'}", monkeypatch)
    yield built
    built.dispose()


@pytest.fixture
def limits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The limit of threads after each change that a wait made, in their order."""
    seen: list[float] = []
    count = engine_module._ThreadLimit.count

    def counted(limit: engine_module._ThreadLimit, change: int) -> None:
        count(limit, change)
        seen.append(_limiter().total_tokens)

    monkeypatch.setattr(engine_module._ThreadLimit, "count", counted)
    return seen


def _app() -> FastAPI:
    """A module whose guard reads the database, as one that looks its caller up does."""
    router = APIRouter()

    @router.get("/", response_model=int)
    def count(session: SessionDep) -> int:
        return len(session.exec(select(_Note.id)).all())

    @router.post("/", status_code=201, response_model=uuid.UUID)
    def add(body: _NoteCreate, session: WriteSessionDep) -> uuid.UUID:
        return _Notes().create(session, body).id

    @router.get("/disclosed", response_model=int)
    def disclosed(session: SessionDep) -> int:
        session.close()
        emit_disclosure(target_type="note", target_id="all")
        return len(session.exec(select(_Note.id)).all())

    def caller(session: SessionDep) -> Principal:
        session.exec(select(_Note.id)).first()
        return _CALLER

    return create_app(
        [ModuleSpec(name="notes", router=router, policy=Policy.default())],
        principal_provider=caller,
        audit_sink=lambda session, record, policy: session.exec(select(_Note.id)).first(),
    )


def _limiter() -> anyio.CapacityLimiter:
    return anyio.to_thread.current_default_thread_limiter()


def _served[T](scenario: Callable[[], Awaitable[T]]) -> T:
    """Run *scenario* on an event loop with two threads, and hold that it has two at the end."""

    async def run() -> T:
        _limiter().total_tokens = _THREADS
        result = await scenario()
        assert _limiter().total_tokens == _THREADS, "the limit of threads is what it was"
        return result

    return asyncio.run(run())


@contextlib.asynccontextmanager
async def _client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


_ASKED = {
    "reads": [("GET", "/api/v1/notes/")] * 4,
    "writes": [("POST", "/api/v1/notes/")] * 4,
    "a-second-session": [("GET", "/api/v1/notes/disclosed")] * 4,
}


@pytest.mark.parametrize("kind", _ASKED)
def test_requests_that_arrive_together_are_all_answered(
    kind: str, terp_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """More of them than there are threads, and one connection for all."""
    built = _one_connection(terp_db_url, monkeypatch)
    app = _app()

    async def together() -> list[int]:
        async with _client(app) as client:
            answers = await asyncio.gather(
                *(
                    client.request(method, path, json={"title": "one"} if method == "POST" else None)
                    for method, path in _ASKED[kind]
                )
            )
            return [answer.status_code for answer in answers]

    try:
        assert _served(together) == [201 if kind == "writes" else 200] * 4
    finally:
        built.dispose()


def test_the_process_is_alive_while_every_thread_is_taken(engine: Engine) -> None:
    """A health check that waits behind the requests gives up on a server that is not ill."""
    app = _app()

    async def ask() -> int | None:
        async with _client(app) as client:
            for _ in range(_THREADS):
                _limiter().acquire_on_behalf_of_nowait(object())
            with anyio.move_on_after(5):
                return (await client.get("/health/live")).status_code
            return None

    assert _served(ask) == 200


async def _in_line(
    work: Callable[..., Any], *args: Any, abandon_on_cancel: bool = False
) -> asyncio.Future[Any]:
    """*work* in a thread that waits for the one connection, and is seen not to count."""
    waiting = asyncio.ensure_future(
        anyio.to_thread.run_sync(work, *args, abandon_on_cancel=abandon_on_cancel)
    )
    while _limiter().total_tokens == _THREADS and not waiting.done():
        await asyncio.sleep(0.001)
    assert _limiter().total_tokens == _THREADS + 1, "one thread waits, so there is one more"
    return waiting


def _use(engine: Engine) -> int:
    with engine.connect() as connection:
        return connection.execute(text("SELECT 1")).scalar_one()


def test_a_thread_that_waits_for_a_connection_does_not_count(engine: Engine) -> None:
    async def scenario() -> int:
        held = engine.connect()
        waiting = await _in_line(_use, engine)
        held.close()
        return await waiting

    assert _served(scenario) == 1


def test_the_limit_changes_in_a_task_of_the_event_loop(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An app may have sniffio installed, for instance through another package. AnyIO then asks it
    which event loop runs, and it knows that only in a task."""
    in_a_task: list[bool] = []
    count = engine_module._ThreadLimit.count

    def counted(limit: engine_module._ThreadLimit, change: int) -> None:
        count(limit, change)
        in_a_task.append(asyncio.current_task() is not None)

    monkeypatch.setattr(engine_module._ThreadLimit, "count", counted)

    async def scenario() -> int:
        held = engine.connect()
        waiting = await _in_line(_use, engine)
        held.close()
        return await waiting

    assert _served(scenario) == 1
    assert in_a_task == [True, True]


@pytest.mark.parametrize("missing", ["threadlocals", "current_token"])
def test_a_thread_waits_on_an_anyio_that_does_not_name_its_event_loop(
    missing: str, engine: Engine, monkeypatch: pytest.MonkeyPatch, limits: list[float]
) -> None:
    named = None if missing == "threadlocals" else object()
    monkeypatch.setattr(anyio.from_thread, "threadlocals", named)
    held = engine.connect()
    release = threading.Timer(0.1, held.close)
    release.start()
    assert _served(lambda: anyio.to_thread.run_sync(_use, engine)) == 1
    release.join()
    assert limits == []


def test_the_time_out_is_sqlalchemy_s_own_and_leaves_the_limit_as_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limits: list[float]
) -> None:
    built = _one_connection(f"sqlite:///{tmp_path / 'app.db'}", monkeypatch, pool_timeout=0.3)

    async def scenario() -> float:
        with built.connect():
            started = time.monotonic()
            with pytest.raises(exc.TimeoutError, match="QueuePool limit of size 1 overflow 0"):
                await anyio.to_thread.run_sync(_use, built)
            return time.monotonic() - started

    took = _served(scenario)
    built.dispose()
    assert took >= 0.3
    assert limits == [_THREADS + 1, _THREADS]


def test_a_wait_that_breaks_off_leaves_the_limit_as_it_was(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, limits: list[float]
) -> None:
    async def scenario() -> None:
        def broken(timeout: float) -> None:
            raise MemoryError

        monkeypatch.setattr(engine.pool._pool.not_empty, "wait", broken)
        with engine.connect(), pytest.raises(MemoryError):
            await anyio.to_thread.run_sync(_use, engine)

    _served(scenario)
    assert limits == [_THREADS + 1, _THREADS]


def test_a_free_connection_leaves_the_event_loop_alone(engine: Engine, limits: list[float]) -> None:
    """The ordinary request takes no extra step."""
    assert _served(lambda: anyio.to_thread.run_sync(_use, engine)) == 1
    assert limits == []


def test_a_pool_that_may_open_a_connection_does_not_wait(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    built = engine_module._build(f"sqlite:///{tmp_path / 'app.db'}")

    def waits(timeout: float) -> None:
        raise MemoryError

    monkeypatch.setattr(built.pool._pool.not_empty, "wait", waits)
    assert _use(built) == 1
    built.dispose()


def test_a_thread_without_an_event_loop_waits_as_before(engine: Engine) -> None:
    """A command, a scheduler, a test: there is no limit of threads to change."""
    held = engine.connect()
    got: list[int] = []
    waiting = threading.Thread(target=lambda: got.append(_use(engine)))
    waiting.start()
    waiting.join(0.1)
    assert waiting.is_alive() and got == []
    held.close()
    waiting.join(10)
    assert got == [1]


def test_a_connection_that_comes_free_needs_no_event_loop(engine: Engine) -> None:
    """While a step of the app keeps the event loop busy, a thread that got its connection goes on."""
    got = threading.Event()

    def use() -> None:
        with engine.connect():
            got.set()

    async def scenario() -> bool:
        held = engine.connect()
        waiting = await _in_line(use)
        held.close()
        went_on = got.wait(5)  # on the event loop's own thread, so nothing else runs there
        await waiting
        return went_on

    assert _served(scenario)


def test_a_wait_does_not_need_the_event_loop_to_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limits: list[float]
) -> None:
    """A thread fills a cache from the database under a lock, and an async route reads the cache.

    While the event loop waits for the lock, the thread still gets as far as its time-out, and
    gives the lock back.
    """
    built = _one_connection(f"sqlite:///{tmp_path / 'app.db'}", monkeypatch, pool_timeout=0.3)
    lock = threading.Lock()
    in_thread, no_more_turns, has_lock = (threading.Event() for _ in range(3))

    def fill() -> None:
        in_thread.set()
        no_more_turns.wait(5)
        with lock:
            has_lock.set()
            _use(built)

    async def scenario() -> bool:
        with built.connect():
            filling = asyncio.ensure_future(anyio.to_thread.run_sync(fill))
            while not in_thread.is_set():
                await asyncio.sleep(0.001)
            no_more_turns.set()
            assert has_lock.wait(5)
            came_free = lock.acquire(timeout=5)
            if came_free:
                lock.release()
            with pytest.raises(exc.TimeoutError):
                await filling
            return came_free

    came_free = _served(scenario)
    built.dispose()
    assert came_free, "the thread that has the lock waits for the event loop, which waits for it"
    assert limits == [_THREADS + 1, _THREADS]


def test_a_wait_that_outlives_its_event_loop_still_gets_its_connection(engine: Engine) -> None:
    """There is no limit left to change then. The connection goes back to the pool as always."""
    got: list[int] = []
    done = threading.Event()

    def use() -> None:
        try:
            got.append(_use(engine))
        finally:
            done.set()

    held = engine.connect()

    async def ends_too_early() -> None:
        _limiter().total_tokens = _THREADS
        await _in_line(use, abandon_on_cancel=True)

    asyncio.run(ends_too_early())
    held.close()
    assert done.wait(10)
    assert got == [1]
    assert engine.pool.checkedout() == 0


def test_a_limit_the_app_sets_while_requests_wait_is_the_one_that_stays(engine: Engine) -> None:
    async def scenario() -> float:
        held = engine.connect()
        waiting = await _in_line(_use, engine)
        _limiter().total_tokens = 7
        held.close()
        await waiting
        settled, _limiter().total_tokens = _limiter().total_tokens, _THREADS
        return settled

    assert _served(scenario) == 7


@pytest.mark.parametrize(
    "url",
    ["postgresql+psycopg://user:pass@db.example/app", "sqlite:///./local.db"],
    ids=["a-server", "a-sqlite-file"],
)
def test_every_pool_of_several_connections_waits_this_way(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SQLAlchemy names the hook for the queue with an underscore. A version that no longer
    reads it leaves the app running as it did before ADR 0279, and is red here."""
    monkeypatch.setattr(settings, "DATABASE_URL", url)
    monkeypatch.setattr(engine_module, "_engine", None)
    pool = engine_module.get_engine().pool
    assert isinstance(pool, QueuePool)
    assert type(pool._pool) is getattr(engine_module, "_Queue", None)
    assert type(pool.recreate()._pool) is type(pool._pool), "also after a dispose"
    assert pool.logger.name.startswith("sqlalchemy.pool."), "where an app looks for it"


def test_a_database_in_memory_keeps_the_pool_that_sqlalchemy_gives_it() -> None:
    assert not isinstance(engine_module._build("sqlite://").pool, QueuePool)


def test_an_engine_that_names_its_own_pool_keeps_it() -> None:
    """A maintenance engine keeps no connection to the database that is dropped next."""
    maintenance = engine_module.maintenance_engine("postgresql+psycopg://user:pass@db.example/app")
    assert isinstance(maintenance.pool, NullPool)


def test_the_app_starts_on_a_sqlalchemy_without_the_hook(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(QueuePool, "_queue_class")
    spec = importlib.util.spec_from_file_location("engine_without_the_hook", engine_module.__file__)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert issubclass(getattr(module, "_Pool", object), QueuePool)


@pytest.mark.parametrize(
    ("connections", "before", "after"),
    [((5, 10), 40, 40), ((20, 20), 40, 65), ((30, 20), 40, 75), ((30, 20), 60, 60)],
    ids=[
        "the-defaults",
        "as-many-connections-as-threads",
        "more-connections-than-threads",
        "a-limit-of-the-app",
    ],
)
def test_the_server_has_more_threads_than_the_pool_has_connections(
    connections: tuple[int, int], before: int, after: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every request that holds a connection can wait for one row. The request that has the row
    locked needs a thread to commit."""
    monkeypatch.setattr(settings, "DB_POOL_SIZE", connections[0])
    monkeypatch.setattr(settings, "DB_MAX_OVERFLOW", connections[1])
    threads: list[float] = []

    async def of_the_app() -> None:
        _limiter().total_tokens = before

    async def limit() -> None:
        threads.append(_limiter().total_tokens)

    router = APIRouter(on_startup=[of_the_app, limit])
    app = create_app([ModuleSpec(name="tuned", router=router, policy=Policy.default())])
    with TestClient(app) as client:
        assert client.portal is not None
        client.portal.call(limit)
    assert (threads[0], threads[-1]) == (before, after)
