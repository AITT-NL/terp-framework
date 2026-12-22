"""Accepted lock snapshots travel with their owning write journal entries."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING
from weakref import WeakKeyDictionary

from sqlalchemy.orm import InstanceState
from sqlalchemy.orm.attributes import NO_VALUE

from terp.core.errors import ConflictError, ErrorDetail


if TYPE_CHECKING:
    from terp.core._write_journal import _Change
    from terp.core._rule_locks import BoundLockedFields


# A test process can host several mapper registries. No session or model is retained.
locked_models: WeakKeyDictionary[type, tuple[BoundLockedFields, ...]] = WeakKeyDictionary()


@dataclass(frozen=True)
class LockStep:
    initial: tuple
    before: tuple
    after: tuple
    edited: bool
    moved: bool
    judged: bool


def row_key(state: InstanceState):
    """The same physical row can have multiple ORM identity-map tokens."""
    if state.has_identity and state.class_ in locked_models:
        return state.class_, state.identity
    return state.identity_key or state


def changed_inputs(before: tuple, after: tuple) -> bool:
    from terp.core._rule_invariants import _unchanged

    return before[0] is NO_VALUE or any(
        not _unchanged(old, new) for old, new in zip(before[1:], after[1:], strict=True)
    )


def conflict(binding: BoundLockedFields) -> ConflictError:
    return ConflictError(details=[ErrorDetail(code=binding.rule.id, msg=binding.rule.says)])


def advance(
    binding: BoundLockedFields, previous: LockStep | None, before: tuple, after: tuple
) -> LockStep:
    """Keep both directions of the exclusion even if a later save undoes a change."""
    insert = before[0] is NO_VALUE
    if previous is not None and before != previous.after:
        raise conflict(binding)
    initial = before if previous is None else previous.initial
    changed = changed_inputs(before, after)
    move = not insert and before[0] != after[0]
    edited = changed or (previous is not None and previous.edited)
    moved = move or (previous is not None and previous.moved)
    if edited and moved:
        raise conflict(binding)
    if changed and not insert and before[0] not in binding.rule.editable_in:
        raise conflict(binding)
    return LockStep(initial, before, after, edited, moved, changed or move)


def verify_locks(changes: list[_Change]) -> None:
    """Replay accepted steps against flushed writes, even in diagnostic mode."""
    if not locked_models:
        return
    from terp.core._commit_validation import UnvalidatedWriteError

    rows = {}
    for entry in changes:
        bindings = locked_models.get(entry.state.class_)
        if not bindings:
            continue
        # A persistent identity belongs to one tenant throughout the transaction.
        if entry.operation == "update" and entry.values.keys() & {"id", "tenant_id"}:
            raise UnvalidatedWriteError("Cannot change a field lock's row identity")
        key = row_key(entry.state)
        prior = rows.setdefault(key, {})
        for binding in bindings:
            name = binding.rule.id
            columns = binding.tracked_fields
            previous = prior.get(name)
            if entry.operation in ("save", "create"):
                step = entry.locks.get(name)
                if step is None or any(column not in entry.values for column in columns):
                    raise UnvalidatedWriteError(f"Missing field lock history for {name}")
                after = tuple(entry.values[column] for column in columns)
                if step != advance(binding, previous, step.before, after):
                    raise UnvalidatedWriteError(f"Inconsistent field lock history for {name}")
                prior[name] = step
            elif entry.operation in ("insert", "update"):
                touched = entry.values.keys() & set(columns)
                if (entry.operation == "insert" or touched) and (
                    previous is None
                    or any(
                        entry.values[column] != previous.after[columns.index(column)]
                        for column in touched
                    )
                ):
                    raise UnvalidatedWriteError(f"Unapproved field lock write for {name}")
