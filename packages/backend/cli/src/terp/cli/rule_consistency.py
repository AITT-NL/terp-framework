"""Bounded consistency proofs for the inspected row-condition and state vocabularies."""

from collections import defaultdict
from decimal import Context, Decimal, localcontext
from itertools import product
from math import prod

from terp.cli.rule_condition_examples import _condition
from terp.cli.rule_locks import graph_of, locks_of, ways_back
from terp.cli.rule_steps import ORDERED, ORIGIN, shifted
from terp.core._rule_expressions import ColumnRef, Comparison
from terp.core._rule_invariants import _matches, leaves

# Bound the number of leaf evaluations, including for a wide, single condition.
_MAX_EVALUATIONS = 100_000


def transition_reachability(rules):
    rows = []
    for key, rule in sorted(rules.items()):
        if rule["kind"] != "transitions":
            continue
        body = rule["body"]
        initial = body["initial"]
        edges = defaultdict(set)
        states = {initial}
        for move in body["moves"]:
            edges[move["from"]].add(move["to"])
            states.update((move["from"], move["to"]))
        reached = {initial}
        pending = [initial]
        while pending:
            unseen = edges[pending.pop()] - reached
            reached.update(unseen)
            pending.extend(unseen)
        rows.append(
            dict(
                ruleId=key,
                initial=initial,
                reachable=sorted(reached),
                unreachable=sorted(states - reached),
            )
        )
    return rows


def lock_reachability(rules):
    """Where the fields of each lock are fixed: an editable state no row reaches, a state
    without a way back, and creation in a locked state."""
    reachable = {row["ruleId"]: set(row["reachable"]) for row in transition_reachability(rules)}
    rows = []
    for lock in sorted(locks_of(rules.values()), key=lambda rule: rule["id"]):
        graph, editable = graph_of(lock, rules), set(lock["body"]["editableIn"])
        rows.append(
            dict(
                ruleId=lock["id"],
                stateColumn=lock["body"]["state"],
                unreachableEditable=sorted(editable - reachable[graph["id"]]),
                fixedIn=sorted(state for state, ways in ways_back(graph, editable).items() if not ways),
                fixedAtCreation=graph["body"]["initial"] not in editable,
            )
        )
    return rows


def partly_locked(rules):
    """Calculated columns that can still change while some of their inputs are locked."""
    named = defaultdict(set)
    for lock in locks_of(rules.values()):
        named[lock["table"]].update(lock["body"]["fields"])
    formulas = {(r["table"], r["body"]["target"]): r for r in rules.values() if r["kind"] == "derived"}

    def inputs(table, column):
        formula = formulas.get((table, column))
        return {column} if formula is None else set().union(*(inputs(table, name) for name in formula["reads"]))

    rows = []
    for (table, column), formula in formulas.items():
        read = inputs(table, column)
        locked = read & named[table]
        if locked and locked != read:
            rows.append(
                dict(ruleId=formula["id"], column=column, locked=sorted(locked), unlocked=sorted(read - locked))
            )
    return sorted(rows, key=lambda row: row["ruleId"])


def _components(rules):
    by_column = defaultdict(list)
    for key, rule in rules.items():
        for field in rule["reads"]:
            by_column[rule["table"], field].append(key)
    remaining = set(rules)
    for key in sorted(rules):
        if key not in remaining:
            continue
        ids = []
        pending = [key]
        remaining.remove(key)
        while pending:
            current = pending.pop()
            ids.append(current)
            rule = rules[current]
            for field in rule["reads"]:
                for other in by_column.pop((rule["table"], field), ()):
                    if other in remaining:
                        remaining.remove(other)
                        pending.append(other)
        yield sorted(ids)


def paired_columns(conditions):
    """Each column a condition compares with another, with the days to move its origin by: a
    rule that sets two dates apart holds or fails only at that distance (ADR 0271)."""
    paired = defaultdict(set)
    for condition in conditions:
        for leaf in leaves(condition):
            if isinstance(leaf, Comparison) and isinstance(leaf.limit, ColumnRef):
                for name in leaf.fields:
                    paired[name].update((0, leaf.days, -leaf.days))
    return paired


def _domain(column, comparisons, paired=()):
    """One value of each partition of *column*: all values in a partition give every leaf
    the same truth. A *paired* column is compared with another column, so it also takes its
    type's origin, moved by each number of days in *paired*, and a step either side. That
    finds rows where two columns are equal or apart, but proves nothing about all rows
    (ADR 0241)."""
    moved = (shifted(ORIGIN[column["type"]], column, days) for days in paired)
    points = {*comparisons, *(point for point in moved if point is not None)}
    if column["type"] == "decimal":
        with localcontext(Context(prec=32)):
            unit = Decimal(1).scaleb(-column["scale"])
            largest = (10 ** column["precision"] - 1) * unit
            values = {-largest, largest}
            for limit in points:
                values.update(
                    v
                    for v in (limit - unit, limit, limit + unit)
                    if -largest <= v <= largest
                )
    elif column["type"] in ORDERED and points:
        values = {
            value
            for point in points
            for steps in (-1, 0, 1)
            if (value := shifted(point, column, steps)) is not None
        }
    else:
        # The sentinel represents present values unequal to every named literal.
        values = {*comparisons, object()}
    if column["nullable"]:
        values.add(None)
    return values


def _analyse(ids, rules, *, active=False):
    fields = {}
    literals = defaultdict(set)
    conditions = []
    size = 0
    for key in ids:
        rule = rules[key]
        if rule["dependencies"]:
            return "calculated field", {}, False
        condition = _condition(rule["body"]["condition"])
        conditions.append(condition)
        fields.update(rule["columns"])
        for leaf in leaves(condition):
            size += 1
            if isinstance(leaf, Comparison) and not isinstance(leaf.limit, ColumnRef):
                literals[leaf.field].add(leaf.limit)
    paired = paired_columns(conditions)
    if any(
        fields[name]["type"] == "text" and values == {""}
        for name, values in literals.items()
    ):
        return "text width unavailable", {}, False
    domains = [
        (None,)
        if active and name == "deleted_at"
        else _domain(col, literals[name], paired.get(name, ()))
        for name, col in fields.items()
    ]
    if size * prod(map(len, domains)) > _MAX_EVALUATIONS:
        return "comparison budget exceeded", {}, False

    # An assignment with a single false condition witnesses that condition
    # failing while every peer holds. Zero false conditions witnesses all passing.
    jointly_true = False
    can_fail = set()
    for values in product(*domains):
        row = dict(zip(fields, values, strict=True))
        failed = [
            key
            for key, cond in zip(ids, conditions, strict=True)
            if not _matches(cond, row)
        ]
        if not failed:
            jointly_true = True
        elif len(failed) == 1:
            can_fail.add(failed[0])
    if paired:
        # A row found on the grid proves a verdict that some row exists; none proves one
        # about every row. Keep only those it proves.
        proven = {key: "variable" for key in sorted(can_fail) if jointly_true}
        return "column comparison", proven, False
    verdicts = {}
    for key in ids:
        if jointly_true:
            verdicts[key] = "variable" if key in can_fail else "always_true"
        else:
            verdicts[key] = "always_false" if key in can_fail else "inconsistent_peers"
    return None, verdicts, not jointly_true


def invariant_relationships(rules):
    invariants = {
        key: rule for key, rule in rules.items() if rule["kind"] == "invariant"
    }
    reports = []
    for ids in _components(invariants):
        reason, verdicts, conflict = _analyse(ids, invariants)
        report = dict(
            table=invariants[ids[0]]["table"],
            ruleIds=ids,
            verdicts=verdicts,
            conflict=conflict,
        )
        if reason:
            report["undecided"] = reason
        if reason == "calculated field":
            direct = {
                key: invariants[key]
                for key in ids
                if not invariants[key]["dependencies"]
            }
            conflicts = [
                group for group in _components(direct) if _analyse(group, direct)[2]
            ]
            if conflicts:
                report.update(conflict=True, conflictingGroups=conflicts)
        reports.append(report)
    return reports
