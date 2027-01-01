# AGENTS.md — Terp

Instructions for **all** AI coding agents (Copilot, Claude, Cursor, Codex, …)
working in this repository. Read this before any non‑trivial change.

## These repositories are public

`terp-framework` and `terp-spec` are public on GitHub, and every backend
distribution, frontend package and the contracts package (`packages/spec/`, which came
here from `terp-spec`, ADR 0235) publishes to PyPI and npm.

**Never name a downstream application, its owner, or its client in anything that
lands here.** Not in code, comments, identifiers, tests, docs, ADRs, the
CHANGELOG, a commit subject or body, or a PR title or description. The apps built
on Terp belong to someone, and their names are not ours to publish.

Write the *friction* and the *evidence*, never the reporter:

- Wrong: "the connector app's own `ACME_API_BASE_URL: http://api:8000`"
- Right: "the shape apps reach for most: a plain `SOME_API_BASE_URL` written
  straight into the compose block"
- Wrong: "reported while building Acme Portal"
- Right: "friction reported from building two modules on Terp"

The evidence is what travels, and it travels just as well anonymous. A neutral
sentence is never weaker — it is usually clearer, because it describes the
mistake instead of the person.

**When this actually happens.** Almost never from an outside contributor: they
have no application of ours to name. It happens when one person — or one agent
session — has a Terp repository and an application built on Terp open at the same
time, and a detail crosses over because it was on screen: a real variable name, a
real container, a real incident, quoted rather than invented. That is the moment
the rule exists for. If you are working both sides, write the example; do not
copy it.

**Get it right the first time; a later scrub is incomplete by construction.**
Git history keeps the original text, the commit list shows the original subject,
and a name that reaches a published package cannot be edited out of it at all —
only the whole release can be withdrawn. This has already happened once and been
cleaned up twice; both regressions came from prose written by an agent that had
never been told.

Four places it actually gets in, so check them before you commit:

1. **Release notes** (`changelog.d/`) — the narrative intro that explains who hit the problem.
2. **ADR Context sections** — the same, one paragraph longer.
3. **Commit subjects and bodies** — no file scan will ever catch these.
4. **Test docstrings** — where a real-world example gets quoted verbatim.

If you need a concrete example to make a point, invent a neutral one
(`SOME_API_BASE_URL`, "an app whose worker speaks to a legacy database"). If you
cannot make the point without naming someone, the point is not yet general
enough to belong in a platform repository.

## What Terp is

Terp is a secure‑by‑default, agent‑friendly application platform: a maintained
core (`terp.core`) + opt‑in capabilities (`terp.capabilities.*`) + client
modules. Source of truth:
[AGENTIC_PLATFORM_DESIGN.md](AGENTIC_PLATFORM_DESIGN.md); decisions in
[docs/decisions/](docs/decisions/).

## Enforced invariants

Enforced by fail‑closed runtime controls **and** build‑time tests — never weaken
a guard to make a change pass:

| Vector | Guard |
|---|---|
| `terp.core` layer‑0 boundary (imports nothing above itself) | [tests/architecture/test_core_boundary.py](tests/architecture/test_core_boundary.py) |
| Placeholder namespace regressions | [tests/guardrails/test_no_placeholder_namespace.py](tests/guardrails/test_no_placeholder_namespace.py) |

## Conventions

1. **Namespace `terp.*`** (never `platform.*`, never `agentic_platform.*`).
   Modules import only the `terp.core` public surface + their declared
   capabilities — never `terp.core._internal`, never a sibling module.
2. **Use the base classes** — `BaseTable`, `BaseSchema` / `BaseUpdateSchema`,
   `BaseService`. Don't redeclare `id` / `created_at` / `updated_at` / `version`.
   For row invariants, calculated columns, status moves and fields that a status locks, read
   `uv run terp guide business-rules` before writing a service branch. Run `uv run terp verify --only rule-bounds` after
   changing decimal limits. Compare the live declaration with the pin for owner review.
   Only the business owner records acceptance or retirement of a rule revision.
3. **Secure by default** — declare a `ModuleSpec` with a `Policy`; the framework
   mounts routers behind a deny‑by‑default guard. Raise typed `AppError`s (uniform
   envelope): `raise HTTPException` is refused (`errors_use_the_typed_envelope`),
   and so is a message built from a caught exception
   (`no_exception_text_in_responses`) - chain the cause with `from exc`, and put
   the exception's own text in `log_context=`, which is never serialised to the
   client. List endpoints paginate (`Page[T]`). Every `str` field caps length.
4. **Two‑layer enforcement where runtime can enforce** — a rule whose invariant
   the running system can observe pairs its build‑time check with a fail‑closed
   *runtime* control, and the test is never the only control for it. Which rules
   that is, is not folklore: every rule catalog entry carries a machine‑checked
   `runtime.applicability` classification (`required` / `not-applicable` /
   `deferred`, ADR 0084) — a source‑form rule is build‑time‑only by recorded
   decision, with its rationale in the catalog.
5. **Own per-row writes with a trait** — never hand-roll an `owner_id` check; compose
   `OwnedMixin` for per-row write authorization (the `no_manual_ownership_checks` rule
   enforces it); who reads those rows is the table's `RowAccess` (item 11). Detail:
   `terp guide ownership`.
6. **Lease work, never hand-roll custody** — a table must not declare its own
   `locked_by` / `locked_until` / `heartbeat_at` pair (the `no_manual_lease_columns`
   rule refuses it). Take a lease on `LeaseResource.for_row(row)` — or on a
   `(kind, key)` mutex for something that is not a row — and register a reaper for
   its kind, so an expiry actually puts the abandoned row back instead of needing a
   hand-written `UPDATE`. The hand-rolled version has no epoch **fence** to check a
   paused worker against. That fence protects the lease, not your rows, and a heartbeat
   does not protect the last save: call `renew_lease` in the `write_transaction` that
   saves, and raise `LeaseLostError` when it returns `None`. A job whose handler takes the
   lease itself and saves on `ctx.session` is safe without that. Wire
   `create_app(lease_store=DatabaseLeaseStore())`: this seam has **no** in-process
   default on purpose. Detail: `terp guide leases`.

7. **Declare what a delete of a reference's target does** — never a bare
   `Field(foreign_key=...)`. A foreign key has a referential action whether or not
   anyone chose one, and the one you get by not choosing (`NO ACTION`) is
   indistinguishable in the source from the one you chose. Declare it with
   `Ref("invoice.id", on_delete=OnDelete.CASCADE)`, whose `on_delete` is a required
   keyword (the `references_declare_delete_behaviour` rule refuses the undeclared
   form). Terp does **not** prefer an action — `CASCADE` for a part of its parent,
   `RESTRICT` for something the parent must not vanish underneath, `SET NULL` for a
   pointer allowed to go slack — only that one is named; `OnDelete.NO_ACTION` is a
   full answer and emits no clause, so declaring it costs no migration — though it
   does **not** mean the database stands aside: an option-less foreign key still
   refuses a delete that would orphan a row, so a hard-deletable parent needs its
   children cleared first. One trap the rule also refuses: `CASCADE` / `SET NULL`
   against a `SoftDeleteMixin` target can never fire, because that row is stamped
   rather than deleted — declare `RESTRICT` or `NO_ACTION` and cascade the stamp
   from the owning service. Detail:
   `terp guide references`.

8. **Declare personal data** — a field that holds a person's data (an email address,
   a phone number, a date of birth, a name) is declared with `Personal(...)` instead
   of `Field(...)`, on the table and on every schema that redeclares it. The log, the
   audit trail and events withhold its value; nothing else can tell it from any other
   string. The `personal_fields_are_declared` rule refuses a field named like personal
   data that is not declared, and one that only looks personal (an organisation's
   support address) says why with its opt-out marker. Detail: `terp guide personal-data`.

9. **Mount the same modules in every environment** — never add a module to the list
   `create_app` takes under a condition (an `if` on a setting, a module that is `None`
   somewhere, a filtered list). The access check records the routes of the app it
   composes, wherever it runs, so a module mounted only where a setting is present is
   served in one environment and unseen in another. Mount it always and let its routes
   refuse while it is not configured: `build_oidc_module(providers, resolver,
   allow_no_provider=True)` answers `sso_not_configured` with an empty provider list. The
   `module_list_is_unconditional` rule refuses the conditional form. Detail:
   `terp guide capability`.

10. **Call the framework, never replace its functions** — no assignment to an attribute of
    something imported from `terp`, `fastapi` or `starlette`, no `setattr` on it, no module
    swapped in `sys.modules`, no `mock.patch` of it outside a test. A check that runs the
    framework's code, such as the comparison an app makes with its `authz-surface.json`
    before it serves (ADR 0212), is only running the code that shipped while nothing has
    replaced it. Use the seam the framework gives: a `create_app` parameter, a `ModuleSpec`,
    a registered predicate. The `no_framework_patching` rule refuses the replacement.
    Detail: `terp guide capability`.

11. **Every table says who sees and changes its rows** — declare
    `row_access: ClassVar[RowAccess]` on the table class itself. Choose one of
    `RowAccess.owner()` (only the owner; `seen_by=Roles.ADMIN` lets a role read every
    row), `RowAccess.owner_writes(reason="...")` (everyone the policy admits reads, only
    the owner changes) or `RowAccess.shared(reason="...")` (no row has an owner). The
    owner forms need `OwnedMixin` and `shared` refuses it; a wider form's reason is a
    sentence in a string literal, the one a reviewer reads. The
    `tables_declare_row_access` rule refuses the undeclared form and takes no opt-out
    marker, and `create_app` refuses to start while a table a mounted module's declared
    service binds has not declared. Detail: `terp guide ownership`.

## Record changes

- Use `WriteSessionDep` for routes that return a DTO after a write. FastAPI finishes
  serialization before commit. Use `service.create_many(session, items)` for independent
  inserts and `write_transaction(session)` for a mix of writes. Keep nested writes, durable
  audit and outbox records on that session.
  Generated CRUD does this already. A live authorization check must read the store.
- Include a service for every table a module owns in `ModuleSpec.services`, including
  internal writes. Check the resulting rows with `uv run terp inspect access --app app.main:build` before review.
  It warns of a table that the module may not list, such as one without owners that a background job reaches.
- A completed idempotency key refuses replay by default. Use `idempotent_replay`
  only with a read-only dependency that authorizes disclosure of the original
  response under current access. See `uv run terp guide idempotency`.
- Use `RowAccess.related` for direct assignees, membership, participants or inherited
  parent visibility. Specify read, write and delete separately. A parent path inherits
  scoped row visibility only. Restrict changes to links and test hidden parents.
- Keep `assert_permission_matrix` in the generated route test. Supply independent
  expected statuses and real responses for every method and path, including child
  routes and custom actions. Test denials and check the database after refusals.
- Project `available_transitions` from the server for the normal update policy.
  Narrow hints for any extra action requirements. Always authorize the submitted move.
- Use `useVersionedEditor` for persisted drafts. Pin the version and scope by caller
  and tenant. After a conflict or interrupted save, reload and let the user choose.
  Use `useCreateDraft` for a new record. Give a `FormPage` its `unsaved` and `saving`, so that
  it asks before typed work is lost.
- Include the caller, tenant and relevant record or draft version in read dependencies
  when they can change. Set `clearOnReload: true` on a `useRecord` or `useResource`
  source when a stale result could mislead. Recheck actions on the server.

A framework improvement ships with its existing consumers, module generator,
agent instructions and executable examples in the same change. Extend
`tests/architecture/test_record_adoption.py` with the affected paths and exercise
the rendered starter. Preserve lower-level hooks for domains with stricter policies.

## Frontend conventions

Frontend UI composes the **`@terpjs/react-core` component surface** — the catalog lives
in [packages/frontend/react-core/README.md](packages/frontend/react-core/README.md)
(providers, page archetypes, data, feedback, form primitives). Key rules, enforced by
`@terpjs/eslint-boundaries`:

- **Token-styled primitives only** — never raw `<button>` / `<input>` / `<select>` /
  `<textarea>` / `<table>` / `<dialog>` / `<form>`; use `Button` / `Input` / `Select` /
  `Textarea` / `DataView` / `ConfirmDialog` / `Stack as="form"`.
- **Generated client only** — never raw `fetch`; use `useTerpClient()` + `unwrap`.
  `XMLHttpRequest` / `WebSocket` / `EventSource` / `navigator.sendBeacon` are refused
  on the same footing — one typed egress path.
- **Data collections render via `DataView`** (repository-driven; see
  [packages/frontend/react-core/src/dataview/README.md](packages/frontend/react-core/src/dataview/README.md)).
- **Design tokens, not inline colours**; user-facing text props are `UiText`. The accent is
  two tokens: `--color-brand-primary` is a filled surface carrying only
  `--color-brand-primary-contrast`, and `--color-fg-accent` is accent ink or a boundary on the
  app's own surfaces. One token cannot serve both and reach AA in a dark theme. Type and shape
  have roles as well (ADR 0223): the titles, controls and containers it names read
  `--font-family-heading` and `--font-weight-heading`, `--radius-control` and
  `--radius-container` rather than the scale step behind them, and `roles.test.ts` in
  react-core holds every reader, and everything still on a step, to exact lists.
- Start a module translation key with its directory name and a dot. To upgrade existing
  descriptors, preview `npx terp-migrate-locale-keys` in the frontend and review the plan
  before using `--apply`. Check dynamic lookups and rerun the boundary lint.
- **Localization is a checked contract** — app-authored `src/**` copy uses `{ id, message }`
  descriptors or `Trans`, every target entry lives in `frontend/i18n.json`, and adding a
  non-English locale includes a complete framework `TerpStrings` catalog. The lint and runtime
  controls fail closed on missing catalogs/messages, bare static UI copy, verbatim source copies
  without `allowIdentical`, and a half-translated shell. Never bypass these checks to finish a
  feature; add every target translation in the same change. A new `TerpStrings` key goes into
  `LOCALE_NL` and into react-core's `strings.manifest.json` in the same change: the lint holds
  an app's catalogs to that manifest, and `strings.manifest.test.ts` holds it equal to
  `DEFAULT_STRINGS`.
- **Five themes ship**, not two: `midday`, `twilight`, `evening`, `night` and `contrast`, plus
  `system` to follow the OS preference (its dark half is `night`). `light`, `dark` and `midnight`
  are the earlier names of midday, evening and night, still accepted where a theme is named. They are registered in
  [packages/frontend/contract/themes.json](packages/frontend/contract/themes.json) and
  published in the token manifest, so a tool or an agent can read the list rather than guess
  it. An app ships on one with `defaultTheme` — never by restyling to imitate it. Every theme
  is a complete colour set held to WCAG AA on every declared text pairing (`contrast` to AAA);
  geometry is declared once in `:root` and inherited.
- **No `style={}`, no class that is not a CSS Module's own, no global stylesheet in app
  source** — layout comes from the react-core primitives (`Stack`, `Grid`, `DetailList`, the
  page archetypes), or, for a layout a component owns, from a sibling CSS Module (ADR 0217): the
  component default-imports `./Board.module.css` and puts `className={styles.board}` on a native
  element. A framework control takes its props, never a class. The boundary lint reads the
  stylesheet and admits local class selectors named as script identifiers (`.taskCard`, never
  `.task-card`), `@media` / `@container` / `@supports` groups, layout and typography
  properties, and paint from the palette's roles only: ink (`--color-fg-default` / `-muted` /
  `-subtle`) for `color`, a surface (`--color-bg-canvas` / `-surface` / `-subtle`, the three the
  framework sets its own components on) for a background, a `--color-border-*` token for a
  border; every admitted ink over every admitted surface is a pair the palette declares and
  measures. A global selector, `@import`, `composes` and `!important` are refused. The binding is
  read only in a `className` on a native element (`className={active ? styles.active :
  styles.board}` for a state), never passed on through a spread, a call or a variable, and a class
  that sets inherited ink or type goes only on an element that holds the app's own text (words,
  expressions, `Trans` and native elements around them), never on one that holds a component,
  `children` or a spread. Only the exact `./Name.module.css` spelling is read, and a marker on
  that import never waives a finding inside the file; any other spelling (another directory, a
  query, another letter case) is refused as a path and is not read. A screen with a composition of its own uses the body of a
  plain `Page`. Every boundary rule covers all of `src/`, not only `src/modules/` (ADR 0175): a
  component beside the modules is held exactly like one inside. The bootstrap (`src/main.tsx`)
  is the one file that imports global stylesheets, and only the token pipeline's three:
  `@terpjs/contract/tokens.css`, `./house-style.css` and `./theme.css`, and the lint reads the
  last two as token sheets (ADR 0225): custom properties under `:root` or a palette's selector,
  `@font-face` on the app's own origin, `@media` and `@supports` groups of those, and nothing else. A rule no
  token can express goes in a stylesheet of the app's own under the `no-style-imports` marker.
  A stylesheet loaded through `import()` or `import.meta.glob` is refused like an imported one, and code outside the
  modules never imports from one (shared code is what modules depend on).
- **A layout of your own is checked where it breaks** — in a generated app, start from its
  design brief (`frontend/DESIGN.md`, which the template seeds; ADR 0224) and the standard
  component that serves each screen's task, and give an app-owned layout a specific job. Check
  the rendered screen at desktop and mobile widths and in every shipped theme, with the main action
  reachable by keyboard, and hold the task's inputs and buttons to
  `expectControlFitsHorizontally` from `@terpjs/conformance` at narrow widths: a page can fit
  while a container clips a control.
- **Nav and route visibility is declarative data, not a predicate** — `NavItem` and
  `ModuleRoute` take `role` and `permission`, ANDed and fail-closed, resolved by the adapter
  against what `/me` returns. A function on the manifest would not survive the boundary: it is
  stack-agnostic, serialisable, and a generator emits it.
- **The shell's geometry is tokens, not props** — `--shell-sidebar-width-expanded`,
  `--shell-sidebar-width-collapsed`, `--shell-header-height`, `--shell-content-max-width`,
  `--shell-brand-size` and `--shell-gutter`
  are published, so an app moves any of them from its own unlayered `theme.css` with no prop
  and no shell edit. `--shell-gutter` is the content column's inline gutter and the newest of
  them: the app header, `main`, the footer and the page band all read it, and one remap
  tightens it a step below the mobile breakpoint, so the things that must start on the same
  vertical line cannot drift apart. Capping content at the measure is the one part that is a
  prop, because it is a choice rather than a length: `contentWidth: "measured"` on
  `renderTerpApp` leaves each page's own header spanning the full track above the capped
  column. The default changes
  nothing. Where the navigation *sits* is the other prop of that kind:
  `navPlacement: "header"` drops the sidebar on desktop and runs the nav as a horizontal row in
  the header, for an app whose destinations are few enough that permanent chrome is a tax. The
  header then takes the sidebar's surface, so an app's `--color-sidebar-*` still governs it.
- **Every routed view renders a page archetype** (`Page` / `OverviewPage` / `DetailPage` /
  `HubPage` / `DashboardPage` / `FormPage` / `SettingsPage` / `SplitPage` / `WorkspacePage`)
  — `buildAppRouter` refuses an unframed view in development and `terp verify --profile full` is
  red on it; a production build shows it as it is. A screen whose work is a
  surface (a diagram, a plan) is a `WorkspacePage`: its one `CanvasHost` fills the height the
  shell leaves, so a canvas never needs a style to be sized (ADR 0179).
- **Slot-typed layout contracts (opt-in, ADR 0079)** — an app that declares one once in
  `frontend/layout-contract.json` (the lint rule finds the file and `main.tsx` imports it)
  ratchets further: each archetype's body slot accepts only the contract's components (hub
  bodies: `HubCard`; overview bodies: `DataView` / `ResourceList` / `Stack` / `Card` /
  `Divider` / `Text` + framework states; detail bodies: those plus `Grid` and `DetailList` /
  `Tabs`; dashboard bodies: `Grid` sections, the figure and chart families, `DataView`,
  `Timeline`, `Card` and `Stack` + framework states), with `Grid` not an overview-body
  component — an overview body is a collection, a grid of cards into each area is a hub, and
  sections of figures and charts are a dashboard, each with its own archetype —
  direct children only, enforced two-layer (the
  `terp/layout-contract` lint half + a runtime DOM check, fail closed) with one directive
  message that states the fix. The plain `Page` stays unconstrained; recipe:
  `terp guide layouts`.
- **In-app links go through the router** — never a raw `<a href="/...">`.
- **App code never writes react-core's `data-terp` markers** (ADR 0160) — the stylesheet
  selects on them and the runtime layout check identifies a slot's children by them, so a
  hand-written one borrows a component's styling and passes that check without the component.
  Compose the component. A framework screen an app replaces (`renderTerpApp({ login })`) is
  the app's own, tested by its roles and accessible names.
- **Security defaults** — `dangerouslySetInnerHTML` and DOM HTML-injection sinks
  (`innerHTML` / `outerHTML` / `insertAdjacentHTML` / `document.write`) are refused
  (use `Markdown` for rich text); `eval()` / `new Function()` are refused;
  `javascript:` URLs are refused; static `target="_blank"` links need `rel="noopener"`.
- **No deep imports** — import from the `@terpjs/*` package root only.
- **No modes, no severity dial** (ADR 0059) — every boundary violation is an error. The one
  governed opt-out is a justified `// terp-allow-<rule>: <reason>` marker whose counts must
  exactly match the app's checked-in `escape-hatch-budget.json` (a ratchet, run by
  `npm run lint`).
- **A public website is not a Terp app** (ADR 0123) — never put public pages in an app's SPA,
  ask for a relaxed zone for them, or connect a site to the database; a site is a separate
  client that reads published content through the app's API at build time, and ADR 0197
  defines the socket it plugs into.

## The rule catalog, and the contracts in `packages/spec`

The rules live here, beside the checkers that enforce them
([ADR 0203](docs/decisions/0203-the-rules-belong-to-the-framework-and-only-the-contracts-are-neutral.md)),
split by surface under one id namespace: the backend catalog in
`packages/backend/arch/src/terp/arch/catalog/` (it ships with `terp-arch`), the frontend
catalog and `restricted-surface.json` in `packages/frontend/eslint-boundaries/` (they ship with
`@terpjs/eslint-boundaries`), and each surface's corpus beside its package (`corpus/`, which
ships with neither). **A new rule lands in one pull request**: its check, its catalog entry,
its violation and compliant corpus cases, and its regenerated rule page
(`python tools/generate_rule_docs.py`, which writes `docs/rules/`). Each corpus keeps two
shrink-only ratchets: `PENDING.json` (rules still without cases) and `RESIDUALS.json` (the forms
a precise check deliberately does not catch). `test_rule_catalog` / `test_rule_corpus` /
`corpus.test.js` hold the catalog to the checks, and `test_rule_standard` holds it to itself.
The runtime security cases live in `tests/runtime_security/`, beside the tests that run them.

The contracts more than one program reads live in `packages/spec/`
([ADR 0235](docs/decisions/0235-the-contracts-are-published-from-this-repository.md)): the
deployment, workbench and layout declarations, the resolved deployment, the check-report and
findings formats, the assurance profile, the dependency audit, the business-rule records and the
conversation stream. They are still a package of their own (`terp-spec` / `@terpjs/spec`), with
their own `VERSION` and `CHANGELOG.md`, released by a `spec-vX.Y.Z` tag
(`.github/workflows/spec-release.yml`) and read by Studio and the runner without the framework.
So: nothing under `packages/spec/` imports `terp`, declares a dependency or reads outside its
directory, and the framework reaches the contracts only as a **package**, never a repo-relative
path (ADR 0082): Python via `terp_spec.spec_dir()`, JS via `@terpjs/spec` resolution. Both are
workspace members. **A contract and the framework code that writes or reads it land in one pull
request**: bump `packages/spec/VERSION` with its CHANGELOG entry and every pin with it (the
pins, `SPEC_VERSION`, `SPEC_RELEASE`; `docs/RELEASING.md` lists them). The contracts' own suite
runs standalone (`cd packages/spec && python -m pytest`). A platform release refuses a pinned
contracts release that is not yet on PyPI and npm. `test_repo_split_readiness` fails the build
on any of it, and on a path into `studio/`.

## Release notes

A change that a user of Terp may notice brings its note as a file of its own,
`changelog.d/<short-name>.<type>.md`, with one of the types `security`, `added`, `changed`,
`deprecated`, `removed`, `fixed` and `upgrade`. [changelog.d/README.md](changelog.d/README.md) says
what goes in it. Never write in `CHANGELOG.md` or its two copies: a release fills them
([ADR 0286](docs/decisions/0286-each-change-brings-its-release-note-as-a-file.md)), and the gate
refuses an `## Unreleased` section. The contracts in `packages/spec` keep a changelog of their
own, which you do edit.

## Run the gate

Set `TERP_TEST_POSTGRES_URL` to a disposable PostgreSQL server first. The suite
creates scratch databases; the user must be able to create and drop them. The full
coverage gate includes PostgreSQL-specific custody paths and cannot reach 100%
when those tests skip. CI supplies PostgreSQL 17 to both coverage jobs.

```bash
uv run coverage run -m pytest -n auto   # the gate: the suite, one worker per CPU ...
uv run coverage combine                 # ... every process's data joined ...
uv run coverage report                  # ... and the 100% bar it is held to
```

All three commands, not the first alone. The suite passing and the gate passing are two
different claims: `fail_under = 100` lives in `[tool.coverage.report]`, so a branch
with no test reaching it leaves the suite green and fails CI. Coverage measures every
worker and every subprocess a test starts, each into its own data file, so the report
reads nothing until `combine` has joined them (ADR 0247). Use `coverage run -m pytest`,
never `pytest --cov` — coverage has to start before pytest loads its entry-point
plugins, or what terp-core's own plugin imports runs untraced and reads as missed.
`pyproject.toml` carries the full reasoning.

Plain `uv run pytest` stays right for a fast subset while working; it just is not
the gate.

```bash
# without uv (use .venv/Scripts/python on Windows):
python -m venv .venv && .venv/bin/python -m pip install pytest pytest-xdist httpx httpx2 coverage -e packages/backend/core
.venv/bin/python -m coverage run -m pytest -n auto && .venv/bin/python -m coverage combine && .venv/bin/python -m coverage report
```

What the example app answers over HTTP is recorded in `tests/outside/cases/`, with the rows each
request changes ([ADR 0273](docs/decisions/0273-the-example-apps-answers-are-recorded-from-outside.md)).
When your change means to alter an answer, take each kind of difference by itself with the command the
failing test names, and read the diff: `tests/outside/README.md` says how.

## App identity

Pick the starting look in the workbench, then check the sign-in screen,
home and a generated module at desktop and phone widths. Set `signIn`,
`hubLayout`, `listMarker`, `formLayout` and `detailLayout` independently in
`appearance`. Check the editing and detail screens too. Give a name Field
`icon="tag"` when useful and keep its translated label. Use
`columns={overview.detail}` on DetailPage with two or three direct Cards
to follow the exported arrangement. Keep custom form grids explicit.
Give each `HubCard` a destination-specific `Icon`. For a `ResourceList`,
return its visible record name from `itemLabel` so initials follow the
displayed name. Keep the full label in `renderItem`. Never use a hidden
field or a record identifier for a decorative marker.
