"""Lazy SQLAlchemy engine construction (internal).

Kept out of the public surface so the engine, pool, and URL handling can be
refactored freely. Public code reaches the database only through
:data:`terp.core.db.SessionDep`.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, event
from typing import Any

from sqlalchemy.pool import NullPool
from sqlmodel import create_engine

from terp.core.config import settings

_engine: Engine | None = None


def _engine_options(database_url: str) -> dict[str, object]:
    """Engine kwargs: connection-pool tuning for a server DB; SQLite keeps its defaults.

    Pool sizing / recycling / pre-ping apply to a server database (Postgres, MySQL,
    …). SQLite (dev / test, often in-memory) keeps SQLAlchemy's default pool —
    ``pool_size`` / ``max_overflow`` do not apply to it, and recycling an in-memory
    connection would discard the database.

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


def _enable_sqlite_references(connection: sqlite3.Connection, _record: object) -> None:
    """SQLite ignores the foreign key pragma inside a transaction."""
    previous = connection.autocommit
    try:
        connection.autocommit = True
        connection.execute("PRAGMA foreign_keys=ON").close()
    finally:
        connection.autocommit = previous


def _build(url: str, **options: Any) -> Engine:
    """The one call to ``create_engine`` in the platform.

    Both engine shapes below go through it. Two call sites would be two places to change
    when an option has to hold for every engine the platform opens, and two findings for
    the rule that says engine construction belongs in exactly one module.

    ``hide_parameters`` is one such option. Without it, every error SQLAlchemy raises
    repeats the statement's parameters (``[parameters: (..., 'person@example.test')]``),
    and an error no service handles is written to the log with its traceback; the
    parameters are the row's values, a declared personal field's among them (ADR 0190).
    """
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
