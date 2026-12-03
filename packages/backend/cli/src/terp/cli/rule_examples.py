"""Inspect revision-bound examples for decimal boundaries and historical edits."""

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
    _ceiling,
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
from terp.core.rules import DecimalColumn, declared_rules, example_content_hash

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


def boundary_coverage(rules, examples):
    by_rule = _by_rule(examples)
    coverage = []
    for key, rule in sorted(rules.items()):
        ceiling = _ceiling(rule)
        if ceiling is None:
            continue
        field, limit = ceiling
        column = _decimal_column(rule, field)
        context = Context(prec=column.precision + 1)
        unit = Decimal((0, (1,), -column.scale))
        limit = context.quantize(limit, unit)
        targets = [(limit, "accepted")]
        above = context.add(limit, unit)
        if column.decimal(above) is not None:
            targets.append((above, "refused"))
        for target, outcome in targets:
            matches = [
                e for e in by_rule[key] if _exercises(e, column, target, outcome)
            ]
            description = (
                f"{field} at {limit}"
                if target == limit
                else f"{field} at {target} (the first value above {limit})"
            )
            coverage.append(
                dict(
                    ruleId=key,
                    field=field,
                    value=str(target),
                    expected=outcome,
                    **_matches_by_status(matches),
                    description=description,
                )
            )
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


def _historical_edit(example, field, above, unrelated, columns):
    if example["operation"] != "update" or example["expected"]["outcome"] != "accepted":
        return False
    patch = example["changes"]
    if not patch.keys() <= unrelated:
        return False
    try:
        before = _comparable_values(example["before"], columns)
        changes = _comparable_values(patch, columns, request=True)
        expected = _comparable_values(example["expected"].get("values", {}), columns)
    except (KeyError, ValueError):
        return False
    old = before.get(field)
    if old is None or old < above or expected.get(field, old) != old:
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


def _historical_coverage(tables, boundaries, examples):
    # A ceiling at the column maximum has no possible historical violation.
    above = {b["ruleId"]: b for b in boundaries if b["expected"] == "refused"}
    by_rule = _by_rule(examples)
    historical = []
    for table, declarations in tables:
        ceilings = [r for r in declarations if r["id"] in above]
        if not ceilings:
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
        for rule in ceilings:
            key = rule["id"]
            field = above[key]["field"]
            unrelated = editable - _related_fields(field, derived)
            if not comparable & unrelated:
                continue
            column = _decimal_column(rule, field)
            minimum = Decimal(above[key]["value"])
            limit = format(_ceiling(rule)[1], f".{column.scale}f")
            matches = [
                e
                for e in by_rule[key]
                if _historical_edit(e, field, minimum, unrelated, columns)
            ]
            historical.append(
                dict(
                    ruleId=key,
                    field=field,
                    ceiling=limit,
                    expected="accepted",
                    **_matches_by_status(matches),
                    description=f"an unrelated edit that preserves a stored {field} above {limit}",
                )
            )
    return sorted(historical, key=lambda item: item["ruleId"])


def _project_coverage(root):
    graph = project_schema(root, None, reviewing=True)
    rules = _index(_current(graph))
    examples = read_examples(root, rules)
    stale = [row for row in examples if "recordedContentHash" in row]
    if stale:
        raise ValueError("\n".join(describe_example(row) for row in stale))
    boundaries = boundary_coverage(rules, examples)
    tables = (
        (mapper.local_table, declared_rules(mapper.class_))
        for mapper in SQLModel._sa_registry.mappers
    )
    return {
        "boundaries": boundaries,
        "historical_edits": _historical_coverage(tables, boundaries, examples),
    }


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
            report = {"boundaries": [], "historical_edits": []}
    except (OSError, ValueError) as exc:
        return 1, f"Could not check {EXAMPLES}. {exc}", {"examples_state": "unreadable"}
    if not report["boundaries"]:
        return (
            0,
            f"{note_prefix}decimal ceiling examples not applicable.",
            {"examples_state": "not_applicable", **report},
        )
    gaps = []
    for item in (*report["boundaries"], *report["historical_edits"]):
        if not item["confirmed"]:
            proposed = (
                " Proposed: " + ", ".join(item["proposed"]) + "."
                if item["proposed"]
                else ""
            )
            gaps.append(
                f"{item['ruleId']}: No confirmed example for {item['description']}. Expected outcome: {item['expected']}.{proposed}"
            )
    message = (
        note_prefix + "\n".join(gaps)
        if gaps
        else "Confirmed examples cover all applicable decimal ceiling cases."
    )
    return (
        0,
        message,
        {"examples_state": "gaps" if gaps else "covered", **report},
    )
