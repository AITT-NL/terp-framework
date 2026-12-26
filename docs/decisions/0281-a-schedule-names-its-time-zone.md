# 0281 — A schedule names its time zone

- **Status:** Proposed on 2026-12-25. Accepted when it is merged. Held by `tests/architecture/test_scheduling.py` (the field and
  what it refuses) and `tests/architecture/test_scheduler_adapters.py` (the zone of the host does not
  count, winter and summer, the two nights the clock changes).
- **Date:** 2026-12-25.
- **Relates:** amends [ADR 0047](0047-scheduler-seam-and-schedule-catalog.md), whose schedule had a
  cron and no zone, and [ADR 0048](0048-scheduler-engine-adapters.md), whose adapter took one for all
  schedules. Builds on [ADR 0191](0191-readiness-asks-the-stores-a-deployment-requires-and-a-worker-reports-a-heartbeat.md)
  (the ledger that settles each cron time) and [ADR 0280](0280-one-engine-fires-schedules.md) (one
  engine).

## Context

`0 8 * * *` is a time on a clock, and nothing said on which one. The kernel hands the cron to the
engine as it is, and APScheduler reads it in the zone of the machine. A container is in UTC, a laptop
in Amsterdam is not, and `TZ` in an environment file changes both. So one declaration in the control
plane ran at different times, and nobody who read it could say when.

An app that wants eight in the morning for its users had two ways. It could set `TZ` for the whole
scheduler process, far from the schedule. Or it could write the hour in UTC, which is wrong for half
of the year.

A zone where the clock changes has two nights a year that need an answer. In Amsterdam 02:30 comes
twice in autumn, and APScheduler 3 ticks both times. In spring it does not come, and APScheduler
ticks at 03:30.

## Decision

1. **`ScheduleDefinition` has a `timezone`, by name, and the default is `"UTC"`.** A cron is read in
   that zone, by every adapter. The machine does not count. The name is checked where it is written,
   so a wrong one stops the start of the app.
2. **UTC is a default and `misfire` has none**, on purpose. What a missed tick becomes differs with
   the work, and a default would hide that. UTC is what a container already did, it has no night that
   needs an answer, and `terp inspect control-plane` shows it for each schedule.
3. **An hour that comes twice counts once.** A schedule that names its hours runs the first time, and
   the second is not a cron time for it. The adapter leaves it out where it answers which cron time
   is the latest, so a scheduler that was down that night does not make it up either.
4. **A schedule with `*` for its hour goes on through both.** Every hour, or every ten minutes, is an
   interval and no time on the clock. This is the line that cron itself draws.
5. **A time that does not come runs as much later as the clock moved.** That is what the engine does,
   and it is now held by a test.
6. **The adapter has no `timezone` of its own.** Two places for one fact would need a rule about which
   one counts.

## Consequences

- An app that set `TZ` for its scheduler, or ran it on a machine outside UTC, has to name the zone on
  its schedules. Until then those jobs run at another hour, and nothing turns red. The upgrade note
  says so. The template never set `TZ`.
- A declaration can now be read. The view of the control plane has the zone beside the cron.
- The signed release manifest lists a schedule with its name, cron and job. That form belongs to the
  Terp Standard, and it does not have the zone yet.
- A scheduler that starts within the hour after the clock went forward, before the late run, does
  not see that run: the engine looks from the moment it starts. The next day is as usual.

## Alternatives considered

- **A required field, like `misfire`.** Every schedule of every app would need an edit, and nearly all
  would say UTC.
- **`None` for "the zone of the machine".** Nothing would change for anybody, and the declaration would
  still not say when it runs.
- **One zone for the whole control plane.** An app with users in two countries has schedules in two.
  It can be added later as a default, without a change to a schedule.
