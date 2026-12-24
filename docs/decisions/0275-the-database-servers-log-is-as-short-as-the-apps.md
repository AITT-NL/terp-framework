# 0275 — The database server's log is as short as the app's

- **Status:** Proposed on 2026-12-24. Accepted when it is merged. Held by
  `tests/architecture/test_database_log.py`.
- **Date:** 2026-12-24.
- **Relates:** [ADR 0253](0253-an-empty-required-value-is-refused-at-its-field-and-a-refusal-names-its-rule.md),
  which gives a refused write in the app's log one line with the rule, and the driver's fields beside
  it; [ADR 0185](0185-a-release-declares-the-schema-window-it-accepts.md), whose migration record
  keeps the note of decision 3; [ADR 0071](0071-runtime-role-privilege-split.md), whose owner's role runs
  the migrations.

## Context

When the database refuses a write, two logs say so. The app's record has one line with the rule,
and beside it the error code, the constraint, the table and the column (ADR 0253). PostgreSQL's own
log has several lines for the same refusal, and says nothing about the request it belongs to.

PostgreSQL has a setting for the length of its lines, `log_error_verbosity`. With `terse` an error
is the line `ERROR` with the rule, and the line `STATEMENT`. The lines `DETAIL`, `HINT`, `QUERY` and
`CONTEXT` are left out. It changes the server's log only. The driver, and so the app, gets every
field as before.

Only a superuser may set it, or a role that got the right to (PostgreSQL 15 and later). The app's
own role is neither. The production profile's migration step connects as the database's superuser.
On a managed database the migration role is no superuser.

## Decision

1. **`terp migrate upgrade` sets it for the app's database**, with
   `ALTER DATABASE … SET log_error_verbosity TO 'terse'`, before it applies the first revision. It
   does so once: with the value there, it sends nothing. An app that exists gets it at its next
   deploy, without a change to its files. A database that this release refuses (ADR 0185) is left
   as it is.
2. **A value somebody chose stays.** PostgreSQL says where a value comes from. The migration sets one
   only where the source is `default`, which means that nobody chose: not for the database, not for
   the migration role, not for the server.
3. **A role that may not set it migrates as before.** The migration asks PostgreSQL first, so the
   server logs no refusal. It says once what an administrator can run. That note is kept as the
   comment of the table `terp_migration_window`, and a later migration that would say the same is
   silent. A role that does not own that table cannot keep the note. It is told nothing, rather than
   the same at every migration, also where it has the rights to apply a revision.
4. **No migration fails because of it.** If the server refuses the statement all the same, the
   migration logs one line and goes on. The next one tries again.

`terp migrate check`, `status` and the comparison of the migrations with the models do not look at
it.

## Consequences

- It holds for sessions that start after it. In the production profile the API, the worker and the
  scheduler start when the migration step has succeeded, so they have it from their start. A process
  that kept running has it when it connects again.
- Who reads the server's log for a `HINT` or a `CONTEXT` no longer finds it there. The long form
  comes back with `ALTER DATABASE … SET log_error_verbosity TO 'default'`, as a superuser, and
  stays through every migration, by decision 2. `RESET log_error_verbosity` gives the choice back
  to `terp migrate`. The quotes matter: `TO DEFAULT` without them is a `RESET`.
- A dump of the database's contents does not hold the setting. After a restore into a new database
  the next migration sets it again, also when nothing is pending.
- `pg_dump` does write it, as it writes every setting of a database, for a restore with
  `pg_restore --create`. A role that may not set it then gets one error for that statement, and with
  `--exit-on-error` the restore stops there. Restore as an administrator, or make the database first
  and leave `--create` out.
- One more connection and one or two short queries at each migration on PostgreSQL. SQLite has no
  such log.

## Alternatives considered

- **The setting in the production profile's `docker-compose.prod.yml`.** An app with a profile of its
  own would not get it, nor one that is not rendered again.
- **Trying it and catching the refusal.** The server would log an error at every migration on a
  managed database.
- **The note at every migration.** A line that is always there is not read.
- **A setting of Terp for it.** PostgreSQL has the setting already, and decision 2 follows it.
- **The statement in `terp migrate upgrade --sql`.** The script is for the flat layout's revisions
  and names no database. An administrator who runs it can run the statement as well.
