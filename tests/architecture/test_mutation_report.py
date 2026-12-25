"""The question of the weekly mutation run, its table and its one issue: ``tools/mutation_report.py``
and ``.github/workflows/mutation.yml`` (ADR 0274)."""

from __future__ import annotations

import datetime
import importlib.util
import json
import pathlib
import runpy
import subprocess
import sys
import types

import pytest
import yaml

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "mutation.yml"
_TOOL = _REPO_ROOT / "tools" / "mutation_report.py"
sys.path.insert(0, str(_REPO_ROOT / "tools"))

PACKAGES = ["core", "capabilities", "migrations", "arch", "cli"]
A, B = "packages/backend/core/src/terp/core/a.py", "packages/backend/cli/src/terp/cli/b.py"


def _report() -> types.ModuleType:
    assert importlib.util.find_spec("mutation_report") is not None, "tools/mutation_report.py is missing"
    import mutation_report

    return mutation_report


def _place(path: str = A, line: int = 12, *, function: str = "f", package: str = "core", why: str = "no test runs it") -> dict:
    return {"package": package, "path": path, "line": line, "function": function, "change": "- a < b\n+ a <= b", "why": why}


class _GitHub:
    """A stand-in for ``gh``: it answers from what it was given and keeps what it was asked."""

    def __init__(self, *, runs: list[dict] | None = None, left: dict | None = None, issues: list[dict] | None = None) -> None:
        self.runs, self.left, self.issues = runs or [], left, issues or []
        self.calls: list[list[str]] = []
        self.bodies: list[str] = []

    def __call__(self, argv, **options):
        self.calls.append(argv)
        said = ""
        if argv[:2] == ["git", "rev-list"]:
            said = "seven-days-ago\n"
        elif argv[1:3] == ["run", "list"]:
            said = json.dumps(self.runs)
        elif argv[1:3] == ["run", "download"]:
            into = pathlib.Path(argv[argv.index("--dir") + 1])
            (into / "open.json").write_text(json.dumps(self.left), encoding="utf-8")
        elif "--method" in argv:
            (body,) = [value.removeprefix("body=@") for value in argv if value.startswith("body=@")]
            self.bodies.append(pathlib.Path(body).read_text(encoding="utf-8"))
        else:
            said = json.dumps(self.issues)
        return subprocess.CompletedProcess(argv, 0, stdout=said)

    def written(self) -> list[tuple[str, str]]:
        """Each write: the method, and the state it sets or the title it gives."""
        return [(argv[3], argv[-1] if argv[3] == "PATCH" else argv[6]) for argv in self.calls if "--method" in argv]


# --- the question ----------------------------------------------------------------------------


def test_the_run_asks_from_the_last_scheduled_run_that_answered_everything(tmp_path: pathlib.Path) -> None:
    report = _report()
    left = {"open": [_place(line=1)], "noVerdict": [_place(line=2)]}
    hub = _GitHub(runs=[{"databaseId": 77, "headSha": "abc"}], left=left)
    asked = report.since(tmp_path, run=hub, today=datetime.date(2026, 12, 26))
    assert asked == {"since": "abc", "places": [_place(line=1), _place(line=2)]}
    listed, download = hub.calls
    for option in ("--workflow mutation.yml", "--branch main", "--event schedule", "--status success", "--limit 1",
                   "--created >=2026-09-28"):
        assert option in " ".join(listed)
    assert download[:4] == ["gh", "run", "download", "77"] and "mutation-open" in download


def test_the_first_run_asks_about_seven_days(tmp_path: pathlib.Path) -> None:
    """So does one after 90 days without an answer: GitHub has removed the list of open places."""
    hub = _GitHub()
    assert _report().since(tmp_path, run=hub) == {"since": "seven-days-ago", "places": []}
    assert hub.calls[-1] == ["git", "rev-list", "-1", "--first-parent", "--before=7 days ago", "HEAD"]


# --- what came of it -------------------------------------------------------------------------


def _parts(results: pathlib.Path, **parts: dict) -> pathlib.Path:
    """The results of every package, and the question, with one place that was open before."""
    report = _report()
    results.mkdir(parents=True, exist_ok=True)
    for package in PACKAGES:
        found = {**report.nothing(package), "lines": 20, "asked": 9, "caught": 9, "tests": 500, **parts.get(package, {})}
        (results / f"{package}.json").write_text(json.dumps(found), encoding="utf-8")
    question = results / "question.json"
    question.write_text(json.dumps({"since": "abc", "places": [_place(line=3), _place(B, 4, package="cli")]}), encoding="utf-8")
    return question


@pytest.fixture(autouse=True)
def _a_run(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in {"SERVER_URL": "https://github.example", "REPOSITORY": "o/r", "RUN_ID": "5"}.items():
        monkeypatch.setenv(f"GITHUB_{name}", value)


def test_what_no_test_notices_is_no_failure_and_stands_in_the_table(tmp_path: pathlib.Path) -> None:
    question = _parts(
        tmp_path,
        core={"asked": 12, "notAsked": 4, "open": [_place(), _place(line=40)], "noVerdict": [_place(line=50, why="ran out of time")]},
        arch={"lines": 1, "asked": 0, "caught": 0, "tests": 0},
        cli={"setAside": [{"test": "tests/test_a.py::test_b", "message": "AssertionError: `x`"}]},
    )
    code, text = _report().tell(tmp_path, PACKAGES, question, issue=False)
    assert code == 0 and "red" not in text
    assert "| core | 20 | 12 | 4 | 9 | 2 | 1 | 0 of 500 |" in text
    assert "| cli | 20 | 9 | 0 | 9 | 0 | 0 | 1 of 500 |" in text
    assert "arch: nothing to ask, in 1 new line of code." in text
    assert f"- {A}:40 f, no test runs it: `- a < b` `+ a <= b`" in text
    assert text.index("### No verdict") < text.index(f"- {A}:50 f, ran out of time: ")
    assert "- tests/test_a.py::test_b: `AssertionError: 'x'`" in text
    assert json.loads((tmp_path / "open.json").read_text()) == {
        "open": [_place(), _place(line=40)], "noVerdict": [_place(line=50, why="ran out of time")],
    }


def test_a_package_that_could_not_answer_is_red_with_the_reason_first(tmp_path: pathlib.Path) -> None:
    question = _parts(tmp_path, core={"problem": "the reason", "open": [_place(line=99)]}, arch={"open": [_place(line=7)]})
    (tmp_path / "migrations.json").unlink()
    code, text = _report().tell(tmp_path, PACKAGES, question, issue=False)
    assert code == 1
    assert text.splitlines()[:2] == [
        "red: core could not answer: the reason",
        "red: migrations could not answer: it left no results, so its job did not finish",
    ]
    # It keeps the places it had: nothing says that a test notices them now.
    left = json.loads((tmp_path / "open.json").read_text())
    assert left == {"open": [_place(line=7)], "noVerdict": [_place(line=3, why="not asked again this time")]}


def _issue(number: int, *, login: str = "github-actions[bot]", body: str | None = None, **more) -> dict:
    return {"number": number, "user": {"login": login}, "body": body, **more}


def test_the_first_places_make_the_issue(tmp_path: pathlib.Path) -> None:
    hub = _GitHub()
    question = _parts(tmp_path, core={"open": [_place()]})
    assert _report().tell(tmp_path, PACKAGES, question, issue=True, run=hub)[0] == 0
    assert hub.written() == [("POST", f"title={_report().TITLE}")]
    assert "https://github.example/o/r/actions/runs/5" in hub.bodies[0]


def test_the_issue_is_brought_up_to_date_and_one_a_person_wrote_is_left_alone(tmp_path: pathlib.Path) -> None:
    report = _report()
    ours = _issue(8, body=f"{report.MARKER}\nold")
    others = [
        _issue(11, login="a-person", body=f"{report.MARKER}\ncopied", title=report.TITLE),
        _issue(12, body="another workflow's", title=report.TITLE), _issue(13),
        _issue(14, body=report.MARKER, pull_request={}),
    ]
    hub = _GitHub(issues=[*others, ours])
    question = _parts(tmp_path, core={"open": [_place()]})
    report.tell(tmp_path, PACKAGES, question, issue=True, run=hub)
    assert hub.written() == [("PATCH", "state=open")], "a closed one is opened again"
    assert hub.calls[-1][4] == "repos/{owner}/{repo}/issues/8"
    assert "creator=github-actions[bot]" in hub.calls[0][2] and "state=all" in hub.calls[0][2]


@pytest.mark.parametrize("known", [True, False], ids=["an issue", "no issue"])
def test_the_issue_is_closed_when_nothing_is_left(tmp_path: pathlib.Path, known: bool) -> None:
    report = _report()
    hub = _GitHub(issues=[_issue(8, body=report.MARKER)] if known else [])
    assert report.tell(tmp_path, PACKAGES, _parts(tmp_path), issue=True, run=hub)[0] == 0
    assert hub.written() == ([("PATCH", "state=closed")] if known else [])


def test_without_the_question_nothing_is_said_about_what_is_open(tmp_path: pathlib.Path) -> None:
    hub = _GitHub()
    (tmp_path / "found").mkdir()
    code, text = _report().tell(tmp_path / "found", PACKAGES, tmp_path / "absent.json", issue=True, run=hub)
    assert code == 1 and text.count("red: ") == 5 and hub.calls == []


def test_the_issue_names_lines_and_the_functions_with_the_most(tmp_path: pathlib.Path) -> None:
    report = _report()
    places = [_place(line=12), _place(line=40), _place(line=40), _place(line=9, function="C.g"), _place(B, 1, function="h")]
    body = report.issue_body({"open": places, "noVerdict": [_place(B, 70, why="ran out of time")]}, "https://run")
    assert body.startswith(report.MARKER + "\n")
    assert f"1. `f` in `{A}`: 3" in body and f"- `{A}`: 9, 12, 40 (2)\n" in body
    assert body.index("### No answer yet") < body.index(f"- `{B}`: 70")
    assert "a <= b" not in body, "what a change is stands in the run the issue links to"
    # Every place is counted, however many there are, and the body stays below GitHub's limit.
    many = [_place(f"packages/backend/core/src/terp/core/{n:04}.py", 1, function=f"f{n}") for n in range(2000)]
    body = report.issue_body({"open": many, "noVerdict": []}, "https://run")
    listed = body.partition("### Every place")[2]
    left_out = int(listed.rstrip().splitlines()[-1].split()[0])
    assert len(body) <= report.ISSUE_LIMIT and listed.count("- `") + left_out == 2000
    assert body.partition("### Every place")[0].count("\n1. ") == 10


def test_the_list_says_which_code_it_can_be_wrong_about() -> None:
    """mutmut learns which test runs a function inside pytest's own process only."""
    report = _report()
    limit = "starts as a program of its own"
    with_one = [{**report.nothing("core"), "asked": 1, "open": [_place()]}]
    assert limit in "\n".join(report.said(with_one)), "the summary of the run does not say it"
    assert limit in report.issue_body({"open": [_place()], "noVerdict": []}, "https://run"), "the issue does not say it"
    assert limit not in "\n".join(report.said([{**report.nothing("core"), "asked": 1, "caught": 1}]))


# --- the command line ------------------------------------------------------------------------


def test_the_commands_need_nothing_but_python(tmp_path: pathlib.Path) -> None:
    """The job that may write the issue installs no package, so none can run in it."""
    question = _parts(tmp_path, core={"open": [_place()], "problem": "the reason"})
    done = subprocess.run(
        [sys.executable, "-S", "-E", str(_TOOL), "tell", "--question", str(question), "--results", str(tmp_path),
         "--packages", '["core", "arch"]'],
        capture_output=True, text=True, check=False, env={"GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md")},
    )
    assert done.returncode == 1 and done.stdout.startswith("red: core could not answer: the reason\n"), done.stderr
    assert (tmp_path / "summary.md").read_text(encoding="utf-8") == done.stdout.removesuffix("\n")


def test_the_command_writes_the_question(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _report()
    hub = _GitHub(runs=[{"databaseId": 1, "headSha": "abc"}], left={"open": [_place()], "noVerdict": []})
    monkeypatch.setattr(subprocess, "run", hub)
    monkeypatch.setattr(sys, "argv", ["mutation_report.py", "since", "--question", str(tmp_path / "new/question.json")])
    with pytest.raises(SystemExit) as exited:
        runpy.run_path(str(_TOOL), run_name="__main__")
    assert exited.value.code == 0
    assert json.loads((tmp_path / "new/question.json").read_text()) == {"since": "abc", "places": [_place()]}
    assert capsys.readouterr().out == "asks what main gained since abc, and about 1 open place\n"


def test_the_outcome_is_printed_and_added_to_the_summary_of_the_job(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    question, summary = _parts(tmp_path / "found"), tmp_path / "summary.md"
    summary.write_text("before\n", encoding="utf-8")
    command = ["tell", "--question", str(question), "--results", str(tmp_path / "found"), "--packages", json.dumps(PACKAGES)]
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert _report().main(command) == 0
    said = capsys.readouterr().out
    assert "| core | 20 |" in said and summary.read_text(encoding="utf-8") == "before\n" + said.removesuffix("\n")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY")
    assert _report().main(command) == 0


# --- the workflow ----------------------------------------------------------------------------


def _step(job: dict, name: str) -> dict:
    (step,) = [step for step in job["steps"] if step.get("name") == name]
    return step


def test_the_workflow_asks_every_package_and_only_a_schedule_writes_the_issue() -> None:
    import framework_mutation as tool

    workflow = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
    jobs = workflow["jobs"]
    assert list(jobs) == ["question", "ask", "tell"]
    assert workflow[True]["schedule"]
    choices = workflow[True]["workflow_dispatch"]["inputs"]["package"]["options"]
    assert choices == ["all", *tool.PACKAGES] == ["all", *PACKAGES]
    assert json.loads(workflow["env"]["PACKAGES"].rpartition("|| '")[2].removesuffix("' }}")) == PACKAGES
    assert jobs["ask"]["strategy"]["matrix"] == {"package": "${{ fromJSON(needs.question.outputs.packages) }}"}
    assert jobs["ask"]["strategy"]["fail-fast"] is False, "one package without an answer keeps none of the others from theirs"
    told = _step(jobs["tell"], "Add them up")
    assert told["env"]["ISSUE"] == "${{ github.event_name == 'schedule' && '--issue' || '' }}"
    assert jobs["tell"]["needs"] == ["question", "ask"] and jobs["tell"]["if"] == "${{ !cancelled() }}"


def test_one_job_may_write_issues_and_it_installs_nothing() -> None:
    workflow = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
    assert workflow["permissions"] == {"contents": "read"}
    asks = {name: job.get("permissions") for name, job in workflow["jobs"].items()}
    assert asks == {
        "question": {"contents": "read", "actions": "read"},
        "ask": None,
        "tell": {"contents": "read", "actions": "read", "issues": "write"},
    }
    for name in ("question", "tell"):
        commands = " ".join(step.get("run", "") for step in workflow["jobs"][name]["steps"])
        used = [step["uses"].partition("@")[0] for step in workflow["jobs"][name]["steps"] if "uses" in step]
        assert "python3 tools/mutation_report.py" in commands and "uv " not in commands
        assert set(used) <= {"actions/checkout", "actions/upload-artifact", "actions/download-artifact"}


def test_the_workflow_keeps_what_was_found_and_knows_the_history() -> None:
    workflow = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
    uploads = {}
    for name, job in workflow["jobs"].items():
        (checkout,) = [step for step in job["steps"] if step.get("uses", "").startswith("actions/checkout@")]
        assert checkout["with"].get("fetch-depth") == 0, f"{name} knows no other commit"
        for step in job["steps"]:
            if step.get("uses", "").startswith("actions/upload-artifact@"):
                uploads[step["with"]["name"]] = step["with"]
    assert set(uploads) == {"mutation-question", "mutation-results-${{ matrix.package }}", "mutation-open"}
    for kept in uploads.values():
        # The upload leaves a hidden folder out, and a missing file is only an error when it is told so.
        assert not any(part.startswith(".") for part in kept["path"].split("/"))
        assert kept["if-no-files-found"] == "error"
    assert uploads["mutation-open"]["retention-days"] == _report().KEPT_DAYS


@pytest.mark.parametrize(
    ("name", "place"), [("Ask what main gained", 1), ("Ask the whole package", 0)], ids=["weekly", "whole"]
)
def test_the_tool_stops_before_its_step_and_the_step_before_its_job(name: str, place: int) -> None:
    import framework_mutation as tool

    ask = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))["jobs"].get("ask", {})
    assert "services" in ask, "without a PostgreSQL server the tests that need one skip"
    step = _step(ask, name)
    minutes = int(step["run"].partition("--minutes ")[2].split()[0])
    # `${{ inputs.whole && <whole> || <weekly> }}`
    limits = [int(word) for word in ask["timeout-minutes"].split() if word.isdigit()]
    assert minutes + tool.GRACE_MINUTES < step["timeout-minutes"] < limits[place]
