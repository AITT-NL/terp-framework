"""How long the audit log is kept: ``AuditPolicy(retention_days=...)`` put to work (ADR 0268).

Two numbers have to agree before a row goes. One is what the running code declares. The other
is what ``terp migrate upgrade`` recorded in ``audit_retention``, and the database refuses to
delete a row that is younger. So a forgotten migration step, or a release that declares another
number, can only keep rows for longer.

The audit sink removes, on its way: the first audited write of a day looks for rows past their
time and deletes at most :data:`BATCH` of them in its own transaction. While a batch is full the
next transaction goes on. No job or thread is needed, and a change that is rolled back puts its
batch back.
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import timedelta
from typing import Final

from sqlalchemy import Executable, delete, func, literal_column, text, type_coerce
from sqlalchemy.dialects import postgresql, sqlite
from sqlmodel import Session, case, col, select

from terp.core import AuditAction, AuditPolicy, AuditRecord, UtcDateTime
from terp.core.runtime import register_runtime_seam

from terp.capabilities.audit.models import AuditEvent, AuditRetention

_logger = logging.getLogger("terp.capabilities.audit.retention")

#: How many rows one transaction removes at most.
BATCH: Final = 1000

#: How long a process waits before it looks for old rows, or warns, again.
_REST_SECONDS: Final = 86_400.0

#: The most days that count: a thousand years. The table holds its number to the same limit.
_MOST_DAYS: Final = 365_000

#: The one row of ``audit_retention``.
_ROW: Final = uuid.UUID("0268a0d1-0000-4000-8000-000000000001")

_INSERTS: Final = {"postgresql": postgresql.insert, "sqlite": sqlite.insert}

#: Where a session keeps the transaction that already removed a batch.
_REMOVED_IN: Final = "terp.audit.retention.removed_in"

#: The databases whose triggers go by a recorded number (revision c41e7f0a96d2).
DIALECTS: Final = tuple(_INSERTS)

#: The database's own words for the moment a first or a lower number starts to count.
_IN_A_WEEK: Final = {
    "postgresql": "now() + interval '7 days'",
    "sqlite": "datetime('now', '+7 days')",
}

#: What a change of the number does first. Reading the table goes on meanwhile.
_LOCKS: Final[dict[str, tuple[Executable, ...]]] = {
    "postgresql": (text("LOCK TABLE audit_retention IN EXCLUSIVE MODE"),),
    "sqlite": (),
}

# When this process looks for old rows again, and when it warns again, on `time.monotonic()`.
_look_at: float = 0.0
_warn_at: float = 0.0


def _capture() -> tuple[float, float]:
    return _look_at, _warn_at


def _restore(state: tuple[float, float]) -> None:
    global _look_at, _warn_at
    _look_at, _warn_at = state


def reset_audit_retention_runtime() -> None:
    """Look for old rows at the next write (the composition-root/test baseline)."""
    _restore((0.0, 0.0))


register_runtime_seam(
    "audit_retention",
    capture=_capture,
    restore=_restore,
    reset=reset_audit_retention_runtime,
)


def declared_days(policy: AuditPolicy) -> int | None:
    """The days *policy* keeps the audit log, ``None`` for ever, a thousand years at most.

    A policy that is switched off writes no audit row, so it removes none either.
    """
    if not policy.enabled or policy.retention_days is None:
        return None
    return min(policy.retention_days, _MOST_DAYS)


def record_days(days: int | None, dialect: str) -> tuple[Executable, ...]:
    """The statements, for one transaction, that record *days*; ``None`` records that all is kept.

    On PostgreSQL the first one locks the table. Without it the change would wait for the row as
    long as writes that overlap go on removing, because each of them shares it with the next.
    With it, the next write that looks for old rows waits for the change, and then goes by it.

    A first or a lower number starts to count in seven days, so there is time to take it back.
    A higher one changes nothing about when, and the same one writes nothing.
    """
    lock = _LOCKS[dialect]
    if days is None:
        return (*lock, delete(AuditRetention))
    now, in_a_week = func.now(), literal_column(_IN_A_WEEK[dialect])
    new = _INSERTS[dialect](AuditRetention).values(
        id=_ROW, created_at=now, updated_at=now, version=1, days=days, starts_at=in_a_week
    )
    lower = new.excluded.days < AuditRetention.days
    recorded = new.on_conflict_do_update(
        index_elements=["id"],
        set_={
            "updated_at": new.excluded.updated_at,
            # Written out, because an older SQLAlchemy leaves a placeholder for a value here in a script.
            "version": col(AuditRetention.version) + literal_column("1"),
            "days": new.excluded.days,
            "starts_at": case((lower, new.excluded.starts_at), else_=AuditRetention.starts_at),
        },
        where=col(AuditRetention.days) != new.excluded.days,
    )
    return (*lock, recorded)


def _warn(message: str, *values: object) -> None:
    """Say *message*, once a day in each process: a backlog looks for old rows at every write."""
    global _warn_at
    if time.monotonic() >= _warn_at:
        _warn_at = time.monotonic() + _REST_SECONDS
        _logger.warning(message, *values)


def remove_old_rows(session: Session, policy: AuditPolicy) -> AuditRecord | None:
    """Delete one batch of rows past their time; return the record that says so, if any went.

    It runs in the caller's transaction and never commits. It does nothing without a declared
    number, nothing for a day after a look that left nothing to do, and nothing in a transaction
    that already removed a batch: who saves many changes at once waits for one.
    """
    global _look_at
    declared = declared_days(policy)
    if declared is None or time.monotonic() < _look_at:
        return None
    transaction = session.get_transaction()
    if session.info.get(_REMOVED_IN) is transaction:
        return None
    # Set before the first statement: an error of the database then costs one write a day.
    _look_at = time.monotonic() + _REST_SECONDS
    now = type_coerce(func.now(), UtcDateTime())
    # Shared, so that nobody changes the number between this look and the deletion: the
    # database would then refuse the deletion, and with it the caller's change.
    found = session.exec(
        select(AuditRetention.days, AuditRetention.starts_at, now).with_for_update(read=True),
        execution_options={"autoflush": False},
    ).first()
    if found is None:
        _warn(
            "audit_retention_not_recorded: the control plane keeps the audit log for %s days, and "
            "the database does not know it, so nothing is removed. Run terp migrate upgrade "
            "(ADR 0268)",
            declared,
        )
        return None
    recorded, starts_at, today = found
    if recorded > declared:
        _warn(
            "audit_retention_not_recorded: the control plane keeps the audit log for %s days, and "
            "the database for %s, so that is how long it is kept. Run terp migrate upgrade "
            "(ADR 0268)",
            declared,
            recorded,
        )
    if starts_at > today:
        return None
    older_than = today - timedelta(days=max(declared, recorded))
    # Two statements, so that the rows are chosen once. As a query inside the DELETE they can be
    # chosen again for every row, when that is how PostgreSQL plans the join.
    old = session.exec(
        select(AuditEvent.id)
        .where(col(AuditEvent.created_at) < older_than)
        .order_by(col(AuditEvent.created_at))
        .limit(BATCH)
        .with_for_update(skip_locked=True),
        execution_options={"autoflush": False},
    ).all()
    if not old:
        return None
    result = session.execute(  # arch-allow-mutations-emit-audit: the audit log's own retention; the sink records each batch, and BaseService has no write for rows of the log itself
        delete(AuditEvent).where(col(AuditEvent.id).in_(old)),
        execution_options={"synchronize_session": False, "autoflush": False},
    )
    session.info[_REMOVED_IN] = transaction
    # Only now: a deletion that the database refuses would otherwise be tried with every write.
    if len(old) == BATCH:
        _look_at = 0.0
    # Another write can have removed the same rows first, on SQLite, which locks no row.
    if not result.rowcount:
        return None
    return AuditRecord(
        action=AuditAction.DELETED,
        target_type=AuditEvent.__name__,
        target_id="retention",
        payload={"removed": result.rowcount, "older_than": older_than.isoformat()},
    )


__all__ = [
    "BATCH",
    "DIALECTS",
    "declared_days",
    "record_days",
    "remove_old_rows",
    "reset_audit_retention_runtime",
]
