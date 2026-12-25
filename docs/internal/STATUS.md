# Terp — build status & remaining work

> **Living checklist.** This tracks *what's built* and *what's left*, at a glance.
> It is deliberately thin: the **authoritative plan** is
> [`AGENTIC_PLATFORM_DESIGN.md` §13](../../AGENTIC_PLATFORM_DESIGN.md) and the
> **authoritative rationale** is
> [ADR 0001](../decisions/0001-terp-namespace-and-kernel-scope.md). When this file
> disagrees with those, **they win — fix this file.**
>
> **Keeping it current:** tick a box when an increment lands green; when an
> increment is a *decision* (not just a checkbox), also add an ADR decision.

**Snapshot.** The gate is
`.\.venv\Scripts\python.exe -m coverage run -m pytest` + `... -m coverage report`
(plus the env-gated PostgreSQL conformance lane, ADR 0069), configured `fail_under = 100`,
so a green gate *is* the 100%-line-coverage claim rather than a number restated beside it. The test count is deliberately not written here: the number that used
to sit in this sentence was 1097 and stayed there while the suite more than doubled, and the
same sentence went on claiming "Phase 2 (capabilities) is in progress" while the phase tracker
forty lines below marked it ✅. Run the gate for the count; read the tracker for the phase.
Everything up to §13 Phase 8 is shipped, Phase 9 (Stack B) is the only open row, and the
**frontend design-system track** has its own section at the end of this file.

Beyond the shipped `terp-core` kernel and the `terp-arch` harness, the
control-plane refinement has landed Phases A/B-keystone + **Phase C (security
middleware + structured logging, ADR 0005)**, hardened (ADR 0006), **Phase D
(audit auto-emit, ADR 0007)**, and the **Phase D event bus (typed `EventCatalog`
+ NO-DRIFT `emit`, ADR 0008)**, plus the declarative authoring traits (ADRs
0009–0012: lifecycle event map, auto-honored soft-delete, actor-stamping),
**adversarial-review hardening (ADR 0014)**, a **runtime write-guarded
session (ADR 0015)**, and **per-subject permission enforcement (ADR 0016)**, and a **non-overridable scope
predicate + row-scope registry (ADR 0017)**, the first **agent-onboarding
surface (`terp guide`, ADR 0019)**, a **response-model data-leak guard
(`response_model` may not be a table model, ADR 0020)**, a **first-class
middleware composition seam (`create_app(middleware=…)`, ADR 0021)**, and a
**role-model-agnostic, tenant-aware login (ADR 0022)** — completing the
adversarial-review (ADR 0014) structural follow-ups — and the **`build_crud_router`
Tier-C CRUD factory (ADR 0023)**, and **built-in health/readiness endpoints +
connection-pool config (ADR 0024)**, and **medium-severity input/observability
hardening (M2/M3/M6/M8 — route-correlated input caps, no-body response exemption,
over-posting strip + rule, structured-log `extra=` emission; ADR 0025)**, and a
second **adversarial-review hardening batch (F1–F5): a runtime row-scope backstop
for custom reads + the strengthened `reads_use_base_query` rule (including
`self.model`, multi-entity selects, and `select_from`), enforced list pagination
(`list_routes_paginate`, including `api_route` and raw `list`), the engine-escape
`connection()` guard + the narrowed `no_raw_connection_access` rule, a re-closed
`_after_write` write scope, explicit tenant fail-closed scoping, ContextVar reset
coverage, and the tenancy middleware-seam doc fix (ADR 0026)**, and **packaged
migrations (Phase 7): independent per-package Alembic histories orchestrated by
`terp migrate`, a pure `terp.core.migrations` discovery seam, the `terp-migrations`
package, and a fail-closed pending-migrations boot guard (ADR 0027)**, hardened after
a pre-release red-team (cross-package FK autogenerate + FK-dependency-ordered upgrade,
SQLite-only batch mode, `stamp` / `heads` / `merge` / labelled `downgrade`, app-module
boot-guard coverage, fail-closed homeless-table detection, and the reusable
`assert_migrations_match_models` drift check). The
cross-cutting controls roadmap + opinionation policy is
[IMPLEMENTATION_PLAN §10](IMPLEMENTATION_PLAN.md) / ADR 0006. A **third
adversarial-review batch (F1–F3, ADR 0028)** then closed the read-path and
authorization-tier leaks a fix audit surfaced: the request session now re-scopes a
primary-key `get` / `scalars` / `scalar` (not only `exec`), a safe HTTP method
(GET/HEAD/OPTIONS) is refused a write at runtime and by the new
`safe_methods_are_read_only` rule, and the new `tables_have_migrations` rule fails the
build when an app module ships a table model with no migration. An
**object-level (ownership) authorization seam (ADR 0029)** then closed the per-row
write gap: a model composes the new `OwnedMixin`, and the `BaseService` chokepoint
stamps `owner_id` from the request actor on create and authorizes every update/delete of
an owned row per-row (a non-owner write fails closed 403) — with a capability registry
(`register_object_authz_predicate`) for richer policies, a build-time
`no_manual_ownership_checks` rule replacing the hand-rolled check, and the new
owner-scoped `journals` example module dogfooding it. Read visibility stays the separate
scope-predicate seam (ADR 0017), so endpoint (ADR 0016), row-read (ADR 0017), and
row-write (ADR 0029) authority now form the complete matrix. Finally, an
**agent-surface completeness ("docs can't lie") parity layer (ADR 0030)** makes the
agent-facing docs self-enforcing: `terp guide rules` is now generated from the live
`_ALL_RULES` registry, and build-time parity meta-tests fail the gate if a rule, model
trait, or capability seam ships without a `terp guide` recipe / `AGENTS.md` line, or if an
"enforced by `X`" claim no longer resolves — realizing the ADR-0019 "docs can't lie"
item and retroactively documenting the ADR-0029 ownership seam. Most recently,
**session-management hardening (ADR 0031)** closed the adversarial-review **M4** (no
token revocation) and **L3** (no login throttle) gaps: a per-user **token epoch**
(`token_version`) rides every access token, a revocable `get_principal` provider
(`build_get_principal(token_validator=…)`, wired in one call via
`IdentityService.principal_provider()`) re-checks `is_active` **and** the epoch every
request, and bumping the epoch on deactivate / role-change / password-reset / logout (a
new `POST /auth/logout`, through the audited `users` chokepoint) kills a still-unexpired
token mid-session; a per-account `LoginThrottle` (on by default, explicit
`LoginThrottle.disabled(reason=…)`) locks out credential stuffing with a typed 429; and
`create_app(require_token_revocation=True)` fails the boot closed unless a revocation-
enforcing provider is wired (the bundled stack sets it on, so the secure path is the
default). **Refresh-token sessions (ADR 0054)** now layer on that epoch: login issues an
opaque rotating refresh token in an httpOnly, path-scoped cookie, `/auth/refresh` rotates it
single-use with reuse-detection, and `UsersService.revoke_sessions` also kills refresh
families so logout / deactivate / demote / password-reset revoke both credentials. The React
provider keeps the access token memory-only but silently refreshes on boot, so a normal page
reload preserves the session without putting bearer tokens in web storage. Session management
is runtime/boot-only — no `terp.arch` AST rule applies (there is no module-authored pattern to
police), the honest two-layer shape per ADR 0006.
Finally, **password strength (ADR 0032)** closes the leading Tier-B gap: a `PasswordPolicy`
registry on `ControlPlane.passwords` (safe default 12+ chars, 2+ character classes, a
common-password denylist) is enforced fail-closed at the `users` credential boundary
(provision + reset raise a typed `WeakPasswordError`/422 before hashing; the `max_length`
DoS cap stays), `create_app` refuses to boot a relaxed policy in production, and
`PasswordPolicy.relaxed(reason=…)` is the justified opt-out — again runtime + boot only, no
AST rule. Finally, **generic CI backstops (ADR 0033)** complete Phase 3 by layering
off-the-shelf enforcement around the gate without weakening `terp-arch`: ruff bandit
(`select=['S']`, repo-wide clean), an `import-linter` `terp.core` layer-0 contract mirroring
the `test_core_boundary` keystone, and advisory `pip-audit` + `deptry` — all CI-only (a
separate `generic-checks` job + a `lint` dependency group), so the `uv run pytest --cov=terp`
gate stays unchanged and 100% green. Most recently, the **agent-visibility layer (Phase 6, ADR 0034)** lands: a
read-only, byte-exact mirror of the packaged kernel under `vendor/terp-core/` gives an
agent monorepo-level visibility into core without forking it, and
`test_vendored_core_unmodified` fails the gate closed if the mirror ever drifts from the
packaged source (purely additive — no `terp.*` logic changed; the mirror is never imported
and is `omit`-ed from coverage). Finally, the **distributed throttle store (ADR 0036)**
generalises the rate limiter and the per-account login lockout over one pluggable
`ThrottleStore` (default `InMemoryThrottleStore`, per-instance — unchanged): a multi-
instance deployment passes one shared backend so both limits are globally correct, a
store error fails closed, and the seam ships as the ADR-0006 quadruple with no AST rule
(runtime + kernel test only). Finally, **`BaseService` commit-ownership (ADR 0038)** closes
the last ADR-0001 Decision-9 deferral: the audited chokepoint owns the commit and the write
scope is now **re-entrant** (`enter_write_unit`) — the outermost `_save` / `_remove` commits
once and a nested write (an `_after_write` that re-enters via `self._save`) joins the same
transaction (stage + flush), so every write is one atomic, audited unit with no double-commit
or partial-txn footgun; `UnauditedWriteError` and the audit emit are unchanged (core-only).
Finally, the **universal rule set is complete (ADR 0037)**: the last four secure-by-default
fitness rules ship as AST rule + meta-test pairs — `schemas_exclude_sensitive_fields` (no
`*Read` DTO serializes a `password`/`hashed_password`/`*secret`/`*token`), `mutations_require_write_role`
(a mutating module's `Policy` write tier must outrank the read floor, never `VIEWER`),
`canonical_module_shape` (a `module.py` module carries `models`/`schemas`/`service`/`router`),
and `session_imported_from_sqlmodel` (the one canonical `Session`) — each surfaced in the
generated `terp guide rules`; the auth login `AccessToken` keeps a budgeted opt-out and the
example app stays `{}`.

Most recently, **Phase 5 scaffolding (ADR 0039)** lands the authoring ergonomics: `terp
new module <name>` emits the canonical five slots (passing every rule but the first
`terp migrate make`), a copier `template/` scaffolds a runnable base-profile app
(`create_app` + control plane + example module + CI), `terp api-docs` generates the
`.pyi` + reference from the live kernel (completing the Phase-1 deferral), and `terp
check` runs the gate locally — Tier-C sugar, never the only path.

Finally, a **fourth adversarial-review batch (ADR 0040)** corrects the most over-claimed
of the newest rules and closes four residual leaks. `mutations_require_write_role` is now a
**rank** comparison, not a literal-`VIEWER` match: a default-ladder inversion
(`Policy(read=ADMIN, write=EDITOR)`) is caught at build time, and the new boot check
`create_app → _validate_policy_write_tiers` is the universal runtime half that fails closed
on `write_rank < read_rank` for **any** role model (restoring the role-agnostic guarantee;
equality stays legal for flat / admin-only models). A new `public_modules_are_read_only`
rule flags an unauthenticated write (a `Policy.public` module with a mutating route),
justifiable only through a budgeted `# arch-allow-*` marker. `schemas_exclude_sensitive_fields`
now catches `secret_key` / `private_key` / `salt` / `pwd` (matched as underscore-delimited
words, with a *trailing*-only `token` so `token_type` stays clean). `terp api-docs` emits a
type-bearing `.pyi` (real signatures, not `(*args, **kwargs) -> Any`). And
`create_app(require_shared_throttle_store=True)` fails closed unless a shared, multi-instance
throttle backend is wired (mirroring the durable-audit-sink boot guard), so a horizontally
scaled deploy cannot silently dilute its rate limit / login lockout.

A small follow-up (**ADR 0042**) then closes two of that batch's open questions:
`canonical_module_shape` now treats any canonical file as a module claim, so a `modules/<name>/`
dir missing its `module.py` manifest (previously invisible to it *and* to
`modules_declare_policy`) is flagged; and the copier template CI regenerates the API contract
and `git diff --exit-code`s it, so a committed `docs/platform-api.md` can no longer silently
drift from the installed kernel.

Most recently, **Phase 4 (the frontend contract) kicks off (ADR 0041)** with its Python-side
source seam: `terp openapi` exports the live app's OpenAPI document — an app instance or a
zero-arg factory (`app.main:build`) — as sorted, indented JSON for the frontend codegen, so the
generated client (design §7.1) cannot drift from the backend, the same generate-don't-hand-write
instinct `terp api-docs` applies to the Python surface, now applied to the HTTP contract. It is
runtime + tooling only (no `terp.arch` AST rule); `test_cli_openapi` exercises the example app
and locks the ADR-0020 property at the contract boundary (no `*Read` schema serializes a
password). The example app's spec is now **committed as `packages/frontend/contract/openapi.json`
and drift-checked in the gate**: `test_openapi_contract` regenerates it from the live app and
fails closed if the committed copy fell behind (the committed-artifact + no-drift shape of the
vendored mirror, ADR 0034), so the frontend has a stable, reviewable input that cannot silently
diverge from the backend. The remaining `packages/frontend/*` packages stay stubs pending the
`@terpjs/contract` scaffolding (OpenAPI→typed client, design tokens, the route/nav manifest, and
the auth interface).

Most recently, the **jobs seam (ADR 0043)** lands the async/jobs design's Phase 1 — the core
job port, built "ports first, engines as adapters, sync last", shaped exactly like the event
bus (ADR 0008). `terp.core.jobs` defines a typed `JobDefinition` (a dotted name + a payload
schema + a handler resolved **by name** + a `RetryPolicy` + a routing `queue` +
`JobVisibility`), indexed in a `JobCatalog` that rejects duplicates (mirroring `EventCatalog`);
a JSON-serializable `JobEnvelope`; a one-method `JobQueue` ABC with a safe `InProcessJobQueue`
default that runs the handler inline in its own audited unit (no `threading` — the layer-0
boundary forbids a runtime thread in core); and the fail-closed `enqueue(session, *, job,
payload, idempotency_key=None)` chokepoint — the job analogue of `emit`, rejecting an
unregistered or shadowed job (`JobError`). The design's §7 (the highest-risk detail) is handled
in the internal `job_runtime` worker: it re-binds the envelope's actor (or a configured
control-plane **system actor** when no user originated the work), request id, and tenant
(through the new `register_job_tenant_context` seam, the job-side analogue of
`register_scope_predicate`) before invoking the handler — so **every write a job makes is still
audited and actor / tenant stamped, and tenant-isolated**, with no special-casing, proven by a
kernel test — including the subtle case where a job is enqueued from *inside* an audited write
or a read-only request: the runner opens a `fresh_write_scope` so the job is its own
independent, committed, audited unit rather than silently losing its write to an enclosing
scope on a different session. `create_app(..., job_queue=None, require_durable_jobs=False)`
validates every
declared `ModuleSpec.jobs` against the control plane's `JobCatalog` at boot and refuses a
non-durable queue when durability is required (`mark_durable_job_queue` /
`is_durable_job_queue`, mirroring the durable-audit-sink boot guard). The new
`jobs_reference_catalog` arch rule (paired with a meta-test, auto-surfaced in `terp guide
rules`) forbids a bare-string or inline-literal job, and `terp jobs run <name> --payload
<json>` (the external-scheduler trigger) + `terp jobs list` / `terp inspect jobs` (generated
from the live catalog) + a `terp guide jobs` authoring recipe complete the surface. The durable
outbox, engine adapters, scheduler
adapters, and the sync capability are deferred to later ADRs; the example app is untouched and
its escape-hatch budget stays `{}`.

Most recently, the **current-user `/me` endpoint (ADR 0044)** gives the frontend session
contract a real, server-validated source. Building `@terpjs/contract` surfaced that no exported
path returned the signed-in user and the access token carries no email (only id + role + tenant
+ epoch), with `GET /api/v1/users/{id}` ADMIN-only — so the UI would have had to trust decoded,
possibly stale token claims. A self-scoped `GET /api/v1/me` now ships on the auth surface via a
new `build_me_module` + an app-wired `CurrentUserResolver` seam (symmetric with `authenticate` /
`tenant_resolver` / `revoke_sessions`, so auth never imports the store): `IdentityService.current_user`
reads the **live** row through the revocable provider (ADR 0031) and returns `{id, email,
role_rank, role_name}`, so a deactivated / demoted token is already rejected and the response
reflects the store, not the token. Self-scope is structural (the handler reads only
`principal.id` and takes no id parameter), so it rides the existing guard + read-only binder with
no new AST rule (runtime / test-covered, the ADR-0031 precedent). The committed
`packages/frontend/contract/openapi.json` + `schema.d.ts` regenerate (gaining `/api/v1/me/` + the
`CurrentUser` schema), and `@terpjs/contract`'s `CurrentUser` is now reused from the generated
schema so it cannot drift; the role stays a numeric **rank** on the wire (ADR 0004 / 0022) with
`role_name` added for display only. No new table or migration; the example budget stays `{}`.

Most recently, the **durable outbox (ADR 0045)** lands the async/jobs design's Phase 2 — the
reliable, restart-surviving delivery the dispatcher seam (ADR 0008) was designed to receive and
the drop-in that makes the jobs seam (ADR 0043) durable. The opt-in **`terp-cap-outbox`** library
capability owns one append-only `outbox_message` table (`kind` = `event` | `job`, the serialized
envelope, `status`, `attempts`, the lease columns, and the `dispatched_at` / `dead_lettered_at` /
`last_error` timeline — `UUIDPrimaryKeyMixin`, not `BaseTable`, like `AuditEvent`), with its own
packaged Alembic history. A durable **`OutboxJobQueue`** (marked durable) and
**`outbox_event_dispatcher`** record their row **on the business write's own session**, riding the
audited `enter_write_unit` (ADR 0038) so it commits **atomically** with the mutation that produced
it and a rollback drops both — **no dual-write, no `enqueue` / `emit` call-site change** (ADR 0008's
promise). An **`OutboxWorker`** (`terp jobs worker`) leases due rows with a portable atomic UPDATE
(`SKIP LOCKED` on PostgreSQL; the lease serialises SQLite too), runs jobs through the kernel's
context-binding `run_job` (audited + actor / tenant stamped, §7) and events through the in-process
handlers, and retries with backoff / dead-letters per the `RetryPolicy` — **at-least-once**, with a
crashed worker's lease reclaimed at `locked_until`. `create_app(require_durable_jobs=True)` now
accepts the marked queue where it refuses the in-process default. The capability is run through the
full `terp.arch` harness like an app (its only opt-outs are governed, budgeted framework-infra
markers) and is under the 100% gate; **no `terp.core` change was needed** (the boot marker,
`run_job`, and the write-scope primitives already existed), so the vendored mirror is untouched. The
broker engine adapters, the sync capability, and scheduler / workflow adapters stay deferred to later
ADRs; the example app is untouched and its budget stays `{}`.

Most recently, the **first engine adapter (ADR 0046)** lands the async/jobs design's Phase 3 —
the proof the jobs seam is genuinely **engine-agnostic**. The opt-in **`terp-cap-jobs-celery`**
library capability (depends only on `terp-core` + `celery`; no entry points, no tables) is a thin
durable `JobQueue` over Celery: **`CeleryJobQueue.enqueue`** ships the whole envelope as the JSON
`kwargs` of **one** canonical Terp task (`terp.jobs.run`), routed to the `JobDefinition`'s `queue`
hint from the live catalog, and **`register_terp_worker(celery_app)`** registers that task on the
worker — it rebuilds the envelope and runs it through the kernel's context-binding `run_job`, so a
job's writes stay **audited + actor / tenant stamped** under Celery exactly as inline (§7, with the
system-actor fallback), the handler resolved **by name** (a stale envelope ⇒ `JobError`) and the
`RetryPolicy` mapped onto Celery's own retry. One canonical task + name resolution keeps the Celery
registry from drifting against the `JobCatalog`. It marks itself **durable** (a persistent broker
survives a restart), so `create_app(require_durable_jobs=True)` accepts it; `send_task` is **not**
transactional, so the dual-write-safe path stays `OutboxJobQueue` + a relay (documented). Shipped
**alongside** it is the 32nd universal rule, **`no_adhoc_background_runtime`** — app modules may not
import a background engine (`celery` / `azure.servicebus` / `redis` / `apscheduler`) or a raw
`threading` / `multiprocessing` execution construct; a pure sync primitive (`from threading import
RLock`) stays allowed, and the adapter reaches Celery under governed, budgeted markers. **No
`terp.core` change** (the boot marker, `run_job`, and context binding already existed), so the
vendored mirror is untouched; the engine adapter wraps a heavy broker lib, so — like the design's
§16 broker adapters — it ships its own suite (run in a broker-free Celery mode proving the
in-process → Celery swap with zero domain change) and is the one cap omitted from the `--cov=terp`
gate. The sync capability stays deferred; the example budget stays `{}`.

Most recently, the **scheduler seam (ADR 0047)** lands the typed scheduling port the design's
§11 calls for — the prerequisite both scheduler adapters and `terp-cap-sync`'s schedule build on.
`terp.core.scheduling` adds **`ScheduleDefinition`** (a dotted name + a typed `JobDefinition` +
an opaque `cron` + an optional `payload_factory`), a **`ScheduleCatalog`** (indexed, dup-rejecting,
with `missing_jobs` boot-validating each schedule's job against the `JobCatalog`), the
**`Scheduler` ABC** (`register` / `register_all` — the one method an engine adapter fills), and
**`trigger_schedule`** (fires a schedule by **enqueuing its job through the typed chokepoint**, so
it flows through the active `JobQueue` and the context-binding runner; a user-less scheduled job
runs as the configured system actor, its writes audited + stamped). `ControlPlane.schedules` +
`create_app` boot-validation refuse a schedule that enqueues an undeclared / shadowed job. The
declared schedule is fired by a scheduler process, which the template's production profile runs
(ADR 0227); a cron outside the app calls `terp jobs run` and declares no schedule; no module-authored schedule string exists, so the second layer is the boot check
+ the kernel gate (`test_scheduling.py`), not an AST rule. The vendored core mirror is refreshed
byte-exact and `terp.core` stays at 100% coverage. The scheduler **engine adapters** then shipped
(ADR 0048): `terp-cap-scheduler-apscheduler` (an in-process `BackgroundScheduler`) and
`terp-cap-scheduler-celery-beat` (a `beat_schedule` of tick tasks; retired by ADR 0280), each firing a schedule through
`trigger_schedule` so the same schedule runs identically whichever engine is wired — library caps
that import their engine behind the seam under a governed marker, with their own broker-free suite
(omitted from `--cov=terp`, like the Celery job adapter). The **`terp jobs scheduler` CLI**
entrypoint then shipped (ADR 0049) — the scheduler-process daemon (`register_all` + a blocking
APScheduler), sibling to `terp jobs run` / `worker`, injectable so it stays 100%-covered without
entering the blocking loop. The example app is untouched, budget `{}`.

Most recently, **`terp-cap-sync` (ADR 0050)** lands the async design's capstone — the "sync last"
consumer capability that proves the seams carry real weight — built entirely on the shipped ports
(jobs / outbox / scheduler) with **no** new `terp.core` surface and no engine. An app implements
one **`SyncSource`** per entity type (`pull` reads System B *inside the job handler*, post-commit,
never an `_after_write` dual-write; `apply` upserts the local row through an **audited
`BaseService`**) and registers it; everything else is the framework's. **`SyncService`** (a
`BaseService[SyncMapping]`) reconciles a page against the **`SyncMapping`** identity ledger (unique
from both sides — the at-least-once idempotency key), creating / updating / skipping each row by
checksum, recording per-run aggregates + a resume cursor on **`SyncRun`** and one append-only
**`SyncRecordLog`** line per record (the audit-style immutable log). A per-record failure is logged
(`ACTION_FAILED`) without aborting the run; a pull failure closes the run `failed` and re-raises so
the outbox retries the whole job idempotently. **`SYNC_PULL` / `SYNC_PUSH`** are declared on the
module (`ModuleSpec.jobs`); **`sync_pull_schedule`** drops a typed `ScheduleDefinition` into a
`ScheduleCatalog`; the admin-only router exposes runs / logs / mappings **read-only** (all
mutations go through the jobs). Like `identity` it is a **library cap** — a `terp.migrations`
history but **no** `terp.capabilities` auto-discovery (a sync does nothing without a registered
source), so the app mounts it explicitly; the example app + its budget `{}` and the frontend
OpenAPI contract are untouched. Held to the full **100%** gate (`test_sync.py`) under its ratcheted
budget (the three append-only-log markers, like the audit sink); migration conformance round-trips
the `sync_mapping` / `sync_run` / `sync_record_log` tables. This completes the async/jobs roadmap:
ports first (jobs 0043, outbox 0045, scheduler 0047), engines as adapters (0046, 0048/0049), sync
last (0050).

Most recently, **secrets sealing (ADR 0055)** carves the design's §5.4 subsystem into
`terp.core.secrets`: `mask_config` (a constant, oracle-free `"****"` — the only
module-facing view of a sealed value), `encrypt_config` (the portable, versioned
`enc:v1:` format; Fernet keyed from `SECRET_KEY` via a domain-separated HKDF), and the
fail-closed `decrypt_config` chokepoint — the composition root registers **exactly one**
call site per process (`register_decrypt_call_site`; a second registration raises), and a
decrypt from anywhere else, with no site registered, on a non-sealed value, or with a
token that no longer authenticates raises the typed `SecretsError`. The build-time pair
is the 33rd universal rule, `no_adhoc_config_decrypt` — a `decrypt_config(...)` call in
app code is flagged, so the one sanctioned site is a justified, budgeted
`# arch-allow-*` marker under the ratchet. The cipher ships as the optional
`terp-core[secrets]` extra (`cryptography>=48.0.1`, lazily imported — the kernel's
default dependency set is unchanged), the kernel gate proves the runtime half in
`test_decrypt_single_call_site` (the design-§5.4 named test), the vendored mirror is
refreshed byte-exact, and the example app + its budget `{}` are untouched.

Most recently, the **base profile closed (ADR 0060)** — `projects` is reclassified as
example module code (business nouns are client modules, never capabilities), so Phase 2's
gate ships without a `terp-cap-projects`; and the first remaining Phase-A checkbox landed:
the **`policy_refs_resolve` arch rule**, the build-time registry-resolution twin of
`ControlPlane.validation_errors` — any authority reference a module traces to
`control_plane/permissions.py` (a module alias, a from-import, or a re-export) must name a
declared registry entry, and importing the registry in an app that declares none is itself
a violation. Precise, never heuristic: references the scan cannot trace to the registry
(kernel defaults such as `Roles.EDITOR`) stay with the boot check.

Most recently, the **copier template's control-plane layout was reconciled** with the
locked default (ADR 0002: **top-level `control_plane/`**): the template's authority
surface moves from `app/control_plane/` to a top-level `control_plane/` package —
imports, hatch packaging, the Dockerfile, and the compose watch sync follow — so a
scaffolded app matches the example app and the CLI default
(`control_plane:control_plane`), `terp inspect control-plane` works out of the box, and
the `policy_refs_resolve` arch rule (which resolves the registry at the app root's
sibling `control_plane/permissions.py`) covers template-derived apps instead of
silently skipping them.

Most recently, **Phase 8 closed** with the **second divergent row-scope consumer
(ADR 0061)**: the example app's `journals` module registers a **visibility-based read
predicate** on the ADR 0017 registry — a `visibility` column (`shared` default /
owner-only `private`) whose consumer-registered predicate appends
`shared OR owner_id == current_actor_id()` to every `Journal` read, fail closed (an
unknown value or an anonymous caller never widens reads). `terp.core` gained only the
tiny `current_actor_id()` read seam (the read half of `bind_audit_actor`); no strategy
code entered the kernel. Two consumers with nothing in common — tenancy's
ambient-claim partition and this caller-keyed row opt-out — now compose on the same
seam, validating core's tenancy-agnosticism. The predicate's `owner_id` comparison is
the example app's one governed opt-out (`arch-allow-no-manual-ownership-checks`,
budget `{}` → 1), dogfooding the escape-hatch ratchet on the real app.

Most recently, **three of ADR 0084's six `deferred` runtime classifications closed**:
the boot route-scan seam `_validate_router_response_models` (the ADR 0020 table-model
guard) now also refuses, per composed route (decorator, imperative `add_api_route`,
and nested included routers alike), a content route with **no declared
`response_model`** (`_validate_routes_declare_response_model`; no-body 204/205/304
statuses and `Response`-subclass-annotated non-content routes such as the files
download stay exempt), a response DTO carrying a **credential-shaped field**
(`_validate_schemas_exclude_sensitive_fields`; the same underscore-delimited word
match + `token_version`/`version`/trailing-`token` exclusions as the arch rule, with
framework-vetted `terp.*` DTOs exempt — the auth `AccessToken` keeps its budgeted
build-time marker), and a **bare `list[...]`/`Sequence[...]` list envelope** instead
of `Page[T]` (`_validate_list_routes_paginate`). Each `BootError` names the violated
Terp Standard rule and route. `terp.core` is layer 0 and cannot import the harness, so
the mirrored constants are parity-locked against `terp.arch` by
`test_runtime_constants_match_the_arch_harness`
(`tests/architecture/test_response_model_guard.py`). The terp-spec catalog entries
`backend/routes_declare_response_model`, `backend/schemas_exclude_sensitive_fields`,
and `backend/list_routes_paginate` **flipped `runtime.applicability` from `deferred`
to `required` in spec v0.6.0** (each declaring its `terp.core` `_validate_*` runtime
enforcement entry, per ADR 0084); the framework adopted the release by bumping both
spec pins to `v0.6.0` together (ADR 0082) and dropping the one-release
`LEGACY_MARKER_ALIASES` + the version-gated parity skips. That leaves
`no_adhoc_middleware`, `no_dependency_overrides`, and `tables_have_migrations` as the
remaining deferrals.

Most recently, **the last three ADR 0084 `deferred` classifications gained their
fail-closed runtime halves** (branch `runtime-deferrals`). `no_adhoc_middleware`:
the composition freeze (`_freeze_app_route_registration`) now also refuses
`add_middleware(...)` and the `@app.middleware(...)` decorator on the composed app
(`_freeze_app_middleware_registration` in `terp.core.app`; `create_app`'s
`middleware=[...]` parameter stays the one sanctioned seam).
`no_dependency_overrides`: outside the `local` environment the composed app's
`dependency_overrides` is replaced by a refusing mapping
(`_freeze_dependency_overrides` / `_FrozenDependencyOverrides` — reads keep serving,
every mutating spelling raises `BootError`); local dev/test compositions keep the
writable map, preserving the sanctioned test-only override seam the framework's own
suites use. `tables_have_migrations`: the boot guard now refuses the standalone
missing-history case — `assert_no_missing_histories` (called first by
`assert_migrations_current`, exported from `terp.migrations`) raises the new
`MissingMigrationsError` when a *declared* tree (capability entry point or app
module) ships a models module whose import path owns mapped tables but has no
revision file, scoped so a fixture model outside every declared tree can never
false-positive (the FK-scoped homeless-table check at `terp migrate make` is
unchanged). Proven by the composition-freeze tests in
`tests/architecture/test_core_app.py` and the missing-history tests in
`tests/architecture/test_migrations_runtime.py`. The catalog flips
(`runtime.applicability` `deferred` → `required`, each entry naming its runtime
enforcement ref above) ship separately in the next terp-spec release; until the pin
bump the three entries' `tracking` notes point here — **runtime halves: done,
catalog flip: pending the spec release**.

Legend: ✅ done · 🔄 in progress · ⬜ not started · 🟡 partial

---

## Open work — queued, in order

The threads in flight follow. Detail lives in the linked plan and ADRs; this is the
index, so nothing is tracked only in a commit message.

All six phases are implemented; phase 6's terp-spec dependency pin bump awaits an
actual terp-spec release (see phase 6 below).

**Route operations** — decided in
[ADR 0102](../decisions/0102-route-operations-are-declared.md), sequenced in
[route-operations-design-and-plan.md](drafts/route-operations-design-and-plan.md).
A route declares the operation it performs, so a permission viewer can say what an
endpoint *does* and the platform can guarantee every route is explained.

- [x] 1.1 One HTTP-method vocabulary — and it had already drifted into a reachable
      privilege-tier escape, fixed with it.
- [x] 1.2 Route-level markers live together in `terp.core.routing`.
- [x] 1.3 `build_crud_router` names its routes after the entity, not `item` — which
      also fixed every factory-built module's OpenAPI `operationId`.
- [x] 1.4 One route-discovery helper in `terp.arch` — `iter_route_registrations` is in
      `_support.py`, and all six route rules are on it: `routes_declare_response_model`,
      `list_routes_paginate` and `path_id_params_are_uuid` first (migrating the third
      closed two real coverage holes — see ADR-less commit history), then
      `response_model_not_table_model`, `_safe_reachable_handlers` and
      `authz._has_mutating_route`. Migrating `response_model_not_table_model` closed a
      third coverage hole of the same shape: the imperative
      `add_api_route(..., response_model=SomeTableModel)` form was never inspected at
      all, so a table model handed to it leaked with nothing catching it; `api_route`
      stays out of its scope, as it always has been. Migrating
      `_safe_reachable_handlers` required widening the shared `_ROUTE_DECORATOR_ATTRS`
      to carry `head` / `options` again — exactly the widening its own comment had
      deferred to this migration, and every other consumer filters those two out
      before it matters. `_has_mutating_route` migrated with no behaviour change,
      dropping a redundant generic Call-node branch no test or corpus case reached.
      Each fix is mutation-checked (broken, watched red against its test or the spec
      corpus, restored).
- [x] 1.5 The method-derived read/write field is gone from the access graph and from
      the Studio's type. In `terp inspect access --format text` its column now shows
      what the route *does*, where the route says so.
- [x] Phase 2 — the core seam. `OperationDefinition` / `OperationCatalog` /
      `OperationCoverage` in `terp.core.operations`, the `@operation(...)` declaration
      beside `read_only` in `terp.core.routing`, `ControlPlane.operations`, and the
      boot validator. No-drift is unconditional and value-matched; coverage is
      per-app `off` / `warn` / `strict` and defaults to off, so nothing observable
      changes for an existing app.
- [x] Phase 3 — **the Studio viewer**, shipped in `terp-studio` (ADR 0004 gains an
      amendment). The row reads as one sentence, the wording comes from the declared
      operation or is derived-and-marked, and method/path/requirement are demoted
      rather than removed. Verified in Chromium in both themes.
- [x] Phase 4 — the operation feeds OpenAPI `summary` / `operation_id`, giving the
      declaration a second reader. `create_app`'s new `_apply_declared_operations`
      mutates the same routes `_validate_declared_operations` already checked against
      the catalog; a hand-written `summary=` beside a declared operation now fails the
      boot (two answers to the same promise). No checked-in artifact needed
      regenerating — nothing declares an operation yet outside the two new tests, so
      this phase is a no-op until phase 5 lands.
- [x] Phase 5 — every route in the framework's eleven routed capabilities (`access`,
      `audit`, `auth`, `files`, `groups`, `leases`, `oidc`, `realtime`, `sync`, `users`,
      `webhooks`) and the example app's own modules (`notes`, `tasks`, `journals`, and
      `projects` via the new `build_crud_router(*_operation=...)` keywords) now declares
      a real operation, with zero escape-hatch markers anywhere — the clean-first
      ordering `_CLEAN_CAPS` would have required never had to matter. Kernel routes
      (health) are explicitly exempted rather than labelled, extending their existing
      documented policy exemption to name operations too. Doing this at scale surfaced a
      real bug in phase 4's own `_apply_declared_operations`: it treated its own
      prior-call summary as a hand-written conflict, since a module's router is a
      process-wide singleton and `create_app` is routinely called on it more than once —
      fixed by comparing to the declared label instead of only checking truthiness. It
      also broke every `create_app` fixture, across both `tests/` and
      `apps/example/tests/`, that predated operations and mounted a now-annotated
      capability with no matching `OperationCatalog` — fixed one file at a time with the
      catalog its mounted routes actually need. A point-in-time count of that set was
      recorded here and then went stale within the same phase — `pytest` (the bare
      invocation, covering both configured `testpaths`) is the only thing worth trusting
      for how many, not this sentence. Both committed OpenAPI artifacts and their
      generated `schema.d.ts` files were regenerated (phase 4.3's deferred step, now
      genuinely due). Every operation in `apps/example/control_plane/operations.py`
      gained a Dutch entry in `apps/example/frontend/i18n.json`, pinned by a
      completeness test (`apps/example/tests/test_control_plane.py`) that also refuses
      a translation that is just the English label copy-pasted. Sharing that catalog
      with the frontend's own UI-text ids has a real cost, found rather than argued:
      `files.delete` already named a delete button's caption before this, and colliding
      with the operation of the same name — resolved by renaming the *button's* id
      (`files.deleteFile`), never the operation id, recorded as a consequence in ADR
      0102. **Two things this does not close:** the Studio's own viewer does not read
      `i18n.json` yet — it renders the English label verbatim regardless of locale, a
      claim ADR 0102's amendment overstated until a review caught it; and this
      completeness test is hand-written once, for this one app, with no reusable
      framework-level equivalent an app built on top of Terp could inherit. Neither is
      phase 6's job; both are open.
- [x] Phase 6 — `operations_reference_catalog` (no-drift) and `routes_declare_operation`
      (coverage) shipped in terp-spec 0.29.1 (committed there as 0.29.0, a version that was
      never published — see below), their `terp.arch` checks implemented, registered, and mutation-checked,
      a new `operations` guide topic, and the example app flipped to `strict` — both
      `build()` and `build_base_profile()` boot clean under it, the actual proof phase
      5's annotation was complete. Fixed one gap phase 6 surfaced immediately: the
      realtime capability's WebSocket route had been left undeclared in phase 5 on the
      wrong assumption that operations were HTTP-only; the runtime coverage check
      already covered WebSocket routes, so strict would have refused the boot without
      this fix. No escape-hatch budget update was needed anywhere.
      **The structural blocker this phase recorded is closed.** The new rules were
      implemented against a local terp-spec checkout substituted for the pinned release
      (the same substitution terp-spec's own CI uses pre-release), while the committed
      pins stayed at 0.27.0 — because `uv.lock` cannot resolve a version that has not
      been published, and the tag push that would publish one is a human decision.
      A later commit bumped the pins to 0.29.0 anyway, trading the masking failure
      (`test_backend_catalog_matches_the_rule_registry`, which could not see the two
      new rules in a 0.27.0 catalog) for an honest one: `uv sync` then could not
      resolve at all, so every CI job failed before running. terp-spec 0.29.1 is now
      published on both registries, the pins name it, and both lockfiles resolve it.
- [x] **Phase 6 review pass.** A code-review scoped to phase 6's diff (the only part of
      this effort not yet through a dedicated review) found and fixed five real issues.
      `iter_route_registrations` — the shared helper `routes_declare_operation` builds
      on — never yielded a `@router.websocket(...)` registration, so the new build-time
      rule could never see one; the very route class this same phase had just fixed by
      hand for the runtime check. Fixed by widening `_ROUTE_DECORATOR_ATTRS` to
      `websocket`, verified harmless to every other consumer (each already narrows
      `route.verb` down to its own subset) and mutation-checked with a new regression
      test. `check_operations_reference_catalog` only checked `operation(...)`'s
      positional form, missing the equally-valid `operation(definition=...)` keyword
      form — fixed and mutation-checked. `_coverage_is_strict`'s docstring claimed
      `control_plane/` is "checked first" while the code checked `app_root` first;
      reordered to match (also the faster order for a real app) and rewrote the
      docstring to state its actual, narrower guarantee (a syntactic match, not a
      resolved reference) instead of the unproven claim that it can never find a false
      STRICT signal. The new Dutch-translation completeness test
      (`test_every_declared_operation_has_a_dutch_translation`) had no escape hatch for
      a legitimately-identical translation, unlike the JS-side test it was explicitly
      modeled on — fixed by honoring the same `locales.nl.allowIdentical` list from
      `frontend/i18n.json`, mutation-checked against a real operation id (temporarily
      aliased, confirmed red, exempted, confirmed green, then restored to its real,
      non-identical translation). The CLI's new `operations` guide topic claimed the
      boot check "stays silent under OFF/WARN," contradicting its own preceding
      sentence and the runtime, which logs a warning for every undeclared route under
      WARN — reworded to state the actual three-way runtime behaviour versus the
      build-time rule's binary one. Left alone, deliberately: several duplication
      findings (`operations.py`'s violation-message and handler-resolution helpers
      mirror shapes already duplicated across `jobs.py`/`events.py`/`http.py`) match an
      established, pre-existing repository pattern rather than a regression this phase
      introduced, and a wider dedup refactor across all four files is separate,
      un-started work, not a fix belonging to this pass.

**The security-header / CSP track** — decided in
[ADR 0104](../decisions/0104-the-spa-document-carries-its-own-security-headers.md),
which is also the first instance found of
[ADR 0103](../decisions/0103-the-ideology-one-pattern-enforced-escapable-by-proof.md)'s "a control
implemented only in the backend is half-built".

- [x] The SPA document carries its own headers, in the template and the example app.
- [x] `'unsafe-inline'` removed from `style-src`, by delivering react-core's token
      stylesheet through `adoptedStyleSheets` instead of a `<style>` element.
- [x] The dev server holds production's origin rules, so a third-party resource is
      refused where it is added rather than at deploy.
- [ ] A smoke probe against the production compose stack, to automate what was
      verified by hand against a live nginx.
- [ ] **In `terp-studio`:** the Studio's own document has the non-CSP headers but not
      a full policy yet. It frames the user's running app, so `frame-src` needs
      measuring against a live preview on a per-project port. Recorded in that repo's
      ADR 0022.

**Questions from ADR 0102, both now settled** (neither blocked phases 1–5):

- ~~Is strict operation coverage the eventual default?~~ **Settled 2026-08-26: yes.**
  Recorded as an amendment to ADR 0102. The flip happens in the enforcement phase,
  after the framework's own routes are annotated — doing it sooner refuses the boot of
  every app, this repository's example included.
- ~~Where do an app's operation translations physically live?~~ **Settled 2026-08-27:
  the operation id is the i18n message id**, and translations live in the app's
  `frontend/i18n.json` — the same catalog ADR 0105 already ships. Recorded as an
  amendment to ADR 0102. Phase 5.5 shipped the completeness check. **Not settled:**
  the Studio does not yet read this file — its viewer renders the English label
  regardless of locale, and ADR 0102's amendment now says so plainly instead of
  implying otherwise.

**Per-module access** — decided in
[ADR 0121](../decisions/0121-a-module-role-is-an-assignment-not-a-policy.md), sequenced in
[per-module-access-design-and-plan.md](drafts/per-module-access-design-and-plan.md). The goal is the per-module permission
editor *and* viewer in the packaged `terp-admin` area: these are the roles, and this is
what each role gets in this module. The one capability gap it rests on is that Terp
cannot currently express "editor in one module, viewer everywhere else" — a user carries
one global rank and a group carries none.

- [x] Phase 1 cleanups, less the frontend ladder: one permission-name shape (the colon
      form the access docstrings taught is rejected by `Permission`'s own validator), the
      example app's first declared named permission (`notes.delete`, gating note deletion
      on top of the write tier), and catalog validation on `POST /api/v1/access/grants`
      with the catalog returned in the error `details`.
- [x] Phase 1 remainder: `react-core`'s `roles.ts` reads the app's declared ladder instead
      of the `10 / 20 / 30` literals. Landed in phase 3, which supplied the source.
      `UserCreate`'s `useState("10")` was the second half of the same defect.
- [~] Phase 2 the declarations. Done: `Permission.label` plus a `LabelCoverage`
      (`OFF`/`WARN`/`STRICT`) boot gate staged exactly like `OperationCoverage`, with the label
      carried into the access graph and the example app running `STRICT` — the plan had called for
      a *required* label and §4.1 now records why staged coverage is the right shape.
      `ModuleSpec(permissions=…)` claiming a module's permissions, cross-checked by value, emitted
      on the module row of the access graph. And the §2.8 boot check: a route may not enforce a
      permission the control plane does not declare, which caught the example app's own
      `gated_app` fixture first. `ModuleAccess` on `ModuleSpec` — absent by default, so a module
      takes no part until it says so; `assignable` requires a label as a constructor invariant
      rather than a coverage knob; `platform_only(reason=…)` is the refusal, and `users`,
      `groups`, `access` and `audit` all carry it, because per-module `admin` in `access` would
      hand out every other authority. The access graph reports the module edge and the access
      declaration, so the pane's data model is complete for the permission axis.
- [~] Phase 3. Done: `decide()` extracted, so `build_guard` and the access-graph projection
      share one decision instead of each testing the method against `MUTATING_METHODS` — the
      guard's existing tests passed unchanged, which is what a refactor with no behaviour change
      looks like. The projection now carries `by_role` per endpoint, folding in a route-level
      `require_permission` that the module `Policy` does not carry (found by reading the output:
      it had reported an editor as allowed on a route an editor without the grant gets a 403
      from). And the shared projection moved into the kernel as
      `terp.core.authz.build_access_model`, because a capability cannot import `terp.cli` —
      the CLI now composes it with the parts only an audit wants (model traits, predicates,
      kernel routes, the `app.openapi()` reconciliation). And `GET /api/v1/access/model`,
      admin-only, typed end to end — the DTOs are the pane's types because the frontend
      contract is generated from OpenAPI, so `@terpjs/contract` now carries the shape.
      And `roles.ts` reads the ladder from it: the packaged admin screens now offer the
      rungs the *app* declares, label a rung the framework has no translation for under the
      name its author gave it, and start a new account on the lowest declared rank rather
      than a hardcoded 10. Phase 3 complete, and with it the last phase-1 item.
- [~] Phase 4. Done: `ModuleRole` (subject, module, rank) with its migration, a
      `ModuleRoleService` whose `highest_rank` is one aggregate over the *expanded* subject set
      so a rung assigned to a group reaches its members, the `module_rank_resolver` seam on
      `create_app`, `decide` consulting it lazily and only when the global rank falls short,
      and a boot refusal for an assignable module with no resolver installed. **The capability
      gap in §2.1 is closed**: a viewer assigned editor in one module writes there and still
      nowhere else. And `terp module-role add/list/revoke`, the first writer — an operator
      seam before a UI (ADR 0089), refusing through the capability's own `validate_assignment`
      so an HTTP surface added later cannot disagree with it. `terp guide permissions` teaches
      the distinction between a permission and a module role. **Phase 4 complete.**
- [~] Phase 5. Done (5a, the data the pane needs): `SubjectExpander` may return an attributed
      `SubjectRef` — additively, so an existing bare-UUID expander keeps working and the
      decision path is untouched — and the groups expander now names the group it found.
      `GET /api/v1/access/subjects/{id}` answers "why can this person do that?": every right
      tagged with the subject it came from, a stale grant or module role reported rather than
      filtered, and only the highest of several rungs in one module marked `effective`. The
      subject's global rank is deliberately absent, because it lives in a table this
      capability cannot import and a pane already has it.
      Then the pane itself. `/admin/access` answers the question the whole design is for —
      these are the roles, and this is what each one may do in this module — with every
      allowance shown being the kernel guard's own answer, so the screen cannot disagree with
      the gate. It is section-gated in `AdminAreaSections` beside users, groups and audit,
      for a reason rather than for symmetry: the screen reads `GET /api/v1/access/model`, so
      an app without the access capability would otherwise ship a nav entry leading to a 404.
      And the writer: `PUT` / `DELETE /api/v1/access/subjects/{subject_id}/module-roles/{module}`
      plus an assignment panel on a person's and a group's detail screen — the only places the
      choice has a subject (ADR 0121). Three things the plan had not settled were decided here.
      The route is addressed by `(subject_id, module)` rather than a row id, because that pair
      *is* the fact's identity and the provenance endpoint reports held rungs without one, so a
      delete-by-id writer could not be driven from what the reader returns. `TileGroup` gained a
      `readOnly` mode with no radio semantics at all, because a disabled radiogroup announces a
      set of radio buttons with none of them checked — which tells a screen-reader user they
      failed to choose something on a screen where there is nothing to choose. And
      `Tile.disabled` was removed: nothing consumed it, and a rung below the subject's global
      role is *marked as a floor* rather than disabled, since it stays assignable and becomes
      meaningful the moment the global role drops. **Left: 5c**, a second assignable module in
      the example app whose rungs genuinely diverge from `notes` — today only `notes` opts in,
      so the feature's own screenshot is one strip.
      A review at the phase boundary found three things in the panel as first committed, all
      fixed. A rung whose rank the app no longer declares was collapsed into the `no access`
      tile, which both misreported what was held *and* made that row the one row the panel
      could not clear, since committing `no access` then looked like committing what was
      already selected — the strip now has three states and one shared reader for "what is
      held here directly", because the two call sites had each derived it and each got it wrong
      the same way. The writer set the rows itself rather than going through the guarded effect,
      so a response could land after the screen was gone or after a newer read; it now bumps a
      version counter, the idiom the group screen already uses. And nothing observed that a
      write re-read at all — the fixture answered the same rows forever, so an optimistic panel
      was indistinguishable from a correct one. The stub is stateful now and a test watches the
      strip follow the server.
      **5c closed, and with it phase 5**: `projects` opts in beside `notes`. The pair diverges
      for a reason measured off `GET /model` rather than assumed — `notes` gates its delete
      behind a named permission no rung confers, so the delete is refused at every rung there
      and `admin` adds nothing (the pane's `addsNothing` line, firing in the real app); a plain
      CRUD resource has no such gate, so its `editor` rung really does hand over the delete and
      its delta carries the destructive kind. An app with one assignable module could not show
      what the pane is for.
- [x] Phase 6 the terp-spec rules and the violation-corpus fixtures. Three rules, six corpus
      cases, and the catalog entries in terp-spec: `grantable_modules_are_named` (an assignable
      module says what to call it — required, since `ModuleAccess` enforces the pairing at
      construction and the build-time half adds a file and a line before the app is imported),
      `platform_modules_refuse_module_roles` (a module holding `AccessService` or
      `ModuleRoleService` never opts in — the escalation guard, build-time only because nothing
      at runtime can know that a module administers authority), and
      `module_role_writes_go_through_the_capability` (the table is reached through its service,
      reads included, on `no_manual_ownership_checks`' footing). The plan had the first one down
      as coverage-gated; it is not, and why is recorded there.
      **Closed: terp-spec 0.32.0 is published and adopted here.** ADR 0116's
      `_AWAITING_SPEC_RELEASE` listed all three beside `modules_ship_tests`, which was already
      waiting on the same then-unreleased terp-spec 0.32.0, and
      `test_no_rule_awaits_a_spec_release` refuses to cut a release while that list is non-empty.
      0.32.0 published, the four declarations moved to it, and the list is empty — so the release
      is no longer blocked. That sequence was only green because the pre-push review found the
      step it was missing — the catalog names `terp.capabilities.access` as a runtime tool and
      `_RUNTIME_TOOL_SOURCES` had no entry for it, so certification would have refused the
      release before the pin could ever be bumped. Adoption carried one thing the plan did not
      anticipate: 0.32.0 also adds `test-adequacy` to the assurance-lane vocabulary, and a
      declared lane must be reported, so `ASSURANCE_LANES` gained it as a `not-run` lane
      composing no checks — `a11y`'s shape, for the same reason.

**A second adversarial review was run before pushing** — seven dimensions, two diverse-lens
refuters per finding, defaulting to refuted — and it found things the first pass could not,
because it ran against the merged range rather than the branch. Ten defects fixed, four of them
blocking:

1. **The 100% coverage gate was red, and had been since before this thread.** CI runs
   `coverage run -m pytest` with `fail-under=100`; nineteen statements were uncovered, twelve of
   them merged at 0.18.0. Every one is now covered or restructured away, and the tests that close
   them are mutation-checked. Two of the nineteen turned out to be unreachable branches rather
   than untested ones — a second guard in `_module_root` and a `continue` in `_states_a_reason` —
   and those were removed rather than given contrived tests.
2. **Two decision records held 0121 again.** The renumber commit added the uniqueness gate, and a
   commit fifty-nine minutes later on the same local `main` claimed 0121 for the
   marketing-websites record. The gate caught it exactly as intended; that record is now 0123,
   chosen over renumbering this one because it has no inbound citations while ADR 0121 is cited
   from 37 files including two generated `openapi.json` descriptions.
3. **The `## 0.31.0` heading was deleted from terp-spec's changelog.** The three-rule entry was
   appended by replacing that heading instead of inserting above it, so everything 0.31.0
   published was silently attributed to unreleased 0.32.0. Restored and checked by diffing the
   heading set against the pre-change file: 32 before, 32 after, nothing else lost.
4. **terp-spec 0.32.0 could not have been certified.** The new catalog entry names
   `terp.capabilities.access` as a runtime tool, and `_RUNTIME_TOOL_SOURCES` in
   `test_spec_catalog.py` had no entry for it — so the certification job that must pass *before*
   the release would have failed on a name it could not resolve. Added, and every runtime `ref`
   in the unreleased catalog now resolves.

The six others: the assignment panel accepted a second choice in the window between a write
settling and its re-read landing, comparing it against the pre-write rows and dropping it as
"already selected" (`busy` cleared a round trip too early); a rung held in a module that stopped
accepting them was filtered out of the only screen that could clear it; the escalation rule
globbed beside the triggering file rather than at the module root, so a service kept in
`modules/<name>/services/` escaped it entirely; a non-literal `label=` was reported as "declares
no label="; `tileValues` had no consumer outside its own test; and four prose claims were untrue
— a cited ADR section that does not exist, this record's own stale status line, and two docstrings
justifying the `0` rank sentinel as "below every declarable rung" when nothing stops an app
declaring a rung at rank 0.

**An adversarial review has been run over the branch** — five lenses, three refuters per finding,
defaulting to refuted — and six defects it found are fixed. The one that matters: the
`ModuleAccess` declaration was enforced only at the writer, so a stored row naming a
`platform_only` module elevated the caller anyway, reachable with no out-of-band write by
dropping `assignable` from a module in a later release. The guard now reads the declaration. Also
fixed: an undeclared rank cleared any floor; the undeclared-permission boot check was evadable by
moving the dependency into the endpoint signature; a public policy short-circuited the
route-permission fold; a `-1` sentinel in three max-accumulators crashed the provenance endpoint;
and the control was half-built, so `/me` now carries `module_ranks` and the frontend gate takes
the higher of the two. One finding was right about a symptom and wrong about the fix — see §4.9.

The branch has been merged up to `main` at 0.18.0 (42 commits, 252 files) with no conflicts;
the full suite, both frontend suites and the OpenAPI contract are green on the merge.

A three-design panel was run against the plan; §9 there records the four mechanisms adopted from
it, the one genuine alternative to the new table and why it is still not preferred, and the fact
that its adversarial judges never ran — so the fork has not been independently scored.

**Due at release, not now** — a second entry: `GET /api/v1/access/model` and the two module-role
routes are new public surface, and the two new operations (`access.assign_module_role`,
`access.revoke_module_role`) are additions to the catalog every app folds into its own
`OperationCatalog`. An app that composes the access capability and pins its catalog by hand will
refuse to boot until it adds them, which is the declared-operations gate working as intended and
still a line the release notes owe.

**Due at release, not now** (the changelog carries no Unreleased section): the authority-shadow
boot check is a **breaking change** for any app that constructs a `Role` or `Permission` at a
policy call site instead of referencing the declared object. Such an app boots today, enforces the
floor it wrote and displays the declared one; after this it refuses to boot with a message naming
both floors. That needs a changelog entry and a line in the release notes.

**A flake seen once, not chased**: `admin.test.tsx > "shows the field it can and still toasts the
reason it cannot, when a 422 names both"` failed once at 1107 ms while other suites were running
concurrently, and passed on two immediate re-runs and in isolation. It waits on a `findByText`
after a submit, so it is timing-sensitive under load rather than wrong. Pre-existing, not touched
by the per-module access work, and written down here because a flake nobody records is a flake
somebody rediscovers.

**Findings recorded, not fixed** (both in the plan, §2.7 and §2.8): a route can enforce a
permission the control plane never declared, which makes ADR 0089's "can only ever offer
permissions this app really enforces" stronger than the code guarantees; and nothing in
the repository declared a named `Permission` at all before this thread, so the
fine-grained half of the authorization model had no consumer.

**A friction batch from app building** — reported from building apps on Terp and triaged
against `main` on 2026-09-27. Each item was its own branch and pull request; this is the index.
All of it shipped in 0.28.0, on terp-spec 0.38.0, which carries the catalog half of #124 and
#125.

- [x] #117 — The 0.28.0 release notes named the application a batch came from. Rewritten to
      the friction; the copy shipped inside `terp-core` and its vendored mirror follow.
- [x] #118 — A non-finite number (`NaN`, `Infinity`) in a JSON body is a 500, not a 422, and a
      plain `float` field accepted `Infinity` outright (ADR 0152). **Recorded, not fixed:** a
      `float` query or path parameter still accepts `inf`/`nan`; ADR 0152 says why.
- [x] #123 — `terp dev` dies on a cp1252 pipe before anything boots, and on Windows uvicorn's
      reloader never restarts when `terp dev` is started from a tool rather than a console, so
      the old code keeps answering. `terp dev` now owns the restart (ADR 0156), and answers on
      the checkout's claimed ports instead of a fixed pair (ADR 0134 amendment).
- [x] #127 — On Windows a migration history past the 260-character path limit read as empty,
      so `terp migrate upgrade` reported success and created nothing. It is refused now.
- [x] #121 — `terp inspect capabilities` described identity without the service accounts it
      provides; installed capabilities now name the command that lists what the app holds.
- [x] #119 — DataView's strings sat outside `TerpStrings`, so `LOCALE_NL` never reached them,
      and `<html lang>` never followed the active locale (ADR 0153). The platform's own error
      wording had the same defect and is fixed with it.
- [x] #120 — A new project failed its own deptry check: the template's code, every scaffolded
      module and every generated revision import the platform's stack undeclared.
- [x] #124 + terp-spec#36 — The translation lint read `columns="auto"` as copy, and never saw a
      descriptor built by a helper function (ADR 0157, which reverses a deliberate allowance).
      App code may not write the framework's `data-terp` markers either (ADR 0160).
- [x] #126 — The template's conformance job could not start on a fresh app
      (unassigned ports, a stale base URL) and its helpers only worked with an English
      interface; template acceptance never started the generated stack (ADR 0154).
- [x] #122 — The template's test setup lacked the `<dialog>` polyfill react-core kept for itself
      (ADR 0155), and a fresh app's CI was red at `frontend-tests` before its first test.
- [x] #125 — Decided: a `Meter` ships and charts wait for evidence under a fixed contract
      (ADR 0158); navigation stays declared, records are reached from an overview (ADR 0159).

**A second friction batch from app building** — six findings reported against 0.28.0, each
reproduced against that release on 2026-09-28 before any of it was changed. One branch,
`fix/app-friction-0.28`, one commit per item; this is the index. All of it shipped in 0.29.0,
still on terp-spec 0.38.0. The catalog half of ADR 0165 was released as terp-spec 0.39.0 on
2026-10-02 and is adopted in 0.30.0.

- [x] A number literal too large for a double (`1e400`) decodes as infinity without ever
      spelling `Infinity`, so ADR 0152's middleware never saw it: a plain `float` field
      accepted it and a constrained one answered 500. ADR 0152's "no longer accepted
      anywhere" was false. The same strict parse now refuses it through `parse_float`;
      ADR 0152 is amended, including why the error renderer was not the place to fix it.
- [x] An authenticated module that only reads has no declared form. `Policy.public` already
      refuses a write route at boot; nothing does for an authenticated module, so an app holds
      the line with a hand-written test — and one that scans `router.routes` misses a route on
      an included sub-router. `ModuleSpec(read_only=True)` now refuses the boot on any route
      that could write (ADR 0161); boot-only by decision, no catalog rule.
- [x] **Found while reviewing ADR 0161:** a plain Starlette route (`add_route`), a Starlette
      WebSocket route or a `Mount` on a module router is served without the policy guard —
      measured, an unauthenticated `POST` answered 200 in a `Policy.default()` module, and
      `no_raw_app_routes` could not see `router.routes.append(...)`. `create_app` now refuses
      one on every module router (ADR 0166).
- [x] Module code has no supported way to ask who is calling beyond the principal's id and
      role, so an app builds a second `IdentityService` inside a module to read the email.
      `CallerDep` in the identity capability names the caller from the live row — email for
      a user, name for a service account (ADR 0162).
- [x] Tests that sign tokens must hard-code a signing key, because the 10-byte development
      default trips pyjwt's key-length warning — and the literal then trips the secret scan.
      The framework's own example app carries one. The shipped plugin's autouse
      `terp_signing_key` installs a random key per session (ADR 0163); the example app's key
      and the full-stack test's are gone.
- [x] Count-bearing interface strings have no plural form in any locale: "1–1 of 1 results",
      "1–1 van 1 resultaten", and `action(s)` / `actie(s)` where the wording was dodged. The three
      keys are `PluralText`, checked against each locale's `Intl.PluralRules` (ADR 0164).
      **Recorded, not fixed:** app-authored copy has no plural form — a `UiText` descriptor
      carries one message, so a DataView override renaming "results" still reads "1 invoices".
      That is a change to the contract's `UiText`, the app catalog and the translation lint; ADR
      0164 names it as a separate decision.
- [x] Starlette's test client deprecates `httpx` for `httpx2`, and the template's own test
      dependencies install `httpx`, so every generated app's suite warns — and will fail to
      import once the fallback is removed. The template installs `httpx2`, and
      `no_raw_outbound_http` now refuses it: it is the same client under a new name, and the
      rule had never heard of it (ADR 0165).
- [ ] **terp-spec half of ADR 0165:** the `no_raw_outbound_http` catalog `reference` gains
      `httpx2` and a violation corpus case holds it, as spec 0.39.0. Committed on terp-spec's
      `fix/no-raw-outbound-http-httpx2`, and certified locally: this branch's corpus parity
      suite passes against it, and fails `violation-08` without `httpx2` in the rule. It lands
      after this branch reaches `main`, because the spec's `REFERENCE_SHA` must move to the
      framework commit that refuses `httpx2` (`docs/RELEASING.md`, the circular procedure);
      then release 0.39.0 and move this repository's spec pins to it.
- [ ] **Recorded, not decided (ADR 0165):** the egress capability still drives `httpx` at
      runtime. Moving the one outbound transport to `httpx2` means re-verifying its address
      pinning and redirect refusal, so it is its own decision.

**Presentation and page composition** — decided in
[ADR 0169](../decisions/0169-a-page-is-composed-from-the-shape-of-its-data.md), sequenced and
tracked in [presentation-and-composition-design.md](drafts/presentation-and-composition-design.md),
on the `feat/composition` branch. A page should have deliberate hierarchy — figures that read as
figures, the collection as the brightest object, framed and unframed content side by side, one
accent — produced by the vocabulary rather than left to the author. This is phase 8 of the
frontend design-system track below.

- [x] Forks decided and recorded as ADR 0169; ADR 0158's chart trigger amended in place.
- [x] The sequence in the draft, phases 1–6, each ending shippable. Phase 1 (the surface
      ladder) is built on top of #135–#139 (merged together, awaiting their push to `main`),
      with its baselines on both platforms; phase 2 (`Grid` templates, the `summary` band,
      `Stat` and `StatGroup`, one headline per page) and phase 3 (`DataView` titles and counts,
      status dots and bars, `DetailList`'s ruled grid, `Alert` actions) complete the first
      release's three phases; phase 4 (`TrendChart`, `BarChart`, `ProportionBar`,
      `StatusHistory`), phase 5 (`Timeline`, and the audit trail narrowed to one record) and
      phase 6 (`DashboardPage`, and the hub preset scaffolded as one) complete the second.
- [x] A contrast pass before the release (ADR 0170): text held to APCA by its reading beside
      WCAG, the dark palettes' secondary inks lifted, the control outline at 3:1 on
      `--color-border-strong`, and the danger button on a fill of its own.
- [x] Released together as 0.31.0 (2026-10-04), the owner's call: all six phases, the design
      pass and the contrast pass.
- [x] The admin hub as the charts' first screen, built for 0.32.0 (ADR 0171): areas first,
      the trail counted by the viewer's own calendar days, active accounts by a status filter.
- [x] Released as 0.32.0 (2026-10-05): the admin dashboard, the screen review's six changes, a
      review pass over the whole release, and issues #136 and #12.
- [x] Built for 0.33.0, from what the owner saw on the released screens: a block at rest is
      flat and a shadow means a layer (ADR 0172), a page spaces its sections a step wider than
      their blocks (ADR 0174), and a breadcrumb keeps what it knows (ADR 0173). Both baseline
      sets re-recorded.
- [x] Released as 0.33.0 (2026-10-06): those three, with a hardening pass (the frontend
      boundary over all of src, ADR 0175; the workspace page, ADR 0179; a shared realtime broker,
      ADR 0176; the egress guard at the socket, ADR 0177; references held to the row scope, ADR
      0178) and a chart's hidden table that made a fitting page scroll.
- [x] Released as 0.34.0 (2026-10-09): two fixes, no screen changes. A refused federated login
      names its reason in the log, and `terp verify` names a missing tool instead of crashing.
- [x] Released as 0.35.0 (2026-11-02), on terp-spec 0.40.0: a value required where the app
      runs that way (ADR 0180), the deployment declaration and its vocabulary in the spec
      (ADRs 0181, 0184, 0186), the schema window (ADR 0185), rendered build files in the
      generated state (ADR 0187), versioned log records (ADR 0188), key retirement (ADR
      0189), the personal-data marker (ADR 0190), store-aware readiness (ADR 0191) and the
      stricter destructive-migrations rule. Every allowance is empty again: both
      `_AWAITING_SPEC_RELEASE` lists and `VERDICTS_AWAITING_SPEC_RELEASE`.
- [x] Released as 0.36.0 (2026-11-04), on terp-spec 0.40.0: a security pass (a grant
      rechecked where it is used, a stored idempotent response reauthorised on replay,
      relationship reads scoped like direct ones, one authority snapshot per request, one
      deadline per outbound call, webhook signatures over the event's identity, a redacted log
      line that keeps its credential label), a job's audited mutations in one transaction,
      newer production bases, and TypeScript 6.0 in the workspace and the generated app.
- [x] Released as 0.36.1 (2026-11-05), on terp-spec 0.42.0: an app's API contract as a
      committed file, native clients' refresh token in the body, self-service accounts,
      queued mail sealed at rest, a release signed only over a green release profile,
      short-lived links to a file's bytes with S3 and Azure Blob adapters and `Range`, and
      an API-only choice in the template. The ten runtime security cases of terp-spec#52
      stay in the evidence window for 0.43.0.
- [x] The Studio pins 0.36.1 (terp-studio#163), and its wizard's API-only choice works end
      to end.
- [x] Released as 0.37.0 (2026-11-06), on terp-spec 0.43.0: a statistic declared on the
      service, like a filter, and the request session refusing every SELECT it cannot scope
      (ADR 0204); every framework timestamp a `UtcDateTime`, which stores an instant as UTC
      on SQLite too (ADR 0205). The runtime security evidence window is empty: 0.43.0
      packages its ten cases.
- [x] The Studio pins 0.37.0 (terp-studio#165).
- [x] Released as 0.38.0 (2026-11-07), on terp-spec 0.43.0: the rule catalog, its corpus and
      the runtime security cases live here, and the scorecards are gone (ADR 0203); a timestamp
      a client sends carries its UTC offset, a timestamp column is `terp.core`'s
      `UtcDateTime`, a calendar day on a timestamp filter names its zone, and a form sends an
      instant through `DateTimeInput` (ADRs 0205 and 0206).
- [x] The Studio pins 0.38.0 (terp-studio#167).
- [x] Released as 0.39.0 (2026-11-08), on terp-spec 0.43.0: the wall time of a named zone
      arrives as the instant it names through `LocalTimeIn`, and an app's own early validator
      on a timestamp field is the escape the rule counts (ADR 0207); `create_app` refuses to
      start while a route reads a timestamp nothing holds to its offset, and `Instant` holds a
      parameter to it (ADR 0208). With them, the review's fixes and the owner's decisions on
      its open questions: closing an account asks for its second factor, a loosened response
      bound is breaking, `terp secrets reseal` works in batches and passes over held rows, an
      exception handler added after `create_app` is refused, and the lint runs pyflakes.
- [x] The Studio pins 0.39.0 (terp-studio#173).
- [x] Released as 0.40.0 (2026-11-08), on terp-spec 0.45.0: a static site is a web unit the
      framework builds from the `static-site` recipe (ADR 0198 step 2). The generator renders
      `site/Dockerfile.prod`, which builds `site/` with no network and refuses a page its policy
      would break, then serves it from a non-root nginx that proxies nothing. The profile
      publishes it on `WEB_PORT_<UNIT>`, the fixed list gains its port and image, and the
      release jobs read the site's lock. The deployment guide moves into a module of its own. The
      signer image and `terp promote` that read a release made with it must be 0.40.0 or later.
- [x] The Studio pins 0.40.0 (terp-studio#174), and its builder builds every image a release's
      own declaration names, a static site's included.
- [ ] Owed before an app declares a static site (ADR 0198 decision 7): a runner release carrying
      terp-spec 0.45.0 and the two new interpolations (terp-runner#11, merged), and the signer
      image at 0.40.0.
- [x] Released as 0.41.0 (2026-11-10), on terp-spec 0.45.0: who can reach what (ADR 0209). The
      `authz-surface` check stops passing what it cannot see, labels each change a widening or a
      narrowing, and names both in its JSON; every new app pins it. With it, the hardening first
      meant for 0.40.1: the static site's and the SPA's servers, each web image's SBOM read from
      the lock that image installs, `terp promote` reading older releases defensively, and
      `deployment.json` read strictly, with every refusal in the shared fixtures' words.
- [x] The Studio pins 0.41.0 (terp-studio#176).
- [x] `terp guide frontend` named four archetypes and `terp guide layouts` three; both list
      every archetype now, and `test_layout_archetypes.py` reads every guide topic as well as
      the template's two `AGENTS.md` files, the repository's own and the react-core README.
- [x] Released as 0.41.1 (2026-11-11), on terp-spec 0.46.0. A security fix: the access check
      passed a public route kept out of the OpenAPI document. With it: `CorsPolicy
      .from_environment()` (ADR 0210), so `BACKEND_CORS_ORIGINS` opens what it names; the rule
      `module_list_is_unconditional` and an "SSO not configured" state (ADR 0211); a site's
      port bound to its own unit; strict reading of `deployment.json` without `NaN` and with
      escaped refusals; the SBOM lock a web image's Dockerfile copies; the Dockerfile compose
      builds from; the frontend dependency bump; and the five corpus cases of terp-spec 0.46.0.
- [x] The runner carries terp-spec 0.46.0 (terp-runner#24), so a release made with 0.41.1 is
      one it reads.
- [x] The Studio pins 0.41.1 (terp-studio#182), with its vendored contracts and corpus moved
      to terp-spec 0.46.0; its reader gives 0.46.0's five refusals in the shared words.
- [x] The runner's end-to-end lane cuts its releases with 0.41.1 (terp-runner#25).
- [x] Released as 0.42.0 (2026-11-11), on terp-spec 0.46.0: the access check's second half.
      An app compares the routes it serves with its `authz-surface.json` before it serves, and
      outside local does not start on a difference (ADR 0212). The surface's reduction and
      comparison moved into `terp-core`, the generated `Dockerfile.prod` copies the record, and
      `terp release sign` holds it to the tree's. With it, the rule `no_framework_patching`
      (ADR 0213): app code may not replace a function of the framework or of the web stack it
      reads, which the startup comparison leaves open by itself.
- [x] The runner's end-to-end lane cuts its releases with 0.42.0 (terp-runner#27), the first
      release whose `sign` accepts the record in an image.
- [x] The Studio pins 0.42.0 and says why a rollout refused to start, on a deploy and at
      release verification, with a cause of its own for an app that does not serve what its
      record says (terp-studio#185).
- [x] Released as 0.43.0 (2026-11-23), on terp-spec 0.48.0: a generated release carries the
      deployment it runs in a version 2 manifest (ADR 0215, #263, #265), and every migration
      history its image runs (ADR 0216, #264). The framework pins terp-spec 0.48.0 on both
      registries, and holds its copies of the resolved deployment's schema and fixtures to it.
      With it, what was built for a 0.42.1 that was never released, on terp-spec 0.47.0: a
      `deployment.json` nested deeper than 64 is refused whole, counted before it is parsed,
      with the corpus case the fixtures name (violation-56).
- [x] The runner carries terp-spec 0.47.0 and counts the same way, before it parses
      (terp-runner#28).
- [ ] Owed with terp-spec 0.47.0: the Studio's reader follows when it pins the framework
      release that carries the case, which is 0.43.0.
- [x] With terp-spec 0.48.0, the runner carries the release's declaration (0.47.0's bytes) and
      reads version 2 manifests (terp-runner#37, after the stage 3 design, terp-studio#198),
      both before a framework release that reads 0.48.0 ships.
- [ ] Release order (ADR 0215): a signer's release table carries a terp-arch that writes the
      resolved deployment only once the runner reads version 2.
- [ ] Open, for the owner: whether app code may write the framework's own environment
      variables or change the working directory, each of which turns the startup comparison
      off (ADR 0213, *What it does not do*).
- [x] With terp-spec 0.50.0, the runner carries 0.49.0 and 0.50.0 (terp-runner#86), before a
      framework release that reads 0.50.0 ships. Neither changes the declaration, the
      workbench declaration or the resolved deployment from 0.48.0. The framework pins 0.50.0
      for 0.44.0: it writes the assurance claim and the dependency audit, and reads the audit
      and each risk acceptance, as that release's contracts.
- [x] Released as 0.44.0 (2026-11-23), on terp-spec 0.50.0: a release builds its conformance
      suite into an image of its own and records it as `outputs.suite` (ADR 0219, #280); an app
      component can own its layout in a sibling CSS Module (ADR 0217, #275); the calendar steps
      a year at a time (#281); and the dependency audit and each risk acceptance are read as
      terp-spec 0.50.0's contracts (#282).
- [x] Released as 0.45.0 (2026-11-24), on terp-spec 0.50.0: a deploy tool's edge adds its own
      hop to the trusted proxy count through `TERP_EDGE_HOPS`, and a release records the
      `terp-core` it runs as `inputs.framework` (ADR 0220, #288). The runner's edge proxy names
      0.45.0 as the first framework a routed release may be built with.
- [x] Released as 0.46.0 (2026-11-29), on terp-spec 0.50.0: type and shape have roles, as
      colour does (ADR 0223); a frontend starts from a design brief (ADR 0224); the bootstrap's
      own sheets declare tokens, and the lint reads them (ADR 0225); reference directions hold
      the vocabulary to looks that are not the default (ADR 0226); the production profile runs
      a worker and a scheduler, idle until there is work (ADR 0227, #295); the template serves
      on asyncio, so an app that installs the egress guard starts (#293); a refused start names
      every refusal at once (ADR 0222); readiness says when the schema is behind the code
      (ADR 0221); and the production images build on newer bases (#294).
- [x] Released as 0.47.0 (2026-11-30), on terp-spec 0.50.0: an app cuts its signed release in its own
      CI, and its key stays in a key service (ADR 0228). `terp release kms-sign` signs through
      Azure Key Vault with the job's own OIDC token, which no other program a release runs is
      handed (#310); and each release publishes the signer image, built from its own wheels,
      checked against the index, attested, and only then tagged (#311).
- [x] Released as 0.48.0 (2026-12-01), on terp-spec 0.50.0: a generated app cuts its own signed release
      (ADR 0228). The template carries `.github/workflows/release.yml`, whose build, gate, sign
      and publish jobs each hold only their own credential; build and sign run the newest
      framework release's tools, and sign runs the signer image by its attested digest (#316).
      The release lane signs through `kms-sign` against a fake vault, and `terp promote` takes
      it (#317). `terp release build` takes a registry path with `--` or `__` in a name.
- [x] Released as 0.49.0 (2026-12-04), on terp-spec 0.51.0: declared business rules (ADR 0230).
      A table declares its invariants, calculated columns and status moves in `Rules(...)`, and
      every service write is judged by them (#319–#328). The owner reviews them as
      `rules-surface.json` and accepts each revision in `rules-approvals.json` (#329–#331);
      `terp verify` checks the examples, bounds and mutations that evidence them (#332, #337–#354).
      A caught nested refusal refuses its write unit, an unrelated edit keeps a calculated value,
      and an app with rules and no record waits for its owner. Pytest and local development refuse
      an unaccepted ORM commit (ADR 0015), and the signed release carries the app's environment
      schema (ADR 0229, #333).

## Active execution track

Authoritative design refinement:
[docs/IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md).

Accepted decision:
[ADR 0002](../decisions/0002-control-plane-and-auditable-module-authority.md).

**Phase A — control-plane spine + centralized permission model** landed (typed
`ControlPlane`, typed `Role` / `Permission`, `Policy` normalization, boot
validation, the first control-plane arch rules, a top-level `control_plane/` in
the example app, and a minimal `terp inspect control-plane` view), followed by
the conformance + 100%-coverage gate (ADR 0003), the typed `Principal` role (ADR
0004), and **Phase C — security middleware + structured logging (ADR 0005)**,
hardened (ADR 0006), **Phase D — audit auto-emit (ADR 0007)**, and the **Phase D
event bus (ADR 0008)**. The next track is **Phase B** (permission-model depth) or
the **`terp-cap-sync`** consumer capability, on top of the durable outbox (ADR 0045), the first
engine adapter **`terp-cap-jobs-celery` (ADR 0046)**, and the scheduler seam + adapters
(ADR 0047 / 0048) now shipped.

**Locked defaults:** typed Python `control_plane/` plus `terp.toml` for pure data;
the current three-tier ladder as the default permission model; top-level
`control_plane/`. Security middleware + structured logging (the post-A/B track) is
now shipped (ADR 0005).

**Documentation rule for this effort:** every implementation slice must update
this status file before the turn ends, and every accepted design decision must be
recorded in `docs/decisions/`, so progress survives chat loss.

### Phase A progress — 2026-06-24

- [x] Accepted and recorded
  [ADR 0002](../decisions/0002-control-plane-and-auditable-module-authority.md):
  control-plane package, typed object references, explicit security opt-outs,
  top-level `control_plane/`, and security middleware/logging as the next track
  after A/B.
- [x] Added `terp.core.permissions`: typed `Role`, `Permission`,
  `AuthorizationRequirement`, and `PermissionModel` with the existing
  `viewer < editor < admin` ladder as the compatibility default.
- [x] Added `terp.core.ControlPlane` and boot validation in `create_app(...,
  control_plane=...)` so module policy references fail closed if undeclared.
- [x] Generalized `Policy` so it accepts either typed roles/permissions or the
  legacy `Roles` enum, while preserving `Policy.default()` and existing callers.
- [x] Added the example app's top-level `control_plane/` package and wired it
  into `apps/example/app/main.py`.
- [x] Added the first Phase-A arch rule,
  `no_adhoc_permission_literals`, catching bare authority strings in
  `Policy(...)` and `require_permission(...)` app references.
- [x] Added minimal `terp inspect control-plane`, including roles, permissions,
  and provided module policy requirements.
- [x] Full gate green: `92 passed in 1.39s`.

Remaining Phase A work:

- [x] Add the build-time registry-resolution check for typed policy references —
  shipped as the `policy_refs_resolve` arch rule: any authority reference that traces
  to `control_plane/permissions.py` must name a declared entry (the static twin of
  `ControlPlane.validation_errors`).
- [ ] Expand the control-plane import-boundary rule beyond bare authz strings.
- [ ] Move module `emits` / `subscribes` / `realtime` declarations from inert
  string fields to typed object references as those registries land.
- [ ] Grow `terp inspect control-plane` into the full remote-audit authority map
  (warnings, opt-out ledger, `--json`, diff view) in Phase H.

### Conformance + coverage gate — 2026-06-24 (ADR 0003)

The structured, enforced suite that catches drift / bad usage:

- [x] **Framework-conformance scanner** — new `terp-arch` rules
  `table_models_use_base_table` (every `table=True` model inherits `BaseTable`)
  and `no_app_instantiation` (no hand-built `FastAPI()` in app code). They join
  the Phase-A `no_adhoc_permission_literals` and the original seven.
- [x] **Harness self-completeness meta-test** — every `check_*` rule must be wired
  into `_ALL_RULES` *and* have a `test_<rule>`; the harness cannot silently become
  incomplete.
- [x] **100% framework line-coverage gate** — `pytest --cov=terp` with
  `fail_under = 100`; unexercised `terp.*` code fails the build. Branch coverage
  is 99% (3 documented defensive partials) — tightening tracked, not blocking.
- [x] **Authority-map visualization** — `terp inspect control-plane --format
  mermaid` renders the permission model + module policies as a diagram.
- [x] **CI** — `.github/workflows/ci.yml` runs `uv run pytest --cov=terp` on every
  push / PR.
- [x] Full gate: **141 passed, 100% line coverage**.

### Phase C — security middleware + structured logging — 2026-06-24 (ADR 0005)

The security substrate is now a central control-plane registry installed by
`create_app` (design §5 Phase C). See
[ADR 0005](../decisions/0005-security-middleware-and-structured-logging.md).

- [x] **`SecurityConfig` registry** on `ControlPlane.security` (defaulted, so
  existing apps boot unchanged): `SecurityHeaders`
  (HSTS/X-Frame/X-Content-Type/Referrer/Permissions-Policy/CSP), `CorsPolicy`
  (**deny-by-default**), `RateLimit`, `max_request_bytes`, `request_id_header`.
- [x] **Middleware stack** installed by `create_app` (outer→inner: CORS ·
  request-id · security-headers · rate-limit · request-size-limit), all wired from
  the one declaration. Rate-limit state is per-app-instance.
- [x] **Structured logging** — `request_id` context var (set by the request-id
  middleware), a `RedactingFilter` (scrubs `Authorization`/`Bearer`/secret-like
  keys), and a JSON `StructuredFormatter`; `configure_logging()` is idempotent and
  called once at boot.
- [x] **Production fail-fast extended** — `create_app` raises `BootError` under
  `ENVIRONMENT == "production"` on unset/`"*"` CORS, a disabled rate limit, or
  audit enabled without a **marked** `DurableAuditSink` (ADR 0014; pass the audit
  capability's `persist_audit` sink or use `AuditPolicy.disabled(reason=...)`) —
  complements the existing `Settings` guardrails.
- [x] **Two-layer terp-arch rules** — `no_adhoc_middleware` (bans
  `add_middleware` / `BaseHTTPMiddleware` in modules) and `no_adhoc_logging_config`
  (bans `basicConfig` / `dictConfig` / `fileConfig`); both registered in
  `_ALL_RULES`, tested, and the meta-test enforces the pairing.
- [x] **Example app** declares `control_plane/security.py`
  (`CorsPolicy.disabled(reason=...)`) and dogfoods both rules clean; escape-hatch
  budget stays `{}`.
- [x] Full gate: **179 passed, 100% line coverage**.

### Phase C hardening — 2026-06-24 (ADR 0006)

Review of the shipped Phase C slice surfaced four Tier-A correctness defects, all
fixed before moving on (they *complete* controls, not add features). The
cross-cutting controls roadmap + the Tier A/B/C opinionation policy (the
"quadruple" rule) are recorded in
[IMPLEMENTATION_PLAN §10](IMPLEMENTATION_PLAN.md) and
[ADR 0006](../decisions/0006-cross-cutting-controls-and-opinionation-policy.md).

- [x] **Logging redaction** now installed on every **handler** (not only the root
  logger), closing a child-logger bypass; sensitive `extra=` fields are redacted.
- [x] **CORS preflight** now carries request-id + security headers (those
  middlewares wrap CORS).
- [x] **`no_adhoc_middleware`** also catches the `@app.middleware("http")`
  decorator form.
- [x] **Catch-all exception handler** renders a generic `internal_error` 500
  envelope (logged with the request id); no stack-trace leak, uniform contract.
- [x] Full gate: **182 passed, 100% line coverage**.

### Phase D — audit auto-emit — 2026-06-24 (ADR 0007)

The highest-value Tier-A gap (ADR 0006): a mutation audit trail that is
**unbypassable** and **wiring-free**, emitted from the single `BaseService` write
chokepoint. See
[ADR 0007](../decisions/0007-audit-auto-emit-and-the-audit-seam.md).

- [x] **`AuditPolicy` registry** on `ControlPlane.audit` (safe default: audit
  **every** mutation; central redaction via `redact_keys`; `retention_days` knob;
  explicit `AuditPolicy.disabled(reason=...)` opt-out) — a Tier-A control that is
  never silently absent.
- [x] **Fail-closed auto-emit** — `BaseService.create` / `update` / `delete` route
  through one `_save` / `_remove` primitive that calls `emit_audit(...)` **inside
  the write's transaction**, so the audit row commits atomically and a failing sink
  aborts the mutation. Zero per-module code; a bespoke mutation (the `tasks`
  soft-delete) re-uses `_save` and is audited too.
- [x] **Core seam + capability sink (layering)** — `terp.core.audit` defines the
  seam (`AuditAction` / `AuditRecord` / `AuditPolicy` / `audit_actor_ctx` /
  `emit_audit`) with a **log-only default sink**; the opt-in **`terp-cap-audit`**
  supplies the durable append-only `AuditEvent` table + `persist_audit` sink + a
  self-registering, admin-only read router. Wired in one line:
  `create_app(..., audit_sink=persist_audit)`. The actor is resolved through the
  `get_principal` seam (an async binder `create_app` mounts on every router).
- [x] **Two-layer `terp.arch` rule** — `mutations_emit_audit` bans raw
  `session.add` / `delete` / `merge` / `commit` in modules (persistence must go
  through the audited chokepoint); registered in `_ALL_RULES`, tested, and the
  meta-test enforces the pairing.
- [x] **Event bus split out** — audit-first; the event bus (and typed
  `emits` / `subscribes`) remains future work and audit does not depend on it.
- [x] **Example app** dogfoods the trail clean (`control_plane/audit.py` declares
  the policy; `build()` installs the sink); escape-hatch budget stays `{}`.
- [x] Full gate: **200 passed, 100% line coverage**.

### Phase D — event bus (typed `EventCatalog` + NO-DRIFT `emit`) — 2026-06-24 (ADR 0008)

The open Phase-D subsystem (ADR 0007 split it out of audit): the event bus as an
**optional product feature** whose only guarantee is **no drift** — every emitted
or subscribed event is a registered, typed object, never a bare string. See
[ADR 0008](../decisions/0008-event-bus-catalog-and-typed-emit.md).

- [x] **`EventCatalog` registry** on `ControlPlane.events` (default **empty** = the
  bus is *inactive*, a silently-absent product feature — contrast the always-on
  Tier-A `AuditPolicy`). A typed `EventDefinition` is a dotted `name` + a
  `payload_schema` + an `EventVisibility` (`PUBLIC` / `INTERNAL` / `RESTRICTED`);
  duplicate names are rejected.
- [x] **Fail-closed `emit`** — `terp.core.emit(session, *, event, payload=None)`
  accepts **only** an `EventDefinition`, resolves the **canonical** catalog entry
  and rejects an unknown name **or** a same-name *shadow* (different schema /
  visibility) (`EventError`), validates the payload against the canonical schema,
  builds a typed `EventEnvelope`, and hands it to the active dispatcher. `create_app`
  boot-validates every `ModuleSpec.emits` / `subscribes` against the catalog by
  value (the static half).
- [x] **Core seam + capability dispatcher (layering)** — `terp.core.events` defines
  the seam with a **no-op default dispatcher** (an app with a catalog but no bus
  capability still validates emits; the event goes nowhere). The opt-in
  **`terp-cap-eventbus`** (a *library* cap — no entry point, no router, no tables)
  supplies the in-process handler registry (`subscribe`) + `dispatch_in_process`,
  wired in one line: `create_app(..., event_dispatcher=dispatch_in_process)`.
- [x] **Two-layer `terp.arch` rule** — `events_reference_catalog` forbids a bare
  string (or inline `EventDefinition(...)`) wherever an event is named (`emit` /
  `subscribe` / `ModuleSpec(emits=/subscribes=)`); registered in `_ALL_RULES`,
  tested, and the meta-test enforces the pairing.
- [x] **`ModuleSpec.emits` / `subscribes` are now typed** (replacing the inert
  bare-string `events` field) — typed catalog references validated at boot.
- [x] **Durable outbox split out** — the catalog + typed emit + in-process dispatch
  land first; the durable transactional outbox + worker is a later, drop-in
  dispatcher swap (no `emit` call-site change).
- [x] **Example app** dogfoods the bus clean (`control_plane/events.py` declares
  `NOTE_CREATED`; `notes` emits it from a `BaseService._after_write` hook **inside
  the write's transaction**; `tasks` subscribes through the central catalog);
  escape-hatch budget stays `{}`.
- [x] Full gate: **230 passed, 100% line coverage**.

### Known limitations / genericness gaps (reviewed 2026-06-24)

Honest accounting of where "any backend / any company" is **not yet** fully true.
None are bugs; all are tracked design gaps.

- **Role model — now agnostic at the framework level (ADR 0004).** `Principal.role`
  is a typed `Role` (name + rank) and the JWT carries name + rank, so a consumer
  can declare any role model in its control plane and issue principals bearing
  those roles; the guard enforces by rank. The legacy `Roles` (`viewer/editor/
  admin`) stays as the default + back-compat (normalized via `as_role`). Remaining
  nuances: `Policy.default()` / `tiers()` still reference the default tier *names*
  (rename them and you must declare your own policies), and the bundled
  `terp-cap-identity` store still persists the default `Roles` model (bring your
  own `authenticate` for a custom role store).
- **Named-permission policy requirements are enforced as a real per-subject grant
  (ADR 0016).** `Policy(write=PERM)` now requires the caller to clear `PERM.min_role`
  as a rank *floor* **and** hold the granted permission, checked through the injected
  `permission_enforcer` seam (the access capability's `enforce_permission`); boot
  fails closed if a permission policy has no enforcer, so a permission is never
  degraded to a role tier. `access.require_permission` remains for route-level checks
  layered on top.
- **`Policy.read_role` / `write_role` were retired (ADR 0018).** Enforcement and the
  CLI authority map use the typed `read_requirement` / `write_requirement`; the
  vestigial `Roles` projection (zero production readers) and its `_legacy_role` helper
  were removed. The `read_role=` / `write_role=` constructor aliases remain (they
  normalize into the requirements, like `read=` / `write=`).
- **`ModuleSpec.services` is inert** (ADR D3) — intentionally unwired until a DI
  consumer exists, to avoid premature abstraction. `emits` / `subscribes` are now
  **typed `EventDefinition` references** validated at boot (ADR 0008); `events` (the
  old bare-string field) is gone.

Everything else (module slots, persistence/OCC, tenancy via the scope registry, errors,
pagination, config, the harness, the control-plane permission *declaration*) is
generic by construction.

---

## Phase tracker (design §13)

| # | Phase | Status | Notes |
|---|---|---|---|
| 0 | Inventory & triage + public API surface | ✅ | Folded into the design doc (§13) and the decision records. |
| 1 | Carve `terp-core` + `ModuleSpec` + public surface | ✅ | Kernel + `create_app` + `BaseService` shipped (ADR D3–D5). `.pyi` / api-docs generator now shipped via `terp api-docs` (ADR 0039). |
| 2 | Repackage capabilities (entry-point extras) + base profile | ✅ | auth, access, identity, tenancy, users ✅; entry-point discovery ✅. Base profile closed by ADR 0060 (`projects` reclassified as example module code). |
| 3 | Ship `terp-arch`; delegate layering to a tool | ✅ | Harness shipped (full rule set + `requires` boot check + governed escape-hatch budget ratchet + docs-parity test, ADR 0030; universal rule set completed by ADR 0037). Generic CI backstops now layer on top (ADR 0033): ruff bandit `S`, an import-linter `terp.core` layer-0 contract mirroring `test_core_boundary`, plus advisory pip-audit + deptry — CI-only, never replacing `terp-arch`. |
| 4 | Frontend contract + Stack A (React) + conformance | ✅ | `@terpjs/contract` (base-profile OpenAPI → typed client + design tokens + stack-agnostic manifest/auth types), `@terpjs/react-core` (Stack A: `TerpProvider` + auth session, app shell + TanStack router adapter + token-styled primitives + capability gates + `useResource` data hooks), `@terpjs/eslint-boundaries` (fail-closed module-boundary lint), and `@terpjs/conformance` (Playwright e2e over the Docker workbench). The example app dogfoods all four (notes/tasks/projects/journals modules); the copier template ships them. |
| 5 | Scaffolding: copier template + `terp` CLI | ✅ | `terp new module` (canonical five slots), the copier `template/` (runnable app + base profile), `terp api-docs` (generated `.pyi` + reference), and `terp check` (ADR 0039). |
| 6 | Agent-visibility layer (§10) | ✅ | `vendor/terp-core/` read-only mirror + `test_vendored_core_unmodified` drift gate (ADR 0034). CODEOWNERS shipped (`.github/CODEOWNERS` + `test_codeowners`, which holds the five protected surfaces); the publish pipeline shipped (lockstep versions + release.yml + template acceptance, ADR 0063). |
| 7 | Packaged migrations (§4.6) | ✅ | Independent per-package Alembic histories + `terp migrate` (incl. stamp/heads/merge, cross-package FK autogenerate, model-drift check) + boot guard (ADR 0027), plus the `tables_have_migrations` arch rule (ADR 0028). The conformance suite now also runs against real PostgreSQL in CI, and production boot refuses an unverified dialect without an explicit acknowledgement (ADR 0069). Deployments can opt into the per-module schema layout (`DB_SCHEMA_LAYOUT=per-module` + `terp migrate adopt-schemas`, `no_manual_table_schema` rule; ADR 0070) and split privileges with a least-privilege runtime role (`terp migrate grant-runtime`; ADR 0071). Offline `--sql` deferred. |
| 8 | Dogfood: example app + 2nd divergent tenancy strategy | ✅ | Visibility-based read scope on `journals` (ADR 0061): a consumer-registered ADR 0017 predicate (`shared` / owner-only `private`) composing beside the tenant partition (`projects`) — two divergent strategies on one kernel seam validate core's tenancy-agnosticism. |
| 9 | Stack B (Svelte) + release v0.1 | ⬜ | Conformance-driven; needs only the contract. |

---

## Backend capabilities

Base profile (§13 Phase 2) = core + **auth** + **access** + **identity** + **users** (ADR 0060
removed `projects`: business nouns are client modules, never capabilities).

- [x] **auth** — `terp-cap-auth` (Argon2 + HS256 JWT + `get_principal`; a revocable
  provider re-checking `is_active` + a per-user token epoch every request, a per-account
  login lockout, and `/auth/login` + `/auth/logout`, ADR 0031) — ADR D6
- [x] **identity** — `terp-cap-identity` (persisted `User` + auth-only
  `authenticate`; now a **library** capability with **no mutation surface** — the
  admin surface moved to `users`, ADR 0013) — ADR D7
- [x] **tenancy** — `terp-cap-tenancy` (reads scoped by a **registered row predicate** (ADR 0017); `TenantScopedService` stamps `tenant_id` on create through the audited chokepoint; `TenantMiddleware` binds the JWT `tenant` claim per request) — ADR D8, D11
- [x] **access** — `terp-cap-access` (RBAC permission grants + fail-closed `require_permission`; admin grants router via discovery; `grant`/`revoke` now audited via the chokepoint, ADR 0014) — ADR D12 · *base profile*
- [x] **users** — `terp-cap-users` (admin management over identity's `User`:
  provision / edit (OCC) / deactivate / reactivate / reset-password, admin-only +
  audited; deactivate-over-delete) — ADR 0013 · *base profile*
- [x] **groups** — `terp-cap-groups` (admin-managed user groups that **bundle
  permissions**: `user_group` / `user_group_member` + audited membership CRUD at
  `/api/v1/groups`; granting to a group is an ordinary access grant naming the
  group's id, made effective for members by the access **subject-expansion seam**;
  deleting a group cascades to memberships + grants atomically; flat, role-free)
  — ADR 0074 · *base profile*
- [x] **projects** — resolved without a package (ADR 0060): `projects` is the example
  app's `build_crud_router` + tenancy dogfood **module**, the canonical proof that
  business nouns are client modules; no `terp-cap-projects` ships
- [x] **files** — pluggable storage (`terp-cap-files`): **streamed** file-like
  `StorageBackend` port (`put`/`open`, no whole-file buffering — ADR 0066), size-capped
  (25 MiB default, composition-root-retunable, enforced mid-stream + partial-blob
  compensation), SHA-256-derived, owner-scoped upload/download, with storage profiles +
  the typed `FileReference` seam; its `ModuleSpec` declares a per-module request-size
  allowance so the 25 MiB cap works without widening the global 1 MiB request cap
  (ADR 0067), and a deployment can narrow uploads to a content-type allowlist enforced
  in the service chokepoint (typed 415 — ADR 0068) — ADR 0056 / 0057 / 0066 / 0067 / 0068
- [x] **audit** — append-only audit log + auto-emit from the `BaseService`
  chokepoint (`terp-cap-audit`) — ADR 0007
- [x] **eventbus** — typed `EventCatalog` + NO-DRIFT `emit` + in-process handler
  registry, plus the declarative `EventEmittingService` / `LifecycleEventMap`
  authoring mixin (`terp-cap-eventbus`, a library cap) — ADR 0008 / ADR 0009.
  Durable outbox shipped (ADR 0045).
- [x] **outbox** — `terp-cap-outbox` (a library cap): the durable, transactional,
  leased post-commit delivery for **both** jobs and events — an append-only
  `outbox_message` table (own Alembic history), a marked-durable `OutboxJobQueue` +
  `outbox_event_dispatcher` that ride the business write's audited unit (atomic, no
  dual-write), and a retrying / dead-lettering `OutboxWorker` (`terp jobs worker`,
  at-least-once) — ADR 0045
- [x] **webhooks** — `terp-cap-webhooks`: reliable, **signed**, **SSRF-guarded**
  outbound webhooks built only on the shipped ports. An owner-scoped
  (`OwnedMixin`) `WebhookSubscription` (admin router, the signing `secret` never
  serialized) + an append-only `WebhookDelivery` log; a `WEBHOOK_DELIVER` job whose
  handler signs (HMAC-SHA256), re-checks the SSRF denylist, POSTs with a strict
  timeout + no redirects, and lets failures retry / dead-letter on the outbox; an
  `@subscribe` trigger that enqueues atomically with the business write (no
  dual-write) via the new eventbus `current_event_session()` seam. `httpx` is a
  dependency of this cap only — ADR 0051
- [x] **mail** — `terp-cap-mail` (a library cap): outbound e-mail through one relay
  declared in the composition root (`configure_mail`, from fixed `MAIL_FROM` / `SMTP_*`
  variables) — STARTTLS or TLS with the certificate verified, credentials refused over
  plaintext, a fixed sender, plain-text messages with one-line headers and bounded
  recipients. `send_mail` enqueues the typed `MAIL_SEND` job on the caller's session, so
  with the outbox wired the mail commits with its write and the worker delivers it with
  retries. `no_raw_outbound_http` refuses `smtplib` and names this cap — ADR 0150

---

## Core substrate still to carve

Core substrate not yet carved into `terp.core`:

- [x] **Middleware** — security headers, rate-limit, request-id, request-size-limit, deny-by-default CORS (ADR 0005, `SecurityConfig` + `create_app` install). CSRF is intentionally out of scope (Terp authenticates via Bearer tokens, not cookies).
- [x] **Logging / telemetry** — structured logging + request-id context var + secret redaction (`terp.core.logging`, ADR 0005); every line a `terp-log/1` record with one access line per request (ADR 0188). Personal data is withheld where a field declares it (`Personal`, ADR 0190). OTel wiring remains deferred.
- [x] **Secrets sealing** — `encrypt_config` / `mask_config` / `decrypt_config` (single
  decrypt call-site, §5.4) — shipped (ADR 0055): `terp.core.secrets` + the
  `no_adhoc_config_decrypt` rule; the cipher is the optional `terp-core[secrets]` extra
- [ ] **`AddressMixin`** as an opt-in value-object mixin (not a core default)
- 🟡 **Security primitives** — Argon2 + JWT live in `terp-cap-auth`; decide what (if anything) belongs in core

---

## Enforcement harness (`terp-arch`)

Shipped — fail-closed build-time rules, each paired with a runtime control:
`no_internal_imports`, `no_cross_module_imports`, `modules_declare_policy`,
`no_adhoc_permission_literals`, `mutations_require_write_role`,
`public_modules_are_read_only`, `routes_declare_response_model`,
`response_model_not_table_model`, `list_routes_paginate`,
`no_raw_session_construction`, `no_raw_connection_access`, `mutations_emit_audit`,
`events_reference_catalog`, `input_str_fields_have_max_length`,
`input_schemas_exclude_managed_columns`,
`tenant_scoped_models_use_scoped_service`, `no_manual_scope_filtering`,
`base_query_not_overridden`, `reads_use_base_query`,
`no_manual_actor_stamping`,
`no_manual_ownership_checks`,
`table_models_use_base_table`, `tables_have_migrations`,
`safe_methods_are_read_only`,
`no_app_instantiation`, `no_adhoc_middleware`, `no_adhoc_logging_config`,
`no_adhoc_config_decrypt` — plus
`check_app` / `assert_app_clean`, the self-completeness meta-test, and boot-time
`ModuleSpec.requires` validation.

Governed opt-out shipped (§8): a justified `# arch-allow-<rule>: <reason>` comment
suppresses a single violation (a reason-less one fails closed), and
`check_escape_hatch_budget` ratchets the `# arch-allow-*` counts against a
checked-in JSON budget — they must match exactly, so a new opt-out needs a
justified budget bump and a removed one must be locked in by lowering it.
`assert_app_clean` refuses to pass an app that uses any marker without a budget.

**Adversarial-review hardening (ADR 0014):** the harness now **also scans every
capability package** (not just `app/`), so a capability can no longer bypass the
audited chokepoint unseen — the three legitimate framework primitives (the audit
sink's raw write, the append-only `AuditEvent` table, the central tenant
predicate) carry justified `# arch-allow-*` markers under per-capability budgets.
`mutations_emit_audit` was strengthened (bulk/flush verbs, inline and precomputed
DML via `execute` / `exec`, `text('SELECT ...')` read false-positives avoided, and
function-scoped `Session` / `SessionDep` receivers — renaming the variable no
longer evades it), and `no_cross_module_imports` now resolves **relative** imports
including package-alias forms before matching.

**Runtime write-guarded session (ADR 0015):** `SessionDep` now hands out a
`WriteGuardedSession` whose `add` / `add_all` / `delete` / `merge` / `commit` /
`bulk_*` / DML `execute` / `exec` raise `UnauditedWriteError` unless they run
inside the `BaseService` `_save` / `_remove` write scope (`allow_session_writes`).
This is the **structural primary layer** for the audited-write guarantee — a write
that skips the chokepoint fails closed at runtime whatever the session variable is
named or which package it lives in — with the build-time `mutations_emit_audit`
rule kept as the second (early-warning) layer. The scope opener lives under
`terp.core._internal`, so a module cannot import it to bypass the guard
(`no_internal_imports` is the layer guarding the guard).

Remaining:

- [x] Delegate generic layering to a tool + wire deptry / pip-audit — import-linter
  `terp.core` layer-0 contract (mirrors `test_core_boundary`) plus advisory deptry /
  pip-audit in the CI-only `generic-checks` job (ADR 0033)
- [x] Delegate baseline security lints (`eval` / `exec` / raw-SQL / bind-all /
  unsafe-deserialize / shell-true) to **ruff `S`** (bandit) repo-wide, keeping the
  bespoke rules as the second layer (ADR 0033)
- [x] Add the remaining secure-by-default rules:
  `mutations_require_write_role`, `schemas_exclude_sensitive_fields`,
  `canonical_module_shape` (`models` / `schemas` / `service` / `router` present),
  `session_imported_from_sqlmodel` — shipped (ADR 0037; each a fail-closed AST rule +
  meta-test, surfaced in the generated `terp guide rules`)
- [x] Docs-parity test (rules ↔ documented invariants) — shipped (ADR 0030: generated rules surface + parity meta-tests)
- [x] `test_vendored_core_unmodified` (Phase 6) — shipped (ADR 0034: `vendor/terp-core/` read-only mirror + byte-match drift gate)
- [ ] *(optional)* ratcheting file line-budget guard — considered after the
  `rules.py` → `rules/` split (the framework's one 963-line outlier, now ≤166);
  deferred because a blunt cap fights the intentionally cohesive registries

---

## Deferred backlog (recorded, intentionally not built)

- [x] `ModuleSpec.emits` / `subscribes` wiring — typed `EventDefinition` references
  validated against the `EventCatalog` at boot (ADR 0008). `services` stays inert
  until a DI consumer exists.
- [x] `BaseService` commit-ownership — chokepoint owns one re-entrant commit; nested
  writes join the same atomic, audited unit (ADR 0038)
- [x] auth: **token revocation (per-user epoch) + mid-session `is_active` re-check +
  per-account login lockout** — shipped (ADR 0031). **Refresh-token rotation** (httpOnly
  cookie, single-use rotation, reuse-detection, reload-surviving React session) shipped in
  ADR 0054. **Pluggable SSO (OIDC)** shipped in ADR 0058 (`terp-cap-oidc`: code flow +
  PKCE, federated `(issuer, subject)` linking, JIT provisioning off by default). Still
  deferred: a `jti` deny-list, SAML, and RP-initiated / back-channel logout. The shared
  multi-instance throttle store landed (ADR 0036).
- [ ] tenancy: raw-query (session-level) isolation — the `TenantMiddleware` + JWT `tenant` claim shipped (D11)
- [ ] `foundation/` default layer — introduce only if a neutral app proves the need
- [x] **`build_crud_router`** — a Level-1 opt-in CRUD-router builder (Tier C,
  ADR 0006 / [IMPLEMENTATION_PLAN §10.2](IMPLEMENTATION_PLAN.md)) returning a native
  `APIRouter`, so a flat module gets identical wired CRUD with no per-module route
  drift and no DSL; the example `projects` module adopts it — **shipped (ADR 0023)**
- [x] **scope-predicate registry** — `terp.core.scoping.register_scope_predicate`
  lets a capability plug its row predicate into core without core importing it;
  `terp-cap-tenancy` now registers its tenant predicate (no `base_query` override),
  composed centrally by `BaseService.base_query` — **shipped (ADR 0017)**
- [x] **durable event outbox** — the transactional outbox + leased retrying worker,
  a drop-in dispatcher swap with no `emit` call-site change (deferred from ADR 0008).
  Unified with the jobs durable queue and **shipped as `terp-cap-outbox` (ADR 0045)**,
  the async/jobs design's Phase 2, on top of the jobs seam (ADR 0043). The broker engine
  adapters + `terp-cap-sync` are the remaining async/jobs ADRs.
- [ ] **adversarial-review follow-ups (ADR 0014, sequenced as their own decisions)** —
  the structural items the review surfaced beyond the hardening already shipped:
  - [x] runtime **write-guarded session** handed out by `SessionDep` — a
    `WriteGuardedSession` whose mutators raise `UnauditedWriteError` outside the
    `_save`/`_remove` write scope (the structural primary layer; the
    `mutations_emit_audit` rule stays the build-time second layer) — **shipped
    (ADR 0015)**
  - [x] **`Permission`-in-`Policy` guard** — a permission requirement is enforced as a
    real per-subject grant (rank floor **and** the grant, via the injected
    `permission_enforcer` seam); `create_app` fails closed at boot when a permission
    policy has no enforcer — never a silent collapse to a rank — **shipped (ADR 0016)**
  - [x] **non-overridable scope predicate** — `base_query` is a central composition
    (soft-delete + registered row predicates + the `business_filters()` hook) and the
    `base_query_not_overridden` rule forbids overriding it, so a `super()`-less
    override cannot drop soft-delete / tenant scope — **shipped (ADR 0017)**
  - [x] **`response_model` must not be a `table=True` model** — a route returning a
    persisted model (directly or via `Page[...]` / `list[...]`) is rejected at boot
    (`create_app` → `BootError`) **and** by the build-time `response_model_not_table_model`
    rule, so e.g. `Page[User]` cannot leak `hashed_password` — **shipped (ADR 0020)**
  - [x] **first-class middleware composition seam** — `create_app(..., middleware=[...])`
    composes capability middleware (e.g. `TenantMiddleware`) through the sanctioned root, so
    the flagship multi-tenant feature is wired in the composition path, not a test-only
    `add_middleware`; `no_adhoc_middleware` stays the build-time pair — **shipped (ADR 0021)**
  - [x] **dogfood: tenant-scoped `projects` module** — the example app ships a tenant-scoped
    `projects` resource (`TenantScopedMixin` + `TenantScopedService`) wired via the middleware
    seam in `main.build()`, with an e2e test proving per-token-tenant isolation over HTTP —
    closes the review §4-Q5 gap (the example app had no tenant-scoped model)
  - [x] **tenant-aware login + custom-role wiring (H7)** — `IdentityService` resolves a user's
    stored rank through the app's `PermissionModel` (a consumer-defined role authenticates instead
    of 500ing), and `build_login_module(..., tenant_resolver=)` signs the `tenant` claim through the
    same seam `TenantMiddleware` reads — **shipped (ADR 0022)**
- [x] **framework self-coverage gap** — closed by framework-owned tests so the
  bundled stack (auth login/logout, users admin, access grants, the audit log) and
  the tenancy middleware reach full `terp.*` coverage from `tests/` **alone**, with
  no `apps/example`. `tests/architecture/test_framework_stack.py` assembles the same
  stack — revocable provider, durable audit sink, permission enforcer,
  `TenantMiddleware` — over an in-memory DB. The example dogfood is now purely
  additive; the `--cov=terp` gate stays defined over the full suite, `fail_under=100`
  unchanged — **shipped (ADR 0035)**
- [x] audit auto-emission (§5.8) — shipped as `terp-cap-audit` + the core seam (ADR 0007)
- [x] **packaged Alembic migrations (Phase 7)** — independent per-package linear
  histories + `terp migrate` (upgrade/downgrade/make/status/check/stamp/heads/merge) +
  a fail-closed pending-migrations boot guard, cross-package FK autogenerate, and a
  reusable model-drift check (ADR 0027)

### Production deployment profile + release pipeline — 2026-07-03 (ADR 0062 / ADR 0063)

Phase G's prod-profile half + the deferred "dist-only publish" item, landed together so
"deployable" is CI-enforced, not aspirational.

- [x] **Production images** — multi-stage `Dockerfile.prod` (wheels-only runtime, non-root,
  no `--reload`, healthcheck) + a `vite build` → non-root nginx frontend image (SPA
  fallback, immutable-asset caching, same-origin `/api` proxy), for the example app AND
  the copier template — ADR 0062.
- [x] **`docker-compose.prod.yml`** — `db → migrate → api + web`, `ENVIRONMENT=production`
  (fail-fast guardrails armed), `:?`-required secrets (no dev fallback), **no seed
  service** (bootstrap via `terp user create`), restart policies — ADR 0062.
- [x] **Two-layer guard** — `tests/architecture/test_prod_profile.py` (structure tests,
  example↔template parity) + `.github/workflows/prod-smoke.yml` (build + boot the prod
  profile in CI: readiness, admin bootstrap, login through nginx, authenticated `/me`,
  `terp seed` refuses production) — ADR 0062.
- [x] **Deployment guide** — `docs/DEPLOYMENT.md` (single-host Compose is the reference
  target; k8s deferred on evidence) — ADR 0062.
- [x] **Lockstep release** — every distribution at one version (`0.1.0`), enforced by
  `tests/architecture/test_release_versions.py`; `CHANGELOG.md`; npm packages flipped
  publishable — ADR 0063.
- [x] **`release.yml`** — on tag `v*`: verify (tag↔version + full gate) → PyPI (trusted
  publishing) + npm (`--provenance`) + GHCR prod images — ADR 0063.
- [x] **Template acceptance CI** — render the copier template, stage local wheels
  (`UV_FIND_LINKS`) + packed npm tarballs, run the generated repo's own gate and frontend
  build **outside the workspace**; its first run caught and fixed a real template bug
  (the scaffolded module shipped no migration) — ADR 0063.

### Data-layer scale decisions — 2026-07-04 (ADR 0064 / ADR 0065)

The two data-layer items the direction & completeness review required to become
conscious decisions, closed together.

- [x] **Keyset (cursor) pagination + opt-in total (review M5)** — `CursorPage[T]` +
  `CursorPaginationDep` (`cursor` / `limit` / `include_total`, same hard caps) and
  `BaseService.list_by_cursor` walking the stable `(created_at, id)` keyset on the
  same non-droppable `base_query()` scope; no `OFFSET` scan, `COUNT(*)` only when
  asked, opaque tamper-checked cursor (a garbled value → typed 400). Purely
  additive: offset `Page[T]` stays the default and every existing endpoint /
  contract is unchanged — ADR 0064.
- [x] **The data layer stays sync (documented)** — one enforced session path (write
  guard, commit-owning chokepoint, row-scope backstop) beats a duplicated async
  control set; the ceiling is pool tuning (ADR 0024) + horizontal workers, slow work
  belongs on the jobs seam, and the revisit trigger is written down — ADR 0065.

### Production-readiness gaps (2026-06-24 direction & completeness review)

Surfaced by the [direction & completeness review](reviews/2026-06-24-direction-and-completeness-review.md)
(production-readiness for a complex, large app); recorded so the roadmap stays
complete. Suggested next sequence (object-level authz now done, ADR 0029):
**jobs/outbox/OTel**.

- [x] **Health / readiness / liveness endpoints** — `create_app` mounts public
  `/health/live` (liveness) + `/health/ready` (DB `SELECT 1`, 200/503) — **shipped (ADR 0024)**.
- [x] **Engine / connection-pool configuration** — `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` /
  `DB_POOL_TIMEOUT` / `DB_POOL_RECYCLE` / `DB_POOL_PRE_PING` on `Settings`, applied by the
  engine factory to a server DB (SQLite keeps its defaults); statement-timeout now
  shipped: `DB_STATEMENT_TIMEOUT_MS` (default 30s) is applied per pooled Postgres
  connection (`options=-c statement_timeout`), 0 disables it in dev/test only — the
  production guardrail refuses a missing timeout — **shipped (ADR 0024)**.
- [x] **Sync-vs-async DB decision (documented)** — the data layer is sync (`Session`
  per request in the threadpool); decide + document whether to stay sync (with pool
  tuning + limits) or offer an async-session path. **Decided: Terp stays sync
  (ADR 0065)** — one enforced session path (write guard / commit chokepoint /
  row-scope backstop) beats a duplicated async control set; the ceiling is governed
  by pool tuning (ADR 0024) + workers, and slow work belongs on the jobs seam.
- [x] **Object-level / ownership / row authorization seam** — the per-row complement
  to the per-permission gate (ADR 0016); keeps "may this caller edit *this* row" off
  the hand-rolled, scope-droppable path (relates to H2). **Shipped (ADR 0029):**
  `OwnedMixin` + the `terp.core.object_authz` registry + the `BaseService` chokepoint
  write gate + the `no_manual_ownership_checks` rule + the `journals` dogfood. Read
  visibility remains the scope-predicate seam (ADR 0017).
- [🟡] **Background jobs / scheduler** — async work, retries, scheduled tasks (emails,
  exports, webhooks); a capability + a worker entry point. **Phase 1 shipped (ADR 0043):**
  the core job seam — `terp.core.jobs` (typed `JobDefinition` / `JobCatalog` /
  `JobEnvelope` / `JobQueue` + the `InProcessJobQueue` default + fail-closed `enqueue`), the
  `job_runtime` context-binding worker (actor / tenant / request-id re-bind + system-actor
  fallback), `create_app(job_queue=, require_durable_jobs=)` + boot validation, the
  `jobs_reference_catalog` rule, and the `terp jobs run / list` + `terp inspect jobs` CLI.
  **Phase 2 shipped (ADR 0045):** the durable `terp-cap-outbox` (transactional `outbox_message`
  table + leased retrying / dead-lettering `OutboxWorker` + `terp jobs worker` + the
  `require_durable_jobs` boot guard). **Phase 3 shipped (ADR 0046):** the first engine adapter
  `terp-cap-jobs-celery` (`CeleryJobQueue` + `register_terp_worker`, durable-marked, `RetryPolicy`
  → Celery retry, in-process → Celery swap with zero domain change) + the
  `no_adhoc_background_runtime` rule keeping engines out of app code.
  **Scheduler seam shipped (ADR 0047):** the typed `terp.core.scheduling` port
  (`ScheduleDefinition` / `ScheduleCatalog` / `Scheduler` ABC / `trigger_schedule`,
  boot-validated against the `JobCatalog`); a declared schedule is fired by a scheduler
  process (ADR 0227). **Scheduler adapters shipped (ADR 0048):** `terp-cap-scheduler-apscheduler` (in-process)
  + `terp-cap-scheduler-celery-beat` (a `beat_schedule` of tick tasks; retired by ADR 0280), both firing schedules
  through `trigger_schedule`. **Scheduler CLI shipped (ADR 0049):** `terp jobs scheduler` runs the
  in-process scheduler daemon (sibling to `terp jobs run` / `worker`). Deferred to later ADRs: the
  `terp-cap-sync` consumer capability, the workflow-engine port, and the Azure SB / Redis adapters.
- [x] **Caching seam** — an opt-in cache (e.g. Redis) for hot reads. **Kernel seam
  shipped:** `terp.core.cache` (`CacheStore` port + per-process `InMemoryCacheStore`
  default + `get_cache()` accessor) and `create_app(cache_store=,
  require_shared_cache_store=)` — the boot guard fails closed on an unmarked
  per-instance store when a deployment promises a shared cache
  (`mark_shared_cache_store`), mirroring the throttle-store quadruple (ADR 0036).
  **Redis adapter shipped (ADR 0078):** `terp-cap-redis` provides `RedisCacheStore`.
- [x] **Idempotency keys** for unsafe methods (safe client retries at scale) —
  **shipped (ADR 0077):** an `Idempotency-Key`-carrying unsafe request executes
  once and its response is stored + replayed to a retry of the same key
  (`Idempotency-Replayed: true`); the key is credential-scoped (hashed), a reused
  key for a different request is a typed 422, a concurrent duplicate a typed 409,
  and a claim-time store error fails closed (typed 503 — never a silent double
  execution). The pluggable `IdempotencyStore` port ships the bounded per-process
  default; `create_app(idempotency_store=…, require_shared_idempotency_store=…)`
  is the multi-instance quadruple's boot guard, mirroring the throttle/cache
  stores (ADR 0036). **Redis adapter shipped (ADR 0078):** `terp-cap-redis` provides
  `RedisIdempotencyStore`. Requests without the header are untouched.
- [x] **Keyset / cursor pagination + optional total** — avoid the mandatory exact
  `COUNT(*)` per list on large tables (review M5). **Shipped (ADR 0064):**
  `CursorPage[T]` + `CursorPaginationDep` (opaque, tamper-checked cursor; the
  `COUNT` is opt-in via `include_total`) and `BaseService.list_by_cursor` walking
  the `(created_at, id)` keyset on the same non-droppable `base_query()` row scope;
  offset `Page[T]` stays the default and every existing contract is unchanged.
- [x] **Outbound webhooks / notifications** capability — `terp-cap-webhooks`
  (ADR 0051): signed (HMAC-SHA256), SSRF-guarded, owner-scoped outbound webhooks on
  the jobs/outbox seam; an `@subscribe` trigger enqueues a durable delivery atomically
  with the business write, the outbox worker POSTs it off-request with retry /
  dead-letter, and the signing secret never leaves the API boundary.
- [x] **Distributed rate limit + shared lockout store** — the rate limiter and the
  per-account login throttle keep state behind a pluggable `ThrottleStore` (default
  in-memory; a multi-instance deploy plugs one shared backend), fail-closed, default
  unchanged — **shipped (ADR 0036)**. **Redis adapter shipped (ADR 0078):**
  `terp-cap-redis` provides `RedisThrottleStore`. The last-admin guard's multi-instance shared
  lock (review L3) is closed at the database: `_active_admin_count` selects the active
  admin rows `FOR UPDATE` inside the same transaction as the demotion / deactivation
  write, so concurrent instances serialise on the row locks (pinned by a build-time
  test); the per-process `RLock` remains only as the SQLite dev/test belt, where
  `FOR UPDATE` is a no-op.

### Code-quality audit (2026-06-24)

A code-quality / tech-debt pass (distinct from the feature-completeness review).
**Verdict: the codebase is clean and consistent — no big refactor needed.** No
`TODO`/`FIXME`/`HACK` in source; `# type: ignore` is confined to justified SQLModel
limitations and test spies; packages share a uniform shape and the rules harness was
already split into a cohesive `rules/` package.

- [x] **PEP 561 `py.typed` markers** added to the 5 packages that shipped types without
  one (`arch`, `cli`, `access`, `audit`, `eventbus`), so a consumer's type-checker sees
  the typed surface; `tests/guardrails/test_packages_ship_py_typed.py` prevents regression.
- [x] **Retired the vestigial `Policy.read_role` / `write_role` projection** + the
  `_legacy_role` helper (ADR 0018) — zero production readers.
- [ ] **Test over-fitting to the line-coverage gate** — some lines are reached via
  synthetic spies (`_SpySession`, `SimpleNamespace`, `object()` casts) rather than real
  behavior (adversarial review §4 Q5); prefer real fixtures as suites grow.
- [ ] **CLI render helpers tested via private import** (`_render_text` / `_render_mermaid`
  with `# type: ignore[attr-defined]`) — low priority, acceptable internal-seam testing.
- *(already tracked)* framework-only coverage at 95.5% (caps / actor binder / middleware
  exercised only by the example app); branch coverage 99% (3 documented defensive partials).

### Agent onboarding & discoverability (2026-06-25) — ADR 0019

How an agentic coder in a *consumer* repo learns correct Terp usage **without reading
the installed package**. Layered, generated-where-possible, parity-tested; channels
ranked by agent-reliability (design §9/§10, [ADR 0019](../decisions/0019-agent-onboarding-and-discoverability.md)):

- [x] **`terp guide [topic]`** — a deterministic, in-terminal authoring guide (overview
  + the golden rules the gate enforces + per-topic recipes: `module` / `service` /
  `policy` / `tenancy` / `events` / `capability` / `migrations`). The agent runs it; no third-party
  reading needed.
- [x] **Consumer `AGENTS.md`** (`template/AGENTS.md`) — the always-read bootstrap
  pointer: the golden rules + "run `terp guide` / `uv run pytest`". Terse and DRY (it
  points at `terp guide` for detail).
- [x] **The gate as tutor** — `terp.arch` rules fail closed with fixable messages
  (already shipped); the highest-leverage "doc".
- [x] **`terp api-docs`** — generates `platform-api.md` + `terp_core.pyi` from the live
  `terp.core` surface (generated, not hand-written, so it cannot drift) — ADR 0039.
- [x] **`terp new module <name>`** — scaffolds the canonical five slots; the output
  passes every arch rule but the first migration (`terp migrate make`) — ADR 0039.
- [x] **Copier template** — runnable repo skeleton (`create_app` + base-profile control
  plane + example module) + CI + the generated `AGENTS.md` — ADR 0039.
- [x] **Vendored read-only `vendor/terp-core/`** + `test_vendored_core_unmodified`
  (§10) — monorepo-level visibility without editability — shipped (ADR 0034).
- [x] **"Docs can't lie" parity test (shipped, ADR 0030)** — every "enforced by `test_X`" claim in the guide
  / `AGENTS.md` maps to a real rule/test, so the instructions can't rot.
- [ ] *(optional)* a packaged **skill / MCP server** for native agent environments.

Forcing function: writing the guide surfaces ergonomic smells — the repeated CRUD
boilerplate points at `build_crud_router`, the "don't return the table model" warning
points at H3 — so each becomes a tracked roadmap item.

---

## Recently recorded

- [x] The `terp-arch` harness + `ModuleSpec.requires` boot validation are recorded
  as [ADR Decision 9](../decisions/0001-terp-namespace-and-kernel-scope.md).
- [x] The governed escape-hatch opt-out (justified `# arch-allow-*` suppression +
  budget ratchet) is recorded as
  [ADR Decision 10](../decisions/0001-terp-namespace-and-kernel-scope.md).
- [x] The HTTP `TenantMiddleware` + JWT `tenant` claim (auth issues it, tenancy
  binds it per request) are recorded as
  [ADR Decision 11](../decisions/0001-terp-namespace-and-kernel-scope.md).
- [x] The `access` capability (RBAC permission grants + `require_permission`) and
  the `create_app` principal-seam override are recorded as
  [ADR Decision 12](../decisions/0001-terp-namespace-and-kernel-scope.md).
- [x] The control-plane security registry (`SecurityConfig`), the middleware stack
  + structured logging installed by `create_app`, the extended production
  fail-fast, and the `no_adhoc_middleware` / `no_adhoc_logging_config` rules are
  recorded as
  [ADR 0005](../decisions/0005-security-middleware-and-structured-logging.md).
- [x] The Tier A/B/C opinionation policy (the "quadruple" rule), the cross-cutting
  controls roadmap, the model/route authoring stance (Levels 0–2), and the Phase C
  hardening are recorded as
  [ADR 0006](../decisions/0006-cross-cutting-controls-and-opinionation-policy.md).
- [x] The audit auto-emit control — the `AuditPolicy` registry, fail-closed
  auto-emit from the single `BaseService` chokepoint, the core seam +
  `terp-cap-audit` durable sink (layering), and the `mutations_emit_audit` rule —
  is recorded as
  [ADR 0007](../decisions/0007-audit-auto-emit-and-the-audit-seam.md).
- [x] The event bus — the typed `EventCatalog` registry, the fail-closed `emit`
  (accepts only catalog events), the core seam + in-process `terp-cap-eventbus`
  dispatcher (layering, durable outbox deferred), the typed `ModuleSpec.emits` /
  `subscribes`, and the `events_reference_catalog` rule — is recorded as
  [ADR 0008](../decisions/0008-event-bus-catalog-and-typed-emit.md).
- [x] The **authoring model & opinionation boundary** — declarative-by-default,
  constrained-imperative-by-exception, zero implicit magic in modules, every
  deviation ledgered (Target A anti-drift pursued to the extreme; Target B no-code
  rejected) — is recorded as
  [ADR 0009](../decisions/0009-authoring-model-and-opinionation-boundary.md). Its first
  slice (the declarative `LifecycleEventMap`, replacing `notes`' `super()` /
  `_after_write` emit) has shipped; soft-delete (ADR 0010) and actor-stamping (ADR
  0012) followed as auto-honored model traits, leaving `build_crud_router` next.
- [x] **Soft-delete as an auto-honored model trait** — declaring `SoftDeleteMixin`
  makes `BaseService.base_query` exclude deleted rows and `delete` soft-delete
  automatically (no service code; `tasks` collapsed to a declaration + one business
  filter), policed by the two-layer `no_manual_scope_filtering` rule — is recorded as
  [ADR 0010](../decisions/0010-soft-delete-trait-and-no-manual-scope-filtering.md), with
  a mixin survey (OCC/timestamps already always-on; **actor-stamping** shipped as
  ADR 0012; address = value-object only; tenancy converges later).
- [x] The **model traits vs. control-plane policy boundary** — traits on the model
  declare the *which* (soft-delete / tenant / actor-stamp per table), future
  database policies configure the app-wide *how* (retention, purge, naming,
  migrations, tenant binding), and central table allow/deny lists are rejected — is
  recorded as
  [ADR 0011](../decisions/0011-model-traits-vs-control-plane-policy.md).
- [x] **Actor-stamping as an auto-honored model trait** — declaring
  `ActorStampedMixin` makes `BaseService._save` fill FK-less `created_by_id` (on
  insert) and `modified_by_id` (on every save, so a soft-delete records *who*
  deleted) from the request actor (`audit_actor_ctx`), with zero module code,
  policed by the two-layer `no_manual_actor_stamping` rule; `notes` + `tasks`
  dogfood it (tasks shows the soft-delete + actor-stamp composition) — is recorded
  as [ADR 0012](../decisions/0012-actor-stamping-trait.md).
- [x] The **`users` capability + the identity/users boundary** — `identity` becomes
  a library store (drops its router/entry point) and `terp-cap-users` owns the
  admin surface at `/api/v1/users` (provision / edit / deactivate / reactivate /
  reset-password, admin-only, audited, deactivate-over-delete) over the shared
  `User` table — is recorded as
  [ADR 0013](../decisions/0013-users-capability-and-identity-boundary.md). A review
  tightened it: `IdentityService` is now auth-only (no mutation side-door), and
  `BaseService._save` maps a commit-time `IntegrityError` to a typed
  `ConflictError` (uniform 409, not a leaked 500) framework-wide.

---

## Frontend design system — the eight-phase build order

A track of its own, numbered separately from §13's phases, and recorded here because this file
is where "what's built / what's left" is supposed to be legible. The authoritative narrative is
[`CHANGELOG.md`](../../CHANGELOG.md) release by release; the authoritative rationale is
ADRs [0093](../decisions/0093-semantic-token-layer-and-named-themes.md),
[0094](../decisions/0094-attribute-keyed-styling.md),
[0097](../decisions/0097-shell-parameters-and-ordered-navigation.md),
[0098](../decisions/0098-archetypes-measures-and-the-density-island.md),
[0099](../decisions/0099-the-component-gap-and-what-is-not-in-it.md),
[0100](../decisions/0100-the-layout-declaration-is-one-document.md) and
[0101](../decisions/0101-a-development-only-channel-into-a-running-app.md).

The one ordering constraint worth keeping: **the safety net came before the styling engine.**
Phase 3 rewrote every component's base styles, and without phases 1–2 that would have moved
every pixel in every consuming app with nothing watching.

| # | Phase | Status | Where it landed |
|---|---|---|---|
| 0 | Make scaffolding drift visible | ✅ | `terp upgrade --check` reports the template ref beside the platform version (`cli/version.py`, `render_upgrade_check`). Not a gate — scaffolding legitimately lags a release. One item open: run the upgrade on a lagging consumer and confirm the now-unnecessary layout workarounds come out. |
| 1 | Build the safety net | ✅ | `apps/workbench` + four browser lanes; contrast, theme-completeness and marker-inventory gates. 0.7.0. |
| 2 | The semantic token layer | ✅ | Semantic namespaces, the published `tokens.manifest.json`, five registered themes, and both contrast ratchets emptied. ADR 0093, 0.7.0. |
| 3 | Attribute-keyed styling and variants | ✅ | Every base style moved into `TERP_STYLES_CSS` behind `data-terp` / `data-variant`, ordered `@layer terp.reset, terp.base, terp.state, terp.motion`. `!important` went 35 → **0**, pinned as exact equality in `styles.test.ts`, which is what makes an app's own unlayered stylesheet able to beat any rule in the sheet (since ADR 0225 that is one under the `no-style-imports` marker; `theme.css` holds tokens). ADR 0094, 0.8.0 + 0.9.0. |
| 4 | Layout, archetypes and the shell | ✅ | The layout vocabulary (`Grid`, responsive `Stack`, `Divider`, prose primitives), three page archetypes, published shell geometry and the content measure, the density island, skip-to-content, the brand seam, and the ordered navigation model. ADR 0097 + 0098, 0.10.0. |
| 5 | The component gap | ✅ | Field-level 422s, app-locale formatting, declared column widths as steps, `Avatar`, the password reveal — and thirteen candidate components refused with the evidence that decided each. ADR 0099, 0.10.0. |
| 6 | The Studio's styling editor, built from the token manifest | 🚧 | Lands in **terp-studio**, not here. What this repo owes it is already published: the manifest carries every token's category, per-theme values and themeable flag, plus the pairings the contrast gate enforces (ADR 0093 §4). |
| 7 | Layout editable in the Studio | ⬜ | Lands in **terp-studio**. Unblocked by phase 3 (attribute-keyed styling), phase 4 (archetypes, density and nav placement as props rather than frozen constants) and, in 0.10.0, the two seams a file-editing tool actually needs: the layout declaration as the one document holding the shell's shape (ADR 0100) and the development-only channel that lets a tool ask a running app about its own structure instead of asking the operator to describe it (ADR 0101). |
| 8 | Presentation and page composition | 🚧 | Decided in ADR 0169; tracked in [presentation-and-composition-design.md](drafts/presentation-and-composition-design.md). A presentation vocabulary keyed on the shape of the data, a surface ladder with a midpoint between canvas and surface, `Grid` track templates, a `summary` band, one headline per page, and charts under ADR 0158's contract. Shipped in 0.31.0 with ADR 0170's contrast pass; ADR 0171's admin dashboard shipped in 0.32.0, and the draft's "Open after phase 6" and "Found along the way" lists hold the rest. |

**Releases:** phases 0–2 shipped as **0.7.0**, phase 3 across **0.8.0** and **0.9.0**. Phases 4
and 5 shipped together as **0.10.0**, held back until the whole build order was finished so
that consumers cross the whole styling change in one upgrade.
