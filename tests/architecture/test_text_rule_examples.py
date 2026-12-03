"""Credit exact text comparisons only where that occurrence decides the invariant."""

from decimal import Decimal

import pytest

from terp.core import col

from .test_null_rule_examples import case, coverage


def text_coverage(condition, cases, **options):
    return coverage(condition, cases, section="text_comparisons", **options)


@pytest.mark.parametrize(
    ("condition", "operator", "path", "accept_equal"),
    [
        (col("stage").equals("résumé"), "==", "condition", True),
        (col("stage").not_equals("résumé"), "!=", "condition", False),
        (~col("stage").not_equals("résumé"), "!=", "condition.arg", True),
        (~col("stage").equals("résumé"), "==", "condition.arg", False),
    ],
)
def test_equal_and_different_are_sides_of_the_literal_even_under_negation(
    condition, operator, path, accept_equal
):
    refusal = "validation_failed"
    equal_reason = None if accept_equal else refusal
    other_reason = refusal if accept_equal else None
    examples = [
        case("trim-request", {"stage": " résumé "}, refuse=equal_reason),
        case("case-sensitive", {"stage": "RÉSUMÉ"}, refuse=other_reason),
        case(
            "decomposed-unicode", {"stage": "re\u0301sume\u0301"}, refuse=other_reason
        ),
        case("blank", {"stage": ""}, refuse=other_reason),
        case(
            "inconsistent",
            {"stage": "résumé"},
            refuse=equal_reason,
            values={"stage": "other"},
        ),
        case("wrong-outcome", {"stage": "résumé"}, refuse=other_reason),
        case("wrong-reason", {"stage": "résumé"}, refuse="conflict"),
        case("omitted", {}, refuse=other_reason),
        case("null", {"stage": None}, refuse=other_reason),
        case("too-long", {"stage": "a" * 21}, refuse=other_reason),
        case(
            "unchanged",
            {"stage": " résumé "},
            before={"stage": "résumé"},
            refuse=equal_reason,
        ),
        case("no-prior", {"stage": "résumé"}, before={}, refuse=equal_reason),
        case(
            "changed",
            {"stage": "résumé"},
            before={"stage": " résumé "},
            refuse=equal_reason,
        ),
    ]
    equal, different = text_coverage(condition, examples)
    for row in (equal, different):
        assert (row["field"], row["literal"], row["operator"], row["path"]) == (
            "stage",
            "résumé",
            operator,
            path,
        )
    assert (equal["state"], equal.get("reason"), equal["confirmed"]) == (
        "equal",
        equal_reason,
        ["trim-request", "changed"],
    )
    assert (different["state"], different.get("reason"), different["confirmed"]) == (
        "different",
        other_reason,
        ["case-sensitive", "decomposed-unicode", "blank"],
    )


def test_stored_text_is_preserved_and_nested_siblings_must_leave_the_comparison_decisive():
    condition = ~(
        (col("stage").not_equals("draft") & ~col("why").is_null())
        | (col("amount") >= Decimal("2.50"))
    )
    cases = [
        case("equal", {"stage": "draft", "why": "reason", "amount": "2.49"}),
        case(
            "stored-spaces",
            {"why": "reason"},
            before={"stage": " draft ", "why": None, "amount": "2.49"},
            refuse="validation_failed",
        ),
        case("inner-mask", {"stage": "other", "why": None, "amount": "2.49"}),
        case(
            "outer-mask",
            {"stage": "draft", "why": "reason", "amount": "2.50"},
            refuse="validation_failed",
        ),
        case("missing-sibling", {"stage": "draft", "why": "reason"}),
    ]
    equal, different = text_coverage(condition, cases)
    assert equal["path"] == different["path"] == "condition.arg.left.left"
    assert equal["confirmed"] == ["equal"]
    assert different["confirmed"] == ["stored-spaces"]


def test_repeated_text_comparisons_report_each_occurrence():
    condition = col("stage").equals("draft") | col("stage").equals("open")
    examples = [
        case("draft", {"stage": "draft"}),
        case("open", {"stage": "open"}),
        case("other", {"stage": "other"}, refuse="validation_failed"),
    ]
    assert {
        (r["path"], r["state"]): r["confirmed"]
        for r in text_coverage(condition, examples)
    } == {
        ("condition.left", "equal"): ["draft"],
        ("condition.left", "different"): ["other"],
        ("condition.right", "equal"): ["open"],
        ("condition.right", "different"): ["other"],
    }


def test_an_invariant_with_only_decimal_comparisons_has_no_text_criteria():
    amount = col("amount")
    condition = (amount >= Decimal("2.50")) & (amount <= Decimal("3.00"))
    assert text_coverage(condition, [case("inside", {"amount": "2.75"})]) == []
