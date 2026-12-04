"""Directed round examples use the sign and precision of the individual operand."""

import pytest
from sqlalchemy import Numeric

from terp.core import Derived, col

from .test_declared_calculations import _map
from .test_formula_rule_examples import case, report


def directed(model, cases):
    doc = report(model, [dict(c, ruleId="amounts.net") for c in cases])
    rows = {
        (r["path"], r["sign"], r["side"]): r
        for r in doc["formulas"]
        if r["criterion"] == "directed_rounding_boundary"
        and r["ruleId"] == "amounts.net"
    }
    return rows, doc["formula_disagreements"]


def model_for(expr, *, places=2, **columns):
    rule = Derived("amounts.net", "net", expr, says="Calculate the net amount.")
    return _map([rule], net=Numeric(5, places), **columns)


@pytest.mark.parametrize(
    ("mode", "other", "expected"),
    [
        ("up", "down", ["1.24", "1.25", "-1.25", "-1.24"]),
        ("down", "up", ["1.23", "1.24", "-1.24", "-1.23"]),
        ("ceiling", "floor", ["1.24", "1.25", "-1.24", "-1.23"]),
        ("floor", "ceiling", ["1.23", "1.24", "-1.25", "-1.24"]),
    ],
)
def test_four_distinct_neighbours(mode, other, expected):
    model = model_for(col("raw").rounded(mode=mode), raw=Numeric(8, 3))
    points = [
        ("positive", "below", "1.239"),
        ("positive", "above", "1.241"),
        ("negative", "below", "-1.241"),
        ("negative", "above", "-1.239"),
    ]
    rows, issues = directed(
        model,
        [
            case(f"{sign}-{side}", {"raw": raw}, {"net": amount})
            for (sign, side, raw), amount in zip(points, expected, strict=True)
        ],
    )
    assert not issues and len(rows) == 4
    for (_, sign, side), row in rows.items():
        assert (
            row["mode"],
            row["comparedMode"],
            row["places"],
            row["stepsPerUnit"],
        ) == (mode, other, 2, 10)
        assert row["confirmed"] == [f"{sign}-{side}"]


def test_exact_interior_tie_noop_and_incorrect_examples_do_not_fill_a_gap():
    model = model_for(col("raw").rounded(mode="up"), raw=Numeric(8, 3))
    rows, issues = directed(
        model,
        [
            case("cent", {"raw": "1.240"}, {"net": "1.24"}),
            case("interior", {"raw": "-1.242"}, {"net": "-1.25"}),
            case("tie", {"raw": "1.245"}, {"net": "1.25"}),
            case(
                "unchanged", {"raw": "1.241"}, {"net": "1.25"}, before={"raw": "1.241"}
            ),
            case("incorrect", {"raw": "1.241"}, {"net": "1.24"}),
            case("wrong-scale", {"raw": "1.2401"}, {"net": "1.25"}),
            case("zero", {"raw": "-0.000"}, {"net": "0.00"}),
            case("near-zero", {"raw": "-0.001"}, {"net": "-0.01"}),
            case("changed", {"raw": "1.241"}, {"net": "1.25"}, before={"raw": "1.240"}),
        ],
    )
    assert [i["exampleId"] for i in issues] == ["incorrect"]
    assert {key: r["confirmed"] for key, r in rows.items() if r["confirmed"]} == {
        ("formula", "positive", "above"): ["changed"],
        ("formula", "negative", "below"): ["near-zero"],
    }


def test_only_the_nested_site_whose_change_reaches_the_final_amount_gets_credit():
    expr = (col("raw").rounded(mode="floor") - col("fee")).rounded(mode="half_even")
    model = model_for(expr, raw=Numeric(8, 3), fee=Numeric(8, 3))
    rows, issues = directed(
        model,
        [
            case("visible", {"raw": "-1.239", "fee": "-2.245"}, {"net": "1.00"}),
            case("masked", {"raw": "-1.239", "fee": "-2.255"}, {"net": "1.02"}),
        ],
    )
    assert not issues
    assert {key: r["confirmed"] for key, r in rows.items() if r["confirmed"]} == {
        ("formula.arg.left", "negative", "above"): ["visible"]
    }


def test_repeated_inputs_change_the_smallest_reachable_fraction():
    doubled = col("raw") - (col("whole") - col("raw"))
    model = model_for(
        doubled.rounded(mode="ceiling"), raw=Numeric(6, 3), whole=Numeric(5, 0)
    )
    rows, issues = directed(
        model,
        [
            case("one-step", {"raw": "0.621", "whole": "0"}, {"net": "1.25"}),
            case("two-steps", {"raw": "0.622", "whole": "0"}, {"net": "1.25"}),
        ],
    )
    assert not issues and {r["stepsPerUnit"] for r in rows.values()} == {5}
    assert rows["formula", "positive", "above"]["confirmed"] == ["one-step"]


def test_half_unit_grid_requests_only_one_midpoint_per_sign():
    expr = col("raw")
    for _ in range(4):
        expr = expr - (col("whole") - col("raw"))
    model = model_for(
        expr.rounded(mode="down"), places=0, raw=Numeric(4, 1), whole=Numeric(4, 0)
    )
    rows, issues = directed(
        model,
        [
            case("pos", {"raw": "0.3", "whole": "0"}, {"net": "1"}),
            case("neg", {"raw": "-0.1", "whole": "0"}, {"net": "0"}),
            case("exact", {"raw": "0.2", "whole": "0"}, {"net": "1"}),
        ],
    )
    assert not issues
    assert {key: r["confirmed"] for key, r in rows.items()} == {
        ("formula", "positive", "midpoint"): ["pos"],
        ("formula", "negative", "midpoint"): ["neg"],
    }


def test_chained_round_uses_recomputed_operand_and_its_actual_grid():
    model = _map(
        [
            Derived(
                "amounts.tenths",
                "tenths",
                col("raw").rounded(mode="down"),
                says="Keep tenths.",
            ),
            Derived(
                "amounts.net",
                "net",
                col("tenths").rounded(mode="up"),
                says="Round to whole units.",
            ),
        ],
        raw=Numeric(6, 3),
        tenths=Numeric(5, 1),
        net=Numeric(5, 0),
    )
    rows, issues = directed(
        model,
        [
            case("one-tenth", {"raw": "1.199"}, {"net": "2"}),
            case("exact-unit", {"raw": "-1.001"}, {"net": "-1"}),
        ],
    )
    assert not issues
    assert {r["stepsPerUnit"] for r in rows.values()} == {10}
    assert rows["formula", "positive", "above"]["confirmed"] == ["one-tenth"]


@pytest.mark.parametrize("expr", [col("raw") - col("raw"), col("cents")])
def test_always_exact_operands_skip_directed_boundaries(expr):
    model = model_for(
        expr.rounded(mode="ceiling"), raw=Numeric(6, 3), cents=Numeric(6, 2)
    )
    assert directed(model, []) == ({}, [])
