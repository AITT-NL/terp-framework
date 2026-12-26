"""The ``decision-examples`` check: verified is what a run at this revision shows (ADR 0236).

Each case is a small project on disk: the check composes it in a process of its own, reads
its examples and their confirmations, and runs its tests marked ``terp_decision_example``.
"""

from __future__ import annotations

import json
import pathlib
from typing import Any

import pytest

from terp.cli.decision_examples import decision_rows, verify_decision_examples
from terp.cli.rule_examples import _example_rows, read_examples
from terp.core._rule_records import example_content_hash

_MODULE = '''
from fastapi import APIRouter

from terp.core import Custom, Decisions, ModuleSpec, Policy
from terp.core.operations import OperationDefinition
from terp.core.routing import operation, route_policy

ESTIMATE = OperationDefinition("quotes.estimate", "Estimate freight by weight")
RUSH = OperationDefinition("quotes.rush", "Price a rush order")
READ = route_policy(Policy.public(reason="a decision example's test project"))


def freight_for(weight: int) -> int:
    return weight * FACTOR


def rush_for(weight: int) -> int:
    return weight * 3


router = APIRouter()


@router.get("/estimate")
@operation(ESTIMATE)
@READ
def estimate(weight: int = 1) -> dict:
    return {"freight": freight_for(weight)}


@router.get("/rush")
@operation(RUSH)
@READ
def rush(weight: int = 1) -> dict:
    return {"price": rush_for(weight)}


FREIGHT = Custom("quotes.freight", says="Freight is twice the weight.", operation=ESTIMATE,
                 implementation=freight_for)
RUSHED = Custom("quotes.rush", says="A rush order costs three times the weight.", operation=RUSH,
                implementation=rush_for)
module = ModuleSpec(name="quotes", router=router, policy=Policy.default(), decisions=DECISIONS)
'''

_MAIN = '''
from terp.core import ControlPlane, create_app
from terp.core.operations import OperationCatalog

from app.modules.quotes.module import ESTIMATE, RUSH, module


def build():
    return create_app([module], control_plane=ControlPlane(operations=OperationCatalog(operations=(ESTIMATE, RUSH))))
'''

_TEST = '''
import pytest
from fastapi.testclient import TestClient

from app.main import build
from terp.core.testing import decision_examples, run_decision_example


@pytest.mark.parametrize("example", decision_examples())
def test_decision_example(example):
    app = build()
    BODY
'''

_RUN = "run_decision_example(app, TestClient(app), example)"


def _example(key: str, decision: str, weight: int, values: dict[str, int]) -> dict[str, Any]:
    record = {"id": key, "decisionId": decision, "request": {"query": {"weight": weight}}, "grants": [],
              "expected": {"outcome": "accepted", "values": values}}
    return dict(record, contentHash=example_content_hash(record))


TEN = _example("quotes.freight-of-ten", "quotes.freight", 10, {"freight": 20})
GUESS = _example("quotes.rush-guess", "quotes.rush", 1, {"price": 99})
TWO = _example("quotes.rush-of-two", "quotes.rush", 2, {"price": 6})
UNREADABLE = {"decision_examples_state": "unreadable", "decision_states": []}


def write_project(root: pathlib.Path, *, factor: int = 2, decisions: str = "Decisions(FREIGHT, RUSHED)",
                  body: str | None = _RUN, examples: list[dict[str, Any]] | None = None,
                  confirmed: tuple[dict[str, Any], ...] = (TEN,)) -> pathlib.Path:
    package = root / "app/modules/quotes"
    package.mkdir(parents=True, exist_ok=True)
    for init in (root / "app", root / "app/modules", package):
        (init / "__init__.py").touch()
    module = _MODULE.replace("FACTOR", str(factor)).replace("DECISIONS", decisions)
    (package / "module.py").write_text(module, encoding="utf-8")
    (root / "app/main.py").write_text(_MAIN, encoding="utf-8")
    (root / "conftest.py").touch()  # the project root on the tests' import path
    if body is not None:
        (root / "tests").mkdir(exist_ok=True)
        (root / "tests/test_decisions.py").write_text(_TEST.replace("BODY", body), encoding="utf-8")
    document = {"schemaVersion": 1, "examples": [TEN, GUESS] if examples is None else examples}
    (root / "rules-examples.json").write_text(json.dumps(document), encoding="utf-8")
    approvals = [{"subject": "example", "id": e["id"], "contentHash": e["contentHash"], "outcome": "confirmed",
                  "approvedBy": "Example owner", "approvedAt": "2026-12-01T12:00:00Z"} for e in confirmed]
    (root / "rules-approvals.json").write_text(json.dumps({"schemaVersion": 1, "approvals": approvals}),
                                              encoding="utf-8")
    return root


def states(fields: dict[str, Any]) -> dict[str, tuple[str, list[tuple[str, str, str]]]]:
    return {s["id"]: (s["state"], [(e["id"], e["status"], e["outcome"]) for e in s["examples"]])
            for s in fields["decision_states"]}


def test_a_confirmed_example_that_passes_verifies_its_decision(tmp_path):
    code, message, fields = verify_decision_examples(write_project(tmp_path), "note: ")
    assert code == 0, message
    assert fields["decision_examples_state"] == "described"
    assert states(fields) == {
        "quotes.freight": ("verified", [("quotes.freight-of-ten", "confirmed", "passed")]),
        "quotes.rush": ("described", [("quotes.rush-guess", "proposed", "answered otherwise")]),
    }
    assert message.startswith("1 of 2 decision(s) made in code verified by their confirmed examples")
    assert "described, with no confirmed example: quotes.rush" in message
    # A proposed example whose call answered otherwise is its owner's question, not the check's failure.
    assert (
        "Proposed examples whose call answered otherwise, for their owner to decide whether the example "
        "or the code is right:\n  - quotes.rush-guess (proposed, for quotes.rush): its call answered other "
        "than its owner expects"
    ) in message
    assert "not done" not in message


def test_a_proposed_example_whose_test_is_not_done_is_code_to_write_not_a_question(tmp_path):
    """Its test failed before the call's answer was checked, so the owner is asked nothing."""
    body = f"{_RUN} if example.id != 'quotes.rush-guess' else pytest.fail('not written yet')"
    code, message, fields = verify_decision_examples(write_project(tmp_path, body=body), "note: ")
    assert code == 0, message
    assert states(fields)["quotes.rush"] == ("described", [("quotes.rush-guess", "proposed", "failed")])
    assert (
        "Proposed examples whose test is not done, code to write rather than a question for their owner:\n"
        "  - quotes.rush-guess (proposed, for quotes.rush): its test failed before or after the answer was checked"
    ) in message
    assert "for their owner to decide" not in message


def test_every_decision_verified_is_the_state_the_check_names(tmp_path):
    project = write_project(tmp_path, examples=[TEN, TWO], confirmed=(TEN, TWO))
    code, message, fields = verify_decision_examples(project, "note: ")
    assert (code, fields["decision_examples_state"]) == (0, "verified"), message
    assert message == "2 of 2 decision(s) made in code verified by their confirmed examples at this revision"
    assert {key: state for key, (state, _) in states(fields).items()} == {
        "quotes.freight": "verified", "quotes.rush": "verified"}


def test_the_code_changed_under_an_unchanged_revision_is_what_the_run_catches(tmp_path):
    code, message, fields = verify_decision_examples(write_project(tmp_path, factor=3), "note: ")
    assert (code, fields["decision_examples_state"]) == (1, "failing")
    assert message.startswith("1 confirmed decision example(s) did not pass:")
    assert "quotes.freight-of-ten (confirmed, for quotes.freight): its call answered other than its owner expects" in message
    assert states(fields)["quotes.freight"] == (
        "described", [("quotes.freight-of-ten", "confirmed", "answered otherwise")])


@pytest.mark.parametrize(
    ("body", "said"),
    [
        ("pass", "its test passed without run_decision_example checking the answer"),
        ("pytest.skip('later')", "its test was skipped"),
        (None, "no test ran it; parametrize a test with decision_examples() and call run_decision_example "
         "(terp guide rule-examples)"),
    ],
)
def test_a_confirmed_example_no_test_checked_is_not_evidence(tmp_path, body, said):
    code, message, fields = verify_decision_examples(write_project(tmp_path, body=body), "note: ")
    assert (code, fields["decision_examples_state"]) == (1, "failing")
    assert f"quotes.freight-of-ten (confirmed, for quotes.freight): {said}" in message
    assert states(fields)["quotes.freight"][0] == "described"


def test_a_decision_with_no_examples_is_described_and_runs_nothing(tmp_path):
    project = write_project(tmp_path, body="raise SystemExit('never run')", examples=[], confirmed=())
    code, message, fields = verify_decision_examples(project, "note: ")
    assert (code, fields["decision_examples_state"]) == (0, "described"), message
    assert states(fields) == {"quotes.freight": ("described", []), "quotes.rush": ("described", [])}
    (project / "rules-examples.json").unlink()
    assert verify_decision_examples(project, "note: ")[0] == 0


def test_an_app_with_no_decision_made_in_code_is_a_note(tmp_path):
    project = write_project(tmp_path, decisions="Decisions.selective()", examples=[], confirmed=())
    assert verify_decision_examples(project, "note: ") == (
        0, "note: no module names a decision made in code (terp guide business-rules)",
        {"decision_examples_state": "not_applicable", "decision_states": []})


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"examples": [dict(TEN, decisionId="quotes.elsewhere")]},
         "Could not read the decision examples. rules-examples.json: quotes.freight-of-ten names "
         "'quotes.elsewhere', which is no decision made in code of the app"),
        ({"examples": [TEN, dict(GUESS, id=TEN["id"])]},
         "Could not read the decision examples. Duplicate example ID 'quotes.freight-of-ten'"),
        ({"examples": [dict(TEN, expected={"outcome": "accepted", "values": {"freight": 21}})]},
         "1 decision example(s) changed since their revision was written:\n  - quotes.freight-of-ten: update "
         "its contentHash to sha256:"),
        ({"body": "SYNTAX ERROR"}, "The decision examples' tests could not be run:"),
    ],
)
def test_what_the_check_cannot_trust_is_red_and_says_why(tmp_path, change, said):
    code, message, fields = verify_decision_examples(write_project(tmp_path, **change), "note: ")
    assert (code, fields) == (1, UNREADABLE)
    assert message.startswith(said), message


def test_an_app_that_does_not_compose_is_red(tmp_path):
    project = write_project(tmp_path, decisions="Decisions('quotes.no-such-rule')")
    code, message, fields = verify_decision_examples(project, "note: ")
    assert (code, fields) == (1, UNREADABLE)
    assert message.startswith("The app's decision sets disagree with what it declares")
    assert "quotes.no-such-rule" in message
    project = write_project(tmp_path, decisions="undefined_name")
    code, message, fields = verify_decision_examples(project, "note: ")
    assert (code, fields) == (1, UNREADABLE)
    assert message.startswith("The app's decisions could not be inspected:")
    assert "NameError" in message


# --------------------------------------------------------------------------- #
# the rule examples beside them
# --------------------------------------------------------------------------- #
RULE_CASE = {"id": "quotes.at-limit", "ruleId": "quotes.ceiling", "operation": "create",
             "changes": {"discount_pct": "25.00"}, "grants": [], "expected": {"outcome": "accepted"}}
RULE_CASE = dict(RULE_CASE, contentHash=example_content_hash(RULE_CASE))


def test_the_rule_examples_reader_passes_over_a_decision_example(tmp_path):
    document = {"schemaVersion": 1, "examples": [RULE_CASE, TEN]}
    (tmp_path / "rules-examples.json").write_text(json.dumps(document), encoding="utf-8")
    assert [row["id"] for row in read_examples(tmp_path, {"quotes.ceiling"})] == ["quotes.at-limit"]
    assert [row["id"] for row in decision_rows(tmp_path, {"quotes.freight": {}})] == ["quotes.freight-of-ten"]
    # One id space for both: a decision example cannot take a rule example's id.
    with pytest.raises(ValueError, match="Duplicate example ID 'quotes.at-limit'"):
        _example_rows({"examples": [RULE_CASE, dict(TEN, id="quotes.at-limit")]}, {"quotes.ceiling"}, {})


def test_the_check_runs_in_full_and_release_after_the_decisions_check(monkeypatch, tmp_path):
    from terp.cli.verify import PROFILES
    from terp.cli.verify_checks import DECISION_EXAMPLES, DECISIONS, run_named_check

    for checks in (PROFILES["full"], PROFILES["release"]):
        assert checks.index(DECISIONS) < checks.index(DECISION_EXAMPLES)
    seen = []
    monkeypatch.setattr("terp.cli.decision_examples.verify_decision_examples",
                        lambda root, note: seen.append((root, note)) or (0, "ok", {}))
    assert run_named_check(DECISION_EXAMPLES, tmp_path, "full", "note: ") == (0, "ok", {})
    assert seen == [(tmp_path, "note: ")]


def test_the_guide_teaches_the_examples_the_helpers_and_the_check():
    from terp.cli import guide, guide_topics
    from terp.cli.verify_checks import DECISION_EXAMPLES

    assert "rule-examples" in guide_topics()
    text = " ".join(guide("rule-examples").split())
    for taught in ('"decisionId"', '{"given": 0, "field": "id"}', "decision_examples()",
                   "run_decision_example(app, client, example, grant=...)", f"uv run {DECISION_EXAMPLES.command}"):
        assert taught in text
