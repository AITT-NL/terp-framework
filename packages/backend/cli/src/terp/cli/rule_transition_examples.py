"""Match state-change examples to the outcomes an owner can confirm."""

from collections import defaultdict

from terp.core._rule_transitions import _state_name


def transition_coverage(rule, checked):
    field = rule["body"]["column"]
    moves = {
        (move["from"], move["to"]): move.get("permission")
        for move in rule["body"]["moves"]
        if move["from"] != move["to"]
    }
    matches = defaultdict(lambda: {"confirmed": [], "proposed": []})
    for example, (before, changes, values) in checked:
        start, end = before.get(field), changes.get(field)
        if (
            example["operation"] != "update"
            or start is None
            or not _state_name(end)
            or start == end
        ):
            continue
        edge = (start, end)
        permission = moves.get(edge)
        if edge not in moves:
            target, outcome = None, "conflict"
        elif permission is not None and permission not in example["grants"]:
            target, outcome = end, "permission_denied"
        elif values.get(field, end) == end:
            target, outcome = end, "accepted"
        else:
            continue
        expected = example["expected"]
        if expected.get("reason", expected["outcome"]) == outcome:
            matches[start, target, outcome][example["status"]].append(example["id"])

    def case(start, end, outcome, description, permission=None):
        row = {
            "ruleId": rule["id"],
            "field": field,
            "from": start,
            "expected": "accepted" if outcome == "accepted" else "refused",
            "description": description,
            **matches[start, end, outcome],
        }
        if end is not None:
            row["to"] = end
        if permission is not None:
            row["permission"] = permission
        if outcome != "accepted":
            row["reason"] = outcome
        return row

    rows = []
    for (start, end), permission in sorted(moves.items()):
        move = f"moving {field} from {start!r} to {end!r}"
        granted = f"{move} with {permission}" if permission is not None else move
        rows.append(case(start, end, "accepted", granted, permission))
        if permission is not None:
            rows.append(
                case(
                    start,
                    end,
                    "permission_denied",
                    f"{move} without {permission}",
                    permission,
                )
            )
    for start in sorted({start for start, _ in moves}):
        rows.append(
            case(
                start, None, "conflict", f"an undeclared move of {field} from {start!r}"
            )
        )
    return rows
