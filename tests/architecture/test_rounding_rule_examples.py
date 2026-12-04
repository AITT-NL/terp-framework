"""Credit a rounding example when changing that site affects the saved result."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import Numeric

from terp.core import Derived, col

from .test_declared_calculations import _map
from .test_formula_rule_examples import case, report
from .test_rule_examples import approvals
from .test_rules_surface_review import cli

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/rounding"


def coverage(expr, cases, *, places=2, **columns):
    rule = Derived("amounts.net", "net", expr, says="Calculate the net amount.")
    model = _map([rule], net=Numeric(5, places), **columns)
    doc = report(model, [dict(c, ruleId=rule.id) for c in cases])
    criteria = {
        (r["path"], r["comparedMode"]): r["confirmed"]
        for r in doc["formulas"]
        if r["criterion"] == "rounding_boundary"
    }
    return criteria, doc["formula_disagreements"]


def test_the_guide_fixture_can_be_inspected_confirmed_and_compared(tmp_path):
    shutil.copytree(
        FIXTURE,
        tmp_path,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    examples = json.loads((tmp_path / "rules-examples.json").read_text())["examples"]
    inspected = json.loads(cli(tmp_path, "inspect", "schema", "--format", "json"))
    assert {e["id"]: e["status"] for e in inspected["rule_examples"]} == {
        e["id"]: "proposed" for e in examples
    }

    def verify():
        result = json.loads(
            cli(tmp_path, "verify", "--only", "rule-examples", "--format", "json")
        )
        assert result["ok"]
        return result["checks"][0]

    check = verify()
    assert check["examples_state"] == "gaps"

    def nearest(check):
        return [r for r in check["formulas"] if r["criterion"] == "rounding_boundary"]

    def directed(check):
        return [
            r
            for r in check["formulas"]
            if r["criterion"] == "directed_rounding_boundary"
        ]

    up, down = nearest(check)
    assert len(directed(check)) == 4
    for row in directed(check):
        assert (row["confirmed"], row["proposed"]) == (
            [],
            [f"amounts.{row['sign']}-{row['side']}"],
        )
    assert up["places"] == down["places"] == 2
    assert (up["mode"], up["comparedMode"], up["confirmed"], up["proposed"]) == (
        "half_even",
        "half_up",
        [],
        ["amounts.negative-even-tie", "amounts.positive-even-tie"],
    )
    assert (down["comparedMode"], down["proposed"]) == (
        "half_down",
        ["amounts.negative-odd-tie", "amounts.positive-odd-tie"],
    )
    approvals(tmp_path, examples)
    check = verify()
    assert check["examples_state"] == "covered"
    assert nearest(check)[0]["confirmed"] == up["proposed"]
    assert all(
        r["confirmed"] == [f"amounts.{r['sign']}-{r['side']}"] for r in directed(check)
    )
    model = tmp_path / "rounding_app/modules/amounts/models.py"
    model.write_text(model.read_text().replace('mode="half_even"', 'mode="half_up"'))
    check = verify()
    assert check["examples_state"] == "disagreements"
    assert [i["exampleId"] for i in check["formula_disagreements"]] == up["proposed"]
    assert nearest(check)[0]["confirmed"] == []
    model.write_text(model.read_text().replace('mode="ceiling"', 'mode="down"'))
    check = verify()
    assert {i["exampleId"] for i in check["formula_disagreements"]} == {
        *up["proposed"],
        "amounts.positive-above",
        "amounts.positive-below",
    }
    assert {r["sign"] for r in directed(check) if r["confirmed"]} == {"negative"}


def test_signed_examples_match_the_values_persisted_by_the_service(terp_db_url):
    # The fixture and its ORM registry live in a separate consumer process.
    script = """
import json, os
from decimal import Decimal
from pathlib import Path
from sqlmodel import Session, create_engine
from terp.core import BaseSchema, BaseService
from rounding_app.modules.amounts.models import Amount

class CreateAmount(BaseSchema):
    raw: Decimal

class Amounts(BaseService):
    model = Amount

db = create_engine(os.environ["ROUNDING_TEST_DB"])
Amount.__table__.create(db)
for example in json.loads(Path("rules-examples.json").read_text())["examples"]:
    expected = {field: Decimal(value) for field, value in example["expected"]["values"].items()}
    assert expected, example["id"]
    with Session(db) as writer:
        row = Amounts().create(writer, CreateAmount(**example["changes"]))
        assert {field: getattr(row, field) for field in expected} == expected, example["id"]
        key = row.id
    with Session(db) as reader:
        stored = reader.get(Amount, key)
        assert {field: getattr(stored, field) for field in expected} == expected, example["id"]
db.dispose()
"""
    subprocess.run(
        [sys.executable, "-c", script],
        cwd=FIXTURE,
        env=dict(os.environ, ROUNDING_TEST_DB=terp_db_url),
        check=True,
    )


def test_wrong_outcome_near_ties_and_noop_updates_cannot_cover_a_boundary():
    rows, issues = coverage(
        col("raw").rounded(mode="half_up"),
        [
            case("exact", {"raw": "1.2450"}, {"net": "1.25"}),
            case(
                "partial", {"raw": "-1.2450"}, {"net": "-1.25"}, before={"raw": "-1.23"}
            ),
            case("near", {"raw": "1.2451"}, {"net": "1.25"}),
            case("other-parity", {"raw": "1.2550"}, {"net": "1.26"}),
            case(
                "tie-only-in-old",
                {"raw": "1.2400"},
                {"net": "1.24"},
                before={"raw": "1.2450"},
            ),
            case(
                "unchanged", {"raw": "1.2450"}, {"net": "1.25"}, before={"raw": "1.245"}
            ),
            case("bad", {"raw": "1.2450"}, {"net": "1.24"}),
            case("unasserted", {"raw": "1.2450"}, {}),
            case("rounded-by-driver", {"raw": "1.24501"}, {"net": "1.25"}),
        ],
        raw=Numeric(8, 4),
    )
    assert rows == {("formula", "half_even"): ["exact", "partial"]}
    assert [i["exampleId"] for i in issues] == ["bad"]


def test_nested_rounds_are_credited_only_at_the_path_that_changes_the_final_result():
    raw = col("gross").rounded(mode="half_even")
    expr = (raw - col("fee")).rounded(mode="half_even")
    result, _ = coverage(
        expr,
        [
            case("visible", {"gross": "1.245", "fee": "-0.005"}, {"net": "1.24"}),
            case("masked", {"gross": "1.245", "fee": "0.005"}, {"net": "1.24"}),
        ],
        gross=Numeric(8, 3),
        fee=Numeric(8, 3),
    )
    assert result == {
        ("formula", "half_up"): ["visible"],
        ("formula", "half_down"): ["masked"],
        ("formula.arg.left", "half_up"): ["visible"],
        ("formula.arg.left", "half_down"): [],
    }
    result, _ = coverage(
        raw - raw,
        [case("reused", {"gross": "1.245"}, {"net": "0"})],
        gross=Numeric(8, 3),
    )
    assert (
        result["formula.left", "half_up"]
        == result["formula.right", "half_up"]
        == ["reused"]
    )


@pytest.mark.parametrize(
    ("expr", "scale"),
    [
        (col("gross"), 2),
        (col("gross") - col("gross"), 3),
        (col("gross").rounded(mode="up"), 3),
        (
            col("gross") - (col("coarse") - col("gross")),
            3,
        ),  # Two thousandths can never make a half cent.
    ],
)
def test_unreachable_midpoints_do_not_generate_owner_requests(expr, scale):
    result, _ = coverage(
        expr.rounded(mode="half_even"),
        [],
        gross=Numeric(8, scale),
        coarse=Numeric(8, 2),
    )
    assert result == {}


def test_chained_rounds_respect_the_precision_of_the_actual_upstream_calculation():
    model = _map(
        [
            Derived(
                "amounts.copy",
                "copied",
                col("cents").rounded(mode="down"),
                says="Copy the cents.",
            ),
            Derived(
                "amounts.fine",
                "fine",
                col("raw").rounded(mode="up"),
                says="Round to tenths.",
            ),
            Derived(
                "amounts.exact",
                "exact",
                col("copied").rounded(mode="half_even"),
                says="Keep cents.",
            ),
            Derived(
                "amounts.whole",
                "whole",
                col("fine").rounded(mode="half_down"),
                says="Round to whole units.",
            ),
        ],
        cents=Numeric(8, 2),
        copied=Numeric(8, 3),
        raw=Numeric(8, 3),
        fine=Numeric(5, 1),
        exact=Numeric(8, 2),
        whole=Numeric(5, 0),
    )
    doc = report(
        model,
        [
            dict(
                case("upstream", {"raw": "1.401"}, {"whole": "1"}),
                ruleId="amounts.whole",
            )
        ],
    )
    (row,) = [r for r in doc["formulas"] if r["criterion"] == "rounding_boundary"]
    assert (
        row["ruleId"],
        row["places"],
        row["mode"],
        row["comparedMode"],
        row["confirmed"],
    ) == ("amounts.whole", 0, "half_down", "half_even", ["upstream"])


def test_the_recorded_acceptance_can_distinguish_a_round_that_would_overflow():
    rows, issues = coverage(
        col("raw").rounded(mode="half_down"),
        [case("carry", {"raw": "999.995"}, {"net": "999.99"})],
        raw=Numeric(8, 3),
    )
    assert not issues and rows == {("formula", "half_even"): ["carry"]}
