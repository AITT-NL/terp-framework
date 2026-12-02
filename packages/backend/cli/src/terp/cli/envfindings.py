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
"""

from __future__ import annotations

import json
import pathlib

from terp.cli.envrequired import required_twice
from terp.cli.envschema import APP_ENV_SCHEMA_FILE, MAX_PROPERTIES, ManifestFinding, property_findings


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
        data = json.loads(content.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        # RecursionError: nested deeper than Python's JSON reader goes, which is no manifest.
        return [ManifestFinding("", f"is not valid JSON ({exc})")]
    # Each of the three below makes every later reading meaningless, so each is the whole
    # verdict rather than the first of several.
    if not isinstance(data, dict) or data.get("type") != "object":
        return [ManifestFinding("", 'must be a JSON object with "type": "object"')]
    properties = data.get("properties", {})
    if not isinstance(properties, dict):
        return [ManifestFinding("", '"properties" must be an object of declarations')]

    findings: list[ManifestFinding] = []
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
