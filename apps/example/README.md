# `apps/example/` — neutral example app

A company‑agnostic application that consumes the **packaged** `terp.core` and the
opt‑in capabilities. It is the platform's dogfood: every framework guarantee is
exercised end‑to‑end here, and the `terp.arch` harness runs against it clean.

## Layout

- `app/main.py` — the composition root. `create_app(...)` mounts the modules
  behind the deny‑by‑default guard and wires the discovered capabilities
  (auth, audit, events, permissions).
- `app/auth.py` — login wiring; the `auth` capability's `authenticate` callback
  is backed by the `identity` store.
- `app/modules/notes/`, `app/modules/tasks/`, `app/modules/journals/`, and
  `app/modules/projects/` — four neutral secure‑CRUD
  modules in the canonical `models` / `schemas` / `service` / `router` /
  `module` shape. Between them they exercise `BaseTable` + optimistic
  concurrency, `BaseSchema` / `BaseUpdateSchema`, mandatory pagination, the
  uniform error envelope, soft delete, actor stamping, audit auto‑emit, and a
  typed domain event.
- `app/modules/quotes/` — tenant-scoped quotes with a declared status flow, discount ceiling,
  draft-only archive and derived margin.
- `control_plane/` — the single authority surface: the permission model, the
  security config, the audit policy, and the typed event catalog, declared once
  instead of scattered through the modules.

Each file in `control_plane/modules/` groups one module's operations, permissions,
events, jobs and schedules. The app registers the files explicitly in
`control_plane/app_modules.py`. For example, both the notes service and its
subscribers import `NOTE_CREATED` from `control_plane.modules.notes`. The app
still owns the catalog and checks each typed reference when it starts.

## What goes with a module

From the repository root, try these read-only commands.

```bash
uv run terp inspect module notes --app-root apps/example
uv run terp inspect cut notes,tasks --app-root apps/example
```

The first lists the table `note`, its migration history, the flat test file and
the declarations in the shared catalogs. The second follows `notes.note.created`
to two places. The handler in `tasks` stays inside the cut. The handler in
[`app/webhooks.py`](app/webhooks.py) crosses it, as does the dependency on `access`.
Add `--json` to either command for structured output. Each edge has a kind, name
and two ends, `from` and `to`. Each end gives its module (null outside modules)
and source. A cut groups edges into `crossing` and `inside`.

## Worked example — sales quotes

Create a draft by sending this body to `POST /api/v1/quotes/` as an editor in a tenant.

```json
{"discount_pct": "25.00", "revenue": "100.00", "material_cost": "37.40", "labour_cost": "22.50"}
```

The response includes the quote ID, its version, `status: "draft"` and `margin: "40.10"`.
For a partial edit, `PATCH /api/v1/quotes/{id}` with the last returned `version` and the
inputs you want to change. The service calculates margin on each change to its inputs.

| Rule | Examples |
| --- | --- |
| Discount ceiling | 25.00% passes. 25.01% fails. A historical 30% quote allows a note edit or a correction to 25%. A change to 29% fails. |
| Margin | Changing just material cost to 40.10 leaves revenue at 100.00 and labour at 22.50. The new margin is 37.40. |
| Status | Draft → approved and approved → draft need `quotes.approve`. Approved → ordered needs `quotes.place`. Draft → ordered returns 409. A permitted move without its grant returns 403. |
| Archive | `DELETE` archives a draft. Approved and ordered quotes stay visible and keep their version when archiving is refused. |

The [model](app/modules/quotes/models.py) binds all four rules. From the repository root,
inspect the declarations, compare them with the [committed record](rules-surface.json),
and run the [request and persistence examples](tests/test_quotes_rules.py).

```bash
uv run terp guide business-rules
uv run terp inspect schema --app-root apps/example
uv run terp verify --root apps/example --only rule-examples
uv run terp verify --root apps/example --profile full --only rules-surface --only rules-approvals
uv run pytest apps/example/tests/test_quotes_rules.py
```

The [19 worked cases](rules-examples.json) supply the requests, grants and expected
outcomes for the API tests. Inspection shows each as proposed
until an owner confirms its exact revision. The quick check asks for the discount
boundary and historical edit cases. For status it asks for acceptance of all three
declared moves, denial without each required grant, and a conflict from both
draft and approved. Approving a live quote keeps its archive time null. On archive,
the service supplies a timestamp, so the status decides the outcome. A draft can be
archived. Approved and ordered quotes get a validation refusal and stay visible
with the same version. The verify report lists the decisive examples for each
side of the status comparison under `text_comparisons`.
The two margin examples record 40.10 on creation and 37.40 after editing one cost.
The quick check compares these expected amounts with the declaration. The API tests
check both the response and the committed margin. Rule acceptance and example
confirmation have separate records in the approvals file.

The tests use SQLite and also run on PostgreSQL when `TERP_TEST_POSTGRES_URL` points at
a disposable server. To check existing quotes, point `TERP_MIGRATION_DATABASE_URL` at
the migrated example database and run `uv run terp rules check-data --app-root apps/example`.
The command reports stored rows that disagree with each rule. Owner acceptance of the
four recorded revisions is a separate release decision.

## Run the workbench

Run it the "right way" — a Postgres-backed stack that seeds a usable admin and live-reloads:

```bash
docker compose -f apps/example/docker-compose.yml watch
```

That brings up Postgres, runs the migrations, seeds `admin@acme.test` (password
`correct horse battery staple`) plus demo notes / tasks / journal / projects, then serves the
API on host port `22100` and the frontend on `21100`, the fallbacks in its compose file. Open
the frontend and log in. If either port is busy, `terp ports assign` claims this checkout a free
pair and publishes it as `API_PORT` / `WEB_PORT` in `.env`, which compose reads.

Prefer local processes? `terp dev` runs uvicorn + Vite together (SQLite), on the pair claimed
for this checkout (`terp ports show`), claiming one on first run; bootstrap a first admin with
`terp user create admin@acme.test --role admin` and seed with `terp seed`.

## Run it

```bash
uv run pytest apps/example/tests     # or the repo‑wide `uv run pytest`
```

With the workbench running, the app's own browser flows (its notes / tasks / projects / journals
modules) run with Playwright — composing the app-agnostic helpers from `@terpjs/conformance`
(login, seeded role credentials) with this app's seed expectations in `frontend/e2e/`:

```bash
npm run -w @terpjs-example/frontend test:e2e     # base-profile flows: npm run -w @terpjs/conformance test
```

The frontend escape‑hatch budget is empty (`frontend/escape-hatch-budget.json`
→ `{}`); the backend budget (`escape-hatch-budget.json`) carries exactly one
governed opt‑out (`arch-allow-no-manual-ownership-checks: 1`), so the app
passes the architecture harness clean.
