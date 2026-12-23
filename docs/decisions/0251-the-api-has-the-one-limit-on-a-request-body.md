# 0251 — The API has the one limit on a request body

- **Status:** Proposed on 2026-12-22. Accepted when it is merged. *What is built* names the
  tests that hold each part.
- **Date:** 2026-12-22.
- **Relates:** [ADR 0062](0062-production-deployment-profile.md) (nginx in front of the API),
  [ADR 0066](0066-files-streaming-storage-port.md) (an upload is streamed into its store),
  [ADR 0067](0067-per-module-request-size-allowances.md) (a module's own allowance; decision 4
  makes it start where that record meant it to),
  [ADR 0146](0146-the-deployment-brings-the-scanner-the-platform-keeps-the-verdict.md) (an app
  registers its own scanner, which decision 5 calls for one file at a time),
  [ADR 0187](0187-in-the-generated-state-the-framework-renders-the-build-files.md) (the web
  image is generated).

## Context

The files capability takes files up to 25 MiB. In production no file over 1 MiB arrived. The web
container is an nginx, and nginx has a limit on a request body of its own: 1 MiB when nobody
writes another number, and nobody had. A user who uploaded a 3 MB file got an HTML page of nginx
instead of an answer the app can show. Development has no nginx, so nobody saw it before
production.

The API already limits every body: 1 MiB, or what a module asks for (ADR 0067), with a typed 413
that names the limit. A higher number in nginx would have been a second limit, to keep equal to
the first in every app and at every change.

Taking nginx's limit away is not enough. nginx also keeps a body until it has all of it, on its
own disk when it is large. Without a limit that disk has to hold whatever is sent. So nginx has
to pass a body on while it arrives, and then the API meets what nginx kept from it: a body that
does not name its length, a body that takes minutes, and a client that goes away halfway. Before
this decision the API answered the first with a 500 or a 400 outside the error envelope, held a
database connection for the whole of the second, and wrote the third as an error of the app.

## Decision

1. **The API has the one limit.** nginx takes a body of any size for the API
   (`client_max_body_size 0`) and passes it on while it arrives (`proxy_request_buffering off`).
   There is no number in nginx to keep equal to the API's.
2. **The generated web image sets both, however old the app's `frontend/nginx.conf` is.** They
   are in the `conf.d` file at http level that already holds `server_tokens`. What the app says
   in its own `nginx.conf` wins there, in the `server` block and in `/api/`. So the template's
   `nginx.conf` does not name the two: it says in a comment where they are. The example's image
   does not write that `conf.d` file, and names them in the `/api/` location of its `nginx.conf`.
3. **A body over the limit gets the same answer, whether or not it names its length:** the typed
   413 that names the limit. The API stops reading at the limit. Whatever the app answers to the
   body that was cut off, the client reads the 413. Only an answer that had already started is
   left alone. A route that takes no body would not notice the cut, and would do its work for a
   client that reads a 413. So when a body was cut off before the guard ran, the guard ends the
   request, and the route does not run.
4. **A module's own allowance starts when its guard lets the caller through,** if the module
   asks for that with `ModuleSpec.large_body_after_guard`. Until then the app's general limit
   holds. ADR 0067 meant the allowance for a caller who may use it. The files module asks for
   it, because its upload route reads the body itself, after the guard.
5. **An upload holds no database connection while it arrives, and is stored off the event
   loop, one file at a time.** The guard's connection goes back to the pool before the body is
   read. What the guard decided stays with the request, and is checked again when the upload is
   committed: a caller who lost access in the meantime gets a 403, and nothing is kept. An API
   process stores one file at a time, as it did on the event loop, because a scanner is usually
   one client with one connection to its engine. An upload that waits for its turn holds no
   thread and no database connection.
6. **A client that goes away in the middle of its body is not an error of the app.** If the app
   has no answer to the half body, the access line says 499, the word it already had for a client
   that leaves before the answer starts.
7. **Many uploads that start together take turns for the guard.** The guard now comes before the
   body, so an app that sends a whole selection of files at once has all of them at the guard in
   the same moment. In an API process five of them are with it at a time, in the order they came.
   That is a third of the database connections a process has by default, so the others, and the
   threads, are there for other requests. An upload that waits for its turn holds neither, and
   nothing of its body is read. The turn ends when the app first asks for the body, so a slow
   client never keeps one. A request without a body takes no turn. This holds for every module
   that asks for decision 4.

## Consequences

- Files up to 25 MiB arrive in production, and an app that raises the limit does so in its own
  code alone. An app on the generated build takes this with the upgrade: it renders its build
  files again and builds its web image.
- An app that wrote its own number in its `nginx.conf`, in the `server` block or in `/api/`,
  keeps that number, also after `copier update`.
- The settings hold for every location that nginx passes on to another server. An app that
  passes something else on beside the API sets a number in that location if it wants one.
- A proxy in front of nginx has its own limit, and is outside the profile.
- An upload over the general limit cannot carry an `Idempotency-Key`: replaying it would mean
  keeping the whole file in memory. It gets the 413. Terp's own `FileUpload` and `uploadFile`
  send no such key.
- Decision 4 is a choice for each module, because the framework reads JSON and body parameters
  before the guard. A module that imports large JSON, or declares its file as an `UploadFile`
  parameter, leaves it off.
- An upload calls an app's scanner and its storage adapter from a worker thread, no longer from
  the event loop's. A slow scan holds up the next upload and nothing else. The one turn is the
  upload route's: a route of an app's own that calls `FileService.store` does not wait for it.
- The API writes an upload over 1 MiB to its `/tmp` while it arrives. A container with a
  read-only root needs a writable `/tmp` with room for the uploads that arrive at one time.

## What is built

- **nginx.** `_generator_text.py` writes the three http-level lines into the generated
  `frontend/Dockerfile.prod`, and the template's own `Dockerfile.prod` has the same; the
  example's `nginx.conf` names the two in `/api/`. Held by
  `tests/architecture/test_prod_profile.py` and
  `tests/architecture/test_template_build_inputs.py`.
- **The real images.** `tests/release_lane/test_spa_image.py` puts the image in front of a real
  API, once with the template's `nginx.conf` and once with one from before this decision. A file
  of 25 MiB arrives byte for byte through an nginx with 1 MiB of disk. The API's own 413 arrives
  50 times out of 50, just over the limit and 2 MiB over it, with and without a length. Twenty
  uploads that stand still hold up nobody. An app's own number still wins, in the `server` block
  and in `/api/`.
- **The API.** `RequestSizeLimitMiddleware`, `ModuleSpec.large_body_after_guard` and the files
  router, held by `tests/architecture/test_streamed_request_bodies.py`. That an upload is
  checked again when it is committed is held by `apps/example/tests/test_files_api.py`.
- **Every pull request.** `prod-smoke.yml` sends a file of 3 MiB up and back through nginx, and
  a body over the limit with and without a length.

## Not done

- **A web image an app writes itself.** Its nginx needs the two lines in the `/api/` location.
  On `"build": "own"` with the template's `Dockerfile.prod`, `copier update` brings them.
- **The static site's web server.** It passes nothing on to an API, so no body of a user goes
  through it.
- **A progress bar or a resumable upload.**

## Alternatives

- **A number in nginx, 26 MiB say.** The smallest change. It is a second limit: an app that
  raises its own would meet nginx's page again, and only in production.
- **nginx keeps the body until it has all of it.** It hides slow clients from the API, but every
  body then goes to nginx's disk first, and without a limit there is no telling how large that
  disk has to be.
- **The two lines in the template's `nginx.conf` as well,** where people look for them. The next
  `copier update` would put them over a number the app had set in its `server` block. Beside one
  it had set in `/api/` they would be there twice, and nginx does not start then.
- **Several files stored at the same time.** Quicker when many people upload at once. Every
  registered scanner would have to be safe to call from several threads, and an ordinary client
  with one connection is not.
- **Every module's allowance starts after the guard.** One rule instead of a choice. It would
  refuse what apps take today: a JSON import over 1 MiB, and an upload route that declares its
  file as a parameter.
