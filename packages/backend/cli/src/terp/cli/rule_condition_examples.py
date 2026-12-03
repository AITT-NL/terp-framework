"""Find examples where a null test or text comparison determines the row condition."""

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
    if isinstance(node, NullTest) or (
        isinstance(node, Comparison) and node.operator in ("==", "!=")
    ):
        yield path, node, positive, guards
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


def _sides(test, path, columns, repeated):
    field = test.field
    if isinstance(test, NullTest):
        subject = f"the null test at {path}" if repeated else "its null test"
        for is_null, state in ((True, "null"), (False, "present")):
            if not is_null or columns[field]["nullable"]:
                yield (
                    is_null,
                    dict(
                        state=state,
                        description=f"{field} {state} where {subject} determines the outcome",
                    ),
                )
    else:
        for truth, state, relation in (
            (test.operator == "==", "equal", "equal to"),
            (test.operator == "!=", "different", "different from"),
        ):
            yield (
                truth,
                dict(
                    state=state,
                    operator=test.operator,
                    literal=test.limit,
                    description=(
                        f"{field} {relation} {test.limit!r} where the text comparison "
                        f"at {path} determines the outcome"
                    ),
                ),
            )


def condition_coverage(rule, checked, editable, soft_delete):
    reads = set(rule["reads"])
    # Calculated inputs need evidence from the formula that produces them.
    if reads - editable - ({"deleted_at"} if soft_delete else set()):
        return [], []
    tests = list(_tests(_condition(rule["body"]["condition"])))
    if not tests:
        return [], []
    occurrences = Counter(
        test.field for _, test, _, _ in tests if isinstance(test, NullTest)
    )
    candidates = [
        (example, row)
        for example, rows in checked
        if (row := _candidate(example, rows, reads, soft_delete)) is not None
    ]
    null_tests, text_comparisons = [], []
    for path, test, positive, guards in tests:
        output = null_tests if isinstance(test, NullTest) else text_comparisons
        by_truth = {}
        for truth, details in _sides(
            test, path, rule["columns"], occurrences[test.field] > 1
        ):
            accepted = truth == positive
            item = dict(
                ruleId=rule["id"],
                field=test.field,
                path=path,
                expected="accepted" if accepted else "refused",
                **({} if accepted else {"reason": "validation_failed"}),
                **details,
                confirmed=[],
                proposed=[],
            )
            output.append(item)
            by_truth[truth] = item
        for example, row in candidates:
            item = by_truth[_matches(test, row)]
            outcome = example["expected"]
            if (
                outcome["outcome"] == item["expected"]
                and outcome.get("reason") == item.get("reason")
                and all(
                    _matches(sibling, row) == required for sibling, required in guards
                )
            ):
                item[example["status"]].append(example["id"])
    return null_tests, text_comparisons
