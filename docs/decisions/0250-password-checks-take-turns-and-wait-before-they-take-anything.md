# 0250 — Password checks take turns, and wait before they take anything

- **Status:** Proposed on 2026-12-22. Accepted when it is merged. *What is built* names the
  tests that hold each part.
- **Date:** 2026-12-22.
- **Amends:** [ADR 0077](0077-idempotency-keys-for-unsafe-methods.md) (a 499 releases an
  `Idempotency-Key`, as a crash and a 5xx do).
- **Relates:** the login throttle of
  [ADR 0031](0031-session-management-token-revocation-and-login-lockout.md) counts failures per
  account, and the request limit of
  [ADR 0115](0115-a-rate-limit-is-scoped-the-way-a-body-cap-already-is.md) counts requests per
  address. This one counts the work of the process. A request runs on a worker thread and takes
  a connection from the pool
  ([ADR 0065](0065-sync-data-layer-decision.md),
  [ADR 0024](0024-health-endpoints-and-pool-config.md)). A module declares the size of a body
  ([ADR 0067](0067-per-module-request-size-allowances.md)).

## Context

Argon2 takes 64 MiB of memory for every password it checks. That is on purpose: it makes a
stolen hash expensive to guess. But nothing limited how many checks ran at once. The database
pool did, by accident. It has fifteen connections by default, so there were at most fifteen
checks, or 960 MiB.

A small container has less than that. With 512 MiB and half a CPU, eight people who signed in at
the same moment ended the API, in three runs out of three.

A limit on the checks alone moves the problem. A sign-in reads the account first, so one that
waits for its check waits with a database connection and a worker thread in hand. In a rush there
are none left for the other requests. In the same container, with only that limit, the median of
the ordinary reads was about 5 seconds while 25 people signed in, and the slowest took 8.5.

## Decision

1. **A process computes at most `PASSWORD_HASH_CONCURRENCY` password hashes at once, 2 by
   default.** The limit is in `hashing.py`, around each of the three functions, so it holds for
   every caller: a route, a job, a command, an app's own code. A value below 1 refuses the start.
2. **A request that will need a hash waits for its turn first.** It waits on the event loop,
   before it has a database connection or a worker thread. These routes wait: `/login`,
   `/native/login`, `/token`, and `/verify`, `/password-reset/confirm` and `/me/close` of
   self-service. A turn and a run are two things, always taken in that order, so one of each is
   enough for every route.
3. **The wait is in the route class, not in a dependency.** The composition root puts its own
   dependencies before a route's. One of them is the guard, which reads the database for a caller
   who sends a token. A dependency of the route would wait after that, with the guard's
   connection in hand. The test of a rush fails on that shape.
4. **Nobody waits in the line for longer than 30 seconds, and that decides who is refused.** On
   half a CPU, 25 people who sign in at the same moment are all served within about 15 seconds.
   Of 100 people about 70 are served, and after 30 seconds the others are told to come back. On
   four CPUs, 200 people are served in about 10 seconds. A proxy in front of an app commonly
   gives up after 60. What shortens the wait is more CPU: a whole one serves the 25 in about 5
   seconds.
5. **The number of places bounds memory, and not the wait.** 512 requests may wait. A request
   keeps its body while it waits, so the auth and accounts modules also declare a body of at most
   64 KiB. The longest request to any of their routes is smaller. When 600 people signed in at
   the same moment and the line was full, the API with 512 MiB came to 310 MiB. Whoever comes
   when the line is full is refused at once, on a large server too. The two bounds of the line
   are constants. An app can declare another size for a body, and with a larger one a full line
   takes more memory.
6. **Past either bound the answer is a 503 `password_checks_busy` with `Retry-After`.** It is not
   a 429, because this caller did nothing too often. It is given before the account is read, so
   it says nothing about the account.
7. **A turn covers the work, and nothing that depends on the caller's network.** The body is read
   before the turn is taken, and the answer is sent after the turn is given back. A client that
   leaves while it waits gives up its place at once. The server does not cancel its request, so
   the line listens for it. Only a disconnect says that the client left. An app's own middleware
   may hand out something else, and then the request stops listening and waits for its turn.
8. **A client that left can come back with the same `Idempotency-Key`.** Its request ends with a
   499, which nobody reads. Nothing was done for it. So a 499 does not complete the key, and the
   retry is the first execution.
9. **The limit and the line are for one process.** The production profile runs one API process.
   Each further worker process has a limit and a line of its own. The most that password checks
   can take is the number of processes, times `PASSWORD_HASH_CONCURRENCY`, times 64 MiB. In that
   container one process stayed below 300 MiB while 25 people signed in, and two reached the
   limit of 512 MiB.

## Why it is not the pool

A smaller pool would limit password checks by limiting everything else, because every request
needs a connection. The pool says how many requests the database serves at once. It says nothing
about memory, and whoever raises it for speed would raise the peak by 64 MiB for each connection
without knowing. And a request that waits for a connection does so with a worker thread in hand.

## Consequences

- An unknown address, an inactive account, an account without a password and a wrong password
  still take the same path. Each takes one turn and one run.
- The throttle still answers before a password is checked. A caller in backoff waits for a turn,
  is refused as soon as it comes, and gives it straight back. When the line is full, that caller
  gets the 503 like everybody else.
- During a rush, other requests share the CPU with the checks and nothing else. While 25 people
  signed in, the median of the ordinary reads was 0.3 to 0.4 seconds in each of five runs, and the
  slowest took 0.8. When it is quiet a read takes 0.02.
- While the line is full, new sign-ins are slow or refused, and everybody who is signed in goes on
  working.
- The administrator's routes that set a password stay out of the line, so a rush of sign-ins
  cannot make the app refuse its administrator. They keep to the limit, and so does an app's own
  route that hashes. Leave passwords to the login and accounts modules.
- An `AppError` can now name a `retry_after`, which the error handler sends as the header.

## What is built

- **The limit.** `terp.capabilities.auth.hashing` and the setting in `terp.core.config`.
- **The line.** `terp.capabilities.auth.turns`: the line, the 503, the route class and the size of
  a body.
- **The key.** The kernel's `IdempotencyMiddleware`.
- **The tests.** `tests/architecture/test_password_turns.py` holds decisions 1 to 8, the rush of
  decision 2 against the real pool on SQLite and on PostgreSQL. `test_idempotency.py` holds the
  499 in the kernel, and `test_core_app.py` the header.

## Not done

- **A line across processes or hosts.** Each has its own memory, and that is what is limited.
- **A route of an app's own in the line.** The route class is not public. The capabilities have
  the routes that check a password.

## Alternatives

- **A route dependency that waits.** See decision 3.
- **FastAPI's `Depends(max_concurrency=...)`.** Its line is endless, nobody in it is ever told to
  come back later, and each event loop has its own. It also waits where a dependency waits.
- **As many places as a small server can serve in time.** Half a CPU serves about 60 people in 30
  seconds. With as many places, a larger server refuses people whose turn would have come.
- **A limit on all requests of the server.** It would refuse a page load for the sake of a
  sign-in.
- **Less memory per hash.** Every stored password would be easier to guess, for good.
