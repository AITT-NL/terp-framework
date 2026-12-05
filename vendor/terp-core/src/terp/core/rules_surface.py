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
"""

from __future__ import annotations

import json
import logging
import pathlib
from collections.abc import Mapping, Sequence
from typing import Any

from sqlmodel import SQLModel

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


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    document: dict[str, Any] = {}
    for key, value in pairs:
        if key in document:
            raise ValueError(f"the key {key!r} appears twice in one object")
        document[key] = value
    return document


def read_rules_record(path: pathlib.Path) -> dict[str, dict[str, Any]]:
    """The recorded rules by id; a ``ValueError`` that says why the record cannot be read.

    Only what the comparison needs is read here: a record of schema version 1 whose rules each
    have an id, recorded once. The release checks hold the rest of it to the contract, and a
    rule recorded in any other shape simply differs from the rule declared.
    """
    document = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_keys)
    if not isinstance(document, dict) or document.get("schemaVersion") != 1:
        raise ValueError("it is not a record of schemaVersion 1")
    if not isinstance(document.get("rules"), list):
        raise ValueError("it holds no list of rules")
    recorded: dict[str, dict[str, Any]] = {}
    for rule in document["rules"]:
        if not isinstance(rule, dict) or not isinstance(rule.get("id"), str):
            raise ValueError("a rule in it has no id")
        if rule["id"] in recorded:
            raise ValueError(f"it records {rule['id']} twice")
        recorded[rule["id"]] = rule
    return recorded


def rule_differences(
    recorded: Mapping[str, Mapping[str, Any]], declared: Mapping[str, Mapping[str, Any]]
) -> list[str]:
    """One line per rule the record and the process disagree on, the gravest first.

    A rule changed names the parts of its record that moved, never its hash alone, so a reader
    can tell a new owner sentence from a new limit.
    """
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
            parts = sorted(
                part for part in old.keys() | new.keys() if part != "contentHash" and old.get(part) != new.get(part)
            )
            found.append(
                (
                    _ORDER["changed"],
                    key,
                    f"{key} on {new['table']}: declared differently from the record "
                    f"({', '.join(parts) or 'contentHash'})",
                )
            )
    return [line for _order, _key, line in sorted(found)]


def _listed(lines: Sequence[str]) -> str:
    named = "\n".join(f"  - {line}" for line in lines[:_NAMED])
    if len(lines) > _NAMED:
        named += (
            f"\n  ... and {len(lines) - _NAMED} more "
            "(`terp verify --only rules-surface` lists every one)"
        )
    return named


def _problem(path: pathlib.Path, declared: Mapping[str, Mapping[str, Any]]) -> str | None:
    """What stands between the declared rules and their record, or ``None`` when they agree."""
    try:
        recorded = read_rules_record(path)
    except (OSError, ValueError) as exc:
        # An unreadable record is not an absent one: writing a fresh file over it would accept
        # whatever the app declares now. It is restored, not replaced.
        return (
            f"{RULES_ARTIFACT} cannot be read ({exc}), so the business rules this app declares "
            "cannot be compared with it. Restore the committed file from version control: "
            "writing it again would accept whatever the app declares now."
        )
    differences = rule_differences(recorded, declared)
    if not differences:
        return None
    return (
        f"this app does not declare the business rules {RULES_ARTIFACT} records: "
        f"{len(differences)} difference(s):\n"
        + _listed(differences)
        + "\nThe record is what the checks before release compared these rules with, and what "
        "their owner reviewed, so an app that declares other rules here is not the app that "
        "was checked. If the code is right, the change is the rules' owner's to review (in "
        "Terp Studio, on the card that holds the change): once reviewed, write the record "
        "again in a change a reviewer sees, and release that:\n"
        f"  {RULES_ADOPT_HINT}\n"
        "If the record is right, find what declares the rules differently here: a rule "
        "declared under a condition, or a model this process does not import when it starts."
    )


def startup_rules_refusal(*, local: bool) -> str | None:
    """Why this app may not start, or ``None``: it declares what its record says (ADR 0231).

    The runtime half of the ``rules-surface`` check, run by ``create_app`` once the app is
    composed, when every model the app imports is mapped.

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
    path = pathlib.Path.cwd() / RULES_ARTIFACT
    if not path.is_file():
        if declared and not local:
            _logger.warning(
                "this app declares %d business rule(s) and there is no %s in the working "
                "directory, so they were not compared with their reviewed record (ADR 0231). "
                "Copy the record beside the app, as the rendered Dockerfile.prod does",
                len(declared),
                RULES_ARTIFACT,
            )
        return None
    if local and path.stat().st_size == 0:
        return None
    problem = _problem(path, declared)
    if problem is None:
        if not local:
            _logger.info(
                "%s matches the business rules this app declares (%d)", RULES_ARTIFACT, len(declared)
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
    "declared_rule_records",
    "read_rules_record",
    "rule_differences",
    "startup_rules_refusal",
]
