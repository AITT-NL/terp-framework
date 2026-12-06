"""Identify evidence its owner confirmed that a change replaced.

For a rule, a change to both a pinned rule and an example confirmed for it, where the example's
revision changed, is gone, or is no longer confirmed: the rule's own revision is the control, so
evidence that changes beside an unchanged rule is not reported.
For a decision made in code (ADR 0236), an example confirmed at a pin that the tree no longer
holds confirmed: one whose revision changed or is gone, and one whose confirmation the ledger
no longer records. Its revision excludes the code, so a change to the code never shows in it,
and the confirmed examples are all that held it.
"""

from terp.cli.rule_examples import (
    EXAMPLES,
    _example_rows,
    _parse_examples,
    _unique,
    example_row,
    read_document,
    read_examples,
)
from terp.cli.rules_approvals import APPROVALS, _blob, _decisions, _parse_decisions


def _confirmed_before(root, commit, changed):
    ledger = _blob(root, commit, APPROVALS)
    decisions = _parse_decisions(ledger) if ledger is not None else {}
    if not any(key[0] == "example" for key in decisions):
        return []
    raw = _blob(root, commit, EXAMPLES)
    if raw is None:
        return []
    doc = _parse_examples(raw)
    old = _example_rows(doc, {e["ruleId"] for e in doc["examples"] if "ruleId" in e}, decisions)
    return [e for e in old if e["ruleId"] in changed and e["status"] == "confirmed"]


def _decision_evidence(doc, decisions):
    """The decision examples of *doc* by id, each with its revision and confirmations."""
    if doc is None:
        return {}
    return {e["id"]: example_row(e, decisions) for e in _unique(doc) if "decisionId" in e}


def _decision_changes(root, commit, live):
    """Each decision example confirmed at *commit* that the tree does not hold confirmed."""
    ledger = _blob(root, commit, APPROVALS)
    decisions = _parse_decisions(ledger) if ledger is not None else {}
    raw = _blob(root, commit, EXAMPLES) if any(key[0] == "example" for key in decisions) else None
    if raw is None:
        return []
    changed = []
    for key, row in sorted(_decision_evidence(_parse_examples(raw), decisions).items()):
        now = live().get(key, {})
        held = now.get("contentHash") == row["contentHash"] and now.get("status") == "confirmed"
        if row["status"] == "confirmed" and not held:
            # The same revision on both sides is a confirmation the ledger no longer records.
            changed.append(
                dict(
                    commit=commit,
                    decisionId=row["decisionId"],
                    exampleId=key,
                    previousExample=row["contentHash"],
                    currentExample=now.get("contentHash"),
                )
            )
    return changed


def evidence_changes(root, pins, current):
    findings, decision_findings, errors = [], [], []
    live = None
    tree = {}

    def decision_live():
        if "examples" not in tree:
            tree["examples"] = _decision_evidence(read_document(root), _decisions(root / APPROVALS))
        return tree["examples"]

    for commit in sorted(pins):
        try:
            decision_findings.extend(_decision_changes(root, commit, decision_live))
        except (OSError, ValueError) as exc:
            errors.append(f"{commit}: {exc}")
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
                now = live.get(e["id"], {})
                new = now.get("contentHash")
                # The same revision on both sides is a confirmation the ledger no longer records.
                if new != e["contentHash"] or now.get("status") != "confirmed":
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
    if decision_findings:
        details["decision_evidence_changes"] = decision_findings
        pairs = sorted({f"{item['decisionId']} and {item['exampleId']}" for item in decision_findings})
        messages.append(
            "Evidence its owner confirmed for a decision made in code changed or lost its "
            "confirmation: "
            + ", ".join(pairs)
            + ". Only what its owner confirms verifies a decision"
        )
    if errors:
        # Both comparisons read a pin's ledger, so one unreadable ledger is named once.
        details["evidence_comparison_error"] = "; ".join(dict.fromkeys(errors))
        messages.append(
            "Could not compare earlier confirmed examples. "
            + details["evidence_comparison_error"]
        )
    return "".join("\n" + message for message in messages), details
