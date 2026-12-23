# 0262 — An idle worker or scheduler gives its memory back

- **Status:** Proposed on 2026-12-23. Accepted when it is merged. Held by
  `tests/architecture/test_idle_process.py` and `test_cli_jobs.py`.
- **Date:** 2026-12-23.
- **Amends:** [ADR 0227](0227-the-production-profile-runs-a-worker-and-a-scheduler-idle-until-there-is-work.md),
  decision 2 (the scheduler also idles where an engine is installed and no schedule is declared)
  and the consequence that an idle one is a process that has built the app.
  [ADR 0049](0049-scheduler-cli-entrypoint.md) repeats decision 2 in its status line, which now
  points here as well.
- **Relates:** [ADR 0191](0191-readiness-asks-the-stores-a-deployment-requires-and-a-worker-reports-a-heartbeat.md),
  whose heartbeat stays as it is: the same file, the same keys, the same bound.

## Context

Every generated app runs a worker and a scheduler beside its API (ADR 0227), so that a job added
later is never silently ignored. In an app without background work, both build the whole app, find
that there is nothing to do, say so, and wait. They wait with the whole app in memory.

Measured on a freshly generated project on its production profile, 30 seconds after the start, as
the memory each container holds for itself (`anon` in `memory.stat`):

| | before | after |
|---|---|---|
| API | 93.6 MiB | 93.6 MiB |
| worker | 100.3 MiB | 7.8 MiB |
| scheduler | 100.3 MiB | 7.8 MiB |

Two thirds of what an unused app held was two processes that wait. Earlier builds of the same
small process measured 8.0 and 9.0 MiB at every start, so take it as 8 to 9 MiB.

## Decision

1. **An idle worker or scheduler replaces its process by a small one.** The command starts as it
   did: it builds the app, refuses what it refused, decides as it decided and writes the same log
   line. Only then does it hand over, with `exec`, to
   `python -I -S terp/cli/_idle_process.py`. The process id stays the same. The small process
   writes the heartbeat and nothing else. It imports four modules of the standard library, and
   nothing of Terp or of the app.
2. **The heartbeat does not change.** The old process beats once just before it hands over, and
   the small one counts on from there, so the healthcheck of an older profile reads it as before.
   A heartbeat that cannot be written is said once on stderr, and the process goes on. It also
   goes on where stderr cannot be written.
3. **A stop in the hand-over is not lost.** SIGTERM and SIGINT are blocked just before that last
   beat. A blocked signal waits, also through the `exec`, until the small process asks for it. It
   asks between two beats, so a stop never interrupts a write. It then removes the heartbeat,
   prints the sentence the command always printed, and ends with exit code 0.

   A signal is blocked for one thread. Where the app has started another, that one can take the
   stop, so the command looks once more right before the `exec`. Only a stop that such a thread
   takes during the `exec` call itself, less than a millisecond, is missed. The container then
   ends when its stop grace runs out, and an idle process has nothing to lose.

   `exec` also takes the app's own signal handlers away, and keeps a running interval timer. A
   signal without a handler ends a process. So the signals that have a Python handler, those of the
   interval timers, SIGUSR1 and SIGUSR2 are blocked in the same way, and the small process never
   takes them.
4. **Only the command line hands its process over.** `run_worker_command` and
   `run_scheduler_command` have a keyword `hand_over`, off by default, which `terp jobs` sets.
   Python code that calls them keeps its process.
5. **Where it cannot be done, the command idles as before.**
   - Windows starts a second process instead of replacing the first, and neither Windows nor macOS
     can wait for a signal with a time limit. The production profile runs on Linux.
   - Python may not know its own program.
   - The small process's file may not be there or not be readable, as in an image that ships only
     compiled files.
   - `PYTHONHOME` may be set. The small process ignores it, and might not find Python's library.
   - The system may refuse the `exec`. One warning says so.

   The third and the fourth are checked beforehand, because there the `exec` itself succeeds. The
   small process would then end at once, and the container would be started again for ever.
6. **The scheduler also idles where an engine is installed and no schedule is declared.** This
   changes ADR 0227, decision 2, where an installed engine always ran. The schedules are fixed
   once the app is built, so that engine could never fire anything. It ran for its own heartbeat.
   The log line says that no schedule is declared, and not that the engine is missing. A
   `scheduler=` passed by a caller still runs.

## Consequences

- An app that gets a job, an outbox or a schedule runs the full worker or scheduler from its next
  deploy. A new release is a new container, which decides again. That was already so.
- An app with work does not change: the same process, the same command line.
- Memory at the start does not change. The app is built to decide, so each of the two needs about
  100 MiB for some seconds, and a memory limit has to leave room for that.
- `docker top` shows `python -I -S .../_idle_process.py worker` for an idle worker. A check that
  looks for the process `terp jobs worker` finds at most the line of Docker's init. The profile's
  own check reads the heartbeat.
- `exec` ends every thread and runs no `atexit` handler. The two commands never start the app's
  lifespan, so nothing that starts there is lost. What logging and the output streams still hold is
  written out first. Something an app starts while it is imported, and relies on `atexit` to
  finish, is not finished.
- A signal the app handles does nothing once its worker or scheduler idles, because the handler is
  gone with the app. One case still ends the small process: a signal other than SIGUSR1 and SIGUSR2
  that the app gave to `faulthandler.register`. Python does not list that handler. The container is
  then started again.
- The small process writes its two messages about a failed heartbeat as plain text, not as the
  JSON records of the app's log. Those records need the app's logging.
- `ruff` reports every `os.execv` (`S606`). The one call carries a marker with its reason: it runs
  this interpreter on this package's own file, with no shell.

There is no setting to turn it off, and no migration.

## Alternatives considered

- **A shell loop** that writes the heartbeat. It holds 3 to 5 MiB less for each of the two. It is
  also a second language that writes the heartbeat, a new process at each beat, and an assumption
  about what the image contains. The Python file is tested and measured by the coverage gate.
- **Not running the two containers.** It saves the last 8 to 9 MiB of each, and brings back what
  ADR 0227 rejected: a job added later that nobody runs.
- **One process for the API, the worker and the scheduler.** In a trial, reading a list took 492 ms
  instead of 13 while a job was computing, and one crash takes all three down.
- **A small waiting process for apps that do have jobs**, which looks in the outbox and starts the
  full worker when there is work. It would save such an app about 72 MiB. But it needs a database
  connection of its own beside the app's configuration, every first job after a quiet time waits 2
  to 5 seconds longer, and the full 100 MiB must be free anyway. Not now.
- **A signal handler and `time.sleep` in the small process.** A handler can interrupt a write, and
  a stop that arrives before it is installed ends the process with the signal's own exit code and
  leaves the heartbeat behind.
