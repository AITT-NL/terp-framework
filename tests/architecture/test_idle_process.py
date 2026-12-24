"""An idle worker or scheduler gives its memory back (ADR 0262).

``terp jobs worker --forever`` and ``terp jobs scheduler`` build the whole app to learn whether
there is work. Where there is none (ADR 0227), the command replaces its process, under the same
process id, by a small one that only writes the heartbeat:

* **the small process** (``terp/cli/_idle_process.py``) writes the record ``Heartbeat`` writes,
  says a failed write once, and takes the heartbeat with it when it is stopped;
* **the hand-over** (``terp.cli.idle``) leaves no moment without a heartbeat and loses no stop,
  happens for the command line alone, and falls back to the loop where it cannot be done;
* **the two commands**, run as real processes.
"""

from __future__ import annotations

import ast
import inspect
import json
import logging
import os
import pathlib
import runpy
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable

import pytest

import terp.cli
from terp.arch.deployment.generator import HEARTBEAT_PROBE
from terp.cli import main, run_scheduler_command, run_worker_command
from terp.cli.heartbeat import SCHEDULER_BEAT_SECONDS, SCHEDULER_STALE_AFTER, Heartbeat
from terp.core import ScheduleCatalog

_SMALL = pathlib.Path(terp.cli.__file__).with_name("_idle_process.py")
_STOPS = {signal.SIGTERM, signal.SIGINT}

_WORKER_FAREWELL = (
    "outbox worker idled until stopped: terp-cap-outbox is not installed, "
    "so there was no outbox to drain"
)
_SCHEDULER_FAREWELL = "scheduler idled until stopped: no schedule declared"

#: An app with no job and no schedule, in an environment without the outbox capability.
_IDLE_APP = """\
import sys

from terp.core import create_app

sys.modules["terp.capabilities.outbox"] = None


def build():
    return create_app([])
"""


# --------------------------------------------------------------------------- #
# the small process                                                             #
# --------------------------------------------------------------------------- #
class _Waits:
    """Stands in for ``signal.sigtimedwait``: *beats* pauses run out, then a stop arrives.

    ``at`` holds what to do at a pause, by its number from 1.
    """

    def __init__(self, beats: int, at: dict[int, Callable[[], None]] | None = None) -> None:
        self.beats, self.at = beats, at or {}
        self.pauses: list[tuple[set[int], float]] = []

    def __call__(self, signals: set[int], timeout: float) -> object:
        self.pauses.append((set(signals), timeout))
        self.at.get(len(self.pauses), lambda: None)()
        return None if len(self.pauses) <= self.beats else object()


def _run_small(
    monkeypatch: pytest.MonkeyPatch, waits: _Waits, path: pathlib.Path, *, role: str = "worker"
) -> None:
    """Run the small process's file in this process, as its command line would."""
    assert _SMALL.is_file(), "there is no small process to become"
    monkeypatch.setattr(signal, "sigtimedwait", waits, raising=False)
    monkeypatch.setattr(sys, "argv", [str(_SMALL), role, str(path), "60.0", "2.5", "goodbye"])
    runpy.run_path(str(_SMALL), run_name="__main__")


def test_the_small_process_writes_the_record_a_heartbeat_writes(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "terp-worker.heartbeat"
    heartbeat = Heartbeat("worker", stale_after=60.0, path=path)
    heartbeat.beat()
    first = json.loads(path.read_text(encoding="utf-8"))
    seen: list[dict[str, object]] = []
    probed: list[subprocess.CompletedProcess[str]] = []

    def look() -> None:
        seen.append(json.loads(path.read_text(encoding="utf-8")))
        env = {**os.environ, "TMPDIR": str(tmp_path), "TEMP": str(tmp_path), "TMP": str(tmp_path)}
        probed.append(
            subprocess.run(
                [sys.executable, "-c", HEARTBEAT_PROBE, "worker"],
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
            )
        )
        assert [entry.name for entry in tmp_path.iterdir()] == [path.name], "no partial file"

    before = time.time()
    waits = _Waits(beats=2, at={3: look})
    _run_small(monkeypatch, waits, path)
    (record,) = seen
    assert [(key, type(value)) for key, value in record.items()] == [
        (key, type(value)) for key, value in first.items()
    ]
    assert record | {"at": 0} == first | {"at": 0, "beats": 3}, "and beats counts on"
    assert before - 0.001 <= record["at"] <= time.time() + 0.001
    assert probed[0].returncode == 0, probed[0].stderr
    assert waits.pauses == [(_STOPS, 2.5)] * 3, "it waits first: its predecessor has just beaten"
    assert not path.exists(), "the heartbeat goes with the process"
    assert capfd.readouterr().out == "goodbye\n"


def test_the_small_process_says_once_that_it_cannot_write(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """As ``Heartbeat.beat`` does: once per failure, and once when it can write again."""
    home, away = tmp_path / "home", tmp_path / "away"
    home.mkdir()
    path = home / "terp-worker.heartbeat"
    Heartbeat("worker", stale_after=60.0, path=path).beat()
    said: list[str] = []

    def note() -> None:
        said.append(capfd.readouterr().err)

    def leave() -> None:
        note()
        home.rename(away)

    def back() -> None:
        note()
        away.rename(home)

    # Beat 2 and 3 fail, 4 writes, 5 fails again.
    _run_small(monkeypatch, _Waits(beats=4, at={1: leave, 3: back, 4: leave, 5: note}), path)
    cannot, again = f"the worker heartbeat could not be written to {path} (", "is written to"
    assert said[0] == ""
    assert said[1].count("\n") == 1 and said[1].startswith(cannot), said[1]
    assert "its healthcheck will report it unhealthy until it can" in said[1]
    assert said[2] == f"the worker heartbeat {again} {path} again\n"
    assert said[3].count("\n") == 1 and said[3].startswith(cannot), said[3]


def test_the_small_process_does_not_repeat_what_the_process_before_it_said(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """No heartbeat on disk means the beat before the hand-over failed, and said so."""
    path = tmp_path / "missing" / "terp-worker.heartbeat"
    _run_small(monkeypatch, _Waits(beats=2, at={2: path.parent.mkdir}), path)
    assert capfd.readouterr().err == f"the worker heartbeat is written to {path} again\n"


def test_the_small_process_goes_on_when_nobody_can_read_what_it_says(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both outputs are closed, so Python has no stream for them and the system refuses a write."""

    def refuse(_descriptor: int, _text: bytes) -> int:
        raise OSError(9, "Bad file descriptor")

    home, away = tmp_path / "home", tmp_path / "away"
    home.mkdir()
    path = home / "terp-worker.heartbeat"
    Heartbeat("worker", stale_after=60.0, path=path).beat()
    monkeypatch.setattr(os, "write", refuse)
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    at = {1: lambda: home.rename(away), 2: lambda: away.rename(home)}
    waits, ended = _Waits(beats=2, at=at), None
    try:
        _run_small(monkeypatch, waits, path)
    except AttributeError as exc:
        ended = exc
    assert ended is None, "a message nobody can read ended the process"
    assert len(waits.pauses) == 3
    assert not path.exists()


def test_a_stop_takes_a_partial_file_along(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A beat that wrote its partial file and could not move it into place leaves one."""
    path = tmp_path / "terp-worker.heartbeat"
    path.mkdir()  # a file cannot replace a directory
    left: list[list[str]] = []
    look = {2: lambda: left.append(sorted(entry.name for entry in tmp_path.iterdir()))}
    _run_small(monkeypatch, _Waits(beats=1, at=look), path)
    assert left == [[path.name, f"{path.name}.{os.getpid()}.tmp"]]
    assert [entry.name for entry in tmp_path.iterdir()] == [path.name]


def test_the_small_process_imports_four_small_modules() -> None:
    """Every import is memory for as long as the app runs, `json` alone about a megabyte, and
    the file runs with neither Terp nor anything installed on its path."""
    assert _SMALL.is_file(), "there is no small process to become"
    tree = ast.parse(_SMALL.read_text(encoding="utf-8"))
    imports = [node for node in ast.walk(tree) if isinstance(node, ast.Import | ast.ImportFrom)]
    assert all(isinstance(node, ast.Import) for node in imports)
    names = {alias.name for node in imports for alias in node.names}
    assert names == {"os", "signal", "sys", "time"}


# --------------------------------------------------------------------------- #
# the hand-over                                                                 #
# --------------------------------------------------------------------------- #
class _Replaced(Exception):
    """What a test's ``os.execv`` raises: the real one never returns."""


class _StopAfter(threading.Event):
    """A stop event that is set after *pauses* pauses, without waiting them out."""

    def __init__(self, pauses: int) -> None:
        super().__init__()
        self.left, self.waited = pauses, []

    def wait(self, timeout: float | None = None) -> bool:
        self.waited.append(timeout)
        self.left -= 1
        if self.left == 0:
            self.set()
        return self.is_set()


class _Engine:
    """A scheduler that records what it was given and returns at once."""

    names: tuple[str, ...] = ()

    def register_all(self, catalog: ScheduleCatalog) -> None:
        self.names = catalog.names()

    def start(self) -> None:
        return None


def _write_app(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> dict[str, object]:
    """An app without work under *name*, and the arguments both commands take for it."""
    monkeypatch.setitem(sys.modules, "terp.capabilities.outbox", None)
    monkeypatch.setattr("terp.cli.jobs._default_scheduler", _Engine)  # a real one would block
    (tmp_path / f"{name}.py").write_text(_IDLE_APP, encoding="utf-8")
    sys.modules.pop(name, None)
    return {
        "app_ref": f"{name}:build",
        "app_root": tmp_path,
        "heartbeat_path": tmp_path / "beat",
    }


def _handing_over(command: Callable[..., str], **arguments: object) -> str:
    assert "hand_over" in inspect.signature(command).parameters, "the command cannot be told to"
    if command is run_worker_command:
        arguments = {"forever": True, "poll_seconds": 2.5, **arguments}
    return command(**arguments, hand_over=True)


def _never(*_arguments: object) -> None:
    raise AssertionError("this process was replaced")


_COMMANDS = pytest.mark.parametrize(
    ("command", "role", "stale_after", "every", "farewell"),
    [
        (run_worker_command, "worker", 60.0, 2.5, _WORKER_FAREWELL),
        (
            run_scheduler_command,
            "scheduler",
            SCHEDULER_STALE_AFTER,
            SCHEDULER_BEAT_SECONDS,
            _SCHEDULER_FAREWELL,
        ),
    ],
    ids=["worker", "scheduler"],
)


@_COMMANDS
def test_the_hand_over_leaves_a_fresh_heartbeat_and_holds_a_stop_back(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    command: Callable[..., str],
    role: str,
    stale_after: float,
    every: float,
    farewell: str,
) -> None:
    arguments = _write_app(tmp_path, monkeypatch, f"handing_{role}")
    path = arguments["heartbeat_path"]
    seen: list[tuple[str, list[str], dict[str, object], set[int]]] = []

    def execv(program: str, argv: list[str]) -> None:
        held = signal.pthread_sigmask(signal.SIG_BLOCK, ())
        seen.append((program, argv, json.loads(path.read_text(encoding="utf-8")), held))
        raise _Replaced

    monkeypatch.setattr(os, "execv", execv)
    before = signal.pthread_sigmask(signal.SIG_BLOCK, ())
    replaced = False
    try:
        _handing_over(command, **arguments, stop=_StopAfter(1))
    except _Replaced:
        replaced = True
    assert replaced, "an idle command line keeps the whole app in memory"
    ((program, argv, beat, held),) = seen
    assert program == sys.executable
    assert argv == [
        sys.executable,
        "-I",
        "-S",
        str(_SMALL),
        role,
        str(path),
        str(stale_after),
        str(every),
        farewell,
    ]
    assert beat["beats"] == 1 and beat["role"] == role and beat["stale_after"] == stale_after
    assert _STOPS <= held, "a stop that arrives now waits for the small process"
    assert signal.pthread_sigmask(signal.SIG_BLOCK, ()) == before


@_COMMANDS
def test_a_call_from_python_keeps_its_process(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    command: Callable[..., str],
    role: str,
    stale_after: float,
    every: float,
    farewell: str,
) -> None:
    """Only the command line owns its process. Whoever calls the function keeps the loop."""
    monkeypatch.setattr(os, "execv", _never)
    arguments = _write_app(tmp_path, monkeypatch, f"calling_{role}")
    if command is run_worker_command:
        arguments |= {"forever": True, "poll_seconds": every}
    stop = _StopAfter(2)
    assert command(**arguments, stop=stop) == farewell
    assert stop.waited == [every, every]
    offered = inspect.signature(command).parameters.get("hand_over")
    assert offered is not None and offered.default is False


@pytest.mark.parametrize("command", ["worker", "scheduler"])
def test_the_command_line_hands_its_process_over(
    monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    given: dict[str, object] = {}

    def run(**arguments: object) -> str:
        given.update(arguments)
        return "done"

    monkeypatch.setattr(f"terp.cli.run_{command}_command", run)
    main(["jobs", command])
    assert given.get("hand_over") is True


@pytest.mark.parametrize("missing", ["sigtimedwait", "executable", "file", "library"])
def test_where_a_process_cannot_be_replaced_it_idles_in_place(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    missing: str,
) -> None:
    """Windows starts a second process instead, and neither it nor macOS can wait for a signal
    with a time limit; and an embedded Python may not know its own program. An image can ship only
    compiled files, or a Python that finds its library through PYTHONHOME, which the small process
    does not read. There the ``exec`` succeeds and the small process ends at once, for ever."""
    monkeypatch.setattr(os, "execv", _never)
    if missing == "sigtimedwait":
        monkeypatch.delattr(signal, "sigtimedwait", raising=False)
    elif missing == "executable":
        monkeypatch.setattr(sys, "executable", None)
    elif missing == "file":
        monkeypatch.setattr("terp.cli.idle.__file__", str(tmp_path / "idle.pyc"))
    else:
        monkeypatch.setenv("PYTHONHOME", sys.base_prefix)
    stop = _StopAfter(2)
    with caplog.at_level(logging.WARNING, logger="terp.cli"):
        arguments = _write_app(tmp_path, monkeypatch, f"in_place_{missing}")
        assert _handing_over(run_worker_command, **arguments, stop=stop) == _WORKER_FAREWELL
    assert stop.waited == [2.5, 2.5]
    assert [r for r in caplog.records if r.name.startswith("terp.cli")] == []


def test_a_command_started_without_outputs_hands_over_as_well(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Python has no stream for an output that is closed when it starts."""

    def execv(_program: str, _argv: list[str]) -> None:
        raise _Replaced

    monkeypatch.setattr(os, "execv", execv)
    arguments = _write_app(tmp_path, monkeypatch, "without_outputs")
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    ended = None
    try:
        _handing_over(run_worker_command, **arguments, stop=_StopAfter(1))
    except (_Replaced, AttributeError) as exc:
        ended = exc
    assert isinstance(ended, _Replaced), "a missing output ended the command"


def test_a_refused_hand_over_is_said_once_and_it_idles_in_place(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def refuse(_program: str, _argv: list[str]) -> None:
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(os, "execv", refuse)
    before = signal.pthread_sigmask(signal.SIG_BLOCK, ())
    stop = _StopAfter(2)
    with caplog.at_level(logging.WARNING, logger="terp.cli"):
        arguments = _write_app(tmp_path, monkeypatch, "refused_hand_over")
        assert _handing_over(run_worker_command, **arguments, stop=stop) == _WORKER_FAREWELL
    assert stop.waited == [2.5, 2.5]
    (warning,) = [r.getMessage() for r in caplog.records if r.name.startswith("terp.cli")]
    assert "terp jobs worker" in warning and "Operation not permitted" in warning
    assert signal.pthread_sigmask(signal.SIG_BLOCK, ()) == before, "a stop reaches it again"
    assert not arguments["heartbeat_path"].exists()


def test_a_process_already_told_to_stop_is_not_replaced(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(os, "execv", _never)
    stop = threading.Event()
    stop.set()
    arguments = _write_app(tmp_path, monkeypatch, "already_stopped")
    assert _handing_over(run_worker_command, **arguments, stop=stop) == _WORKER_FAREWELL
    assert not arguments["heartbeat_path"].exists()


def test_a_pause_below_zero_is_no_pause(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An idle worker takes ``--poll-seconds -1`` for no pause. The small process cannot wait for
    less than nothing: it would end, and be started again, for ever."""
    given: list[str] = []

    def execv(_program: str, argv: list[str]) -> None:
        given.extend(argv)
        raise _Replaced

    monkeypatch.setattr(os, "execv", execv)
    arguments = _write_app(tmp_path, monkeypatch, "no_pause") | {"poll_seconds": -1.0}
    with pytest.raises(_Replaced):
        _handing_over(run_worker_command, **arguments, stop=_StopAfter(1))
    assert float(given[-2]) == 0.0


_WORKING_APP = """\
from sqlmodel import Field, SQLModel

from terp.capabilities.outbox import OutboxJobQueue
from terp.core import BaseSchema, ControlPlane, JobCatalog, JobDefinition, Misfire
from terp.core import ScheduleCatalog, ScheduleDefinition, create_app
from terp.core._internal.engine import get_engine


class Payload(BaseSchema):
    label: str | None = Field(default=None, max_length=50)


JOB = JobDefinition(name="sync.pull", payload_schema=Payload, handler=lambda ctx, payload: None)
SCHEDULE = ScheduleDefinition(name="sync.nightly", job=JOB, cron="0 2 * * *", misfire=Misfire.SKIP)


def build():
    app = create_app(
        [],
        control_plane=ControlPlane(jobs=JobCatalog([JOB]), schedules=ScheduleCatalog([SCHEDULE])),
        job_queue=OutboxJobQueue(),
    )
    SQLModel.metadata.create_all(get_engine())
    return app
"""


def test_an_app_with_work_is_never_handed_over(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from terp.core._internal.engine import reset_engine
    from terp.core.config import settings

    monkeypatch.setattr(os, "execv", _never)
    monkeypatch.setattr(settings, "DATABASE_URL", f"sqlite:///{(tmp_path / 'work.db').as_posix()}")
    (tmp_path / "working_app.py").write_text(_WORKING_APP, encoding="utf-8")
    sys.modules.pop("working_app", None)
    engine = _Engine()
    monkeypatch.setattr("terp.cli.jobs._default_scheduler", lambda: engine)
    reset_engine()
    try:
        app = {
            "app_ref": "working_app:build",
            "app_root": tmp_path,
            "heartbeat_path": tmp_path / "beat",
        }
        drained = _handing_over(run_worker_command, **app, stop=_StopAfter(1))
        assert drained.startswith("outbox worker stopped after 1 pass(es)")
        fired = _handing_over(run_scheduler_command, **app)
        assert fired == "scheduler stopped; 1 schedule(s) registered: sync.nightly"
        assert engine.names == ("sync.nightly",)
    finally:
        reset_engine()


# --------------------------------------------------------------------------- #
# the two commands, as processes of their own                                   #
# --------------------------------------------------------------------------- #
class _Running:
    """``terp jobs <role>`` in a process of its own, over a database nobody serves."""

    def __init__(self, tmp_path: pathlib.Path, role: str, *, app: str = "") -> None:
        self.role, self.home = role, tmp_path / "tmp"
        self.home.mkdir()
        self.path = self.home / f"terp-{role}.heartbeat"
        quick = "import terp.cli.jobs\n\nterp.cli.jobs.SCHEDULER_BEAT_SECONDS = 0.2\n"
        (tmp_path / "idle_app.py").write_text(_IDLE_APP + quick + app, encoding="utf-8")
        home = str(self.home)
        self.process = subprocess.Popen(
            [
                sys.executable,
                "-c",
                "from terp.cli import main; main()",
                "jobs",
                role,
                "--app",
                "idle_app:build",
                "--app-root",
                str(tmp_path),
                *(["--forever", "--poll-seconds", "0.2"] if role == "worker" else []),
            ],
            env={
                **os.environ,
                "TMPDIR": home,
                "TEMP": home,
                "TMP": home,
                "ENVIRONMENT": "local",
                "DATABASE_URL": "postgresql+psycopg://nobody:nothing@127.0.0.1:9/none",
            },
            cwd=tmp_path,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

    def beat(self, *, after: int) -> dict[str, object]:
        """The first heartbeat past *after* beats, every one before it read whole."""
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline and self.process.poll() is None:
            if self.path.exists():
                record = json.loads(self.path.read_text(encoding="utf-8"))
                if record["beats"] > after:
                    return record
            time.sleep(0.02)
        self.process.kill()
        out, err = self.process.communicate()
        raise AssertionError(f"no beat after {after} (exit {self.process.returncode}): {out}{err}")

    def stopped(self, *, by: int | None) -> tuple[int, str, str]:
        if by is not None:
            self.process.send_signal(by)
        try:
            out, err = self.process.communicate(timeout=60)
        finally:
            self.process.kill()
        return self.process.returncode, out, err


@pytest.mark.parametrize(
    ("role", "number", "farewell"),
    [
        ("worker", signal.SIGTERM, _WORKER_FAREWELL),
        ("worker", signal.SIGINT, _WORKER_FAREWELL),
        ("scheduler", signal.SIGTERM, _SCHEDULER_FAREWELL),
    ],
    ids=["worker-term", "worker-int", "scheduler-term"],
)
def test_an_idle_command_becomes_the_small_process_and_stops_cleanly(
    tmp_path: pathlib.Path, role: str, number: int, farewell: str
) -> None:
    running = _Running(tmp_path, role)
    beat = running.beat(after=2)
    command = pathlib.Path(f"/proc/{running.process.pid}/cmdline")
    line = command.read_text(encoding="utf-8").split("\0") if command.exists() else None
    code, out, err = running.stopped(by=number)
    assert beat["pid"] == running.process.pid and beat["role"] == role
    if line is not None:
        assert line[1:5] == ["-I", "-S", str(_SMALL), role], f"it is still {line}"
    assert code == 0, err
    assert out.splitlines()[-1] == farewell
    assert f"terp jobs {role} idles: " in out + err
    assert list(running.home.iterdir()) == [], "the heartbeat goes with the process"


def test_what_was_written_before_the_hand_over_is_not_lost(tmp_path: pathlib.Path) -> None:
    """``exec`` drops what a log handler and the two output streams still hold. This app logs to a
    file, through a handler that keeps its records together, and to nothing else."""
    writing = """

import logging.config

logging.config.dictConfig(
    {
        "version": 1,
        "disable_existing_loggers": False,
        "handlers": {
            "file": {"class": "logging.FileHandler", "filename": "app.log"},
            "together": {
                "class": "logging.handlers.MemoryHandler",
                "capacity": 100,
                "target": "file",
            },
        },
        "root": {"handlers": ["together"]},
    }
)


def build():
    app = create_app([])
    print("printed while the app was built")
    sys.stderr.write("written without the end of a line")
    return app
"""
    running = _Running(tmp_path, "worker", app=writing)
    running.beat(after=2)
    code, out, err = running.stopped(by=signal.SIGTERM)
    assert code == 0, err
    assert out.splitlines() == ["printed while the app was built", _WORKER_FAREWELL]
    assert "written without the end of a line" in err
    assert "terp jobs worker idles: " in (tmp_path / "app.log").read_text(encoding="utf-8")


#: Code an app adds so that a stop arrives in the middle of the hand-over.
_STOPPED_DURING = {
    # The small process needs a moment to start. A stop that arrives before it listens would
    # end it with the signal's own exit code, and leave the heartbeat behind.
    "the-exec": """

import os
import signal

replace = os.execv


def execv(program, argv):
    os.kill(os.getpid(), signal.SIGTERM)
    replace(program, argv)


os.execv = execv
""",
    # A signal is blocked for one thread. Where the app started another, the system gives the
    # stop to that one, and the process has to notice before it is replaced.
    "the-last-beat-beside-another-thread": """

import os
import signal
import threading
import time

from terp.cli.heartbeat import Heartbeat

threading.Thread(target=time.sleep, args=(600,), daemon=True).start()
taken, wake = os.pipe()
os.set_blocking(wake, False)
signal.set_wakeup_fd(wake)
beat = Heartbeat.beat


def beat_and_be_stopped(heartbeat):
    beat(heartbeat)
    os.kill(os.getpid(), signal.SIGTERM)
    os.read(taken, 1)  # returns once the other thread has taken the stop


Heartbeat.beat = beat_and_be_stopped
""",
}


@pytest.mark.parametrize("app", _STOPPED_DURING.values(), ids=_STOPPED_DURING)
def test_a_stop_in_the_middle_of_the_hand_over_is_not_lost(
    tmp_path: pathlib.Path, app: str
) -> None:
    running = _Running(tmp_path, "worker", app=app)
    try:
        code, out, err = running.stopped(by=None)
    except subprocess.TimeoutExpired:
        code, out, err = None, "", "it is still running: the stop was lost"
    assert code == 0, err
    assert out.splitlines()[-1] == _WORKER_FAREWELL
    assert list(running.home.iterdir()) == []


def test_an_idle_command_that_cannot_write_its_heartbeat_lives_and_recovers(
    tmp_path: pathlib.Path,
) -> None:
    """The directory goes while the app is built, after the command chose the heartbeat's path."""
    leaving = """

def build():
    import os

    os.rmdir(os.environ["TMPDIR"])
    return create_app([])
"""
    running = _Running(tmp_path, "worker", app=leaving)
    deadline = time.monotonic() + 120
    while running.home.exists() and running.process.poll() is None:
        assert time.monotonic() < deadline, "the app was never built"
        time.sleep(0.02)
    time.sleep(1.5)  # some beats that fail
    assert running.process.poll() is None, "it lives without a heartbeat"
    running.home.mkdir()
    beat = running.beat(after=2)
    code, _out, err = running.stopped(by=signal.SIGTERM)
    assert code == 0, err
    assert beat["pid"] == running.process.pid
    assert err.count("could not be written") == 1, err
    assert err.splitlines()[-1] == f"the worker heartbeat is written to {running.path} again"


#: Code an app adds that has a signal sent to it, or expects one: a name, the code, and the signal
#: that somebody else sends.
_SIGNALS: dict[str, tuple[str, str | None]] = {
    # What a sampling profiler does. ``exec`` keeps the timer and takes the handler away.
    "a-timer": (
        """

import signal

signal.signal(signal.SIGALRM, lambda *_: None)
signal.setitimer(signal.ITIMER_REAL, 0.1, 0.1)
""",
        None,
    ),
    # Python's own list of handlers does not show this one.
    "a-stack-dump": (
        """

import faulthandler
import signal
import sys

faulthandler.register(signal.SIGUSR1, file=sys.stderr)
""",
        "SIGUSR1",
    ),
    "a-handler-of-the-app": (
        """

import signal

signal.signal(signal.SIGHUP, lambda *_: None)
""",
        "SIGHUP",
    ),
}


@pytest.mark.parametrize(("app", "sent"), _SIGNALS.values(), ids=_SIGNALS)
def test_a_signal_the_app_handled_does_not_end_the_small_process(
    tmp_path: pathlib.Path, app: str, sent: str | None
) -> None:
    running = _Running(tmp_path, "worker", app=app)
    beats = running.beat(after=2)["beats"]
    if sent is not None:
        running.process.send_signal(getattr(signal, sent))
    running.beat(after=beats + 5)
    code, out, err = running.stopped(by=signal.SIGTERM)
    assert code == 0, err
    assert out.splitlines()[-1] == _WORKER_FAREWELL
    assert list(running.home.iterdir()) == []


def test_an_idle_command_whose_stderr_nobody_reads_lives_and_recovers(
    tmp_path: pathlib.Path,
) -> None:
    """A heartbeat that cannot be written, and nobody there to be told."""
    running = _Running(tmp_path, "worker")
    beats = running.beat(after=2)["beats"]
    running.process.stderr.close()
    away = tmp_path / "away"
    running.home.rename(away)
    time.sleep(1.5)  # some beats that fail
    assert running.process.poll() is None, "it lives without a heartbeat"
    away.rename(running.home)
    running.beat(after=beats + 2)
    code, out, _err = running.stopped(by=signal.SIGTERM)
    assert code == 0, "and what could not be said does not change how it ends"
    assert out.splitlines()[-1] == _WORKER_FAREWELL
    assert list(running.home.iterdir()) == []
