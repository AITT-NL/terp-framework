"""Run selected application-owned pytest cases in fresh, disposable test processes."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from terp.cli.rule_kinds import unhandled_kind
from terp.cli.rule_mutants import edits

_WORKER = (
    "import sys; from terp.cli.rule_operation_worker import run; run(*sys.argv[1:])"
)


def _run(root, request):
    with TemporaryDirectory() as work:
        source, output = (Path(work) / name for name in ("request.json", "result.json"))
        source.write_text(json.dumps(request), encoding="utf-8")
        try:
            done = subprocess.run(  # noqa: S603 - fixed interpreter and worker, selector paths after --
                [sys.executable, "-I", "-c", _WORKER, str(source), str(output)],
                cwd=root,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=300,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return {"error": "pytest timed out after 300 seconds", "tests": {}}
        if done.returncode or not output.is_file():
            return {
                "error": "Could not run the pytest worker. Check the app test environment.",
                "tests": {},
            }
        data = json.loads(output.read_text(encoding="utf-8"))
        if data["exit"] not in (0, 1, 5):
            data["error"] = f"pytest could not complete its run (exit {data['exit']})"
        return data


def validate_selectors(root, paths):
    for selector in paths:
        path = (root / selector.split("::", 1)[0]).resolve()
        if not path.is_relative_to(root) or not path.is_file() or path.suffix != ".py":
            raise ValueError(
                f"Operation test must name a Python test file inside the app: {selector}"
            )


def _outcome(row):
    if row.get("teardown") == "passed" and "skipped" in (
        row.get("setup"),
        row.get("call"),
    ):
        return "skipped"
    if row.get("setup") == row.get("teardown") == "passed":
        return row.get("call", "incomplete")
    return "incomplete"


def _compare(baseline, changed):
    affected, errors, skipped, passing = [], [], [], []
    for node in sorted(baseline["tests"].keys() | changed["tests"].keys()):
        before = baseline["tests"].get(node, {})
        after = changed["tests"].get(node, {})
        prior, outcome = _outcome(before), _outcome(after)
        if prior == outcome == "skipped":
            skipped.append(node)
        elif (
            prior != "passed"
            or before["example"] != after.get("example")
            or not before.get("exercised")
            or not after.get("exercised")
        ):
            errors.append(node)
        elif outcome == "assertion" and after["decisionChanged"]:
            affected.append(node)
        elif outcome == "passed":
            passing.append(node)
        else:
            errors.append(node)
    detail = dict(
        detectedBy=affected, passed=passing, incomplete=errors, skipped=skipped
    )
    if error := baseline.get("error") or changed.get("error"):
        detail["error"] = error
    return detail


def replay(root, tests, rule, examples, mutations):
    indexed = {e["id"]: e for e, _ in examples}
    checked = {
        key: {k: v for k, v in e.items() if k not in ("status", "confirmations")}
        for key, e in indexed.items()
    }
    active = {
        m["edit"]: m
        for m in mutations
        if m["state"] not in ("equivalent", "duplicate", "detected")
    }
    if not active or rule["kind"] == "derived":
        return
    if rule["kind"] not in ("invariant", "transitions"):
        raise unhandled_kind(rule, "The operation replay")
    request = dict(
        id=rule["id"],
        hash=rule["contentHash"],
        kind=rule["kind"],
        tests=tests,
        examples=checked,
    )
    baseline = _run(root, dict(request, body=None))
    runnable = "error" not in baseline and any(
        _outcome(x) == "passed" and x["exercised"] for x in baseline["tests"].values()
    )
    for edit in edits(rule):
        if edit.name not in active:
            continue
        row = active[edit.name]
        original = baseline
        selected = checked
        if rule["kind"] == "transitions":
            field = rule["body"]["column"]
            question = row["review"]
            edge = (question["before"][field], question["changes"][field])
            selected = {
                e["id"]: checked[e["id"]]
                for e, (before, changes, _) in examples
                if e["operation"] == "update"
                and (before.get(field), changes.get(field)) == edge
            }
            original = {
                **baseline,
                "tests": {
                    node: x
                    for node, x in baseline["tests"].items()
                    if x["example"] in selected
                },
            }
        changed = (
            _run(root, dict(request, body=edit.body, examples=selected))
            if runnable and original["tests"]
            else original
        )
        evidence = _compare(original, changed)
        if not runnable and "error" not in evidence:
            evidence["reason"] = (
                "No selected case passed and exercised the original rule."
            )
        elif not original["tests"]:
            evidence["reason"] = "No selected operation test exercises this move."
        row["operationEvidence"] = evidence
        if evidence["detectedBy"] and "error" not in evidence:
            row["state"] = "detected"
            row.pop("review", None)
            for key in sorted(
                {baseline["tests"][n]["example"] for n in evidence["detectedBy"]}
            ):
                row[indexed[key]["status"]].append(key)
        elif (
            evidence["incomplete"]
            or "error" in evidence
            or not runnable
            or not evidence["passed"]
        ):
            row["state"] = "unresolved"
        elif "review" in row and row["review"]["scope"] != "peer-masked admission":
            row["state"] = "survived"
