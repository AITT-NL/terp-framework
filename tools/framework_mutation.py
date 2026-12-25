"""The framework's weekly mutation run: which change to its new code would no test notice? (ADR 0274)

``diff-mutation`` asks an app about the lines a change writes. This asks the framework's own suite
the same about the lines main gained in a week, and about the places the run before left open. A
mutant is one small change to a line (``<`` for ``<=``); it is caught when a test fails on it.
``.github/workflows/mutation.yml`` runs it for each package, and ``tools/mutation_report.py``
before it, to find the commit to ask from, and after it, to add the packages up. The three
front-end packages are asked with Stryker, by ``tools/frontend_mutation.py``.

It asks at most ``CAP`` mutants and says how many it left out. It is red only when it could not
answer: what no test notices is in its results and no failure.

mutmut imports mutated code from ``src/`` and names each mutant from its path, so the run copies
each package's ``src/terp`` tree to ``src/terp`` in a copy of the repository, beside the original
layout the tests read files from. ``tools/mutation_plugin.py`` is loaded into the runs of the suite.

On your own machine, for a branch before it is merged, or for every line of a package:

    uv run python tools/framework_mutation.py run --package core --since origin/main
    uv run python tools/framework_mutation.py run --package arch --whole
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping

import mutation_report

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCES = "packages/backend"

#: Each Python package, and the directories its source lives in. The workflow's matrix is this list
#: and the next one (held by ``test_mutation_report``).
PACKAGES = {
    "core": "packages/backend/core/src/terp/core",
    "capabilities": "packages/backend/capabilities/*/src/terp/capabilities",
    "migrations": "packages/backend/migrations/src/terp/migrations",
    "arch": "packages/backend/arch/src/terp/arch",
    "cli": "packages/backend/cli/src/terp/cli",
}
#: The packages under ``packages/frontend`` that every app's own front end is built on.
FRONTEND = ("contract", "eslint-boundaries", "react-core")

#: Where pytest collects the framework's tests (``[tool.pytest.ini_options] testpaths``).
TESTS = ("tests", "apps/example/tests")

#: The most mutants one job asks. The first run over a full week, in December 2026, asked 0.6 a second
#: of the CLI, 0.4 of core and 0.2 of the capabilities, on a runner with four processors. At 0.2 this
#: is about 160 minutes, beside 13 for the two runs of the whole suite.
CAP = 2000
#: More than one test in this many set aside, and the suite is not the one that judges.
SET_ASIDE_LIMIT = 100
#: How long mutmut has, after it is told to stop, to stop its workers before it is killed.
GRACE_MINUTES = 10

#: pydantic calls this method while the class it belongs to is still being made, before mutmut's
#: copies of it exist. A mutant in it would make the whole package impossible to import.
UNMUTABLE = r"return hold_timestamps_to_their_offset\("

#: How the tool starts a process: ``subprocess.run``, or a stand-in a test passes.
Runner = Callable[..., subprocess.CompletedProcess]
#: A place no test notices, as the results hold it: package, path, line, function, change, why. One
#: of a front-end package has no function, and has ``last``, the last line of the change.
Place = dict

#: Run in the copy: what each of the mutants on stdin changes, as the lines that differ.
_CHANGES = """\
import json, sys
from mutmut.mutation.diff_apply import get_diff_for_mutant
said = {}
for key, path in json.load(sys.stdin).items():
    lines = get_diff_for_mutant(key, path=path).splitlines()[2:]
    said[key] = "\\n".join(line[0] + " " + line[1:].strip() for line in lines if line[:1] in ("-", "+"))
print(json.dumps(said))
"""

#: An error as Python and pytest write one, with the mark pytest puts before it.
_ERROR = re.compile(r"(?:E +|INTERNALERROR> )?([\w.]+(?:Error|Exception): .+)")


class MutationRunError(RuntimeError):
    """The run could not answer; its message says why."""


def package_files(root: pathlib.Path, package: str) -> dict[str, str]:
    """The package's Python files, each with its name in the copy: ``src/terp/...``."""
    return {
        # A source directory is `<distribution>/src/terp/<name>`: the copy keeps what is below `src`.
        path.relative_to(root).as_posix(): "src/" + path.relative_to(source.parents[1]).as_posix()
        for source in sorted(root.glob(PACKAGES[package]))
        for path in sorted(source.rglob("*.py"))
        if "migrations/versions/" not in path.relative_to(source.parents[1]).as_posix()
    }


def carried(root: pathlib.Path, since: str, places: Iterable[Place], sources: str = SOURCES) -> list[Place]:
    """The *places* of the commit *since*, where they are today. One whose line was rewritten or
    removed is gone: a rewritten line is asked about as a new one."""
    from terp.cli.diff_mutation_lines import _git

    diff = _git(root, "diff", "--no-color", "--no-ext-diff", "-U0", "--find-renames", "--src-prefix=a/",
                "--dst-prefix=b/", since, "--", sources)
    names: dict[str, str] = {}
    hunks: defaultdict[str, list[list[int]]] = defaultdict(list)
    old, header = "", False
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            old, header = "", True
        elif header and line.startswith(("rename from ", "--- a/")):
            old = line.removeprefix("rename from ").removeprefix("--- a/")
        elif header and line.startswith("rename to "):
            names[old] = line.removeprefix("rename to ")
        elif line.startswith("@@ "):
            header = False
            before, after = ([*map(int, part[1:].split(",")), 1][:2] for part in line.split()[1:3])
            hunks[old].append([before[0], before[1], after[1]])

    def now(path: str, line: int, *, ends: bool = False) -> int | None:
        """Where the line is today. A rewritten one is nowhere, but a change that *ends* there ends
        with the last of the lines that replaced it."""
        moved = 0
        for start, removed, added in hunks[path]:  # one of a removed file holds all its lines
            first = start if removed else start + 1  # a hunk that only adds stands below its line
            if first <= line < first + removed:
                return first + moved + added - 1 if ends else None
            if line >= first:
                moved += added - removed
        return line + moved

    found = []
    for place in places:
        path, line = place["path"], now(place["path"], place["line"])
        if line is not None:
            there = {**place, "path": names.get(path, path), "line": line}
            if "last" in place:
                there["last"] = now(path, place["last"], ends=True)
            found.append(there)
    return found


def _python_comment(line: str) -> bool:
    return line.strip().startswith("#")


def asked_lines(
    root: pathlib.Path, files: Iterable[str], since: str | None, places: Iterable[Place],
    sources: str = SOURCES, comment: Callable[[str], bool] = _python_comment,
) -> tuple[dict[str, set[int]], list[Place]]:
    """The lines of code *files* gained since a commit, or all without one, and the *places* left
    open there, each followed from the commit its line is of."""
    from terp.cli.diff_mutation_lines import _git, _source, code_lines, written_lines

    files = set(files)
    if since is None:
        written = {path: set(range(1, len(_source(root, path).splitlines()) + 1)) for path in files}
    else:
        since = _git(root, "merge-base", since, "HEAD").strip()
        written = written_lines(root, since, [sources], lambda path, _roots: path in files)
    lines = code_lines(root, written, comment)
    of_commit: defaultdict[str, list[Place]] = defaultdict(list)
    for place in places:
        of_commit[place["commit"]].append(place)
    now = [place for commit, there in of_commit.items() for place in carried(root, commit, there, sources)]
    return lines, [place for place in now if place["path"] in files]


def draw(
    again: Iterable[str], new: Iterable[str], cap: int, seed: str, sizes: Mapping[str, int] | None = None
) -> list[str]:
    """The mutants to ask when there may be *cap* of them. Those of a place left open and those of
    a new line each get half, and what the other does not need. One *seed* draws the same each
    time; the next week's draws others, so that no open place is left out every week. The seed is
    therefore the commit that is asked, and not the one it is asked from: after a week that failed
    that one stays the same. With *sizes*, each key counts for its size: the front end draws
    pieces of a file, and *cap* is a number of lines."""
    again, new = (sorted(keys, key=lambda key: hashlib.sha256(f"{seed} {key}".encode()).digest()) for keys in (again, new))
    size = (lambda key: 1) if sizes is None else sizes.__getitem__

    def that_fit(keys: Iterable[str], room: int) -> list[str]:
        kept = []
        for key in keys:
            if size(key) <= room:
                kept.append(key)
                room -= size(key)
        return kept

    first = that_fit(again, max(cap // 2, cap - sum(map(size, new))))
    return first + that_fit(new, cap - sum(map(size, first)))


def lay_out(root: pathlib.Path, tree: pathlib.Path, files: Iterable[str], *, run: Runner = subprocess.run) -> None:
    """Copy the checkout to *tree*, each package's ``src/terp`` beside it, and configure mutmut."""
    from terp.cli.cpus import usable_cpus
    from terp.cli.diff_mutation import _CLOCK_S, _TEXTS

    if tree.exists():
        shutil.rmtree(tree)
    # What Git tracks, and what it would track: a test that is written and not added yet counts.
    listed = run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                 cwd=root, check=True, capture_output=True).stdout.decode("utf-8")
    for name in filter(None, listed.split("\0")):
        source = root / name
        if name.startswith("node_modules/") or not source.is_file():
            continue
        target = tree / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    # A checkout of what is tracked, as the suite reads it: a test that asks Git which files are
    # tracked, or where the checkout ends, is asked in the copy mutmut runs it in. The copies
    # under `src/` stay untracked, so nothing that lists tracked files sees a package twice.
    for args in (["init", "-q"], ["add", "-A", "-f"], ["commit", "-q", "--no-verify", "-m", "The tree under test"]):
        run(
            ["git", "-c", "user.name=mutation run", "-c", "user.email=mutation-run@invalid", *args],
            cwd=tree, check=True, capture_output=True,
        )
    # The lock is not tracked, and the suite reads it: the copy holds the one the checkout
    # resolved, untracked there too.
    if (root / "uv.lock").is_file():
        shutil.copy2(root / "uv.lock", tree / "uv.lock")
    for source in sorted((tree / SOURCES).glob("**/src/terp")):
        shutil.copytree(source, tree / "src/terp", dirs_exist_ok=True)
    tops = sorted(entry.name for entry in tree.iterdir() if entry.name not in {"pyproject.toml", "mutants"})
    workers = json.dumps(["-n", str(usable_cpus())])
    plugins = ["-p", "no:cacheprovider", "-p", "tools.mutation_plugin", "-p", "terp.core._testing_clock"]
    with (tree / "pyproject.toml").open("a", encoding="utf-8") as manifest:
        manifest.write(
            "\n\n# Written by tools/framework_mutation.py (ADR 0274).\n[tool.mutmut]\n"
            f"source_paths = {json.dumps(sorted(files))}\n"
            f"also_copy = {json.dumps(tops)}\n"
            f"pytest_add_cli_args_test_selection = {json.dumps(list(TESTS))}\n"
            f"pytest_add_cli_args = {json.dumps(plugins)}\n"
            # The two runs of the whole suite, before the first mutant, share the processors.
            f"pytest_add_cli_args_stats_run = {workers}\npytest_add_cli_args_clean_run = {workers}\n"
            f"disable_mutation_types = {json.dumps(list(_TEXTS))}\n"
            f"do_not_mutate_patterns = {json.dumps([UNMUTABLE])}\n"
            f"timeout_constant = {_CLOCK_S}\n"
            "use_git_change_detection = false\ntrack_dependencies = false\n"
            # Each run of the suite in a process of its own: a test that declares a table in its
            # body cannot run twice in one, and mutmut's default runs it for the stats, then for
            # the clean run, then forks every mutant from that same process.
            'process_isolation = "forkserver"\n'
        )


def _contracts_in(root: pathlib.Path) -> pathlib.Path:
    """Where the contracts package lies in the checkout, as the package itself says (ADR 0082)."""
    import terp_spec

    try:
        return terp_spec.spec_dir().resolve().relative_to(root.resolve())
    except ValueError:
        raise MutationRunError(
            f"terp_spec is imported from {terp_spec.spec_dir()}, not from this checkout: run the "
            "tool with the workspace's environment (`uv run`)"
        ) from None


def _mutants_of(tree: pathlib.Path, paths: Iterable[str], run: Runner) -> dict[str, dict[str, list[int]]]:
    """Each mutant mutmut makes of each file, with the first and the last line it changes."""
    from terp.cli.diff_mutation import _LIST

    listed = run([sys.executable, "-c", _LIST, *paths], cwd=tree, capture_output=True, text=True, check=False)
    if listed.returncode:
        raise MutationRunError(f"mutmut could not list the mutants: {_reason(listed.stderr)}")
    return json.loads(listed.stdout)


def _reason(text: str) -> str:
    """The last error a program wrote, or else its last line."""
    lines = [line.strip() for line in text.splitlines() if line.strip()] or ["it said nothing"]
    errors = [error[1] for line in lines if (error := _ERROR.match(line))]
    return [*lines, *errors][-1]


def ask(
    root: pathlib.Path,
    work: pathlib.Path,
    package: str,
    *,
    since: str | None,
    places: Iterable[Place] = (),
    children: int = 1,
    minutes: int | None = None,
    run: Runner = subprocess.run,
) -> dict:
    """Ask one package, and say what was found. ``problem`` holds the reason when it could not answer.

    Without *since*, every line of the package is asked and none is left out. With *minutes*,
    mutmut or Stryker is told to stop (SIGINT) once they are up. mutmut keeps every verdict it
    saved; Stryker writes its report at the end, and has none then.
    """
    from terp.cli.diff_mutation_lines import MutationError

    found, asking = mutation_report.nothing(package), _ask
    if package in FRONTEND:
        from frontend_mutation import ask_frontend as asking
    try:
        asking(found, root, work / package, since, places, children, minutes, run)
    except (MutationRunError, MutationError, subprocess.CalledProcessError) as exc:
        found["problem"] = str(exc)
    return found


def _ask(found: dict, root: pathlib.Path, tree: pathlib.Path, since: str | None, places: Iterable[Place],
         children: int, minutes: int | None, run: Runner) -> None:
    from mutation_plugin import set_aside
    from terp.cli.diff_mutation import _DETECTED, _OUT_OF_TIME, _UNTESTED, _readable, _status
    from terp.cli.diff_mutation_lines import _git

    found["tools"] = f"mutmut {importlib.metadata.version('mutmut')} on Python {sys.version_info.major}.{sys.version_info.minor}"
    files = package_files(root, found["package"])
    lines, old = asked_lines(root, files, since, places)
    found["lines"] = sum(map(len, lines.values()))
    real = {files[path]: path for path in sorted({*lines, *(place["path"] for place in old)})}
    if not real:
        return
    lay_out(root, tree, real, run=run)
    made = _mutants_of(tree, real, run)

    def on(asked: Iterable[tuple[str, Iterable[int]]]) -> dict[str, tuple[str, int]]:
        """The mutants that touch one of these lines, each with its place."""
        return {
            key: (real[files[path]], first)
            for path, numbers in asked
            for key, (first, last) in made[files[path]].items()
            if not set(numbers).isdisjoint(range(first, last + 1))
        }

    again = on((place["path"], [place["line"]]) for place in old)
    where = {**on(lines.items()), **again}
    seed = _git(root, "rev-parse", "HEAD").strip()
    asked = draw(again, where.keys() - again.keys(), len(where) if since is None else CAP, seed)
    found.update(asked=len(asked), notAsked=len(where) - len(asked))
    if not asked:
        return

    # mutmut runs the suite in `mutants/`, importing from its `src/` and its root, and a test that
    # starts an interpreter of its own imports from the path: it names the same two, so the child
    # runs the copy's code, and the mutant under test, which it inherits. The contracts package is
    # a workspace member imported from where it lies in the checkout, and a test holds it to the
    # tree the test runs in, so the copy's own goes first. Each exists before the run starts: a
    # missing directory on the path is remembered as missing.
    mutants, notes = tree / "mutants", tree.with_name(f"{tree.name}-notes")
    paths = [mutants / _contracts_in(root), mutants / "src", mutants]
    shutil.rmtree(notes, ignore_errors=True)
    for directory in (*paths, notes):
        directory.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "PYTHONDONTWRITEBYTECODE": "",  # the plugin compiles the rewritten code once, for every process
        "PYTHONPATH": os.pathsep.join([*map(str, paths), *filter(None, [os.environ.get("PYTHONPATH")])]),
        "TERP_MUTATION_NOTES": str(notes),
        "MALLOC_ARENA_MAX": "1",  # as `diff-mutation` sets it, for the limit on memory
    }
    argv = [sys.executable, "-m", "mutmut", "run", "--max-children", str(children)]
    if minutes is not None:
        argv = ["timeout", "--signal=INT", f"--kill-after={GRACE_MINUTES}m", f"{minutes}m", *argv]
    log = tree.with_name(f"{tree.name}.log")
    with log.open("w", encoding="utf-8") as out:
        done = run([*argv, *(asked if since is not None else [])], cwd=tree, env=env, stdout=out,
                   stderr=subprocess.STDOUT, check=False)
    said = log.read_text(encoding="utf-8", errors="replace")

    codes: dict[str, int | None] = {}
    for name in real:
        record = mutants / f"{name}.meta"
        if record.is_file():
            codes.update(json.loads(record.read_text(encoding="utf-8"))["exit_code_by_key"])
    if _UNTESTED in said:  # no test runs any function that holds an asked line: that is an answer
        codes.update((key, 33) for key in asked)
    ended = {key: code for key in asked if (code := codes.get(key)) is not None}
    found["caught"] = sum(code in _DETECTED for code in ended.values())
    left = {key: code for key, code in ended.items() if code not in _DETECTED}
    changes = _changes(tree, {key: files[where[key][0]] for key in left}, run)
    for key, code in sorted(left.items(), key=lambda item: (where[item[0]], item[0])):
        path, line = where[key]
        place = {"package": found["package"], "path": path, "line": line,
                 "function": _readable(key.partition("__mutmut_")[0]), "change": changes[key]}
        # Only two of mutmut's answers say that no test noticed: every test passed, or none ran.
        if code in (0, 5, 33):
            found["open"].append({**place, "why": _status(code)})
        else:
            why = "ran out of time or was ended from outside" if code in _OUT_OF_TIME else _status(code)
            found["noVerdict"].append({**place, "why": why})
    # A place left open that was not drawn this time stays on the list, as it stood there.
    seen, drawn = {(place["path"], place["line"]) for place in found["open"] + found["noVerdict"]}, set(asked)
    for place in old:
        mine = on([(place["path"], [place["line"]])])
        if mine.keys() - drawn and (place["path"], place["line"]) not in seen:
            found["noVerdict"].append({**place, "why": "not asked again this time"})

    stats = mutants / "mutmut-stats.json"
    found["tests"] = len(json.loads(stats.read_text(encoding="utf-8"))["duration_by_test"]) if stats.is_file() else 0
    found["setAside"] = [{"test": test, "message": message} for test, message in set_aside(notes).items()]
    if missing := len(asked) - len(ended):
        after = f" after {minutes} minutes" if done.returncode == 124 else ""
        raise MutationRunError(
            f"mutmut stopped{after} (exit code {done.returncode}) without an answer for {missing} of "
            f"{len(asked)} mutants. It said: {_reason(said)}"
        )
    hold_the_suite(found)


def hold_the_suite(found: dict) -> None:
    """Refuse an outcome when too many tests were set aside."""
    if len(found["setAside"]) * SET_ASIDE_LIMIT > found["tests"]:
        raise MutationRunError(
            f"{len(found['setAside'])} of {found['tests']} tests fail on code that is rewritten and not "
            f"changed, more than 1 in {SET_ASIDE_LIMIT}, so the rest is not the suite that judges a change"
        )


def _changes(tree: pathlib.Path, keys: dict[str, str], run: Runner) -> dict[str, str]:
    said = run([sys.executable, "-c", _CHANGES], cwd=tree, input=json.dumps(keys), capture_output=True, text=True,
               check=True)
    return json.loads(said.stdout)


def main(argv: list[str] | None = None) -> int:
    from terp.cli.cpus import usable_cpus

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    one = parser.add_subparsers(dest="command", required=True).add_parser("run", help="ask one package")
    one.add_argument("--package", choices=sorted([*PACKAGES, *FRONTEND]), required=True)
    what = one.add_mutually_exclusive_group(required=True)
    what.add_argument("--since", help="ask the lines of code gained since this commit or branch")
    what.add_argument("--question", type=pathlib.Path, help="ask what `mutation_report.py since` wrote")
    what.add_argument("--whole", action="store_true", help="ask every line of code, without a limit")
    one.add_argument("--work", type=pathlib.Path, default=ROOT / ".mutation")
    one.add_argument("--results", type=pathlib.Path, default=ROOT / "mutation-results")
    one.add_argument("--max-children", type=int, default=usable_cpus())
    one.add_argument("--minutes", type=int, help="stop after this long and write what it found")
    args = parser.parse_args(argv)
    question = {"since": args.since, "places": []}
    if args.question:
        question = json.loads(args.question.read_text(encoding="utf-8"))
    args.results.mkdir(parents=True, exist_ok=True)
    found = ask(ROOT, args.work.resolve(), args.package, since=question["since"], places=question["places"],
                children=args.max_children, minutes=args.minutes)
    (args.results / f"{args.package}.json").write_text(json.dumps(found, indent=2) + "\n", encoding="utf-8")
    print("\n".join(mutation_report.said([found])))
    log = args.work / f"{args.package}.log"
    if found["problem"] and log.is_file():
        print("\nThe end of its log:\n" + log.read_text(encoding="utf-8", errors="replace")[-6000:])
    return int(bool(found["problem"]))


if __name__ == "__main__":
    raise SystemExit(main())
