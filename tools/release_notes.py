"""Turn the release notes that wait in ``changelog.d/`` into a release's changelog section.

A pull request adds its note as a file of its own, because two pull requests that write in
``CHANGELOG.md`` conflict (ADR 0286). At a release, one command collects them::

    uv run python tools/release_notes.py write 1.2.3

towncrier writes the section, from ``[tool.towncrier]`` in ``pyproject.toml`` and
``changelog.d/template.md``, and removes the files. This script adds what towncrier leaves out:
it refuses notes that would spoil the changelog, a version that is already in it and a release
without notes, and it refreshes the two copies that ship with ``terp-core``. Whatever it
refuses, it refuses before it writes anything. All it writes and removes is staged.

``check-release`` is for the release workflow: it refuses a tag while a note still waits.
Between releases that is the normal state, so the gate only calls :func:`problems`.
"""

from __future__ import annotations

import argparse
import contextlib
import pathlib
import re
import shutil
import sys
import tomllib

from towncrier import _vcs
from towncrier._shell import cli as towncrier

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]

#: The files of ``changelog.d`` that are not notes.
_NOT_NOTES = frozenset({"README.md", "template.md"})

#: The copies of the changelog that ship with ``terp-core`` and its vendored mirror.
_COPIES = (
    "packages/backend/core/src/terp/core/CHANGELOG.md",
    "vendor/terp-core/src/terp/core/CHANGELOG.md",
)

#: The line towncrier writes a release under. Without it, it writes above the file's title.
_START = "<!-- towncrier release notes start -->\n"

_VERSION = r"\d+\.\d+\.\d+"
_FENCED = re.compile(r"^ *(`{3,}|~{3,}).*?^ *\1", re.MULTILINE | re.DOTALL)
_HEADING = re.compile(r"^ {0,3}#{1,6}\s", re.MULTILINE)
#: An entry or a heading under the file's title, which has no place above the releases.
_ENTRY = re.compile(r"^ *(?:#{2,6}|[-*+]) .*$", re.MULTILINE)


def waiting_notes(root: pathlib.Path) -> list[pathlib.Path]:
    """Every file in ``changelog.d`` that is meant as a note, whatever its name."""
    return sorted(p for p in (root / "changelog.d").iterdir() if p.name not in _NOT_NOTES)


def _note_problem(path: pathlib.Path, kinds: list[str]) -> str | None:
    if not re.fullmatch(rf"[a-z0-9]+(-[a-z0-9]+)*\.({'|'.join(kinds)})\.md", path.name):
        return (
            "name it <short-name>.<type>.md, with lower-case letters, digits and hyphens in the "
            f"short name and one of these types: {', '.join(kinds)}"
        )
    text = path.read_text(encoding="utf-8")
    if not text.strip():
        return "it is empty; say what is different for the reader, or remove the file"
    if re.match(r"\s*[-*+]\s", text):
        return 'write the entry without the leading "- "; the release adds it'
    if _HEADING.search(_FENCED.sub("", text)):
        return "it holds a heading; the type in the file name gives the entry its heading"
    return None


def _changelog_problem(text: str) -> str | None:
    above, _, releases = text.partition(_START)
    dated = rf"## {_VERSION} — \d{{4}}-\d\d-\d\d$"
    if text.count(_START) != 1 or re.search(rf"^{dated}", above, re.MULTILINE):
        return f"it must hold the line {_START.strip()} once, above the newest release"
    strays = re.findall(rf"^(?!{dated})## .*$", text, re.MULTILINE)
    # Above the releases stand the title and two paragraphs of introduction.
    strays += _ENTRY.findall(above) + re.split(r"\n\s*\n", above.strip())[3:]
    loose = re.split(rf"^{dated}", releases, maxsplit=1, flags=re.MULTILINE)[0].strip()
    if strays or loose:
        found = (strays or [loose])[0].splitlines()[0]
        return (
            f"it holds text outside a dated release ({found!r}); move each entry to a file of "
            "its own in changelog.d, as changelog.d/README.md says"
        )
    return None


def problems(root: pathlib.Path) -> list[str]:
    """What would spoil the next release's section, each with the file and what to do."""
    settings = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    kinds = [kind["directory"] for kind in settings["tool"]["towncrier"]["type"]]
    found = [
        (f"changelog.d/{path.name}", _note_problem(path, kinds)) for path in waiting_notes(root)
    ]
    changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    found.append(("CHANGELOG.md", _changelog_problem(changelog)))
    return [f"{name}: {problem}" for name, problem in found if problem is not None]


def _refusals(root: pathlib.Path, version: str) -> list[str]:
    if not re.fullmatch(_VERSION, version):
        return [f"{version!r} is not a version; write it as X.Y.Z, without a v"]
    changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    if re.search(rf"^## {re.escape(version)}\b", changelog, re.MULTILINE):
        return [
            f"{version} is already in CHANGELOG.md. To add a note to it before it is tagged, see "
            '"If a release note is left" in docs/RELEASING.md'
        ]
    if not waiting_notes(root):
        return ["there is no note in changelog.d, so there is nothing to say about this release"]
    return problems(root)


def write(root: pathlib.Path, version: str) -> int:
    """Write the waiting notes into the changelog and its copies as *version*."""
    refusals = _refusals(root, version)
    if refusals:
        print("Nothing was changed.", *refusals, sep="\n  ", file=sys.stderr)
        return 1
    # towncrier runs git in the current folder, so from outside the repository it stops halfway.
    with contextlib.chdir(root):
        towncrier.main(
            ["build", "--dir", str(root), "--version", version, "--yes"], standalone_mode=False
        )
        for copy in _COPIES:
            shutil.copyfile(root / "CHANGELOG.md", root / copy)
            _vcs.stage_newsfile(str(root), copy)
    print(
        f"CHANGELOG.md and its two copies now hold {version}, and are staged with the removed notes. "
        "Read the section, then commit."
    )
    return 0


def check_release(root: pathlib.Path) -> int:
    """Refuse a release while a note still waits in ``changelog.d``."""
    left = waiting_notes(root)
    if left:
        print(
            "These release notes are not in CHANGELOG.md, so this release would not name them:",
            *(f"  changelog.d/{path.name}" for path in left),
            'Nothing is published. "If a release note is left" in docs/RELEASING.md says what to do.',
            sep="\n",
            file=sys.stderr,
        )
        return 1
    print("no release note is left in changelog.d")
    return 0


def main(argv: list[str], root: pathlib.Path = _REPO_ROOT) -> int:
    parser = argparse.ArgumentParser(prog="release_notes.py", description=(__doc__ or "").split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    writing = commands.add_parser("write", help="write the waiting notes into CHANGELOG.md")
    writing.add_argument("version", help="the version to release, as X.Y.Z")
    commands.add_parser("check-release", help="refuse a release while a note still waits")
    asked = parser.parse_args(argv)
    return write(root, asked.version) if asked.command == "write" else check_release(root)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
