"""Invariant examples replay the formulas that produce their condition inputs."""

import json
import shutil
from pathlib import Path

from sqlalchemy import Column, DateTime, Numeric, String, Table
from sqlalchemy.orm import registry

from terp.core import Derived, Invariant, Rules, col
from terp.core.rules import example_content_hash

from .quote_rules.quote_app.modules.quotes.models import RuleQuote
from .test_declared_calculations import _map
from .test_formula_rule_examples import case, report
from .test_rule_examples import approvals, write
from .test_rules_surface_review import cli


def test_margin_requires_writable_evidence_and_an_actual_changed_condition_input():
    inputs = dict(revenue="100.00", material_cost="37.40", labour_cost="62.60")
    old = dict(inputs, margin="0.00")
    loss = {"labour_cost": "62.61"}
    rows = [
        case("at-zero", inputs, {"margin": "0.00"}),
        case("one-cent-loss", loss, {}, before=old, accepted=False),
        case("old-result-omitted", loss, {}, before=inputs, accepted=False),
        case("made-up-output", dict(inputs, margin="0"), {"margin": "0"}),
        case("contradictory-output", inputs, {"margin": "0.01"}),
        case("contradictory-operand", inputs, {"revenue": "99.99"}),
        case("not-the-boundary", dict(inputs, labour_cost="62.62"), {}, accepted=False),
        case("wrong-outcome", inputs, {}, accepted=False),
        case("missing-cost", {"revenue": "0"}, {}),
        case("old-output-only", loss, {}, before={"margin": "0"}, accepted=False),
        case(
            "bad-prior-output", loss, {}, before=dict(old, margin="1"), accepted=False
        ),
        case("unrelated", {"note": "new"}, {}, before=dict(old, note="old")),
        case(
            "cancelled-edits", dict(revenue="101", labour_cost="63.60"), {}, before=old
        ),
        case("unrepresentable-cost", dict(inputs, labour_cost="62.601"), {}),
    ]
    doc = report(RuleQuote, [dict(r, ruleId="quote.nonnegative-margin") for r in rows])
    limits = [r for r in doc["boundaries"] if r["ruleId"] == "quote.nonnegative-margin"]
    assert [(r["value"], r["confirmed"]) for r in limits] == [
        ("0.00", ["at-zero"]),
        ("-0.01", ["one-cent-loss", "old-result-omitted"]),
    ]
    assert all(r["calculatedInputs"] == {"margin": sorted(inputs)} for r in limits)


def test_multiple_dependencies_rounding_and_predicate_guards():
    rounded = Derived(
        "bill.round",
        "rounded",
        col("gross").rounded(mode="half_even"),
        says="Use rounded gross.",
    )
    net = Derived(
        "bill.net", "net", col("rounded") - col("fee"), says="Deduct the fee."
    )
    cash = Derived(
        "bill.cash", "cash", col("rounded") - col("rebate"), says="Deduct the rebate."
    )
    rule = Invariant(
        "bill.check",
        ((col("net") >= 0) | col("stage").equals("waived")) & (col("cash") >= 0),
        says="Cover both costs unless the fee is waived.",
    )
    model = _map(
        [rule, net, cash, rounded],
        gross=Numeric(7, 3),
        rounded=Numeric(4, 2),
        net=Numeric(5, 2),
        cash=Numeric(5, 2),
        fee=Numeric(5, 2),
        rebate=Numeric(5, 2),
        stage=String(20),
    )
    base = dict(gross="1.005", fee="1.00", rebate="0.50", stage="open")
    loss = dict(base, fee="1.01")
    examples = [
        case("zero", base, {"rounded": "1.00", "net": "0", "cash": "0.50"}),
        case("loss", loss, {}, accepted=False),
        case("mask", dict(loss, stage="waived"), {}),
        case("same-rounded-output", {"gross": "1.004"}, {}, before=base),
        case(
            "change-guard",
            {"stage": "open"},
            {},
            before=dict(loss, stage="waived"),
            accepted=False,
        ),
        case(
            "prior-gross-unknown",
            {"gross": "1.005", "stage": "open"},
            {},
            before={"fee": "1.01", "rebate": "0.50", "stage": "waived"},
            accepted=False,
        ),
        case(
            "unproven-change",
            {"gross": "1.005"},
            {},
            before={"net": "0.50", "fee": "1.01", "rebate": "0.50", "stage": "open"},
            accepted=False,
        ),
        case(
            "stale-intermediate",
            {"fee": "1.01"},
            {},
            before=dict(base, rounded="0.99"),
            accepted=False,
        ),
        case("wrong-intermediate", base, {"rounded": "1.01"}),
        case(
            "missing-other-input", {k: v for k, v in base.items() if k != "rebate"}, {}
        ),
        case("overflow", dict(base, gross="99.995"), {}, accepted=False),
        case(
            "stale-other-guard",
            {"fee": "1.01"},
            {},
            before=dict(base, cash="9.00"),
            accepted=False,
        ),
    ]
    doc = report(model, [dict(e, ruleId=rule.id) for e in examples])
    rows = [r for r in doc["boundaries"] if r["field"] == "net"]
    assert [r["confirmed"] for r in rows] == [
        ["zero"],
        ["loss", "change-guard", "prior-gross-unknown"],
    ]
    assert rows[0]["calculatedInputs"] == {
        "net": ["fee", "gross"],
        "cash": ["gross", "rebate"],
    }
    assert doc["text_comparisons"][0]["confirmed"] == ["mask"]


def test_read_only_formula_operands_do_not_request_writable_examples():
    reg = registry()
    table = Table(
        "price",
        reg.metadata,
        Column("serial", Numeric(5, 2), primary_key=True),
        Column("net", Numeric(5, 2), nullable=False),
    )

    class Price:
        rules = Rules(
            Derived("price.copy", "net", col("serial"), says="Copy the serial amount."),
            Invariant(
                "price.floor", col("net") >= 0, says="Require a nonnegative amount."
            ),
        )

    reg.map_imperatively(Price, table)
    doc = report(Price, [])
    assert doc["boundaries"] == doc["formulas"] == []


def test_archive_recomputes_the_amount_used_by_its_other_clause():
    rule = Invariant(
        "sample.archive",
        col("deleted_at").is_null() | (col("net") >= 0),
        says="Only archive covered amounts.",
    )
    model = _map(
        [rule, Derived("sample.copy", "net", col("amount"), says="Copy the amount.")],
        amount=Numeric(5, 2),
        net=Numeric(5, 2),
        deleted_at=DateTime(),
    )

    def archive(name, before, accepted):
        return dict(
            case(name, {}, {}, before=before, operation="archive", accepted=accepted),
            ruleId=rule.id,
        )

    doc = report(
        model,
        [
            archive("zero", {"amount": "0.00"}, True),
            archive("loss", {"amount": "-0.01"}, False),
            archive("no-operand", {"net": "-0.01"}, False),
            archive("stale", {"net": "0.00", "amount": "-0.01"}, False),
            archive(
                "already-archived",
                {"amount": "-0.01", "deleted_at": "2026-01-15T12:00:00Z"},
                False,
            ),
        ],
        soft_delete_tables=[model.__table__],
    )
    assert [r["confirmed"] for r in doc["boundaries"]] == [["zero"], ["loss"]]


def test_worked_examples_are_inspectable_and_confirmed_by_exact_revision(tmp_path):
    fixture = Path(__file__).parent / "quote_rules"
    shutil.copytree(
        fixture,
        tmp_path,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    examples = json.loads((tmp_path / "rules-examples.json").read_text())["examples"]
    inspected = json.loads(cli(tmp_path, "inspect", "schema", "--format", "json"))
    assert {e["id"]: e["status"] for e in inspected["rule_examples"]} == {
        e["id"]: "proposed" for e in examples
    }

    def limits():
        doc = json.loads(
            cli(tmp_path, "verify", "--only", "rule-examples", "--format", "json")
        )
        assert doc["ok"]
        return [
            r
            for r in doc["checks"][0]["boundaries"]
            if r["ruleId"] == "quote.nonnegative-margin"
        ]

    first = limits()
    assert [r["proposed"] for r in first] == [
        ["quote.break-even"],
        ["quote.one-cent-loss"],
    ]
    assert [r["confirmed"] for r in first] == [[], []]
    approvals(tmp_path, examples)
    assert [r["confirmed"] for r in limits()] == [r["proposed"] for r in first]
    edit = next(e for e in examples if e["id"] == "quote.one-cent-loss")
    edit["changes"]["labour_cost"] = "62.62"
    edit["contentHash"] = example_content_hash(edit)
    write(tmp_path, examples)
    at, below = limits()
    assert at["confirmed"] == ["quote.break-even"]
    assert below["confirmed"] == below["proposed"] == []


def test_compound_history_uses_the_replayed_formula_to_establish_a_violation():
    model = _map(
        [
            Derived(
                "bill.net", "net", col("price") - col("cost"), says="Subtract cost."
            ),
            Invariant(
                "bill.check",
                (col("net") >= 0) | col("stage").equals("waived"),
                says="Cover the costs unless waived.",
            ),
        ],
        price=Numeric(5, 2),
        cost=Numeric(5, 2),
        net=Numeric(5, 2),
        stage=String(20),
        note=String(20),
    )
    old = dict(price="10", cost="11", stage="open", note="old")

    def history(cases):
        return report(model, [dict(c, ruleId="bill.check") for c in cases])[
            "historical_edits"
        ]

    assert history([]) == []
    (gap,) = history([case("loss", old, {}, accepted=False)])
    assert not gap["confirmed"]
    (covered,) = history(
        [
            case("edit", {"note": "new"}, {}, before=dict(old, net="-1")),
            case("unobserved-prior", {"note": "new"}, {}, before=old),
            case("unsound", {"note": "new"}, {}, before=dict(old, net="2")),
        ]
    )
    assert covered["confirmed"] == ["edit"]
