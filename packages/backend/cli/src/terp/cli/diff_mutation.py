"""``diff-mutation``: a change adds no mutant its tests miss, on the lines it writes (ADR 0232).

Coverage says which lines ran, not whether anything would notice them changing. A mutant is
one small change to a line (``<`` for ``<=``, ``and`` for ``or``, a constant moved by one) and
the suite either fails on it, which is what a test is for, or does not. This check asks that
question of the Python lines one change adds or edits, and of no other line: a weak spot the
change did not write is not its debt.

How it runs. The check copies the working tree (tracked files and untracked files Git does not
ignore) into a scratch directory, writes the one mutmut configuration Terp uses into the copy's
``pyproject.toml``, and runs ``mutmut run`` there with the venv's interpreter, naming the
functions that hold a changed line. mutmut selects, for each mutant, the tests that run its
function. Then the check reads mutmut's record of each mutant, the source span it changes and
its result, and judges every mutant whose span touches a changed line:

- killed by a test, timed out or crashed the test process: detected;
- survived every test that runs it, or no test runs it: red;
- anything else, including a mutant on a changed line that was never run: red, because a
  verdict this check cannot read is not a pass.

The change is what the business-rule checks read (``TERP_RULES_BASE_REF`` in CI, else the
merge base with the default branch, or the last commit on it): one change base for every check
that judges a change. An app's own ``[tool.mutmut]`` is refused, because a second configuration
is a second place to exclude code from the question; the one sanctioned way to exclude a line is
mutmut's ``# pragma: no mutate`` with a reason, which the ``no_mutation_pragmas`` rule counts in
the escape-hatch budget.
"""

from __future__ import annotations

import ast
import importlib.metadata
import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from collections.abc import Iterable, Mapping

#: The mutmut releases whose per-mutant record (``source_span_by_key`` in each ``.meta``) this
#: check reads: 3.10 is the first that writes it, and a major release may move it.
SUPPORTED = ">=3.10.0,<4"
INSTALL = f'uv add --dev "mutmut{SUPPORTED}"'

#: mutmut's exit codes for a mutant the tests noticed: a failing test (1), pytest's internal
#: error (3), a timeout (24, 36, 152, 255, -24) or a crashed test process (-9, -11).
_DETECTED = frozenset({1, 3, 24, 36, 152, 255, -24, -9, -11})

#: What the rest are called in a finding. A code outside this map is named by its number.
_STATUS: dict[int | None, str] = {
    0: "survived every test that runs it",
    5: "no test runs it",
    33: "no test runs it",
    34: "was skipped",
    37: "was caught only by a type check",
    None: "was not run",
}

#: The text mutmut fails with when no named function has a mutant at all.
_NOTHING_MATCHES = "Filtered for specific mutants, but nothing matches"

#: The text mutmut stops with when no test runs any function of the files it mutated: every
#: mutant there has no test, which is a verdict, not a run that failed.
_UNTESTED = "could not find any test case for any mutant"

#: How many findings are shown with their diff; the rest are counted.
_SHOWN = 10

_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


class MutationError(Exception):
    """The check cannot reach a verdict, and says what would let it."""


def _git(root: pathlib.Path, *args: str) -> str:
    git = shutil.which("git")
    if git is None:
        raise MutationError("diff-mutation reads the change from Git: install Git")
    done = subprocess.run(  # noqa: S603 - fixed Git subcommands with separate arguments
        [git, "-C", str(root), "-c", "core.quotePath=off", *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    if done.returncode:
        raise MutationError(f"git {args[0]} failed: {done.stderr.strip()}")
    return done.stdout


def _source(root: pathlib.Path, path: str) -> str:
    try:
        return (root / path).read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise MutationError(f"{path} cannot be read as UTF-8 text ({type(exc).__name__})") from exc


def change_base(root: pathlib.Path) -> str:
    """The commit this change is measured from: the one the business-rule checks compare with."""
    from terp.cli.rules_approvals import _baselines

    try:
        refs = _baselines(root, False)
    except ValueError as exc:
        raise MutationError(str(exc)) from exc
    if refs is None:
        raise MutationError(
            "diff-mutation judges the lines a change writes and reads the change from Git, and "
            "this project is not a Git checkout: run it in the checkout, after `git init` and a "
            "first commit for a new project"
        )
    # No change base: the first commit, or none yet. Measured from the empty tree, every line
    # is the change's own.
    return refs.get("change base") or refs.get("working base") or _git(
        root, "hash-object", "-t", "tree", os.devnull
    ).strip()


def scanned_roots(root: pathlib.Path) -> list[str]:
    """The directories the architecture gate scans: ``app`` and what ``[tool.terp.arch]`` adds."""
    from terp.arch import ArchDeclarationError, declared_roots

    try:
        declared = declared_roots(root)
    except ArchDeclarationError as exc:
        raise MutationError(str(exc)) from exc
    return ["app", *(scan.path.relative_to(root).as_posix() for scan in declared)]


def _in_scope(path: str, roots: Iterable[str]) -> bool:
    parts = path.split("/")
    return (
        path.endswith(".py")
        and parts[0] in set(roots)
        and not {"tests", "migrations"} & set(parts[:-1])
        and parts[-1] != "conftest.py"
        and not parts[-1].startswith("test_")
    )


def changed_lines(root: pathlib.Path, base: str, roots: Iterable[str]) -> dict[str, set[int]]:
    """Each in-scope Python file the change writes, with the lines of code it adds or edits.

    A file Git does not track yet is written whole. A renamed file counts only its edits, and a
    line the change deletes leaves nothing behind to mutate.
    """
    roots = list(roots)
    # --relative: paths from the project, not the repository, so an app below its
    # repository's root (a monorepo) reads its own change rather than none.
    diff = _git(root, "diff", "--no-color", "--no-ext-diff", "-U0", "--relative",
                "--find-renames", "--diff-filter=AMR", "--dst-prefix=b/", base, "--", *roots)
    found: dict[str, set[int]] = {}
    path, header = None, False
    # A header line is read only between `diff --git` and the first hunk, so an added line
    # whose own text starts with `++ ` is never taken for one.
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            path, header = None, True
        elif header and line.startswith("+++ "):
            if not line.startswith("+++ b/"):
                raise MutationError(f"Git wrote a path this check cannot read: {line[4:]}")
            path = line[len("+++ b/"):]
        elif hunk := _HUNK.match(line):
            header = False
            if path and _in_scope(path, roots):
                start, count = int(hunk.group(1)), int(hunk.group(2) or 1)
                found.setdefault(path, set()).update(range(start, start + count))
    untracked = _git(root, "ls-files", "-z", "--others", "--exclude-standard", "--", *roots)
    for path in untracked.split("\0"):
        if _in_scope(path, roots):
            found[path] = set(range(1, len(_source(root, path).splitlines()) + 1))
    # A blank or comment-only line can carry no mutant, so it is no part of the question.
    written: dict[str, set[int]] = {}
    for path, lines in found.items():
        text = _source(root, path).splitlines()
        code = {n for n in lines if n <= len(text) and text[n - 1].strip()[:1] not in ("", "#")}
        if code:
            written[path] = code
    return written


def _module(path: str) -> str:
    module = path.removesuffix(".py").replace("/", ".").removeprefix("src.")
    return f"{module}.".replace(".__init__.", ".")


def touched_functions(source: str, path: str, lines: set[int]) -> dict[str, range]:
    """The mutmut name of each function holding a changed line, with the lines it spans.

    mutmut names a module-level function ``x_<name>`` and a method ``xǁ<Class>ǁ<name>``, the
    class path dotted for a nested class; a function defined inside another is part of it.
    """
    found: dict[str, range] = {}

    def visit(body: list[ast.stmt], owner: str) -> None:
        for node in body:
            if isinstance(node, ast.ClassDef):
                visit(node.body, f"{owner}.{node.name}" if owner else node.name)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                span = range(node.lineno, (node.end_lineno or node.lineno) + 1)
                if lines & set(span):
                    key = f"xǁ{owner}ǁ{node.name}" if owner else f"x_{node.name}"
                    found[_module(path) + key] = span

    try:
        tree = ast.parse(source, filename=path)
    except SyntaxError as exc:
        raise MutationError(f"{path} does not parse (line {exc.lineno}), so no mutant can be made of it") from exc
    visit(tree.body, "")
    return found


def _strings(values: Iterable[str]) -> str:
    return "[" + ", ".join(json.dumps(value) for value in values) + "]"


def workspace(root: pathlib.Path, into: pathlib.Path, files: Iterable[str]) -> None:
    """Copy the working tree into *into*, with Terp's mutmut configuration for *files*."""
    listed = _git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    tops: set[str] = set()
    for name in listed.split("\0"):
        source = root / name
        if not name or name.split("/")[0] == "mutants" or not (source.is_file() or source.is_symlink()):
            continue
        target = into / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target, follow_symlinks=False)
        tops.add(name.split("/")[0])
    manifest = root / "pyproject.toml"
    text = manifest.read_text(encoding="utf-8") if manifest.is_file() else ""
    declared = tomllib.loads(text)
    if "mutmut" in declared.get("tool", {}):
        raise MutationError(
            "pyproject.toml declares [tool.mutmut], and Terp writes the one mutmut configuration "
            "the diff-mutation check runs with: a second is a second place to leave code out of "
            "the question. Remove the table; the one way to leave a line out is `# pragma: no "
            "mutate` with a reason (`terp guide testing`)"
        )
    testpaths = declared.get("tool", {}).get("pytest", {}).get("ini_options", {}).get("testpaths") or ["tests"]
    (into / "pyproject.toml").write_text(
        text + "\n\n# Written by `terp verify --only diff-mutation` (ADR 0232).\n[tool.mutmut]\n"
        f"source_paths = {_strings(sorted(files))}\n"
        f"also_copy = {_strings(sorted(tops - {'pyproject.toml'}))}\n"
        f"pytest_add_cli_args_test_selection = {_strings(testpaths)}\n"
        'pytest_add_cli_args = ["-p", "no:cacheprovider"]\n'
        "use_git_change_detection = false\ntrack_dependencies = false\n",
        encoding="utf-8",
    )


def _mutmut(where: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - the venv's own interpreter running mutmut
        [sys.executable, "-m", "mutmut", *args],
        cwd=where, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )


def _status(code: int | None) -> str:
    return _STATUS.get(code) or f"ended with exit code {code}"


def judge(
    where: pathlib.Path, changed: Mapping[str, set[int]], *, untested: bool = False
) -> tuple[int, int, list[tuple[str, int, str, str]]]:
    """How many mutants touch a changed line, how many changed lines no mutant touches, and
    each mutant no test detected.

    A finding is (path, line, mutant, what happened to it). Every mutant whose span touches a
    changed line is judged, whichever function this run named, so a mutant the run left out
    is a finding ("was not run") rather than a gap: a missing verdict is not a pass. With
    *untested*, mutmut stopped because no test runs any function it mutated, so a mutant with
    no verdict is one no test runs.
    """
    judged, unmutated, findings = 0, 0, []
    for path, lines in sorted(changed.items()):
        meta = where / "mutants" / f"{path}.meta"
        try:
            record = json.loads(meta.read_text(encoding="utf-8"))
            codes, spans = record["exit_code_by_key"], record["source_span_by_key"]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise MutationError(
                f"mutmut left no readable record of {path}'s mutants ({type(exc).__name__}), so "
                f"they cannot be judged: is the installed mutmut {SUPPORTED}?"
            ) from exc
        mutated: set[int] = set()
        for key, span in sorted(spans.items(), key=lambda item: (item[1][0], item[0])):
            touched = lines & set(range(span[0], span[2] + 1))
            if not touched:
                continue
            mutated |= touched
            judged += 1
            code = 33 if untested and codes.get(key) is None else codes.get(key)
            if code not in _DETECTED:
                findings.append((path, span[0], key, _status(code)))
        unmutated += len(lines - mutated)
    return judged, unmutated, findings


def _unasked(why: str) -> str:
    """A pass with no verdict: the change gave this check nothing to ask (``applicable: false``)."""
    return f"note: not applicable: {why}, so there is no mutant to judge"


def _shown(where: pathlib.Path, key: str) -> str:
    shown = _mutmut(where, "show", key).stdout.splitlines()
    diff = [line for line in shown if line[:1] in "+-" and not line.startswith(("+++", "---"))]
    return "\n".join(f"      {line}" for line in diff) or "      (mutmut showed no diff)"


def run_diff_mutation(root: pathlib.Path) -> tuple[int, str, dict[str, object]]:
    """The check's verdict: (exit code, report, extra fields for the verify record)."""
    started = time.monotonic()
    try:
        version = importlib.metadata.version("mutmut") if importlib.util.find_spec("mutmut") else None
        release = re.match(r"(\d+)\.(\d+)", version or "")
        if release is None or not (3, 10) <= (int(release[1]), int(release[2])) < (4, 0):
            found = f"mutmut {version} is installed" if version else "mutmut is not installed"
            raise MutationError(
                f"{found}, and the diff-mutation check runs mutmut{SUPPORTED} from this "
                f"project's environment. Add it to the dev group: {INSTALL}"
            )
        base = change_base(root)
        changed = changed_lines(root, base, scanned_roots(root))
        functions: dict[str, range] = {}
        for path, lines in changed.items():
            functions.update(touched_functions(_source(root, path), path, lines))
        names = sorted(f"{name}__mutmut_*" for name in functions)
        if not names:
            what = (
                f"{sum(map(len, changed.values()))} changed line(s), none in a function body"
                if changed
                else "no Python line under the scanned roots"
            )
            return 0, _unasked(f"this change writes {what} (change base {base[:12]})"), {"applicable": False}
        with tempfile.TemporaryDirectory(prefix="terp-mutation-") as scratch:
            where = pathlib.Path(scratch)
            workspace(root, where, changed)
            ran = _mutmut(where, "run", *names)
            if _NOTHING_MATCHES in ran.stdout + ran.stderr:
                return 0, _unasked(
                    f"the {len(names)} function(s) this change writes carry no mutant mutmut "
                    "makes (a decorated function, such as a route handler, is not mutated)"
                ), {"applicable": False}
            untested = _UNTESTED in ran.stdout
            if ran.returncode != 0 and not untested:
                raise MutationError(
                    "mutmut could not run this project's suite in the copy it mutates, so no "
                    "mutant was judged. The copy holds the project's files Git tracks or would "
                    "track; a test that reads a file Git ignores, or one outside the project, "
                    "fails there. mutmut said:\n"
                    + (ran.stdout + ran.stderr)[-2000:]
                )
            judged, unmutated, findings = judge(where, changed, untested=untested)
            if not judged:
                return 0, _unasked(
                    f"no mutant mutmut makes touches the {sum(map(len, changed.values()))} "
                    "changed line(s) of the functions this change writes"
                ), {"applicable": False}
            shown = [
                f"  {path}:{line}: {key} {status}\n{_shown(where, key)}"
                for path, line, key, status in findings[:_SHOWN]
            ]
    except MutationError as exc:
        return 1, f"diff-mutation cannot judge this change: {exc}", {}
    elapsed = f"{time.monotonic() - started:.0f}s"
    # A changed line with no mutant on it is said, never passed over: a declaration, a
    # decorated function or a line mutmut leaves alone was not part of the question.
    unasked = f"; {unmutated} changed line(s) carry no mutant" if unmutated else ""
    if not findings:
        return 0, (
            f"{judged} mutant(s) on the lines this change writes in {len(changed)} file(s), each "
            f"detected by a test (change base {base[:12]}, {elapsed}{unasked})"
        ), {}
    more = f"\n  ... and {len(findings) - _SHOWN} more" if len(findings) > _SHOWN else ""
    return 1, (
        f"{len(findings)} of {judged} mutant(s) on the lines this change writes went unnoticed "
        f"by every test (change base {base[:12]}, {elapsed}{unasked}):\n" + "\n".join(shown) + more + "\n"
        "Each is a change to a line this change wrote that no test fails on. Write the test that "
        "tells the two apart. If they cannot be told apart (an equivalent mutant), first write "
        "the line so the two are not two ways of saying one thing; only where that is impossible "
        "may a person mark it `# pragma: no mutate` with `# arch-allow-no-mutation-pragmas: "
        "<why the two are equivalent>`, counted in escape-hatch-budget.json. That is a person's "
        "decision, never an agent's (`terp guide testing`)."
    ), {}


__all__ = ["INSTALL", "SUPPORTED", "MutationError", "change_base", "changed_lines", "judge",
           "run_diff_mutation", "scanned_roots", "touched_functions", "workspace"]
