"""Find examples in which a particular null test determines the row condition."""

from collections import Counter
from decimal import Decimal

from terp.core._rule_expressions import Comparison, Junction, Negation, NullTest
from terp.core._rule_invariants import _matches

# A soft delete supplies a timestamp. An example cannot predict its exact value.
_ARCHIVE_STAMP = object()


def _condition(node):
    """Read the inspected column names and literals into the core condition types."""
    op = node["op"]
    if op in ("and", "or"):
        return Junction(op, _condition(node["left"]), _condition(node["right"]))
    if op == "not":
        return Negation(_condition(node["arg"]))
    if op == "is_null":
        return NullTest(node["arg"]["name"])
    literal = node["right"]
    limit = (
        Decimal(literal["value"]) if literal["op"] == "decimal" else literal["value"]
    )
    return Comparison(node["left"]["name"], op, limit)


def _tests(node, path="condition", positive=True, guards=()):
    if isinstance(node, NullTest):
        yield path, node.field, positive, guards
    elif isinstance(node, Negation):
        yield from _tests(node.arg, path + ".arg", not positive, guards)
    elif isinstance(node, Junction):
        # AND needs its other operand true, OR needs it false.
        required = node.operator == "and"
        yield from _tests(
            node.left, path + ".left", positive, (*guards, (node.right, required))
        )
        yield from _tests(
            node.right, path + ".right", positive, (*guards, (node.left, required))
        )


def _candidate(example, rows, reads, soft_delete):
    before, changes, values = rows
    operation = example["operation"]
    if soft_delete and before.get("deleted_at") is not None:
        return None
    if operation == "archive":
        if not soft_delete or example["changes"] or "deleted_at" not in reads:
            return None
        row = before | {"deleted_at": _ARCHIVE_STAMP}
    elif operation == "update":
        if not any(
            before[k] != changes[k] for k in reads & before.keys() & changes.keys()
        ):
            return None
        row = before | changes
    else:
        row = dict(changes)
        if soft_delete:
            row["deleted_at"] = None
    if reads <= row.keys() and all(row[k] == values[k] for k in reads & values.keys()):
        return row
    return None


def null_coverage(rule, checked, editable, soft_delete):
    reads = set(rule["reads"])
    # Calculated inputs need evidence from the formula that produces them.
    if reads - editable - ({"deleted_at"} if soft_delete else set()):
        return []
    tests = list(_tests(_condition(rule["body"]["condition"])))
    if not tests:
        return []
    occurrences = Counter(field for _, field, _, _ in tests)
    candidates = [
        (example, row)
        for example, rows in checked
        if (row := _candidate(example, rows, reads, soft_delete)) is not None
    ]
    criteria = []
    for path, field, positive, guards in tests:
        for is_null in (True, False):
            if is_null and not rule["columns"][field]["nullable"]:
                continue
            accepted = is_null == positive
            expected = "accepted" if accepted else "refused"
            matches = {"confirmed": [], "proposed": []}
            for example, row in candidates:
                outcome = example["expected"]
                if (
                    (row[field] is None) == is_null
                    and outcome["outcome"] == expected
                    and (accepted or outcome["reason"] == "validation_failed")
                    and all(
                        _matches(sibling, row) == required
                        for sibling, required in guards
                    )
                ):
                    matches[example["status"]].append(example["id"])
            state = "null" if is_null else "present"
            test = (
                f"the null test at {path}"
                if occurrences[field] > 1
                else "its null test"
            )
            criteria.append(
                dict(
                    ruleId=rule["id"],
                    field=field,
                    path=path,
                    state=state,
                    expected=expected,
                    **({} if accepted else {"reason": "validation_failed"}),
                    description=f"{field} {state} where {test} determines the outcome",
                    **matches,
                )
            )
    return criteria
