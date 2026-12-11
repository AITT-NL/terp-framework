"""An operation detection needs a green original, a changed decision and a failing assertion."""

import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
import sys

import pytest
from sqlalchemy import JSON, Column, MetaData, Table, inspect

from terp.cli import rule_operation_tests as ops, rule_operation_worker as worker
from terp.cli.rule_mutants import edits
from terp.cli.rule_mutation import _grade
from terp.core._rule_invariants import BoundInvariant
from terp.core._rule_transitions import BoundTransitions
from terp.core._rule_expressions import DecimalColumn
from terp.core.errors import ConflictError
from terp.core import Invariant, Transitions, col
from .quote_rules.quote_app.modules.quotes.models import RuleQuote
from terp.core.rules import example_content_hash


def test_worker_tracks_only_the_expected_case_revision_and_operation(
    tmp_path, monkeypatch
):
    example = dict(
        id="demo.close",
        ruleId="demo.flow",
        operation="update",
        grants=[],
        before={"status": "open"},
        changes={"status": "closed"},
        expected={"outcome": "accepted"},
    )
    example["contentHash"] = example_content_hash(example)
    binding = BoundTransitions(
        Transitions(
            "demo.flow", "status", "open", {("open", "closed"): None}, "Can close."
        ),
        "docs",
        "status",
        False,
    )
    rule = binding.record()
    probe_request = dict(
        id=rule["id"],
        hash=rule["contentHash"],
        kind=rule["kind"],
        examples={example["id"]: example},
        tests=[],
    )
    item = SimpleNamespace(
        nodeid="test[close]", callspec=SimpleNamespace(params={"case": example})
    )
    unlinked = SimpleNamespace(nodeid="other")
    items = [item, unlinked]
    omitted = []
    config = SimpleNamespace(
        hook=SimpleNamespace(pytest_deselected=lambda items: omitted.extend(items))
    )
    change = next(edits(rule))
    probe = worker.OperationProbe(dict(probe_request, body=change.body))
    probe.pytest_collection_modifyitems(config, items)
    assert items == [item] and omitted == [unlinked]
    other = BoundTransitions(
        Transitions(
            "demo.other", "status", "open", {("open", "closed"): None}, "Can close."
        ),
        "docs",
        "status",
        False,
    )
    state = SimpleNamespace(
        has_identity=True, mapper=inspect(RuleQuote), object=RuleQuote()
    )
    monkeypatch.setattr(
        worker.commit_validation, "rule_input", lambda *a: ("open", "closed")
    )

    def call_with(active, fn):
        hook = active.pytest_runtest_call(item)
        next(hook)
        try:
            fn()
        finally:
            with pytest.raises(StopIteration):
                next(hook)

    def run_edit():
        assert other.apply(None, state) is True  # a declared move judges the write
        assert binding.apply(None, SimpleNamespace(has_identity=False)) is True
        with pytest.raises(ConflictError):
            binding.apply(None, state)

    call_with(probe, run_edit)
    assert probe.changed == probe.exercised == {item.nodeid}
    assert binding.apply(None, state) is True  # restored after this item
    original = worker.OperationProbe(dict(probe_request, body=None))
    original.pytest_collection_modifyitems(config, items)
    call_with(original, lambda: binding.apply(None, state))
    assert original.exercised == probe.exercised and not original.changed
    addition = list(edits(rule))[-1]
    add = worker.OperationProbe(dict(probe_request, body=addition.body))
    add.pytest_collection_modifyitems(config, items)
    call_with(add, lambda: binding.apply(None, state))
    assert add.exercised and not add.changed
    monkeypatch.setattr(
        worker.commit_validation, "rule_input", lambda *a: ("closed", "open")
    )
    # A different transition during the test must retain the original validator.
    with pytest.raises(ConflictError):
        call_with(add, lambda: binding.apply(None, state))
    assert not add.changed
    reverse = dict(example, before={"status": "closed"}, changes={"status": " open "})
    reverse["contentHash"] = example_content_hash(reverse)
    item.callspec.params["case"] = reverse
    add = worker.OperationProbe(
        dict(probe_request, body=addition.body, examples={reverse["id"]: reverse})
    )
    add.pytest_collection_modifyitems(config, items)
    call_with(add, lambda: binding.apply(None, state))
    assert add.changed == {item.nodeid}
    # Mapped SQL column names in the serialized body differ from ORM attributes.
    inv = BoundInvariant(
        Invariant("demo.limit", col("amount") <= 25, says="Apply the cap."),
        "docs",
        {"amount": DecimalColumn("gross", 4, 0, False)},
        {},
    )
    record = inv.record()
    mutant = next(edits(record)).body
    assert worker._edited(inv, mutant).rule.condition.arg.field == "amount"
    # Run the worker entry in process with one real pytest collection/report cycle.
    (tmp_path / "test_operation.py").write_text(
        "import pytest\n@pytest.mark.parametrize('case',["
        + repr(example)
        + "])\ndef test_operation(case):\n    assert case['operation']=='create'\n"
    )
    src, out = tmp_path / "request", tmp_path / "result"
    src.write_text(
        json.dumps(dict(probe_request, body=None, tests=["test_operation.py"]))
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "path", list(sys.path))
    worker.run(src, out)
    result = json.loads(out.read_text())
    observed = list(result["tests"].values())
    assert result["exit"] == 1 and len(observed) == 1
    assert observed[0] == dict(
        example="demo.close",
        call="assertion",
        setup="passed",
        teardown="passed",
        exercised=False,
        decisionChanged=False,
    )


def test_infrastructure_is_separate_from_assertion_evidence(tmp_path, monkeypatch):
    def row(call="passed", **extra):
        return (
            dict(
                setup="passed",
                teardown="passed",
                call=call,
                exercised=True,
                decisionChanged=True,
                example="e",
            )
            | extra
        )

    baseline = dict(
        tests={
            k: row()
            for k in (
                "kill",
                "live",
                "baseline-broken",
                "setup",
                "unexpected",
                "never",
                "different",
                "missed",
            )
        }
    )
    baseline["tests"]["baseline-broken"] = row("assertion")
    baseline["tests"]["skip"] = row("skipped")
    changed = dict(
        tests={
            "kill": row("assertion"),
            "live": row(),
            "baseline-broken": row("assertion"),
            "setup": row(teardown="failed"),
            "unexpected": row("failed"),
            "skip": row("skipped"),
            "never": row("assertion", decisionChanged=False),
            "different": row("assertion", example="another"),
            "missed": row(exercised=False),
        }
    )
    assert ops._compare(baseline, changed) == dict(
        detectedBy=["kill"],
        passed=["live"],
        incomplete=[
            "baseline-broken",
            "different",
            "missed",
            "never",
            "setup",
            "unexpected",
        ],
        skipped=["skip"],
    )
    path = tmp_path / "test_app.py"
    path.touch()
    with pytest.raises(ValueError, match="inside the app"):
        ops.validate_selectors(tmp_path, ["../test_app.py"])
    ops.validate_selectors(tmp_path, ["test_app.py::test_case"])

    def timeout(*args, **kw):
        raise subprocess.TimeoutExpired("pytest", 300)

    monkeypatch.setattr(ops.subprocess, "run", timeout)
    assert "timed out" in ops._run(tmp_path, {})["error"]
    monkeypatch.setattr(
        ops.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=1)
    )
    assert "test environment" in ops._run(tmp_path, {})["error"]

    def completed(args, **kw):
        Path(args[-1]).write_text('{"exit": 2, "tests": {}}')
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(ops.subprocess, "run", completed)
    assert "exit 2" in ops._run(tmp_path, {})["error"]
    binding = BoundTransitions(
        Transitions(
            "demo.flow", "status", "open", {("open", "closed"): None}, "Can close."
        ),
        "docs",
        "status",
        False,
    )
    rule = binding.record()

    def sample(data):
        rows = _grade(rule, [], None, [], {}, set())
        seq = iter(data)
        monkeypatch.setattr(ops, "_run", lambda *args: next(seq))
        ops.replay(
            tmp_path,
            ["test_app.py"],
            rule,
            [
                (
                    dict(
                        id="e",
                        operation="update",
                        status="proposed",
                        before={"status": "open"},
                        changes={"status": " closed "},
                    ),
                    ({"status": "open"}, {"status": "closed"}, {}),
                )
            ],
            rows,
        )
        return rows

    rows = sample([baseline, changed, dict(tests=baseline["tests"])])
    assert rows[0]["state"] == "detected" and rows[0]["proposed"] == ["e"]
    assert (
        rows[1]["state"] == "unresolved"
        and "No selected operation test" in rows[1]["operationEvidence"]["reason"]
    )
    good = dict(tests={"live": row()})
    rows = sample([good, good, good])
    assert [r["state"] for r in rows] == ["survived", "unresolved"]
    assert (
        "No selected case" in sample([dict(tests={})])[0]["operationEvidence"]["reason"]
    )
    rows = sample([dict(error="collection error", tests={})])
    assert rows[0]["operationEvidence"]["error"] == "collection error"
    first, second = _grade(rule, [], None, [], {}, set())
    first["state"] = "detected"
    monkeypatch.setattr(ops, "_run", lambda *args: good)
    ops.replay(tmp_path, ["test_app.py"], rule, [], [first, second])
    assert "operationEvidence" not in first
    ops.replay(tmp_path, ["test_app.py"], rule, [], [])


def test_probe_distinguishes_archives_and_matches_the_recorded_write(monkeypatch):
    from app.modules.quotes.models import Quote

    state = SimpleNamespace(has_identity=True, mapper=inspect(Quote), object=Quote())
    values = {"deleted_at": (None, None), "note": ("old", "new")}
    monkeypatch.setattr(
        worker.commit_validation, "rule_input", lambda _, __, field: values[field]
    )
    update = dict(operation="update", before={"note": "old"}, changes={"note": " new "})
    archive = dict(operation="archive", before={"note": "old"}, changes={})
    assert worker._matches_operation(update, None, state)
    assert not worker._matches_operation(archive, None, state)
    values["deleted_at"] = None, object()
    assert worker._matches_operation(archive, None, state)
    assert not worker._matches_operation(update, None, state)
    state.mapper = SimpleNamespace(
        local_table=Table("opaque", MetaData(), Column("data", JSON))
    )
    assert not worker._matches_operation(
        dict(archive, before={"data": {}}), None, state
    )


def test_recorded_expense_update_detects_a_relaxed_limit_on_the_real_write_path():
    from .test_rules_surface_review import cli

    root = Path(__file__).resolve().parents[1] / "fixtures/expense"
    report = json.loads(
        cli(
            root,
            "rules",
            "mutate",
            "--all",
            "--operation-test",
            "tests/test_expense_operation.py",
            "--format",
            "json",
        )
    )
    assert report["counts"] == {"detected": 5}
    evidenced = {
        row["edit"]: row
        for row in report["rules"][0]["mutations"]
        if "operationEvidence" in row
    }
    # The relaxed limit, and the reversed bound that also accepts it, run the update.
    assert sorted(evidenced) == ["condition.left.limit+1", "condition.left.reverse"]
    update = evidenced["condition.left.limit+1"]
    assert (
        update["proposed"] == ["expenses.above-without-receipt"]
        and not update["confirmed"]
    )
    assert any(
        "sqlite-expenses.above-without-receipt" in node
        for node in update["operationEvidence"]["detectedBy"]
    )
    assert not update["operationEvidence"]["incomplete"]
