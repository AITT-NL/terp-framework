"""Bind a row condition once for service validation and schema inspection."""

from __future__ import annotations

import operator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, Boolean, Column, Date, DateTime, Integer, Numeric, SmallInteger
from sqlalchemy.orm import InstanceState, Mapper
from sqlmodel import Session

from terp.core._commit_validation import commit_validation
from terp.core._rule_expressions import (
    ORDERINGS,
    VOCABULARY,
    ColumnRef,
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
    #: the largest magnitude an integer column holds, within the record's exact integers
    magnitude: int | None = None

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


    def holds(self, value) -> bool:
        """Whether the column and the record can both hold *value*."""
        if value is None:
            return self.nullable
        return self.accepts(value) and (self.kind != "integer" or self._low <= value <= self.magnitude)

    @property
    def _low(self) -> int:
        return max(-self.magnitude - 1, -_RECORD_INTEGERS)

    def requirement(self, value: object) -> str:
        if value is None:
            return f"{self.name} needs a value."
        needs = {
            "text": "a text value" + (f" of at most {self.length} characters" if self.length else ""),
            "integer": "a whole number",
            "boolean": "true or false",
            "date": "a date",
            "datetime": "a date and time",
        }[self.kind]
        if self.kind == "integer" and self.magnitude is not None:
            needs += f" from {self._low} to {self.magnitude}"
        return f"{self.name} requires {needs}."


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


def condition_fields(condition: Condition) -> tuple[str, ...]:
    """Every column *condition* reads, in the order it names them, each once."""
    fields = (
        leaf.fields if isinstance(leaf, Comparison) else (leaf.field,)
        for leaf in leaves(condition)
    )
    return tuple(dict.fromkeys(field for group in fields for field in group))


#: The exact integers the record holds (rules-declaration.schema.json).
_RECORD_INTEGERS = 2**53 - 1


def _bind_leaf(mapper: Mapper, rule_id: str, leaf: Comparison | NullTest, null_tested):
    """Each column *leaf* reads, bound to what the rule may do with it (ADR 0241)."""
    if isinstance(leaf, Comparison) and leaf.operator in ORDERINGS:
        left = _bind_ordered(mapper, rule_id, leaf.field, null_tested)
        if isinstance(leaf.limit, ColumnRef):
            other = leaf.limit.field
            right = _bind_ordered(mapper, rule_id, other, null_tested)
            if _kind(left) != _kind(right):
                raise ValueError(
                    f"{rule_id} compares the {_kind(left)} column {leaf.field} with the "
                    f"{_kind(right)} column {other}; a comparison orders two columns of one type"
                )
            if leaf.days and _kind(right) != "date":
                raise ValueError(
                    f"{rule_id} moves the {_kind(right)} column {other} by days, and only a date "
                    "column moves. Compare the two columns themselves, or check the rule in the "
                    "service"
                )
            return {leaf.field: left, other: right}
        _check_limit(rule_id, leaf.field, left, leaf.limit)
        return {leaf.field: left}
    return {leaf.field: _bind_column(mapper, rule_id, leaf)}


def _kind(column: DecimalColumn | ScalarColumn) -> str:
    return "decimal" if isinstance(column, DecimalColumn) else column.kind


def _bind_ordered(mapper: Mapper, rule_id: str, field: str, null_tested):
    """A column a comparison orders: decimal, integer, date or datetime."""
    column = _mapped_column(mapper, rule_id, field)
    if column.nullable and field not in null_tested:
        raise ValueError(
            f"{rule_id} compares the nullable column {field}. Say what an empty {field} "
            f"means, for example col({field!r}).is_null() | (...)"
        )
    if isinstance(column.type, Numeric) and plain_text_type(column.type) is None:
        return DecimalColumn.bind(mapper, rule_id, field, allow_nullable=True)
    bound = _bind_column(mapper, rule_id, NullTest(field))
    if bound.kind not in ("integer", "date", "datetime"):
        raise ValueError(f"{rule_id} cannot order the {bound.kind} column {field}. {VOCABULARY}")
    return bound


def _check_limit(rule_id: str, field: str, column, limit) -> None:
    """Refuse a constant its column cannot hold, naming the constant it needs."""
    if isinstance(column, DecimalColumn):
        if isinstance(limit, date) or column.decimal(limit) is None:
            raise ValueError(f"{rule_id} needs an exact decimal limit that fits {field}")
        return
    if column.kind == "integer":
        holds = type(limit) is int and abs(limit) <= column.magnitude
        wanted = "an integer limit that fits"
    elif column.kind == "date":
        holds, wanted = type(limit) is date, "a date limit, such as date(2026, 1, 1), that fits"
    else:
        holds = _instant_fits(limit)
        wanted = (
            "an aware datetime limit, such as datetime(2026, 1, 1, tzinfo=UTC), that fits"
        )
    if not holds:
        raise ValueError(f"{rule_id} needs {wanted} {field}")


def _mapped_column(mapper: Mapper, rule_id: str, field: str):
    column = mapper.columns.get(field)
    if column is None:
        raise ValueError(
            f"{rule_id} names unknown column {field!r} on {mapper.local_table.name}"
        )
    return column


def _bind_column(mapper: Mapper, rule_id: str, leaf: Comparison | NullTest):
    field = leaf.field
    column = _mapped_column(mapper, rule_id, field)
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
        _magnitude(column.type) if kind == "integer" else None,
    )


def _magnitude(sql_type) -> int:
    bits = 15 if isinstance(sql_type, SmallInteger) else 63 if isinstance(sql_type, BigInteger) else 31
    return min(2**bits - 1, _RECORD_INTEGERS)


def _literal(value: Decimal | int | str | date, column) -> dict:
    if isinstance(value, str):
        return {"op": "text", "value": value}
    if isinstance(value, datetime):
        return {"op": "datetime", "value": instant_text(value)}
    if isinstance(value, date):
        return {"op": "date", "value": value.isoformat()}
    if isinstance(column, ScalarColumn):
        return {"op": "integer", "value": value}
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
    column = columns[condition.field]
    ref = {"op": "col", "name": column.name}
    if isinstance(condition, NullTest):
        return {"op": "is_null", "arg": ref}
    limit = condition.limit
    right = (
        {"op": "col", "name": columns[limit.field].name}
        if isinstance(limit, ColumnRef)
        else _literal(limit, column)
    )
    if condition.days:
        # The published grammar's own sum: a date and the whole number of days added to it.
        days = {"op": "integer", "value": abs(condition.days)}
        right = {"op": "+" if condition.days > 0 else "-", "left": right, "right": days}
    return {"op": condition.operator, "left": ref, "right": right}


def instant_text(value: datetime) -> str:
    """*value* as the record's UTC instant: seconds, then only the fraction it has.

    ``isoformat`` pads a year below 1000 to four digits, as the record's pattern needs,
    where ``strftime("%Y")`` does not on every platform."""
    utc = value.astimezone(UTC).replace(tzinfo=None)
    fraction = f".{utc.microsecond:06d}".rstrip("0") if utc.microsecond else ""
    return f"{utc.isoformat(timespec='seconds')}{fraction}Z"


def _instant_fits(value) -> bool:
    """Whether *value* is an aware datetime whose UTC instant a datetime can hold."""
    if type(value) is not datetime or value.utcoffset() is None:
        return False
    try:
        value.astimezone(UTC)
    except OverflowError:
        return False
    return True


def _matches(condition: Condition, values) -> bool:
    """Whether *values* satisfy *condition*: only a true condition passes (ADR 0241)."""
    return _truth(condition, values) is True


def _truth(condition: Condition, values) -> bool | None:
    """Kleene's three values: a comparison with an empty operand is unknown (``None``)."""
    if isinstance(condition, Junction):
        left = _truth(condition.left, values)
        decided = condition.operator == "or"
        if left is decided:
            return decided
        right = _truth(condition.right, values)
        if right is decided:
            return decided
        return None if None in (left, right) else not decided
    if isinstance(condition, Negation):
        inner = _truth(condition.arg, values)
        return None if inner is None else not inner
    value = values[condition.field]
    if isinstance(condition, NullTest):
        return value is None
    limit = condition.limit
    other = values[limit.field] if isinstance(limit, ColumnRef) else limit
    if value is None or other is None:
        return None
    if condition.days:
        # Day numbers have no last day: the moved date itself can be past the calendar's end.
        value, other = value.toordinal(), other.toordinal() + condition.days
    return _OPERATORS[condition.operator](_instant(value), _instant(other))


_OPERATORS = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "==": operator.eq,
    "!=": operator.ne,
}


def _instant(value):
    """A naive datetime is UTC, as a stored ``UtcDateTime`` takes it (ADR 0205)."""
    if isinstance(value, datetime) and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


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
        null_tested = {
            leaf.field for leaf in leaves(rule.condition) if isinstance(leaf, NullTest)
        }
        columns = {
            field: column
            for leaf in leaves(rule.condition)
            for field, column in _bind_leaf(mapper, rule.id, leaf, null_tested).items()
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
                        msg=column.requirement(value),
                    )
            values[field] = value
        if _matches(self.rule.condition, values):
            return None
        return ErrorDetail(code=self.rule.id, loc=location, msg=self.rule.says)
