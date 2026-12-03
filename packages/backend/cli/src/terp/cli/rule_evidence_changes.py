"""Identify a change to both a pinned rule and evidence previously confirmed for it."""

from terp.cli.rule_examples import (
    EXAMPLES,
    _example_rows,
    _parse_examples,
    read_examples,
)
from terp.cli.rules_approvals import APPROVALS, _blob, _parse_decisions


def evidence_changes(root, pins, current):
    findings = []
    live = None
    try:
        for commit, rules in sorted(pins.items()):
            changed = {
                key
                for key, old in rules.items()
                if current.get(key, {}).get("contentHash") != old["contentHash"]
            }
            if not changed:
                continue
            ledger = _blob(root, commit, APPROVALS)
            decisions = _parse_decisions(ledger) if ledger is not None else {}
            if not any(k[0] == "example" for k in decisions):
                continue
            raw = _blob(root, commit, EXAMPLES)
            if raw is None:
                continue
            doc = _parse_examples(raw)
            old = _example_rows(doc, {e["ruleId"] for e in doc["examples"]}, decisions)
            for e in old:
                if e["ruleId"] not in changed or e["status"] != "confirmed":
                    continue
                if live is None:
                    live = {row["id"]: row for row in read_examples(root, current)}
                new = live.get(e["id"], {}).get("contentHash")
                if new != e["contentHash"]:
                    findings.append(
                        dict(
                            commit=commit,
                            ruleId=e["ruleId"],
                            exampleId=e["id"],
                            previousExample=e["contentHash"],
                            currentExample=new,
                        )
                    )
    except (OSError, ValueError) as exc:
        # Approval of exact rule revisions retains its own verdict. An incomplete
        # comparison of examples must be visible alongside that verdict.
        return f"\nCould not compare earlier confirmed examples. {exc}", {
            "evidence_comparison_error": str(exc)
        }
    if not findings:
        return "", {}
    labels = sorted({f"{item['ruleId']} and {item['exampleId']}" for item in findings})
    return "\nRule and previously confirmed evidence changed together: " + ", ".join(
        labels
    ), {"rule_and_evidence_changes": findings}
