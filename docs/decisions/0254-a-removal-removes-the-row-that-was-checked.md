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
pays a bill and one that removes it at the same moment, that happened in one of ten rounds (see
*Measured*).

A change through the API seldom has this problem, because the caller sends the version it saw. A
removal sends none. A service that checks a row and then reads its version for a call to `update`
has the same problem as a removal.

## Decision

1. **`get` and `find` note the version of the row they hand out, until the transaction ends.**
   `update` and `delete` compare it with the row they are about to write, and answer 409
   `stale_data` when it is another one. This holds for a row that is removed and for a
   `SoftDeleteMixin` row that is stamped. No app has to change for it. A service with an `update`
   or a `delete` of its own that does not call `super()` compares only what it compares itself.
   In the framework that is the users service: its `update` compares the version that the client
   sent.
2. **The first version read in a transaction counts.** A service can check a row in one helper
   and read it again in the next, for something else. The second read does not replace the check.
3. **What the unit of work did or knows is no reason to refuse.**
   - It saves the row itself: the new version is the known one. This includes a change that waits
     on the row until the removal reads it, and a row that the unit removes and creates again
     under the same id. A savepoint that is rolled back takes all of that back.
   - The app holds the row and has it loaded again, with `session.refresh`, `session.expire` or
     `populate_existing`: the version it then sees is the known one. What `update` and `delete`
     load again themselves does not count as asked for.
   - It locks a row with `SELECT ... FOR UPDATE`: a row that this statement loads counts as read
     again, and so does the first read by id after it, of any row. Whoever locks and reads again
     has asked for the newest row on purpose. A first version of this change did not have this
     rule. With eight people at one row, each of whom read it by id, locked it, decided and saved,
     it refused 698 of 800 saves. Now all 800 go through, as before this ADR. A second read by id
     after the lock replaces nothing, as in decision 2. A check before the lock, with no read
     after it, is held to the version it saw.
   - It was refused: the caller has been told, and can check the new row and go on. The same holds
     when `update` refuses the version that the client sent.
4. **Only the version is kept, not the row.** One dict holds it, by a 64-bit hash of the row's
   identity. That takes 67 to 91 bytes a row, however often the row is read. All of it goes when the
   transaction ends, by a commit or a rollback, and nothing is dropped before that. So `get` and
   `find` return exactly what they returned before: a row that nobody holds is read again, and an
   app that polls in one transaction sees the newest state. In a transaction that reads a million
   rows, the chance that two of them share a hash is less than one in four million. The second would
   then be compared with the version of the first.
5. **Only `get` and `find` count,** and what calls them. A row from `list`, from a query on
   `base_query()` or from `session.get` is not noted. An app that keeps such a row in a variable
   until the write is safe already, because the session then does not read it again. A service
   whose `base_query()` leaves the version out, with `load_only` for example, notes nothing either.

## Other ways that were weighed

- **Keep every row that was handed out.** The session would then never read it again. A job that
  reads 100,000 rows one by one would hold them all (see *Measured*).
- **Keep the last rows only, some hundred of them.** A check before that many other reads would
  silently not count. Refusing instead would stop a correct job every time it runs: one that
  first reads thousands of rows, and then removes some of them.
- **Keep the last versions only.** The same two problems.
- **Keep the versions in packed arrays.** They take 16 bytes a row. A read of a million rows would
  then hold 65 MiB less. But noting a read takes seven to ten times as long, and packing, merging
  and searching need code and tests of their own.
- **Lock the row when it is read.** Every read by id would then make others wait, and most reads
  are not followed by a write.
- **A version in the request that removes.** Every client and every app would have to change.

## Consequences

- A removal or a change that went through before can now be refused with 409 `stale_data`. This
  happens when somebody else saved the row after the transaction first read it by id. The same
  request again reads the new row, and checks that one.
- A job that reads a row, works for a long time and removes the row in one transaction meets this
  more often than a request does. So does one that reads a row again and again in one transaction
  until it may act. It can end the transaction after each row, lock the row, or handle the 409.
- The transaction is the limit. A check, a commit and then a removal are two transactions, and
  the removal is not held to the check. `write_transaction` and `WriteSessionDep` keep them in
  one.
- The lock is seen in a statement of SQLAlchemy, and not in one that is written as text. SQLAlchemy
  has no public name for it, so `_checked_versions.py` reads a private one in one place. The tests
  for a locked row fail if a later version no longer has it.
- `_save` writes the row that the caller holds, and the database compares its version. A change of
  your own is therefore safe when it checks that same row, and not another copy of it.
- `StaleDataError` is a kind of `ConflictError`. Code that catches a conflict around a removal, to
  do something else when a reference refuses, has to let `StaleDataError` pass. Closing an account
  did not. When the account was saved in that moment, the users service took the refusal for one by
  a reference: it kept the row, cleared the address and the password, and logged the wrong cause.
  It now answers the 409, and the same request again deletes the row.
- A script can write many rows with one `UPDATE` statement in a session of its own. If that leaves
  `version` alone, nothing changes. If it raises `version`, a row that was read by id before it and
  that nobody holds is refused afterwards, although nobody else saved it. SQLAlchemy's bulk update
  by key raises `version` itself when the rows carry it. Run such a statement before the rows are
  read by id, or end the transaction in between.
- A rule that counts other rows is not covered: a loan can arrive after the open loans were
  counted. When the tool is really removed, a reference that is declared `RESTRICT` or
  `NO_ACTION` lets the database refuse. When it is stamped, or the reference cascades, the fact
  has to be saved on the tool itself. `terp guide service` says how.

## Measured

On one server with PostgreSQL 17 and Python 3.15, against the commit before this change. Times are
CPU, the median of seven rounds that take turns, and of fourteen for the list.

| | Before | After |
|---|---|---|
| A bill paid and removed at the same moment, over HTTP: paid, and gone all the same | 585 of 6,000 | 0 of 6,000 |
| A read by id in an open session | 719 µs | 751 µs |
| A request with a session of its own and one read by id | 1,136 µs | 1,046 µs |
| A change by id | 3,475 µs | 3,779 µs |
| A check and a removal | 2,271 µs | 2,366 µs |
| A list of 100 rows | 3,303 µs | 2,956 µs |
| Memory for 98,000 rows read by id in one transaction | +0.3 MiB | +10.6 MiB |
| Memory for 98,000 reads of the same 5,000 rows | +0.4 MiB | +0.7 MiB |
| Memory for 10,000 rows changed by id in one transaction | +31.5 MiB | +32.0 MiB |

The differences in time are smaller than the spread between rounds. Timed alone, the added code
takes 1.0 to 1.7 µs for a read, 4 to 5 µs for a check and a removal, and 7 to 8 µs for a change.

The versions take 67 bytes a row for 10,000 rows, 91 for 98,000 and 79 for a million, which is 85 MiB
then. If the session kept the 98,000 rows themselves, that would take 154 MiB.

## What is built

`_checked_versions.py` in `terp.core` holds the versions, and `BaseService` uses it in `find`,
`update` and `delete`. `tests/architecture/test_checked_row.py` holds every decision above, on
SQLite and on PostgreSQL, with the other save exactly between the check and the write. The test for
closing an account is in `test_self_service_accounts.py`. To make room in `base_service.py`, the
query for one page after a cursor moved to `pagination.py`, unchanged.
