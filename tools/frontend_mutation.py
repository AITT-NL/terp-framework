"""The front-end half of the framework's weekly mutation run: Stryker on the packages every app's
own front end is built on (ADR 0274).

``tools/framework_mutation.py`` calls :func:`ask_frontend` for ``contract``, ``eslint-boundaries``
and ``react-core``. The question and the reading of each verdict are those of
``frontend-diff-mutation``, the check an app has (ADR 0258): its configuration, its plugin and its
``judge``. Two things differ, because these packages are workspaces of one repository:

- Stryker's copy of a package stands beside the package (``packages/frontend/sandbox-...``), where
  the modules of the repository's root and the packages next to it are found from. It is removed
  afterwards, also when Stryker was stopped. One run at a time asks the front end of a checkout.
- Stryker is not a dependency of the repository, so that no pull request installs it. This puts it
  beside the installed modules and changes neither ``package.json`` nor the lock:

    npm ci
    uv run python tools/frontend_mutation.py
    uv run python tools/framework_mutation.py run --package react-core --since origin/main
"""

from __future__ import annotations

import contextlib
import fcntl
import itertools
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
from collections.abc import Iterable, Iterator

import framework_mutation as weekly

FRONTEND = "packages/frontend"

#: The one Stryker this run uses. ``frontend-diff-mutation`` supports it (held by a test).
STRYKER = "10.1.1"
INSTALLED = ("@stryker-mutator/core", "@stryker-mutator/vitest-runner")

#: The most lines one job asks.
CAP = 1500
#: The most lines that are drawn together. A change to more lines than a piece holds is only made
#: when the pieces beside it are drawn too.
PIECE = 40

#: What an app has no file of: a test in JavaScript, and a generated module.
_NOT_JUDGED = re.compile(r"\.test\.js$|\.gen\.ts$")
#: The plugin that sets a test aside, and writes `set-aside.json` beside the report.
SET_ASIDE = pathlib.Path(__file__).with_name("stryker_set_aside.mjs")
#: How Stryker says in its log that something went wrong, with the test and its message below it.
_FAILED = re.compile(r" ERROR \w+ (.+(?:\n\t.+){0,2})")
#: How it says that it looked at no file for a line it was asked about. It goes on without it.
_NOT_FOUND = "did not result in any files"
#: The answers of Stryker, among those ``judge`` lists as unnoticed, that say no test noticed.
_UNNOTICED = ("Survived", "NoCoverage", "CompileError")


def package_files(root: pathlib.Path, package: str) -> list[str]:
    """The package's source: no test, no declaration file and nothing generated."""
    from terp.cli.diff_mutation_frontend import _in_scope

    source = f"{FRONTEND}/{package}/src"
    paths = (path.relative_to(root).as_posix() for path in sorted((root / source).rglob("*")) if path.is_file())
    return [path for path in paths if _in_scope(path, [source]) and not _NOT_JUDGED.search(path)]


def _whole(text: list[str], numbers: set[int]) -> set[int]:
    """The lines *numbers* with the blank and the comment lines between them. Stryker makes a change
    only when it was asked about every line the change spans, also about these."""
    from terp.cli.diff_mutation_frontend import _comment

    found = set(numbers)
    for before, after in itertools.pairwise(sorted(numbers)):
        between = range(before + 1, after)
        if all(not text[number - 1].strip() or _comment(text[number - 1]) for number in between):
            found.update(between)
    return found


def _pieces(path: str, numbers: set[int]) -> Iterator[tuple[str, range]]:
    from terp.cli.diff_mutation_frontend import _ranges

    for first, last in _ranges(numbers):
        for start in range(first, last + 1, PIECE):
            yield path, range(start, min(start + PIECE, last + 1))


def configuration(into: pathlib.Path, package: pathlib.Path, mutate: list[str], children: int) -> pathlib.Path:
    """The configuration of ``frontend-diff-mutation``, changed where a package is no app."""
    from terp.cli.diff_mutation_frontend import _config

    path = _config(into, mutate)
    config = json.loads(path.read_text(encoding="utf-8"))
    config |= {
        # A test that fails on rewritten, unchanged code is set aside.
        "testRunner": "terp-set-aside",
        "plugins": [*config["plugins"], str(SET_ASIDE)],
        # vitest finds the configuration of the package, where it has one, as its own tests do.
        "vitest": {"related": False},
        "tempDirName": str(package.parent),
        "cleanTempDir": "always",
        # Processes. While the types of the mutants are checked, half of them do that.
        "concurrency": children,
        # The unchanged run is one process. Stryker's own limit for it is five minutes.
        "dryRunTimeoutMinutes": 20,
        "allowConsoleColors": False,
    }
    if not (package / "tsconfig.json").is_file():
        config["checkers"] = []
    path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return path


def _script(root: pathlib.Path) -> pathlib.Path:
    from terp.cli.diff_mutation_lines import MutationError

    versions = []
    for name in INSTALLED:
        manifest = root / "node_modules" / name / "package.json"
        versions.append(json.loads(manifest.read_text(encoding="utf-8"))["version"] if manifest.is_file() else None)
    if versions != [STRYKER, STRYKER]:
        raise MutationError(
            f"Stryker {STRYKER} and its vitest runner are not both installed: run `npm ci`, and then "
            "`uv run python tools/frontend_mutation.py`"
        )
    return root / "node_modules" / INSTALLED[0] / "bin/stryker.js"


@contextlib.contextmanager
def _alone(packages: pathlib.Path) -> Iterator[None]:
    """Hold the *packages* of a checkout for one run. It takes the copies that came up beside them
    since it began for its own and removes them, so a second run would lose its copy half way: its
    healthy tests would fail, and every change would count as caught."""
    from terp.cli.diff_mutation_lines import MutationError

    held = os.open(packages, os.O_RDONLY)
    try:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise MutationError(
                "another run is asking the front end of this checkout, and two at a time change each other's "
                "answers: start this one again when that one has ended"
            ) from None
        yield
    finally:
        os.close(held)


def _changed(shown: str) -> str:
    """What ``_shown`` says of a mutant, as the results hold it: ``- before`` and ``+ after``."""
    lines = (line.strip() for line in shown.splitlines())
    return "\n".join(f"{line[0]} {line[1:].strip()}" for line in lines if line[1:].strip())


def ask_frontend(found: dict, root: pathlib.Path, work: pathlib.Path, since: str | None, places: Iterable[weekly.Place],
                 children: int, minutes: int | None, run: weekly.Runner) -> None:
    """Ask one front-end package, and write into *found* what came of it."""
    from terp.cli.diff_mutation_frontend import _comment, _pattern, _ranges, _shown, judge
    from terp.cli.diff_mutation_lines import MutationError, _git, _source

    package = root / FRONTEND / found["package"]
    found["tools"] = f"Stryker {STRYKER}"
    lines, old = weekly.asked_lines(root, package_files(root, found["package"]), since, places, FRONTEND, _comment)
    found["lines"] = sum(map(len, lines.values()))

    # Stryker says which changes there are only by trying them, so what is drawn is pieces of files.
    def named(pieces: Iterable[tuple[str, range]]) -> dict[str, tuple[str, range]]:
        return {f"{path}:{numbers[0]}-{numbers[-1]}": (path, numbers) for path, numbers in pieces}

    def spans(place: weekly.Place) -> range:
        return range(place["line"], place["last"] + 1)

    again = named((place["path"], spans(place)) for place in old)
    new = named(
        piece for path, numbers in lines.items()
        for piece in _pieces(path, _whole(_source(root, path).splitlines(), numbers))
    )
    sizes = {key: len(numbers) for key, (_path, numbers) in (new | again).items()}
    cap = CAP if since is not None else sum(sizes.values())
    drawn: dict[str, set[int]] = {}
    for key in weekly.draw(again, new.keys() - again.keys(), cap, _git(root, "rev-parse", "HEAD").strip(), sizes):
        path, numbers = (new | again)[key]
        drawn.setdefault(path, set()).update(numbers)
    found["linesNotAsked"] = sum(len(numbers - drawn.get(path, set())) for path, numbers in lines.items())
    if not drawn:
        return

    script, node = _script(root), shutil.which("node")
    if node is None:
        raise MutationError("Stryker runs with Node: install Node")
    # `judge` and `_pattern` know the paths of an app: `frontend/src/...`.
    prefix = f"{FRONTEND}/{found['package']}/"
    own = {path: path.removeprefix(prefix) for path in drawn}
    mutate = [
        _pattern(package, f"frontend/{own[path]}", first, last)
        for path, numbers in sorted(drawn.items()) for first, last in _ranges(numbers)
    ]
    log, written = work.with_name(f"{work.name}.log"), work / "mutation.json"
    with _alone(package.parent):
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        argv = [node, str(script), "run", str(configuration(work, package, mutate, children))]
        if minutes is not None:
            argv = ["timeout", "--signal=INT", f"--kill-after={weekly.GRACE_MINUTES}m", f"{minutes}m", *argv]
        before = set(package.parent.glob("sandbox-*"))
        try:
            with log.open("w", encoding="utf-8") as out:
                done = run(argv, cwd=package, stdout=out, stderr=subprocess.STDOUT, check=False)
        finally:
            for copy in set(package.parent.glob("sandbox-*")) - before:
                shutil.rmtree(copy, ignore_errors=True)
        left = sorted(copy.relative_to(root).as_posix() for copy in set(package.parent.glob("sandbox-*")) - before)
        said = log.read_text(encoding="utf-8", errors="replace")
        answered = done.returncode == 0 and written.is_file()
        if answered:
            report = json.loads(written.read_text(encoding="utf-8"))
            aside = json.loads((work / "set-aside.json").read_text(encoding="utf-8"))["aside"]
    still = f"the copy of the package is still there, remove it: {', '.join(left)}" if left else ""
    if not answered:
        after = f" after {minutes} minutes" if done.returncode == 124 else ""
        failed = _FAILED.search(said)
        reason = " ".join(failed[1].split()) if failed else weekly._reason(said)
        stopped = f"Stryker stopped{after} (exit code {done.returncode}) before it was done. It said: {reason}"
        raise MutationError("; ".join(filter(None, [stopped, still])))
    if _NOT_FOUND in said:
        (line,) = [line for line in said.splitlines() if _NOT_FOUND in line][:1]
        raise MutationError(f"Stryker did not look at every file it was asked about. It said: {line}")

    missing = 0
    found["setAside"] = [{"test": prefix + test, "message": message.partition("\n")[0][:300]} for test, message in aside.items()]
    found["tests"] = len(aside) + sum(len(file["tests"]) for file in report["testFiles"].values())
    for path in sorted(own, key=own.__getitem__):
        record = report["files"].get(own[path], {"mutants": []})
        for mutant in sorted(record["mutants"], key=lambda mutant: (mutant["location"]["start"]["line"], mutant["id"])):
            one = judge({"files": {own[path]: {**record, "mutants": [mutant]}}}, {f"frontend/{own[path]}": drawn[path]})
            found["asked"] += one.judged  # none for a text, for what the type check refuses and what a comment excuses
            place = {"package": found["package"], "path": path, "line": mutant["location"]["start"]["line"],
                     "last": mutant["location"]["end"]["line"], "function": ""}
            if one.unfinished:
                place["change"] = _changed(_shown(record["source"], mutant))
                found["noVerdict"].append({**place, "why": "ran out of time or was ended from outside"})
            elif one.findings and mutant["status"] in _UNNOTICED:
                (_path, _line, name, shown), = one.findings
                found["open"].append({**place, "change": _changed(shown), "why": name.partition(" ")[2]})
            elif one.findings:
                missing += 1
            else:
                found["caught"] += one.judged
    # A place left open that was not drawn this time stays on the list, as it stood there.
    found["noVerdict"] += [
        {**place, "why": "not asked again this time"}
        for place in old if not drawn.get(place["path"], set()).issuperset(spans(place))
    ]
    if missing:
        raise MutationError(f"Stryker ended without an answer for {missing} of {found['asked']} mutants")
    # vitest says nothing about a file it could not load when a test of another file fails.
    ran = {*report["testFiles"], *(test.partition("#")[0] for test in aside)}
    there = (path.relative_to(package) for path in package.rglob("*.test.*"))
    unread = sorted(
        prefix + path.as_posix() for path in there if "node_modules" not in path.parts and path.as_posix() not in ran
    )
    if unread:
        raise MutationError(f"no test ran of {', '.join(unread)}")
    weekly.hold_the_suite(found)
    if still:
        raise MutationError(still)


def install(root: pathlib.Path = weekly.ROOT, *, run: weekly.Runner = subprocess.run) -> int:
    """Put Stryker beside the modules ``npm ci`` installed. Its packages run no script of their own."""
    wanted = [f"{name}@{STRYKER}" for name in INSTALLED]
    return run(["npm", "install", "--no-save", "--ignore-scripts", "--no-audit", *wanted], cwd=root, check=False).returncode


if __name__ == "__main__":
    sys.exit(install())
