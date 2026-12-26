# 0268 — The audit log is kept as long as the app declares

- **Status:** Proposed on 2026-12-25. Accepted when it is merged. Held by
  `tests/architecture/test_audit_retention_guard.py`, `test_audit_retention_removal.py` and
  `test_audit_retention_command.py`.
- **Date:** 2026-12-25.
- **Amends:** [ADR 0007](0007-audit-auto-emit-and-the-audit-seam.md), decision 1:
  `AuditPolicy.retention_days` is now acted on, and not by "a later worker".
  [ADR 0076](0076-webhook-secret-sealing-jwt-rotation-audit-append-only-and-upload-sniffing.md), decision 3:
  the database refuses every deletion from the audit log, except of rows older than the number of
  days that the owner of the tables recorded.
- **Relates:** [ADR 0071](0071-runtime-role-privilege-split.md), whose two roles this relies on;
  [ADR 0070](0070-per-module-schema-layout.md), whose two layouts it holds in;
  [ADR 0267](0267-a-sign-in-removes-the-sessions-that-ended.md), which left the audit log to a
  decision of its own.

## Context

An app can declare `AuditPolicy(retention_days=730)`. `terp inspect control-plane` then showed
"730 days". Nothing removed a row. ADR 0007 called that a later worker, and it was never built. An
app that promises its users to keep their history for two years kept it for ever.

Nothing could remove a row either: since ADR 0076 the database refuses every deletion from
`audit_event`, whoever asks. The default is `None`, for ever, and the template declares no value.

## Decision

1. **Without a declared value nothing changes.** Every row stays, and the database refuses every
   deletion.
2. **`terp migrate upgrade` records the declared number** in a new table with one row,
   `audit_retention`. It is the one step of a deploy that runs as the owner of the tables. It reads
   `control_plane:control_plane` beside `--app-root` after the last revision. No declared value
   means that the recorded number goes. With `--sql` the script ends with the same statements.
   An app without a control plane hears nothing. When the control plane cannot be imported, or a
   declared number cannot be recorded, the command says so in one line on standard error, leaves the
   number as it was, and still succeeds.
3. **The database goes by the recorded number.** A row may be deleted when it is older than that
   many days. A day is 24 hours, whatever the time zone of the session. Every younger row is
   refused as before, and so is every change of a row, however old. Only the owner of the tables can
   change the number: a trigger refuses it to the app's own role. The trigger names the table by
   its schema, so it reads the same table in both layouts.
4. **The first deletion comes seven days later.** The week starts when a first or a lower number
   is recorded. A higher number holds at once and starts no new week, and so does taking the number
   out. The command says from when rows go, how many are that old now, and the date of the oldest.
   It repeats that at every deploy of that week.
   On PostgreSQL the command locks `audit_retention` (`IN EXCLUSIVE MODE`) before it changes the number.
   A removal shares the recorded number until its transaction ends, and writes that overlap pass that
   on to each other, so without the lock the change could wait until every old row was gone. With it,
   the command waits only for the transactions that have looked and not ended yet. The next write that
   looks for old rows waits for the command. Writes that do not look, and reading, go on.
5. **The app removes, while it runs.** After an audited write, the audit sink looks for rows past
   their time, once a day in each process. It deletes the oldest, at most 1,000, in the
   transaction of that write. One transaction removes one batch, however many changes it makes, so an
   import does not wait for a batch with each row. After a full batch the next transaction goes on.
   After the last one the process rests for a day. A change that is rolled back puts its batch back.
6. **Both numbers have to agree.** A row goes only when it is older than the days the running code
   declares and older than the recorded days. So a migration step that was forgotten, or a release
   that declares another number, can only keep rows for longer.
7. **The log says what went.** Each batch leaves one row: action `deleted`, type `AuditEvent`, id
   `retention`, with `{"removed": 1000, "older_than": "<time>"}`. The number is what the database
   deleted, not what was looked up. The row has no actor and no request id,
   also when a person's change was what started it, because that person did not remove anything.
8. **A gap between the two numbers is said.** When the declared number was never recorded, or the
   recorded one is higher, the app logs the warning `audit_retention_not_recorded` once a day. It
   names `terp migrate upgrade`.

The longest time that counts is 365,000 days, a thousand years. A higher number is recorded as that.

## Consequences

- **What stays:** no row of the audit log can be changed, ever.
- **What is given up:** the app's own role can delete rows that are past the recorded time, and the
  database does not require the row that reports it. The framework's own code always writes that
  row. In an app that declares no value, nothing is given up.
- **What a write costs.** PostgreSQL 17 on a busy server, a log of 300,000 rows, the lowest and highest
  median of two or three series. For the last line 156,000 of the rows were past their time; for the look
  that finds nothing, none were.

  | An audited write | |
  |---|---|
  | no declared value | 0.62 to 0.78 ms |
  | a declared value, resting | 0.68 to 0.69 ms |
  | the look of the day, nothing to remove | 2.0 to 2.4 ms |
  | with a full batch of 1,000 rows | 43 to 46 ms, 199 at most |

  The 156,000 rows were gone after 157 writes. During a backlog, 100 changes in one transaction took
  0.08 s, and 0.04 s without a declared value.
- **A deletion that the database refuses costs one change a day in each process,** however many rows
  are due: that change fails, and the process rests. A foreign key of an app's own table to `audit_event`
  does this, and no old row goes until it is removed. Where such a key is checked only at the end of
  the transaction (`INITIALLY DEFERRED`), every audited change fails for as long as 1,000 rows or more
  are due. The upgrade notes say to remove such a key first.
- **An app in which nobody changes anything removes nothing** until the next change. The log does
  not grow there either.
- **A write that is rolled back after a batch that was not full** leaves the rest to the next day.
- **A backup still holds what the log no longer has**, for as long as the backup is kept. A backup
  that is restored is cleaned again.
- **The space is used again for new rows.** The file on the disk does not get smaller by itself.
- **The revision cannot be marked `expand_only`** (ADR 0185), because it replaces a trigger. Going
  back over a change of the Terp version restores the backup in any case.
- `terp-migrate`, the command of the migrations package on its own, does not know the control plane
  and records nothing. Neither do the functions of `terp.migrations`. Use `terp migrate`.

There is no value in the template and no other default. How long an app keeps its history is for its
owner to say.

## Alternatives considered

- **A job with a schedule.** Every app that declares a value would need a scheduler, which keeps the
  whole app in memory, about 100 MiB (ADR 0262). A schedule that is forgotten is the same empty
  promise again.
- **Removing only in the migration step**, with the trigger off for a moment. An app that is not
  deployed for months would remove nothing, and every write would wait for the lock.
- **A switch in the session that the trigger reads.** Any statement of the app could set it.
- **The number as text inside the trigger function**, replaced at each deploy. It needs no table,
  but the app cannot read it, and every deploy could change a function.
- **A thread in the API.** In a test run it would open the configured database and not the test's.
- **A second word in the declaration**, "and really do it". The value is the instruction, and two
  words can disagree.
- **Archiving rows before they go, or a time per kind of record.** Nobody asked for either yet.
