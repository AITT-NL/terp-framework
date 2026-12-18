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

What the change writes, its lines and the functions mutmut mutates among them, is read by
:mod:`terp.cli.diff_mutation_lines`; this module runs mutmut and judges.
"""

from __future__ import annotations

import ast
import importlib.metadata
import importlib.util
import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from collections.abc import Iterable, Mapping

from terp.cli.diff_mutation_lines import (
    MutationError,
    _git,
    _source,
    change_base,
    changed_lines,
    scanned_roots,
    test_paths,
    touched_functions,
)
from terp.cli.verify_checks import DIFF_MUTATION

#: The mutmut releases this check is built and tested against. It reads mutmut's own per-mutant
#: record (``exit_code_by_key`` and ``source_span_by_key`` in each ``.meta``), which a major
#: release may move.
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

def _strings(values: Iterable[str]) -> str:
    return "[" + ", ".join(json.dumps(value) for value in values) + "]"


def _reads_the_source(path: pathlib.Path) -> bool:
    """Does this module run the legacy architecture gate without requesting pristine source?"""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, SyntaxError):
        return False
    if any(isinstance(node, ast.arg) and node.arg == "terp_source_root" for node in ast.walk(tree)):
        return False
    for node in ast.walk(tree):
        names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else []
        if isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names = [node.module]
        if any(name == "terp.arch" or name.startswith("terp.arch.") for name in names):
            return True
    return False


def workspace(
    root: pathlib.Path, into: pathlib.Path, files: Iterable[str], *, source_root: pathlib.Path | None = None
) -> list[str]:
    """Copy the working tree into *into*, with Terp's mutmut configuration for *files*.

    When supplied, *source_root* receives the Git-visible files before configuration or
    instrumentation. Return the legacy architecture modules left to ``terp check``.
    """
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
    if source_root is not None:
        shutil.copytree(into, source_root, symlinks=True)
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
    # pytest skips a `testpaths` entry with no directory yet (a new app's `app/tests`), but an
    # explicit path it cannot find stops the whole run: hand mutmut the roots that exist.
    declared_paths = test_paths(root)
    testpaths = [top for top in declared_paths if (root / top).exists()] or declared_paths
    static = sorted(
        path.relative_to(into).as_posix()
        for top in testpaths
        for path in sorted((into / top).rglob("*.py") if (into / top).is_dir() else [])
        if path.name.startswith("test_") and _reads_the_source(path)
    )
    args = ["-p", "no:cacheprovider", *(f"--ignore={t}" for t in static)]
    (into / "pyproject.toml").unlink(missing_ok=True)
    (into / "pyproject.toml").write_text(
        text + f"\n\n# Written by `{DIFF_MUTATION.command}` (ADR 0232).\n[tool.mutmut]\n"
        f"source_paths = {_strings(sorted(files))}\n"
        f"also_copy = {_strings(sorted(tops - {'pyproject.toml'}))}\n"
        f"pytest_add_cli_args_test_selection = {_strings(testpaths)}\n"
        f"pytest_add_cli_args = {_strings(args)}\n"
        "use_git_change_detection = false\ntrack_dependencies = false\n",
        encoding="utf-8",
    )
    return static


def _mutmut(where: pathlib.Path, *args: str, source_root: pathlib.Path | None = None) -> subprocess.CompletedProcess[str]:
    env = None if source_root is None else {**os.environ, "TERP_MUTATION_SOURCE_ROOT": str(source_root)}
    return subprocess.run(  # noqa: S603 - the venv's own interpreter running mutmut
        [sys.executable, "-m", "mutmut", *args],
        cwd=where, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )


def _status(code: int | None) -> str:
    return _STATUS.get(code) or f"ended with exit code {code}"


def judge(
    where: pathlib.Path, changed: Mapping[str, set[int]], *, untested: bool = False
) -> tuple[int, int, list[tuple[str, int, str, str]], set[str]]:
    """How many mutants touch a changed line, how many changed lines no mutant touches, each
    mutant no test detected, and every function mutmut made a mutant of in the changed files.

    A finding is (path, line, mutant, what happened to it). Every mutant whose span touches a
    changed line is judged, whichever function this run named, so a mutant the run left out
    is a finding ("was not run") rather than a gap: a missing verdict is not a pass. With
    *untested*, mutmut stopped because no test runs any function it mutated, so a mutant with
    no verdict is one no test runs.
    """
    judged, unmutated, findings, made = 0, 0, [], set()
    for path, lines in sorted(changed.items()):
        meta = where / "mutants" / f"{path}.meta"
        try:
            record = json.loads(meta.read_text(encoding="utf-8"))
            codes, spans = record["exit_code_by_key"], record["source_span_by_key"]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise MutationError(
                f"mutmut left no readable record of {path}'s mutants, so "
                f"they cannot be judged: is the installed mutmut {SUPPORTED}?"
            ) from exc
        mutated: set[int] = set()
        made |= {key.partition("__mutmut_")[0] for key in spans}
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
    return judged, unmutated, findings, made


def _unasked(why: str) -> str:
    """A pass with no verdict: the change gave this check nothing to ask (``applicable: false``)."""
    return f"note: not applicable: {why}, so there is no mutant to judge"


def _shown(where: pathlib.Path, key: str) -> str:
    shown = _mutmut(where, "show", key).stdout.splitlines()
    diff = [line for line in shown if line[:1] in "+-" and not line.startswith(("+++", "---"))]
    return "\n".join(f"      {line}" for line in diff) or "      (mutmut showed no diff)"


def _readable(name: str) -> str:
    """``app.calc.xǁPricesǁcapped`` as ``Prices.capped``; ``app.calc.x_capped`` as ``capped``."""
    mangled = name.split("ǁ", 1)[1] if "ǁ" in name else name.rpartition(".")[2].removeprefix("x_")
    return mangled.replace("ǁ", ".")


def _unjudged(entries: list[tuple[str, int, str, str]]) -> str:
    """The changed functions no mutant was made of, by place, name and reason."""
    if not entries:
        return ""
    shown = ", ".join(f"{path}:{line} {name} ({why})" for path, line, name, why in entries[:_SHOWN])
    more = f", and {len(entries) - _SHOWN} more" if len(entries) > _SHOWN else ""
    return f"\nNot judged, because mutmut makes no mutant of them: {shown}{more}"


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
        from terp.arch import ArchDeclarationError

        try:
            base, roots = change_base(root), scanned_roots(root)
        except (ValueError, ArchDeclarationError) as exc:  # each writes its own remedy
            return 1, f"diff-mutation cannot judge this change: {exc}", {}
        changed = changed_lines(root, base, roots)
        functions: dict[str, tuple[str, int]] = {}
        unjudged: list[tuple[str, int, str, str]] = []
        for path, lines in changed.items():
            mutated, unmutated = touched_functions(_source(root, path), path, lines)
            functions.update({name: (path, span[0]) for name, span in mutated.items()})
            unjudged += [(path, line, name, why) for line, name, why in unmutated]
        names = sorted(f"{name}__mutmut_*" for name in functions)
        if not names:
            what = (
                f"{sum(map(len, changed.values()))} changed line(s), none in a function mutmut mutates"
                if changed
                else "no Python line under the scanned roots"
            )
            return 0, _unasked(f"this change writes {what} (change base {base[:12]})") + _unjudged(
                unjudged
            ), {"applicable": False}
        with tempfile.TemporaryDirectory(prefix="terp-mutation-") as scratch:
            where = pathlib.Path(scratch) / "run"
            source_root = where.with_name("source")
            static = workspace(root, where, changed, source_root=source_root)
            ran = _mutmut(where, "run", *names, source_root=source_root)
            if _NOTHING_MATCHES in ran.stdout + ran.stderr:
                unjudged += [(*functions[name], _readable(name), "mutmut made no mutant of it")
                             for name in sorted(functions)]
                return 0, _unasked(
                    f"the {len(names)} function(s) this change writes carry no mutant mutmut makes "
                    f"(change base {base[:12]})"
                ) + _unjudged(sorted(unjudged)), {"applicable": False}
            untested = _UNTESTED in ran.stdout
            if ran.returncode != 0 and not untested:
                output = ran.stdout + ran.stderr
                failures = re.findall(r"^(?:FAILED|ERROR) (.+?)(?: - |$)", output, re.MULTILINE)
                replay = f"uv run {DIFF_MUTATION.command}"
                if failures:
                    replay += f". Inspect the first failure locally with: uv run pytest -x -- {shlex.quote(failures[0])}"
                raise MutationError(
                    "mutmut could not run this project's suite in the copy it mutates, so no "
                    "mutant was judged. Use the terp_source_root fixture for source inspection. "
                    f"The copy contains the files Git tracks or would track. Replay: {replay}\n"
                    + output[-2000:]
                )
            judged, unmutated, findings, made = judge(where, changed, untested=untested)
            unjudged = sorted(unjudged + [
                (*functions[name], _readable(name), "mutmut made no mutant of it")
                for name in sorted(set(functions) - made)
            ])
            if not judged:
                return 0, _unasked(
                    f"no mutant mutmut makes touches the {sum(map(len, changed.values()))} "
                    f"changed line(s) of the functions this change writes (change base {base[:12]})"
                ) + _unjudged(unjudged), {"applicable": False}
            shown = [
                f"  {path}:{line}: {key} {status}\n{_shown(where, key)}"
                for path, line, key, status in findings[:_SHOWN]
            ]
    except MutationError as exc:
        return 1, f"diff-mutation cannot judge this change: {exc}", {}
    elapsed = f"{time.monotonic() - started:.0f}s"
    # What was not asked is said, never passed over: a changed line no mutant touches, a
    # function mutmut does not mutate, and a test module left out of the run.
    unasked = f"; {unmutated} changed line(s) carry no mutant" if unmutated else ""
    if static:
        unasked += (f"; {len(static)} test module(s) that run the architecture gate left out of "
                    "the run, as `terp check` holds it")
    if not findings:
        return 0, (
            f"{judged} mutant(s) on the lines this change writes in {len(changed)} file(s), each "
            f"detected by a test (change base {base[:12]}, {elapsed}{unasked})" + _unjudged(unjudged)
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
        "decision, never an agent's (`terp guide testing`)." + _unjudged(unjudged)
    ), {}


__all__ = ["INSTALL", "SUPPORTED", "MutationError", "change_base", "changed_lines", "judge",
           "run_diff_mutation", "scanned_roots", "touched_functions", "workspace"]
