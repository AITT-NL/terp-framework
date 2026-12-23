"""``terp jobs`` CLI: the external-scheduler trigger + the generated catalog listing (ADR 0043).

Proves ``terp jobs run`` builds the app, resolves a job by name, validates its JSON payload,
and runs it through the typed ``enqueue`` chokepoint (fail closed on an unknown job or bad
JSON), and that ``terp jobs list`` / ``terp inspect jobs`` render the live control-plane
catalog — generated, so the listing cannot drift from what the app actually runs.
"""

from __future__ import annotations

import importlib
import json
import logging
import pathlib
import signal
import sys
import threading
import tomllib
import types
from collections.abc import Iterator

import pytest

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_CLI_SRC = _REPO_ROOT / "packages" / "backend" / "cli" / "src"
sys.path.insert(0, str(_CLI_SRC))

from terp.cli import (
    main,
    render_jobs,
    run_job_command,
    run_scheduler_command,
    run_worker_command,
)

_APP_MODULE = """\
from sqlmodel import Field

from terp.core import (
    BaseSchema,
    ControlPlane,
    JobCatalog,
    JobContext,
    JobDefinition,
    create_app,
)

executed: list[str] = []


class Payload(BaseSchema):
    label: str = Field(max_length=50)


def _handler(ctx: JobContext, payload: Payload) -> None:
    executed.append(payload.label)


JOB = JobDefinition(name="docs.create", payload_schema=Payload, handler=_handler)


def build():
    return create_app([], control_plane=ControlPlane(jobs=JobCatalog([JOB])))


app = build()
"""

_PLANE_MODULE = """\
import uuid

from sqlmodel import Field

from terp.core import (
    BaseSchema,
    ControlPlane,
    JobCatalog,
    JobContext,
    JobDefinition,
    JobVisibility,
)


class Payload(BaseSchema):
    label: str = Field(max_length=50)


def _handler(ctx: JobContext, payload: Payload) -> None:
    return None


JOB = JobDefinition(
    name="sync.customers.pull",
    payload_schema=Payload,
    handler=_handler,
    queue="sync",
    visibility=JobVisibility.INTERNAL,
)
control_plane = ControlPlane(
    jobs=JobCatalog([JOB]),
    job_system_actor_id=uuid.UUID("00000000-0000-0000-0000-0000000000aa"),
)
EMPTY = ControlPlane()
UNSTAMPED = ControlPlane(jobs=JobCatalog([JOB]))
"""


_WORKER_APP_MODULE = """\
from sqlmodel import Field, SQLModel

from terp.core import (
    BaseSchema,
    ControlPlane,
    JobCatalog,
    JobContext,
    JobDefinition,
    create_app,
    enqueue,
)
from terp.core._internal.engine import get_engine
from terp.core._internal.session_guard import WriteGuardedSession

from terp.capabilities.outbox import OutboxJobQueue

drained: list[str] = []


class Payload(BaseSchema):
    label: str = Field(max_length=50)


def _handler(ctx: JobContext, payload: Payload) -> None:
    drained.append(payload.label)


JOB = JobDefinition(name="docs.create", payload_schema=Payload, handler=_handler)


def build():
    app = create_app(
        [], control_plane=ControlPlane(jobs=JobCatalog([JOB])), job_queue=OutboxJobQueue()
    )
    engine = get_engine()
    SQLModel.metadata.create_all(engine)
    with WriteGuardedSession(engine) as session:
        enqueue(session, job=JOB, payload=Payload(label="cli"))
    return app
"""


def _write_module(tmp_path: pathlib.Path, name: str, source: str) -> str:
    """Write *source* as an importable module under *tmp_path* and return its name."""
    (tmp_path / f"{name}.py").write_text(source, encoding="utf-8")
    if str(tmp_path) not in sys.path:
        sys.path.insert(0, str(tmp_path))
    sys.modules.pop(name, None)
    return name


# --------------------------------------------------------------------------- #
# terp jobs run — the external-scheduler trigger
# --------------------------------------------------------------------------- #
def test_run_job_command_enqueues_and_runs_the_handler(tmp_path: pathlib.Path) -> None:
    name = _write_module(tmp_path, "jobs_app_run", _APP_MODULE)
    message = run_job_command(
        "docs.create", payload='{"label": "x"}', app_ref=f"{name}:build", app_root=tmp_path
    )
    assert "enqueued 'docs.create'" in message
    assert importlib.import_module(name).executed == ["x"]


def test_run_job_command_accepts_an_app_instance(tmp_path: pathlib.Path) -> None:
    # The ``app`` attribute is a built FastAPI instance, not a factory.
    name = _write_module(tmp_path, "jobs_app_inst", _APP_MODULE)
    run_job_command(
        "docs.create", payload='{"label": "y"}', app_ref=f"{name}:app", app_root=tmp_path
    )
    assert importlib.import_module(name).executed == ["y"]


def test_run_job_command_rejects_an_unknown_job(tmp_path: pathlib.Path) -> None:
    name = _write_module(tmp_path, "jobs_app_unknown", _APP_MODULE)
    with pytest.raises(SystemExit, match="not registered"):
        run_job_command("nope.missing", app_ref=f"{name}:build", app_root=tmp_path)


def test_run_job_command_rejects_bad_json(tmp_path: pathlib.Path) -> None:
    name = _write_module(tmp_path, "jobs_app_badjson", _APP_MODULE)
    with pytest.raises(SystemExit, match="not valid JSON"):
        run_job_command(
            "docs.create", payload="{not json", app_ref=f"{name}:build", app_root=tmp_path
        )


def test_run_job_command_rejects_a_non_app(tmp_path: pathlib.Path) -> None:
    # JOB is a JobDefinition: present but neither a FastAPI app nor a factory for one.
    name = _write_module(tmp_path, "jobs_app_notapp", _APP_MODULE)
    with pytest.raises(SystemExit, match="did not resolve to a FastAPI"):
        run_job_command("docs.create", app_ref=f"{name}:JOB", app_root=tmp_path)


def test_run_job_command_rejects_an_empty_reference(tmp_path: pathlib.Path) -> None:
    with pytest.raises(SystemExit, match="not a valid"):
        run_job_command("docs.create", app_ref=":build", app_root=tmp_path)


# --------------------------------------------------------------------------- #
# terp jobs list / terp inspect jobs — the generated catalog listing
# --------------------------------------------------------------------------- #
def test_render_jobs_lists_the_catalog(tmp_path: pathlib.Path) -> None:
    name = _write_module(tmp_path, "jobs_plane", _PLANE_MODULE)
    out = render_jobs(f"{name}:control_plane")
    assert "sync.customers.pull" in out
    assert "queue=sync" in out
    assert "visibility=internal" in out
    assert "System actor: 00000000-0000-0000-0000-0000000000aa" in out


def test_render_jobs_reports_an_empty_catalog(tmp_path: pathlib.Path) -> None:
    name = _write_module(tmp_path, "jobs_plane_empty", _PLANE_MODULE)
    out = render_jobs(f"{name}:EMPTY")
    assert "<none declared>" in out
    assert "System actor" not in out  # no system actor configured


def test_render_jobs_names_the_missing_actor_and_what_it_costs(
    tmp_path: pathlib.Path,
) -> None:
    """Declared work and no actor is the state a production boot refuses.

    So the surface an operator reads before deploying has to say it. Asserted against
    the boot check's own wording rather than a paraphrase, because the point of reusing
    ``production_problems`` is that these two cannot drift apart.
    """
    name = _write_module(tmp_path, "jobs_plane_unstamped", _PLANE_MODULE)
    out = render_jobs(f"{name}:UNSTAMPED")

    assert "sync.customers.pull" in out
    assert "System actor: NONE" in out

    # The message is wrapped for a terminal, so assert against whitespace-normalised
    # output: a phrase that happens to straddle a line break is still the same
    # sentence, and a test that broke on re-wrapping would be testing the width.
    flat = " ".join(out.split())
    # Phrases that exist only in ControlPlane.production_problems(). A paraphrase in
    # render_jobs would pass a looser assertion, and that is exactly what must not
    # happen: an operator comparing this output with a boot refusal sees one sentence.
    assert "background declaration (jobs and schedules)" in flat
    assert "job_system_actor_id" in flat
    assert "stamped with no actor at all" in flat


def test_render_jobs_rejects_a_non_control_plane(tmp_path: pathlib.Path) -> None:
    name = _write_module(tmp_path, "jobs_plane_bad", _PLANE_MODULE)
    with pytest.raises(SystemExit, match="did not resolve to a terp.core.ControlPlane"):
        render_jobs(f"{name}:JOB")


def test_render_jobs_rejects_an_empty_reference() -> None:
    with pytest.raises(SystemExit, match="not a valid"):
        render_jobs(":control_plane")


# --------------------------------------------------------------------------- #
# main() dispatch
# --------------------------------------------------------------------------- #
def test_cli_jobs_run_dispatch(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    name = _write_module(tmp_path, "jobs_app_cli", _APP_MODULE)
    main(["jobs", "run", "docs.create", "--payload", '{"label": "z"}', "--app", f"{name}:build", "--app-root", str(tmp_path)])
    assert "enqueued 'docs.create'" in capsys.readouterr().out
    assert importlib.import_module(name).executed == ["z"]


def test_cli_jobs_list_dispatch(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    name = _write_module(tmp_path, "jobs_plane_cli", _PLANE_MODULE)
    main(["jobs", "list", "--object", f"{name}:control_plane"])
    assert "sync.customers.pull" in capsys.readouterr().out


def test_cli_inspect_jobs_dispatch(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    name = _write_module(tmp_path, "jobs_plane_inspect", _PLANE_MODULE)
    main(["inspect", "jobs", "--object", f"{name}:control_plane"])
    assert "sync.customers.pull" in capsys.readouterr().out


# --------------------------------------------------------------------------- #
# terp jobs worker — drain the durable outbox (ADR 0045)
# --------------------------------------------------------------------------- #
@pytest.fixture
def worker_db(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Point the process engine at a temp file DB (independent connections) and reset it."""
    from terp.core._internal.engine import reset_engine
    from terp.core.config import settings

    monkeypatch.setattr(settings, "DATABASE_URL", f"sqlite:///{tmp_path / 'cli_worker.db'}")
    reset_engine()
    yield
    reset_engine()


def test_run_worker_command_drains_the_outbox(tmp_path: pathlib.Path, worker_db: None) -> None:
    # Write the app module but do NOT pre-add tmp_path to sys.path, so run_worker_command
    # itself inserts the app root (the external-scheduler / container entrypoint path).
    (tmp_path / "jobs_worker_cmd.py").write_text(_WORKER_APP_MODULE, encoding="utf-8")
    sys.modules.pop("jobs_worker_cmd", None)
    message = run_worker_command(app_ref="jobs_worker_cmd:build", app_root=tmp_path, max_cycles=5)
    assert "outbox worker drained" in message
    assert "dispatched=1" in message
    assert importlib.import_module("jobs_worker_cmd").drained == ["cli"]


def test_cli_jobs_worker_dispatch(
    tmp_path: pathlib.Path, worker_db: None, capsys: pytest.CaptureFixture[str]
) -> None:
    name = _write_module(tmp_path, "jobs_worker_cli", _WORKER_APP_MODULE)
    main(
        ["jobs", "worker", "--app", f"{name}:build", "--app-root", str(tmp_path), "--max-cycles", "5"]
    )
    out = capsys.readouterr().out
    assert "outbox worker drained" in out and "dispatched=1" in out
    assert importlib.import_module(name).drained == ["cli"]


class _StopOnPause(threading.Event):
    """The container's stop, delivered through the handler the worker installed.

    On pause *at*, the handler for *signum* runs as the signal would run it; the pauses the
    worker asked for are recorded.
    """

    def __init__(self, signum: int, at: int = 1) -> None:
        super().__init__()
        self.signum, self.at, self.pauses = signum, at, []

    def wait(self, timeout: float | None = None) -> bool:
        self.pauses.append(timeout)
        if len(self.pauses) == self.at:
            signal.getsignal(self.signum)(self.signum, None)
        return super().wait(0)


@pytest.mark.parametrize(
    ("signum", "passes"), [(signal.SIGTERM, 1), (signal.SIGINT, 2)], ids=["sigterm", "sigint"]
)
def test_run_worker_command_forever_drains_until_a_signal_stops_it(
    tmp_path: pathlib.Path, worker_db: None, signum: int, passes: int
) -> None:
    # ADR 0187: the loop a profile used to write as a shell string is the command's own, so a
    # generated profile renders an argument list. A stop ends it after the batch in flight,
    # and the process's own handlers are back afterwards.
    module = f"jobs_worker_forever_{signum}"
    (tmp_path / f"{module}.py").write_text(_WORKER_APP_MODULE, encoding="utf-8")
    sys.modules.pop(module, None)
    before = (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT))
    stop = _StopOnPause(signum, at=passes)
    heartbeat = tmp_path / "terp-worker.heartbeat"
    message = run_worker_command(
        app_ref=f"{module}:build",
        app_root=tmp_path,
        forever=True,
        poll_seconds=2.5,
        stop=stop,
        heartbeat_path=heartbeat,
    )
    assert message.startswith(f"outbox worker stopped after {passes} pass(es): claimed=1 ")
    assert "dispatched=1" in message and "dead-lettered=0" in message
    assert message.endswith("released=0")
    assert stop.pauses == [2.5] * passes, "it pauses between drains, for as long as asked"
    assert (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT)) == before
    assert importlib.import_module(module).drained == ["cli"]
    assert not heartbeat.exists(), "the heartbeat goes with the process (ADR 0191)"


def test_cli_jobs_worker_forever_dispatch(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: dict[str, object] = {}

    def fake_worker(**kwargs: object) -> str:
        seen.update(kwargs)
        return "outbox worker stopped after 0 pass(es)"

    monkeypatch.setattr("terp.cli.run_worker_command", fake_worker)
    main(["jobs", "worker", "--forever", "--poll-seconds", "1.5"])
    assert seen["forever"] is True and seen["poll_seconds"] == 1.5
    main(["jobs", "worker"])
    assert seen["forever"] is False and seen["poll_seconds"] == 5.0
    assert "stopped after 0" in capsys.readouterr().out


def test_run_worker_command_without_the_outbox_capability_is_directive(
    tmp_path: pathlib.Path, worker_db: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    # terp-cap-outbox is an OPTIONAL extra of terp-cli (`terp-cli[worker]`): the base CLI
    # never installs a table-owning capability, so a worker started without it must fail
    # with the fix, not a raw ImportError.
    (tmp_path / "jobs_worker_noext.py").write_text(
        "from terp.core import create_app\n\n\ndef build():\n    return create_app([])\n",
        encoding="utf-8",
    )
    sys.modules.pop("jobs_worker_noext", None)
    monkeypatch.setitem(sys.modules, "terp.capabilities.outbox", None)
    with pytest.raises(SystemExit, match=r"terp-cli\[worker\]"):
        run_worker_command(app_ref="jobs_worker_noext:build", app_root=tmp_path, max_cycles=1)


class _WatchHeartbeat(_StopOnPause):
    """The stop of :class:`_StopOnPause`, reading the heartbeat at each pause as a probe would."""

    def __init__(self, signum: int, at: int, heartbeat: pathlib.Path) -> None:
        super().__init__(signum, at)
        self.heartbeat, self.seen = heartbeat, []

    def wait(self, timeout: float | None = None) -> bool:
        self.seen.append(json.loads(self.heartbeat.read_text(encoding="utf-8")))
        return super().wait(timeout)


_NO_JOBS_APP_MODULE = """\
from terp.core import create_app


def build():
    return create_app([])
"""


@pytest.mark.parametrize(
    ("source", "declared"),
    [
        (_NO_JOBS_APP_MODULE, None),
        (_APP_MODULE, "its 1 declared job(s) run where its job queue runs them, inline"),
        (_APP_MODULE, "its 1 declared job(s) run where its job queue runs them, on Celery"),
    ],
    ids=["no-jobs", "inline-jobs", "celery-jobs"],
)
def test_run_worker_command_forever_without_the_outbox_idles_until_stopped(
    tmp_path: pathlib.Path,
    worker_db: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    source: str,
    declared: str | None,
) -> None:
    """ADR 0227: the production profile runs a worker in every app, so one with nothing to
    drain must not exit. An exit under `restart: unless-stopped` is a restart loop, and
    `docker compose up --wait` reads it as a failed deploy. It says why once, beats every
    poll so its healthcheck stays green, and stops on the signal like the drain loop. An
    app that declares jobs is told they run where its queue runs them."""
    from terp.cli.heartbeat import worker_stale_after

    module = f"jobs_worker_idle_{abs(hash(declared))}"
    (tmp_path / f"{module}.py").write_text(source, encoding="utf-8")
    sys.modules.pop(module, None)
    monkeypatch.setitem(sys.modules, "terp.capabilities.outbox", None)
    if declared is not None and "Celery" not in declared:  # the suite installs Celery
        monkeypatch.setitem(sys.modules, "terp.capabilities.jobs_celery", None)
    before = (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT))
    heartbeat = tmp_path / "terp-worker.heartbeat"
    stop = _WatchHeartbeat(signal.SIGTERM, at=2, heartbeat=heartbeat)
    with caplog.at_level(logging.INFO, logger="terp.cli.jobs"):
        message = run_worker_command(
            app_ref=f"{module}:build",
            app_root=tmp_path,
            forever=True,
            poll_seconds=2.5,
            stop=stop,
            heartbeat_path=heartbeat,
        )
    assert message == (
        "outbox worker idled until stopped: terp-cap-outbox is not installed, "
        "so there was no outbox to drain"
    )
    assert stop.pauses == [2.5, 2.5], "it waits a poll between beats, for as long as asked"
    assert [beat["beats"] for beat in stop.seen] == [1, 2], "and beats before every wait"
    assert {beat["role"] for beat in stop.seen} == {"worker"}
    assert stop.seen[0]["stale_after"] == worker_stale_after(lease_seconds=30.0, poll_seconds=2.5)
    assert (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT)) == before
    assert not heartbeat.exists(), "the heartbeat goes with the process (ADR 0191)"
    said = [record.getMessage() for record in caplog.records if record.name == "terp.cli.jobs"]
    assert len(said) == 1, f"one line, not one per beat: {said!r}"
    # The words template acceptance greps the container log for (test_production_boot).
    assert said[0].startswith("terp jobs worker idles: "), said[0]
    assert "terp-cap-outbox is not installed" in said[0], "why it idles"
    assert "OutboxJobQueue" in said[0], "and what gives it work"
    if declared is None:
        assert "declared job" not in said[0]
    else:
        assert declared in said[0], said[0]


class _BrokenCapability(types.ModuleType):
    """An installed capability that fails to import: a dependency of its own is missing."""

    def __init__(self, name: str, attribute: str) -> None:
        super().__init__(name)
        self.broken = attribute

    def __getattr__(self, name: str) -> object:
        if name == self.__dict__.get("broken"):
            raise ModuleNotFoundError("No module named 'some_driver'", name="some_driver")
        raise AttributeError(name)


@pytest.mark.parametrize("forever", [True, False], ids=["forever", "single-drain"])
def test_run_worker_command_raises_a_broken_outbox_as_it_is(
    tmp_path: pathlib.Path, worker_db: None, monkeypatch: pytest.MonkeyPatch, forever: bool
) -> None:
    """Only the capability's own absence idles or refuses as "not installed": an installed
    outbox whose own dependency is missing is an error the operator has to read."""
    (tmp_path / "jobs_worker_broken.py").write_text(_NO_JOBS_APP_MODULE, encoding="utf-8")
    sys.modules.pop("jobs_worker_broken", None)
    monkeypatch.setitem(
        sys.modules, "terp.capabilities.outbox", _BrokenCapability("terp.capabilities.outbox", "OutboxWorker")
    )
    stop = threading.Event()
    stop.set()
    with pytest.raises(ModuleNotFoundError, match="some_driver"):
        run_worker_command(
            app_ref="jobs_worker_broken:build",
            app_root=tmp_path,
            forever=forever,
            max_cycles=1,
            stop=stop,
            heartbeat_path=tmp_path / "terp-worker.heartbeat",
        )


# --------------------------------------------------------------------------- #
# terp jobs scheduler — run the in-process scheduler (ADR 0047/0048 CLI)
# --------------------------------------------------------------------------- #
_SCHEDULER_APP_MODULE = """\
from sqlmodel import Field

from terp.core import (
    BaseSchema,
    ControlPlane,
    JobCatalog,
    JobContext,
    JobDefinition,
    Misfire,
    ScheduleCatalog,
    ScheduleDefinition,
    create_app,
)


class Payload(BaseSchema):
    label: str | None = Field(default=None, max_length=50)


def _handler(ctx: JobContext, payload: Payload) -> None:
    return None


JOB = JobDefinition(name="sync.customers.pull", payload_schema=Payload, handler=_handler)
SCHEDULE = ScheduleDefinition(
    name="sync.customers.nightly", job=JOB, cron="0 2 * * *", misfire=Misfire.SKIP
)


def build():
    return create_app(
        [],
        control_plane=ControlPlane(jobs=JobCatalog([JOB]), schedules=ScheduleCatalog([SCHEDULE])),
    )
"""


class _FakeScheduler:
    """Records register_all + start without a real (blocking) scheduler engine."""

    def __init__(self) -> None:
        self.registered: object = None
        self.started = False

    def register_all(self, catalog: object) -> None:
        self.registered = catalog

    def start(self) -> None:
        self.started = True


def test_run_scheduler_command_registers_and_starts(tmp_path: pathlib.Path) -> None:
    # Write the module but do NOT pre-add tmp_path to sys.path, so run_scheduler_command
    # inserts the app root itself (the scheduler-process entrypoint path).
    (tmp_path / "jobs_sched_cmd.py").write_text(_SCHEDULER_APP_MODULE, encoding="utf-8")
    sys.modules.pop("jobs_sched_cmd", None)
    fake = _FakeScheduler()
    message = run_scheduler_command(
        app_ref="jobs_sched_cmd:build", app_root=tmp_path, scheduler=fake
    )
    assert fake.started
    assert fake.registered.names() == ("sync.customers.nightly",)  # type: ignore[attr-defined]
    assert "1 schedule(s) registered: sync.customers.nightly" in message


def test_run_scheduler_command_with_no_schedule_and_no_engine_idles_until_stopped(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """ADR 0227: nothing declared and nothing to fire with is provably nothing to do, so the
    scheduler the production profile always runs idles on its own beat and bound instead
    of exiting into a restart loop."""
    from terp.cli.heartbeat import SCHEDULER_BEAT_SECONDS, SCHEDULER_STALE_AFTER

    (tmp_path / "jobs_sched_idle.py").write_text(_NO_JOBS_APP_MODULE, encoding="utf-8")
    sys.modules.pop("jobs_sched_idle", None)
    monkeypatch.setitem(sys.modules, "terp.capabilities.scheduler_apscheduler", None)
    monkeypatch.setitem(sys.modules, "terp.capabilities.scheduler_celery_beat", None)
    before = (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT))
    heartbeat = tmp_path / "terp-scheduler.heartbeat"
    stop = _WatchHeartbeat(signal.SIGINT, at=1, heartbeat=heartbeat)
    with caplog.at_level(logging.INFO, logger="terp.cli.jobs"):
        message = run_scheduler_command(
            app_ref="jobs_sched_idle:build",
            app_root=tmp_path,
            heartbeat_path=heartbeat,
            stop=stop,
        )
    assert message == (
        "scheduler idled until stopped: no schedule declared and "
        "terp-cap-scheduler-apscheduler is not installed"
    )
    assert stop.pauses == [SCHEDULER_BEAT_SECONDS]
    assert stop.seen[0]["role"] == "scheduler"
    assert stop.seen[0]["stale_after"] == SCHEDULER_STALE_AFTER
    assert (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT)) == before
    assert not heartbeat.exists()
    said = [record.getMessage() for record in caplog.records if record.name == "terp.cli.jobs"]
    assert len(said) == 1, said
    # The words template acceptance greps the container log for (test_production_boot).
    assert said[0].startswith("terp jobs scheduler idles: "), said[0]
    assert "declares no schedule" in said[0]
    assert "install terp-cap-scheduler-apscheduler" in said[0]


@pytest.mark.parametrize(
    ("name", "broken", "missing"),
    [
        (
            "terp.capabilities.scheduler_apscheduler",
            _BrokenCapability("terp.capabilities.scheduler_apscheduler", "ApschedulerScheduler"),
            "some_driver",
        ),
        ("apscheduler.schedulers.blocking", None, "apscheduler.schedulers.blocking"),
    ],
    ids=["adapter-fails-to-import", "apscheduler-missing-under-the-adapter"],
)
def test_a_broken_scheduler_engine_is_raised_as_it_is(
    monkeypatch: pytest.MonkeyPatch, name: str, broken: object, missing: str
) -> None:
    """An installed adapter that fails to import, or whose own APScheduler is missing, is
    neither "not installed" (no idle) nor the directive refusal: only the adapter's own
    absence is. The error itself reaches the operator."""
    from terp.cli.jobs import _default_scheduler, _scheduler_engine_installed

    monkeypatch.setitem(sys.modules, name, broken)
    with pytest.raises(ModuleNotFoundError, match=missing):
        _scheduler_engine_installed()
    with pytest.raises(ModuleNotFoundError, match=missing):
        _default_scheduler()


@pytest.mark.parametrize(
    "source", [_SCHEDULER_APP_MODULE, _NO_JOBS_APP_MODULE], ids=["schedules", "no-schedule"]
)
def test_run_scheduler_command_with_celery_beat_and_no_apscheduler_idles(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    source: str,
) -> None:
    """With the Celery beat capability as the app's engine, its schedules fire on beat, and
    a Celery worker runs the ticks beat publishes: the `scheduler` the template's profile
    runs idles instead of refusing into a restart loop, and names both processes. With no
    schedule declared it asks for neither: there is nothing to fire."""
    module = f"jobs_sched_beat_{source is _NO_JOBS_APP_MODULE}"
    (tmp_path / f"{module}.py").write_text(source, encoding="utf-8")
    sys.modules.pop(module, None)
    monkeypatch.setitem(sys.modules, "terp.capabilities.scheduler_apscheduler", None)
    heartbeat = tmp_path / "terp-scheduler.heartbeat"
    stop = _WatchHeartbeat(signal.SIGTERM, at=1, heartbeat=heartbeat)
    with caplog.at_level(logging.INFO, logger="terp.cli.jobs"):
        message = run_scheduler_command(
            app_ref=f"{module}:build", app_root=tmp_path, heartbeat_path=heartbeat, stop=stop
        )
    assert stop.seen[0]["role"] == "scheduler" and not heartbeat.exists()
    said = [record.getMessage() for record in caplog.records if record.name == "terp.cli.jobs"]
    assert len(said) == 1, said
    assert said[0].startswith("terp jobs scheduler idles: "), said[0]
    if source is _NO_JOBS_APP_MODULE:
        assert message == (
            "scheduler idled until stopped: no schedule declared and "
            "terp-cap-scheduler-apscheduler is not installed"
        )
        assert "declares no schedule" in said[0] and "nothing to fire here" in said[0]
        assert "Celery beat would fire any it declares" in said[0]
        assert "celery -A" not in said[0], "nothing to run beat or a worker for"
        return
    assert message == (
        "scheduler idled until stopped: terp-cap-scheduler-apscheduler is not installed, and "
        "schedules fire on Celery beat"
    )
    assert "the schedules this app declares fire on Celery beat, not here" in said[0]
    assert "`celery -A <your celery app> beat`" in said[0]
    assert "a Celery worker for its ticks, `celery -A <your celery app> worker`" in said[0]
    assert "`celery -A <your celery app> worker -B`" in said[0]


def test_run_scheduler_command_with_a_schedule_and_no_engine_still_refuses(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Declared work and no engine to run it is the state that must stay loud (ADR 0227)."""
    (tmp_path / "jobs_sched_noext.py").write_text(_SCHEDULER_APP_MODULE, encoding="utf-8")
    sys.modules.pop("jobs_sched_noext", None)
    monkeypatch.setitem(sys.modules, "terp.capabilities.scheduler_apscheduler", None)
    monkeypatch.setitem(sys.modules, "terp.capabilities.scheduler_celery_beat", None)
    heartbeat = tmp_path / "terp-scheduler.heartbeat"
    with pytest.raises(SystemExit, match=r"terp-cli\[scheduler\]"):
        run_scheduler_command(
            app_ref="jobs_sched_noext:build", app_root=tmp_path, heartbeat_path=heartbeat
        )
    assert not heartbeat.exists(), "nothing vouches for a scheduler that did not start"


def test_run_scheduler_command_with_no_schedule_and_the_engine_idles_as_well(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """ADR 0262: the catalog is fixed when the app is built, so an engine over an empty one
    never has anything to fire. It is not started, and the log says the true reason: not
    that the engine is missing."""
    (tmp_path / "jobs_sched_engine.py").write_text(_NO_JOBS_APP_MODULE, encoding="utf-8")
    sys.modules.pop("jobs_sched_engine", None)
    fake = _FakeScheduler()
    monkeypatch.setattr("terp.cli.jobs._default_scheduler", lambda: fake)
    heartbeat = tmp_path / "terp-scheduler.heartbeat"
    stop = threading.Event()
    stop.set()
    with caplog.at_level(logging.INFO, logger="terp.cli.jobs"):
        message = run_scheduler_command(
            app_ref="jobs_sched_engine:build",
            app_root=tmp_path,
            heartbeat_path=heartbeat,
            stop=stop,
        )
    assert not fake.started, "an engine with nothing to fire was started"
    assert message == "scheduler idled until stopped: no schedule declared"
    assert not heartbeat.exists()
    (said,) = [record.getMessage() for record in caplog.records if record.name == "terp.cli.jobs"]
    assert said.startswith("terp jobs scheduler idles: "), said
    assert "declares no schedule" in said
    assert "not installed" not in said and "install terp-cap" not in said, said


def test_run_scheduler_command_runs_the_scheduler_it_is_given(tmp_path: pathlib.Path) -> None:
    """Whoever passes a scheduler asked for it to run, with a schedule or without one."""
    (tmp_path / "jobs_sched_given.py").write_text(_NO_JOBS_APP_MODULE, encoding="utf-8")
    sys.modules.pop("jobs_sched_given", None)
    fake = _FakeScheduler()
    stop = threading.Event()
    stop.set()  # one that idled instead would end at once, and say so
    message = run_scheduler_command(
        app_ref="jobs_sched_given:build",
        app_root=tmp_path,
        scheduler=fake,
        heartbeat_path=tmp_path / "terp-scheduler.heartbeat",
        stop=stop,
    )
    assert fake.started
    assert message == "scheduler stopped; 0 schedule(s) registered: <none>"


def test_default_scheduler_builds_an_apscheduler_scheduler() -> None:
    from terp.capabilities.scheduler_apscheduler import ApschedulerScheduler
    from terp.cli.jobs import _default_scheduler

    assert isinstance(_default_scheduler(), ApschedulerScheduler)


def test_default_scheduler_without_the_adapter_capability_is_directive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # terp-cli keeps no hard dependency on the APScheduler adapter (ADR 0049): a
    # scheduler started without it must fail with the fix, not a raw ImportError.
    from terp.cli.jobs import _default_scheduler

    monkeypatch.setitem(sys.modules, "terp.capabilities.scheduler_apscheduler", None)
    with pytest.raises(SystemExit, match=r"terp-cli\[scheduler\]"):
        _default_scheduler()


def test_cli_job_process_extras_are_selective_and_composable() -> None:
    project = tomllib.loads(
        (_REPO_ROOT / "packages" / "backend" / "cli" / "pyproject.toml").read_text(
            encoding="utf-8"
        )
    )["project"]
    extras = project["optional-dependencies"]
    # Lockstep pins move every release; derive them so this test keeps asserting
    # the extras' shape rather than the version of the day.
    version = project["version"]
    outbox = f"terp-cap-outbox=={version}"
    scheduler = f"terp-cap-scheduler-apscheduler=={version}"
    assert extras["worker"] == [outbox]
    assert extras["scheduler"] == [scheduler]
    assert set(extras["jobs"]) == {outbox, scheduler}
    assert outbox not in project["dependencies"]
    assert scheduler not in project["dependencies"]


def test_cli_jobs_scheduler_dispatch(
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    def _fake_run(**kwargs: object) -> str:
        captured.update(kwargs)
        return "scheduler stopped; 0 schedule(s) registered: <none>"

    monkeypatch.setattr("terp.cli.run_scheduler_command", _fake_run)
    main(["jobs", "scheduler", "--app", "x:app", "--app-root", str(tmp_path)])
    assert "scheduler stopped" in capsys.readouterr().out
    assert captured["app_ref"] == "x:app"
