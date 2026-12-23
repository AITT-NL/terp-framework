"""Remember which version of a row a transaction read by id, so a later write asks for it.

A service reads a row, decides that it may go, and calls ``super().delete``. A session does not
keep a row that nobody holds, so the removal reads it again and could find what somebody saved
in between. ``BaseService`` therefore notes the version of every row it hands out by id, and
``update`` and ``delete`` refuse a row that has another version by then (ADR 0254).

Only the version is kept, never the row: sixteen bytes for a read, until the transaction ends.
"""

from __future__ import annotations

import uuid
from array import array
from bisect import bisect_left
from functools import partial

from sqlalchemy import event
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import InstanceState, QueryContext, SessionTransaction, UOWTransaction
from sqlmodel import Session

from terp.core._commit_validation import commit_validation
from terp.core.base_models import BaseTable
from terp.core.errors import StaleDataError

_INFO_KEY = object()

#: How many reads are kept as they come before they are packed into two sorted arrays.
_PACKED_AT = 1024


class _Versions:
    """The version each row had when this transaction first read it, by the row's hashed key."""

    def __init__(self) -> None:
        self._recent: dict[int, int] = {}
        self._packed: list[tuple[array[int], array[int]]] = []  # oldest first
        # Rows whose version moved on with this unit's knowledge. These win over the reads.
        self._moved: dict[int, int] = {}

    def read(self, key: int, version: int) -> None:
        if key in self._moved:
            return
        self._recent.setdefault(key, version)
        if len(self._recent) == _PACKED_AT:
            rows = sorted(self._recent.items())
            self._packed.append((array("q", (k for k, _ in rows)), array("q", (v for _, v in rows))))
            self._recent = {}

    def get(self, key: int) -> int | None:
        if key in self._moved:
            return self._moved[key]
        for keys, versions in self._packed:
            at = bisect_left(keys, key)
            if at < len(keys) and keys[at] == key:
                return versions[at]
        return self._recent.get(key)

    def move(self, key: int, version: int) -> int | None:
        """Take *version* as the known one; return what :meth:`undo` needs to take it back."""
        before = self._moved.get(key)
        self._moved[key] = version
        return before

    def undo(self, key: int, before: int | None) -> None:
        if before is None:
            self._moved.pop(key, None)
        else:
            self._moved[key] = before


def _versions(session: Session) -> _Versions:
    versions = session.info.get(_INFO_KEY)
    if versions is None:
        versions = session.info[_INFO_KEY] = _Versions()
    return versions


def _stored_row(session: object, entity: object) -> InstanceState | None:
    """The state of a stored row in a real session; None for a stand-in in a test."""
    state = sa_inspect(entity, raiseerr=False)
    stored = isinstance(session, Session) and isinstance(state, InstanceState) and state.has_identity
    return state if stored else None


def note_read(session: Session, entity: BaseTable) -> None:
    """*entity* was handed out by id. The first version read in a transaction is the one that counts."""
    if (state := _stored_row(session, entity)) is not None:
        _versions(session).read(hash(state.key), entity.version)


def version_read(session: Session, model: type[BaseTable], entity_id: uuid.UUID) -> int | None:
    """The version of the row that this transaction read by id, or None when it read none.

    A write asks this before its own read, which can load a row again that the app still holds."""
    mapper = sa_inspect(model, raiseerr=False)
    if not isinstance(session, Session) or mapper is None or _INFO_KEY not in session.info:
        return None
    return _versions(session).get(hash(mapper.identity_key_from_primary_key((entity_id,))))


def refuse_other_version(session: Session, entity: BaseTable, read: int | None) -> None:
    """Raise a 409 ``stale_data`` when *entity* no longer has the version that was *read*.

    The caller now knows, so the version it is refused for counts as read from here on."""
    if read is not None and entity.version != read:
        _versions(session).move(hash(sa_inspect(entity).key), entity.version)
        raise StaleDataError()


@event.listens_for(BaseTable, "refresh_flush", propagate=True)
def _saved(entity: BaseTable, flush: UOWTransaction, columns: list[str]) -> None:
    """This unit saved the row. Its new version is known, if the one before it was."""
    session = flush.session
    state = _stored_row(session, entity)
    if state is None or "version" not in columns:
        return
    versions, key = _versions(session), hash(state.key)
    if versions.get(key) in (None, entity.version - 1):
        before = versions.move(key, entity.version)
        # A savepoint that is rolled back gives the row its earlier version again.
        commit_validation.on_rollback(session, partial(versions.undo, key, before))


@event.listens_for(BaseTable, "refresh", propagate=True)
def _asked_again(entity: BaseTable, context: QueryContext, columns: list[str] | None) -> None:
    """The app holds the row and had it loaded again, so it has the new version in its hands."""
    versions = context.session.info.get(_INFO_KEY)
    if versions is None or not (columns is None or "version" in columns):
        return
    key = hash(sa_inspect(entity).key)
    if versions.get(key) is not None:
        versions.move(key, entity.version)


@event.listens_for(Session, "after_transaction_end")
def _forget(session: Session, transaction: SessionTransaction) -> None:
    if transaction.parent is None:
        session.info.pop(_INFO_KEY, None)
