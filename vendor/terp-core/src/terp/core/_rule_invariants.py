"""Bind a row condition once for service validation and schema inspection."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Column, Date, DateTime, Integer, Numeric
from sqlalchemy.orm import InstanceState, Mapper
from sqlmodel import Session

from terp.core._commit_validation import commit_validation
from terp.core._rule_expressions import (
    Comparison,
    Condition,
    DecimalColumn,
    Junction,
    Negation,
    NullTest,
    plain_text_type,
)
from terp.core._rule_records import rule_record
from terp.core._service_writes import _MANAGED_INPUT_COLUMNS
from terp.core.base_models import UtcDateTime
from terp.core.errors import ErrorDetail, ValidationFailedError
from terp.core.personal import personal_fields

if TYPE_CHECKING:
    from terp.core.rules import Invariant


@dataclass(frozen=True)
class ScalarColumn:
    name: str
    kind: str
    nullable: bool
    personal: bool
    length: int | None = None

    def record(self):
        return {"type": self.kind, "nullable": self.nullable, "personal": self.personal}

    def accepts(self, value) -> bool:
        if self.kind == "text":
            return _portable_text(value) and (
                self.length is None or len(value) <= self.length
            )
        return (
            type(value)
            is {"integer": int, "boolean": bool, "date": date, "datetime": datetime}[
                self.kind
            ]
        )


def _portable_text(value) -> bool:
    return (
        type(value) is str
        and "\x00" not in value
        and not any(0xD800 <= ord(c) <= 0xDFFF for c in value)
    )


def leaves(condition: Condition):
    if isinstance(condition, Junction):
        yield from leaves(condition.left)
        yield from leaves(condition.right)
    elif isinstance(condition, Negation):
        yield from leaves(condition.arg)
    else:
        yield condition


def _bind_column(mapper: Mapper, rule_id: str, leaf: Comparison | NullTest):
    field = leaf.field
    column = mapper.columns.get(field)
    if column is None:
        raise ValueError(
            f"{rule_id} names unknown column {field!r} on {mapper.local_table.name}"
        )
    if isinstance(leaf, Comparison) and leaf.operator in ("<=", ">="):
        bound = DecimalColumn.bind(mapper, rule_id, field)
        if bound.decimal(leaf.limit) is None:
            raise ValueError(
                f"{rule_id} needs an exact decimal limit that fits {field}"
            )
        return bound

    managed = {field, column.name} & _MANAGED_INPUT_COLUMNS
    if (
        not isinstance(column, Column)
        or managed - {"deleted_at"}
        or column.primary_key
        or column.foreign_keys
        or column.server_default is not None
        or column.onupdate is not None
        or column.server_onupdate is not None
        or (column.nullable and column.default is not None)
    ):
        raise ValueError(
            f"{rule_id} needs a row value available at save time for {field}"
        )
    text_type = plain_text_type(column.type)
    if isinstance(leaf, Comparison):
        if text_type is None or column.nullable or not _portable_text(leaf.limit):
            raise ValueError(
                f"{rule_id} needs a non-nullable text column and a text literal for {field}"
            )
        if text_type.length is not None and len(leaf.limit) > text_type.length:
            raise ValueError(f"{rule_id} declares a text literal too long for {field}")
    if text_type is not None:
        kind = "text"
    elif isinstance(column.type, Numeric):
        return DecimalColumn.bind(mapper, rule_id, field, allow_nullable=True)
    else:
        for cls, kind in (
            (UtcDateTime, "datetime"),
            (DateTime, "datetime"),
            (Date, "date"),
            (Boolean, "boolean"),
            (Integer, "integer"),
        ):
            if isinstance(column.type, cls):
                break
        else:
            raise ValueError(
                f"{rule_id} needs a supported scalar column for the null test on {field}"
            )
    return ScalarColumn(
        column.name,
        kind,
        column.nullable,
        field in personal_fields(mapper.class_),
        text_type.length if text_type is not None else None,
    )


def _literal(value: Decimal | int | str) -> dict:
    if isinstance(value, str):
        return {"op": "text", "value": value}
    rendered = (
        format(value, "f") if isinstance(value, Decimal) and value else str(int(value))
    )
    return {
        "op": "decimal",
        "value": rendered.rstrip("0").rstrip(".") if "." in rendered else rendered,
    }


def _record(condition: Condition, columns):
    if isinstance(condition, Junction):
        return {
            "op": condition.operator,
            "left": _record(condition.left, columns),
            "right": _record(condition.right, columns),
        }
    if isinstance(condition, Negation):
        return {"op": "not", "arg": _record(condition.arg, columns)}
    ref = {"op": "col", "name": columns[condition.field].name}
    if isinstance(condition, NullTest):
        return {"op": "is_null", "arg": ref}
    return {"op": condition.operator, "left": ref, "right": _literal(condition.limit)}


def _matches(condition: Condition, values) -> bool:
    if isinstance(condition, Junction):
        if condition.operator == "or":
            return _matches(condition.left, values) or _matches(condition.right, values)
        return _matches(condition.left, values) and _matches(condition.right, values)
    if isinstance(condition, Negation):
        return not _matches(condition.arg, values)
    value = values[condition.field]
    if isinstance(condition, NullTest):
        return value is None
    if condition.operator == "<=":
        return value <= condition.limit
    if condition.operator == ">=":
        return value >= condition.limit
    if condition.operator == "==":
        return value == condition.limit
    return value != condition.limit


def _unchanged(previous, current) -> bool:
    if previous is current:
        return True
    if type(current) in (Decimal, int) and type(previous) in (Decimal, int):
        return (
            Decimal(current).is_finite()
            and Decimal(previous).is_finite()
            and current == previous
        )
    return (
        type(current) is type(previous)
        and type(current) in (str, date, datetime, bool)
        and current == previous
    )


@dataclass(frozen=True)
class BoundInvariant:
    rule: Invariant
    table: str
    columns: dict[str, DecimalColumn | ScalarColumn]
    dependencies: dict[str, str]

    @classmethod
    def bind(cls, rule: Invariant, mapper: Mapper, dependencies: dict[str, str]):
        columns = {
            leaf.field: _bind_column(mapper, rule.id, leaf)
            for leaf in leaves(rule.condition)
        }
        return cls(rule, mapper.local_table.fullname, columns, dependencies)

    @property
    def tracked_fields(self):
        return self.columns.keys()

    def record(self) -> dict:
        return rule_record(
            self.rule,
            self.table,
            "invariant",
            columns={c.name: c.record() for c in self.columns.values()},
            reads=sorted({c.name for c in self.columns.values()}),
            writes=[],
            dependencies=self.dependencies.copy(),
            body={"condition": _record(self.rule.condition, self.columns)},
        )

    def apply(self, session: Session, state: InstanceState) -> ErrorDetail | bool:
        """A refusal, or whether this rule judged the write: only one that changes a column
        it reads is judged by it (ADR 0230)."""
        inputs = {
            field: commit_validation.rule_input(session, state, field)
            for field in self.columns
        }
        changed = [
            field
            for field, (previous, value) in inputs.items()
            if not _unchanged(previous, value)
        ]
        if not changed:
            return False
        refusal = self.check({field: value for field, (_, value) in inputs.items()}, changed[0])
        return True if refusal is None else refusal

    def check(self, row, location: str) -> ErrorDetail | None:
        values = {}
        for field, column in self.columns.items():
            value = row[field]
            if value is not None or not column.nullable:
                if isinstance(column, DecimalColumn):
                    number = column.decimal(value)
                    if number is None:
                        return ErrorDetail(
                            code=ValidationFailedError.code, loc=field, msg=column.requirement(value)
                        )
                    value = number
                elif not column.accepts(value):
                    return ErrorDetail(
                        code=ValidationFailedError.code,
                        loc=field,
                        msg=f"{column.name} requires a {column.kind} value.",
                    )
            values[field] = value
        if _matches(self.rule.condition, values):
            return None
        return ErrorDetail(code=self.rule.id, loc=location, msg=self.rule.says)
