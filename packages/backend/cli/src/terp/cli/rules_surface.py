"""Pin inspected business rules and explain a change to the person who owns it."""

from __future__ import annotations

import json
import subprocess
import sys
from decimal import Decimal
from functools import cache
from pathlib import Path

from jsonschema import Draft202012Validator
from terp_spec import spec_dir

from terp.cli.authz_surface import is_pinned
from terp.cli.schema import _condition_text, _formula_text
from terp.core.rules import rule_content_hash

ARTIFACT = "rules-surface.json"
WRITE = "terp inspect schema --format surface > rules-surface.json"


@cache
def _validator():
    schema = (spec_dir() / "rules-declaration.schema.json").read_text(encoding="utf-8")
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
    if missing := graph["unimported_models"]:
        names = ", ".join(f"{model['model']} ({model['path']})" for model in missing)
        raise ValueError(
            f"Cannot review all rules. These models were not loaded: {names}"
        )
    rules = [rule for table in graph["tables"] for rule in table.get("rules", ())]
    return {"schemaVersion": 1, "rules": sorted(rules, key=lambda rule: rule["id"])}


def _body(rule):
    body = rule["body"]
    if rule["kind"] == "invariant":
        return _condition_text(body["condition"])
    if rule["kind"] == "derived":
        return f"{body['target']} = {_formula_text(body['formula'])}"
    return json.dumps(body, ensure_ascii=False, sort_keys=True)


def _ceiling(rule):
    if rule["kind"] == "invariant":
        match rule["body"]["condition"]:
            case {
                "op": "<=",
                "left": {"op": "col", "name": field},
                "right": {"op": "decimal", "value": limit},
            }:
                if rule["columns"].get(field, {}).get("type") == "decimal":
                    return field, Decimal(limit)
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
        before, after = _ceiling(old), _ceiling(new)
        if not changed and before and after and before[0] == after[0]:
            field, previous = before
            limit = after[1]
            lower, upper = sorted((previous, limit))
            outcome = "passes" if previous < limit else "fails"
            notes.append(
                f"{field} above {lower} and up to and including {upper} now {outcome} this rule."
            )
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


def _project_package(root: Path) -> str:
    """Locate the scaffold's top-level <package>/modules directory."""
    if (root / "app" / "modules").is_dir():
        return "app"
    packages = sorted(
        path.parent.name
        for path in root.glob("*/modules")
        if path.is_dir() and path.parent.name.isidentifier()
    )
    if len(packages) > 1:
        raise ValueError(f"Cannot identify one app package among {', '.join(packages)}")
    return packages[0] if packages else "app"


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
                    f"This app pins {ARTIFACT}. Restore or create its reviewed record.\n  {WRITE}",
                    {"rules_state": "missing"},
                )
            return (
                0,
                f"{note_prefix}no {ARTIFACT}; rule drift check skipped.",
                {"rules_state": "not_pinned"},
            )
        # The ORM registry and imported app modules are process-global. Review this
        # project's models in a fresh interpreter, including on repeated verify calls.
        inspected = subprocess.run(  # noqa: S603 - fixed interpreter and command, package is one identifier
            [
                sys.executable,
                "-P",
                "-c",
                "from terp.cli import main; main()",
                "inspect",
                "schema",
                "--package",
                _project_package(root),
                "--format",
                "surface",
            ],
            cwd=root,
            text=True,
            capture_output=True,
            check=False,
        )
        if inspected.returncode:
            raise ValueError(f"Rule inspection failed. {inspected.stderr.strip()}")
        current = _index(json.loads(inspected.stdout, object_pairs_hook=_unique_keys))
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
