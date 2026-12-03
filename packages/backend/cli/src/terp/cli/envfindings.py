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

The first of them is the file's text, read as strictly as Terp Studio reads a release's
carried schema before its dialect, as the runner will: objects and arrays nested deeper than
:data:`DEEPEST`, counted on the text before anything parses it, are the whole verdict, as they
are the strict reader's first refusal; below that, a key written twice in one object, ``NaN``
or an infinity, and a Unicode escape that leaves half a surrogate pair are each a finding.
Python's own reader takes all four, and keeps the last of two keys of one name, so a schema
that declared a variable secret and then plain read here as plain and could be signed, for the
strict reader to refuse the release. Every number is read as its text (:mod:`terp.cli.envjson`),
a fraction, an exponent and one past what Python converts among them: the strict reading of a
schema takes any number, and no rule of the dialect reads one.

A finding on the text names where it is as the dialect's findings do, and goes no further than
a declaration's field or a key at the top: nothing an author wrote inside a value, a default
beside a secret among them, is printed, and a key that is not plain is spelled as ASCII JSON,
cut at 64 characters. One mistake is one finding: the same fault twice in one place is named
once, at most :data:`MOST_NAMED` are named, and the dialect judges a value that is ``NaN`` or an
infinity as one it accepts in its place, since the text's finding already names it.
"""

from __future__ import annotations

import json
import pathlib
import re
from dataclasses import dataclass
from typing import Any

from terp.cli import envjson
from terp.cli.envrequired import required_twice
from terp.cli.envschema import APP_ENV_SCHEMA_FILE, MAX_PROPERTIES, ManifestFinding, property_findings

#: How deep a manifest's objects and arrays may nest, the document itself the first level: the
#: bound the strict reader holds a release's files to, which Python's own reader goes far past.
DEEPEST = 64

#: How many findings on the text are named; one more after them says how many are left.
MOST_NAMED = 20

#: What every finding on the text says after its fault: the strict reader refuses the file whole.
_STRICT = "the deploy side reads the file strictly and refuses it whole"

#: What the depth count reads: a bracket, a quote, or a backslash.
_MARKS = re.compile(r'[\[\]{}"\\]')

#: A key written plainly in a subject; any other is written as ASCII JSON, cut at 64 characters
#: (``["a.b"]``), so a key carrying a dot, a space or a control character can neither pass for a
#: deeper path nor reach a terminal as a control sequence, and no subject is longer than a few
#: such keys. The spelling the deployment declaration's reader names a path with, held equal to
#: it by ``tests/architecture/test_cli_env_seams.py``.
_PLAIN_KEY = re.compile(r"[A-Za-z0-9_$-]{1,64}")

#: The value the dialect judges a declaration's field by where the field's value is, or holds,
#: ``NaN`` or an infinity: one it accepts there. ``None`` reads as absent for every other field;
#: an absent ``format`` on a credential-shaped name is a finding of its own, so it is ``plain``.
_STAND_IN = {"format": "plain"}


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
        text = content.decode("utf-8")
    except ValueError as exc:
        return [ManifestFinding("", f"is not valid JSON ({exc})")]
    if _deeper_than(text, DEEPEST):
        return [
            ManifestFinding(
                "",
                f"nests objects and arrays deeper than {DEEPEST} levels, the document itself "
                f"the first -- {_STRICT}; flatten it",
            )
        ]
    try:
        data = envjson.loads(text, object_pairs_hook=_Object, parse_constant=_Constant)
    except (ValueError, RecursionError) as exc:
        # RecursionError: past Python's own nesting, which the count above already refuses.
        return [ManifestFinding("", f"is not valid JSON ({exc})")]
    findings = _text_findings(data)
    if isinstance(data, _Constant):
        return findings
    if isinstance(data, dict):
        data = _judged(data)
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


def _deeper_than(text: str, bound: int) -> bool:
    """Whether *text* nests objects and arrays deeper than *bound*, counted on the text in one
    pass, as the strict reader counts it before it parses anything: a bracket inside a string
    is not counted, and inside a string a backslash escapes the character after it, so an
    escaped quote does not end the string. A text that is no JSON may count wrongly here; the
    parser refuses it next."""
    depth = 0
    in_string = False
    escaped_at = -1
    for found in _MARKS.finditer(text):
        at, mark = found.start(), found.group()
        if at == escaped_at:
            continue
        if in_string:
            if mark == "\\":
                escaped_at = at + 1
            elif mark == '"':
                in_string = False
        elif mark == '"':
            in_string = True
        elif mark in "[{":
            depth += 1
            if depth > bound:
                return True
        elif mark in "]}":
            depth -= 1
    return False


def _text_findings(document: Any) -> list[ManifestFinding]:
    """Every reason but the depth the strict reading refuses the text *document* was read from:
    *document* as :func:`schema_findings` reads it, its objects :class:`_Object` and its
    constants :class:`_Constant`.

    Each is named once, in the order a walk of the document meets them, which is not the
    text's: an object's keys written twice come before what it holds, and a value a repeated
    key replaced after the object's other values, so one run names every fault the text holds.
    At most :data:`MOST_NAMED` are named, and one more says how many are left. Read without
    recursion, and each subject is a few keys long at most, so the cost grows with the file's
    length and no faster.
    """
    found: dict[tuple[str, str], None] = {}
    pending: list[tuple[Any, str, str]] = [(document, "", "root")]
    while pending:
        value, subject, place = pending.pop()
        if isinstance(value, _Constant):
            verb = "holds" if place == "inside" else "is"
            detail = f"{verb} {value.name}, which is not a JSON number -- {_STRICT}; write a number, or a string"
            found[(subject, detail)] = None
        elif isinstance(value, str):
            if not _whole(value):
                found[(subject, _half_pair("holds"))] = None
        elif isinstance(value, list):
            pending.extend((item, *_step(subject, place, index)) for index, item in reversed(list(enumerate(value))))
        elif isinstance(value, _Object):
            if not all(_whole(key) for key in value):
                # The object's subject, never the key's own: it would print half a character.
                found[(subject, _half_pair("has a key that holds"))] = None
            for key in dict.fromkeys(key for key, _replaced in value.replaced):
                where, at = _step(subject, place, key)
                fault = "holds a key written twice" if at == "inside" else "is written twice"
                detail = f"{fault} in one object -- JSON readers differ on which one counts, and {_STRICT}; keep one"
                found[(where, detail)] = None
            items = [*value.items(), *value.replaced]
            pending.extend((item, *_step(subject, place, key)) for key, item in reversed(items))
    findings = [ManifestFinding(subject, detail) for subject, detail in found]
    if len(findings) > MOST_NAMED:
        left = len(findings) - MOST_NAMED
        findings = [
            *findings[:MOST_NAMED],
            ManifestFinding("", f"has {left} more faults like these in its text -- fix those above, then check again"),
        ]
    return findings


def _step(subject: str, place: str, key: str | int) -> tuple[str, str]:
    """The subject and the place of the value at *key* in the one at *subject* and *place*.

    A subject runs to a key at the top, or through ``"properties"`` to a declaration and on to
    its field, and stops there: a value below is ``inside`` and takes the subject it is in, so
    nothing written inside a value is named.
    """
    if place == "root":
        return ("properties", "properties") if key == "properties" else (_join("", key), "field")
    if place == "properties" and isinstance(key, str):
        return _join("", key), "declaration"
    if place == "declaration" and isinstance(key, str):
        return _join(subject, key), "field"
    return subject, "inside"


def _join(path: str, key: str | int) -> str:
    """*path* and one step on from it, a key that is not plain written as ASCII JSON, cut at 64
    characters: ``MY_VAR.default``, ``["a.b"]``, ``[0]``."""
    if isinstance(key, int):
        return f"{path}[{key}]"
    if not _PLAIN_KEY.fullmatch(key):
        return f"{path}[{json.dumps(key[:64], ensure_ascii=True)}]"
    return f"{path}.{key}" if path else key


def _judged(document: dict[str, Any]) -> dict[str, Any]:
    """*document* as the dialect judges it once the text has been: a value that is ``NaN`` or an
    infinity, or a declaration's field that holds one, stands in as one the dialect accepts in
    its place, so the text's finding is the one finding on that mistake."""
    view = dict(document)
    for key, stand_in in (("type", "object"), ("properties", {}), ("required", [])):
        if isinstance(view.get(key), _Constant):
            view[key] = stand_in
    if isinstance(view.get("required"), list):
        view["required"] = [name for name in view["required"] if not isinstance(name, _Constant)]
    if isinstance(view.get("properties"), dict):
        view["properties"] = {name: _judged_declaration(prop) for name, prop in view["properties"].items()}
    return view


def _judged_declaration(prop: Any) -> Any:
    """One declaration as the dialect judges it: see :func:`_judged`. A declaration that is
    itself a constant stands in as one with nothing to refuse, so only its name is judged."""
    if isinstance(prop, _Constant):
        return {"format": "plain"}
    if not isinstance(prop, dict):
        return prop
    return {field: _STAND_IN.get(field) if _holds_constant(value) else value for field, value in prop.items()}


def _holds_constant(value: Any) -> bool:
    """Whether *value* is, or holds, ``NaN`` or an infinity; nested at most :data:`DEEPEST` deep."""
    if isinstance(value, _Constant):
        return True
    if isinstance(value, dict):
        return any(_holds_constant(item) for item in value.values())
    if isinstance(value, list):
        return any(_holds_constant(item) for item in value)
    return False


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
