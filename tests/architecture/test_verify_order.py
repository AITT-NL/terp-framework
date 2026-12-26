"""``terp verify`` runs its own static checks side by side, and everything else alone (ADR 0260).

The checks here are stand-ins under the ids of real ones: each is a function, so a test says what
runs beside what without a clock. Where two must overlap, both wait at one barrier.
"""

from __future__ import annotations

import concurrent.futures
import importlib
import importlib.util
import io
import json
import os
import pathlib
import select
import signal
import subprocess
import sys
import threading
import time
import traceback
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from terp.cli import cpus, programs, verify
from terp.cli.verify import PROFILES, VerifyCheck, run_verify_command

#: How long a stand-in waits for another one before the test is red.
PATIENCE = 30


def _table() -> dict[str, tuple[str, ...]]:
    """The table of the lines: the ids of the checks that run one after another, by line."""
    name = "terp.cli.verify_order"
    assert importlib.util.find_spec(name) is not None, "terp verify has no table of its lines"
    return importlib.import_module(name).LINES


class Run:
    """One run of stand-in checks, and what happened in it."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, root: pathlib.Path, processors: int) -> None:
        self.events: list[tuple[str, str]] = []
        self.threads: dict[str, threading.Thread] = {}
        self.ours = threading.current_thread()
        self._bodies: dict[str, Callable[[], object]] = {}
        self._root = root
        monkeypatch.setattr(cpus, "usable_cpus", lambda: processors)
        monkeypatch.setattr(cpus, "processes_left", lambda: 1000, raising=False)
        monkeypatch.setattr(verify, "profile_checks", lambda profile, root=None: tuple(
            VerifyCheck(id=name, category="build", command=f"run {name}", scope=("**",)) for name in self._bodies
        ))
        monkeypatch.setattr(verify, "_run_subprocess", self._check)

    def _check(self, check: VerifyCheck, root: pathlib.Path) -> tuple[int, str]:
        self.events.append(("start", check.id))
        self.threads[check.id] = threading.current_thread()
        said = self._bodies[check.id]()
        self.events.append(("end", check.id))
        return said if isinstance(said, tuple) else (0, f"{check.id} said so")

    def of(self, *names: str, fmt: str = "json", **bodies: Callable[[], object]) -> int:
        """Run the checks *names* in this order; ``env_seams=`` is the body of ``env-seams``."""
        self._bodies = {name: bodies.get(name.replace("-", "_"), lambda: None) for name in names}
        return run_verify_command(profile="quick", root=str(self._root), fmt=fmt)

    def started(self) -> list[str]:
        return [name for what, name in self.events if what == "start"]

    def alone(self, name: str) -> bool:
        """Whether nothing else ran between the start and the end of *name*."""
        return self.events.index(("end", name)) == self.events.index(("start", name)) + 1


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> Callable[[int], Run]:
    return lambda processors=4: Run(monkeypatch, tmp_path, processors)


def _meet(barrier: threading.Barrier) -> None:
    """Wait for the other side of *barrier*: it comes only when both run at the same time."""
    try:
        barrier.wait(PATIENCE)
    except threading.BrokenBarrierError:
        met = False
    else:
        met = True
    assert met, "the other check did not run at the same time"


def _wait(event: threading.Event, what: str) -> None:
    assert event.wait(PATIENCE), what


# --------------------------------------------------------------------------- #
# what runs beside what
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("processors", [2, 3, 32])
def test_two_lines_run_at_the_same_time(run, processors) -> None:
    here_and_there = threading.Barrier(2)
    ran = run(processors)
    assert ran.of("rule-bounds", "env-seams", env_seams=lambda: _meet(here_and_there),
                  rule_bounds=lambda: _meet(here_and_there)) == 0
    assert ran.threads["env-seams"] is ran.ours
    assert ran.threads["rule-bounds"] is not ran.ours


def test_two_lines_run_beside_the_main_thread_and_never_a_third(run) -> None:
    three = threading.Barrier(3)
    ran = run(32)
    meet = {name: lambda: _meet(three) for name in ("env_seams", "rule_bounds", "backend_reads")}
    assert ran.of("rule-bounds", "env-seams", "locks", "backend-reads", "frontend-boundaries", **meet) == 0
    helpers = set(ran.threads.values()) - {ran.ours}
    assert len(helpers) <= 2


def test_with_two_processors_one_line_runs_beside_the_main_thread(run) -> None:
    ran = run(2)
    both = threading.Barrier(2)
    assert ran.of("rule-bounds", "env-seams", "locks", "backend-reads", "frontend-boundaries",
                  env_seams=lambda: _meet(both), rule_bounds=lambda: _meet(both)) == 0
    assert len(set(ran.threads.values()) - {ran.ours}) == 1


def test_the_main_thread_takes_a_line_no_helper_has_started(run) -> None:
    """Else a processor waits while there is work: here the one helper is held until it is done."""
    taken = threading.Event()
    ran = run(2)
    assert ran.of("rule-bounds", "env-seams", "locks", locks=taken.set,
                  rule_bounds=lambda: _wait(taken, "nobody took the line that waited")) == 0
    assert ran.threads["locks"] is ran.ours


def test_a_line_runs_in_its_order_and_never_beside_itself(run) -> None:
    line = ("frontend-boundaries", "routes-drift", "frontend-typecheck", "frontend-build")
    ran = run()
    both = threading.Barrier(2)
    assert ran.of("env-seams", *line, env_seams=lambda: _meet(both), frontend_boundaries=lambda: _meet(both)) == 0
    assert [event for event in ran.events if event[1] in line] == [
        (what, name) for name in line for what in ("start", "end")
    ]


def test_what_works_in_this_process_runs_on_its_main_thread(run) -> None:
    here = _table()["here"]
    assert set(here) == {  # each of these works in the process of `terp verify`
        "env-seams", "workbench", "deployment", "generated", "deploy-safety", "production-readiness",
        "architecture", "authz-surface", "api-contract",
    }
    ran = run()
    assert ran.of("rule-bounds", "locks", *here, "backend-reads") == 0
    assert {ran.threads[name] for name in here} == {ran.ours}


def test_a_check_that_is_not_in_the_table_runs_alone(run) -> None:
    """After everything before it and before everything behind it. An app's own check is such a one."""
    ran = run()
    both, again = threading.Barrier(2), threading.Barrier(2)
    before, behind = ("rule-bounds", "env-seams"), ("frontend-typecheck", "backend-reads")
    assert ran.of(*before, "stock-is-never-negative", "api-client", *behind,
                  rule_bounds=lambda: _meet(both), env_seams=lambda: _meet(both),
                  frontend_typecheck=lambda: _meet(again), backend_reads=lambda: _meet(again)) == 0
    assert ran.alone("stock-is-never-negative") and ran.alone("api-client")
    order = [name for _, name in ran.events]
    assert set(order[:4]) == set(before) and order[4:8] == ["stock-is-never-negative"] * 2 + ["api-client"] * 2
    assert {ran.threads["stock-is-never-negative"], ran.threads["api-client"]} == {ran.ours}


def test_a_line_with_nothing_beside_it_runs_on_the_main_thread(run) -> None:
    """So Ctrl-C ends ``terp verify --only backend-reads`` at once, as it ends any single check."""
    ran = run()
    assert ran.of("rule-bounds", "rule-examples") == 0
    assert set(ran.threads.values()) == {ran.ours}


# --------------------------------------------------------------------------- #
# what a reader gets
# --------------------------------------------------------------------------- #
def test_the_results_stand_in_the_order_of_the_profile(run, capsys) -> None:
    last = threading.Event()
    ran = run()
    names = ("rule-bounds", "env-seams", "locks", "api-client", "frontend-typecheck")
    assert ran.of(*names, env_seams=last.set, locks=lambda: (3, "the lock is stale"),
                  rule_bounds=lambda: _wait(last, "the check behind it did not start")) == 1
    document = json.loads(capsys.readouterr().out)
    assert [check["id"] for check in document["checks"]] == list(names)
    assert not document["ok"]
    assert [(check["id"], check["exit_code"], check["output_tail"]) for check in document["checks"] if not check["ok"]] == [
        ("locks", 3, "the lock is stale")
    ]


def test_with_one_processor_the_checks_run_in_the_order_of_the_profile(run) -> None:
    names = ("rule-bounds", "env-seams", "locks", "backend-reads", "workbench", "api-client", "frontend-typecheck")
    ran = run(1)
    assert ran.of(*names) == 0
    assert ran.events == [(what, name) for name in names for what in ("start", "end")]
    assert set(ran.threads.values()) == {ran.ours}


@pytest.mark.parametrize(("left", "beside"), [(99, False), (100, True)])
def test_where_few_processes_are_allowed_the_checks_run_one_after_another(run, monkeypatch, left, beside) -> None:
    """Three tools at once start more threads than one: a tool that gets none ends, and its check is red."""
    ran = run(4)
    monkeypatch.setattr(cpus, "processes_left", lambda: left, raising=False)
    names = ("rule-bounds", "env-seams", "locks")
    assert ran.of(*names) == 0
    assert (set(ran.threads.values()) != {ran.ours}) == beside
    if not beside:
        assert ran.started() == list(names)


class _Writes(io.StringIO):
    """A stream that remembers each write."""

    def __init__(self) -> None:
        super().__init__()
        self.writes: list[str] = []

    def write(self, text: str) -> int:
        self.writes.append(text)
        return super().write(text)


def test_each_message_is_one_write(run, monkeypatch) -> None:
    """Two lines share the stream: what is written in pieces ends up between another check's words."""
    stream = _Writes()
    monkeypatch.setattr(sys, "stderr", stream)
    assert run().of("locks", "env-seams", "rule-bounds", fmt="text", locks=lambda: (3, "the lock\nis stale"),
                    env_seams=lambda: (0, "note: read this"), rule_bounds=lambda: (0, "no app/ - not applicable")) == 1
    assert sorted(stream.writes[:-1]) == sorted([
        "verify: locks (run locks)\n",
        "verify: locks FAILED (exit 3)\nthe lock\nis stale\n",
        "verify: env-seams (run env-seams)\n",
        "verify: env-seams ok\nnote: read this\n",
        "verify: rule-bounds (run rule-bounds)\n",
        "verify: rule-bounds ok (not applicable)\n",
    ])
    assert stream.writes[-1] == "verify: profile quick is RED\n"


# --------------------------------------------------------------------------- #
# how a run ends early
# --------------------------------------------------------------------------- #
@pytest.fixture(autouse=True)
def _python_answers_ctrl_c() -> Iterator[None]:
    """As in a terminal. A program that runs tests may have set another answer."""
    before = signal.signal(signal.SIGINT, signal.default_int_handler)
    yield
    signal.signal(signal.SIGINT, before)


def _broken_check() -> None:
    raise ValueError("the platform's own mistake")


@pytest.mark.parametrize("processors", [1, 4])
def test_an_error_of_our_own_ends_the_run_and_says_in_which_check(run, processors) -> None:
    ran = run(processors)
    with pytest.raises(ValueError, match="the platform's own mistake") as raised:
        ran.of("env-seams", "rule-bounds", "rule-examples", "api-client", rule_bounds=_broken_check)
    assert "rule-examples" not in ran.started() and "api-client" not in ran.started()
    said = "".join(traceback.format_exception(raised.value))
    assert "in _broken_check" in said
    assert "rule-bounds" in "".join(getattr(raised.value, "__notes__", [])), said


def test_after_an_error_no_check_of_another_line_starts(run, monkeypatch) -> None:
    """The main thread is at its first check until each helper is done with what it was given."""
    given: list[concurrent.futures.Future[Any]] = []
    submit = concurrent.futures.ThreadPoolExecutor.submit

    def noted(*args: Any, **options: Any) -> concurrent.futures.Future[Any]:
        given.append(submit(*args, **options))
        return given[-1]

    at_work = threading.Event()

    def held() -> None:
        at_work.set()
        assert given, "no line runs beside the main thread"
        assert not concurrent.futures.wait(given, PATIENCE).not_done

    def broken() -> None:
        _wait(at_work, "no line runs beside the main thread")
        _broken_check()

    monkeypatch.setattr(concurrent.futures.ThreadPoolExecutor, "submit", noted)
    ran = run(2)
    with pytest.raises(ValueError, match="the platform's own mistake"):
        ran.of("env-seams", "workbench", "rule-bounds", "backend-reads", "locks", env_seams=held, rule_bounds=broken)
    assert sorted(ran.started()) == ["env-seams", "rule-bounds"]


@pytest.mark.parametrize("while_it_waits", [False, True])
def test_after_ctrl_c_the_check_that_runs_ends_and_no_other_one_starts(run, monkeypatch, while_it_waits) -> None:
    """Ctrl-C reaches the main thread at a check of its own, or while it waits for a line beside it."""
    beside, stopping = threading.Event(), threading.Event()
    wait = concurrent.futures.wait

    def noted(*args: Any, **options: Any) -> Any:
        stopping.set()
        return wait(*args, **options)

    def interrupted(*_args: Any) -> None:
        _wait(beside, "no line runs beside the main thread")
        raise KeyboardInterrupt

    def running() -> None:
        beside.set()
        _wait(stopping, "the run did not stop")

    monkeypatch.setattr(concurrent.futures, "wait", noted)
    others = () if while_it_waits else ("workbench", "backend-reads")
    if while_it_waits:
        monkeypatch.setattr(concurrent.futures.Future, "result", interrupted)
    ran = run(2)
    with pytest.raises(KeyboardInterrupt):
        ran.of("env-seams", *others, "rule-bounds", "rule-examples", "api-client", rule_bounds=running,
               env_seams=(lambda: _wait(beside, "no line runs beside the main thread")) if while_it_waits else interrupted)
    assert sorted(ran.started()) == ["env-seams", "rule-bounds"]
    assert ("end", "rule-bounds") in ran.events


#: A program that no signal but the last one ends, in a group of its own as ``backend-reads`` has it. It
#: starts a second one, says that both are there, and ends by itself so that a red test ends too.
_HANGS = """
import signal, subprocess, sys, time
for number in (signal.SIGINT, signal.SIGTERM):
    signal.signal(number, signal.SIG_IGN)
if sys.argv[1] == "first":
    subprocess.Popen([sys.executable, "-c", sys.argv[2], "second"])
else:
    print("both", flush=True)
time.sleep(12)
print("by itself")
"""


#: A signal that comes just before the main thread waits is answered after that wait. So the main thread
#: waits a short time, again and again, where a test sends Ctrl-C at the moment the wait begins.
_SHORT = 0.05


def _wait_for_ctrl_c() -> None:
    for _ in range(int(PATIENCE / _SHORT)):
        time.sleep(_SHORT)


class Hanging:
    """A check whose program hangs. Its two programs hold the end of a pipe while they are there."""

    def __init__(self) -> None:
        self.at_work = threading.Event()
        self.ends: list[tuple[str, int]] = []

    def __call__(self) -> tuple[int, str]:
        with subprocess.Popen(
            [sys.executable, "-c", _HANGS, "first", _HANGS], stdout=subprocess.PIPE, text=True, start_new_session=True,
        ) as program:
            assert program.stdout is not None
            said = ""
            try:  # Ctrl-C reaches the main thread here, from the moment at_work is set
                if program.stdout.readline():  # else it was ended before it could say so
                    self.at_work.set()
                while not select.select([program.stdout], [], [], _SHORT)[0]:
                    pass
                said = program.stdout.read()
            finally:  # the text ends when neither of the two is there any more
                self.ends.append((program.stdout.read() + said, program.wait()))
        return program.returncode, "what a program says that was ended"

    def interrupt(self, *_: Any) -> None:
        _wait(self.at_work, "the check did not start its program")
        signal.raise_signal(signal.SIGINT)


#: How a program of ``Hanging`` ends when the run ends it: neither of the two has said its last word.
_ENDED = ("", -signal.SIGKILL)


@pytest.mark.parametrize("processors", [1, 2])
def test_ctrl_c_ends_a_program_that_hangs_and_what_it_started(run, capsys, processors) -> None:
    """On two processors it runs beside the main thread, on one it is the main thread that waits for it."""
    hanging = Hanging()
    ran = run(processors)
    pressed = threading.Thread(target=lambda: (hanging.at_work.wait(PATIENCE), os.kill(os.getpid(), signal.SIGINT)))
    pressed.start()
    try:
        with pytest.raises(KeyboardInterrupt):
            ran.of("env-seams", "rule-bounds", "rule-examples", rule_bounds=hanging,
                   env_seams=_wait_for_ctrl_c if processors > 1 else lambda: None)
    finally:
        pressed.join()
    assert hanging.ends == [_ENDED], "a program ended by itself"
    assert "rule-examples" not in ran.started()
    said = capsys.readouterr().err
    assert "verify: stopping" in said
    assert "FAILED" not in said, "a check that was ended has no verdict"


def test_a_program_that_starts_while_the_run_stops_is_ended_too(run) -> None:
    """A rule check whose shared look gave nothing starts a look of its own."""
    hanging, again = Hanging(), Hanging()
    ran = run(2)
    with pytest.raises(KeyboardInterrupt):
        ran.of("env-seams", "rule-bounds", rule_bounds=lambda: (hanging(), again())[1], env_seams=hanging.interrupt)
    assert hanging.ends + again.ends == [_ENDED] * 2


def test_a_program_that_was_started_while_we_looked_is_ended_too(monkeypatch) -> None:
    """The one that started it is ended, so it has no parent of ours to find it by any more."""
    source = """
import subprocess, sys
input()
subprocess.Popen([sys.executable, "-c", "import time; print('there', flush=True); time.sleep(12); print('by itself')"])
input()
"""
    look = programs._processes
    with (
        programs.ending_what_runs(threading.Event(), lambda _: None) as end,
        subprocess.Popen([sys.executable, "-c", source], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as first,
    ):

        def look_too_early() -> list[tuple[int, int]]:
            monkeypatch.setattr(programs, "_processes", look)
            seen = look()
            print(file=first.stdin, flush=True)
            assert first.stdout.readline() == "there\n"
            return seen

        monkeypatch.setattr(programs, "_processes", look_too_early)
        end()
        assert first.stdout.read() == "", "the second one went on and ended by itself"


def test_an_error_of_our_own_ends_a_program_that_hangs(run) -> None:
    hanging = Hanging()

    def broken() -> None:
        _wait(hanging.at_work, "no line runs beside the main thread")
        _broken_check()

    with pytest.raises(ValueError, match="the platform's own mistake"):
        run(2).of("env-seams", "rule-bounds", rule_bounds=hanging, env_seams=broken)
    assert hanging.ends == [_ENDED], "a program ended by itself"


def test_a_second_ctrl_c_ends_the_process_at_once(run, monkeypatch) -> None:
    """Also when what still runs is no program and cannot be ended."""
    ended, codes = threading.Event(), []
    beside = threading.Event()

    def exits(code: int) -> None:
        codes.append(code)
        ended.set()

    def stuck() -> None:
        beside.set()
        ended.wait(5)

    def pressed_twice() -> None:
        _wait(beside, "no line runs beside the main thread")
        try:
            signal.raise_signal(signal.SIGINT)
        finally:
            with pytest.raises(KeyboardInterrupt):
                signal.raise_signal(signal.SIGINT)

    monkeypatch.setattr(os, "_exit", exits)
    with pytest.raises(KeyboardInterrupt):
        run(2).of("env-seams", "rule-bounds", rule_bounds=stuck, env_seams=pressed_twice)
    assert codes == [130]


def test_a_program_that_was_there_before_the_run_goes_on(run) -> None:
    with subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE, text=True) as before:
        hanging = Hanging()
        with pytest.raises(KeyboardInterrupt):
            run(2).of("env-seams", "rule-bounds", rule_bounds=hanging, env_seams=hanging.interrupt)
        before.communicate("\n", timeout=PATIENCE)
    assert (before.returncode, hanging.ends) == (0, [_ENDED])


@pytest.mark.parametrize("there_is_a_proc", [True, False])
def test_each_process_is_found_with_its_parent(tmp_path, there_is_a_proc) -> None:
    """macOS has no ``/proc``; there ``ps`` says it."""
    found = programs._processes(*([] if there_is_a_proc else [tmp_path]))
    assert (os.getpid(), os.getppid()) in found
    assert 1 in {process for process, _ in found}, "only the processes of this terminal"


def test_the_run_stops_before_its_programs_end(monkeypatch) -> None:
    """Else the check whose program was ended says that it failed."""
    stopping, seen = threading.Event(), []
    monkeypatch.setattr(os, "kill", lambda *_: seen.append(stopping.is_set()))
    with pytest.raises(KeyboardInterrupt), programs.ending_what_runs(stopping, lambda _: None):
        with subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE, text=True) as program:
            try:
                signal.raise_signal(signal.SIGINT)
            finally:
                program.communicate("\n", timeout=PATIENCE)
    assert seen == [True, True], "halted, then ended"


def test_who_asks_for_a_run_keeps_its_own_way_with_ctrl_c(run) -> None:
    """A run in another program's process leaves that program's answer to Ctrl-C as it is, and Python's own returns."""
    asked: list[Any] = []

    def seen() -> None:
        asked.append(signal.getsignal(signal.SIGINT))

    assert run().of("env-seams", env_seams=seen) == 0
    assert asked[0] is not signal.default_int_handler
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    assert run().of("env-seams", env_seams=seen) == 0
    assert asked[1] is signal.SIG_IGN is signal.getsignal(signal.SIGINT)


# --------------------------------------------------------------------------- #
# the table and the profiles
# --------------------------------------------------------------------------- #
#: What runs an app's own tests or commands, writes in the project, or uses every processor itself.
_ALONE = {
    "platform-install", "api-client", "backend-tests", "decision-examples", "frontend-tests", "frontend-screens",
    "diff-mutation", "frontend-diff-mutation", "api-docs-drift", "conformance",
}


def test_every_check_stands_in_one_line_or_runs_alone() -> None:
    known = {check.id for checks in PROFILES.values() for check in checks}
    listed = [name for line in _table().values() for name in line]
    assert len(listed) == len(set(listed)), "a check stands in two lines"
    assert set(listed) == known - _ALONE


def test_the_line_of_this_process_comes_first() -> None:
    """The main thread takes the first line there is, and what works in this process must be on it."""
    assert next(iter(_table())) == "here"


def test_no_two_npm_scripts_are_in_different_lines() -> None:
    """An app may have added a step to one of its scripts that writes what another one reads."""
    scripts = {
        check.id for checks in PROFILES.values() for check in checks
        if check.command.startswith("npm --prefix frontend run")
    }
    assert scripts == set(_table()["frontend"])


def test_quick_keeps_its_order() -> None:
    assert [check.id for check in PROFILES["quick"]] == [
        "platform-install", "rule-bounds", "rule-examples", "env-seams", "workbench", "deployment", "locks",
        "generated", "deploy-safety", "production-readiness", "architecture", "package-boundaries",
        "backend-calls", "backend-reads", "frontend-boundaries", "routes-drift", "api-contract", "api-client",
        "frontend-typecheck",
    ]


@pytest.mark.parametrize("profile", ["full", "release"])
def test_the_static_checks_come_first_then_the_tests_then_mutation(profile) -> None:
    order = [check.id for check in PROFILES[profile]]
    static = order[1:order.index("api-client")]
    assert order[0] == "platform-install"
    assert set(static).isdisjoint(_ALONE), "one stretch holds every static check"
    behind = [
        "api-client", "frontend-typecheck", "frontend-build", "backend-tests", "decision-examples",
        "frontend-tests", "frontend-screens", "diff-mutation", "frontend-diff-mutation",
    ]
    if profile == "release":
        behind += ["api-docs-drift", "conformance"]
    assert order[len(static) + 1:] == behind
    assert "decisions" in static
