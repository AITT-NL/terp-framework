"""``frontend-diff-mutation``: the TypeScript half of diff-mutation (ADR 0232).

The question is the Python half's: would a test fail if a line this change writes were wrong?
It is asked of the lines a change adds or edits under ``frontend/src`` (tests as the template's
vitest collects them, ``*.test.ts`` and ``*.test.tsx``, declaration files and what Git ignores,
such as the generated client, aside), with the change base every check that judges a change
reads.

Stryker is the realisation, and Terp writes its one configuration: the check refuses an app's
own Stryker configuration file, writes its own into a scratch directory, and runs the frontend's
installed Stryker with the vitest runner from ``frontend/``. The changed lines are Stryker's own
``mutate`` ranges, one per run of written lines, each naming its file by its absolute path with
every glob character written as a class of one, so Stryker makes exactly the mutants that lie
within the lines this change writes; a mutant that spans a written line and one the change did
not write is not made, because it would judge a line that is not this change's debt. Stryker
copies the project into a sandbox in that scratch directory, runs the whole suite once (not only
the tests vitest finds related to the changed files, so a file no test imports is still asked
about) and selects, for each mutant, the tests that cover it. The check then reads Stryker's
JSON report and judges each mutant:

- killed by a test, an error in the test run it caused, or a test that never ends: detected.
  Never ends is judged on the processor time the test uses, which a busy machine does not change
  (``terp_stryker.mjs`` beside this module, ADR 0258);
- survived every test that covers it, or covered by no test: red;
- ran out of time on the clock, or its test process was ended from outside, as a system out of
  memory does: red as well, and named apart, because it says nothing about the tests;
- refused by the frontend's own type check, which runs in the same profile: answered, and
  counted. Where no test covers it, it is red as any other: the types say nothing about whether
  a test would notice;
- ignored, because a ``// Stryker disable`` comment names it: excused, and counted, because the
  ``no-mutation-pragmas`` frontend rule lets that comment stand only beside a counted marker;
- anything else (never run): red, because a verdict this check cannot read is not a pass.

The wording of a text is not asked about (ADR 0258): Stryker leaves every string out, and the
report says how many.

When the frontend has no test at all, nothing can detect a mutant, and that is red too.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import time
from typing import NamedTuple

from terp.cli.diff_mutation_lines import (
    MutationError,
    change_base,
    code_lines,
    written_lines,
)
from terp.cli.diff_mutation_report import SHOWN, red_report
from terp.cli.verify_checks import FRONTEND_DIFF_MUTATION

#: The Stryker major this check is built and tested against: it reads Stryker's JSON report
#: (the mutation-testing-report schema) and its ``mutate`` range syntax.
STRYKER_MAJOR = 10
STRYKER_SUPPORTED = "^10.1.1"
STRYKER_INSTALL = (
    f'npm --prefix frontend install --save-dev "@stryker-mutator/core@{STRYKER_SUPPORTED}" '
    f'"@stryker-mutator/vitest-runner@{STRYKER_SUPPORTED}"'
)

#: Stryker's statuses for a mutant the tests noticed, unless :func:`_unfinished` says otherwise.
_DETECTED = frozenset({"Killed", "Timeout", "RuntimeError"})

#: How Stryker words a test process that something outside it ended, twice in a row. A process
#: that ends itself, also for reaching its own memory limit, has an exit code and no signal.
_KILLED_FROM_OUTSIDE = re.compile(r"^Test runner crashed\..*exited unexpectedly with exit code null \(SIGKILL\)", re.DOTALL)

#: How Stryker words a mutant left out by ``excludedMutations``, beside one a comment names.
_LEFT_OUT = "Ignored because of excluded mutation"

#: What the rest are called in a finding. A status outside this map is named as Stryker names it.
_STATUS = {
    "Survived": "survived every test that covers it",
    "NoCoverage": "no test covers it",
    "Pending": "was not run",
}

#: Stryker's plugin with Terp's limit in processor time and its type check, named by its path.
_PLUGIN = pathlib.Path(__file__).with_name("terp_stryker.mjs")

#: What Stryker's own limit, on the clock, adds to the time it expects a mutant's tests to take.
#: It is there for a test that waits; one that loops meets the plugin's limit first.
_CLOCK_MS = 300_000

#: Stryker first runs the entire suite in one worker with per-test coverage.
#: This limit is independent of the time allowed for any individual mutant.
_INITIAL_MINUTES = 12

#: The source files Stryker mutates, less what is not the app's own code to judge: declaration
#: files, which hold no code, and tests, named as the template's vitest.config.ts collects them.
#: A file named otherwise is code to judge, wherever it sits, so no name takes code out.
_SCRIPT = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
_NOT_JUDGED = re.compile(r"\.d\.[mc]?ts$|\.test\.tsx?$")

#: The files Stryker reads its configuration from by itself (``{,.}stryker{.conf,.config}.*``),
#: which would be a second configuration beside the one this check writes.
_OWN_CONFIG = re.compile(r"^\.?stryker\.conf(ig)?\.[A-Za-z0-9]+$")

#: The characters minimatch reads as a glob in a ``mutate`` pattern, and Stryker refuses a glob
#: beside a line range. Stryker turns a backslash into a slash, so none can be escaped; each is
#: written as a class of one (``[[]``), which minimatch reads as that character alone. ``!``,
#: ``+`` and ``@`` are a glob only before a ``(``, which is written so. A brace cannot be: minimatch
#: expands ``{a,b}`` before it reads a class, so a path that holds one is refused.
_GLOB = re.compile(r"[*?\[\]()]")

#: What Stryker says when the suite it was to run holds no test.
_NO_TESTS = "No tests were executed"


def _in_scope(path: str, roots: list[str]) -> bool:
    name = path.rpartition("/")[2]
    return (
        any(path.startswith(f"{root}/") for root in roots)
        and name.endswith(_SCRIPT)
        and not _NOT_JUDGED.search(name)
    )


def _comment(line: str) -> bool:
    """Whether *line* is only comment, read without the file around it, so never a guess.

    A line that may hold code is not a comment here: a ``*`` that opens a line may continue a
    doc comment or multiply. It decides only how many written lines are said to carry no
    mutant; what Stryker is handed is every written line.
    """
    text = line.strip()
    if text.startswith("*/"):
        text = text[2:].lstrip()
    while text:
        if text.startswith("//"):
            return True
        if not text.startswith("/*"):
            return False
        end = text.find("*/", 2)
        if end < 0:
            return True
        text = text[end + 2 :].lstrip()
    return True


def _pattern(frontend: pathlib.Path, path: str, first: int, last: int) -> str:
    """Stryker's ``mutate`` entry for lines *first*..*last* of *path*, and only that file.

    Stryker matches a pattern against each file's absolute path, so the frontend's own
    directory is part of the pattern, and is written as Stryker reads it: its real path.
    """
    where = f"{os.path.realpath(frontend)}/{path.removeprefix('frontend/')}".replace("\\", "/")
    if "{" in where or "}" in where:
        raise MutationError(
            f"{where} holds a brace, which Stryker reads as a set of alternatives it cannot pair "
            "with the lines to mutate, so no mutant of it could be made: rename the file, or "
            "check the project out in a directory whose path holds no brace"
        )
    return f"{_GLOB.sub(lambda char: f'[{char.group()}]', where)}:{first}-{last}"


def _ranges(lines: set[int]) -> list[tuple[int, int]]:
    """The runs of consecutive line numbers in *lines*, as (first, last)."""
    runs: list[tuple[int, int]] = []
    for line in sorted(lines):
        if runs and runs[-1][1] == line - 1:
            runs[-1] = (runs[-1][0], line)
        else:
            runs.append((line, line))
    return runs


def _stryker(frontend: pathlib.Path) -> pathlib.Path:
    """The installed Stryker's own command script, refused unless this check can run it."""
    modules = frontend / "node_modules" / "@stryker-mutator"
    try:
        core = json.loads((modules / "core" / "package.json").read_text(encoding="utf-8"))
        runner = json.loads((modules / "vitest-runner" / "package.json").read_text(encoding="utf-8"))
        script = modules / "core" / core["bin"]["stryker"]
    except (OSError, ValueError, KeyError, TypeError):
        found = "Stryker and its vitest runner are not both installed"
    else:
        versions = (str(core.get("version")), str(runner.get("version")))
        if {version.partition(".")[0] for version in versions} == {str(STRYKER_MAJOR)}:
            return script
        found = (
            f"@stryker-mutator/core {versions[0]} and @stryker-mutator/vitest-runner {versions[1]} "
            "are installed"
        )
    raise MutationError(
        f"{found}, and frontend-diff-mutation runs Stryker {STRYKER_SUPPORTED} with its vitest "
        f"runner from frontend/. Add them to the frontend's devDependencies: {STRYKER_INSTALL}"
    )


def _config(where: pathlib.Path, mutate: list[str]) -> pathlib.Path:
    """Terp's one Stryker configuration, written outside the project it is about."""
    config = {
        "testRunner": "terp",
        "checkers": ["terp"],
        "plugins": ["@stryker-mutator/vitest-runner", str(_PLUGIN)],
        "timeoutMS": _CLOCK_MS,
        "dryRunTimeoutMinutes": _INITIAL_MINUTES,
        "mutator": {"excludedMutations": ["StringLiteral"]},
        # The whole suite, not only the tests vitest finds related to the mutated files: a file
        # no test imports is still asked about, and its mutants are found uncovered.
        "vitest": {"configFile": "vitest.config.ts", "related": False},
        "coverageAnalysis": "perTest",
        "mutate": mutate,
        "reporters": ["json"],
        "jsonReporter": {"fileName": str(where / "mutation.json")},
        "tempDirName": str(where / "sandbox"),
        "cleanTempDir": True,
        "incremental": False,
        "thresholds": {"high": 100, "low": 100, "break": None},
    }
    path = where / "stryker.config.json"
    path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return path


def _shown(source: str, mutant: dict) -> str:
    """The mutant as a diff of the lines it changes."""
    start, end = mutant["location"]["start"], mutant["location"]["end"]
    lines = source.splitlines()[start["line"] - 1 : end["line"]]
    before = "\n".join(lines)
    # Stryker's columns are 1-based and its end column is the one after the mutant.
    head = lines[0][: start["column"] - 1]
    tail = lines[-1][end["column"] - 1 :]
    after = head + str(mutant.get("replacement", "")) + tail
    diff = [f"-{line}" for line in before.splitlines()] + [f"+{line}" for line in after.splitlines()]
    return "\n".join(f"      {line}" for line in diff[:12])


def _unfinished(status: str | None, reason: str) -> bool:
    """Whether the machine, and not a test, ended this mutant's run.

    A time-out carries a reason when the mutant never ends (Stryker counts how often a mutant is
    reached, and Terp's plugin the processor time it uses), and none when the clock ran out.
    """
    # Vitest's own wall-clock limit arrives as an ordinary failed test through
    # Stryker. A slow test under contention does not prove a mutant was caught.
    if status == "Killed" and re.search(r"\b(?:Test|Hook) timed out in \d+ms", reason):
        return True
    return (status == "Timeout" and not reason) or (
        status == "RuntimeError" and _KILLED_FROM_OUTSIDE.search(reason) is not None
    )


class Judged(NamedTuple):
    """What :func:`judge` read: ``judged`` mutants asked of the tests, and the rest apart."""

    judged: int
    #: Named by a counted disable comment, a text left out, and refused by the type check.
    excused: int
    texts: int
    refused: int
    #: Each ``(path, line)`` a mutant lies on.
    touched: set[tuple[str, int]]
    #: Each mutant no test notices, as ``(path, line, name, shown)``.
    findings: list[tuple[str, int, str, str]]
    #: The place of each mutant whose tests did not finish.
    unfinished: list[tuple[str, int]]


def judge(report: dict, written: dict[str, set[int]]) -> Judged:
    """Judge each mutant Stryker made on a written line, from its JSON *report*.

    Paths in *written* are the project's (``frontend/src/...``); Stryker's are the frontend's.
    """
    judged, excused, texts, refused, touched, findings, unfinished = 0, 0, 0, 0, set(), [], []
    for name, record in sorted(report.get("files", {}).items()):
        path = f"frontend/{name}"
        lines = written.get(path)
        if lines is None:
            continue  # Stryker was handed only written files; a report holds only those
        for mutant in sorted(record.get("mutants", []), key=lambda m: (m["location"]["start"]["line"], m["id"])):
            first, last = mutant["location"]["start"]["line"], mutant["location"]["end"]["line"]
            if not set(range(first, last + 1)) <= lines:
                continue
            touched.update((path, line) for line in range(first, last + 1))
            status, reason = mutant.get("status"), mutant.get("statusReason") or ""
            covered = bool(mutant.get("coveredBy") or mutant.get("static"))
            if status == "Ignored":
                left_out = reason.startswith(_LEFT_OUT)
                texts, excused = texts + left_out, excused + (not left_out)
                continue
            if status == "CompileError" and covered:
                refused += 1
                continue
            judged += 1
            if _unfinished(status, reason):
                unfinished.append((path, first))
            elif status not in _DETECTED:
                said = _STATUS.get(status, f"was {status}")
                if status in ("Survived", "CompileError") and not covered:
                    # A file no test loads: every test ran, and none reached the mutant. The type
                    # check is asked before Stryker looks at who covers what.
                    said = _STATUS["NoCoverage"]
                findings.append((path, first, f"{mutant.get('mutatorName')} {said}",
                                 _shown(record.get("source", ""), mutant)))
    return Judged(judged, excused, texts, refused, touched, findings, unfinished)


def _unasked(why: str) -> str:
    return f"note: not applicable: {why}, so there is no mutant to judge"


class Change(NamedTuple):
    """Keep the original ranges intact, including blank lines inside a mutant."""

    base: str
    written: dict[str, set[int]]
    handed: dict[str, set[int]]


def frontend_change(root: pathlib.Path) -> Change:
    base = change_base(root)
    written = written_lines(root, base, ["frontend/src"], _in_scope)
    # Include comments. Only Stryker can tell where code begins.
    handed = code_lines(root, written, lambda _line: False)
    return Change(base, {p: written[p] for p in handed}, handed)


def run_frontend_diff_mutation(root: pathlib.Path) -> tuple[int, str, dict[str, object]]:
    """The check's verdict: (exit code, report, extra fields for the verify record)."""
    return _run(root, None)


def _run(root: pathlib.Path, part: Change | None) -> tuple[int, str, dict[str, object]]:
    from terp.cli.npm_tree import node_modules_problem
    from terp.cli.verify import _missing_workspace  # lazy: verify imports the dispatcher

    missing = _missing_workspace(root, "frontend", "frontend-diff-mutation")
    if missing is not None:
        return missing[0], missing[1], {}
    started = time.monotonic()
    frontend = root / "frontend"
    try:
        problem = node_modules_problem(root, "frontend")
        if problem is not None:
            raise MutationError(problem)
        script, node = _stryker(frontend), shutil.which("node")
        if node is None:
            raise MutationError("frontend-diff-mutation runs Stryker with Node: install Node")
        own = sorted(path.name for path in frontend.iterdir() if _OWN_CONFIG.match(path.name))
        if own:
            raise MutationError(
                f"frontend/{own[0]} configures Stryker, and Terp writes the one configuration "
                "this check runs: a second is a second place to take code out of the question. "
                "Remove it; the one sanctioned way to leave a line out is a counted "
                "`// Stryker disable` comment (`terp guide testing`)"
            )
        try:
            base, written, handed = part if part is not None else frontend_change(root)
        except ValueError as exc:  # it writes its own remedy
            return 1, f"frontend-diff-mutation cannot judge this change: {exc}", {}
        if not handed:
            return 0, _unasked(
                f"this change writes no line under frontend/src (change base {base[:12]})"
            ), {"applicable": False}
        code = code_lines(root, written, _comment)
        mutate = [
            _pattern(frontend, path, first, last)
            for path, lines in sorted(written.items())
            for first, last in _ranges(lines)
        ]
        with tempfile.TemporaryDirectory(prefix="terp-stryker-") as scratch:
            where = pathlib.Path(scratch)
            ran = subprocess.run(  # noqa: S603 - the frontend's own Stryker, with Terp's config
                [node, str(script), "run", str(_config(where, mutate))],
                cwd=frontend, capture_output=True, text=True, encoding="utf-8", errors="replace",
                check=False,
            )
            if ran.returncode != 0 and _NO_TESTS in ran.stdout + ran.stderr:
                lines = sum(map(len, handed.values()))
                return 1, (
                    f"No test of this frontend ran, so no mutant on the {lines} line(s) this "
                    f"change writes in {len(handed)} frontend file(s) can be detected (change base "
                    f"{base[:12]}): Stryker ran vitest with vitest.config.ts, and it found no test. "
                    "Write a test that imports what the change writes and asserts what it does, "
                    "in a `*.test.ts` or `*.test.tsx` file under frontend/src, where the "
                    "template's vitest.config.ts collects them (`terp guide testing`)."
                ), {}
            try:
                report = json.loads((where / "mutation.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                report = None
            if ran.returncode != 0 or not isinstance(report, dict):
                # Stryker can print a stack trace longer than the excerpt below.
                if "Initial test run timed out!" in ran.stdout + ran.stderr:
                    raise MutationError(
                        f"Stryker's initial test run timed out after {_INITIAL_MINUTES} minutes "
                        "before any mutation, so no mutant was judged. Check the duration of the "
                        "whole frontend suite on one worker with per-test coverage."
                    )
                raise MutationError(
                    "Stryker could not run this frontend's suite, so no mutant was judged. It "
                    "copies the frontend into a sandbox and runs vitest there with "
                    "vitest.config.ts; a test that fails there fails before any mutant does. "
                    "Stryker said:\n" + (ran.stdout + ran.stderr)[-2000:]
                )
        if not isinstance(report.get("files"), dict):
            raise MutationError("Stryker returned no file map")
        if part is not None:
            for name, entry in report["files"].items():
                if f"frontend/{name}" not in written:
                    raise MutationError("Stryker reported a file outside this part")
                if not isinstance(entry, dict) or not isinstance(entry.get("mutants"), list):
                    raise MutationError(f"Stryker returned no mutant list for {name}")
        try:
            found = judge(report, written)
        except (KeyError, TypeError, IndexError, AttributeError) as exc:
            raise MutationError("Stryker returned an unreadable mutant record") from exc
    except MutationError as exc:
        return 1, f"frontend-diff-mutation cannot judge this change: {exc}", {}
    lines = sum(map(len, handed.values()))
    aside = f"; {found.refused} refused by the type check" if found.refused else ""
    if found.texts:
        aside += f"; {found.texts} text(s) not asked"
    if found.excused:
        aside += f"; {found.excused} excused by a counted `// Stryker disable` comment"
    if not found.judged and not found.refused:
        return 0, _unasked(
            f"no mutant Stryker makes lies within the {lines} changed line(s) under frontend/src "
            f"(change base {base[:12]}{aside})"
        ), {"applicable": False}
    bare = sum(1 for path, numbers in code.items() for n in numbers if (path, n) not in found.touched)
    unasked = f"; {bare} changed line(s) carry no mutant" if bare else ""
    notes = f"change base {base[:12]}, {time.monotonic() - started:.0f}s{unasked}{aside}"
    if not found.judged:
        return 0, (
            f"every mutant on the lines this change writes in {len(handed)} frontend file(s) is refused "
            f"by the type check, so none is left for a test ({notes})"
        ), {}
    if not found.findings and not found.unfinished:
        return 0, (
            f"{found.judged} mutant(s) on the lines this change writes in {len(handed)} frontend file(s), "
            f"each detected by a test ({notes})"
        ), {}
    return 1, red_report(
        found.judged,
        [(path, line) for path, line, _name, _diff in found.findings],
        found.unfinished,
        lines="frontend lines",
        notes=notes,
        shown=[f"  {path}:{line}: {name}\n{diff}" for path, line, name, diff in found.findings[:SHOWN]],
        remedy=(
            "Each is a change to a line this change wrote that no test fails on. Write the test that "
            "tells the two apart. If they cannot be told apart (an equivalent mutant), first write "
            "the line so the two are not two ways of saying one thing; only where that is impossible "
            "may a person add `// Stryker disable next-line <mutator>: <why>` with "
            "`// terp-allow-no-mutation-pragmas: <why the two are equivalent>`, counted in "
            "frontend/escape-hatch-budget.json. That is a person's decision, never an agent's "
            "(`terp guide testing`)."
        ),
        command=FRONTEND_DIFF_MUTATION.command,
    ), {}


__all__ = ["STRYKER_INSTALL", "STRYKER_SUPPORTED", "judge", "run_frontend_diff_mutation"]
