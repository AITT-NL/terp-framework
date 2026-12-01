"""Declare a row invariant with Rules(Invariant(id, col(field) <= limit, says=...))."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from decimal import Decimal
from weakref import WeakKeyDictionary

from sqlalchemy import Float, Numeric, event, inspect
from sqlalchemy.orm import Mapper
from sqlmodel import Session

from terp.core._commit_validation import commit_validation
from terp.core.errors import ErrorDetail, ValidationFailedError
from terp.core.personal import personal_fields


@dataclass(frozen=True)
class _Comparison:
    field: str
    operator: str
    limit: Decimal | int

    def __bool__(self) -> bool:
        raise TypeError("A declared comparison cannot run as a Python truth test.")


@dataclass(frozen=True)
class _Column:
    field: str

    def __bool__(self) -> bool:
        raise TypeError("A declared column cannot run as a Python truth test.")

    def __le__(self, value: Decimal | int) -> _Comparison:
        return _Comparison(self.field, "<=", value)

    def __ge__(self, value: Decimal | int) -> _Comparison:
        return _Comparison(self.field, ">=", value)


def col(field: str) -> _Column:
    """Reference a mapped model field inside a rule declaration."""
    return _Column(field)


# The contract requires at least one visible character and Unicode scalar text.
_VISIBLE = re.compile(
    r"[^\x00-\x20\x7f-\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]"
)


def _valid_text(text: str) -> bool:
    return (
        isinstance(text, str)
        and bool(_VISIBLE.search(text))
        and not re.search(r"[\ud800-\udfff]", text)
    )


@dataclass(frozen=True)
class Invariant:
    """Check a condition when a row is created or one of its inputs changes."""

    id: str
    condition: _Comparison
    says: str
    source: str | None = None

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_-]*)*", self.id):
            raise ValueError(f"Invalid business rule ID {self.id!r}")
        if not _valid_text(self.says) or (
            self.source is not None and not _valid_text(self.source)
        ):
            raise ValueError(
                f"{self.id} needs a nonempty owner sentence and source if provided"
            )
        if not isinstance(self.condition, _Comparison):
            raise TypeError(
                f"{self.id} needs a declared column comparison using <= or >="
            )


@dataclass(frozen=True, init=False)
class Rules:
    """Attach independent named rules to a table with a ClassVar[Rules]."""

    invariants: tuple[Invariant, ...]

    def __init__(self, *invariants: Invariant) -> None:
        if not all(isinstance(rule, Invariant) for rule in invariants):
            raise TypeError("Rules expects Invariant declarations")
        ordered = tuple(sorted(invariants, key=lambda rule: rule.id))
        if len({rule.id for rule in ordered}) != len(ordered):
            raise ValueError("Duplicate business rule ID on the same table")
        object.__setattr__(self, "invariants", ordered)


def _fits(value: Decimal, precision: int, scale: int) -> bool:
    if not value.is_finite():
        return False
    if value.is_zero():
        return True
    parts = value.as_tuple()
    excess_places = -parts.exponent - scale
    return value.adjusted() < precision - scale and (
        excess_places <= 0 or not any(parts.digits[-excess_places:])
    )


@dataclass(frozen=True)
class _BoundInvariant:
    rule: Invariant
    table: str
    column: str
    precision: int
    scale: int
    personal: bool
    limit: Decimal

    def record(self) -> dict:
        literal = format(self.limit, "f") if self.limit else "0"
        if "." in literal:
            literal = literal.rstrip("0").rstrip(".")
        condition = {
            "op": self.rule.condition.operator,
            "left": {"op": "col", "name": self.column},
            "right": {"op": "decimal", "value": literal},
        }
        record = {
            "id": self.rule.id,
            "table": self.table,
            "kind": "invariant",
            "says": self.rule.says,
            "semanticsVersion": 1,
            "columns": {
                self.column: {
                    "type": "decimal",
                    "precision": self.precision,
                    "scale": self.scale,
                    "nullable": False,
                    "personal": self.personal,
                }
            },
            "reads": [self.column],
            "writes": [],
            "dependencies": {},
            "body": {"condition": condition},
        }
        if self.rule.source is not None:
            record["source"] = self.rule.source
        canonical = json.dumps(
            {"schemaVersion": 1, "subject": "rule", "record": record},
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
        return {
            **record,
            "contentHash": "sha256:" + hashlib.sha256(canonical).hexdigest(),
        }

    def matches(self, value: Decimal) -> bool:
        if self.rule.condition.operator == "<=":
            return value <= self.limit
        return value >= self.limit

    def refusal(self, previous: object, value: object) -> ErrorDetail | None:
        if previous is value:
            return None
        if type(value) is int:
            value = Decimal(value)
        if isinstance(value, Decimal) and value.is_finite() and value == previous:
            return None  # An unchanged historical value can stand.
        if not isinstance(value, Decimal) or not _fits(
            value, self.precision, self.scale
        ):
            message = f"{self.column} requires an exact decimal of precision {self.precision} and scale {self.scale}."
        elif self.matches(value):
            return None
        else:
            message = self.rule.says
        return ErrorDetail(
            code=self.rule.id, loc=self.rule.condition.field, msg=message
        )


_bound: WeakKeyDictionary[type, tuple[_BoundInvariant, ...]] = WeakKeyDictionary()


def _bind(mapper: Mapper, rule: Invariant) -> _BoundInvariant:
    field = rule.condition.field
    column = mapper.columns.get(field)
    if column is None:
        raise ValueError(
            f"{rule.id} names unknown column {field!r} on {mapper.local_table.name}"
        )
    numeric = column.type
    if (
        not isinstance(numeric, Numeric)
        or isinstance(numeric, Float)
        or not numeric.asdecimal
        or numeric.precision is None
        or numeric.scale is None
        or not 0 <= numeric.scale <= numeric.precision <= 15
        or numeric.precision < 1
    ):
        raise ValueError(
            f"{rule.id} needs a bounded decimal column {field} with precision 1–15 and scale 0–precision"
        )
    if (
        column.nullable
        or column.foreign_keys
        or column.onupdate is not None
        or column.server_onupdate is not None
    ):
        raise ValueError(
            f"{rule.id} needs a non-nullable, row-owned decimal column {field}"
        )
    limit = rule.condition.limit
    if (type(limit) is not int and not isinstance(limit, Decimal)) or not _fits(
        Decimal(limit), numeric.precision, numeric.scale
    ):
        raise ValueError(f"{rule.id} needs an exact decimal limit that fits {field}")
    return _BoundInvariant(
        rule,
        mapper.local_table.fullname,
        column.name,
        numeric.precision,
        numeric.scale,
        field in personal_fields(mapper.class_),
        Decimal(limit),
    )


@event.listens_for(Mapper, "after_mapper_constructed")
def _register_rules(mapper: Mapper, model: type) -> None:
    declarations = getattr(model, "rules", None)
    if isinstance(declarations, Rules):
        bound = tuple(_bind(mapper, rule) for rule in declarations.invariants)
        ids = {binding.rule.id for binding in bound}
        for other in mapper.registry.mappers:
            duplicates = ids.intersection(
                b.rule.id for b in _bound.get(other.class_, ())
            )
            if other is not mapper and duplicates:
                raise ValueError(
                    f"Business rule IDs must be unique across tables: {sorted(duplicates)}"
                )
        for binding in bound:
            # Remember the original on assignment even when the field was expired.
            mapper.get_property(binding.rule.condition.field).active_history = True
        _bound[model] = bound


def declared_rules(model: type) -> list[dict]:
    """Return fresh, ID-ordered, bound rule records for schema inspection."""
    return [binding.record() for binding in _bound.get(model, ())]


def validate_row_rules(session: Session, entity: object) -> None:
    bindings = _bound.get(type(entity))
    if not bindings:
        return
    state = inspect(entity)
    details = []
    with session.no_autoflush:
        for binding in bindings:
            field = binding.rule.condition.field
            previous, value = commit_validation.rule_input(session, state, field)
            if detail := binding.refusal(previous, value):
                details.append(detail)
    if details:
        raise ValidationFailedError(details=details)
