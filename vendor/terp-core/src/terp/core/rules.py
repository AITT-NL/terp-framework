"""Declare inspectable row invariants, computed decimals, status transitions and field locks on a model."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from graphlib import CycleError, TopologicalSorter
from typing import get_args, get_origin
from weakref import WeakKeyDictionary

from sqlalchemy import event, inspect
from sqlalchemy.orm import InstrumentedAttribute, Mapper
from sqlmodel import Session

from terp.core._commit_validation import commit_validation
from terp.core.errors import AppError, ErrorDetail, NotFoundError, StaleDataError, ValidationFailedError
from terp.core._rule_expressions import (
    ColumnRef,
    Condition,
    DecimalColumn,
    formula_scale,
    not_a_condition,
    operands,
)
from terp.core._rule_derived import Derived, _BoundDerived
from terp.core._rule_invariants import BoundInvariant, condition_fields
from terp.core._lock_history import LockStep, locked_models
from terp.core._rule_locks import BoundLockedFields, LockedFields
from terp.core._rule_records import (
    decision_content_hash as decision_content_hash,
    example_content_hash as example_content_hash,
    rule_content_hash as rule_content_hash,
    require_supported_rule,
    validate_metadata,
)
from terp.core._rule_transitions import BoundTransitions, Transitions
from terp.core._service_writes import _MANAGED_INPUT_COLUMNS


def col(field: str) -> ColumnRef:
    """Name a column in a rule. <, <=, > and >= bound a decimal, integer, date or datetime
    column (col("capacity") >= 1), or compare two of one type, and two dates at a distance
    (col("ends_on") >= col("starts_on") + timedelta(days=2)). .equals("draft") and
    .not_equals() test text; .is_null() a nullable column, which a comparison on it needs.
    Join them with &, | and ~. A rule about now or other rows belongs in the service.
    """
    return ColumnRef(field)


def round_to_column(
    column: InstrumentedAttribute, value: Decimal | int, *, mode: str
) -> Decimal:
    """Round a custom write to a mapped decimal column, using an explicit mode."""
    if not isinstance(column, InstrumentedAttribute):
        raise TypeError(
            "round_to_column expects a mapped decimal column such as Quote.amount"
        )
    bound = DecimalColumn.bind(
        inspect(column.class_), "round_to_column", column.key, allow_nullable=True
    )
    result = bound.rounded(value, mode)
    if result is None:
        raise ValidationFailedError(
            details=[
                ErrorDetail(
                    code=ValidationFailedError.code,
                    loc=column.key,
                    msg=f"{bound.name} requires a finite decimal that fits precision {bound.precision} and scale {bound.scale} after rounding.",
                )
            ]
        )
    return result


@dataclass(frozen=True)
class Invariant:
    """Check a condition when a row is created or one of its inputs changes.
    A write that breaks it is a 400 validation_failed naming the rule's sentence.
    """

    id: str
    condition: Condition
    says: str
    source: str | None = None

    def __post_init__(self) -> None:
        validate_metadata(self.id, self.says, self.source)
        if not isinstance(self.condition, Condition):
            raise TypeError(
                f"{self.id} needs a declared column comparison or condition; "
                f"{not_a_condition(self.condition)}"
            )


type Rule = Invariant | Derived | Transitions | LockedFields


@dataclass(frozen=True, init=False)
class Rules:
    """Attach independent named rules to a table with a ClassVar[Rules]."""

    entries: tuple[Rule, ...]

    def __init__(self, *rules: Rule) -> None:
        if not all(
            isinstance(rule, (Invariant, Derived, Transitions, LockedFields)) for rule in rules
        ):
            raise TypeError(
                "Rules expects Invariant, Derived, Transitions or LockedFields declarations"
            )
        ordered = tuple(sorted(rules, key=lambda rule: rule.id))
        if len({rule.id for rule in ordered}) != len(ordered):
            raise ValueError("Duplicate business rule ID on the same table")
        object.__setattr__(self, "entries", ordered)

    @property
    def invariants(self) -> tuple[Invariant, ...]:
        return tuple(rule for rule in self.entries if isinstance(rule, Invariant))


type _BoundRule = _BoundDerived | BoundInvariant | BoundTransitions | BoundLockedFields


_bound: WeakKeyDictionary[type, tuple[_BoundRule, ...]] = WeakKeyDictionary()
#: Each bound rule's content hash by id: the revision an owner accepts, and the one a write's
#: audit record and a refusal's log line name.
_revisions: WeakKeyDictionary[type, dict[str, str]] = WeakKeyDictionary()


def _bind_rules(mapper: Mapper, declarations: Rules) -> tuple[_BoundRule, ...]:
    writers = {}
    inputs = {}
    graphs = {}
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
        elif isinstance(rule, LockedFields):
            inputs[rule.id] = (rule.state, *rule.fields)
        elif isinstance(rule, Invariant):
            inputs[rule.id] = condition_fields(rule.condition)
        else:
            inputs[rule.id] = (rule.column,)
            graphs.setdefault(rule.column, set()).add(rule.id)
    dependencies = {
        key: {writers[field] for field in fields if field in writers}
        for key, fields in inputs.items()
    }
    # A new way back to an editable state changes what a lock protects, so its revision
    # follows its graph's. Bind the graph first.
    for rule in declarations.entries:
        if isinstance(rule, LockedFields):
            dependencies[rule.id] |= graphs.get(rule.state, set())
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
        deps = {dep: revisions[dep] for dep in sorted(dependencies[key])}
        if isinstance(rule, LockedFields):
            binding = BoundLockedFields.bind(mapper, rule, declarations, writers, deps)
        elif isinstance(rule, Transitions):
            binding = BoundTransitions.bind(mapper, rule)
        elif isinstance(rule, Invariant):
            binding = BoundInvariant.bind(rule, mapper, deps)
        else:
            fields = dict.fromkeys((*inputs[key], rule.target))
            columns = {
                field: DecimalColumn.bind(mapper, key, field) for field in fields
            }
            target = columns[rule.target]
            if formula_scale(rule.formula, columns, target.scale) > target.scale:
                raise ValueError(
                    f"{key} needs a target scale that holds the formula scale. Use .rounded(mode=...) to round explicitly."
                )
            if not target.personal and any(col.personal for col in columns.values()):
                raise ValueError(f"{key} needs a Personal target for personal inputs")
            binding = _BoundDerived(
                rule, mapper.local_table.fullname, inputs[key], columns, deps
            )
        revisions[key] = binding.record()["contentHash"]
        bound.append(binding)
    # Compute every output before checking the proposed row.
    # Check all moves before a field conflict, independent of rule ID order.
    return tuple(sorted(bound, key=lambda b: (not isinstance(b.rule, Derived), isinstance(b.rule, LockedFields))))


def _refuse_unwrapped(model: type, declarations: object) -> None:
    """Refuse rule declarations a table holds in any shape but ``Rules``: none of them would
    ever be checked. Anything else named ``rules`` (a column, a method) is the model's own."""
    held = declarations if isinstance(declarations, (list, tuple, set, frozenset)) else (declarations,)
    if declarations is Rules or any(isinstance(item, (Invariant, Derived, Transitions, LockedFields)) for item in held):
        raise TypeError(
            f"{model.__qualname__}.rules holds business rules that would never be checked. "
            "Declare them as rules: ClassVar[Rules] = Rules(...)."
        )


def _refuse_second_class(mapper: Mapper, model: type, ruled: bool) -> None:
    """Refuse two classes on one table when either declares rules.

    A save is held to the rules of the class it saves, so the other class would skip them."""
    for other in mapper.registry.mappers:
        if other is mapper or other.local_table is not mapper.local_table:
            continue
        if ruled or other.class_ in _bound:
            raise ValueError(
                f"{model.__qualname__} and {other.class_.__qualname__} both map the table "
                f"{mapper.local_table}, which has business rules. A save through the class that does "
                "not declare them would skip them. Map the table once."
            )


@event.listens_for(Mapper, "after_mapper_constructed")
def _register_rules(mapper: Mapper, model: type) -> None:
    declarations = getattr(model, "rules", None)
    _refuse_second_class(mapper, model, isinstance(declarations, Rules))
    if not isinstance(declarations, Rules):
        _refuse_unwrapped(model, declarations)
        return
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
        for field in binding.tracked_fields:
            mapper.get_property(field).active_history = True
    fields = {field for b in bound for field in b.tracked_fields}
    if locks := tuple(b for b in bound if isinstance(b, BoundLockedFields)):
        locked_models[model] = locks
        fields.update({"id", "tenant_id"})
    commit_validation.track_rule_inputs(model, fields)
    _bound[model] = bound
    _revisions[model] = {binding.rule.id: binding.record()["contentHash"] for binding in bound}


def transition_rules(model: type):
    return tuple(binding.rule for binding in _bound.get(model, ())
                 if isinstance(binding, BoundTransitions))


def available_transitions(session: Session, row, *, column: str = "status") -> list[str]:
    """Authorized destinations for a visible row, subject to all column rules.

    This is a presentation hint for the owning module's normal PATCH policy.
    Custom actions with stricter policies must narrow it. Saving still checks
    the current row, version, invariants and grants independently.
    """
    from terp.core._transition_authority import allows_transition, may_edit
    from terp.core.errors import PermissionDeniedError
    from terp.core.relations import require_relation

    model = type(row)
    if not may_edit(session, row):
        return []
    try:
        require_relation(session, row, retain=False)
    except PermissionDeniedError:
        return []
    choices = [
        {target for (source, target), grant in rule.moves.items()
         if source == getattr(row, column)
         and (grant is None or allows_transition(session, model, grant))}
        for rule in transition_rules(model) if rule.column == column
    ]
    return sorted(set.intersection(*choices)) if choices else []


def transition_permissions(model: type):
    for rule in transition_rules(model):
        for permission in rule.moves.values():
            if permission is not None:
                yield rule.id, permission


def declared_rules(model: type) -> list[dict]:
    """Return fresh, ID-ordered, bound rule records for schema inspection."""
    records = [b.record() for b in sorted(_bound.get(model, ()), key=lambda b: b.rule.id)]
    for record in records:
        require_supported_rule(record)
    return records


def validate_rule_inputs(model: type | None, *schemas: type) -> None:
    """Refuse a write DTO that exposes an output, including through a validation alias."""
    for binding in _bound.get(model, ()) if isinstance(model, type) else ():
        rule = binding.rule
        if isinstance(binding, BoundLockedFields):
            binding.validate_inputs(schemas)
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
        isinstance(b.rule, (Derived, LockedFields)) for b in _bound.get(model, ())
    ):
        validate_rule_inputs(model, *_service_schemas(service, base, {}))


def validate_row_rules(session: Session, entity: object, *, locks=None) -> dict[str, str]:
    """Hold *entity* to its table's rules: the revision of each rule that judged it, by id.

    A rule judges a write that creates the row or changes what the rule reads, calculates or
    moves (ADR 0230), and those revisions are what the write's audit record carries. A refusal
    carries the revision of each rule whose verdict it is in its log context, never in its
    response. A value its column cannot hold is no rule's verdict (ADR 0230 decision 3), so its
    refusal names no rule.
    """
    bindings = _bound.get(type(entity))
    if not bindings:
        return {}
    revisions = _revisions[type(entity)]
    state = inspect(entity)
    judged: dict[str, str] = {}
    refused: dict[str, str] = {}
    details = []
    with session.no_autoflush:
        for binding in bindings:
            rule_id = binding.rule.id
            try:
                outcome = binding.apply(session, state)
            except (NotFoundError, StaleDataError):
                raise  # The row or version was unavailable. No rule decided the write.
            except AppError as exc:
                # A refused transition or field lock logs only the deciding rule revision.
                exc.log_context["rules"] = {rule_id: revisions[rule_id]}
                raise
            if isinstance(outcome, ErrorDetail):
                if isinstance(binding.rule, Derived):
                    # A calculation refuses only what a column cannot hold: no rule's verdict.
                    raise ValidationFailedError(details=[outcome])
                if outcome.code == rule_id:
                    refused[rule_id] = revisions[rule_id]
                if outcome not in details:  # Two rules can need the same value of one column.
                    details.append(outcome)
            elif isinstance(outcome, LockStep):
                if locks is not None:
                    locks[rule_id] = outcome
                if outcome.judged:
                    judged[rule_id] = revisions[rule_id]
            elif outcome:
                judged[rule_id] = revisions[rule_id]
    if details:
        raise ValidationFailedError(details=details, log_context={"rules": refused} if refused else None)
    return judged
