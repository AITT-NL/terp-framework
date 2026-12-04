"""Find mutually exclusive standalone decimal bounds in the live declarations."""

from collections import defaultdict
from operator import itemgetter

from terp.cli.rule_consistency import invariant_relationships, transition_reachability
from terp.cli.rules_surface import ARTIFACT, _decimal_bound, live_rules


def _compare_bounds(rules):
    groups = defaultdict(lambda: {">=": [], "<=": []})
    checked, undecided = [], []
    for key, rule in sorted(rules.items()):
        if rule["kind"] != "invariant":
            continue
        bound = _decimal_bound(rule)
        if bound is None:
            undecided.append(key)
            continue
        checked.append(key)
        groups[rule["table"], bound.field][bound.operator].append((bound.limit, key))

    conflicts = []
    for (table, field), sides in sorted(groups.items()):
        if not sides[">="] or not sides["<="]:
            continue
        # The strongest bounds witness an empty interval. Sorted IDs break ties.
        floor, floor_id = max(sides[">="], key=itemgetter(0))
        ceiling, ceiling_id = min(sides["<="], key=itemgetter(0))
        if floor > ceiling:
            scale = rules[floor_id]["columns"][field]["scale"]
            conflicts.append(
                {
                    "table": table,
                    "field": field,
                    "floor": {"ruleId": floor_id, "value": format(floor, f".{scale}f")},
                    "ceiling": {
                        "ruleId": ceiling_id,
                        "value": format(ceiling, f".{scale}f"),
                    },
                }
            )
    return checked, undecided, conflicts


def verify_bounds(root, note_prefix):
    try:
        has_app = (root / "app").is_dir() or (root / "control_plane").is_dir()
        has_surface = (root / ARTIFACT).exists() or (root / ARTIFACT).is_symlink()
        rules = (
            live_rules(root)
            if has_app or has_surface or any(root.glob("*/modules"))
            else {}
        )
        checked, _, conflicts = _compare_bounds(rules)
        groups = invariant_relationships(rules)
        flows = transition_reachability(rules)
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
    if failed:
        state = "conflict"
    elif groups or flows:
        state = "undecided" if undecided else "compatible"
    else:
        state = "not_applicable"
        lines.append("Row and transition rule checks not applicable.")
    output = (
        "\n".join(lines) or "No contradiction found among the checked declarations."
    )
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
        },
    )
