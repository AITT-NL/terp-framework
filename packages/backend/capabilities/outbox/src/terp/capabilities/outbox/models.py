"""The durable outbox table — one row per post-commit unit of delivery.

A row is one piece of work the framework promised to deliver *after* the
producing transaction committed: a queued background **job** (``kind="job"``) or a
domain **event** (``kind="event"``). It is written **transactionally, on the
business write's own session** (see :mod:`terp.capabilities.outbox.store`), so the
row commits atomically with the mutation that produced it and a rollback drops both
— the no-dual-write guarantee the dispatcher seam (ADR 0008) was designed for.

The ``locked_by`` / ``locked_until`` pair is this table's own **batch** lease and is
deliberately not the ``terp-cap-leases`` seam (ADR 0095), which the
``no_manual_lease_columns`` rule otherwise requires: a delivery worker claims *many* rows in
one UPDATE because throughput is the whole point here, and a lapsed claim needs no reaper —
there is no domain row whose status a crash stranded, so the next worker simply reclaims it
and re-delivers (at-least-once). The seam grants one resource per statement and earns its
keep on rows where expiry has to be followed by a domain recovery.

Append-only + status updates only: a row is inserted ``pending`` and then only ever
transitions ``pending -> dispatched`` (delivered) or ``pending -> dead_lettered``
(failed ``max_attempts`` times); its ``payload`` (the serialized envelope) never
changes what it says. The one rewrite is ``terp secrets reseal``'s: a sealed value
inside a payload, such as a queued mail's message (ADR 0199), is moved to the current
``SECRET_KEY`` after a rotation, which changes the key it is sealed under and nothing it
holds. Like :class:`~terp.capabilities.audit.AuditEvent` it therefore composes
:class:`~terp.core.UUIDPrimaryKeyMixin` rather than ``BaseTable`` — there is no
optimistic-concurrency ``version`` (the lease, not OCC, arbitrates concurrent
workers) and no ``updated_at`` (the explicit ``dispatched_at`` / ``dead_lettered_at``
stamps are the meaningful timeline). Every caller-influenceable ``str`` column caps
its length so an oversized payload can never break the INSERT.

Beside it, :class:`ScheduleFire`: one row per schedule, the last cron time a scheduler
settled for it (ADR 0191). It lives here because a scheduler's tick is an outbox row: the
record commits in the same transaction as the row the tick enqueued, so a crash leaves both
or neither.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, ClassVar, Final

from sqlalchemy import JSON
from sqlmodel import Column, Field, SQLModel

from terp.core import RowAccess, UtcDateTime, UUIDPrimaryKeyMixin

# The two kinds of work the outbox carries (a plain str column, never a higher-layer
# enum — this leaf stays dependency-light, like AuditEvent.action).
KIND_EVENT: Final[str] = "event"
KIND_JOB: Final[str] = "job"

# The lifecycle a row moves through: inserted ``pending``, then terminally either
# ``dispatched`` (delivered) or ``dead_lettered`` (failed past its retry budget).
STATUS_PENDING: Final[str] = "pending"
STATUS_DISPATCHED: Final[str] = "dispatched"
STATUS_DEAD_LETTERED: Final[str] = "dead_lettered"

# Hard caps so a hostile / oversized value can never break the INSERT or the trail.
_NAME_MAX: Final[int] = 200
_KEY_MAX: Final[int] = 200
_LOCK_MAX: Final[int] = 128
_ERROR_MAX: Final[int] = 2000


def _utc_now() -> datetime:
    """UTC ``now`` provider for this non-``BaseTable`` append-only row."""
    return datetime.now(UTC)


class OutboxMessage(UUIDPrimaryKeyMixin, SQLModel, table=True):  # arch-allow-table-models-use-base-table: append-only delivery infra (like AuditEvent) — the lease, not OCC version/updated_at, arbitrates writers (see module docstring)
    __tablename__ = "outbox_message"
    row_access: ClassVar[RowAccess] = RowAccess.shared(
        reason="delivery infrastructure read by the outbox worker; it holds no one's data"
    )

    kind: str = Field(max_length=8, index=True)  # KIND_EVENT | KIND_JOB
    name: str = Field(max_length=_NAME_MAX, index=True)
    payload: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    idempotency_key: str | None = Field(default=None, max_length=_KEY_MAX, index=True)
    status: str = Field(default=STATUS_PENDING, max_length=16, index=True)
    attempts: int = Field(default=0)
    available_at: datetime = Field(
        default_factory=_utc_now,
        sa_type=UtcDateTime(),  # type: ignore[call-overload]
        nullable=False,
        index=True,
    )
    locked_by: str | None = Field(default=None, max_length=_LOCK_MAX, index=True)  # arch-allow-no-manual-lease-columns: the outbox leases a BATCH of delivery rows in one UPDATE for throughput, and a lapsed one needs no reaper (the next worker simply reclaims it) - the lease seam grants one resource per statement and exists for DOMAIN rows whose status a crash strands
    locked_until: datetime | None = Field(  # arch-allow-no-manual-lease-columns: the outbox leases a BATCH of delivery rows in one UPDATE for throughput, and a lapsed one needs no reaper (the next worker simply reclaims it) - the lease seam grants one resource per statement and exists for DOMAIN rows whose status a crash strands
        default=None,
        sa_type=UtcDateTime(),  # type: ignore[call-overload]
        nullable=True,
    )
    created_at: datetime = Field(
        default_factory=_utc_now,
        sa_type=UtcDateTime(),  # type: ignore[call-overload]
        nullable=False,
        index=True,
    )
    dispatched_at: datetime | None = Field(
        default=None,
        sa_type=UtcDateTime(),  # type: ignore[call-overload]
        nullable=True,
    )
    dead_lettered_at: datetime | None = Field(
        default=None,
        sa_type=UtcDateTime(),  # type: ignore[call-overload]
        nullable=True,
    )
    last_error: str | None = Field(default=None, max_length=_ERROR_MAX)

    def assert_within_column_bounds(self) -> None:
        """Reject a caller-influenced string that exceeds its ``VARCHAR(n)`` column bound.

        SQLite does **not** enforce ``VARCHAR`` length, but PostgreSQL does — so an
        over-length value the SQLite-backed tests silently accept would fail the INSERT
        on PostgreSQL and, because the outbox row rides the business write's own
        transaction (see :mod:`terp.capabilities.outbox.store`), fail that business
        write. Validate up front so the behaviour is identical on every backend: a clear,
        early :class:`ValueError` rather than a vendor-specific mid-transaction failure.
        """
        for column, value, limit in (
            ("name", self.name, _NAME_MAX),
            ("idempotency_key", self.idempotency_key, _KEY_MAX),
        ):
            if value is not None and len(value) > limit:
                raise ValueError(
                    f"outbox message {column!r} is {len(value)} characters, exceeding "
                    f"its {limit}-character column bound (a PostgreSQL INSERT would "
                    f"reject it and fail the business write the row rides)"
                )


class ScheduleFire(SQLModel, table=True):  # arch-allow-table-models-use-base-table: one bookkeeping row per schedule, written by the scheduler inside the write unit of the outbox row it records (ADR 0191) - the compare-and-set on `fires`, not OCC version/updated_at, arbitrates two schedulers
    """The last slot a scheduler settled for one schedule (ADR 0191).

    *name* is the schedule's (the catalog's unique key); *slot* the cron time settled last
    (or, for ``outcome="baseline"``, the moment the ledger first saw the schedule);
    *outcome* what became of it (``fired``, ``late``, ``skipped``, ``baseline``); *fires*
    how many times the row has moved, the token a second scheduler's compare-and-set loses
    on; *recorded_at* when it moved last.
    """

    __tablename__ = "outbox_schedule_fire"
    row_access: ClassVar[RowAccess] = RowAccess.shared(
        reason="scheduler bookkeeping, one row per schedule; it holds no one's data"
    )

    name: str = Field(primary_key=True, max_length=_NAME_MAX)
    slot: datetime = Field(
        sa_type=UtcDateTime(),  # type: ignore[call-overload]
        nullable=False,
    )
    outcome: str = Field(max_length=16)
    fires: int = Field(default=1)
    recorded_at: datetime = Field(
        default_factory=_utc_now,
        sa_type=UtcDateTime(),  # type: ignore[call-overload]
        nullable=False,
    )


__all__ = [
    "KIND_EVENT",
    "KIND_JOB",
    "STATUS_DEAD_LETTERED",
    "STATUS_DISPATCHED",
    "STATUS_PENDING",
    "OutboxMessage",
    "ScheduleFire",
]
