# 0280 — One engine fires schedules

- **Status:** Proposed on 2026-12-25. Accepted when it is merged. Held by
  `tests/architecture/test_scheduler_adapters.py`, `test_cli_jobs.py`, `test_cli_verify.py` and
  `test_background_services.py`.
- **Date:** 2026-12-25.
- **Amends:** [ADR 0048](0048-scheduler-engine-adapters.md), whose second adapter is retired;
  [ADR 0227](0227-the-production-profile-runs-a-worker-and-a-scheduler-idle-until-there-is-work.md),
  decisions 2, 3, 7 and 8, where they speak of Celery beat; and
  [ADR 0218](0218-a-process-that-cannot-write-its-storage-root-does-not-start.md), decision 8, which
  has nothing left to decide.
- **Relates:** [ADR 0047](0047-scheduler-seam-and-schedule-catalog.md), the seam, which stays;
  [ADR 0191](0191-readiness-asks-the-stores-a-deployment-requires-and-a-worker-reports-a-heartbeat.md),
  whose missed-tick policy and ledger are the core's, not an engine's;
  [ADR 0046](0046-first-engine-adapter-celery-jobqueue.md), the Celery job queue, which stays.

## Context

Two packages fired the schedules an app declares: `terp-cap-scheduler-apscheduler`, which
`terp jobs scheduler` runs, and `terp-cap-scheduler-celery-beat`, for an app that already runs
Celery. The second was built so that such an app could keep its own timer.

It does not need one. A scheduler only decides that a job is due and enqueues it. Where the job then
runs is the job queue's business (ADR 0043), so `terp jobs scheduler` sends the jobs of an app on
Celery to its broker, and the app's Celery workers run them. Both adapters are one process that may
not run twice, and both settle a tick through the same function and the same ledger.

What the second one cost:

- `terp jobs scheduler` had a third state, idle because beat fires the schedules.
- `terp verify --only production-readiness` had to know which engine was installed, which of the two
  processes ran, and whether a Celery worker ran beside beat to run its ticks.
- With both packages installed, both fired. On a broker queue every tick then ran twice (ADR 0227,
  decision 3), and the only guard was a sentence that said not to.
- A tick went through the broker twice: once as beat's message, once as the job.
- The two read a cron with two parsers. They did not agree on what `1` means in the weekday field.

The template, the example app and the reference app use APScheduler.

## Decision

1. **`terp jobs scheduler` is the one process that fires declared schedules**, whichever queue the
   jobs run on. `terp-cap-scheduler-celery-beat` is removed. Its last release is 0.54.0, which stays
   on the package index for the apps that pin it.
2. **The seam stays.** `Scheduler`, `settle_schedule` and `ScheduleLedger` are in the core, and
   `terp-cap-scheduler-apscheduler` stays a package of its own: an app without schedules does not
   install an engine, and the core imports none.
3. **The scheduler idles for one reason**: the app declares no schedule. A declared schedule without
   the engine stops it, with a message that names the package.
4. **The production check asks one question for a schedule**: does a service run `terp jobs
   scheduler`, with its engine installed. An app may run Celery beat for entries of its own. That beat
   knows nothing of the control plane, so it does not count.

## Consequences

- An app that installed the removed package cannot upgrade without a change. The package pins
  `terp-core` to its own version, so the resolver refuses the pair and names both. That is loud, and
  it is before anything runs. The upgrade note has the steps.
- What such an app keeps: its schedules, its jobs, its Celery workers and its ledger. The database
  ledger is one table with a row for each schedule name, so the scheduler goes on from the last tick
  that beat settled.
- What it changes: one service. The `scheduler` that the template's profile already runs, idle until
  now, does the work, and the beat service goes. Beat read a cron in the time zone of the Celery app
  (`timezone`, UTC when it is not set). `terp jobs scheduler` reads it in the time zone the schedule
  names, UTC when it names none ([ADR 0281](0281-a-schedule-names-its-time-zone.md)).
- 282 lines of Python go with the package, and its three imports of Celery under a marker.

## Alternatives considered

- **One package with both engines in it.** It would need Celery and APScheduler, or two extras, and
  every branch named above would stay.
- **Keep beat and drop APScheduler.** Every app with a schedule would then need a broker and a Celery
  worker. The template's apps have neither: their jobs are rows in the app's database.
- **An engine of our own**: a loop in the core that asks every few seconds what is due. The ledger
  makes that possible, and the core would then need a parser for the cron. APScheduler has the loop,
  the parser and a clean stop, and it is behind the seam if we want that later.
