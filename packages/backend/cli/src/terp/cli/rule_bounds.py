"""Find mutually exclusive standalone bounds in the live declarations."""

from collections import defaultdict
from operator import itemgetter

from terp.cli.rule_consistency import (
    invariant_relationships,
    lock_reachability,
    partly_locked,
    transition_reachability,
)
from terp.cli.rule_locks import graph_of
from terp.cli.rule_steps import ordered_bound, rendered
from terp.cli.rule_text import listed
from terp.cli.rules_surface import ARTIFACT, holds_modules, live_rules


def _compare_bounds(rules):
    """Each column's strongest floor and ceiling, read as the last value each accepts, so a
    strict bound compares as the inclusive one a step inside it (ADR 0241)."""
    groups = defaultdict(lambda: {">=": [], "<=": []})
    checked, undecided = [], []
    for key, rule in sorted(rules.items()):
        if rule["kind"] != "invariant":
            continue
        bound = ordered_bound(rule)
        if bound is None or bound.last is None:
            undecided.append(key)
            continue
        checked.append(key)
        side = "<=" if bound.ceiling else ">="
        groups[rule["table"], bound.field][side].append((bound.last, key))

    conflicts = []
    for (table, field), sides in sorted(groups.items()):
        if not sides[">="] or not sides["<="]:
            continue
        # The strongest bounds witness an empty interval. Sorted IDs break ties.
        floor, floor_id = max(sides[">="], key=itemgetter(0))
        ceiling, ceiling_id = min(sides["<="], key=itemgetter(0))
        if floor > ceiling:
            column = rules[floor_id]["columns"][field]
            conflicts.append(
                {
                    "table": table,
                    "field": field,
                    "floor": {"ruleId": floor_id, "value": _written(floor, column)},
                    "ceiling": {"ruleId": ceiling_id, "value": _written(ceiling, column)},
                }
            )
    return checked, undecided, conflicts


def _written(value, column):
    if column["type"] == "decimal":
        return format(value, f".{column['scale']}f")
    return rendered(value)


def _lock_lines(rules, locks, mixed):
    for row in locks:
        key = row["ruleId"]
        graph = graph_of(rules[key], rules)
        initial = graph["body"]["initial"]
        if row["unreachableEditable"]:
            states = listed(map(repr, row["unreachableEditable"]))
            yield f"{key} opens its fields in {states}, which {graph['id']} cannot reach from {initial!r}."
        if row["fixedAtCreation"]:
            yield f"{key} fixes its fields as soon as a row is created, because {initial!r} is locked."
    for row in mixed:
        yield (
            f"{row['ruleId']} can still change {row['column']} while {listed(row['locked'])} "
            f"{'is' if len(row['locked']) == 1 else 'are'} locked: no field lock names {listed(row['unlocked'], 'or')}."
        )


def verify_bounds(root, note_prefix):
    try:
        has_surface = (root / ARTIFACT).exists() or (root / ARTIFACT).is_symlink()
        rules = live_rules(root) if has_surface or holds_modules(root) else {}
        checked, _, conflicts = _compare_bounds(rules)
        groups = invariant_relationships(rules)
        flows = transition_reachability(rules)
        locks, mixed = lock_reachability(rules), partly_locked(rules)
    except (ValueError, OSError) as exc:
        return (
            1,
            f"Could not inspect live rule bounds. {exc}",
            {"bounds_state": "unreadable"},
        )

    lines = [
        f"No value of {c['table']}.{c['field']} can satisfy both "
        f"{c['floor']['ruleId']} (>= {c['floor']['value']}) and "
        f"{c['ceiling']['ruleId']} (<= {c['ceiling']['value']})."
        for c in conflicts
    ]
    failed = bool(conflicts)
    undecided = []
    for group in groups:
        names = ", ".join(group["ruleIds"])
        if group["conflict"]:
            failed = True
            for ids in group.get("conflictingGroups", [group["ruleIds"]]):
                lines.append(
                    f"No row satisfies all of {', '.join(ids)} on {group['table']}."
                )
        if "undecided" in group:
            undecided.extend(group["ruleIds"])
            lines.append(f"Undecided for {names} ({group['undecided']}).")
        for key, verdict in group["verdicts"].items():
            if verdict in ("always_true", "always_false"):
                lines.append(
                    f"{key} is {verdict.replace('_', ' ')} when its peer conditions hold."
                )
    for flow in flows:
        if flow["unreachable"]:
            lines.append(
                f"{flow['ruleId']} cannot reach {', '.join(flow['unreachable'])} "
                f"from {flow['initial']}. Historical rows may still use these moves."
            )
    lines.extend(_lock_lines(rules, locks, mixed))
    if failed:
        state = "conflict"
    elif groups or flows:
        state = "undecided" if undecided else "compatible"
    else:
        state = "not_applicable"
        lines.append("Row and transition rule checks not applicable.")
    output = "\n".join(lines) or "No contradiction found among the checked declarations."
    if locks and groups:
        output += ("\n" if lines else " ") + "Field locks were not compared with row conditions."
    if lines and not failed:
        output = note_prefix + output
    return (
        int(failed),
        output,
        {
            "bounds_state": state,
            "applicable": state != "not_applicable",
            "checked_bounds": checked,
            "undecided_invariants": sorted(undecided),
            "bound_conflicts": conflicts,
            "invariant_relationships": groups,
            "transition_reachability": flows,
            "lock_reachability": locks,
            "partly_locked": mixed,
        },
    )
