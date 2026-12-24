# 0263 — A health check costs little, an image ships Python's library compiled, and nginx runs two workers

- **Status:** Proposed on 2026-12-23. Accepted when it is merged. Held by
  `tests/architecture/test_api_health_probe.py`, `test_worker_heartbeat.py`,
  `test_deployment_generator.py`, `test_template_build_inputs.py` and `test_prod_profile.py`, and
  on a Docker engine by `tests/release_lane/`.
- **Date:** 2026-12-23.
- **Amends:** [ADR 0191](0191-readiness-asks-the-stores-a-deployment-requires-and-a-worker-reports-a-heartbeat.md)
  decision 3 (how the heartbeat's check starts, and how often it runs),
  [ADR 0187](0187-in-the-generated-state-the-framework-renders-the-build-files.md) decisions 1,
  2 and 5 (the fixed check of an API, which bytecode the backend image ships, and how often a
  heartbeat is checked) and
  [ADR 0062](0062-production-deployment-profile.md) decision 2 (how many workers the web tier
  runs).
- **Relates:** [ADR 0262](0262-an-idle-worker-or-scheduler-gives-its-memory-back.md), which made
  an idle worker and scheduler small. This makes the checks of them small.
  [ADR 0249](0249-generated-runtime-and-isolated-browser-inputs.md), which lets an app choose
  Python 3.13.

## Context

An app that nobody uses still used processor time, and nearly all of it went to its own health
checks. Docker starts a new Python for each check: for the API every 30 seconds, for the worker
and the scheduler every 10. Each one was expensive for two reasons.

- **It compiled a part of Python's own library again.** The official Python image has that
  library as source only. The app's user cannot write beside it, so nothing was kept. Every start
  of every process paid the same, the API's as well.
- **It imported more than it used.** `urllib` brings an HTTP client, `email` and `ssl` for one
  status line. `tempfile` costs as much as the rest of the heartbeat's check, for one path.

The web tier had a cost of its own. The nginx image starts one worker for every processor of the
server, so on a server with 16 processors one app ran 16.

Processor time, on a freshly generated project with its production profile, the old and the new
images side by side with half a processor for each container. The hour is calculated from ten
minutes. About 31 ms of each check is Docker entering the container.

| | before | after |
|---|---|---|
| one check of the API | 284 ms | 50 ms |
| one check of a heartbeat | 154 ms | 50 ms |
| the API, in an hour without use | 36.4 s | 11.4 s |
| the worker | 50.8 s | 12.4 s |
| the scheduler | 50.2 s | 12.2 s |
| the web tier and the database | 9.3 s | 9.2 s |
| the whole app | 146.6 s | 45.2 s |

The API's container also serves sooner after its start, because it no longer compiles what it
imports: after 2.0 s instead of 2.9, for 1.0 instead of 1.5 seconds of processor time (the median of
four starts). In memory of their own, the web tier went from 10.9 to 3.7 MiB on a server with 16
processors, and an idle worker or scheduler from 7.8 to 3.8 MiB.

## Decision

1. **The checks stay Python, and start with `-I -S`.** That is Python without the installed
   packages and without any Python setting of the app. The text is still the generator's, with the
   path or the role as its one argument.
2. **The API's check uses a socket.** It connects to the container's own port, sends one `GET`
   and reads the first line of the answer. A 2xx is healthy. A redirect goes to `urllib`, which
   follows it, as before. Everything else is unhealthy, and the line it got is the reason in the
   container's health log.

   Two things are better than before. An API that accepts a request and stays silent now gives a
   reason after 4 seconds, where Docker stopped the check after 5 without one. And the check no
   longer goes through a proxy that the app names in `HTTP_PROXY`, except to follow a redirect.
   The proxy cannot reach the container's own port, so such an API was only healthy where
   `NO_PROXY` named `127.0.0.1`. An API whose liveness path redirects still needs that.
3. **The heartbeat's check does not import `tempfile`.** It looks in the same directories in the
   same order as Python does, and reads the first that has the file. Where none has it, the reason
   in the health log names the file in the first of them. The JSON line it prints is the same, key
   by key, because a deploy tool reads it.
4. **A heartbeat is checked every 15 seconds with 2 retries, instead of every 10 with 3.** A
   stuck unit is reported at most 30 seconds after its own limit, as before. One failed check is
   still not enough. The API keeps its 30 seconds and 3 retries.
5. **The backend image compiles Python's own library.** It is one step in the last stage, before
   anything of the app, so later builds use it again. The bytecode is checked by the hash of its
   source, like the rest of the image. The step asks Python where its library is, so it also
   works on 3.13, and because `compileall` does nothing and reports success on a directory that
   is not there. `idlelib`, `tkinter` and `turtledemo` are left out, because a server does not use
   them.
6. **The web tier and a static site run two nginx workers with 2,048 connections each**, whatever
   the server has. Two and not one, so that a slow read from disk does not hold up everybody.
   The build edits the base image's own `nginx.conf` and then checks the result, so a base image
   that words it differently stops the build.

## Consequences

- An app keeps working when only half of this reaches it. The heartbeat file does not change, and
  the new checks need nothing but Python 3, so an old profile runs a new image and a new profile
  runs an old image.
- The backend image is 13 MB larger, which is 5 MB more to download.
- An API that needs between 4 and 5 seconds to answer its liveness path now fails the check. The
  old check had 5 seconds with its own start in it, so on a busy server it left the API about as
  long. It still takes three failures in a row.
- The two workers hold 4,096 connections together. nginx uses two for a request that goes on to
  the API, and for as long as a live-update stream is open. That is room for about 2,000 open
  streams for one app. Before, it was 512 for each processor of the server: 1,024 on two
  processors, and 8,192 on 16.
- Only an app with `"build": "own"` can raise that number. It sets
  `NGINX_ENTRYPOINT_WORKER_PROCESSES_AUTOTUNE`, a setting of the base image, to `"1"` under
  `web.environment` in its own profile, or it changes the numbers in its own
  `frontend/Dockerfile.prod`. The setting gives one worker for every processor the container may
  use, so it helps from three processors up, and with one it halves the number. A generated app has
  no field for it and goes to `"build": "own"` first (`terp deployment adopt --build own`).
- A build must not test the configuration with `nginx -t`. As root it leaves `/tmp/nginx.pid`
  behind, and nginx then does not start in the container.
- `terp release sign` does not change. It compares what is under `/srv` and the image's
  configuration, and Python's own library is under `/usr/local`.

## Alternatives considered

- **`bash` with `/dev/tcp`, or `sh` with `find`.** It takes 12 to 18 ms less for each check. But
  every text would hold a `$`, which compose, `terp promote` and every other reader of the profile
  must then treat in the same way. It would be a second reader of the heartbeat's JSON. And an app
  on a base image of its own may have no `bash`, while a backend image always has Python.
- **`curl` or `wget`.** The Python image has neither.
- **A heartbeat check every 30 seconds that fails at once.** It halves the checks again. But one
  slow moment of a busy server would report a healthy worker as unhealthy.
- **`start_interval`.** Docker Engine 25 and newer already asks every 5 seconds during the start
  period, and the resolved deployment has no field for it.
- **One nginx worker.** It holds a little less memory, and one slow read from disk then holds up
  everybody.
- **A limit on memory arenas (`MALLOC_ARENA_MAX`).** It saved 0.3 to 0.6 MiB in the API after 1,200
  requests.
- **Bytecode without column marks.** The files are 5% smaller, and an error in the log no longer
  points at the place in the line.
- **Python's `-OO`.** It removes `assert`, which the framework itself uses.
