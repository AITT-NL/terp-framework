"""What the tests of the audit log's retention share (ADR 0268): databases, rows and a clock."""

from __future__ import annotations

import contextlib
import importlib.util
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import Engine, bindparam, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool
from sqlmodel import Session, col, select

from terp.capabilities.audit import AuditEvent, persist_audit
from terp.core import AuditAction, AuditPolicy, AuditRecord, UtcDateTime
from terp.core._internal.session_guard import WriteGuardedSession, enter_write_unit
from terp.migrations import grant_runtime_role, upgrade

#: What the database says when it refuses to change or delete a row of the audit log.
REFUSED = "append-only"

#: The one row of `audit_retention`, as `terp migrate upgrade` writes it.
_ROW = "0268a0d1000040008000000000000001"

_TABLE = {
    "postgresql": "SELECT count(*) FROM information_schema.tables WHERE table_name = 'audit_retention'",
    "sqlite": "SELECT count(*) FROM sqlite_master WHERE name = 'audit_retention'",
}


def ago(days: float) -> datetime:
    return datetime.now(UTC) - timedelta(days=days)


@contextlib.contextmanager
def migrated(url: str, layout: str = "flat") -> Iterator[Engine]:
    """An engine of the owner on *url*, with the tables of every installed capability."""
    upgrade(url, schema_layout=layout)
    engine = create_engine(url, poolclass=NullPool)
    try:
        yield engine
    finally:
        engine.dispose()


@contextlib.contextmanager
def runtime_role(url: str, layout: str) -> Iterator[Engine]:
    """An engine of a login that `terp migrate grant-runtime` gave the app's own rights."""
    role = f"terp_rt_{uuid.uuid4().hex[:10]}"
    admin = create_engine(url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    runtime = create_engine(make_url(url).set(username=role, password="rt-secret"), poolclass=NullPool)
    try:
        with admin.connect() as conn:
            conn.exec_driver_sql(f"CREATE ROLE \"{role}\" LOGIN PASSWORD 'rt-secret'")
        grant_runtime_role(url, role, schema_layout=layout)
        yield runtime
    finally:
        runtime.dispose()
        with admin.connect() as conn:
            conn.exec_driver_sql(f'DROP OWNED BY "{role}"')
            conn.exec_driver_sql(f'DROP ROLE "{role}"')
        admin.dispose()


def has_retention_table(engine: Engine) -> bool:
    with engine.connect() as conn:
        return conn.exec_driver_sql(_TABLE[engine.dialect.name]).scalar_one() == 1


def record(engine: Engine, days: int, *, started: float = 1) -> None:
    """Record *days* as the owner; the removal started *started* days ago."""
    assert has_retention_table(engine), "nothing records how long the audit log is kept"
    statement = text(
        "INSERT INTO audit_retention (id, created_at, updated_at, version, days, starts_at)"
        " VALUES (:id, :now, :now, 1, :days, :starts_at)"
    ).bindparams(bindparam("now", type_=UtcDateTime()), bindparam("starts_at", type_=UtcDateTime()))
    with engine.begin() as conn:
        conn.exec_driver_sql("DELETE FROM audit_retention")
        conn.execute(
            statement,
            {"id": _ROW, "now": ago(0), "days": days, "starts_at": ago(started)},
        )


def add_rows(engine: Engine, *ages: float) -> None:
    """One row of the audit log for each age in days; its ``target_id`` is that age."""
    with engine.begin() as conn:
        conn.execute(
            AuditEvent.__table__.insert(),
            [
                {
                    "id": uuid.uuid4(),
                    "action": "updated",
                    "target_type": "Old",
                    "target_id": str(age),
                    "created_at": ago(age),
                }
                for age in ages
            ],
        )


def left(engine: Engine) -> list[str]:
    """The ``target_id`` of the rows :func:`add_rows` made that are still there."""
    with Session(engine) as session:
        rows = session.exec(select(AuditEvent.target_id).where(col(AuditEvent.target_type) == "Old"))
        return sorted(rows.all(), key=float)


def removals(engine: Engine) -> list[AuditEvent]:
    """The rows that say what was removed, in the order they were written."""
    with Session(engine) as session:
        return list(
            session.exec(
                select(AuditEvent)
                .where(col(AuditEvent.target_type) == "AuditEvent")
                .order_by(col(AuditEvent.created_at))
            ).all()
        )


def write(engine: Engine, days: int | None) -> None:
    """One audited write of an app that declares *days*."""
    with WriteGuardedSession(engine) as session, enter_write_unit(session):
        persist_audit(
            session,
            AuditRecord(action=AuditAction.UPDATED, target_type="Thing", target_id="1"),
            AuditPolicy(retention_days=days),
        )
        session.commit()


class Clock:
    """The clock a process reads to know when it looks for old rows again."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        assert importlib.util.find_spec("terp.capabilities.audit.retention"), "nothing removes a row"
        from terp.capabilities.audit import retention

        self.seconds = 1_000.0
        monkeypatch.setattr(retention, "time", SimpleNamespace(monotonic=lambda: self.seconds))

    def pass_hours(self, hours: float) -> None:
        self.seconds += hours * 3600
