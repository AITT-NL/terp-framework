"""Lets the framework's own suite judge mutants although a few of its tests cannot (ADR 0274).

``tools/framework_mutation.py`` loads this pytest plugin (``-p tools.mutation_plugin``) into the
runs mutmut makes; no other test run has it. mutmut rewrites the files it asks about, runs the
suite on them once with nothing changed, and only then changes one thing at a time. A few tests
fail on the rewritten code although nothing is changed: they read the source of a function, or
look at who called it. Such a test is right, and says nothing about a mutant.

- While no mutant is under test, a test that fails is written to a file and reported as skipped,
  so that the run goes on. Every later run leaves the tests in that file out. The outcome of the
  run names them.
- ``terp.core._testing_clock`` limits what a test may use on a mutant by what it used on the
  untouched code. The process that starts the mutants never ran a test, so every process that did
  leaves its notes in a file, and every process reads them all before it runs a test.
- mutmut writes a function once more for each of its mutants, so a file with a long function grows
  to tens of megabytes. One process compiles it, before the workers start: all of them at the same
  time need more memory than the machine has.
"""

import json
import os
import pathlib
import subprocess
import sys
from collections.abc import Generator

import pytest

from terp.core import _testing_clock as clock

#: Where the notes lie: a directory the tool makes for each run.
NOTES = "TERP_MUTATION_NOTES"
_SET_ASIDE = "set-aside.jsonl"

#: A failure counts while a mutant is under test, and while mutmut proves that a failure is seen.
#: Read once, when pytest starts: a test may empty the environment.
_failures_count = False


def _notes() -> pathlib.Path:
    return pathlib.Path(os.environ[NOTES])


def set_aside(notes: pathlib.Path) -> dict[str, str]:
    """Each test that failed on the untouched code, with the first line of what it said."""
    listed = notes / _SET_ASIDE
    found: dict[str, str] = {}
    for line in listed.read_text(encoding="utf-8").splitlines() if listed.exists() else []:
        entry = json.loads(line)
        found.setdefault(entry["test"], entry["message"])
    return found


def pytest_configure(config: pytest.Config) -> None:
    """Compile the rewritten code, and read what every process of the untouched runs has noted."""
    global _failures_count
    under_test = os.environ.get("MUTANT_UNDER_TEST", "")
    _failures_count = "__mutmut_" in under_test or under_test == "fail"
    if not _failures_count and not hasattr(config, "workerinput"):  # a worker of xdist has it
        # In a process of its own, which gives its memory back. What it cannot compile, the tests say.
        subprocess.run([sys.executable, "-m", "compileall", "-qq", "src"], check=False)
    for path in _notes().glob("clock-*.json"):
        used, memory = json.loads(path.read_text(encoding="utf-8"))
        for test, seconds in used.items():
            clock._used[test] = max(seconds, clock._used.get(test, 0.0))
        clock._programs = max(memory, clock._programs)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Leave out the tests that were set aside."""
    aside = set_aside(_notes())
    left_out = [item for item in items if item.nodeid in aside]
    if left_out:
        config.hook.pytest_deselected(items=left_out)
        items[:] = [item for item in items if item.nodeid not in aside]


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    """Set a test aside that fails, in its body or a fixture, while nothing is changed."""
    report = yield
    if report.failed and not _failures_count:
        said = call.excinfo.exconly() if call.excinfo else report.longreprtext
        entry = {"test": item.nodeid, "message": said.strip().partition("\n")[0][:300]}
        with (_notes() / _SET_ASIDE).open("a", encoding="utf-8") as listed:
            listed.write(json.dumps(entry) + "\n")
        report.outcome = "skipped"
        report.longrepr = (str(item.path), 0, "set aside: it fails on code that is rewritten and not changed")
    return report


def pytest_sessionfinish() -> None:
    """Note what each test used, and the most memory this process or a program of it needed."""
    if _failures_count:
        return
    own = clock._memory(os.getpid())
    # As the clock reckons it: what the process holds, and what its peak was above that.
    needed = own["Data"] + own["Peak"] - own["Size"] if {"Data", "Peak", "Size"} <= own.keys() else 0
    noted = [clock._used, max(needed, clock._programs)]
    (_notes() / f"clock-{os.getpid()}.json").write_text(json.dumps(noted), encoding="utf-8")
