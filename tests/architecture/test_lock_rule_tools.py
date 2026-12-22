"""The tools that cannot judge a field lock measure the other rules and name each lock they leave out."""

import json
from types import SimpleNamespace

import pytest
from sqlalchemy import inspect

from terp.cli import rule_mutation, rule_operation_tests
from terp.cli.rule_mutants import edits, normal_form
from terp.cli.rule_mutation_evidence import pure_cases, result
from terp.cli.rule_operation_worker import OperationProbe
from terp.core.rules import declared_rules, rule_content_hash

from .test_lock_rule_examples import Job, ticket_project
from .test_rules_surface_review import cli

RULES = {rule["id"]: rule for rule in declared_rules(Job)}
LOCKS = [
    {"ruleId": key, "contentHash": RULES[key]["contentHash"], "reason": "field_lock"}
    for key in ("job.a-terms", "job.b-note")
]


@pytest.fixture
def job_app(tmp_path, monkeypatch):
    """A project that declares Job, and the rules each operation replay was asked for."""
    table = Job.__table__
    entry = dict(name=table.name, schema=table.schema, model="Job", rules=[*RULES.values()], traits={"soft_delete": False})
    # Not in order of rule ID, as a schema with several tables is not either.
    entry["rules"].reverse()
    monkeypatch.setattr(rule_mutation, "project_schema", lambda *args, **kw: dict(tables=[entry], unimported_models=[]))
    monkeypatch.setattr(rule_mutation, "SQLModel", SimpleNamespace(_sa_registry=SimpleNamespace(mappers=[inspect(Job)])))
    replayed = []
    monkeypatch.setattr(rule_mutation, "replay", lambda root, tests, rule, *args: replayed.append(rule["id"]))
    (tmp_path / "test_app.py").touch()
    return tmp_path, replayed


def test_mutation_measures_the_other_rules_and_lists_each_lock(job_app):
    root, replayed = job_app
    report = rule_mutation.measure(root, operation_tests=["test_app.py"])
    assert [rule["ruleId"] for rule in report["rules"]] == ["job.ceiling", "job.flow", "job.margin"]
    assert all(rule["mutations"] for rule in report["rules"])
    assert report["notMeasured"] == LOCKS
    assert sorted(replayed) == ["job.ceiling", "job.flow", "job.margin"]


def test_a_lock_can_be_selected_alone_and_nothing_runs_for_it(job_app):
    root, replayed = job_app
    report = rule_mutation.measure(root, ["job.b-note"], operation_tests=["test_app.py"])
    assert (report["rules"], report["counts"], report["notMeasured"]) == ([], {}, LOCKS[1:])
    assert replayed == []


def test_a_comparison_lists_only_a_lock_that_changed(job_app):
    root, _ = job_app
    before = {**RULES["job.a-terms"], "says": "Agree the terms."}
    before["contentHash"] = rule_content_hash(before)
    previous = root / "previous.json"
    previous.write_text(json.dumps({"schemaVersion": 1, "rules": [before, *(rule for key, rule in RULES.items() if key != before["id"])]}))
    report = rule_mutation.measure(root, previous=previous)
    assert (report["rules"], report["notMeasured"]) == ([], LOCKS[:1])


def test_the_command_says_which_check_covers_a_lock(tmp_path):
    ticket_project(tmp_path)
    every = cli(tmp_path, "rules", "mutate", "--all")
    assert "ticket.flow\n  moves.0.remove" in every
    line = "ticket.terms  not measured. No edits are made to a field lock. Run terp verify --only rule-examples for the examples it needs."
    assert line in every
    assert cli(tmp_path, "rules", "mutate", "--rule", "ticket.terms") == f"{line}\nAdvisory mutation counts {{}}\n"
    report = json.loads(cli(tmp_path, "rules", "mutate", "--rule", "ticket.terms", "--format", "json"))
    assert [row["ruleId"] for row in report["notMeasured"]] == ["ticket.terms"]


@pytest.mark.parametrize("kind", ["locked_fields", "later"])
@pytest.mark.parametrize(
    "use",
    [
        pytest.param(lambda rule: list(edits(rule)), id="edits"),
        pytest.param(lambda rule: normal_form(rule, rule["body"]), id="normal-form"),
        pytest.param(lambda rule: pure_cases(rule, [], None, set(), False), id="pure-cases"),
        pytest.param(lambda rule: result(rule, rule["body"], {}), id="result"),
        pytest.param(lambda rule: rule_mutation._question(rule, rule["body"], None, [], {}, set()), id="question"),
        pytest.param(lambda rule: rule_operation_tests.replay(None, [], rule, [], [{"edit": "x", "state": "survived"}]), id="replay"),
        pytest.param(lambda rule: OperationProbe({"id": rule["id"], "kind": rule["kind"]}), id="worker"),
    ],
)
def test_no_mutation_step_takes_a_kind_for_another(use, kind, monkeypatch):
    # The replay refuses before it starts a test process.
    monkeypatch.setattr(rule_operation_tests, "_run", lambda *args: pytest.fail("a test process started"))
    with pytest.raises(ValueError, match=f"does not handle the rule kind '{kind}' of job.a-terms"):
        use({**RULES["job.a-terms"], "kind": kind})
