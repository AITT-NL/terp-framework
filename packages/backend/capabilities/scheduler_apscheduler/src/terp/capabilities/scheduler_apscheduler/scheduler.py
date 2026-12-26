"""The APScheduler :class:`~terp.core.Scheduler` adapter: cron triggers fire catalog jobs.

:meth:`ApschedulerScheduler.register` adds a cron job to an APScheduler instance whose tick
opens a session and settles the schedule via :func:`~terp.core.settle_schedule`, which
enqueues the schedule's job through the typed chokepoint and the active
:class:`~terp.core.JobQueue` and records the slot in the active
:class:`~terp.core.ScheduleLedger`. The cron string is parsed by APScheduler's
:class:`~apscheduler.triggers.cron.CronTrigger`, so a malformed cron fails at registration
rather than silently never firing.

**A weekday is the one cron names.** In a crontab 0 and 7 are Sunday and 1 is Monday, while
APScheduler 3 counts from Monday, so its own reading of ``1-5`` is Tuesday to Saturday. The
last field is therefore written out in the names of its days before APScheduler reads it. A
day of the month and a weekday in one cron must both match, as APScheduler has it.

**The clock is the schedule's** (ADR 0281). A cron is read in the ``timezone`` its schedule
declares, never in the host's. When the clock goes back, one hour comes twice and APScheduler
ticks in both. A schedule that names its hours settles the first and owes nothing for the
second. When it goes forward, APScheduler ticks as much later as the clock moved.

**A tick missed while no scheduler ran** (ADR 0191). :meth:`ApschedulerScheduler.start`
settles every registered schedule before the engine starts, so a scheduler that comes back
after a deploy finds the cron time it missed and applies the schedule's declared
:class:`~terp.core.Misfire` policy: run it once, late, or record it skipped. The engine is
told to run a late tick rather than drop it (``misfire_grace_time=None``, coalesced), so the
policy, not APScheduler's one-second grace, decides what a late tick becomes, whether the
scheduler was down or merely slow.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import UTC, datetime, timedelta, tzinfo

from sqlmodel import Session

from terp.core import (
    ScheduleDefinition,
    ScheduleLedger,
    Scheduler,
    Settled,
    settle_schedule,
)
from terp.core.scheduling import SlotFinder

from apscheduler.schedulers.background import BackgroundScheduler  # arch-allow-no-adhoc-background-runtime: this capability IS the APScheduler adapter — the one governed place the engine is imported, behind the scheduler seam
from apscheduler.triggers.cron import CronTrigger  # arch-allow-no-adhoc-background-runtime: the cron parser the scheduler seam delegates to
from apscheduler.triggers.interval import IntervalTrigger  # arch-allow-no-adhoc-background-runtime: the interval trigger the scheduler process's heartbeat runs on


#: The days of the week by their number in a crontab, where 7 is Sunday as well.
_WEEKDAYS = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")

#: One item of the weekday field: ``*``, a day, or a range of days, with an optional step.
_WEEKDAY_ITEM = re.compile(
    r"(?:\*|(?P<first>[0-7]|[a-z]{3})(?:-(?P<last>[0-7]|[a-z]{3}))?)(?:/(?P<step>[1-9]))?"
)


def _weekday_number(day: str) -> int:
    return int(day) if day.isdecimal() else _WEEKDAYS.index(day)


def _weekday_names(field: str) -> str:
    """The weekday *field* of a cron, written out as the names of its days."""
    days: set[int] = set()
    for item in field.lower().split(","):
        match = _WEEKDAY_ITEM.fullmatch(item)
        try:
            if match is None:
                raise ValueError(item)
            step = int(match["step"] or 1)
            first = _weekday_number(match["first"] or "0")
            if match["last"]:
                last = _weekday_number(match["last"])
                if last == 0 < first:  # a range that ends on Sunday, such as fri-sun
                    last = 7
            else:  # `*` and a day with a step run on to Saturday
                last = first if match["first"] and not match["step"] else 6
            if first > last:
                raise ValueError(item)
        except ValueError:
            raise ValueError(
                f"{item!r} is no day of the week in a cron: write 0 to 7 (0 and 7 are Sunday), "
                "sun to sat, or a range such as 1-5 or mon-fri, with an optional step such as /2"
            ) from None
        days.update(day % 7 for day in range(first, last + 1, step))
    return ",".join(_WEEKDAYS[day] for day in sorted(days))


def _cron_trigger(cron: str, timezone: tzinfo) -> CronTrigger:
    """APScheduler's trigger for *cron*, with its weekdays as a crontab has them."""
    fields = cron.split()
    if len(fields) == 5:  # any other number is APScheduler's to refuse
        fields[4] = _weekday_names(fields[4])
    return CronTrigger.from_crontab(" ".join(fields), timezone=timezone)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _slot_finder(trigger: CronTrigger, *, every_hour: bool) -> SlotFinder:
    """The latest fire time of *trigger* in ``(after, until]``, as the kernel asks for it.

    Unless the cron runs *every_hour*, a time the clock shows for the second time
    (:attr:`datetime.datetime.fold`) is not one: the first was.
    """

    def latest(after: datetime, until: datetime) -> datetime | None:
        found = None
        moment = trigger.get_next_fire_time(None, after + timedelta(microseconds=1))
        while moment is not None and moment <= until:
            if every_hour or not moment.fold:
                found = moment
            moment = trigger.get_next_fire_time(moment, moment)
        return found

    return latest


class ApschedulerScheduler(Scheduler):
    """An in-process :class:`~terp.core.Scheduler` backed by APScheduler.

    Construct it with a *session_factory* for each tick's short-lived session and,
    optionally, an APScheduler instance to wrap (default a fresh ``BackgroundScheduler``; a
    dedicated scheduler process may pass a ``BlockingScheduler`` whose :meth:`start`
    blocks). *ledger* is the :class:`~terp.core.ScheduleLedger` each tick settles through
    (default: the one ``create_app`` installed, read at each tick); *clock* is injectable for
    tests. :meth:`register` / :meth:`register_all` add the cron jobs; :meth:`start` settles
    every schedule and starts the engine; :meth:`shutdown` stops it.
    """

    def __init__(
        self,
        session_factory: Callable[[], AbstractContextManager[Session]],
        *,
        scheduler: object | None = None,
        ledger: ScheduleLedger | None = None,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._session_factory = session_factory
        self._scheduler = scheduler if scheduler is not None else BackgroundScheduler()
        self._ledger = ledger
        self._clock = clock
        self._registered: list[tuple[ScheduleDefinition, SlotFinder]] = []

    def register(self, schedule: ScheduleDefinition) -> None:
        """Add *schedule* as a cron job that settles it through the jobs seam."""
        trigger = _cron_trigger(schedule.cron, schedule.zone)
        finder = _slot_finder(trigger, every_hour=schedule.cron.split()[1].startswith("*"))
        self._scheduler.add_job(
            self._make_tick(schedule, finder),
            trigger=trigger,
            id=schedule.name,
            name=schedule.name,
            replace_existing=True,
            # A late tick is run, and the schedule's misfire policy decides what it
            # becomes; APScheduler's own grace would drop it after one second.
            misfire_grace_time=None,
            coalesce=True,
            max_instances=1,
        )
        self._registered.append((schedule, finder))

    def settle(self, schedule: ScheduleDefinition, finder: SlotFinder) -> Settled:
        """Settle *schedule* now, on a session of its own."""
        with self._session_factory() as session:
            return settle_schedule(
                session, schedule, latest_slot=finder, now=self._clock(), ledger=self._ledger
            )

    def catch_up(self) -> list[Settled]:
        """Settle every registered schedule now: the misfire policy for each missed tick."""
        return [self.settle(schedule, finder) for schedule, finder in self._registered]

    def _make_tick(self, schedule: ScheduleDefinition, finder: SlotFinder) -> Callable[[], None]:
        """Build the per-tick callback: settle the schedule (enqueue, and record the slot)."""

        def _tick() -> None:
            self.settle(schedule, finder)

        return _tick

    def every(self, seconds: float, callback: Callable[[], None]) -> None:
        """Run *callback* every *seconds* on the engine's own loop, and once at start.

        For ``terp jobs scheduler``'s heartbeat: a beat that runs only while the engine
        dispatches jobs is a liveness of the engine, not of the process.
        """
        self._scheduler.add_job(
            callback,
            trigger=IntervalTrigger(seconds=seconds),
            id="terp.scheduler.heartbeat",
            name="terp.scheduler.heartbeat",
            replace_existing=True,
            next_run_time=self._clock(),
            coalesce=True,
            max_instances=1,
        )

    def start(self) -> None:
        """Settle every registered schedule, then start the engine (blocking, for a process)."""
        self.catch_up()
        self._scheduler.start()

    def shutdown(self, *, wait: bool = True) -> None:
        """Stop the underlying APScheduler; *wait* lets the ticks in flight finish."""
        self._scheduler.shutdown(wait=wait)


__all__ = ["ApschedulerScheduler"]
