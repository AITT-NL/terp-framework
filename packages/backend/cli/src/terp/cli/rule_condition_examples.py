"""Find examples where a particular comparison determines the row condition."""

from collections import Counter
from datetime import timedelta

from terp.cli.rule_steps import (
    bound_targets,
    distance_text,
    literal_value,
    other_column,
    rendered,
    step,
)
from terp.core._rule_expressions import ColumnRef, Comparison, Junction, Negation, NullTest
from terp.core._rule_invariants import _instant, _matches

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
    other, days = other_column(node["right"])
    limit = ColumnRef(other) if other else literal_value(node["right"])
    return Comparison(node["left"]["name"], op, limit, days)


def _tests(node, path="condition", positive=True, guards=()):
    if isinstance(node, (NullTest, Comparison)):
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


def _truth_is(truth):
    """Whether a row gives the leaf *test* the truth value *truth*."""
    return lambda test, example, row, before: _matches(test, row) == truth


def _sides(test, path, columns, repeated):
    """Each criterion a leaf asks for: its truth, its report entry and which rows hit it."""
    field = test.field
    if isinstance(test, NullTest):
        subject = f"the null test at {path}" if repeated else "its null test"
        for is_null, state in ((True, "null"), (False, "present")):
            if not is_null or columns[field]["nullable"]:
                description = f"{field} {state} where {subject} determines the outcome"
                yield is_null, dict(state=state, description=description), _truth_is(is_null)
    elif test.operator in ("==", "!="):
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
                _truth_is(truth),
            )
    elif isinstance(test.limit, ColumnRef):
        yield from _column_sides(test, path, columns)
    else:
        column = columns[field]
        limit = (
            format(test.limit, f".{column['scale']}f")
            if column["type"] == "decimal"
            else rendered(test.limit)
        )
        for value, truth, description in bound_targets(field, column, test.operator, test.limit):
            yield (
                truth,
                dict(
                    operator=test.operator,
                    value=rendered(value),
                    limit=limit,
                    description=f"{description} where the comparison at {path} determines the outcome",
                ),
                lambda test, example, row, before, value=value: row[test.field] == value,
            )


def _difference(row, left, right, days):
    """*left* less *right* in *row*, beyond the *days* a rule sets them apart. ``None`` where
    either is empty."""
    if row[left] is None or row[right] is None:
        return None
    if days:
        return timedelta(days=row[left].toordinal() - row[right].toordinal() - days)
    return _instant(row[left]) - _instant(row[right])


def _moved_across(moved, other):
    """An update that moves only *moved*, from a row where the comparison holds to one
    where it does not."""

    def hit(test, example, row, before):
        return (
            example["operation"] == "update"
            and moved in example["changes"]
            and other not in example["changes"]
            and {moved, other} <= before.keys()
            and _matches(test, before)
            and not _matches(test, row)
        )

    return hit


def _column_sides(test, path, columns):
    """A comparison of two columns: equal, one step across, and each column moved alone
    across the other (ADR 0241). Two dates a rule sets apart are compared at that distance
    (ADR 0271)."""
    left, right, operator, days = test.field, test.limit.field, test.operator, test.days
    where = f"where the comparison at {path} determines the outcome"
    unit = min(step(columns[left]), step(columns[right]))
    inclusive = operator in ("<=", ">=")
    # The step that changes the outcome: into the accepted side from a strict operator,
    # out of it from an inclusive one.
    sign = 1 if operator in (">", "<=") else -1
    kind = columns[left]["type"]
    above, below = ("after", "before") if kind in ("date", "datetime") else ("above", "below")
    amount = {"date": "1 day", "datetime": "1 microsecond"}.get(kind, rendered(unit))
    apart = f"{amount} {above if sign > 0 else below} {right}"
    common = dict(other=right, operator=operator)
    if days:
        apart = distance_text(days + sign, right)
        common["days"] = days
    yield (
        inclusive,
        dict(state="equal", **common, description=f"{left} {distance_text(days, right)} {where}"),
        lambda test, example, row, before: _difference(row, left, right, days) == unit * 0,
    )
    yield (
        not inclusive,
        dict(
            state="apart",
            **common,
            description=f"{left} {apart} {where}",
        ),
        lambda test, example, row, before: _difference(row, left, right, days) == unit * sign,
    )
    for moved, still, apart_by in ((left, right, days), (right, left, -days)):
        across = distance_text(apart_by, still) if days else still
        yield (
            False,
            dict(
                state="moved",
                **common,
                moved=moved,
                description=f"an update that moves only {moved} across {across}, {where}",
            ),
            _moved_across(moved, still),
        )


def condition_candidates(rule, checked, soft_delete):
    """Compare only observable writes and refusals attributed to this invariant."""
    reads = set(rule["reads"])
    condition = _condition(rule["body"]["condition"])
    candidates, issues = [], []
    for example, rows in checked:
        row = _candidate(example, rows, reads, soft_delete)
        expected = example["expected"]
        observation = expected.get("reason", expected["outcome"])
        if row is None or observation not in ("accepted", "validation_failed"):
            continue
        decision = "accepted" if _matches(condition, row) else "validation_failed"
        if observation != decision:
            issues.append(
                dict(
                    ruleId=rule["id"],
                    exampleId=example["id"],
                    status=example["status"],
                    expected=observation,
                    conditionDecision=decision,
                )
            )
        else:
            candidates.append((example, row, rows[0]))
    return candidates, issues


def _category(test):
    if isinstance(test, NullTest):
        return "null_tests"
    if test.operator in ("==", "!="):
        return "text_comparisons"
    return "column_comparisons" if isinstance(test.limit, ColumnRef) else "boundaries"


def condition_coverage(rule, candidates, calculations):
    """The criteria each leaf of an invariant asks for, by report category, each with the
    examples that meet it."""
    sources = {name: sorted(plan.inputs) for name, plan in calculations.items()}
    source_note = " and ".join(
        f"{name} from {', '.join(fields)}" for name, fields in sources.items()
    )
    tests = list(_tests(_condition(rule["body"]["condition"])))
    occurrences = Counter(
        test.field for _, test, _, _ in tests if isinstance(test, NullTest)
    )
    report = {
        name: []
        for name in ("null_tests", "text_comparisons", "boundaries", "column_comparisons")
    }
    for path, test, positive, guards in tests:
        criteria = []
        for truth, details, hit in _sides(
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
            if sources:
                item["calculatedInputs"] = sources
                item["description"] += f", calculating {source_note}"
            report[_category(test)].append(item)
            criteria.append((item, hit))
        for example, row, before in candidates:
            outcome = example["expected"]
            for item, hit in criteria:
                if (
                    hit(test, example, row, before)
                    and outcome["outcome"] == item["expected"]
                    and outcome.get("reason") == item.get("reason")
                    and all(
                        _matches(sibling, row) == required
                        for sibling, required in guards
                    )
                ):
                    item[example["status"]].append(example["id"])
    return report
