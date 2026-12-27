"""``RecoveringStore`` — the lease store as one running recovery sees it.

The reaper undoes a recovery when its lease turns out to be in use, because another worker then has
the work (ADR 0095). But the recovery may end that lease itself: its service gives the lease back
with the row, it takes the lease over to do the work, or it enqueues a job that runs at once and
takes it. Afterwards the lease is gone in the same way, and nothing in the database says who did it.

So while a recovery runs, this stands in for the active store. It ends the recovered lease only by a
forfeit, which matches nothing but the expired grant that the reaper read, and it remembers the
answer. A lease that the worker renewed after all can therefore not be given back by its recovery.
Nor can the recovery take it over: it hears so at once, and never waits for that worker, who may be
about to save the row that the recovery has changed. Everything else goes to the active store.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

from sqlmodel import Session

from terp.core import Lease, LeaseResource, LeaseStore
from terp.core._lease_context import recovering_store


class RecoveringStore(LeaseStore):
    """*store*, with a memory of what became of *lease* while its recovery ran."""

    def __init__(self, store: LeaseStore, lease: Lease) -> None:
        self.clock = store.clock
        self._store = store
        self._lease = lease
        self._granted: set[tuple[str, int]] = set()
        #: Whether the lease ended here, as an expired one. ``None``: nobody tried yet.
        self.ended: bool | None = None

    @contextlib.contextmanager
    def in_place(self) -> Iterator[None]:
        """Stand in for the active store."""
        token = recovering_store.set(self)
        try:
            yield
        finally:
            recovering_store.reset(token)

    def granted(self, lease: Lease) -> bool:
        """Whether it was the recovery that took *lease*, or a job that it ran."""
        return (lease.holder, lease.epoch) in self._granted

    def forfeit(self, session: Session, lease: Lease) -> bool:
        done = self._store.forfeit(session, lease)
        if self._is_recovered(lease):
            self.ended = self.ended or done
        return done

    def release(self, session: Session, lease: Lease) -> bool:
        if self._is_recovered(lease):
            return self.forfeit(session, lease)
        return self._store.release(session, lease)

    def acquire(
        self, session: Session, resource: LeaseResource, *, holder: str, ttl_seconds: float
    ) -> Lease | None:
        recovered = resource == self._lease.resource
        if recovered and not self.ended and not self.forfeit(session, self._lease):
            return None
        lease = self._store.acquire(session, resource, holder=holder, ttl_seconds=ttl_seconds)
        if recovered and lease is not None:
            self._granted.add((lease.holder, lease.epoch))
        return lease

    def renew(self, session: Session, lease: Lease, *, ttl_seconds: float) -> Lease | None:
        return self._store.renew(session, lease, ttl_seconds=ttl_seconds)

    def lease_for(
        self, session: Session, resource: LeaseResource, *, holder: str | None = None
    ) -> Lease | None:
        return self._store.lease_for(session, resource, holder=holder)

    def expired(
        self, session: Session, *, kind: str | None = None, limit: int = 100
    ) -> tuple[Lease, ...]:
        return self._store.expired(session, kind=kind, limit=limit)

    def purge(self, session: Session, *, idle_seconds: float) -> int:
        return self._store.purge(session, idle_seconds=idle_seconds)

    def __getattr__(self, name: str) -> Any:
        """What a store of an app has beside the contract."""
        return getattr(self._store, name)

    def _is_recovered(self, lease: Lease) -> bool:
        """A renewal moves only the expiry. The epoch is not enough: a store that forgets a lease
        at its end starts at 1 again."""
        return replace(lease, expires_at=self._lease.expires_at) == self._lease


__all__ = ["RecoveringStore"]
