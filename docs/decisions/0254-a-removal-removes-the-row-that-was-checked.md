# 0254 — A removal removes the row that was checked

- **Status:** Proposed on 2026-12-23. Accepted when it is merged.
- **Date:** 2026-12-23.
- **Relates:** [ADR 0006](0006-cross-cutting-controls-and-opinionation-policy.md) (the version of
  a row decides between two people who save it),
  [ADR 0038](0038-base-service-commit-ownership.md) (nested writes share one transaction),
  [ADR 0133](0133-a-reference-declares-what-a-delete-of-its-target-does.md) (a reference declares
  what a delete of its target does; it calls a concurrent change solved, and this ADR solves the
  part that was left),
  [ADR 0230](0230-a-declared-business-rule-holds-every-write-that-touches-it-and-its-owner-accepts-each-revision.md)
  (a savepoint takes back the work staged in it).

## Context

A service with a rule about what may go reads the row, raises if the row must stay, and then
calls `super().delete`. In practice it is written as `refuse_if_paid(self.get(session, id))`, and
nothing holds the row after that line.

A session keeps a row only as long as somebody holds it. So `super().delete` read the row again,
and removed the version it found then. If somebody saved the row between the two reads, that
version was never checked. A bill that was marked as paid in that moment was removed, although
the service refuses to remove a paid bill. In a small app on PostgreSQL, with one request that
pays a bill and one that removes it at the same moment, that happened in one of twenty rounds (see
*Measured*).

A change does not have this problem. It sends the version that the caller saw, and `update` refuses
any other. A removal sends none.

## Decision

1. **`get` and `find` note the version of the row they hand out, until the transaction ends.**
   `delete` compares it with the row it is about to remove, and answers 409 `stale_data` when it is
   another one. This holds for a row that is removed and for a `SoftDeleteMixin` row that is
   stamped. A service with a `get` or `find` of its own that does not call `super()` notes nothing,
   and one with such a `delete` compares nothing.
2. **The first version read in a transaction counts.** A service can check a row in one helper, and
   read it again in the next one for another rule. The second read does not replace the check. A
   row that is gone cannot be brought back, and a refusal can be repeated.
3. **What the unit of work did or knows is no reason to refuse.**
   - It saves the row itself: the new version is the known one. This includes a change that waits
     on the row until the removal reads it, and a row that the unit removes and creates again
     under the same id. A savepoint that is rolled back takes all of that back.
   - It changes the row through `update`: the version that was sent and accepted is the known one.
   - The app holds the row and has it loaded again, with `session.refresh`, `session.expire` or
     `populate_existing`: the version it then sees is the known one. What `update` and `delete`
     load again themselves does not count as asked for.
   - It takes a lock with `with_for_update()`: a row that this statement loads counts as read
     again, and so does the first read by id after it, of any row. Whoever locks and reads again
     has asked for the newest row on purpose. A second read by id after the lock replaces nothing,
     as in decision 2. A check before the lock, with no read after it, is held to the version it saw.
   - It was refused: the caller has been told, and the next version it reads by id counts.
4. **A change is judged by the version that is sent, and by nothing else, as before.** An earlier
   version of this change also compared the version that was read first. That refused a correct
   job: it reads a row, works for a while, reads the row again for its newest version and saves. As
   a job is one transaction, all its other work was lost as well.
5. **Only the version is kept, not the row.** One dict holds it, by a 64-bit hash of the row's
   identity. That takes 65 to 91 bytes a row, however often the row is read, and 117 to 172 in a
   transaction that takes a lock first. All of it goes when the transaction ends, by a commit or a
   rollback, and nothing is dropped before that. So `get` and `find` return exactly what they
   returned before: a row that nobody holds is read again, and an app that polls in one
   transaction sees the newest state. In a transaction that reads a million rows, the chance that
   two of them share a hash is less than one in four million. The second would then be compared
   with the version of the first.
6. **Only `get` and `find` count,** and what calls them. A row from `list`, from a query on
   `base_query()` or from `session.get` is not noted. An app that keeps such a row in a variable
   until the write is safe already, because the session then does not read it again. A service
   whose `base_query()` leaves the version out, with `load_only` for example, notes nothing either.
   A note belongs to one session, also when another is made with its `info`.

## Other ways that were weighed

- **The last read counts, not the first.** A job that looks again just before it removes would then
  go through. But two helpers that each read the row are ordinary code, and the second one
  would replace the check of the first.
- **Keep every row that was handed out.** The session would then never read it again. A job that
  reads 100,000 rows one by one would hold them all (see *Measured*).
- **Keep the last rows only, or the last versions, some hundred of them.** A check before that many
  other reads would silently not count. Refusing instead would stop a correct job every time it
  runs: one that first reads thousands of rows, and then removes some of them.
- **Keep the versions in packed arrays.** They take 16 bytes a row. A read of a million rows would
  then hold 65 MiB less. But noting a read takes seven to ten times as long, and packing, merging
  and searching need code and tests of their own.
- **Lock the row when it is read.** Every read by id would then make others wait, and most reads
  are not followed by a write.
- **A version in the request that removes.** Every client and every app would have to change.

## Consequences

- A removal that went through before can now be refused with 409 `stale_data`. This happens when
  somebody else saved the row after the transaction first read it by id. The same request again
  reads the new row, and checks that one.
- **A job or a script that waits, in one transaction, until somebody else has changed a row, and
  then removes it, is refused every time.** Code that reads the row again just before it removes it
  is refused when somebody saved the row in between, also when it looked at the new row.
  - What works: `session.refresh(row)` on the row in hand. When no variable holds the row any more,
    also a lock with `with_for_update()` and a read by id after it, or catching the 409 and looking
    again. A session does not load a row again that a variable holds. So `get` gives the old one
    there, and the database refuses its removal, as before.
  - What is not enough: a second `get`, a `list`, or `session.expire_all()` and a `get` when no
    variable holds the row.
  - The worker starts a failed job again, so what the job did outside the database is done twice.
- The transaction is the limit. A check, a commit and then a removal are two transactions, and
  the removal is not held to the check. `write_transaction` and `WriteSessionDep` keep them in
  one.
- A lock is seen on the outermost `SELECT` that the session runs, and with `session.get`. It is not
  seen inside a subquery or a CTE, in `from_statement`, on `session.connection()`, in SQL that is
  written as text, or as `LOCK TABLE` or an advisory lock. The removal is then refused if somebody
  saved the row between the first read and the removal, and the same call again works.
- SQLAlchemy has no public name for the lock on a statement, so `_checked_versions.py` reads a
  private one in one place. The tests for a locked row fail if a later version no longer has it.
- To see that lock, the session looks at the statement for every row that a query loads. That takes
  0.3 µs a row, where loading a small row takes about 7 µs.
- `_save` writes the row that the caller holds, and the database compares its version. A change of
  your own is therefore safe when it checks that same row, and not another copy of it.
- `StaleDataError` is a kind of `ConflictError`. Code that catches a conflict around a removal, to
  do something else when a reference refuses, has to let `StaleDataError` pass. Closing an account
  did not. When the account was saved in that moment, the users service took the refusal for one by
  a reference: it kept the row, cleared the address and the password, and logged the wrong cause.
  It now lets the 409 pass, and the same request again closes the account. The framework's own
  sign-in refuses such a request earlier: an account that was saved in that moment, by a sign-out on
  another device for example, gets a 403 `permission_denied` and is left as it was, and the person
  signs in again. That is as before.
- A statement that raises `version` itself is not the unit's own save. When a script runs such an
  `UPDATE`, or SQLAlchemy's bulk update by key with `version` in the rows, a removal of a row that
  was read by id before it is refused, although nobody else saved the row. So is a removal after a
  savepoint around such a statement was rolled back, or after the row was removed and an `INSERT`
  statement made it again under the same id. Two sessions on one connection count as two people.
  Run such a statement before the rows are read by id, or end the transaction in between. An
  `UPDATE` that leaves `version` alone changes nothing.
- A rule that counts other rows is not covered: a loan can arrive after the open loans were
  counted. When the tool is really removed, a reference that is declared `RESTRICT` or
  `NO_ACTION` lets the database refuse. When it is stamped, or the reference cascades, the fact
  has to be saved on the tool itself. `terp guide service` says how.

## Measured

On one busy server with PostgreSQL 17 and Python 3.15: commit `853dfb5c` of this change against
`c01b3d8a`, the commit of `main` it stood on. What `main` got since then does not touch this code.
Times are CPU, the median of 21 rounds that take turns, and of 14 for the list.

| | Before | After |
|---|---|---|
| A bill paid and removed at the same moment, over HTTP: paid, and gone all the same | 295 of 6,000 | 0 of 6,000 |
| A read by id in an open session | 985 µs | 967 µs |
| A request with a session of its own and one read by id | 1,303 µs | 1,396 µs |
| A change by id | 4,298 µs | 4,171 µs |
| A check and a removal | 3,076 µs | 3,007 µs |
| A list of 100 rows | 6,410 µs | 6,453 µs |
| Memory for 98,000 rows read by id in one transaction | +0.4 MiB | +10.6 MiB |
| Memory for 98,000 reads of the same 5,000 rows | +0.4 MiB | +0.6 MiB |
| Memory for 10,000 rows changed by id in one transaction | +31.5 MiB | +32.0 MiB |

The differences in time are smaller than the spread between rounds. The one for a request did not come
back in a second measurement, in which both versions take turns every 50 ms and each step is timed
alone. There the fastest tenth of the requests took at most 1,190 µs before and 1,172 after. For a
read that was 809 and 816, for a change 3,587 and 3,527, for a removal 2,299 and 2,340, and for a list
5,471 and 5,626. Timed alone, the added code takes 1.6 µs for a read, 6 µs for a check and a removal,
and 11 µs for a change.

The versions take 67 bytes a row for 10,000 rows, 91 for 98,000 and 79 for a million, which is 85 MiB
then. If the session kept the 98,000 rows themselves, that would take 155 MiB.

## What is built

`_checked_versions.py` in `terp.core` holds the versions, and `BaseService` uses it in `find`,
`update` and `delete`. `tests/architecture/test_checked_row.py` holds every decision above, on
SQLite and on PostgreSQL, with the other save exactly between the check and the write. It also runs
each way for a job to look again, those that work and those that are not enough. The test for
closing an account is in `test_self_service_accounts.py`. To make room in `base_service.py`, the
query for one page after a cursor moved to `pagination.py`, unchanged.
