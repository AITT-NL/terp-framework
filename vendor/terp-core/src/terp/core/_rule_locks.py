"""Transaction-wide field locks. Publication requires a supported public rule kind."""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from fastapi import Depends, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BeforeValidator
from sqlalchemy.orm.attributes import NO_VALUE
from sqlmodel import select

from terp.core._commit_validation import commit_validation
from terp.core._rule_expressions import DecimalColumn, NullTest
from terp.core._rule_invariants import _RECORD_INTEGERS, _bind_column
from terp.core._lock_history import advance, conflict
from terp.core._rule_records import rule_record, validate_metadata, valid_text
from terp.core._rule_transitions import Transitions
from terp.core._service_writes import _MANAGED_INPUT_COLUMNS
from terp.core.errors import (
    ErrorDetail,
    NotFoundError,
    StaleDataError,
    ValidationFailedError,
)
from terp.core.scoping import apply_row_scope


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
    from terp.core._lock_history import locked_models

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


@dataclass(frozen=True)
class LockedFields:
    """A change requires one unchanged, editable state on both sides of a save."""

    id: str
    state: str
    editable_in: frozenset[str] | set[str]
    fields: tuple[str, ...]
    says: str
    source: str | None = None

    def __post_init__(self):
        validate_metadata(self.id, self.says, self.source)
        if not valid_text(self.state) or not isinstance(
            self.editable_in, (set, frozenset)
        ):
            raise ValueError(
                f"{self.id} needs a state column and a set of editable states"
            )
        if not self.editable_in or not all(map(valid_text, self.editable_in)):
            raise ValueError(f"{self.id} needs at least one editable state")
        if (
            not isinstance(self.fields, tuple)
            or not self.fields
            or not all(map(valid_text, self.fields))
            or len(set(self.fields)) != len(self.fields)
            or self.state in self.fields
        ):
            raise ValueError(
                f"{self.id} needs distinct protected fields apart from the state"
            )
        object.__setattr__(self, "editable_in", frozenset(self.editable_in))
        object.__setattr__(self, "fields", tuple(sorted(self.fields)))


@dataclass(frozen=True)
class BoundLockedFields:
    rule: LockedFields
    table: str
    columns: dict

    @classmethod
    def bind(cls, mapper, rule, declarations, writers):
        flows = [r for r in declarations.entries if isinstance(r, Transitions)]
        matching = [r for r in flows if r.column == rule.state]
        if len(matching) != 1:
            raise ValueError(f"{rule.id} requires one transition graph on {rule.state}")
        flow = matching[0]
        if not rule.editable_in <= {flow.initial}.union(*flow.moves):
            raise ValueError(f"{rule.id} names an unknown editable state")
        if set(rule.fields).intersection({r.column for r in flows}):
            raise ValueError(f"{rule.id} cannot protect a transition column")
        columns = {}
        for field in (rule.state, *rule.fields):
            if field in writers or field in _MANAGED_INPUT_COLUMNS:
                raise ValueError(
                    f"{rule.id} cannot lock computed or managed field {field}"
                )
            bound = _bind_column(mapper, rule.id, NullTest(field))
            if (
                bound.name != field
                or mapper.columns[field].table is not mapper.local_table
            ):
                raise ValueError(f"{rule.id} needs an unambiguous local field {field}")
            if not isinstance(bound, DecimalColumn) and bound.kind == "datetime":
                raise ValueError(f"{rule.id} cannot lock a datetime field")
            columns[field] = bound
        return cls(rule, mapper.local_table.fullname, columns)

    @property
    def tracked_fields(self):
        return tuple(self.columns)

    def record(self):
        # Internal revision for audit. Public readers reject this experimental kind.
        return rule_record(
            self.rule,
            self.table,
            "locked_fields",
            columns={k: v.record() for k, v in self.columns.items()},
            reads=list(self.tracked_fields),
            writes=[],
            dependencies={},
            body={
                "state": self.rule.state,
                "editableIn": sorted(self.rule.editable_in),
                "fields": list(self.rule.fields),
                "check": "transaction_history_v1",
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

    def _verify_origin(self, session, state, before):
        """A reattached or manually marked clean instance is not proof of the old state."""
        model = state.class_
        columns = tuple(getattr(model, key) for key in self.tracked_fields)
        statement = apply_row_scope(model, select(*columns, model.version)).where(
            model.id == state.identity[0]
        )
        stored = session.exec(statement).one_or_none()
        if stored is None:
            raise NotFoundError()
        if stored[-1] != state.object.version:
            raise StaleDataError()
        if tuple(stored[:-1]) != before:
            raise conflict(self)

    def apply(self, session, state):
        rule = self.rule
        pairs = tuple(
            commit_validation.rule_input(session, state, key)
            for key in self.tracked_fields
        )
        before, after = zip(*pairs, strict=True)
        for key, value in zip(rule.fields, after[1:], strict=True):
            column = self.columns[key]
            if value is None:
                valid = column.nullable
            elif isinstance(column, DecimalColumn):
                valid = column.decimal(value) is not None
            else:
                valid = column.accepts(value)
                if valid and column.kind == "integer":
                    lower = max(-column.magnitude - 1, -_RECORD_INTEGERS)
                    valid = lower <= value <= column.magnitude
            if not valid:
                return ErrorDetail(
                    code=ValidationFailedError.code,
                    loc=key,
                    msg="Invalid protected value.",
                )
        if state.has_identity and any(value is NO_VALUE for value in before):
            raise conflict(self)
        previous = commit_validation.last_lock(session, state, rule.state, rule.id)
        if state.has_identity and previous is None:
            self._verify_origin(session, state, before)
        return advance(self, previous, before, after)
