"""On-demand targeted mutation pilot. No application source or approval is rewritten."""

from collections import Counter
import json
from pathlib import Path
import sys
from time import perf_counter

from sqlmodel import SQLModel

from terp.cli._output import emit
from terp.cli.rule_example_values import _checked_examples, _example_columns
from terp.cli.rule_examples import read_examples
from terp.cli.rule_formula_examples import formula_plans
from terp.cli.rule_kinds import unhandled_kind
from terp.cli.rule_mutants import edits, normal_form
from terp.cli.rule_mutation_evidence import (
    condition_witness,
    formula_witness,
    move_question,
    pure_cases,
    result,
)
from terp.cli.rule_operation_tests import replay, validate_selectors
from terp.cli.rules_surface import _current, _index, _read
from terp.cli.schema import project_schema


def add_mutation_parser(commands):
    p = commands.add_parser(
        "mutate", help="Measure independent examples against targeted edits to a rule"
    )
    p.add_argument("--app-root", default=".")
    selection = p.add_mutually_exclusive_group(required=True)
    selection.add_argument(
        "--rule", action="append", help="Inspect a rule ID (repeatable)"
    )
    selection.add_argument(
        "--compare-rules",
        metavar="SURFACE",
        help="Select new and changed rules against a previous surface",
    )
    selection.add_argument("--all", action="store_true", help="Measure all live rules")
    p.add_argument(
        "--operation-test",
        action="append",
        default=[],
        metavar="TEST",
        help="Replay matching, parametrized operation examples in this app test file or pytest node (repeatable)",
    )
    p.add_argument("--format", choices=("text", "json"), default="text")


def _question(rule, edited, plan, peers, columns, editable):
    """What is left of an edit no example told apart: its state, and the input to ask about."""
    if rule["kind"] == "invariant":
        return condition_witness(rule, edited, peers, editable)
    if rule["kind"] == "derived":
        return formula_witness(rule, edited, plan, columns, editable)
    if rule["kind"] == "transitions":
        return "operation_required", move_question(rule, edited)
    raise unhandled_kind(rule, "Rule mutation")


def _grade(rule, cases, plan, peers, columns, editable):
    original = normal_form(rule, rule["body"])
    seen = {}
    rows = []
    for edit in edits(rule):
        form = normal_form(rule, edit.body)
        row = dict(edit=edit.name, proposed=[], confirmed=[])
        rows.append(row)
        if form == original:
            row.update(state="equivalent", reason="same normal form as the declaration")
            continue
        if form in seen:
            row.update(state="duplicate", duplicateOf=seen[form])
            continue
        seen[form] = edit.name
        for example, inputs, expected in cases:
            if result(rule, edit.body, inputs) != expected:
                row[example["status"]].append(example["id"])
        if row["confirmed"] or row["proposed"]:
            row["state"] = "detected"
            continue
        state, question = _question(rule, edit.body, plan, peers, columns, editable)
        row["state"] = state
        if question:
            row["review"] = question
    return rows


def measure(root, selected=None, previous=None, operation_tests=()):
    started = perf_counter()
    validate_selectors(root, operation_tests)
    graph = project_schema(root, None, reviewing=True)
    rules = _index(_current(graph))
    removed = []
    if previous is not None:
        prior = _read(previous)
        selected = [
            key
            for key, rule in rules.items()
            if prior.get(key, {}).get("contentHash") != rule["contentHash"]
        ]
        removed = sorted(prior.keys() - rules.keys())
    wanted = set(rules if selected is None else selected)
    unknown = wanted - rules.keys()
    if unknown:
        raise ValueError(f"Unknown rule IDs: {', '.join(sorted(unknown))}")
    examples = read_examples(root, rules)
    if any("recordedContentHash" in e for e in examples):
        raise ValueError(
            "An example changed. Review its revision before measuring mutations."
        )
    models = {
        (m.local_table.schema, m.local_table.name, m.class_.__name__): m.class_
        for m in SQLModel._sa_registry.mappers
        if m.local_table is not None
    }
    reports = []
    unmeasured = []
    for entry in graph["tables"]:
        peers = entry.get("rules", [])
        if not any(r["id"] in wanted for r in peers):
            continue
        model = models[entry["schema"], entry["name"], entry["model"]]
        plans = formula_plans(model)
        columns, editable = _example_columns(
            model.__table__,
            {r["body"]["target"] for r in peers if r["kind"] == "derived"},
        )
        for rule in peers:
            key = rule["id"]
            if key not in wanted:
                continue
            if rule["kind"] == "locked_fields":
                unmeasured.append(
                    dict(
                        ruleId=key,
                        contentHash=rule["contentHash"],
                        reason="field_lock",
                    )
                )
                continue
            subset = [e for e in examples if e["ruleId"] == key]
            checked = _checked_examples(
                subset, editable, columns, entry["traits"]["soft_delete"]
            )
            plan = plans.get(key)
            cases, disagreements = pure_cases(
                rule, checked, plan, editable, entry["traits"]["soft_delete"]
            )
            rows = _grade(rule, cases, plan, peers, columns, editable)
            if operation_tests:
                replay(root, operation_tests, rule, checked, rows)
            reports.append(
                dict(
                    ruleId=key,
                    contentHash=rule["contentHash"],
                    mutations=rows,
                    baselineDisagreements=disagreements,
                    pureExamples=[e["id"] for e, _, _ in cases],
                )
            )
    return dict(
        rules=sorted(reports, key=lambda r: r["ruleId"]),
        notMeasured=sorted(unmeasured, key=lambda r: r["ruleId"]),
        retired=removed,
        counts=dict(
            sorted(Counter(m["state"] for r in reports for m in r["mutations"]).items())
        ),
        elapsedSeconds=round(perf_counter() - started, 6),
    )


def run_mutation(args):
    try:
        report = measure(
            Path(args.app_root).resolve(),
            args.rule,
            args.compare_rules,
            args.operation_test,
        )
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"Rule mutation pilot incomplete. {exc}\n")
        return 2
    if args.format == "json":
        emit(json.dumps(report, indent=2))
    else:
        for rule in report["rules"]:
            emit(rule["ruleId"])
            for edit in rule["mutations"]:
                emit(f"  {edit['edit']}  {edit['state']}")
                if reason := edit.get("reason") or edit.get("duplicateOf"):
                    emit(f"    {reason}")
                for status in ("confirmed", "proposed"):
                    if edit[status]:
                        emit(f"    {status}: {', '.join(edit[status])}")
                if review := edit.get("review"):
                    emit("    " + json.dumps(review, ensure_ascii=False))
                if evidence := edit.get("operationEvidence"):
                    emit(
                        "    operation tests: "
                        + json.dumps(evidence, ensure_ascii=False)
                    )
            for key in rule["baselineDisagreements"]:
                emit(f"  Original declaration disagrees with {key}")
        for lock in report["notMeasured"]:
            emit(
                f"{lock['ruleId']}  not measured. No edits are made to a field lock. "
                "Run terp verify --only rule-examples for the examples it needs."
            )
        for retired in report["retired"]:
            emit(f"Removed rule {retired}")
        emit(f"Advisory mutation counts {report['counts']}")
    return 0
