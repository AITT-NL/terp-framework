"""The end of ``terp migrate upgrade``: record how long the audit log is kept (ADR 0268).

The control plane says how long (``AuditPolicy(retention_days=...)``), and the database lets an
older row go only when the owner of the tables recorded the same. This is the one step of a
deploy that runs as that owner, so it is where the two meet. It removes no row itself: the app
does, while it runs.
"""

from __future__ import annotations

import importlib
import pathlib
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from terp.cli._appref import push_app_root
from terp.core import AuditPolicy, ControlPlane

if TYPE_CHECKING:
    from sqlalchemy import Connection

#: The same reference every other command reads (``terp inspect control-plane``).
_MODULE = "control_plane"

_UNCHANGED = "the number of days the database keeps the audit log stays as it was (ADR 0268)"


def run_migrate(argv: Sequence[str]) -> None:
    """``terp migrate``, with this step at the end of an upgrade."""
    from terp.migrations import migrate_main

    migrate_main(argv, at_head=record_retention)


def _declared(app_root: pathlib.Path) -> AuditPolicy | None:
    """The audit policy of the app at *app_root*, ``None`` for an app without a control plane."""
    from terp.migrations import MigrationError

    push_app_root(app_root.parent)
    try:
        plane = getattr(importlib.import_module(_MODULE), "control_plane", None)
    except (Exception, SystemExit) as exc:  # whatever the app's own code raises on import
        if isinstance(exc, ModuleNotFoundError) and exc.name == _MODULE:
            return None
        # The kind and not the text, which can repeat a value of the app's settings.
        raise MigrationError(
            f"audit log: control_plane:control_plane cannot be imported ({type(exc).__name__}), "
            f"so {_UNCHANGED}"
        ) from exc
    if not isinstance(plane, ControlPlane):
        raise MigrationError(
            "audit log: control_plane:control_plane is not a terp.core.ControlPlane "
            f"(found {type(plane).__name__}), so {_UNCHANGED}"
        )
    return plane.audit


def record_retention(
    app_root: pathlib.Path | None, dialect: str, connection: Connection | None
) -> str:
    """Record the declared days on *connection*, or return the statement when there is none.

    The number stays as it was when nothing says what it should be: no app root, no control
    plane, no audit package, or a database the audit package has no triggers for.
    """
    if app_root is None:
        return ""
    try:
        from terp.capabilities.audit import retention
    except ModuleNotFoundError:
        return ""
    if dialect not in retention.DIALECTS:
        return ""
    policy = _declared(app_root)
    if policy is None:
        return ""
    days = retention.declared_days(policy)
    if connection is None:
        return _script(retention.record_days(days, dialect), dialect)
    return _record(connection, days)


def _script(statement: object, dialect: str) -> str:
    from sqlalchemy import make_url

    made = make_url(f"{dialect}://").get_dialect()()
    text = statement.compile(dialect=made, compile_kwargs={"literal_binds": True})
    return f"\n-- terp migrate: how long the audit log is kept\n{text};"


def _record(connection: Connection, days: int | None) -> str:
    """Record *days* if they changed; return the line that says what that means."""
    from sqlalchemy import func, select, type_coerce
    from sqlalchemy.exc import DBAPIError

    from terp.capabilities.audit import AuditEvent, AuditRetention, retention
    from terp.core import UtcDateTime
    from terp.migrations import MigrationError

    recorded = select(
        AuditRetention.days, AuditRetention.starts_at, type_coerce(func.now(), UtcDateTime())
    )
    try:
        before = connection.execute(recorded).first()
        if (before.days if before else None) != days:
            connection.execute(retention.record_days(days, connection.dialect.name))
        after = connection.execute(recorded).first()
        if after is None:
            return f"audit log: every row is kept, it was {before.days} days" if before else ""
        _, starts_at, now = after
        if starts_at > now:
            old = select(func.count(), func.min(AuditEvent.created_at)).where(
                AuditEvent.created_at < now - timedelta(days=days)
            )
            return _waiting(days, starts_at, *connection.execute(old).one())
    except DBAPIError as exc:
        said = str(exc.orig).partition("\n")[0]
        raise MigrationError(f"audit log: the database answered {said!r}, so {_UNCHANGED}") from exc
    if before.days == days:
        return ""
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
