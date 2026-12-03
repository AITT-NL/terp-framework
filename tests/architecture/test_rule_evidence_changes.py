"""An owner can see when a change also replaced the evidence for a rule."""

import json

from terp.cli.rule_evidence_changes import evidence_changes
from terp.cli.rules_approvals import APPROVALS, verify_approvals
from terp.core.rules import example_content_hash

from .test_rule_approvals import commit, init, refresh
from .test_rule_examples import approvals, fixtures, write
from .test_rules_surface_review import write_model


def test_a_refreshed_pin_and_ledger_still_show_changed_confirmed_evidence(
    tmp_path, monkeypatch
):
    init(tmp_path)
    root = tmp_path / "backend"
    root.mkdir()
    write_model(root, "25")
    old = refresh(root)
    cases = fixtures()[:2]
    write(root, cases)
    approvals(root, cases[:1])
    base = commit(tmp_path, "Original rule and examples")
    monkeypatch.setenv("TERP_RULES_BASE_REF", base)
    write_model(root, "26")
    live = refresh(root)
    assert live["contentHash"] != old["contentHash"]
    assert evidence_changes(root, {base: {old["id"]: old}}, {live["id"]: live}) == (
        "",
        {},
    )
    revised = {**cases[0], "changes": {"discount_pct": "26.00"}}
    revised["contentHash"] = example_content_hash(revised)
    write(root, [revised])  # The second, proposed, example was removed.
    approvals(root, [revised])
    code, message, report = verify_approvals(root, "full", "")
    assert code == 0 and "previously confirmed evidence changed together" in message
    assert report["rule_and_evidence_changes"] == [
        dict(
            commit=base,
            ruleId=old["id"],
            exampleId=cases[0]["id"],
            previousRule=old["contentHash"],
            currentRule=live["contentHash"],
            previousExample=cases[0]["contentHash"],
            currentExample=revised["contentHash"],
        )
    ]
    write(root, [])
    assert (
        verify_approvals(root, "full", "")[2]["rule_and_evidence_changes"][0][
            "currentExample"
        ]
        is None
    )
    changed = {live["id"]: live}
    (root / "rules-examples.json").unlink()
    empty = commit(tmp_path, "Ledger without example data")
    assert evidence_changes(root, {empty: {old["id"]: old}}, changed) == ("", {})
    (root / APPROVALS).write_text(json.dumps({"invalid": "ledger"}))
    broken = commit(tmp_path, "Invalid historical ledger")
    note, details = evidence_changes(
        root, {broken: {old["id"]: old}, base: {old["id"]: old}}, changed
    )
    assert details["rule_and_evidence_changes"][0]["currentExample"] is None
    assert (
        "Could not compare" in note
        and "Invalid rules-approvals.json" in details["evidence_comparison_error"]
    )
