"""Pin inspected business rules and explain a change to the person who owns it."""

from __future__ import annotations

import json
import subprocess
import sys
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import NamedTuple

from jsonschema import Draft202012Validator
from terp_spec import spec_dir

from terp.cli.authz_surface import is_pinned
from terp.cli.schema import _condition_text, _formula_text, require_loaded_models
from terp.core.rules import rule_content_hash
from terp.core.rules_surface import RULES_ARTIFACT

#: The record the app also compares the rules it declares with when it starts (ADR 0231).
ARTIFACT = RULES_ARTIFACT


@cache
def _validator(name="rules-declaration"):
    schema = (spec_dir() / f"{name}.schema.json").read_text(encoding="utf-8")
    return Draft202012Validator(json.loads(schema))


def _index(document):
    if error := next(_validator().iter_errors(document), None):
        raise ValueError(f"Invalid rule surface at {error.json_path}: {error.message}")
    by_id = {}
    for rule in document["rules"]:
        key = rule["id"]
        if key in by_id:
            raise ValueError(f"Duplicate rule ID {key}")
        if rule["contentHash"] != rule_content_hash(rule):
            raise ValueError(f"{key} has a content hash that disagrees with its record")
        by_id[key] = rule
    return by_id


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key {key!r}")
        result[key] = value
    return result


def _read(path):
    return _index(
        json.loads(
            Path(path).read_text(encoding="utf-8"), object_pairs_hook=_unique_keys
        )
    )


def _current(graph):
    require_loaded_models(graph)
    rules = [rule for table in graph["tables"] for rule in table.get("rules", ())]
    return {"schemaVersion": 1, "rules": sorted(rules, key=lambda rule: rule["id"])}


def _body(rule):
    body = rule["body"]
    if rule["kind"] == "invariant":
        return _condition_text(body["condition"])
    if rule["kind"] == "derived":
        return f"{body['target']} = {_formula_text(body['formula'])}"
    return json.dumps(body, ensure_ascii=False, sort_keys=True)


class _DecimalBound(NamedTuple):
    field: str
    operator: str
    limit: Decimal

    def accepts(self, value):
        return value <= self.limit if self.operator == "<=" else value >= self.limit


def _decimal_bound(rule):
    if rule["kind"] == "invariant":
        match rule["body"]["condition"]:
            case {
                "op": ("<=" | ">=") as operator,
                "left": {"op": "col", "name": field},
                "right": {"op": "decimal", "value": limit},
            }:
                if rule["columns"].get(field, {}).get("type") == "decimal":
                    return _DecimalBound(field, operator, Decimal(limit))
    return None


def _explain(old, new):
    if old is None:
        return [f"Added. {new['says']}", _body(new)]
    if new is None:
        return [f"Removed. Previously: {old['says']}", _body(old)]
    notes = []
    binding = (
        "kind",
        "table",
        "semanticsVersion",
        "columns",
        "reads",
        "writes",
        "dependencies",
    )
    changed = [key for key in binding if old[key] != new[key]]
    if changed:
        notes.append(f"Changed rule binding: {', '.join(changed)}.")
    if old["body"] != new["body"]:
        notes.append(f"{_body(old)} → {_body(new)}")
        before, after = _decimal_bound(old), _decimal_bound(new)
        if (
            not changed
            and before
            and after
            and before.field == after.field
            and before.operator == after.operator
            and before.limit != after.limit
        ):
            lower, upper = sorted((before.limit, after.limit))
            interval = (
                f"above {lower:f} and up to and including {upper:f}"
                if after.operator == "<="
                else f"at or above {lower:f} and below {upper:f}"
            )
            outcome = "passes" if after.accepts(before.limit) else "fails"
            notes.append(f"{after.field} {interval} now {outcome} this rule.")
    for key, label in (("says", "Owner sentence"), ("source", "Source")):
        if old.get(key) != new.get(key):
            notes.append(
                f"{label}: {old.get(key, '(none)')} → {new.get(key, '(none)')}"
            )
    return notes


def _changes(previous, current):
    changes = []
    for key in sorted(previous.keys() | current.keys()):
        old, new = previous.get(key), current.get(key)
        if old != new:
            changes.append(
                {
                    "id": key,
                    "before": old and old["contentHash"],
                    "after": new and new["contentHash"],
                    "details": _explain(old, new),
                }
            )
    return changes


def _review_text(changes):
    if not changes:
        return "The recorded business rules match."
    lines = ["The owner of each changed rule reviews the following decisions."]
    for change in changes:
        lines.append(change["id"])
        lines.extend(f"  {detail}" for detail in change["details"])
    return "\n".join(lines)


def render_review(graph, fmt: str, previous_path: str | None) -> str:
    document = _current(graph)
    current = _index(document)
    if previous_path is None:
        return json.dumps(document, indent=2, ensure_ascii=False, sort_keys=True)
    if fmt == "surface":
        raise ValueError("--compare-rules accepts --format text or json")
    changes = _changes(_read(previous_path), current)
    if fmt == "json":
        return json.dumps({"rule_changes": changes}, indent=2, ensure_ascii=False)
    return _review_text(changes)


def _inspect_json(root, *args):
    # The ORM registry and imported app modules are process-global. Review this
    # project's models in a fresh interpreter, including on repeated verify calls.
    inspected = subprocess.run(  # noqa: S603 - fixed internal inspection commands; root sets only cwd
        [
            sys.executable,
            "-P",
            "-c",
            *args,
        ],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )
    if inspected.returncode:
        raise ValueError(f"Rule inspection failed. {inspected.stderr.strip()}")
    return json.loads(inspected.stdout, object_pairs_hook=_unique_keys)


def holds_modules(root):
    """Whether *root* holds an app whose models can declare rules."""
    return (
        (root / "app").is_dir()
        or (root / "control_plane").is_dir()
        or any(root.glob("*/modules"))
    )


def live_rules(root):
    return _index(
        _inspect_json(
            root,
            "from terp.cli import main; main()",
            "inspect",
            "schema",
            "--format",
            "surface",
        )
    )


def verify_surface(root: Path, note_prefix: str):
    path = root / ARTIFACT
    try:
        try:
            previous = _read(path)
        except FileNotFoundError:
            if path.is_symlink():
                raise ValueError(f"{ARTIFACT} points to a missing file") from None
            if is_pinned(root, "rules-surface"):
                return (
                    1,
                    f"This app pins {ARTIFACT}. Restore its reviewed record. For first adoption, run terp guide business-rules.",
                    {"rules_state": "missing"},
                )
            return (
                0,
                f"{note_prefix}no {ARTIFACT}; rule drift check skipped.",
                {"rules_state": "not_pinned"},
            )
        current = live_rules(root)
        changes = _changes(previous, current)
    except (OSError, ValueError) as exc:
        return 1, f"Could not compare {ARTIFACT}. {exc}", {"rules_state": "unreadable"}
    if changes:
        return (
            1,
            _review_text(changes)
            + (
                "\nCorrect unintended changes in code. For intended changes, review the record with its owner before updating it."
            ),
            {"rules_state": "changed", "rule_changes": changes},
        )
    return 0, _review_text(changes), {"rules_state": "matches", "rule_changes": []}
