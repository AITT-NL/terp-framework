"""Compare independent example results with the decimal calculation used on save."""

from dataclasses import dataclass

from terp.cli.rule_rounding_examples import rounding_checks
from terp.core.errors import ErrorDetail
from terp.core.rules import _bound, _BoundDerived


_UNRECORDED = object()


def _reader(binding, values):
    return lambda field: values[binding.columns[field].name]


@dataclass
class FormulaPlan:
    inputs: frozenset[str]
    steps: dict[str, _BoundDerived]

    def calculate(self, row, stored=None):
        """Run the steps in the service's order.

        With *stored*, the row an update starts from, a step whose inputs the update leaves
        alone keeps its stored output, as a save does (ADR 0230). The result is None when
        *stored* does not record that output: the example does not say what the save keeps."""
        values = {name: row[name] for name in self.inputs}
        for target, binding in self.steps.items():
            if stored is not None and all(
                stored.get(name, _UNRECORDED) == values[name]
                for name in (binding.columns[field].name for field in binding.inputs)
            ):
                if target not in stored:
                    return None
                values[target] = stored[target]
                continue
            result = binding.calculate(_reader(binding, values))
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


def _replay(plan, row, assertions):
    actual, error = plan.calculate(row)
    if error is not None or any(
        actual[k] != assertions[k] for k in actual.keys() & assertions.keys()
    ):
        return None
    return actual


def calculated_condition_rows(checked, calculations):
    """Supply verified condition inputs from the service's formula plans."""
    for example, (before, changes, expected) in checked:
        row = changes if example["operation"] == "create" else before | changes
        prior = before.copy()
        proposed = changes.copy()
        for target, plan in calculations.items():
            if not plan.inputs <= row.keys():
                break
            actual = _replay(plan, row, expected)
            if actual is None:
                break
            proposed[target] = actual[target]
            # An asserted prior output alone cannot establish that the comparison ran.
            prior.pop(target, None)
            if plan.inputs <= before.keys() and example["operation"] != "create":
                old = _replay(plan, before, before)
                if old is None:
                    break
                prior[target] = old[target]
        else:
            yield example, (prior, proposed, expected)


def distinct_nonzero(row, fields):
    values = {row[name] for name in fields}
    return 0 not in values and len(values) == len(fields)


def formula_coverage(rule, plan, checked, editable):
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
    rounding = list(rounding_checks(plan.steps, target, criterion))
    for check in rounding:
        criteria.extend(check.rows.values())
    disagreements = []
    for example, (before, changes, expected) in checked:
        operation = example["operation"]
        if (
            operation == "archive"
            or example["expected"]["outcome"] != "accepted"
            or target not in expected
        ):
            continue
        row = before | changes
        if not inputs <= row.keys():
            continue
        replay = plan.calculate(row, before if operation == "update" else None)
        if replay is None:
            continue  # The save keeps an output the example does not record.
        actual, overflow = replay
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
        if operation == "update" and (
            not changed
            or (inputs <= before.keys() and _replay(plan, before, before) is None)
        ):
            continue
        read = _reader(plan.steps[target], actual)
        for check in rounding:
            item = check.matching_row(read)
            if item is not None and check.alternate.calculate(read) != actual[target]:
                item[example["status"]].append(example["id"])
        if supplied == inputs:
            if distinct_nonzero(row, inputs) and distinct_nonzero(actual, rule["reads"]):
                full[example["status"]].append(example["id"])
        elif (
            len(example["changes"]) == 1
            and changed
            and target in before
            and before[target] != expected[target]
        ):
            partial[example["status"]].append(example["id"])
    return criteria, disagreements
