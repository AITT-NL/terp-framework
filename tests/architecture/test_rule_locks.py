"""The CLI reads a field lock as the contract's published cases say."""

import json
from copy import deepcopy
from itertools import product

import pytest
from terp_spec import spec_dir

from terp.cli.rule_locks import check_locks, lock_changes, ways_back
from terp.cli.rules_surface import _index
from terp.core.rules import require_supported_rule, rule_content_hash

CASES = json.loads((spec_dir() / "locked-fields.fixtures.json").read_text(encoding="utf-8"))


def surface(names):
    return {"schemaVersion": 1, "rules": [deepcopy(CASES["rules"][name]) for name in names]}


@pytest.mark.parametrize("case", [pytest.param(c, id=c["name"]) for c in CASES["impossible"]])
@pytest.mark.parametrize("order", [1, -1], ids=["as published", "reversed"])
def test_a_surface_with_a_lock_no_app_can_have_is_refused(case, order):
    with pytest.raises(ValueError, match="is no field lock an app can declare: "):
        _index(surface(case["rules"][::order]))


def test_every_reason_names_what_is_wrong():
    reasons = set()
    for case in CASES["impossible"]:
        with pytest.raises(ValueError) as refused:
            check_locks({rule["id"]: rule for rule in surface(case["rules"])["rules"]})
        reasons.add(str(refused.value).split(": ", 1)[1])
    assert len(reasons) > 10, sorted(reasons)


@pytest.mark.parametrize("case", [pytest.param(c, id=c["name"]) for c in CASES["comparisons"]])
def test_a_comparison_says_what_the_contract_says(case):
    before, after = (_index(surface(case[side])) for side in ("before", "after"))
    assert lock_changes(before, after) == case["changes"]


def test_a_surface_without_a_change_compares_as_equal():
    for case in CASES["comparisons"]:
        for side in ("before", "after"):
            rules = _index(surface(case[side]))
            assert lock_changes(rules, rules) == []


def graph(moves, initial="a"):
    rule = deepcopy(CASES["rules"]["flow"])
    rule["body"] = {"column": "status", "initial": initial, "moves": moves}
    return {**rule, "contentHash": rule_content_hash(rule)}


def test_a_graph_with_many_paths_is_read_at_once():
    """Every state moves to every other: 14 states hold billions of paths."""
    names = [chr(ord("a") + n) for n in range(14)]
    moves = [
        {"from": start, "to": end, "permission": f"p.{end}"} for start, end in product(names, names) if start != end
    ]
    found = ways_back(graph(moves), {"a"})
    assert found == {name: {frozenset({"p.a"})} for name in names[1:]}


def test_a_longer_way_with_fewer_permissions_is_another_way():
    moves = [
        {"from": "c", "to": "a", "permission": "p.reopen"},
        {"from": "c", "to": "b", "permission": "p.review"},
        {"from": "b", "to": "a", "permission": "p.review"},
        {"from": "c", "to": "d", "permission": "p.reopen"},
        {"from": "d", "to": "a", "permission": "p.other"},
        {"from": "e", "to": "e"},
    ]
    found = ways_back(graph(moves), {"a"})
    assert found["c"] == {frozenset({"p.reopen"}), frozenset({"p.review"})}
    assert found["e"] == frozenset()


def test_rules_of_another_table_do_not_touch_a_lock():
    elsewhere = deepcopy(CASES["rules"]["margin"])
    elsewhere |= {"id": "invoice.amount", "table": "invoice", "writes": ["amount"], "body": {**elsewhere["body"], "target": "amount"}}
    elsewhere["contentHash"] = rule_content_hash(elsewhere)
    terms = surface(["granted flow", "granted terms"])
    other = {**terms, "rules": [*terms["rules"], elsewhere]}
    assert lock_changes(_index(terms), _index(other)) == []


def test_a_later_meaning_of_a_known_kind_is_refused():
    require_supported_rule(CASES["rules"]["terms"])
    with pytest.raises(ValueError, match="Unsupported semantics version for booking.terms"):
        require_supported_rule({**CASES["rules"]["terms"], "semanticsVersion": 2})


def test_calculations_that_read_each_other_still_compare():
    """No app can declare them, but a record is a file, and reading one has to end."""
    rules = {rule["id"]: rule for rule in surface(["granted costs", "granted flow", "margin"])["rules"]}
    margin = rules["booking.margin"]
    rules["booking.net"] = {**margin, "id": "booking.net", "reads": ["margin"], "writes": ["net"]}
    margin["reads"] = ["amount", "net"]
    assert lock_changes(rules, rules) == []
