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
print("stryker stand-in ran")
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

    def __call__(self, report: str | pathlib.Path | None = None, *, exit_code: int = 0) -> None:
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
    assert seen["config"]["mutate"] == ["src/modules/pricing/limits.ts:1-3"]
    assert seen["config"]["testRunner"] == "vitest"
    assert seen["config"]["plugins"] == ["@stryker-mutator/vitest-runner"]
    assert seen["config"]["reporters"] == ["json"]
    assert not seen["config"]["jsonReporter"]["fileName"].startswith(str(root))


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
        "frontend/src/modules/pricing/limits.test.ts": "export const notJudged = 1;\n",
        "frontend/src/types.d.ts": "declare const x: number;\n",
    })
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "edit")
    stryker("unnoticed")
    code, report, _extra = run_frontend_diff_mutation(root)
    # One range per run of written lines, a glob character matched by `?`, tests and
    # declarations never asked about.
    assert stryker.seen()["config"]["mutate"] == [
        "src/modules/pricing/?id?.tsx:1-4",
        "src/modules/pricing/limits.ts:3-3",
        "src/modules/pricing/limits.ts:9-9",
    ]
    # The report's mutants on other lines of limits.ts are not this change's to answer for.
    assert code == 1
    assert report.startswith("1 of 1 mutant(s)")
    assert f"{LIMITS}:9: MethodExpression no test covers it" in report
    assert "3 changed line(s) carry no mutant" in report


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
    assert report.startswith("note: not applicable: this change writes no line of code under frontend/src")
    assert not stryker.ran()
    _write(root, {"frontend/src/notes.ts": "// only a comment\n\n/* and a block */\n"})
    code, report, extra = run_frontend_diff_mutation(root)
    assert (code, extra) == (0, {"applicable": False})
    assert not stryker.ran()
    _write(root, {LIMITS: _source("killed")})
    empty = tmp_path / "empty.json"
    empty.write_text('{"schemaVersion": "1.0", "files": {}}', encoding="utf-8")  # as Stryker writes it
    stryker(empty)
    code, report, extra = run_frontend_diff_mutation(root)
    assert (code, extra) == (0, {"applicable": False}), report
    assert report.startswith("note: not applicable: no mutant Stryker makes lies within the 3 changed line(s)")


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
    # A configuration of the app's own.
    stryker("killed")
    _write(root, {"frontend/stryker.config.mjs": "export default {};\n"})
    refused("frontend/stryker.config.mjs configures Stryker, and Terp writes the one configuration")
    (root / "frontend/stryker.config.mjs").unlink()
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
    judged, excused, touched, findings = judge(data, {LIMITS: {1, 2, 3, 4, 5, 6, 8, 9, 10}})
    assert (judged, excused) == (9, 0)
    assert (LIMITS, 7) not in touched and (LIMITS, 9) in touched
    statuses = [name for _path, _line, name, _shown in findings]
    assert statuses == [
        "EqualityOperator survived every test that covers it",
        "BlockStatement no test covers it",
        "BlockStatement was Unheard",
        "MethodExpression no test covers it",
    ]
    # A mutant spanning a line the change did not write is not this change's.
    judged, _excused, _touched, findings = judge(data, {LIMITS: {2, 9}})
    assert judged == 5 and len(findings) == 2


@pytest.mark.parametrize(
    ("path", "judged"),
    [
        ("frontend/src/modules/a/List.tsx", True),
        ("frontend/src/lib/format.ts", True),
        ("frontend/src/lib/legacy.mjs", True),
        ("frontend/src/modules/a/List.test.tsx", False),
        ("frontend/src/lib/format.spec.ts", False),
        ("frontend/src/lib/__tests__/format.ts", False),
        ("frontend/src/routes.gen.d.ts", False),
        ("frontend/src/house-style.css", False),
        ("frontend/vite.config.ts", False),
    ],
)
def test_the_frontend_source_judged_is_the_app_s_own(path: str, judged: bool) -> None:
    assert _in_scope(path, ["frontend/src"]) is judged


@pytest.mark.parametrize(
    ("line", "comment"),
    [("// a note", True), ("/* a block", True), ("*/", True), (" * a doc line", True), ("*", True),
     ("*gen() {", False), ("return a * b;", False), ("x = 1; // trailing", False)],
)
def test_a_comment_only_line_carries_no_mutant(line: str, comment: bool) -> None:
    assert _comment(line) is comment


def test_terp_verify_runs_it_in_the_full_profile(tmp_path: pathlib.Path) -> None:
    from terp.cli.verify import PROFILES
    from terp.cli.verify_checks import FRONTEND_DIFF_MUTATION, run_named_check

    assert FRONTEND_DIFF_MUTATION in PROFILES["full"] and FRONTEND_DIFF_MUTATION in PROFILES["release"]
    assert FRONTEND_DIFF_MUTATION not in PROFILES["quick"]
    code, report, _extra = run_named_check(FRONTEND_DIFF_MUTATION, tmp_path, "full", "note: ")
    assert (code, report) == (0, "no frontend/ - frontend-diff-mutation not applicable")
