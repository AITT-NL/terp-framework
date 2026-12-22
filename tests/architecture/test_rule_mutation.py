"""Independently exercise the mutations, evidence attribution and advisory CLI."""

import argparse
from copy import deepcopy
from decimal import Decimal, Inexact, localcontext
import json
from types import SimpleNamespace

import pytest

from terp.cli import rule_mutation as pilot
from terp.cli.rule_data import run_rules
from terp.cli.rule_mutants import edits, normal_form
from terp.cli.rule_mutation_evidence import (
    condition_witness,
    formula_witness,
    pure_cases,
)
from terp.cli.rule_formula_examples import formula_plans
from terp.core.rules import declared_rules, rule_content_hash

from .quote_rules.quote_app.modules.quotes.models import RuleQuote
from .test_formula_rule_examples import case
from .test_rules_surface_review import cli


def records():
    return {r["id"]: r for r in declared_rules(RuleQuote)}


def test_cli_runs_live_and_selects_changes_and_retirements(
    tmp_path, monkeypatch, capsys
):
    from .test_rules_surface_review import write_model

    write_model(tmp_path, "25")
    assert "limit+1" in cli(tmp_path, "rules", "mutate", "--all")
    rules = list(records().values())
    entry = dict(
        name=RuleQuote.__table__.name,
        schema=RuleQuote.__table__.schema,
        model="RuleQuote",
        rules=rules,
        traits={"soft_delete": False},
    )
    monkeypatch.setattr(
        pilot,
        "project_schema",
        lambda *a, **kw: dict(tables=[dict(rules=[]), entry], unimported_models=[]),
    )
    example = case(
        "bad", dict(revenue="3", material_cost="1", labour_cost="1"), dict(margin="9")
    )
    matching = case(
        "good", dict(revenue="3", material_cost="1", labour_cost="1"), dict(margin="1")
    )
    monkeypatch.setattr(pilot, "read_examples", lambda *a: [example, matching])
    args = SimpleNamespace(
        app_root=tmp_path,
        format="text",
        compare_rules=None,
        rule=["quote.margin"],
        rules_command="mutate",
        operation_test=[],
    )
    assert run_rules(args) == 0
    assert "Original declaration disagrees with bad" in capsys.readouterr().out
    args.format = "json"
    assert run_rules(args) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["counts"] == {"detected": 5, "survived": 1}
    assert report["notMeasured"] == []
    assert report["rules"][0]["mutations"][0]["confirmed"] == ["good"]
    args.rule = ["absent"]
    assert run_rules(args) == 2 and "Unknown rule" in capsys.readouterr().err
    retired = deepcopy(rules[0])
    retired["id"] = "quote.retired"
    retired["contentHash"] = rule_content_hash(retired)
    previous = tmp_path / "old.json"
    previous.write_text(json.dumps(dict(schemaVersion=1, rules=[retired, *rules[1:]])))
    report = pilot.measure(tmp_path, previous=previous)
    assert [r["ruleId"] for r in report["rules"]] == [rules[0]["id"]]
    assert report["retired"] == ["quote.retired"]
    args.compare_rules = previous
    args.format = "text"
    assert (
        run_rules(args) == 0 and "Removed rule quote.retired" in capsys.readouterr().out
    )
    args.compare_rules = None
    with pytest.raises(ValueError, match="Operation test"):
        pilot.measure(tmp_path, [], operation_tests=["missing.py"])
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_app.py").touch()
    replays = []
    monkeypatch.setattr(pilot, "replay", lambda *args: replays.append(args[2]["id"]))
    pilot.measure(
        tmp_path, ["quote.simple-flow"], operation_tests=["tests/test_app.py"]
    )
    assert replays == ["quote.simple-flow"]
    args.format = "text"
    args.rule = ["quote.simple-flow"]
    args.operation_test = ["tests/test_app.py"]
    monkeypatch.setattr(
        pilot,
        "replay",
        lambda *a: a[-1][0].update(
            operationEvidence={"error": "test unavailable"}, reason="diagnostic"
        ),
    )
    assert run_rules(args) == 0
    output = capsys.readouterr().out
    assert (
        "test unavailable" in output and "What should this move rule decide" in output
    )
    monkeypatch.setattr(
        pilot, "read_examples", lambda *a: [dict(recordedContentHash="changed")]
    )
    with pytest.raises(ValueError, match="revision"):
        pilot.measure(tmp_path)
    parser = argparse.ArgumentParser()
    pilot.add_mutation_parser(parser.add_subparsers())
    assert parser.parse_args(["mutate", "--all"]).all


def test_threshold_grids_peer_masking_and_budget():
    r = records()["quote.discount-ceiling"]
    field = "discount_pct"
    rule = {**r, "columns": {field: {**r["columns"][field], "scale": 0}}}
    with localcontext(prec=1) as app_context:
        app_context.traps[Inexact] = True
        rows = pilot._grade(rule, [], None, [rule], {}, {field})
    assert [(e["edit"], e["state"]) for e in rows] == [
        ("condition.exclusive", "survived"),
        ("condition.limit-1", "duplicate"),
        ("condition.limit+1", "survived"),
        ("condition.reverse", "survived"),
    ]
    peer = {**rule, "id": "peer"}
    (wider,) = (e.body for e in edits(rule) if e.name == "condition.limit+1")
    assert (
        condition_witness(rule, wider, [peer], {field})[1]["scope"]
        == "peer-masked admission"
    )
    assert condition_witness(rule, wider, [], set()) == ("unresolved", None)
    assert condition_witness(rule, rule["body"], [], {field}) == ("equivalent", None)
    floor = records()["quote.floor"]
    assert normal_form(floor, next(edits(floor)).body)[0] == ">="
    cols = {f"x{i}": rule["columns"][field] for i in range(10)}

    def atom(key):
        return {**rule["body"]["condition"], "left": {"op": "col", "name": key}}

    expr = atom("x0")
    for k in list(cols)[1:]:
        expr = {"op": "or", "left": expr, "right": atom(k)}
    wide = {**rule, "body": {"condition": expr}, "reads": list(cols), "columns": cols}
    assert condition_witness(wide, next(edits(wide)).body, [], set(cols)) == (
        "unresolved",
        None,
    )


def test_text_null_self_moves_and_absent_edges():
    r = {
        "id": "r",
        "kind": "invariant",
        "reads": ["s"],
        "columns": {"s": {"type": "text", "nullable": True}},
    }
    col = {"op": "col", "name": "s"}
    null = {"op": "is_null", "arg": col}
    text = {"op": "!=", "left": col, "right": {"op": "text", "value": ""}}
    r["body"] = {"condition": {"op": "and", "left": null, "right": text}}
    alternatives = list(edits(r))
    assert alternatives[1].name == "condition.right.invert"
    edited = alternatives[0].body
    assert normal_form(r, edited) != normal_form(r, r["body"])
    assert condition_witness(r, edited, [], {"s"}) == ("unresolved", None)
    text["right"]["value"] = "z"
    assert condition_witness(r, edited, [], {"s"})[0] == "survived"
    from terp.cli.rule_mutation_evidence import _partition

    assert _partition(r["columns"]["s"], {""}) == [None, "", "!"]
    flow = records()["quote.simple-flow"]
    body = {
        **flow["body"],
        "moves": [
            {"from": "draft", "to": "draft"},
            {"from": "draft", "to": "closed", "permission": "q.approve"},
            {"from": "closed", "to": "draft"},
        ],
    }
    rows = pilot._grade({**flow, "body": body}, [], None, [], {}, set())
    assert rows[0]["state"] == "equivalent"
    assert rows[1]["review"]["grants"] == ["q.approve"]
    assert rows[2]["review"]["grants"] == []
    assert rows[-1]["review"]["changes"] == {"status": "!"}


def test_pure_cases_require_a_matching_original_and_observable_write():
    rules = records()
    r = rules["quote.margin"]
    plan = formula_plans(RuleQuote)[r["id"]]
    before = dict(
        revenue=Decimal(9),
        material_cost=Decimal(3),
        labour_cost=Decimal(1),
        margin=Decimal(5),
    )
    patch = dict(revenue=Decimal(10))

    def record(name, prior, changes, expected, op="update"):
        return case(name, {}, {}, operation=op), (prior, changes, expected)

    good = record("good", before, patch, {"margin": Decimal(6)})
    cases, disagreements = pure_cases(
        r,
        [
            good,
            record("old", dict(before, margin=0), patch, {"margin": 6}),
            record("noop", before, {"revenue": 9}, {"margin": 5}),
            record("missing", {}, {}, {}),
        ],
        plan,
        plan.inputs,
        False,
    )
    assert [e["id"] for e, _, _ in cases] == ["good"] and disagreements == ["old"]
    assert pure_cases(r, [good], plan, set(), False) == ([], [])
    ceiling = rules["quote.discount-ceiling"]
    exc = record("accepted", {}, {"discount_pct": Decimal(25)}, {}, "create")
    refused = record("wrong", {}, {"discount_pct": Decimal(26)}, {}, "create")
    missing = record("missing", {}, {}, {}, "create")
    cases, disagreements = pure_cases(
        ceiling, [exc, refused, missing, good], None, {"discount_pct"}, False
    )
    assert [e["id"] for e, _, _ in cases] == ["accepted"] and disagreements == ["wrong"]
    rows = pilot._grade(ceiling, cases, None, [], {}, {"discount_pct"})
    assert rows[0]["confirmed"] == ["accepted"]


def test_rounding_equivalents_and_bounded_formula_search():
    r = records()["quote.margin"]
    plan = formula_plans(RuleQuote)[r["id"]]
    cols = RuleQuote.__table__.columns
    variant = list(edits(r))[1].body
    assert formula_witness(r, variant, plan, cols, set()) == ("unresolved", None)
    with localcontext(prec=1) as app_context:
        app_context.traps[Inexact] = True
        assert formula_witness(r, variant, plan, cols, plan.inputs)[0] == "survived"
    assert formula_witness(r, r["body"], plan, cols, plan.inputs) == (
        "unresolved",
        None,
    )
    formula = {"op": "col", "name": "revenue"}
    body = dict(
        target="margin",
        formula=dict(op="round", arg=formula, places=2, mode="half_even"),
    )
    rule = {**r, "body": body}
    rows = pilot._grade(rule, [], plan, [], cols, set())
    assert [x["state"] for x in rows] == ["unresolved", "equivalent"]
    from terp.cli.rule_mutation_evidence import result

    assert result(
        rule, list(edits(rule))[0].body, {"revenue": Decimal("3.45")}
    ) == Decimal("3.4")
    product = dict(op="*", left=formula, right={"op": "col", "name": "material_cost"})
    multiplied = {**r, "body": dict(target="margin", formula=product)}
    assert normal_form(multiplied, multiplied["body"]) != normal_form(
        multiplied, next(edits(multiplied)).body
    )
    assert (
        result(
            multiplied,
            multiplied["body"],
            dict(revenue=Decimal(2), material_cost=Decimal(3)),
        )
        == 6
    )


def test_moves_are_graded_against_update_examples_in_memory():
    flow = records()["quote.simple-flow"]
    body = {
        **flow["body"],
        "moves": [
            {"from": "draft", "to": "sent", "permission": "q.send"},
            {"from": "sent", "to": "closed"},
        ],
    }
    rule = {**flow, "body": body}

    def move(name, start, end, reason=None, grants=(), values=None, op="update"):
        expected = (
            {"outcome": "accepted"}
            if reason is None
            else {"outcome": "refused", "reason": reason}
        )
        example = dict(
            id=name,
            ruleId=rule["id"],
            operation=op,
            grants=list(grants),
            status="confirmed",
            expected=expected,
        )
        written = {"status": end} if values is None else values
        return example, ({"status": start}, {"status": end}, written)

    sent = move("sent", "draft", "sent", grants=["q.send"])
    unsent = move("unsent", "draft", "sent", "permission_denied")
    closed = move("closed", "sent", "closed")
    reopened = move("reopened", "closed", "draft", "conflict")
    checked = [
        sent,
        unsent,
        closed,
        reopened,
        # A role floor can refuse a writer who holds the grant: no oracle here.
        move("floor", "draft", "sent", "permission_denied", grants=["q.send"]),
        # The declaration accepts this step, so the example disagrees with it.
        move("wrong", "sent", "closed", "conflict"),
        # No permission guards this step, so no role floor can explain a refusal.
        move("unguarded", "sent", "closed", "permission_denied"),
        move("written-elsewhere", "sent", "closed", values={"status": "draft"}),
        move("validation", "sent", "closed", "validation_failed"),
        move("self", "sent", "sent"),
        move("blank", "sent", "  ", "conflict"),
        move("unknown-start", None, "sent"),
        move("create", "draft", "sent", op="create"),
    ]
    cases, disagreements = pure_cases(rule, checked, None, {"status"}, False)
    assert [e["id"] for e, _, _ in cases] == ["sent", "unsent", "closed", "reopened"]
    assert disagreements == ["wrong", "unguarded"]
    assert pure_cases(rule, checked, None, set(), False) == ([], [])
    rows = {r["edit"]: r for r in pilot._grade(rule, cases, None, [], {}, {"status"})}
    assert {name: r["state"] for name, r in rows.items()} == {
        "moves.0.remove": "detected",
        "moves.0.drop-grant": "detected",
        "moves.1.remove": "detected",
        "moves.add": "detected",
    }
    assert rows["moves.0.remove"]["confirmed"] == ["sent", "unsent"]
    assert rows["moves.0.drop-grant"]["confirmed"] == ["unsent"]
    assert rows["moves.1.remove"]["confirmed"] == ["closed"]
    assert rows["moves.add"]["confirmed"] == ["reopened"]
    # Without the refused example, nothing tells a dropped grant apart: it stays
    # an operation question, phrased for the owner.
    rows = pilot._grade(rule, cases[:1], None, [], {}, {"status"})
    (dropped,) = [r for r in rows if r["edit"] == "moves.0.drop-grant"]
    assert dropped["state"] == "operation_required"
    assert dropped["review"]["grants"] == []


def test_measure_settles_a_move_an_example_answers(tmp_path, monkeypatch):
    def move(name, start, end, reason=None):
        expected = (
            {"outcome": "accepted"}
            if reason is None
            else {"outcome": "refused", "reason": reason}
        )
        return dict(
            id=name,
            ruleId="quote.simple-flow",
            operation="update",
            before={"status": start},
            changes={"status": end},
            grants=[],
            status="proposed",
            expected=expected,
        )

    examples = [move("close", "draft", "closed")]
    monkeypatch.setattr(pilot, "read_examples", lambda *a: examples)
    (report,) = pilot.measure(tmp_path, ["quote.simple-flow"])["rules"]
    assert report["pureExamples"] == ["close"]
    states = {r["edit"]: r["state"] for r in report["mutations"]}
    assert states == {"moves.0.remove": "detected", "moves.add": "operation_required"}
    examples.append(move("reopen", "closed", "draft", "conflict"))
    report = pilot.measure(tmp_path, ["quote.simple-flow"])
    assert report["counts"] == {"detected": 2}
    assert report["rules"][0]["mutations"][1]["proposed"] == ["reopen"]
