"""Find rounding boundaries and vary one occurrence in the formula at a time."""

from dataclasses import dataclass, replace
from decimal import Decimal
from fractions import Fraction
from math import lcm

from terp.core._rule_expressions import ColumnRef, Formula, Rounded, Subtraction
from terp.core.rules import _BoundDerived


_NEAREST = {
    "half_even": ("half_up", "half_down"),
    "half_up": ("half_even",),
    "half_down": ("half_even",),
}

_DIRECTED = {"ceiling": "floor", "floor": "ceiling", "up": "down", "down": "up"}


def _rounds(expr, path=()):
    if isinstance(expr, Rounded):
        yield path, expr
        yield from _rounds(expr.arg, (*path, "arg"))
    elif isinstance(expr, Subtraction):
        yield from _rounds(expr.left, (*path, "left"))
        yield from _rounds(expr.right, (*path, "right"))


def _with_mode(expr, path, mode):
    if not path:
        return replace(expr, mode=mode)
    side, *rest = path
    return replace(expr, **{side: _with_mode(getattr(expr, side), rest, mode)})


def _increments(expr, fields, places, rule_id):
    """Signed increments from each independent column, in units of the stored amount."""
    if isinstance(expr, ColumnRef):
        return fields[expr.field]
    if isinstance(expr, Subtraction):
        result = _increments(expr.left, fields, places, rule_id).copy()
        for source, step in _increments(expr.right, fields, places, rule_id).items():
            result[source] = result.get(source, 0) - step
        return result
    raw = _increments(expr.arg, fields, places, rule_id)
    if all((step * 10**places).denominator == 1 for step in raw.values()):
        return raw  # The inner round already receives whole output units.
    return {(rule_id, expr): Fraction(1, 10**places)}


def _input_increments(steps, target):
    calculated = {}
    for name, binding in steps.items():
        fields = {
            field: calculated.get(
                column.name, {column.name: Fraction(1, 10**column.scale)}
            )
            for field, column in binding.columns.items()
        }
        if name == target:
            return fields
        places = binding.columns[binding.rule.target].scale
        calculated[name] = _increments(
            binding.rule.formula, fields, places, binding.rule.id
        )


@dataclass
class RoundingCheck:
    alternate: _BoundDerived
    rows: dict
    operand: Formula | None = None
    steps_per_unit: int = 1

    def matching_row(self, read):
        if self.operand is None:
            return self.rows[None]
        # The original calculation already accepted these exact operands.
        raw = self.alternate.evaluate(self.operand, read)
        assert isinstance(raw, Decimal)
        places = self.alternate.columns[self.alternate.rule.target].scale
        units = Fraction(raw) * 10**places
        # Modulo uses the lower number-line neighbour for either sign.
        offset = (units % 1) * self.steps_per_unit
        if offset == 1:
            side = "midpoint" if self.steps_per_unit == 2 else "above"
        elif offset == self.steps_per_unit - 1:
            side = "below"
        else:
            return None
        return self.rows["negative" if raw < 0 else "positive", side]


def _directed_rows(criterion, site, target, steps_per_unit):
    sides = ("midpoint",) if steps_per_unit == 2 else ("below", "above")
    rows = {}
    for sign in ("positive", "negative"):
        for side in sides:
            position = (
                "halfway between two output units"
                if side == "midpoint"
                else f"1/{steps_per_unit} of an output unit {side} an exact unit"
            )
            description = (
                f"{target} when a {sign} amount is {position} at {site['places']} "
                f"decimal places and {site['mode']} differs from {site['comparedMode']} "
                f"({site['path']})"
            )
            rows[sign, side] = criterion(
                "directed_rounding_boundary",
                description,
                **site,
                sign=sign,
                side=side,
                stepsPerUnit=steps_per_unit,
            )
    return rows


def rounding_checks(steps, target, criterion):
    binding = steps[target]
    sites = list(_rounds(binding.rule.formula))
    if not sites:
        return
    fields = _input_increments(steps, target)
    places = binding.columns[binding.rule.target].scale
    for path, site in sites:
        increments = _increments(site.arg, fields, places, binding.rule.id)
        # In output units, the reachable fractional parts are multiples of 1/N.
        # Whole units disappear modulo one, including cancelled source terms.
        divisions = lcm(
            *((step * 10**places).denominator for step in increments.values())
        )
        nearest = site.mode in _NEAREST
        if divisions == 1 or (nearest and divisions % 2):
            continue
        modes = _NEAREST[site.mode] if nearest else (_DIRECTED[site.mode],)
        for other in modes:
            formula = _with_mode(binding.rule.formula, path, other)
            alternate = replace(binding, rule=replace(binding.rule, formula=formula))
            details = dict(
                path=".".join(("formula", *path)),
                places=places,
                mode=site.mode,
                comparedMode=other,
            )
            if nearest:
                description = (
                    f"{target} at a tie where {site.mode} and {other} give "
                    f"different outcomes at {places} decimal places ({details['path']})"
                )
                row = criterion("rounding_boundary", description, **details)
                yield RoundingCheck(alternate, {None: row})
            else:
                rows = _directed_rows(criterion, details, target, divisions)
                yield RoundingCheck(alternate, rows, site.arg, divisions)
