"""``backend-calls``: a call that cannot work is found before its line runs (ADR 0256).

ty, a type checker, reads the Python under the roots the architecture gate scans and reports the
calls that leave out an argument, pass one too many, name one the function does not have, or give
one twice. Such a call raises a ``TypeError`` whenever its line runs. A report is rarely wrong, and
it names the way past one that is. No other rule of ty is on: most of what it says about types is no
mistake in an app on SQLModel.

A report counts only when ty names the function that is called. Without a name it may speak of a
constructor that SQLModel, pydantic or a dataclass writes, whose missing value may come from
elsewhere. ty leaves the name out for other calls too, such as one to a function behind some
decorators, and the check cannot tell which it is: it lets them all pass. A method of ``object`` is
left out as well: there a mixin hands on an argument that the class beside it takes.

The check reads its own settings and not the app's, and a comment or a decorator that hides a call
from ty is red itself. What ty says under any other rule is red too: what this check cannot place is
not a pass.
"""

from __future__ import annotations

import importlib.metadata
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import tokenize
from collections.abc import Iterator

from packaging.specifiers import SpecifierSet

from terp.cli.decisions import run_python
from terp.cli.diff_mutation_lines import scanned_roots

#: The ty releases this check is built and tested against. A minor release of ty may change what
#: it finds, a patch release does not.
SUPPORTED = ">=1.5.0,<1.6"
INSTALL = f'uv add --dev "ty{SUPPORTED}"'
CONFIG = pathlib.Path(__file__).with_name("backend_calls.toml")

RULES = frozenset({
    "missing-argument",
    "too-many-positional-arguments",
    "unknown-argument",
    "parameter-already-assigned",
    "positional-only-parameter-as-kwarg",
})

#: The function a report names: "... of bound method `BaseService._save`", "... to function `one`: ...".
_CALLEE = re.compile(r"\b(?:of|to) (?:[a-z ]+ )?`([^`]+)`")
#: The module that was not found, and not the one ty suggests after it ("did you mean `terp`?").
_FRAMEWORK = re.compile(r"module `terp(?:\.[^`]*)?`")
#: One comment may hold several of these, and ty reads each.
_IGNORE = re.compile(r"#\s*ty\s*:\s*ignore\b(?:\s*\[([^\]#]*)\])?")
_MAY_HIDE = re.compile(rb"no_type_check|ignore")

_CORRECT = (
    "A call like this raises a TypeError when its line runs. Correct the call: "
    "`uv run terp guide api --only <Name>` prints the signature of a framework method. "
    "If a call does work, write `cast(Any, function)(...)`, with `from typing import Any, cast`."
)
_REMOVE = (
    "Remove what hides a call. A comment that is there for another rule names that rule: "
    "`# ty: ignore[<rule>]`."
)


def _hidden(root: pathlib.Path, name: str) -> Iterator[str]:
    """Each comment and decorator below the root *name* that keeps ty from judging a call."""
    for path in sorted((root / name).rglob("*.py")):
        source = path.read_bytes()
        if "tests" in path.relative_to(root / name).parts or not _MAY_HIDE.search(source):
            continue
        place = path.relative_to(root).as_posix()
        try:
            tokens = list(tokenize.tokenize(io.BytesIO(source).readline))
        except (SyntaxError, tokenize.TokenError):  # ty reports a file that is no Python
            continue
        for token in tokens:
            if token.type == tokenize.NAME and token.string == "no_type_check":
                yield f"{place}:{token.start[0]}: `no_type_check` hides a function from this check"
            if token.type == tokenize.COMMENT and any(
                ignore[1] is None or RULES & {rule.strip() for rule in ignore[1].split(",")}
                for ignore in _IGNORE.finditer(token.string)
            ):
                yield f"{place}:{token.start[0]}: `{token.string}` hides a call from this check"


def _ty(root: pathlib.Path, roots: list[str]) -> subprocess.CompletedProcess[str]:
    return run_python(
        root,
        "-m", "ty", "check", "--config-file", str(CONFIG), "--python", sys.prefix, "--no-progress",
        "--no-respect-ignore-files", "--output-format", "gitlab", *roots,
        # In a GitLab job ty writes its paths from this folder, and not from the project.
        env={name: value for name, value in os.environ.items() if name != "CI_PROJECT_DIR"},
        encoding="utf-8", errors="replace",
    )


def _reports(output: str) -> list[tuple[str, int, str, str]] | None:
    """Each report of ty as (path, line, rule, sentence), or None where it is no list of reports."""
    try:
        return [
            (
                item["location"]["path"],
                item["location"]["positions"]["begin"]["line"],
                item["check_name"],
                item["description"].removeprefix(f"{item['check_name']}: "),
            )
            for item in json.loads(output)
        ]
    except (ValueError, KeyError, TypeError):
        return None


def run_backend_calls(root: pathlib.Path) -> tuple[int, str, dict[str, object]]:
    """The check's verdict on the project at *root*: (exit code, report, no extra fields)."""
    from terp.arch import ArchDeclarationError

    try:
        roots = [name for name in scanned_roots(root) if (root / name).is_dir()]
    except ArchDeclarationError as exc:  # it writes its own remedy
        return 1, f"backend-calls cannot judge this project: {exc}", {}
    if not roots:
        return 0, "no app/ - backend-calls not applicable", {}
    try:
        version = importlib.metadata.version("ty")
    except importlib.metadata.PackageNotFoundError:
        version = ""
    if not version or version not in SpecifierSet(SUPPORTED):
        installed = f"ty {version} is installed" if version else "ty is not installed"
        return 1, (
            f"{installed}, and the backend-calls check runs ty{SUPPORTED} from this project's "
            f"environment. Add it to the dev group: {INSTALL}"
        ), {}
    ran = _ty(root, roots)
    reports = _reports(ran.stdout)
    calls: list[str] = []
    unseen: list[str] = []
    others: list[str] = []
    for path, line, rule, sentence in reports or []:
        report = f"{path}:{line}: {sentence} [{rule}]"
        if rule in RULES:
            callee = _CALLEE.search(sentence)
            if callee and not callee[1].startswith("object."):
                calls.append(report)
        elif rule == "import-not-found":
            if _FRAMEWORK.search(sentence):
                unseen.append(report)
        else:
            others.append(report)
    if reports is None or ran.returncode not in (0, 1):
        words = "\n".join(others) or f"{ran.stdout}{ran.stderr}"[-2000:]
        return 1, f"ty could not judge this project (exit {ran.returncode}). It said:\n{words}", {}
    hidden = [report for name in roots for report in _hidden(root, name)]
    if calls:
        calls.append(_CORRECT)
    if hidden:
        hidden.append(_REMOVE)
    if unseen:
        unseen.append(
            f"ty does not find these modules in {sys.prefix}, so it cannot judge a call to them. Install "
            "the project (`uv sync`) and run the check there: `uv run terp verify --only backend-calls`."
        )
    red = [*others, *calls, *hidden, *unseen]
    if red:
        return 1, "\n".join(red), {}
    return 0, f"ty {version} found no call that cannot work under {', '.join(roots)}", {}


__all__ = ["CONFIG", "INSTALL", "RULES", "SUPPORTED", "run_backend_calls"]
