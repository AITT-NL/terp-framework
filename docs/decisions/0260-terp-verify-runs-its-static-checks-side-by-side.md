# 0260 — `terp verify` runs its static checks side by side, and loads the app once for its rule checks

- **Status:** Proposed on 2026-12-25. Accepted when it is merged. Held by
  `tests/architecture/test_verify_order.py` and `tests/architecture/test_rule_inspection.py`.
- **Date:** 2026-12-25.
- **Amends:** [ADR 0257](0257-verified-means-every-read-and-every-screen-was-opened-once.md),
  decision 4: an app that was not ready in time was not judged, and that has an exit code of its
  own.
- **Relates:** [ADR 0232](0232-a-change-adds-no-mutant-its-tests-miss-on-the-lines-it-writes.md) and
  [ADR 0258](0258-a-mutant-that-ran-out-of-time-is-not-a-caught-one-and-the-mutation-checks-ask-less.md)
  (the mutation checks use every processor themselves; `usable_cpus` counts them),
  [ADR 0233](0233-a-module-names-the-business-decisions-its-owner-reviews.md) (the `decisions` check).

## Problem

Whoever builds an app waits for `terp verify --profile quick` after every change, and for `full`
before the work is done. The checks ran one after another. Nearly every check starts a process and
waits for it, so one processor worked and the others did not.

Two checks of `quick`, `rule-bounds` and `rule-examples`, each started a Python process that loads
the whole app. For an app without declared rules that was only to say that the check does not apply.
In `full` up to four checks did so for the same answer.

## Decision

1. **The platform's own static checks run in lines.** The checks of one line run one after another.
   The lines run beside each other. One table, `LINES` in `terp/cli/verify_order.py`, says which
   check stands in which line. The comment above it says when a check may join.
2. **A check that is not in the table runs alone**, after what stands before it in the profile and
   before what follows. That is so for a new check nobody put there, for every check an app declares
   itself, and for everything that runs an app's own tests or commands. The npm scripts behind the
   platform's own checks are the exception. They stand in the app's `package.json`, and some write:
   a cache, a build information file, `dist`. No check of another line reads those.
3. **What works inside the process of `terp verify` runs on its main thread.** Such a check changes
   the import path, the working directory or standard output, which belong to the whole process.
4. **Two npm scripts never run at once.** An app may have added a step to one of them that writes
   what another one reads.
5. **At most two lines run beside the main thread, and none on one processor.** With two processors
   it is one line. The number follows a processor limit of the container. Where fewer than 100 more
   processes and threads may start, there is none either: three tools at once need more of them than
   one, and a tool that cannot start a thread ends without a verdict. There is no option for the
   number: `taskset -c 0 uv run terp verify` runs everything one after another.
6. **The rule checks of one run share one look at the app.** The first one that asks starts a Python
   process that answers for `rules-surface`, `rules-approvals`, `rule-bounds` and `rule-examples`.
   When it has no answer for a check, that check asks a process of its own, as before. So the text
   about an app that does not load is the same. `decisions` and `decision-examples` keep their own
   process: they read from the loaded modules which are the app's own, and the shared one loads more.
7. **`full` and `release` run the static checks first, then the tests, then the mutation checks.** The
   first red line comes early that way. `api-client` writes the file that `frontend-typecheck` reads,
   so it stands alone between the static checks and those two.
8. **A reader sees what was there before.** Each check gives the same exit code, text and fields. The
   JSON keeps its shape, with the checks in the order of the profile. Each message on stderr is
   one write, so the lines of two checks never mix, but they can stand between each other.
9. **Ctrl-C ends the run within seconds.** The run says that it stops, ends every program it started
   and all that those started, and starts no other check. It halts them all before it ends one, because
   a program that starts another in between would leave it behind. A check that was ended gets no verdict. A
   second Ctrl-C ends `terp verify` itself at once. An error in Terp's own code ends the run too: the
   main thread finishes the check it is at, and what runs beside it is ended. The error shows its own
   traceback and names the check.
10. **`backend-reads` gives the exit code 124 when the app was not ready in time.** That is the code
    `timeout` gives. No read was judged then, so the text no longer calls one wrong. The check stays
    red. On a busy machine this is likelier than a mistake in the app, and a reader can now tell the
    two apart.

## What it gives

Measured on a new app from the template, on a machine where other work ran, before and after by turns.
Each number is the median of six rounds.

| | Before | After |
|---|---|---|
| `quick`, 4 processors | 11.2 s, 301 MiB | 5.9 s, 436 MiB |
| `quick`, 2 processors | 11.1 s, 300 MiB | 8.1 s, 350 MiB |
| The static checks of `full`, 4 processors | 16.2 s, 255 MiB | 5.5 s, 419 MiB |

MiB is the most memory all processes of the run held at one moment. The processor time fell a little,
from 13.4 to 12.3 seconds in the first row. `backend-reads` starts the app in a process of its own, so
its own line adds to the memory. That was accepted: no round of `quick` held more than 460 MiB, also
for a larger app.

An app with one mistake planted in each line, all at once, ran ten times in a row in `quick` and ten
times over all static checks of `release`. Every run had the same red checks, texts and exit code as
the run on one processor.

## What was considered

- **Reading the source to see that an app declares no rules**, so that the app is not loaded for
  that answer. A rule can come from a base class or a mixin in an installed package. Such a rule
  would exist and no check would look at it. One real load stays. It now stands beside other work.
- **Asking the app that `terp verify` has already loaded in its own process.** The models and the
  imported modules belong to a process. A second look at changed files would give the old answer.
- **The two test suites beside each other.** That saves a few seconds, and a test with a time limit
  can turn red on a busy machine.
- **Anything beside the mutation checks.** They use every processor themselves, and a mutant that runs
  out of time has no verdict.
- **More than two lines beside the main thread.** In a trial a third gained little, and each costs
  memory.
- **A field on each check, or a scheduler that knows what each check needs.** The first spreads one
  decision over all definitions. The second saves about a second more, for much more to understand.

## Consequences

- A new check of the platform runs alone until somebody puts it in the table.
- `quick` holds more memory for a few seconds, because up to three checks have a process at once.
- For an app that does not load, the shared process comes on top of the ones the rule checks start
  themselves. So those checks take a little longer than before.
- The time of `full` is mostly the tests and the mutation checks. They take as long as before.

## Limits

- Ctrl-C does not find a program that has cut itself loose: one whose parent has ended.
  `backend-reads` ends those of its app when it finishes, and a second Ctrl-C does not wait for that.
- When `.venv/bin/terp verify` is started by hand in an environment that is behind its lock file, a
  check that calls `uv run` brings it up to date while another one reads it. `uv run terp verify`,
  the documented command, has done that before the first check.
- An app whose code changes the environment variables of the process when it is imported changes them
  for the checks that start later. Which ones those are is no longer the same in every run. When a
  check depends on such a variable, it can be red in one run and green in the next on the same source.
  `taskset -c 0 uv run terp verify` gives the order of the profile, and the same verdict every time.
