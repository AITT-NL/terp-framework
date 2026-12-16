"""Owner examples distinguish a legal status change, a missing grant and a conflict."""

import json
from pathlib import Path
from shutil import copyfile

from sqlalchemy import Column, MetaData, String, Table

from terp.cli.rule_examples import _table_coverage, verify_examples
from terp.core.rules import example_content_hash

from .test_rule_examples import approvals, write
from .test_rules_surface_review import cli, fixture_rules


def test_worked_quote_moves_are_advisory_until_the_exact_examples_are_confirmed(
    tmp_path,
):
    app = Path(__file__).resolve().parents[2] / "apps/example"
    for relative in ("app/modules/quotes/models.py", "control_plane/modules/quotes.py"):
        target = tmp_path / relative
        target.parent.mkdir(parents=True)
        for folder in target.parents:
            if folder == tmp_path:
                break
            (folder / "__init__.py").touch()
        copyfile(app / relative, target)
    examples = json.loads((app / "rules-examples.json").read_text())["examples"]
    write(tmp_path, examples)

    def verify():
        code, message, result = verify_examples(tmp_path, "")
        assert code == 0, message
        return message, result

    message, result = verify()
    assert result["examples_state"] == "gaps"
    assert "moving status from 'draft' to 'approved' without quotes.approve" in message
    assert "Expected outcome: refused (permission_denied)" in message
    assert (
        "an undeclared move of status from 'draft'. Expected outcome: refused (conflict)"
        in message
    )
    rows = result["transitions"]
    assert len(rows) == 8
    assert all(not row["confirmed"] and len(row["proposed"]) == 1 for row in rows)
    null_rows = result["null_tests"]
    assert [(r["state"], r["proposed"], r["confirmed"]) for r in null_rows] == [
        ("null", ["quotes.approve-active"], []),
        ("present", ["quotes.archive-approved", "quotes.archive-ordered"], []),
    ]
    text_rows = result["text_comparisons"]
    assert [
        (r["state"], r["expected"], r["proposed"], r["confirmed"]) for r in text_rows
    ] == [
        ("equal", "accepted", ["quotes.archive-draft"], []),
        (
            "different",
            "refused",
            ["quotes.archive-approved", "quotes.archive-ordered"],
            [],
        ),
    ]
    assert all(
        (r["field"], r["operator"], r["literal"], r["path"])
        == ("status", "==", "draft", "condition.right")
        for r in text_rows
    )
    assert [
        (r["criterion"], r["proposed"], r["confirmed"]) for r in result["formulas"]
    ] == [
        ("all_inputs", ["quotes.margin-on-create"], []),
        ("partial_update", ["quotes.margin-after-cost-edit"], []),
    ]
    assert result["formula_disagreements"] == []
    approvals(tmp_path, examples)
    _, result = verify()
    assert result["examples_state"] == "covered"
    assert [r["confirmed"] for r in result["text_comparisons"]] == [
        r["proposed"] for r in text_rows
    ]
    assert {
        (
            r["from"],
            r.get("to"),
            r.get("permission"),
            r.get("reason", r["expected"]),
        ): r["confirmed"]
        for r in result["transitions"]
    } == {
        ("draft", "approved", "quotes.approve", "accepted"): ["quotes.approve"],
        ("draft", "approved", "quotes.approve", "permission_denied"): [
            "quotes.approve-without-grant"
        ],
        ("draft", None, None, "conflict"): ["quotes.order-draft"],
        ("approved", "draft", "quotes.approve", "accepted"): ["quotes.reopen"],
        ("approved", "draft", "quotes.approve", "permission_denied"): [
            "quotes.reopen-without-grant"
        ],
        ("approved", "ordered", "quotes.place", "accepted"): ["quotes.order"],
        ("approved", "ordered", "quotes.place", "permission_denied"): [
            "quotes.order-without-grant"
        ],
        ("approved", None, None, "conflict"): ["quotes.cancel-approved"],
    }
    move = next(e for e in examples if e["id"] == "quotes.approve")
    move["grants"].append("quotes.place")
    move["contentHash"] = example_content_hash(move)
    write(tmp_path, examples)
    report = json.loads(
        cli(tmp_path, "verify", "--only", "rule-examples", "--format", "json")
    )
    (check,) = report["checks"]
    assert report["ok"] and check["examples_state"] == "gaps"
    (uncovered,) = [r for r in check["transitions"] if not r["confirmed"]]
    assert uncovered["proposed"] == ["quotes.approve"]


def test_only_an_actual_changed_state_and_the_matching_reason_earn_credit():
    table = Table(
        "quote",
        MetaData(),
        Column("status", String(12), nullable=False),
        Column("note", String(10)),
    )
    rule = next(r for r in fixture_rules() if r["kind"] == "transitions")
    rule["body"]["moves"] = [
        {"from": "draft", "to": "approved", "permission": "quotes.approve"},
        {"from": "draft", "to": "held"},
        {"from": "draft", "to": "draft"},
    ]

    def case(
        name,
        target,
        reason=None,
        *,
        grants=(),
        start="draft",
        operation="update",
        values=None,
        **extra,
    ):
        expected = (
            {"outcome": "accepted"}
            if reason is None
            else {"outcome": "refused", "reason": reason}
        )
        if values is not None:
            expected["values"] = values
        return dict(
            id=name,
            ruleId=rule["id"],
            status="confirmed",
            operation=operation,
            before={"status": start},
            changes={"status": target, **extra},
            grants=list(grants),
            expected=expected,
        )

    cases = [
        case(
            "allowed",
            " approved ",
            grants=["quotes.approve"],
            values={"status": "approved"},
        ),
        case("unguarded", "held"),
        case("denied", "approved", "permission_denied", grants=["other"]),
        case("conflict", "cancelled", "conflict"),
        case("grant-absent", "approved"),
        case(
            "grant-present", "approved", "permission_denied", grants=["quotes.approve"]
        ),
        case("wrong-output", "held", values={"status": "draft"}),
        case("unguarded-denied", "held", "permission_denied"),
        case("declared-conflict", "approved", "conflict"),
        case("wrong-reason", "cancelled", "validation_failed"),
        case("create", "held", operation="create"),
        case("archive", "cancelled", "conflict", operation="archive"),
        case("self", "draft", "conflict"),
        case("from-elsewhere", "cancelled", "conflict", start="held"),
        case(
            "invalid-sibling", "cancelled", "conflict", note="too long for this column"
        ),
        case("blank", "  ", "conflict"),
        case("unknown-input", "held", spelling_error=True),
        case("overlong", "a" * 13, "conflict"),
        dict(case("missing-before", "held"), before={}),
        dict(case("no-status-change", "held"), changes={"note": "new"}),
    ]
    report = _table_coverage([(table, [rule])], cases, {})
    assert report["boundaries"] == report["historical_edits"] == []
    assert {
        i["exampleId"]: i["moveDecision"] for i in report["transition_disagreements"]
    } == {
        "grant-absent": "permission_denied",
        "unguarded-denied": "accepted",
        "declared-conflict": "permission_denied",
    }
    from terp.cli.rule_example_report import render_examples

    code, message, result = render_examples(report, "")
    assert (
        code == 0
        and result["examples_state"] == "disagreements"
        and "unguarded-denied" in message
    )
    assert [row["confirmed"] for row in report["transitions"]] == [
        ["allowed"],
        ["denied"],
        ["unguarded"],
        ["conflict"],
    ]
    for moves in ([], [{"from": "draft", "to": "draft"}]):
        rule["body"]["moves"] = moves
        assert _table_coverage([(table, [rule])], cases, {})["transitions"] == []


def test_transition_only_project_reports_applicability_through_the_cli(tmp_path):
    models = tmp_path / "app/modules/tickets/models.py"
    models.parent.mkdir(parents=True)
    for folder in (models.parent, models.parent.parent, models.parent.parent.parent):
        (folder / "__init__.py").touch()
    source = """
from typing import ClassVar
from sqlmodel import Field
from terp.core import BaseTable, Rules, Transitions

class Ticket(BaseTable, table=True):
    stage: str = Field(max_length=32)
    rules: ClassVar[Rules] = Rules(Transitions(
        "ticket.flow", "stage", initial="not applicable", moves=MOVES,
        says="A ticket may be put on hold.",
    ))
"""
    for moves, applicable, state in (
        ('{("not applicable", "held"): None}', True, "gaps"),
        ("{}", False, "not_applicable"),
    ):
        models.write_text(source.replace("MOVES", moves))
        doc = json.loads(
            cli(tmp_path, "verify", "--only", "rule-examples", "--format", "json")
        )
        (check,) = doc["checks"]
        assert (
            doc["ok"]
            and check["applicable"] is applicable
            and check["examples_state"] == state
        )
        assert len(check["transitions"]) == (2 if applicable else 0)
    models.write_text(source.replace("MOVES", '{("old", "closed"): None}'))
    (bounds,) = json.loads(
        cli(tmp_path, "verify", "--only", "rule-bounds", "--format", "json")
    )["checks"]
    assert bounds["transition_reachability"][0]["unreachable"] == ["closed", "old"]
    assert bounds["applicable"]
