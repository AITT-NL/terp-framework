"""Find midpoint decisions in a declared formula and vary one rounding site at a time."""

from dataclasses import replace
from fractions import Fraction

from terp.core._rule_expressions import ColumnRef, Rounded, Subtraction


_OTHER_MODES = {
    "half_even": ("half_up", "half_down"),
    "half_up": ("half_even",),
    "half_down": ("half_even",),
}


def _rounds(expr, path=()):
    if isinstance(expr, Rounded):
        if expr.mode in _OTHER_MODES:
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


def rounding_alternatives(steps, target):
    binding = steps[target]
    sites = list(_rounds(binding.rule.formula))
    if not sites:
        return
    fields = _input_increments(steps, target)
    places = binding.columns[binding.rule.target].scale
    for path, site in sites:
        increments = _increments(site.arg, fields, places, binding.rule.id)
        # With only odd denominators, no integer combination can reach half a unit.
        if not any(
            (step * 10**places).denominator % 2 == 0 for step in increments.values()
        ):
            continue
        for other in _OTHER_MODES[site.mode]:
            formula = _with_mode(binding.rule.formula, path, other)
            alternate = replace(binding, rule=replace(binding.rule, formula=formula))
            yield (
                dict(
                    path=".".join(("formula", *path)),
                    places=places,
                    mode=site.mode,
                    comparedMode=other,
                ),
                alternate,
            )
