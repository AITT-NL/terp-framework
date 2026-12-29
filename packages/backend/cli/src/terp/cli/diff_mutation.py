"""``diff-mutation``: a change adds no mutant its tests miss, on the lines it writes (ADR 0232).

Coverage says which lines ran, not whether anything would notice them changing. A mutant is
one small change to a line (``<`` for ``<=``, ``and`` for ``or``, a constant moved by one) and
the suite either fails on it, which is what a test is for, or does not. This check asks that
question of the Python lines one change adds or edits, and of no other line: a weak spot the
change did not write is not its debt.

How it runs. The check copies the working tree (tracked files and untracked files Git does not
ignore) into a scratch directory, writes the one mutmut configuration Terp uses into the copy's
``pyproject.toml``, asks mutmut which mutants it makes, reads which lines each one alters, and
runs ``mutmut run`` there with the venv's interpreter, naming only the mutants that alter a
changed line, on no more workers than CPUs this process may use. mutmut selects, for each
mutant, the tests that run its function. Then the check reads mutmut's record of each mutant
and its result, and judges every mutant that alters a changed line:

- killed by a test, crashed the test process, or never ends: detected. Never ends is judged on
  the processor time its test uses, which a busy machine does not change
  (``terp.core._testing_clock``, ADR 0258);
- survived every test that runs it, or no test runs it: red;
- ran out of time on the clock, or was ended from outside for lack of memory: red as well, and
  named apart, because it says nothing about the tests;
- anything else, including a mutant on a changed line that was never run: red, because a
  verdict this check cannot read is not a pass.

The wording of a text is not asked about (ADR 0258): mutmut makes no mutant that only changes
the letters of a string.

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
from dataclasses import dataclass

from terp.cli.cpus import usable_cpus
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
from terp.cli.diff_mutation_report import SHOWN, red_report
from terp.cli.verify_checks import DIFF_MUTATION

#: The mutmut releases this check is built and tested against. It reads mutmut's own per-mutant
#: record (``exit_code_by_key`` and ``source_span_by_key`` in each ``.meta``), which a major
#: release may move.
SUPPORTED = ">=3.10.0,<4"
INSTALL = f'uv add --dev "mutmut{SUPPORTED}"'

#: mutmut's exit codes for a mutant the tests noticed: a failing test (1), pytest's internal
#: error (3), a crashed test process (-11), or a test that never ends, which
#: ``terp.core._testing_clock`` stops on the processor time it used (-27).
_DETECTED = frozenset({1, 3, -11, -27})

#: The exit codes of a mutant whose tests did not finish: mutmut's own limit, which is on the
#: clock (24, 36, 152, 255, -24), or a process ended from outside, as a system out of memory
#: does (-9). A busy or a small machine gives both, so neither is a verdict.
_OUT_OF_TIME = frozenset({24, 36, 152, 255, -24, -9})

#: What the rest are called in a finding. A code outside this map is named by its number.
_STATUS: dict[int | None, str] = {
    0: "survived every test that runs it",
    5: "no test runs it",
    33: "no test runs it",
    34: "was skipped",
    37: "was caught only by a type check",
    None: "was not run",
}

#: The text mutmut stops with when no test runs any function of the files it mutated: every
#: mutant there has no test, which is a verdict, not a run that failed.
_UNTESTED = "could not find any test case for any mutant"

#: What mutmut's own limit, on the clock, adds to the time a mutant's tests took: it allows 15
#: times the sum, so at least 150 s. It is there for a test that waits. One that loops meets the
#: limit in processor time first, unless some test of the suite uses more than 30 s of it: the
#: least limit is five times that, and then the clock may end the loop, without a verdict.
_CLOCK_S = 10.0

#: The mutants not asked about: the ones that only change the wording of a text.
_TEXTS = ("string.wrap", "string.lower", "string.upper")

#: The weekly framework run passes paths and needs the full inventory. For an app
#: the changed lines come over stdin, so even a large edit fits on the command line.
_LIST = """\
import json, pathlib, sys
from dataclasses import astuple
from mutmut.mutation import file_mutation
from mutmut.utils.format_utils import get_mutant_name
from terp.cli.diff_mutation_lines import altered_lines, candidates
paths = sys.argv[1:]
changed = {} if paths else json.load(sys.stdin)
made = {}
for name in paths or changed:
    path = pathlib.Path(name)
    source = path.read_text(encoding="utf-8")
    if paths:
        copies = file_mutation.mutate_file_contents(name, source)
    else:
        copies, starts, functions = candidates(file_mutation, name, source, set(changed[name]))
    lines = {get_mutant_name(path, k): v for k, v in altered_lines(source, copies).items()}
    if paths:
        made[name] = lines
    else:
        spans = {get_mutant_name(path, k): astuple(v) for k, v in copies.source_span_by_mutant_name.items()}
        made[name] = dict(lines=lines, starts=starts, functions=functions, spans=spans)
print(json.dumps(made))
"""

#: mutmut passes this line filter to its generation workers, including spawned
#: ones. These are candidate starts, independent of which lines any test covers.
#: Check every generated name and source span against the listing before judging.
_RUN = """\
import json, sys
from mutmut.__main__ import cli
from mutmut.configuration import get_mutants_dir
from mutmut.state import state
state()._covered_lines = {
    str((get_mutants_dir() / name).resolve()): set(lines)
    for name, lines in json.load(sys.stdin).items()
}
cli()
"""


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
    args = ["-p", "no:cacheprovider", "-p", "terp.core._testing_clock", *(f"--ignore={t}" for t in static)]
    (into / "pyproject.toml").unlink(missing_ok=True)
    (into / "pyproject.toml").write_text(
        text + f"\n\n# Written by `{DIFF_MUTATION.command}` (ADR 0232).\n[tool.mutmut]\n"
        f"source_paths = {_strings(sorted(files))}\n"
        f"also_copy = {_strings(sorted(tops - {'pyproject.toml'}))}\n"
        f"pytest_add_cli_args_test_selection = {_strings(testpaths)}\n"
        f"pytest_add_cli_args = {_strings(args)}\n"
        f"disable_mutation_types = {_strings(_TEXTS)}\n"
        "use_git_change_detection = false\ntrack_dependencies = false\n"
        f"timeout_constant = {_CLOCK_S}\n",
        encoding="utf-8",
    )
    return static


def _python(where: pathlib.Path, *args: str, env: Mapping[str, str] | None = None,
            stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - the venv's own interpreter running mutmut
        [sys.executable, *args],
        cwd=where, env=env, input=stdin, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )


def _mutmut(where: pathlib.Path, *args: str, source_root: pathlib.Path | None = None,
            starts: dict[str, list[int]] | None = None) -> subprocess.CompletedProcess[str]:
    env = None if source_root is None else {
        **os.environ,
        "TERP_MUTATION_SOURCE_ROOT": str(source_root),
        # glibc sets 64 MB of address space aside for each thread, which would make the untouched
        # run's peak, and with it the memory a mutant may take, far larger than what was used.
        "MALLOC_ARENA_MAX": "1",
    }
    if starts is None:
        return _python(where, "-m", "mutmut", *args, env=env)
    return _python(where, "-c", _RUN, *args, env=env, stdin=json.dumps(starts))


@dataclass
class _Selection:
    names: list[str]
    count: int
    altered: dict[str, tuple[int, int]]
    starts: dict[str, list[int]]
    spans: dict[str, dict[str, list[int]]]
    functions: set[str]


def _listed(where: pathlib.Path, changed: Mapping[str, set[int]]) -> _Selection:
    """What to name to mutmut so that it runs the mutants that alter a changed line and no
    other, how many those are, and the first and last line each mutant of the changed files alters.

    A function whose every mutant is asked about is named once, with a pattern: a new app's
    mutants, each by its own name, do not fit on a command line.
    """
    ran = _python(where, "-c", _LIST, stdin=json.dumps(changed, default=sorted, sort_keys=True))
    if ran.returncode != 0:
        raise MutationError(
            f"mutmut could not list the mutants of the changed files. mutmut said:\n{ran.stderr[-2000:]}"
        )
    asked: dict[str, list[str]] = {}
    left: set[str] = set()
    altered: dict[str, tuple[int, int]] = {}
    files = json.loads(ran.stdout)
    for path, info in files.items():
        for key, (first, last) in info["lines"].items():
            altered[key] = (first, last)
            function = key.partition("__mutmut_")[0]
            keys = asked.setdefault(function, [])
            if changed[path].isdisjoint(range(first, last + 1)):
                left.add(function)
            else:
                keys.append(key)
    names = [
        name
        for function, keys in asked.items()
        for name in (keys if function in left else [f"{function}__mutmut_*"])
    ]
    return _Selection(
        sorted(names), sum(map(len, asked.values())), altered,
        {path: info["starts"] for path, info in files.items()},
        {path: info["spans"] for path, info in files.items()},
        {name for info in files.values() for name in info["functions"]},
    )


def _status(code: int | None) -> str:
    return _STATUS.get(code) or f"ended with exit code {code}"


def judge(
    where: pathlib.Path,
    changed: Mapping[str, set[int]],
    altered: Mapping[str, tuple[int, int]],
    *,
    untested: bool = False,
    expected: Mapping[str, dict[str, list[int]]] | None = None,
) -> tuple[int, int, list[tuple[str, int, str, str]], list[tuple[str, int]]]:
    """How many mutants alter a changed line, how many changed lines no mutant alters, each
    mutant no test detected, and the place of each whose tests did not finish.

    A finding is (path, line, mutant, what happened to it), at the first changed line the mutant
    alters. Every mutant that alters one is judged, whichever function this run named, so a
    mutant the run left out is a finding ("was not run") rather than a gap: a missing verdict is
    not a pass. A mutant *altered* does not list is judged by mutmut's own place for it. With
    *untested*, mutmut stopped because no test runs any function it mutated, so a mutant with
    no verdict is one no test runs.
    """
    judged, unmutated, findings, unfinished = 0, 0, [], []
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
        if expected is not None and spans != expected[path]:
            raise MutationError(f"mutmut generated different mutants from those listed for {path}, so some have no verdict")
        mutated: set[int] = set()
        places = {key: altered.get(key, (span[0], span[2])) for key, span in spans.items()}
        for key, (first, last) in sorted(places.items(), key=lambda item: (item[1][0], item[0])):
            touched = lines & set(range(first, last + 1))
            if not touched:
                continue
            mutated |= touched
            judged += 1
            code = 33 if untested and codes.get(key) is None else codes.get(key)
            if code in _OUT_OF_TIME:
                unfinished.append((path, min(touched)))
            elif code not in _DETECTED:
                findings.append((path, min(touched), key, _status(code)))
        unmutated += len(lines - mutated)
    return judged, unmutated, findings, unfinished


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
    shown = ", ".join(f"{path}:{line} {name} ({why})" for path, line, name, why in entries[:SHOWN])
    more = f", and {len(entries) - SHOWN} more" if len(entries) > SHOWN else ""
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
        if not functions:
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
            selected = _listed(where, changed)
            made = selected.functions
            unjudged = sorted(unjudged + [
                (*functions[name], _readable(name), "mutmut made no mutant of it")
                for name in sorted(set(functions) - made)
            ])
            if not selected.names:
                lines = sum(map(len, changed.values()))
                why = (
                    f"no mutant mutmut makes touches the {lines} changed line(s) of the functions this change writes"
                    if made.intersection(functions)
                    else f"the {len(functions)} function(s) this change writes carry no mutant mutmut makes"
                )
                return 0, _unasked(
                    f"{why}, the wording of a text aside (change base {base[:12]})"
                ) + _unjudged(unjudged), {"applicable": False}
            ran = _mutmut(where, "run", "--max-children", str(usable_cpus()), *selected.names,
                          source_root=source_root, starts=selected.starts)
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
            judged, unmutated, findings, unfinished = judge(
                where, changed, selected.altered, untested=untested, expected=selected.spans
            )
            if judged != selected.count:
                raise MutationError(
                    f"mutmut listed {selected.count} mutant(s) on the changed lines and recorded {judged}, so "
                    f"some have no verdict: is the installed mutmut {SUPPORTED}?"
                )
            shown = [
                f"  {path}:{line}: {key} {status}\n{_shown(where, key)}"
                for path, line, key, status in findings[:SHOWN]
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
    if not findings and not unfinished:
        return 0, (
            f"{judged} mutant(s) on the lines this change writes in {len(changed)} file(s), each "
            f"detected by a test (change base {base[:12]}, {elapsed}{unasked})" + _unjudged(unjudged)
        ), {}
    return 1, red_report(
        judged,
        [(path, line) for path, line, _key, _status_said in findings],
        unfinished,
        lines="lines",
        notes=f"change base {base[:12]}, {elapsed}{unasked}",
        shown=shown,
        aside=_unjudged(unjudged).strip(),
        remedy=(
            "Each is a change to a line this change wrote that no test fails on. Write the test that "
            "tells the two apart. If they cannot be told apart (an equivalent mutant), first write "
            "the line so the two are not two ways of saying one thing; only where that is impossible "
            "may a person mark it `# pragma: no mutate` with `# arch-allow-no-mutation-pragmas: "
            "<why the two are equivalent>`, counted in escape-hatch-budget.json. That is a person's "
            "decision, never an agent's (`terp guide testing`)."
        ),
        command=DIFF_MUTATION.command,
    ), {}


__all__ = ["INSTALL", "SUPPORTED", "MutationError", "change_base", "changed_lines", "judge",
           "run_diff_mutation", "scanned_roots", "touched_functions", "workspace"]
