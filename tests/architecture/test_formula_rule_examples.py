"""Owner-supplied values exercise the persisted formula and its writable inputs."""

from decimal import Decimal
from typing import ClassVar

from sqlalchemy import Column, Numeric
from sqlalchemy.orm import registry
from sqlmodel import Field

from terp.cli.rule_example_report import render_examples
from terp.cli.rule_examples import _table_coverage
from terp.cli.rule_formula_examples import formula_coverage, formula_plans
from terp.core import BaseTable, Derived, Rules, col
from terp.core.rules import declared_rules

from .quote_rules.quote_app.modules.quotes.models import RuleQuote


def case(name, changes, values, *, before=None, operation=None, accepted=True):
    return dict(
        id=name,
        ruleId="quote.margin",
        operation=operation or ("create" if before is None else "update"),
        **({} if before is None else {"before": before}),
        changes=changes,
        grants=[],
        status="confirmed",
        expected={"outcome": "accepted", "values": values}
        if accepted
        else {"outcome": "refused", "reason": "validation_failed"},
    )


def report(model, cases, **options):
    return _table_coverage(
        [(model.__table__, declared_rules(model))],
        cases,
        formula_plans(model),
        **options,
    )


def test_matching_requires_an_independent_result_and_observable_inputs():
    inputs = dict(revenue="100", material_cost="37.40", labour_cost="22.50")
    old = dict(inputs, margin="40.10")
    at = dict(margin="40.10")
    patch = dict(material_cost="40.10")
    updated = dict(margin="37.40")
    cases = [
        case("full", inputs, at),
        case("full-update", inputs, at, before=dict(revenue="101")),
        case("stale-full-update", inputs, at, before=dict(old, revenue="101")),
        case("patch", patch, updated, before=old),
        case("also-edited-note", dict(patch, note="changed"), updated, before=old),
        case("no-output", inputs, {}),
        case("untested-default", {"revenue": "100"}, {"margin": "100"}),
        case("zero", dict(inputs, labour_cost="-0.00"), {"margin": "62.60"}),
        case("equal", dict(inputs, labour_cost="37.400"), {"margin": "25.20"}),
        case("unvalidated", dict(inputs, revenue="100.001"), at),
        case("spoofed-output", dict(inputs, margin="40.10"), at),
        case("refused", inputs, at, accepted=False),
        case("archive", {}, at, before=old, operation="archive"),
        case("unrelated", {"note": "new"}, at, before=old),
        case("same-price", {"material_cost": "37.400"}, at, before=old),
        case("no-old-margin", patch, updated, before=inputs),
        case(
            "no-old-price",
            patch,
            updated,
            before={k: v for k, v in old.items() if k != "material_cost"},
        ),
        case(
            "missing-labour",
            patch,
            updated,
            before={k: v for k, v in old.items() if k != "labour_cost"},
        ),
        case(
            "two-inputs",
            dict(material_cost="40", labour_cost="20"),
            {"margin": "40"},
            before=old,
        ),
        case("stale-prior", patch, updated, before=dict(old, margin="99")),
        case("same-prior-output", patch, updated, before=dict(old, margin="37.40")),
        case("stale-expected", patch, at, before=old),
        case("wrong-operand", inputs, dict(at, material_cost="40.10")),
        # An edit that leaves every input alone keeps the stored margin, which an earlier
        # formula may have produced (ADR 0230): expecting it is right, recomputing it is not.
        case("kept-history", {"note": "new"}, {"margin": "41"}, before=dict(old, margin="41")),
        case("recomputed-history", {"note": "new"}, at, before=dict(old, margin="41")),
        case("unrecorded-history", {"note": "new"}, {"margin": "41"}, before=inputs),
    ]
    doc = report(RuleQuote, cases)
    all_inputs, partial = doc["formulas"]
    assert all_inputs["confirmed"] == ["full", "full-update"]
    assert partial["confirmed"] == ["patch"]
    assert [(i["exampleId"], i["fields"]) for i in doc["formula_disagreements"]] == [
        ("recomputed-history", ["margin"]),
        ("stale-expected", ["margin"]),
        ("wrong-operand", ["material_cost"]),
    ]
    code, message, result = render_examples(doc, "")
    assert code == 0 and result["examples_state"] == "disagreements"
    only_formula = {k: doc[k] for k in ("formulas", "formula_disagreements")}
    assert render_examples(only_formula, "")[2]["examples_state"] == "disagreements"
    assert "stale-expected (confirmed)" in message
    assert "No confirmed example" in message  # Other rule gaps still appear.


def test_dependent_formulas_use_their_rounded_outputs_and_mapped_column_names():
    class LocalBase(BaseTable, registry=registry()):
        pass

    class Bill(LocalBase, table=True):
        base: Decimal = Field(sa_column=Column("gross", Numeric(7, 3), nullable=False))
        fee: Decimal = Field(max_digits=7, decimal_places=2)
        tax: Decimal = Field(max_digits=7, decimal_places=2)
        rounded: Decimal = Field(max_digits=5, decimal_places=2)
        net: Decimal = Field(max_digits=7, decimal_places=2)
        payable: Decimal = Field(max_digits=7, decimal_places=2)
        rules: ClassVar[Rules] = Rules(
            Derived(
                "bill.round",
                "rounded",
                col("base").rounded(mode="half_even"),
                says="Round the gross to cents.",
            ),
            Derived(
                "bill.net", "net", col("rounded") - col("fee"), says="Subtract the fee."
            ),
            Derived(
                "bill.pay", "payable", col("net") - col("tax"), says="Deduct the tax."
            ),
        )

    inputs = dict(gross="10.005", fee="0.50", tax="1.00")
    old = dict(inputs, rounded="10", net="9.50", payable="8.50")
    cases = [
        case("full", inputs, {"payable": "8.50"}),
        case("partial", {"gross": "12.015"}, {"payable": "10.52"}, before=old),
        case(
            "stale-intermediate",
            {"gross": "12.015"},
            {"payable": "10.52"},
            before=dict(old, net="7"),
        ),
        case(
            "same-rounded-output", {"gross": "10.004"}, {"payable": "8.50"}, before=old
        ),
        case(
            "old-intermediate",
            {"rounded": "10", "net": "9.50", "tax": "1"},
            {"payable": "8.50"},
        ),
        case("round-carry", dict(inputs, gross="999.995"), {"payable": "998.50"}),
        # The rounded gross comes out as stored, so the steps below it keep their outputs.
        case(
            "kept-below-a-recalculated-step",
            {"gross": "10.004"},
            {"payable": "8.40"},
            before=dict(old, payable="8.40"),
        ),
    ]
    doc = report(Bill, [dict(c, ruleId="bill.pay") for c in cases])
    full, partial = [r for r in doc["formulas"] if r["ruleId"] == "bill.pay"]
    assert full["inputs"] == ["fee", "gross", "tax"] and full["confirmed"] == ["full"]
    assert partial["confirmed"] == ["partial"]
    (issue,) = doc["formula_disagreements"]
    assert (issue["exampleId"], issue["reason"], issue["fields"]) == (
        "round-carry",
        "formula_out_of_range",
        ["rounded"],
    )
    assert "exceeds the column range for rounded" in render_examples(doc, "")[1]
    direct = next(r for r in declared_rules(Bill) if r["id"] == "bill.round")
    assert formula_coverage(direct, formula_plans(Bill)["bill.round"], [], set()) == (
        [],
        [],
    )
