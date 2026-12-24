"""The limits a test runs under while mutation testing runs it (ADR 0258).

``terp.core._testing_clock`` is a pytest plugin only ``diff-mutation`` loads. Here its hooks are
called with a stand-in for the timer and the memory limit, because the real ones end the process
they are set in; ``test_diff_mutation.py`` holds the real ones, in mutmut's own processes.
"""

from __future__ import annotations

import importlib
import importlib.util
import os
import resource
import signal
import types

import pytest

MIB = 1024 * 1024


class _Limits:
    """The plugin with stand-ins: what it armed, and which process it believes it is in."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        name = "terp.core._testing_clock"
        assert importlib.util.find_spec(name) is not None, f"{name} is missing"
        self.plugin: types.ModuleType = importlib.import_module(name)
        self.timer: list[float] = []
        self.memory: list[tuple[int, int]] = []
        #: The most memory a program the tests started has held, in the unit the system counts in.
        self.programs_kib = 0
        self._monkeypatch = monkeypatch
        self._now = 0.0
        for attribute, value in (
            ("_used", {}), ("_began", 0.0), ("_lift_memory_limit", None), ("_untouched", os.getpid()),
            ("_memory", {os.getpid(): {"Peak": 900 * MIB, "Size": 500 * MIB, "Data": 200 * MIB}}.get),
        ):
            monkeypatch.setattr(self.plugin, attribute, value)
        monkeypatch.setattr(self.plugin, "_programs", 0, raising=False)
        monkeypatch.setattr(self.plugin.time, "process_time", lambda: self._now)
        monkeypatch.setattr(signal, "setitimer", lambda which, seconds: self.timer.append(seconds), raising=False)

    def run(self, test: str, seconds: float) -> None:
        self.plugin.pytest_runtest_logstart(test)
        self._now += seconds
        self.plugin.pytest_runtest_logfinish(test)

    def fork(self, memory: dict[str, int] | None = None) -> None:
        """Go on as the process of a mutant: another one than the untouched code ran in."""
        untouched = os.getpid()
        known = {untouched: self.plugin._memory(untouched), untouched + 1: memory or {}}
        self._monkeypatch.setattr(self.plugin, "_memory", known.get)
        self._monkeypatch.setattr(self.plugin.os, "getpid", lambda: untouched + 1)


def _limits(monkeypatch: pytest.MonkeyPatch) -> _Limits:
    found = _Limits(monkeypatch)
    monkeypatch.setattr(resource, "getrlimit", lambda which: (-1, 8192 * MIB))
    monkeypatch.setattr(resource, "setrlimit", lambda which, limit: found.memory.append(limit))
    monkeypatch.setattr(resource, "getrusage", lambda who: types.SimpleNamespace(ru_maxrss=found.programs_kib))
    return found


def test_the_untouched_code_runs_under_no_limit_however_slow_a_test_is(monkeypatch: pytest.MonkeyPatch) -> None:
    limits = _limits(monkeypatch)
    limits.run("test_slow", 0.01)
    limits.run("test_slow", 500.0)  # mutmut runs the suite twice before the first mutant
    assert (limits.timer, limits.memory) == ([], [])


def test_a_mutant_s_test_is_limited_by_the_processor_time_it_took_untouched(monkeypatch: pytest.MonkeyPatch) -> None:
    limits = _limits(monkeypatch)
    limits.run("test_quick", 0.01)
    limits.run("test_slow", 0.6)
    limits.run("test_slow", 0.4)  # the longer of the two runs counts
    limits.fork()
    limits.run("test_slow", 0.0)
    limits.run("test_quick", 0.0)
    limits.run("test_new", 0.0)
    # 20 times its own, at least 10 seconds, and the limit goes when the test ends.
    assert limits.timer == [12.0, 0, 10.0, 0, 10.0, 0]


def test_the_first_test_of_a_process_may_set_up_what_the_session_shares(monkeypatch: pytest.MonkeyPatch) -> None:
    limits = _limits(monkeypatch)
    limits.run("test_first_sets_the_session_up", 4.0)
    limits.run("test_quick", 0.01)
    limits.fork()
    limits.run("test_quick", 0.0)
    assert limits.timer == [20.0, 0]


def test_a_mutant_may_use_the_untouched_run_s_peak_and_a_fixed_room_more(monkeypatch: pytest.MonkeyPatch) -> None:
    limits = _limits(monkeypatch)
    limits.fork({"Peak": 600 * MIB, "Size": 500 * MIB, "Data": 200 * MIB})
    limits.run("test_a", 0.0)
    # What it holds, the 400 MiB the untouched run once needed above that, and 512 MiB.
    assert limits.memory == [((200 + 400 + 512) * MIB, 8192 * MIB)]


def test_a_mutant_that_holds_more_than_the_peak_still_gets_the_room(monkeypatch: pytest.MonkeyPatch) -> None:
    limits = _limits(monkeypatch)
    limits.fork({"Peak": 950 * MIB, "Size": 950 * MIB, "Data": 300 * MIB})
    limits.run("test_a", 0.0)
    assert limits.memory == [((300 + 512) * MIB, 8192 * MIB)]


@pytest.mark.parametrize(("program", "limit"), [(100, 200 + 400 + 512), (700, 700 + 512)])
def test_a_program_a_test_starts_gets_what_it_needed_untouched_and_the_same_room(
    monkeypatch: pytest.MonkeyPatch, program: int, limit: int
) -> None:
    """The program inherits the limit, so the larger of the two needs counts."""
    limits = _limits(monkeypatch)
    limits.programs_kib = program * 1024
    limits.run("test_starts_a_program", 0.0)
    limits.programs_kib = 0  # a mutant's process has started none
    limits.fork({"Peak": 600 * MIB, "Size": 500 * MIB, "Data": 200 * MIB})
    limits.run("test_starts_a_program", 0.0)
    assert limits.memory == [(limit * MIB, 8192 * MIB)]


@pytest.mark.parametrize(
    ("hard", "limit"), [(700 * MIB, 700 * MIB), (resource.RLIM_INFINITY, (200 + 400 + 512) * MIB)]
)
def test_a_limit_the_process_already_has_is_never_passed(
    monkeypatch: pytest.MonkeyPatch, hard: int, limit: int
) -> None:
    limits = _limits(monkeypatch)
    monkeypatch.setattr(resource, "getrlimit", lambda which: (hard, hard))
    limits.fork({"Peak": 600 * MIB, "Size": 500 * MIB, "Data": 200 * MIB})
    limits.run("test_a", 0.0)
    assert limits.memory == [(limit, hard)]


def _raised(limits: _Limits) -> str:
    """What the plugin raised around a test. pytest would end with its internal error, exit code 3."""
    try:
        limits.run("test_a", 0.0)
    except Exception as exc:
        return repr(exc)
    return ""


@pytest.mark.parametrize("error", [OSError("not permitted"), ValueError("not allowed to raise maximum limit")])
def test_a_system_that_refuses_the_memory_limit_has_the_timer_only(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    limits = _limits(monkeypatch)

    def refuse(which: int, limit: tuple[int, int]) -> None:
        raise error

    monkeypatch.setattr(resource, "setrlimit", refuse)
    limits.fork({"Peak": 600 * MIB, "Size": 500 * MIB, "Data": 200 * MIB})
    assert _raised(limits) == ""
    assert limits.timer == [10.0, 0]


@pytest.mark.parametrize(
    ("own", "untouched"),
    [
        ({"Size": 500 * MIB}, {"Peak": 900 * MIB, "Size": 500 * MIB, "Data": 200 * MIB}),
        ({"Data": 200 * MIB}, {"Peak": 900 * MIB, "Size": 500 * MIB, "Data": 200 * MIB}),
        ({"Peak": 600 * MIB, "Size": 500 * MIB, "Data": 200 * MIB}, {"Size": 500 * MIB, "Data": 200 * MIB}),
    ],
)
def test_a_system_that_leaves_a_number_out_has_the_timer_only(
    monkeypatch: pytest.MonkeyPatch, own: dict[str, int], untouched: dict[str, int]
) -> None:
    limits = _limits(monkeypatch)
    monkeypatch.setattr(limits.plugin, "_memory", {os.getpid(): untouched}.get)
    limits.fork(own)
    assert _raised(limits) == ""
    assert (limits.timer, limits.memory) == ([10.0, 0], [])


@pytest.mark.parametrize("phase", ["setup", "call", "teardown"])
def test_a_failed_test_gets_its_memory_back_and_a_passed_one_keeps_the_limit(
    monkeypatch: pytest.MonkeyPatch, phase: str
) -> None:
    limits = _limits(monkeypatch)
    call = getattr(limits.plugin, f"pytest_runtest_{phase}", None)
    assert call is not None, f"a failure in a test's {phase} does not lift the limit"
    # Outside a mutant's process there is no limit to lift.
    untouched = call()
    next(untouched)
    with pytest.raises(MemoryError):
        untouched.throw(MemoryError())
    limits.fork({"Peak": 900 * MIB, "Size": 500 * MIB, "Data": 200 * MIB})
    limits.plugin.pytest_runtest_logstart("test_a")
    passed = call()
    next(passed)
    with pytest.raises(StopIteration):
        passed.send(None)
    assert len(limits.memory) == 1
    failed = call()
    next(failed)
    with pytest.raises(MemoryError):
        failed.throw(MemoryError())
    assert limits.memory[1:] == [(8192 * MIB, 8192 * MIB)]


def test_a_system_without_the_timer_limits_nothing_and_still_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Windows: only mutmut's own limit, on the clock, is left there."""
    limits = _limits(monkeypatch)
    monkeypatch.delattr(signal, "setitimer")
    limits.run("test_a", 1.0)
    limits.fork({"Peak": 900 * MIB, "Size": 500 * MIB, "Data": 200 * MIB})
    limits.run("test_a", 1.0)
    assert (limits.timer, limits.memory) == ([], [])


def test_a_system_that_does_not_say_what_a_process_uses_has_the_timer_only(monkeypatch: pytest.MonkeyPatch) -> None:
    limits = _limits(monkeypatch)
    limits.fork(None)
    limits.run("test_a", 0.0)
    assert (limits.timer, limits.memory) == ([10.0, 0], [])


def test_what_a_process_uses_is_read_from_the_system() -> None:
    name = "terp.core._testing_clock"
    assert importlib.util.find_spec(name) is not None, f"{name} is missing"
    memory = importlib.import_module(name)._memory
    assert memory(2**30) == {}  # no such process
    if os.path.exists("/proc/self/status"):
        own = memory(os.getpid())
        assert own["Peak"] >= own["Size"] > own["Data"] > MIB
