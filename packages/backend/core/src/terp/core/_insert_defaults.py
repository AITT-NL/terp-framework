"""Distinguish omitted INSERT inputs from values supplied by the ORM or database."""

from functools import cache
from typing import Any

from sqlalchemy import Column, event, inspect
from sqlalchemy.orm import InstanceState


_DEFAULT_INPUTS = object()


def _assigned(state: InstanceState, value: Any, old: Any, initiator: Any) -> None:
    if (inputs := state.info.get(_DEFAULT_INPUTS)) and initiator.key in inputs:
        inputs[initiator.key] = value is None


def _removed(state: InstanceState, old: Any, initiator: Any) -> None:
    _assigned(state, None, old, initiator)


@cache
def _columns(model: type, managed: frozenset[str]) -> tuple[str, ...]:
    mapper = inspect(model)
    generated_key = getattr(mapper.local_table, "autoincrement_column", None)
    names = []
    for prop in mapper.column_attrs:
        column = prop.columns[0]
        if prop.key in managed or not isinstance(column, Column):
            continue
        if column is generated_key or column.default is not None or column.server_default is not None:
            # Explicit assignments, including mapper hooks, fire these events.
            # Persistence installs a generated value directly in the instance dict.
            attribute = getattr(model, prop.key)
            event.listen(attribute, "set", _assigned, raw=True)
            event.listen(attribute, "remove", _removed, raw=True)
            names.append(prop.key)
    return tuple(names)


def accept_insert_defaults(state: InstanceState, managed: frozenset[str]) -> None:
    if names := _columns(state.class_, managed):
        state.info[_DEFAULT_INPUTS] = {key: True for key in names if state.dict.get(key) is None}


def flushed_insert_defaults(state: InstanceState, values: dict[str, Any]) -> dict[str, Any]:
    omitted = state.info.pop(_DEFAULT_INPUTS, {})
    return {key: value for key, value in values.items() if omitted.get(key)}
