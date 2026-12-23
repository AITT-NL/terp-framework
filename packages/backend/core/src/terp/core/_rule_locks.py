"""Declare which fields of a row can change only in certain states, and hold each transaction to it."""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from fastapi import Depends, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BeforeValidator
from sqlalchemy import Boolean, Column, Date, Integer, Numeric, event, inspect
from sqlmodel import Session, select

from terp.core._commit_validation import commit_validation
from terp.core._rule_expressions import DecimalColumn, NullTest, plain_text_type
from terp.core._rule_invariants import _bind_column, _mapped_column
from terp.core._lock_history import advance, changed_fields, conflict, locked_models
from terp.core._rule_records import rule_record, validate_metadata, valid_text
from terp.core._rule_transitions import Transitions
from terp.core._service_writes import _MANAGED_INPUT_COLUMNS
from terp.core.errors import (
    ErrorDetail,
    NotFoundError,
    StaleDataError,
    ValidationFailedError,
)
from terp.core.scoping import apply_row_scope, including_archived_rows  # arch-allow-no-internal-imports: a lock compares a save of an archived row with its stored values and shows no row; no app module may open that read


def _reject_float(value):
    # JSON fractional numbers have already passed through binary floating point.
    if isinstance(value, (float, bool)):
        raise ValueError("Supply an exact decimal as text or an integer.")
    return value


class _ExactDecimalInput:
    def __get_pydantic_core_schema__(self, source, handler):
        inputs = str | int | None if source == (Decimal | None) else str | int
        validator = BeforeValidator(_reject_float, json_schema_input_type=inputs)
        return validator.__get_pydantic_core_schema__(source, handler)


exact_decimal_input = _ExactDecimalInput()


def decimal_dependencies(model, schema):
    """Check original number tokens before a rounded value can pass as an equal edit."""
    fields = {}
    for binding in locked_models.get(model, ()) if isinstance(model, type) else ():
        for key, column in binding.columns.items():
            field = schema.model_fields.get(key)
            if isinstance(column, DecimalColumn) and field is not None:
                fields[key] = column
                if field.validation_alias is not None:
                    fields[field.validation_alias] = column
    if not fields:
        return []

    async def check_numbers(request: Request):
        # FastAPI has already decoded the body with float. Only these write routes
        # need a second look at the original tokens. Leave shape validation to the DTO.
        try:
            body = json.loads(await request.body(), parse_float=Decimal)
        except (ValueError, InvalidOperation):
            raise RequestValidationError(
                [
                    {
                        "type": "json_invalid",
                        "loc": ("body",),
                        "msg": "Invalid JSON or decimal.",
                    }
                ]
            ) from None
        # Mounted dependencies may embed the DTO under the handler's payload
        # parameter. As in _request_log, prefer the effective route on lazy mounts.
        context = request.scope.get("fastapi", {}).get("effective_route_context")
        route = context or request.scope["route"]
        location = ("body",)
        if (
            isinstance(body, dict)
            and route.body_field.field_info.annotation is not schema
        ):
            body = body.get("payload")
            location += ("payload",)
        if not isinstance(body, dict):
            return
        for name, column in fields.items():
            value = body.get(name)
            if isinstance(value, Decimal) and column.decimal(value) is None:
                raise RequestValidationError(
                    [
                        {
                            "type": "decimal_parsing",
                            "loc": (*location, name),
                            "msg": column.requirement(value),
                        }
                    ]
                )

    return [Depends(check_numbers)]


_HOLDS = "a lock holds text, integer, decimal, date and boolean columns that refer to no other row"


@dataclass(frozen=True)
class LockedFields:
    """Let *fields* change only while *state* is in *editable_in*, and never in one transaction
    with a move of *state*. Else a 409 with the rule's sentence (terp guide field-locks).

    Creating a row sets the fields and counts as a change. The table needs one Transitions
    on *state*.
    """

    id: str
    state: str
    editable_in: frozenset[str] | set[str]
    fields: tuple[str, ...]
    says: str
    source: str | None = None

    def __post_init__(self):
        validate_metadata(self.id, self.says, self.source)
        states, fields = self.editable_in, self.fields
        if not valid_text(self.state):
            raise ValueError(f"{self.id} needs the name of its state column in state")
        if not isinstance(states, (set, frozenset)) or not states or not all(map(valid_text, states)):
            raise ValueError(f'{self.id} needs editable_in as a set of states, such as {{"draft"}}')
        # ("note") without its comma is a string, not a tuple.
        if not isinstance(fields, tuple) or not fields or not all(map(valid_text, fields)):
            raise ValueError(f'{self.id} needs fields as a tuple of column names, such as ("note",)')
        if len(set(fields)) != len(fields) or self.state in fields:
            raise ValueError(f"{self.id} names a field twice, or its own state column, in fields")
        object.__setattr__(self, "editable_in", frozenset(states))
        object.__setattr__(self, "fields", tuple(sorted(fields)))


@dataclass(frozen=True)
class BoundLockedFields:
    rule: LockedFields
    table: str
    columns: dict
    dependencies: dict[str, str]

    @classmethod
    def bind(cls, mapper, rule, declarations, writers, dependencies):
        flows = [r for r in declarations.entries if isinstance(r, Transitions)]
        matching = [r for r in flows if r.column == rule.state]
        if len(matching) != 1:
            raise ValueError(f"{rule.id} needs one Transitions on {rule.state} in the same Rules")
        flow = matching[0]
        states = {flow.initial}.union(*flow.moves)
        if unknown := rule.editable_in - states:
            raise ValueError(
                f"{rule.id} names {', '.join(sorted(unknown))} in editable_in, and {flow.id} has no such state"
            )
        if rule.editable_in == states:
            raise ValueError(f"{rule.id} locks nothing: its fields can change in every state")
        written = {*writers, *(r.column for r in flows)}
        columns = {}
        for field in (rule.state, *rule.fields):
            if field in _MANAGED_INPUT_COLUMNS:
                raise ValueError(f"{rule.id} cannot lock {field}: the framework writes it")
            if field != rule.state and field in written:
                raise ValueError(f"{rule.id} cannot lock {field}: another rule calculates or moves it")
            column = _mapped_column(mapper, rule.id, field)
            if not isinstance(column, Column) or (column.name, column.table) != (field, mapper.local_table):
                raise ValueError(f"{rule.id} cannot lock {field}: its own table has no column of that name")
            if column.foreign_keys or not (
                isinstance(column.type, (Integer, Numeric, Date, Boolean)) or plain_text_type(column.type)
            ):
                raise ValueError(f"{rule.id} cannot lock {field}: {_HOLDS}")
            columns[field] = _bind_column(mapper, rule.id, NullTest(field))
        return cls(rule, mapper.local_table.fullname, columns, dependencies)

    @property
    def tracked_fields(self):
        return tuple(self.columns)

    def record(self):
        return rule_record(
            self.rule,
            self.table,
            "locked_fields",
            columns={k: v.record() for k, v in self.columns.items()},
            reads=sorted(self.columns),
            writes=[],
            dependencies=self.dependencies.copy(),
            body={
                "state": self.rule.state,
                "editableIn": sorted(self.rule.editable_in),
                "fields": list(self.rule.fields),
            },
        )

    def validate_inputs(self, schemas):
        for key in self.rule.fields:
            if isinstance(self.columns[key], DecimalColumn):
                for schema in schemas:
                    field = getattr(schema, "model_fields", {}).get(key)
                    if field is not None and (
                        field.annotation not in (Decimal, Decimal | None)
                        or not isinstance(field.validation_alias, str | None)
                    ):
                        raise TypeError(
                            f"{self.rule.id} requires a decimal input with a flat name on {schema.__name__}.{key}"
                        )

    def apply(self, session, state):
        rule = self.rule
        after = tuple(
            commit_validation.rule_input(session, state, key)[1] for key in self.tracked_fields
        )
        previous = commit_validation.last_lock(session, state, rule.state, rule.id)
        before = None
        if previous is not None:
            before = previous.after
        elif state.has_identity:
            origin = commit_validation.lock_origin(session, state, lambda: _stored(session, state))
            before = tuple(origin[key] for key in self.tracked_fields)
        # A value this save leaves alone can predate the lock. It blocks no other change.
        for position in changed_fields(before, after):
            key, value = self.tracked_fields[position], after[position]
            if not self.columns[key].holds(value):
                return ErrorDetail(
                    code=ValidationFailedError.code,
                    loc=key,
                    msg=self.columns[key].requirement(value),
                )
        step = advance(rule.editable_in, previous, before, after)
        if step is None:
            raise conflict(self, before, after)
        return step


def _stored(session, state):
    """The locked columns as the database holds them now, at the version this row was read.

    An instance that was reattached or marked clean by hand is no proof of the old values. An
    archived row counts: a lock judges the fields it names, not whether the row can be saved."""
    model = state.class_
    keys = tuple(dict.fromkeys(key for lock in locked_models[model] for key in lock.tracked_fields))
    with including_archived_rows(model):
        statement = apply_row_scope(
            model, select(*(getattr(model, key) for key in keys), model.version)
        ).where(model.id == state.identity[0])
        stored = session.exec(statement).one_or_none()
    if stored is None:
        raise NotFoundError()
    if stored[-1] != state.object.version:
        raise StaleDataError()
    return dict(zip(keys, stored[:-1], strict=True))


@event.listens_for(Session, "before_flush")
def _keep_origins(session, flush, instances):
    """A query flushes what a service assigned before it saves the row. Read the old values first."""
    if not locked_models:
        return
    for row in session.dirty:
        state = inspect(row)
        tracked = {key for lock in locked_models.get(type(row), ()) for key in lock.tracked_fields}
        if any(state.attrs[key].history.has_changes() for key in tracked):
            commit_validation.lock_origin(session, state, lambda: _stored(session, state))
