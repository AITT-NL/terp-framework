"""terp.capabilities.scheduler_apscheduler — fire catalog schedules in-process via APScheduler.

The in-process :class:`~terp.core.Scheduler` adapter (the working design's §11): it triggers
each :class:`~terp.core.ScheduleDefinition` on its cron using APScheduler, with no domain
change. Wiring is composition-root / scheduler-process only::

    # a dedicated scheduler process (or a single-instance web process)
    scheduler = ApschedulerScheduler(session_factory=contextmanager(get_session))
    scheduler.register_all(active_schedule_catalog())   # after create_app configured it
    scheduler.start()                                   # then block the process

``get_session`` is ``terp.core``'s, so a tick runs on the same guarded session a request
gets. ``terp jobs scheduler`` is this wiring as a command.

Each tick opens a session and settles the schedule through
:func:`~terp.core.settle_schedule` — it **enqueues** the schedule's job through the typed
chokepoint, so the job flows through the active :class:`~terp.core.JobQueue` (in-process /
outbox / broker) and the context-binding runner, and records the slot in the active
:class:`~terp.core.ScheduleLedger`. A scheduled job has no originating user, so it runs as the
configured system actor and its writes stay audited + stamped. ``start`` settles every
schedule first, so a scheduler restarted across a cron time applies the schedule's declared
misfire policy to the tick it missed (ADR 0191); wire the outbox's ``DatabaseScheduleLedger``
so that knowledge survives the restart.

**Configure that actor.** ``ControlPlane.job_system_actor_id`` is what the sentence above
depends on, it defaults to unset, and a production boot that declares a schedule without
one is refused (ADR 0125) — because a nightly tick whose rows name no actor is the one
answer a provenance column must not give. Outside production the boot warns and
``terp jobs`` names it.

APScheduler runs **in one process** with no distributed lock, so run one scheduler, however
many API and worker processes there are (ADR 0227). It is the one engine that fires declared
schedules, also where the jobs run on Celery (ADR 0280). It depends only on ``terp-core`` + ``apscheduler`` and imports the
engine solely behind the scheduler seam (``no_adhoc_background_runtime`` keeps it out of app
code).
"""

from __future__ import annotations

from terp.capabilities.scheduler_apscheduler.scheduler import ApschedulerScheduler

__all__ = ["ApschedulerScheduler"]
