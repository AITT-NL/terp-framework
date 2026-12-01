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


def rule_record(
    rule, table: str, kind: str, *, columns, reads, writes, dependencies, body
) -> dict:
    record = {
        "id": rule.id,
        "table": table,
        "kind": kind,
        "says": rule.says,
        "semanticsVersion": 1,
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
    record = {key: value for key, value in record.items() if key != "contentHash"}
    canonical = json.dumps(
        {"schemaVersion": 1, "subject": "rule", "record": record},
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode()
    return "sha256:" + hashlib.sha256(canonical).hexdigest()
