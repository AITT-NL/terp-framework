"""A declared condition can set two dates a number of whole days apart (ADR 0271)."""

import json
import operator
import re
import subprocess
import sys
from contextlib import contextmanager
from datetime import date, timedelta
from functools import cache
from types import SimpleNamespace
from typing import ClassVar, get_overloads, get_type_hints
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from sqlalchemy import Date, inspect
from sqlalchemy.orm import registry
from sqlmodel import Session, create_engine
from terp_spec import spec_dir

from terp.cli import guide
from terp.cli import rule_mutation as pilot
from terp.cli.rule_condition_examples import _condition
from terp.cli.rule_consistency import invariant_relationships
from terp.cli.rule_data import scan_database
from terp.cli.rule_mutants import edits, normal_form
from terp.cli.rule_mutation_evidence import pure_cases
from terp.cli.rule_text import condition_text
from terp.core import (
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    Derived,
    Invariant,
    Rules,
    ValidationFailedError,
    build_crud_router,
    col,
    declared_rules,
    get_session,
)
from terp.core._rule_expressions import ColumnRef, Condition, Formula, ShiftedDate, Subtraction
from terp.core._rule_invariants import _matches
from terp.core.app import register_error_handlers
from terp.core.rule_data import StoredRulePlan

from .test_column_comparison_rule_tools import by_state, case, coverage, records
from .test_declared_comparisons import mapped, nonnull

STARTS, ENDS = col("opens_on"), col("closes_on")
FORM = 'col("ends_on") >= col("starts_on") + timedelta(days=2)'
SAYS = "A stay ends at least two days after it starts."
MONDAY = date(2026, 3, 9)
ORDERINGS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}
GAPS = range(-12, 13)


def days(count):
    return timedelta(days=count)


def written(form):
    """The condition *form* writes. The language refuses a form with a TypeError."""
    try:
        condition = form()
    except TypeError as refused:
        condition = refused
    assert isinstance(condition, Condition), condition
    return condition


def refused(form):
    try:
        return f"accepted: {form()!r}"
    except TypeError as refusal:
        return str(refusal)


def mapping_refusal(condition):
    try:
        return f"accepted: {records(check=condition)}"
    except ValueError as refusal:
        return str(refusal)


# What can be written


@pytest.mark.parametrize(
    ("form", "same"),
    [
        (lambda: STARTS + days(2) <= ENDS, lambda: ENDS >= STARTS + days(2)),
        (lambda: STARTS + days(2) < ENDS, lambda: ENDS > STARTS + days(2)),
        (lambda: STARTS + days(2) >= ENDS, lambda: ENDS <= STARTS + days(2)),
        (lambda: STARTS + days(2) > ENDS, lambda: ENDS < STARTS + days(2)),
        (lambda: ENDS >= days(2) + STARTS, lambda: ENDS >= STARTS + days(2)),
        (lambda: ENDS <= STARTS - days(2), lambda: ENDS <= STARTS + days(-2)),
        (lambda: ENDS >= STARTS + timedelta(hours=48), lambda: ENDS >= STARTS + days(2)),
    ],
)
def test_one_distance_has_one_condition_however_it_is_written(form, same):
    assert written(form) == written(same)
    (one,), (other,) = (records(check=ENDS.is_null() | written(f)).values() for f in (form, same))
    assert one["contentHash"] == other["contentHash"]


def test_a_distance_of_no_days_is_the_column_itself():
    assert (STARTS + days(0), STARTS - days(0)) == (STARTS, STARTS)
    assert written(lambda: ENDS >= STARTS + days(0)) == (ENDS >= STARTS)
    assert written(lambda: ENDS >= STARTS - days(0)) == (ENDS >= STARTS)
    assert written(lambda: ENDS >= STARTS + days(1)) != (ENDS >= STARTS)


def test_each_ordering_and_distance_is_its_own_condition():
    forms = {written(lambda: compare(ENDS, STARTS + days(n))) for compare in ORDERINGS.values() for n in (-2, 1, 2)}
    assert len(forms) == 12


def test_a_distance_joins_other_conditions():
    apart = written(lambda: ENDS >= STARTS + days(2))
    joined = ~(ENDS.is_null() | apart) & (STARTS >= MONDAY)
    row = {"opens_on": MONDAY, "closes_on": MONDAY + days(1)}
    assert _matches(joined, row)
    assert not _matches(joined, {**row, "closes_on": MONDAY + days(2)})
    assert "truth test" in refused(lambda: bool(STARTS + days(2)))


@pytest.mark.parametrize(
    "form",
    [
        lambda: ENDS >= STARTS + 2,
        lambda: ENDS >= 2 + STARTS,
        lambda: ENDS >= STARTS - 2,
        lambda: ENDS >= STARTS + timedelta(hours=36),
        lambda: ENDS >= STARTS - timedelta(hours=36),
        lambda: ENDS >= STARTS + timedelta.max,
        lambda: ENDS >= STARTS + days(4_000_000),
        lambda: ENDS >= STARTS - days(4_000_000),
        lambda: ENDS >= STARTS + days(-4_000_000),
        lambda: ENDS - STARTS >= days(2),
        lambda: ENDS - STARTS > days(2),
        lambda: ENDS - STARTS <= days(2),
        lambda: ENDS - STARTS < days(2),
        lambda: days(2) <= ENDS - STARTS,
        lambda: ENDS - STARTS >= 2,
        lambda: (ENDS - STARTS) - days(2),
        lambda: (ENDS - STARTS) - 2,
        lambda: STARTS + days(2) <= MONDAY,
        lambda: MONDAY >= STARTS + days(2),
        lambda: STARTS + days(2) <= ENDS + days(1),
    ],
)
def test_another_way_to_write_a_distance_is_refused_with_the_form_to_write(form):
    assert FORM in refused(form)


def test_a_refusal_says_what_was_wrong():
    assert "whole days" in refused(lambda: STARTS + 2)
    assert "whole days" in refused(lambda: STARTS + timedelta(hours=36))
    assert "another date column" in refused(lambda: STARTS + days(2) <= MONDAY)
    assert "not a difference" in refused(lambda: ENDS - STARTS >= days(2))


def test_arithmetic_on_other_values_is_refused_as_before():
    assert "unsupported operand" in refused(lambda: STARTS + ENDS)
    assert "two column expressions" in refused(lambda: ENDS - MONDAY)


@pytest.mark.parametrize(
    "form",
    [
        lambda: Derived("sample.net", "net", col("gross") - 2, "Net."),
        lambda: Derived("sample.net", "net", (col("gross") - col("tax")) - 2, "Net."),
        lambda: col("capacity") >= col("seats") + 2,
    ],
)
def test_a_number_beside_a_column_is_refused_for_number_columns_too(form):
    refusal = refused(form)
    assert "a formula subtracts columns" in refusal
    assert "For days between two dates, write" in refusal


def test_a_type_checker_tells_a_subtraction_from_a_moved_date():
    # A formula takes a subtraction and no moved date, so the type of col(a) - col(b) names one.
    declared = [get_type_hints(form) for form in get_overloads(ColumnRef.__sub__)]
    assert declared == [
        {"other": Formula, "return": Subtraction},
        {"other": timedelta, "return": ColumnRef | ShiftedDate},
    ]


def test_the_vocabulary_names_the_distance_and_sends_a_rule_about_today_to_the_service():
    refusal = refused(lambda: ENDS >= "tomorrow")
    assert FORM in refusal
    assert "relative to today" in refusal
    assert "arithmetic on dates" not in refusal
    assert "timedelta(days=2)" in col.__doc__


@pytest.mark.parametrize(
    ("later", "earlier", "kind"),
    [("ends_at", "starts_at", "datetime"), ("capacity", "seats", "integer"), ("price", "deposit", "decimal")],
)
def test_only_a_date_column_is_moved_by_days(later, earlier, kind):
    refusal = mapping_refusal(written(lambda: col(later) >= col(earlier) + days(1)))
    assert f"moves the {kind} column {earlier} by days" in refusal
    assert "service" in refusal


def test_a_date_moved_to_a_date_time_is_refused_as_two_types():
    refusal = mapping_refusal(written(lambda: col("ends_at") >= STARTS + days(1)))
    assert "compares the datetime column ends_at with the date column opens_on" in refusal


def test_a_calculation_refuses_a_moved_date():
    assert "needs a declared column or subtraction formula" in refused(
        lambda: Derived("sample.moved", "closes_on", STARTS + days(1), "Moved.")
    )


# How a row is judged


@pytest.mark.parametrize("ordering", ORDERINGS)
@pytest.mark.parametrize("distance", [-3, 1, 2, 5])
def test_a_row_is_judged_by_the_days_between_its_dates(ordering, distance):
    condition = written(lambda: ORDERINGS[ordering](ENDS, STARTS + days(distance)))
    verdicts = {
        gap: _matches(condition, {"opens_on": MONDAY, "closes_on": MONDAY + days(gap)}) for gap in GAPS
    }
    assert verdicts == {gap: ORDERINGS[ordering](gap, distance) for gap in GAPS}


def test_a_date_at_the_end_of_the_calendar_gets_a_verdict():
    later = written(lambda: ENDS >= STARTS + days(2))
    earlier = written(lambda: ENDS >= STARTS - days(2))
    farthest = (date.max - date.min).days
    whole = written(lambda: ENDS >= STARTS + days(farthest))
    for edge in (date.min, date.max):
        row = {"opens_on": edge, "closes_on": edge}
        assert (_matches(later, row), _matches(earlier, row), _matches(whole, row)) == (False, True, False)
    assert _matches(whole, {"opens_on": date.min, "closes_on": date.max})
    # The tools move the dates they try, and leave out one the calendar does not have.
    (rule,) = records(check=ENDS.is_null() | whole).values()
    (group,) = invariant_relationships({rule["id"]: rule})
    assert group["undecided"] == "column comparison"
    rows = pilot._grade(rule, [], None, [rule], {}, {"opens_on", "closes_on"})
    assert [row["edit"] for row in rows][-1] == "condition.right.swap"


def test_an_empty_date_is_refused_unless_the_condition_says_what_it_means():
    apart = written(lambda: ENDS >= STARTS + days(2))
    row = {"opens_on": MONDAY, "closes_on": None}
    assert not _matches(apart, row)
    assert not _matches(~apart, row)
    assert _matches(ENDS.is_null() | apart, row)
    assert "Say what an empty closes_on means" in mapping_refusal(apart)


# The record


def test_the_record_adds_whole_days_to_the_other_column_and_fits_the_published_schema():
    declared = {
        "least": ENDS.is_null() | written(lambda: ENDS >= STARTS + days(2)),
        "back": ENDS.is_null() | written(lambda: STARTS >= ENDS - days(1)),
        "plain": ENDS.is_null() | (ENDS >= STARTS),
    }
    rules = records(**declared)
    comparisons = {key.removeprefix("sample."): rule["body"]["condition"]["right"] for key, rule in rules.items()}
    opens, closes = ({"op": "col", "name": name} for name in ("opens_on", "closes_on"))
    assert comparisons == {
        "least": {
            "op": ">=",
            "left": closes,
            "right": {"op": "+", "left": opens, "right": {"op": "integer", "value": 2}},
        },
        "back": {
            "op": ">=",
            "left": opens,
            "right": {"op": "-", "left": closes, "right": {"op": "integer", "value": 1}},
        },
        "plain": {"op": ">=", "left": closes, "right": opens},
    }
    assert {rule["semanticsVersion"] for rule in rules.values()} == {1}
    schema = json.loads((spec_dir() / "rules-declaration.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate({"schemaVersion": 1, "rules": list(rules.values())})
    for key, rule in rules.items():
        assert _condition(rule["body"]["condition"]) == declared[key.removeprefix("sample.")]


def test_a_rule_without_a_distance_keeps_its_hash():
    rules = records(plain=ENDS.is_null() | (ENDS >= STARTS), bound=STARTS >= date(2026, 1, 1))
    assert {key: rule["contentHash"] for key, rule in rules.items()} == {
        "sample.plain": "sha256:afeebcf6bed69696442682adefda6c757f0ce77e04d5d1667ba449c6834aa2d9",
        "sample.bound": "sha256:bc8057a7de519fa494b7ac0b2988badc5c957819a906536dc12bbe2f686c30b8",
    }


def test_the_schema_text_says_the_distance_in_days():
    least = written(lambda: ENDS >= STARTS + days(2))
    rules = records(
        least=ENDS.is_null() | least,
        next=ENDS.is_null() | written(lambda: ENDS >= STARTS + days(1)),
        before=ENDS.is_null() | written(lambda: STARTS <= ENDS - days(30)),
    )
    assert {key: condition_text(rule["body"]["condition"]["right"]) for key, rule in rules.items()} == {
        "sample.least": "closes_on >= opens_on + 2 days",
        "sample.next": "closes_on >= opens_on + 1 day",
        "sample.before": "opens_on <= closes_on - 30 days",
    }


# The tools


def ruled(ordering, distance):
    """A rule with a distance, and the condition it declares. An empty end is accepted."""
    condition = ENDS.is_null() | written(lambda: ORDERINGS[ordering](ENDS, STARTS + days(distance)))
    (rule,) = records(check=condition).values()
    return rule, condition


def gap_case(ordering, distance, gap):
    changes = {"opens_on": MONDAY.isoformat(), "closes_on": (MONDAY + days(gap)).isoformat()}
    return case(f"gap {gap}", changes, refuse=not ORDERINGS[ordering](gap, distance))


@pytest.mark.parametrize("ordering", ORDERINGS)
@pytest.mark.parametrize("distance", [-3, 1, 2, 5])
def test_the_examples_asked_for_stand_at_the_distance_and_kill_every_mutant(ordering, distance):
    rule, condition = ruled(ordering, distance)
    judge = ORDERINGS[ordering]
    # The first gap past the distance whose verdict differs from the one at the distance.
    past = next(gap for gap in (distance - 1, distance + 1) if judge(gap, distance) != judge(distance, distance))
    held = next(gap for gap in (distance, past) if judge(gap, distance))
    far = -40 if ordering in (">", ">=") else 40
    before = {"opens_on": MONDAY.isoformat(), "closes_on": (MONDAY + days(held)).isoformat()}
    moves = [
        case("move-end", {"closes_on": (MONDAY + days(far)).isoformat()}, before=before, refuse=True),
        case("move-start", {"opens_on": (MONDAY - days(far)).isoformat()}, before=before, refuse=True),
    ]
    items = by_state(
        coverage(condition, [*(gap_case(ordering, distance, gap) for gap in GAPS), *moves])["column_comparisons"]
    )
    outcome = {True: "accepted", False: "refused"}
    assert {state: (item["expected"], item["confirmed"]) for state, item in items.items()} == {
        "equal": (outcome[judge(distance, distance)], [f"gap {distance}"]),
        "apart": (outcome[judge(past, distance)], [f"gap {past}"]),
        "closes_on": ("refused", ["move-end"]),
        "opens_on": ("refused", ["move-start"]),
    }
    assert {item["days"] for item in items.values()} == {distance}

    reads = {"opens_on", "closes_on"}
    checked = [
        (gap_case(ordering, distance, gap), ({}, {"opens_on": MONDAY, "closes_on": MONDAY + days(gap)}, {}))
        for gap in (distance, past)
    ]
    cases, disagreements = pure_cases(rule, checked, None, reads, False)
    assert disagreements == []
    graded = pilot._grade(rule, cases, None, [rule], {}, reads)
    of_the_distance = [row["state"] for row in graded if row["edit"].startswith("condition.right.")]
    assert of_the_distance.count("duplicate") == 1
    assert of_the_distance.count("detected") == len(of_the_distance) - 1 == 3


def test_the_examples_asked_for_are_described_in_days():
    def described(ordering, distance):
        _, condition = ruled(ordering, distance)
        items = by_state(coverage(condition, [])["column_comparisons"])
        where = " where the comparison at condition.right determines the outcome"
        assert all(item["description"].endswith(where) for item in items.values())
        return {state: item["description"].removesuffix(where).rstrip(",") for state, item in items.items()}

    assert described(">=", 2) == {
        "equal": "closes_on 2 days after opens_on",
        "apart": "closes_on 1 day after opens_on",
        "closes_on": "an update that moves only closes_on across 2 days after opens_on",
        "opens_on": "an update that moves only opens_on across 2 days before closes_on",
    }
    assert described(">=", 1)["apart"] == "closes_on equal to opens_on"
    assert described("<", -3) == {
        "equal": "closes_on 3 days before opens_on",
        "apart": "closes_on 4 days before opens_on",
        "closes_on": "an update that moves only closes_on across 3 days before opens_on",
        "opens_on": "an update that moves only opens_on across 3 days after closes_on",
    }


@pytest.mark.parametrize("ordering", ORDERINGS)
@pytest.mark.parametrize("distance", [-3, -1, 1, 2, 5])
def test_two_mutants_share_a_normal_form_only_when_they_mean_the_same(ordering, distance):
    rule, _ = ruled(ordering, distance)
    changes = edits(rule)
    meanings = {}
    names = []
    for name, body in [("declared", rule["body"]), *((edit.name, edit.body) for edit in changes)]:
        names.append(name.removeprefix("condition."))
        condition = _condition(body["condition"])
        ends = (None, *(MONDAY + days(gap) for gap in GAPS))
        meaning = tuple(_matches(condition, {"opens_on": MONDAY, "closes_on": end}) for end in ends)
        meanings.setdefault(normal_form(rule, body), set()).add(meaning)
    flip = "exclusive" if ordering in ("<=", ">=") else "inclusive"
    assert names == ["declared", "left.invert", f"right.{flip}", "right.days-1", "right.days+1", "right.swap"]
    assert {len(found) for found in meanings.values()} == {1}
    assert len(set.union(*meanings.values())) == len(meanings) == 5


def test_each_mutant_of_a_distance_changes_one_thing():
    rule, _ = ruled(">=", 2)
    assert {
        edit.name.removeprefix("condition.right."): condition_text(edit.body["condition"]["right"])
        for edit in edits(rule)
        if edit.name.startswith("condition.right.")
    } == {
        "exclusive": "closes_on > opens_on + 2 days",
        "days-1": "closes_on >= opens_on + 1 day",
        "days+1": "closes_on >= opens_on + 3 days",
        "swap": "opens_on >= closes_on + 2 days",
    }


def test_a_negated_distance_has_the_normal_form_of_its_opposite():
    def form(condition):
        (rule,) = records(check=ENDS.is_null() | condition).values()
        return normal_form(rule, rule["body"])

    least, less = written(lambda: ENDS >= STARTS + days(2)), written(lambda: ENDS < STARTS + days(2))
    assert form(~least) == form(less) == form(ENDS <= STARTS + days(1))
    assert form(~less) == form(least) == form(ENDS > STARTS + days(1)) == form(STARTS <= ENDS - days(2))
    assert form(least) != form(less)
    assert form(ENDS > STARTS) == form(ENDS >= STARTS + days(1))


@pytest.mark.parametrize("ordering", ORDERINGS)
@pytest.mark.parametrize("distance", [-3, 1, 2, 5, 90])
def test_a_distance_gets_a_verdict_and_each_mutant_a_row_to_ask_about(ordering, distance):
    rule, _ = ruled(ordering, distance)
    (group,) = invariant_relationships({rule["id"]: rule})
    assert group["verdicts"] == {"sample.check": "variable"}
    rows = pilot._grade(rule, [], None, [rule], {}, {"opens_on", "closes_on"})
    assert {row["state"] for row in rows} == {"survived", "duplicate"}


def test_a_row_to_ask_about_also_keeps_the_distance_of_another_rule():
    since = date(2000, 1, 1)
    rules = records(
        order=(STARTS >= since) & (ENDS.is_null() | (ENDS >= STARTS)),
        apart=~ENDS.is_null() & written(lambda: ENDS >= STARTS + days(30)),
    )
    rows = pilot._grade(rules["sample.order"], [], None, list(rules.values()), {}, {"opens_on", "closes_on"})
    of_the_start = {row["edit"]: row["state"] for row in rows if row["edit"].startswith("condition.left.")}
    assert of_the_start == {
        "condition.left.exclusive": "survived",
        "condition.left.limit-1": "survived",
        "condition.left.limit+1": "duplicate",
        "condition.left.reverse": "survived",
    }


def test_a_shortest_and_a_longest_distance_are_weighed_together():
    rules = records(
        least=ENDS.is_null() | written(lambda: ENDS >= STARTS + days(2)),
        most=ENDS.is_null() | written(lambda: ENDS <= STARTS + days(30)),
    )
    (group,) = invariant_relationships(rules)
    assert group["verdicts"] == {"sample.least": "variable", "sample.most": "variable"}
    assert group["conflict"] is False


def test_two_distances_in_a_row_are_weighed_together():
    # The first date has to stand five days before the second, and the third seven days after it.
    chain = written(lambda: col("second") >= col("first") + days(5)) & (col("third") >= col("second") + days(7))
    (rule,) = declared_rules(
        mapped(*(nonnull(name, Date()) for name in ("first", "second", "third")), rule=Invariant("trip.legs", chain, SAYS))
    )
    (group,) = invariant_relationships({rule["id"]: rule})
    assert group["verdicts"] == {"trip.legs": "variable"}


# A real write


@cache
def stay():
    """A table with the rule, its service and its schemas. Made when a test asks for it."""
    rule = Invariant("stays.two-days", col("ends_on").is_null() | written(lambda: col("ends_on") >= col("starts_on") + days(2)), SAYS)

    class PrivateBase(BaseTable, registry=registry()):
        pass

    class Stay(PrivateBase, table=True):
        __tablename__ = "distance_stay"
        starts_on: date
        ends_on: date | None = None
        note: str = ""
        rules: ClassVar[Rules] = Rules(rule)

    class Create(BaseSchema):
        starts_on: date
        ends_on: date | None = None

    class Patch(BaseUpdateSchema):
        starts_on: date | None = None
        ends_on: date | None = None
        note: str | None = None

    class Read(BaseSchema):
        id: UUID
        version: int
        starts_on: date
        ends_on: date | None
        note: str

    class Stays(BaseService[Stay, Create, Patch]):
        model = Stay

    return SimpleNamespace(model=Stay, service=Stays(), create=Create, patch=Patch, read=Read)


@contextmanager
def tabled(url):
    engine = create_engine(url)
    try:
        stay().model.__table__.create(engine)
        yield engine
    finally:
        engine.dispose()


@contextmanager
def served(engine):
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(
        build_crud_router(
            stay().service, read_schema=stay().read, create_schema=stay().create, update_schema=stay().patch
        )
    )

    def sessions():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = sessions
    with TestClient(app) as client:
        yield client


def stored(engine, starts_on, ends_on):
    """A row from before the rule."""
    identity = uuid4()
    with engine.begin() as connection:
        connection.execute(
            stay().model.__table__.insert().values(id=identity, starts_on=starts_on, ends_on=ends_on, note="")
        )
    return identity


def broken(response, field):
    assert response.status_code == 400, response.text
    assert response.json()["code"] == "validation_failed"
    assert response.json()["details"] == [{"code": "stays.two-days", "loc": field, "msg": SAYS}]


def test_a_request_is_held_to_the_distance_on_create_and_on_either_date(terp_db_url, terp_validate_writes):
    with tabled(terp_db_url) as engine, served(engine) as client:
        # Across the end of a month: 27 February to 1 March is two days.
        made = client.post("/", json={"starts_on": "2026-02-27", "ends_on": "2026-03-01"})
        assert made.status_code == 201, made.text
        assert client.post("/", json={"starts_on": "2026-02-27"}).status_code == 201
        short = {"starts_on": "2026-02-27", "ends_on": "2026-02-28"}
        assert client.post("/", json=short).json()["details"][0]["code"] == "stays.two-days"
        last = {"starts_on": "9999-12-31", "ends_on": "9999-12-31"}
        assert client.post("/", json=last).json()["details"][0]["code"] == "stays.two-days"

        row = made.json()
        path, version = f"/{row['id']}", row["version"]
        broken(client.patch(path, json={"ends_on": "2026-02-28", "version": version}), "ends_on")
        broken(client.patch(path, json={"starts_on": "2026-02-28", "version": version}), "starts_on")
        assert client.get(path).json() == row
        kept = client.patch(path, json={"starts_on": "2026-02-26", "version": version})
        assert kept.status_code == 200, kept.text


def test_a_service_write_is_held_to_the_distance(terp_db_url, terp_validate_writes):
    with tabled(terp_db_url) as engine, Session(engine) as session:
        service, create = stay().service, stay().create
        service.create(session, create(starts_on=MONDAY, ends_on=MONDAY + days(2)))
        with pytest.raises(ValidationFailedError) as refusal:
            service.create(session, create(starts_on=MONDAY, ends_on=MONDAY + days(1)))
        assert [(d.code, d.msg) for d in refusal.value.details] == [("stays.two-days", SAYS)]


def test_an_older_row_keeps_its_dates_and_is_listed_by_check_data(terp_db_url, terp_validate_writes):
    with tabled(terp_db_url) as engine, served(engine) as client:
        stored(engine, MONDAY, MONDAY + days(2))
        short = stored(engine, MONDAY, MONDAY + days(1))
        noted = client.patch(f"/{short}", json={"note": "Late arrival", "version": 1})
        assert noted.status_code == 200, noted.text
        broken(client.patch(f"/{short}", json={"starts_on": "2026-03-10", "version": 2}), "starts_on")

        model = stay().model
        report = scan_database(terp_db_url, [(inspect(model), StoredRulePlan(model), None)])
        (rule,) = report["rules"]
        assert (rule["checked_rows"], rule["failed_rows"]) == (2, 1)
        assert [finding["row_id"] for finding in rule["findings"]] == [str(short)]


# The guide


def test_the_guide_prints_a_distance_that_loads_in_an_app(tmp_path):
    text = guide("business-rules")
    printed = re.findall(r'col\("\w+"\) [<>]=? col\("\w+"\) \+ timedelta\(days=\d+\)', text)
    assert FORM in printed
    assert "arithmetic on" not in text
    package = tmp_path / "app/modules/stays"
    package.mkdir(parents=True)
    for folder in (package, package.parent, package.parent.parent):
        (folder / "__init__.py").touch()
    (package / "models.py").write_text(
        f"""from datetime import date, timedelta
from typing import ClassVar

from terp.core import BaseTable, Invariant, Rules, col


class Stay(BaseTable, table=True):
    __tablename__ = "stay"
    starts_on: date
    ends_on: date
    rules: ClassVar[Rules] = Rules(Invariant("stays.two-days", {FORM}, says="{SAYS}"))
""",
        encoding="utf-8",
    )
    shown = subprocess.run(
        [sys.executable, "-I", "-c", "from terp.cli import main; main()", "inspect", "schema"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert shown.returncode == 0, shown.stdout + shown.stderr
    assert "ends_on >= starts_on + 2 days" in shown.stdout
