"""``frontend-diff-mutation``: the TypeScript half of diff-mutation (ADR 0232).

The check is held on a scratch Git project with a frontend whose Stryker install is a stand-in:
a ``node`` on the PATH that records the configuration it was handed and answers with a report
the real Stryker 10 wrote for the same source (``tests/fixtures/stryker``). Everything the check
does with the change, the configuration and the report runs for real; the real Stryker runs over
a rendered app in the framework's template-acceptance job.
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
from typing import Any

import pytest

from terp.cli.diff_mutation_frontend import (
    STRYKER_INSTALL,
    _comment,
    _in_scope,
    judge,
    run_frontend_diff_mutation,
)

FIXTURES = pathlib.Path(__file__).resolve().parents[1] / "fixtures" / "stryker"
LIMITS = "frontend/src/modules/pricing/limits.ts"

#: The stand-in for ``node``: it records the configuration Stryker would have been handed,
#: writes the report it was told to, and exits as it was told to.
FAKE_NODE = """\
import json, os, pathlib, sys

script, command, config = sys.argv[1:4]
seen = json.loads(pathlib.Path(config).read_text(encoding="utf-8"))
pathlib.Path(os.environ["FAKE_STRYKER_SEEN"]).write_text(
    json.dumps({"script": script, "command": command, "cwd": os.getcwd(), "config": seen}),
    encoding="utf-8",
)
report = os.environ.get("FAKE_STRYKER_REPORT")
if report:
    pathlib.Path(seen["jsonReporter"]["fileName"]).write_text(
        pathlib.Path(report).read_text(encoding="utf-8"), encoding="utf-8"
    )
print(os.environ.get("FAKE_STRYKER_SAY", "stryker stand-in ran"))
sys.exit(int(os.environ.get("FAKE_STRYKER_EXIT", "0")))
"""


def _git(root: pathlib.Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
         "-C", str(root), *args],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def _write(root: pathlib.Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _source(report: str) -> str:
    """The source the real Stryker mutated for *report*, which the change writes."""
    files = json.loads((FIXTURES / f"{report}.json").read_text(encoding="utf-8"))["files"]
    return files["src/modules/pricing/limits.ts"]["source"]


def _at(root: pathlib.Path, path: str, lines: str) -> str:
    """The ``mutate`` entry Terp hands Stryker for *path* (``src/...``) in *root*'s frontend."""
    return f"{os.path.realpath(root / 'frontend')}/{path}:{lines}"


def _empty_report(tmp_path: pathlib.Path) -> pathlib.Path:
    empty = tmp_path / "empty.json"
    empty.write_text('{"schemaVersion": "1.0", "files": {}}', encoding="utf-8")  # as Stryker writes it
    return empty


def _judged(report: dict, written: dict[str, set[int]]) -> Any:
    """What :func:`judge` read, by name; a bare tuple holds nothing a new question can be read from."""
    found = judge(report, written)
    assert hasattr(found, "refused"), "judge() does not count what the type check answers"
    return found


def _project(root: pathlib.Path, *, core: str = "10.1.1", runner: str = "10.1.1") -> pathlib.Path:
    """A committed project with a frontend and a Stryker install of the given versions."""
    modules = "frontend/node_modules/@stryker-mutator"
    _write(root, {
        ".gitignore": "node_modules/\nfrontend/src/api/\n",
        "frontend/package.json": json.dumps({"name": "scratch-frontend", "private": True}),
        "frontend/src/main.tsx": "export const main = 1;\n",
        f"{modules}/core/package.json": json.dumps({"version": core, "bin": {"stryker": "./bin/stryker.js"}}),
        f"{modules}/vitest-runner/package.json": json.dumps({"version": runner}),
    })
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    return root


@pytest.fixture(autouse=True)
def _no_ci_base(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TERP_RULES_BASE_REF", raising=False)


class _Stryker:
    """The stand-in's controls: what it answers with, and what it was handed."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, seen: pathlib.Path) -> None:
        self._monkeypatch, self._seen = monkeypatch, seen

    def __call__(self, report: str | pathlib.Path | None = None, *, exit_code: int = 0, say: str | None = None) -> None:
        if say is None:
            self._monkeypatch.delenv("FAKE_STRYKER_SAY", raising=False)
        else:
            self._monkeypatch.setenv("FAKE_STRYKER_SAY", say)
        if report is None:
            self._monkeypatch.delenv("FAKE_STRYKER_REPORT", raising=False)
        else:
            path = report if isinstance(report, pathlib.Path) else FIXTURES / f"{report}.json"
            self._monkeypatch.setenv("FAKE_STRYKER_REPORT", str(path))
        self._monkeypatch.setenv("FAKE_STRYKER_EXIT", str(exit_code))

    def seen(self) -> dict:
        return json.loads(self._seen.read_text(encoding="utf-8"))

    def ran(self) -> bool:
        return self._seen.exists()


@pytest.fixture
def stryker(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> _Stryker:
    """Put the stand-in ``node`` first on the PATH."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    node = bin_dir / "node"
    node.write_text(f"#!{sys.executable}\n{FAKE_NODE}", encoding="utf-8")
    node.chmod(0o755)
    seen = tmp_path / "seen.json"
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("FAKE_STRYKER_SEEN", str(seen))
    control = _Stryker(monkeypatch, seen)
    control()
    return control


def test_a_change_whose_every_mutant_a_test_notices_is_green(tmp_path: pathlib.Path, stryker: _Stryker) -> None:
    root = _project(tmp_path / "app")
    _write(root, {LIMITS: _source("killed")})
    stryker("killed")
    code, report, extra = run_frontend_diff_mutation(root)
    assert code == 0, report
    assert report.startswith("2 mutant(s) on the lines this change writes in 1 frontend file(s), each detected")
    assert extra == {}
    seen = stryker.seen()
    # Terp's one configuration, run from the frontend with its own Stryker, over the written lines.
    assert seen["command"] == "run"
    assert seen["cwd"] == str(root / "frontend")
    assert seen["script"] == str(root / "frontend/node_modules/@stryker-mutator/core/bin/stryker.js")
    config = seen["config"]
    assert config["mutate"] == [_at(root, "src/modules/pricing/limits.ts", "1-3")]
    # Terp's plugin, by its path in the installed command line tool: an app installs nothing for
    # it. It holds the runner that limits processor time, and the type check.
    assert config["plugins"][0] == "@stryker-mutator/vitest-runner"
    plugin = config["plugins"][-1]
    assert pathlib.Path(plugin).is_absolute() and pathlib.Path(plugin).is_file()
    assert (config["testRunner"], config["checkers"]) == ("terp", ["terp"])
    # Stryker's own limit is on the clock, so far away that only a test that waits meets it.
    assert config["timeoutMS"] == 300_000
    # The baseline runs every test with coverage in a single worker.
    assert config["dryRunTimeoutMinutes"] == 12
    # The wording of a text is not asked about; how many workers is Stryker's to say, as Node
    # follows a container's quota by itself.
    assert config["mutator"] == {"excludedMutations": ["StringLiteral"]}
    assert "concurrency" not in config
    # The whole suite runs, so a file no test imports is asked about too.
    assert config["vitest"] == {"configFile": "vitest.config.ts", "related": False}
    # Each mutant's own tests, a fresh run every time, and the verdict read from the report.
    assert (config["coverageAnalysis"], config["incremental"]) == ("perTest", False)
    assert config["reporters"] == ["json"]
    assert config["thresholds"] == {"high": 100, "low": 100, "break": None}
    # The sandbox and the report live outside the project, and go when the check ends.
    for written in (config["jsonReporter"]["fileName"], config["tempDirName"]):
        assert not written.startswith(str(root)) and not pathlib.Path(written).exists()
    assert config["cleanTempDir"] is True


def test_a_mutant_on_a_written_line_no_test_notices_is_red_and_shown(tmp_path: pathlib.Path, stryker: _Stryker) -> None:
    root = _project(tmp_path / "app")
    _write(root, {LIMITS: _source("unnoticed")})
    stryker("unnoticed")
    code, report, _extra = run_frontend_diff_mutation(root)
    assert code == 1
    assert report.startswith("3 of 8 mutant(s) on the frontend lines this change writes went unnoticed")
    assert f"{LIMITS}:2: EqualityOperator survived every test that covers it" in report
    assert "      -  if (value > ceiling) {\n      +  if (value >= ceiling) {" in report
    assert f"{LIMITS}:8: BlockStatement no test covers it" in report
    assert f"{LIMITS}:9: MethodExpression no test covers it" in report
    assert "      -  return Math.max(value, least);\n      +  return Math.min(value, least);" in report
    assert "`// terp-allow-no-mutation-pragmas: <why the two are equivalent>`" in report
    assert "never an agent's" in report


def test_only_the_lines_the_change_writes_are_handed_to_stryker(tmp_path: pathlib.Path, stryker: _Stryker) -> None:
    root = _project(tmp_path / "app")
    _write(root, {LIMITS: _source("unnoticed")})
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "limits")
    _git(root, "checkout", "-qb", "feature")  # the change is the branch's, as in a pull request
    edited = _source("unnoticed").replace("return ceiling;", "return ceiling + 0;")
    _write(root, {
        LIMITS: edited.replace("return Math.max(value, least);", "return Math.max(least, value);"),
        "frontend/src/modules/pricing/[id].tsx": "export const id = 1;\n\n// a note\nexport const two = 2;\n",
        "frontend/src/(group)/page.ts": "  /* clamp */ return value > ceiling;\n",
        "frontend/src/modules/pricing/helpers.spec.ts": "export const judged = 1;\n",
        "frontend/src/modules/pricing/limits.test.ts": "export const notJudged = 1;\n",
        "frontend/src/types.d.ts": "declare const x: number;\n",
    })
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "edit")
    stryker("unnoticed")
    code, report, _extra = run_frontend_diff_mutation(root)
    # One range per run of written lines, by absolute path, each glob character a class of one
    # (a pattern Stryker accepts beside a range), the tests vitest collects and declarations
    # never asked about, and a line a comment opens still handed over.
    assert stryker.seen()["config"]["mutate"] == [
        _at(root, "src/[(]group[)]/page.ts", "1-1"),
        _at(root, "src/modules/pricing/[[]id[]].tsx", "1-4"),
        _at(root, "src/modules/pricing/helpers.spec.ts", "1-1"),
        _at(root, "src/modules/pricing/limits.ts", "3-3"),
        _at(root, "src/modules/pricing/limits.ts", "9-9"),
    ]
    # The report's mutants on other lines of limits.ts are not this change's to answer for.
    assert code == 1
    assert report.startswith("1 of 1 mutant(s)")
    assert f"{LIMITS}:9: MethodExpression no test covers it" in report
    assert "5 changed line(s) carry no mutant" in report


def test_a_glob_character_in_the_checkout_s_own_path_is_written_literally(
    tmp_path: pathlib.Path, stryker: _Stryker
) -> None:
    root = _project(tmp_path / "work[1](copy)" / "app")
    _write(root, {LIMITS: _source("killed")})
    stryker("killed")
    code, report, _extra = run_frontend_diff_mutation(root)
    assert code == 0, report
    escaped = os.path.realpath(tmp_path).replace("[", "\0").replace("]", "[]]").replace("\0", "[[]")
    assert stryker.seen()["config"]["mutate"] == [
        f"{escaped}/work[[]1[]][(]copy[)]/app/frontend/src/modules/pricing/limits.ts:1-3"
    ]


def test_a_brace_in_a_written_path_is_refused_with_its_cause(tmp_path: pathlib.Path, stryker: _Stryker) -> None:
    root = _project(tmp_path / "app")
    _write(root, {"frontend/src/{a,b}.ts": "export const a = 1;\n"})
    code, report, _extra = run_frontend_diff_mutation(root)
    assert code == 1
    assert report.startswith("frontend-diff-mutation cannot judge this change: ")
    assert "src/{a,b}.ts holds a brace, which Stryker reads as a set of alternatives" in report
    assert "rename the file" in report
    assert not stryker.ran()


def test_a_counted_disable_comment_excuses_its_mutants_and_is_said(tmp_path: pathlib.Path, stryker: _Stryker) -> None:
    root = _project(tmp_path / "app")
    _write(root, {LIMITS: _source("ignored")})
    stryker("ignored")
    code, report, _extra = run_frontend_diff_mutation(root)
    assert code == 0, report
    assert report.startswith("4 mutant(s) on the lines this change writes")
    assert "2 excused by a counted `// Stryker disable` comment" in report


def test_a_change_with_nothing_to_mutate_gives_no_verdict(tmp_path: pathlib.Path, stryker: _Stryker) -> None:
    root = _project(tmp_path / "app")
    code, report, extra = run_frontend_diff_mutation(root)
    assert (code, extra) == (0, {"applicable": False})
    assert report.startswith("note: not applicable: this change writes no line under frontend/src")
    assert not stryker.ran()
    _write(root, {"frontend/src/blank.ts": "\n\n"})
    code, report, extra = run_frontend_diff_mutation(root)
    assert (code, extra) == (0, {"applicable": False})
    assert not stryker.ran()
    # Comments go to Stryker as written; only Stryker says where code begins, and it makes none.
    _write(root, {"frontend/src/notes.ts": "// only a comment\n\n/* and a block */\n"})
    stryker(_empty_report(tmp_path))
    code, report, extra = run_frontend_diff_mutation(root)
    assert (code, extra) == (0, {"applicable": False}), report
    assert stryker.seen()["config"]["mutate"] == [_at(root, "src/notes.ts", "1-3")]
    assert report.startswith("note: not applicable: no mutant Stryker makes lies within the 2 changed line(s)")
    _write(root, {LIMITS: _source("killed")})
    code, report, extra = run_frontend_diff_mutation(root)
    assert (code, extra) == (0, {"applicable": False}), report
    assert report.startswith("note: not applicable: no mutant Stryker makes lies within the 5 changed line(s)")


def test_a_frontend_with_no_test_at_all_is_red_and_says_what_to_write(
    tmp_path: pathlib.Path, stryker: _Stryker
) -> None:
    root = _project(tmp_path / "app")
    _write(root, {LIMITS: _source("killed")})
    stryker(None, exit_code=1, say="ERROR Stryker No tests were executed. Stryker will exit prematurely.")
    code, report, extra = run_frontend_diff_mutation(root)
    assert (code, extra) == (1, {})
    assert report.startswith(
        "No test of this frontend ran, so no mutant on the 3 line(s) this change writes in 1 frontend "
        "file(s) can be detected"
    )
    assert "in a `*.test.ts` or `*.test.tsx` file under frontend/src" in report


def test_a_change_whose_every_mutant_is_excused_gives_no_verdict_and_says_so(
    tmp_path: pathlib.Path, stryker: _Stryker
) -> None:
    root = _project(tmp_path / "app")
    _write(root, {LIMITS: _source("ignored")})
    report_path = tmp_path / "only-ignored.json"
    data = json.loads((FIXTURES / "ignored.json").read_text(encoding="utf-8"))
    for record in data["files"].values():
        record["mutants"] = [m for m in record["mutants"] if m["status"] == "Ignored"]
    report_path.write_text(json.dumps(data), encoding="utf-8")
    stryker(report_path)
    code, report, extra = run_frontend_diff_mutation(root)
    assert (code, extra) == (0, {"applicable": False}), report
    assert "2 excused by a counted `// Stryker disable` comment)" in report


def test_an_app_without_a_frontend_has_nothing_to_judge(tmp_path: pathlib.Path) -> None:
    code, report, _extra = run_frontend_diff_mutation(tmp_path)
    assert code == 0
    assert report == "no frontend/ - frontend-diff-mutation not applicable"


@pytest.mark.parametrize(
    ("core", "runner", "said"),
    [
        (None, "10.1.1", "Stryker and its vitest runner are not both installed"),
        ("9.6.0", "9.6.0", "@stryker-mutator/core 9.6.0 and @stryker-mutator/vitest-runner 9.6.0 are installed"),
        ("10.1.1", "11.0.0", "@stryker-mutator/core 10.1.1 and @stryker-mutator/vitest-runner 11.0.0 are installed"),
    ],
)
def test_a_missing_or_unsupported_stryker_is_red_and_names_the_install(
    tmp_path: pathlib.Path, stryker: _Stryker, core: str | None, runner: str, said: str
) -> None:
    root = _project(tmp_path / "app", core=core or "10.1.1", runner=runner)
    if core is None:
        (root / "frontend/node_modules/@stryker-mutator/core/package.json").unlink()
    code, report, _extra = run_frontend_diff_mutation(root)
    assert code == 1
    assert report.startswith("frontend-diff-mutation cannot judge this change: ")
    assert said in report and STRYKER_INSTALL in report
    assert not stryker.ran()


def test_a_timeout_before_mutation_is_named_even_after_a_long_stack_trace(
    tmp_path: pathlib.Path, stryker: _Stryker
) -> None:
    root = _project(tmp_path / "app")
    _write(root, {LIMITS: _source("killed")})
    # A stale report must never count when the baseline failed.
    stryker("killed", exit_code=1, say="Initial test run timed out!\n" + "stack trace\n" * 250)
    code, report, extra = run_frontend_diff_mutation(root)
    assert code == 1 and not extra
    assert "initial test run timed out after 12 minutes" in report
    assert "no mutant was judged" in report


def test_the_check_refuses_to_reach_a_verdict_it_cannot_read(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, stryker: _Stryker
) -> None:
    root = _project(tmp_path / "app")
    _write(root, {LIMITS: _source("killed")})

    def refused(expected: str) -> None:
        code, report, _extra = run_frontend_diff_mutation(root)
        assert code == 1, report
        assert report.startswith("frontend-diff-mutation cannot judge this change: ")
        assert expected in report

    # A suite Stryker cannot run, and a run that leaves no report.
    stryker("killed", exit_code=1)
    refused("Stryker could not run this frontend's suite")
    refused("stryker stand-in ran")
    stryker(None)
    refused("Stryker could not run this frontend's suite")
    # A configuration of the app's own, under any name Stryker reads one from.
    stryker("killed")
    for own in ("stryker.config.mjs", ".stryker.conf.json", "stryker.conf.js", ".stryker.config.cjs"):
        _write(root, {f"frontend/{own}": "{}\n"})
        refused(f"frontend/{own} configures Stryker, and Terp writes the one configuration")
        (root / f"frontend/{own}").unlink()
    _write(root, {"frontend/.strykerrc": "{}\n"})  # a name Stryker never reads
    assert run_frontend_diff_mutation(root)[0] == 0
    (root / "frontend/.strykerrc").unlink()
    # A change base Git does not know.
    monkeypatch.setenv("TERP_RULES_BASE_REF", "no-such-ref")
    refused("Cannot resolve rule comparison ref")
    monkeypatch.delenv("TERP_RULES_BASE_REF")
    # No Node, and no install at all.
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    refused("frontend-diff-mutation runs Stryker with Node: install Node")
    shutil.rmtree(root / "frontend/node_modules")
    refused("frontend/node_modules is missing")


def test_a_plain_directory_is_not_a_checkout(tmp_path: pathlib.Path, stryker: _Stryker) -> None:
    root = tmp_path / "app"
    _write(root, {
        "frontend/package.json": "{}",
        "frontend/node_modules/@stryker-mutator/core/package.json": json.dumps(
            {"version": "10.1.1", "bin": {"stryker": "./bin/stryker.js"}}
        ),
        "frontend/node_modules/@stryker-mutator/vitest-runner/package.json": json.dumps({"version": "10.1.1"}),
    })
    code, report, _extra = run_frontend_diff_mutation(root)
    assert code == 1
    assert "this project is not a Git checkout" in report


def test_judge_reads_only_the_mutants_wholly_on_written_lines() -> None:
    data = json.loads((FIXTURES / "unnoticed.json").read_text(encoding="utf-8"))
    data["files"]["src/elsewhere.ts"] = {"source": "", "mutants": [{"id": "x", "status": "Survived"}]}
    record = data["files"]["src/modules/pricing/limits.ts"]
    record["mutants"].append({**record["mutants"][0], "id": "late", "status": "Unheard"})
    found = _judged(data, {LIMITS: {1, 2, 3, 4, 5, 6, 8, 9, 10}})
    assert (found.judged, found.excused) == (9, 0)
    assert (LIMITS, 7) not in found.touched and (LIMITS, 9) in found.touched
    statuses = [name for _path, _line, name, _shown in found.findings]
    assert statuses == [
        "EqualityOperator survived every test that covers it",
        "BlockStatement no test covers it",
        "BlockStatement was Unheard",
        "MethodExpression no test covers it",
    ]
    # A mutant spanning a line the change did not write is not this change's.
    found = _judged(data, {LIMITS: {2, 9}})
    assert found.judged == 5 and len(found.findings) == 2


@pytest.mark.parametrize(
    ("path", "judged"),
    [
        ("frontend/src/modules/a/List.tsx", True),
        ("frontend/src/lib/format.ts", True),
        ("frontend/src/lib/legacy.mjs", True),
        ("frontend/src/modules/a/List.test.tsx", False),
        ("frontend/src/lib/format.test.ts", False),
        # Only where the template's vitest collects tests: any other name is code to judge.
        ("frontend/src/lib/format.spec.ts", True),
        ("frontend/src/lib/__tests__/format.ts", True),
        ("frontend/src/lib/format.test.js", True),
        ("frontend/src/routes.gen.d.ts", False),
        ("frontend/src/house-style.css", False),
        ("frontend/vite.config.ts", False),
    ],
)
def test_the_frontend_source_judged_is_the_app_s_own(path: str, judged: bool) -> None:
    assert _in_scope(path, ["frontend/src"]) is judged


@pytest.mark.parametrize(
    ("line", "comment"),
    [("// a note", True), ("/* a block", True), ("*/", True), ("/* a */", True), ("/* a */ // b", True),
     ("  /* clamp */ return value > ceiling;", False), ("*/ return a > b;", False),
     ("/** @type {number} */ (x > 0 ? a : b);", False), (" * a doc line", False), ("*", False),
     ("*gen() {", False), ("return a * b;", False), ("x = 1; // trailing", False)],
)
def test_a_line_is_only_comment_when_nothing_else_can_be_on_it(line: str, comment: bool) -> None:
    """It only counts the lines said to carry no mutant, so where in doubt a line is code."""
    assert _comment(line) is comment


CRASHED = (
    "Test runner crashed. Tried twice to restart it without any luck. Last time the error message was: "
    "ChildProcessCrashedError: Child process [pid 62] exited unexpectedly with exit code {}. "
    "Last part of stdout and stderr was:\n\tthe end"
)


def _mutant(ident: str, status: str, reason: str | None = None, *, line: int = 1, **more: object) -> dict:
    given = {} if reason is None else {"statusReason": reason}
    return {"id": ident, "mutatorName": "EqualityOperator", "replacement": "a >= b", "status": status,
            "location": {"start": {"line": line, "column": 8}, "end": {"line": line, "column": 13}}, **given, **more}


def _report(*mutants: dict, lines: int = 1) -> dict:
    return {"files": {"src/a.ts": {"source": "return a > b;\n" * lines, "mutants": list(mutants)}}}


def test_judge_reads_every_status_stryker_gives() -> None:
    found = _judged(_report(
        _mutant("1", "Killed"), _mutant("3", "RuntimeError"), _mutant("4", "Survived", coveredBy=["t1"]),
        _mutant("5", "Survived"), _mutant("6", "Survived", static=True), _mutant("7", "NoCoverage"),
        _mutant("9", "Pending"),
    ), {"frontend/src/a.ts": {1}})
    assert (found.judged, found.excused, found.touched) == (7, 0, {("frontend/src/a.ts", 1)})
    assert [name.removeprefix("EqualityOperator ") for _path, _line, name, _shown in found.findings] == [
        "survived every test that covers it",
        "no test covers it",  # every test ran and none reached it: a file no test loads
        "survived every test that covers it",  # module-level code every test loads
        "no test covers it",
        "was not run",
    ]


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        ("Timeout", "Hit limit reached (301/300)"),  # Stryker counted how often it was reached
        ("Timeout", "used 30s of processor time without ending"),  # Terp's own limit
        ("RuntimeError", "An error occurred outside of a test run: boom"),
        # The process ended itself, as it does at its own memory limit, and did so again.
        ("RuntimeError", CRASHED.format("1 (without signal)")),
        ("RuntimeError", CRASHED.format("null (SIGSEGV)")),
        ("RuntimeError", CRASHED.format("1 (without signal)") + " (SIGKILL)"),
    ],
)
def test_a_mutant_that_never_ends_or_crashes_its_tests_is_caught(status: str, reason: str) -> None:
    found = _judged(_report(_mutant("1", status, reason, coveredBy=["t1"])), {"frontend/src/a.ts": {1}})
    assert (found.judged, found.findings, found.unfinished) == (1, [], [])


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        ("Timeout", None),  # Stryker's clock ran out, which it says nothing about
        ("RuntimeError", CRASHED.format("null (SIGKILL)")),  # the system out of memory
    ],
)
def test_a_mutant_the_machine_stopped_has_no_verdict(status: str, reason: str | None) -> None:
    found = _judged(
        _report(_mutant("1", status, reason, coveredBy=["t1"]), _mutant("2", "Killed")), {"frontend/src/a.ts": {1}}
    )
    assert (found.judged, found.findings, found.unfinished) == (2, [], [("frontend/src/a.ts", 1)])


def test_a_mutant_the_type_check_refuses_is_answered_only_where_a_test_covers_it() -> None:
    """Stryker asks the type check before it looks at who covers what: with neither ``coveredBy``
    nor ``static`` no test loads the file, and that stays the finding."""
    refused = "refused by the type check"
    found = _judged(_report(
        _mutant("1", "CompileError", refused, coveredBy=["t1"]), _mutant("2", "CompileError", refused, static=True),
        _mutant("3", "CompileError", refused), _mutant("4", "CompileError", refused, coveredBy=[]),
    ), {"frontend/src/a.ts": {1}})
    assert (found.judged, found.refused) == (2, 2)
    assert [name for _path, _line, name, _shown in found.findings] == ["EqualityOperator no test covers it"] * 2


def test_a_text_left_out_is_never_called_excused_by_a_comment() -> None:
    found = _judged(_report(
        _mutant("1", "Ignored", 'Ignored because of excluded mutation "StringLiteral"'),
        _mutant("2", "Ignored", "the two are one: a counted reason"), _mutant("3", "Ignored"),
    ), {"frontend/src/a.ts": {1}})
    assert (found.judged, found.texts, found.excused) == (0, 1, 2)


def _run(tmp_path: pathlib.Path, stryker: _Stryker, data: dict, lines: int = 1) -> tuple[int, str, dict[str, object]]:
    """The check over ``src/a.ts`` with *data* as Stryker's report of it."""
    root = _project(tmp_path / "app")
    _write(root, {"frontend/src/a.ts": "return a > b;\n" * lines})
    path = tmp_path / "report.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    stryker(path)
    return run_frontend_diff_mutation(root)


def test_a_green_report_says_what_was_not_asked_of_the_tests(tmp_path: pathlib.Path, stryker: _Stryker) -> None:
    code, report, extra = _run(tmp_path, stryker, _report(
        _mutant("1", "Killed"), _mutant("2", "CompileError", static=True), _mutant("3", "CompileError", static=True),
        _mutant("4", "Ignored", 'Ignored because of excluded mutation "StringLiteral"'),
    ))
    assert (code, extra) == (0, {}), report
    assert report.startswith("1 mutant(s) on the lines this change writes in 1 frontend file(s), each detected by a test")
    assert report.endswith("; 2 refused by the type check; 1 text(s) not asked)")


def test_lines_only_the_type_check_answers_are_a_pass_that_says_so(tmp_path: pathlib.Path, stryker: _Stryker) -> None:
    code, report, extra = _run(tmp_path, stryker, _report(_mutant("1", "CompileError", coveredBy=["t1"])))
    assert (code, extra) == (0, {}), report  # answered, so never "not applicable"
    assert "is refused by the type check, so none is left for a test" in report


def test_a_change_of_texts_alone_gives_no_verdict(tmp_path: pathlib.Path, stryker: _Stryker) -> None:
    code, report, extra = _run(tmp_path, stryker, _report(
        _mutant("1", "Ignored", 'Ignored because of excluded mutation "StringLiteral"')
    ))
    assert (code, extra) == (0, {"applicable": False}), report
    assert "1 text(s) not asked" in report and "excused" not in report


def test_a_change_that_ran_out_of_time_is_red_and_says_what_to_do(tmp_path: pathlib.Path, stryker: _Stryker) -> None:
    code, report, extra = _run(tmp_path, stryker, _report(
        _mutant("1", "Killed"), _mutant("2", "Timeout"), _mutant("3", "Timeout"), _mutant("4", "Timeout", line=2), lines=2,
    ), lines=2)
    assert (code, extra) == (1, {}), report
    assert report.startswith(
        "3 of 4 mutant(s) on the frontend lines this change writes ran out of time or memory, so there is no "
        "verdict on them (change base "
    )
    assert "unnoticed" not in report
    assert "nobody knows whether a test notices them:\n  frontend/src/a.ts: 1 (2), 2\nNot finished is" in report
    assert "`terp verify --profile full --only frontend-diff-mutation` again when less is running" in report


def test_every_place_is_listed_at_the_end_however_many_there_are(tmp_path: pathlib.Path, stryker: _Stryker) -> None:
    from terp.cli.verify import _OUTPUT_TAIL_CHARS

    code, report, _extra = _run(tmp_path, stryker, _report(
        *(_mutant(f"{n:02}", "Survived", coveredBy=["t1"], line=n + 1) for n in range(30)),
        _mutant("98", "Survived", coveredBy=["t1"]), _mutant("99", "Timeout", line=3), lines=30,
    ), lines=30)
    assert code == 1
    assert report.startswith(
        "31 of 32 mutant(s) on the frontend lines this change writes went unnoticed by every test, and 1 ran "
        "out of time or memory (change base "
    )
    assert report.count("EqualityOperator survived every test that covers it") == 10
    assert "  ... and 21 more, in the list below\n" in report
    kept = report[-_OUTPUT_TAIL_CHARS:]
    listed = ", ".join(["1 (2)", *(str(n) for n in range(2, 31))])
    assert f"All places no test notices (line, and how many when more than one):\n  frontend/src/a.ts: {listed}\n" in kept
    assert kept.index("All places") < kept.index("Write the test that tells") < kept.index("Ran out of time")
    assert kept.endswith("so that the test fails.")


def test_the_wheel_carries_terp_s_stryker_plugin() -> None:
    """The check names it by its path beside this module's own, wherever the wheel is installed."""
    import tomllib

    package = pathlib.Path(__file__).resolve().parents[2] / "packages/backend/cli"
    plugin = package / "src/terp/cli/terp_stryker.mjs"
    assert plugin.is_file(), "the plugin is not in the command line tool's own directory"
    wheel = tomllib.loads((package / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["hatch"]["build"]["targets"]["wheel"]
    # The build takes the whole directory, less what Git ignores.
    assert (wheel["only-include"], wheel.get("exclude")) == (["src/terp/cli"], None)
    assert subprocess.run(["git", "check-ignore", "-q", str(plugin)], cwd=package, check=False).returncode == 1


def test_terp_verify_runs_it_in_the_full_profile(tmp_path: pathlib.Path) -> None:
    from terp.cli.verify import PROFILES
    from terp.cli.verify_checks import FRONTEND_DIFF_MUTATION, run_named_check

    assert FRONTEND_DIFF_MUTATION in PROFILES["full"] and FRONTEND_DIFF_MUTATION in PROFILES["release"]
    assert FRONTEND_DIFF_MUTATION not in PROFILES["quick"]
    code, report, _extra = run_named_check(FRONTEND_DIFF_MUTATION, tmp_path, "full", "note: ")
    assert (code, report) == (0, "no frontend/ - frontend-diff-mutation not applicable")
