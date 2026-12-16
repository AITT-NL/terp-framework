"""Inspect revision-bound examples for declared business rules."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import UTC, date, datetime, time
from decimal import Decimal, InvalidOperation
from functools import cache
from stat import S_ISREG
from uuid import UUID

from pydantic import ConfigDict, TypeAdapter
from sqlmodel import SQLModel
from sqlmodel.sql.sqltypes import AutoString

from terp.cli.rule_condition_examples import condition_candidates, condition_coverage
from terp.cli.rule_decimal_examples import decimal_column, decimal_targets
from terp.cli.rule_example_report import render_examples
from terp.cli.rule_formula_examples import (
    calculated_condition_rows,
    formula_coverage,
    formula_plans,
)
from terp.cli.rule_historical_examples import bound_edit, by_status, condition_history
from terp.cli.rule_steps import inclusive_decimal_bound
from terp.cli.rule_transition_examples import transition_coverage
from terp.cli.rules_approvals import APPROVALS, _decisions
from terp.cli.rules_surface import (
    _current,
    _index,
    _inspect_json,
    _unique_keys,
    _validator,
)
from terp.cli.schema import project_schema
from terp.core import BaseSchema, Instant, UtcDateTime
from terp.core._rule_invariants import _portable_text
from terp.core._service_writes import _MANAGED_INPUT_COLUMNS
from terp.core.rules import DecimalColumn, example_content_hash

EXAMPLES = "rules-examples.json"


def _integer(token):
    # JSON Schema accepts integral JSON numbers including 1.0 and 1e0. Parse
    # their spelling exactly before hashing, without rounding through a float.
    try:
        value = Decimal(token)
    except InvalidOperation as exc:
        raise ValueError(f"{EXAMPLES} has an invalid number {token}") from exc
    if (
        not value.is_finite()
        or value.copy_abs() > 2**53 - 1
        or value != value.to_integral_value()
    ):
        raise ValueError(f"{EXAMPLES} requires an interoperable integer, got {token}")
    return int(value)


def read_examples(root, rule_ids):
    doc = read_document(root)
    return [] if doc is None else _example_rows(doc, rule_ids, _decisions(root / APPROVALS))


def read_document(root):
    """The project's examples, validated against the contract, or ``None`` where it has none."""
    path = root / EXAMPLES
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return None
    if not S_ISREG(mode):
        raise ValueError(f"{EXAMPLES} must be a regular file under review")
    return _parse_examples(path.read_text(encoding="utf-8"))


def _parse_examples(raw):
    doc = json.loads(
        raw,
        object_pairs_hook=_unique_keys,
        parse_float=_integer,
        parse_constant=_integer,
    )
    if error := next(_validator("rules-examples").iter_errors(doc), None):
        raise ValueError(f"Invalid {EXAMPLES} at {error.json_path}: {error.message}")
    return doc


def _example_rows(doc, rule_ids, decisions):
    """The rule examples of *doc*; a decision example (ADR 0236) shares only the ids."""
    rows = []
    for example in _unique(doc):
        if "ruleId" not in example:
            continue
        if example["ruleId"] not in rule_ids:
            raise ValueError(f"{EXAMPLES}: {example['id']} names unknown rule {example['ruleId']!r}")
        rows.append(example_row(example, decisions))
    return sorted(rows, key=lambda row: row["id"])


def example_row(example, decisions):
    """*example* with its computed revision and the owner confirmations that revision has."""
    digest = example_content_hash(example)
    row = dict(example, contentHash=digest)
    confirmations = []
    if digest == example["contentHash"]:
        confirmations = decisions.get(("example", example["id"], digest, "confirmed"), [])
    else:
        row["recordedContentHash"] = example["contentHash"]
    return dict(row, status="confirmed" if confirmations else "proposed", confirmations=confirmations)


def _unique(doc):
    """The examples of *doc* in file order, refusing an id an earlier one of either kind took."""
    seen = set()
    for example in doc["examples"]:
        if example["id"] in seen:
            raise ValueError(f"Duplicate example ID {example['id']!r} in {EXAMPLES}")
        seen.add(example["id"])
        yield example


def describe_example(row):
    def fields(value):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)

    before = f" from {fields(row['before'])}" if "before" in row else ""
    grants = f" with grants {fields(row['grants'])}" if row["grants"] else ""
    owners = ", ".join(item["approvedBy"] for item in row["confirmations"])
    status = f"confirmed by {owners}" if owners else "proposed"
    expected = row["expected"]
    outcome = expected["outcome"]
    if "reason" in expected:
        outcome += f" ({expected['reason']})"
    if "values" in expected:
        outcome += f" with {fields(expected['values'])}"
    line = (
        f"{row['id']} [{status}] {row['operation']}{before} "
        f"{fields(row['changes'])}{grants} → {outcome}"
    )
    if "recordedContentHash" in row:
        line += f" (content changed; update the example's contentHash to {row['contentHash']})"
    return line


def _number(value, column):
    if not isinstance(value, str):
        return None
    try:
        number = Decimal(value)
    except InvalidOperation:
        return None
    return column.decimal(number)


def _exercises(example, column, target, outcome):
    if (
        example["operation"] == "archive"
        or _number(example["changes"].get(column.name), column) != target
    ):
        return False
    if example["operation"] == "update":
        old = _number(example["before"].get(column.name), column)
        if old is None or old == target:
            return False
    expected = example["expected"]
    if expected["outcome"] != outcome:
        return False
    if outcome == "refused":
        return expected["reason"] == "validation_failed"
    values = expected.get("values", {})
    return column.name not in values or _number(values[column.name], column) == target


def _by_rule(examples):
    by_rule = defaultdict(list)
    for example in examples:
        by_rule[example["ruleId"]].append(example)
    return by_rule


def _boundary_rows(key, bound, column, examples):
    coverage = []
    field, operator, limit = bound.field, bound.operator, bound.limit
    for target, at_limit, description in decimal_targets(column, operator, limit):
        outcome = "accepted" if at_limit else "refused"
        matches = [e for e in examples if _exercises(e, column, target, outcome)]
        coverage.append(
            dict(
                ruleId=key,
                field=field,
                operator=operator,
                value=format(target, "f"),
                expected=outcome,
                **by_status(matches),
                description=description,
            )
        )
    return coverage


def boundary_coverage(rules, examples):
    by_rule = _by_rule(examples)
    coverage = []
    for key, rule in sorted(rules.items()):
        bound = inclusive_decimal_bound(rule)
        if bound is None:
            continue
        column = decimal_column(bound.field, rule["columns"][bound.field])
        coverage.extend(_boundary_rows(key, bound, column, by_rule[key]))
    return coverage


def _scalar_kind(column):
    if isinstance(column.type, AutoString):
        return str
    try:
        kind = column.type.python_type
    except NotImplementedError:
        return None
    return (
        kind
        if kind in (str, bool, int, float, Decimal, date, datetime, time, UUID)
        else None
    )


@cache
def _adapter(kind, nullable, request):
    if request and kind is datetime:
        kind = Instant
    return TypeAdapter(
        kind | None if nullable else kind,
        config=ConfigDict(
            allow_inf_nan=False,
            str_strip_whitespace=request
            and BaseSchema.model_config["str_strip_whitespace"],
        ),
    )


def _scalar_value(column, kind, value, request):
    if kind is Decimal and value is not None and not isinstance(value, str):
        raise ValueError("Decimal example fields use strings")
    value = _adapter(kind, column.nullable, request).validate_python(value)
    if value is None:
        return None
    if isinstance(column.type, UtcDateTime) and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    if kind is str:
        length = getattr(column.type, "length", None)
        if not _portable_text(value) or (length is not None and len(value) > length):
            raise ValueError("Example text does not fit the column")
    if (
        kind is Decimal
        and getattr(column.type, "precision", None) is not None
        and column.type.scale is not None
    ):
        decimal = DecimalColumn(
            column.name, column.type.precision, column.type.scale, False
        )
        if decimal.decimal(value) is None:
            raise ValueError("Example decimal does not fit the column")
    return value


def _comparable_values(row, columns, *, request=False):
    values = {}
    for name, value in row.items():
        column = columns[name]
        if (kind := _scalar_kind(column)) is not None:
            values[name] = _scalar_value(column, kind, value, request)
    return values


def _checked_rows(example, editable, columns):
    patch = example["changes"]
    if not patch.keys() <= editable:
        return None
    try:
        return (
            _comparable_values(example.get("before", {}), columns),
            _comparable_values(patch, columns, request=True),
            _comparable_values(example["expected"].get("values", {}), columns),
        )
    except (KeyError, ValueError):
        return None


def _checked_examples(examples, editable, columns, soft_delete):
    return [
        (example, rows)
        for example in examples
        if not (soft_delete and example.get("before", {}).get("deleted_at") is not None)
        if (rows := _checked_rows(example, editable, columns)) is not None
    ]


def _example_columns(table, producers):
    columns = {column.name: column for column in table.columns}
    editable = {
        c.name
        for c in columns.values()
        if not (
            c.primary_key
            or c.computed is not None
            or c.identity is not None
            or c.name in _MANAGED_INPUT_COLUMNS
            or c.name in producers
        )
    }
    return columns, editable


def _table_coverage(tables, examples, plans, *, soft_delete_tables=()):
    by_rule = _by_rule(examples)
    boundaries = []
    historical = []
    transitions = []
    other_issues = defaultdict(list)
    leaves = defaultdict(list)
    formulas = []
    disagreements = []
    for table, declarations in tables:
        soft_delete = table in soft_delete_tables
        producers = {
            r["body"]["target"]: plans[r["id"]]
            for r in declarations
            if r["kind"] == "derived"
        }
        columns, editable = _example_columns(table, producers)
        comparable = {
            name for name in editable if _scalar_kind(columns[name]) is not None
        }
        for rule in declarations:
            key = rule["id"]
            checked = _checked_examples(by_rule[key], editable, columns, soft_delete)
            if rule["kind"] == "derived":
                criteria, issues = formula_coverage(rule, plans[key], checked, editable)
                formulas.extend(criteria)
                disagreements.extend(issues)
                continue
            if rule["kind"] == "transitions":
                if rule["body"]["column"] in editable:
                    criteria, issues = transition_coverage(rule, checked)
                    transitions.extend(criteria)
                    other_issues["transition_disagreements"].extend(issues)
                continue
            calculations = {
                name: producers[name] for name in rule["reads"] if name in producers
            }
            if any(not plan.inputs <= editable for plan in calculations.values()):
                continue
            if calculations:
                checked = list(calculated_condition_rows(checked, calculations))
            if (
                set(rule["reads"])
                - editable
                - calculations.keys()
                - ({"deleted_at"} if soft_delete else set())
            ):
                continue
            candidates, issues = condition_candidates(rule, checked, soft_delete)
            other_issues["invariant_disagreements"].extend(issues)
            bound = inclusive_decimal_bound(rule)
            if bound is None or calculations:
                criteria = condition_coverage(rule, candidates, calculations)
                targets = criteria.pop("boundaries")
                boundaries.extend(targets)
                for name, items in criteria.items():
                    leaves[name].extend(items)
                if bound is None:
                    history = condition_history(
                        rule, checked, editable, comparable, soft_delete, calculations
                    )
                    if history is not None:
                        historical.append(history)
                    continue
            field = bound.field
            column = decimal_column(field, rule["columns"][field])
            if not calculations:
                targets = _boundary_rows(key, bound, column, [e for e, _ in checked])
                if field in editable:
                    boundaries.extend(targets)
            related = producers[field].inputs if field in producers else {field}
            unrelated = editable - related
            if len(targets) < 2 or not comparable & unrelated:
                continue
            limit = format(bound.limit, f".{column.scale}f")
            kind, side = (
                ("ceiling", "above") if bound.operator == "<=" else ("floor", "below")
            )
            matches = [
                e for e, rows in checked if bound_edit(e, bound, unrelated, rows)
            ]
            historical.append(
                dict(
                    ruleId=key,
                    field=field,
                    operator=bound.operator,
                    expected="accepted",
                    **by_status(matches),
                    **{kind: limit},
                    description=f"an unrelated edit that preserves a stored {field} {side} {limit}",
                )
            )
    return {
        **{
            name: sorted(issues, key=lambda x: (x["ruleId"], x["exampleId"]))
            for name, issues in other_issues.items()
            if issues
        },
        "formulas": sorted(formulas, key=lambda item: item["ruleId"]),
        "formula_disagreements": sorted(
            disagreements, key=lambda item: (item["ruleId"], item["exampleId"])
        ),
        "boundaries": sorted(boundaries, key=lambda item: item["ruleId"]),
        "historical_edits": sorted(historical, key=lambda item: item["ruleId"]),
        **{
            name: sorted(leaves[name], key=lambda item: item["ruleId"])
            for name in ("null_tests", "text_comparisons", "column_comparisons")
        },
        "transitions": sorted(transitions, key=lambda item: item["ruleId"]),
    }


def _project_coverage(root):
    graph = project_schema(root, None, reviewing=True)
    rules = _index(_current(graph))
    examples = read_examples(root, rules)
    stale = [row for row in examples if "recordedContentHash" in row]
    if stale:
        raise ValueError("\n".join(describe_example(row) for row in stale))
    mappers = {
        (table.schema, table.name, mapper.class_.__name__): mapper
        for mapper in SQLModel._sa_registry.mappers
        if (table := mapper.local_table) is not None
    }
    tables = []
    plans = {}
    soft_delete_tables = set()
    for entry in graph["tables"]:
        if entry.get("rules"):
            mapper = mappers[entry["schema"], entry["name"], entry["model"]]
            table = mapper.local_table
            plans.update(formula_plans(mapper.class_))
            tables.append((table, entry["rules"]))
            if entry["traits"]["soft_delete"]:
                soft_delete_tables.add(table)
    return _table_coverage(
        tables, examples, plans, soft_delete_tables=soft_delete_tables
    )


def verify_examples(root, note_prefix):
    try:
        path = root / EXAMPLES
        if (
            path.exists()
            or path.is_symlink()
            or any(root.glob("*/modules"))
            or (root / "rules-surface.json").exists()
        ):
            report = _inspect_json(
                root,
                "import json, sys\nfrom pathlib import Path\n"
                "from terp.cli.rule_examples import _project_coverage\n"
                "try: print(json.dumps(_project_coverage(Path.cwd())))\n"
                "except (OSError, ValueError) as exc: sys.exit(str(exc))",
            )
        else:
            report = {
                "boundaries": [],
                "historical_edits": [],
                "transitions": [],
                "null_tests": [],
                "text_comparisons": [],
                "column_comparisons": [],
                "formulas": [],
                "formula_disagreements": [],
            }
    except (OSError, ValueError) as exc:
        return 1, f"Could not check {EXAMPLES}. {exc}", {"examples_state": "unreadable"}
    return render_examples(report, note_prefix)
