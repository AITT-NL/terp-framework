"""Symbolic row-local decimal expressions and their exact, portable column types."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Context, Decimal

from sqlalchemy import Float, Numeric
from sqlalchemy.orm import Mapper

from terp.core.personal import personal_fields


@dataclass(frozen=True)
class Comparison:
    field: str
    operator: str
    limit: Decimal | int

    def __bool__(self) -> bool:
        raise TypeError("A declared comparison cannot run as a Python truth test.")


class _Operand:
    def __bool__(self) -> bool:
        raise TypeError("A declared expression cannot run as a Python truth test.")

    def __sub__(self, other: Formula) -> Subtraction:
        if not isinstance(other, (ColumnRef, Subtraction)):
            raise TypeError("A declared subtraction needs two column expressions")
        return Subtraction(self, other)


@dataclass(frozen=True)
class ColumnRef(_Operand):
    field: str

    def __le__(self, value: Decimal | int) -> Comparison:
        return Comparison(self.field, "<=", value)

    def __ge__(self, value: Decimal | int) -> Comparison:
        return Comparison(self.field, ">=", value)


@dataclass(frozen=True)
class Subtraction(_Operand):
    left: Formula
    right: Formula


type Formula = ColumnRef | Subtraction


def operands(expr: Formula):
    if isinstance(expr, ColumnRef):
        yield expr.field
    else:
        yield from operands(expr.left)
        yield from operands(expr.right)


def formula_record(expr: Formula, columns: dict[str, DecimalColumn]) -> dict:
    if isinstance(expr, ColumnRef):
        return {"op": "col", "name": columns[expr.field].name}
    return {
        "op": "-",
        "left": formula_record(expr.left, columns),
        "right": formula_record(expr.right, columns),
    }


def evaluate(expr: Formula, values: dict[str, Decimal], context: Context) -> Decimal:
    if isinstance(expr, ColumnRef):
        return values[expr.field]
    return context.subtract(
        evaluate(expr.left, values, context), evaluate(expr.right, values, context)
    )


@dataclass(frozen=True)
class DecimalColumn:
    name: str
    precision: int
    scale: int
    personal: bool

    @classmethod
    def bind(cls, mapper: Mapper, rule_id: str, field: str) -> DecimalColumn:
        column = mapper.columns.get(field)
        if column is None:
            raise ValueError(
                f"{rule_id} names unknown column {field!r} on {mapper.local_table.name}"
            )
        numeric = column.type
        if (
            not isinstance(numeric, Numeric)
            or isinstance(numeric, Float)
            or not numeric.asdecimal
            or numeric.precision is None
            or numeric.scale is None
            or not 1 <= numeric.precision <= 15
            or not 0 <= numeric.scale <= numeric.precision
        ):
            raise ValueError(
                f"{rule_id} needs a bounded decimal column {field} with precision 1–15 and scale 0–precision"
            )
        if (
            column.nullable
            or column.foreign_keys
            or column.onupdate is not None
            or column.server_onupdate is not None
        ):
            raise ValueError(
                f"{rule_id} needs a non-nullable, row-owned decimal column {field}"
            )
        return cls(
            column.name,
            numeric.precision,
            numeric.scale,
            field in personal_fields(mapper.class_),
        )

    def record(self) -> dict:
        return {
            "type": "decimal",
            "precision": self.precision,
            "scale": self.scale,
            "nullable": False,
            "personal": self.personal,
        }

    def decimal(self, value: object) -> Decimal | None:
        if type(value) is int:
            value = Decimal(value)
        if not isinstance(value, Decimal) or not value.is_finite():
            return None
        if value.is_zero():
            return Decimal(0)
        parts = value.as_tuple()
        excess = -parts.exponent - self.scale
        if value.adjusted() >= self.precision - self.scale or (
            excess > 0 and any(parts.digits[-excess:])
        ):
            return None
        return value

    def requirement(self) -> str:
        return f"{self.name} requires an exact decimal of precision {self.precision} and scale {self.scale}."
