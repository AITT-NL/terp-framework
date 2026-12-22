"""Owner examples of a field lock: which ones count, and which ones the lock contradicts."""

import json
from decimal import Decimal
from pathlib import Path
from typing import ClassVar

import pytest
from sqlalchemy import insert
from sqlalchemy.orm import registry
from sqlmodel import Field, Session, create_engine

from terp.cli.rule_example_report import render_examples
from terp.cli.rule_example_values import _checked_examples, _example_columns
from terp.cli.rule_examples import _table_coverage, verify_examples
from terp.cli.rule_formula_examples import formula_plans
from terp.cli.rule_lock_examples import lock_decision
from terp.cli.rule_locks import graph_of, locks_of
from terp.core import (
    EDITOR,
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    ConflictError,
    Derived,
    Invariant,
    LockedFields,
    Permission,
    Rules,
    Transitions,
    ValidationFailedError,
    col,
    write_transaction,
)
from terp.core.rules import declared_rules, example_content_hash

from .test_locked_contract import CASES, service
from .test_locked_fields import ticket_app, writer
from .test_rule_examples import approvals, write
from .test_rules_surface_review import cli


class JobBase(BaseTable, registry=registry()):
    pass


class Job(JobBase, table=True):
    __tablename__ = "test_lock_example_job"
    status: str = Field(default="draft", max_length=16)
    note: str = Field(default="", max_length=80)
    remark: str = Field(default="", max_length=80)
    price: Decimal = Field(default=Decimal(0), max_digits=6, decimal_places=2)
    cost: Decimal = Field(default=Decimal(0), max_digits=6, decimal_places=2)
    margin: Decimal = Field(default=Decimal(0), max_digits=6, decimal_places=2)
    rules: ClassVar[Rules] = Rules(
        LockedFields("job.a-terms", "status", {"draft", "review"}, ("price", "note"), says="Agree terms first."),
        LockedFields("job.b-note", "status", {"draft"}, ("note",), says="Write the note in draft."),
        Invariant("job.ceiling", col("price") <= Decimal(900), says="A job costs at most 900."),
        Transitions(
            "job.flow",
            "status",
            initial="draft",
            moves={
                ("draft", "review"): None,
                ("review", "agreed"): Permission("job.agree", EDITOR),
                ("agreed", "draft"): None,
            },
            says="A job is reviewed before it is agreed.",
        ),
        Derived("job.margin", "margin", col("price") - col("cost"), says="Margin is price less cost."),
    )


ROW = {"status": "agreed", "note": "old", "price": "500.00"}
EDIT = {"price": "400"}


def example(name, changes, expected="conflict", *, before=ROW, rule="job.a-terms", operation="update", grants=(), values=None):
    outcome = {"outcome": "accepted"} if expected == "accepted" else {"outcome": "refused", "reason": expected}
    return dict(
        id=name,
        ruleId=rule,
        operation=operation,
        **({} if operation == "create" else {"before": before}),
        changes=changes,
        grants=list(grants),
        status="confirmed",
        expected=outcome if values is None else {**outcome, "values": values},
    )


def report(cases, model=Job):
    return _table_coverage([(model.__table__, declared_rules(model))], cases, formula_plans(model))


def credit(cases, lock="job.a-terms"):
    return {row["from"]: row["confirmed"] for row in report(cases)["field_locks"] if row["ruleId"] == lock}


def contradicted(cases, lock="job.a-terms"):
    found = [row for row in report(cases).get("lock_disagreements", ()) if row["ruleId"] == lock]
    return {row["exampleId"]: (row["from"], row["fields"], row["expected"], row["lockDecision"]) for row in found}


def test_each_lock_asks_for_one_example_in_each_state_of_its_graph():
    rows = report([example("agreed", EDIT), dict(example("draft", EDIT, "accepted", before={**ROW, "status": "draft"}), status="proposed")])
    assert rows["field_locks"][:3] == [
        {
            "ruleId": "job.a-terms",
            "field": "status",
            "from": "agreed",
            "expected": "refused",
            "reason": "conflict",
            "description": "a change to note or price while status is 'agreed'",
            "confirmed": ["agreed"],
            "proposed": [],
        },
        {
            "ruleId": "job.a-terms",
            "field": "status",
            "from": "draft",
            "expected": "accepted",
            "description": "a change to note or price while status is 'draft'",
            "confirmed": [],
            "proposed": ["draft"],
        },
        {
            "ruleId": "job.a-terms",
            "field": "status",
            "from": "review",
            "expected": "accepted",
            "description": "a change to note or price while status is 'review'",
            "confirmed": [],
            "proposed": [],
        },
    ]
    assert [(r["ruleId"], r["from"], r["expected"], r["description"]) for r in rows["field_locks"][3:]] == [
        ("job.b-note", "agreed", "refused", "a change to note while status is 'agreed'"),
        ("job.b-note", "draft", "accepted", "a change to note while status is 'draft'"),
        ("job.b-note", "review", "refused", "a change to note while status is 'review'"),
    ]
    assert "lock_disagreements" not in rows


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(example("equal-value", {"price": "500", "note": " old "}, "accepted"), id="equal-values"),
        pytest.param(example("other-field", {"remark": "new"}, "accepted"), id="a-field-the-lock-does-not-name"),
        pytest.param(example("no-state", EDIT, before={"price": "500.00"}), id="unknown-state"),
        pytest.param(example("no-old-value", EDIT, before={"status": "agreed"}), id="unknown-old-value"),
        pytest.param(example("unknown-beside-equal", {**EDIT, "note": "old"}, before={"status": "agreed", "note": "old"}), id="unknown-beside-equal"),
        pytest.param(example("no-such-move", {**EDIT, "status": "review"}), id="the-graph-has-no-such-move"),
        pytest.param(
            example("no-grant", {**EDIT, "status": "agreed"}, "accepted", before={**ROW, "status": "review"}), id="the-move-needs-a-grant"
        ),
        pytest.param(example("with-a-move", {**EDIT, "status": "draft"}), id="a-change-with-a-move"),
        pytest.param(example("move-alone", {"status": "draft"}, "accepted"), id="a-move-alone"),
        pytest.param(example("create", EDIT, "accepted", operation="create"), id="create"),
        pytest.param(example("archive", EDIT, "accepted", operation="archive"), id="archive"),
        pytest.param(example("no-permission", EDIT, "permission_denied"), id="another-refusal"),
        pytest.param(example("ceiling", EDIT, rule="job.ceiling"), id="an-example-of-another-rule"),
        pytest.param(example("other-value", EDIT, "accepted", before={**ROW, "status": "draft"}, values={"price": "1"}), id="another-saved-value"),
        pytest.param(example("other-state", EDIT, "accepted", before={**ROW, "status": "draft"}, values={"status": "review"}), id="another-saved-state"),
        pytest.param(example("unknown-status", EDIT, before={**ROW, "status": "lost"}), id="a-state-the-graph-does-not-have"),
    ],
)
def test_an_example_that_shows_nothing_about_the_lock_neither_counts_nor_disagrees(case):
    assert credit([case]) == {"agreed": [], "draft": [], "review": []}
    assert contradicted([case]) == {}


def test_a_known_change_counts_beside_a_field_whose_old_value_is_unknown():
    known = example("known", {**EDIT, "note": "new"}, before={"status": "agreed", "note": "old"})
    kept = example("kept", EDIT, "accepted", before={**ROW, "status": "review"}, values={"status": "review", "price": "400.00", "margin": "1.00"})
    assert credit([known, kept]) == {"agreed": ["known"], "draft": [], "review": ["kept"]}


def test_an_outcome_the_lock_does_not_give_is_a_disagreement():
    review = {**ROW, "status": "review"}
    cases = [
        example("accepted", EDIT, "accepted"),
        example("a-row-condition", {"price": "901"}, "validation_failed", rule="job.ceiling"),
        example("another-rule", {**EDIT, "note": "new"}, "accepted", rule="job.margin"),
        example("with-a-move", {**EDIT, "status": "agreed"}, "accepted", before=review, grants=["job.agree"], rule="job.flow"),
        example("equal-value", {"price": "500"}),
        example("editable", EDIT, before=review),
        # Another rule can refuse what this lock accepts.
        example("another-refusal", EDIT, before=review, rule="job.flow"),
        # The new margin does not fit its column, and a save calculates before a lock judges.
        example("no-fit", {"price": "-9999"}, "validation_failed", rule="job.margin", before={**ROW, "cost": "9999"}),
    ]
    assert contradicted(cases) == {
        "accepted": ("agreed", ["price"], "accepted", "conflict"),
        "a-row-condition": ("agreed", ["price"], "validation_failed", "conflict"),
        "another-rule": ("agreed", ["note", "price"], "accepted", "conflict"),
        "with-a-move": ("review", ["price"], "accepted", "conflict"),
        "equal-value": ("agreed", [], "conflict", "accepted"),
        "editable": ("review", ["price"], "conflict", "accepted"),
    }
    assert credit(cases) == {"agreed": [], "draft": [], "review": []}
    # Each lock judges on its own: the second one refuses a note that the first one accepts.
    note = example("note", {"note": "new"}, "accepted", before=review)
    assert credit([note])["review"] == ["note"]
    (row,) = report([note])["lock_disagreements"]
    assert row == {
        "ruleId": "job.b-note",
        "exampleId": "note",
        "exampleRuleId": "job.a-terms",
        "status": "confirmed",
        "field": "status",
        "from": "review",
        "fields": ["note"],
        "moved": False,
        "expected": "accepted",
        "lockDecision": "conflict",
    }
    both = report([example("z", {"note": "new"}, "accepted"), example("a", {"note": "new"}, "accepted")])
    assert [(r["ruleId"], r["exampleId"]) for r in both["lock_disagreements"]] == [
        ("job.a-terms", "a"),
        ("job.a-terms", "z"),
        ("job.b-note", "a"),
        ("job.b-note", "z"),
    ]


def one_save(case):
    """A published case an example can show: one update of a stored row, as a request sends it.
    The examples' schema has no whole number beyond 2**53 - 1."""
    values = [v for step in case["steps"] for v in step.get("update", {}).values()]
    fits = all(v == v.strip() if isinstance(v, str) else v is None or abs(v) < 2**53 for v in values)
    return len(case["steps"]) == 1 and "update" in case["steps"][0] and fits


@pytest.mark.parametrize("case", [pytest.param(c, id=c["name"]) for c in filter(one_save, CASES["decisions"])])
def test_one_save_is_decided_as_the_contract_says(case):
    model = service([CASES["rules"][name] for name in case["rules"]]).model
    rules = {rule["id"]: rule for rule in declared_rules(model)}
    columns, editable = _example_columns(model.__table__, {})
    shown = example("case", case["steps"][0]["update"], before=case["stored"])
    checked = _checked_examples([shown], editable, columns, False)
    if case["outcome"] == "invalid":  # Its column cannot hold the value, so no lock is asked.
        assert checked == []
        return
    ((_, rows),) = checked
    refusing = set()
    for lock in locks_of(rules.values()):
        graph = graph_of(lock, rules)
        decision = lock_decision(lock, graph, shown, rows)
        if decision is None:  # The graph refuses the move before a lock is asked.
            refusing.add(graph["id"])
        elif decision.outcome == "conflict":
            refusing.add(lock["id"])
    assert bool(refusing) is (case["outcome"] == "refused")
    assert case.get("refusedBy") in {None, *refusing}


class Create(BaseSchema):
    status: str = "draft"
    price: Decimal
    cost: Decimal = Decimal(0)


class Patch(BaseUpdateSchema):
    price: Decimal


class Jobs(BaseService[Job, Create, Patch]):
    model = Job


def test_a_service_refuses_in_the_order_the_disagreements_assume(terp_db_url, terp_validate_writes):
    """The lock before a row condition, and a calculation that does not fit before the lock."""
    engine = create_engine(terp_db_url)
    row = Job(status="agreed", price=Decimal(500), cost=Decimal(9999), margin=Decimal(-9499))
    try:
        Job.__table__.create(engine)
        with engine.begin() as connection:
            connection.execute(insert(Job.__table__).values(**row.model_dump()))
        for price, error, code in ((901, ConflictError, "job.a-terms"), (-9999, ValidationFailedError, "validation_failed")):
            with writer(engine, app=ticket_app(Jobs)) as session, pytest.raises(error) as refusal:
                with write_transaction(session):
                    Jobs().update(session, row.id, Patch(version=row.version, price=Decimal(price)))
            assert refusal.value.details[0].code == code
        with Session(engine) as session:
            assert session.get(Job, row.id).price == 500
    finally:
        engine.dispose()


def test_the_report_words_a_disagreement_and_never_calls_a_bare_lock_covered():
    cases = [
        example("agreed", EDIT, "accepted", rule="job.ceiling"),
        example("equal", {"price": "500"}),
        example("move", {**EDIT, "status": "review"}, "accepted", before={**ROW, "status": "draft"}),
    ]
    code, message, result = render_examples(report(cases), "note: ")
    assert code == 0 and result["examples_state"] == "disagreements"
    assert (
        "job.a-terms: agreed (confirmed, for job.ceiling) expects accepted on a save that changes price "
        "and finds status at 'agreed'. The field lock indicates conflict."
    ) in message
    assert "changes no protected field and finds status at 'agreed'. The field lock indicates accepted." in message
    assert "changes price, moves status and finds status at 'draft'. The field lock indicates conflict." in message
    assert (
        "job.b-note: No confirmed example for a change to note while status is 'draft'. Expected outcome: accepted."
    ) in message
    locks = {name: rows if name == "field_locks" else [] for name, rows in report([]).items()}
    assert render_examples(locks, "")[2]["examples_state"] == "gaps"
    for row in locks["field_locks"]:
        row["confirmed"] = ["shown"]
    assert render_examples(locks, "")[2]["examples_state"] == "covered"


@pytest.mark.parametrize("rows", [[], [{"ruleId": "job.a-terms"}]])
def test_a_list_of_disagreements_without_words_is_refused(rows):
    with pytest.raises(ValueError, match="No words for later_disagreements"):
        render_examples({**report([]), "later_disagreements": rows}, "")


def test_a_kind_the_check_does_not_handle_is_refused():
    rules = [dict(declared_rules(Job)[0], id="job.later", kind="later")]
    with pytest.raises(ValueError, match="does not handle the rule kind 'later' of job.later"):
        _table_coverage([(Job.__table__, rules)], [], {})


MODEL = """
from typing import ClassVar
from sqlmodel import Field
from terp.core import BaseTable, LockedFields, Rules, Transitions

class Ticket(BaseTable, table=True):
    stage: str = Field(default="open", max_length=32)
    summary: str = Field(max_length=80)
    rules: ClassVar[Rules] = Rules(
        Transitions("ticket.flow", "stage", initial="open", moves={("open", "closed"): None}, says="Closing ends it."),
        LockedFields("ticket.terms", "stage", {"open"}, ("summary",), says="Write the summary while it is open."),
    )
"""


def ticket_project(root):
    models = root / "app/modules/tickets/models.py"
    models.parent.mkdir(parents=True)
    for folder in (models.parent, models.parent.parent, models.parent.parent.parent):
        (folder / "__init__.py").touch()
    models.write_text(MODEL)


def recorded(name, stage, expected, *, changes=None, rule="ticket.terms"):
    row = example(name, changes or {"summary": "new"}, expected, before={"stage": stage, "summary": "old"}, rule=rule)
    del row["status"]
    return {**row, "contentHash": example_content_hash(row)}


def test_the_command_covers_a_lock_only_with_confirmed_examples(tmp_path):
    def verify():
        (check,) = json.loads(cli(tmp_path, "verify", "--only", "rule-examples", "--format", "json"))["checks"]
        return check

    assert verify_examples(tmp_path, "")[2]["field_locks"] == []
    ticket_project(tmp_path)
    moves = [
        recorded("ticket.close", "open", "accepted", changes={"stage": "closed"}, rule="ticket.flow"),
        recorded("ticket.unknown", "open", "conflict", changes={"stage": "lost"}, rule="ticket.flow"),
    ]
    edits = [recorded("ticket.edit", "open", "accepted"), recorded("ticket.late", "closed", "conflict")]
    write(tmp_path, moves + edits)
    approvals(tmp_path, moves)
    check = verify()
    assert check["examples_state"] == "gaps"
    assert [(r["from"], r["confirmed"], r["proposed"]) for r in check["field_locks"]] == [
        ("closed", [], ["ticket.late"]),
        ("open", [], ["ticket.edit"]),
    ]
    approvals(tmp_path, moves + edits)
    assert verify()["examples_state"] == "covered"


def test_a_report_the_command_cannot_word_fails_the_check(tmp_path, monkeypatch):
    from terp.cli import rule_examples

    monkeypatch.setattr(rule_examples, "_inspect_json", lambda *args: {"later_disagreements": [{}]})
    Path(tmp_path / "rules-surface.json").touch()
    code, message, result = verify_examples(tmp_path, "")
    assert (code, result) == (1, {"examples_state": "unreadable"})
    assert "No words for later_disagreements" in message
