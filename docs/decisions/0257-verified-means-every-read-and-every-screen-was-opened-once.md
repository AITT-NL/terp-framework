# 0257 — "Verified" means that every read and every screen was opened once

- **Status:** Proposed. The half for the reads is built and held by
  `tests/architecture/test_backend_reads.py` and `tests/architecture/test_example_bodies.py`. The
  half for the screens is not built (see *Not done*).
- **Date:** 2026-12-23
- **Relates:** [ADR 0069](0069-verified-database-dialects-and-schema-direction.md)
  (an app's migrations also run on SQLite),
  [ADR 0247](0247-the-gate-runs-on-every-cpu-and-measures-every-process.md) (coverage is measured in
  every process, so the check's process ends normally),
  [ADR 0253](0253-an-empty-required-value-is-refused-at-its-field-and-a-refusal-names-its-rule.md)
  (a refusal names its field, and the check's note repeats it).

## Problem

`terp verify` could be green for an app whose main list does not open. Its checks read the source,
and the app's own tests ask for what somebody thought of. Nothing composed the app and asked it for
its lists. Two ordinary mistakes got through:

- A service sorts by a field that it does not declare as sortable. The list answers 400 to every
  plain request.
- A read schema requires a field that the table does not have. The list answers 200 while the table
  is empty, and 500 from the first row on. The types, the rules and the app's own tests are green.

An agent that builds an app reads "verified" as "it works". So does the person who asked for it.

## Decision

**"Verified" means that every read of the app and every screen was opened once, with nothing saved
and with example rows.** The reads are opened by a check of `terp verify`; the screens will be.

### The reads: the check `backend-reads`

It runs in `quick`, `full` and `release`. In `quick` as well, because an agent should hear in the
same turn that a list does not open.

1. **It asks the app itself.** A process of its own composes the app at the project root, on an empty
   SQLite database in a scratch folder, made by the app's own migrations. One administrator signs
   in: the highest declared role, every declared permission, a tenant. That is a real account where
   the app has accounts, and every request carries the token the app's sign-in would give.
2. **It asks every GET operation of the API description once**, with nothing saved.
3. **It saves example rows through the app's own POST operations**, and asks every GET again, now
   also those with the id of a row in the path. It sends two examples to each POST of an app module
   that has no value in its path: first the required fields, then every field. A value comes from
   the API description: the field's own examples, its default, its choices, its format, pattern and
   limits. A field that points at another table gets the id of a row that is already there. The
   rounds go on until nothing new can be saved.
4. **Red is what is wrong whoever asks:** an error nobody handled or a 500, on a read or on a POST
   with an example that fits its description; a page that refuses a plain request over its own sort,
   filter or paging; no answer within 20 seconds; an app that cannot be composed, or whose
   migrations fail on an empty database. The text names the operation, whether rows were there, the
   error, and the line of the app's own code.
5. **What was not opened is named, and is not red.** Text output shows such a green check with one
   line for each operation of the app's own modules. A read of the framework's capabilities is asked
   too, and named only when it is red.

**A false alarm costs more than a missed mistake here.** The check runs after every turn of an agent
in every app. An agent that is told about a fault that is not there "repairs" working code. So these
are named and not red:

| What happened | Why it says nothing about the app |
|---|---|
| The app calls another host | No connection leaves the process. The note names the host |
| A function, a type, a lock or a statement SQLite does not have; a table or a column that a migration makes only on PostgreSQL; a moment without its zone; an average that is a plain float | The app runs on PostgreSQL |
| A variable, a program or a library is missing | This machine lacks it, and the server may have it |
| A value the caller must choose: a query value, a header, a value in the path that is no id | No value is right for every app |
| Any other refusal, such as a 403, a 404, a 409 or a declared 503 | It can be right for these examples |
| A POST refuses the example, or takes a value of any shape | The note asks for an example of the field: `Field(schema_extra={"examples": [...]})` |
| An app that knows no account the check can make | Every read answers 401 |

A table or a column that no migration makes stays red. PostgreSQL misses it as well.

**No connection leaves the process.** An audit hook of Python refuses every connection and every
name that is looked up, and records the host. The engine refuses each database but SQLite, because
the PostgreSQL driver opens its connections in C. The app declares nothing for this.

**Nothing is left behind.** The scratch folder holds the database, the report and the files that the
file capability stores on disk. It is removed at the end, also when the process was killed or its
time was over. The caller's `DATABASE_URL` is not read.

**The process always ends.** A read has 20 seconds and the whole round 120. What the round found so
far is written before each request. So a read that never answers does not hide the others. An event
stream or an endless export has opened when its answer has begun, and the check hangs up.

## What was considered

- **Only an empty database.** It is simpler, and misses the read schema that fails from the first row.
- **The database the app is deployed on.** `quick` runs where no server is. An app's own tests run on
  SQLite as well (ADR 0069).
- **An answer made from `openapi.json`.** It cannot fail where the app fails.
- **A test file in the template.** It does not reach an app that exists.
- **More in `terp smoke` or the conformance suite.** Both need a running stack, and neither is part of
  what an agent runs after each turn.
- **Every sort order, filter and documented value of a parameter.** Tried, and it found nothing that
  the plain request had not found.
- **FastAPI's `TestClient`.** It waits for ever on an event stream, and has no limit on time.
- **A list of operations to leave out.** An app would grow it instead of being repaired. An operation
  that cannot be opened here is already named and not red.

## Consequences

- An app with a read that fails turns red in `quick`, `full` and `release` until it is repaired.
- An app that only composes with certain variables set is red in `quick` as well. It already was in
  `full`, where `authz-surface` composes it.
- A read that needs another system answers with a declared error when that system is away, not with
  an unhandled one. In production that is a 503 with a sentence in place of a 500.

## Limits

- The check asks whether a read opens, never whether the answer is right. That stays the work of the
  app's tests.
- A library in C that opens its own connection, or a program the app starts, is not held back.
- A POST or a read that writes a file outside the file capability writes it where it always does.
- A field that takes any text gets a plain example text. A create that accepts it and then fails on
  it is red: any client can send the same.
- An id in a field that nothing explains, neither a foreign key nor its name, is the
  administrator's. A read that fails because no such row exists is red. A foreign key on the column
  settles it.
- An app that keeps the failure of an earlier call, such as a client that is made once, can fail
  in a later read. That is red: the same happens when the other system is away for a moment.
- One read that waits longer than 20 seconds for news on purpose is red.

## Not done

- **The screens.** Opening every screen of the app in a browser, against this same composed app, its
  rows and its administrator. The process ends in one place where that half can go on instead.
- Changes, deletes and actions are not pressed, and no other role is tried.
