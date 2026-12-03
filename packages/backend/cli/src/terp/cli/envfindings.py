"""The verdict on a whole ``environment.schema.json``: every reason Studio's reader refuses it.

Three callers take it. ``terp verify --only env-seams`` and ``terp env`` read the manifest
from the project's directory (:func:`manifest_findings`). ``terp release sign`` reads the one
the signed commit holds from git, never from a directory, and carries it into the signed
manifest only where this verdict is empty (:func:`schema_findings`, ADR 0229). It is one
verdict over the manifest's bytes, wherever they come from. Two things can still differ:
``sign`` runs the newest framework release's rules (ADR 0228 decision 6) while the gate runs
the app's pinned ``terp-cli``, which may not know a newer rule; and ``env-seams`` adds its seam
findings, about the compose files, beside this verdict on the manifest's shape.

A module of its own because :mod:`terp.cli.envschema` holds the dialect and the rule for
each declaration, and was at the package's size limit; the rule for each declaration stays
there (:func:`terp.cli.envschema.property_findings`), and this adds the rules of the file.

The first of them is the file's text, read as strictly as Terp Studio and the runner read a
release's carried schema before its dialect: a key written twice in one object, ``NaN`` or an
infinity, a Unicode escape that leaves half a surrogate pair, and objects and arrays nested
deeper than :data:`DEEPEST` are each a finding. Python's own reader takes all four, and keeps
the last of two keys of one name, so a schema that declared a variable secret and then plain
read here as plain and could be signed, for the strict reader to refuse the release. Every number is
read, a fraction or an exponent among them: the strict reading of a schema takes any number,
and no rule of the dialect reads one.
"""

from __future__ import annotations

import json
import pathlib
from dataclasses import dataclass
from typing import Any

from terp.cli.envrequired import required_twice
from terp.cli.envschema import APP_ENV_SCHEMA_FILE, MAX_PROPERTIES, ManifestFinding, property_findings

#: How deep a manifest's objects and arrays may nest, the document itself the first level: the
#: bound the strict reader holds a release's files to, which Python's own reader goes far past.
DEEPEST = 64

#: What every finding on the text says after its fault: the strict reader refuses the file whole.
_STRICT = "the deploy side reads the file strictly and refuses it whole"


class _Object(dict):
    """An object of the manifest as Python reads one, the last of two keys of one name kept,
    with what that reading drops: each key written again, and the value it replaced."""

    def __init__(self, pairs: list[tuple[str, Any]]) -> None:
        super().__init__()
        self.replaced: list[tuple[str, Any]] = []
        for key, value in pairs:
            if key in self:
                self.replaced.append((key, self[key]))
            self[key] = value


@dataclass(frozen=True)
class _Constant:
    """``NaN``, ``Infinity`` or ``-Infinity``, which Python reads as a number and JSON has not."""

    name: str


def manifest_findings(project_root: pathlib.Path) -> list[ManifestFinding]:
    """Every reason Studio's fail-closed reader would refuse this app's manifest.

    An absent manifest has no shape to refuse — the same no-op an app that has not
    adopted the seam gets everywhere else. Studio raises on the *first* defect; this
    reports all of them, because an author fixing one per gate run pays exactly the
    round trip this exists to remove.
    """
    path = project_root / APP_ENV_SCHEMA_FILE
    if not path.is_file():
        return []
    try:
        content = path.read_bytes()
    except OSError as exc:
        return [ManifestFinding("", f"is not valid JSON ({exc})")]
    return schema_findings(content)


def schema_findings(content: bytes) -> list[ManifestFinding]:
    """Every reason Studio's fail-closed reader would refuse a manifest whose bytes are
    *content*: :func:`manifest_findings` for a file, and ``terp release sign`` for the one a
    commit holds."""
    try:
        data = json.loads(content.decode("utf-8"), object_pairs_hook=_Object, parse_constant=_Constant)
    except (ValueError, RecursionError) as exc:
        # RecursionError: nested deeper than Python's JSON reader goes, which is no manifest.
        return [ManifestFinding("", f"is not valid JSON ({exc})")]
    findings = _text_findings(data)
    # Each of the two below makes every later reading of the dialect meaningless, so each ends
    # the verdict; the findings on the text stand beside it, since the text is read whole.
    if not isinstance(data, dict) or data.get("type") != "object":
        return [*findings, ManifestFinding("", 'must be a JSON object with "type": "object"')]
    properties = data.get("properties", {})
    if not isinstance(properties, dict):
        return [*findings, ManifestFinding("", '"properties" must be an object of declarations')]

    if len(properties) > MAX_PROPERTIES:
        findings.append(
            ManifestFinding(
                "",
                f"declares {len(properties)} variables -- at most {MAX_PROPERTIES} "
                "are allowed",
            )
        )
    for name, prop in properties.items():
        findings.extend(property_findings(name, prop))

    required = data.get("required", [])
    if not isinstance(required, list) or not all(isinstance(n, str) for n in required):
        findings.append(
            ManifestFinding("", '"required" must be a list of declared variable names')
        )
    else:
        findings.extend(
            ManifestFinding(name, 'is in "required" but not declared in "properties"')
            for name in required
            if name not in properties
        )
        findings.extend(
            ManifestFinding(
                name,
                'is in "required" and has "requiredIn" -- "required" already means every '
                "environment; keep one",
            )
            for name in required_twice(required, properties)
        )
    return findings


def _text_findings(document: Any) -> list[ManifestFinding]:
    """Every reason the strict reading refuses the text *document* was read from, in the text's
    order, the depth first: *document* as :func:`schema_findings` reads it, its objects
    :class:`_Object` and its constants :class:`_Constant`.

    A value a repeated key replaced is read too, so one run names every fault the text holds.
    Read without recursion, since Python's reader nests as deep as its own stack allows.
    """
    findings: list[ManifestFinding] = []
    deepest = 0
    # Each place is (its parent's place, its key or index), None the document itself, so a
    # step deeper costs the same at every depth, and a subject is spelled only for a finding.
    pending: list[tuple[Any, Any, int]] = [(document, None, 0)]
    while pending:
        value, place, depth = pending.pop()
        if isinstance(value, _Constant):
            findings.append(
                ManifestFinding(
                    _subject(place),
                    f"is {value.name}, which is not a JSON number -- {_STRICT}; write a "
                    "number, or a string",
                )
            )
        elif isinstance(value, str) and not _whole(value):
            findings.append(ManifestFinding(_subject(place), _half_pair("holds")))
        elif isinstance(value, (_Object, list)):
            depth += 1
            deepest = max(deepest, depth)
            if isinstance(value, list):
                items = list(enumerate(value))
            else:
                if not all(_whole(key) for key in value):
                    # The object's place, never the key's: the key would print half a character.
                    findings.append(ManifestFinding(_subject(place), _half_pair("has a key that holds")))
                findings.extend(
                    ManifestFinding(
                        _subject((place, key)),
                        f"is written twice in one object -- JSON readers differ on which one "
                        f"counts, and {_STRICT}; keep one",
                    )
                    for key in dict.fromkeys(key for key, _replaced in value.replaced)
                )
                items = [*value.items(), *value.replaced]
            pending.extend((item, (place, key), depth) for key, item in reversed(items))
    if deepest > DEEPEST:
        findings.insert(
            0,
            ManifestFinding(
                "",
                f"nests objects and arrays deeper than {DEEPEST} levels, the document itself "
                f"the first -- {_STRICT}; flatten it",
            ),
        )
    return findings


def _half_pair(what: str) -> str:
    """The finding on a lone surrogate, in a string or in a key, *what* saying which."""
    return (
        f"{what} a lone surrogate, half of an escaped pair -- {_STRICT}; escape both halves of "
        "the pair, or write the character itself"
    )


def _whole(text: str) -> bool:
    """Whether *text* is whole characters: no escape in the text left half a surrogate pair."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _subject(place: Any) -> str:
    """Where *place* is, in the form the dialect's findings take: ``NAME`` and ``NAME.field``
    for what ``"properties"`` declares, the path from the top for anything else, an item of a
    list as ``[index]``, and ``""`` for the document itself. A key's half pair is spelled as
    its escape, so a subject always prints."""
    steps: list[Any] = []
    while place is not None:
        place, step = place
        steps.append(step)
    steps.reverse()
    if len(steps) > 1 and steps[0] == "properties":
        steps = steps[1:]
    subject = ""
    for step in steps:
        if isinstance(step, int):
            subject += f"[{step}]"
        else:
            subject += ("." if subject else "") + step.encode("utf-8", "backslashreplace").decode("utf-8")
    return subject
