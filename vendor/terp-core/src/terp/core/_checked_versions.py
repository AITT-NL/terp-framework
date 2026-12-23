"""Remember which version of a row a transaction read by id, so a later write asks for it.

A service reads a row, decides that it may go, and calls ``super().delete``. A session does not
keep a row that nobody holds, so the removal reads it again and could find what somebody saved
in between. ``BaseService`` therefore notes the version of every row it hands out by id, and
``update`` and ``delete`` refuse a row that has another version by then (ADR 0254).

Only the version is kept, never the row: sixteen bytes for a row, until the transaction ends.
"""

from __future__ import annotations

from array import array
from bisect import bisect_left
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from functools import partial
from heapq import merge
from operator import itemgetter
from typing import TypeVar

from sqlalchemy import event
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import InstanceState, QueryContext, SessionTransaction, UOWTransaction
from sqlmodel import Session

from terp.core._commit_validation import commit_validation
from terp.core.base_models import BaseTable
from terp.core.errors import StaleDataError

RowT = TypeVar("RowT", bound=BaseTable)

_INFO_KEY = object()

#: How many reads are kept as they come before they are packed into two sorted arrays.
_PACKED_AT = 1024


def _packed(rows: Iterable[tuple[int, int]]) -> tuple[array[int], array[int]]:
    """Sorted *rows* as two arrays. Of two versions for one key, the first counts."""
    keys, versions = array("q"), array("q")
    for key, version in rows:
        if not keys or keys[-1] != key:
            keys.append(key)
            versions.append(version)
    return keys, versions


class _Versions:
    """The version each row had when this transaction first read it, by the row's hashed key."""

    def __init__(self) -> None:
        self._recent: dict[int, int] = {}
        self._older: list[tuple[array[int], array[int]]] = []  # the oldest reads first
        # Rows whose version moved on with this unit's knowledge. These win over the reads.
        self._moved: dict[int, int] = {}
        #: True while ``update`` or ``delete`` reads the row it is about to write.
        self.writing = False

    def read(self, key: int, version: int) -> None:
        if key in self._moved:
            return
        self._recent.setdefault(key, version)
        if len(self._recent) < _PACKED_AT:
            return
        rows = _packed(sorted(self._recent.items()))
        self._recent = {}
        # Each pair of arrays holds at least twice as many rows as the next. So a write looks in a
        # few of them, and a row that is read over and over takes its room once.
        while self._older and len(self._older[-1][0]) < 2 * len(rows[0]):
            rows = _packed(merge(zip(*self._older.pop()), zip(*rows), key=itemgetter(0)))
        self._older.append(rows)

    def get(self, key: int) -> int | None:
        if key in self._moved:
            return self._moved[key]
        for keys, versions in self._older:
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


def _row(session: object, entity: object) -> InstanceState | None:
    """The state of a framework row in a real session; None for a stand-in, as a test may use."""
    if isinstance(session, Session) and isinstance(entity, BaseTable):
        return sa_inspect(entity, raiseerr=False)
    return None


def _key(state: InstanceState) -> int:
    """The row's identity as one number. A row that is being inserted gets its key afterwards."""
    return hash(state.key or state.mapper.identity_key_from_instance(state.object))


def note_read(session: Session, entity: RowT | None) -> RowT | None:
    """Hand out *entity*, read by id. The first version a transaction reads is the one that counts."""
    if (state := _row(session, entity)) is not None:
        _versions(session).read(_key(state), entity.version)
    return entity


@contextmanager
def own_read(session: Session) -> Iterator[None]:
    """Around the read of a write itself: the app did not ask for what that read loads again."""
    versions = _versions(session) if isinstance(session, Session) else _Versions()
    versions.writing = True
    try:
        yield
    finally:
        versions.writing = False


def refuse_other_version(session: Session, entity: BaseTable, *sent: int) -> None:
    """Raise a 409 ``stale_data`` unless *entity* has the version that was read, and any *sent* one.

    The caller then knows, so the version it is refused for counts as read from here on."""
    state = _row(session, entity)
    known = None if state is None else _versions(session).get(_key(state))
    expected = {*sent} if known is None else {*sent, known}
    if expected <= {entity.version}:
        return
    if state is not None:
        _versions(session).move(_key(state), entity.version)
    raise StaleDataError()


@event.listens_for(BaseTable, "refresh_flush", propagate=True)
def _saved(entity: BaseTable, flush: UOWTransaction, columns: list[str]) -> None:
    """This unit saved the row. It knows the new version if it knew the last one, or made the row."""
    session, in_savepoint = flush.session, flush.session.in_nested_transaction()
    state = _row(session, entity)
    if state is None or "version" not in columns or not (in_savepoint or _INFO_KEY in session.info):
        return
    versions, key = _versions(session), _key(state)
    known = versions.get(key)
    if known is None and not in_savepoint:
        return  # The row was not read by id, and no savepoint can take this save back.
    if state.has_identity and known not in (None, entity.version - 1):
        return  # Somebody else saved the row between the read and this save.
    before = versions.move(key, entity.version)
    if in_savepoint:
        # Rolled back, the savepoint gives the row its earlier version again.
        commit_validation.on_rollback(session, partial(versions.undo, key, before))


@event.listens_for(BaseTable, "refresh", propagate=True)
def _asked_again(entity: BaseTable, context: QueryContext, columns: list[str] | None) -> None:
    """The app holds the row and had it loaded again, so it has the new version in its hands."""
    versions = context.session.info.get(_INFO_KEY)
    if versions is None or versions.writing or not (columns is None or "version" in columns):
        return
    key = _key(sa_inspect(entity))
    if versions.get(key) not in (None, entity.version):
        versions.move(key, entity.version)


@event.listens_for(Session, "after_transaction_end")
def _forget(session: Session, transaction: SessionTransaction) -> None:
    if transaction.parent is None:
        session.info.pop(_INFO_KEY, None)
