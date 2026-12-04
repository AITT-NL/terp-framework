"""The accepted floor and the first rejected value are independent owner cases."""

import json
from copy import deepcopy
from decimal import localcontext

import pytest

from terp.cli.rule_examples import boundary_coverage
from terp.cli.rules_surface import render_review
from terp.core.rules import example_content_hash, rule_content_hash

from .test_rule_examples import approvals, write
from .test_rules_surface_review import cli, fixture_rules, graph, write_model


def test_quick_verify_shows_exact_floor_and_historical_confirmations(tmp_path):
    write_model(tmp_path, "5", bound="floor")
    with (tmp_path / "app/modules/quotes/models.py").open("a") as out:
        out.write("    note: str = Field(max_length=50)\n")

    def example(name, changes, *, before=None, accepted=True):
        expected = (
            {"outcome": "accepted"}
            if accepted
            else {"outcome": "refused", "reason": "validation_failed"}
        )
        row = dict(
            id="quote." + name,
            ruleId="quote.discount-floor",
            grants=[],
            expected=expected,
            changes=changes,
            operation="create" if before is None else "update",
        )
        if before is not None:
            row["before"] = before
        return dict(row, contentHash=example_content_hash(row))

    at = example("at-floor", {"discount_pct": "5.00"})
    below = example("below-floor", {"discount_pct": "4.99"}, accepted=False)
    historical = example(
        "old-note", {"note": "new"}, before={"note": "old", "discount_pct": "3.00"}
    )
    ordinary = example(
        "current-note", {"note": "new"}, before={"note": "old", "discount_pct": "5.01"}
    )
    invalid = example(
        "below-with-invalid-note",
        {"discount_pct": "4.99", "note": "x" * 51},
        accepted=False,
    )
    rows = [at, below, historical, ordinary, invalid]
    write(tmp_path, rows)

    def check():
        doc = json.loads(
            cli(tmp_path, "verify", "--only", "rule-examples", "--format", "json")
        )
        assert doc["ok"]
        (report,) = doc["checks"]
        return report

    approvals(tmp_path, [at, ordinary, invalid])
    report = check()
    assert report["examples_state"] == "gaps"
    first, adjacent = report["boundaries"]
    assert (first["operator"], first["value"], first["confirmed"]) == (
        ">=",
        "5.00",
        [at["id"]],
    )
    assert (adjacent["value"], adjacent["expected"], adjacent["proposed"]) == (
        "4.99",
        "refused",
        [below["id"]],
    )
    assert "the first value below 5.00" in report["output_tail"]
    assert adjacent["confirmed"] == []
    (history,) = report["historical_edits"]
    assert (
        history["floor"],
        history["operator"],
        history["confirmed"],
        history["proposed"],
    ) == ("5.00", ">=", [], [historical["id"]])
    assert "preserves a stored discount_pct below 5.00" in report["output_tail"]
    wrong_output = example("rewritten-floor", {"discount_pct": "5.00"})
    wrong_output["expected"]["values"] = {"discount_pct": "5.01"}
    wrong_output["contentHash"] = example_content_hash(wrong_output)
    rows.append(wrong_output)
    write(tmp_path, rows)
    approvals(tmp_path, rows)
    report = check()
    assert report["examples_state"] == "covered"
    assert report["boundaries"][0]["confirmed"] == [at["id"]]
    assert report["historical_edits"][0]["confirmed"] == [historical["id"]]
    historical["changes"]["note"] = "revised"
    historical["contentHash"] = example_content_hash(historical)
    write(tmp_path, rows)
    assert check()["historical_edits"][0]["confirmed"] == []


@pytest.mark.parametrize(
    ("precision", "scale", "limit", "values"),
    [
        (5, 2, "-9.99", ["-9.99", "-10.00"]),
        (3, 0, "0", ["0", "-1"]),
        (4, 2, "-99.99", ["-99.99"]),
        (15, 15, "0", ["0.000000000000000", "-0.000000000000001"]),
    ],
)
def test_floor_targets_respect_storage_precision(precision, scale, limit, values):
    rule = fixture_rules()[0]
    rule["columns"]["discount_pct"].update(precision=precision, scale=scale)
    condition = rule["body"]["condition"]
    condition.update(op=">=", right={"op": "decimal", "value": limit})
    with localcontext(prec=1):
        rows = boundary_coverage({rule["id"]: rule}, [])
    assert [row["value"] for row in rows] == values
    assert rows[0]["expected"] == "accepted"
    assert all(row["expected"] == "refused" for row in rows[1:])


def test_owner_diff_identifies_both_ends_of_a_moved_floor(tmp_path):
    old = fixture_rules()[0]
    old["body"]["condition"]["op"] = ">="
    old["contentHash"] = rule_content_hash(old)
    pin = tmp_path / "previous.json"
    pin.write_text(render_review(graph([old]), "surface", None))
    for limit, phrase in [
        ("30", "at or above 25 and below 30 now fails"),
        ("20", "at or above 20 and below 25 now passes"),
    ]:
        new = deepcopy(old)
        new["body"]["condition"]["right"]["value"] = limit
        new["contentHash"] = rule_content_hash(new)
        assert phrase in render_review(graph([new]), "text", str(pin))
    new["body"]["condition"]["op"] = "<="
    new["contentHash"] = rule_content_hash(new)
    report = render_review(graph([new]), "text", str(pin))
    assert "→" in report and "now passes" not in report and "now fails" not in report


def test_owner_diff_prints_small_monetary_limits_in_plain_decimal(tmp_path):
    old = fixture_rules()[0]
    old["columns"]["discount_pct"].update(precision=12, scale=8)
    condition = old["body"]["condition"]
    condition.update(op=">=", right={"op": "decimal", "value": "0.00000001"})
    old["contentHash"] = rule_content_hash(old)
    pin = tmp_path / "previous.json"
    pin.write_text(render_review(graph([old]), "surface", None))
    new = deepcopy(old)
    new["body"]["condition"]["right"]["value"] = "0.00000002"
    new["contentHash"] = rule_content_hash(new)
    report = render_review(graph([new]), "text", str(pin))
    assert "at or above 0.00000001 and below 0.00000002 now fails" in report


def test_floor_on_calculated_column_reports_boundaries_separately_from_an_unrelated_edit(tmp_path):
    models = tmp_path / "app/modules/quotes"
    models.mkdir(parents=True)
    for package in (models, models.parent, models.parent.parent):
        (package / "__init__.py").touch()
    (models / "models.py").write_text("""
from decimal import Decimal
from typing import ClassVar
from sqlmodel import Field
from terp.core import BaseTable, Derived, Invariant, Rules, SoftDeleteMixin, col

class Quote(SoftDeleteMixin, BaseTable, table=True):
    basis: Decimal = Field(max_digits=5, decimal_places=2)
    net: Decimal = Field(max_digits=5, decimal_places=2)
    discount_pct: Decimal = Field(max_digits=5, decimal_places=2)
    note: str = Field(max_length=50)
    rules: ClassVar[Rules] = Rules(
        Derived("quote.net", "net", col("basis"), says="The net value follows the basis."),
        Derived("quote.calculated", "discount_pct", col("net"), says="The net value supplies the discount."),
        Invariant("quote.floor", col("discount_pct") >= 5, says="The discount has a floor of five."),
    )
""")
    examples = []
    before = dict(discount_pct="3.00", note="old", basis="3.00", net="3.00")
    for label, prior, patch in (
        ("note", before, {"note": "new"}),
        ("archived", dict(before, deleted_at="2026-01-15T12:00:00Z"), {"note": "new"}),
        ("reprice", before, {"note": "new", "basis": "4.00"}),
        ("stale", dict(before, discount_pct="2.00"), {"note": "new"}),
        (
            "missing-operand",
            {k: v for k, v in before.items() if k != "basis"},
            {"note": "new"},
        ),
        (
            "missing-stored",
            {k: v for k, v in before.items() if k != "discount_pct"},
            {"note": "new"},
        ),
    ):
        e = dict(
            id=f"quote.{label}",
            ruleId="quote.floor",
            operation="update",
            grants=[],
            before=prior,
            changes=patch,
            expected={"outcome": "accepted"},
        )
        examples.append(dict(e, contentHash=example_content_hash(e)))
    write(tmp_path, examples)
    approvals(tmp_path, examples)
    doc = json.loads(
        cli(tmp_path, "verify", "--only", "rule-examples", "--format", "json")
    )
    (report,) = doc["checks"]
    assert doc["ok"] and report["examples_state"] == "disagreements"
    assert [
        (i["exampleId"], i["conditionDecision"])
        for i in report["invariant_disagreements"]
    ] == [("quote.reprice", "validation_failed")]
    assert {(r["ruleId"], r["criterion"]) for r in report["formulas"]} == {
        ("quote.net", "all_inputs"),
        ("quote.calculated", "all_inputs"),
    }
    assert [
        (r["value"], r["calculatedInputs"], r["confirmed"])
        for r in report["boundaries"]
    ] == [
        ("5.00", {"discount_pct": ["basis"]}, []),
        ("4.99", {"discount_pct": ["basis"]}, []),
    ]
    (history,) = report["historical_edits"]
    assert (history["ruleId"], history["confirmed"]) == ("quote.floor", ["quote.note"])
