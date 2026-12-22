"""Accepted lock snapshots travel with their owning write journal entries."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from weakref import WeakKeyDictionary

from sqlalchemy.orm import InstanceState

from terp.core.errors import ConflictError, ErrorDetail


if TYPE_CHECKING:
    from terp.core._write_journal import _Change
    from terp.core._rule_locks import BoundLockedFields


# A test process can host several mapper registries. No session or model is retained.
locked_models: WeakKeyDictionary[type, tuple[BoundLockedFields, ...]] = WeakKeyDictionary()


@dataclass(frozen=True)
class LockStep:
    """One accepted save: the state and then the protected values, *before* None for a new row."""

    before: tuple | None
    after: tuple
    edited: bool
    moved: bool
    judged: bool


def row_key(state: InstanceState):
    """The same physical row can have multiple ORM identity-map tokens."""
    if state.has_identity and state.class_ in locked_models:
        return state.class_, state.identity
    return state.identity_key or state


def changed_fields(before: tuple | None, after: tuple) -> list[int]:
    """The positions of the protected values this save changes. A new row changes them all."""
    from terp.core._rule_invariants import _unchanged

    return [
        position
        for position in range(1, len(after))
        if before is None or not _unchanged(before[position], after[position])
    ]


def advance(
    editable_in: frozenset[str], previous: LockStep | None, before: tuple | None, after: tuple
) -> LockStep | None:
    """The row's history in this transaction with one more save, or None when the lock refuses it.

    An edit and a move stay in the history even if a later save undoes them."""
    changed = bool(changed_fields(before, after))
    move = before is not None and before[0] != after[0]
    edited = changed or (previous is not None and previous.edited)
    moved = move or (previous is not None and previous.moved)
    locked = before is not None and before[0] not in editable_in
    if edited and moved or changed and locked:
        return None
    return LockStep(before, after, edited, moved, changed or move)


def conflict(binding: BoundLockedFields, before: tuple | None, after: tuple) -> ConflictError:
    """The owner's sentence at the first protected field this save changes, else at the state."""
    changed = changed_fields(before, after)
    place = binding.tracked_fields[changed[0] if changed else 0]
    return ConflictError(
        details=[ErrorDetail(code=binding.rule.id, loc=place, msg=binding.rule.says)]
    )


@dataclass
class _LockedRow:
    bindings: tuple[BoundLockedFields, ...]
    steps: dict[str, LockStep] = field(default_factory=dict)
    written: dict[str, object] = field(default_factory=dict)
    inserted: bool = False


def verify_locks(changes: list[_Change]) -> None:
    """Hold every written row to the saves its locks accepted, even in diagnostic mode.

    A flush can come before the save that covers it, because a query writes what a service
    has assigned so far. What counts is the row the transaction leaves behind."""
    if not locked_models:
        return
    from terp.core._commit_validation import UnvalidatedWriteError

    rows: dict[object, _LockedRow] = {}
    for entry in changes:
        bindings = locked_models.get(entry.state.class_)
        if not bindings:
            continue
        key = row_key(entry.state)
        if entry.operation in ("remove", "delete"):
            rows.pop(key, None)  # A row created again under this id is a new row.
            continue
        # A persistent identity belongs to one tenant throughout the transaction.
        if entry.operation == "update" and entry.values.keys() & {"id", "tenant_id"}:
            raise UnvalidatedWriteError("Cannot change a field lock's row identity")
        row = rows.setdefault(key, _LockedRow(bindings))
        if entry.operation in ("save", "create"):
            for binding in bindings:
                _replay(row, binding, entry)
        elif entry.operation in ("insert", "update"):
            row.inserted |= entry.operation == "insert"
            row.written.update(entry.values)
    for row in rows.values():
        for binding in row.bindings:
            step = row.steps.get(binding.rule.id)
            accepted = {} if step is None else dict(zip(binding.tracked_fields, step.after, strict=True))
            touched = row.written.keys() & set(binding.tracked_fields)
            if (step is None and (row.inserted or touched)) or any(
                row.written[column] != accepted[column] for column in touched
            ):
                raise UnvalidatedWriteError(
                    f"Unapproved field lock write for {binding.rule.id}. "
                    "Save the row through its service after its last change."
                )


def _replay(row: _LockedRow, binding: BoundLockedFields, entry: _Change) -> None:
    from terp.core._commit_validation import UnvalidatedWriteError

    name, columns = binding.rule.id, binding.tracked_fields
    step, previous = entry.locks.get(name), row.steps.get(name)
    if step is None or any(column not in entry.values for column in columns):
        raise UnvalidatedWriteError(f"Missing field lock history for {name}")
    after = tuple(entry.values[column] for column in columns)
    follows = previous is None or step.before == previous.after
    if not follows or step != advance(binding.rule.editable_in, previous, step.before, after):
        raise UnvalidatedWriteError(f"Inconsistent field lock history for {name}")
    row.steps[name] = step
