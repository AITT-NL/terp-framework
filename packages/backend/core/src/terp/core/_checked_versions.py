"""Remember which version of a row a transaction read by id, so a later write asks for it.

A service reads a row, decides that it may go, and calls ``super().delete``. A session does not
keep a row that nobody holds, so the removal reads it again and could find what somebody saved
in between. ``BaseService`` therefore notes the version of every row it hands out by id, and
``update`` and ``delete`` refuse a row that has another version by then (ADR 0254).

Only the version is kept, never the row, and only until the transaction ends.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from typing import TypeVar

from sqlalchemy import event
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import InstanceState, ORMExecuteState, QueryContext, SessionTransaction, UOWTransaction
from sqlmodel import Session

from terp.core._commit_validation import commit_validation
from terp.core.base_models import BaseTable
from terp.core.errors import StaleDataError

RowT = TypeVar("RowT", bound=BaseTable)

_INFO_KEY = object()


class _Versions:
    """What one transaction knows of the rows it read by id or saved."""

    def __init__(self) -> None:
        #: The version of each row, by the hash of the row's identity.
        self.known: dict[int, int] = {}
        #: True while ``update`` or ``delete`` reads the row it is about to write.
        self.writing = False
        #: The rows read by id since the app last locked something; None before the first lock.
        self.since_lock: set[int] | None = None

    def undo(self, key: int, before: int | None) -> None:
        if before is None:
            self.known.pop(key, None)
        else:
            self.known[key] = before


def _versions(session: Session) -> _Versions:
    versions = session.info.get(_INFO_KEY)
    if versions is None:
        versions = session.info[_INFO_KEY] = _Versions()
    return versions


def _row(session: object, entity: object) -> InstanceState | None:
    """The state of a framework row in a real session; None for a stand-in, as a test may use."""
    if isinstance(session, Session) and isinstance(entity, BaseTable):
        return sa_inspect(entity)
    return None


def _key(state: InstanceState) -> int:
    """The row's identity as one number. A row that is being inserted gets its key afterwards."""
    return hash(state.key or state.mapper.identity_key_from_instance(state.object))


def note_read(session: Session, entity: RowT | None) -> RowT | None:
    """Hand out *entity*, read by id. The first version a transaction reads is the one that counts.

    So does the first one after a lock: whoever locks and reads again asks for the newest row.
    A row that a service reads without its version is not noted."""
    state = _row(session, entity)
    if state is None or (version := state.dict.get("version")) is None:
        return entity
    versions, key = _versions(session), _key(state)
    if versions.since_lock is None or versions.writing or key in versions.since_lock:
        versions.known.setdefault(key, version)
    else:
        versions.since_lock.add(key)
        versions.known[key] = version
    return entity


@contextmanager
def own_read(session: Session) -> Iterator[None]:
    """Around the read of a write itself: the app did not ask for what that read loads again."""
    versions = _versions(session) if isinstance(session, Session) else _Versions()
    outer, versions.writing = versions.writing, True
    try:
        yield
    finally:
        versions.writing = outer


def refuse_other_version(session: Session, entity: BaseTable, *sent: int) -> None:
    """Raise a 409 ``stale_data`` unless *entity* has the version that was read, and any *sent* one.

    The caller then knows, so the version it is refused for counts as read from here on."""
    state = _row(session, entity)
    known = None if state is None else _versions(session).known.get(_key(state))
    expected = sent if known is None else (*sent, known)
    if all(version == entity.version for version in expected):
        return
    if state is not None:
        _versions(session).known[_key(state)] = entity.version
    raise StaleDataError()


@event.listens_for(BaseTable, "refresh_flush", propagate=True)
def _saved(entity: BaseTable, flush: UOWTransaction, columns: list[str]) -> None:
    """This unit saved the row. It knows the new version if it knew the last one, or made the row."""
    session, in_savepoint = flush.session, flush.session.in_nested_transaction()
    state = _row(session, entity)
    if state is None or "version" not in columns or not (in_savepoint or _INFO_KEY in session.info):
        return
    versions, key = _versions(session), _key(state)
    before = versions.known.get(key)
    if before is None and not in_savepoint:
        return  # The row was not read by id, and no savepoint can take this save back.
    if state.has_identity and before not in (None, entity.version - 1):
        return  # Somebody else saved the row between the read and this save.
    versions.known[key] = entity.version
    if in_savepoint:
        # Rolled back, the savepoint gives the row its earlier version again.
        commit_validation.on_rollback(session, partial(versions.undo, key, before))


@event.listens_for(BaseTable, "refresh", propagate=True)
def _asked_again(entity: BaseTable, _context: object, columns: list[str] | None) -> None:
    """The app holds the row and had it loaded again, so it has the new version in its hands.

    An UPDATE statement brings the rows that the session holds up to date as well. SQLAlchemy
    then passes no context, so the session comes from the row."""
    state = sa_inspect(entity)
    versions = None if state.session is None else state.session.info.get(_INFO_KEY)
    if versions is None or versions.writing or not (columns is None or "version" in columns):
        return
    key, version = _key(state), state.dict.get("version")
    if version is not None and key in versions.known:
        versions.known[key] = version


def _locks(statement: object) -> bool:
    """Whether *statement* is a SELECT ... FOR UPDATE. SQLAlchemy has no public name for it."""
    return getattr(statement, "_for_update_arg", None) is not None


@event.listens_for(Session, "do_orm_execute")
def _lock_taken(execute: ORMExecuteState) -> None:
    versions = execute.session.info.get(_INFO_KEY)
    if versions is not None and not versions.writing and _locks(execute.statement):
        versions.since_lock = set()


@event.listens_for(BaseTable, "load", propagate=True)
def _loaded(entity: BaseTable, context: QueryContext | None) -> None:
    """A row that a locking statement loads is asked for again. One that ``merge`` adds has no context."""
    if context is not None and _locks(context.query):
        _asked_again(entity, context, None)


@event.listens_for(Session, "after_transaction_end")
def _forget(session: Session, transaction: SessionTransaction) -> None:
    if transaction.parent is None:
        session.info.pop(_INFO_KEY, None)
