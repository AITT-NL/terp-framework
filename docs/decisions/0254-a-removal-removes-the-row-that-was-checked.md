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
pays a bill and one that removes it at the same moment, that happened in a few percent of the
rounds (see *Measured*).

A change through the API seldom has this problem, because the caller sends the version it saw. A
removal sends none. A service that checks a row and then reads its version for a call to `update`
has the same problem as a removal.

## Decision

1. **`get` and `find` note the version of the row they hand out, until the transaction ends.**
   `update` and `delete` compare it with the row they are about to write, and answer 409
   `stale_data` when it is another one. This holds for a row that is removed and for a
   `SoftDeleteMixin` row that is stamped. No app has to change for it.
2. **The first version read in a transaction counts.** A service can check a row in one helper
   and read it again in the next, for something else. The second read does not replace the check.
3. **What the unit of work did or knows is no reason to refuse.**
   - It saves the row itself: the new version is the known one. This includes a change that waits
     on the row until the removal reads it, and a row that the unit removes and creates again
     under the same id. A savepoint that is rolled back takes all of that back.
   - The app holds the row and has it loaded again, with `session.refresh`, `session.expire` or
     `populate_existing`: the version it then sees is the known one. What `update` and `delete`
     load again themselves does not count as asked for.
   - It was refused: the caller has been told, and can check the new row and go on. The same holds
     when `update` refuses the version that the client sent.
4. **Only the version is kept, not the row.** Every 1,024 rows are packed into two sorted arrays,
   and arrays of about the same size are merged. So a row takes 16 bytes, however often it is
   read, and a write looks in a few arrays. A row that the unit saved itself stands in a dict,
   which is little next to what the framework keeps for each write already (see *Measured*). All of
   it goes when the transaction ends, by a commit or a rollback. Nothing is dropped before that.
   A row is found again by a 64-bit hash of its identity. In a transaction that reads a million
   rows, the chance that two of them share one is less than one in four million. The second would
   then be compared with the version of the first.
5. **Only `get` and `find` count,** and what calls them. A row from `list`, from a query on
   `base_query()` or from `session.get` is not noted. An app that keeps such a row in a variable
   until the write is safe already, because the session then does not read it again.

## Other ways that were weighed

- **Keep every row that was handed out.** The session would then never read it again. A job that
  reads 100,000 rows one by one would hold them all (see *Measured*).
- **Keep the last rows only, some hundred of them.** A check before that many other reads would
  silently not count. Refusing instead would stop a correct job every time it runs: one that
  first reads thousands of rows, and then removes some of them.
- **Keep the last versions only.** The same two problems.
- **Keep the versions in a dict.** Simpler, and right as well. It takes five times the memory,
  and a job that reads a million rows would notice.
- **Lock the row when it is read.** Every read by id would then make others wait, and most reads
  are not followed by a write.
- **A version in the request that removes.** Every client and every app would have to change.

## Consequences

- A removal or a change that went through before can now be refused with 409 `stale_data`. This
  only happens when somebody else saved the row after the transaction first read it by id. The
  same request again reads the new row, and checks that one.
- A job that reads a row, works for a long time and removes the row in one transaction meets this
  more often than a request does. It can end the transaction after each row, or handle the 409.
- The transaction is the limit. A check, a commit and then a removal are two transactions, and
  the removal is not held to the check. `write_transaction` and `WriteSessionDep` keep them in
  one.
- A service that calls `get`, lets go of the row and then reads it again with a query of its own,
  for example to lock it, can be refused although it checked the newest row. The first read counts
  there too. Read the row once, or hold it in a variable.
- `_save` writes the row that the caller holds, and the database compares its version. A change of
  your own is therefore safe when it checks that same row, and not another copy of it.
- `StaleDataError` is a kind of `ConflictError`. Code that catches a conflict around a removal, to
  do something else when a reference refuses, has to let `StaleDataError` pass. Closing an account
  did not. When the account was saved in that moment, the users service took the refusal for one by
  a reference: it kept the row, cleared the address and the password, and logged the wrong cause.
  It now answers the 409, and the same request again deletes the row.
- A script can write many rows with one `UPDATE` statement in a session of its own. SQLAlchemy
  leaves `version` alone then, and nothing changes. If the statement itself raises `version`, a
  row that was read by id before it is refused afterwards: read such rows after the statement.
- A rule that counts other rows is not covered: a loan can arrive after the open loans were
  counted. When the tool is really removed, a reference that is declared `RESTRICT` or
  `NO_ACTION` lets the database refuse. When it is stamped, or the reference cascades, the fact
  has to be saved on the tool itself. `terp guide service` says how.

## Measured

On one server with PostgreSQL 17 and Python 3.15, against the commit before this change. Times are
CPU, the median of seven rounds that take turns.

| | Before | After |
|---|---|---|
| A bill paid and removed at the same moment, over HTTP: paid, and gone all the same | 132 of 3,000 | 0 of 3,000 |
| A read by id in an open session | 976 µs | 962 µs |
| A request with a session of its own and one read by id | 1,287 µs | 1,317 µs |
| A change by id | 4,045 µs | 3,825 µs |
| A check and a removal | 2,817 µs | 2,780 µs |
| Memory for 98,000 rows read by id in one transaction | +0.9 MiB | +5.2 MiB |
| Memory for 98,000 reads of the same 5,000 rows | +0.4 MiB | +1.6 MiB |
| Memory for 10,000 rows changed by id in one transaction | +31.4 MiB | +32.5 MiB |

The differences in time are smaller than the spread between rounds. Timed alone, the added code
takes 2.5 to 4.3 µs for a read, 8 to 12 µs for a check and a removal, and 13 to 17 µs for a
change.

Of the 5.2 MiB, the versions themselves are 1.5. The rest was needed while packing, and the process
keeps it for later use. If the session kept the 98,000 rows themselves, that would take 154 MiB.

## What is built

`_checked_versions.py` in `terp.core` holds the versions, and `BaseService` uses it in `find`,
`update` and `delete`. `tests/architecture/test_checked_row.py` holds every decision above, on
SQLite and on PostgreSQL, with the other save exactly between the check and the write. The test for
closing an account is in `test_self_service_accounts.py`. To make room in `base_service.py`, the
query for one page after a cursor moved to `pagination.py`, unchanged.
