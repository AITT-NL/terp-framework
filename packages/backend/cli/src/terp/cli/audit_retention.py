"""The end of ``terp migrate upgrade``: record how long the audit log is kept (ADR 0268).

The control plane says how long (``AuditPolicy(retention_days=...)``), and the database lets an
older row go only when the owner of the tables recorded the same. This is the one step of a
deploy that runs as that owner, so it is where the two meet. It removes no row itself: the app
does, while it runs.
"""

from __future__ import annotations

import importlib
import os
import pathlib
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from terp.cli._appref import push_app_root
from terp.core import AuditPolicy, ControlPlane

if TYPE_CHECKING:
    from sqlalchemy import Connection, Executable

#: The same reference every other command reads (``terp inspect control-plane``).
_MODULE = "control_plane"

_UNCHANGED = "the number of days the database keeps the audit log stays as it was (ADR 0268)"


def run_migrate(argv: Sequence[str]) -> None:
    """``terp migrate``, with this step at the end of an upgrade."""
    from terp.migrations import migrate_main

    migrate_main(argv, at_head=record_retention)


def _declared(app_root: pathlib.Path | None) -> AuditPolicy | None:
    """The audit policy of the app at *app_root*, ``None`` for an app without a control plane.

    Without an app root it is what the current folder declares.
    """
    from terp.migrations import MigrationError

    # As a full path, because the parent of "." is "." again.
    beside = pathlib.Path(os.path.abspath(app_root)).parent if app_root else pathlib.Path()
    push_app_root(beside)
    try:
        plane = getattr(importlib.import_module(_MODULE), "control_plane", None)
    except (Exception, SystemExit) as exc:  # whatever the app's own code raises on import
        if isinstance(exc, ModuleNotFoundError) and exc.name == _MODULE:
            return None
        raise MigrationError(
            f"audit log: control_plane:control_plane cannot be imported, so {_UNCHANGED}. "
            "terp inspect control-plane shows why"
        ) from exc
    if not isinstance(plane, ControlPlane):
        raise MigrationError(
            "audit log: control_plane:control_plane is not a terp.core.ControlPlane "
            f"(found {type(plane).__name__}), so {_UNCHANGED}"
        )
    return plane.audit


def _why_not(app_root: pathlib.Path | None, dialect: str) -> str:
    """What stands in the way of recording a number here, or nothing."""
    try:
        from terp.capabilities.audit import retention
    except ModuleNotFoundError:
        return "terp.capabilities.audit is not installed"
    if dialect not in retention.DIALECTS:
        return f"the audit log has no triggers on {dialect}"
    return "" if app_root else "no app folder was found: name it with --app-root"


def record_retention(
    app_root: pathlib.Path | None, dialect: str, connection: Connection | None
) -> str:
    """Record the declared days on *connection*, or return the statements when there is none.

    The number stays as it was without a control plane. It does too when it cannot be recorded
    here, and then a declared value is a :class:`~terp.migrations.MigrationError` that says why.
    """
    from terp.migrations import MigrationError

    policy = _declared(app_root)
    if policy is None:
        return ""
    if why := _why_not(app_root, dialect):
        if not policy.enabled or policy.retention_days is None:
            return ""
        raise MigrationError(
            f"audit log: the control plane keeps it for {policy.retention_days} days, and that was "
            f"not recorded, because {why}. So {_UNCHANGED}"
        )
    from terp.capabilities.audit import retention

    days = retention.declared_days(policy)
    if connection is None:
        return _script(retention.record_days(days, dialect), dialect)
    return _record(connection, days)


def _script(statements: Sequence[Executable], dialect: str) -> str:
    from sqlalchemy import make_url

    made = make_url(f"{dialect}://").get_dialect()()
    lines = [
        f"{statement.compile(dialect=made, compile_kwargs={'literal_binds': True})};"
        for statement in statements
    ]
    if len(lines) > 1:  # a lock, which lasts as long as its transaction
        lines = ["BEGIN;", *lines, "COMMIT;"]
    return "\n-- terp migrate: how long the audit log is kept\n" + "\n".join(lines)


def _record(connection: Connection, days: int | None) -> str:
    """Record *days* if they changed; return the line that says what that means."""
    from sqlalchemy import func, select, type_coerce
    from sqlalchemy.exc import DBAPIError

    from terp.capabilities.audit import AuditEvent, AuditRetention, retention
    from terp.core import UtcDateTime
    from terp.migrations import MigrationError

    now = type_coerce(func.now(), UtcDateTime()).label("now")
    try:
        today = connection.execute(select(now)).scalar_one()
        before = connection.execute(select(AuditRetention.days, AuditRetention.starts_at)).first()
        changes = (before.days if before else None) != days
        # A first or a lower number starts a week in which nothing goes, and so does the same
        # one within that week. Counted before the change, which holds up the writes that look.
        old = None
        if days is not None and (before is None or days < before.days or before.starts_at > today):
            past = AuditEvent.created_at < today - timedelta(days=days)
            old = connection.execute(
                select(func.count(), func.min(AuditEvent.created_at)).where(past)
            ).one()
        if changes:
            for statement in retention.record_days(days, connection.dialect.name):
                connection.execute(statement)
        if old is not None:
            starts_at = connection.execute(select(AuditRetention.starts_at)).scalar_one()
            return _waiting(days, starts_at, *old)
    except DBAPIError as exc:
        raise MigrationError(
            f"audit log: the database did not take the declared days, so {_UNCHANGED}. Run terp "
            "migrate upgrade again, as the owner of the tables"
        ) from exc
    if not changes:
        return ""
    if days is None:
        return f"audit log: every row is kept, it was {before.days} days"
    return f"audit log: rows older than {days} days are deleted, it was {before.days} days"


def _waiting(days: int, starts_at: datetime, count: int, oldest: datetime | None) -> str:
    if oldest is None:
        now = "Now no row is that old."
    else:
        rows = "1 row is" if count == 1 else f"{count} rows are"
        now = f"Now {rows} that old, the oldest from {oldest.astimezone(UTC):%Y-%m-%d}."
    return (
        f"audit log: from {starts_at:%Y-%m-%d %H:%M} UTC on, rows older than {days} days are deleted, "
        f"and that cannot be undone. {now} To keep them, declare more days or none "
        "(AuditPolicy.retention_days in the control plane) and run terp migrate upgrade before then."
    )


__all__ = ["record_retention", "run_migrate"]
