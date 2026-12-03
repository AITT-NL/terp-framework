"""Find mutually exclusive standalone decimal bounds in the live declarations."""

from collections import defaultdict
from operator import itemgetter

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
        checked, undecided, conflicts = _compare_bounds(rules)
    except (ValueError, OSError) as exc:
        return (
            1,
            f"Could not inspect live rule bounds. {exc}",
            {"bounds_state": "unreadable"},
        )

    if conflicts:
        state = "conflict"
        lines = [
            f"No value of {c['table']}.{c['field']} can satisfy both "
            f"{c['floor']['ruleId']} (>= {c['floor']['value']}) and "
            f"{c['ceiling']['ruleId']} (<= {c['ceiling']['value']})."
            for c in conflicts
        ]
    elif checked:
        state = "undecided" if undecided else "compatible"
        lines = [
            f"{note_prefix if undecided else ''}The standalone decimal bounds admit a common value on each column."
        ]
    else:
        state = "undecided" if undecided else "not_applicable"
        lines = [f"{note_prefix}Standalone decimal bounds not applicable."]
    if undecided:
        lines.append(
            "Undecided for other invariant conditions: " + ", ".join(undecided)
        )
    return (
        int(bool(conflicts)),
        "\n".join(lines),
        {
            "bounds_state": state,
            "checked_bounds": checked,
            "undecided_invariants": undecided,
            "bound_conflicts": conflicts,
        },
    )
