"""What the weekly mutation run asks, and what came of it: one table and one issue (ADR 0274).

``.github/workflows/mutation.yml`` runs two commands of this file, before and after
``tools/framework_mutation.py`` asks each package:

- ``since`` writes the question: the commit to ask from and the places left open, as the newest
  scheduled run left them in its ``open.json``, red or green. Without such a file from the last 90
  days it is the commit main was on seven days ago, and no place.
- ``tell`` adds the packages up. It is red when one of them could not answer, with the reason in
  its first line. It writes the ``open.json`` the next run goes on from: that one asks from today's
  commit when every package answered, and else from the commit this run asked from. For a scheduled
  run it also brings the one GitHub issue up to date that lists every place no test notices, and
  closes it when there is none.

It needs nothing but Python: the job that may write the issue installs no package.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import pathlib
import subprocess
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable

#: How long the workflow keeps a run's artifacts, so how old a list of open places can be.
KEPT_DAYS = 90
#: What the first run asks about, and one after 90 days without a list of open places.
FIRST_DAYS = 7
OPEN, KEPT_AS = "open.json", "mutation-open"

MARKER = "<!-- terp: the weekly mutation run -->"
AUTHOR = "github-actions[bot]"
TITLE = "Changes to the framework's code that no test notices"
#: GitHub takes 65,536 characters in an issue and a megabyte in a job's summary.
ISSUE_LIMIT, SUMMARY_LIMIT = 60_000, 900_000

#: What the list can be wrong about: mutmut learns which test runs a function in pytest's process,
#: and Stryker makes its change in vitest's.
NOT_FOLLOWED = (
    "A test that starts code as a program of its own is not asked about that code: mutmut and Stryker see only what "
    "runs inside the test's own process. So a line can stand here as one that no test runs or as one that survived, although a test "
    "does notice the change. Look for such a test first."
)

#: How the tool starts a process: ``subprocess.run``, or a stand-in a test passes.
Runner = Callable[..., subprocess.CompletedProcess]


def nothing(package: str, problem: str | None = None) -> dict:
    """What a package's results hold before anything is asked, and when it gave none.

    ``open`` lists the places no test notices and ``noVerdict`` those without an answer, each with
    its package, path, line, function, change and why. For the front end the function is empty, and
    what was not asked is known in lines and not in mutants.
    """
    return {"package": package, "problem": problem, "lines": 0, "asked": 0, "notAsked": 0, "linesNotAsked": 0,
            "caught": 0, "open": [], "noVerdict": [], "tests": 0, "setAside": []}


def _out(run: Runner, *args: str) -> str:
    return run(list(args), check=True, stdout=subprocess.PIPE, encoding="utf-8").stdout


def since(into: pathlib.Path, *, run: Runner = subprocess.run, today: datetime.date | None = None) -> dict:
    """The question: the commit to ask from, the commit of today, and the places left open."""
    after = (today or datetime.datetime.now(datetime.UTC).date()) - datetime.timedelta(days=KEPT_DAYS - 1)
    listed = json.loads(_out(
        run, "gh", "run", "list", "--workflow", "mutation.yml", "--branch", "main", "--event", "schedule",
        "--status", "completed", "--created", f">={after}", "--limit", "100", "--json", "databaseId",
    ))
    head = _out(run, "git", "rev-parse", "HEAD").strip()
    for number in (str(entry["databaseId"]) for entry in listed):  # the newest first
        kept = json.loads(_out(run, "gh", "api", f"repos/{{owner}}/{{repo}}/actions/runs/{number}/artifacts?name={KEPT_AS}"))
        if any(not artifact["expired"] for artifact in kept["artifacts"]):
            _out(run, "gh", "run", "download", number, "--name", KEPT_AS, "--dir", str(into))
            left = json.loads((into / OPEN).read_text(encoding="utf-8"))
            return {"since": left["since"], "head": head, "places": left["open"] + left["noVerdict"]}
    commit = _out(run, "git", "rev-list", "-1", "--first-parent", f"--before={FIRST_DAYS} days ago", "HEAD")
    return {"since": commit.strip(), "head": head, "places": []}


def _count(number: int, one: str) -> str:
    return f"{number} {one}" if number == 1 else f"{number} {one}s"


def said(parts: Iterable[dict]) -> list[str]:
    """The outcome as Markdown lines: first why a package could not answer, then a table, the tests
    that were set aside, and every place."""
    parts = list(parts)
    lines = [f"red: {part['package']} could not answer: {part['problem']}" for part in parts if part["problem"]]
    lines += [
        "", "| package | lines of code | mutants asked | not asked | caught | no test notices | no verdict | tests set aside |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for part in parts:
        not_asked = _count(part["linesNotAsked"], "line") if part["linesNotAsked"] else part["notAsked"]
        numbers = [part["lines"], part["asked"], not_asked, part["caught"], len(part["open"]),
                   len(part["noVerdict"]), f"{len(part['setAside'])} of {part['tests']}"]
        lines.append(f"| {part['package']} | " + " | ".join(map(str, numbers)) + " |")
    for part in parts:
        if not part["problem"] and not part["asked"]:
            lines += ["", f"{part['package']}: nothing to ask, in {_count(part['lines'], 'new line')} of code."]
    for title, name in (("No test notices", "open"), ("No verdict", "noVerdict")):
        places = [place for part in parts for place in part[name]]
        if places:
            lines += ["", f"### {title}", "", *([NOT_FOLLOWED, ""] if name == "open" else [])]
        for place in places:
            change = " ".join(f"`{line}`" for line in place["change"].replace("`", "'").splitlines())
            where = f"{place['path']}:{place['line']} {place['function']}".rstrip()
            lines.append(f"- {where}, {place['why']}: {change}")
    aside = [entry for part in parts for entry in part["setAside"]]
    if aside:
        lines += ["", "### Tests set aside", "",
                  "They fail on code that mutmut or Stryker has rewritten and not changed, so they cannot judge a change.", ""]
        messages = {entry["test"]: entry["message"].replace("`", "'") for entry in aside}
        lines += [f"- {test}: `{message}`" for test, message in messages.items()]
    return lines


def cut(lines: Iterable[str], limit: int, rest: str) -> str:
    """The lines that fit in *limit* characters, and how many more there are."""
    kept, size, left_out = [], len(rest) + 20, 0
    for line in lines:
        size += len(line) + 1
        if size > limit:
            left_out += 1
        else:
            kept.append(line)
    return "\n".join([*kept, *([f"{left_out} {rest}"] if left_out else [])]) + "\n"


def standing(parts: Iterable[dict], question: dict) -> dict:
    """Every place that is open now, with the commit its line is of, and the commit the next run
    asks from. A package that could not answer keeps the places it had, and the next run asks from
    the same commit again: the lines this one did not answer are among those."""
    parts = list(parts)
    unanswered = {part["package"] for part in parts if part["problem"]}
    now = {
        name: [{**place, "commit": question["head"]} for part in parts if not part["problem"] for place in part[name]]
        for name in ("open", "noVerdict")
    }
    kept = [{**place, "why": "not asked again this time"} for place in question["places"] if place["package"] in unanswered]
    return {
        "since": question["since"] if unanswered else question["head"],
        "open": now["open"],
        "noVerdict": now["noVerdict"] + kept,
    }


def _by_file(places: Iterable[dict]) -> list[str]:
    numbers: defaultdict[str, Counter[int]] = defaultdict(Counter)
    for place in places:
        numbers[place["path"]][place["line"]] += 1
    return [
        f"- `{path}`: " + ", ".join(f"{line} ({n})" if n > 1 else str(line) for line, n in sorted(lines.items()))
        for path, lines in sorted(numbers.items())
    ]


def issue_body(left: dict, run_url: str) -> str:
    most = Counter((place["path"], place["function"]) for place in left["open"]).most_common(10)
    lines = [
        MARKER,
        "Each line below holds a small change that no test notices. The weekly mutation run made the change, "
        "ran every test it knows to reach the line, and none of them failed. The number in brackets says how many "
        f"such changes a line holds, when it is more than one. What each change is stands in [the last run]({run_url}).",
        "",
        "Take one from the top. Write a test that fails on the change, or remove the code when nothing "
        "needs it. Where the changed line means the same as the line that stands there, mark it "
        "`# pragma: no mutate` with the reason, or in the front end `// Stryker disable next-line <mutator>: <reason>`. "
        "The next run takes the line off this list.",
        "",
        NOT_FOLLOWED,
    ]
    if most:
        lines += ["", "### The functions with the most, and in the front end the files", ""]
        lines += [f"1. `{function}` in `{path}`: {number}" if function else f"1. `{path}`: {number}"
                  for (path, function), number in most]
        lines += ["", "### Every place", "", *_by_file(left["open"])]
    if left["noVerdict"]:
        lines += ["", "### No answer yet", "", "The next run asks these again.", "", *_by_file(left["noVerdict"])]
    return cut(lines, ISSUE_LIMIT, "more files are in the summary of the run.")


def bring_up_to_date(left: dict, run_url: str, scratch: pathlib.Path, *, run: Runner) -> None:
    """Make, change, close or open again the one issue: this workflow's own, by author and marker."""
    issues = "repos/{owner}/{repo}/issues"
    ours = [
        issue["number"]
        for issue in json.loads(_out(run, "gh", "api", f"{issues}?creator={AUTHOR}&state=all&sort=updated&per_page=100"))
        if issue["user"]["login"] == AUTHOR and MARKER in (issue["body"] or "") and "pull_request" not in issue
    ]
    anything = bool(left["open"] or left["noVerdict"])
    if not ours and not anything:
        return
    body = scratch / "issue.md"
    body.write_text(issue_body(left, run_url), encoding="utf-8")
    if ours:
        state = "open" if anything else "closed"
        _out(run, "gh", "api", "--method", "PATCH", f"{issues}/{max(ours)}", "-F", f"body=@{body}", "-f", f"state={state}")
    else:
        _out(run, "gh", "api", "--method", "POST", issues, "-f", f"title={TITLE}", "-F", f"body=@{body}")


def tell(
    results: pathlib.Path, packages: Iterable[str], question: pathlib.Path, *, issue: bool, run: Runner = subprocess.run
) -> tuple[int, str]:
    """Add the packages up, keep what is open for the next run, and bring the issue up to date."""
    parts = []
    for package in packages:
        path = results / f"{package}.json"
        missing = nothing(package, "it left no results, so its job did not finish")
        parts.append(json.loads(path.read_text(encoding="utf-8")) if path.is_file() else missing)
    # Without the question no package was asked and nothing says what was open before. The next run
    # then goes on from what the run before this one left.
    if question.is_file():
        left = standing(parts, json.loads(question.read_text(encoding="utf-8")))
        (results / OPEN).write_text(json.dumps(left, indent=2) + "\n", encoding="utf-8")
        if issue:
            url = "{GITHUB_SERVER_URL}/{GITHUB_REPOSITORY}/actions/runs/{GITHUB_RUN_ID}".format_map(os.environ)
            bring_up_to_date(left, url, results, run=run)
    text = cut(said(parts), SUMMARY_LIMIT, "more lines are in the results the run keeps.")
    return int(any(part["problem"] for part in parts)), text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    ask = commands.add_parser("since", help="write what this run asks")
    adds = commands.add_parser("tell", help="add up what the packages answered")
    for command in (ask, adds):
        command.add_argument("--question", type=pathlib.Path, required=True)
    adds.add_argument("--results", type=pathlib.Path, required=True)
    adds.add_argument("--packages", required=True, help="a JSON list: the packages that were asked")
    adds.add_argument("--issue", action="store_true", help="bring the GitHub issue up to date")
    args = parser.parse_args(argv)
    if args.command == "since":
        args.question.parent.mkdir(parents=True, exist_ok=True)
        asked = since(args.question.parent)
        args.question.write_text(json.dumps(asked, indent=2) + "\n", encoding="utf-8")
        print(f"asks what main gained since {asked['since']}, and about {_count(len(asked['places']), 'open place')}")
        return 0
    args.results.mkdir(parents=True, exist_ok=True)
    code, text = tell(args.results, json.loads(args.packages), args.question, issue=args.issue)
    print(text)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as out:
            out.write(text)
    return code


if __name__ == "__main__":
    sys.exit(main())
