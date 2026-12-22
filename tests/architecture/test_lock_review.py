"""What a reader of the CLI is told about a field lock: its words, a change to it, and its reach."""

import json
from copy import deepcopy

import pytest
from terp_spec import spec_dir

from terp.cli import rule_bounds, rules_surface
from terp.cli.rule_text import access_text, body_text, rule_lines
from terp.cli.rules_surface import render_review, verify_surface
from terp.cli.schema import render_schema_graph
from terp.core.rules import rule_content_hash

RULES = json.loads((spec_dir() / "locked-fields.fixtures.json").read_text(encoding="utf-8"))["rules"]


def surface(*names):
    return {"schemaVersion": 1, "rules": sorted((deepcopy(RULES[n]) for n in names), key=lambda r: r["id"])}


def by_id(*names):
    return {rule["id"]: rule for rule in surface(*names)["rules"]}


def edited(name, **changes):
    rule = {**deepcopy(RULES[name]), **changes}
    return {**rule, "contentHash": rule_content_hash(rule)}


def graph(*rules):
    table = {
        "name": "booking", "schema": None, "module": "bookings", "kind": "app", "model": "Booking",
        "traits": dict.fromkeys(("soft_delete", "owned", "tenant_scoped", "actor_stamped"), False),
        "rules": list(rules),
    }
    empty = ("unowned_tables", "non_canonical_models", "unmapped_tables", "unimported_models")
    return {"tables": [table], **{name: [] for name in empty}}


def review(tmp_path, before, after, fmt="text"):
    old = tmp_path / "before.json"
    old.write_text(json.dumps(before), encoding="utf-8")
    return render_review(graph(*after["rules"]), fmt, str(old))


def test_inspect_names_the_fields_the_states_and_the_way_back():
    lock = "\n".join(render_schema_graph(graph(*by_id("granted flow", "granted terms").values())).splitlines()[-6:])
    assert lock == (
        "    booking.terms [amount, note, status]  Change the terms of a booking only while it is a draft.\n"
        "      amount and note can change only while status is 'draft'\n"
        "      A change to them and a move of status need separate transactions\n"
        "      The lock does not stop the row from being deleted or archived\n"
        "      'approved': after a move to a state that allows it, which requires bookings.approve\n"
        "      'ordered': fixed, no move leads to a state that allows it"
    )


def test_a_lock_on_one_field_in_a_locked_initial_state():
    rules = by_id("intake flow", "intake terms")
    lock = edited("intake terms", body={"state": "status", "editableIn": ["correction"], "fields": ["note"]})
    assert list(rule_lines(lock, rules)) == [
        "note can change only while status is 'correction'",
        "A change to it and a move of status need separate transactions",
        "The lock does not stop the row from being deleted or archived",
        "Creating a row sets the value, in 'received'",
        "'received': after a move to a state that allows it",
    ]
    assert "Creating a row sets the values, in 'received'" in list(rule_lines(rules["booking.terms"], rules))


def test_ways_back_name_each_set_of_permissions():
    ways = [["a.one"], ["b.one", "b.two", "b.three"]]
    assert access_text({"when": "after_move", "permissions": ways}) == (
        "after a move to a state that allows it, which requires a.one, or b.one, b.two and b.three"
    )
    assert access_text({"when": "now"}) == "can change"


def test_a_kind_without_words_is_refused_and_never_half_shown():
    unknown = {**RULES["terms"], "kind": "future"}
    with pytest.raises(ValueError, match="does not handle the rule kind 'future' of booking.terms"):
        body_text(unknown)
    with pytest.raises(ValueError, match="does not handle the rule kind 'future' of booking.terms"):
        list(rule_lines(unknown, {}))
    with pytest.raises(ValueError, match="Unsupported rule kind for booking.terms"):
        render_schema_graph(graph(unknown))


def test_a_looser_lock_says_where_and_how(tmp_path):
    before = surface("granted flow", "granted terms")
    after = surface("granted flow", "granted terms, amount only")
    assert review(tmp_path, before, after).splitlines() == [
        "The owner of each changed rule reviews the following decisions.",
        "booking.terms",
        "  amount and note can change only while status is 'draft' → amount can change only while status is 'draft'",
        "When fields can change",
        "  Looser while status is 'approved': note on booking: after a move to a state that allows it, which requires bookings.approve → can change.",
        "  Looser while status is 'ordered': note on booking: fixed, no move leads to a state that allows it → can change.",
    ]
    found = json.loads(review(tmp_path, before, after, "json"))
    assert [change["effect"] for change in found["lock_changes"]] == ["looser", "looser"]
    assert [change["id"] for change in found["rule_changes"]] == ["booking.terms"]


def test_a_new_way_back_is_a_change_for_the_fields_though_the_lock_reads_the_same(tmp_path):
    said = review(tmp_path, surface("granted flow", "granted terms"), surface("detour flow", "detour terms"))
    lines = said.splitlines()
    at = lines.index("booking.terms")
    assert lines[at + 1 : at + 5] == [
        "  The transitions rule booking.status-flow changed, so this lock has a new revision.",
        "When fields can change",
        "  Looser while status is 'approved': amount, note on booking: "
        "after a move to a state that allows it, which requires bookings.approve → after a move to a state that allows it.",
        "  New state while status is 'review': amount, note on booking: after a move to a state that allows it.",
    ]


def test_a_reworded_graph_changes_nothing_for_the_fields(tmp_path):
    said = review(tmp_path, surface("granted flow", "granted terms"), surface("reworded flow", "reworded terms"))
    assert said.splitlines()[-1] == (
        "  The transitions rule booking.status-flow changed, so this lock has a new revision. "
        "In every state that rule still has, the fields can change as before."
    )
    assert "When fields can change" not in said.splitlines()


def test_a_state_that_is_gone_is_not_called_unchanged(tmp_path):
    """Rows stored in ``ordered`` could be reopened before. The comparison has no entry for them."""
    moves = [{"from": "approved", "to": "draft"}, {"from": "draft", "to": "approved"}]
    looped = edited("flow", body={**RULES["flow"]["body"], "moves": [*moves, {"from": "approved", "to": "ordered"}, {"from": "ordered", "to": "draft"}]})
    shorter = edited("flow", body={**RULES["flow"]["body"], "moves": moves})
    before, after = (
        {"schemaVersion": 1, "rules": [graph, edited("terms", dependencies={graph["id"]: graph["contentHash"]})]}
        for graph in (looped, shorter)
    )
    said = review(tmp_path, before, after)
    assert said.splitlines()[-1].endswith("In every state that rule still has, the fields can change as before.")


def test_a_lock_that_moves_to_another_graph_does_not_say_that_the_graph_changed(tmp_path):
    flow, phases = RULES["flow"], edited("flow", id="booking.phase-flow")
    before, after = (
        {"schemaVersion": 1, "rules": sorted([graph, edited("terms", dependencies={graph["id"]: graph["contentHash"]})], key=lambda rule: rule["id"])}
        for graph in (flow, phases)
    )
    said = review(tmp_path, before, after)
    assert "  This lock now follows the transitions rule booking.phase-flow, not booking.status-flow. " in said
    assert "changed, so this lock" not in said


def test_a_marked_column_is_named_as_what_moved(tmp_path):
    lock = RULES["granted terms"]
    columns = {**lock["columns"], "note": {**lock["columns"]["note"], "personal": True}}
    after = {"schemaVersion": 1, "rules": [RULES["granted flow"], edited("granted terms", columns=columns)]}
    said = review(tmp_path, surface("granted flow", "granted terms"), after)
    assert said.splitlines()[1:] == ["booking.terms", "  Changed rule binding: columns."]


def test_a_new_and_a_removed_lock_say_what_they_hold(tmp_path):
    held = "  amount and note can change only while status is 'draft'"
    added = review(tmp_path, surface("granted flow"), surface("granted flow", "granted terms")).splitlines()
    assert added[2:4] == ["  Added. Change the terms of a booking only while it is a draft.", held]
    assert added[-1].startswith("  Stricter while status is 'ordered': amount, note on booking: can change → fixed")
    removed = review(tmp_path, surface("granted flow", "granted terms"), surface("granted flow")).splitlines()
    assert removed[2:4] == ["  Removed. Previously: Change the terms of a booking only while it is a draft.", held]
    assert removed[-1].startswith("  Looser while status is 'ordered'")


def test_the_surface_check_reports_when_fields_can_change(tmp_path, monkeypatch):
    (tmp_path / "rules-surface.json").write_text(json.dumps(surface("granted flow", "granted terms")))
    monkeypatch.setattr(rules_surface, "live_record", lambda root: surface("open reopen flow", "open reopen terms"))
    code, said, fields = verify_surface(tmp_path, "NOTE: ")
    assert (code, fields["rules_state"]) == (1, "changed")
    assert [(c["state"], c["effect"]) for c in fields["lock_changes"]] == [("approved", "looser")]
    assert "  Looser while status is 'approved': amount, note on booking" in said
    monkeypatch.setattr(rules_surface, "live_record", lambda root: surface("granted flow", "granted terms"))
    assert verify_surface(tmp_path, "NOTE: ")[2]["lock_changes"] == []


def bounds(tmp_path, monkeypatch, *names, more=()):
    rules = by_id(*names) | {rule["id"]: rule for rule in more}
    (tmp_path / "rules-surface.json").touch()
    monkeypatch.setattr(rule_bounds, "live_rules", lambda root: rules)
    code, said, fields = rule_bounds.verify_bounds(tmp_path, "NOTE: ")
    assert code == 0
    return said, fields


def test_bounds_name_a_state_the_lock_opens_and_no_row_reaches(tmp_path, monkeypatch):
    moves = [{"from": "draft", "to": "ordered"}, {"from": "reopened", "to": "draft"}]
    flow = edited("flow", body={"column": "status", "initial": "draft", "moves": moves})
    lock = edited(
        "terms", dependencies={flow["id"]: flow["contentHash"]},
        body={**RULES["terms"]["body"], "editableIn": ["draft", "reopened"]},
    )
    said, fields = bounds(tmp_path, monkeypatch, more=(flow, lock))
    assert fields["lock_reachability"] == [
        {"ruleId": "booking.terms", "stateColumn": "status", "unreachableEditable": ["reopened"],
         "fixedIn": ["ordered"], "fixedAtCreation": False}
    ]
    assert "booking.terms opens its fields in 'reopened', which booking.status-flow cannot reach from 'draft'." in said


def test_bounds_name_a_lock_that_starts_at_creation(tmp_path, monkeypatch):
    said, fields = bounds(tmp_path, monkeypatch, "intake flow", "intake terms")
    assert fields["lock_reachability"][0]["fixedAtCreation"] is True
    assert said == (
        "NOTE: booking.terms fixes its fields as soon as a row is created, because 'received' is locked."
    )


def test_bounds_name_a_calculation_that_stays_open(tmp_path, monkeypatch):
    net = edited(
        "margin", id="booking.net", writes=["net"], reads=["margin"],
        dependencies={"booking.margin": RULES["margin less travel"]["contentHash"]},
        body={"target": "net", "formula": {"op": "col", "name": "margin"}},
    )
    names = ("granted flow", "granted costs", "margin less travel")
    said, fields = bounds(tmp_path, monkeypatch, *names, more=(net,))
    mixed = {"locked": ["amount", "cost"], "unlocked": ["travel"]}
    assert fields["partly_locked"] == [
        {"ruleId": "booking.margin", "column": "margin", **mixed},
        {"ruleId": "booking.net", "column": "net", **mixed},
    ]
    assert "booking.margin can still change margin while amount and cost are locked: no field lock names travel." in said


def test_bounds_say_what_they_did_not_compare(tmp_path, monkeypatch):
    said, fields = bounds(tmp_path, monkeypatch, "granted flow", "granted terms")
    assert said == "No contradiction found among the checked declarations."
    assert (fields["partly_locked"], fields["lock_reachability"][0]["fixedIn"]) == ([], ["ordered"])
    amount = RULES["terms"]["columns"]["amount"]
    floor = {
        **RULES["terms"], "id": "booking.amount", "kind": "invariant", "reads": ["amount"], "dependencies": {},
        "columns": {"amount": amount},
        "body": {"condition": {"op": ">=", "left": {"op": "col", "name": "amount"},
                               "right": {"op": "decimal", "value": "0.00"}}},
    }
    said, _ = bounds(tmp_path, monkeypatch, "granted flow", "granted terms", more=(floor,))
    assert said == (
        "No contradiction found among the checked declarations. Field locks were not compared with row conditions."
    )
    # Also when the check has something else to say.
    more = ({**floor, "table": RULES["intake terms"]["table"]},)
    said, _ = bounds(tmp_path, monkeypatch, "intake flow", "intake terms", more=more)
    assert "fixes its fields as soon as a row is created" in said
    assert said.splitlines()[-1] == "Field locks were not compared with row conditions."
