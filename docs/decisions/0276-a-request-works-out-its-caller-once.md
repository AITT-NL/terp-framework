# 0276 — A request works out its caller once

- **Status:** Proposed on 2026-12-24. Accepted when it is merged. Held by
  `tests/architecture/test_request_principal.py`, `test_core_app.py` and `test_key_rotation.py`.
- **Date:** 2026-12-24.
- **Amends:** [ADR 0001](0001-terp-namespace-and-kernel-scope.md), *Kernel generalisation: the
  principal seam now reaches route bodies*. A route still reads its caller through
  `get_principal`. `create_app` no longer registers the app's provider as a dependency override
  to make that work.
- **Relates:** [ADR 0084](0084-runtime-applicability-classification.md) (outside `local` the
  override map is frozen, which stays),
  [ADR 0250](0250-password-checks-take-turns-and-wait-before-they-take-anything.md) (the limits on
  threads and connections, which stay).

## Context

`create_app` wrote the app's principal provider into `app.dependency_overrides`, so that
`Depends(get_principal)` in a route gave the signed-in caller. That had three costs.

1. **FastAPI built the dependency list of every request again.** Before it solves a route's
   dependencies, FastAPI looks whether the override map is empty. If it is, it uses the list it
   made when the app started. If there is one entry, whichever it is, it reads the signature of
   every dependency of the route again and builds its fields again, at every request. In a
   profile of the example app that was 18 to 20% of a read.
2. **A route that asks who is calling worked it out twice.** FastAPI remembers a solved
   dependency under the function a route names, not under the one that replaces it. The guard
   names the provider and the route names `get_principal`, so the provider ran for both, with its
   check of the token and its look at the account.
3. **An app with tenants checked the token once more**, in the tenant middleware.

## Decision

1. **The guard records the caller it decided on.** `RequestAuthorization`, the record the guard
   already puts on the request, has a field `principal`. `get_principal` reads it. The guard is
   the first dependency of every route of a module, for HTTP and for WebSocket, also when a
   stored answer is replayed. So whatever a route asks for gets the caller it decided on.
2. **Composition writes nothing into `dependency_overrides`.** The map belongs to tests, as the
   rule `no_dependency_overrides` already says to apps. Do not put an entry back: a single one
   makes FastAPI rebuild the list of every request.
3. **Where no guard ran, nobody is signed in.** `get_principal` then gives `None`, as it did
   where nothing overrode it.
4. **A token is checked once per request.** The auth capability keeps the claims of a token it
   checked on the request itself. It uses them again for the same token and until that token
   expires. Under a retired key a token counts for a short time only
   ([ADR 0189](0189-sealing-and-signing-retire-a-key-on-their-own-clocks.md)), and its kept
   claims count no longer than that. Another token on the same request is checked. A refused one
   is not kept. Nothing is remembered between requests. Whether the account still stands is asked
   once per request, and again when a write commits. It was asked twice for a route that asks for
   its caller.
5. **What never waits is not handed to a thread.** The two pagination dependencies and the check
   for a stored answer only look at values they have, so they are `async` now. The session, the
   provider, the guard and the endpoint can ask the database and keep their threads.

## Consequences

- Processor time of one API process per request, in the example app on PostgreSQL, before and
  after by turns on a busy server, medians of 9 turns of
  100 requests (a second series gave -10, -21, -13 and -20%):

  | | Before | After |
  |---|---|---|
  | list of 50 rows | 15.9 ms | 13.7 ms (-14%) |
  | one row | 10.5 ms | 8.2 ms (-22%) |
  | create | 12.7 ms | 10.7 ms (-16%) |
  | change | 14.8 ms | 12.9 ms (-13%) |

- A list hands 6 pieces of work to a thread instead of 8, one row 6 instead of 7, a create and a
  change 7 instead of 8.
- A test that overrides the app's own provider now changes what `get_principal` gives as well.
  `app.dependency_overrides.clear()` no longer takes sign-in away from the routes.
- The guard needs the database session before it decides. A test that replaces `get_session` by a
  function that itself asks `get_principal` therefore gets `None` there, and so does the rest of
  that request. Such a function asks the app's own provider instead.
- A provider can have a required parameter of its own, a header for instance. When it is missing,
  the answer is a 422 and the endpoint does not run, as before. A dependency of the route that
  asks for the caller used to be skipped then, and now runs with `None`. One that refuses an
  unknown caller answers with its own refusal instead of the 422.
- `AccessTokenClaims` has a field `expires_at`: when the claims stop counting. It takes no part in
  comparing two of them.

There is no setting to turn it off, and no migration.

## Alternatives considered

- **Replacing `Depends(get_principal)` in the routes when the app is composed.** A module's router
  can belong to several apps in one process, as in tests, so one app would change another.
- **Remembering FastAPI's dependency list, or an own way to solve dependencies.** That is a copy
  of FastAPI's inner work, to be kept equal to it.
- **A context variable for the caller.** Work started from a request, such as a job, would inherit
  it. It does not inherit the request.
- **An `async` guard that uses a thread only when a permission has to be looked up.** About 1%
  more, for a second path through the function that decides who may do what.
- **One dependency instead of the three small ones** that bind the audit actor, the reader and
  read-only. About 2%. Each is a control with a decision of its own.
- **Remembering checked tokens between requests.** That is a store of valid credentials in
  memory, to save about 0.25 ms.
