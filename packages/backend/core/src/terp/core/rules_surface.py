"""The declared business rules as one record, and the app's own check of it (ADR 0231).

``terp inspect schema --format surface`` renders every rule the app's tables declare, each
with a content hash, and the committed ``rules-surface.json`` is their reviewed record (ADR
0230 decision 5). Two halves read it:

**The checks before release** (``rules-surface`` and ``rules-approvals``) import the app's
models in a process of their own and compare the rules they declare with the record and with
their owner's decisions.

**The app, when it starts.** Those checks judge the rules by importing the app, so a rule
declared under a condition can show them one rule and enforce another: a ceiling that is
looser only where the app is deployed, a status move granted only there. So ``create_app``
reduces the rules its process declares with the reduction the inspection makes, and compares
them with the same record, shipped beside the app. Outside ``ENVIRONMENT=local`` any
difference is a boot error, and the app does not serve.

The record also holds each module's decision set (ADR 0234): the level a module declares, and
each decision a declaration-first module names. A set is built in Python like a rule, so it
can differ where the app runs as a rule can, and the app compares it with the record too.
"""

from __future__ import annotations

import json
import logging
import pathlib
from collections.abc import Mapping, Sequence
from typing import Any, NamedTuple

from sqlmodel import SQLModel

from terp.core._rule_records import require_supported_rule
from terp.core.rules import declared_rules

_logger = logging.getLogger("terp.core")

#: The committed record, at the project root beside the other tracked artifacts, and in the
#: working directory of the image the deployment generator writes.
RULES_ARTIFACT = "rules-surface.json"

#: What writes the record: once to adopt it, and again, after the rules' owner has reviewed
#: the change, in a change a reviewer sees.
RULES_ADOPT_HINT = "terp inspect schema --format surface > rules-surface.json"

#: How many differences a startup refusal names before it counts the rest.
_NAMED = 5

#: The order a refusal names differences in: a rule the owner reviewed that is not enforced
#: here first, then a rule enforced differently, then one nobody reviewed.
_ORDER = {"missing": 0, "changed": 1, "added": 2}


def declared_rule_records() -> dict[str, dict[str, Any]]:
    """Every business rule this process declares, by id, as the record holds it.

    The reduction ``terp inspect schema`` makes: :func:`~terp.core.rules.declared_rules` over
    every table mapped on the shared registry. Each record goes through JSON, as it does on its
    way into the file, so a declared rule and a recorded one compare as the same kind of value.
    Rule ids are unique across tables (the mapper refuses a second), so the id is the key.
    """
    rules: dict[str, dict[str, Any]] = {}
    for mapper in SQLModel._sa_registry.mappers:
        for rule in declared_rules(mapper.class_):
            rules[rule["id"]] = json.loads(json.dumps(rule, ensure_ascii=False))
    return rules


class DecisionRecords(NamedTuple):
    """A record's decision sets: each module's set by its name, each decision by its id."""

    modules: dict[str, dict[str, Any]]
    decisions: dict[str, dict[str, Any]]


def declared_decision_records(specs: Sequence[Any]) -> DecisionRecords:
    """The decision sets of *specs*, the composed modules, as the record holds them.

    :func:`~terp.core.decisions.decision_surface` through JSON, as on its way into the file.
    """
    from terp.core.decisions import decision_surface

    surface = json.loads(json.dumps(decision_surface(specs), ensure_ascii=False))
    return DecisionRecords(
        {module["name"]: module for module in surface.get("modules", [])},
        {decision["id"]: decision for decision in surface.get("decisions", [])},
    )


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    document: dict[str, Any] = {}
    for key, value in pairs:
        if key in document:
            raise ValueError(f"the key {key!r} appears twice in one object")
        document[key] = value
    return document


def _read_document(path: pathlib.Path) -> dict[str, Any]:
    document = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_keys)
    if not isinstance(document, dict) or document.get("schemaVersion") != 1:
        raise ValueError("it is not a record of schemaVersion 1")
    return document


def _keyed(items: Any, what: str, key: str, label: str = "") -> dict[str, dict[str, Any]]:
    if not isinstance(items, list):
        raise ValueError(f"it holds no list of {what}s")
    keyed: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get(key), str):
            raise ValueError(f"a {what} in it has no {key}")
        if item[key] in keyed:
            raise ValueError(f"it records {label}{item[key]} twice")
        # This comparison reader also accepts ID-only projections.
        if what == "rule" and "kind" in item:
            require_supported_rule(item)
        keyed[item[key]] = item
    return keyed


def read_rules_record(path: pathlib.Path) -> dict[str, dict[str, Any]]:
    """The recorded rules by id; a ``ValueError`` that says why the record cannot be read.

    Only what the comparison needs is read here: a record of schema version 1 whose rules each
    have an id, recorded once, and, where a kind is given, a kind and semantics version this framework
    reads. Release checks hold the rest to the contract. A rule recorded in any other shape simply
    differs from the rule declared.
    """
    return _keyed(_read_document(path).get("rules"), "rule", "id")


def read_decisions_record(path: pathlib.Path) -> DecisionRecords:
    """The recorded decision sets; a ``ValueError`` that says why they cannot be read.

    A record without ``modules`` or ``decisions`` holds no set, as one written before decision
    sets existed. Each module has a name and each decision an id, recorded once.
    """
    return _decision_records_of(_read_document(path))


def _decision_records_of(document: Mapping[str, Any]) -> DecisionRecords:
    return DecisionRecords(
        _keyed(document.get("modules", []), "module", "name", "module "),
        _keyed(document.get("decisions", []), "decision", "id", "decision "),
    )


def _moved(old: Mapping[str, Any], new: Mapping[str, Any]) -> str:
    """The parts of a record that moved, never its hash alone."""
    parts = sorted(part for part in old.keys() | new.keys() if part != "contentHash" and old.get(part) != new.get(part))
    return ", ".join(parts) or "contentHash"


def rule_differences(
    recorded: Mapping[str, Mapping[str, Any]], declared: Mapping[str, Mapping[str, Any]]
) -> list[str]:
    """One line per rule the record and the process disagree on, the gravest first.

    A rule changed names the parts of its record that moved, never its hash alone, so a reader
    can tell a new owner sentence from a new limit.
    """
    return [line for _order, _key, line in sorted(_rule_found(recorded, declared))]


def _rule_found(
    recorded: Mapping[str, Mapping[str, Any]], declared: Mapping[str, Mapping[str, Any]]
) -> list[tuple[int, str, str]]:
    found = [
        (_ORDER["missing"], key, f"{key} on {recorded[key].get('table')}: in the record, and not declared here")
        for key in recorded.keys() - declared.keys()
    ] + [
        (_ORDER["added"], key, f"{key} on {declared[key]['table']}: declared here, and not in the record")
        for key in declared.keys() - recorded.keys()
    ]
    for key in recorded.keys() & declared.keys():
        old, new = recorded[key], declared[key]
        if old != new:
            line = f"{key} on {new['table']}: declared differently from the record ({_moved(old, new)})"
            found.append((_ORDER["changed"], key, line))
    return found


def decision_differences(recorded: DecisionRecords, declared: DecisionRecords) -> list[str]:
    """One line per module's set and per decision the record and the process disagree on.

    The gravest first, as for rules: what the owner reviewed and this process does not declare,
    then what it declares differently, then what nobody reviewed.
    """
    return [line for _order, _key, line in sorted(_decision_found(recorded, declared))]


def _decision_found(recorded: DecisionRecords, declared: DecisionRecords) -> list[tuple[int, str, str]]:
    old_sets, new_sets = recorded.modules, declared.modules
    found = [
        (_ORDER["missing"], name, f"module {name}: its {old_sets[name].get('level')} decision set is in the "
         "record, and it declares none here")
        for name in old_sets.keys() - new_sets.keys()
    ] + [
        (_ORDER["added"], name, f"module {name}: declares a {new_sets[name]['level']} decision set here, "
         "and the record holds none")
        for name in new_sets.keys() - old_sets.keys()
    ] + [
        (_ORDER["changed"], name, f"module {name}: {old_sets[name].get('level')} in the record, "
         f"{new_sets[name]['level']} here")
        for name in old_sets.keys() & new_sets.keys()
        if old_sets[name] != new_sets[name]
    ]
    old, new = recorded.decisions, declared.decisions
    found += [
        (_ORDER["missing"], key, f"{key} of module {old[key].get('module')}: a decision in the record, and "
         "not named here")
        for key in old.keys() - new.keys()
    ] + [
        (_ORDER["added"], key, f"{key} of module {new[key]['module']}: named here, and not in the record")
        for key in new.keys() - old.keys()
    ] + [
        (_ORDER["changed"], key, f"{key} of module {new[key]['module']}: named differently from the "
         f"record ({_moved(old[key], new[key])})")
        for key in old.keys() & new.keys()
        if old[key] != new[key]
    ]
    return found


def _listed(lines: Sequence[str]) -> str:
    named = "\n".join(f"  - {line}" for line in lines[:_NAMED])
    if len(lines) > _NAMED:
        named += (
            f"\n  ... and {len(lines) - _NAMED} more "
            "(`terp verify --only rules-surface` lists every one)"
        )
    return named


def _problem(
    path: pathlib.Path, declared: Mapping[str, Mapping[str, Any]], decided: DecisionRecords
) -> str | None:
    """What stands between the declared rules and decisions and their record, or ``None``."""
    try:
        document = _read_document(path)
        recorded = _keyed(document.get("rules"), "rule", "id")
        recorded_sets = _decision_records_of(document)
    except (OSError, ValueError) as exc:
        # An unreadable record is not an absent one: writing a fresh file over it would accept
        # whatever the app declares now. It is restored, not replaced.
        return (
            f"{RULES_ARTIFACT} cannot be read ({exc}), so the business rules this app declares "
            "cannot be compared with it. Restore the committed file from version control: "
            "writing it again would accept whatever the app declares now."
        )
    found = _rule_found(recorded, declared) + _decision_found(recorded_sets, decided)
    differences = [line for _order, _key, line in sorted(found)]
    if not differences:
        return None
    return (
        f"this app does not declare the business rules and decisions {RULES_ARTIFACT} records: "
        f"{len(differences)} difference(s):\n"
        + _listed(differences)
        + "\nThe record is what the checks before release compared these rules with, and what "
        "their owner reviewed, so an app that declares other rules here is not the app that "
        "was checked. If the code is right, the change is the rules' owner's to review (in "
        "Terp Studio, on the card that holds the change): once reviewed, write the record "
        "again in a change a reviewer sees, and release that:\n"
        f"  {RULES_ADOPT_HINT}\n"
        "If the record is right, find what declares the rules differently here: a rule or a "
        "decision set declared under a condition, or a model this process does not import when "
        "it starts."
    )


def startup_rules_refusal(*, local: bool, specs: Sequence[Any] = ()) -> str | None:
    """Why this app may not start, or ``None``: it declares what its record says (ADR 0231).

    The runtime half of the ``rules-surface`` check, run by ``create_app`` once the app is
    composed, when every model the app imports is mapped. *specs* are the modules it composed,
    whose decision sets the record holds too (ADR 0234).

    The record is ``rules-surface.json`` in the working directory: the project root where an
    app is developed, and ``/srv`` in the image the deployment generator writes, whose
    ``Dockerfile.prod`` copies the record there. Without one there is nothing to compare
    with; outside local an app that declares rules says so in its log, because declaring a
    rule adopts its record (ADR 0230 decision 5) and the release checks hold the app to it.

    *local* (``ENVIRONMENT=local``) turns the refusal into a warning: a developer who changes
    a rule runs it at once, and writes the record once its owner has reviewed the change. An
    empty record is passed over there in silence, as one the shell has just emptied to write
    it. Everywhere else an empty record is an unreadable one, and refused.
    """
    declared = declared_rule_records()
    decided = declared_decision_records(specs)
    sets = f" and the decision sets of {len(decided.modules)} module(s)" if decided.modules else ""
    path = pathlib.Path.cwd() / RULES_ARTIFACT
    if not path.is_file():
        if (declared or decided.modules) and not local:
            _logger.warning(
                "this app declares %d business rule(s)%s and there is no %s in the working "
                "directory, so they were not compared with their reviewed record (ADR 0231). "
                "Copy the record beside the app, as the rendered Dockerfile.prod does",
                len(declared),
                sets,
                RULES_ARTIFACT,
            )
        return None
    if local and path.stat().st_size == 0:
        return None
    problem = _problem(path, declared, decided)
    if problem is None:
        if not local:
            _logger.info(
                "%s matches the business rules this app declares (%d)%s", RULES_ARTIFACT, len(declared), sets
            )
        return None
    if local:
        _logger.warning(
            "%s\nOutside ENVIRONMENT=local this app refuses to start on this (ADR 0231).", problem
        )
        return None
    return problem


__all__ = [
    "RULES_ADOPT_HINT",
    "RULES_ARTIFACT",
    "DecisionRecords",
    "decision_differences",
    "declared_decision_records",
    "declared_rule_records",
    "read_decisions_record",
    "read_rules_record",
    "rule_differences",
    "startup_rules_refusal",
]
