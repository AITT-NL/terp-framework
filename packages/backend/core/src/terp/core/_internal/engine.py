"""Lazy SQLAlchemy engine construction (internal).

Kept out of the public surface so the engine, pool, and URL handling can be
refactored freely. Public code reaches the database only through
:data:`terp.core.db.SessionDep`.
"""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

import anyio.from_thread
import anyio.to_thread
from anyio.lowlevel import RunVar
from sqlalchemy import Engine, event, make_url
from typing import Any

from sqlalchemy.pool import NullPool, QueuePool
from sqlmodel import create_engine

from terp.core.config import settings

_engine: Engine | None = None


class _ThreadLimit:
    """An event loop's limit of threads, one higher for each thread that waits for a connection.

    It is read and changed on that event loop only, so it needs no lock.
    """

    def __init__(self) -> None:
        self._limiter = anyio.to_thread.current_default_thread_limiter()
        self._of_the_app = self._limiter.total_tokens
        self._waiting = 0

    def count(self, change: int) -> None:
        if self._limiter.total_tokens != self._of_the_app + self._waiting:
            # The app set a limit since the last change here, and that is the one to keep.
            self._of_the_app = self._limiter.total_tokens
        self._waiting += change
        self._limiter.total_tokens = self._of_the_app + self._waiting


_thread_limit: RunVar[_ThreadLimit] = RunVar("terp_thread_limit")


async def _count(change: int) -> None:
    """Change the limit of the event loop that this runs on."""
    try:
        limit = _thread_limit.get()
    except LookupError:
        limit = _ThreadLimit()
        _thread_limit.set(limit)
    limit.count(change)


def _event_loop_of_this_thread() -> asyncio.AbstractEventLoop | None:
    """The event loop that started this thread through AnyIO; ``None`` for any other thread.

    AnyIO keeps it for its own ``from_thread`` functions, which all wait for the event loop.
    Where it no longer does, the pool waits as SQLAlchemy does, and
    ``test_waiting_for_a_connection.py`` fails.
    """
    started_by = getattr(anyio.from_thread, "threadlocals", None)
    token = getattr(started_by, "current_token", None)
    loop = getattr(token, "native_token", token)  # before AnyIO 4.11 the event loop itself
    return loop if isinstance(loop, asyncio.AbstractEventLoop) else None


def _tell(loop: asyncio.AbstractEventLoop, change: int) -> None:
    """Have *loop* change its limit, without waiting for it."""
    with suppress(RuntimeError):  # the event loop has ended, and its limit with it
        # In a task: where sniffio is installed, AnyIO finds the event loop only in one.
        loop.call_soon_threadsafe(lambda: loop.create_task(_count(change)))


@contextmanager
def _waiting() -> Iterator[None]:
    """While this thread waits, it does not count for the server's limit of threads (ADR 0279).

    The event loop is told so, at the start and at the end, and changes the limit in that order.
    This thread never waits for it: the event loop may itself be waiting for a lock that this
    thread holds.
    """
    loop = _event_loop_of_this_thread()
    if loop is None:  # a command's thread, for one: it has no limit to change, and only waits
        yield
        return
    _tell(loop, 1)
    try:
        yield
    finally:
        _tell(loop, -1)


class _Queue(getattr(QueuePool, "_queue_class", object)):
    """The queue of a pool's free connections, in which a waiting thread does not count.

    SQLAlchemy names the hook for it with an underscore. In a version without the hook the
    pool waits as SQLAlchemy does, and ``test_waiting_for_a_connection.py`` fails.
    """

    def get(self, block: bool = True, timeout: float | None = None) -> Any:
        try:
            return super().get(False)
        except Exception:  # nothing is free; the class of it is private to SQLAlchemy
            if not block:
                raise
        with _waiting():
            return super().get(True, timeout)


class _Pool(QueuePool):
    """SQLAlchemy's pool of several connections, with that queue."""

    __module__ = QueuePool.__module__  # its logger stays below "sqlalchemy.pool"
    _queue_class = _Queue


def _engine_options(database_url: str) -> dict[str, object]:
    """Engine kwargs: connection-pool tuning for a server DB; SQLite keeps its own numbers.

    Pool sizing / recycling / pre-ping apply to a server database (Postgres, MySQL,
    …). SQLite (dev / test) keeps SQLAlchemy's own numbers, and recycling a connection to
    a database in memory would discard it. Which pool it has is decided in :func:`_build`:
    a file has the framework's (ADR 0279), a database in memory the one SQLAlchemy gives it.

    A PostgreSQL database additionally receives a per-session ``statement_timeout``
    (``DB_STATEMENT_TIMEOUT_MS``) on every pooled connection, so one runaway query
    cannot hold a worker + connection forever; other server databases apply their
    equivalent knob at the database/DSN level.

    The ``per-module`` schema layout (ADR 0070) is a PostgreSQL feature: any other
    dialect fails closed here, at engine construction, so a misconfigured deployment
    never opens a connection against a layout its database cannot express.
    """
    if settings.DB_SCHEMA_LAYOUT == "per-module" and not database_url.startswith("postgresql"):
        raise RuntimeError(
            "DB_SCHEMA_LAYOUT='per-module' requires a PostgreSQL DATABASE_URL; "
            "schemas are a PostgreSQL feature (ADR 0070)"
        )
    if database_url.startswith("sqlite"):
        return {"echo": False}
    options: dict[str, object] = {
        "echo": False,
        "pool_pre_ping": settings.DB_POOL_PRE_PING,
        "pool_size": settings.DB_POOL_SIZE,
        "max_overflow": settings.DB_MAX_OVERFLOW,
        "pool_timeout": settings.DB_POOL_TIMEOUT,
        "pool_recycle": settings.DB_POOL_RECYCLE,
    }
    if database_url.startswith("postgresql") and settings.DB_STATEMENT_TIMEOUT_MS > 0:
        options["connect_args"] = {
            "options": f"-c statement_timeout={settings.DB_STATEMENT_TIMEOUT_MS}"
        }
    return options


def _outside_a_transaction(connection: sqlite3.Connection, pragma: str) -> None:
    """Inside a transaction SQLite ignores the foreign key pragma, and refuses the synchronous one."""
    previous = connection.autocommit
    try:
        connection.autocommit = True
        connection.execute(pragma).close()
    finally:
        connection.autocommit = previous


def _enable_sqlite_references(connection: sqlite3.Connection, _record: object) -> None:
    _outside_a_transaction(connection, "PRAGMA foreign_keys=ON")


def _do_not_wait_for_the_disk(connection: sqlite3.Connection, _record: object) -> None:
    """For a database that goes away with its test: what a power cut would lose, nobody reads.

    Without it every commit waits until the disk confirms the write. A suite with a database
    per test then spends most of its time waiting, and a mutation check runs that suite once
    for each mutant.
    """
    _outside_a_transaction(connection, "PRAGMA synchronous=OFF")


def _build(url: str, **options: Any) -> Engine:
    """The one call to ``create_engine`` in the platform.

    Both engine shapes below go through it. Two call sites would be two places to change
    when an option has to hold for every engine the platform opens, and two findings for
    the rule that says engine construction belongs in exactly one module.

    ``hide_parameters`` is one such option. Without it, every error SQLAlchemy raises
    repeats the statement's parameters (``[parameters: (..., 'person@example.test')]``),
    and an error no service handles is written to the log with its traceback; the
    parameters are the row's values, a declared personal field's among them (ADR 0190).

    The pool is another: where SQLAlchemy would take its ``QueuePool``, for a server and for
    a SQLite file, a thread that waits in it does not count (ADR 0279).
    """
    if "poolclass" not in options:
        target = make_url(url)
        if target.get_dialect().get_pool_class(target) is QueuePool:
            options["poolclass"] = _Pool
    engine = create_engine(url, hide_parameters=True, **options)
    if engine.dialect.name == "sqlite":
        # A pool can replace a connection at any time. Each new one starts with its
        # own setting, including the connections used by terp_module_db.
        event.listen(engine, "connect", _enable_sqlite_references)
    return engine


def get_engine() -> Engine:
    """Return the process-wide engine, creating it on first use."""
    global _engine
    if _engine is None:
        _engine = _build(settings.DATABASE_URL, **_engine_options(settings.DATABASE_URL))
    return _engine


def maintenance_engine(url: str) -> Engine:
    """An autocommit engine for a server-level statement, pooling nothing.

    ``CREATE DATABASE`` and ``DROP DATABASE`` cannot run inside a transaction, and they
    are addressed at the server rather than at the application's database -- so neither
    the process-wide engine nor a session can carry them. This is the only other shape
    of engine the platform builds, and it is built here for the same reason the cached
    one is: engine construction is this module's job, so the scan finds one place that
    does it rather than one per caller.

    ``NullPool`` because the caller's next act is usually to drop the very database a
    pooled connection would still be holding open.
    """
    return _build(url, isolation_level="AUTOCOMMIT", poolclass=NullPool)


@contextmanager
def _isolated_test_database(path: Path) -> Iterator[Engine]:
    """Bind all users of get_engine to a disposable database for this test."""
    with _isolated_test_engine(f"sqlite:///{path}") as engine:
        yield engine


@contextmanager
def _isolated_test_engine(url: str) -> Iterator[Engine]:
    """Use a test-owned clone for the lifetime of the calling fixture."""
    global _engine
    previous = _engine
    isolated = _build(url)
    if isolated.dialect.name == "sqlite":
        event.listen(isolated, "connect", _do_not_wait_for_the_disk)
    _engine = isolated
    try:
        yield isolated
    finally:
        _engine = previous
        isolated.dispose()


def reset_engine() -> None:
    """Dispose and clear the cached engine (used by tests)."""
    global _engine
    if _engine is not None:
        _engine.dispose()
        _engine = None


__all__ = ["get_engine", "maintenance_engine", "reset_engine"]
