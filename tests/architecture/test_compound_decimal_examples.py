"""Compound decimal limits need examples at the exact decisive boundary."""

import json
import shutil
from decimal import Decimal, localcontext
from pathlib import Path

import pytest

from terp.core import (
    col,
)
from terp.core.rules import example_content_hash

from .test_null_rule_examples import case, coverage
from .test_rule_examples import approvals, write
from .test_rules_surface_review import cli


FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/expense"
REFUSED = "validation_failed"


def test_repeated_decimal_leaves_require_their_own_exact_boundary():
    amount = col("amount")
    condition = (amount >= Decimal("-1")) & (amount <= Decimal("25"))
    cases = [
        case("at-floor", {"amount": "-1.00"}),
        case("below", {"amount": "-1.01"}, refuse=REFUSED),
        case("at-ceiling", {"amount": "25.000"}),
        case("above", {"amount": "25.01"}, refuse=REFUSED),
        case("interior", {"amount": "2.50"}),
        case("far-below", {"amount": "-1.02"}, refuse=REFUSED),
        case("far-above", {"amount": "26.00"}, refuse=REFUSED),
    ]
    rows = coverage(condition, cases, section="boundaries")
    assert [
        (
            r["path"],
            r["operator"],
            r["limit"],
            r["value"],
            r["expected"],
            r["confirmed"],
        )
        for r in rows
    ] == [
        ("condition.left", ">=", "-1.00", "-1.00", "accepted", ["at-floor"]),
        ("condition.left", ">=", "-1.00", "-1.01", "refused", ["below"]),
        ("condition.right", "<=", "25.00", "25.00", "accepted", ["at-ceiling"]),
        ("condition.right", "<=", "25.00", "25.01", "refused", ["above"]),
    ]


def test_a_negated_limit_uses_the_proposed_row_and_needs_both_siblings_neutral():
    condition = ~(
        ((col("amount") <= 25) | col("stage").equals("exempt")) & col("flag").is_null()
    )
    base = {"stage": "open", "flag": None, "amount": "25.00"}
    beyond = dict(base, amount="25.01")
    cases = [
        case("limit", base, refuse=REFUSED),
        case("update-amount", {"amount": "25.01"}, before=base),
        case("update-guard", {"stage": "open"}, before=dict(beyond, stage="exempt")),
        case("inner-mask", dict(base, stage="exempt"), refuse=REFUSED),
        case("outer-mask", dict(beyond, flag=True)),
        case(
            "stale-guard",
            {"amount": "25.01", "stage": "exempt"},
            before=base,
            refuse=REFUSED,
        ),
        case("unrelated", {"why": "edit"}, before=beyond),
        case("noop", {"amount": "25.010"}, before=beyond),
        case("bad-scale", dict(base, amount="25.001"), refuse=REFUSED),
        case("missing-sibling", {"amount": "25.01", "flag": None}),
        case("wrong-output", beyond, values={"flag": True}),
        case("wrong-reason", base, refuse="conflict"),
    ]
    limit, outside = coverage(condition, cases, section="boundaries")
    assert limit["path"] == outside["path"] == "condition.arg.left.left"
    assert (limit["value"], limit["reason"], limit["confirmed"]) == (
        "25.00",
        REFUSED,
        ["limit"],
    )
    assert (outside["value"], outside["expected"], outside["confirmed"]) == (
        "25.01",
        "accepted",
        ["update-amount", "update-guard"],
    )


@pytest.mark.parametrize(
    ("operator", "value", "scale", "targets"),
    [
        ("<=", "9.99", 2, ["9.99"]),
        (">=", "-9.99", 2, ["-9.99"]),
        (">=", "-9", 0, ["-9", "-10"]),
        ("<=", "-0.001", 3, ["-0.001", "0.000"]),
    ],
)
def test_negated_targets_respect_column_limits_and_ignore_ambient_precision(
    operator, value, scale, targets
):
    amount, limit = col("amount"), Decimal(value)
    condition = ~(amount <= limit) if operator == "<=" else ~(amount >= limit)
    cases = [
        case(str(i), {"amount": target}, refuse=REFUSED if i == 0 else None)
        for i, target in enumerate(targets)
    ]
    with localcontext(prec=1):
        rows = coverage(
            condition, cases, section="boundaries", precision=3, scale=scale
        )
    assert [(r["path"], r["value"], r["confirmed"]) for r in rows] == [
        ("condition.arg", target, [str(i)]) for i, target in enumerate(targets)
    ]


def test_inspect_and_verify_report_only_the_examples_that_exercise_the_expense_limit(
    tmp_path,
):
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
    assert [r["proposed"] for r in check["boundaries"]] == [
        ["expenses.at-limit"],
        ["expenses.above-without-receipt"],
    ]
    approvals(tmp_path, examples)
    check = verify()
    assert check["examples_state"] == "covered"
    assert [r["confirmed"] for r in check["boundaries"]] == [
        ["expenses.at-limit"],
        ["expenses.above-without-receipt"],
    ]
    assert check["null_tests"][1]["confirmed"] == ["expenses.above-with-receipt"]
    refused = next(e for e in examples if e["expected"]["outcome"] == "refused")
    refused["changes"]["amount"] = "25.02"
    refused["contentHash"] = example_content_hash(refused)
    write(tmp_path, examples)
    check = verify()
    assert check["examples_state"] == "gaps"
    limit, above = check["boundaries"]
    assert (
        limit["confirmed"] == ["expenses.at-limit"]
        and above["confirmed"] == above["proposed"] == []
    )
