"""Inspect revision-bound examples and report gaps at exact decimal ceilings."""

from __future__ import annotations

import json
from collections import defaultdict
from decimal import Context, Decimal, InvalidOperation
from stat import S_ISREG

from terp.cli.rules_approvals import APPROVALS, _decisions
from terp.cli.rules_surface import _ceiling, _unique_keys, _validator, live_rules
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
    return expected["outcome"] == outcome and (
        outcome == "accepted" or expected["reason"] == "validation_failed"
    )


def boundary_coverage(rules, examples):
    by_rule = defaultdict(list)
    for example in examples:
        by_rule[example["ruleId"]].append(example)
    coverage = []
    for key, rule in sorted(rules.items()):
        ceiling = _ceiling(rule)
        if ceiling is None:
            continue
        field, limit = ceiling
        metadata = rule["columns"][field]
        column = DecimalColumn(
            name=field, precision=metadata["precision"], scale=metadata["scale"],
            personal=metadata["personal"], nullable=metadata["nullable"],
        )
        context = Context(prec=column.precision + 1)
        unit = Decimal((0, (1,), -column.scale))
        limit = context.quantize(limit, unit)
        targets = [(limit, "accepted")]
        above = context.add(limit, unit)
        if column.decimal(above) is not None:
            targets.append((above, "refused"))
        for target, outcome in targets:
            matches = [
                e
                for e in by_rule[key]
                if _exercises(e, column, target, outcome)
            ]
            confirmed = [e["id"] for e in matches if e["status"] == "confirmed"]
            proposed = [e["id"] for e in matches if e["status"] == "proposed"]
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
                    confirmed=confirmed,
                    proposed=proposed,
                    description=description,
                )
            )
    return coverage


def verify_examples(root, note_prefix):
    try:
        path = root / EXAMPLES
        if (
            path.exists()
            or path.is_symlink()
            or any(root.glob("*/modules"))
            or (root / "rules-surface.json").exists()
        ):
            rules = live_rules(root)
            examples = read_examples(root, rules)
            stale = [row for row in examples if "recordedContentHash" in row]
            if stale:
                raise ValueError("\n".join(describe_example(row) for row in stale))
            coverage = boundary_coverage(rules, examples)
        else:
            coverage = []
    except (OSError, ValueError) as exc:
        return 1, f"Could not check {EXAMPLES}. {exc}", {"examples_state": "unreadable"}
    if not coverage:
        return (
            0,
            f"{note_prefix}decimal ceiling examples not applicable.",
            {"examples_state": "not_applicable", "boundaries": []},
        )
    gaps = []
    for item in coverage:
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
        else "Confirmed examples cover the decimal ceiling boundaries."
    )
    return (
        0,
        message,
        {"examples_state": "gaps" if gaps else "covered", "boundaries": coverage},
    )
