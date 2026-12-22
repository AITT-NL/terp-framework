"""Shared business-rule metadata and canonical revision encoding."""

import hashlib
import json
import re


# The contract requires at least one visible character and Unicode scalar text.
_VISIBLE = re.compile(
    r"[^\x00-\x20\x7f-\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]"
)


def valid_text(text: str) -> bool:
    return (
        isinstance(text, str)
        and bool(_VISIBLE.search(text))
        and not re.search(r"[\ud800-\udfff]", text)
    )


def validate_metadata(rule_id: str, says: str, source: str | None) -> None:
    if not re.fullmatch(r"[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_-]*)*", rule_id):
        raise ValueError(f"Invalid business rule ID {rule_id!r}")
    if not valid_text(says) or (source is not None and not valid_text(source)):
        raise ValueError(
            f"{rule_id} needs a nonempty owner sentence and source if provided"
        )


#: The meaning this framework writes and reads for each kind. A changed meaning is a new version.
RULE_SEMANTICS = {"invariant": 1, "derived": 1, "transitions": 1, "locked_fields": 1}


def require_supported_rule(rule: dict) -> None:
    """Never let an older reader present only the sentence of an unfamiliar rule."""
    kind = rule.get("kind")
    if kind not in RULE_SEMANTICS:
        raise ValueError(f"Unsupported rule kind for {rule['id']}. Update the reader before reviewing these rules.")
    if rule.get("semanticsVersion") != RULE_SEMANTICS[kind]:
        raise ValueError(
            f"Unsupported semantics version for {rule['id']}. Update the reader before reviewing these rules."
        )


def rule_record(
    rule, table: str, kind: str, *, columns, reads, writes, dependencies, body
) -> dict:
    record = {
        "id": rule.id,
        "table": table,
        "kind": kind,
        "says": rule.says,
        "semanticsVersion": RULE_SEMANTICS[kind],
        "columns": columns,
        "reads": reads,
        "writes": writes,
        "dependencies": dependencies,
        "body": body,
    }
    if rule.source is not None:
        record["source"] = rule.source
    return {**record, "contentHash": rule_content_hash(record)}


def rule_content_hash(record: dict) -> str:
    """Identify a bound rule from its content, excluding its own revision field."""
    return _revision_hash("rule", record)


def decision_content_hash(record: dict) -> str:
    """Identify a decision made in code from its record: a change inside its code leaves it."""
    return _revision_hash("decision", record)


def example_content_hash(record: dict) -> str:
    """Identify an example independently of its rule revision or grant ordering."""
    record = {**record, "grants": sorted(set(record["grants"]))}
    for key in ("before", "changes"):
        if key in record:
            record[key] = _example_row(record[key])
    expected = record["expected"]
    if "values" in expected:
        record["expected"] = {**expected, "values": _example_row(expected["values"])}
    return _revision_hash("example", record)


def _example_row(row):
    # JSON Schema integers include 1.0; the canonical encoding uses 1.
    result = dict(row)
    for field, value in row.items():
        if type(value) in (int, float):
            if abs(value) > 2**53 - 1 or (
                isinstance(value, float) and not value.is_integer()
            ):
                raise ValueError(f"Example field {field} needs an interoperable integer")
            result[field] = int(value)
    return result


def _revision_hash(subject: str, record: dict) -> str:
    record = {key: value for key, value in record.items() if key != "contentHash"}
    canonical = json.dumps(
        {"schemaVersion": 1, "subject": subject, "record": record},
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode()
    return "sha256:" + hashlib.sha256(canonical).hexdigest()
