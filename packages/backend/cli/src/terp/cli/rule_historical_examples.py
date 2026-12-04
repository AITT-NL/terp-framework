"""Find independent edits that preserve a historical violation on an active row."""

from terp.cli.rule_condition_examples import _candidate, _condition
from terp.cli.rule_consistency import _analyse
from terp.core._rule_invariants import _matches


def by_status(matches):
    return {
        status: [e["id"] for e in matches if e["status"] == status]
        for status in ("confirmed", "proposed")
    }


def _unrelated_edit(example, unrelated, rows):
    before, changes, expected = rows
    return (
        example["operation"] == "update"
        and example["expected"]["outcome"] == "accepted"
        and example["changes"].keys() <= unrelated
        and all(changes[k] == expected[k] for k in changes.keys() & expected.keys())
        and any(before[k] != changes[k] for k in changes.keys() & before.keys())
    )


def bound_edit(example, bound, unrelated, rows):
    before, _, expected = rows
    old = before.get(bound.field)
    return (
        bound.field in example.get("before", {})
        and old is not None
        and not bound.accepts(old)
        and expected.get(bound.field, old) == old
        and _unrelated_edit(example, unrelated, rows)
    )


def condition_history(rule, checked, editable, comparable, soft_delete, calculations):
    reads = set(rule["reads"])
    related = reads.union(*(p.inputs for p in calculations.values()))
    unrelated = editable - related
    if not comparable & unrelated:
        return None
    condition = _condition(rule["body"]["condition"])
    matches = []
    witnessed = False
    for example, rows in checked:
        before, _, expected = rows
        prior = {"deleted_at": None} | before if soft_delete else before
        if reads <= prior.keys() and not _matches(condition, prior):
            witnessed = True
            if (
                calculations.keys() <= example.get("before", {}).keys()
                and _unrelated_edit(example, unrelated, rows)
                and all(prior[k] == expected[k] for k in reads & expected.keys())
            ):
                matches.append(example)
        elif calculations and example["operation"] != "archive":
            # A formula can have a narrower image than the column's storage domain.
            row = _candidate(example, rows, reads, soft_delete)
            if row is not None and not _matches(condition, row):
                witnessed = True
    if not witnessed:
        key = rule["id"]
        _, verdicts, _ = _analyse([key], {key: rule}, active=soft_delete)
        if verdicts.get(key) not in ("always_false", "variable"):
            return None
    fields = sorted(reads)
    return dict(
        ruleId=rule["id"],
        fields=fields,
        expected="accepted",
        **by_status(matches),
        description=f"an unrelated edit that preserves a stored violation on {', '.join(fields)}",
    )
