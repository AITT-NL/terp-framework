"""Symbolic row-local decimal expressions and their exact, portable column types."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import (
    ROUND_CEILING,
    ROUND_DOWN,
    ROUND_FLOOR,
    ROUND_HALF_DOWN,
    ROUND_HALF_EVEN,
    ROUND_HALF_UP,
    ROUND_UP,
    Context,
    Decimal,
)
from typing import overload

from sqlalchemy import (
    NVARCHAR,
    TEXT,
    VARCHAR,
    Float,
    Numeric,
    String,
    Text,
    Unicode,
    UnicodeText,
)
from sqlalchemy.orm import Mapper
from sqlmodel.sql.sqltypes import AutoString

from terp.core.personal import personal_fields


def plain_text_type(sql_type) -> String | None:
    if type(sql_type) is AutoString:
        sql_type = sql_type.impl
    return (
        sql_type
        if type(sql_type)
        in (String, Text, Unicode, UnicodeText, VARCHAR, NVARCHAR, TEXT)
        else None
    )


#: What a declared condition can say. A refusal of a form the language lacks quotes it, so an
#: author learns the vocabulary at the line that needed it, not from the evaluator.
VOCABULARY = (
    "A declared condition compares a decimal, integer, date or datetime column with a "
    'constant or with another column of its type, through <, <=, > and >=: col("capacity") '
    '>= 1, col("ends_at") > col("starts_at"). A date can stand a number of days from '
    'another: col("ends_on") >= col("starts_on") + timedelta(days=2). '
    'col("status").equals("draft") or .not_equals("void") tests a text column, and '
    'col("closed_at").is_null() a nullable one. Join them with &, | and ~.'
)

#: Where a rule the vocabulary cannot say goes instead.
ELSEWHERE = (
    "A rule it cannot say, such as one relative to today, one that counts hours or one "
    "over other rows, is checked in the service: override create or update, raise "
    "ValidationFailedError, then return the super() call (terp guide business-rules)."
)


def not_a_condition(value: object) -> str:
    """Why *value* is no declared condition, and what to write instead."""
    if isinstance(value, bool):
        got = (
            "True or False: == and != on a column are Python equality. Write "
            'col("status").equals("draft") or .not_equals("draft")'
        )
    else:
        got = type(value).__name__
    return f"got {got}. {VOCABULARY} {ELSEWHERE}"


def _written(value: object) -> str:
    return f"col({value.field!r})" if isinstance(value, ColumnRef) else repr(value)


def _undeclarable(column: ColumnRef, operator: str, value: object) -> TypeError:
    written = f"col({column.field!r}) {operator} {_written(value)}"
    return TypeError(f"{written} is not a declared condition. {VOCABULARY} {ELSEWHERE}")


class Condition:
    def __bool__(self) -> bool:
        raise TypeError(
            "A declared condition cannot run as a Python truth test. Use &, | or ~."
        )

    def __and__(self, other: Condition) -> Junction:
        return Junction("and", self, other)

    def __or__(self, other: Condition) -> Junction:
        return Junction("or", self, other)

    def __invert__(self) -> Negation:
        return Negation(self)


#: The operators that order a column against a constant or another column (ADR 0241).
ORDERINGS = ("<", "<=", ">", ">=")


@dataclass(frozen=True)
class Comparison(Condition):
    """*field* against *limit*: a constant, or another column (a :class:`ColumnRef`). Of two
    date columns, the other one can be moved by a number of *days* (ADR 0271)."""

    field: str
    operator: str
    limit: Decimal | int | str | date | ColumnRef
    days: int = 0

    def __post_init__(self):
        if self.operator not in (*ORDERINGS, "==", "!="):
            raise ValueError(f"Unsupported declared comparison {self.operator!r}")

    @property
    def fields(self) -> tuple[str, ...]:
        """The columns this comparison reads: its own, and the other column's if it has one."""
        if isinstance(self.limit, ColumnRef):
            return (self.field, self.limit.field)
        return (self.field,)


@dataclass(frozen=True)
class NullTest(Condition):
    field: str


@dataclass(frozen=True)
class Junction(Condition):
    operator: str
    left: Condition
    right: Condition

    def __post_init__(self):
        if self.operator not in ("and", "or"):
            raise ValueError(f"Unsupported declared connective {self.operator!r}")
        for arg in (self.left, self.right):
            if not isinstance(arg, Condition):
                raise TypeError(
                    f"Both operands must be declared conditions; one {not_a_condition(arg)}"
                )


@dataclass(frozen=True)
class Negation(Condition):
    arg: Condition


_ROUNDING = {
    "half_even": ROUND_HALF_EVEN,
    "half_up": ROUND_HALF_UP,
    "half_down": ROUND_HALF_DOWN,
    "up": ROUND_UP,
    "down": ROUND_DOWN,
    "ceiling": ROUND_CEILING,
    "floor": ROUND_FLOOR,
}


def rounding_mode(mode: str) -> str:
    if mode not in _ROUNDING:
        raise ValueError(
            f"Unknown rounding mode {mode!r}. Choose from {', '.join(_ROUNDING)}."
        )
    return _ROUNDING[mode]


def _quantize(value: Decimal, scale: int, mode: str, context: Context) -> Decimal:
    return value.quantize(
        Decimal((0, (1,), -scale)), rounding=rounding_mode(mode), context=context
    )


class _Operand:
    def __bool__(self) -> bool:
        raise TypeError("A declared expression cannot run as a Python truth test.")

    def rounded(self, *, mode: str) -> Rounded:
        """Round this expression to its derived output column's scale."""
        return Rounded(self, mode)

    def __sub__(self, other: Formula) -> Subtraction:
        if _is_distance(other):
            raise TypeError(
                f"Only a date column moves by days, and a formula subtracts columns. {_DISTANCE}"
            )
        if not isinstance(other, (ColumnRef, Subtraction, Rounded)):
            raise TypeError("A declared subtraction needs two column expressions")
        return Subtraction(self, other)


#: The form each refusal of another spelling of a distance ends with.
_DISTANCE = (
    'For days between two dates, write col("ends_on") >= col("starts_on") + '
    "timedelta(days=2)."
)
#: The most days two dates can be apart.
_FARTHEST = (date.max - date.min).days


def _is_distance(value: object) -> bool:
    """Whether an author means *value* as a distance. A bare number does not say its unit, so
    it is refused, with the form that does."""
    return isinstance(value, timedelta) or type(value) is int


def _whole_days(value: int | timedelta) -> int:
    if not isinstance(value, timedelta):
        raise TypeError(
            f"The number {value} cannot be added to a column or taken from it: a formula subtracts "
            f"columns, and a date moves by whole days. {_DISTANCE}"
        )
    if value != timedelta(days=value.days) or abs(value.days) > _FARTHEST:
        raise TypeError(
            f"A date moves by whole days, at most {_FARTHEST} of them; got {value!r}. {_DISTANCE}"
        )
    return value.days


@dataclass(frozen=True)
class ShiftedDate:
    """A date column moved by whole days. It is one side of a comparison and nothing else
    (ADR 0271)."""

    field: str
    days: int

    def __bool__(self) -> bool:
        raise TypeError("A declared expression cannot run as a Python truth test.")

    def _turned(self, operator: str, value: object) -> Comparison:
        # The moved column stands right in the record, on whichever side the author writes it.
        if not isinstance(value, ColumnRef):
            raise TypeError(f"A moved date is compared with another date column. {_DISTANCE}")
        return Comparison(value.field, operator, ColumnRef(self.field), self.days)

    def __le__(self, value: ColumnRef) -> Comparison:
        return self._turned(">=", value)

    def __ge__(self, value: ColumnRef) -> Comparison:
        return self._turned("<=", value)

    def __lt__(self, value: ColumnRef) -> Comparison:
        return self._turned(">", value)

    def __gt__(self, value: ColumnRef) -> Comparison:
        return self._turned("<", value)


@dataclass(frozen=True)
class ColumnRef(_Operand):
    field: str

    def __add__(self, value: timedelta) -> ColumnRef | ShiftedDate:
        if not _is_distance(value):
            return NotImplemented
        days = _whole_days(value)
        return ShiftedDate(self.field, days) if days else self

    __radd__ = __add__

    # A type checker reads these two: a subtraction of columns is a formula, a moved date is not.
    @overload
    def __sub__(self, other: Formula) -> Subtraction: ...

    @overload
    def __sub__(self, other: timedelta) -> ColumnRef | ShiftedDate: ...

    def __sub__(self, other: Formula | timedelta) -> Subtraction | ColumnRef | ShiftedDate:
        if _is_distance(other):
            return self + timedelta(days=-_whole_days(other))
        return super().__sub__(other)

    def __le__(self, value: Decimal | int | date | ColumnRef | ShiftedDate) -> Comparison:
        return self._compare("<=", value)

    def __ge__(self, value: Decimal | int | date | ColumnRef | ShiftedDate) -> Comparison:
        return self._compare(">=", value)

    def __lt__(self, value: Decimal | int | date | ColumnRef | ShiftedDate) -> Comparison:
        return self._compare("<", value)

    def __gt__(self, value: Decimal | int | date | ColumnRef | ShiftedDate) -> Comparison:
        return self._compare(">", value)

    def _compare(self, operator: str, value: object) -> Comparison:
        if isinstance(value, ShiftedDate):
            return Comparison(self.field, operator, ColumnRef(value.field), value.days)
        return Comparison(self.field, operator, self._limit(operator, value))

    def _limit(self, operator: str, value: object) -> Decimal | int | date | ColumnRef:
        # A float is let through to binding, which names the exact decimal it needs; so is a
        # constant of the wrong type for its column, which only the mapped column can name.
        if isinstance(value, (Decimal, float, date, ColumnRef)) or type(value) is int:
            return value  # type: ignore[return-value]
        raise _undeclarable(self, operator, value)

    def equals(self, value: str) -> Comparison:
        return Comparison(self.field, "==", value)

    def not_equals(self, value: str) -> Comparison:
        return Comparison(self.field, "!=", value)

    def is_null(self) -> NullTest:
        return NullTest(self.field)


@dataclass(frozen=True)
class Subtraction(_Operand):
    left: Formula
    right: Formula

    def _ordered(self, value: object) -> Comparison:
        raise TypeError(f"A condition compares two columns, not a difference. {_DISTANCE}")

    __lt__ = __le__ = __gt__ = __ge__ = _ordered


@dataclass(frozen=True)
class Rounded(_Operand):
    arg: Formula
    mode: str

    def __post_init__(self):
        rounding_mode(self.mode)


type Formula = ColumnRef | Subtraction | Rounded


def operands(expr: Formula):
    if isinstance(expr, ColumnRef):
        yield expr.field
    elif isinstance(expr, Rounded):
        yield from operands(expr.arg)
    else:
        yield from operands(expr.left)
        yield from operands(expr.right)


def formula_scale(
    expr: Formula, columns: dict[str, DecimalColumn], target_scale: int
) -> int:
    if isinstance(expr, ColumnRef):
        return columns[expr.field].scale
    if isinstance(expr, Rounded):
        return target_scale
    return max(
        formula_scale(expr.left, columns, target_scale),
        formula_scale(expr.right, columns, target_scale),
    )


def formula_record(
    expr: Formula, columns: dict[str, DecimalColumn], target_scale: int
) -> dict:
    if isinstance(expr, ColumnRef):
        return {"op": "col", "name": columns[expr.field].name}
    if isinstance(expr, Rounded):
        return {
            "op": "round",
            "arg": formula_record(expr.arg, columns, target_scale),
            "places": target_scale,
            "mode": expr.mode,
        }
    return {
        "op": "-",
        "left": formula_record(expr.left, columns, target_scale),
        "right": formula_record(expr.right, columns, target_scale),
    }


def evaluate(
    expr: Formula, values: dict[str, Decimal], context: Context, target_scale: int
) -> Decimal:
    if isinstance(expr, ColumnRef):
        return values[expr.field]
    if isinstance(expr, Rounded):
        return _quantize(
            evaluate(expr.arg, values, context, target_scale),
            target_scale,
            expr.mode,
            context,
        )
    return context.subtract(
        evaluate(expr.left, values, context, target_scale),
        evaluate(expr.right, values, context, target_scale),
    )


@dataclass(frozen=True)
class DecimalColumn:
    name: str
    precision: int
    scale: int
    personal: bool
    nullable: bool = False

    @classmethod
    def bind(
        cls, mapper: Mapper, rule_id: str, field: str, *, allow_nullable: bool = False
    ) -> DecimalColumn:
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
            kind = (
                ""
                if isinstance(numeric, Numeric)
                else f"; {field} is typed {type(numeric).__name__}. {ELSEWHERE}"
            )
            raise ValueError(
                f"{rule_id} needs a bounded decimal column {field} with precision 1–15 and scale 0–precision{kind}"
            )
        if (
            (column.nullable and not allow_nullable)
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
            column.nullable,
        )

    def record(self) -> dict:
        return {
            "type": "decimal",
            "precision": self.precision,
            "scale": self.scale,
            "nullable": self.nullable,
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

    def holds(self, value: object) -> bool:
        return self.nullable if value is None else self.decimal(value) is not None

    def rounded(self, value: Decimal | int, mode: str) -> Decimal | None:
        if type(value) is int:
            value = Decimal(value)
        if not isinstance(value, Decimal) or not value.is_finite():
            return None
        # quantize signals InvalidOperation for a result too wide, including a carry.
        context = Context(prec=self.precision, traps=[])
        result = _quantize(value, self.scale, mode, context)
        return result if result.is_finite() else None

    def requirement(self, value: object) -> str:
        message = f"{self.name} requires an exact decimal of precision {self.precision} and scale {self.scale}."
        if (
            isinstance(value, Decimal)
            and value.is_finite()
            and value.adjusted() < self.precision - self.scale
        ):
            given = -value.as_tuple().exponent
            if given > self.scale:
                return f"{message} Received scale {given}. Use round_to_column with an explicit mode."
        return message
