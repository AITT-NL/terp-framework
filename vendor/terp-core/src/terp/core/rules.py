"""Declare inspectable row invariants and computed decimal columns on a model."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from decimal import Context, Decimal
from graphlib import CycleError, TopologicalSorter
from typing import get_args, get_origin
from weakref import WeakKeyDictionary

from sqlalchemy import event, inspect
from sqlalchemy.orm import InstanceState, Mapper
from sqlalchemy.orm.attributes import NO_VALUE, flag_modified
from sqlmodel import Session

from terp.core._commit_validation import commit_validation
from terp.core.errors import ErrorDetail, ValidationFailedError
from terp.core._rule_expressions import (
    ColumnRef,
    Comparison,
    DecimalColumn,
    Formula,
    Subtraction,
    evaluate,
    formula_record,
    operands,
)
from terp.core._service_writes import _MANAGED_INPUT_COLUMNS


def col(field: str) -> ColumnRef:
    """Reference a mapped model field inside a rule declaration."""
    return ColumnRef(field)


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


def _validate_metadata(rule_id: str, says: str, source: str | None) -> None:
    if not re.fullmatch(r"[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_-]*)*", rule_id):
        raise ValueError(f"Invalid business rule ID {rule_id!r}")
    if not _valid_text(says) or (source is not None and not _valid_text(source)):
        raise ValueError(
            f"{rule_id} needs a nonempty owner sentence and source if provided"
        )


@dataclass(frozen=True)
class Invariant:
    """Check a condition when a row is created or one of its inputs changes."""

    id: str
    condition: Comparison
    says: str
    source: str | None = None

    def __post_init__(self) -> None:
        _validate_metadata(self.id, self.says, self.source)
        if not isinstance(self.condition, Comparison):
            raise TypeError(
                f"{self.id} needs a declared column comparison using <= or >="
            )


@dataclass(frozen=True)
class Derived:
    """Compute a decimal output on every save from this row's column expressions."""

    id: str
    target: str
    formula: Formula
    says: str
    source: str | None = None

    def __post_init__(self) -> None:
        _validate_metadata(self.id, self.says, self.source)
        if not isinstance(self.formula, (ColumnRef, Subtraction)):
            raise TypeError(f"{self.id} needs a declared column or subtraction formula")


type Rule = Invariant | Derived


@dataclass(frozen=True, init=False)
class Rules:
    """Attach independent named rules to a table with a ClassVar[Rules]."""

    entries: tuple[Rule, ...]

    def __init__(self, *rules: Rule) -> None:
        if not all(isinstance(rule, (Invariant, Derived)) for rule in rules):
            raise TypeError("Rules expects Invariant or Derived declarations")
        ordered = tuple(sorted(rules, key=lambda rule: rule.id))
        if len({rule.id for rule in ordered}) != len(ordered):
            raise ValueError("Duplicate business rule ID on the same table")
        object.__setattr__(self, "entries", ordered)

    @property
    def invariants(self) -> tuple[Invariant, ...]:
        return tuple(rule for rule in self.entries if isinstance(rule, Invariant))


def _literal(value: Decimal | int) -> str:
    literal = (
        format(value, "f") if isinstance(value, Decimal) and value else str(int(value))
    )
    return literal.rstrip("0").rstrip(".") if "." in literal else literal


@dataclass(frozen=True)
class _BoundRule:
    rule: Rule
    table: str
    inputs: tuple[str, ...]
    columns: dict[str, DecimalColumn]
    dependencies: dict[str, str]

    def record(self) -> dict:
        rule = self.rule
        if isinstance(rule, Derived):
            target = self.columns[rule.target].name
            kind, writes = "derived", [target]
            body = {
                "target": target,
                "formula": formula_record(rule.formula, self.columns),
            }
        else:
            condition = rule.condition
            kind, writes = "invariant", []
            body = {
                "condition": {
                    "op": condition.operator,
                    "left": {"op": "col", "name": self.columns[condition.field].name},
                    "right": {"op": "decimal", "value": _literal(condition.limit)},
                }
            }
        record = {
            "id": rule.id,
            "table": self.table,
            "kind": kind,
            "says": rule.says,
            "semanticsVersion": 1,
            "columns": {
                column.name: column.record() for column in self.columns.values()
            },
            "reads": sorted({self.columns[key].name for key in self.inputs}),
            "writes": writes,
            "dependencies": self.dependencies.copy(),
            "body": body,
        }
        if rule.source is not None:
            record["source"] = rule.source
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

    def apply(self, session: Session, state: InstanceState) -> ErrorDetail | None:
        rule = self.rule
        if isinstance(rule, Invariant):
            field = rule.condition.field
            previous, value = commit_validation.rule_input(session, state, field)
            if previous is value or (
                (isinstance(value, Decimal) or type(value) is int)
                and Decimal(value).is_finite()
                and value == previous
            ):
                return None  # An unchanged historical value can stand.
            column = self.columns[field]
            number = column.decimal(value)
            if number is None:
                return ErrorDetail(code=rule.id, loc=field, msg=column.requirement())
            valid = (
                number <= rule.condition.limit
                if rule.condition.operator == "<="
                else number >= rule.condition.limit
            )
            return (
                None if valid else ErrorDetail(code=rule.id, loc=field, msg=rule.says)
            )

        values = {}
        for field in dict.fromkeys(self.inputs):
            _, raw = commit_validation.rule_input(session, state, field)
            column = self.columns[field]
            number = column.decimal(raw)
            if number is None:
                return ErrorDetail(code=rule.id, loc=field, msg=column.requirement())
            values[field] = number
        # The inputs have at most 15 integer and 15 fractional places. Summing N
        # signed terms needs at most len(str(N)) more places, including intermediates.
        context = Context(prec=30 + len(str(len(self.inputs))))
        result = evaluate(rule.formula, values, context)
        target = self.columns[rule.target]
        if target.decimal(result) is None:
            return ErrorDetail(code=rule.id, loc=rule.target, msg=target.requirement())
        setattr(state.object, rule.target, result)
        if state.persistent and not state.attrs[rule.target].history.has_changes():
            # A refresh can make a driver's rounded value look equal to the result.
            # Persist the exact output when the journal recorded a different write.
            flushed = commit_validation.last_flushed_value(session, state, rule.target)
            if flushed is not NO_VALUE and target.decimal(flushed) != result:
                flag_modified(state.object, rule.target)
        return None


_bound: WeakKeyDictionary[type, tuple[_BoundRule, ...]] = WeakKeyDictionary()


def _bind_rules(mapper: Mapper, declarations: Rules) -> tuple[_BoundRule, ...]:
    writers = {}
    inputs = {}
    by_id = {rule.id: rule for rule in declarations.entries}
    for rule in declarations.entries:
        if isinstance(rule, Derived):
            column = mapper.columns.get(rule.target)
            if rule.target in _MANAGED_INPUT_COLUMNS or (
                column is not None and column.name in _MANAGED_INPUT_COLUMNS
            ):
                raise ValueError(
                    f"{rule.id} cannot write a framework-managed column {rule.target}"
                )
            if rule.target in writers:
                raise ValueError(
                    f"{rule.id} and {writers[rule.target]} both write {rule.target}"
                )
            writers[rule.target] = rule.id
            inputs[rule.id] = tuple(operands(rule.formula))
        else:
            inputs[rule.id] = (rule.condition.field,)
    dependencies = {
        key: {writers[field] for field in fields if field in writers}
        for key, fields in inputs.items()
    }
    try:
        ordered = tuple(TopologicalSorter(dependencies).static_order())
    except CycleError as exc:
        raise ValueError(
            f"Cycle in derived rules on {mapper.local_table.fullname}: {exc.args[1]}"
        ) from exc
    revisions = {}
    bound = []
    for key in ordered:
        rule = by_id[key]
        fields = dict.fromkeys(inputs[key])
        if isinstance(rule, Derived):
            fields[rule.target] = None
        columns = {field: DecimalColumn.bind(mapper, key, field) for field in fields}
        if isinstance(rule, Derived):
            target = columns[rule.target]
            if any(col.scale > target.scale for col in columns.values()):
                raise ValueError(
                    f"{key} needs a target scale that holds every input scale"
                )
            if not target.personal and any(col.personal for col in columns.values()):
                raise ValueError(f"{key} needs a Personal target for personal inputs")
        elif columns[rule.condition.field].decimal(rule.condition.limit) is None:
            raise ValueError(
                f"{key} needs an exact decimal limit that fits {rule.condition.field}"
            )
        binding = _BoundRule(
            rule,
            mapper.local_table.fullname,
            inputs[key],
            columns,
            {dep: revisions[dep] for dep in sorted(dependencies[key])},
        )
        revisions[key] = binding.record()["contentHash"]
        bound.append(binding)
    # All derived assignments precede the invariant checks that can refuse a row.
    return tuple(sorted(bound, key=lambda b: isinstance(b.rule, Invariant)))


@event.listens_for(Mapper, "after_mapper_constructed")
def _register_rules(mapper: Mapper, model: type) -> None:
    declarations = getattr(model, "rules", None)
    if isinstance(declarations, Rules):
        bound = _bind_rules(mapper, declarations)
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
            for field in binding.columns:
                mapper.get_property(field).active_history = True
        _bound[model] = bound


def declared_rules(model: type) -> list[dict]:
    """Return fresh, ID-ordered, bound rule records for schema inspection."""
    return [b.record() for b in sorted(_bound.get(model, ()), key=lambda b: b.rule.id)]


def validate_rule_inputs(model: type | None, *schemas: type) -> None:
    """Refuse a write DTO that exposes an output, including through a validation alias."""
    for binding in _bound.get(model, ()) if isinstance(model, type) else ():
        rule = binding.rule
        if isinstance(rule, Derived):
            for schema in schemas:
                for name, field in getattr(schema, "model_fields", {}).items():
                    alias = field.validation_alias
                    if (
                        rule.target == name
                        or rule.target == alias
                        or rule.target in getattr(alias, "choices", ())
                    ):
                        raise TypeError(
                            f"{schema.__name__} exposes {rule.target}, computed by {rule.id}. Remove it from the input schema."
                        )


def _service_schemas(service: type, base: type, parameters: dict):
    """Resolve the create and update DTOs through intermediate generic service bases."""
    for generic in vars(service).get("__orig_bases__", service.__bases__):
        origin = get_origin(generic) or generic
        if not isinstance(origin, type) or not issubclass(origin, base):
            continue
        args = tuple(parameters.get(arg, arg) for arg in get_args(generic))
        if origin is base:
            yield from args[1:]
        else:
            yield from _service_schemas(
                origin, base, dict(zip(origin.__parameters__, args))
            )


def validate_service_inputs(service: type, base: type) -> None:
    model = getattr(service, "model", None)
    if isinstance(model, type) and any(
        isinstance(b.rule, Derived) for b in _bound.get(model, ())
    ):
        validate_rule_inputs(model, *_service_schemas(service, base, {}))


def validate_row_rules(session: Session, entity: object) -> None:
    bindings = _bound.get(type(entity))
    if not bindings:
        return
    state = inspect(entity)
    details = []
    with session.no_autoflush:
        for binding in bindings:
            if detail := binding.apply(session, state):
                if isinstance(binding.rule, Derived):
                    raise ValidationFailedError(details=[detail])
                details.append(detail)
    if details:
        raise ValidationFailedError(details=details)
