"""Identify a change to both a pinned rule and evidence previously confirmed for it."""

from terp.cli.rule_examples import (
    EXAMPLES,
    _example_rows,
    _parse_examples,
    read_examples,
)
from terp.cli.rules_approvals import APPROVALS, _blob, _parse_decisions


def _confirmed_before(root, commit, changed):
    ledger = _blob(root, commit, APPROVALS)
    decisions = _parse_decisions(ledger) if ledger is not None else {}
    if not any(key[0] == "example" for key in decisions):
        return []
    raw = _blob(root, commit, EXAMPLES)
    if raw is None:
        return []
    doc = _parse_examples(raw)
    old = _example_rows(doc, {e["ruleId"] for e in doc["examples"]}, decisions)
    return [e for e in old if e["ruleId"] in changed and e["status"] == "confirmed"]


def evidence_changes(root, pins, current):
    findings, errors = [], []
    live = None
    for commit, rules in sorted(pins.items()):
        changed = {
            key
            for key, old in rules.items()
            if current.get(key, {}).get("contentHash") != old["contentHash"]
        }
        if not changed:
            continue
        try:
            for e in _confirmed_before(root, commit, changed):
                if live is None:
                    live = {row["id"]: row for row in read_examples(root, current)}
                new = live.get(e["id"], {}).get("contentHash")
                if new != e["contentHash"]:
                    key = e["ruleId"]
                    findings.append(
                        dict(
                            commit=commit,
                            ruleId=key,
                            exampleId=e["id"],
                            previousRule=rules[key]["contentHash"],
                            currentRule=current.get(key, {}).get("contentHash"),
                            previousExample=e["contentHash"],
                            currentExample=new,
                        )
                    )
        except (OSError, ValueError) as exc:
            # One unreadable baseline cannot erase evidence from another.
            errors.append(f"{commit}: {exc}")
    details, messages = {}, []
    if findings:
        details["rule_and_evidence_changes"] = findings
        pairs = sorted(
            {f"{item['ruleId']} and {item['exampleId']}" for item in findings}
        )
        messages.append(
            "Rule and previously confirmed evidence changed together: "
            + ", ".join(pairs)
        )
    if errors:
        details["evidence_comparison_error"] = "; ".join(errors)
        messages.append(
            "Could not compare earlier confirmed examples. "
            + details["evidence_comparison_error"]
        )
    return "".join("\n" + message for message in messages), details
