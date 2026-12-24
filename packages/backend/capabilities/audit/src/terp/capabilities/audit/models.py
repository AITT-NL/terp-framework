"""The append-only audit log table — the durable record behind the core seam — and how long it is kept.

A row is one immutable fact: *actor* performed *action* on *target* during request
*request_id*, at *created_at*. It is written **only** by
:func:`terp.capabilities.audit.sink.persist_audit` (the sink ``create_app`` wires
into the core audit seam) and never updated, so it can answer "who did what, when" long
after the fact. A row is deleted only when the app declares ``AuditPolicy(retention_days=...)``
and the row is older than that; without a declared value every row stays (ADR 0268). The
database refuses everything else.

:class:`AuditRetention` holds the number the database goes by. ``terp migrate upgrade`` writes
it, as the owner of the tables, and the database refuses it to every other role.

Append-only by design, it composes :class:`~terp.core.UUIDPrimaryKeyMixin` rather
than ``BaseTable``: there is no ``updated_at`` (rows never change) and no
optimistic-concurrency ``version`` (there is no concurrent write to a row). The
``action`` column is a plain string (the :class:`~terp.core.AuditAction` value) so
this low-layer capability needs no higher-layer enum.

``actor_id`` is an FK-less UUID on purpose: like the access capability's grant,
this leaf must not import the higher-layer user table it references, so it stays
something everything above it can depend on (never the reverse).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, ClassVar

from sqlalchemy import JSON, CheckConstraint
from sqlmodel import Column, Field, SQLModel

from terp.core import BaseTable, RowAccess, UtcDateTime, UUIDPrimaryKeyMixin


def _utc_now() -> datetime:
    """UTC ``now`` provider for this non-``BaseTable`` append-only row."""
    return datetime.now(UTC)


class AuditEvent(UUIDPrimaryKeyMixin, SQLModel, table=True):  # arch-allow-table-models-use-base-table: append-only audit log has no updated_at/version by design (see module docstring)
    __tablename__ = "audit_event"
    row_access: ClassVar[RowAccess] = RowAccess.shared(
        reason="the trail is read only through the audit routes, by the people who review it"
    )

    action: str = Field(max_length=16, index=True)
    target_type: str = Field(max_length=128, index=True)
    target_id: str = Field(max_length=128, index=True)
    actor_id: uuid.UUID | None = Field(default=None, index=True)
    request_id: str | None = Field(default=None, max_length=64, index=True)
    payload: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    # The declared business rules that judged the write, each id with its revision's content
    # hash (ADR 0230): which revision of a limit held a row on the day it was written.
    rules: dict[str, str] | None = Field(default=None, sa_column=Column(JSON))
    created_at: datetime = Field(
        default_factory=_utc_now,
        sa_type=UtcDateTime(),  # type: ignore[call-overload]
        nullable=False,
        index=True,
    )


class AuditRetention(BaseTable, table=True):
    """At most one row: how long the audit log is kept, as the owner recorded it (ADR 0268)."""

    __tablename__ = "audit_retention"
    row_access: ClassVar[RowAccess] = RowAccess.shared(
        reason="one setting of the whole app, written by terp migrate upgrade and nobody else"
    )
    # A thousand years: the longest time both databases can count back from today.
    __table_args__ = (CheckConstraint("days BETWEEN 1 AND 365000", name="days"),)

    #: A row of the audit log may be deleted when it is older than this.
    days: int
    #: No row may be deleted before this moment.
    starts_at: datetime = Field(
        sa_type=UtcDateTime(),  # type: ignore[call-overload]
        nullable=False,
    )


__all__ = ["AuditEvent", "AuditRetention"]
