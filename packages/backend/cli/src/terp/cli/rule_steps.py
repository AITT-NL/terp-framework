"""What a declared comparison orders: each type's step, a bound, and its values (ADR 0241).

Each ordered type has a smallest step, so a tool reads ``x < L`` as ``x <= L`` less one
step and never needs a second kind of bound.
"""

from __future__ import annotations

import operator
from datetime import UTC, date, datetime, timedelta
from decimal import Context, Decimal
from typing import NamedTuple

from terp.cli.rule_decimal_examples import decimal_column
from terp.core._rule_invariants import instant_text

#: The column types a comparison orders, each named as the record's literal for it.
ORDERED = ("decimal", "integer", "date", "datetime")
ORDERINGS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}
#: The exact integers a record holds. It does not say an integer column's own range.
_LARGEST = 2**53 - 1
#: One present value of each type, for a check that needs a value no literal names.
ORIGIN = {
    "decimal": Decimal(0),
    "integer": 0,
    "date": date(2000, 1, 1),
    "datetime": datetime(2000, 1, 1, tzinfo=UTC),
    "boolean": False,
}


def literal_value(node):
    """The Python value of a record's literal: decimal, integer, date, datetime or text."""
    value = node["value"]
    if node["op"] == "decimal":
        return Decimal(value)
    if node["op"] == "date":
        return date.fromisoformat(value)
    if node["op"] == "datetime":
        return datetime.fromisoformat(value)
    return value


def other_column(node) -> tuple[str | None, int]:
    """The column a comparison's right side names and the days it is moved by (ADR 0271).
    ``None`` for a constant."""
    match node:
        case {"op": "col", "name": name}:
            return name, 0
        case {"op": "+" | "-" as op, "left": {"name": name}, "right": {"value": days}}:
            return name, days if op == "+" else -days
    return None, 0


def moved_column(name, days: int) -> dict:
    """The record's node for column *name* moved by *days*, as the core writes it."""
    column = {"op": "col", "name": name}
    if not days:
        return column
    moved = {"op": "integer", "value": abs(days)}
    return {"op": "+" if days > 0 else "-", "left": column, "right": moved}


def distance_text(days: int, other: str) -> str:
    """Where a date stands that is *days* after the date in *other*."""
    if not days:
        return f"equal to {other}"
    count = f"{abs(days)} day{'' if abs(days) == 1 else 's'}"
    return f"{count} {'after' if days > 0 else 'before'} {other}"


def literal_node(value, column) -> dict:
    """*value* as the record's literal for a column of *column*'s type."""
    kind = column["type"]
    return {"op": kind, "value": value if kind == "integer" else rendered(value)}


def rendered(value) -> str:
    """*value* as a report and the record write it."""
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return instant_text(value)
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def step(column):
    """The smallest difference between two values *column* holds."""
    kind = column["type"]
    if kind == "decimal":
        return Decimal(1).scaleb(-column["scale"])
    if kind == "integer":
        return 1
    return timedelta(days=1) if kind == "date" else timedelta(microseconds=1)


def shifted(value, column, steps: int):
    """*value* moved by *steps* of its column's step, or ``None`` where the column cannot
    hold the result."""
    try:
        moved = value + steps * step(column)
    except OverflowError:
        return None
    kind = column["type"]
    if kind == "decimal" and decimal_column("", column).decimal(moved) is None:
        return None
    if kind == "integer" and abs(moved) > _LARGEST:
        return None
    return moved


class Bound(NamedTuple):
    """A whole condition that compares one column with a constant."""

    field: str
    operator: str
    limit: object
    column: dict | None = None

    @property
    def ceiling(self) -> bool:
        return self.operator in ("<", "<=")

    @property
    def last(self):
        """The last value this bound accepts: its limit, or one step inside a strict one.
        ``None`` where its column holds no such value, so the bound accepts nothing."""
        if self.operator in ("<=", ">="):
            return self.limit
        return shifted(self.limit, self.column, -1 if self.ceiling else 1)

    def accepts(self, value) -> bool:
        return ORDERINGS[self.operator](value, self.limit)


def ordered_bound(rule) -> Bound | None:
    """The bound an invariant's whole condition is, if it compares a column with a constant
    of its type."""
    if rule["kind"] != "invariant":
        return None
    match rule["body"]["condition"]:
        case {
            "op": "<" | "<=" | ">" | ">=" as op,
            "left": {"op": "col", "name": field},
            "right": {"op": kind} as literal,
        } if kind in ORDERED and rule["columns"].get(field, {}).get("type") == kind:
            return Bound(field, op, literal_value(literal), rule["columns"][field])
    return None


def inclusive_decimal_bound(rule) -> Bound | None:
    """A decimal bound written with ``<=`` or ``>=``, whose examples are read as text."""
    bound = ordered_bound(rule)
    if bound and bound.column["type"] == "decimal" and bound.operator in ("<=", ">="):
        return bound
    return None


def bound_targets(field, column, operator, limit):
    """The last value a bound accepts and the first it refuses, each described."""
    bound = Bound(field, operator, limit, column)
    last = bound.last
    if last is None:
        return
    if column["type"] == "decimal":
        last = Context(prec=column["precision"] + 1).quantize(last, step(column))
    yield last, True, f"{field} at {rendered(last)}"
    outside = shifted(last, column, 1 if bound.ceiling else -1)
    if outside is not None:
        side = "above" if bound.ceiling else "below"
        yield outside, False, f"{field} at {rendered(outside)} (the first value {side} {rendered(last)})"
