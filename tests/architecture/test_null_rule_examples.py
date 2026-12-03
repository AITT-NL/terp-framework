"""Null-test examples use the proposed row seen by the write service."""

from decimal import Decimal

from sqlalchemy import Boolean, Column, DateTime, MetaData, Numeric, String, Table

from terp.cli.rule_examples import _table_coverage
from terp.core import col
from terp.core._rule_invariants import _record, leaves


def coverage(condition, cases, *, soft_delete=False, section="null_tests"):
    table = Table(
        "ticket",
        MetaData(),
        Column("why", String(20)),
        Column("flag", Boolean),
        Column("stage", String(20), nullable=False),
        Column("amount", Numeric(5, 2), nullable=False),
        Column("deleted_at", DateTime(timezone=True)),
    )
    reads = sorted({leaf.field for leaf in leaves(condition)})
    rule = dict(
        id="tickets.check",
        kind="invariant",
        reads=reads,
        body={"condition": _record(condition, table.c)},
        columns={k: {"nullable": table.c[k].nullable} for k in reads},
    )
    return _table_coverage(
        [(table, [rule])], cases, {}, soft_delete_tables=[table] if soft_delete else []
    )[section]


def case(name, changes, *, before=None, archive=False, refuse=None, values=None):
    operation = "archive" if archive else "create" if before is None else "update"
    expected = (
        {"outcome": "accepted"}
        if refuse is None
        else {"outcome": "refused", "reason": refuse}
    )
    if values is not None:
        expected["values"] = values
    return dict(
        id=name,
        ruleId="tickets.check",
        operation=operation,
        status="confirmed",
        **({} if before is None else {"before": before}),
        changes=changes,
        grants=[],
        expected=expected,
    )


def test_null_present_and_omission_in_a_versioned_edit_are_distinct():
    refusal = {"refuse": "validation_failed"}
    cases = [
        case("explicit-null", {"flag": None}, **refusal),
        case("present-false", {"flag": False}),
        case("set-null", {"flag": None}, before={"flag": True}, **refusal),
        case("set-false", {"flag": False}, before={"flag": None}),
        case("wrong-output", {"flag": False}, values={"flag": True}),
        case("wrong-reason", {"flag": None}, refuse="conflict"),
        case("wrong-outcome", {"flag": None}),
        case("missing-on-create", {}, **refusal),
        case("missing-on-update", {"why": "new"}, before={"flag": None}, **refusal),
        case("no-prior-value", {"flag": None}, before={}, **refusal),
        case("no-change", {"flag": None}, before={"flag": None}, **refusal),
        case("invalid-sibling", {"why": "x" * 21, "flag": True}),
        case("archive", {}, before={"flag": True}, archive=True),
    ]
    absent, present = coverage(~col("flag").is_null(), cases)
    assert (absent["state"], absent["reason"], absent["confirmed"]) == (
        "null",
        "validation_failed",
        ["explicit-null", "set-null"],
    )
    assert (present["state"], present["expected"], present["confirmed"]) == (
        "present",
        "accepted",
        ["present-false", "set-false"],
    )


def test_the_rest_of_a_compound_condition_must_leave_the_test_decisive():
    condition = (~col("why").is_null() & (col("amount") >= Decimal("2.50"))) | col(
        "stage"
    ).equals("draft")
    cases = [
        case("blank-is-present", {"why": " ", "stage": "open", "amount": "2.50"}),
        case(
            "known-stored-null",
            {"stage": "open"},
            before={"why": None, "amount": "2.50", "stage": "draft"},
            refuse="validation_failed",
        ),
        case(
            "unknown-stored-value",
            {"stage": "open"},
            before={"amount": "2.50", "stage": "draft"},
            refuse="validation_failed",
        ),
        case("masked-by-stage", {"why": None, "stage": "draft", "amount": "2.50"}),
        case(
            "masked-by-amount",
            {"why": None, "stage": "open", "amount": "2.49"},
            refuse="validation_failed",
        ),
        case(
            "missing-sibling",
            {"why": None, "amount": "2.50"},
            refuse="validation_failed",
        ),
        case(
            "inconsistent-sibling",
            {"why": "text", "amount": "2.50", "stage": "open"},
            values={"stage": "draft"},
        ),
    ]
    absent, present = coverage(condition, cases)
    assert absent["path"] == present["path"] == "condition.left.left.arg"
    assert absent["confirmed"] == ["known-stored-null"]
    assert present["confirmed"] == ["blank-is-present"]


def test_repeated_tests_have_separate_paths_and_nonnullable_fields_have_one_side():
    cases = [case("both-false", {"flag": False}, refuse="validation_failed")]
    rows = coverage(col("flag").is_null() | col("flag").is_null(), cases)
    assert [(r["path"], r["state"], r["confirmed"]) for r in rows] == [
        ("condition.left", "null", []),
        ("condition.left", "present", ["both-false"]),
        ("condition.right", "null", []),
        ("condition.right", "present", ["both-false"]),
    ]
    assert all(r["path"] in r["description"] for r in rows)
    (row,) = coverage(~col("stage").is_null(), [case("nonnull", {"stage": "draft"})])
    assert (row["state"], row["confirmed"]) == ("present", ["nonnull"])
    assert coverage(col("stage").equals("draft"), []) == []


def test_only_the_soft_delete_operation_can_supply_the_archive_stamp():
    condition = col("deleted_at").is_null() | col("stage").equals("draft")
    cases = [
        case("live", {"stage": "open"}),
        case(
            "archive-open",
            {},
            before={"stage": "open"},
            archive=True,
            refuse="validation_failed",
        ),
        case(
            "already-archived",
            {},
            before={"stage": "open", "deleted_at": "2026-01-03T12:33:00Z"},
            archive=True,
            refuse="validation_failed",
        ),
        case(
            "ignored-archive-payload",
            {"why": "new"},
            before={"stage": "open"},
            archive=True,
            refuse="validation_failed",
        ),
        case("managed-patch", {"stage": "open", "deleted_at": None}),
    ]
    absent, present = coverage(condition, cases, soft_delete=True)
    assert absent["confirmed"] == ["live"]
    assert present["confirmed"] == ["archive-open"]
    assert coverage(condition, cases) == []
