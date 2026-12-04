from copy import deepcopy

from terp.cli import rule_consistency as consistency
from terp.cli.rule_bounds import verify_bounds
from .test_rule_bounds import bound


def decimal_rule(key, op, value):
    rule = bound(key, op, str(value))
    rule.update(reads=["discount_pct"], dependencies={})
    rule["columns"]["discount_pct"].update(nullable=False, precision=5)
    return rule


def test_redundancy_empty_domain_and_budget(monkeypatch, tmp_path):
    rules = {
        key: decimal_rule(key, op, value)
        for key, op, value in [
            ("floor", ">=", 0),
            ("ceiling", "<=", 25),
            ("weak", "<=", 30),
        ]
    }

    def group():
        return consistency.invariant_relationships(rules)[0]

    assert group()["verdicts"] == dict(
        floor="variable", ceiling="variable", weak="always_true"
    )
    rules["floor"] = decimal_rule("floor", ">=", 26)
    assert group()["verdicts"] == dict(
        floor="always_false", ceiling="always_false", weak="inconsistent_peers"
    )
    rules["ceiling"]["body"]["condition"] = dict(
        op="not", arg=rules["floor"]["body"]["condition"]
    )
    flow = dict(
        kind="transitions",
        body=dict(
            initial="draft",
            moves=[
                dict(**{"from": "draft"}, to="approved", permission="quote.approve"),
                {"from": "approved", "to": "draft"},
                {"from": "legacy", "to": "retired"},
            ],
        ),
    )
    rules["flow"] = flow
    (tmp_path / "app").mkdir()
    monkeypatch.setattr("terp.cli.rule_bounds.live_rules", lambda _: rules)
    code, msg, data = verify_bounds(tmp_path, "note: ")
    assert code == 1 and "No row satisfies" in msg and "always false" in msg
    assert data["transition_reachability"] == [
        dict(
            ruleId="flow",
            initial="draft",
            reachable=["approved", "draft"],
            unreachable=["legacy", "retired"],
        )
    ]
    monkeypatch.setattr(consistency, "_MAX_EVALUATIONS", 1)
    assert group()["undecided"] == "comparison budget exceeded"


def test_nulls_text_and_disconnected_conflicts():
    def rule(key, cond):
        return dict(
            id=key,
            kind="invariant",
            table="quote",
            dependencies={},
            reads=["stage"],
            columns={"stage": dict(type="text", nullable=False)},
            body={"condition": cond},
        )

    name = dict(op="col", name="stage")
    draft = dict(op="==", left=name, right=dict(op="text", value="draft"))
    rules = {
        "draft": rule("draft", draft),
        "present": rule("present", dict(op="not", arg=dict(op="is_null", arg=name))),
    }
    other = deepcopy(rules["draft"])
    other.update(table="other")
    other["body"]["condition"] = dict(
        op="not", arg=dict(op="or", left=draft, right=dict(op="not", arg=draft))
    )
    rules["other"] = other
    first, second = consistency.invariant_relationships(rules)
    assert first["verdicts"] == {"draft": "variable", "present": "always_true"}
    assert second["conflict"]
    rules["draft"]["body"]["condition"]["right"]["value"] = ""
    assert (
        consistency.invariant_relationships(rules)[0]["undecided"]
        == "text width unavailable"
    )


def test_calculated_peer_cannot_hide_a_contradiction_between_direct_conditions(
    tmp_path, monkeypatch
):
    from sqlalchemy import Numeric
    from terp.core import Derived, Invariant, col, declared_rules
    from .test_declared_calculations import _map

    floor = col("amount") >= 0
    model = _map(
        [
            Invariant("floor", floor, says="At least zero."),
            Invariant("negative", ~floor, says="Below zero."),
            Derived("calculation", "total", col("amount"), says="Store the amount."),
            Invariant(
                "calculated",
                floor | (col("total") >= 0),
                says="Cover the amount or total.",
            ),
        ],
        amount=Numeric(5, 2),
        total=Numeric(5, 2),
    )
    (tmp_path / "app").mkdir()
    monkeypatch.setattr(
        "terp.cli.rule_bounds.live_rules",
        lambda _: {r["id"]: r for r in declared_rules(model)},
    )
    code, message, result = verify_bounds(tmp_path, "")
    assert code == 1 and "No row satisfies all of floor, negative" in message
    (group,) = result["invariant_relationships"]
    assert (
        result["bounds_state"] == "conflict"
        and group["undecided"] == "calculated field"
    )
    assert group["conflictingGroups"] == [["floor", "negative"]]
