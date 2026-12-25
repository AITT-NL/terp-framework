"""``terp verify --only decision-examples``: which decisions made in code a run verifies (ADR 0236).

A decision made in code is *described*: its sentence is its author's account of code the
framework does not read. It is *verified* for the revision under review only where this run
of the app's tests found each of its confirmed examples answered as its owner expects, and
it has at least one. The check composes the app for its decisions, reads the examples and
their confirmations, and runs exactly the tests marked ``terp_decision_example`` with the
plugin's record of how each ended.

Red when a confirmed example failed, did not check its answer, or did not run; when an example
names no decision made in code of the app, or its content changed since its revision was
written; and when the file or the run cannot be read. A proposed example runs and counts for
nothing: a failing one is reported for its owner to answer. A decision with no confirmed
example stays described, which is a state the owner reads, not a failure.

The fields name the outcome as data, as each rules check does: ``decision_examples_state`` is
``not_applicable`` (no decision made in code), ``unreadable`` (what the check reads cannot be
trusted), ``failing`` (a confirmed example did not pass), ``described`` or ``verified`` (every
decision made in code is), and ``decision_states`` names each decision's state and examples.
"""

from __future__ import annotations

import json
import pathlib
import tempfile
from typing import Any

from terp.cli.decisions import inspect_in_fresh_interpreter, run_python
from terp.cli.rule_examples import EXAMPLES, _unique, example_row, read_document
from terp.cli.rules_approvals import APPROVALS, _decisions

#: The marker the framework's ``decision_examples()`` puts on each parameter.
MARKER = "terp_decision_example"
_GUIDE = "terp guide business-rules"
_EXAMPLES_GUIDE = "terp guide rule-examples"


def decision_rows(root: pathlib.Path, decisions: dict[str, Any]) -> list[dict[str, Any]]:
    """The project's decision examples, each with its revision and confirmations.

    *decisions* are the app's decisions made in code, by id; an example that names any other
    is refused, as a rule example that names no rule is.
    """
    doc = read_document(root)
    if doc is None:
        return []
    approvals = _decisions(root / APPROVALS)
    rows = []
    for example in _unique(doc):
        if "decisionId" not in example:
            continue
        if example["decisionId"] not in decisions:
            raise ValueError(
                f"{EXAMPLES}: {example['id']} names {example['decisionId']!r}, which is no decision "
                "made in code of the app"
            )
        rows.append(example_row(example, approvals))
    return sorted(rows, key=lambda row: row["id"])


def _custom(view: dict[str, Any]) -> dict[str, Any]:
    return {entry["id"]: dict(entry, module=module["name"])
            for module in view["modules"] for entry in module["decisions"]
            if entry["kind"] == "custom"}


def _run(root: pathlib.Path) -> tuple[dict[str, str] | None, str]:
    """How each decision example's test ended, keyed by ``(id, revision)``, or why there is no record."""
    with tempfile.TemporaryDirectory() as scratch:
        report = pathlib.Path(scratch) / "decision-run.json"
        done = run_python(root, "-m", "pytest", "-m", MARKER, "-p", "no:cacheprovider", "-q",
                          f"--terp-decision-report={report}")
        tail = (done.stdout + done.stderr).strip()[-4000:]
        if done.returncode not in (0, 1, 5) or not report.is_file():
            return None, tail
        recorded = json.loads(report.read_text(encoding="utf-8"))
    return {(item["id"], item["contentHash"]): item["outcome"] for item in recorded["examples"]}, tail


def _states(decisions, rows, outcomes):
    """Each decision's state, what is red (a confirmed example that did not pass), and the
    proposed examples that did not pass: ``(states, problems, (to answer, to write))``."""
    states, problems, answer, write = [], [], [], []
    for key in sorted(decisions):
        examples = []
        for row in (row for row in rows if row["decisionId"] == key):
            outcome = outcomes.get((row["id"], row["contentHash"]), "not run")
            examples.append({"id": row["id"], "status": row["status"], "outcome": outcome})
            if outcome == "passed":
                continue
            line = f"{row['id']} ({row['status']}, for {key}): {_SAID[outcome]}"
            if row["status"] == "confirmed":
                problems.append(line)
            else:
                (answer if outcome == "answered otherwise" else write).append(line)
        confirmed = [example for example in examples if example["status"] == "confirmed"]
        verified = bool(confirmed) and all(example["outcome"] == "passed" for example in confirmed)
        states.append({"id": key, "module": decisions[key]["module"],
                       "state": "verified" if verified else "described", "examples": examples})
    return states, problems, (answer, write)


_SAID = {
    "answered otherwise": "its call answered other than its owner expects",
    "failed": "its test failed before or after the answer was checked",
    "unchecked": "its test passed without run_decision_example checking the answer",
    "skipped": "its test was skipped",
    "not run": "no test ran it; parametrize a test with decision_examples() and call "
               f"run_decision_example ({_EXAMPLES_GUIDE})",
}


def _fields(state: str, states: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"decision_examples_state": state, "decision_states": states or []}


def verify_decision_examples(root: pathlib.Path, note_prefix: str, app_ref: str = "app.main:build"):
    """The check: ``(exit code, message, fields)``, the fields naming each decision's state."""
    view, tail = inspect_in_fresh_interpreter(root, app_ref)
    if view is None:
        return 1, f"The app's decisions could not be inspected:\n{tail}", _fields("unreadable")
    if view["problems"]:
        listed = "\n".join(f"  - {problem}" for problem in view["problems"])
        return 1, (f"The app's decision sets disagree with what it declares (terp verify --only "
                   f"decisions):\n{listed}"), _fields("unreadable")
    decisions = _custom(view)
    try:
        rows = decision_rows(root, decisions)
    except (OSError, ValueError) as exc:
        return 1, f"Could not read the decision examples. {exc}", _fields("unreadable")
    if not decisions:
        return 0, f"{note_prefix}no module names a decision made in code ({_GUIDE})", _fields("not_applicable")
    stale = [row for row in rows if "recordedContentHash" in row]
    if stale:
        listed = "\n".join(f"  - {row['id']}: update its contentHash to {row['contentHash']}, and its "
                           "owner confirms the new revision" for row in stale)
        return 1, (f"{len(stale)} decision example(s) changed since their revision was written:\n"
                   f"{listed}"), _fields("unreadable")
    outcomes: dict[tuple[str, str], str] = {}
    if rows:
        ran, tail = _run(root)
        if ran is None:
            return 1, f"The decision examples' tests could not be run:\n{tail}", _fields("unreadable")
        outcomes = ran
    states, problems, (answer, write) = _states(decisions, rows, outcomes)
    if problems:
        listed = "\n".join(f"  - {line}" for line in problems + answer + write)
        return 1, f"{len(problems)} confirmed decision example(s) did not pass:\n{listed}", _fields(
            "failing", states)
    verified = [state["id"] for state in states if state["state"] == "verified"]
    described = [state["id"] for state in states if state["state"] == "described"]
    fields = _fields("described" if described else "verified", states)
    message = (f"{len(verified)} of {len(states)} decision(s) made in code verified by their confirmed "
               f"examples at this revision")
    if described:
        message += f"; described, with no confirmed example: {', '.join(described)}"
    if answer:
        message += ("\nProposed examples whose call answered otherwise, for their owner to decide "
                    "whether the example or the code is right:\n" + "\n".join(f"  - {line}" for line in answer))
    if write:
        message += ("\nProposed examples whose test is not done, code to write rather than a "
                    "question for their owner:\n" + "\n".join(f"  - {line}" for line in write))
    return 0, message, fields


__all__ = ["decision_rows", "verify_decision_examples"]
