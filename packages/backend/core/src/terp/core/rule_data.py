"""Evaluate bound rules on a stored row without constructing or mutating an ORM object."""

from decimal import Decimal

from sqlalchemy import inspect

from terp.core._rule_expressions import DecimalColumn
from terp.core._rule_invariants import BoundInvariant
from terp.core._rule_locks import BoundLockedFields
from terp.core._rule_transitions import BoundTransitions
from terp.core.errors import ErrorDetail
from terp.core.rules import _bound, _BoundDerived, _revisions


class StoredRulePlan:
    """A table's scan projection and checks in the same dependency order used by saves."""

    def __init__(self, model):
        mapper = inspect(model)
        rules = _bound.get(model, ())
        revisions = _revisions.get(model, {})
        self._bindings = tuple(b for b in rules if not isinstance(b, BoundLockedFields))
        self.revisions = {b.rule.id: revisions[b.rule.id] for b in self._bindings}
        #: Field locks judge changes, so no stored row can satisfy or break one.
        self.unproven = {id: revision for id, revision in revisions.items() if id not in self.revisions}
        self.columns = {
            field: mapper.columns[field]
            for binding in self._bindings
            for field in binding.tracked_fields
        }
        self.decimals = {
            field: column
            for binding in self._bindings
            if not isinstance(binding, BoundTransitions)
            for field, column in binding.columns.items()
            if isinstance(column, DecimalColumn)
        }
        self.states = {
            binding.rule.id: {binding.rule.initial}.union(*binding.rule.moves)
            for binding in self._bindings
            if isinstance(binding, BoundTransitions)
        }

    def check(self, raw_row):
        """Yield one entry per affected rule. Issues contain field names and no row values."""
        stored = dict(raw_row)
        invalid = {}
        for field, column in self.decimals.items():
            value = stored[field]
            # SQLite's DBAPI returns INTEGER or REAL. The shortest round-tripping
            # decimal preserves retained excess places without binary float noise.
            if isinstance(value, float):
                value = Decimal(str(value))
                stored[field] = value
            if column.decimal(value) is None and not (
                value is None and column.nullable
            ):
                invalid[field] = column.name
        computed = stored.copy()
        unavailable = set()
        for binding in self._bindings:
            rule = binding.rule
            issues = [
                {"reason": "invalid_decimal", "column": invalid[field]}
                for field in binding.tracked_fields
                if field in invalid
            ]
            if isinstance(binding, _BoundDerived):
                reason = _compare_derived(binding, stored, computed, unavailable, invalid)
                if reason:
                    issues.append({"reason": reason})
            elif isinstance(binding, BoundInvariant):
                if not issues and binding.check(stored, next(iter(binding.columns))):
                    issues.append({"reason": "invariant_failed"})
            elif stored[rule.column] not in self.states[rule.id]:
                issues.append({"reason": "unknown_state"})
            if issues:
                yield rule.id, issues


def _compare_derived(binding, stored, computed, unavailable, invalid):
    target = binding.rule.target
    if unavailable.intersection(binding.inputs):
        unavailable.add(target)
        return "dependency_unavailable"
    expected = binding.calculate(computed.__getitem__)
    if isinstance(expected, ErrorDetail):
        unavailable.add(target)
        # Input-domain errors are already reported against the stored column.
        return "formula_out_of_range" if expected.loc == target else None
    computed[target] = expected
    if target not in invalid and expected != stored[target]:
        return "derived_mismatch"
    return None
