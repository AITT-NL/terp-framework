# 0267 — A sign-in removes the sessions that ended

- **Status:** Proposed on 2026-12-24. Accepted when it is merged. Held by
  `apps/example/tests/test_refresh_tokens.py`,
  `tests/architecture/test_refresh_concurrency_postgres.py` and
  `tests/architecture/test_self_service_accounts.py`.
- **Date:** 2026-12-24.
- **Amends:** [ADR 0054](0054-refresh-token-sessions.md), section 4, last point, and its
  consequence about table growth: the rows of ended sessions no longer wait for a scheduled job
  of the app.
- **Relates:** [ADR 0196](0196-a-person-can-open-prove-recover-and-close-their-own-account.md),
  whose account tokens are removed in the same way;
  [ADR 0199](0199-a-queued-mail-is-sealed-at-rest.md), which leaves open how long the outbox keeps
  a delivered row, and still does.

## Context

Every sign-in and every renewal of a session writes a row in `identity_refresh_token`. A session
ends 14 days after its sign-in. After that its rows have no use. ADR 0054 has a function that
deletes them, `RefreshTokenService.purge_expired`, and asks the app to call it from a scheduled job.
Nothing in the framework or in the template calls it, so in an app that did not add the job the
table grows for as long as the app lives.

How fast is arithmetic, not a measurement. A page that is in use renews its session about every 15
minutes. Twenty people, seven hours a day, write about 580 rows a day and 145,000 in a year of 250
working days. The rows that are still needed are those of the last 14 days, about 6,000.

`identity_account_token` has the same shape. A request for a sign-up or a reset mail leaves a row
there, and nothing removes it.

## Decision

1. **A sign-in removes rows of sessions that ended.** `RefreshTokenService.issue` stores the new
   session, as before, and in the same transaction deletes rows whose `family_expires_at` has
   passed: the oldest first, at most 1,000. It holds for every way to sign in that opens a session.
   A sign-in that is refused or rolled back deletes nothing.
2. **The rows of a running session stay**, also the used and the revoked ones. They are how a used
   token that is presented again is noticed (ADR 0054, section 4).
3. **Nobody waits.** The rows are chosen with `FOR UPDATE SKIP LOCKED`. A row another transaction
   holds is left for the next sign-in. A renewal reads what its answer needs before its commit, so
   the answer is the same when a sign-in removes its row right after that.
4. **A reference from a table of the app does not stop a sign-in.** Such a table can refer to one of
   these rows without `ON DELETE CASCADE` or `SET NULL`, and then the database refuses to delete the
   row. The removal runs inside a savepoint, so only the removal is undone: the ended rows stay and
   the sign-in succeeds. One warning, `expired_rows_kept`, names the table and, on PostgreSQL, the
   constraint. It holds no value of a row.
5. **A request for an account mail does the same** for account tokens whose `expires_at` has
   passed, whatever the address.
   A link can expire while it is being redeemed, because hashing the password takes a moment. Then
   its row may be gone before it is marked as used. The account is written by then and nothing is
   left to mark, so the answer is the same.
6. **`purge_expired` stays**, with its name, its result and its meaning: every ended row, without a
   limit. It now sends one `DELETE` instead of loading each row. When the database refuses that, it
   raises, as before: somebody asked for it. No app has to call it.
7. **`family_expires_at` has an index.** One migration makes it. The release before this one runs on
   the migrated database as well. The account tokens are few and get none.
8. **The function that deletes, `remove_expired`, takes one of these two tables and no moment.** It
   is exported by the identity package because the users package needs it. It writes no audit
   record, so it must not be a way to delete anything else.

There is no setting. 1,000 is more than a sign-in normally adds: a session that is used seven hours
a day for 14 days leaves about 400 rows. So the table shrinks to what is needed and stays there. A
page that asks for data day and night, such as a screen on a wall, leaves about 1,350 rows in 14
days. An app that has only such pages still grows, by about 350 rows for each page every 14 days
instead of 1,350. It can call `purge_expired`.

## Consequences

- A sign-in takes a little longer. Measured on PostgreSQL 17, the middle of three runs, each the
  median of 100 calls of `issue`:

  | Rows in the table | before | after | after, without the index |
  |---|---|---|---|
  | 9,000, none ended | 0.9 ms | 2.3 ms | 3.5 ms |
  | 500,000, most of them ended, 1,000 go each time | 0.9 ms | 9.0 ms | 109 ms |

  A password check took about 120 ms on the same machine. The index was made in 0.1 s on 500,000
  rows.
- An old table empties by itself: 500 sign-ins for 500,000 rows. The space is used again for new
  rows. The file on the disk does not get smaller by itself. `VACUUM FULL` does that, and it locks
  the table while it runs.
- **One log line can be missing.** A used token that is presented after its session ended was
  answered with a 401 and logged as `refresh_token_reuse_detected`. Once the row is gone, the token
  is unknown: the answer is the same 401, without that line. A renewal is refused after the end of
  the session in both cases, so there are no days of grace.
- **A table of an app that refers to one of these rows** needs `ON DELETE CASCADE` or `SET NULL` on
  that reference. Without it the ended rows stay, because every sign-in starts with the same oldest
  ones, and every sign-in writes the warning. A reference that the database checks only at the
  commit (`DEFERRABLE INITIALLY DEFERRED`) is not covered: there the commit fails, and the sign-in
  with it. `Ref` does not make such a reference.
- In an app where nobody signs in any more, the last rows stay. Nothing is added there either.

### Which tables only grow

So that nobody has to go through the tables again:

| Table | Grows with | Removed by |
|---|---|---|
| `identity_refresh_token` | sign-ins, renewals | this decision |
| `identity_account_token` | requests for a mail | this decision |
| `audit_event` | every change | nothing, or the app's declared number of days ([ADR 0268](0268-the-audit-log-is-kept-as-long-as-the-app-declares.md)) |
| `outbox_message` (delivered rows) | jobs and events, only where the outbox is installed | nothing; ADR 0199 leaves it open |
| `webhook_delivery`, `sync_run`, `sync_record_log` | deliveries and synchronisations, only where installed | nothing; administrators read them as history |
| `resource_lease` | things that were ever leased | the lease job, when it is given `purge_idle_seconds` |
| all others | what people enter, or one row for each schedule | the app |

Sign-in attempts, request limits and idempotency keys are held in memory or in Redis, with an end
time.

## Alternatives considered

- **A job with a schedule.** The app would have to install a scheduler, and that process then keeps
  the whole app in memory, about 100 MiB (ADR 0262), for one statement.
- **Once at the start, or in `terp migrate`.** An app that runs for months would not clean up.
- **A thread or a timer in the API.** It is a second thing that can stop without anybody noticing.
- **At most once an hour.** It needs a clock in each process, to save one or two milliseconds on a
  request that checks a password.
- **At a renewal as well.** A session lasts at most 14 days, so everybody who uses the app signs in
  at least that often.
