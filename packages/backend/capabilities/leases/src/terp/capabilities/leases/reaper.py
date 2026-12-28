"""The reaper — the half of expiry that puts the *domain* back, not just the resource.

An expired lease frees a resource. It does not free the work: the row a dead worker left
``claimed``, the run it left ``running``, are still exactly as it left them, and no generic
mechanism can know whether the right recovery is "queue it again", "close it failed" or
"leave it for a human". Only the domain knows, which is why it registers a
:data:`~terp.core.LeaseReaper` for its resource kind
(:func:`~terp.core.register_lease_reaper`) and this module runs it.

One cycle: scan a bounded batch of lapsed leases, and for each one run its registered
recovery and forfeit the lease **in a single transaction**. That atomicity is the reason
:meth:`~terp.core.BaseService._save` is re-entrant — the domain's recovery write joins this
unit instead of committing on its own — and it is what keeps the cycle honest: recovery
without forfeit would re-run every cycle forever, and forfeit without recovery would lose
the only record that the work needs picking up.

The scan is old news by the time a recovery runs: the holder may have renewed or released the
lease since, or a successor may have it. Recovering that work would have it done twice. So the
reaper looks at the lease again before the recovery, and when the lease is in use after it, the
recovery is undone. The forfeit comes last and never waits for a worker, because the reaper then
holds the row that this worker may save next.

A recovery may also end the lease itself: its service gives the lease back with the row, or it
takes the lease over to do the work, or it enqueues a job that runs at once and takes it. That is
a forfeit too, so it is kept. The reaper sees this when the recovery calls the lease functions of
``terp.core`` (:mod:`terp.capabilities.leases.recovering`).

Four outcomes per lease, all of them normal:

* **recovered** — a reaper was registered, it ran, the lease was forfeited.
* **released** — no reaper for this kind, so expiry *was* the whole recovery. That is the
  correct shape for a pure mutex ("at most one active run per pipeline"): there is no row
  to walk back, and the resource simply becomes available. The lease is still forfeited, or
  the scan would return it on every cycle forever.
* **failed** — the reaper raised, or it ended the lease in a way that this module cannot see.
  The lease is left held-and-expired on purpose, so the next cycle tries again; one domain's
  bad recovery never aborts the cycle for the others.
* **skipped** — the lease was not abandoned after all: somebody else renewed it, released it or
  took it, or is busy with it now. Nothing was changed.

Because a lease can be recovered more than once (a crash between recovery and commit, a
reaper that failed after a partial write), a registered reaper must be **idempotent** —
at-least-once applies here exactly as it does to job delivery.
"""

from __future__ import annotations

import contextlib
import logging
from collections import Counter
from dataclasses import dataclass

from sqlmodel import Session

from terp.core import Lease, LeaseError, LeaseStore, active_lease_store, lease_reaper_for

# The recovery write and the forfeit must land together, so the reaper opens one write unit
# and lets the domain's own audited ``_save`` nest inside it (ADR 0038's re-entrancy). The
# scope primitives are _internal so an app module cannot open them to wave a write past the
# audit guard; framework infrastructure legitimately reaches them.
from terp.core._internal.session_guard import commit_validation, enter_write_unit, fresh_write_scope  # arch-allow-no-internal-imports: recovery + forfeit must commit as one unit, so the reaper opens the write unit the domain's audited _save nests into, and in its job one for each lease

from terp.capabilities.leases.recovering import RecoveringStore

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ReapResult:
    """The tally of one reap cycle — what an operator and the CLI both read."""

    scanned: int = 0
    recovered: int = 0
    released: int = 0
    failed: int = 0
    purged: int = 0
    skipped: int = 0

    def __str__(self) -> str:
        return (
            f"scanned={self.scanned} recovered={self.recovered} "
            f"released={self.released} failed={self.failed} purged={self.purged} "
            f"skipped={self.skipped}"
        )


class _InUse(Exception):
    """The lease is not abandoned after all, so what its recovery changed is undone."""


def reap_expired_leases(
    session: Session,
    store: LeaseStore,
    *,
    kind: str | None = None,
    limit: int = 100,
    purge_idle_seconds: float | None = None,
) -> ReapResult:
    """Recover every lapsed lease in one bounded cycle; return the tally.

    *kind* narrows the scan to one resource family (so a deployment can reap a slow domain
    on its own cadence), *limit* bounds the batch, and *purge_idle_seconds* — when given —
    also deletes free lease records untouched for that long, which is what keeps the table
    from growing once per row ever leased. Pass it comfortably above the longest TTL in the
    app: a purged record is re-created at epoch 1, which no surviving holder's stale epoch
    can match, but only if no live holder could still be pointing at it.
    """
    lapsed = store.expired(session, kind=kind, limit=limit)
    outcomes = Counter(_recover_one(session, store, lease) for lease in lapsed)
    purged = (
        store.purge(session, idle_seconds=purge_idle_seconds)
        if purge_idle_seconds is not None
        else 0
    )
    return ReapResult(
        scanned=len(lapsed),
        recovered=outcomes["recovered"],
        released=outcomes["released"],
        failed=outcomes["failed"],
        purged=purged,
        skipped=outcomes["skipped"],
    )


def reap_in_the_job(
    session: Session,
    store: LeaseStore,
    *,
    kind: str | None,
    limit: int,
    purge_idle_seconds: float | None,
) -> ReapResult:
    """The same cycle for the ``leases.reap`` job, whose transaction is the cycle's alone.

    A job is one transaction, and there a failing recovery would take back every recovery
    before it. So the cycle opens a write scope of its own, and commits after each lease as it
    does for the route and the command.
    """
    with fresh_write_scope():
        return reap_expired_leases(
            session, store, kind=kind, limit=limit, purge_idle_seconds=purge_idle_seconds
        )


def _recover_one(session: Session, store: LeaseStore, lease: Lease) -> str:
    """Run *lease*'s registered recovery and forfeit it, atomically; name the outcome."""
    reaper = lease_reaper_for(lease.resource.kind)
    seen = RecoveringStore(active_lease_store() or store, lease)
    with enter_write_unit() as outermost:
        try:
            # In a transaction of the caller only a savepoint can be undone without its work.
            with contextlib.nullcontext() if outermost else session.begin_nested():
                if not _still_expired(session, store, lease):
                    raise _InUse
                if reaper is not None:
                    with seen.in_place():
                        reaper(session, lease)
                # A refused write that the recovery caught still refuses it (ADR 0230).
                commit_validation.raise_refused(session)
                _end(session, store, lease, seen)
            if outermost:
                session.commit()  # arch-allow-mutations-emit-audit: closes the unit the domain's own audited _save already nested into, so recovery and forfeit land together — the audit record comes from the domain's service, not from here
        except Exception as problem:
            if outermost:
                session.rollback()
            details = {"lease_resource": str(lease.resource), "lease_holder": lease.holder}
            if isinstance(problem, _InUse) or not _is_abandoned(session, store, lease, seen):
                told = "the lease was not abandoned after all, so it was left alone"
                if not isinstance(problem, _InUse) and not store.lease_for(session, lease.resource):
                    told = (
                        "the lease ended while its recovery ran, so the recovery was undone; when "
                        "nobody finished or recovered the work, it stays as it is, because no later "
                        "cycle finds this lease"
                    )
                _logger.info(told, extra=details)
                return "skipped"
            # One domain's failing recovery must not abort the cycle for every other kind, and
            # the lease is deliberately left held-and-expired so the next cycle retries it.
            _logger.exception(
                "lease recovery failed; leaving the lease expired for the next cycle",
                extra=details,
            )
            return "failed"
    return "recovered" if reaper is not None else "released"


def _end(session: Session, store: LeaseStore, lease: Lease, seen: RecoveringStore) -> None:
    """Forfeit *lease*, unless its recovery ended it. Raise when somebody else did, or has it."""
    if store.forfeit(session, lease):
        seen.ended = True
        return
    held = store.lease_for(session, lease.resource)
    if seen.ended if held is None else seen.granted(held):
        return
    if held is not None and held.epoch == lease.epoch:
        raise _InUse  # Its worker renewed it, or has the record locked now.
    # Somebody else ended it. Or the recovery did so past the stand-in: then the undo brings the
    # lease back, so only a look after that can tell, and this message is what the log says.
    seen.ended = None
    raise LeaseError(
        "the recovery ended its lease in a way that the reaper cannot see, so it was undone; call "
        "release_lease, forfeit_lease, acquire_lease or hold_lease of terp.core there instead"
    )


def _is_abandoned(
    session: Session, store: LeaseStore, lease: Lease, seen: RecoveringStore
) -> bool:
    """Whether the work is still nobody's after its recovery was undone, so that this is a failure.

    Mostly the lease is there again as it was. When the recovery ended it in a way that the undo
    does not take back (in memory, or in a job with a session of its own), only *seen* knows."""
    return _still_expired(session, store, lease) if seen.ended is None else seen.ended


def _still_expired(session: Session, store: LeaseStore, lease: Lease) -> bool:
    """Whether *lease* is still just as the scan read it: a renewal moves its expiry.

    That asks no clock, which a store that wraps another one can forget to pass on. And it locks
    nothing. A job that the recovery enqueues on the in-process queue runs at once, in a session of
    its own, and usually takes this lease: it would wait for the reaper without end.
    """
    return store.lease_for(session, lease.resource, holder=lease.holder) == lease


__all__ = ["ReapResult", "reap_expired_leases"]
