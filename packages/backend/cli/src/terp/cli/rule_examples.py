"""Inspect revision-bound examples for decimal limits, historical edits and state moves."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import UTC, date, datetime, time
from decimal import Context, Decimal, InvalidOperation
from functools import cache
from stat import S_ISREG
from uuid import UUID

from pydantic import ConfigDict, TypeAdapter
from sqlmodel import SQLModel
from sqlmodel.sql.sqltypes import AutoString

from terp.cli.rules_approvals import APPROVALS, _decisions
from terp.cli.rules_surface import (
    _decimal_bound,
    _current,
    _index,
    _inspect_json,
    _unique_keys,
    _validator,
)
from terp.cli.schema import project_schema
from terp.core import BaseSchema, Instant, UtcDateTime
from terp.core._rule_invariants import _portable_text
from terp.core._rule_transitions import _state_name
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
    path = root / EXAMPLES
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return []
    if not S_ISREG(mode):
        raise ValueError(f"{EXAMPLES} must be a regular file under review")
    doc = json.loads(
        path.read_text(encoding="utf-8"),
        object_pairs_hook=_unique_keys,
        parse_float=_integer,
        parse_constant=_integer,
    )
    if error := next(_validator("rules-examples").iter_errors(doc), None):
        raise ValueError(f"Invalid {EXAMPLES} at {error.json_path}: {error.message}")
    decisions = _decisions(root / APPROVALS)
    indexed = {}
    for example in doc["examples"]:
        key, rule = example["id"], example["ruleId"]
        if key in indexed:
            raise ValueError(f"Duplicate example ID {key!r} in {EXAMPLES}")
        if rule not in rule_ids:
            raise ValueError(f"{EXAMPLES}: {key} names unknown rule {rule!r}")
        digest = example_content_hash(example)
        row = dict(example, contentHash=digest)
        confirmations = []
        if digest == example["contentHash"]:
            confirmations = decisions.get(("example", key, digest, "confirmed"), [])
        else:
            row["recordedContentHash"] = example["contentHash"]
        indexed[key] = dict(
            row,
            status="confirmed" if confirmations else "proposed",
            confirmations=confirmations,
        )
    return [indexed[key] for key in sorted(indexed)]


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


def _decimal_column(rule, field):
    metadata = rule["columns"][field]
    return DecimalColumn(
        name=field,
        precision=metadata["precision"],
        scale=metadata["scale"],
        personal=metadata["personal"],
        nullable=metadata["nullable"],
    )


def _matches_by_status(matches):
    return {
        status: [e["id"] for e in matches if e["status"] == status]
        for status in ("confirmed", "proposed")
    }


def _by_rule(examples):
    by_rule = defaultdict(list)
    for example in examples:
        by_rule[example["ruleId"]].append(example)
    return by_rule


def _boundary_rows(key, bound, column, examples):
    coverage = []
    field, operator, limit = bound
    context = Context(prec=column.precision + 1)
    unit = Decimal((0, (1,), -column.scale))
    limit = context.quantize(limit, unit)
    targets = [(limit, "accepted")]
    outside = (
        context.add(limit, unit) if operator == "<=" else context.subtract(limit, unit)
    )
    if column.decimal(outside) is not None:
        targets.append((outside, "refused"))
    side = "above" if operator == "<=" else "below"
    for target, outcome in targets:
        matches = [e for e in examples if _exercises(e, column, target, outcome)]
        description = (
            f"{field} at {limit:f}"
            if target == limit
            else f"{field} at {target:f} (the first value {side} {limit:f})"
        )
        coverage.append(
            dict(
                ruleId=key,
                field=field,
                operator=operator,
                value=format(target, "f"),
                expected=outcome,
                **_matches_by_status(matches),
                description=description,
            )
        )
    return coverage


def boundary_coverage(rules, examples):
    by_rule = _by_rule(examples)
    coverage = []
    for key, rule in sorted(rules.items()):
        bound = _decimal_bound(rule)
        if bound is None:
            continue
        column = _decimal_column(rule, bound.field)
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


def _historical_edit(example, bound, unrelated, rows):
    if (
        example["operation"] != "update"
        or example["expected"]["outcome"] != "accepted"
        or not example["changes"].keys() <= unrelated
    ):
        return False
    before, changes, expected = rows
    old = before.get(bound.field)
    if old is None or bound.accepts(old) or expected.get(bound.field, old) != old:
        return False
    return any(
        name in before
        and before[name] != value
        and before[name] != expected.get(name, value)
        for name, value in changes.items()
    )


def _related_fields(field, derived):
    related = {field}
    pending = [field]
    while pending:
        inputs = set(derived.get(pending.pop(), ())) - related
        related.update(inputs)
        pending.extend(inputs)
    return related


def _checked_examples(examples, editable, columns):
    return [
        (example, rows)
        for example in examples
        if (rows := _checked_rows(example, editable, columns)) is not None
    ]


def _transition_rows(rule, checked):
    field = rule["body"]["column"]
    moves = {
        (move["from"], move["to"]): move.get("permission")
        for move in rule["body"]["moves"]
        if move["from"] != move["to"]
    }
    matches = defaultdict(list)
    for example, (before, changes, values) in checked:
        start, end = before.get(field), changes.get(field)
        if (
            example["operation"] != "update"
            or start is None
            or not _state_name(end)
            or start == end
        ):
            continue
        edge = (start, end)
        permission = moves.get(edge)
        if edge not in moves:
            target, outcome = None, "conflict"
        elif permission is not None and permission not in example["grants"]:
            target, outcome = end, "permission_denied"
        elif values.get(field, end) == end:
            target, outcome = end, "accepted"
        else:
            continue
        expected = example["expected"]
        if expected.get("reason", expected["outcome"]) == outcome:
            matches[start, target, outcome].append(example)

    def case(start, end, outcome, description, permission=None):
        row = {
            "ruleId": rule["id"],
            "field": field,
            "from": start,
            "expected": "accepted" if outcome == "accepted" else "refused",
            "description": description,
            **_matches_by_status(matches[start, end, outcome]),
        }
        if end is not None:
            row["to"] = end
        if permission is not None:
            row["permission"] = permission
        if outcome != "accepted":
            row["reason"] = outcome
        return row

    rows = []
    for (start, end), permission in sorted(moves.items()):
        move = f"moving {field} from {start!r} to {end!r}"
        granted = f"{move} with {permission}" if permission is not None else move
        rows.append(case(start, end, "accepted", granted, permission))
        if permission is not None:
            rows.append(
                case(
                    start,
                    end,
                    "permission_denied",
                    f"{move} without {permission}",
                    permission,
                )
            )
    for start in sorted({start for start, _ in moves}):
        rows.append(
            case(
                start, None, "conflict", f"an undeclared move of {field} from {start!r}"
            )
        )
    return rows


def _table_coverage(tables, examples):
    by_rule = _by_rule(examples)
    boundaries = []
    historical = []
    transitions = []
    for table, declarations in tables:
        bounded = [
            (r, bound) for r in declarations if (bound := _decimal_bound(r)) is not None
        ]
        flows = [r for r in declarations if r["kind"] == "transitions"]
        if not (bounded or flows):
            continue
        derived = {
            r["body"]["target"]: r["reads"]
            for r in declarations
            if r["kind"] == "derived"
        }
        columns = {column.name: column for column in table.columns}
        editable = {
            c.name
            for c in columns.values()
            if not (
                c.primary_key
                or c.computed is not None
                or c.identity is not None
                or c.name in _MANAGED_INPUT_COLUMNS
                or c.name in derived
            )
        }
        comparable = {
            name for name in editable if _scalar_kind(columns[name]) is not None
        }
        for rule, bound in bounded:
            key = rule["id"]
            field = bound.field
            checked = _checked_examples(by_rule[key], editable, columns)
            column = _decimal_column(rule, field)
            targets = _boundary_rows(key, bound, column, [e for e, _ in checked])
            if field in editable:
                boundaries.extend(targets)
            unrelated = editable - _related_fields(field, derived)
            if len(targets) < 2 or not comparable & unrelated:
                continue
            limit = format(bound.limit, f".{column.scale}f")
            kind, side = (
                ("ceiling", "above") if bound.operator == "<=" else ("floor", "below")
            )
            matches = [
                e for e, rows in checked if _historical_edit(e, bound, unrelated, rows)
            ]
            historical.append(
                dict(
                    ruleId=key,
                    field=field,
                    operator=bound.operator,
                    expected="accepted",
                    **_matches_by_status(matches),
                    **{kind: limit},
                    description=f"an unrelated edit that preserves a stored {field} {side} {limit}",
                )
            )
        for rule in flows:
            if rule["body"]["column"] in editable:
                checked = _checked_examples(by_rule[rule["id"]], editable, columns)
                transitions.extend(_transition_rows(rule, checked))
    return {
        "boundaries": sorted(boundaries, key=lambda item: item["ruleId"]),
        "historical_edits": sorted(historical, key=lambda item: item["ruleId"]),
        "transitions": sorted(transitions, key=lambda item: item["ruleId"]),
    }


def _project_coverage(root):
    graph = project_schema(root, None, reviewing=True)
    rules = _index(_current(graph))
    examples = read_examples(root, rules)
    stale = [row for row in examples if "recordedContentHash" in row]
    if stale:
        raise ValueError("\n".join(describe_example(row) for row in stale))
    mapped_tables = {
        (table.schema, table.name, mapper.class_.__name__): table
        for mapper in SQLModel._sa_registry.mappers
        if (table := mapper.local_table) is not None
    }
    tables = (
        (mapped_tables[entry["schema"], entry["name"], entry["model"]], entry["rules"])
        for entry in graph["tables"]
        if entry.get("rules")
    )
    return _table_coverage(tables, examples)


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
            report = {"boundaries": [], "historical_edits": [], "transitions": []}
    except (OSError, ValueError) as exc:
        return 1, f"Could not check {EXAMPLES}. {exc}", {"examples_state": "unreadable"}
    if not any(report.values()):
        return (
            0,
            f"{note_prefix}decimal and state-transition example checks not applicable.",
            {"examples_state": "not_applicable", **report},
        )
    gaps = []
    for item in (
        *report["boundaries"],
        *report["historical_edits"],
        *report["transitions"],
    ):
        if not item["confirmed"]:
            proposed = (
                " Proposed: " + ", ".join(item["proposed"]) + "."
                if item["proposed"]
                else ""
            )
            expected = item["expected"]
            if "reason" in item:
                expected += f" ({item['reason']})"
            gaps.append(
                f"{item['ruleId']}: No confirmed example for {item['description']}. Expected outcome: {expected}.{proposed}"
            )
    message = (
        f"{note_prefix}Missing confirmed rule examples.\n" + "\n".join(gaps)
        if gaps
        else "Confirmed examples cover all applicable rule example criteria."
    )
    return (
        0,
        message,
        {"examples_state": "gaps" if gaps else "covered", **report},
    )
