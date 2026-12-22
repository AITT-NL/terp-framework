"""Declare a decimal column that the service calculates from other columns of the row."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Context, Decimal

from sqlalchemy.orm import InstanceState
from sqlalchemy.orm.attributes import NO_VALUE, flag_modified
from sqlmodel import Session

from terp.core._commit_validation import commit_validation
from terp.core._rule_expressions import (
    ColumnRef,
    DecimalColumn,
    Formula,
    Rounded,
    Subtraction,
    evaluate,
    formula_record,
)
from terp.core._rule_invariants import _unchanged
from terp.core._rule_records import rule_record, validate_metadata
from terp.core.errors import ErrorDetail, ValidationFailedError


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
