"""The pytest plugin of the framework's weekly mutation run: ``tools/mutation_plugin.py`` (ADR 0274).

Each test starts pytest on a scratch directory as mutmut does, with the environment mutmut sets.
``test_framework_mutation.py`` holds the plugin inside a real mutation run.
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

import pytest

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

SUITE = """\
import os

import pytest


@pytest.fixture
def broken():
    raise RuntimeError("a fixture\\nand more")


@pytest.fixture
def breaks_afterwards():
    yield
    raise RuntimeError("afterwards")


def test_passes():
    pass


def test_fails():
    os.environ.pop("MUTANT_UNDER_TEST", None)
    assert False, "its own words"


def test_fixture_fails(broken):
    pass


def test_fails_and_its_fixture_too(breaks_afterwards):
    raise ValueError("first")


@pytest.mark.xfail(strict=True)
def test_was_expected_to_fail():
    pass
"""


class _Suite:
    """The scratch suite, and the folder its runs leave their notes in."""

    def __init__(self, tmp_path: pathlib.Path) -> None:
        assert (_REPO_ROOT / "tools" / "mutation_plugin.py").is_file(), "tools/mutation_plugin.py is missing"
        self.where, self.notes = tmp_path / "suite", tmp_path / "notes"
        self.where.mkdir()
        self.notes.mkdir()
        (self.where / "test_it.py").write_text(SUITE, encoding="utf-8")

    def run(self, under_test: str, *args: str) -> tuple[int, str]:
        done = subprocess.run(
            [sys.executable, "-m", "pytest", "--rootdir=.", "-rs", "-p", "no:cacheprovider", "-p", "tools.mutation_plugin",
             "-p", "terp.core._testing_clock", *args],
            cwd=self.where, capture_output=True, text=True, check=False,
            env={**os.environ, "PYTHONPATH": str(_REPO_ROOT), "MUTANT_UNDER_TEST": under_test,
                 "TERP_MUTATION_NOTES": str(self.notes)},
        )
        return done.returncode, done.stdout + done.stderr

    def aside(self) -> dict[str, str]:
        lines = (self.notes / "set-aside.jsonl").read_text(encoding="utf-8").splitlines()
        return {entry["test"]: entry["message"] for entry in reversed([json.loads(line) for line in lines])}


@pytest.mark.parametrize("workers", [[], ["-n", "2"]], ids=["one process", "two workers"])
def test_a_test_that_fails_while_nothing_is_changed_is_set_aside_with_its_message(tmp_path: pathlib.Path, workers: list[str]) -> None:
    suite = _Suite(tmp_path)
    code, said = suite.run("stats", "-x", *workers)
    assert code == 0 and "1 passed, 5 skipped" in said, said
    assert "set aside: it fails on code that is rewritten and not changed" in said
    first = suite.aside()
    assert first.keys() == {f"test_it.py::test_{name}" for name in (
        "fails", "fixture_fails", "fails_and_its_fixture_too", "was_expected_to_fail")}
    assert first["test_it.py::test_fails"].startswith("AssertionError: its own words")
    assert first["test_it.py::test_fixture_fails"] == "RuntimeError: a fixture"
    assert first["test_it.py::test_was_expected_to_fail"] == "[XPASS(strict)]"
    # The clean run after it, and each mutant's, do without them.
    for under_test in ("", "package.module.x_f__mutmut_1"):
        code, said = suite.run(under_test, *workers)
        assert code == 0 and "1 passed" in said and "skipped" not in said, said


@pytest.mark.parametrize("under_test", ["package.module.x_f__mutmut_1", "fail"], ids=["a mutant", "the forced failure"])
def test_a_failure_counts_while_a_mutant_is_under_test(tmp_path: pathlib.Path, under_test: str) -> None:
    """Also for a test that empties the environment before it fails."""
    suite = _Suite(tmp_path)
    code, said = suite.run(under_test, "test_it.py::test_fails")
    assert code == 1 and "1 failed" in said, said
    assert list(suite.notes.iterdir()) == [], "nothing is noted of a mutant"


def test_the_first_message_of_a_test_is_the_one_kept(tmp_path: pathlib.Path) -> None:
    suite = _Suite(tmp_path)
    suite.run("stats")
    sys.path.insert(0, str(_REPO_ROOT / "tools"))
    from mutation_plugin import set_aside

    found = set_aside(suite.notes)
    assert found["test_it.py::test_fails_and_its_fixture_too"] == "ValueError: first"
    assert [test.rpartition("::")[2] for test in found] == [
        "test_fails", "test_fixture_fails", "test_fails_and_its_fixture_too", "test_was_expected_to_fail",
    ], "each once, in the order they were found"
    assert set_aside(tmp_path) == {}


def test_every_process_hands_over_what_its_tests_used(tmp_path: pathlib.Path) -> None:
    """``terp.core._testing_clock`` keeps its notes in the process a test ran in, and the process
    that starts the mutants ran none."""
    suite = _Suite(tmp_path)
    suite.run("stats", "-n", "2")
    noted = [json.loads(path.read_text(encoding="utf-8")) for path in suite.notes.glob("clock-*.json")]
    assert len(noted) == 3, "two workers and the process that hands out the tests"
    assert {test for used, _memory in noted for test in used} >= {"test_it.py::test_passes"}
    assert all(memory > 0 for _used, memory in noted)
    # A process that ran nothing knows the most any of them noted.
    test = "test_it.py::test_passes"
    (suite.notes / "clock-1.json").write_text(json.dumps([{test: 7.5}, 10**15]), encoding="utf-8")
    (suite.notes / "clock-2.json").write_text(json.dumps([{test: 2.5}, 5]), encoding="utf-8")
    (suite.where / "test_knows.py").write_text(
        "from terp.core import _testing_clock as clock\n\n\ndef test_knows():\n"
        f"    assert (clock._used[{test!r}], clock._programs) == (7.5, 10**15)\n", encoding="utf-8",
    )
    code, said = suite.run("package.module.x_f__mutmut_1", "test_knows.py")
    assert code == 0, said


def test_the_rewritten_code_is_compiled_once_before_a_worker_starts(tmp_path: pathlib.Path) -> None:
    """mutmut writes a long function once for each of its mutants, so a file can grow to many times
    its size. Compiling such a file in every worker at the same time takes more memory than there is."""
    suite = _Suite(tmp_path)
    module = suite.where / "src/long.py"
    module.parent.mkdir()
    module.write_text("answer = 42\n", encoding="utf-8")
    (suite.where / "test_compiled.py").write_text(
        "import importlib.util\nimport pathlib\n\n\ndef test_compiled():\n"
        f"    there = pathlib.Path(importlib.util.cache_from_source({str(module)!r})).exists()\n"
        "    assert there, 'not compiled'\n", encoding="utf-8",
    )
    # A mutant's process leaves it to the two runs of the whole suite before it.
    code, said = suite.run("package.module.x_f__mutmut_1", "test_compiled.py")
    assert code == 1 and "not compiled" in said, said
    code, said = suite.run("stats", "-n", "2", "test_compiled.py")
    assert code == 0 and "1 passed" in said and "skipped" not in said, said


@pytest.mark.parametrize(
    ("own", "most"),
    [({}, 12), ({"Data": 40, "Peak": 30, "Size": 20}, 50), ({"Data": 1, "Peak": 1, "Size": 1}, 12)],
    ids=["a system that does not say", "the process itself", "a program it started"],
)
def test_the_most_memory_a_process_or_a_program_of_it_needed_is_noted(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, own: dict[str, int], most: int
) -> None:
    assert (_REPO_ROOT / "tools" / "mutation_plugin.py").is_file(), "tools/mutation_plugin.py is missing"
    sys.path.insert(0, str(_REPO_ROOT / "tools"))
    import mutation_plugin as plugin

    monkeypatch.setenv("TERP_MUTATION_NOTES", str(tmp_path))
    monkeypatch.setattr(plugin, "_failures_count", False)
    monkeypatch.setattr(plugin.clock, "_memory", lambda pid: own)
    monkeypatch.setattr(plugin.clock, "_programs", 12)
    monkeypatch.setattr(plugin.clock, "_used", {"a": 1.0})
    plugin.pytest_sessionfinish()
    (path,) = tmp_path.iterdir()
    assert json.loads(path.read_text(encoding="utf-8")) == [{"a": 1.0}, most]
