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


def test_a_decision_example_beside_the_rule_examples_is_not_their_evidence(tmp_path):
    """ADR 0236: the file holds decision examples too, which name no rule."""
    init(tmp_path)
    root = tmp_path / "backend"
    root.mkdir()
    write_model(root, "25")
    old = refresh(root)
    cases = fixtures()[:1]
    decision = {"id": "quote.freight-of-ten", "decisionId": "quote.freight", "request": {}, "grants": [],
                "expected": {"outcome": "accepted"}}
    decision["contentHash"] = example_content_hash(decision)
    write(root, [*cases, decision])
    approvals(root, cases)
    base = commit(tmp_path, "A rule example and a decision example")
    write_model(root, "26")
    live = refresh(root)
    # The confirmed rule example is unchanged, read both at the pin and now, past the decision example.
    assert evidence_changes(root, {base: {old["id"]: old}}, {live["id"]: live}) == ("", {})


def test_a_decision_example_its_owner_confirmed_is_evidence_whatever_its_revision(tmp_path):
    """ADR 0236: a decision's revision excludes its code, so a confirmed example that changed is
    named however the decision moved, and a proposed one is no evidence."""
    from .test_decision_examples_check import GUESS, TEN, TWO

    init(tmp_path)
    root = tmp_path / "backend"
    root.mkdir()
    write(root, [TEN, TWO, GUESS])
    approvals(root, [TEN, TWO])
    base = commit(tmp_path, "Confirmed decision examples")
    assert evidence_changes(root, {base: {}}, {}) == ("", {})
    revised = {**TEN, "expected": {"outcome": "accepted", "values": {"freight": 21}}}
    revised["contentHash"] = example_content_hash(revised)
    guessed = {**GUESS, "expected": {"outcome": "accepted", "values": {"price": 3}}}
    guessed["contentHash"] = example_content_hash(guessed)
    write(root, [revised, guessed])  # TWO is gone, and the proposed GUESS changed.
    note, details = evidence_changes(root, {base: {}}, {})
    assert details == {
        "decision_evidence_changes": [
            dict(commit=base, decisionId="quotes.freight", exampleId=TEN["id"],
                 previousExample=TEN["contentHash"], currentExample=revised["contentHash"]),
            dict(commit=base, decisionId="quotes.rush", exampleId=TWO["id"],
                 previousExample=TWO["contentHash"], currentExample=None),
        ]
    }
    assert note == (
        "\nEvidence its owner confirmed for a decision made in code changed or lost its "
        "confirmation: quotes.freight and quotes.freight-of-ten, quotes.rush and "
        "quotes.rush-of-two. Only what its owner confirms verifies a decision"
    )
    # A confirmation the ledger no longer records is named, its revision unchanged: without it
    # the decision reads described and the check stays green, with nobody told.
    write(root, [TEN, TWO, GUESS])
    approvals(root, [TWO])
    withdrawn = evidence_changes(root, {base: {}}, {})[1]["decision_evidence_changes"]
    assert withdrawn == [dict(commit=base, decisionId="quotes.freight", exampleId=TEN["id"],
                              previousExample=TEN["contentHash"], currentExample=TEN["contentHash"])]
    approvals(root, [TEN, TWO])
    assert evidence_changes(root, {base: {}}, {}) == ("", {})
    (root / "rules-examples.json").unlink()
    gone = evidence_changes(root, {base: {}}, {})[1]["decision_evidence_changes"]
    assert [row["currentExample"] for row in gone] == [None, None]
    # A pin whose ledger confirms no example holds no evidence; an unreadable one is named once.
    (root / APPROVALS).write_text(json.dumps({"schemaVersion": 1, "approvals": []}))
    plain = commit(tmp_path, "A ledger that confirms no example")
    assert evidence_changes(root, {plain: {}}, {}) == ("", {})
    (root / APPROVALS).write_text(json.dumps({"invalid": "ledger"}))
    broken = commit(tmp_path, "An unreadable ledger")
    note, details = evidence_changes(root, {broken: {}}, {})
    assert details["evidence_comparison_error"].count("Invalid rules-approvals.json") == 1


def test_a_rule_example_whose_confirmation_is_withdrawn_beside_its_changed_rule_is_named(
    tmp_path,
):
    """The example still holds the revision its owner confirmed, but the ledger no longer
    records that confirmation: the change both moved the rule and withdrew its evidence."""
    init(tmp_path)
    root = tmp_path / "backend"
    root.mkdir()
    write_model(root, "25")
    old = refresh(root)
    cases = fixtures()[:2]
    write(root, cases)
    approvals(root, cases)
    base = commit(tmp_path, "A rule and two confirmed examples")
    write_model(root, "26")
    live = refresh(root)
    pins, current = {base: {old["id"]: old}}, {live["id"]: live}
    assert evidence_changes(root, pins, current) == ("", {})
    approvals(root, cases[1:])
    note, details = evidence_changes(root, pins, current)
    assert "previously confirmed evidence changed together" in note
    assert details["rule_and_evidence_changes"] == [
        dict(
            commit=base,
            ruleId=old["id"],
            exampleId=cases[0]["id"],
            previousRule=old["contentHash"],
            currentRule=live["contentHash"],
            previousExample=cases[0]["contentHash"],
            currentExample=cases[0]["contentHash"],
        )
    ]
