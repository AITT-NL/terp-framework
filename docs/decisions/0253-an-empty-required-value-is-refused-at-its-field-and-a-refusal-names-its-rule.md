# 0253 — An empty required value is refused at its field, and a refused write names its rule

- **Status:** Proposed. Held by `tests/architecture/test_required_values.py` and
  `tests/architecture/test_refused_write_records.py`, on SQLite and on PostgreSQL.
- **Date:** 2026-12-23
- **Amends:** [ADR 0190](0190-a-field-declares-itself-personal.md), decision 4 (what the 409 for
  a refused write logs) and its open point about a database's own text outside the service.
- **Relates:** [ADR 0230](0230-a-declared-business-rule-holds-every-write-that-touches-it-and-its-owner-accepts-each-revision.md)
  (declared rules judge a save first, and keep their own answers),
  [ADR 0188](0188-every-log-line-is-a-record-of-one-versioned-schema.md) (the record a refusal is
  written in).

## Problem

An update schema usually types a field `str | None = None`, so that a client may leave it out. A
client can then also send `null` for a field the row requires. The service put the empty value on
the row and the database refused it. The person got a 409 that spoke of "a unique or referential
constraint". That is the wrong answer: nothing conflicts, and a form cannot show it at the field.

The log had the opposite problem. A refused write was logged with the whole text of the driver's
error. What a developer looks for is the rule that refused, and the table and the column it is on.

## Decision

**1. A row that leaves a required column empty is refused before it is sent.** The answer is a 422
with the code `required_value`. Its `details` name every empty field, in the shape a declared rule
already uses (`{code, loc, msg}`), so a form shows the sentence at the field:

```json
{"code": "required_value", "detail": "number needs a value.", "request_id": "...",
 "details": [{"code": "required_value", "loc": "number", "msg": "number needs a value."}]}
```

The error is a `ValidationFailedError`, so code that catches that class catches it too.

**2. The row is judged where the ORM is about to write it, not where the request is read.** By then
the service, the declared rules, the model's own hooks and its relationships have filled what they
fill. A query that makes the session flush early meets the same check. It covers every model on
`BaseTable`, whichever service saves it. These values may still be empty:

- on a create, a column with a default of its own, in the ORM or in the database;
- a column whose type stores something for `None`: a JSON column stores JSON's own null, and an
  app's own column type may store an empty text;
- a column the framework fills, such as `tenant_id`. A missing one is a fault in the app, and
  asking the caller for it would not help;
- on an update, a column the write does not change. A row that was stored empty before the field
  was required can still change its other fields;
- a reference that the ORM empties because its target is deleted in the same write. That refusal is
  about the delete, and stays a 409.

Which columns a model requires is worked out once per model.

**3. A refused write is logged by its rule.** The 409's log context holds `integrity_error`, which
is now the database's primary message, and beside it `error_code`, `constraint`, `table` and
`column`, each where the database names one. PostgreSQL reports them as fields. SQLite reports a
sentence, and the names are read from it. The declared personal values of the rows in the write are
still withheld from the message, because a trigger writes its own (ADR 0190).

**4. The text of a driver's error is settled where SQLAlchemy raises it.** One listener covers every
engine in the process. It gives a PostgreSQL error its primary message as its text. A traceback, a
failed job's reason, a synchronisation's record and a command line all print that text, so none of
them needs a rule of its own. For a value that does not fit its type, the value quoted in the
message is replaced with `[REDACTED]`. An error about the schema, the statement or a deadlock
(SQLSTATE classes 42, 2B and 40) keeps its whole text: its detail and hint name tables and
transactions. The fields the driver reports stay on the error, as `exc.orig.diag`.

**5. The framework's own update schemas say it first.** The updates of users, groups, webhooks and
files published `null` for fields their rows require. They now refuse it at the field, as the
schema of a generated module does. A field that is left out is still `None` on the schema object
and still keeps its value.

## What was considered

- **Judging the request.** A service may fill the value after it has read the request, and only the
  row says what is missing in the end.
- **Judging in `BaseService._save`.** Hooks and relationships fill their values after it, and an
  early flush comes before it.
- **Turning the database's not-null error into a 422.** It would need no check of our own, but the
  row would be sent, and the refusal could be about another row of the same transaction.
- **Cleaning each log record.** A failed job's reason and a synchronisation's record are stored, not
  logged. One place at the source covers them all.

## Consequences

- A client that sent `null` for a required field gets a 422 with the field, where it got a 409.
- The check costs under one microsecond for a row, measured on a table with eight required columns.
  Saves with and without it took the same time within the spread of the measurement.
- Code that reads the conflicting key out of an error's text reads `exc.orig.diag` instead.
- A model whose required column is filled by a database trigger says so with
  `server_default=FetchedValue()`. Without it the row is refused before the trigger runs.

## Not covered

- A bulk write or a Core statement does not pass the ORM's row check. The database refuses it, and
  the error has the text of decision 4.
- A column that a declared rule reads keeps the rule's answer: a 400 `validation_failed` at the same
  field (ADR 0230).
