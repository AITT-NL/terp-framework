# 0273 — The example app's answers are recorded from outside

- **Status:** Proposed on 2026-12-24. Accepted when it is merged. Held by `tests/outside/`.
- **Date:** 2026-12-24.
- **Relates:** adds to [ADR 0193](0193-security-boundaries-hold-across-operation-sequences.md), which
  says what must hold. It changes no decision.

## Context

A change to the framework reaches the clients of every app: a sentence, a header, a column, one audit
row more. Nothing showed that to the person who reviews the change.

1. **Few tests look from outside.** A small part of the tests calls an app over HTTP. They do it inside the
   test's own process, most of them on SQLite, and each looks at the field it was written for. When
   something else in the answer changes, they stay green. Whoever upgrades an app finds it.
2. **Requests at the same moment were tested on a service or inside the test's own process**, never against
   a running server and never with two instances of the app, which is how an app runs in production.

## Decision

1. **What the example app answers is kept as recorded cases**, in `tests/outside/cases/`: the request, the
   whole answer, and every row that is new, changed or gone. The app runs as a process of its own with the
   settings of production, on PostgreSQL. The cases say what is. What must hold stays where it is.
2. **Only the change that means to alter an answer alters a case**, one kind of difference at a time. A kind
   is a place and all that is taken there, such as `answers[].body.detail "a" became "b"`, a header with its
   value, or a new row with its columns. So a command takes nothing that its kind does not say. A failing
   run names a kind once for all cases and gives the command that takes it.
3. **There is no command that takes every difference.** With one, the fault beside a meant change would be
   recorded together with it. A person or an agent in a hurry would use it, and then the cases say nothing.
4. **What differs per run has a name that keeps identity.** The same id has the same name everywhere in a
   case, a moment is a distance from the beginning. A value that was there before the case is shown as it
   is, so a secret that comes back is seen.
5. **The number stays small.** A case is written for a new behaviour, never to have more of them: each one
   more is read again at every meant change, and the tenth ordinary refusal shows what the first one showed.
   Who may see which row is the exception. Only a case written for it notices a mistake there. So that is
   complete here, for a resource with an owner and for one with a tenant: the list, one, a change and a
   removal, by the owner or a member, somebody else, an administrator and another organisation. Every
   operation all apps share has a case with its good answer. `GET /access/model` has none: its answer is
   over a thousand lines and `authz-surface.json` holds the same facts.
6. **What must hold when requests meet is a rule, and they meet for certain.** The test holds the table they
   write. Reads go on, so every request has read before any one writes. When all wait, the test lets go.
   Where a request looks once more just before it commits, the test holds the commit instead: a
   missing lock in the database then shows each time, and not now and then. Two instances take the requests
   by turns, because that is how an app runs in production.
7. **Two tests, not one for each case.** One for the recorded answers and one for the requests that meet.
   Each starts the app once. One test for each case would start it on every worker.
8. **The machine does not decide what the app answers.** The app gets its settings from the test, and of the
   environment only what a program needs to start. It does not read a developer's `.env`.

## Rejected

- **The answers as assertions in Python.** Nobody writes out a whole answer, which is how the gap arose.
- **A snapshot library.** They come with a command that updates everything, and none knows rows, or names
  for ids.
- **An app made for this.** The example app has an owner, a tenant, a status flow and rights already.
- **Requests sent together in the hope that they meet.** Whether they do depends on the machine, and a test
  that sometimes tests nothing is green.
- **The cases of the last release, played in the gate.** A deliberate change would be red for a whole release.
- **A job of its own in CI.** The two tests take seconds, and a job takes a minute to install.

## Consequences

- A change that alters an answer has the difference in its own diff, where the reviewer reads it.
- A change that gives each row another value takes as many commands as there are values. One audit row more
  on every change of a project takes four, because the row names who did it and to what.
- When an answer no longer has a value that a later step of the case uses, the case stops there and says so.
  The person who means that change writes the step again by hand.
- Two changes that alter the same answer meet in the case files. The one that is merged second plays the
  cases again and takes its own kinds.
- A clock decides some answers, such as the wait after wrong passwords. These have no case. Their own tests
  hold them.
- The repeat keys of the example app live in the process. So the same key sent five times goes to one
  instance.
- No case begins in the last ten seconds before midnight UTC; the player waits. Otherwise "today" could be
  two days within one case.
