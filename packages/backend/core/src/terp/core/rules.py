"""Declare inspectable row invariants, computed decimal columns and status transitions on a model."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Context, Decimal
from graphlib import CycleError, TopologicalSorter
from typing import get_args, get_origin
from weakref import WeakKeyDictionary

from sqlalchemy import event, inspect
from sqlalchemy.orm import InstanceState, InstrumentedAttribute, Mapper
from sqlalchemy.orm.attributes import NO_VALUE, flag_modified
from sqlmodel import Session

from terp.core._commit_validation import commit_validation
from terp.core.errors import AppError, ErrorDetail, NotFoundError, StaleDataError, ValidationFailedError
from terp.core._rule_expressions import (
    ColumnRef,
    Condition,
    DecimalColumn,
    Formula,
    Rounded,
    Subtraction,
    evaluate,
    formula_record,
    formula_scale,
    not_a_condition,
    operands,
)
from terp.core._rule_invariants import BoundInvariant, _unchanged, condition_fields
from terp.core._lock_history import LockStep, locked_models
from terp.core._rule_locks import BoundLockedFields, LockedFields
from terp.core._rule_records import (
    decision_content_hash as decision_content_hash,
    example_content_hash as example_content_hash,
    rule_content_hash as rule_content_hash,
    require_supported_rule,
    rule_record,
    validate_metadata,
)
from terp.core._rule_transitions import BoundTransitions, Transitions
from terp.core._service_writes import _MANAGED_INPUT_COLUMNS


def col(field: str) -> ColumnRef:
    """Reference a mapped model field inside a rule declaration.
    <, <=, > and >= bound a decimal, integer, date or datetime column, such as
    col("capacity") >= 1, and compare two columns of one type, such as
    col("ends_at") > col("starts_at"). col("status").equals("draft") and .not_equals("void")
    test a text column; col("closed_at").is_null() a nullable one, which a comparison on it
    needs. Join them with &, | and ~. Arithmetic on dates, a rule relative to now or one
    over other rows is not declarable: the service checks it (see BaseService.create).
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


@dataclass(frozen=True)
class Derived:
    """Compute a decimal output from this row's column expressions.

    A save computes it when it creates the row or changes one of its inputs. A save that
    leaves every input alone keeps the stored output, which an earlier formula may have
    produced: only a data migration recomputes history. A value the caller writes to the
    output is never used."""

    id: str
    target: str
    formula: Formula
    says: str
    source: str | None = None

    def __post_init__(self) -> None:
        validate_metadata(self.id, self.says, self.source)
        if not isinstance(self.formula, (ColumnRef, Subtraction, Rounded)):
            raise TypeError(
                f"{self.id} needs a declared column or subtraction formula, optionally rounded"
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
                "Rules expects Invariant, Derived or Transitions declarations, or an experimental field lock"
            )
        ordered = tuple(sorted(rules, key=lambda rule: rule.id))
        if len({rule.id for rule in ordered}) != len(ordered):
            raise ValueError("Duplicate business rule ID on the same table")
        object.__setattr__(self, "entries", ordered)

    @property
    def invariants(self) -> tuple[Invariant, ...]:
        return tuple(rule for rule in self.entries if isinstance(rule, Invariant))


@dataclass(frozen=True)
class _BoundDerived:
    rule: Derived
    table: str
    inputs: tuple[str, ...]
    columns: dict[str, DecimalColumn]
    dependencies: dict[str, str]

    @property
    def tracked_fields(self):
        return self.columns.keys()

    def record(self) -> dict:
        rule = self.rule
        target = self.columns[rule.target].name
        return rule_record(
            rule,
            self.table,
            "derived",
            columns={column.name: column.record() for column in self.columns.values()},
            reads=sorted({self.columns[key].name for key in self.inputs}),
            writes=[target],
            dependencies=self.dependencies.copy(),
            body={
                "target": target,
                "formula": formula_record(
                    rule.formula, self.columns, self.columns[rule.target].scale
                ),
            },
        )

    def evaluate(
        self, formula: Formula, read: Callable[[str], object]
    ) -> Decimal | ErrorDetail:
        """Evaluate a formula or one of its operands at this rule's decimal precision."""
        rule = self.rule
        values = {}
        for field in dict.fromkeys(self.inputs):
            raw = read(field)
            column = self.columns[field]
            number = column.decimal(raw)
            if number is None:
                return ErrorDetail(code=ValidationFailedError.code, loc=field, msg=column.requirement(raw))
            values[field] = number
        # The inputs have at most 15 integer and 15 fractional places. Summing N
        # signed terms needs at most len(str(N)) more places, including intermediates.
        context = Context(prec=30 + len(str(len(self.inputs))))
        return evaluate(formula, values, context, self.columns[rule.target].scale)

    def calculate(self, read: Callable[[str], object]) -> Decimal | ErrorDetail:
        rule = self.rule
        result = self.evaluate(rule.formula, read)
        if isinstance(result, ErrorDetail):
            return result
        target = self.columns[rule.target]
        if target.decimal(result) is None:
            return ErrorDetail(
                code=ValidationFailedError.code, loc=rule.target, msg=target.requirement(result)
            )
        return result

    def apply(self, session: Session, state: InstanceState) -> ErrorDetail | bool:
        """A refusal, or whether this rule judged the write: it calculates its output on a new
        row and on one whose inputs moved, and otherwise the stored output stands."""
        rule = self.rule
        if state.has_identity and all(
            _unchanged(*commit_validation.rule_input(session, state, field)) for field in self.inputs
        ):
            # No input moved, so the stored output stands (ADR 0230), and a value written to it
            # is put back: a write that leaves a rule's columns alone is not judged by it.
            stored, written = commit_validation.rule_input(session, state, rule.target)
            if stored is not NO_VALUE and not _unchanged(stored, written):
                self._assign(session, state, stored)
            return False
        result = self.calculate(lambda field: commit_validation.rule_input(session, state, field)[1])
        if isinstance(result, ErrorDetail):
            return result
        self._assign(session, state, result)
        return True

    def _assign(self, session: Session, state: InstanceState, value: Decimal) -> None:
        target = self.rule.target
        setattr(state.object, target, value)
        if state.persistent and not state.attrs[target].history.has_changes():
            # A refresh can make a driver's rounded value look equal to the output.
            # Persist the exact output when the journal recorded a different write.
            flushed = commit_validation.last_flushed_value(session, state, target)
            if flushed is not NO_VALUE and self.columns[target].decimal(flushed) != value:
                flag_modified(state.object, target)


type _BoundRule = _BoundDerived | BoundInvariant | BoundTransitions | BoundLockedFields


_bound: WeakKeyDictionary[type, tuple[_BoundRule, ...]] = WeakKeyDictionary()
#: Each bound rule's content hash by id: the revision an owner accepts, and the one a write's
#: audit record and a refusal's log line name.
_revisions: WeakKeyDictionary[type, dict[str, str]] = WeakKeyDictionary()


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
        elif isinstance(rule, LockedFields):
            inputs[rule.id] = (rule.state, *rule.fields)
        elif isinstance(rule, Invariant):
            inputs[rule.id] = condition_fields(rule.condition)
        else:
            inputs[rule.id] = (rule.column,)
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
        if isinstance(rule, LockedFields):
            bound.append(BoundLockedFields.bind(mapper, rule, declarations, writers))
            continue
        if isinstance(rule, Transitions):
            bound.append(BoundTransitions.bind(mapper, rule))
            continue
        deps = {dep: revisions[dep] for dep in sorted(dependencies[key])}
        if isinstance(rule, Invariant):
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


@event.listens_for(Mapper, "after_mapper_constructed")
def _register_rules(mapper: Mapper, model: type) -> None:
    declarations = getattr(model, "rules", None)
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
