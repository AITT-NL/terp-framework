"""Pin inspected business rules and explain a change to the person who owns it.

The pin also holds each module's decision set (ADR 0234): its level, and each decision a
declaration-first module names. A change to a set is explained like a change to a rule.
"""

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
from terp.core.rules import decision_content_hash, rule_content_hash
from terp.core.rules_surface import RULES_ARTIFACT, DecisionRecords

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


def _load(path):
    return json.loads(
        Path(path).read_text(encoding="utf-8"), object_pairs_hook=_unique_keys
    )


def _read(path):
    return _index(_load(path))


def _decisions_of(document, rules):
    """The decision sets of a valid *document* whose rules are *rules*, held to each other."""
    modules = {}
    for module in document.get("modules", ()):
        if module["name"] in modules:
            raise ValueError(f"Duplicate decision set of module {module['name']}")
        modules[module["name"]] = module
    decisions = {}
    for decision in document.get("decisions", ()):
        key, module = decision["id"], decision["module"]
        if key in decisions:
            raise ValueError(f"Duplicate decision ID {key}")
        if modules.get(module, {}).get("level") != "declaration-first":
            raise ValueError(
                f"{key} is named by module {module}, which the record does not hold as declaration-first"
            )
        if (decision["kind"] == "rule") != (key in rules):
            raise ValueError(
                f"{key} is recorded as a {decision['kind']} decision, and the record "
                f"{'holds no' if decision['kind'] == 'rule' else 'holds a'} rule by that ID"
            )
        if decision["kind"] == "custom" and decision["contentHash"] != decision_content_hash(decision):
            raise ValueError(f"{key} has a content hash that disagrees with its record")
        decisions[key] = decision
    return DecisionRecords(modules, decisions)


def _current(graph, decided=None):
    require_loaded_models(graph)
    rules = [rule for table in graph["tables"] for rule in table.get("rules", ())]
    return {
        "schemaVersion": 1,
        "rules": sorted(rules, key=lambda rule: rule["id"]),
        **(decided or {}),
    }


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


def _made_in_code(decision):
    return f"Made by operation {decision['operation']} in {decision['implementation']}."


def _explain_decision(old, new):
    """What the owner of a module reads about one decision of its set."""
    if new is None:
        if old["kind"] == "custom":
            return [
                f"No longer tracked: a decision of module {old['module']} made in code. "
                f"Previously: {old['says']}",
                _made_in_code(old),
            ]
        return [f"No longer tracked as a decision of module {old['module']}."]
    if old is None:
        if new["kind"] == "custom":
            return [f"Added, made in code by module {new['module']}: {new['says']}", _made_in_code(new)]
        return [f"Tracked as a decision of module {new['module']}, made by its declared rule."]
    if old["kind"] != new["kind"]:
        if new["kind"] == "custom":
            return [f"Now made in custom code: {new['says']}", _made_in_code(new)]
        return [f"Now made by a declared rule, no longer in custom code. Previously: {old['says']}"]
    labels = (("module", "Module"), ("says", "Owner sentence"), ("operation", "Operation"),
              ("implementation", "Implementation"))
    return [f"{label}: {old[key]} → {new[key]}" for key, label in labels if old.get(key) != new.get(key)]


def _decision_changes(previous, current):
    """How two records' decision sets differ: each module's level, then each decision."""
    modules = [
        {
            "name": name,
            "before": previous.modules.get(name, {}).get("level"),
            "after": current.modules.get(name, {}).get("level"),
        }
        for name in sorted(previous.modules.keys() | current.modules.keys())
        if previous.modules.get(name) != current.modules.get(name)
    ]
    decisions = []
    for key in sorted(previous.decisions.keys() | current.decisions.keys()):
        old, new = previous.decisions.get(key), current.decisions.get(key)
        if old != new:
            decisions.append({"id": key, "before": old, "after": new, "details": _explain_decision(old, new)})
    return modules, decisions


def _level(level):
    return level or "no decision set"


def _review_text(changes, modules=(), decisions=()):
    if not (changes or modules or decisions):
        return "The recorded business rules match."
    lines = []
    if changes:
        lines.append("The owner of each changed rule reviews the following decisions.")
    for change in changes:
        lines.append(change["id"])
        lines.extend(f"  {detail}" for detail in change["details"])
    if modules or decisions:
        lines.append("The owner of each module reviews these changes to its decision set.")
    lines.extend(f"Module {m['name']}: {_level(m['before'])} → {_level(m['after'])}" for m in modules)
    for decision in decisions:
        lines.append(decision["id"])
        lines.extend(f"  {detail}" for detail in decision["details"])
    return "\n".join(lines)


def render_review(graph, fmt: str, previous_path: str | None, decided=None) -> str:
    document = _current(graph, decided)
    current = _index(document)
    current_sets = _decisions_of(document, current)
    if previous_path is None:
        return json.dumps(document, indent=2, ensure_ascii=False, sort_keys=True)
    if fmt == "surface":
        raise ValueError("--compare-rules accepts --format text or json")
    previous_document = _load(previous_path)
    previous = _index(previous_document)
    changes = _changes(previous, current)
    modules, decisions = _decision_changes(_decisions_of(previous_document, previous), current_sets)
    if fmt == "json":
        return json.dumps(
            {"rule_changes": changes, "module_changes": modules, "decision_changes": decisions},
            indent=2,
            ensure_ascii=False,
        )
    return _review_text(changes, modules, decisions)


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


def live_record(root):
    """The record ``terp inspect schema --format surface`` writes, from a fresh interpreter."""
    return _inspect_json(
        root,
        "from terp.cli import main; main()",
        "inspect",
        "schema",
        "--format",
        "surface",
    )


def live_rules(root):
    return _index(live_record(root))


def verify_surface(root: Path, note_prefix: str):
    path = root / ARTIFACT
    try:
        try:
            document = _load(path)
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
        previous = _index(document)
        previous_sets = _decisions_of(document, previous)
        live = live_record(root)
        current = _index(live)
        changes = _changes(previous, current)
        modules, decisions = _decision_changes(previous_sets, _decisions_of(live, current))
    except (OSError, ValueError) as exc:
        return 1, f"Could not compare {ARTIFACT}. {exc}", {"rules_state": "unreadable"}
    fields = {"rule_changes": changes, "module_changes": modules, "decision_changes": decisions}
    if changes or modules or decisions:
        return (
            1,
            _review_text(changes, modules, decisions)
            + (
                "\nCorrect unintended changes in code. For intended changes, review the record with its owner before updating it."
            ),
            {"rules_state": "changed", **fields},
        )
    return 0, _review_text(changes), {"rules_state": "matches", **fields}
