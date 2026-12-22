"""The rule tools read column comparisons and integer, date and datetime bounds (ADR 0241)."""

from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import BigInteger, Column, Date, Integer, Numeric, String, Table
from sqlalchemy.orm import registry

from terp.cli import rule_mutation as pilot
from terp.cli.rule_bounds import _compare_bounds
from terp.cli.rule_condition_examples import _condition
from terp.cli.rule_consistency import invariant_relationships
from terp.cli.rule_examples import _table_coverage
from terp.cli.rule_mutants import edits, normal_form
from terp.cli.rule_mutation_evidence import (
    _json_values,
    _partition,
    condition_witness,
    pure_cases,
    result,
)
from terp.cli.rule_steps import Bound, bound_targets, literal_value, ordered_bound, shifted
from terp.cli.rules_surface import _explain
from terp.cli.rule_text import condition_text
from terp.core import Invariant, Rules, UtcDateTime, col, declared_rules

CENTURY = datetime(2100, 1, 1, 1, 0, 0, 500000, tzinfo=timezone(timedelta(hours=1)))


def columns():
    return [
        Column("starts_at", UtcDateTime(), nullable=False),
        Column("ends_at", UtcDateTime(), nullable=False),
        Column("opens_on", Date, nullable=False),
        Column("closes_on", Date, nullable=True),
        Column("capacity", Integer, nullable=False),
        Column("seats", BigInteger, nullable=False),
        Column("price", Numeric(7, 2), nullable=False),
        Column("deposit", Numeric(7, 0), nullable=False),
        Column("note", String(20), nullable=False),
    ]


def mapped(**conditions):
    reg = registry()
    table = Table("sample", reg.metadata, Column("id", Integer, primary_key=True), *columns())
    rules = Rules(*(Invariant(f"sample.{key}", c, "Holds.") for key, c in conditions.items()))
    model = type("Sample", (), {"rules": rules})
    reg.map_imperatively(model, table)
    return model


def records(**conditions):
    return {rule["id"]: rule for rule in declared_rules(mapped(**conditions))}


def coverage(condition, cases):
    model = mapped(check=condition)
    return _table_coverage([(model.__table__, declared_rules(model))], cases, {})


def case(name, changes, *, before=None, refuse=False):
    expected = {"outcome": "refused", "reason": "validation_failed"} if refuse else {"outcome": "accepted"}
    return dict(
        id=name,
        ruleId="sample.check",
        operation="create" if before is None else "update",
        status="confirmed",
        **({} if before is None else {"before": before}),
        changes=changes,
        grants=[],
        expected=expected,
    )


def by_state(items):
    return {(item.get("moved") or item["state"]): item for item in items}


def test_the_record_reads_back_as_the_declared_condition():
    declared = {
        "order": col("ends_at") > col("starts_at"),
        "seats": col("capacity") >= 1,
        "season": col("opens_on") < date(2026, 1, 1),
        "horizon": col("starts_at") <= CENTURY,
        "window": col("closes_on").is_null() | ~(col("closes_on") < col("opens_on")),
    }
    for key, rule in records(**declared).items():
        assert _condition(rule["body"]["condition"]) == declared[key.removeprefix("sample.")]


def test_a_column_comparison_asks_for_equal_apart_and_each_column_moved_alone():
    before = {"starts_at": "2026-05-01T10:00:00Z", "ends_at": "2026-05-01T12:00:00Z"}
    cases = [
        case("equal", {"starts_at": "2026-05-01T10:00:00Z", "ends_at": "2026-05-01T10:00:00Z"}, refuse=True),
        # 12:00 at +02:00 is 10:00 UTC: equal instants, whatever the wall clock reads.
        case("zoned", {"starts_at": "2026-05-01T10:00:00Z", "ends_at": "2026-05-01T12:00:00+02:00"}, refuse=True),
        case("apart", {"starts_at": "2026-05-01T10:00:00Z", "ends_at": "2026-05-01T10:00:00.000001Z"}),
        case("far", {"starts_at": "2026-05-01T10:00:00Z", "ends_at": "2026-05-01T10:00:01Z"}),
        case("move-end", {"ends_at": "2026-05-01T09:00:00Z"}, before=before, refuse=True),
        case("move-start", {"starts_at": "2026-05-01T13:00:00Z"}, before=before, refuse=True),
        case("move-both", {"starts_at": "2026-05-01T13:00:00Z", "ends_at": "2026-05-01T12:30:00Z"}, before=before, refuse=True),
        case("stay", {"ends_at": "2026-05-01T11:00:00Z"}, before=before),
    ]
    report = coverage(col("ends_at") > col("starts_at"), cases)
    items = by_state(report["column_comparisons"])
    assert sorted(items) == ["apart", "ends_at", "equal", "starts_at"]
    where = "where the comparison at condition determines the outcome"
    assert (items["equal"]["expected"], items["equal"]["confirmed"]) == ("refused", ["equal", "zoned"])
    assert items["equal"]["description"] == f"ends_at equal to starts_at {where}"
    assert (items["apart"]["expected"], items["apart"]["confirmed"]) == ("accepted", ["apart"])
    assert items["apart"]["description"] == f"ends_at 1 microsecond after starts_at {where}"
    assert items["ends_at"]["confirmed"] == ["move-end"]
    assert items["ends_at"]["description"] == f"an update that moves only ends_at across starts_at, {where}"
    assert (items["starts_at"]["expected"], items["starts_at"]["confirmed"]) == ("refused", ["move-start"])
    assert {item["other"] for item in items.values()} == {"starts_at"}
    assert report["boundaries"] == [] and report["null_tests"] == []
    # An edit of another column on a row that breaks the rule is a case to show too.
    (history,) = report["historical_edits"]
    assert history["fields"] == ["ends_at", "starts_at"]


def test_an_inclusive_pair_of_decimals_steps_by_the_finer_scale():
    cases = [
        case("equal", {"deposit": "10", "price": "10.00"}),
        case("over", {"deposit": "10", "price": "9.99"}, refuse=True),
    ]
    items = by_state(coverage(col("deposit") <= col("price"), cases)["column_comparisons"])
    assert (items["equal"]["expected"], items["equal"]["confirmed"]) == ("accepted", ["equal"])
    assert items["apart"]["description"].startswith("deposit 0.01 above price ")
    assert (items["apart"]["expected"], items["apart"]["confirmed"]) == ("refused", ["over"])


def test_a_guarded_nullable_pair_needs_its_null_and_its_comparison_cases():
    cases = [
        case("open", {"opens_on": "2026-03-01", "closes_on": None}),
        case("same-day", {"opens_on": "2026-03-01", "closes_on": "2026-03-01"}),
        case("day-before", {"opens_on": "2026-03-01", "closes_on": "2026-02-28"}, refuse=True),
    ]
    report = coverage(col("closes_on").is_null() | (col("closes_on") >= col("opens_on")), cases)
    nulls = {item["state"]: item["confirmed"] for item in report["null_tests"]}
    # Present decides only where the comparison fails: the refused day-before row.
    assert nulls == {"null": ["open"], "present": ["day-before"]}
    items = by_state(report["column_comparisons"])
    assert items["equal"]["confirmed"] == ["same-day"]
    assert items["apart"]["description"].startswith("closes_on 1 day before opens_on ")
    assert items["apart"]["confirmed"] == ["day-before"]


@pytest.mark.parametrize(
    ("condition", "changes", "targets"),
    [
        (col("capacity") >= 1, ("capacity", 1, 0), [("1", "accepted"), ("0", "refused")]),
        (col("price") > 0, ("price", "0.01", "0.00"), [("0.01", "accepted"), ("0.00", "refused")]),
        (
            col("opens_on") >= date(2026, 1, 1),
            ("opens_on", "2026-01-01", "2025-12-31"),
            [("2026-01-01", "accepted"), ("2025-12-31", "refused")],
        ),
        (
            col("starts_at") < CENTURY,
            ("starts_at", "2100-01-01T00:00:00.499999Z", "2100-01-01T01:00:00.5+01:00"),
            [("2100-01-01T00:00:00.499999Z", "accepted"), ("2100-01-01T00:00:00.5Z", "refused")],
        ),
        (col("seats") <= 2**53 - 1, ("seats", 2**53 - 1, None), [("9007199254740991", "accepted")]),
        (col("opens_on") <= date.max, ("opens_on", "9999-12-31", None), [("9999-12-31", "accepted")]),
        (col("seats") < -(2**53 - 1), ("seats", None, None), []),
    ],
)
def test_a_bound_of_each_type_asks_for_its_last_value_and_the_first_past_it(condition, changes, targets):
    field, inside, outside = changes
    cases = [
        *([case("inside", {field: inside})] if inside is not None else []),
        *([case("outside", {field: outside}, refuse=True)] if outside is not None else []),
    ]
    rows = coverage(condition, cases)["boundaries"]
    assert [(row["value"], row["expected"]) for row in rows] == targets
    assert [row["confirmed"] for row in rows] == [["inside"], ["outside"]][: len(targets)]


def test_bounds_conflict_by_the_last_value_each_accepts():
    rules = records(
        floor=col("capacity") > 5,
        ceiling=col("capacity") < 6,
        opens=col("opens_on") >= date(2026, 2, 1),
        closes=col("opens_on") < date(2026, 2, 1),
        cheap=col("price") < 1,
        dear=col("price") >= 1,
        loose=col("seats") > 4,
        tight=col("seats") < 6,
        order=col("ends_at") > col("starts_at"),
        never=col("seats") < -(2**53 - 1),
    )
    checked, undecided, conflicts = _compare_bounds(rules)
    assert undecided == ["sample.never", "sample.order"]
    assert len(checked) == 8
    found = {c["field"]: (c["floor"]["value"], c["ceiling"]["value"]) for c in conflicts}
    assert found == {
        "capacity": ("6", "5"),
        "opens_on": ("2026-02-01", "2026-01-31"),
        "price": ("1.00", "0.99"),
    }


def explained(old, new):
    (before,), (after,) = (declared_rules(mapped(check=c)) for c in (old, new))
    return _explain(before, after)


def test_the_review_names_the_values_a_moved_bound_now_passes_or_fails():
    assert explained(col("capacity") < 10, col("capacity") <= 9) == [
        "capacity < 10 → capacity <= 9",
        "capacity passes this rule for the same values as before.",
    ]
    assert explained(col("opens_on") >= date(2026, 1, 1), col("opens_on") >= date(2026, 2, 1))[1] == (
        "opens_on at or above 2026-01-01 and below 2026-02-01 now fails this rule."
    )
    assert explained(col("starts_at") < CENTURY, col("starts_at") <= CENTURY)[1] == (
        "starts_at above 2100-01-01T00:00:00.499999Z and up to and including "
        "2100-01-01T00:00:00.5Z now passes this rule."
    )
    assert explained(col("capacity") <= 9, col("capacity") >= 9) == ["capacity <= 9 → capacity >= 9"]
    assert explained(col("seats") < -(2**53 - 1), col("seats") <= 0) == [
        "seats < -9007199254740991 → seats <= 0"
    ]
    assert explained(col("ends_at") > col("starts_at"), col("ends_at") >= col("starts_at")) == [
        "ends_at > starts_at → ends_at >= starts_at"
    ]


def test_consistency_decides_typed_bounds_and_leaves_column_comparisons_undecided():
    def relationships(**conditions):
        (group,) = invariant_relationships(records(**conditions))
        return group

    assert relationships(low=col("capacity") >= 10, high=col("capacity") <= 5)["conflict"] is True
    dates = relationships(on=col("opens_on") >= date(2026, 1, 1), before=col("opens_on") < date(2026, 1, 1))
    assert dates["conflict"] is True
    instants = relationships(at=col("starts_at") >= CENTURY, until=col("starts_at") <= CENTURY)
    assert (instants["conflict"], instants["verdicts"]) == (
        False,
        {"sample.at": "variable", "sample.until": "variable"},
    )
    order = relationships(order=col("ends_at") > col("starts_at"))
    assert (order["undecided"], order["verdicts"], order["conflict"]) == (
        "column comparison",
        {"sample.order": "variable"},
        False,
    )
    crossed = relationships(one=col("ends_at") < col("starts_at"), other=col("starts_at") < col("ends_at"))
    assert (crossed["undecided"], crossed["verdicts"], crossed["conflict"]) == ("column comparison", {}, False)


def test_mutants_of_a_typed_bound_flip_move_a_step_and_reverse():
    rules = records(
        seats=col("capacity") >= 1,
        season=col("opens_on") >= date(2026, 1, 1),
        horizon=col("starts_at") < CENTURY,
        last=col("opens_on") <= date.max,
    )

    def mutants(key):
        return {e.name.removeprefix("condition."): e.body["condition"] for e in edits(rules[f"sample.{key}"])}

    seats = mutants("seats")
    assert list(seats) == ["exclusive", "limit-1", "limit+1", "reverse"]
    assert (seats["exclusive"]["op"], seats["reverse"]["op"]) == (">", "<=")
    assert [seats[k]["right"] for k in ("limit-1", "limit+1")] == [
        {"op": "integer", "value": 0},
        {"op": "integer", "value": 2},
    ]
    assert mutants("season")["limit-1"]["right"] == {"op": "date", "value": "2025-12-31"}
    horizon = mutants("horizon")
    assert list(horizon) == ["inclusive", "limit-1", "limit+1", "reverse"]
    assert horizon["limit+1"]["right"]["value"] == "2100-01-01T00:00:00.500001Z"
    assert list(mutants("last")) == ["exclusive", "limit-1", "reverse"]


def test_the_normal_form_reads_a_strict_bound_and_a_negation_as_their_inclusive_twins():
    def form(condition):
        (rule,) = declared_rules(mapped(check=condition))
        return normal_form(rule, rule["body"])

    assert form(col("capacity") > 0) == form(col("capacity") >= 1) == form(~(col("capacity") <= 0))
    assert form(col("capacity") < 1) == form(~(col("capacity") >= 1)) == (
        "<=",
        "capacity",
        0,
    )
    assert form(col("opens_on") < date(2026, 1, 2)) == form(col("opens_on") <= date(2026, 1, 1))
    assert form(col("starts_at") < CENTURY) == form(
        col("starts_at") <= datetime(2100, 1, 1, 0, 0, 0, 499999, tzinfo=UTC)
    )
    assert form(col("ends_at") > col("starts_at")) == form(col("starts_at") < col("ends_at"))
    assert form(col("ends_at") > col("starts_at")) == form(~(col("ends_at") <= col("starts_at")))
    assert form(col("ends_at") >= col("starts_at")) == form(~(col("ends_at") < col("starts_at")))
    assert form(col("ends_at") > col("starts_at")) != form(col("starts_at") > col("ends_at"))
    assert form(col("ends_at") >= col("starts_at")) != form(col("ends_at") > col("starts_at"))


def test_a_column_comparison_mutant_is_witnessed_on_a_grid_or_left_unresolved():
    rules = records(order=col("ends_at") > col("starts_at"))
    rule = rules["sample.order"]
    names = [e.name for e in edits(rule)]
    assert names == ["condition.inclusive", "condition.swap"]
    rows = pilot._grade(rule, [], None, [rule], {}, {"ends_at", "starts_at"})
    assert [(row["edit"], row["state"]) for row in rows] == [
        ("condition.inclusive", "survived"),
        ("condition.swap", "survived"),
    ]
    inputs = rows[0]["review"]["inputs"]
    assert inputs["ends_at"] == inputs["starts_at"] and inputs["ends_at"].endswith("Z")
    # Both sides always hold, so no row tells them apart. The grid proves nothing for a pair.
    both = records(both=(col("ends_at") < col("starts_at")) | (col("ends_at") >= col("starts_at")))
    rule = both["sample.both"]
    (flipped,) = (e.body for e in edits(rule) if e.name == "condition.left.inclusive")
    assert condition_witness(rule, flipped, [], {"ends_at", "starts_at"}) == ("unresolved", None)


def test_a_create_example_decides_a_column_comparison_mutant():
    model = mapped(check=col("ends_at") > col("starts_at"))
    (rule,) = declared_rules(model)
    at = datetime(2026, 5, 1, 10, tzinfo=UTC)
    example = case("equal", {}, refuse=True)
    checked = [(example, ({}, {"starts_at": at, "ends_at": at}, {}))]
    cases, disagreements = pure_cases(rule, checked, None, {"starts_at", "ends_at"}, False)
    assert disagreements == [] and [(e["id"], observed) for e, _, observed in cases] == [("equal", False)]
    (_, row, _), (inclusive, _) = cases[0], [e.body for e in edits(rule)]
    assert result(rule, inclusive, row) is True


def test_partitions_hold_typed_values_and_render_as_the_record_writes_them():
    day = {"type": "date", "nullable": True, "personal": False}
    assert _partition(day, {date(2026, 1, 1)}) == [
        None,
        date(2025, 12, 31),
        date(2026, 1, 1),
        date(2026, 1, 2),
    ]
    assert _partition({**day, "nullable": False}, set()) == [date(2000, 1, 1)]
    integer = {"type": "integer", "nullable": False, "personal": False}
    assert _partition(integer, set(), paired=True) == [-1, 0, 1]
    assert _json_values(
        {
            "on": date(2026, 1, 1),
            "at": datetime(2026, 1, 1, 1, tzinfo=timezone(timedelta(hours=1))),
            "count": 1,
            "amount": Decimal("1.50"),
            "empty": None,
        }
    ) == {"on": "2026-01-01", "at": "2026-01-01T00:00:00Z", "count": 1, "amount": "1.50", "empty": None}


def test_the_schema_text_writes_both_sides_and_each_literal():
    texts = {
        key: condition_text(rule["body"]["condition"])
        for key, rule in records(
            order=col("ends_at") > col("starts_at"),
            seats=col("capacity") >= 1,
            season=col("opens_on") < date(2026, 1, 1),
            horizon=col("starts_at") <= CENTURY,
        ).items()
    }
    assert texts == {
        "sample.order": "ends_at > starts_at",
        "sample.seats": "capacity >= 1",
        "sample.season": "opens_on < 2026-01-01",
        "sample.horizon": "starts_at <= 2100-01-01T00:00:00.5Z",
    }


def test_steps_stop_where_the_column_ends():
    decimal = {"type": "decimal", "precision": 3, "scale": 1, "nullable": False, "personal": False}
    assert shifted(Decimal("99.9"), decimal, 1) is None
    assert shifted(Decimal("99.8"), decimal, 1) == Decimal("99.9")
    assert shifted(2**53 - 1, {"type": "integer"}, 1) is None
    assert shifted(date.max, {"type": "date"}, 1) is None
    assert shifted(datetime.min.replace(tzinfo=UTC), {"type": "datetime"}, -1) is None
    assert Bound("price", ">", Decimal("99.9"), decimal).last is None
    assert list(bound_targets("price", decimal, ">", Decimal("99.9"))) == []
    assert literal_value({"op": "text", "value": "draft"}) == "draft"
    assert ordered_bound({"kind": "derived"}) is None


def test_the_equal_and_apart_examples_kill_every_mutant_of_ends_after_start():
    (rule,) = declared_rules(mapped(check=col("ends_at") > col("starts_at")))
    at = datetime(2026, 5, 1, 10, tzinfo=UTC)
    checked = [
        (case("equal", {}, refuse=True), ({}, {"starts_at": at, "ends_at": at}, {})),
        (case("apart", {}), ({}, {"starts_at": at, "ends_at": at + timedelta(microseconds=1)}, {})),
    ]
    cases, _ = pure_cases(rule, checked, None, {"starts_at", "ends_at"}, False)
    rows = pilot._grade(rule, cases, None, [rule], {}, {"starts_at", "ends_at"})
    assert [(row["edit"], row["state"], row["confirmed"]) for row in rows] == [
        ("condition.inclusive", "detected", ["equal"]),
        ("condition.swap", "detected", ["apart"]),
    ]
