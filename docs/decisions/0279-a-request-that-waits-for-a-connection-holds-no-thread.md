# 0279 — A request that waits for a connection holds no thread that the others need

- **Status:** Proposed on 2026-12-25. Accepted when it is merged. Held by
  `tests/architecture/test_waiting_for_a_connection.py`.
- **Date:** 2026-12-25.
- **Amends:** [ADR 0024](0024-health-endpoints-and-pool-config.md), decision 2: a SQLite file has
  the framework's pool too, with SQLAlchemy's own numbers. And
  [ADR 0065](0065-sync-data-layer-decision.md), point 2 of its decision: the number of threads is no
  longer a limit for the requests that wait for a connection.
- **Relates:** [ADR 0251](0251-the-api-has-the-one-limit-on-a-request-body.md) (an upload gives its
  connection back while it arrives, which stays).

## Context

FastAPI runs every synchronous step of a request in a thread: each dependency, then the endpoint,
then the commit. A request gives its thread back between two steps. Its session keeps the database
connection between them, from the guard's first read to the end. Threads and connections each have
a limit of their own.

When many requests arrived at the same moment, the ones that waited for a connection could hold
the threads that the others needed to finish. They could then wait for each other until
`DB_POOL_TIMEOUT` and fail, and `/health/live` waited with them.

## Decision

1. **A thread that waits for a connection does not count.** While it waits, the server's limit of
   threads is one higher, so there is always a thread for a request that has a connection. Java's
   `ForkJoinPool.ManagedBlocker` does the same.
2. **It happens in the queue of the connection pool.** The queue first tries without waiting. Only
   when nothing is free does it have the limit raised, for as long as that thread waits. So it
   holds for every session of the framework: the request's own, a second one, one that a
   capability opens, and an inline job's. A request that finds a free connection does nothing more
   than before.
3. **The thread only tells the event loop, and never waits for it.** It does so at the start of its
   wait and on every way out: a connection, the time-out, an error. The event loop changes the limit
   in that order. It may itself be waiting for that connection, or for a lock that the thread holds.
   When the app sets a limit of its own in the meantime, that one stays.
4. **`DB_POOL_TIMEOUT` keeps its meaning.** A request that gets no connection in that time fails
   with SQLAlchemy's own error, as before.
5. **A thread that no event loop started waits as before.** That is a command, a scheduler or a
   test. There is no limit there.
6. **Every engine with a pool of several connections has this queue,** a SQLite file's too.
   Development runs on one, and so does the check that opens every read, and they have the same
   threads. The numbers of its pool are SQLAlchemy's, as they were. A SQLite database in memory
   keeps the pool that SQLAlchemy gives it.
7. **A server starts with more threads than its pool has connections.** Every request that holds a
   connection can be waiting for one row that another request has locked. That one needs a thread
   to commit. With the default settings nothing changes. When `DB_POOL_SIZE` and
   `DB_MAX_OVERFLOW` together reach the limit of threads, the server starts with 25 threads more
   than connections. A limit of the app's own that is above the pool stays.
8. **`/health/live` runs on the event loop** and needs no thread. It says that the process is
   alive, and that does not depend on how many requests wait.

There is no setting for any of this, and an app has nothing to do.

## Consequences

- Requests that arrive together are answered one after the other. Measured with the example app as
  the image serves it (one process, PostgreSQL, the default settings), signed in: 120 lists of 50
  rows at the same moment were all answered within 0.57 s, 1,000 within 4.6 s, and 1,000 creates
  within 5.8 s. That was with a first form of decision 3. The final one, measured by turns with it
  on a busy machine, differed by no more than the noise.
- Each request that waits has a thread. With 1,000 at the same moment the process took 252 MB,
  against 151 MB with 10. A thread that had nothing to do for ten seconds ends when a next request
  comes. Where a container has a limit on processes, leave room for the requests you expect at one
  moment.
- 100 clients that asked without a pause for three minutes, one in four a create, got 17,065
  answers on a busy machine, without an error. The process stayed at about 104 threads and 162 MB, and the limit of
  threads was what it had been.
- One request after the other costs the same processor time as before, within the noise of the
  measurement.
- This is about threads. `DB_POOL_TIMEOUT` still ends a wait for a connection, and work that opens
  a session beside the request's own uses a connection for it: count that in the size of the pool.
- SQLAlchemy names the hook for the queue with an underscore (`QueuePool._queue_class`), in 2.0.44
  and in 2.1. In a version without it an app starts and waits as SQLAlchemy does, and the test that
  names the hook fails.
- Which event loop started a thread comes from a name in AnyIO that is not documented
  (`from_thread.threadlocals.current_token`), there from 4.0 to 4.16. AnyIO's own functions that use
  it all wait for the event loop. In a version without it a thread waits as SQLAlchemy does, and
  the tests of the limit fail.

## Alternatives considered

- **A turn on the event loop before the session is made.** It takes fewer threads, and 196 MB
  instead of 252 MB at 1,000 requests in a trial. But a request keeps its turn when it gives its
  connection back, so slow uploads and downloads would count for the others again, which ADR 0251
  ended. It also misses every session that is made elsewhere.
- **More threads, or more connections.** That moves the limit and keeps the wait for each other.
- **A shorter `DB_POOL_TIMEOUT`.** A request that has to wait would fail sooner.
- **Deciding by the number of connections in use, before the wait.** Another thread can take the
  last connection in between. Such a thread waits and still counts.
- **An async engine.** ADR 0065 says why not.
