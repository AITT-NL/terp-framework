"""Run independent, typed expression examples and look for distinguishing inputs."""

from datetime import date
from decimal import Context, Decimal, localcontext
from itertools import islice, product
from math import prod

from terp.cli.rule_condition_examples import _candidate, _condition
from terp.cli.rule_consistency import _domain
from terp.cli.rule_decimal_examples import decimal_column
from terp.cli.rule_kinds import unhandled_kind
from terp.cli.rule_mutants import formula_value
from terp.cli.rule_steps import ORIGIN, rendered
from terp.core._rule_expressions import ColumnRef, Comparison
from terp.core._rule_invariants import _matches, leaves
from terp.core._rule_transitions import _state_name

#: What an example of a move can state that the declaration alone decides.
_MOVE_OUTCOMES = ("accepted", "conflict", "permission_denied")


def pure_cases(rule, checked, plan, editable, soft_delete):
    """Yield only cases whose original agrees with the independent observation."""
    if rule["kind"] not in ("derived", "invariant", "transitions"):
        raise unhandled_kind(rule, "Rule mutation")
    cases, disagreements = [], []
    reads = set(rule["reads"])
    for example, rows in checked:
        before, changes, expected = rows
        outcome = example["expected"]
        if rule["kind"] == "derived":
            target = rule["body"]["target"]
            row = before | changes
            if (
                not plan.inputs <= editable
                or not plan.inputs <= row.keys()
                or example["operation"] == "archive"
                or target not in expected
                or outcome["outcome"] != "accepted"
            ):
                continue
            if example["operation"] == "update" and not any(
                before[k] != changes[k]
                for k in plan.inputs & before.keys() & changes.keys()
            ):
                continue
            if example["operation"] == "update" and plan.inputs <= before.keys():
                prior, error = plan.calculate(before)
                if error or any(
                    prior[k] != before[k] for k in prior.keys() & before.keys()
                ):
                    disagreements.append(example["id"])
                    continue
            actual, error = plan.calculate(row)
            agrees = error is None and all(
                actual[k] == expected[k] for k in actual.keys() & expected.keys()
            )
            observation = expected[target]
            row = actual
        elif (
            rule["kind"] == "invariant"
            and example["operation"] == "create"
            and reads <= editable
        ):
            row = _candidate(example, rows, reads, soft_delete)
            if row is None or outcome.get("reason") not in (None, "validation_failed"):
                continue
            observation = outcome["outcome"] == "accepted"
            agrees = _matches(_condition(rule["body"]["condition"]), row) == observation
        elif rule["kind"] == "transitions" and example["operation"] == "update":
            field = rule["body"]["column"]
            start, end = before.get(field), changes.get(field)
            observation = outcome.get("reason", outcome["outcome"])
            if (
                field not in editable
                or start is None
                or not _state_name(end)
                or start == end
                or observation not in _MOVE_OUTCOMES
                or (observation == "accepted" and expected.get(field, end) != end)
            ):
                continue
            row = {"from": start, "to": end, "grants": frozenset(example["grants"])}
            decided = move_outcome(rule["body"], row)
            if (
                decided == "accepted"
                and observation == "permission_denied"
                and _permission(rule["body"], start, end) is not None
            ):
                # A permission's role floor can refuse a writer who holds its grant. The
                # declaration alone cannot decide that case, so it is no oracle here.
                continue
            agrees = decided == observation
        else:
            continue
        if agrees:
            cases.append((example, row, observation))
        else:
            disagreements.append(example["id"])
    return cases, disagreements


def _permission(body, start, end):
    return next(
        (
            m.get("permission")
            for m in body["moves"]
            if (m["from"], m["to"]) == (start, end)
        ),
        None,
    )


def move_outcome(body, row):
    """Decide one step of a status as far as the declaration decides it.

    An undeclared step conflicts. A step whose permission the writer lacks is
    permission_denied. Any other step is accepted. A role floor can still refuse
    a writer who holds the grant; only an operation test observes that case.
    """
    edge = (row["from"], row["to"])
    if not any((m["from"], m["to"]) == edge for m in body["moves"]):
        return "conflict"
    permission = _permission(body, *edge)
    if permission is not None and permission not in row["grants"]:
        return "permission_denied"
    return "accepted"


def result(rule, body, row):
    if rule["kind"] == "transitions":
        return move_outcome(body, row)
    if rule["kind"] == "invariant":
        return _matches(_condition(body["condition"]), row)
    if rule["kind"] != "derived":
        raise unhandled_kind(rule, "Rule mutation")
    field = body["target"]
    # One substituted operation on bounded inputs, including a product in the
    # measurement fixture. Keep exact intermediates until an explicit round.
    value = formula_value(body["formula"], row, Context(prec=64))
    return decimal_column(field, rule["columns"][field]).decimal(value)


def _json_values(row):
    return {k: rendered(v) if isinstance(v, (Decimal, date)) else v for k, v in row.items()}


def _partition(column, literals, paired=False):
    values = _domain(column, literals, paired)
    if column["type"] == "decimal":
        return sorted(
            values, key=lambda x: (x is not None, x.copy_abs() if x else 0, x or 0)
        )
    sentinels = {value for value in values if type(value) is object}
    values -= sentinels
    if sentinels:
        # A concrete present value from the same truth partition as the sentinel.
        present = ORIGIN.get(column["type"], "")
        if present in literals:
            present = next(
                chr(n)
                for n in range(33, 0x110000)
                if chr(n).isprintable() and chr(n) not in literals
            )
        values.add(present)
    return sorted(values, key=lambda x: (x is not None, str(x)))


def condition_witness(rule, edited, peers, editable):
    # A peer can mask this change on both creates and updates only if it always
    # runs when the target runs. Restrict equivalence to those peers.
    reads = set(rule["reads"])
    if not reads <= editable:
        return "unresolved", None
    original = _condition(rule["body"]["condition"])
    variant = _condition(edited["condition"])
    fields = rule["columns"].copy()
    guards = []
    for peer in peers:
        if (
            peer["id"] != rule["id"]
            and peer["kind"] == "invariant"
            and reads <= set(peer["reads"]) <= editable
        ):
            guards.append(_condition(peer["body"]["condition"]))
            fields.update(peer["columns"])
    literals = {name: set() for name in fields}
    paired = set()
    size = 0
    for cond in (original, variant, *guards):
        for leaf in leaves(cond):
            size += 1
            if isinstance(leaf, Comparison) and isinstance(leaf.limit, ColumnRef):
                paired.update(leaf.fields)
            elif isinstance(leaf, Comparison):
                literals[leaf.field].add(leaf.limit)
    if any(
        fields[k]["type"] == "text" and vals == {""} for k, vals in literals.items()
    ):
        return "unresolved", None
    domains = [_partition(col, literals[k], k in paired) for k, col in fields.items()]
    if prod(map(len, domains)) * size > 100_000:
        return "unresolved", None
    masked = False
    for values in product(*domains):
        row = dict(zip(fields, values, strict=True))
        if _matches(original, row) == _matches(variant, row):
            continue
        if all(_matches(p, row) for p in guards):
            return "survived", {
                "inputs": _json_values(row),
                "scope": "condition",
                "question": "Should this row satisfy the condition?",
            }
        masked = True
    if masked:
        return "unresolved", {
            "scope": "peer-masked admission",
            "reason": "The refusal detail may still change.",
        }
    # A grid with a column comparison finds a row where two columns are equal or apart;
    # finding none proves no equivalence (ADR 0241).
    return ("unresolved", None) if paired else ("equivalent", None)


def formula_witness(rule, edited, plan, columns, editable):
    if not plan.inputs <= editable:
        return "unresolved", None
    fields = sorted(plan.inputs)
    domains = []
    for k in fields:
        c = columns[k]
        column = decimal_column(
            k,
            dict(
                precision=c.type.precision,
                scale=c.type.scale,
                nullable=c.nullable,
                personal=False,
            ),
        )
        unit = Decimal((0, (1,), -column.scale))
        with localcontext(Context(prec=32)):
            trials = (
                Decimal(0),
                unit,
                -unit,
                Decimal(1),
                Decimal(2),
                unit * 5,
                unit * 15,
            )
        domains.append(
            list(dict.fromkeys(v for v in trials if column.decimal(v) is not None))
        )
    for values in islice(product(*domains), 512):
        row = dict(zip(fields, values, strict=True))
        actual, error = plan.calculate(row)
        if (
            error is None
            and result(rule, edited, actual) != actual[rule["body"]["target"]]
        ):
            return "survived", {
                "inputs": _json_values(row),
                "scope": "formula",
                "question": f"What value should the calculation store for {rule['body']['target']}?",
            }
    return "unresolved", None


def move_question(rule, edited):
    def grants(body):
        return {(m["from"], m["to"]): m.get("permission") for m in body["moves"]}

    original, changed = grants(rule["body"]), grants(edited)
    edge = next(
        k
        for k in sorted(original.keys() | changed.keys())
        if original.get(k, False) != changed.get(k, False)
    )
    required = original.get(edge) if edge not in changed else changed[edge]
    field = rule["body"]["column"]
    return {
        "before": {field: edge[0]},
        "changes": {field: edge[1]},
        "grants": [required] if required else [],
        "scope": "transition",
        "question": "What should this move rule decide for a writer with the listed move grants?",
    }
