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

PYTHON = ["core", "capabilities", "migrations", "arch", "cli"]
FRONTEND = ["contract", "eslint-boundaries", "react-core"]
PACKAGES = [*PYTHON, *FRONTEND]
A, B = "packages/backend/core/src/terp/core/a.py", "packages/backend/cli/src/terp/cli/b.py"


def _report() -> types.ModuleType:
    assert importlib.util.find_spec("mutation_report") is not None, "tools/mutation_report.py is missing"
    import mutation_report

    return mutation_report


def _place(path: str = A, line: int = 12, *, function: str = "f", package: str = "core", why: str = "no test runs it", **more) -> dict:
    return {"package": package, "path": path, "line": line, "function": function, "change": "- a < b\n+ a <= b", "why": why, **more}


class _GitHub:
    """A stand-in for ``gh`` and ``git``: it answers from what it was given and keeps what it was asked.

    *runs* are the scheduled runs that ended, the newest first: its number, whether it was green,
    and what it left open (``None`` for a run that kept no list).
    """

    def __init__(self, *, runs: list[tuple[int, bool, dict | None]] | None = None, issues: list[dict] | None = None) -> None:
        self.runs, self.issues = runs or [], issues or []
        self.head = "today"
        self.expired: set[int] = set()
        self.calls: list[list[str]] = []
        self.bodies: list[str] = []

    def __call__(self, argv, **options):
        self.calls.append(argv)
        said = ""
        if argv[:2] == ["git", "rev-list"]:
            said = "seven-days-ago\n"
        elif argv == ["git", "rev-parse", "HEAD"]:
            said = f"{self.head}\n"
        elif argv[1:3] == ["run", "list"]:
            wanted = {"completed": (True, False), "success": (True,)}[argv[argv.index("--status") + 1]]
            said = json.dumps([
                {"databaseId": number, "headSha": f"head-of-{number}"} for number, green, _left in self.runs if green in wanted
            ])
        elif argv[1:3] == ["run", "download"]:
            into = pathlib.Path(argv[argv.index("--dir") + 1])
            (left,) = [left for number, _green, left in self.runs if str(number) == argv[3]]
            (into / "open.json").write_text(json.dumps(left), encoding="utf-8")
        elif "/artifacts?name=" in argv[2]:
            asked = int(argv[2].partition("/actions/runs/")[2].partition("/")[0])
            (left,) = [left for number, _green, left in self.runs if number == asked]
            kept = [] if left is None else [{"name": "mutation-open", "expired": asked in self.expired}]
            said = json.dumps({"total_count": len(kept), "artifacts": kept})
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


def test_the_run_goes_on_from_what_the_newest_scheduled_run_left(tmp_path: pathlib.Path) -> None:
    """Whether that one was red or green: what it left says from which commit to ask."""
    left = {"since": "abc", "open": [_place(line=1)], "noVerdict": [_place(line=2)]}
    older = {"since": "older", "open": [], "noVerdict": []}
    # The newest one kept no list, as one that ended before its last job, and one's list is gone.
    hub = _GitHub(runs=[(80, False, None), (79, True, older), (77, False, left), (70, True, older)])
    hub.expired = {79}
    asked = _report().since(tmp_path, run=hub, today=datetime.date(2026, 12, 26))
    assert asked == {"since": "abc", "head": "today", "places": [_place(line=1), _place(line=2)]}
    (listed,) = [" ".join(argv) for argv in hub.calls if argv[1:3] == ["run", "list"]]
    for option in ("--workflow mutation.yml", "--branch main", "--event schedule", "--status completed",
                   "--created >=2026-09-28"):
        assert option in listed
    (download,) = [argv for argv in hub.calls if argv[1:3] == ["run", "download"]]
    assert download[3] == "77" and "mutation-open" in download


def test_the_first_run_asks_about_seven_days(tmp_path: pathlib.Path) -> None:
    """So does one after 90 days without a list of open places: GitHub has removed the last one."""
    hub = _GitHub(runs=[(3, False, None)])
    assert _report().since(tmp_path, run=hub) == {"since": "seven-days-ago", "head": "today", "places": []}
    assert ["git", "rev-list", "-1", "--first-parent", "--before=7 days ago", "HEAD"] in hub.calls


# --- what came of it -------------------------------------------------------------------------


def _parts(results: pathlib.Path, **parts: dict) -> pathlib.Path:
    """The results of every package, and the question, with one place that was open before."""
    report = _report()
    results.mkdir(parents=True, exist_ok=True)
    for package in PACKAGES:
        found = {**report.nothing(package), "lines": 20, "asked": 9, "caught": 9, "tests": 500, **parts.get(package, {})}
        (results / f"{package}.json").write_text(json.dumps(found), encoding="utf-8")
    question = results / "question.json"
    places = [_place(line=3, commit="abc"), _place(B, 4, package="cli", commit="abc")]
    question.write_text(json.dumps({"since": "abc", "head": "today", "places": places}), encoding="utf-8")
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
    # The next run asks from this commit, and each place says of which commit its line is.
    assert json.loads((tmp_path / "open.json").read_text()) == {
        "since": "today",
        "open": [_place(commit="today"), _place(line=40, commit="today")],
        "noVerdict": [_place(line=50, why="ran out of time", commit="today")],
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
    assert left == {
        "since": "abc",
        "open": [_place(line=7, commit="today")],
        "noVerdict": [_place(line=3, why="not asked again this time", commit="abc")],
    }


def test_a_red_week_after_a_red_week_loses_nothing(tmp_path: pathlib.Path) -> None:
    """The lines a week did not answer are asked again, and what it found stays in the issue."""
    report = _report()
    hub = _GitHub()

    def week(number: int, **parts: dict) -> dict:
        """One scheduled run as the workflow makes it; what it asked."""
        where, hub.head = tmp_path / f"week-{number}", f"commit-{number}"
        where.mkdir()
        asked = report.since(where, run=hub)
        (where / "question.json").write_text(json.dumps(asked), encoding="utf-8")
        for package in PACKAGES:
            (where / f"{package}.json").write_text(json.dumps({**report.nothing(package), **parts.get(package, {})}), encoding="utf-8")
        code, _text = report.tell(where, PACKAGES, where / "question.json", issue=True, run=hub)
        assert code == int(any("problem" in part for part in parts.values()))
        hub.runs.insert(0, (number, code == 0, json.loads((where / "open.json").read_text(encoding="utf-8"))))
        hub.issues = [_issue(1, body=hub.bodies[-1])]
        return asked

    found, late = _place(B, 7, package="cli"), {"problem": "out of time"}
    assert week(1, cli={"open": [found]}, core=late)["since"] == "seven-days-ago"
    second = week(2, cli=late, core=late)
    assert second.get("since") == "seven-days-ago", "core did not answer about these lines"
    assert second["places"] == [{**found, "commit": "commit-1"}]
    assert hub.written()[-1] == ("PATCH", "state=open") and f"- `{B}`: 7" in hub.bodies[-1]
    third = week(3)
    assert third["since"] == "seven-days-ago"
    assert [(place["line"], place["commit"]) for place in third["places"]] == [(7, "commit-1")]
    assert hub.written()[-1] == ("PATCH", "state=closed"), "every package answered, and a test notices it now"
    assert week(4) == {"since": "commit-3", "head": "commit-4", "places": []}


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
    assert code == 1 and text.count("red: ") == len(PACKAGES) and hub.calls == []
    assert not (tmp_path / "found/open.json").exists(), "the next run would go on from an empty list"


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
    # A weak test inside that process does not make it right: the strong one was still not asked.
    limit = "as one that no test runs or as one that survived, although a test does notice the change"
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
    hub = _GitHub(runs=[(1, True, {"since": "abc", "open": [_place()], "noVerdict": []})])
    monkeypatch.setattr(subprocess, "run", hub)
    monkeypatch.setattr(sys, "argv", ["mutation_report.py", "since", "--question", str(tmp_path / "new/question.json")])
    with pytest.raises(SystemExit) as exited:
        runpy.run_path(str(_TOOL), run_name="__main__")
    assert exited.value.code == 0
    assert json.loads((tmp_path / "new/question.json").read_text()) == {"since": "abc", "head": "today", "places": [_place()]}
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
    assert set(workflow[True]) == {"schedule", "workflow_dispatch"}, "no pull request and no push starts it"
    assert workflow[True]["schedule"]
    choices = workflow[True]["workflow_dispatch"]["inputs"]["package"]["options"]
    assert choices == ["all", *tool.PACKAGES, *getattr(tool, "FRONTEND", ())] == ["all", *PACKAGES]
    assert json.loads(workflow["env"]["PACKAGES"].rpartition("|| '")[2].removesuffix("' }}")) == PACKAGES
    assert jobs["ask"]["strategy"]["matrix"] == {"package": "${{ fromJSON(needs.question.outputs.packages) }}"}
    assert jobs["ask"]["strategy"]["fail-fast"] is False, "one package without an answer keeps none of the others from theirs"
    told = _step(jobs["tell"], "Add them up")
    assert told["env"]["ISSUE"] == "${{ github.event_name == 'schedule' && '--issue' || '' }}"
    assert jobs["tell"]["needs"] == ["question", "ask"] and jobs["tell"]["if"] == "${{ !cancelled() }}"


def test_only_a_front_end_package_installs_node_and_stryker() -> None:
    """In the job that may read the repository and nothing more, and no other row waits for it."""
    workflow = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
    ask = workflow["jobs"]["ask"]
    assert json.loads(workflow["env"].get("FRONTEND", "[]")) == FRONTEND
    for_them = [step for step in ask["steps"] if step.get("if") == "${{ contains(fromJSON(env.FRONTEND), matrix.package) }}"]
    commands = [step.get("run") or step["uses"].partition("@")[0] for step in for_them]
    assert commands == ["actions/setup-node", "npm ci", "uv run python tools/frontend_mutation.py"]
    names = [step.get("name") for step in ask["steps"]]
    assert names.index(for_them[-1]["name"]) < names.index("Ask what main gained"), "before anything is asked"
    others = " ".join(step.get("run", "") for step in ask["steps"] if step not in for_them)
    assert "npm" not in others and "secrets." not in _WORKFLOW.read_text(encoding="utf-8")
    assert ask.get("permissions") is None and workflow["permissions"] == {"contents": "read"}
    (checkout,) = [step for step in ask["steps"] if step.get("uses", "").startswith("actions/checkout@")]
    assert checkout["with"]["persist-credentials"] is False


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
        assert "python3 tools/mutation_report.py" in commands and "uv " not in commands and "npm" not in commands
        assert set(used) <= {"actions/checkout", "actions/upload-artifact", "actions/download-artifact"}


def test_the_workflow_keeps_what_was_found_and_knows_the_history() -> None:
    workflow = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
    uploads, conditions = {}, {}
    for name, job in workflow["jobs"].items():
        (checkout,) = [step for step in job["steps"] if step.get("uses", "").startswith("actions/checkout@")]
        assert checkout["with"].get("fetch-depth") == 0, f"{name} knows no other commit"
        for step in job["steps"]:
            if step.get("uses", "").startswith("actions/upload-artifact@"):
                uploads[step["with"]["name"]] = step["with"]
                conditions[step["with"]["name"]] = step.get("if")
    assert set(uploads) == {"mutation-question", "mutation-results-${{ matrix.package }}", "mutation-open"}
    for kept in uploads.values():
        # The upload leaves a hidden folder out, and a missing file is only an error when it is told so.
        assert not any(part.startswith(".") for part in kept["path"].split("/"))
        assert kept["if-no-files-found"] == "error"
    # A package without an answer is red, and what it found and its reason are kept all the same.
    assert conditions.pop("mutation-question") is None and set(conditions.values()) == {"${{ !cancelled() }}"}
    assert uploads["mutation-open"]["retention-days"] == _report().KEPT_DAYS


def test_the_suite_has_the_postgresql_server_its_tests_ask_for() -> None:
    """Without the address, every test that needs a server skips and judges nothing."""
    ask = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))["jobs"]["ask"]
    password, ports = ask["services"]["postgres"]["env"]["POSTGRES_PASSWORD"], ask["services"]["postgres"]["ports"]
    assert ports == ["5432:5432"]
    assert ask["env"].get("TERP_TEST_POSTGRES_URL") == f"postgresql+psycopg://postgres:{password}@localhost:5432/postgres"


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


def test_the_most_that_is_asked_fits_in_the_time_a_week_has() -> None:
    """On GitHub, in the first run over a full week (December 2026), the slowest package asked its
    613 mutants in 49 minutes, beside 13 for the two runs of the whole suite. The slowest front-end
    package took 912 seconds for 594 lines on two processors; it gets twice that here."""
    import framework_mutation as tool
    import frontend_mutation as frontend

    ask = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))["jobs"]["ask"]
    minutes = int(_step(ask, "Ask what main gained")["run"].partition("--minutes ")[2].split()[0])
    assert 13 + tool.CAP * 49 / 613 < minutes
    first_run = 20  # Stryker's own limit for the unchanged suite, held with its configuration
    assert first_run + frontend.CAP * 2 * 912 / 594 / 60 < minutes


def test_the_texts_name_the_limits_that_hold() -> None:
    import framework_mutation as tool
    import frontend_mutation as frontend

    workflow = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
    minutes = _step(workflow["jobs"]["ask"], "Ask what main gained")["run"].partition("--minutes ")[2].split()[0]
    (record,) = (_REPO_ROOT / "docs/decisions").glob("0274-*.md")
    text = " ".join(record.read_text(encoding="utf-8").split())
    assert f"at most {tool.CAP:,} mutants" in text
    assert f"The limit is {frontend.CAP:,} lines" in text
    assert f"a row is stopped after {minutes} minutes" in text
