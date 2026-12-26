"""Capability gate for the scheduler engine adapter (ADR 0048): APScheduler, the one engine
that fires a schedule (ADR 0280).

The adapter builds on the core scheduler seam (ADR 0047) and fires a
:class:`~terp.core.ScheduleDefinition` on its cron by **enqueuing its job through the typed
chokepoint** (:func:`~terp.core.trigger_schedule`), so a schedule reaches whichever
:class:`~terp.core.JobQueue` the app has: the outbox here, and a Celery broker as well. The
suite runs it without an engine of its own (a fake APScheduler that captures the registered
job). The adapter wraps a heavy engine, so it lives in its own suite and is omitted from the
core ``--cov=terp`` gate (the design's §16).

ADR 0191: each tick settles through :func:`~terp.core.settle_schedule` and the active
:class:`~terp.core.ScheduleLedger`, so a scheduler restarted across a cron time applies the
schedule's misfire policy. Proven here over the outbox's ``DatabaseScheduleLedger`` and
``OutboxJobQueue`` on one SQLite file: two adapter instances share nothing but that database,
which is all a restarted scheduler process shares with the one before it.
"""

from __future__ import annotations

import pathlib
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
import tzlocal
from celery import Celery
from sqlmodel import Field, Session, SQLModel, create_engine, select

from terp.core import (
    BaseSchema,
    JobCatalog,
    JobDefinition,
    JobEnvelope,
    JobQueue,
    Misfire,
    ScheduleCatalog,
    ScheduleDefinition,
    get_session,
)
from terp.core.db import _isolated_test_engine
from terp.core.jobs import configure_jobs

from terp.capabilities.jobs_celery import TERP_JOB_TASK, CeleryJobQueue
from terp.capabilities.outbox import (
    DatabaseScheduleLedger,
    OutboxJobQueue,
    OutboxMessage,
    ScheduleFire,
)
from terp.capabilities.scheduler_apscheduler import ApschedulerScheduler


class _Payload(BaseSchema):
    label: str | None = Field(default=None, max_length=50)


def _job() -> JobDefinition:
    return JobDefinition(
        name="sync.customers.pull",
        payload_schema=_Payload,
        handler=lambda ctx, payload: None,
    )


def _schedule(
    job: JobDefinition,
    *,
    name: str = "sync.customers.nightly",
    cron: str = "0 2 * * *",
    misfire: Misfire = Misfire.SKIP,
    **options: str,
) -> ScheduleDefinition:
    return ScheduleDefinition(
        name=name,
        job=job,
        cron=cron,
        payload_factory=lambda: _Payload(label="tick"),
        misfire=misfire,
        **options,
    )


class _CapturingQueue(JobQueue):
    def __init__(self) -> None:
        self.envelopes: list[JobEnvelope] = []

    def enqueue(self, session: Session, envelope: JobEnvelope) -> str:
        self.envelopes.append(envelope)
        return "captured"


@pytest.fixture
def session_factory() -> Iterator:
    engine = create_engine("sqlite://")
    yield lambda: Session(engine)
    engine.dispose()


def _at(hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime(2026, 10, 22, hour, minute, second, tzinfo=UTC)


class _Clock:
    """A clock a test moves by hand."""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def outbox_db(tmp_path: pathlib.Path) -> Iterator:
    """A file database with the outbox's tables: what a restarted scheduler shares."""
    engine = create_engine(f"sqlite:///{tmp_path / 'scheduler.db'}")
    SQLModel.metadata.create_all(engine)
    yield engine
    engine.dispose()


def _hourly(job: JobDefinition) -> tuple[ScheduleDefinition, ScheduleDefinition]:
    return (
        _schedule(job, name="reports.hourly", cron="0 * * * *", misfire=Misfire.RUN_ONCE),
        _schedule(job, name="reminders.hourly", cron="0 * * * *", misfire=Misfire.SKIP),
    )


def _queued(engine) -> int:  # type: ignore[no-untyped-def]
    with Session(engine) as session:
        return len(session.exec(select(OutboxMessage)).all())


def _records(engine) -> dict[str, tuple[datetime, str, int]]:  # type: ignore[no-untyped-def]
    with Session(engine) as session:
        return {
            row.name: (row.slot.replace(tzinfo=UTC), row.outcome, row.fires)
            for row in session.exec(select(ScheduleFire)).all()
        }


def _outcomes(engine) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return {name: outcome for name, (_slot, outcome, _fires) in _records(engine).items()}


# --------------------------------------------------------------------------- #
# the session the adapter documents
# --------------------------------------------------------------------------- #
def test_a_tick_is_settled_on_the_session_app_code_may_use(
    outbox_db, tmp_path: pathlib.Path
) -> None:
    """App code has no engine to build a session from (``no_raw_connection_access``). The
    guarded session of ``terp.core.get_session`` carries a tick's job and its record."""
    job = _job()
    configure_jobs(JobCatalog([job]), queue=OutboxJobQueue())
    schedule = _schedule(job, name="documented.session", cron="0 * * * *")
    clock = _Clock(_at(8, 50))
    with _isolated_test_engine(f"sqlite:///{tmp_path / 'scheduler.db'}"):
        scheduler = ApschedulerScheduler(
            contextmanager(get_session),
            scheduler=_FakeAps(),
            ledger=DatabaseScheduleLedger(),
            clock=clock,
        )
        scheduler.register_all(ScheduleCatalog([schedule]))
        scheduler.catch_up()
        assert (_queued(outbox_db), _outcomes(outbox_db)) == (0, {schedule.name: "baseline"})
        clock.now = _at(9, 0, 5)
        scheduler.catch_up()
    assert (_queued(outbox_db), _outcomes(outbox_db)) == (1, {schedule.name: "fired"})


# --------------------------------------------------------------------------- #
# APScheduler adapter
# --------------------------------------------------------------------------- #
class _FakeAps:
    """A stand-in APScheduler that records add_job / start / shutdown (no real threads)."""

    def __init__(self) -> None:
        self.jobs: list[dict] = []
        self.started = False
        self.shut = False

    def add_job(self, func, *, trigger, id, name, replace_existing, **options) -> None:  # type: ignore[no-untyped-def]
        self.jobs.append(
            {"func": func, "trigger": trigger, "id": id, "name": name, "options": options}
        )

    def start(self) -> None:
        self.started = True

    def shutdown(self, wait: bool = True) -> None:
        self.shut = True


def _aps(engine, clock: _Clock, fake: _FakeAps | None = None) -> ApschedulerScheduler:  # type: ignore[no-untyped-def]
    """An APScheduler adapter over *engine* with its own ledger object: a fresh process."""
    return ApschedulerScheduler(
        lambda: Session(engine),
        scheduler=fake if fake is not None else _FakeAps(),
        ledger=DatabaseScheduleLedger(),
        clock=clock,
    )


def test_apscheduler_registers_a_cron_job_whose_tick_enqueues(session_factory) -> None:
    job = _job()
    queue = _CapturingQueue()
    configure_jobs(JobCatalog([job]), queue=queue)
    fake = _FakeAps()
    clock = _Clock(_at(2, 0, 5))
    scheduler = ApschedulerScheduler(session_factory, scheduler=fake, clock=clock)
    scheduler.register_all(ScheduleCatalog([_schedule(job)]))

    assert [j["id"] for j in fake.jobs] == ["sync.customers.nightly"]
    # The cron string was parsed by APScheduler's CronTrigger (real).
    assert type(fake.jobs[0]["trigger"]).__name__ == "CronTrigger"
    # A late tick is run, and the schedule's policy decides; never APScheduler's own grace.
    assert fake.jobs[0]["options"] == {
        "misfire_grace_time": None,
        "coalesce": True,
        "max_instances": 1,
    }
    # Firing the registered tick enqueues the schedule's job through the seam.
    fake.jobs[0]["func"]()
    assert queue.envelopes[0].name == "sync.customers.pull"
    assert queue.envelopes[0].payload == {"label": "tick"}
    # The same cron time again owes nothing: the ledger settled it.
    fake.jobs[0]["func"]()
    assert len(queue.envelopes) == 1


def test_apscheduler_start_and_shutdown_delegate(session_factory) -> None:
    fake = _FakeAps()
    scheduler = ApschedulerScheduler(session_factory, scheduler=fake)
    scheduler.start()
    scheduler.shutdown()
    assert fake.started and fake.shut


def test_apscheduler_defaults_to_a_background_scheduler(session_factory) -> None:
    scheduler = ApschedulerScheduler(session_factory)
    assert type(scheduler._scheduler).__name__ == "BackgroundScheduler"


def test_apscheduler_rejects_a_malformed_cron(session_factory) -> None:
    job = _job()
    configure_jobs(JobCatalog([job]))
    scheduler = ApschedulerScheduler(session_factory, scheduler=_FakeAps())
    with pytest.raises(ValueError):
        scheduler.register(_schedule(job, cron="not a cron"))


def _days_fired(session_factory, weekday: str) -> str:
    """The days a schedule with *weekday* as its last cron field fires on, from a Sunday on."""
    fake = _FakeAps()
    job = _job()
    scheduler = ApschedulerScheduler(session_factory, scheduler=fake)
    scheduler.register(_schedule(job, cron=f"0 6 * * {weekday}"))
    [entry] = fake.jobs
    sunday = datetime(2026, 12, 27, tzinfo=UTC)
    fired = []
    for offset in range(7):
        midnight = sunday + timedelta(days=offset)
        moment = entry["trigger"].get_next_fire_time(None, midnight)
        if moment is not None and moment.date() == midnight.date():
            fired.append(moment.strftime("%a"))
    return " ".join(fired)


_WEEK = "Sun Mon Tue Wed Thu Fri Sat"


@pytest.mark.parametrize(
    ("weekday", "days"),
    [
        ("*", _WEEK),
        ("0", "Sun"),
        ("1", "Mon"),
        ("6", "Sat"),
        ("7", "Sun"),
        ("1-5", "Mon Tue Wed Thu Fri"),
        ("0-4", "Sun Mon Tue Wed Thu"),
        ("5-7", "Sun Fri Sat"),
        ("5-0", "Sun Fri Sat"),
        ("0-7", _WEEK),
        ("1,3,5", "Mon Wed Fri"),
        ("*/2", "Sun Tue Thu Sat"),
        ("1-5/2", "Mon Wed Fri"),
        ("1/2", "Mon Wed Fri"),
        ("mon", "Mon"),
        ("sun", "Sun"),
        ("mon-fri", "Mon Tue Wed Thu Fri"),
        ("MON,Wed", "Mon Wed"),
        ("fri-sun", "Sun Fri Sat"),
        ("sun-tue", "Sun Mon Tue"),
        ("sun-sun", "Sun"),
        ("mon-fri/2", "Mon Wed Fri"),
        ("mon-3", "Mon Tue Wed"),
    ],
)
def test_apscheduler_reads_a_weekday_as_cron_does(
    session_factory, weekday: str, days: str
) -> None:
    """In a crontab 0 and 7 are Sunday and 1 is Monday. APScheduler 3 counts from Monday, so
    ``1-5`` ran from Tuesday to Saturday and nothing said so."""
    assert _days_fired(session_factory, weekday) == days


@pytest.mark.parametrize(
    "weekday",
    ["8", "1-8", "5-1", "fri-mon", "funday", "*/0", "1-5/0", "7/2", "1-", "mon-", "1-5x", "1,", "?"],
)
def test_apscheduler_refuses_a_weekday_cron_does_not_have(session_factory, weekday: str) -> None:
    scheduler = ApschedulerScheduler(session_factory, scheduler=_FakeAps())
    with pytest.raises(ValueError, match="day of the week"):
        scheduler.register(_schedule(_job(), cron=f"0 6 * * {weekday}"))


def _runs(outbox_db, start: datetime, hours: int, cron: str, **options: str) -> list[str]:  # type: ignore[no-untyped-def]
    """When the job of a schedule on *cron* is enqueued in the *hours* after *start*, in UTC.

    The engine's own trigger says when it ticks, and each tick settles as it does in a process.
    """
    job = _job()
    queue = _CapturingQueue()
    configure_jobs(JobCatalog([job]), queue=queue)
    clock, fake = _Clock(start), _FakeAps()
    scheduler = _aps(outbox_db, clock, fake)
    scheduler.register(_schedule(job, cron=cron, misfire=Misfire.RUN_ONCE, **options))
    scheduler.catch_up()
    [entry] = fake.jobs
    ran = []
    tick = entry["trigger"].get_next_fire_time(None, start)
    while tick < start + timedelta(hours=hours):
        clock.now = tick.astimezone(UTC)
        entry["func"]()
        ran += [f"{clock.now:%d %H:%M}"] * (len(queue.envelopes) - len(ran))
        tick = entry["trigger"].get_next_fire_time(tick, tick)
    return ran


@pytest.fixture
def host_in_new_york(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    tzlocal.reload_localzone()  # what APScheduler asks, which keeps its first answer
    yield
    monkeypatch.undo()
    time.tzset()
    tzlocal.reload_localzone()


def test_a_cron_is_read_in_the_zone_of_the_schedule_and_never_of_the_host(
    outbox_db, host_in_new_york: None
) -> None:
    """One declaration ran at 02:00 in a container and at 07:00 on a laptop in New York."""
    winter = datetime(2026, 12, 1, tzinfo=UTC)
    assert _runs(outbox_db, winter, 24, "0 2 * * *") == ["01 02:00"]


@pytest.mark.parametrize(
    ("day", "ran"),
    [(datetime(2026, 12, 1, tzinfo=UTC), "01 07:00"), (datetime(2026, 7, 1, tzinfo=UTC), "01 06:00")],
    ids=["winter", "summer"],
)
def test_a_named_zone_keeps_the_time_on_the_clock(outbox_db, day: datetime, ran: str) -> None:
    """Eight in the morning in Amsterdam, before and after the clock changes."""
    assert _runs(outbox_db, day, 24, "0 8 * * *", timezone="Europe/Amsterdam") == [ran]


#: The evening before the clock in Amsterdam goes back, at 01:00 UTC from 03:00 to 02:00.
_AUTUMN = datetime(2026, 10, 24, 20, tzinfo=UTC)
#: The evening before it goes forward, at 01:00 UTC from 02:00 to 03:00.
_SPRING = datetime(2026, 3, 28, 20, tzinfo=UTC)


@pytest.mark.parametrize(
    ("start", "cron", "ran"),
    [
        (_AUTUMN, "30 2 * * *", ["25 00:30"]),
        (_AUTUMN, "*/30 2 * * *", ["25 00:00", "25 00:30"]),
        (_AUTUMN, "30 3 * * *", ["25 02:30"]),
        (_AUTUMN, "0 * * * *", ["24 20:00", "24 21:00", "24 22:00", "24 23:00", "25 00:00", "25 01:00", "25 02:00", "25 03:00"]),
        (_SPRING, "30 2 * * *", ["29 01:30"]),
        (_SPRING, "30 3 * * *", ["29 01:30"]),
        (_SPRING, "0 * * * *", ["28 20:00", "28 21:00", "28 22:00", "28 23:00", "29 00:00", "29 01:00", "29 02:00", "29 03:00"]),
    ],
)
def test_the_two_nights_the_clock_changes(
    outbox_db, start: datetime, cron: str, ran: list[str]
) -> None:
    """02:30 comes twice in autumn, and a job at an hour runs once. It does not come in spring,
    and the job runs an hour later. One that runs every hour runs every hour."""
    assert _runs(outbox_db, start, 8, cron, timezone="Europe/Amsterdam") == ran


def test_a_weekday_missed_by_a_stopped_scheduler_is_the_one_the_cron_names(outbox_db) -> None:
    """The catch-up at start asks the same trigger: a Monday run that was missed is owed, and a
    Tuesday, which the number 1 used to mean, is not."""
    job = _job()
    configure_jobs(JobCatalog([job]), queue=OutboxJobQueue())
    schedule = _schedule(job, name="reports.monday", cron="0 6 * * 1", misfire=Misfire.RUN_ONCE)
    clock = _Clock(datetime(2026, 12, 27, 12, tzinfo=UTC))  # a Sunday
    first = _aps(outbox_db, clock)
    first.register(schedule)
    assert [result.outcome for result in first.catch_up()] == ["baseline"]
    clock.now = datetime(2026, 12, 30, 12, tzinfo=UTC)
    second = _aps(outbox_db, clock)
    second.register(schedule)
    [settled] = second.catch_up()
    assert (settled.outcome, settled.slot) == ("late", datetime(2026, 12, 28, 6, tzinfo=UTC))


def test_apscheduler_runs_a_heartbeat_on_its_own_engine(session_factory) -> None:
    fake = _FakeAps()
    beats: list[int] = []
    ApschedulerScheduler(session_factory, scheduler=fake, clock=_Clock(_at(9))).every(
        10, lambda: beats.append(1)
    )
    [entry] = fake.jobs
    assert type(entry["trigger"]).__name__ == "IntervalTrigger"
    assert entry["trigger"].interval == timedelta(seconds=10)
    assert entry["options"]["next_run_time"] == _at(9), "it beats once at start"
    entry["func"]()
    assert beats == [1]


def test_a_restarted_apscheduler_applies_each_schedule_s_misfire_policy(
    outbox_db, terp_validate_writes,
) -> None:
    """ADR 0191's restart, on the adapter `terp jobs scheduler` runs: one scheduler fires
    at nine and stops; another, sharing only the database, starts at half past eleven."""
    job = _job()
    configure_jobs(JobCatalog([job]), queue=OutboxJobQueue())
    catalog = ScheduleCatalog(_hourly(job))

    first = _aps(outbox_db, _Clock(_at(9, 0, 10)))
    first.register_all(catalog)
    first.start()  # settles both: nine o'clock is on time
    assert _queued(outbox_db) == 2
    assert _outcomes(outbox_db) == {"reports.hourly": "fired", "reminders.hourly": "fired"}

    clock = _Clock(_at(11, 30))
    fake = _FakeAps()
    second = _aps(outbox_db, clock, fake)
    second.register_all(catalog)
    settled = {result.schedule: result for result in second.catch_up()}
    late, skipped = settled["reports.hourly"], settled["reminders.hourly"]
    assert (late.outcome, late.slot) == ("late", _at(11)) and late.job_id is not None
    assert (skipped.outcome, skipped.slot, skipped.job_id) == ("skipped", _at(11), None)
    assert _queued(outbox_db) == 3, "ten and eleven folded into one late run; the skip ran nothing"
    assert _records(outbox_db) == {
        "reports.hourly": (_at(11), "late", 2),
        "reminders.hourly": (_at(11), "skipped", 2),
    }
    assert [result.outcome for result in second.catch_up()] == [None, None], "owed once"

    clock.now = _at(12, 0, 2)
    for entry in fake.jobs:
        entry["func"]()  # the noon tick, on time, runs for both
    assert _queued(outbox_db) == 5
    assert set(_outcomes(outbox_db).values()) == {"fired"}


def test_a_first_start_owes_nothing_and_records_where_it_starts(outbox_db) -> None:
    job = _job()
    configure_jobs(JobCatalog([job]), queue=OutboxJobQueue())
    scheduler = _aps(outbox_db, _Clock(_at(9, 20)))
    scheduler.register_all(ScheduleCatalog(_hourly(job)))
    assert [result.outcome for result in scheduler.catch_up()] == ["baseline", "baseline"]
    assert _queued(outbox_db) == 0, "nothing is known about the time before the ledger"


def test_a_tick_the_engine_ran_late_is_a_misfire_too(outbox_db) -> None:
    """A scheduler that was alive but stalled (a suspended host) settles the same way."""
    job = _job()
    configure_jobs(JobCatalog([job]), queue=OutboxJobQueue())
    clock = _Clock(_at(9, 0, 1))
    fake = _FakeAps()
    scheduler = _aps(outbox_db, clock, fake)
    scheduler.register_all(ScheduleCatalog(_hourly(job)))
    scheduler.start()
    clock.now = _at(10, 7)
    for entry in fake.jobs:
        entry["func"]()
    assert _outcomes(outbox_db) == {"reports.hourly": "late", "reminders.hourly": "skipped"}


def test_a_schedule_of_an_app_on_celery_reaches_its_broker(
    outbox_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR 0280: an app whose jobs run on Celery needs no beat. `terp jobs scheduler` fires its
    schedules, late ones as well, and each job goes to the broker as the task that a Celery
    worker registers."""
    sent: list[tuple[str, dict]] = []

    class _Sent:
        id = "celery-id"

    def send_task(name: str, *, kwargs: dict, queue: str) -> _Sent:
        sent.append((name, kwargs["envelope"]))
        return _Sent()

    app = Celery("terp-schedules-on-celery")
    monkeypatch.setattr(app, "send_task", send_task)
    job = _job()
    configure_jobs(JobCatalog([job]), queue=CeleryJobQueue(app))
    clock = _Clock(_at(9, 0, 5))
    fake = _FakeAps()
    scheduler = _aps(outbox_db, clock, fake)
    scheduler.register_all(ScheduleCatalog(_hourly(job)))
    scheduler.start()
    assert [name for name, _envelope in sent] == [TERP_JOB_TASK] * 2, "nine o'clock, for both"
    assert {envelope["name"] for _name, envelope in sent} == {job.name}
    assert {envelope["payload"]["label"] for _name, envelope in sent} == {"tick"}

    clock.now = _at(11, 30)
    restarted = _aps(outbox_db, clock)
    restarted.register_all(ScheduleCatalog(_hourly(job)))
    assert [result.job_id for result in restarted.catch_up()] == ["celery-id", None]
    assert len(sent) == 3, "the late run is sent once, and the skipped one is not"
