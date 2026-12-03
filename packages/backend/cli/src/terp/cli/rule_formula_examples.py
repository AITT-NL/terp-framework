"""Compare independent example results with the decimal calculation used on save."""

from dataclasses import dataclass

from terp.cli.rule_rounding_examples import rounding_alternatives
from terp.core.errors import ErrorDetail
from terp.core.rules import _bound, _BoundDerived


def _calculate(binding, values):
    operands = {field: values[binding.columns[field].name] for field in binding.inputs}
    return binding.calculate(operands.__getitem__)


@dataclass
class FormulaPlan:
    inputs: frozenset[str]
    steps: dict[str, _BoundDerived]

    def calculate(self, row):
        values = {name: row[name] for name in self.inputs}
        for target, binding in self.steps.items():
            result = _calculate(binding, values)
            if isinstance(result, ErrorDetail):
                return values, target
            values[target] = result
        return values, None


def formula_plans(model):
    """Expand calculated operands to writable leaves in the service's dependency order."""
    plans = {}
    for binding in _bound.get(model, ()):
        if not isinstance(binding, _BoundDerived):
            continue
        steps = {}
        inputs = {binding.columns[field].name for field in binding.inputs}
        for dependency in binding.dependencies:
            upstream = plans[dependency]
            steps.update(upstream.steps)
            inputs.update(upstream.inputs)
        inputs.difference_update(steps)
        steps[binding.columns[binding.rule.target].name] = binding
        plans[binding.rule.id] = FormulaPlan(frozenset(inputs), steps)
    return plans


def formula_coverage(rule, plan, checked, editable, soft_delete):
    inputs = plan.inputs
    if not inputs <= editable:
        return [], []
    target = rule["body"]["target"]

    def criterion(kind, description, **details):
        return dict(
            ruleId=rule["id"],
            target=target,
            inputs=sorted(inputs),
            criterion=kind,
            expected="accepted",
            description=description,
            **details,
            confirmed=[],
            proposed=[],
        )

    full = criterion(
        "all_inputs",
        f"calculating {target} with distinct, nonzero values for {', '.join(sorted(inputs))}",
    )
    partial = criterion(
        "partial_update",
        f"recalculating {target} after editing one input and keeping the others",
    )
    criteria = [full, partial] if len(inputs) > 1 else [full]
    rounding = []
    for site, alternate in rounding_alternatives(plan.steps, target):
        description = (
            f"{target} at a tie where {site['mode']} and {site['comparedMode']} "
            f"give different outcomes at {site['places']} decimal places ({site['path']})"
        )
        item = criterion("rounding_boundary", description, **site)
        criteria.append(item)
        rounding.append((item, alternate))
    disagreements = []
    for example, (before, changes, expected) in checked:
        operation = example["operation"]
        if (
            operation == "archive"
            or example["expected"]["outcome"] != "accepted"
            or target not in expected
            or (soft_delete and before.get("deleted_at") is not None)
        ):
            continue
        row = before | changes
        if not inputs <= row.keys():
            continue
        actual, overflow = plan.calculate(row)
        if overflow is not None:
            reason = "formula_out_of_range"
            fields = [overflow]
        else:
            fields = sorted(
                name
                for name in actual.keys() & expected.keys()
                if actual[name] != expected[name]
            )
            reason = "value_mismatch"
        if fields:
            disagreements.append(
                dict(
                    ruleId=rule["id"],
                    exampleId=example["id"],
                    status=example["status"],
                    reason=reason,
                    fields=fields,
                )
            )
            continue
        supplied = inputs & changes.keys()
        changed = {
            name for name in supplied & before.keys() if before[name] != changes[name]
        }
        if operation == "update" and not changed:
            continue
        for item, alternate in rounding:
            if _calculate(alternate, actual) != actual[target]:
                item[example["status"]].append(example["id"])
        if supplied == inputs:
            values = {row[name] for name in inputs}
            operands = {actual[name] for name in rule["reads"]}
            if (
                0 not in values
                and len(values) == len(inputs)
                and 0 not in operands
                and len(operands) == len(rule["reads"])
            ):
                full[example["status"]].append(example["id"])
        elif (
            len(example["changes"]) == 1
            and changed
            and target in before
            and before[target] != expected[target]
        ):
            prior, overflow = plan.calculate(before)
            if overflow is None and prior[target] == before[target]:
                partial[example["status"]].append(example["id"])
    return criteria, disagreements
