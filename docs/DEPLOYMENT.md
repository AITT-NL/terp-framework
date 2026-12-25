# Deploying a Terp app

How to run a Terp application in production (ADR 0062). The reference hosting target is
a **single host running Docker Compose** — the production profile in
`docker-compose.prod.yml`. Kubernetes and PaaS manifests are intentionally deferred until
a consumer proves the need; the profile's shape (one-shot migrate job → immutable API
image → static-SPA web tier) translates directly to an init-container / Job when that day
comes.

## Topology

```
browser ──► web (nginx, port 8080)
              ├── /            static SPA bundle (vite build, SPA fallback)
              └── /api/…  ──►  api (uvicorn, immutable image)
                                 └── db (Postgres 17)
   one-shot, before api serves:  migrate (terp migrate upgrade)
```

- The SPA is served **same-origin** with the API behind nginx, so production needs no
  CORS configuration (`BACKEND_CORS_ORIGINS` stays empty unless you split origins; an app
  that declares `CorsPolicy.from_environment()` allows the origins it names, ADR 0210).
- `migrate` runs to completion before `api` starts (`service_completed_successfully`);
  the app's fail-closed boot guard (`PendingMigrationsError`, ADR 0027) backs the
  ordering up at runtime — an API with a stale schema refuses to serve.
- There is **no seed service**: `terp seed` refuses `ENVIRONMENT=production` by design.

## Quickstart (single host)

For a fresh bundled PostgreSQL database, use the scaffold's
`compose.runtime-role.yml` together with the base profile on every invocation.
The migration service connects as the database owner. The API connects as
`terp_rt`. Give a database-backed Terp jobs worker or scheduler the restricted
connection. A separate worker that only calls the API needs the API URL and its
own service-account credential. Keep database URLs and the API signing key out
of that worker's environment.
Existing volumes need the schema adoption procedure below before switching layouts.

Load `SECRET_KEY`, `POSTGRES_PASSWORD` and `TERP_RUNTIME_DB_PASSWORD` from
your secret store. Generate separate random hex values for both database
passwords so they can be used directly in the connection URLs.

```bash
export COMPOSE_FILE=docker-compose.prod.yml:compose.runtime-role.yml
export TERP_RELEASE_TAG="$(git rev-parse --short=12 HEAD)"
docker compose build api
docker compose up -d --wait db

# Once, on the new database. Enter the runtime password at the psql prompt.
docker compose exec db psql -U app -d app -c 'CREATE ROLE terp_rt LOGIN' -c '\password terp_rt'

# The migration service upgrades, grants and checks the runtime role before the API starts.
docker compose up -d --wait --build

# Supply the first administrator's password through TERP_USER_PASSWORD.
docker compose run --rm -e TERP_USER_PASSWORD api \
  terp user create admin@your-domain.example --role admin
```

The repository example uses database and owner `terp` in place of `app`.
Its overlay already selects those names.

The base profile also gives each serving backend unit the restricted login.
With the bundled database it requires `TERP_RUNTIME_DB_PASSWORD`. Only the migration
service receives the owner connection. Keep both files selected for subsequent
starts with per-module schemas so the migration service applies
and checks the grants for every schema in each release. Export `COMPOSE_FILE`
in each deployment shell, including during rollback or key rotation.

For a base-only deployment, including `terp promote` of a generated release, provision
`terp_rt` as above. With its default flat layout, run
`docker compose -f docker-compose.prod.yml run --rm migrate terp migrate grant-runtime terp_rt --app-root /srv/app`
as the owning login before the first promotion. Its grants cover existing tables and its
default privileges cover future tables. When upgrading an existing volume, provision and
grant before starting the first image that uses the new runtime login. Keep the volume
and owner credentials. Existing signed profiles retain their original configuration.
Update the promotion tool to recognize the new Compose interpolations before signing
or promoting a newly rendered release.

If the declaration has an API and no migration unit, `terp promote` uses
one-off API containers to read migration versions, check rollback compatibility,
and upgrade the schema. Set `TERP_MIGRATION_DATABASE_URL` in the promotion
process to the owning connection for these commands. The running API keeps
its restricted connection. An invocation without this override uses the API
connection for both, so a restricted login will refuse schema changes.

For a managed database, supply
the restricted application URL in `DATABASE_URL` and the owner URL in
`TERP_MIGRATION_DATABASE_URL`. The host supplies and validates both accounts. If no migration URL is
provided for an explicit runtime URL, the migration step uses that same connection.
An older signed release may still use the original shared owner connection for serving;
inspect its profile and role assignments before rollback.

The profile publishes its HTTP entry point on `127.0.0.1` by default. Route
external traffic through a TLS ingress. If that ingress connects to another
host interface, set `TERP_BIND_ADDRESS` to its address and restrict that port
to the ingress. A deployment executor that publishes its own ports owns their
binding and TLS configuration.

Serve browser traffic over HTTPS. The production refresh cookie carries the
`Secure` flag, so login requires a secure browser connection.

### Verify the route from an API client

If a worker or publisher calls the API over the network, configure it to use
HTTPS and verify the certificate for the configured hostname before sending
its service-account secret or bearer token. A private network still needs
an authenticated endpoint.

During rollout, use the same network and hostname as the deployed caller.
For an app with the identity module, an anonymous `GET /api/v1/me/` should reach
the application and return HTTP 401. Then use the caller's
normal credentials for a permitted read or an ordinary poll and confirm it
succeeds. A browser loading the sign-in page only exercises the browser route.
If ingress denies the machine request, check its routing and access policy
before changing application grants. A host that offers internal HTTPS ingress
can route these clients privately while keeping the browser allowlist in place.

## Environment reference

Production is **fail-fast**: with `ENVIRONMENT=production` the app refuses to boot on a
weak `SECRET_KEY`, `DEBUG=true`, SQLite, CORS `*`, or an insecure refresh cookie
(`terp.core.config`, mirrored by the structure tests in
`tests/architecture/test_prod_profile.py`). A `SECRET_KEY` or `DATABASE_URL` it was not given
is named first, as "not set".

The profile and the generated image set `ENVIRONMENT` themselves. An app you host another way,
such as a service on a server or an image of your own, has to be told where it runs (ADR 0270):

- Without `ENVIRONMENT` it does not start on a database server. The refusal names
  `ENVIRONMENT=production`, for where people use the app, and `ENVIRONMENT=local`, for where it
  is developed.
- With an `ENVIRONMENT` that is empty in the process, such as a form field left blank, and not
  given in `.env`, it does not start on any database. The empty value would also hide the one an
  image sets.
- With `ENVIRONMENT=staging` it refuses a missing `SECRET_KEY` or `DATABASE_URL`, and an example
  value as key. The other demands of production do not hold there.

| Variable | Required | Notes |
|---|---|---|
| `ENVIRONMENT` | yes | `production` (set by the profile and by the generated image); `staging` and `local` are the other two (ADR 0270) |
| `SECRET_KEY` | yes | ≥ 32 chars; signs access tokens and seals values at rest, each through a key derived for that use (ADR 0055, 0189) |
| `SECRET_KEY_FALLBACKS` | no | Previous keys, comma-separated, that only **verify** signatures, each for its own lifetime (ADR 0076, 0189); each ≥ 32 chars, never `SECRET_KEY` itself — see [Rotating `SECRET_KEY`](#rotating-secret_key) |
| `SECRET_KEY_DECRYPT_FALLBACKS` | no | Previous keys, comma-separated, that only **decrypt** values sealed at rest, until `terp secrets reseal` has moved them (ADR 0189); same rules |
| `POSTGRES_PASSWORD` | yes | Bundled Postgres; compose fails fast when unset |
| `TERP_RUNTIME_DB_PASSWORD` | bundled database | Password for the restricted `terp_rt` serving role |
| `TERP_RELEASE_TAG` | yes | The tag of this release's images, `<project>-backend-prod:<tag>` and `<project>-frontend-prod:<tag>` (ADR 0185), a static site's `<project>-site-prod:<tag>` (ADR 0198), and the conformance suite's `<project>-conformance-prod:<tag>`, which no service runs (ADR 0219): a Docker tag, new for every release, so the previous release's images stay on the host and can be started again. Compose fails fast when unset; it cannot tell a stale value from a new one, so set it per release. Platform-owned: `environment.schema.json` may not declare it |
| `TERP_MIGRATION_DATABASE_URL` | managed database | Owning connection for the migration step |
| `DATABASE_URL` | derived | Defaults to the bundled `db` service. Set it to run on a managed/external PostgreSQL — then also drop the `db` service (and the `depends_on` waiting on it) with a compose override |
| `BACKEND_CORS_ORIGINS` | no | The browser origins that may call the API, as a JSON list, for a control plane that declares `CorsPolicy.from_environment()` (ADR 0210); empty serves none. An entry that is not an origin refuses the boot, and so does `*`. A control plane that declares its CORS in source does not read it |
| `TERP_EDGE_HOPS` | no | The proxy hop a deploy tool's own edge puts in front of the app, set by that tool: `1` on a unit reached through the edge alone, unset (or `0`) otherwise. On a unit a caller can reach directly it would trust an `X-Forwarded-For` entry that caller wrote. `create_app` adds it to the count `SecurityConfig.trusted_proxy_hops` declares, which counts only the app's own proxies (ADR 0220). Any other value refuses the boot. Platform-owned: `environment.schema.json` may not declare it |
| `HTTPS_PROXY` | no | The forward proxy a host whose only way out is one sends outbound `https` through, set by the deploy tool: `http://host:port`, or `http://user:password@host:port` where the proxy asks for credentials. The egress client tunnels each declared request through it with `CONNECT`, and the proxy resolves the name (ADR 0242). A value it cannot read refuses the boot. Executor-owned: a release may not set it, in either spelling. On Linux only this spelling is read, never `https_proxy`; on Windows, whose environment ignores case, the two are one variable |
| `NO_PROXY` | no | The destinations reached directly beside `HTTPS_PROXY`: `*`, host names, domains (`.example.com`), IPv4 and IPv6 addresses and CIDR networks, comma-separated, each but `*` with an optional `:port`, by the grammar terp-spec states in `docs/proxy-variables.md`. Loopback is always direct. An entry the client cannot read refuses the boot (ADR 0242). Executor-owned |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` / `DB_POOL_TIMEOUT` / `DB_POOL_RECYCLE` | no | Pool tuning (ADR 0024). When every connection is in use, a request waits for one, and fails if it gets none within `DB_POOL_TIMEOUT` seconds. The requests that wait do not hold up the others (ADR 0279) |
| `REFRESH_TOKEN_TTL_SECONDS` / `REFRESH_FAMILY_TTL_SECONDS` | no | Session windows (ADR 0054). A later sign-in removes the rows of a session that ended, so no job has to (ADR 0267) |
| `REFRESH_COOKIE_SECURE` | no | Derived on in production; do not disable |
| `PASSWORD_HASH_CONCURRENCY` | no | How many passwords one API process checks at once (default 2, ADR 0250). Each takes 64 MiB. A value below 1 refuses the boot. See *Sign-ins and memory* below |
| `DB_SCHEMA_LAYOUT` | no | `per-module` places each package's tables in its own PostgreSQL schema (ADR 0070) |
| `WEB_PORT` | no | Host port for nginx (default 8080) |
| `WEB_PORT_<UNIT>` | no | Host port of a static site's nginx, e.g. `WEB_PORT_SITE` for unit `site` (default 23101; ADR 0198) |

### App-declared variables (`environment.schema.json`)

Variables the app itself needs (an SMTP relay, a third-party API key, a feature
flag) are **declared, never invented at deploy time**: add them to the
check-in manifest `environment.schema.json` at the project root — the same
JSON-schema dialect the deploy-target kinds use. Names are UPPER_SNAKE
(`^[A-Z][A-Z0-9_]{0,63}$`); the platform-owned names in the table above may
not be shadowed; `"format": "secret"` marks a value as write-only sealed
custody.

Both compose profiles forward the declared variables through one generic seam:
the backend services read an optional `.app.env` next to the compose file
(`required: false` — plain `docker compose up` works without it). A deploy
pipeline (the Terp Studio) renders exactly the declared keys into that file,
owner-only; deploying by hand, write it yourself. `.app.env` is gitignored and
dockerignored — it may hold secrets and must never be committed or baked into
an image. Frontend (`VITE_*`) values are build-time, not run-time, and do not
belong in this manifest.

A value only a deployment needs is declared `"requiredIn": ["production"]` rather than
`required`, so the development loop is not asked for it. An outgoing mail relay is the common
case: `MAIL_FROM` and `SMTP_HOST` are required where production runs, the relay is external,
and every environment that is not production gets a mail catcher offering TLS instead, its
authority named in `SMTP_CA_FILE`. A real relay outside production is an operator's choice for
that one environment, kept with the deploying tool's environment policy and never in the
app's files. `uv run terp guide mail` has the declaration block.

## Least-privilege database (optional hardening)

Two opt-in tiers on PostgreSQL, applied in order (ADR 0070 / ADR 0071):

1. **Per-module schemas** — each package's tables live in their own schema instead of
   one flat `public`. Fresh database: set `DB_SCHEMA_LAYOUT=per-module` on the
   `migrate` and `api` services before the first upgrade. Existing database: move it
   in place once (idempotent; data moves with the tables, migration state stays in
   `public`):

   ```bash
   docker compose run --rm migrate terp migrate adopt-schemas
   ```

2. **Owner / runtime role split** — migrate as the owning role, serve as a login that
   holds ONLY DML. The database itself then refuses DDL and any write to `public`
   (migration state included), no matter what the app process does:

   ```bash
   # once, as the database admin:
   psql -c "CREATE ROLE terp_rt LOGIN PASSWORD '…'"
   docker compose run --rm migrate \
     terp migrate grant-runtime terp_rt
   ```

   Point the `api` service's `DATABASE_URL` at `terp_rt`; keep the `migrate` one-shot
   on the owning role. Run `grant-runtime` as that same owning role — or pass
   `--owner-role <role>` so `ALTER DEFAULT PRIVILEGES` is scoped to it — and future
   upgrades keep the runtime covered automatically (re-running after an upgrade is
   idempotent and cheap). One deliberate boundary: the runtime role spans every
   module's write schema — audit/outbox rows commit atomically with the business
   write on one session (ADR 0007/0045) — so module-to-module isolation stays
   code-enforced, not database-enforced.

   `grant-runtime` also revokes `EXECUTE` from `PUBLIC` on every function, procedure,
   aggregate and window function in the app's schemas, and through the owning role's
   default on the routines it makes later, so a `SECURITY DEFINER` function a migration
   made, or an aggregate over one, cannot reach past the runtime role's grants. Triggers
   keep firing, and an extension's functions are left to the extension. If the app's statements reach a function of its own, wherever the call
   sits (the statement, a view, a column default, a generated column, an index
   expression, a check, a policy, or a trigger function), grant it to the runtime role
   (`GRANT EXECUTE ON FUNCTION … TO terp_rt`): `grant-runtime` does not, and a re-run
   keeps that grant.

   On a database you provision yourself (a managed or external PostgreSQL, where the
   `db` service is dropped), Terp creates no role: check the two you made before the
   first deploy, as the owning role. It reads the catalog, changes nothing, and lists
   each failure with what to change, such as a runtime role that is a superuser, may
   `CREATE` in a schema, owns a table, or is a member of the owning role:

   ```bash
   docker compose run --rm migrate \
     terp migrate check-roles terp_rt --owner-role <owning role>
   ```


## Operational notes

- **Health:** `GET /health/live` (process up) and `GET /health/ready` (the database, and
  every shared store a `require_shared_*` made mandatory, reachable; ADR 0024, ADR 0191;
  and the schema not behind the code where `migration_readiness` asks, ADR 0221) on
  the API. The profile probes the API on its liveness path and the web tier on its root, and
  a worker or a scheduler on the heartbeat its own loop writes, with `--wait`-able checks
  and `restart: unless-stopped`. The API is checked every 30 seconds and is unhealthy after
  three failures in a row. A heartbeat is checked every 15 seconds and is unhealthy after two,
  so a stuck unit shows at most about 30 seconds after its heartbeat has gone out of date (ADR
  0263). Workers stay out of readiness: a queue nobody drains is a reason to page someone, not
  to take the API out of the load balancer.
- **Stopping a worker or a scheduler:** `docker compose stop` sends SIGTERM; `terp jobs
  worker --forever` finishes the job it runs and gives the rest of its batch back, and
  `terp jobs scheduler` lets its ticks finish. A job that outlives the stop grace is killed
  and redelivered once its lease lapses. A restarted scheduler applies each schedule's
  declared misfire policy to the cron times it missed, when the app keeps its schedule
  ledger in the database (`terp guide jobs`).
- **Builds install the committed locks:** the template's backend image runs `uv sync
  --locked --no-dev` and its web image `npm ci`, so an image holds exactly what `uv.lock` and
  `frontend/package-lock.json` record, and a lock that disagrees with its manifest stops the
  build. Commit both locks; `uv lock` and `npm --prefix frontend install` bring them along with
  a dependency change, and `terp verify --only locks` refuses an app with a `deployment.json`
  whose lock is missing or stale before a build finds out, a static site's
  `site/package-lock.json` included (`npm --prefix site install`). The images are layered (manifests and locks, then the dependencies, then
  the app), carry no BuildKit cache mount, and need BuildKit, the builder of every `docker
  compose` build.
- **Migrations on upgrade:** back up the database, then pull/build the new images, re-run
  the `migrate` one-shot, and restart `api`. With a new `TERP_RELEASE_TAG`,
  `docker compose up -d --wait --build` does the last three in
  order, and leaves the previous release's images under their own tag. The backup comes
  first, before every `migrate`: a rollback that is not restore-free (below) restores it.
- **Starting the previous release again:** see *Rolling back a release* below.
- **DBA-gated releases:** where the migration runner may not touch production, render
  the upgrade as reviewable SQL instead — `terp migrate upgrade --sql > release.sql`
  connects to nothing and includes the version-table bookkeeping, so a script-applied
  database still reports current to the boot guard (flat layout; ADR 0072). A script
  writes no migration record, so a release applied from one rolls back by restore, and the
  script refuses to render an expand-only revision that holds an operation off the expand
  list.
- **Transaction-pooling proxies (PgBouncer):** the per-connection `statement_timeout`
  rides a startup parameter such poolers may not pass through. Production refuses
  `DB_STATEMENT_TIMEOUT_MS=0` (a statement timeout is required — fail closed), so
  either run the pooler in session-pooling mode (startup parameters pass through), or
  pin the timeout at the role (`ALTER ROLE terp_rt SET statement_timeout = '30s'`)
  and route the app through a pooler that accepts (or strips) the `options` startup
  parameter while keeping `DB_STATEMENT_TIMEOUT_MS` positive.
- **Backups:** the state lives in the `db-data` volume (and, with the `files` capability on,
  in the `files-data` volume the template's profile mounts at the storage root, or your
  file-storage backend) — snapshot it with your regular Postgres tooling
  (`pg_dump` via `docker compose exec db`).
- **Stored files:** with `use_files`, the profile mounts the named volume `files-data` at
  `/srv/var/files` on `api`, and `deployment.json` declares it with a daily backup policy. The
  image makes that directory owned by the user it runs as, and Docker gives an empty named
  volume the owner of the directory it is mounted over, so the volume is that user's from its
  first mount. A volume made by an image that predates the directory stays owned by root;
  hand it over once, with the release's `TERP_RELEASE_TAG` and secrets set (`docker compose
  -f docker-compose.prod.yml run --rm --no-deps --user root api chown 10001 /srv/var/files`).
  Every process checks this before it serves (ADR 0218): it creates the storage root and
  writes and removes a probe file there. Outside `ENVIRONMENT=local`, a root the app's user
  cannot write refuses the start with one sentence that names the path, the cause and the
  fix; a writable root that is not on a volume is a warning. An app rendered before template
  0.35 has neither the directory nor the volume, so it refuses until it re-renders or adds
  both (`terp guide files`, and `terp maintenance` names the case).
- **Large files:** the API has the one limit on a request body: 1 MiB, or what a module asks
  for, which is 25 MiB for the files capability (`terp guide files` says how to raise it). nginx
  has no limit of its own for the API, and passes a body on while it arrives, so a body over the
  limit gets the API's 413, which names it (ADR 0251). A load balancer or a proxy in front of the
  profile has its own limit: set it no lower than the largest upload you take. The API keeps an
  upload over 1 MiB in its `/tmp` until it is stored, on the container's own disk. If you run it
  with a read-only root, give it a writable `/tmp` with room for the uploads that arrive at one
  time; a `tmpfs` there counts as the container's memory.
- **Connections at the web tier:** nginx runs two workers with 2,048 connections each, whatever
  the server has (ADR 0263). A request that goes on to the API uses two, and so does an open
  live-update stream, for as long as it is open. That is room for about 2,000 open streams. An
  app with `"build": "own"` can raise it in one of two ways. The first is
  `NGINX_ENTRYPOINT_WORKER_PROCESSES_AUTOTUNE: "1"` under `web.environment` in its
  `docker-compose.prod.yml`: nginx then starts one worker for every processor its container may
  use, each with the same 2,048. That helps from three processors up. With two it changes nothing,
  with one it halves the number, and with a read-only root it does nothing. The second is to raise
  `worker_connections` and `worker_rlimit_nofile` in its own `frontend/Dockerfile.prod`, also in
  the line there that checks the edit. A generated app has no setting for this. It goes to
  `"build": "own"` first, with `uv run terp deployment adopt --build own`.
- **Single sign-on:** a production boot with SSO configured refuses an empty
  `OIDC_ALLOWED_EMAIL_DOMAINS`, the email domains whose verified users get an account. Set it
  with the other `OIDC_*` values wherever the app runs as production; with SSO not configured,
  the app boots without it.

  **Dump the whole database, not a table list.** A Terp schema is not one migration
  history: every table-owning package keeps its own, behind its own
  `alembic_version_<label>` table, and the boot guard refuses to start when any package's
  schema is behind. A restore that drops one of those bookkeeping tables succeeds
  silently — every real table and every row arrives — and then the app fails to start
  with a message about pending migrations, which reads as a deploy problem rather than as
  a bad backup. If you do filter what you dump, `alembic_version_*` is not optional.

  **Rehearse the restore.** Restore into a clean database and start the app against it;
  a backup nobody has restored is a hypothesis. The platform's own PostgreSQL lane runs
  exactly that drill on every push (`tests/architecture/test_migrations_conformance.py`),
  so the shape is there to copy.
- **How long the audit log is kept:** for ever, unless the control plane declares
  `AuditPolicy(retention_days=...)`. `terp migrate upgrade` then records the number, says how many
  rows are older, and the app deletes those from seven days later on (ADR 0268). This cannot be
  undone. Three things to know:
  - A backup still holds the rows that the log no longer has, for as long as you keep the backup.
  - A restored older backup is cleaned again.
  - The app removes rows when it writes to the audit log, at most 1,000 in one transaction. Where
    nobody changes anything, nothing goes until the next change.

  To stop it at any moment, take the value out or raise it, and run `terp migrate upgrade`. The command
  waits for the changes that are removing rows at that moment, not for the rest of the old rows.

  The warning `audit_retention_not_recorded` in the app's log means that the database does not know
  the declared number: run `terp migrate upgrade`.
- **Secrets:** environment only; nothing falls back to a dev default in the prod
  profile. `SECRET_KEY` rotates without signing anyone out or losing a sealed value —
  follow [Rotating `SECRET_KEY`](#rotating-secret_key) below, in order.
- **Scaling caveats (single-instance defaults):** the rate limiter / login lockout /
  idempotency-key replay use in-memory stores by default — multi-instance deployments
  must plug the shared stores (ADR 0036); `terp-cap-redis` ships Redis-backed
  `ThrottleStore` / `IdempotencyStore` / `CacheStore` adapters (ADR 0078).
- **Sign-ins and memory:** checking one password takes 64 MiB, so an API process checks two at a
  time and the other sign-ins wait. Nobody waits in the line for longer than 30 seconds, and at
  most 512 wait. Past that the answer is a 503 `password_checks_busy` with `Retry-After` (ADR
  0250). With half a CPU, 25 people who sign in at the same moment are all served within about 15
  seconds, and the API stays below 300 MiB. With a whole CPU they are served in about 5 seconds,
  and with four CPUs 200 people are served in about 10. Those who wait take little memory: with
  600 people at the same moment the API came to 310 MiB. A higher `PASSWORD_HASH_CONCURRENCY`
  does not help a small CPU: at 4 the last one waited as long, other requests were slower, and
  the API took about 150 MiB more. Every process has a limit and a line of its own. The profile
  runs one API process. Two of them (`--workers 2`) reached a limit of 512 MiB, so give them
  more.
- **Background work runs in the profile's `worker` and `scheduler`** (ADR 0227): `terp jobs
  worker --forever` drains the durable outbox and `terp jobs scheduler` fires the declared
  schedules, both on the backend image. The template's profile always runs the two. With nothing
  to do (the worker: no `terp-cap-outbox` installed; the scheduler: no schedule declared, or
  schedules that fire on Celery beat) each logs why once, keeps its heartbeat fresh and waits,
  so an app without jobs notices nothing but two quiet containers. Each of those holds 8 to 9 MiB,
  because it gives the app's memory back once it knows that there is nothing to do (ADR 0262). It
  builds the app to find that out, so leave it about 100 MiB for the first seconds.
  Wire `OutboxJobQueue` and the worker drains it; declare a schedule and install
  `terp-cap-scheduler-apscheduler` (and keep the schedule ledger in the database) and the
  scheduler fires it. The worker scales (`docker compose up --scale worker=3`); the scheduler
  stays one. An external cron calls `terp jobs run <job>` and declares no schedule, or each tick
  fires twice. `terp verify --only production-readiness` fails when the control plane declares
  work and the profile runs no process for the engine installed (`terp jobs worker`, a Celery
  worker, `terp jobs scheduler`, or beat with a Celery worker to run its ticks), and when
  `compose.runtime-role.yml` names a service the profile does not define, which Compose refuses:
  an app on `"build": "generated"` declares the two units and renders. The reference app
  (`apps/reference`) runs both, and a companion service, in both of its compose profiles.
- **Observability:** every line the API writes is one JSON record in the versioned
  `terp-log/1` schema (ADR 0005, ADR 0188; the schema ships in terp-core,
  `terp.core.log_record_schema()`): uvicorn's own startup and shutdown lines, one access
  line per request (route template, status, duration, request id, the authenticated actor
  and tenant, the guard's deciding rule), each error once, and uncaught exceptions. The
  records go to stderr, so collect the container's whole output. Redaction covers
  secrets, and personal data where a model declares the field `Personal` (`terp guide
  personal-data`); an undeclared value is written as logged. OpenTelemetry wiring is on the
  roadmap.
- **The database server's log:** `terp migrate upgrade` sets PostgreSQL's `log_error_verbosity` to
  `terse` for the app's database, once (ADR 0275). An error is then the line `ERROR` with the rule
  and the line `STATEMENT`, without `DETAIL`, `HINT`, `QUERY` and `CONTEXT`. The app's own record of
  a refused write names the constraint, the table and the column. For the long form for a while, run
  this as a superuser, and start the app's units again so that they connect again:

  ```sql
  ALTER DATABASE app SET log_error_verbosity TO 'default';
  ```

  Keep the quotes: without them the statement removes the value, and the next migration sets
  `terse`. Any value you set yourself, for the database, for the migration role or for the server,
  stays. `ALTER DATABASE app RESET log_error_verbosity` hands it back to `terp migrate`. On a
  managed database the migration role usually may not set it. The migration then goes on, and says
  once what an administrator can run. On PostgreSQL 15 and later an administrator can also let the
  migration do it: `GRANT SET ON PARAMETER log_error_verbosity TO <owning role>`. Where a managed
  server has no superuser, set the parameter in the provider's own settings of the server. A
  `pg_restore --create` by a role that may not set it gets an error for that one statement: restore
  as an administrator, or make the database first and leave `--create` out.

## Rolling back a release

A rollback starts the previous release's images again. It never runs a downgrade and never
applies a revision (ADR 0185). Whether it needs a restore is decided before it is offered,
by the previous release's own check, run from its image against the live database:

    TERP_RELEASE_TAG=<previous tag> docker compose \
        run --rm --no-deps migrate terp migrate check --app-root /srv/app

That is the migration step's own command with `upgrade` as `check` (with no `migrate`
service, `terp migrate check` in the `api` image). It exits 0 when the database is at that
release's heads, or inside its schema window: one migration run ahead, every revision of
that run expand-only, on the same Terp version. Then the rollback is **restore-free**: set
the previous tag and run nothing else but

    TERP_RELEASE_TAG=<previous tag> docker compose \
        up -d --wait --no-build --pull never

`--no-build` and `--pull never` are the point: the profile builds the images it names, so
with `--build`, or with an image of that tag pruned, compose would build this checkout and
run it under the old tag, and a bare name would be looked for in a public registry. A tag
reused for two releases names the newer one's images, and "rolling back" to it starts the
current release again, whose check passes; give every release a new tag. The previous
release's `migrate` one-shot, which the profile still runs before `api`, finds nothing to
apply and exits 0 without DDL; its boot logs one warning naming the revisions it runs behind.

Anything else exits 1, and the rollback is **restore-based**: restore the backup taken
before the upgrade that followed the target, then start its images as above. Every write
made since that backup is lost. That is the case when the newer release applied a contract
revision, applied revisions in two runs, ran on another Terp version, or was applied from an
offline script. A rollback across no migration at all is always restore-free.

A target that predates Terp 0.35.0 cannot see a history a newer release installed, so its
check passes there too. Roll back to one without a restore only when the version tables are
also as they were before the newer release's migration step: `terp promote` keeps that
reading for an undo in the same invocation, and a rollback without it is restore-based.

**After a rollback, every release keeps the rolled-back release's revision files and the
model fields and tables they create**, and reverts behaviour only. Removing them is a later
contract release. A release cut from the rolled-back-to commit that adds a revision of its
own hangs it off the wrong parent, and its `migrate` refuses before any DDL: cut it from the
newer release instead. `uv run terp guide migrations` has how to write a revision that keeps
the previous release running (`expand_only = True`).

## The deploy declaration

`deployment.json` at the project root tells a tool that deploys the app which units the
profile runs, how each answers whether it is ready, which migration histories each owns and
what holds state (ADR 0184). The template writes one describing `db`, `migrate`, `api` and
`web`; keep it true when the profile grows, and `terp verify --only deployment` (also run by
`terp check`) says where it is not. It never asks whether a topology is approved, and deploy
policy (who may publish, approvals, gate policy) never belongs in it. The bundled database is
pinned by digest to the datastore table the framework release publishes, so a `docker compose
pull` cannot move it under a running deployment. `uv run terp guide deployment` has the rules.

A public site deploys as a `web` unit of the same declaration (ADR 0197). Under `"build":
"generated"`, `"generator": {"recipes": {"site": "static-site"}}` has the framework build it
from `site/` (ADR 0198). Its packages are installed exactly as `site/package-lock.json`
records them, then it is built with no network and none of the app's environment, and served
by a non-root nginx under the recipe's own policy, which proxies nothing. Unit `site` is
published on `WEB_PORT_SITE` (default 23101), beside the SPA's `WEB_PORT`: the variable is
`WEB_PORT_` and the unit id upper-cased. Its nginx answers its health at `/healthz`, so the unit
declares that `healthPath` or none. A site that needs another policy is `"build": "own"`.

## Releasing and promoting (`terp release`, `terp promote`)

Keep the promotion directory writable only by the deployment operator. Promotion
replaces its carried files and version journal atomically per file and refuses
linked output paths inside that directory. Supply Compose interpolation values
through the operator environment. Promotion disables implicit project and
working-directory `.env` loading. Explicit service `env_file` entries in the
signed profile still apply to the services that declare them.


A declared app can be released as a signed, exact-commit set of images and deployed from it
without a checkout or a rebuild (ADR 0187 decision 6). The release is three jobs, and each is
meant to run on a fresh host that is discarded after it, because the second one runs the app:

| Job | Runs from | Holds | Writes |
|---|---|---|---|
| `terp release build` | the operator's toolchain, never the app's environment | a push credential for this release's repositories | the images, and `terp-release-build.json` (BuildKit's digests) |
| `terp release gate` | a clean checkout of the commit, with the app's environment | at most a pull credential | `terp-release-gate.json` (every check of the release profile and its assurance claim, from one run; the schedule catalog) |
| `terp release sign` | the signer image (`packages/backend/cli/signer/`) | a way to reach the signer, never the key | `release.dsse.json`, the manifest, an SBOM and a package list per image |

`build` reads the commit from git's object store and builds from that pristine tree in a
BuildKit builder of its own, with fresh bases and no cache; `sign` reads the same commit and the
pushed images as data, holds the backend image's app files, bytecode, installed set and wheel
to the commit and its lock, every other file of its environment to the `RECORD` that lists it,
and its configuration to its Dockerfile, scans the SBOMs and the history, and signs. It signs only
over a green gate (ADR 0200): for a commit pinning `terp-cli` 0.36.1 or later, every check of the
release profile passed and the assurance claim holds, while an older commit's gate records the
claim alone and is held to it. It reads the gate's document in the version the commit's own
pinned `terp-cli` writes, so run the gate from the commit's environment (`uv run terp release
gate` in its checkout) and never from another toolchain. Where one machine runs all three, say
so: `--hosts shared` is recorded in the manifest, and the guarantee becomes "the host is
trusted".

`sign` also carries the commit's `environment.schema.json` into the manifest, so a deploy tool
reads which variables the app declares from the release itself (ADR 0229). It refuses a schema
that is not strict JSON (a key written twice in one object, `NaN` or an infinity, a lone
surrogate, nesting deeper than 64), or whose shape Terp Studio's reader would refuse, naming
each finding: check the schema with `terp verify --only env-seams` before you tag. `sign`
applies the newest framework release's rules, so where the app's own gate passes and `sign`
refuses, the app's pinned `terp-cli` predates the rule, and updating the pin shows the finding.

Run the signer image with the checkout mounted read-only and an engine to start the base
image's interpreter on (the bytecode check): mount the engine's socket and add its group, since
the image runs as its own user. A checkout that user does not own is read all the same.

```bash
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock \
  --group-add "$(stat -c %g /var/run/docker.sock)" -v "$PWD:/repo:ro" -v "$PWD/out:/out" \
  <signer image> sign --repo /repo --sha "$SHA" --tag "$TAG" --registry "$REGISTRY" \
  --build terp-release-build.json --gate terp-release-gate.json --hosts separated \
  --signer '["your-signer", "--key", "release"]' --public-key release.pub --out-dir /out
```

A registry on the loopback, a job-local one with `--registry-http`, is published on a port you
choose (`-p 127.0.0.1:5000:5000`) and reached from the signer with `--network host`: on Docker
Desktop an ephemeral port (`-p 127.0.0.1::5000`) answers your shell but not the builder, which
runs on the engine's own network.

`terp promote release.dsse.json --public-key <trusted.pub> --project-dir <dir>` verifies the
envelope before reading it, and reads a release declared against any Terp Standard release up to
its own with the one schema it holds: so a release named as its own must record that schema's
SHA-256, and an older release's declaration may use no word that release does not have
(`generator.recipes` before terp-spec 0.45.0), each refused with the remedy to cut the release
again. It pulls each image by its signed digest, tags it
`<project>-backend-prod:<tag>` (and the frontend's and a site's), writes the carried profile into `<dir>`
and runs it with the release's `TERP_RELEASE_TAG`, the variables the profile names and nothing
else of your environment: put `.app.env` and the secrets there as for a hand deploy. It reads
every `alembic_version_*` table before the migration step (`<dir>/.terp/versions-before-<tag>.json`),
runs the step exactly once, and starts the rest with `--no-build --pull never`. If the deploy
fails and the version tables are as they were, starting the previous release again is
restore-free, and `--undo-to <its envelope>` does it after that release's own `terp migrate
check`; if the step changed them, going back is a restore. A rollback in an invocation of its
own (`--rollback`) has no such reading and is refused until you restore the backup taken
before the release that followed the target and say so with `--restored`.

Going back over a release that applied no revision, a framework update released on its own
for one, is promoting the previous envelope again: its images start by their signed digests,
and its migration step finds every history at its own heads and applies nothing. Where the
newer release moved a history the previous one knows, that step fails on unchanged tables and
nothing of it starts. CI's release lane (`tests/release_lane`) does exactly this on a Docker
engine: the reference app one framework minor up and back.

Both commands need `terp-cli[release]` and refuse without it.

### Releasing from the app's own CI

An app rendered from the template carries `.github/workflows/release.yml` (ADR 0228). On a `v*`
tag it runs the three jobs above on GitHub-hosted runners, each on a runner of its own
(`--hosts separated`), and then a fourth, `publish`, which attaches `release.dsse.json`, the
manifest and the SBOMs to a GitHub release for the tag. A deploy tool takes the release from
there.

- **Who holds what.**
  - `build` holds the registry push credential, and runs `terp release build` from the newest
    framework release with `uvx`, outside the checkout, so none of the app's dependencies runs
    beside that credential.
  - `gate` holds a pull credential, and runs the release profile in the app's own environment.
  - `sign` holds the way to the key, and runs none of the app's code.
  - `publish` holds write access to the repository's releases. It attaches only the files `sign`
    wrote, checked by the SHA-256s `sign` hands it.
- **Where it pushes.** The images go to GitHub's registry, `ghcr.io/<owner>/<repo>`, with each
  job's own short-lived token. No registry credential is stored.
- **Which signer it runs.** `sign` runs the framework's signer image from the newest framework
  release, never the version the app pins, so an app cannot choose its own verifier (ADR 0187
  decision 6). Its release table carries every framework release from its floor up.
  - Before running it, `sign` verifies the image's build attestation with `gh attestation
    verify`: the framework's own `release.yml`, at that release's tag, built it.
  - It then runs the image by the digest the attestation names, never by the tag.
- **Where the key lives.** The signer is `terp release kms-sign`, with the key in Azure Key
  Vault or a managed HSM. It logs in with the `sign` job's own OIDC token, which the directory
  exchanges for a token for the vault. No credential is stored, and the private key never
  leaves the vault.
  - GitHub gives every step of the `sign` job the variables that ask for that token. Each of
    those steps is the workflow's own, and runs none of the app's code.
  - The variables are passed into the signer's container by name, and inside it `sign` hands
    them to the signer alone.

Until it is set up, the workflow refuses at its first step and names what is missing. An app
that never tags a release never runs it.

#### Setting it up

Do it in this order: the rules that keep the key to reviewed code on a release tag come first,
and the trust that reaches the key comes last, once they hold.

1. **The `release` environment** (Settings → Environments → New environment, `release`). Under
   *Deployment branches and tags*, choose *Selected* and add the tag rule `v*`, with no branch.
   Name reviewers there if a person is to approve each signing.

2. **A tag ruleset** (Settings → Rules → Rulesets → New tag ruleset) limits who may make a
   release tag:
   - target the pattern `v*` (the field already adds `refs/tags/`);
   - restrict creations, updates and deletions;
   - let only the release managers bypass it.

3. **A ruleset on the default branch** holds what runs with the key to review. It:
   - requires a pull request before merging, with no bypass for writers;
   - requires review from Code Owners;
   - dismisses stale approvals when new commits are pushed;
   - requires approval of the most recent reviewable push.

   And `.github/CODEOWNERS` names the release managers as owners of `.github/` and of the files
   that pin the app's dependencies:

   ```
   /.github/        @<release-managers>
   /pyproject.toml  @<release-managers>
   /uv.lock         @<release-managers>
   ```

   A private repository needs a GitHub plan that enforces environment tag policies and
   rulesets. On a plan without them these rules cannot hold, and such a repository must not
   give the key service its trust.

4. **Tags made before the ruleset.** Anyone who may run the workflow may run it on any `v*`
   tag that exists, so list them (`git ls-remote --tags origin 'v*'`), and keep or delete
   each.

5. **The key.** Create an ECDSA P-256 key, and download its public half:

   ```bash
   az keyvault key create --vault-name <vault> --name terp-release --kty EC --curve P-256 --ops sign verify
   az keyvault key download --vault-name <vault> --name terp-release --encoding PEM --file release.pub
   ```

   Key Vault refuses a key operation's name as a key's name ("The key operation name cannot be
   used as a key name"), `release` among them, so the key is not named `release`.

   A managed HSM works the same way with `--hsm-name`.

6. **The identity that may sign.** Create an app registration, and give its service principal
   the one data action `sign` needs, on that one key, and nothing else:
   - **A vault with Azure RBAC:** a custom role whose only data action is
     `Microsoft.KeyVault/vaults/keys/sign/action`, assigned at the key's scope. The built-in
     *Key Vault Crypto User* role is wider than this: it may also update the key, back it up,
     encrypt and decrypt with it.
   - **A vault with access policies:** an access policy that grants the key permission `sign`
     alone.
   - **A managed HSM:** a role of its local RBAC whose only data action is
     `Microsoft.KeyVault/managedHsm/keys/sign/action`, assigned at the key's scope.

7. **The trust: the `release` environment of this repository, and nothing else.** Only once
   steps 1 to 3 hold, add a federated credential to the registration:
   - issuer `https://token.actions.githubusercontent.com`;
   - audience `api://AzureADTokenExchange`;
   - the subject GitHub writes for the `release` environment: `repo:<owner>/<repo>:environment:release`,
     or, for a repository whose subject carries ids, `repo:<owner>@<owner id>/<repo>@<repo id>:environment:release`.
     The ids come from `gh api repos/<owner>/<repo> --jq '.owner.id, .id'`.

   Added earlier, any workflow on any branch that names `environment: release` would make
   that environment unprotected and receive a token the vault trusts. The directory matches the
   subject exactly. A first release refused with `AADSTS70021` names the subject it was sent:
   that is the one to enter. Where the directory can match a claim by pattern, also require
   `job_workflow_ref` to name this repository's `.github/workflows/release.yml` at a
   `refs/tags/v*` ref.

8. **The repository variables** (Settings → Secrets and variables → Actions → Variables). None
   of them is a secret:

   | Variable | Value |
   |---|---|
   | `TERP_SIGNER_SERVICE` | `azure-key-vault` |
   | `TERP_SIGNER_KEY_URL` | `https://<vault>.vault.azure.net/keys/terp-release/<version>`, or `https://<hsm>.managedhsm.azure.net/keys/terp-release/<version>` |
   | `TERP_SIGNER_TENANT_ID` | the directory (tenant) id |
   | `TERP_SIGNER_CLIENT_ID` | the app registration's client id |
   | `TERP_SIGNER_PUBLIC_KEY` | the contents of `release.pub` (`gh variable set TERP_SIGNER_PUBLIC_KEY < release.pub`) |

9. **Enrol the public key** with the deploy tool before the first release it is to take.

#### Cutting a release

```bash
git tag v1.4.0 && git push origin v1.4.0
```

The run builds, gates, signs and publishes. If the `release` environment names reviewers, `sign`
waits for one to approve.

Running the workflow again on a release tag (Actions → release → Run workflow → the tag) cuts
that tag again: it builds the images anew, gates them, signs them, say with a new key, and
replaces the GitHub release's files. A repository with immutable releases refuses that last
step, and such a change is released under a new tag.

#### Moving the key

The workflow names the key service and the key in the variables above, and nothing else
changes when it moves.
- **Another vault:** change the variables, and enrol the new public key.
- **Another key service, or a signing server of your own:** this comes with a `kms-sign` adapter
  for it (ADR 0228 decision 4). A server of your own can take the job's OIDC token as it is.
  It checks the token's issuer and its subject, the `release` environment, itself.

Retire the old key on its own clock, once no release you may still promote needs it.

## Rotating `SECRET_KEY`

`SECRET_KEY` signs (access tokens, the digest a refresh session is found by) and seals (sealed
config, webhook signing secrets, MFA enrolments). A signature lives minutes or days; a sealed value
lives as long as its row and every backup holding it. So a previous key is kept in two lists that
come out at different times (ADR 0189). Nothing is ever signed or sealed with an entry of either.

| List | Does | Drop it when |
|---|---|---|
| `SECRET_KEY_FALLBACKS` | verifies only: an access token for 15 minutes after it was issued, a refresh session until its own expiry | the longest signature lifetime has passed since the deploy that added it: `REFRESH_TOKEN_TTL_SECONDS` (7 days by default) if the app issues refresh sessions, 15 minutes if not |
| `SECRET_KEY_DECRYPT_FALLBACKS` | decrypts only: every value sealed at rest | `terp secrets reseal` reports nothing left under it |

Both are comma-separated, and declared in the template's `environment.schema.json`, so a deploy
pipeline renders them into `.app.env`; deploying by hand, write them there yourself. In
production the app refuses to boot when an entry is weak, is `SECRET_KEY` itself, or appears
twice, and names the entry by position, never by value.

The procedure, in this order:

1. **Swap and keep.** Put the current key in **both** lists and a new one in `SECRET_KEY`, then
   deploy. Every session and every sealed value keeps working.

   ```bash
   # .app.env (the pipeline renders it; by hand, write it next to the compose file)
   SECRET_KEY_FALLBACKS=<the key SECRET_KEY held until now>
   SECRET_KEY_DECRYPT_FALLBACKS=<the key SECRET_KEY held until now>
   ```

   ```bash
   export SECRET_KEY="$(openssl rand -hex 32)"
   docker compose up -d --wait
   ```

2. **Re-seal.** Run the re-seal in the app's own container, so it reads the deployed environment:

   ```bash
   docker compose run --rm api terp secrets reseal
   ```

   It rewrites every value sealed under a fallback under `SECRET_KEY`, one transaction per
   table, never overwrites a value the app changed meanwhile, and refuses to run while a
   migration is pending. It is safe to run twice. It exits 0 only when every sealed value opens
   under `SECRET_KEY`; `--check` counts without writing, and `--format json` is for a pipeline.

3. **Drop the decrypt list** once the re-seal reports nothing left, and deploy. Keep the old key
   in your custody for as long as a backup taken before step 2 may be restored: a restored
   database holds values sealed under it, so restoring one means listing the key in
   `SECRET_KEY_DECRYPT_FALLBACKS` again and re-sealing.

4. **Drop the verify list** once the longest signature lifetime has passed since step 1, and
   deploy. Dropping it sooner loses no data; it signs out the sessions still on the old key.

A key you believe has **leaked** goes in `SECRET_KEY_DECRYPT_FALLBACKS` only, never in
`SECRET_KEY_FALLBACKS`: whoever holds it could sign a token that the fallback would honour, so
every session it signed should end at the deploy.

Rotating `POSTGRES_PASSWORD` is a separate change: the bundled database keeps the password it was
initialised with until you change the role's password (`ALTER ROLE`) to match.

## CI guard

The production profile is itself CI-verified: `.github/workflows/prod-smoke.yml` builds
the prod images, boots the profile, bootstraps an admin with `terp user create`, logs in
through the nginx `/api` proxy, exercises an authenticated round-trip, sends a file over 1 MiB
there and back, and asserts that `terp seed` refuses production. The structure tests in
`tests/architecture/test_prod_profile.py` hold the profile's hardening invariants (no
seed service, no dev secret fallback, no `--reload`, multi-stage wheel images, non-root,
template parity) at every gate run, and `tests/architecture/test_template_build_inputs.py`
holds the template's images to their locks, their layer order and a build context with no
secret in it.
