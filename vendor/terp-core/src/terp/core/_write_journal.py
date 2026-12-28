"""Track accepted and flushed ORM values in their owning session transaction."""

from __future__ import annotations

from contextlib import ExitStack
from contextvars import copy_context
from dataclasses import dataclass, field
from functools import partial
from typing import Any, Callable
from weakref import WeakKeyDictionary

from sqlalchemy import event, inspect
from sqlalchemy.orm import InstanceState, SessionTransaction, UOWTransaction
from sqlalchemy.orm.attributes import NO_VALUE
from sqlmodel import Session

from terp.core._lock_history import LockStep, row_key
from terp.core._insert_defaults import accept_insert_defaults, flushed_insert_defaults
from terp.core._orm_values import _json_column_fields, _json_snapshot, _snapshot
from terp.core._service_writes import _MANAGED_INPUT_COLUMNS
from terp.core.base_models import BaseTable


@dataclass
class _Change:
    state: InstanceState
    operation: str
    values: dict[str, Any]
    previous: dict[str, Any] = field(default_factory=dict)
    locks: dict[str, LockStep] = field(default_factory=dict)


@dataclass
class _Row:
    expected: dict[str, Any] = field(default_factory=dict)
    written: dict[str, Any] = field(default_factory=dict)
    accepted_action: str = ""
    accepted_insert: bool = False
    inserted: bool = False
    deleted: bool = False

    def apply(self, change: _Change) -> None:
        if change.operation in ("save", "create", "append", "remove", "fields"):
            self.accepted_insert |= change.operation in ("create", "append")
            if change.operation != "fields":
                self.accepted_action = change.operation
            self.expected.update(change.values)
            for key, value in change.previous.items():
                self.written.setdefault(key, value)
            return
        self.inserted |= change.operation == "insert"
        self.deleted = change.operation == "delete"
        for key, value in change.previous.items():
            self.expected.setdefault(key, value)
        self.written.update(change.values)

    def differences(self) -> list[str]:
        if self.deleted:
            cancelled_insert = self.inserted and not self.accepted_action
            return [] if self.accepted_action == "remove" or cancelled_insert else ["<delete>"]
        if self.accepted_action == "remove":
            return ["<delete>"]
        if self.accepted_insert and not self.inserted:
            return ["<insert>"]
        if self.inserted and not self.accepted_insert:
            return ["<insert>", *sorted(self.written)]
        return sorted(k for k, v in self.written.items() if v != self.expected.get(k, NO_VALUE))


def _findings(changes: list[_Change]) -> list[str]:
    rows: dict[Any, _Row] = {}
    lifetimes: list[tuple[type, _Row]] = []
    for change in changes:
        key = row_key(change.state)
        row = rows.get(key)
        if row is None or row.deleted:
            row = rows[key] = _Row()
            lifetimes.append((change.state.class_, row))
        row.apply(change)
    findings = []
    for model, row in lifetimes:
        if columns := row.differences():
            findings.append(f"{model.__module__}.{model.__qualname__} [{', '.join(columns)}]")
    return sorted(findings)


@dataclass
class _TransactionWrites:
    changes: list[_Change] = field(default_factory=list)
    # Keep the ordered journal authoritative for validation. Only rule lookups
    # build the index, including any suffix appended by a released savepoint.
    indexed: int = 0
    by_row: dict[Any, list[_Change]] = field(default_factory=dict)
    row_keys: dict[InstanceState, Any] = field(default_factory=dict)
    #: A locked row's stored values before this transaction wrote it.
    origins: dict[Any, dict[str, Any]] = field(default_factory=dict)
    checks: list[Callable[[Session], bool]] = field(default_factory=list)
    committing: bool = False
    validating: bool = False
    refusal: str = ""
    refused: Exception | None = None
    rollback: ExitStack = field(default_factory=ExitStack)
    #: What happens outside the database, as the last step before the commit.
    effects: list[Callable[[], None]] = field(default_factory=list)
    #: Makes the database check the constraints that wait for the commit.
    late_constraints: list[Callable[[], object]] = field(default_factory=list)
    sqlite_listeners: ExitStack = field(default_factory=ExitStack)

    def row_changes(self, state: InstanceState) -> list[_Change]:
        for change in self.changes[self.indexed:]:
            key = row_key(change.state)
            self.row_keys[change.state] = key
            self.by_row.setdefault(key, []).append(change)
        self.indexed = len(self.changes)
        return self.by_row.get(row_key(state), [])

    def reset_index(self) -> None:
        self.indexed = 0
        self.by_row.clear()
        self.row_keys.clear()

    def rekey(self, state: InstanceState) -> None:
        # A hook can ask about a pending instance before its first flush.
        # On insert, its history must follow the database identity on reload.
        previous = self.row_keys.get(state)
        key = row_key(state)
        if previous is None or previous == key:
            return
        if previous is state and key not in self.by_row:
            self.by_row[key] = self.by_row.pop(state)
            self.row_keys[state] = key
        else:
            # A key switch or reuse can interleave histories. Replay in order.
            self.reset_index()


class WriteJournal:
    """Track changes on the owning session, including rolled-back savepoints."""

    def __init__(self) -> None:
        self._rule_exclusions: WeakKeyDictionary[type, frozenset[str]] = WeakKeyDictionary()
        event.listen(Session, "after_flush", self._flushed)
        event.listen(Session, "after_flush_postexec", self._identities)
        event.listen(Session, "after_soft_rollback", self._rolled_back)
        event.listen(Session, "after_transaction_end", self._end)

    def _identities(self, session: Session, flush: UOWTransaction) -> None:
        for journal in session.info.get(self, {}).values():
            if journal.indexed:
                for state in flush.states:
                    journal.rekey(state)

    def _rolled_back(self, session: Session, tx: SessionTransaction) -> None:
        # Rolling back a savepoint can restore a parent's earlier primary key.
        for journal in session.info.get(self, {}).values():
            journal.reset_index()

    def track_rule_inputs(self, model: type, fields: set[str]) -> None:
        # Managed inputs read by a rule also need accepted and flushed snapshots.
        # Client DTOs still use the full managed-column list.
        if fields & _MANAGED_INPUT_COLUMNS:
            self._rule_exclusions[model] = _MANAGED_INPUT_COLUMNS - fields

    def _managed(self, state: InstanceState) -> frozenset[str]:
        if not issubclass(state.class_, BaseTable):
            return frozenset()
        return self._rule_exclusions.get(state.class_, _MANAGED_INPUT_COLUMNS)

    def _end(self, session: Session, tx: SessionTransaction) -> None:
        journals = session.info.get(self)
        if journals and (journal := journals.pop(tx, None)):
            journal.sqlite_listeners.close()
            journal.rollback.close()
            if not journals:
                del session.info[self]

    # Both run when the transaction ends, which can be after the caller has left its context.
    # Which tenant is current can decide where the bytes of a file are.
    def on_rollback(self, session: Session, cleanup: Callable[[], None]) -> None:
        self._journal(session).rollback.callback(copy_context().run, cleanup)

    def before_commit(self, session: Session, effect: Callable[[], None]) -> None:
        if session.get_transaction() is None:
            session.begin()  # A write whose row was in hand has read nothing yet.
        self._journal(session).effects.append(partial(copy_context().run, effect))

    def holds_writes(self, session: Session) -> bool:
        """Whether the open transaction has a write that can still be rolled back."""
        return isinstance(session, Session) and any(
            journal.changes for journal in session.info.get(self, {}).values()
        )

    def _journal(self, session: Session, tx: SessionTransaction | None = None) -> _TransactionWrites:
        tx = tx or session.get_nested_transaction() or session.get_transaction()
        assert tx is not None
        journals = session.info.setdefault(self, {})
        if tx not in journals:
            journals[tx] = _TransactionWrites()
        return journals[tx]

    def _column_changes(self, session: Session, state: InstanceState, key: str):
        """Read a row's changes newest first, across the active savepoint and its parents."""
        tx = session.get_nested_transaction() or session.get_transaction()
        journals = session.info.get(self, {})
        while tx is not None:
            if tx in journals:
                for change in reversed(journals[tx].row_changes(state)):
                    if key in change.values:
                        yield change
            tx = tx.parent

    def last_lock(self, session: Session, state: InstanceState, column: str, name: str) -> LockStep | None:
        for change in self._column_changes(session, state, column):
            if change.operation in ("create", "save"):
                return change.locks.get(name)
        return None

    def lock_origin(
        self, session: Session, state: InstanceState, read: Callable[[], dict[str, Any]]
    ) -> dict[str, Any]:
        """What the database held for a locked row before this transaction first wrote it.

        *read* asks the database, once: afterwards it answers with the transaction's own writes."""
        key = row_key(state)
        tx = session.get_nested_transaction() or session.get_transaction()
        journals = session.info.get(self, {})
        while tx is not None:
            if tx in journals and key in journals[tx].origins:
                return journals[tx].origins[key]
            tx = tx.parent
        origin = read()
        self._journal(session).origins[key] = origin
        return origin

    def last_flushed_value(self, session: Session, state: InstanceState, key: str):
        for change in self._column_changes(session, state, key):
            if change.operation in ("update", "insert"):
                return change.values[key]
        return NO_VALUE

    def rule_input(self, session: Session, state: InstanceState, key: str) -> tuple[Any, Any]:
        """Compare with the last accepted save or the value before the first flush."""
        current = getattr(state.object, key)
        if not state.has_identity:
            # A create hook can save the same pending row before its first flush.
            for change in self._column_changes(session, state, key):
                if change.operation == "create":
                    return change.values[key], current
            return NO_VALUE, current
        original = state.committed_state.get(key, current)
        # A flush can clear attribute history and a refresh can hide driver rounding.
        read_flushed = key not in state.committed_state
        for change in self._column_changes(session, state, key):
            if change.operation in ("save", "create"):
                return change.values[key], current
            if change.operation in ("update", "insert"):
                if read_flushed:
                    current = change.values[key]
                    read_flushed = False
                original = change.previous[key]
        return original, current

    def accept(
        self, session: Session, entity: object, operation: str, fields: tuple[str, ...] = (),
        *, locks: dict[str, LockStep] | None = None,
    ) -> None:
        if not isinstance(session, Session):
            return  # A test double has no ORM transaction to observe.
        state = inspect(entity, raiseerr=False)
        if not isinstance(state, InstanceState) or state.session is not session:
            return  # A session double may accept a stand-in or leave a mapped row detached.
        # Reading state.dict keeps deferred and expired columns unloaded.
        if operation == "append" and not state.pending:
            return  # An append owns a new row only.
        if operation == "save" and state.pending:
            operation = "create"
        columns = fields if operation == "fields" else (prop.key for prop in state.mapper.column_attrs)
        managed = self._managed(state)
        if operation in ("append", "create"):
            accept_insert_defaults(state, managed)
        json_keys = _json_column_fields(state.class_)
        values = {
            key: _json_snapshot(state.dict[key]) if key in json_keys else _snapshot(state.dict[key]) for key in columns
            if key in state.dict and key not in managed
        }
        # A hook may restore the database value before the first flush. SQLAlchemy
        # then omits the column from the UPDATE, but the saved value still matters.
        previous = {}
        if state.has_identity:
            for key in values:
                history = state.attrs[key].history
                if key in json_keys and key in state.committed_state:
                    # The ORM may omit the UPDATE on Python equality. Keep the
                    # original JSON so the commit must still match the saved value.
                    previous[key] = _json_snapshot(state.committed_state[key])
                elif history.has_changes():
                    previous[key] = _snapshot(history.deleted[0]) if history.deleted else NO_VALUE
        self._journal(session).changes.append(_Change(state, operation, values, previous, locks or {}))

    def _flushed(self, session: Session, flush: UOWTransaction) -> None:
        journal = self._journal(session).changes
        # The flush plan also includes FK synchronisation, cascades and partial flushes.
        # Histories are still available here and are reset immediately after this event.
        for state, (deleted, list_only) in flush.states.items():
            if list_only:
                continue
            operation = "update" if state.has_identity else "insert"
            if deleted:
                operation = "delete"
            values, previous = {}, {}
            wrote_column = False
            managed = self._managed(state)
            json_keys = _json_column_fields(state.class_)
            for prop in state.mapper.column_attrs:
                key = prop.key
                history = state.attrs[key].history
                if not history.has_changes():
                    continue
                wrote_column = True
                if key not in managed:
                    snapshot = _json_snapshot if key in json_keys else _snapshot
                    values[key] = snapshot(state.dict.get(key, NO_VALUE))
                    previous[key] = snapshot(history.deleted[0]) if history.deleted else NO_VALUE
            if operation == "insert" and (defaults := flushed_insert_defaults(state, values)):
                journal.append(_Change(state, "fields", defaults))
            if wrote_column or operation != "update":
                journal.append(_Change(state, operation, values, previous))
