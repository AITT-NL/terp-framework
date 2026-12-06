# Changelog

All notable changes to the Terp platform. Terp releases **in lockstep**: every backend
distribution (`terp-core`, `terp-arch`, `terp-cli`, `terp-migrations`, `terp-cap-*`) and
every frontend package (`@terpjs/contract`, `@terpjs/react-core`,
`@terpjs/eslint-boundaries`, `@terpjs/conformance`) carries the same version and
publishes from the same tag
(`v<version>`); the gate enforces the lockstep (`tests/architecture/test_release_versions.py`).

The full rationale trail lives in [docs/decisions/](https://github.com/AITT-NL/terp-framework/tree/main/docs/decisions) — one ADR per
decision, 0001 onwards.

## 0.51.0 — unreleased

### Added

- **A module names the business decisions its owner reviews (ADR 0233).** `ModuleSpec` gains
  `decisions=`, at one of three levels. `Decisions("quotes.margin", Custom(...))` is
  declaration-first: it names each decision, a rule its tables declare by id and one made in
  Python as `Custom(id, says=, operation=, implementation=)`, which names the route's
  `OperationDefinition` and the function that decides. Every rule its tables declare is among
  them, and `Decisions()` is a module that makes none yet. `Decisions.selective()` claims
  nothing about what its rules leave out, and `Decisions.code_only()` declares no rule. The set
  is the module's, because a module can make decisions and own no tables. `create_app` refuses,
  in every environment, a set that names a rule no table declares or one on another module's
  table, leaves out a rule of a declaration-first module, gives a `Custom` entry a rule's id or
  an operation no route of its module declares, or names an id another module names, and a
  code-only module whose tables declare a rule. `[tool.terp] decisions` in `pyproject.toml`
  gives the level of the app's own modules that declare none. `terp inspect decisions` shows
  each module's level, where it comes from, and each decision, *enforced* for a rule and
  *described* for code, and the `decisions` check of `terp verify`, in `full` and `release`,
  holds the same in a fresh interpreter. `terp new module` records the level (`--decisions`, else the
  project's, else selective). The example's quotes module names its four rules.

### Changed

- **The contracts are published from this repository (ADR 0235).** `terp-spec` and
  `@terpjs/spec` moved here from their own repository to `packages/spec/`, as uv and npm
  workspace members. They keep their names, their own version and changelog, their isolation
  (no `terp` import, no dependency, held by `test_repo_split_readiness`) and their release, now
  a `spec-vX.Y.Z` tag that `spec-release.yml` publishes. A contract and the framework code that
  reads or writes it land in one pull request. This release reads terp-spec 0.52.0, whose
  rules surface can carry each module's decision set.

### Upgrade notes

- **`terp verify --profile full` runs `decisions`.** An app whose modules declare no set and
  whose `pyproject.toml` records no `[tool.terp] decisions` gets a note and nothing else.
  `terp new module` now writes `decisions=` into the manifest it scaffolds, selective unless
  `--decisions` or the project's record says otherwise; a module scaffolded before keeps none
  and is treated as it was.
- **A release ships only against a published contracts release.** `terp-cli` depends on
  `terp-spec` at run time, so the release's `verify` job refuses a tag whose pinned
  `terp-spec` is not on PyPI and npm (`tools/check_spec_published.py`). Release the contracts
  first: `docs/RELEASING.md`, "The contracts".

## 0.50.0 — 2026-12-05

### Security

- **An app compares the business rules it declares with `rules-surface.json` before it serves
  (ADR 0231).** The `rules-surface` and `rules-approvals` checks judge an app's rules by
  importing its models in a process of their own, so a rule declared under a condition could
  show them the rule its owner accepted and enforce another where the app runs: a ceiling read
  from an environment variable, or a model imported only on a path the inspection never takes.
  `create_app` now reduces the rules its process declares with the inspection's own reduction
  and compares them with the record in the working directory. Outside `ENVIRONMENT=local` any
  difference is a `BootError` that names the first five, gravest first: a recorded rule the
  process does not declare, a rule declared differently (with the parts of its record that
  moved), a declared rule the record does not hold. So is a record that cannot be read. In
  local development the same difference is a warning. An app with no record is not compared;
  outside local, one that declares rules says so in a warning.

  The production image the deployment generator writes copies the record to `/srv`, and
  `terp release sign` holds that file to the tree's, as it holds `authz-surface.json`. The
  comparison costs 0.24 ms on the example app (four rules).

  Production does not yet refuse a rule revision its owner has not accepted: the release
  check holds that, and an environment deployed below the release gate is not held to it.

### Added

- `ConversationComposer` in `@terpjs/react-core` provides controlled multiline
  message entry with send, stop and error feedback. The caller supplies its run handlers.
- `CanvasHost` accepts a named `sidePanel` for contextual controls. A workspace can toggle
  the panel from its actions while preserving its drawing and keeping long panel content
  inside the viewport.

- **A write's audit record names the declared business rules that judged it, each at its
  revision (ADR 0230).** `AuditRecord.rules` maps each rule's id to the content hash of the
  revision that ran, the hash `rules-surface.json` records and `rules-approvals.json` accepts
  or retires, so a stored row can be traced to the limit in force on the day it was written
  after that limit has moved. The record attests what ran, not that its owner accepted it: the
  release check holds that. A new row is judged by every rule its table declares; an update by
  the rules whose columns, calculated output or status it changes, and an edit no rule reads
  names none. The durable audit sink stores the map in a new nullable `rules` column of
  `audit_event`, the audit API serves it on each event, and the log-only sink writes it as
  `audit_rules`. A refusal carries the revision of each rule whose verdict it is in its log
  context, so its `error.app` line names it; the response does not. A value its column cannot
  hold is no rule's verdict (ADR 0230 decision 3), and its refusal names no rule.

- **`terp verify --profile full` asks whether a test would notice each line a change writes
  going wrong (`diff-mutation`, ADR 0232).** Coverage says a line ran, not that any test would
  fail if it were wrong. The new check copies the working tree into a scratch directory, runs
  mutmut there on the functions that hold a line the change adds or edits, and judges every
  mutant on such a line: one a test fails on, that times out or that crashes the test process is
  detected; one that survives every test that runs it, that no test runs, or that was not run is
  red, named by file, line and key with its diff and what answers it. The change is the one the
  business-rule checks read (`TERP_RULES_BASE_REF`, else the merge base with the default
  branch), and a line it did not write is not its debt. Every Python file under the scanned
  roots is asked about except migrations and the directories pytest collects tests from (its
  `testpaths`), so a module elsewhere is judged whatever it is named. A function mutmut makes no
  mutant of (a decorated one, a method of a nested class, one defined under an `if`, a `try`, a
  `with` or a loop) is named in every report and not judged, and a change with nothing else to
  ask about gives no verdict. A test module that imports `terp.arch` is left out of the mutation
  run, because the gate would read mutmut's rewritten copy, and the report says how many were.
  The check runs in `full` and `release` and answers the `test-adequacy` assurance lane, which
  read not-run until now. A new catalog rule, `no_mutation_pragmas`, refuses mutmut's `# pragma:
  no mutate` unless a person justifies it with `# arch-allow-no-mutation-pragmas: <why the two
  are equivalent>`, counted in the escape-hatch budget; its region forms (`block`, `start` ..
  `end`) would excuse every line in the region with one counted marker, so no marker excuses
  them. A finding can now say so on its own: `ArchViolation` gains `waivable`, false for a
  finding no marker excuses though its rule has a marker for others. `terp guide testing` says
  how to answer a finding. On the example app a one-line change took 255 seconds where the plain
  suite takes 126, and found two pagination arguments no test of the tasks list notices being
  dropped.

- **The same question for the frontend: `frontend-diff-mutation` (ADR 0232 decision 8).** It
  runs Stryker with the vitest runner over the lines a change adds or edits under
  `frontend/src` (the tests vitest collects, `*.test.ts` and `*.test.tsx`, declaration files
  and what Git ignores aside), in the same profiles, with the same change base, and answers the
  same lane. Terp writes the one Stryker configuration and hands Stryker each run of written
  lines as a `mutate` range, so only a mutant that lies wholly within the change's own lines is
  made; an app's own Stryker configuration file is refused. Stryker runs the whole vitest suite,
  not only the tests related to the changed files, so a file no test imports is asked about too.
  A mutant a test kills, that times out or that errors the run is detected; one that survives,
  that no test covers, that only a type check catches or that was not run is red, named by file,
  line and mutator with its diff, and so is a frontend with no test at all. An app with no
  `frontend/` is not asked. A new frontend lint rule, `no-mutation-pragmas`, refuses Stryker's
  `// Stryker disable next-line` comment unless a person justifies it with
  `// terp-allow-no-mutation-pragmas: <why the two are equivalent>`, counted in
  `frontend/escape-hatch-budget.json`, and refuses a disable that holds past its next line with
  no marker that excuses it; the check counts each mutant such a comment excuses.

### Changed

- `terp rules mutate` grades a status rule's edits against its update examples in
  memory, where the declaration alone decides the step. An example that makes a move
  detects its removal, one refused for lack of the permission detects the dropped grant,
  and one that refuses the very step an edit adds, as undeclared, detects that addition.
  An example refused while its writer holds the grant met the permission's role floor
  and settles nothing. A move edit no example tells apart stays `operation_required`,
  with the question an example would answer, and `--operation-test` still settles it
  through the app's own tests. A move example the declaration contradicts is now listed
  in `baselineDisagreements`.

### Fixed

- **terp-core refuses opentelemetry-api 1.46.0, on which an app answers every request with a
  500.** opentelemetry-api 1.46.0, published at 17:20 UTC on 4 December 2026, made every
  argument of `get_logger` after the name keyword-only. Every fastapi from 0.162 to 0.165.1
  passes the version and the logger provider by position (`fastapi/telemetry/_asgi.py`), and
  the same release moved the default logger provider that fastapi reads as "nothing
  configured", so every request makes that call. An app on the pair answers every request, its
  health check included, with a 500 `TypeError`. opentelemetry-api 1.46.1, published at 21:25
  UTC the same day, takes the arguments by position again.

  An app on any Terp release whose lock was resolved between those two times holds 1.46.0 and
  answers 500. `uv lock --upgrade-package opentelemetry-api` moves it to 1.46.1, which works;
  that needs no Terp upgrade. From this release terp-core requires
  `opentelemetry-api>=1.45.2,!=1.46.0`, so a lock on it cannot pick 1.46.0. The floor is there
  because the requirement makes the package a direct dependency, and releases below 1.45.2
  carry two trace-context parsing advisories (GHSA-xcq7-p3pf-p88h, GHSA-mf5v-w3w3-f6cg). There
  is no ceiling, so later security fixes reach apps.

### Upgrade notes

- **A deployed app that declares business rules and whose `rules-surface.json` does not match
  them no longer starts,** once its image carries the record. Write the record in the same
  change as the rules, after their owner has reviewed it, which `terp verify` already
  requires: `terp inspect schema --format surface > rules-surface.json`.
- **`Dockerfile.prod` changed, so `terp verify` reports it as not the render** until it is
  rendered again (`terp deployment render`, or `copier update`). An app that keeps a Dockerfile
  of its own adds `COPY rules-surface.json ./` after its source roots to get the comparison;
  without it the image starts as before, with a warning if the app declares rules.
- **A release whose image carries the rules record needs a signer of this release or later.**
  An older `terp release sign` refuses `/srv/rules-surface.json` as a file it holds to nothing.
- **`terp verify --profile full` runs `diff-mutation`, which needs mutmut in the dev group:**
  `uv add --dev "mutmut>=3.10.0,<4"` (a project generated from this release has it). Without
  it the check is red and names that command. A change whose changed lines no test notices going
  wrong is red in CI from this release: write the test the finding names. The check runs the
  suite in a scratch copy of the project's files Git tracks or would track, so a test that reads
  a file Git ignores, or one outside the project, fails there; and it refuses a `[tool.mutmut]`
  table of the app's own. A module under a scanned root is judged unless it lies where pytest
  collects tests (`testpaths`, `tests` when none is declared), so a `conftest.py` or
  `test_*.py` elsewhere is code the check asks about. `copier update` renames the template CI
  step that sets `TERP_RULES_BASE_REF`, which both checks read.
- **An app with a frontend also runs `frontend-diff-mutation`, which needs Stryker in the
  frontend's dev dependencies:** `npm --prefix frontend install --save-dev
  "@stryker-mutator/core@^10.1.1" "@stryker-mutator/vitest-runner@^10.1.1"` (a project generated
  from this release has both). Without them the check is red and names that command. A change
  whose frontend lines no test notices going wrong is red in CI from this release, and a Stryker
  configuration file of the app's own (any name Stryker reads by itself, `stryker.config.*` or
  `stryker.conf.*`, with or without a leading dot) is refused. A test is what vitest collects: a
  `*.spec.ts` or a file under `__tests__/` is code the check asks about. A changed file whose
  path holds `{` or `}` is refused, since Stryker cannot pair it with a line range: rename it.
  The new frontend lint rule `no-mutation-pragmas` is on in `npm run lint`; an app with no `//
  Stryker disable` comment has nothing to change. The template's frontend also overrides `qs` to
  `^6.17.1`, because the version Stryker's dependencies resolve carries moderate advisories that
  `npm audit` reports.
- **`terp-cap-audit` adds a migration**, a nullable `rules` column on `audit_event`. An app that
  mounts the audit capability runs its migrations on upgrade, as for any release that adds one;
  rows written before it keep `rules` empty. The audit API's `AuditEventRead` gains `rules`, so
  `openapi.json` changes: run `terp openapi` and regenerate the client typed from it.

## 0.49.0 — 2026-12-04

### Upgrade notes

- Pytest and local development refuse an ORM commit that differs from a service or
  framework writer's accepted state. Staging and production allow the commit and
  log one warning naming the model and columns. Use `pytest --terp-report-writes`
  to collect migration findings before upgrading. The observer shipped in 0.46.0.
  See ADR 0015 for scope and `terp guide testing` for pytest options.
- A hook that catches the refusal of a write it made and carries on now fails the whole
  write, in every environment (ADR 0230). Check before writing, or roll back a savepoint
  around the write to carry on without it.

### Added

- `terp rules mutate` measures examples against targeted edits to a selected rule
  or the rules changed since a previous surface. The advisory report distinguishes
  detections by proposed and confirmed examples, equivalent edits, and open questions.
  Pass `--operation-test` to exercise grants, historical edits and archive behavior
  through a selected application test on its disposable database. The static check
  also reports previously recorded move outcomes that disagree after a grant or edge
  changes. It also reports conflicting invariant examples and checks historical edits on
  compound conditions. Operation replay attributes evidence to the recorded write and
  lists unexercised moves as unresolved. Approval review names confirmed examples
  changed alongside their rule.

- `terp verify --only rule-bounds` checks live decimal limits in quick, full and
  release. If a standalone floor exceeds the ceiling on the same column, it names
  both rules and the conflicting values. It also checks compound row conditions
  against their peers and reports transition states unreachable from the initial
  state. The check works before an app has pinned its rules.

- `terp inspect schema` lists the app's business-rule examples and their revision-specific
  confirmations. `terp verify --only rule-examples` reports gaps at decimal ceilings
  and floors, and for an unrelated edit that preserves a historical value outside
  the limit. `terp inspect schema --compare-rules` explains which values a moved
  floor now accepts or refuses. For state transitions, the check lists each allowed
  move, denial without its required grant, and one undeclared move per starting state.
  For a null test, it lists the null and present cases where that test determines
  the outcome, including the archive timestamp on a soft-deletable row. An app can
  confirm examples before it adopts a rule pin. The worked quote API tests read
  their discount, status, archive and margin cases from `rules-examples.json`.
  For derived decimals, the advisory checks the recorded result with all inputs
  supplied and after a one-input edit. It reports an example that disagrees with
  the calculation even when other examples cover both criteria. For nearest rounding
  it asks for exact ties where changing one rounding mode changes the recorded
  outcome. The report names the expression path, decimal places and modes.
  For ceiling, floor, up and down it asks for positive and negative examples at
  the closest fractional step above and below an exact output unit.
  For text equality and inequality, it lists the examples on each side of the
  literal where that comparison decides the invariant. The quote archive cases
  show a successful draft archive and refusals for approved and ordered quotes.
  For decimal limits inside compound invariants, the advisory lists the exact
  limit and nearest outside value where that comparison decides the outcome.
  Each entry identifies the condition path and accounts for negation.
  For invariants on calculated amounts, it recomputes the outputs from writable
  source columns, including chained calculations and rounding. Each criterion
  lists its source columns. The worked margin examples exercise acceptance at
  zero and a refused one-cent loss through the quote API.

- **The signed release carries the app's environment schema** (ADR 0229). `terp release sign`
  carries `environment.schema.json` at the signed commit into the manifest's
  `inputs.environmentSchema`, with its content and SHA-256, as it carries the API contract. A
  deploy tool then reads which variables the app declares from the release itself. `sign` refuses
  a schema that Terp Studio's reader would refuse, by the newest framework release's rules, and
  names each finding as `terp verify --only env-seams` does; `terp promote` holds a carried
  schema to its SHA-256.
  An app without the file signs as before.
- The [worked quote example](apps/example/README.md#worked-example--sales-quotes) shows a
  permission-gated status flow, a discount ceiling, draft-only archive and derived margin.
  Follow `terp guide business-rules` to implement these rules in a generated app and
  compare changes with the business owner before updating the review record.
- `terp rules check-data` scans existing rows against the current business rules.
  It reports counts and row IDs for failed invariants, unknown states, stale
  derived columns and unrepresentable stored decimals. See `terp guide testing`.
- `terp verify` reports pending business-rule owner decisions in the full profile
  and requires them for release. Record the exact rule ID and hash as accepted
  or retired in `rules-approvals.json`. See `terp guide testing`. An app that
  declares rules is held to them before it commits `rules-surface.json`: each rule
  waits for its first acceptance (ADR 0230).
- `terp inspect schema --format surface` emits a versioned business-rule record.
  `terp inspect schema --compare-rules PREVIOUS_SURFACE` explains changes against
  a saved revision, including the values affected by a changed decimal ceiling.
  Tracking `rules-surface.json` enables the drift check in full and release.
  Listing `rules-surface` under `[tool.terp.verify] pinned` also requires the file.

- Decimal formulas can use `.rounded(mode="half_even")` to round to the output
  column's scale. Inspection records the mode and places. Custom writes can use
  `round_to_column(Quote.amount, value, mode="half_even")` for the same result.
  An excess-scale refusal identifies the column, its scale, the input scale and the helper.
  Its detail carries `validation_failed` and the field, never a rule's id: a value the
  column cannot hold is not a rule's verdict (ADR 0230).

- Row invariants can combine null tests, text comparisons and decimal bounds with
  `&`, `|` and `~`. For example, `col("deleted_at").is_null() | col("status").equals("draft")`
  allows only drafts to be archived. `terp inspect schema` renders the full condition.
  Service saves check it when any input changes, including the soft-delete timestamp.
- `Transitions` declares the initial value and allowed moves for a row-owned text
  column. `terp inspect schema` shows the flow. A service refuses an invalid starting
  state with 400 and an undeclared move with 409. Each move can name a typed
  `Permission` from the owning module. Saving it requires both the role floor and
  the subject's current grant. A missing grant returns 403. Trusted service and
  worker entry points can bind their authenticated caller with `bind_transition_principal`.
- `Derived` computes a decimal output from columns on the same row. A quote can declare
  `margin = revenue - material_cost - labour_cost`. A service save computes it before write
  hooks when it creates the row or changes an input, including when a patch changes just one
  cost. An edit that changes no input keeps the stored value, which an earlier formula may
  have produced, and puts back a value written to it: recomputing history is a data
  migration (ADR 0230). `terp verify --only rule-examples` replays an update example the same
  way, so an example that expects a recalculation the save will not make is a disagreement.
  Input schemas that expose a computed field are refused. `terp inspect schema` shows the formula, and its JSON records
  the revision of each rule that supplies an input.

- A table can declare a decimal ceiling or floor in a `ClassVar[Rules]`. For example,
  `Invariant("quote.discount-ceiling", col("discount_pct") <= 25, says="A discount above 25% is refused.")`
  accepts 25.00 and refuses 25.01 through generated CRUD and custom service saves. An unrelated
  edit to a historical row can proceed. `terp inspect schema --format json` reports the bound
  column, comparison, owner sentence and revision hash. Import `Rules`, `Invariant` and `col`
  from `terp.core` and give the field explicit decimal precision and scale. A `rules`
  attribute that holds declarations in any other shape than `Rules(...)` refuses to map. The Python and npm
  readers pin the published rule contracts at 0.51.0.

### Fixed

- **A write refused inside another write's unit refuses the unit** (ADR 0230). A nested
  `_save` or `_remove` stages its row and its audit record before a rule, its own hook or the
  audit sink can refuse it. When the hook that made the nested write caught the refusal and
  carried on, the outermost write committed what had been refused. That happened in staging
  and production always, and in local development and tests whenever the writer had already
  accepted the refused row. The unit's commit now raises the caught refusal again in every
  environment, and the client gets the refusal's own response: a caught constraint conflict is
  the 409, not a 500 for a transaction rolled back underneath it. Rolling back a savepoint
  around the write still discards it.

- Generated production backends and the release signer now use the refreshed
  Python 3.15.2 slim image digest.

- **The environment schema's verdict reads the file as strictly as the deploy side does.**
  `terp verify --only env-seams`, `terp env` and `terp release sign` read
  `environment.schema.json` with Python's own JSON reader, which keeps the last of two keys of
  one name and takes `NaN` and the infinities. A schema that declared a variable
  `"format": "secret"` and then again `"format": "plain"` passed, and `sign` could carry it into
  a release that Terp Studio refuses, since it reads a carried schema strictly first; the runner
  will too. The verdict now names a key written twice in one object, `NaN`, `Infinity` and
  `-Infinity`, and a lone surrogate, each once, with where it is and what to do, and never
  anything written inside a value; at most twenty are named, and one more line counts the rest.
  Objects and arrays nested deeper than 64, counted on the text before it is parsed, are the
  whole verdict at any depth. Every number is read as its text, as Studio reads it: a fraction,
  an exponent and an integer longer than Python converts are accepted, and
  `terp env set --declare`, which wrote `1E400` back as `Infinity`, keeps each number as written.
  An app whose schema writes a key twice now fails `env-seams`: keep one of the two (ADR 0229).
- **The release setup guide names a key Key Vault accepts.** `docs/DEPLOYMENT.md`, *Releasing
  from the app's own CI*, step 5, created the signing key as `release`, which Azure Key Vault
  refuses as a key operation's name. The guide now names it `terp-release`, in its commands and
  in `TERP_SIGNER_KEY_URL`.

## 0.48.0 — 2026-12-01

### Added

- **A generated app cuts its own signed release** (ADR 0228). The template now carries
  `.github/workflows/release.yml`. On a `v*` tag it runs four jobs, each on a GitHub-hosted
  runner of its own and holding only its own credential:
  - `build` builds and pushes the images to `ghcr.io/<owner>/<repo>` with the job's own token;
  - `gate` runs the release profile against them, with the workbench up where there is a
    frontend;
  - `sign` runs in the `release` environment and runs none of the app's code;
  - `publish` attaches `release.dsse.json`, the manifest and the SBOMs to a GitHub release for
    the tag.

  `build` and `sign` run the newest framework release's tools, never the version the app pins,
  so an app cannot choose its own builder or verifier (ADR 0187 decision 6). `build` runs
  `terp release build` with `uvx`, outside the checkout. `sign` verifies the signer image's
  attestation: the framework's own release workflow, at that release's tag, built it. It then
  runs the image by the attested digest, with `terp release kms-sign` signing through the key
  service. The job's OIDC request variables are passed into that container by name and nowhere
  else, and inside it only the signer receives them. `publish` attaches only the files `sign`
  wrote, checked by their SHA-256s.

  It is configured by five repository variables, none a secret. Unconfigured, it refuses at its
  first step and names them. `docs/DEPLOYMENT.md` ("Releasing from the app's own CI") sets up
  the key, the federated credential, the variables and the repository rules it rests on.

### Fixed

- **`terp release build` takes a registry path whose name has `--` or `__` in it**, as the
  distribution spec allows and GitHub allows in a repository's name. It refused
  `ghcr.io/owner/foo--bar`, so such an app could never release.

### Upgrade notes

- **`copier update` adds `.github/workflows/release.yml`.** It runs only on a `v*` tag, and does
  nothing for an app that never cuts a release this way. An app that already has a
  `release.yml` of its own keeps it: resolve the conflict by keeping one.

## 0.47.0 — 2026-11-30

### Added

- **The signer image is published with each release** (ADR 0228 decision 6), as
  `ghcr.io/aitt-nl/terp-signer:v<version>`, for an app's own release workflow to run.
  - It is built from the wheels the release published, each checked against what PyPI serves,
    never from a second build.
  - Its terp-arch release table is filled from the index: every release from 0.35.0 up to this
    one. So it signs for an app on any of them.
  - It is pushed by digest and smoke-run by that digest. The release workflow attests its build
    provenance, and only then tags it. An app's workflow verifies that attestation, then runs the
    image by the digest it names.

  `tools/signer_release_table.py` writes the table, and `tools/signer_context.py` gains
  `--wheels` and `--table`. The package is created private, so a maintainer makes it public
  once after the first such release (docs/RELEASING.md).

- **`terp release kms-sign`, a signer whose key stays in a key service** (ADR 0228 decision 4).
  It is `terp release sign --signer`'s production path for a key kept in Azure Key Vault or a
  managed HSM:
  - it hashes the pre-authentication encoding and has the vault sign that digest with an ECDSA
    P-256 key;
  - it converts the vault's `r || s` answer to the DER signature every verifier checks;
  - it prints a signature only once it verifies against `--public-key`, under that key's own id.

  It logs in with the job's own GitHub OIDC token, which the directory exchanges for a token for
  the vault, so no credential is stored. Every request goes through the declared egress client,
  allowed only the host it names, over https: it follows no redirect, reads a bounded answer,
  and never repeats a token. So it runs on a GitHub-hosted runner, as ADR 0228 has it, and
  reaches the vault's public endpoint directly, never a private endpoint or a proxy. A key
  service is one adapter that signs a digest, so
  another service, or a signing server of your own, joins without a change to `sign`, the
  envelope or the deploy side.

### Changed

- **A job's OIDC request variables reach the signer and no other program.**
  `ACTIONS_ID_TOKEN_REQUEST_URL` and `ACTIONS_ID_TOKEN_REQUEST_TOKEN` let whatever holds them ask
  for the job's OIDC token. So the programs `terp release` runs (git, gitleaks, docker) no longer
  see them, and only the signer is handed them (ADR 0228 decision 4).

## 0.46.0 — 2026-11-29

### Added

- **A frontend starts from a design brief** (ADR 0224). The template ships `frontend/DESIGN.md`
  with the line `Status: not written yet` and four sections: who uses the app, its screens
  (each with its archetype, its one primary action and its headline figure), the direction it
  takes, stated as tokens in `theme.css` and keys in `layout-contract.json`, and what it must
  not look like. Copier seeds it once, like `theme.css`, and `terp upgrade --check` names it
  among the files a re-render leaves alone. The app's AGENTS.md now opens its frontend section
  with the brief: write it before building or restyling a screen, record a direction the person
  already chose (a tool that created the app may name it), or else offer the person two or three
  directions in an app with no screens of its own yet (the template's start page does not
  count; an app with screens of its own writes down the direction they have, and asks before
  changing it), and build each screen to it.
  `terp guide design` is the recipe, including a review of the screens against the brief that
  is advice rather than a gate. To keep two oversized files on their size records, the
  `layouts` topic moved unchanged to its own module, and the upgrade report's file lists to
  `scaffold_files.py`.

- **Type and shape have roles, as colour does** (ADR 0223). `@terpjs/contract` publishes
  `--font-family-heading`, `--font-weight-heading`, `--radius-control` and `--radius-container`,
  and react-core reads them: every title takes the heading face, and all but two (the sign-in
  title and an access screen's section titles, which keep their bold) its weight; buttons,
  fields (a multi-line one, a textarea, a list-box select or a multiple combobox, up to the
  container corner, so a pill never clips its text, ADR 0226), the menu trigger and the navigation's items take the control corner; cards, the
  table's frame, charts, figures, dialogs and popovers take the container corner. Messages,
  badges and the small parts keep their step. Each role defaults to a reference to the step it
  replaced (`var(--radius-md)` and so on), so nothing renders differently, a house style that
  moved a step keeps moving everything it moved, and setting a role in `house-style.css` or
  `theme.css` separates its readers from the scale: a serif heading face, pill-shaped buttons
  beside square cards. The
  token manifest now publishes a reference as the sheet declares it (`var(--radius-md)`), never
  in the token source's own syntax. `terp guide theming` names the roles and the one way to ship
  an app's own typeface under its `font-src 'self'` policy: a `.woff2` in
  `frontend/public/fonts/` and an `@font-face` in `theme.css`.

- `pytest --terp-report-writes` lists committed ORM changes made outside a service save,
  grouped by test, mapped model and column. It covers plain SQLModel and request sessions
  and includes writes from fixtures. See `terp guide testing` for the report’s scope.

- **The template's production profile runs a `worker` and a `scheduler`** (#181, ADR 0227).
  Before, it ran the database, the migration step, the API and the web tier, and nothing ran
  `terp jobs worker` or `terp jobs scheduler`: a declared schedule never fired and a durable job
  was never drained, behind a healthy API and a green gate. The seed `deployment.json` now
  declares both units (the worker may scale, the scheduler is one), and the profile renders them
  on the backend image with the heartbeat check of ADR 0191, the runtime role and, under the
  files answer, the storage volume. `apps/example` runs the same two, and `prod-smoke` now
  proves that a scheduled job and an enqueued durable job both run in its production stack.
- **`terp verify --only production-readiness` names a missing worker or scheduler** (ADR 0227).
  When the project carries `docker-compose.prod.yml` and its control plane declares work, the
  profile must run the process the installed engine needs: `terp jobs worker` with
  `terp-cap-outbox`, a Celery worker with the Celery jobs capability, nothing when jobs run
  inline; for a schedule, `terp jobs scheduler` with the APScheduler engine installed, or beat
  with the Celery beat capability installed and a Celery worker to run its ticks. A service
  behind `profiles`, scaled to zero, or a single drain nothing restarts does not count. The
  failure names the work and leads with the remedy that turns it green. It also fails when
  `compose.runtime-role.yml` names a service the profile does not define, which Compose refuses.
  A project that declares work and has no compose profile is told that half was not judged. An
  app that uses the outbox only for events and declares no job is not asked for a worker.

- **A refused start names every refusal at once** (ADR 0222). `create_app` asks its checks of
  an app's declarations together and raises what they found as one `BootError`: a public
  route's own policy, guarded module routes, declared operations, permissions, the shared
  stores a deployment requires, a module's policy and its routes' response models, the
  production-only refusals, and the modules' request timestamps, now judged before anything is
  mounted in the words of the check after mounting. One refusal reads exactly as it did;
  several are counted and numbered, and every `BootError` carries them on `refusals`. Nothing
  is configured or stamped while anything is refused. The migration guard, the checks over the
  finished app and the comparison with `authz-surface.json` keep their place after them.
- **`schedules_declare_misfire`**, a rule: every `ScheduleDefinition(...)` says what a missed
  tick becomes (`misfire=Misfire.RUN_ONCE` or `Misfire.SKIP`). A definition without it is a
  `TypeError` as the control plane is imported, before `create_app` asks anything, so `terp
  check` now names every one with every other finding. An app meets its refusals in two runs:
  `terp check`, then one start.
- **`terp upgrade --check` stops at the environment's template.** The release it recommends is
  the newest on the package index, while a tool that scaffolds and updates apps from a
  template of its own can be a release behind it, and following the advice put the packages on
  one release and the scaffolding on an older one. An environment now names its template's
  release in `TERP_TEMPLATE_VERSION`: when the index is ahead of it, the report says so, and
  the recipe goes as far as the template's release, or, for an app already there, says to
  update the environment's template first. The JSON keeps the index's answer as `target` and
  gains `template_ceiling`. `terp maintenance`'s platform and template remedies say the same.
  Only a whole `X.Y.Z` is read; anything else is ignored, since the variable only ever lowers
  the advice.
- **A checkout whose git directory cannot be written is sent to re-render elsewhere.**
  `copier update` writes through git, so in a checkout whose git directory is mounted
  read-only it fails partway. `terp upgrade --check` now prints the re-render recipe with a
  note that it has to run where git is writable (in Terp Studio, the person starts Studio's
  upgrade), and that pinning the packages by hand instead leaves the scaffolding behind. The
  JSON gains `rerender_elsewhere`. Anything less than certain (no `.git`, an unreadable
  pointer, a writable directory) claims nothing.
- **`UsersService.ensure_demo_user(session, email=..., role=...)`** provisions a development
  sign-in with the framework's demo password, the one the dev sign-in screen fills in.
- **Readiness says when the schema is behind the code** (ADR 0221). `create_app` takes
  `migration_readiness=`, the boot guard's own check (`terp.migrations.assert_migrations_current`),
  and `/health/ready` then answers 503 with `"migrations": "error"` while the database is behind
  the code, asking until the check passes once. A database ahead of the code inside its schema
  window (ADR 0185) is ready, as it is at boot. Given the very object passed as
  `migration_check`, readiness takes the boot's pass as its answer, so a production instance
  runs no new check and its body gains only `"migrations": "ok"`. The template and the reference
  app wire it in every environment.

### Changed

- **An app's `theme.css` and the house style's sheet declare tokens, and the lint reads them**
  (ADR 0225). `frontend/no-style-imports` read every CSS Module and neither of the bootstrap's
  own sheets, so a rule there restyled a framework component with nothing checking its paint and
  nothing to say when the marker it keyed on moved. It now reads `./house-style.css` and
  `./theme.css` from `src/main.tsx` and admits what they are for: custom properties under
  `:root` or a palette's `[data-theme]` selector (and `:root:not([data-theme])` inside a
  `prefers-color-scheme` group), none of them fetching a file, `@font-face` with every source on
  the app's own origin, and `@media` and `@supports` groups of those, read with their escapes
  resolved. Anything else is refused with its line and the remedy for its cause (for the house
  style's sheet, fixing the style in the tool that writes it); a marker on the import waives
  nothing inside, as for a CSS Module. A rule no token can express goes in a
  stylesheet of the app's own, imported in `src/main.tsx` under a justified
  `// terp-allow-no-style-imports: <reason>` marker, which the escape-hatch budget counts.

- **`terp jobs worker --forever` and `terp jobs scheduler` idle where there is nothing to do**
  (ADR 0227). A worker in an app that does not install `terp-cap-outbox`, and a scheduler in an
  app that declares no schedule and installs no engine, or whose schedules fire on Celery beat,
  log why once, keep their heartbeat fresh and wait for the stop signal, where they used to
  exit: under `restart: unless-stopped` that was a restart loop, and `docker compose up --wait`
  read it as a failed deploy. Where there is work they stay loud: a declared schedule with no
  engine, and a single drain with no outbox, still stop with the message that names the
  package. An app on Celery that installs neither the outbox nor APScheduler keeps the
  template's worker and scheduler idle; production-readiness is what asks for its Celery worker
  and beat.

- **Every app served the template's way runs on asyncio's event loop, not uvloop** (#182).
  On Linux the images used to run on the uvloop `uvicorn[standard]` installs, whether or not
  the app installs the egress guard; they now pass `--loop asyncio` for every app, because the
  guard cannot hold uvloop's sockets. An app whose build files are its own and that never
  installs the guard may drop the flag again; under `"build": "generated"` the generator
  owns the command.

- **The access-record check says whose decision a widening is before it says how to record
  it.** `terp verify`'s `authz-surface` failure, and the refusal of an app that does not serve
  what `authz-surface.json` records (ADR 0212), now say that who can reach what is a person's to
  approve (in Terp Studio, the app's owner's) and that the record is never written again only
  to turn the check green; the command that writes it follows. The refusal's first sentence,
  which a deploy tool recognises it by, is unchanged.
- **The template's development seed holds no credential.** It calls `ensure_demo_user`
  instead of carrying the demo password under a `no_hardcoded_credentials` marker, so an app's
  seed needs no exception on the framework's behalf, and the template's
  `escape-hatch-budget.json` is `{}` again. The password itself is unchanged and private to
  `terp-cap-auth`, which counts it in its own budget (3 to 4).
- **A generated app's production images build on newer bases.** terp-arch's base-image table
  moves uv from 0.13.7 to 0.13.10, which refuses a wheel whose ZIP members state two
  different compressed sizes (GHSA-vjvj-3m3f-fgmm), and moves `python:3.15-slim` and
  `node:26-slim` to their 24 November rebuilds of Python 3.15.2 and Node.js 26.13.1, each by
  digest. The digest the nginx base's tag names has not moved. The template's two production
  Dockerfiles are written from the table again, and the signer image moves with the Python
  base. An app on `"build": "generated"` takes the new digests with `terp deployment render`.

### Fixed

- **A list-box Select draws no dropdown chevron** (ADR 0226). A `Select` with `multiple`, or a
  `size` above one, renders a list box, which opens no dropdown, but it took the one-line
  select's chevron and the room reserved for it. It now draws neither: its padding is
  `var(--space-1)` on every side, and its corner is capped like a textarea's.

- **An app that installs the egress guard starts on the template's own commands** (#182, ADR
  0177). uvicorn's default loop tries `import uvloop`, and the guard refuses that import, before
  Python even looks for the module. Every uvicorn command the template ships (both images, the
  workbench compose) and `terp dev` now pass `--loop asyncio`, so on Linux and macOS adding
  `install_egress_guard(...)` to `app/main.py` needs no other edit. Before, such an app was
  refused at start on every OS. On Windows the guard still needs loopback declared as
  infrastructure before asyncio can make a loop, as `terp guide capability` says.
  `test_serving_event_loop.py` runs the template's production command with the guard installed,
  and the same command without the flag, which the guard refuses.

- **`terp smoke` translates a mount against the checkout it runs in.** A tool that runs
  Compose from inside a container writes the Docker daemon's host path into `.env` under the
  root `workbench.json` declares as `env.sourceRoot` (`TERP_DEV_HOST_ROOT` by default), and
  smoke read that path to translate a container path, so `terp migrate upgrade --app-root
  /app/app` resolved to a directory on another machine. smoke now reads the declared root as
  its own checkout and says so when the two differ; on the daemon's own host they are one.
- **Two readiness probes arriving together no longer run one store's probe twice.** A store's
  probe was marked running only once its thread started, against the "never twice at once"
  ADR 0191 states; an ask now claims the store before it waits for a thread.

### Security

- **Production refuses the demo password.** `hash_password` raises `WeakPasswordError`, naming
  `terp user create`, when the development seed's published password is set in production,
  wherever a password or secret is hashed and however the caller came by the value.

### Upgrade notes

- **`copier update` adds a `worker` and a `scheduler` to `docker-compose.prod.yml`** (and to
  `compose.runtime-role.yml`). Nothing else is needed for an app without jobs, or one on Celery
  that installs neither the outbox nor APScheduler: the two idle. An app that already runs
  services of its own for `terp jobs worker` or `terp jobs scheduler` keeps one of each: it
  drops its own (the template's run the same commands), or keeps its own, removes the template's
  from the profile **and** renames or removes their entries in `compose.runtime-role.yml`
  (Compose refuses an overlay service the profile does not define). Two schedulers fire every
  tick twice, unless jobs go through the outbox and the schedule ledger is in the database. **An
  app with both APScheduler and the Celery beat capability installed** runs one scheduler: it
  drops the template's `scheduler` or its own beat, or uninstalls one engine. `deployment.json`
  is the app's and is not rewritten: under `"build": "own"` that is fine. **Under `"build":
  "generated"` declare the two units in the same change** (`{"id": "worker", "role": "worker",
  "instances": "many", "dependsOn": ["db", "migrate"]}`, and the same for `scheduler` with
  `"instances": "one"`; under the files answer add both to the volume's `mount.units` too, or a
  job writes its files into the container) and run `uv run terp deployment render`: the updated
  overlay names both services, and Compose refuses it (`service "worker" has neither an image
  nor a build context specified`) until the profile has them; production-readiness says so
  first. An app that declares a schedule installs `terp-cap-scheduler-apscheduler`, unless it
  fires on Celery beat. **An app that fires its schedules from an external cron** calls `terp
  jobs run <job>` from it and declares no schedule, or drops the cron: with both, each tick
  fires twice. `terp deployment adopt` reads the worker back as `"instances": "one"`, the
  default; write `"many"` by hand.
- **The template's uvicorn commands name their event loop.** The next re-render (`copier
  update`) adds `--loop asyncio` to the `CMD` of `Dockerfile` and `Dockerfile.prod` and to the
  `api` command of `docker-compose.yml`. An app on `"build": "generated"` takes the new
  `Dockerfile.prod` from `uv run terp deployment render`, and `terp verify --only generated` is
  red until it does. An app that does not re-render and installs the egress guard adds the flag
  to each uvicorn command by hand. A command an app wrote itself needs it too. `terp dev`
  carries it from this release on.
- **Lower the seed's exception count to 0.** An app whose `escape-hatch-budget.json` records
  `"arch-allow-no-hardcoded-credentials": 1` for the template's seed gets a seed without the
  marker on its next re-render, and its budget check then asks for the count to be lowered.
  Lower it (or remove the line) in the same change; an app that counts markers of its own keeps
  those.
- **A development stack whose code gains a migration reads as not ready until it is migrated.**
  The template's `app/main.py` brings `migration_readiness` with the next re-render. The API's
  log names the packages behind and `terp migrate upgrade`; bringing the stack up again runs its
  `migrate` step too. No healthcheck waits on readiness, so nothing else waits with it.
- **`theme.css` holds tokens only** (ADR 0225). Before the next lint, move out of it anything
  else: a rule on a component's marker, on `html` (the scrollbar gutter) or on `body`, an
  `@import`, an `@layer` or `@keyframes` block, and a token inside one of them. Put those in a
  stylesheet of the app's own, imported in `src/main.tsx` under a justified
  `// terp-allow-no-style-imports: <reason>` marker, and raise its count in
  `frontend/escape-hatch-budget.json` by one. Drop `!important` from a token, and name a brand image as
  `shell.brand` in `layout-contract.json` rather than as a `url()` token. Tokens under `:root` or
  a palette's selector, `@media` and `@supports` groups of them, and an `@font-face` on the app's
  own origin stay where they are. A `house-style.css` an older styling tool wrote may use a
  selector this refuses (`:root:not([data-theme='light'])`): apply the house style again from a
  current tool, which rewrites the file; never edit it by hand.
- **The next re-render adds `frontend/DESIGN.md`, still unwritten, to an app with a frontend that has none**
  (ADR 0224). Copier never overwrites a brief the app wrote; one that is missing comes back. The
  app's agent then writes it as for a new app: from the screens the app has of its own, asking
  before changing their direction, or, where the template's start page is the only one, by
  offering directions.

## 0.45.0 — 2026-11-24

### Added

- **A deploy tool's edge adds its own hop to the trusted proxy count** (ADR 0220). A runner that
  serves an app through a TLS edge of its own sets `TERP_EDGE_HOPS=1` on the units reached
  through that edge alone, and `create_app` adds
  that hop to the `SecurityConfig.trusted_proxy_hops` the app declares, whatever the source
  says. Behind the edge, the rate limit, the login lockout and the OIDC callback throttle then
  key on the caller instead of on the edge's address. Unset is `0`; any value other than `0` or
  `1` stops the process at import with a message saying what the variable is for. The boot
  says once when it added the hop. The name is platform-owned, so `environment.schema.json` may
  not declare it.
- **A release records the framework it runs.** `sign` writes `inputs.framework`,
  `{"terpCore": "<version>"}`, from the `terp-core` the commit's `uv.lock` pins, so a deploy
  tool can tell whether the app reads `TERP_EDGE_HOPS`. No new `schemaVersion`. A lock that pins
  no single `terp-core` is refused.

### Upgrade notes

- **Count only the proxies your own code puts in front of the api.** Never count a deploy
  tool's edge in `trusted_proxy_hops`: one hop too many reads past the edge's entry, where there
  is either none, so every caller shares one bucket again, or one the caller wrote.
- **An `environment.schema.json` that declares `TERP_EDGE_HOPS` is now refused.** The name is
  the deploy tool's; remove the declaration.

## 0.44.0 — 2026-11-23

### Added

- **A release builds its conformance suite into an image of its own** (ADR 0219), so a runner
  that verifies a release before production can run the suite the release gate runs, with no
  checkout. Where the checkout commits `conformance/package-lock.json`, the generator renders
  `conformance/Dockerfile.prod` on Playwright's own image, pinned by digest; `terp release`
  builds it as `<project>-conformance-prod`, an image no service runs; and `sign` records it as
  `outputs.suite`: the image, the command it runs, the web unit it drives and the names of the
  three variables it reads. Nothing changes for an app without a suite.
- **The calendar of `DatePicker` and `DateRangePicker` steps a year at a time.** Two buttons
  outside the month arrows, « and », go back and forward a year, and in the grid Shift+PageUp
  and Shift+PageDown do the same, as in the APG date picker dialog. A date a few years off was
  twelve clicks per year away. The day of the month is kept where the target month has it, so
  29 February steps to the 28th.
- **An app component can own its layout in a sibling CSS Module (ADR 0217).** A component
  default-imports `./Board.module.css` and puts `className={styles.board}` on a native
  element. The boundary lint reads the stylesheet: local classes named as script identifiers
  (`.taskCard`), `@media`, `@container` and `@supports` groups, layout and typography
  properties, and paint from the palette's roles, an ink for `color`, a surface for a background
  and a border token for a border, every ink-on-surface pairing of which the palette declares
  and holds to AA. The binding is read only in a `className` on a native element, one class or a
  choice of two for a state, and a class that sets inherited ink or type goes only on an
  element that holds the app's own text. A `style` attribute, a `className` attribute that names
  no module class or sits on a framework component, a global selector, an `@import`, a string
  list marker and a stylesheet loaded through `import()` stay refused, and only the bootstrap imports the
  token pipeline's three global stylesheets. The example app's planning board uses
  the same tasks API as its list and stacks its lanes on a narrow screen.
- `expectControlFitsHorizontally` in `@terpjs/conformance` checks that a control fits its
  viewport and every ancestor whose overflow clips it: a page can fit while a container cuts
  a control off.

### Changed

- **`frontend/no-inline-styling` records its runtime half as deferred, not as not-applicable**
  (ADR 0084, ADR 0217). A class on a framework control can be seen in the running page, where
  every react-core control's root carries a `data-terp` marker and react-core renders no class
  of its own; the refusal beside the archetype slot check has not shipped, so the rule page
  says so. `frontend/no-style-imports` stays not-applicable.
- **On terp-spec 0.50.0.** Both pins move: `terp-spec` in `pyproject.toml` and `@terpjs/spec`
  in `@terpjs/eslint-boundaries`, with `terp.arch.SPEC_VERSION`, the JS `SPEC_VERSION` and the
  `SPEC_RELEASE` of the declaration's, the workbench's and the resolved deployment's copies,
  whose files 0.49.0 and 0.50.0 leave as 0.48.0 had them. 0.49.0 adds two contracts, the
  dependency audit and the dependency risk acceptance: the documents a release audit has
  written and a risk authority has returned since 0.43.0. 0.50.0 puts into the assurance
  profile's schema what its descriptions already said: each of the seven lanes once, the checks
  behind a verdict and none behind `not-run`, and `ok` true exactly when every required lane
  passed. The claims `terp verify --format assurance` and `terp release gate` write already met
  it, and every claim they can compose is now validated against the pinned schema. A check
  report names `spec_version` 0.50.0, and a release signed on this terp-arch records Terp
  Standard 0.50.0 as the release its declaration was written against.
- **Dependency risk is read as terp-spec's two contracts.** `terp release gate`, `terp release
  sign` and `terp promote` with `--risk-policy`, and the protected verifier, read an audit's
  evidence and every acceptance the authority returns closed, as their schemas are, a
  superseded acceptance included. Each of these was admitted before and is refused now, with
  the release it would have let through: a field the contract does not define, in an
  acceptance, an audit or a finding; an approver, reason, evidence, environment, id or project
  that holds only a byte order mark, a NUL or another character the contract counts as blank;
  and a time written other than `YYYY-MM-DDThh:mm:ss`, with up to six decimals and `Z` or
  `+00:00`. A string longer than 4096 characters or a list longer than 10000 entries is refused
  on both sides: an audit that finds more than the contract holds reports itself incomplete
  instead of writing a document every reader refuses. The patterns, fields and limits are the
  pinned release's, and its fixtures run through the reader. The three commands now print what
  the record or the audit broke, where they said only that authorization could not be verified.

### Fixed

- **A calendar step past `min` or `max` lands on the bound's month.** The calendar showed the
  month it stepped to while clamping the cursor to the bound, so a step past a bound could show
  a month that held no cell for the cursor: Tab then skipped the grid, and a step from the
  keyboard dropped focus to `<body>`. The view now follows the clamped cursor, so a step past a
  bound lands on the bound itself; once the cursor is there, a further step past it changes
  nothing, as an arrow key there already did. A grid key that leaves the cursor where it is, such
  as ArrowLeft on `min`, no longer makes the next header click pull focus into the grid.

### Upgrade notes

- **A generated app that commits `conformance/package-lock.json` takes
  `conformance/Dockerfile.prod` with `uv run terp deployment render`,** and
  `terp verify --only generated` is red until it does. Its `@playwright/test` must be the base
  image's release, 1.62.1; the build names the version to pin where it is not. An app is
  refused a suite unless it has exactly one web unit of its own.
- **A release that builds the conformance suite pulls from `mcr.microsoft.com`.** The suite's
  image builds on `mcr.microsoft.com/playwright`, by digest, so a builder behind an allowlist
  or a registry mirror needs that host.
- **`terp release build` pushes one more image, `<project>-conformance-prod`, under
  `--registry`, and `sign` reads it.** A registry that needs a repository, or a per-repository
  credential, created before the first push needs one for that image too.
- **A non-English framework catalog of an app's own supplies two new keys.** `previousYear`
  ("Previous year") and `nextYear` ("Next year"), the names of the calendar's year buttons.
  `LocaleProvider` and `defineAppLocales` refuse a catalog without them at start, naming the
  missing keys: add both to the `strings` of that locale's catalog. An app on `LOCALE_NL` or
  `LOCALE_EN`, or whose catalog spreads `LOCALE_NL.strings`, changes nothing.
- **A sibling CSS Module imported under a `terp-allow-no-style-imports` marker is read now.** On
  0.43.0 the marker waived the import and nothing read the file. For an import spelled exactly
  `./Name.module.css` (a name of letters, digits, `_`, `.` and `-`, no query, this letter case) it
  now covers the import's form only, so each line outside the vocabulary above is refused by its
  line,
  and a hyphenated class is refused with its identifier spelling (`.task-card` becomes
  `.taskCard`, and `styles.taskCard` in the component). Bring the stylesheet inside the
  vocabulary, or move what it refuses to the react-core component that owns that styling. A
  module imported in any other spelling (another directory, a query, another letter case) is
  still refused as a path and still unread under its marker: import it as `./Name.module.css`
  beside its component to have it read. Once the import is a single default binding in that
  spelling its marker waives nothing: remove it and lower
  `escape-hatch-budget.json` to match. A `terp-allow-no-inline-styling` marker on a
  `className={styles.x}` comes off only where the lint passes without it, since it still waives
  a class the module does not define and ink or type on an element that holds a component.
- **A release made with 0.44.0 names terp-spec 0.50.0.** The signer refuses a commit whose
  pinned `terp-arch` reads a newer standard than its own, and `terp promote` refuses a release
  declared against one, so update the signer image and `terp promote` to 0.44.0 before you sign
  or promote the first app that upgrades. A deploy tool that reads a declaration by the Terp
  Standard release it was written against must carry 0.50.0 before it reads such a release. The
  declaration's schema in 0.50.0 is 0.48.0's, byte for byte.
- **A risk authority answers with terp-spec 0.50.0's acceptances.** Each record it returns, a
  superseded one too, holds the fields `dependency-risk-acceptance` defines and no other,
  content in each field above, at least one lock, and its times in the form above; a record
  that does not is refused, and so is the release it covers. An app changes nothing.

## 0.43.0 — 2026-11-23

### Security

- Production backend images enable production settings when launched directly. The
  runtime refuses published workbench keys in every key slot. Supply a generated
  key through the deployment secret store. A deployment that used the development
  key needs credential rotation and review of existing sessions and sealed data.
- Compose publishes HTTP on loopback by default. A host TLS proxy can reach it
  there. Set `TERP_BIND_ADDRESS` when the production ingress needs another host
  interface. Development Compose keeps its local services on loopback.
- Frontend lint evaluates the shipped boundary rules on the app source tree even
  when the project customizes its ESLint rules or ignores.
- Strict release gates require a unique verdict for every built-in release check
  and every check declared by the committed application. The scaffold requires
  the pytest plugin that enforces runtime isolation.


- **`terp migrate grant-runtime` takes `EXECUTE` from `PUBLIC` on the app's routines (ADR
  0071).** PostgreSQL lets `PUBLIC` execute every function, procedure, aggregate and window
  function it creates, and a `SECURITY DEFINER` function runs as its owner, so one a
  migration made, or an aggregate over one, let the runtime role reach further than its row
  grants. In the transaction that grants, `grant-runtime` now also revokes `EXECUTE` from
  `PUBLIC`: on each routine already in the schemas it grants on, by name, and on those made
  later through the owner's global default (`ALTER DEFAULT PRIVILEGES [FOR ROLE <owner>]
  REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC`, without `IN SCHEMA`, because a default given per
  schema cannot take back the global one). PostgreSQL renders each statement from the
  catalog, so Python composes no name into one. A trigger keeps firing, since PostgreSQL
  checks `EXECUTE` on a trigger's function when the trigger is created. An extension's
  functions are left to the extension. PostgreSQL answers a `REVOKE` from a role that may not
  revoke with a warning and revokes nothing, so `grant-runtime` reads the catalog again and
  refuses a routine `PUBLIC` may still execute, naming it and its owner, and changes
  nothing.

### Added

- **Temporary dependency-risk acceptance through an external approval authority.**
  Release audits now retain structured findings and lock digests. An authenticated
  human decision can cover an exact finding, commit, lock set and environment for
  at most thirty days. Protected release hosts can use `--risk-policy` with `terp
  release gate`, `terp release sign` and `terp promote`; the authority is queried
  afresh with a signed, purpose-bound response. Expired, revoked or mismatched
  decisions, incomplete scans and other failed checks remain blocking. The raw
  check and assurance stay red. Accepted releases use manifest version 3, which
  needs updated deployment readers and operator-configured issuer trust. See
  `terp guide maintenance` for the owner and agent workflow.

- **A generated release carries the deployment it runs (ADR 0215).** `terp release sign` writes
  terp-spec 0.48.0's `resolved-deployment` document into the signed manifest, at
  `outputs.deployment`: one service per declared unit, each image by digest, each command as an
  argv, where each variable's value comes from (a literal, the environment's configuration, a
  secret, or the runtime role's database connection), the mounts, the probes, the start order
  and the one-shot service the migration step runs in. An executor can run it instead of reading
  the Compose profile, which stays for `docker compose up` and `terp promote`. The commit's own
  terp-arch writes it, in a process of its own as its render is, from the images `sign`
  verified; `sign` holds it to its own copy of terp-spec's schema and to the checks terp-spec's
  fixtures name beyond the schema, then to what the manifest records beside it (each service's
  unit is named in `outputs.units` and runs the image recorded there, and mounts every volume
  its image declares), and signs nothing it refuses. Each built image's configured volumes are
  recorded at `outputs.images[*].volumes`, and each path no named volume covers is an anonymous
  mount in the document, which no backup covers; a volume under the app root, or at a path that
  is not a clean absolute one, is refused as the image's. A manifest that carries the document
  is version 2, and `terp promote` reads versions 1 and 2; any other reader of version 1
  manifests must learn version 2 before it reads a release signed with this terp-arch. A release
  with its own build files, and a commit pinning a terp-arch from before this one, sign a
  version 1 manifest as before.

- **`terp migrate check-roles`: whether a database's two roles are the ones ADR 0071 splits.**
  Where an operator brings the database, Terp creates no role, so a deploy checks the two it is
  given before anything is backed up or migrated: `terp migrate check-roles <runtime role>
  --owner-role <owner role>`, run as the owner. It reads both roles from the catalog by name,
  so it needs no runtime connection, and changes nothing: its transaction is read-only and
  never committed. It fails, one line per failure naming what to change, when either role is
  missing; when the runtime role is a superuser or has `CREATEROLE`, `CREATEDB`,
  `REPLICATION` or `BYPASSRLS`; when it is a member of the owner role, directly or through
  another role, which `SET ROLE` turns into the owner's rights even without `INHERIT`; when
  it owns, or is a member of a role that owns, a relation in the app's schemas; when it may
  `CREATE` in the database or in one of those schemas (`public` included, where everyone may
  before PostgreSQL 15); when it can act as the owner of `public`; and when the owner role
  does not own one of the app's other schemas. A schema the database does not hold yet is
  named, not read. It exits 0 with one line naming the roles and the schemas it read, 3 with
  the failures, and 1 with one line when it could not check, such as a connection that fails.
  Every line begins `check-roles: `, so a tool that runs it through a container engine tells
  its answer from the engine's own. It prints no value of the connection, a connection that
  fails included. `check_roles()` returns the same as a `RoleCheck`.

- **`terp migrate graph`: each history's revisions and their parents, as Alembic loads them.**
  It prints one JSON object, `{"<label>": {"<revision>": ["<parent>", ...]}}`: a base's parents
  are `[]`, a merge's keep the order its `down_revision` gives them, and a history with no
  revision file is left out, because Alembic loads no tree for it. It opens no database, so it
  is never refused for the default in-memory URL. A history Alembic cannot load (a parent that
  is none of its revisions, a cycle) is refused with exit 2, naming the history and what to fix.
  A deploy tool can run it in the release's image before anything changes, and compare
  Alembic's own load with a static reading of the same files, such as a list of migrations the
  release records.

- **`terp maintenance`: what an app should maintain, as a report that is not a gate (ADR
  0214).** Every check that answers "what should this app maintain" already existed, and each
  ran only when someone acted: `terp upgrade --check` when someone ran it, the audit lane on a
  push, `sign`'s OSV scan once per release. An app nobody touched was never asked again, and
  the template's only updater on a clock works on one code host. The command asks every
  question a scheduled check asks, on any host, run in the app as `uv run --frozen terp
  maintenance`:
  - `platform-behind`: a newer `terp-*` (uv, against the app's own index) or `@terpjs/*` (`npm
    view`, against the frontend's registry);
  - `template-behind`: the scaffolding was rendered from an older template than the platform
    the app runs;
  - `scaffolding-defect`: a defect in the app's own scaffolding that a template release fixed,
    read from its files, never a version behind (ADR 0218, below);
  - `known-vulnerability`: a package in `uv.lock` or in any npm lock the release plan builds a
    web image from matches a published advisory in OSV. One advisory per flaw, with its
    aliases, the severity its source gives, and the lowest version that clears every
    advisory that has a fix, read from the advisories' ranges in PEP 440's order for PyPI and
    semver's for npm;
  - `base-image-behind`: under `"build": "own"` only, a pinned `FROM` in any Dockerfile the
    release plan builds from, whose tag (on the `# image:tag` line above it) names another
    digest now;
  - `source-unavailable`: a source that could not be asked. A report never reads as clean
    because a database did not answer.

  A check that could not be made for another reason is named in `not_checked`: a manifest
  with no lock beside it, packages from a private index that were not sent, `terp-cap-egress`
  missing, a scaffolding ref that is not a release tag, a pinned `FROM` with no tag line. A
  report is clean only when it lists neither. It exits 0 whatever it finds and 2 only when it
  could not report, with the cause. `--format json` prints the `terp_maintenance: 1` document,
  in which every finding carries every key. Three more targets:
  - `--commit SHA` reads a commit the way `sign` does, never the working tree, and writes
    nothing into the checkout: how a scheduler audits what an environment runs;
  - `--tree DIR` reads another checkout on disk;
  - `--release DIR` re-asks a signed bundle's SBOMs, after checking each SBOM's digest against
    the manifest, of the database `sign` asked, and says which advisories are new since.

  By default only packages from a public registry (PyPI, npm) are sent to the database: a
  name on a private index can be the app's own, so those packages are counted and their hosts
  named in `not_checked`. `--osv` naming a mirror, or `--send-private-names`, sends them too. A
  package from a path, a git repository or a URL that is no registry's is never sent, nor is
  the project itself. `terp guide maintenance` covers scheduling and what each finding asks.
- **`terp release sign` lists every migration history the backend image brings to head, in
  the signed manifest (ADR 0216).** A deploy tool that has a person confirm the revisions a
  deploy applies had nothing to show of what each does: no field of the manifest named a
  revision or an operation. `outputs.migrations` does, keyed by history label, each
  `{"revisions": [{"id", "down"}], "operations": [{"revision", "ordinal", "kind",
  "operation"}]}`: every revision with the revisions it follows (none for a base, several for
  a merge), and the operations of its `upgrade()` the static reading recognises, as
  `destructive_operations` lists them, excused by their marker or not, `opaque` ones included.
  What the reading does not recognise is not listed: an `UPDATE` that nulls a column lists
  nothing, and a `revision` rebound inside an `if` is listed under its top-level assignment.
  Every array is sorted by code point, so one image and one tree give one byte string. The
  histories are the ones `terp migrate upgrade` finds in the image, under the labels
  `resolve_all_migration_trees` gives them, read as data and never imported:
  - a capability's, from each `[terp.migrations]` section of an `entry_points.txt` in a
    `*.dist-info` or `*.egg-info` directory anywhere in the image, its revisions read from
    the package where its distribution installed it, in the same `site-packages` or
    `dist-packages` directory. A zip archive whose `entry_points.txt` declares a history is
    refused wherever it lies, because importlib.metadata reads the distributions in a zip on
    the interpreter's path. The sandbox hands those files back from anywhere in the image,
    beside what it handed back before, which is unchanged, and refuses by name an
    `entry_points.txt` in a zip archive that it cannot read, since the image's own Python may
    (3.14 reads a member compressed with Zstandard, 3.13 does not), an entry past the kernel's
    limits on a path, a name or a link's target, and what passes its bounds: 1 MiB for one
    file, 32 MiB for the kept bytes and every name handed on together, 250,000 paths in one
    image with the directories its paths make, and 100,000 members in one zip archive;
  - an app module's, from the commit's tree under `app/modules/`, which the image holds at
    `/srv/app`, the root the migration step passes. The image must hold the same modules and
    the same revision files, byte for byte.

  A history with no revision yet is listed with both arrays empty. `sign` refuses, naming
  what it found and what to change: a `[terp.migrations]` section outside such a
  distribution; a package its distribution does not hold in place (an editable install, a
  `.pth` path); a second copy of a capability's package anywhere else in the image, which a
  `PYTHONPATH` entry would run in its place; a symbolic link where a reading would pass;
  bytes the sandbox kept that are not the file the image holds there; a path or a link's
  target that is no UTF-8 text; a module or a revision file in which the image and the tree
  differ; a revision that is no
  source text the interpreter can decode, that does not parse, that nests too deeply to read,
  or whose header cannot be read for certain; an id or a parent outside
  `^[0-9A-Za-z_]{1,64}$`, a parent named twice, or a `depends_on` other than `None`; an
  operation whose text holds a lone surrogate; a revision id given twice in one history, a
  parent that is no revision of it, or a cycle; two
  histories with one label, or a label outside `^[a-z0-9_]{1,47}$`; and more histories (64),
  revisions or operations in one history (4,096), or parents of one revision (16), than a
  deploy's plan holds. On this repository's capabilities the field holds three steps in all:
  the webhooks capability's type change and the audit capability's two computed trigger
  statements.
- **`terp.arch.revision_depends_on(source)`** reads a revision's `depends_on` as
  `revision_header` reads `down_revision`, from its one plain module-level assignment, and
  returns it as written, `None` where the file assigns none. It imports and runs nothing.

- **A process that cannot write its storage root does not start (ADR 0218).** An app
  rendered from the 0.34 template answered 500 to every upload in production: its image ran as
  a user that cannot write `/srv/var/files`, and nothing noticed before a user uploaded.
  `terp.core.boot_checks.register_boot_check(name, check)` lets a capability register a check when it is
  imported, and the registry's public surface offers no way to remove one. Its private
  mapping can still be emptied from app code (`terp.core.boot_checks._checks.clear()`), and no
  rule refuses that: it changes what the framework reads rather than one of its functions,
  which ADR 0213 records as outside the subject of `no_framework_patching`. `create_app` runs
  every registered check beside the ADR 0212 comparison:
  outside `ENVIRONMENT=local` a check's sentence is a `BootError` (logged as `uncaught
  BootError: ...`, which Terp Studio shows on a deploy and at release verification), in local
  a warning. The files capability registers one. `StorageBackend.boot_problem()` (default
  `None`, so a network store is not called at boot) is asked of every storage profile, and
  `LocalFilesystemStorage` creates its root and writes and removes a probe file there. A
  failure names the path, the cause, the user the app runs as, and the remedy. A writable root
  on the same filesystem as `/` is a warning outside local (`boot_warning()`), never a
  refusal.
- **`terp maintenance` names the files defect of a pre-0.35 render, under a new kind,
  `scaffolding-defect`.** For an app that installs `terp-cap-files` and builds its own image,
  a `Dockerfile.prod` or `docker-compose.prod.yml` in which no line but a comment names
  `var/files` (or either file missing, where the recorded ref is a release older than 0.35.0)
  is a `scaffolding-defect` finding with the subject `terp-cap-files`. It reads the text, not
  ownership: a line such as `VOLUME /srv/var/files`, which leaves the mount point owned by
  root, reads as fixed, and the process's own boot check is what proves the root writable. Its
  remedy opens with what is wrong and the fix, then gives the lines to add to the image and the
  profile, the re-render that brings them, and the one-time `chown` of a volume an older image
  created. It is a defect in the render's files, not a version behind, so its `location` is the
  file, its `fixed_in` is 0.35.0, the template release that fixed it, and its `installed` and
  `latest` are `null`. In the document this adds one kind and nothing else: ADR 0214's list
  gains `scaffolding-defect` after `template-behind`, every finding keeps the same keys, and
  the format version stays `terp_maintenance: 1`, which this release is the first to publish.

- **A `deployment.json` nested deeper than 64 is refused whole, before it is parsed
  (terp-spec 0.47.0).** What a parser does with a deeply nested file is where its own stack
  ends: on one interpreter release the reader raised an error nothing caught, and on the
  next it read the file. A refusal written for the first could not hold on the second, so
  none was shipped. The depth is now a number of the contract. The reader counts
  how deep the file's objects and arrays nest, in the text and before anything parses it,
  the document itself being the first level. More than 64 is one finding at the file:
  `deployment.json is nested too deeply: its objects and arrays nest 65 deep (allowed: one
  JSON object, nested at most 64 deep)`, in the words every reader shares. A valid
  declaration nests a handful deep, so no app that passed before is refused. `terp promote`
  refuses a carried declaration nested that deep the same way.

  The limit comes from terp-spec 0.47.0 and holds in 0.48.0, the release this version pins
  (see Changed). The corpus gains the case 0.47.0's fixtures name
  (`deployment_declaration_is_readable`, violation-56).

### Changed

- Example and generated backend images use Python 3.15 slim. The production
  generator pins its verified image digest, and the newest-interpreter CI lanes
  run on Python 3.15 while the lower-bound lane continues to prove Python 3.13.
  Mail address validation explicitly retains the ASCII-only contract when the
  standard-library parser accepts an internationalized local part.

- **`sign` and `terp maintenance` ask OSV through one client** (`terp.cli.release._osv`), behind
  `terp-cap-egress` as before. A package with more advisories than one answer holds is now
  asked again with its continuation token. Until now `sign` recorded only the first page of
  such a list.
- **The release plan names its images through one function** (`planned_images`), which
  `web_npm_locks` now reads too, so the report reads the Dockerfiles and locks a release
  reads.
- **A generated app's development group carries `terp-cap-egress`**, the one way the
  vulnerability half asks the database. Without it nothing is asked, and `not_checked` names
  the line that adds it.
- **The framework pins terp-spec 0.48.0** (`terp-spec` on PyPI, `@terpjs/spec` on npm). That
  release adds only the resolved deployment's schema and fixtures, so the declaration's and the
  workbench's mirrors move to 0.48.0 unchanged, and the copies of the resolved deployment's
  schema and fixtures (ADR 0215) are now held to the pinned release byte for byte. A check
  report names `spec_version` 0.48.0, and a release signed on this terp-arch records Terp
  Standard 0.48.0 as the release its declaration was written against.

### Fixed

- **A generated app's conformance suite pins the Playwright whose browser its runner
  carries.** `conformance/package.json` asked for `"@playwright/test": "^1.50.0"`, so an
  install resolved to the newest Playwright on npm. Terp Studio runs the suite with the
  Chromium of one release (1.62.1), baked into its image, and a test run downloads no
  browser, so the suite found none there and every deploy failed its verification. The
  template now pins `1.62.1` exactly, and the app's Dependabot leaves `@playwright/test`,
  `playwright` and `playwright-core` alone in `/conformance`, with a comment saying why.
  Studio moves its image to a new pin together with the framework release that carries it.
  A test holds the pin exact and the comment to it, and another holds `.gitignore` over
  everything the suite writes while it runs (`node_modules`, `test-results/`,
  `playwright-report/`), so a gate that runs it leaves the checkout unchanged.
  `conformance/package-lock.json` is committed like the frontend's lock: the generated CI
  installs the suite the way Terp Studio does, `npm ci` from that lock and
  `npm install --no-package-lock` where an app has none yet, and its comment and the
  README say so. Every release moves the suite's `@terpjs/conformance` pin, and `npm ci`
  refuses the lock it left behind, so the upgrade re-locks the suite too: both recipes of
  `terp upgrade --check`, the README's upgrade block and `terp guide deployment` run
  `npm --prefix conformance install` and say to commit its lock. Tests hold every install
  of the suite in the workflow to that step, run the step with a lock and without one, and
  hold the three upgrade texts to the suite's install.
- **A late storage failure is a typed 502, not a 500.** An `OSError` from the local
  adapter's `put`, `open` or `delete` is now a `FileStorageError` (`file_storage_failed`),
  with the operation, root, key and error in `log_context` and never in the response. An
  unknown key stays a 404. An upload whose cleanup fails too keeps its own error and logs the
  cleanup's.
- **The example app can store a file in production.** Its image now makes `/srv/var/files`
  owned by the user it runs as, its production profile mounts a `files-data` volume there,
  and its `deployment.json` declares that volume with a backup policy. `prod-smoke` stores a
  file through the API and reads it back from a new container, and template acceptance stores
  and reads through the files capability instead of writing the path itself, so this kind of
  defect turns both lanes red.
- **Celery beat keeps its schedule in memory unless the app names a file.** Celery's default
  scheduler opens a schedule file under a relative default name in the working directory,
  which the production image's user cannot write, so an app that ran the documented `celery -A
  your.celery_app beat` from the backend image would stop at beat's first start; it also reads
  that file with `shelve`, which unpickles it. Where the app chose neither `beat_scheduler` nor
  `beat_schedule_filename`, `CeleryBeatScheduler.install()` now sets Celery's in-memory
  `celery.beat:Scheduler`: beat writes no file, makes no directory and unpickles nothing. The
  file was beat's cache; the schedule ledger settles each tick, and `install()` connects
  `catch_up()` to `beat_init`, so beat settles the time it was down whenever it starts. A
  scheduler or a file the app's config names is kept. At the command line `-s` alone is now
  ignored, and beat says so in a warning when it starts; pass `-S
  celery.beat:PersistentScheduler -s <path>` to keep a file, in a directory only the app's user
  can write (see the upgrade notes).
- `terp new module` generates PascalCase model and view names for compound module names.
  Names whose generated code did not compile, such as `switch`, `false` and `s`, now get
  valid code.
  The starter view uses the read schema exported by its backend in the typed-client
  example and propagates failed requests through the resource hook. Its navigation label
  and heading share a localizable title. Set its source text in the generated `title.ts`
  and translate it in each target locale in `frontend/i18n.json`. The follow-up commands
  use the chosen Python package and the project’s checked-in architecture budget, and the
  gate command the generated README and AGENTS.md teach passes that budget too. A
  `--package` that is not a top-level Python import package, such as a path, a dotted or
  hyphenated name or a keyword, is now refused before any file is written; the modules
  generated for one did not import.

- **`grant-runtime` refuses a role name that ends in a line break.** Its pattern was matched
  with `re.match`, whose `$` also matches before a trailing newline, so `"terp_rt\n"` reached
  the server, which refused it as a role that does not exist. The whole name is matched now,
  by `grant-runtime` and `check-roles` alike, before anything connects.
- **`sign` refuses a layer that writes through a symbolic link.** An engine follows a link on
  an entry's way and writes the entry where the link points: a layer holding a link `opt/t` to
  `/srv/app/modules/notes/migrations/versions` and a file `opt/t/b2.py` puts `b2.py` among the
  app's revisions. `sign` filed each entry under its own name, so it held `/srv` to the tree,
  and listed the migration histories, without that file. It now refuses such an entry by name,
  with the link it passes through, whether the link is in the entry's own layer or in one
  below. A layer an image builder writes records each file where it lies, so it holds no such
  entry.
- **`canonical()` refuses what JSON readers do not read back alike.** Every release document
  `sign` and `promote` write (the manifest, the SBOMs, the envelope) is now refused at an
  integer past ±(2^53 - 1) and at objects or arrays nested deeper than 64, the document itself
  the first, beside a float as before. Past those bounds readers disagree: one that holds
  numbers as doubles rounds such an integer, and nesting limits differ by parser, so the
  program that deploys a signed document could read another value than the one signed, or none.

- **`sign` no longer records an answer it cannot read as a clean package.** A result of `[]`,
  `""`, `0` or `{"vulns": {}}` was read as "no advisory", and an id of `"7"` or `""` was
  recorded as one, so a signed manifest could say a package was clean when the database had
  answered something else. Such an answer, `null` included, is now refused by name, and
  `sign` refuses rather than signs.

### Upgrade notes

- `copier update` pins `@playwright/test` to `1.62.1` in `conformance/package.json` and adds
  the Playwright ignore to the `/conformance` block of `.github/dependabot.yml`. Run
  `npm --prefix conformance install` and commit `conformance/package-lock.json`; a Terp Studio
  that installs the suite runs it as part of the update. An app that already pinned `1.62.1`
  merges the pin cleanly, and an ignore it added by hand with the same three lines merges too;
  only a comment it wrote above them meets the template's, once: keep the template's. An app
  rendered before 0.35.0 also
  gains `/conformance/test-results/` and `/conformance/playwright-report/` in `.gitignore`; a
  line it added for the same paths can go.
- **An app rendered before template 0.35 that uses the files capability refuses to start
  outside `ENVIRONMENT=local` on this release** until its image makes the storage root
  writable (ADR 0218). Before, it started and failed every upload with a 500. Terp Studio shows
  the refusal at release verification, before production. Re-render the scaffolding (`copier
  update`; the volume comes only when the recorded `use_files` answer is true, so where it is
  false run `copier update --data use_files=true`), or add `&& mkdir -p /srv/var/files &&
  chown appuser /srv/var/files` to the `RUN useradd` line of `Dockerfile.prod`, and a
  `files-data:/srv/var/files` volume on `api` in `docker-compose.prod.yml` with `files-data:`
  under its top-level `volumes`. A volume an older image created is owned by root: chown it once
  (`docker compose -f docker-compose.prod.yml run --rm --no-deps --user root api chown 10001
  /srv/var/files`). `uv run --frozen terp maintenance` names the case. A composition root
  registers its storage profiles before it calls `create_app`: one registered later is not
  probed. A local profile on a read-only mount refuses the start outside local too; there is
  no read-only profile to declare yet (ADR 0218 names the route).
- Every `create_app` in a process that imports the files capability now creates each local
  storage profile's root if it is missing: for the default profile, `./var/files` relative to
  the working directory. In a checkout that is an empty directory, which the template's
  `.gitignore` already ignores (`/var/`).
- **An app that runs Celery beat with `-s <path>` now gets beat's in-memory scheduler and no
  schedule file**, where its config names neither `beat_scheduler` nor
  `beat_schedule_filename` (`CeleryBeatScheduler.install()`, ADR 0218). `-s` alone is ignored:
  beat reads and writes no file, logs a warning at start that names the file, and its banner
  shows `. scheduler -> celery.beat.Scheduler` with no `. db ->` line. To keep a file, pass `-S
  celery.beat:PersistentScheduler -s <path>` or set `beat_schedule_filename`, in a directory
  only the app's user can write, because beat unpickles that file. A tick beat missed while it
  was down is settled at start by each schedule's misfire policy: `install()` connects
  `catch_up()` to `beat_init` itself, so the app needs no Celery import and no escape marker of
  its own for it. An app that wired `catch_up()` itself can drop that line and its marker;
  running it twice settles nothing twice.
- `copier update` adds `terp-cap-egress` to the `dev` group of `pyproject.toml`; run `uv sync`.
  An app that does not re-render can add `"terp-cap-egress==0.43.0"` to that group by hand.
- `sign` now refuses a release whose migration histories it cannot list, where it signed it
  before. The likeliest causes: a revision that sets `depends_on`, a revision id holding a
  character other than a letter, a digit or `_`, an app module whose name holds an upper-case
  letter, and a capability installed editable. Each refusal names the file and the change.
- A deploy tool that reads a declaration by the Terp Standard release it was written against
  must carry 0.48.0 before it reads a release signed on this terp-arch. The declaration's
  schema in 0.48.0 is 0.47.0's, byte for byte.
- Re-run `terp migrate grant-runtime <role>` after upgrading (with `--owner-role` where
  another role runs `migrate`), so the routines already in the app's schemas are revoked
  from `PUBLIC`. A statement the runtime role runs that reaches one of the app's
  own functions is then refused with `permission denied for function …`, wherever the call
  sits: in the statement, a view, a column default, a generated column, an index
  expression, a check, a policy, or a trigger function (the trigger itself still fires).
  Grant that function to the runtime role by hand (`GRANT EXECUTE ON FUNCTION
  <schema>.<name>(<args>) TO <role>`), which a re-run keeps; this release does not grant it.
  A routine in those schemas that `PUBLIC` may execute and the running role may not revoke
  (another role owns it) makes `grant-runtime` refuse until it runs as that owner, or the
  routine is given to the migration owner.

## 0.42.0 — 2026-11-11

### Security

- **An app compares the routes it serves with `authz-surface.json` before it serves (ADR
  0212).** The `authz-surface` check judges an app by running it, so code written to fool it
  could show the check a narrower app than the one it serves: notice that it is being
  inspected, and leave a route out or loosen a policy only then. The check reported that
  nothing widened, and the deployed app served more. `create_app` now reduces the routes it
  just composed with the reduction the check uses and compares them with the record in the
  working directory, after route registration is frozen. Outside `ENVIRONMENT=local` any
  difference is a `BootError` that names the first five differences, widenings first, and
  both ways out; so is a route the record cannot hold and a record that cannot be read. In
  local development the same difference is a warning. An app with no record is not
  compared, and says so in its log outside local, as it says when the record matches.

  The production image the deployment generator writes copies the record to `/srv`, and
  `terp release sign` holds that file to the tree's. It refuses an image that lacks the
  record when the tree holds one and the image's own Dockerfile copies it, so a line in
  `.dockerignore` cannot turn the comparison off. The comparison costs 1.1 ms on the
  reference app (41 endpoints).

  What this does not stop is code that sets out to defeat the comparison from inside the
  app's own process: changing the working directory before it composes, removing the
  record, replacing the comparison. Each is visible in the diff.

### Added

- **A rule: app code does not replace the framework's own functions (ADR 0213).**
  `no_framework_patching` refuses the statements that put something else in the place of a
  function of `terp`, or of `fastapi` and `starlette`, whose route table the framework
  reads: an assignment to or a deletion of an attribute reached through an imported name
  (a module's function, a class's method, a function's `__code__`, the settings object),
  the same through `sys.modules`, `importlib.import_module`, `__dict__` or `vars()`, a
  module swapped in `sys.modules`, `setattr` and `delattr`, and `mock.patch`. One such
  statement turns off a check that runs the framework's code, the startup comparison above
  among them, with every other check still green. It follows a name through plain
  assignments in the file, holds for an app and a companion alike, and does not read
  `tests` directories, where replacing a function is how a test is written. It ships with
  its catalog entry, six violation and two compliant corpus cases, its residuals, its rule
  page and its recipe in `terp guide capability`.

### Changed

- **The authorization surface belongs to `terp-core`.** `terp.core.authz_surface` holds the
  record's name, the reduction, the walk over the composed route table and the startup
  comparison; `terp.core.authz_changes` holds the sentences that name each difference.
  Both were in `terp-cli`, which keeps the verdict `terp verify` gives and the access graph
  `terp inspect access` prints. The rule `module_list_is_unconditional` records the startup
  comparison as its runtime half, where it recorded one as deferred.

### Upgrade notes

- **A deployed app whose `authz-surface.json` does not match the routes it serves no longer
  starts,** once its image carries the record. Write the record in the same change as the
  routes it describes, which `terp verify` already requires:
  `terp inspect access --app app.main:build --format surface > authz-surface.json`. Write
  it where the app is developed: outside `ENVIRONMENT=local` that command meets the file
  the shell just emptied, and refuses.
- **`Dockerfile.prod` changed, so `terp verify` reports it as not the render** until it is
  rendered again (`terp deployment render`, or `copier update`). An app that keeps a
  Dockerfile of its own adds `COPY authz-surface.json ./` after its source roots to get
  the comparison; without it the image starts as before.
- **A release whose image carries the record needs a signer of this release or later.** An
  older `terp release sign` refuses `/srv/authz-surface.json` as a file it holds to
  nothing.
- **App code that replaces a function of `terp`, `fastapi` or `starlette` outside its tests
  now turns `terp check` red** (`no_framework_patching`). Use the seam the framework gives
  for it: a `create_app` parameter, a `ModuleSpec`, a registered predicate.
- **`terp.cli.authz_changes` is gone:** import `authority_changes` from
  `terp.core.authz_changes`. `SURFACE_ARTIFACT`, `authz_surface`, `render_authz_surface`
  and `read_baseline` are imported from `terp.core.authz_surface`.

## 0.41.1 — 2026-11-11

### Security

- **The `authz-surface` check sees a route that was kept out of the OpenAPI document (ADR
  0139).** The check refuses a route the access graph cannot place, and it found those by
  comparing the graph with `app.openapi()`. A route declared with `include_in_schema=False`
  is not in that document. So a public route on a router included inside a module's router,
  declared that way, was served to an anonymous request while the check reported that the
  surface matched: the second of the three widenings 0.41.0 closed, open again by one
  keyword. The graph is now reconciled against the composed route table, the one the router
  answers from, so such a route is red like any other the graph cannot place. A WebSocket
  route, a plain route and a mount on a nested router, none of which the document ever
  listed, are red the same way. `terp inspect access` lists all of them under
  `omitted_routes`, and a schema-hidden route on the app itself under `kernel_routes`.

  An app that pins its surface and passed on 0.41.0 may turn red on this release: that is a
  route the check could not see before. Declare it on the module's own router.

### Added

- **`CorsPolicy.from_environment()`: the browser origins an API allows are each
  environment's own (ADR 0210).** `BACKEND_CORS_ORIGINS` never allowed anything: it was read
  only to refuse `*`, while the allowlist came from `CorsPolicy.allow([...])` in source. An
  origin an operator or a deploy tool wrote there was accepted without a word and refused by
  the browser. A control plane that declares `CorsPolicy.from_environment()` now takes its
  allowlist from that variable when the app is composed. An environment that names no origin
  serves no cross-origin access. An entry that is not an origin as a browser sends one (a
  path, a trailing slash, an upper-case host, `*`) refuses the boot in every environment and
  names the form it should take, because the comparison is exact and such an entry would
  never match.

  The template declares it, with and without a frontend, so a new app behaves as before
  where the variable is empty, and a deploy tool's per-environment origins take effect with
  no change to the app. An existing app adopts it by changing its `cors=` line or with
  `copier update`. An app that declares its CORS in source and has the variable set gets
  one warning at boot that the control plane does not read it. `terp inspect control-plane`
  shows the fourth mode, `from-environment`.

- **A rule: the modules an app mounts do not depend on a setting (ADR 0211).**
  `module_list_is_unconditional` follows the list handed to `create_app` back through the
  file that builds it and refuses each place it is decided under a condition: a conditional
  expression among its elements, an `append` under an `if`, a filtering comprehension, a
  helper that returns it under a condition, and the same through a parameter to the
  function's callers. A module mounted only where a setting is present is served in one
  environment and unseen by the access check in another, so the record a reviewer approved
  was not the surface deployed. The rule ships with its catalog entry, five violation and
  two compliant corpus cases, its residuals, its rule page and its recipe in
  `terp guide capability`. Its runtime half, a comparison at startup of the composed routes
  with the committed surface, is recorded as deferred and waits for a decision.
- **The OIDC routes can be mounted with no provider (ADR 0211).**
  `build_oidc_module(providers, resolver, allow_no_provider=True)` builds the same two routes
  with an empty provider list, and each answers `SsoNotConfiguredError`: 503, code
  `sso_not_configured`. Without the keyword an empty list is still refused at construction.
  The template and the example app build their SSO module this way, in every environment.

### Changed

- **On terp-spec 0.46.0.** Both pins move: `terp-spec` in `pyproject.toml` and `@terpjs/spec`
  in `@terpjs/eslint-boundaries`, with `terp.arch.SPEC_VERSION`, the JS `SPEC_VERSION` and
  both mirrors' `SPEC_RELEASE`. 0.46.0 changes no schema. Its deployment fixtures name five
  more refusals every reader of `deployment.json` is held to, and their corpus cases land
  here with the pins (`deployment_declaration_is_readable`, violation-51 to violation-55): a
  recipe keyed by something that is no unit id, in two spellings; a key written twice in one
  object; a number that is not finite; and a static site whose health path is not
  `/healthz`. The reader already refuses all five; the cases are what holds it, the runner
  and Studio to the same field and the same words. A release made with this version names
  terp-spec 0.46.0, so the runner must carry that release before an app pins this one.
- **A generated app's production images build on the bases as rebuilt on 5 November.**
  terp-arch's base-image table moves `python:3.14-slim` and `node:26-slim` to the digests
  their tags name now. Both are rebuilds of the same versions, Python 3.14.10 and Node.js
  26.13.0, so what moves is the Debian layer under them. The digest the nginx base's tag
  names has not moved, and uv stays at 0.13.7. The template's two production Dockerfiles
  are written from the table again, and the signer image moves with the Python base. An app
  on `"build": "generated"` takes the new digests with `terp deployment render`.

### Fixed

- **A release builds from the Dockerfile compose would build from (ADR 0187).** Compose
  resolves `build.dockerfile` against the build context. For an app whose own profile lies in
  a subdirectory, `terp release` joined the context to the profile's directory a second time:
  with `deploy/docker-compose.prod.yml` building from `..`, it named
  `deploy/Dockerfile.prod` where compose builds from `Dockerfile.prod`. It now resolves the
  path as compose does. A profile at the project root, which is what the generator writes,
  was never affected.
- **An app that refuses to boot is the `authz-surface` check's red answer, not a traceback
  (ADR 0209).** The check named an app it could not compose only when the import failed. A
  factory that `create_app` refused, or an app `create_app` never composed, left a traceback
  instead: non-zero, but with no `authority_state` in the JSON, so a tool had nothing to
  show a person. Every failure to compose is now `unseen` with one `not_composed` entry that
  names the exception and its text.

- **`deployment.json` holding `NaN` or an infinity is refused, as terp-runner refuses it
  (ADR 0187).** The strict parse 0.41.0 added refused a key written twice and nothing else.
  Python's parser also reads `NaN`, `Infinity` and `-Infinity`, which are not JSON, so a
  size of `NaN` cores passed `terp check` and `terp promote` and was refused at the deploy.
  Each is now `deployment.json is not strict JSON`, naming the constant.

- **A deployment refusal never carries a name from a file raw or whole (ADR 0187).** 0.41.0
  escaped a key or a value in a finding, and four places still wrote file text as it stood:
  the path of a deploy-policy key under an odd key, the web units a recipe refusal lists,
  the development compose file `workbench.json` names, and the key of a duplicate-key
  refusal, which was escaped but written at its whole length. Each is now written plainly
  when it is an ordinary name, and otherwise as ASCII JSON cut at 64 characters, so neither
  an escape sequence nor a megabyte of text reaches a terminal or a CI log. A dot inside a
  key above a policy key is no longer read as a deeper step. The escaping of a quoted value's
  U+007F to U+009F and the 64-character cut of a key in a path, both in 0.41.0, had a test
  that could not fail; they have ones that do.

- **A deployment refusal quotes the file's value whole (ADR 0187).** The quoted value was
  recovered by cutting the validator's own sentence at `(allowed: ` or `, which does not
  match`. A value that holds those words was cut there instead, so
  `"build": "x (allowed: anything)"` was reported as `build is "x`, a value the file does not
  hold, in a quote that never closed. The value is carried beside the sentence now.

- **A web image's SBOM is read from the lock its Dockerfile copies (ADR 0187).** 0.41.0 said
  it read "the lock that image installs" and chose it by position: beside the Dockerfile,
  else at the root of the build context. Under `"build": "own"`, a Dockerfile kept apart from
  its lock took any other lock at the context root, and `sign` signed that lock's packages as
  the image's SBOM. `terp release` now reads which `package-lock.json` the Dockerfile copies
  from its build context. It refuses a Dockerfile that copies two, or one the commit does not
  hold, and falls back to position only when the Dockerfile names none, where two candidate
  locks are refused instead of the first being taken. The refusal no longer says to run
  `npm install`, which writes an empty lock where no `package.json` stands. A generated app's
  plan is unchanged.

- **The static site's check says why it refuses a URL that names a host (ADR 0198).** A
  stylesheet, script, image or other load written as a full URL was refused as coming "from
  another origin, which the policy refuses", and 0.41.0's upgrade note said the policy
  already refused each such page in the browser. Neither is true of a page that links its own
  files by their full URL, as a generator does once a site URL is configured: the policy's
  `'self'` admits those. The build still refuses them, because it cannot know its own host,
  and the refusal now says so: "a URL that names a host, which the policy refuses unless the
  host is the site's own, which the build cannot know". The remedy is unchanged: load the file
  by its path.

- **A static site's port is taken only on the site unit it names (ADR 0198).** The escape
  audit's fixed list names the port's shape, `${WEB_PORT_<UNIT>:-23101}:8080`, and accepted it
  on any service, any number of times. A carried profile whose api published itself on a
  site's variable passed `terp promote`, and a deploy that sets that variable for the site
  would have opened the api on it. The audit now takes the entry only on the service of a
  unit the `static-site` recipe builds, as that unit's own variable, once. terp-runner's
  audit is bound the same way in its own change.

- **A profile's command or image in a refusal is escaped and cut (ADR 0187).** The truth
  rule quotes the profile's command, and the image a service runs, as their author wrote
  them: a control character in either reached the terminal, and a long command its whole
  length, twice in one message. Both are now written with control characters escaped and
  cut at 256 characters.

### Upgrade notes

- **`terp release` refuses a web image whose lock it cannot name.** Under `"build": "own"`, a
  web image whose Dockerfile copies no `package-lock.json` by name, in a commit that holds one
  beside the Dockerfile and another at the root of its build context, was released with the
  first of the two. It is refused now. Make the Dockerfile copy the lock it installs by name
  (`COPY frontend/package.json frontend/package-lock.json ./`). An app on
  `"build": "generated"` is not affected.

- **An app whose module list is conditional turns red.** `module_list_is_unconditional`
  refuses a module added to `create_app`'s list under a condition, which is how the template
  mounted its SSO routes until this release (`if oidc_module is not None:
  modules.append(oidc_module)`). `copier update` brings the new form. By hand: build the
  module in every environment, with `allow_no_provider=True` for the OIDC one, and name it
  in the list. The app then serves two more public routes where no provider is configured,
  each a refusal, so write its `authz-surface.json` again once
  (`terp verify --only authz-surface --profile full` names the command).

## 0.41.0 — 2026-11-10

### Security

- **The `authz-surface` check no longer passes what it cannot see (ADR 0139).** Three
  widenings each left the diff empty while an anonymous request was served:
  - a public route registered ahead of a guarded one at the same method and path, because
    the router answers with the first route and the diff compared the last;
  - a public route on a router included inside a module's router, which the access graph
    lists under `omitted_routes` and the surface dropped;
  - a lowered read tier on a route that serves both GET and POST, because the graph judges
    one method per route and a module's `policy` was never compared.

  In a tree that commits `authz-surface.json`, each is now red: a route the graph cannot
  place, a method and path two routes serve, and a change to a module's `policy` or
  `access` (whether it takes per-module roles, ADR 0121). A difference no line names is
  reported whole instead of passing as no change. An app the check cannot compose is red
  too; it was a skip, so every change passed for as long as the app failed to import. A
  tree with no baseline still skips with the command that writes one.

- **A file under `/assets/` carries the security headers a page does.** In the static site's
  server configuration (ADR 0198) and in the template SPA's `frontend/nginx.conf`, `/assets/`
  sets its own `Cache-Control`, and nginx then drops every `add_header` the location would
  have inherited. So an asset was served with no content security policy, and an SVG under
  `/assets/` that holds a `<script>` ran it when opened on its own. `/assets/` now repeats the
  policy, `nosniff`, `Referrer-Policy`, `Cross-Origin-Opener-Policy` and `Permissions-Policy`
  beside its `Cache-Control`; on a script or a stylesheet they cost nothing. A test reads each
  configuration as nginx reads it and holds every location that serves a file to the whole
  set, and the release lane asks a built site for an SVG's headers.
- **The generated SPA image serves only its bundle, and no nginx server names its version.**
  `frontend/Dockerfile.prod` copied the bundle over the base image's html directory, which
  keeps every page the bundle does not overwrite, so `/50x.html` answered 200 with nginx's own
  page and its inline style. The image now removes the base image's pages first, so that path
  is the SPA's document like any other, and the image ends as the `nginx` user it ran as. It
  also writes `server_tokens off` into a `conf.d` file the base image's `nginx.conf` includes
  in its http block, so no `Server` header or error page nginx writes names its version,
  however old an app's own `frontend/nginx.conf` is, unless that file turns it back on with
  `server_tokens on` in its server block, which wins there. The static site's server and the
  template SPA's `frontend/nginx.conf` say `server_tokens off` too. The release
  lane builds the SPA image on an engine and asks it, with the template's config and with one
  from before the setting.
- **A web image's SBOM is read from the lock that image installs, under `"build": "own"` too
  (ADR 0187 decision 6, amended).** The release jobs chose a web image's npm lock by the
  `generator.recipes` word, which the reader refuses beside `own`. So under `own` every web
  image was planned with `frontend/package-lock.json`, and a site built by the app's own
  Dockerfile was signed with the SPA's packages as its SBOM, and scanned as them. Where that
  lock was missing, `sign` signed an SBOM that listed no package, and the manifest recorded
  `site/package-lock.json` whenever the file existed, whatever the images were built from. Now
  each web image's lock is the `package-lock.json` beside its Dockerfile, else the one at the
  root of its build context; the plan refuses a web image with neither, naming both paths and
  `npm install` as the remedy, and `sign` refuses rather than describe an image from nothing.
  The manifest records exactly the planned locks under `inputs.locks`, and their hosts under
  `fetches.npm`. A generated app's two web Dockerfiles stand beside the two locks they install,
  so its plan, manifest and SBOMs are what they were: the existing release tests pin them
  unchanged.

### Added

- **A new app pins who can reach what, and the check names each widening (ADR 0209).** The
  template's `pyproject.toml` carries `[tool.terp.verify] pinned = ["authz-surface"]`, and
  with that line a missing `authz-surface.json` is red, naming the command that writes it
  from the composed app. The README's setup writes it, and template acceptance writes it on
  every variant and then holds the render to it. The template ships no copy of the surface:
  a hand-kept one would describe it rather than derive it.

  The `authz-surface` check now labels every change a widening or a narrowing. A change is a
  narrowing only when the guard's replayed answers prove nobody gains reach. A `grant`
  answer reaches whoever holds the permission, so a new endpoint only a grant opens is a
  widening. A module's policy is judged tier by tier, a module that starts taking per-module
  roles widens, the role ladder widens however it moved, a permission's floor widens only
  when it fell, and a difference no entry names widens. The text lists each change under
  `widens:` or `narrows:`.

  `terp verify --format json` adds three fields to the check's result, so a tool can ask a
  person about widenings alone: `authority_state` (`not_pinned`, `missing`, `unseen`,
  `changed` or `matches`), `authority_changes` (one entry per change, with the module, the
  methods and path, the operation's label, the rungs that gain or lose reach, `anonymous`
  for a public endpoint, the permissions with their labels, the sentence and `widens`), and
  `authority_unseen` (what the check cannot see, which is code to fix and never a change to
  approve).

### Changed

- **`dependency-audit-npm` runs as `terp verify --profile full --only dependency-audit-npm`**
  in the verify manifest, like the other checks with a runner of their own. Its scope and the
  `locks` check's gain what decides which locks they hold: every profile (`**/*.yml`,
  `**/*.yaml`) and every `package.json` and `package-lock.json`. The profile is
  part of the command because `terp verify` defaults to `quick`, which does not hold the
  check: written without it, the command exited 1 ("names no check of profile 'quick'"). The
  same was true of `authz-surface` and `api-docs-drift` before this release, and their
  commands now name `full` and `release`. A test parses every manifest command and dry-runs
  each `terp verify` one with `--list`, so a command that cannot run as written fails the gate.
  A driving tool that pinned the old commands reads them again.

### Fixed

- **An unreadable `authz-surface.json` is a red check, not a crash.** An empty file, which
  a failed `> authz-surface.json` leaves behind, raised a traceback out of `terp verify`. It
  is now red, and says to restore the committed file: writing it again would accept
  whatever the app serves now.

- **`deployment.json` with a key written twice in one object is refused.** The gate kept the
  last value, as Python's JSON parser does, and terp-runner refuses the file as not strict
  JSON, so an app could pass `terp check` and then be refused at deploy, or be judged on a
  value the deploy never read. `terp check` and `terp promote` now parse the declaration
  strictly (`terp.arch.deployment.files.loads`) and name the key: "deployment.json is not
  strict JSON: the key "build" appears twice in one object (allowed: one JSON object, each
  key once)".
- **A deployment-declaration refusal names what its field allows in the words the shared
  fixtures state.** terp-spec's `deployment-declaration.fixtures.json` names, for each
  violation case, the field and the values it allows, and terp-runner's messages carry both
  word for word. 49 of the framework's 77 messages carried the field only: a pattern was
  quoted as a regular expression, a choice read "generated, own", and several refusals of
  the truth and render rules said less than the fixture. Every one now carries the
  fixture's words, and `test_deployment_fixtures` holds the message that names the field to
  them, as terp-runner's suite does. The sentences live in `terp.arch.deployment._words`. A
  tool that matched the old wording of a message reads it again.
- **A key or value holding a control character is written escaped in a finding.** A
  declaration key such as `"x\u001b[31m"` reached the terminal and the CI log as written. A
  key outside letters, digits, `_`, `$` and `-` is now written as ASCII JSON in its path
  (`units["a b"]`), as terp-runner writes it, and a value's U+007F to U+009F are escaped
  with the rest. This covers `workbench.json`'s refusals too, which share the reader.

- **The template SPA's nginx starts on a host whose kernel has no IPv6.** Its
  `frontend/nginx.conf` listened on `[::]:8080` as well, and nginx stops at start where the
  address family is missing (`socket() [::]:8080 failed (97: Address family not supported by
  protocol)`, measured). It listens on `8080` alone, as the static site's server already does:
  a port compose publishes reaches the container over its IPv4 address.
- **A static site's unit declares the health path its image answers, or none.** The generator
  serves and probes the site on `/healthz` whatever the unit says, while a deploy tool waits on
  the `healthPath` the unit declares, so a site unit that declared another path was a deploy
  that never turned ready. The readable rule now refuses it: `units[<n>].healthPath is
  "<path>", and generator.recipes.<unit> builds the unit with "static-site", whose image answers
  its health at /healthz alone (allowed: /healthz, or no healthPath)`, with the remedy to
  declare `/healthz` or leave the field out. `terp.arch.deployment.reader.RECIPE_HEALTH_PATHS`
  holds the path for each recipe, the site's nginx takes it from there, and a test ties the
  table to the recipes the schema allows. A new corpus case, `readable` compliant 14, passes
  `/healthz`; the refused form is held by a test until terp-spec's deployment fixtures name a
  violation case for it.
- **The static site's build-time check finds much more of what the site's policy breaks (ADR
  0198).** It passed a `javascript:` URL spelled with character references (`&#106;avascript:`,
  `javascript&colon;`, `java&Tab;script:`), an `<iframe srcdoc>` holding a script, markup inside
  SVG it read as raw text (`<svg><title><a onclick>`, `<svg><noscript>`), an attribute after
  `/ =` (`<img src=x b / = onerror=...>`), an SVG animation that sets `href` to a `javascript:`
  URL, a script or stylesheet from a `data:` URL, an image or media from another origin, and
  every file but `.html` and `.htm`. It now reads a tag's attributes by the HTML tokenizer's
  states, decodes character references before it judges a value, reads a `srcdoc` as a page of
  its own, follows SVG and MathML content in and out by the tree builder's rules for it, and
  reads `.shtml` files and, as XML by namespace, `.xhtml`, `.svg`, `.xml`, `.rss`, `.atom`,
  `.kml` and `.xspf` files. It refuses a `javascript:` URL in any attribute that holds a URL, an
  SVG animation or a refresh to one included; a `<base href>`, an `<object>` or `<embed>`; a
  form that submits to another origin; and a load from another origin or a `data:` URL of a
  script, stylesheet, frame, image, media, SVG `use`, icon, manifest or preload (an image or an
  icon may be a `data:` URL, as `img-src` allows). It refuses what it cannot read: an XML
  file's internal DTD subset, whose entities a browser expands, and a symbolic link under
  `dist/`, which nginx follows wherever it points. It reads no CSS and nothing a script
  fetches. Each refusal names the file, its first such tag and what to change, a build that
  wrote no `dist/` is named with its remedy instead of a Node stack trace, and a page of forty
  thousand comments, which 0.40.0's check read in about twenty seconds, takes a twentieth of
  one. It still uses Node's built-ins alone. ADR 0198 records that the check sits behind the
  policy: the policy is the control, the check is a finder, and a page it passes is no promise
  and no reason to loosen the policy.
- **The gate reads the npm locks the release jobs read (ADR 0198).** The release jobs read
  `site/package-lock.json` for a static site's image, and under `"build": "own"` the lock beside
  each web image's Dockerfile or in its build context, while `terp verify --only locks` asked
  only about `uv.lock` and the frontend's lock, and `dependency-audit-npm` audited only
  `frontend/`. Both now hold the generator's two locks (`terp.cli.release._locks.NPM_LOCKS`)
  and every lock the release plan finds for a web image, by the plan's own rule asked of the
  files on disk (`terp.cli.release._plan.web_npm_locks`), and a test holds that set to the plan
  of the same commit. So `locks` asks `npm --prefix site ci --dry-run --offline
  --ignore-scripts` wherever `site/package.json` exists, and the same of an own app's `www/` or
  `docs/` lock, naming `npm --prefix <dir> install` as the fix; the audit runs `npm audit
  --audit-level=high` in each workspace, with a first line that names every lock and its
  verdict. Each lock is held
  where its `package.json` exists, as `locks` decides, so a `site/` of pages with no
  `package.json` has nothing to audit: an API-only app's audit is still not applicable, and a
  site-only app's is a verdict on its site.
- **`terp promote` reads a release declared against an older Terp Standard release
  defensively (ADR 0187 decision 6, amended).** It reads every release up to its own with the
  one schema its `terp-arch` holds, and it never read `inputs.spec.schemaSha256`. Now, when the
  release the manifest names is its own, the recorded hash must be the SHA-256 of the schema it
  holds, the hash `sign` records of the pinned wheel's; and when the release is older, a carried
  declaration that uses a word that release does not have is refused, since the newer schema
  would honour what the release's own reader refuses. One table in `terp-arch`,
  `terp.arch.deployment.standard.WORDS_SINCE`, maps each word added after terp-spec 0.40.0 to
  the release that introduced it (today `generator.recipes`, 0.45.0). A test holds the table's
  generator words to the generator block the reader reads, and that block alone: a word added
  elsewhere in the schema has no test to hold it there. `standard.schema_sha256()` and
  `standard.words_newer_than()` are the two answers promote asks. A release `sign` signs at
  promote's own release reads back, which a test now shows end to end.

- **`terp release` refuses a service built from outside the checkout, where it raised.** Being
  readable refuses a declared unit's build path that leaves the checkout, but reads no service
  the declaration does not name, and the plan resolved such a service's context or Dockerfile
  against the checkout and ended in a traceback. Such a service is now refused with the rule it
  breaks (allowed: a build context and a Dockerfile inside the checkout). `terp verify --only
  locks` and `dependency-audit-npm`, which read the plan's locks, skip it and hold the locks of
  the images built inside.

### Upgrade notes

- **`copier update` brings the pin.** An app that takes this release's template gets
  `[tool.terp.verify] pinned = ["authz-surface"]`, and its `terp verify --profile full` is
  red until the baseline is written once:
  `uv run terp inspect access --app app.main:build --format surface > authz-surface.json`,
  then committed. Upgrading the packages alone changes nothing for an app without the line.
  An older `terp verify` refuses the key, so take the template and the packages together.
- An app that commits `authz-surface.json` and includes a router inside a module's router
  now fails `terp verify --profile full --only authz-surface` until that route moves onto the
  module's own router. So does one that serves a method and path from two routes.

- **A generated app with a static site takes the new `site/Dockerfile.prod` with
  `terp deployment render`,** and `terp verify --only generated` is red until it does. An
  SPA's `frontend/nginx.conf` is the app's own file: give its `location /assets/` block the
  five headers its `location /` block carries, as the template's now does.
- **Remove `listen [::]:8080;` from your own `frontend/nginx.conf`,** as the template's now
  does, so the image starts on a host without IPv6. If your file sets `server_tokens`, keep it
  inside its `server` block: the image now sets it at http level, and nginx refuses a second
  one there (`"server_tokens" directive is duplicate`). An app on `"build": "generated"` takes
  the new `frontend/Dockerfile.prod` with `terp deployment render`, and `terp verify --only
  generated` is red until it does.
- **`terp release` refuses a web image with no npm lock beside its Dockerfile or at the root
  of its build context,** where it used to sign an SBOM that listed no package. An app on
  `"build": "own"` whose web Dockerfile installs a lock from anywhere else moves the lock or the
  Dockerfile. That includes a web image that installs nothing from npm, such as one whose own
  Dockerfile copies pages built elsewhere into nginx: this release has no way to declare such an
  image, so `terp release` refuses it. A lock no image installs is no longer recorded in the
  manifest.
- **A `web` unit that names `static-site` and declares a `healthPath` other than `/healthz` is
  refused** by `terp verify --only deployment`, the release jobs and `terp promote`. Declare
  `"healthPath": "/healthz"` or drop the field.
- **A site whose pages passed 0.40.0's build-time check can be refused by 0.41.0's,** for a
  form the check did not read before: a script, stylesheet, frame, image, media, icon, manifest
  or preload from another origin, a form that submits elsewhere, an `<object>`, `<embed>` or
  `<base href>`, or markup in an `.xhtml`, `.svg`, `.xml`, `.rss`, `.atom`, `.kml` or `.xspf`
  file. The policy already refused each in the browser; the build now says so. It also refuses
  an XML file whose `<!DOCTYPE>` declares an internal subset, as some SVG exporters write one,
  and a symbolic link under `dist/`, neither of which it can read: write each entity's text in
  place and drop the subset, and have the build write the file itself. Each line names what to
  change.
- **An app with a `site/package.json` has its site's lock held by `terp verify --only locks`
  and audited in the `full` and `release` profiles.** The audit goes through the same npm seam
  as the frontend's, so run `npm --prefix site ci` where the gate runs, as for `frontend/`.
- **`terp promote` refuses a release named as its own Terp Standard release that records
  another schema's hash, and an older release whose declaration uses a word that release does
  not have,** each before it pulls or starts anything, with the remedy to cut the release again
  with a toolchain at the right release.

## 0.40.0 — 2026-11-08

### Added

- **A static site, built from a recipe the framework owns (ADR 0198).** Under `"build":
  "generated"`, a `web` unit that `generator.recipes` names `static-site` is built from
  `site/` with no Dockerfile of the app's own:

  ```json
  "generator": { "recipes": { "site": "static-site" } }
  ```

  The generator renders `site/Dockerfile.prod`, a fourth generator-owned file held byte for
  byte like the other three. Stage 1 installs exactly `site/package-lock.json` with `npm ci
  --ignore-scripts` and runs `npm run build` with no network, no build argument and none of
  the app's environment. It then refuses any page under `site/dist/` with an inline script, a
  `<style>` element, a `style` or event-handler attribute or a `javascript:` URL, naming the
  file and its first such tag: the policy refuses each in a browser, where a page breaks with
  nothing in any log. Stage 2 serves `site/dist/` from a non-root nginx whose server
  configuration the render carries: the template SPA's headers and content security policy,
  real pages with no SPA fallback, no `/api` location, and `/healthz`. The site is published
  on `WEB_PORT_` and its unit id (`${WEB_PORT_SITE:-23101}:8080` for unit `site`) as
  `<project>-site-prod`, tagged per release like the other images. The generator's fixed list
  of interpolations gains those two scalars, so `terp promote` audits a site's profile.
- **What the generator renders and refuses for a site.** One SPA and one site render
  together, and a site alone renders too: the api then publishes `API_PORT`, as with no web
  unit. Two SPAs, two sites, or a site without `site/package-lock.json` are refused, each
  naming `"build": "own"` as the way out. The readable rule refuses a recipe key that names no
  `web` unit, and lists the web units declared. A recipe outside the set is refused by the
  schema. New corpus cases: `readable` violations 48 to 50 and compliant 13, and `render`
  violations 8 to 10.
- **The release jobs read the site's lock.** They treat `site/package-lock.json` for the site
  image as they treat the frontend lock for the SPA's:
  - `terp release` refuses it when it takes a package from a path;
  - the manifest records it under `inputs.locks`, and its hosts under `fetches.npm`;
  - `sign` builds the site image's SBOM from it.

  `terp deployment render` writes `site/Dockerfile.prod`, and removes it when no unit names
  the recipe. `terp verify --only generated` holds it to the render, and the signer tells the
  pinned generator whether `site/package-lock.json` exists.

### Changed

- **On terp-spec 0.45.0.** Both pins move: `terp-spec` in `pyproject.toml` and `@terpjs/spec`
  in `@terpjs/eslint-boundaries`, with `terp.arch.SPEC_VERSION`, the JS `SPEC_VERSION` and
  both mirrors' `SPEC_RELEASE`. 0.45.0 adds `generator.recipes` (above). 0.44.0 before it is
  the release that holds only the contracts. It removed the rule catalog, its corpus and the
  runtime security cases, which have lived here since 0.38.0 (ADR 0203). It also removed the
  scorecard format, which that release retired. Nothing here read any of them from the
  package any more. Every other file the framework reads is 0.43.0's byte for byte, except
  the check-report schema. Its descriptions now say what the toolchain already writes:
  `spec_version` names the release of the report format, and the checker's version names the
  catalog the rule ids resolve against. The two docstrings that still described
  `spec_version` the old way follow it, and `docs/RELEASING.md` lists the six declarations a
  contracts release moves.
- **`terp guide deployment` lives in a module of its own**
  (`terp.cli.guide_deployment`), as `terp guide passwords` does. The CLI's entry module drops
  339 lines, and its record in `OVERSIZED.json` drops with it. The topic gains a section on
  the static site.

### Upgrade notes

- **A release made with 0.40.0 names terp-spec 0.45.0.** The signer refuses a commit whose
  pinned `terp-arch` reads a newer standard than its own, and `terp promote` refuses a release
  declared against one. So update the signer image and `terp promote` to 0.40.0 before you
  sign or promote the first app that upgrades. An app that declares no recipe renders byte
  for byte what it did, so its own files need nothing.
- **Declare a static site only after the executors and the signer carry it** (ADR 0198
  decision 7):
  - the runner refuses a site's profile until it carries terp-spec 0.45.0 and the two new
    interpolations;
  - the signer refuses the release until its image is 0.40.0;
  - Studio's builder builds the two fixed web Dockerfiles until its own update. Until then,
    release an app with a site with `terp release` alone.

## 0.39.0 — 2026-11-08

### Added

- **`Instant`: a timestamp whose text must carry its UTC offset, wherever it is read (ADR
  0208).** `since: Instant | None = None` refuses text without an offset with a 422 of type
  `timestamp_offset_required`, as a `BaseSchema` field does, and reads text with one, a
  `datetime` object and a Unix time as a plain `datetime` does. Declare it on a route
  parameter, on a field of a class that is not a `BaseSchema`, and on a declared filter's
  parameter. In a `BaseSchema` it is the schema's own refusal, once. Its published contract is
  a `datetime`'s.

- **`LocalTimeIn`: the wall time of a place arrives as the instant it names (ADR 0207).**
  `Annotated[datetime, LocalTimeIn("Europe/Amsterdam")]` reads a timestamp sent without a UTC
  offset as a local time in that zone, and one with an offset as the instant it names. Either
  arrives aware and in UTC, so a declared filter takes it and `UtcDateTime` stores it as it is.
  The field's own `datetime` reads the value first, with the field's settings. Three times are a
  422: a wall time the clocks skip in the zone is `local_time_skipped`, one they repeat is
  `local_time_repeated`, whose message names both instants it could be, and one outside the
  years 1 to 9999 as UTC is `timestamp_out_of_range`. The zone is declared on the field. One the
  server does not know is refused when declared, and so is one that names no place: UTC under
  any name, a fixed offset, an old abbreviation such as `EST`, or the host's own setting. A
  place is named Area/Location, under an area other than `Etc`, and is judged by that name
  against the pinned `tzdata` package, so the answer is the same on every host. Reading a time
  as UTC stays `NaiveMeansUtc`'s. The type cannot be subclassed and refuses a change, and the timestamp
  boundary trusts only the reader the type had when the framework loaded, reading its zone again
  so that one swapped with `object.__setattr__` before the app starts is refused. Its published
  contract is a `datetime`'s. It is no escape: a `BaseSchema` leaves it to its own reader, and
  judges the fields beside it as before.
- **`RateLimit.general()`: the application's general limit, counted in a bucket of its own
  (ADR 0138).** A module declares it for a route whose requests cost what ordinary ones do but
  should not spend the rest of the API's allowance, and an application may name it in
  `rate_limit_overrides` too; it follows `SecurityConfig.rate_limit` wherever that is set.

### Changed

- **`create_app` refuses to start while a route reads a timestamp nothing holds to its offset
  (ADR 0208).** Once every router is mounted, the framework's own included, it walks the schema
  each route reads each parameter with: path, query, header and cookie parameters, body and
  form fields, parameter models, and those of every dependency the route resolves. A timestamp
  is held behind the refusal (`Instant`, or a `BaseSchema`'s own field), `LocalTimeIn` or
  `NaiveMeansUtc`, or as an aware-only `datetime`. One `BootError` names every other: the
  route, the parameter, and the class and field that declare it, with the fix. A response
  model, a computed field and a `date` are left alone. The rule's catalog entry cites the check
  as a runtime half. Every router `create_app` mounts now refuses registration once the app is
  composed, as the app does: FastAPI serves an included router live, so a route added afterwards
  would be served without the check.
- **`backend/request_timestamps_carry_their_offset` reads `Instant` as a timestamp type (ADR
  0208).** A before, wrap or plain validator in front of it reads the text first, as one in front
  of a `datetime` does, so it is counted the same way.

- **`backend/request_timestamps_carry_their_offset` counts an app's own early validator on a
  timestamp field (ADR 0207).** Such a validator reads the text before the type does, so it can
  read a time with no offset in a zone of its own choosing. The rule counts:
  - a `BeforeValidator`, `WrapValidator` or `PlainValidator` in an `Annotated` type that reads a
    timestamp, where the type is spelled and at each use of a type alias that carries it, in the
    module that declares it and in every module of the app that imports it, by name, under
    another name, as a module's attribute or through a re-export;
  - a `field_validator` in `before`, `wrap` or `plain` mode, or Pydantic 1's `validator` with
    `pre=True`, written as a decorator or a call in the body of a class or of a base in the same
    file, on a timestamp field.

  Names are followed through the file's imports and assignments. Each is the escape, with the
  rule's marker and budget. An after validator, a validator on a field that is no timestamp, and
  a model validator are not. The corpus gains two violation cases and a compliant one, and
  records four residuals. The rule's walks no longer recurse, so no file the parser takes can
  exhaust its stack.

- **`refuse_timestamp_text_without_offset` takes the value alone.** It was declared with a
  `ValidationInfo` it never read, so Pydantic handed it every caller's validation context. No
  context ever spared a value, and now none reaches the refusal: what spares text the framework
  wrote itself is a context variable only its own module sets.
  `BeforeValidator(refuse_timestamp_text_without_offset)` works as before; a direct call that
  passes a second argument does not.

- **A `BaseSchema` that defines `__init__`, or takes it from a class ahead of `BaseSchema`, is
  refused when the class is defined (ADR 0206).** An `__init__` of its own reads what a caller
  passes before the schema validates it, so it could turn timestamp text without an offset into a
  value the refusal never sees. The metaclass refuses it as it refuses the two hooks, and the
  `TypeError` names where that work goes instead: a `model_validator(mode="after")`.

- **`backend/request_timestamps_carry_their_offset` exempts only the files that implement the
  boundary.** It skipped `terp.core` and `terp.arch` whole, so a new module of either that read
  timestamp text early, or reached `terp.core.timestamps`, went uncounted. It now exempts the six
  files of `terp.core` that define the refusal and its escape or put the refusal in place, and this
  rule's own module in `terp.arch`; every other module of both is held like an app's.

- **Closing an account asks for its second factor too, where one is enrolled and wired (ADR
  0196).** `POST /me/close` asked only for the password, so a password and a session taken
  together closed an account its owner had protected with a second factor. `SelfService` takes
  the `second_factor` the app's login consults (`SelfService(..., second_factor=MfaService())`);
  closing an account that enrolled one then asks for a code from it in `mfa_code`. Without one the
  route answers a 403, `second_factor_required`; a wrong one is a 403,
  `second_factor_not_confirmed`, and counts toward the backoff as a wrong password does.

- **A loosened response bound is a breaking change to the API contract (ADR 0194).** The check
  read bounds on the request side only, and named a response bound that moved without the label.
  A generated client that validates what it receives holds a response to the bounds it was built
  with, so a `maxLength`, `maxItems` or `maximum` that rises, a `minLength`, `minItems` or
  `minimum` that falls, an OpenAPI 3.0 exclusive bound turned off, and a `pattern` dropped or
  changed are now breaking on a response, as a new `enum` value is. A bound that tightens a
  response is named without the label.

- **`terp secrets reseal` works a batch of rows at a time, and passes over a row another
  transaction holds (ADR 0189).** It ran one transaction per table, so every row it re-sealed
  stayed locked until the whole table was done, and a worker settling a queued mail in the
  outbox waited for the run, however large the table. A table is now read in primary-key order,
  500 rows at a time, and each batch commits on its own. The rows a batch re-seals are locked
  with `FOR UPDATE SKIP LOCKED` just before they are written, so a row a worker or the running
  app holds is never waited for: its values under a fallback are counted in a new `held` column
  (`held` in `--format json`), the run exits 1, and the next run re-seals them. A batch that
  cannot be written rolls back alone; the batches before it keep their re-seal and are counted.

- **An exception handler added after `create_app` is refused, at startup and at build time (ADR
  0208).** A handler registered on the composed app answered for every route in place of the
  uniform error envelope, so one for `Exception` could repeat an unexpected exception's text and
  one for an `AppError` could drop its code. Every way to add one writes the app's handler map,
  which now raises a `BootError` that names the remedy: raise a typed `AppError` subclass, which
  the envelope renders. `backend/no_raw_app_routes` refuses `exception_handler` and
  `add_exception_handler` on the composed app too. The freeze moves from `terp.core.app` to
  `terp.core.composition_freeze`, under the names the catalog cites.

- **The template says an API-only app expects a proxy in front of it in production (ADR 0202).**
  Its profile publishes uvicorn itself, which neither terminates TLS nor times out a client that
  sends its request slowly, as the web tier's nginx does. The README and the comment on
  `trusted_proxy_hops` say to put a reverse proxy, a load balancer or an ingress in front of the
  `api` unit, and to count it there.

- **`terp.core.__all__` names `ModuleRankProjector`, `project_module_ranks` and
  `register_module_rank_projector`.** The identity and access capabilities import the two
  functions from `terp.core`, and the type is what the second one takes, but `__all__` named
  only their permission counterparts, so pyflakes read the three as unused imports.

### Fixed

- **A signed release no longer calls a lane passed that judged nothing (ADRs 0200, 0202).** The
  release gate kept each check's id and verdict and dropped whether it had anything to judge.
  So for an app with no conformance suite, an API-only app among them, the claim `sign` signed
  said `blackbox-conformance: passed`, where `terp verify --format assurance` says `not-run`.
  The gate document is version 3 from this release: every check records `applicable`, and the
  gate's log says why a check had nothing to judge. `sign` reads version 3 from a commit
  pinning `terp-cli` 0.39.0 or later, refuses a check that does not say, and refuses a claim its
  checks do not compose. A commit pinning 0.36.1 to 0.38.x is still read as version 2.
- **`terp verify` no longer skips a check because a directory is missing (ADR 0202).** A
  framework npm check was "not applicable" whenever its workspace directory was absent. So a
  Terp frontend kept outside `frontend/` turned the security lint, the typecheck, the build and
  the npm audit green, and an app's own `[[tool.terp.verify.checks]]` entry with a mistyped
  `--prefix` passed too. Now a check is not applicable only when no manifest anywhere depends
  on the package that marks its workspace (`@terpjs/react-core`, `@terpjs/conformance`).
  Otherwise it is red and names where the workspace is. An app's own check is never not
  applicable: a missing workspace is red, naming the path. A `frontend/` without its
  `package.json` is red for `frontend-tests` too, as it already was for the other checks.
- **The request session scopes or refuses every read, not only the shapes it knew (ADR
  0204).** The Core-read refusal recognised a column or FROM of `Model.__table__`, a Core alias
  and `table("name")`, and let every other shape through. A literal column holding a subquery, a
  `text()` subquery, a `table()` in another case or schema, a copy or a sample of the table, a
  table inside a parenthesised join, a prefix, a suffix and a hint each read soft-deleted rows,
  on both dialects. So did a model named only in a column property, a loader option or a
  `VALUES` row, even through its entity: the session never looked there, so it attached no
  scope. Now it finds an entity wherever a read names it and scopes it there, and it passes only
  the shapes it can scope. Literal SQL is refused wherever the statement writes it, unless it is
  a name, a number or `*`. A table is matched to its models by name, case folded and in any
  schema. A FROM element of a kind the session does not know is refused. A `VALUES` list and a
  function's rows pass.
- **A statistic refuses a field declared personal however its declaration reads it (ADR
  0204).** The check read only the attribute a dimension, a time bucket, a value-derived measure
  or a filter names, so `func.lower(User.email)`, a `cast`, a label, an alias,
  `User.__table__.c.email` and a subquery's column over the address each passed it: a statistic
  could be grouped by an address, a group per person, or narrowed by one under a function. Each
  is now walked down to the columns it stands for and matched to the models that map them, by
  name. Literal SQL or a bare column name in one is refused as possibly personal.
- **An upload's content type must be one media type (ADR 0201).** The files capability judged a
  content type by what came before its first `;`, so `image/png, text/html` passed an `image/*`
  allowlist, met no signature check and was shown inline as an image, and was served back raw
  as the `Content-Type`, where a browser takes the last type of a list and renders HTML on the
  API's origin. Upload now refuses anything but one media type, with parameters and without a comma,
  with a 415 of code `content_type_malformed` before any byte lands. The inline rule and the
  served type judge the parsed value, so a row stored earlier with a list is served as
  `application/octet-stream`, as an attachment.
- **A registration the freeze did not list by name reaches a composed app no more.** The
  composition freeze refused registration methods by name, so `router.host(...)`, FastAPI's
  `router.frontend(...)`, `APIRouter.add_api_route(router, ...)` called on the class, and a
  route appended to `router.routes` were each served after `create_app` returned, without the
  module guard, on the app and on every router it mounted. A startup hook and middleware
  reached the app the same way. The lists the app reads requests through now refuse a change
  through their own methods, which every registration makes: every router's routes, FastAPI's
  frontend routes, the lifecycle hooks and the middleware. Code that calls `list`'s methods on
  one directly, or replaces it, still reaches past the refusal; ADR 0208 says why that is left.
- **Requests about an address never hold up its owner's sign-in (ADR 0196).** A sign-up or a
  password-reset request counted in the throttle under the bare address, the key sign-in's
  backstop reads, and an app commonly shares one store between them. So fifty callers asking
  once each about an address locked its owner out of signing in for five minutes, as often as
  they liked. Such a request now counts under a namespace of its own.
- **A refused change to a stored row no longer logs the personal values it carried (ADR
  0190).** The write chokepoint withheld a row's declared personal values from the database's
  refusal, but read them after the refused flush, which had expired a stored row by then. So a
  change that collided with another row's unique address logged that address in the 409's
  detail, on SQLite in the statement's parameters and on PostgreSQL in its own
  `Key (email)=(...)`. The values are read before the flush now, and withheld in any case the
  database repeats them.
- **A statistic's caps are judged before its work is done, and a `skip` no database takes is a
  400 (ADR 0204).** A series counted its steps by building every bound first, so a window of
  every day from year 1 to 9999 took seconds and hundreds of megabytes before the cap refused
  it. The steps are counted arithmetically now, and no bound is built for a window the caps
  refuse. A `skip` past the largest offset a database takes, 2^63 - 1, on a list or a
  statistic, failed in the driver as a 500 and is a 400 now.
- **A naive timestamp in a JSON column is stored as UTC, and its document reads back (ADR
  0205).** 0.38.0's refusal of timestamp text without an offset (ADR 0206) also judges a
  document read back from a JSON column, where a timestamp is text. A naive `datetime` the
  server put in such a document was stored as text without an offset, so the document failed its
  own `BaseSchema` on the way out, which the 0.38.0 notes said of no row read back. Such a value
  is now written as the UTC instant it names, with its offset.
- **A zoned calendar-day filter at the first or the last day a timestamp holds is a 400 (ADR
  0206).** A filter that reads a day in a declared zone overflowed into a 500 for 1 January of
  year 1 east of UTC, whose midnight is in year 0, and for 31 December 9999, whose next day is
  in no year. Both are refused as a bound outside the range of a timestamp, naming the filter.
- **`DateTimeInput` keeps a year below 100 in its own century, and never moves an instant
  (react-core).** It built instants with `Date.UTC`, which reads a year from 0 to 99 as 1900
  plus it, so while someone retyped the year of 2026 the field sent 1902 and 1920. And it
  rounded a zone's offset to whole minutes, so a time picked where the zone then ran by seconds
  (Monrovia until 1972, at -0:44:30) was sent 30 seconds off. A year is now set on its own, the
  offset is exact, and where it has seconds, which RFC 3339 cannot write, the instant is sent in
  UTC.
- **A mistyped password at `/me/close` no longer signs a web user out (ADR 0196).** The route
  answered a wrong password with a 401, which `createAuthClient` reads as an expired session: it
  refreshed, replayed the request, a second counted failure, and signed the person out. A wrong
  password is now a 403 of code `password_not_confirmed` that names the fix, and still counts
  toward the route's backoff.
- **`terp secrets reseal` changes nothing in a JSON document but the values it re-seals (ADR
  0199).** It read a document as an object and wrote it back, so a number beyond a float's
  precision came back as the nearest float: on PostgreSQL, `1234567890.123456789012` became
  `1234567890.1234567`. It now rewrites only the sealed string tokens in the document's own
  text, as a key or a value, and writes that text back as JSON, every other byte as it was.
- **One mailbox is one account in any spelling, for an administrator too (ADR 0196).**
  Self-service compared addresses without regard to case, but provisioning did not, and the
  database's unique index is on the exact spelling: an administrator could open
  `member@example.test` beside a self-service `Member@Example.test`. Creating an account, or
  changing one's address, for an address another account holds in any spelling is now a 409,
  `address_taken`, and `ensure_user` and `terp user create` find the account in any spelling.
- **The contract check names a changed default beside a reference on every run (ADR 0194).**
  A pair of references already being compared was taken as equal before the keys written beside
  it were compared, so whether a changed `default` there was reported depended on the order the
  walk met its places, which the hash seed set: five seeds of eight read "0 breaking". The exact
  pin always turned the check red; the report now names the change on every seed.
- **An API contract committed as a symbolic link is refused, by the check and by `sign` (ADR
  0194).** The `api-contract` check followed a link at `openapi.json` and held the app to the
  file at its other end, while git commits a link's own text, so the signed release carried a
  path where the contract should be. The check is now red for a link, and for anything else that
  is not a regular file, and names how to commit the file itself; `sign` refuses a commit whose
  contract is a link.
- **A `Range` request on S3 or Azure asks the store for that range, and Azure never reads its
  first 32 MiB at once (ADR 0201).** The content route opened the whole blob and read forward to
  the range, so a seek far into a large object on either store fetched every byte before it, and
  Azure's own downloader fetched the first 32 MiB of a blob on every open before it returned. The
  storage port has a second method with a default, `open_range(key, *, offset, length)`: S3
  reads a range with one ranged `GET`, and Azure reads every blob in windows of at most 4 MiB as
  the stream is read, each window after the first naming the blob's ETag. `FileService` gains
  `servable`, `open_content` and `linked`, the two halves of `open_stream` and
  `open_link_stream`, which keep their behaviour.
- **An S3 link is good for as long as it says (ADR 0201).** A URL signed with temporary
  credentials, a role's or an instance profile's, stops working when they expire, whatever its
  own expiry says, so a link could die before the `expires_at` the service reported. The S3
  adapter now hands out its own link only when the credentials it signs with outlive it, and
  otherwise leaves the bytes to the API behind an app-signed link for the whole lifetime.
- **An S3 network failure is the typed 502 (ADR 0201).** A refused connection, a timeout or
  credentials that could not be refreshed raise botocore's `BotoCoreError`, not one of the
  classes the client carries, so they escaped every operation of the S3 adapter as a 500 with
  its trace. They are now the typed `file_storage_failed` 502, with botocore's text in
  `log_context`.
- **The public files link route follows the application's general rate limit (ADR 0138).** It
  declared `RateLimit()`, the framework's default of 240 a minute, in a bucket of its own, so an
  application that set its general limit to 60 left that one public route at 240, while the
  comment beside it said it followed the general limit. `RateLimit.general()` now declares the
  application's general limit counted in a bucket of its own, and the route declares that.
- **Statistics a service could declare and never answer now answer, or are refused when declared
  (ADR 0204).** A dimension over a UUID column, though every Terp id is one, and `max` over a text
  column were each a 500 on every request: the group refused the value the database returned. A
  series of more than 500 steps failed on SQLite, which reads at most 500 terms of one compound
  `SELECT`. The points cap counted the page size asked even with no dimension, so a year of days
  over the whole scope was refused at the default page size. And a day the zone skipped entirely
  (Samoa, 30 December 2011) was labelled as the next one. Each now answers. A declaration the
  database cannot answer at all (a `sum` of text, a `max` of a UUID or a boolean, a group keyed by
  JSON) is refused when the class is defined, naming what to count instead.
- **A `count` that names a column is refused when declared (ADR 0204).** The ADR says `count`
  alone takes no column, but one given to it was dropped without a word, so
  `Measure("paid", Invoice.paid_at)` counted every invoice, not the paid ones. It now raises
  `TypeError` naming the two declarations that mean something: `Measure(name)` counts rows, and
  `op="count_distinct"` counts a column's values.
- **`frontend/timestamp-inputs-carry-their-offset` follows a `type` however it is spelled
  inline (ADR 0206).** The rule read only a string or a plain template as the attribute's direct
  value, so `type={withTime ? "datetime-local" : "date"}`, `?? "datetime-local"`,
  `"datetime-local" as const`, `satisfies` and `"datetime-" + "local"` each passed, while its
  catalog entry said "an expression". It is now a plugin rule of its own,
  `terp/timestamp-inputs-carry-their-offset`, that follows every string the expression can be:
  each branch of a conditional and of `??`, `||` and `&&`, a concatenation, a template, and the
  expression under `as`, `satisfies` and `!`. Its marker is unchanged. A value read from a name,
  a spread props object and `createElement` stay outside it, recorded as its residuals.
- **The template names the setting that allows a browser origin (ADR 0202).** An API-only app's
  README and AGENTS.md, and both variants' `.env.example`, said to list a browser client's origin
  in `BACKEND_CORS_ORIGINS`. That variable allows nothing: it is read only to refuse `*`, while
  the rendered control plane declares `CorsPolicy.disabled(...)`, so an origin listed there was
  still refused by the browser. They now name `CorsPolicy.allow([...])` in
  `control_plane/__init__.py`, and say what the variable is for.
- **`{"exclusiveMaximum": false}` is not a breaking change to the API contract (ADR 0194).** An
  OpenAPI 3.0 exclusive bound written `false` admits exactly what no bound admits, but the
  contract check read it appearing as a new bound and labelled it breaking. It is now a line that
  breaks nothing, for `exclusiveMinimum` too; a number, `0` included, is still a 3.1 bound.
- **The key-rotation guide keeps mailed account links working (ADR 0189).** A self-service
  link's row is found by a digest keyed under the key it was mailed under, so it needs
  `SECRET_KEY_FALLBACKS` for as long as the link lives: a day for a sign-up link by default.
  Step 4 of `terp guide secrets` dropped the list after fifteen minutes on an app without refresh
  sessions, and every link mailed before the rotation stopped working. It now waits for the
  longest of the refresh session, the self-service links and fifteen minutes.
- **An error whose code names a credential keeps its whole message in the log (ADR 0188).** The
  `error.app` line was written `422 weak_password: The password does not meet ...`, and the
  redactor read the code as a credential's label and the message's first word as its value, so
  the line said `[REDACTED] password does not meet ...`. The message now follows the code in
  parentheses. Nothing leaked; a word was lost.
- **A SELECT that carries an `INSERT`, `UPDATE` or `DELETE` is a write (ADR 0015).** The request
  session took any `SELECT` for a read, so one carrying a data-modifying CTE ran it on
  PostgreSQL outside the audited write chokepoint, on a read-only request too. It now needs the
  write scope, as the statement it carries does.


### Removed

- **The plaintext reader of a queued mail (ADR 0199).** 0.36.1 read a mail an earlier release
  had stored in plaintext so that it still delivered, and ADR 0199 said 0.37.0 would remove that
  reader; 0.37.0 and 0.38.0 shipped it anyway. The worker now reads a mail sealed or not at all: a stored
  row in the plaintext form fails with `MailPlaintextRetiredError` (`mail_plaintext_retired`),
  naming the remedy, and dead-letters with nothing sent. A caller that enqueues the message's
  fields still queues it sealed.
- **`local_midnights` from the audit capability.** Nothing has called it since the trail's
  activity was counted through `aggregate` (ADR 0204), and `window_bounds` in
  `terp.core.aggregation` cuts the same days.

### Upgrade notes

- **A Terp frontend or conformance suite kept outside `frontend/` or `conformance/` now turns
  `terp verify` red** where it was skipped. Move it into place. An app's own declared npm
  check whose `--prefix` names a missing directory is red too: correct the path.
- **A plain `datetime` route parameter, or a request body that is or nests a class that is not
  a `BaseSchema` holding one, now stops the app from starting.** A declared filter's timestamp
  parameter is the common case: type it `Instant`. Type the wall time of a place
  `Annotated[datetime, LocalTimeIn("<zone>")]`, and keep `NaiveMeansUtc` with the rule's marker
  for a sender known to send UTC without saying so. Make a class that holds a timestamp a
  `BaseSchema`, or type its field `Instant`.
- **A route added to a router after `create_app` mounted it is refused,** by any registration
  method, however it is called, and so is a startup or shutdown hook or middleware added to the
  composed app. Declare every route
  before `create_app` runs, and pass middleware to `create_app(middleware=[...])`.
- **A read on the request session that writes literal SQL, reads a row-scoped table through Core
  in any of the shapes above, or reads a FROM element the session does not know now fails with
  `UnscopedReadError`** where it ran unscoped. Write it with SQLAlchemy's constructs on the
  service's `base_query()`, or as a declared aggregate (`terp guide aggregates`). A column
  property, a loader option or a `VALUES` row that names a model through its entity is now
  scoped, so a count or sum it computed leaves soft-deleted and other tenants' rows out. A view
  or a function in the database is still read like any table or function, so it scopes the rows
  it reads in its own SQL.
- **A statistic declared over an expression that reads a field declared personal, or over
  literal SQL or a bare column name, is refused when its class is defined**, and a filter whose
  column reads one is refused when it narrows a statistic. Group, bucket or sum by a field that
  is not personal, or count it.
- **An upload whose content type is not one media type is refused with a 415**
  (`content_type_malformed`), where it was stored. A file stored earlier with such a type is
  served as `application/octet-stream`.
- **A document stored in a JSON column before 0.39.0, with a timestamp that has no offset,
  fails its `BaseSchema` when it is read back.** Rewrite those values with their offset (`Z` for
  UTC) in a data migration, or read them through `NaiveMeansUtc` in the schema that reads the
  document, with the rule's marker, until they are rewritten.
- **`POST /accounts/me/close` answers a wrong password with a 403, `password_not_confirmed`,**
  where it answered a 401. A client that branched on the 401 reads the new code.
- **Provisioning refuses an address another account holds in another spelling** with a 409,
  `address_taken`. Accounts already open under two spellings of one address stay as they are;
  find them with a query that groups `identity_user.email` by `lower(email)`.
- **A storage adapter of your own can read a range itself.** `StorageBackend.open_range(key, *,
  offset, length)` has a default that opens the whole blob and moves to the offset, so an adapter
  written against 0.38 keeps working unchanged. Where your store can read a range, override it:
  a seek into a large file then costs the bytes it serves.
- **An S3 profile on a role's credentials may serve some links through the API.** Where the
  credentials expire before a link would, the link is now the app-signed one the API serves
  rather than a presigned URL that stops working early. To keep the bytes on S3, give the role a
  session longer than your longest link (24 hours at most).
- **A statistic over a column type the database cannot aggregate is refused when declared.** A
  `sum` or `avg` over anything but numbers, a `min` or `max` over a UUID, a boolean or JSON, and a
  dimension over JSON or bytes now raise `TypeError` when the service class is defined. Each of
  them failed on every request on PostgreSQL before; count the column, or count its distinct
  values, instead.
- **A `Measure` that names a column under the default `count` is refused when declared.** Drop
  the column to count rows, or declare `op="count_distinct"` to count the column's values.
- **`terp.capabilities.audit.service.local_midnights` is removed.** Cut the days with
  `window_bounds(Window(name, start, end, zone, "day"), zone)` from `terp.core.aggregation`.
- **From 0.36.0 or earlier, let the outbox drain before you upgrade.** A mail a release before
  0.36.1 queued in plaintext is no longer read: its job fails with `mail_plaintext_retired`, and
  it dead-letters with nothing sent. Run `terp outbox backlog` on the old release until it shows
  nothing pending, then upgrade. A deployment already on 0.36.1 or later has no such row left.
- **An early validator of your own on a timestamp field now turns the gate red.** Where it read
  the wall time of a known place, type the field `Annotated[datetime, LocalTimeIn("<zone>")]`.
  Where it only checked the instant, make it an after validator. Where it must keep reading the
  text, keep it with `# arch-allow-request-timestamps-carry-their-offset: <reason>` and an entry
  in `escape-hatch-budget.json`.
- **A `BaseSchema` with an `__init__` of its own is refused when the class is defined.** Move what
  it does into a `model_validator(mode="after")`.
- **Where your login consults a second factor, wire the same one into `SelfService`**
  (`second_factor=MfaService()`), and send the code as `mfa_code` from your close-account page.
  Closing an account that enrolled one then answers a 403, `second_factor_required`, until the
  code comes with the password. An app that leaves `second_factor` unset closes accounts with the
  password alone, as before.
- **An exception handler registered on the app `create_app` returned is refused.** Raise a typed
  `AppError` subclass with its own `status_code`, `code` and `default_message` instead; the
  envelope renders it.

## 0.38.0 — 2026-11-07

### Added

- **`DateTimeInput` in `@terpjs/react-core`: a form sends an instant (ADR 0206, decision 7).**
  A browser's `datetime-local` control hands the page a wall time with no UTC offset, which
  0.38.0 refuses with a 422. `DateTimeInput` shows an RFC 3339 instant as wall time in a zone,
  the browser's own or `zone="Europe/Amsterdam"`. It sends what is picked as an RFC 3339 instant
  with that zone's offset (`2026-11-06T10:00:00+01:00`), the string the generated client sends.
  A wall time the clocks skip moves forward past the gap, and one they repeat is the earlier. It
  takes `Field`'s label, hint and error like every control.
- **A declared filter can name the zone whose day it is (ADR 0206, decision 3).**
  `FilterField("taken_on", Reading.taken_at, zone="Europe/Amsterdam")` compares a calendar day
  as the whole of it in that zone: `eq` is that day, `gte` from its start, `lte` through its end,
  `gt` after it, `lt` before it, `ne` outside it, and `in` any of the days. A day the clocks
  change on keeps its 23 or 25 hours.

### Changed

- **The rules live in this repository (ADR 0203).** The rule catalog, its corpus, the refused
  surface, the rule pages and the runtime security cases moved here from terp-spec 0.43.0,
  split by surface under one id namespace:
  - the backend catalog ships inside `terp-arch` (`terp/arch/catalog/`), and the frontend
    catalog with `restricted-surface.json` inside `@terpjs/eslint-boundaries` (`catalog/`), so
    a toolchain carries the description of every rule it reports;
  - each corpus sits beside its package and ships with neither, which is why
    `@terpjs/eslint-boundaries` now declares a `files` list;
  - the runtime security cases are in `tests/runtime_security/`, and `docs/rules/` is
    generated here by `tools/generate_rule_docs.py`.

  A rule now lands in one pull request with its check, its catalog entry, its corpus cases and
  its page. The windows that let this repository run ahead of a spec release are gone, because
  nothing waits for another repository: ADR 0116's two allowances, the corpus verdict
  allowance and the runtime security case window.
- `terp-spec` / `@terpjs/spec` stay pinned at 0.43.0 for the contracts more than one program
  reads: the declarations, the check-report and findings formats, the assurance profile and
  the conversation stream. A check report's `spec_version` names the check-report format it
  follows; its rule ids resolve against the catalog the toolchain ships.
- `backend/datetime_columns_are_timezone_aware` names `UtcDateTime` (ADR 0205) in its reference,
  and its corpus gains a compliant case with both spellings, named and called.
- **Timestamp text must carry its UTC offset (ADR 0206).** A value with no offset names no
  instant, and a `UtcDateTime` column reads it as UTC. So a client one zone east of UTC that sent
  `2026-11-06T10:00:00` was stored an hour off, and nothing reported it.
  - A `BaseSchema` now refuses timestamp text without an offset wherever it reads a timestamp
    itself, following every definition the schema refers to: a field, an item of a list or
    mapping, a member of a union, a type alias, a stdlib dataclass and a `TypedDict`, under the
    alias it reads. A nested `BaseSchema`, a recursive one and schemas that refer to each other
    hold their own. It is a 422 of type `timestamp_offset_required` at that place, whose message
    names the fix (`2026-11-06T10:00:00Z` or `2026-11-06T11:00:00+01:00`).
  - A declared filter refuses a bound without an offset with a 400 that names the filter, and
    reads a bound the app's own code gives as text as a date and time first.
  - Only text is judged. An object the server built, a row read back through the ORM and a
    Unix time validate as before, and a job's payload, written as text when it is enqueued, is
    read back in the worker as it was written, a nested schema's included.

  The published contract does not change: `format: date-time` already asks for the offset, so
  the committed `openapi.json` stays byte-identical. `NaiveMeansUtc` reads a value without an
  offset as UTC, for a sender known to send UTC without saying so. The new rule
  `backend/request_timestamps_carry_their_offset` refuses each use of it, by name wherever it
  appears, unless its line carries `# arch-allow-request-timestamps-carry-their-offset:
  <reason>`, which the app's escape-hatch budget counts. `BaseSchema`'s metaclass refuses a
  subclass that takes `__get_pydantic_core_schema__` or `__pydantic_init_subclass__` from
  anywhere but `BaseSchema`. A class that brings its own Pydantic validator (a plain
  `BaseModel`, a Pydantic dataclass, a root model, a table, a model the framework builds) reads
  its own fields and validates exactly as before, as a request model that is not a `BaseSchema`
  does: derive it from `BaseSchema` to hold its timestamps.
- **The new rule `frontend/timestamp-inputs-carry-their-offset` refuses a `datetime-local`
  input**, a JSX `type` of `datetime-local` on any element in any letter case, and names
  `DateTimeInput`. Its runtime half is the server's 422.
- **A calendar day on a timestamp filter needs a zone.** A filter read a bare date on a timestamp
  column as UTC midnight, so for a caller in another zone the day started off by the zone's
  offset. Without a declared zone it is now refused like a naive bound, a 400 that names the
  filter. A filter declared wrongly is refused when it is declared: an op outside `FilterOp`,
  which used to fall through to a `contains` match, an unknown zone, or a zone on a column that
  holds no timestamps.
- **`backend/datetime_columns_are_timezone_aware` accepts only `terp.core`'s `UtcDateTime`
  (ADR 0205, open question B).** `DateTime(timezone=True)` and `TIMESTAMP(timezone=True)` keep
  the zone on PostgreSQL but store the wall time on SQLite, so the instant a row recorded
  depended on where it was written. They are now refused, with `Field(sa_type=UtcDateTime())`
  named as the replacement. `UtcDateTime` also counts only when it is the type that reaches the
  column, `sa_type` or `sa_column`'s type argument, and resolves to `terp.core` in the module's
  source order. A class of that name that the file defines, or imports from anywhere else, used
  to pass on its name alone and is now refused. A column annotated `Optional[datetime]`, which
  the rule did not see before, is now held to it as well.
- The repo-wide ruff baseline and the secret scan each step aside for exactly the corpus cases
  that must carry the form they refuse, and nothing else in the corpus. Ruff skips the
  violation cases of `backend/no_dynamic_sql` and `backend/no_eval_or_exec`. gitleaks skips
  the violation cases of `backend/no_hardcoded_credentials`, with the default ruleset kept in
  full (`.gitleaks.toml`). Every other corpus case is still linted and scanned. A guardrail
  parses each configuration and holds it to those paths, so widening either fails the build.

### Removed

- **The conformance scorecards (ADR 0203).** `tools/emit_backend_scorecard.py` and
  `@terpjs/eslint-boundaries`' `src/scorecard.js` are gone, with their CI steps, and a GitHub
  Release no longer attaches `scorecard-*.json`. A scorecard certified a checker against the
  corpus, not an app; an app's evidence is its own release: the release gate document, the
  assurance profile and the authority baseline.

### Upgrade notes

- **Timestamp text without an offset is now a 422.** Send the offset (`Z` for UTC). A client
  generated from the contract is typed with a string and sends what the app gives it, so a form
  that sends a `datetime-local` input's value sends no offset and gets the 422. The same
  refusal reads every other text a schema reads: a realtime message, a mapping passed to
  `enqueue`, a mapping the app hands a schema, and a row read by literal SQL on SQLite. For a
  sender known to send UTC without saying so, type that one field or query parameter
  `NaiveMeansUtc`, and add the rule's marker with its reason and the budget entry in the same
  change.
- **A `BaseSchema` can now be refused when it is defined.** A subclass that takes
  `__get_pydantic_core_schema__` or `__pydantic_init_subclass__` from anywhere but `BaseSchema`,
  by defining it or from a base listed ahead of `BaseSchema`, raises a `TypeError`.
- **A naive bound passed to `filters=` is now a 400,** from the app's own code as from a client,
  and so is text on a timestamp column without an offset; text with one becomes the instant it
  names. Pass an aware value: `datetime.now(UTC)`, or `.replace(tzinfo=UTC)` for a value known
  to be UTC.
- **A `date` bound on a timestamp filter is now a 400.** A route that forwards a `date` query
  parameter to a filter on a timestamp column declares the zone whose day it is on that filter
  (`zone="Europe/Amsterdam"`); the day is then compared as the whole of it.
- **A `datetime-local` input now turns the lint red.** Replace it with `DateTimeInput` from
  `@terpjs/react-core`, whose value is the instant the API takes. A field that truly holds a
  wall time with a named zone, read by the API as text, keeps the control with
  `// terp-allow-timestamp-inputs-carry-their-offset: <reason>` and a budget entry.
- **A column declared `DateTime(timezone=True)` now turns the gate red.** Replace it with
  `Field(sa_type=UtcDateTime())`, imported from `terp.core`. The stored type is the same, so the
  change needs no migration (ADR 0205).

## 0.37.0 — 2026-11-06

### Security

- **A SELECT that reads a row-scoped table through Core is refused (ADR 0204 decision 6).** The
  request session scopes a read by attaching soft-delete and the registered row predicates to
  each mapped entity the statement reaches. Since 0.36.0 that covers aggregates: a `sum`, a
  `count`, a `group_by`, a join through a scoped child, a subquery or CTE of the entity and an
  ORM alias all leave a soft-deleted, another tenant's or another owner's row out, on SQLite and
  on PostgreSQL. Tests now hold each of those shapes. What the session could not scope was a
  SELECT naming the table through Core. Such a read returned every row:
  - a column of `Model.__table__`, or `select_from(Model.__table__)`;
  - a Core join or a Core scalar subquery over it, even beside a mapped parent;
  - a Core alias, or `table("name")`;
  - literal SQL in a FROM;
  - the secondary table of a many-to-many, which showed a row whose only link was deleted.

  The request session now refuses each of them before it runs, with `UnscopedReadError`, a 500
  whose log line names the model and the remedy. It is judged per SELECT: a scoped table in a
  SELECT's FROM list must be named by a mapped entity in that same SELECT, and whether the table
  carries row scope is asked in the read's own context, so an owner scope with no actor is no
  scope. A plain `Session` (a migration, the CLI, a test) is unaffected, and so is a Core read of
  a table with no row scope.

### Added

- **A statistic is declared on the service, like a filter (ADR 0204).** A service declares
  `measures` (`count`, `count_distinct`, `sum`, `avg`, `min`, `max`), `dimensions` and
  `time_buckets` beside `filterable` and `sortable`. A route takes `StatisticsQueryDep` and
  returns `service.aggregate_page(...)` as `Page[Service.statistics_model()]`: one group per
  combination of the requested dimensions, its figures and, for a window with a step, its series
  over the calendar days, weeks or months of the caller's time zone.
  - **Scoped and exact.** The rows are the scoped query's, narrowed by the declared filters
    inside a subquery, and each row joins the window's table of steps, so row scope, soft delete
    and `business_filters` cannot be dropped. A day is the zone's own, so a day that daylight
    saving shortens keeps its real length, and each step carries its local `date`.
  - **Typed.** `statistics_model()` types every dimension and figure in the API contract, and a
    `Numeric` sum stays a decimal.
  - **Fail closed.** An undeclared measure, dimension, time bucket, step, sort key or filter is a
    400 naming what is declared. The query's lists and names are capped like `PaginationDep`'s.
  - **Capped.** A page holds at most `max_groups` (100), a series at most `max_buckets` (366)
    steps, and a page at most `max_points` (10,000) series points. Each cap refuses, never
    clamps.
  - **Personal data stays personal.** A dimension or a time bucket over a field declared
    `Personal(...)`, and a `sum`, `avg`, `min` or `max` over one, is refused when the class is
    defined. A statistic is never narrowed by a filter over a personal field, because counts
    under a `contains` filter recover an address one character at a time.

  A read that is not a service's uses the same seam as
  `terp.core.aggregate(session, query, Statistics(...))`. `terp guide aggregates` walks through
  it.
- **A timestamp column stores an instant, as UTC, on every dialect (ADR 0205).**
  `terp.core.UtcDateTime` converts every datetime to UTC before it is bound, in a row and in a
  comparison alike, and reads every value back aware, in UTC. `DateTime(timezone=True)` alone
  keeps the instant on PostgreSQL, but on SQLite it stores the value's wall time and drops the
  offset. So a value written in another zone, or a comparison bound in one, was off by its
  offset there, and every value read back with no zone.
  - **A naive datetime** is taken to be UTC, and a plain date is UTC's midnight.
  - **Anything else** is bound as the plain type would bind it, so `created_at + timedelta(...)`
    is still an interval sum.
  - **Its Python type is `datetime`**, so a statistic over such a column is typed in the API
    contract.

  Declare `Field(sa_type=UtcDateTime())`. The stored type is unchanged, so moving a column to it
  needs no migration, and `terp migrate make` writes it into a revision as
  `sa.DateTime(timezone=True)`.

### Changed

- The audit capability's activity read is the seam's first consumer: its per-day counts, its
  previous window and its ranked record types are three declared aggregates, and its response
  is unchanged.
- `terp-core` depends on `tzdata`, so every IANA zone name resolves on every host, Windows and a
  slim container included. `terp-cap-audit` no longer declares it itself.
- `reads_use_base_query` names the seam in its remedy, and its docstring describes the runtime
  backstop as it now is.
- **Certified against terp-spec 0.43.0.** Both pins move: `terp-spec` in `pyproject.toml` and
  `@terpjs/spec` in `@terpjs/eslint-boundaries`, with `terp.arch.SPEC_VERSION`, the JS
  `SPEC_VERSION` and both mirrors' `SPEC_RELEASE`. The mirrored deployment and workbench schemas
  are unchanged in 0.43.0. 0.43.0 packages the ten runtime security cases the evidence already
  ran ahead of 0.42.0: refresh rotation, the native-client browser refusal and eight
  self-service-account cases. `test_runtime_security_evidence`'s window is empty again, so the
  index now answers for every case the pinned standard packages.
- **Every timestamp the framework declares is a `UtcDateTime`:** `BaseTable`'s `created_at`
  and `updated_at`, `SoftDeleteMixin`'s `deleted_at`, the timestamps of the audit, identity,
  leases, MFA, outbox, sync and webhooks capabilities, and the migration record's
  `applied_at`. A test sweeps every model a framework package maps and fails on a timestamp
  stored any other way. The statistics seam's day steps now count a late local instant on its
  own day on SQLite too, which ADR 0204 recorded as a gap. The service-account expiry check and
  the outbox backlog probe lose the branch that put UTC back on a value SQLite read without a
  zone, which the type makes unreachable.
- `datetime_columns_are_timezone_aware` accepts `UtcDateTime`, named or called, and names it in
  its remedy. `DateTime(timezone=True)` stays accepted. `terp guide module` shows a timestamp
  column declared with it.
- A datetime that an offset carries past year 1 or year 9999 in UTC is refused with a 400 where
  the framework takes it from a caller: a keyset cursor, a declared filter, a write through
  `BaseService`, and a statistics window. Converted to UTC at the bind, it would overflow inside
  the driver call, a 500. A filter's bound is otherwise left as given.

### Upgrade notes

- **A request-session read of a row-scoped table through Core now fails.** An app that reads
  `Model.__table__` columns, joins or selects from it or a Core alias of it, names it with
  `table("...")`, or writes a FROM in literal SQL on the request session gets `UnscopedReadError`
  where it used to get unscoped rows. Read through the model instead: the service's
  `base_query()`, or a statistic declared on the service. `terp check` already flags the shapes
  that name the model (`reads_use_base_query`).
- **A many-to-many whose link table is row-scoped now fails when it loads.** Its secondary table
  was never scoped, so a soft-deleted link still joined its rows. Map the link as an association
  object, a relationship to the link model, and its scope applies.
- **On SQLite, a framework timestamp now compares and reads back as an instant.** A test that
  compared one against a value in another zone, or that expected a value read back with no
  zone, gets the instant's answer and an aware UTC value. A value an app earlier wrote into such
  a column in another zone was stored as that zone's wall time and is not rewritten. It now
  reads as UTC, off by its offset, as it always compared. The framework's own stamps were UTC
  and are unaffected.
- **On PostgreSQL, a naive value no longer takes the session's zone.** An aware value is
  stored as before, and every value now reads back in UTC rather than in the session's zone: a
  response that carried the session's offset carries UTC, the same instant. But on a server
  whose session is not in UTC, a naive value or a plain date written to a framework timestamp
  is now stored as UTC, where it used to be read in the session's zone, and a comparison
  against one shifts the same way. `no_naive_datetime` refuses only `utcnow()` and a bare
  `now()`, so a naive value from a parsed parameter, `fromtimestamp()` or `today()` still
  reaches the column. Make those aware before they are written.
- **A datetime past year 1 or year 9999 in UTC is a 400.** A cursor, filter, write or
  statistics window carrying one used to answer as its wall time: a `>` bound before year 1
  matched every row. It is now refused where it enters.

## 0.36.1 — 2026-11-05

### Security

- **A release is signed only when every check of its release profile passed in the gate (ADR
  0200).** `terp release sign` refused a gate whose release-assurance claim did not hold and
  read nothing else of the gate's run, and that claim follows the Terp Standard's required
  lanes: six of the release profile's twenty-six checks, and none of an app's own declared
  checks. So a release could be signed while its backend suite failed, while
  `production-readiness` refused the production boot or `deploy-safety` the profile, or while
  `api-contract` said the committed `openapi.json` no longer matched the app, and the signed
  manifest then carried that contract under the release's signature. `terp release gate` now
  runs `terp verify --profile release --format json` once and writes a version 2 document:
  every check the profile ran, by id and verdict, beside the claim composed from those same
  results. Nothing a check printed is recorded, because it is the app's own text from a run
  with its environment; what a red check printed goes to the gate's own log instead, so the
  job that ran the gate says why. The gate exits 1 unless every check passed and the claim
  holds, naming each red check. `sign` refuses, before it reads the registry, a red check (named, with
  `terp verify --only <check>` as the way to read why), a document that records the profile
  green over a red check or red over none, and a claim that does not hold. The claim, its
  lanes and their requirement levels are unchanged, and the manifest's `collected` still
  carries it.
- **A queued mail rests sealed, and a key rotation reaches it (ADR 0199).** With the durable
  outbox wired, a mail's job payload is a row of `outbox_message`, and the outbox keeps every
  row it has dispatched, so each mail's recipients and text stayed in the database in
  plaintext, a self-service link's token included: a reset link works for an hour by default,
  and a reader of the database inside that hour could take the account over. `send_mail` now
  seals the message, its recipients, subject, text and `Reply-To`, as one value of a sealing
  domain of its own, and the payload carries only that value and the `Message-ID`, which is the
  job's idempotency key. The worker opens it under `SECRET_KEY` or a
  `SECRET_KEY_DECRYPT_FALLBACKS` entry, and the in-process queue seals and opens it the same
  way. A payload no configured key opens is never sent: it fails with `MailSealError`, whose
  message names the remedy, listing the replaced key in `SECRET_KEY_DECRYPT_FALLBACKS` again,
  and it retries and dead-letters like any failed delivery. `terp secrets reseal` now walks
  JSON columns as well as string columns, every string at any depth, so `--check` counts a
  queued mail still under a fallback, as `outbox_message.payload`, and a run re-seals it in a
  compare-and-swap on the document's text form, with nothing else in the document moved. A row
  that 0.36.0 or an earlier release queued in plaintext is still read and delivers; the
  plaintext form is never written, whichever path enqueues it. `MailJobPayload` is no longer a
  `MailMessage`: its message is `.message()`. `terp-cap-mail` now depends on `cryptography`.

### Added

- **An app's API contract is a committed file, and a change to its shape that breaks a client
  is named before it ships (ADR 0194).** A native client already installed on a phone, or a site built
  in another repository, runs against whatever the app serves next, and the production profile
  rightly hides the schema endpoints, so nothing recorded the shape such a client was built
  against: a removed response field or a new required request field passed every gate. The
  committed `openapi.json` is now that record. `terp verify --only api-contract`, in `quick`,
  `full` and `release`, holds it to the composed app with the shape of the authority baseline
  (ADR 0139): an untracked file is a skip that names how to adopt it, and a tracked one that
  differs is red, every difference on its own line, the breaking ones first, for example
  `BREAKING GET /api/v1/notes/{item_id}: response 200 field 'title' removed`. Breaking is
  decided from the client's side: a request that refuses what it accepted, a response that may
  produce what it never did, including a new `enum` value, which a strict decoder in a native
  client refuses. The pin is exact, because the file is what other repositories pin.
  A difference the check cannot read, such as a map's value schema, a default, a union of object
  shapes, a response header or a change behind a reference no rule follows, is a line of its
  own that names the place, says to review it as breaking and counts as breaking, whatever
  else changed, so a run never reports "0 breaking" over it. Who may call an operation is not
  in the contract: Terp declares no security and no 401 or 403 response, so moving a route
  from public to admin leaves `openapi.json` unchanged, and the authority baseline
  (authz-surface, ADR 0139) is what pins it. The contract is
  the API as `terp openapi` composes it, in the development environment by default, so a route
  mounted only in some environments appears as that composition has it.
  `terp openapi` is the writer, and when it overwrites a contract that differs it prints the
  same lines first. `api-client` generates the typed client from a tracked contract instead of
  exporting over it, and `terp release` carries the committed contract in the signed
  manifest's `inputs`. The signature vouches for the file its commit holds, not for the app
  serving it: the `api-contract` check holds the file to the app, and `sign` signs only a
  release whose `api-contract` passed in the gate (ADR 0200, under Security). The template no longer ignores
  `openapi.json`: after `copier update`, the next gate run writes the file, and an app commits
  it to adopt the check, or lists it in `.gitignore` again to stay out (untracking it first,
  `git rm --cached openapi.json`, if it was ever committed: the check asks git, not the
  ignore rules).
- **A native mobile client can stay signed in with its refresh token in the body (ADR 0195).**
  The refresh token rode only an `HttpOnly; SameSite=Strict` cookie, and every one of those
  properties is a browser's: to an app on a phone a `Set-Cookie` is just a header, and where
  its HTTP stack keeps a cookie store at all, that store is ordinary application data rather
  than the keychain or keystore a credential that lives for weeks belongs in. So such a client
  logged in again every 15 minutes or kept the cookie somewhere it should not.
  `build_login_module(..., native_clients=NativeClients(reason=...))` now mounts
  `POST /api/v1/auth/native/login` and `POST /api/v1/auth/native/refresh`, which answer
  `{access_token, refresh_token, token_type}` and set no cookie, and
  `POST /api/v1/auth/native/logout`, which takes `{refresh_token}` and revokes its whole family
  without rotating it: the body counterpart of 0.36.0's cookie-only logout, so a client whose
  access token has expired signs out without minting a successor. They run the same family,
  rotation, reuse detection (a rotated token replayed after `REFRESH_ROTATION_GRACE_SECONDS`
  revokes the whole family) and revocation on logout, deactivation and password reset, through
  the same seams, and `/native/login` takes the credential rate limit `/login` takes. All three
  refuse a request with browser provenance, an `Origin` header, any `Sec-Fetch-*` header
  (matched by its prefix, so one the standard adds later counts too) or the refresh cookie,
  with 403 `native_client_only`, as a dependency of the route that runs before the body is
  validated or any credential read, so a page can never be handed a token its script could
  read. A hybrid app, whose page runs at a custom-scheme origin the
  cookie never reaches, calls the native routes from its native layer and gives its page only
  access tokens. Off by default: an app that does not declare it mounts nothing
  new and its contract is unchanged. A blank reason, or native clients without the refresh
  seams, is refused at construction. The two that mint a credential refuse an
  `Idempotency-Key`, as every credential route does, and take the same authenticated snapshot
  `/login` and `/refresh` take (ADR 0193): a family is issued at the epoch the sign-in
  captured, and a refresh whose family epoch no longer matches is refused. The minted refresh-token field carries the same governed
  marker the access token does, so the auth capability's `schemas_exclude_sensitive_fields`
  budget moves from 1 to 2. The reference app opts in; its committed contract and authority
  baseline record the three routes. `AUTH_NATIVE_LOGIN`, `AUTH_NATIVE_REFRESH` and
  `AUTH_NATIVE_LOGOUT` are exported beside the other auth operations.
- **A person can open, prove, recover and close their own account (ADR 0196).** The users
  capability had only operator operations, so an app with consumer accounts wrote the public
  half itself, which is where an address gets enumerated, a reset token works twice or ends up
  in a server log, and a stolen access token closes an account. `build_accounts_module` over
  a `SelfService` declaration mounts `POST /api/v1/accounts/sign-up`, `/verify`,
  `/password-reset`, `/password-reset/confirm` and `/me/close`. Sign-up takes only the
  address. An account exists only once the token mailed to it is redeemed at `/verify` with
  the password the account opens with, so whoever asked cannot choose it, at the viewer rank,
  and inactive when the app approves accounts (ADR 0142). A request about an address answers
  `202` with the same body and headers, and sends the address exactly one message, whether or
  not it has an account: the link, or a notice that the address already has an account or has
  no password to reset. Addresses compare without regard to case: a self-service account is
  stored lower-cased, and a sign-in reaches it in any spelling, because the identity lookup
  tries the address as written and then lower-cased. One that is not a single mail address
  is a 422 that does not repeat it. Tokens are sealed, expire (24 hours for a
  sign-up and 1 hour for a reset by default, a lifetime the mail states without rounding it
  up), work once through a new `identity_account_token` row that stores only their digest,
  and travel in the URL fragment. Every route backs off and never locks out (ADR 0147), and a
  redemption's counter is the caller's own, so bad tokens from many callers never hold up an
  honest one. Closing needs the password again, refuses the last administrator, ends every
  session, and scrubs or removes the account as declared, in one write. Building the module
  with `AccountDeletion.REMOVE` is refused while a reference the app's metadata holds would
  refuse the delete, naming each one and both remedies; one the build cannot see is met at
  the close, which scrubs the account instead and says so in a warning. Off by default, and refused when
  it is built without a reason, before `configure_mail`, or in production with a link that is
  not https, which outside production is logged as a refused state. A throttle store each
  worker keeps is accepted and said out loud, as the platform's own is (ADR 0036). The module
  declares `MAIL_SEND`, so a boot whose job catalog lacks it is refused. The mail capability
  gains `mail_is_configured()` and exports `parse_address`, and `terp-cap-users` now depends
  on `terp-cap-mail` and `cryptography`. Each mail is queued from inside its token row's write,
  so with the durable outbox the two commit or roll back together, and a mail's text, a link's
  token included, rests in the outbox sealed (ADR 0199, under Security).

- **A file's bytes are handed out from where they rest (ADR 0201).** The files capability's
  storage port grows one optional method, `link(key, *, ttl, content_type, disposition)`: a
  store that signs URLs hands the bytes out itself, and the default, `None`, leaves them to
  the API. `FileService.link` mints a short-lived link only after the checks a download
  passes (row scope, then quarantine), from the store the row itself names; where that store
  cannot sign, the capability signs an **app-signed link** of its own, a token sealed under a
  `files.link` sealing domain and served by `GET /api/v1/files/link/{token}`: the capability's
  one public route, declared with `Policy.public(reason=...)`, rate-limited, answering an
  expired, altered or foreign token with the same 404, and re-checking the scan verdict before
  it streams. `GET /api/v1/files/{id}/link` mints a link under the module's policy, with a
  lifetime of an hour by default and 24 hours at most, and `inline` honoured only for a type a
  browser renders without running anything in it (image, audio, video and PDF; an XML image
  such as SVG is a document with script in it and stays an attachment). `link_for` is the
  serve-through form: a
  module mints a link through its own authorized row and a declared `FileRef`.
- **Two object-store adapters, as extras.** `terp-cap-files[s3]` installs `S3Storage`, which
  takes the SDK's own client and a bucket and links with a presigned `GET`;
  `terp-cap-files[azure]` installs `AzureBlobStorage`, which takes the SDK's `ContainerClient`
  and links with a read-only SAS, signed with a user-delegation key when a `BlobServiceClient`
  under an Entra credential is given, with the account key when the container client holds
  one, and not at all otherwise (the API then serves the bytes). Both carry the download's
  media type and disposition in the link, so a client is told the same thing by either path;
  both map a vanished blob to the typed 404 and a provider failure to the typed 502 with the
  provider's text kept in `log_context`. Building the Azure adapter without its extra fails
  at boot with the install line (`StorageSdkMissingError`); the S3 adapter takes the SDK's
  own client and imports nothing, so there a missing extra surfaces where the client is built.
- **`Range` on the two routes the API serves bytes from.** The authenticated content route and
  the app-signed route honour one `bytes=` range (`206` with `Content-Range`, `416` for a range
  the file cannot satisfy, `Accept-Ranges: bytes` on every answer); a stream that cannot seek
  is read forward to the offset. `terp guide files` carries the recipe.
- **An app may be API-only (ADR 0202).** The template asks one more question, `frontend`,
  answered yes by default. Answered no, it renders an app with no screens of its own: no
  `frontend/` and no `conformance/`, no `web` service in either Compose file, no `web` role in
  `workbench.json`, no `web` unit in `deployment.json`, and no Node steps in the app's own CI;
  `layout`, a frontend's shape, is neither asked nor recorded. The `api` unit is then the
  deployment's only way in, so the generator publishes it on `${API_PORT:-23200}:8000`
  whenever a declaration has an `api` unit and no `web` unit (an existing generated app
  without one takes the port with its next `terp deployment render`; several `api` units with
  nothing in front of them are refused), and `trusted_proxy_hops` stays at the platform's 0 in
  production, because nothing in the profile proxies. A `terp verify` check that runs `npm` in
  a workspace the app does not have reports itself *not applicable* and passes, as
  `frontend-tests` and `api-client` already did; its JSON record says so, and the release
  claim composes each assurance lane from the checks that ran, with a lane composed only of
  such checks `not-run`, never `passed`. The template-acceptance lane renders and holds the
  variant, and Terp Studio's wizard offers it beside the starting screens.

### Changed

- **Certified against terp-spec 0.42.0, and the runtime security evidence is held to its
  cases.** The four pins (`pyproject.toml`, `terp.arch.SPEC_VERSION`,
  `@terpjs/eslint-boundaries`'s dependency and its `SPEC_VERSION`) and both mirrors'
  `SPEC_RELEASE` move to it; the mirrored deployment and workbench schemas and fixtures are
  byte for byte the ones 0.42.0 publishes. 0.42.0 carries the standard's runtime security
  cases, and `docs/security-boundaries.md` now names the case each row is evidence for.
  `test_runtime_security_evidence` holds the index to the pinned release: every packaged case
  has a row, every case a row names is one the standard has, and every test file and function
  a row names exists. The ten cases this release's evidence runs ahead of the pin, for refresh
  rotation, native clients and self-service accounts, sit in a declared window for terp-spec
  0.43.0 that must be empty once the pin reaches it.
- **A public website has a defined way to connect to a Terp app, and is still not a kind of
  Terp app (ADR 0197).** ADR 0123 refused websites as an application kind and recorded that
  nothing here would change for them. Its reasoning stands; that consequence is amended. A
  site is a separate client that reads published content from one app's API at build time,
  from a public read route with no credential in its build, and never connects to the app's
  database. ADR 0197 names the four
  things such a site declares about itself (where its content comes from, how its build
  authenticates, what rebuilds it, and the unit it deploys as), and
  moves the design tokens from a copy to an exact pin of `@terpjs/contract`, so a site keeps
  the provenance of the contrast gate and the pairs it measures. A site's lint is its own,
  from stock plugins, and a site claims nothing of Terp: no profile, no conformance level.
  This release builds the first thing a site needs, the committed API contract it pins (ADR
  0194, above). The deploy recipe, which ADR 0198 proposes, and the reference site it builds
  follow as changes of their own.

### Fixed

- **A hard delete that a foreign key refuses is a 409 again, not a 500.** The conflict an
  integrity error maps to withholds the row's personal values from the database's text, and it
  read them from the row. A refused flush had expired that row while its session waited for a
  rollback, so the read tried to load it and raised, and the typed conflict became an
  unhandled error. The values are now read from what the row holds in memory, never loaded, so
  the refusal is the uniform `ConflictError`, its personal values withheld, and the session
  takes the next write once it is rolled back.

### Upgrade notes

- **`terp release sign` reads a gate document only in the version the commit's own `terp-cli`
  writes (ADR 0200).** The gate runs the commit's pinned toolchain and `sign` the newest, so a
  commit pinning `terp-cli` below 0.36.1 has a gate that records the claim alone: its version 1
  document is still accepted, and signed over the claim, as before. A commit pinning 0.36.1 or
  later is signed only from a version 2 document: a version 1 document for it would skip the
  checks, and a version 2 document for an older pin is another toolchain's gate, so both are
  refused with the command that writes the right one, `uv run terp release gate` in the
  commit's checkout. A release whose profile is red is now refused although its claim holds;
  the check an operator is likeliest to meet is `conformance`, which needs the development
  stack running where the gate runs. A lane that stands in for the gate's `terp verify` run
  now stands in for every check's verdict by id, and the gate composes the claim from it.
- **Mail an earlier release queued delivers as it is, and rows it already dispatched keep their
  plaintext (ADR 0199).** A pending row is read in its plaintext form, so the worker sends it;
  that reader stays through the 0.36 releases. Nothing rewrites a dispatched or dead-lettered
  row, so the recipients and text of mail sent before this release stay readable in
  `outbox_message` until those rows are removed; the tokens in them stop working within a week.
  After a key rotation, keep `SECRET_KEY_DECRYPT_FALLBACKS` until `terp secrets reseal` reports
  nothing left, queued mail now included. An image that installs the capabilities one by one
  gets `cryptography` with `terp-cap-mail`.
- **An app that pins this release is signed by a signer image of this release or newer.** Its
  declaration is read against Terp Standard 0.42.0, and an older signer refuses it ("update the
  signer image first"), as after every move of `terp.arch.SPEC_VERSION`.
- **`terp-cap-users` depends on `terp-cap-mail` and `cryptography` (ADR 0196),** and the
  identity capability gains the `identity_account_token` table, created by
  `terp migrate upgrade` after 0.36.0's refresh-family migration. An image that installs the capabilities one by one installs
  `terp-cap-mail` beside `terp-cap-users`, as the reference app's Dockerfiles now do.
- **`terp-cap-files` depends on `cryptography` (ADR 0201),** because an app-signed file link
  is a sealed token, and offers two extras for its object-store adapters: `[s3]` installs
  `boto3` and `[azure]` installs `azure-storage-blob`. An app that uses neither installs neither.
- **A generated app with an `api` unit and no `web` unit publishes the api (ADR 0202).** Its
  next `terp deployment render` writes `${API_PORT:-23200}:8000` on that unit, and
  `terp verify --only generated` is red until it does. A deploy tool that holds the
  generator's closed list of interpolations carries the new one before such an app is
  deployed through it.

## 0.36.0 — 2026-11-04

### Security

- Enforce a permission's role floor and current grant together, including dependency
  requirements and access projections. Realtime connections recheck current grants and
  audiences at redemption, delivery, inbound frames and idle heartbeats.
- Reauthorize stored idempotent responses through the current request dependencies and
  an explicit read-only replay authorizer. Undeclared replay is refused while preserving
  the deduplication record; credential-minting routes reject idempotency keys.
- Scope ORM relationship and alias reads to the same tenant and soft-delete predicates
  as direct reads. A denied soft-delete or bespoke save leaves no dirty mutation for a
  later allowed commit; an existing row cannot be relabelled as a creation to restamp
  ownership. Outbox finalization compares the current claim in the database update.
- Bind authenticated authority and the revocation epoch to one snapshot, bind OIDC
  callbacks to their initiating browser, and revoke a presented refresh family even
  when logout has no bearer. Refresh families issued by the router carry their epoch.
  Custom auth/refresh integrations need the migration in
  [authentication transitions](docs/authentication-transitions.md); bundled compositions
  are updated and the identity schema change is additive.
- Enforce one elapsed network deadline across outbound socket operations and refuse
  compressed responses before decoding. Upstreams must support identity encoding.
  Synchronous OS name resolution is charged to the budget but cannot be cancelled;
  [egress documentation](packages/backend/capabilities/egress/README.md) states the limit.
  Mail security strings are normalized and validated before any transport is opened.
- Webhook signatures now authenticate event type and delivery identity together with
  timestamp and body. Receivers must adopt the version 2 representation in
  [webhook signatures](docs/webhook-signatures.md); no unsigned metadata fallback is sent.
  File references require authority to bind the target, including reassignment.
- Preserve authorization schemes while redacting formatted log templates, so
  `Authorization: Bearer %s` cannot lose its credential label before interpolation.
- Raise affected Python dependency floors, update frontend security overrides, and make
  dependency audit failures block CI (moderate and higher for npm). A separate lane audits
  and tests the minimum runtime dependency combination. The remaining low-severity
  build-tool advisory and its follow-up are recorded in
  [security boundaries](docs/security-boundaries.md).

### Changed

- **A generated app's production images build on newer bases.** terp-arch's base-image table
  moves uv from 0.13.4 to 0.13.7, `node:26-slim` from Node.js 26.12.0 to 26.13.0 and
  `python:3.14-slim` from Python 3.14.8 to 3.14.10, each by digest; the digest the nginx base's
  tag names has not moved. The template's two production Dockerfiles are written from the
  table again, and the signer image moves with the Python base. An app on
  `"build": "generated"` takes the new digests with `terp deployment render`.
- **A Dependabot pull request against the template's Dockerfiles explains itself.** Those
  Dockerfiles are rendered from the base-image table (ADR 0187), so a pull request that moves a
  digest in them always fails the gate, and it is still the only sign that a patched base
  exists. It now arrives as one grouped pull request a week, and the comment beside it in
  `.github/dependabot.yml` and the gate's failure message both say what to do with it: read the
  current digest of the tag the table names, move it in the table, write the template from the
  render with `TERP_WRITE_GOLDENS=1 uv run pytest tests/architecture/test_deployment_generator.py`,
  and close the pull request. Its own digest is not to be copied: Dependabot cannot see the tag
  on a `FROM` line pinned by digest alone, and two of the last three it proposed were another
  tag's image.
- **TypeScript 6.0, in the workspace and in the generated app.** Every frontend package, the
  example app, the workbench and the template move from `^5.9.3` to `^6.0.3`, and so does
  `@terpjs/contract`'s runtime dependency, which `terp-routes` reads module manifests through.
  6.0 is the last release on the JavaScript compiler and sits inside typescript-eslint's peer
  range, so the boundary linter runs unchanged. Its deprecations are exactly what TypeScript 7
  removes, and no tsconfig here or in the template uses one. TypeScript 7 stays out:
  typescript-eslint refuses to start on it, and the compiler API `terp-routes` reads moved
  behind `typescript/unstable/*` in 7.0.
- **The template gives openapi-typescript the app's own TypeScript.** The latest
  openapi-typescript declares `typescript: ^5.x`, so on 6.0 a generated app's `npm install`
  fails with ERESOLVE before anything runs. The template's `overrides` now carries
  `"openapi-typescript": { "typescript": "$typescript" }`, scoped to that one package rather
  than `legacy-peer-deps` for the whole tree; on 6.0 it writes the same `schema.d.ts` byte for
  byte. The workspace root carries the same entry, because without it npm installs but hoists a
  second TypeScript that typescript-eslint picks up, and the linter then reads a different
  compiler from the build. A test holds the override to the peer range that made it necessary:
  when a release declares another range, it fails and names what to delete. An existing app
  receives the bump and the override together with its next template update.
- **A generated app's Dependabot holds back the TypeScript major the framework does.** Its
  frontend updates arrive as one grouped pull request, and a TypeScript major outside
  typescript-eslint's peer range fails the whole install, so the group failed every week with
  every routine update in it. The template's `.github/dependabot.yml` now ignores TypeScript
  majors the way this repository's own does, and a test keeps the two together.

### Fixed

- Jobs now commit their audited service mutations as one transaction and roll them back
  on handler failure. Independent webhook delivery and sync failure journals are persisted
  after that transaction finishes, preserving failed attempts without committing business
  changes. Sync failure journals preserve winning concurrent updates and distinguish
  attempted work from rolled-back local writes. PostgreSQL sync acquisition and heartbeats
  use independent custody transactions; finalization fences the business commit and release
  follows transaction completion. SQLite retains its database-wide write-lock limitation,
  documented in the [sync contract](packages/backend/capabilities/sync/README.md).
- Production-refusal classification works when the checkout itself is under a `src`
  directory.
- **`@terpjs/react-core` type-checks under TypeScript 6.** `Combobox` chose its first active
  option with an expression TypeScript 6 rejects as always nullish (TS2871). react-core ships
  its source and an app compiles it with its own compiler, so an app on 6 failed its typecheck
  inside the package, not in its own code. The expression is split in two; behaviour is
  unchanged.

- **A date picker and the DataView page-size trigger name the value they show (WCAG 2.5.3).**
  Each trigger was named by its label alone, and `aria-label` replaces a button's content in
  its accessible name, so a picker showing "Jan 15, 2026" was announced as "Due date" and the
  page-size trigger showing "25" as "Rows per page": a screen reader never heard the value, and
  a voice-control user saying what they could see named nothing. Each is now named by its label
  and then the text it shows. No framework string is added, so every locale catalog stays
  complete. `DatePicker` and `DateRangePicker` also take `aria-labelledby` and
  `aria-describedby`, which `Field` passes and they used to drop: in a `Field` the trigger is
  named by the label text rather than by the whole label with its hint and error, and is
  described by the hint and the error.
- **A `TerpProvider` unmounted while its boot check is out no longer acts on the answer.** The
  boot carried on after the provider was gone: a late answer still set state, a restored token
  still asked for `/me`, an SSO landing still finished, and a backend that never answered still
  printed the "did not answer" warning for an app no longer on the screen. In a test suite that
  is a failure, not noise: React reads `window.event` to schedule the update, so an answer that
  lands after the test environment is torn down fails the run with "window is not defined",
  attributed to whichever file last rendered the provider. A provider now sets nothing and asks
  for nothing once it has unmounted, and a boot that a re-run effect replaced reports nothing
  either, so under StrictMode that warning prints once rather than twice.

## 0.35.0 — 2026-11-02

A value only a deployment needs had to be required everywhere. `environment.schema.json` could
say that a variable must be set, but not where, so `JOB_SYSTEM_ACTOR_ID` — which a production
boot refuses without and the development loop only warns about — was required in the
development loop too, and a workbench asked for it there from somebody who could not produce it.
A declaration can now say where it is required.

And a tool that deploys a Terp app had to assume the template's four service names, an
assumption that fails without a word the first day an app adds a worker, a shared store or a
second deployable. An app can now say which units it deploys, and its gate checks that what it
says is true.

And a generated app's production image could ship versions its gate never ran. The backend
image installed the app wheel with `uv pip install`, which ignores `uv.lock` and resolves every
package from the index again at build time; the frontend image ran `npm install`, which
rewrites a lock that disagrees with `package.json`. Both images now install exactly the
committed locks, in layers that an edit to the app does not invalidate.

And the file that says how an app's development loop is driven, `workbench.json`, was read by
two programs with two copies of its words, and they disagreed: about two command slots, about a
block of seam variables one of them never read, about which of two entries in one role counts,
and about what to do with a file it could not read. The words now have one owner, the Terp
Standard, and a reader says what it does with a version it does not know.

And every app that grew a worker, a scheduler or a files volume edited the template's
production profile, then met that edit as a merge conflict on every update after, while
nothing guaranteed the files built, installed the audited locks or kept secrets out. The
framework now has a generator for an app's three production build files, and the template's
own three are its render of the seed declaration, held byte for byte, so a hardening change is
made once (ADR 0187). An app can now declare `"build": "generated"`: `terp deployment render`
writes those files from its declaration, and the gate refuses a committed copy that is not the
render. The template asks the same question, `terp deployment adopt` moves an existing app into
that state and back, and from then on `copier update` leaves the three files to the generator,
so a framework update is a re-render and never a merge.

And a release could be cut only by whatever built the images, from whatever its working copy
held, with nothing anyone could check afterwards: the job that ran the app's tests also held
the push credential, and nothing said which commit an image was built from. A declared app is
now released in three jobs, `terp release build`, `gate` and `sign`, so that no job that runs
the app holds a credential or writes into what is built, and the result is a signed manifest
that `terp promote` verifies before it pulls anything and deploys without rebuilding.

And the development loop stopped services without a word. After a Python dependency change
the API came back on the new image and the worker, the scheduler and the companion beside it
stayed stopped; after a frontend dependency change the whole backend could stay stopped; and a
settings change could be undone by the next rebuild. Every service on a rebuilt image now comes
back on it, once per change, and a settings change applies itself.

And a deployment with a worker, a scheduler and a shared store could not get a true answer to
the four questions it asks of them. Readiness asked the database alone, so an instance that had
lost the shared store it was told to require reported ready while every request failed. A
worker stuck in a job that never returned was exactly as healthy as one draining the outbox,
because nothing checked a worker at all. A stopped worker drained the outbox empty before it
let go, and a Celery worker killed mid-job took its job with it. A cron time that passed during
a deploy left no trace. Readiness now asks every store a deployment made mandatory, a worker
and a scheduler write a heartbeat their container is checked on, a stop finishes or gives back
the work in flight, and a schedule says what a missed tick becomes (ADR 0191).
And two things a fresh render did in production went untested. An app with file uploads had no
volume behind the files capability's storage root there: only the development compose file
mounted one, so stored files lived in the API container and went with it at the next deploy.
And an app rendered with single sign-on could not boot in production at all, configured or not:
its composition root built the federated-identity service with no allowlist, which production
refuses. The production profile now keeps the files in a volume the runtime user owns, the
template reads the allowlist from `OIDC_ALLOWED_EMAIL_DOMAINS`, and template acceptance boots
every render in production mode.

And a release could not be rolled back across a migration without restoring its database. The
boot guard refused any revision its code did not define, which could not tell a newer
release's revision from a history rewritten after it was applied, so starting the previous
release again failed at its `migrate` step, and the only way back was the backup taken before
the upgrade, losing every write since. A revision now says whether it is expand-only, a raised
mark is held to a closed list twice (by `terp check` and by the migration run, before its DDL),
the run records every revision it applies, and the guard admits a database one expand-only run
ahead. The previous release's own `terp migrate check` decides, before a rollback is offered,
whether it is restore-free (ADR 0185).

And changing `SECRET_KEY` broke the deployment it was changed in. The key both signs and seals,
and its one fallback list only verified access tokens: after a change every sealed config value,
webhook signing secret and MFA enrolment stopped opening, and every refresh session ended at its
next refresh. A previous key now goes in two lists with two clocks, one that only verifies and one
that only decrypts, and `terp secrets reseal` moves what was sealed under it to the new key.

And a production process wrote its log in three shapes. The app's own records were JSON
without a timestamp; uvicorn's startup, shutdown and access lines were plain text, the access
line naming the raw path with its ids and any query-string token; and a traceback nothing caught
was a plain block. Nothing said which rule the guard decided by, no code read an `AppError`'s
`log_context`, and an unexpected exception was written twice. Every line is now one record in a
versioned schema.

The log redacted secrets, and nothing could tell it which fields held personal data: an email
address is a string like any other. A model handed to the log wrote every field, and a signup with
an address already taken wrote the address, because the 409's context repeated the database's
refusal. A field now declares itself personal, and the log, the audit trail and event definitions
read the declaration.

And the destructive-migration rule knew drops and type changes and nothing else, so a rename
or a NOT NULL tightening of an existing column passed the gate. Both break a deploy the same
way a drop does: the release still running reads the old name, and the first row that holds
`NULL` refuses the tightening. Neither shows on a scratch database, which holds no rows and
runs no old release. The rule now reads every step of that kind, and each finding says how to
split it across releases.

### Security

- **A rendered environment file can no longer be baked into an image.** The template's
  `.dockerignore` named `.env` and `.app.env` at the project root only, while `.gitignore`
  keeps them out of a commit at any depth, together with `.env.*` and the per-service
  `.app.<service>.env` renders. So a `COPY . .` could bake `.app.worker.env`, or a
  `frontend/.env.local`, into a layer. The `.dockerignore` now carries every pattern the
  `.gitignore` keeps out of a commit, written to match the same paths, and a template test holds
  the two files to each other path by path, so a secret-bearing pattern added to one and not
  the other fails the gate. Local databases with SQLite's `-wal`/`-shm` sidecars, the files
  capability's `var/` storage root, caches and test output are excluded too, and `.gitignore`
  gains the ones it lacked. The framework's own root `.dockerignore`, the example app's build
  context, carries the environment-file patterns at any depth as well.
- **A refused setting no longer prints its value.** When the settings object refused a value,
  Pydantic printed a shortened copy of the input beside the error, and for a production boot
  refused over another field that copy ended in the tail of `DATABASE_URL`, which is where its
  password is. Every settings error now names the field and the rule and nothing of the value,
  and a refused production boot is written as one log record. ADRs 0188 and 0189.

### Added

- **`deployment.json` declares how an app is deployed, and the gate holds it to the truth.**
  At the project root, it names the units of the production profile: each one's role, its
  health and liveness paths, the migration histories it owns, the variables it needs, its
  start order, whether it holds state and how that state is backed up, and the closed
  `rollback` strategy. A database or shared store is named by `kind` and `version` from the
  framework's datastore table; every other unit is built from the checkout, and there is no
  `image` key, so the file cannot name a registry. It sits in exactly one of four states:
  absent (undeclared, and every check passes as before), `"build": "own"`, `"build":
  "generated"` (refused until a generator ships), or `{"unmanaged": true, "reason": "..."}`.
  The words are the Terp Standard's `deployment-declaration.schema.json`, carried in
  `terp-arch` as a byte-for-byte mirror and applied as written. Two `terp.arch` rules read it
  from files alone, so `terp check` holds an app to them: `deployment_declaration_is_readable`
  (the schema, one state, unique ids, a `size` that is a key of `sizes`, a kind and version
  the table carries, every path it leads to inside the checkout and never the development
  compose file) and `deployment_declaration_tells_the_truth` (a unit is a service of the
  resolved profile, a restated `command` or `dependsOn` is the profile's own, an `env` name
  reaches the service, a `kind` unit runs exactly the table's image, `externalDatabase` never
  stands beside a profile that still runs a database). `terp verify --only deployment`, in
  every profile, runs both and adds the app part: a claimed migration history some package or
  module owns, and health paths the API serves. A deploy-policy key (who may publish,
  approvals, access, gate policy) is refused with its own message, because a commit could
  lower a policy kept there. Truth only: a service the file does not name, no frontend, three
  APIs or a stateful unit with no backup is never red. The template writes the file once, at
  `copier copy`, describing its own profile, and `copier update` never creates it, so an app
  rendered before it stays undeclared until it declares itself. `apps/example` and the
  reference app are declared, and the reference app's CI lane runs the check. `terp guide
  deployment`. ADR 0184; ADR 0185 records the schema window a restore-free rollback will
  need, and is not built.
- **`terp verify --only locks` refuses a managed app whose images cannot be built from what it
  commits.** The template's production images install exactly `uv.lock` and
  `frontend/package-lock.json` (Changed, below), so a dependency added to a manifest without
  re-locking is an image that cannot be built, and the first to hear of it was whoever ran the
  deploy. For an app whose `deployment.json` declares units a deploy tool builds, a lock that is
  missing or stale is now red, in one message per lock that names the file and the fix (`uv
  lock`; `npm --prefix frontend install`; then commit the lock). Each package manager answers for
  its own lock, offline and changing nothing: `uv lock --check` and `npm ci --dry-run`, the very
  install the web image runs; a tool that is not on PATH is a refusal, never a pass. An app with
  no declaration, or one that declares itself `unmanaged`, is told the same as a note, and a
  `deployment.json` that cannot be read is held as managed. It is its own check rather than part
  of `--only deployment`, whose red list ADR 0184 closes on truth about the declaration; a stale
  lock contradicts nothing the declaration says. In every profile, after `deployment`.
- **`SMTP_CA_FILE` names the authority a mail relay's certificate must chain to.**
  `MailSettings.ca_file`, read from `SMTP_CA_FILE` by `mail_settings_from_environment`, is the
  absolute path of a PEM file whose CA certificates replace the system's trust store for the
  relay connection alone, for a relay whose authority is a private one: a TLS mail catcher a
  test environment is given, an on-premises server. It narrows who may vouch for the relay and
  cannot loosen how it is checked: certificate, hostname and the TLS 1.2 floor are verified the
  same either way, and there is still no setting that turns verification off. A missing,
  relative or unreadable file refuses the boot instead of the first send, and so does a CA file
  beside `SMTP_SECURITY=none`. Until now such a relay was reachable only through a process-wide
  `SSL_CERT_FILE`. ADR 0150, amended.
- **A closed datastore table, and the production profiles pin it.** `terp-arch` publishes
  `datastore-table.json`: one image by digest per datastore kind and version, in the format
  the standard's corpus uses. It carries PostgreSQL 17,
  `postgres@sha256:b0f9560a2de083e2cc7382e75f808c7381a32852a7ec49117deedb300e552b24`, the
  multi-platform image index of 17.11 on Alpine 3.24 that `postgres:17-alpine` named when it
  was read. The template's and `apps/example`'s production profiles run exactly that image
  instead of the moving tag.

- **`"requiredIn"` names the environments a value must be set in.** A non-empty list of
  distinct `ENVIRONMENT` values (`local`, `staging`, `production`) on a declaration; the
  top-level `required` keeps meaning every environment, and a name in both is refused.
  `env-seams` refuses a malformed list in the same words as Terp Studio's reader, `terp env
  check` holds `.app.env` — the development loop's file — to what `local` needs, the template
  declares `JOB_SYSTEM_ACTOR_ID` with `"requiredIn": ["production"]`, and `terp guide
  environment` documents the field. An existing manifest reads exactly as before. ADR 0180.
- **A public-safe reference app, run in CI.** `apps/reference` is the stand-in for a real
  client application wherever a lane needs one, and it is rendered, never committed as a
  render: `tools/render_reference_app.py` runs `copier copy` with pinned answers, grows the
  rendered `pyproject.toml` at named anchors, and lays an overlay over it. One module with two
  records uses each of the capabilities a grown app reaches for, once, through its own seam:
  the outbox worker, the scheduler, file storage, mail to a development catcher, one call to
  one declared host, and a companion source root running as its own service on the backend
  image. `template-acceptance` gains a `reference` variant that runs the app's suite and `terp
  verify --profile quick`, then brings up its development stack and drives a notice's mail
  and a snapshot's fetch and storage through it. The overlay's copies of template-owned files
  are pinned to the template's digests, so a template change that would need carrying into a
  grown app fails the gate until it is carried into this one.
- **`workbench.json`'s words are the Terp Standard's.** `terp-arch` carries
  `workbench-declaration.schema.json` from terp-spec 0.40.0 byte for byte, in
  `terp.arch.workbench`, and `terp verify --only workbench` reads every list from it and applies
  it: the versions, the nine command slots, the roles, the fields resolved by role, the reserved
  variable names and the deployment-profile markers. A test compares the copy, and the spec's
  fixtures carried beside it, with the pinned spec once a release that ships them is pinned, and
  every fixture is read through the checker. ADR 0186.
- **`terp workbench adopt` carries a declaration forward to a schema version.** The template seeds
  `workbench.json` once and the app owns it, so a later vocabulary never reached an app that
  already had one. `adopt` shows the diff and writes only with `--write`; it refuses a version
  the vocabulary does not define (today that is every version but 1, so `--schema 2` writes
  nothing), a file it cannot read, and a fact it cannot represent: a declared service the compose
  file no longer defines, a fixed host port, two port variables for one service, a seam the compose
  file never reads. It carries over everything the compose file cannot settle. `--check` writes
  nothing and fails when adoption has something to write, for an app's CI to opt into; it is not
  part of `terp verify`. ADR 0186.

- **`terp.arch.deployment.generate` renders a deployment's build files from its declaration.**
  A pure function of the typed declaration, `[project].name` used verbatim, whether
  `frontend/package-lock.json` exists, and the framework release's tables: the datastore
  table, a new base-image table (the four bases by digest, with the tag each was read from), a
  new system-package table (empty in this release), and a recipe per datastore kind (its data
  path, its healthcheck, its own environment and the variable the backend units reach it
  through). It renders `docker-compose.prod.yml`, `Dockerfile.prod` when a unit runs the backend
  image and `frontend/Dockerfile.prod` when a `web` unit is declared, or refuses, with the field,
  what is allowed and `own` as the way out, what it cannot render faithfully: another profile
  name or an override, an external database beside a database unit, a datastore without its
  kind, two databases, a declared migration step, a role with no command of its own, a web tier
  with no single api to proxy to, a start-order cycle, a volume without its mount or mounted
  anywhere but `var/files`, any system package, a project name compose or Docker refuses, and
  more, one golden sample each. Its output is ASCII, LF, in declaration order, with every
  declared value double-quoted and each `$` doubled, so compose passes it on as written; ten
  golden samples, `hostile-values` among them, hold it byte for byte, across processes and
  hash seeds, under YAML 1.1 and 1.2, and through `docker compose config`. ADR 0187.
- **`"build": "generated"` is accepted, together with its drift check.** The reader reads it and
  the Terp Standard's two words for it: `generator.systemPackages`, valid only beside
  `generated` and each name one the system-package table carries (none in this release), and
  `volumes[].mount` (`{"path": "var/files", "units": [...]}`), required under `generated` and a
  restatement the truth rule now holds to the profile under `own`. The new `terp.arch` rule
  `deployment_generated_files_match_their_render`, which `terp check` runs, refuses in the
  generated state a committed `Dockerfile.prod`, `frontend/Dockerfile.prod` or
  `docker-compose.prod.yml` that is not the render (with a short diff and the fix), a
  generator-owned path the declaration renders nothing for, a declaration the generator cannot
  render (in its own words, naming `own` as the way out), a `[project].name` compose or Docker
  refuses, an environment file a unit loads that git would commit (asked of `git check-ignore`)
  or the build context would carry (asked of a matcher with Docker's own `.dockerignore`
  semantics, held to Docker's builder by a test), and a `deploy_build` in `.copier-answers.yml`
  that disagrees. It is silent for an undeclared app, `own`, `unmanaged` and an unreadable
  declaration.
- **`terp verify --only generated`** runs that rule in every profile, category `build`, with
  notes for what it does not judge (the git half outside a work tree) and for a profile `terp
  release` will refuse (no migration step and other than one api unit). An answers file that
  records no `deploy_build` is red: its template version does not ask, and its next `copier
  update` still renders the three files over the generator's.
- **`terp deployment render [--check]`** writes the render, every file or none, removes a
  generator-owned file the declaration no longer renders, and refuses every state but
  `generated`; `--check` writes nothing and runs the rule.
- **The template asks who writes the build files.** `deploy_build`, a copier question, `own`
  by default or `generated`, recorded in `.copier-answers.yml`. Under `generated` the template's
  `_exclude` keeps `Dockerfile.prod`, `frontend/Dockerfile.prod` and `docker-compose.prod.yml`
  out of every copy and every update, so an update neither renders nor merges them and a
  generator path the declaration no longer renders is not created again. The seed is now
  `deployment.json.jinja` and takes its `build` from the answer; it is still written by `copier
  copy` alone, so an update never creates it. A fresh `generated` copy has none of the three
  files until `terp deployment render` runs, and `terp verify --only generated` is red until
  then. Neither `deploy_build` nor `project_slug` has a validator: copier runs validators on the
  recorded answers during every update, so one would cut an app off from every template fix.
  ADR 0187 decision 4.
- **`terp deployment adopt` moves an app between the declaration's states.** It writes
  `"build"` in `deployment.json` and `deploy_build` in `.copier-answers.yml` together, and
  nothing else in the answers file: copier renders an update's old template version with the
  recorded answers, so the build files are the generator's from the very first update, with no
  template source, network, git or clean tree needed. `--build generated` needs a readable,
  true, renderable declaration and scaffolding from a template version that asks the question;
  it renders, removes a generator path the declaration does not produce, and prints the diff,
  which holds no build file for a template-shaped app at its template version. It refuses,
  writing nothing, a declaration the generator cannot render, a project name compose or Docker
  refuses, an environment file git or the build context would carry, and answers that record no
  `deploy_build`. `--build own` sets both back and changes no file, or, on an undeclared app,
  writes `deployment.json` from `docker-compose.prod.yml` as it runs: each service by what the
  profile says it does, a datastore pinned to the table's digest in the same change, a service
  on an image neither built here nor in the table refused by name, and notes for what a profile
  cannot say (a backup policy, env names). `--unmanaged "<reason>"` writes the opt-out and
  records `own`. `--dry-run` only prints. ADR 0187 decision 4.
- **Template acceptance runs the build-state round trip for real.** `tools/copier_round_trip.py`
  builds a template repository of four revisions from `template/` (before the question, as it
  is, and two later releases that each change `Dockerfile.prod`) and drives copier and `terp
  deployment adopt` through it, holding every step to the exact files it changes: own to
  generated, updates to the same and to a newer revision under generated (no build file, and a
  removed one stays removed), back to own, and an update that merges the newer release into the
  last render as an own app's edit; a generated copy rendered to the template's own bytes; and
  scaffolding that predates the question, refused until an update records the answer. The gate
  runs it wherever copier can be found. The matrix gains `reference-generated`: the reference
  app adopts `generated` with no build-file change, then is held to `terp verify --only
  generated`, its suite and `docker compose config` of its profile.
- **`terp release build`, `gate` and `sign`: a release in three jobs** (ADR 0187 decision 6).
  Each takes an exact commit, its full object name, and reads it from git's object store, never
  from a working copy. `build` writes that tree out as a pristine build context, builds every
  image the production profile builds in a BuildKit builder made for the job (pinned by digest,
  removed after it) with `--pull` and no cache import or export, pushes
  `<registry>/<image>:<tag>`, and writes BuildKit's own digests to `terp-release-build.json`.
  `gate` runs in a clean checkout of the commit: `terp verify --profile release --format
  assurance` with npm's scripts off, then the schedule catalog, read by running the pushed image
  with no network, a read-only filesystem and its own non-root user, through a docker
  configuration of its own that holds at most a pull credential. `sign` runs from the signer
  image, never the commit's toolchain, and runs nothing of the app: it repeats every refusal,
  validates the declaration with its own reader against the datastore table of the terp-arch the
  commit pins (whose wheel it fetches and holds to the SHA-256 the signer's release table
  carries), renders a generated app's files with that terp-arch in a process of its own and
  refuses a committed file that differs, checks every pushed digest in the registry over the
  OCI distribution API, reads the backend image's layers as data in a sandbox process and holds
  them to the commit (every file under `/srv/app` and `/srv/control_plane`, every bytecode file
  as the checked-hash compile of its source by the image's own base interpreter, every file of
  the app wheel, the installed set to the lock's runtime set, every other file of the
  environment to the `RECORD` that lists it, so an unlisted `.pth` file or `sitecustomize`
  module is refused, and the image's entrypoint, command, environment and user to what its
  Dockerfile makes of the pinned base's configuration), computes an SBOM per image,
  asks OSV about it, scans the history reachable from the commit with gitleaks, and signs the
  manifest as a DSSE envelope (`application/vnd.terp.release-manifest.v1+json`, Ed25519 or ECDSA
  P-256). The sandbox reads each layer under a layer's size limit (a client made for the first
  manifest had held every layer to 4 MB). `--signer '<json argv>'` is the production path, held
  to `--public-key` before anything is written; `--sign-key` is refused without `--test-key`. Refused from data, by name:
  an undeclared or unmanaged app, a declaration that cannot be read or is untrue, a committed
  `.terp-dist/` or submodule, a lock naming a path, a profile service on an image neither built
  here nor a datastore table digest, a datastore with no healthcheck, two migration steps or one
  with `--revision`/`--sql`, no step and other than one api unit, a built image that does not
  read `TERP_RELEASE_TAG`, a build with more than a context and a Dockerfile, a wheel that maps
  files elsewhere, a failed gate, and a secret in the history. `terp guide deployment`.
- **`terp promote` deploys a signed release without rebuilding it.** It verifies the envelope
  against `--public-key` (repeatable) before it parses the manifest, refuses a Terp Standard
  release newer than its own, reads the carried declaration against the manifest's own datastore
  record, audits a generated profile for every `$` and any YAML tag, and with
  `--require-generated` refuses an `own` release. Then it pulls each image by its signed digest,
  holds its id to the manifest's (an engine's local id is the manifest's digest on the
  containerd store and the configuration's on the classic one, and a refusal names both), tags
  it under the profile's name and the release tag, writes
  the carried profile and runs compose with only the variables the profile names: the
  datastores, a reading of every `alembic_version_*` table, the migration step exactly once, the
  rest, every `up` with `--no-build --pull never`. A deploy that fails on unchanged version
  tables is restore-free to undo, and `--undo-to <envelope>` starts the previous release after
  its own `terp migrate check`; a rollback in an invocation of its own is refused until
  `--rollback --restored`. ADR 0184 decision 9, ADR 0185 decision 6.
- **The signer image**, `packages/backend/cli/signer/Dockerfile`: terp-cli with its `release`
  extra installed by hash from this commit's wheels and the lock (`tools/signer_context.py`
  writes the build context), gitleaks and the docker client by digest, and the terp-arch release
  table. Each framework wheel is named by its file, never by its version, which the index also
  carries between two releases (pip took the published wheel, whose hash is not the build's, and
  the image did not build). It is run with the checkout read-only and the engine's socket and
  group (`terp guide deployment`), and reads a checkout its own user does not own: `sign` tells
  git, and the gitleaks it runs, that the repository it was named is safe. CI builds it, runs it,
  and signs real releases with it in the release lane; nothing publishes it yet.
- **The release lane** (`tests/release_lane`, CI's `release-lane` job): `terp release` and
  `terp promote` on a real Docker engine, on the generated reference app at two framework
  releases built from the commit, through a job-local index and a job-local `registry:2` pinned
  by digest. Four releases are built cold, gated and signed from the signer image; two cold
  builds of one commit give byte-identical `inputs` and installed lists, and their digests are
  printed; an image whose app layer changed after the build is refused; and the app is promoted
  one framework minor up and back by promoting the previous release, a failed migration is
  undone without a restore, and a changed envelope and a changed image are refused. The gate
  deselects it (`-m release_lane`); its job sets `TERP_REQUIRE_RELEASE_LANE`, so a missing
  engine fails it rather than skipping. ADR 0187 decision 8.
- **`terp-cli[release]`**, an optional extra: cryptography, packaging and the egress capability.
  Without it `terp release sign` and `terp promote` refuse to run.
- **`terp jobs worker --forever`** drains the outbox, waits `--poll-seconds` (5 by default),
  and drains again until SIGTERM or SIGINT, which end it cleanly after the batch in flight. A
  profile no longer needs a shell loop around a single drain, and the reference app's worker
  runs it in both profiles.
- **Readiness asks every shared store a `require_shared_*` made mandatory** (ADR 0191, amending
  ADR 0024). `GET /health/ready` keeps its `SELECT 1` and adds `throttle_store`, `cache_store` and
  `idempotency_store` for each `require_shared_*_store=True`, and `realtime_broker` while
  `configure_realtime(require_shared_broker=True)` stands: 503 names the check that failed. Each
  store is asked through a new `ping()` on its port (terp-cap-redis' stores and broker answer with a
  Redis `PING`), on a thread of its own within 2 seconds and never twice at once, so a store that
  stops answering turns readiness 503 within the bound instead of holding the probe. Workers,
  schedulers and the outbox backlog stay out. A capability's own store joins through
  `register_mandatory_store`. Measured against redis-py's client and real sockets: 503 about 4 s
  after the store went away, 200 within half a second of its return; the database half runs in
  the PostgreSQL lane through a relay the test cuts and restores.
- **A worker and a scheduler report a heartbeat.** `terp jobs worker --forever` and `terp jobs
  scheduler` write `terp-<role>.heartbeat` in their container's temporary directory from the loop
  whose progress it vouches for: the worker before each claim, after each job and between drains,
  the scheduler every 10 seconds from its own engine. The file says when it was written and how
  stale it may grow, `max(--lease-seconds, --poll-seconds)` plus 30 s for a worker (60 s by
  default) and 60 s for a scheduler, and is removed when the process starts and stops.
- **A schedule declares what a missed tick becomes, and a ledger remembers.**
  `ScheduleDefinition(..., misfire=Misfire.RUN_ONCE)` runs a tick that fell due while no scheduler
  ran once, late, folding a whole gap into one run; `misfire=Misfire.SKIP` records it skipped. A
  slot settled within a minute of its cron time is on time. `ScheduleLedger` keeps each schedule's
  last settled slot, and `settle_schedule` is the one decision both adapters make, at start and on
  every cron time. terp-cap-outbox's `DatabaseScheduleLedger` keeps it in a new
  `outbox_schedule_fire` table, in the same transaction as the outbox row the tick enqueued;
  `create_app(schedule_ledger=..., require_durable_schedules=...)` wires and promises it. The
  APScheduler adapter settles every schedule on start (and takes a `timezone`), and the Celery-beat
  adapter's tick settles through the ledger, with `catch_up()` for beat's `beat_init`. `terp
  inspect control-plane` shows each schedule's policy, `misfire` in its JSON, so a tool that reads
  the catalog from an image (`terp release gate`) can carry it.
- **A stopped worker finishes or gives back its work.** `OutboxWorker.run(stop=...)` claims
  nothing once the event is set, finishes the job running and releases the rest of its batch for
  another worker at once (`DrainResult.released`); `terp jobs worker --forever` sets it on SIGTERM
  or SIGINT, and `terp jobs scheduler` shuts its engine down once, letting the ticks in flight
  finish. A killed worker's job is redelivered once its lease lapses, proven with two real worker
  processes over one database.
- **Template acceptance boots every render in production mode** (`tools/production_boot.py`).
  From the render's own environment, so exactly the capabilities it installs are discovered,
  it brings a scratch PostgreSQL database to every head (production refuses SQLite, and the
  template's migration guard a database behind the code), then builds the app in a fresh
  interpreter with `ENVIRONMENT=production` and a generated `SECRET_KEY`, starts its lifespan
  and asks `/health/ready` for a 200. A render with single sign-on boots twice more: SSO
  configured with `OIDC_ALLOWED_EMAIL_DOMAINS`, which mounts the SSO routes, and SSO configured
  without it, which must be refused in the federated-identity service's own words. The job
  gains a PostgreSQL service with no password, reachable only from the job.
- **And it runs the production profile on Docker** for the variant with files and single
  sign-on: the backend image built from the render, the api up and healthy under `up --wait`
  with SSO configured and its allowlist set, and the files volume written by the user the image
  runs as and read back from a second container.
- **A revision says whether it is expand-only, and a raised mark is held to the expand list**
  (ADR 0185 decision 1). `expand_only = True` at module level promises that the previous
  release keeps working on the schema the revision leaves; absent or `False`, it is a contract
  revision. The list is closed: `create_table` with what is its own (a key from it only with
  `CASCADE` or `SET NULL`, never onto a soft-deleted table) and `bulk_insert` into it;
  `add_column` that is nullable, has a `server_default` or is `Computed`, with no `unique`, no
  check and at most a `SET NULL` key on a nullable column (inline, or a `create_foreign_key`
  over columns the same revision adds); `create_index` that is not unique; a
  `batch_alter_table` block of those, never `recreate="always"`. A new terp-arch rule,
  `expand_revisions_only_expand` (terp-spec 0.40.0), refuses anything else in a marked
  revision, drops, renames, tightening, `execute()`, a statement through `op.get_bind()`, a
  data write into an existing table and a merge revision included. It has no opt-out marker,
  the first rule without one: the harness gains `RULES_WITHOUT_AN_OPT_OUT`, whose findings no
  marker suppresses and whose token the budget refuses, and a `no_destructive_migrations`
  marker excuses nothing here.
- **And the migration run holds the same list as it executes.** The Terp-owned `env.py` wraps
  each revision's `upgrade()`. An operation of an expand-only revision off the list raises
  `ExpandRevisionError` before its DDL runs, or, offline, before `--sql` writes it (the CLI
  exits 1 naming it, and prints no script); any other statement the revision sends outside an
  admitted operation is refused the same way, in both modes; and online on PostgreSQL the
  catalogue each expand-only step left, read inside the step's transaction with the server's
  own renderers across every schema, triggers, policies and enum types included, is compared
  with the one it started from, which is how a batch block that rebuilt its table is judged.
- **The migration run records every revision it applies** (decision 2), in
  `terp_migration_window` (`public` on PostgreSQL under either layout): label, revision,
  parent, `expand` or `contract`, `applied_by` (the SHA-256 of the canonical JSON of the
  run's own code heads per package), `applied_terp`, a rising `seq` and the time. Nothing is
  passed to it: what identifies a run is its own code. A row is written in the same
  transaction as its revision's version-table update, `downgrade` deletes the rows of what it
  reverses, and `stamp` writes none and clears the package's rows above the revision it
  stamps. `terp migrate upgrade` creates the table when it is missing, and only then. It takes
  exactly the version tables' grants, so under `per-module` the runtime role reads it and
  cannot write it. Offline `--sql` writes no row, so a script-applied release rolls back by
  restore.
- **A release that removes a module or capability retires it** in `RETIRED_MIGRATIONS`, a
  literal tuple of labels in `<app root>/modules/__init__.py`, read with `ast` and never
  imported. The guard, the `migrate` preflight and `terp migrate check` ignore a retired
  package's rows; a list that is not a literal tuple of strings, a file that does not parse, or
  a retired label the code still defines raises `RetiredMigrationsError`.
- **`SECRET_KEY_DECRYPT_FALLBACKS`: previous keys that only decrypt (ADR 0189).** Every value
  sealed at rest — sealed config, webhook signing secrets, MFA enrolments — opens under
  `SECRET_KEY` and then each entry, and is sealed under `SECRET_KEY` alone. It never verifies a
  signature, as `SECRET_KEY_FALLBACKS` never decrypts, so a signing key no longer has to stay
  listed for as long as old backups need the sealing key.
- **`terp secrets reseal` moves sealed values to the current key.** It walks every string column
  of every mapped table, re-seals each value that still needs a decrypt fallback, one transaction
  per table, compare-and-swap per value, and moves no `updated_at`; it refuses while a migration
  is pending and is safe to run twice. `--check` only counts, `--format json` is for a pipeline,
  and it exits 0 only when every sealed value opens under `SECRET_KEY`. A table it can read but
  not rewrite, a mapped table with no primary key or a table in the database the app does not
  map, is read and counted, and the report names it and why nothing in it was re-sealed; a value
  in one that still needs a fallback keeps the exit at 1, where such a table used to be passed
  over and the run reported clean.
- **`SealingDomain`, `derive_key`, `check_sealed_value` and `sealing_domains` in `terp.core`.** A
  sealing domain owns the rotation rule for one kind of sealed value and registers itself, which
  is how the re-seal finds it; the three shipped sealers are domains now, with their labels and
  formats unchanged. `derive_key` is the HKDF every use of the key derives through.
- **The template declares both fallback lists** in `environment.schema.json`, as secrets required
  nowhere, and lists them empty in `.app.env.example`, so a deploy pipeline can set them.
  `terp guide secrets` and `docs/DEPLOYMENT.md` give the rotation procedure.
- **Every log line is a `terp-log/1` record.** One JSON object per line, with `time` (UTC,
  RFC 3339, milliseconds) and `schema` (`"terp-log/1"`) beside the four keys every line already
  had (`level`, `logger`, `request_id`, `message`), and typed fields for the framework's own
  events (`event`, `http`, `actor`, `tenant`, `guard`, `error`, `context`). The JSON Schema
  ships in terp-core (`log-record.schema.json`, loaded by `terp.core.log_record_schema()`; its
  id is `terp.core.LOG_SCHEMA`) and grows only by addition, so a reader of one release's lines
  reads the next one's. The suite validates every line a production uvicorn process writes
  against it. ADR 0188.
- **One access line per request** (`event: "http.access"`, logger `terp.access`, INFO): the
  method, the route template (never the requested path), the status, `duration_ms`, the
  request id, and the authenticated actor and tenant, absent when the request was not
  authenticated and held to the UUID shape, so a token cannot reach either field. A
  tenant-scoped app gets the tenant through the new `register_log_tenant_reader` seam, which the
  tenancy capability fills.
- **The guard's deciding rule rides that line** (`guard`): the outcome, the reason slug, the
  rule (`role:editor`, `permission:invoices.send`, `authenticated`, `public`), whose policy it
  was (`module` or `route`) and the read/write tier, for every allow and every deny, at no
  extra line. A connection without an access line, a WebSocket, gets its own `guard.decision`
  record: a deny at INFO, an allow at DEBUG.
- **Each `AppError` is logged once** (`event: "error.app"`, logger `terp.errors`), with its
  code, its status and its `log_context`, redacted. A client's error (4xx) is INFO; a server's
  (5xx) is ERROR, with its traceback.
- **`terp guide logging`**: the record format, what the framework writes for you, and what
  redaction covers.
- **`Personal(...)` declares a field as personal data.** It is `Field` with one more fact,
  recorded in the field's metadata (`personal_fields(Model)`) and in a table column's `info`
  (`personal_columns()`, from database metadata alone); no DDL, JSON schema or OpenAPI change, so
  no migration. Declare it on the table and on every schema that redeclares the field. What reads
  it: the log (a model renders `[PERSONAL]` in place of each declared field wherever it is
  rendered, and a value under a declared field's name in `extra=` or `log_context` is withheld,
  `personal_field_names()`); the audit trail (a payload keeps the key and loses the value); a
  validation error (a model with a personal field hides its input in the error's text, while the
  422 its caller receives still shows what it sent); and event and job definitions (a `PUBLIC`
  payload may not declare a personal field). `redact_personal(payload)` is the shared copy for
  anything that may leave the process. ADR 0190.
- **The `personal_fields_are_declared` rule**: a model field named like personal data (an email
  address, a phone number, a date of birth, a national identifier, a person's name, a home
  address, the name's last words) is declared `Personal`, or carries
  `# arch-allow-personal-fields-are-declared: <why it is not personal>`. Its Terp Standard entry is
  in terp-spec 0.40.0. **`terp guide personal-data`** documents the declaration and the rule.
- **`seed_checksum`, in `terp.core.testing`: a seed proven deterministic.** A seed owes two
  things: a second run on the same database writes nothing, and two fresh databases it seeds
  hold the same data. The second could not be checked by comparing rows. Seeding the
  reference app twice into fresh databases differs in exactly four places: every primary key
  is a new `uuid4`, every `created_at` and `updated_at` is that run's moment, every password
  hash has a new salt, and every owner, actor stamp and audit target carries one of those new
  ids. Nothing else differs. The checksum covers the business columns, by one rule. It leaves
  out a table's own single-column primary key and every `DateTime` column. It compares a PHC
  hash by its scheme and parameters only. It replaces a value that is some row's UUID key,
  whether in a foreign key, a text reference or a JSON payload, with that row's table and a
  fingerprint of its business columns. It keeps everything else, a `Date` included, and
  compares rows as a set. `generated=True` keeps every column as stored, so two equal
  checksums of that kind mean nothing was written in between. `test_seed_checksum.py` holds
  the reference app's seed and the template's to both properties, on SQLite and in CI's
  PostgreSQL lane. Both already met them, so neither seed changed. Their docstrings now state
  the two properties, and `terp guide testing` shows the test an app writes for its own seed.
- **`destructive_operations` and `revision_header`, in `terp.arch`: a revision read as data.**
  `destructive_operations(source)` lists every destructive step `no_destructive_migrations`
  finds in a revision's `upgrade()`, excused by its marker or not, as
  `DestructiveOperation(ordinal, kind, line, operation)`. `kind` is one of the rule's five
  (`drop`, `rename`, `type`, `not-null`, `constraint`), `ordinal` counts from 1 in source
  order, and `operation` is one line of at most 200 code points naming the call and what it
  acts on, such as `drop_column invoice.legacy_ref` or `execute: TRUNCATE invoice_run`. The
  docstring pins its format. The rule now reports exactly the list's five kinds, so the gate
  and a reader that lists a release's destructive steps cannot disagree. Its findings are
  unchanged; within one file they are now in source order. The list has a sixth kind the rule
  never reports, `opaque`, for each step it cannot read: an `execute` or `exec_driver_sql`
  whose statement has no text in the source (`execute: ?`, a statement in a variable or a
  SQLAlchemy construct), and a call the reading cannot follow (`call <name>`: a helper imported
  from another module, a callable held in a name, a method of an imported module or of a class
  the revision defines, a `getattr` whose name is computed). A reader that must not miss a
  destructive step has a person confirm each one. The framework's own histories hold two, the
  computed trigger statements of the audit capability's append-only revision. `revision_header(source)` returns the `revision` and
  the `down_revision` (`None`, a string or a tuple), and refuses by name a header it cannot
  read for certain. Neither function imports or runs the file.

### Changed

- **Certified against terp-spec 0.40.0.** The five rules this release implemented ahead of
  their catalog entries — `personal_fields_are_declared`, `deployment_declaration_is_readable`,
  `deployment_declaration_tells_the_truth`, `deployment_generated_files_match_their_render`
  and `expand_revisions_only_expand` — and the destructive-migrations sample it reported
  ahead of the published corpus are in that release; the four pins (`pyproject.toml`,
  `terp.arch.SPEC_VERSION`, `@terpjs/eslint-boundaries`'s dependency and its `SPEC_VERSION`)
  move to it, and the three allowances (`_AWAITING_SPEC_RELEASE` for rules and for lanes,
  `VERDICTS_AWAITING_SPEC_RELEASE` for corpus verdicts) are empty again.
- **The boot guard admits a database one migration run ahead, inside its schema window**
  (ADR 0185 decision 3). A package at a revision the code does not define is walked back
  through the record to exactly the code's head. Every row the newest run wrote for a revision
  the code does not define must be `expand` on the guard's own Terp version, and every such row
  above the horizon (the newest row this code's own run wrote) must be the newest run's. So two
  expanding releases in a row, a contract revision, a run on another Terp version, a record
  that is missing or unreadable, and a history this release dropped are each refused with
  `OrphanedRevisionsError`, which now says which and what to do; a rewritten history still is.
  A guard that admits a window logs one warning naming the revisions it runs behind. There is
  no switch back: the guard, the preflight and the check share one judgment
  (`terp.migrations.window_of`).
- **A rollback never migrates.** `terp migrate upgrade` runs the window as its preflight,
  leaves a package ahead inside the window alone and does not run a package already at its
  head, so the previous release's `migrate` one-shot finds nothing to apply and sends no DDL.
  Under `per-module` the database's `search_path` only grows: it is the union of its setting and
  the code's labels, `public` last, and is written only when a label is missing, so a rollback
  writes nothing and a database restored into a clean one is routed again by the next
  `migrate`, pending or not. A package schema that exists is not created again.
- **`terp migrate check` is the rollback check** (decision 6). It exits 0 only at the code's
  heads or inside its window, and 1, with the refusal printed, for every other answer: it
  exited 1 only for pending migrations and let any other refusal escape as a traceback. Run from
  a rollback target's image against the live database, 0 is restore-free. `terp migrate
  upgrade` prints a refusal and exits 1 the same way.
- **`terp migrate make` writes `expand_only = False`** into every revision, and the comment
  `# every operation is on the expand list; set True once the previous release may run without
  what this adds` where every operation it generated is on the list. The author raises the mark.
- **`assert_migrations_reverse_cleanly` leaves the window record out of its residue check**, as
  it leaves out the version tables, so an app's reverse-cleanly test stays green; its docstring
  and `MigrationReversibilityError` no longer call a downgrade the app's rollback plan.
- **The migrations guide and the NOT NULL rule say "tighten it in a later release"**, where
  they said "a later revision": a later revision in the same release ships the contract step
  with the expand step. The guide gains rolling back a release, contract steps in a later
  release, retiring a package, re-parenting instead of merging, and the lock notes, and
  `docs/DEPLOYMENT.md` gains *Rolling back a release* and a backup before every `migrate`.
- **The generator says who owns a files mount.** A unit's `volumes:` in a generated profile
  opens with a comment: the files capability's storage root, made by the backend image and
  owned by the user it runs as, and Docker gives an empty named volume the owner of the
  directory it is mounted over. The reference app's profile and the `grown` and
  `hostile-values` samples carry it.
- **And it refuses a second volume at a mount point a unit already has.** Two volumes that both
  name one unit rendered two entries at `/srv/var/files` on its service. Compose does not refuse
  that profile: it mounts only the last of them and drops the other without a word (2.40,
  measured), so the deploy started with the unit's files in a volume the declaration did not
  put there. The refusal names the unit and the volume that holds the path; two volumes on two
  units still render.

- **The template's production images install exactly the committed locks.** The backend image
  runs `uv sync --locked --no-dev`: the lock's runtime set and nothing else, and a lock that
  disagrees with `pyproject.toml` stops the build ("The lockfile at `uv.lock` needs to be
  updated") instead of being resolved again. The frontend image runs `npm ci`, which refuses a
  lock out of sync with `package.json` where `npm install` rewrote it. `uv sync` rather than a
  hashed export, because a lock that names pre-release wheels vendored under
  `.terp-dist/wheels` records them by path and without a hash, which a `--require-hashes`
  install refuses; `--locked` is uv's own check that the lock still answers the manifest. The
  runtime image carries the environment, the app wheel and the two source roots `terp migrate`
  reads, and no longer carries uv.
- **And in layers, in the order their inputs change.** The manifest and the lock are copied
  first and installed in a layer of their own; the app comes last. An edit to the app rebuilds a
  few small layers over an unchanged dependency layer, and a backend edit never rebuilds the web
  image, which copies nothing from outside `frontend/` but the vendored `@terpjs` tarballs.
  Neither production Dockerfile uses a BuildKit cache mount, so a release build never reads a
  cache a development build wrote; the layers are the cache.
- **`uvicorn[standard]` and `psycopg[binary]` are runtime dependencies of the template**, in
  `[project] dependencies` rather than the dev group, so the lock pins the server and the
  driver the image runs. The dev group's comment said the images installed "their own pinned
  server"; they installed an unpinned one. deptry is told why neither is imported (`DEP002`),
  and `terp guide dependency-hygiene` teaches the same table.
- **`terp guide mail` declares the relay `requiredIn` production.** It told apps to put
  `MAIL_FROM` and `SMTP_HOST` in `required`, which means every environment and so asked the
  development loop for a relay it does not have. The guide now gives the whole declaration
  block, `MAIL_FROM` and `SMTP_HOST` with `"requiredIn": ["production"]` (ADR 0180), and says
  where mail goes: the relay is external and per environment; every environment that is not
  production, a test environment and a preview included, defaults to a mail catcher that
  offers TLS, with its authority in `SMTP_CA_FILE`; and a real relay outside production is an
  operator's opt-in held in the deploying tool's environment policy, never in the app's files
  and never in `deployment.json`. A test holds the block to the reader `env-seams` uses and to
  every name the capability reads. The template's manifest guidance and `terp guide
  environment` name the relay as the second case of `requiredIn`, and the reference app
  declares `SMTP_CA_FILE` beside its relay.
- **The template's CI installs the same locks**: `uv sync --locked` in both jobs and `npm
  --prefix frontend ci`, so the gate proves the set the images ship. The conformance suite is a
  test harness no image ships and keeps `npm install`.
- **`containerLogs` and `recreate` are command slots.** A workbench ran both from a `commands`
  block long before the checker knew them, so neither was shape-checked; both are held like the
  other seven now.
- **A declared variable a workbench would set may not be one its commands read for themselves.**
  A workbench puts every name in `hostPortEnv` and `env` into the environment of the commands it
  runs, so a name in the container toolchain's or the loader's namespace (`DOCKER_`, `COMPOSE_`,
  `BUILDKIT_`, `BUILDX_`, `LD_`, `DYLD_`, `XDG_`) or one such as `PATH` or `HOME` is refused with
  the field and the reason.
- **A value the checker used to coerce or skip is refused by name**: a field of the wrong type, a
  blank command, a control character, a string past its cap, a lower-case variable name. A field
  resolved by role under a role no workbench looks up, and a compose file named as a deployment
  profile, are refused when the file is read, so `terp ports` refuses them too.
- **`terp ports` publishes a role's first `hostPortEnv`**, the entry a workbench sets, where it
  took the last.
- **The template's `Dockerfile.prod`, `frontend/Dockerfile.prod` and `docker-compose.prod.yml` are
  the generator's render of the seed.** Each opens with the same header: rendered by `terp
  deployment render` from `deployment.json`, the generator's under `"build": "generated"`, the
  app's under `"build": "own"`. Every base is pinned by digest from the base-image table, the
  tag it was read from above its `FROM`, where the images named `python:3.14-slim`,
  `node:26-slim`, `nginxinc/nginx-unprivileged:alpine` and `ghcr.io/astral-sh/uv:latest`. The
  web image runs `npm ci --ignore-scripts` and builds the bundle with `RUN --network=none npm run
  build --ignore-scripts`: measured on a template render and the reference app, no package in
  their locks needs a lifecycle script, and the bundle built that way is byte for byte the one
  built with scripts on. The profile's header no longer restates the seed's topology (how to
  start it, bootstrap the first administrator and use an external database moved to `terp guide
  deployment`); its comments say only what is true of the element they sit on, in ASCII; the
  api's healthcheck passes its liveness path to a fixed probe as an argument; and `migrate` and
  `api` each load `.app.env` and then their own `.app.<id>.env`, while `x-backend` keeps
  `.app.env`, so a service an app added through the merge key still inherits it.
- **The production backend image carries no `HEALTHCHECK`.** Every backend unit ran it, so a
  worker, a scheduler or a companion inherited a probe of an HTTP server it does not run, turned
  unhealthy within two minutes, and made `docker compose up --wait`, which a deploy runs, fail
  every deployment of a profile that ran one; disabling the probe per service made Compose
  refuse to wait on that service instead (both measured on Compose 2.40). The profile probes
  each api unit on its liveness path, and a unit that serves no request has no check and is
  ready once it runs. The reference app's production profile now passes `up -d --wait`.
- **The production backend image ships its bytecode.** It held none, its user cannot write the
  environment, and so every process start compiled the platform again: the platform's import
  took about twice as long. The dependencies are compiled in their own layer and the two source
  roots after they are copied, with `python -m compileall --invalidation-mode checked-hash`, whose
  bytecode records a hash of its source rather than a time: two cold builds of one lock gave the
  same 1355 files byte for byte, and the installed set is unchanged.
- **The production profile tags its images per release.** Both image names read a required
  tag, `<project>-backend-prod:${TERP_RELEASE_TAG:?...}` and the same for the frontend, so
  `up --build` no longer overwrites the image the previous release ran, and that release can
  be started again under its own tag (ADR 0185 decision 6). With the variable unset compose
  stops with "TERP_RELEASE_TAG is required, one new image tag per release", as it does for
  `SECRET_KEY`. The escape audit an executor runs over a generated profile accepts that one
  interpolation on an image name (`*.image`) and nowhere else, and `TERP_RELEASE_TAG` is
  platform-owned: `environment.schema.json` may not declare it.
- **The truth rule reads a profile as compose does.** A restated command is compared with what
  compose makes of the profile's: `$$` is one `$`, `$name` and `${...}` are interpolations that
  never equal a restated literal, and any other `$` is literal. It compared raw strings, and
  would have called a generated profile, which doubles every `$` of a value, untrue.

- **The Celery task acknowledges a job only after it ran.** `register_terp_worker` registers it
  with `acks_late` and `reject_on_worker_lost`, so a Celery worker killed mid-job hands the
  message back and the broker redelivers it, where Celery's default acknowledged it on receipt.
- **The generator checks a worker and a scheduler on their heartbeat** (amending ADR 0187
  decision 5). A unit whose command is `terp jobs worker ... --forever` or `terp jobs scheduler
  ...` is probed every 10 seconds by a fixed `python -c` probe, standard library only, that
  reads the heartbeat, prints its age and bound as one JSON line, and fails when it is older than
  its bound or missing; its dependants wait for `service_healthy`. A deploy tool reads the same
  answer per unit from the container's health log. Any other unit that serves no request keeps
  no check. Five golden samples and the reference app's production profile gain the check; the
  template's files do not change.
- **A throttle-store outage no longer turns `/health` into 429.** The rate limiter fails closed
  on a store error and still does for every other path, but lets a request to `/health` through,
  so liveness stays up and readiness answers 503 naming the store.
- **Access tokens are signed with a key derived from `SECRET_KEY`, not with `SECRET_KEY`.** One
  key per use: the signing key no longer is the secret every other key is derived from. A token
  signed with the raw key before this release verifies for the rest of its life.
- **A signature under a retired key is honoured for its lifetime and no longer.** Under the raw key
  or a `SECRET_KEY_FALLBACKS` entry, an access token verifies for `FALLBACK_VERIFY_WINDOW` (15
  minutes) from its `iat`, whatever its `exp` says.
- **Both fallback lists read comma-separated**, the shape a deploy tool writes; the JSON list form
  keeps working.
- **uvicorn's loggers and the interpreter's printers go through the framework's handler.**
  `create_app` re-points `uvicorn`, `uvicorn.error`, `uvicorn.access` and `uvicorn.asgi` at the
  root handler (uvicorn's command line configures them, unpropagated, before it imports the
  app) and retires uvicorn's own access line. Outside local development it also routes uncaught
  exceptions, an exception that ends a thread, unraisable exceptions and warnings through it,
  replacing only a hook still at the interpreter's default. Logging is now configured before the
  first boot check, so a refused boot is a record too.
- **An unexpected exception is written once.** Starlette re-raises it to the server after the
  500 has gone, and uvicorn wrote it a second time as "Exception in ASGI application"; that
  copy is dropped. The framework's record (`event: "error.unhandled"`, logger `terp.core` as
  before) now carries the request id in `request_id`, where it carried `-`.
- **A failure inside logging never escapes.** A record that cannot be redacted is withheld; one
  that cannot be rendered (a `%d` handed a string) becomes a `log.failure` record; a write the
  stream refuses is retried once in the record's shape instead of printing `--- Logging error
  ---`.
- `cache`, `idempotency`, `throttling` and `leases` import `Lock` by name, as the
  `no_adhoc_background_runtime` rule asks, so core's unscanned record for that rule falls from 4
  to 1.
- **The framework's own email fields are declared personal**: identity's `User.email` and the
  email fields of the auth, identity, users and groups schemas. The column's DDL is unchanged.
- **The three rules that read a field's keywords read `Personal` as they read `Field`**:
  `input_str_fields_have_max_length`, `no_unique_columns_on_soft_delete_models` and
  `references_declare_delete_behaviour`, so the declaration is no way around any of them.
- **`no_destructive_migrations` reports renames, NOT NULL tightening and constraints the
  existing rows may break.** A rename (`rename_table`, `alter_column(new_column_name=...)`,
  `ALTER TABLE ... RENAME`) breaks the release still running, which reads the old name. A NOT
  NULL tightening of an existing column (`alter_column(nullable=False)`, `SET NOT NULL`) fails
  on the first row holding `NULL`. A constraint added to an existing table can fail the same
  way, on the first row that breaks it: `create_unique_constraint`, `create_check_constraint`,
  `create_foreign_key`, `create_primary_key`, `create_exclude_constraint`,
  `create_index(unique=True)`, `ADD CONSTRAINT`, `CREATE UNIQUE INDEX` and `VALIDATE
  CONSTRAINT`. A raw `ALTER COLUMN ... TYPE` is now a type change like
  `alter_column(type_=...)`, and a raw `DROP SCHEMA` a drop. A statement is also read through
  `exec_driver_sql`, and as a whole when an f-string or a `+` builds it; a text holding several
  statements is read one statement at a time, split at each `;` outside a quoted string or name,
  a dollar-quoted body and a comment, so a drop and a rename in one `execute()` are two
  findings. The rule reads what the migration runs, not only what `upgrade()` spells: every
  function of the revision `upgrade()` calls by name, transitively and each once, an operation
  imported by name (`from alembic.op import drop_column`) or looked up with a literal
  `getattr(op, "drop_table")`, and the function a top-level `upgrade = _up` names. A statement
  held in a variable and an operation whose name is computed stay unread. Each kind has its own
  message, which says what to do instead: expand, backfill with a job, and contract in a later
  release, where the contract step takes `# arch-allow-no-destructive-migrations: <reason>`
  after review. Two shapes stay clean, because no existing row can break them. One is any step
  on a table the same `upgrade()` creates. The other is a unique, foreign-key or unique-index
  constraint on columns the same `upgrade()` adds nullable with no server default, which is how
  autogenerate writes a new reference column. A check or a foreign key added `NOT VALID` is
  clean too, and so is a constraint rename. Not reported is not the same as an expand step: a
  constraint on an existing table, and any `execute()`, never is one.
  `test_destructive_migrations.py` holds the rule to a test set of twenty destructive
  operations, each in its op, raw-SQL or batch form, and to 27 look-alikes that must pass.
  `terp guide no_destructive_migrations` carries the decision path, and `terp guide migrations`
  the five kinds. The rule moved to its own module, `terp.arch.rules.destructive_migrations`. The
  terp-spec corpus carries the same cases from 0.40.0. Until that release is pinned, the one
  published sample the rule now reports (`compliant-01`, an `alter_column(nullable=False)`) is
  listed in `VERDICTS_AWAITING_SPEC_RELEASE`, the corpus counterpart of ADR 0116's allowance:
  `test_spec_corpus` asserts that case inverted, the conformance scorecard leaves the rule
  unclaimed rather than claim a verdict the harness does not give, and a release cannot be cut
  while the list is non-empty.

### Upgrade notes

- **Back up the database before every `migrate`.** A rollback whose target's check does not
  pass is a restore of that backup. Nothing else changes for a deploy: the record is created by
  the first `terp migrate upgrade` on this release, and a database without one boots as before.
- **Re-run `terp migrate grant-runtime <role>` after that first upgrade** (with `--owner-role`
  where another role runs `migrate`), so the runtime role reads the new
  `terp_migration_window` table as it reads the version tables. A guard that cannot read it
  treats the database as outside the window, which only matters during a rollback.
- **A revision you author from now on carries `expand_only = False`.** Leave it, and the
  release that ships it rolls back by restore, as every release did before. Raise it to `True`
  only once the previous release may run without what the revision adds, and only when every
  operation is on the expand list (`terp guide migrations`); `terp check` and the migration run
  refuse a raised mark otherwise. A release that rolls back restore-free needs two consecutive
  releases on this version.
- **A release that removes a module or capability** adds its label to `RETIRED_MIGRATIONS =
  ("<label>",)` in `app/modules/__init__.py` in the same release; without it, that release's
  guard refuses a database whose newest migration run applied a contract revision of the
  package.
- **Every release after a rollback keeps the rolled-back release's revision files**, and the
  model fields and tables they create; a release cut from the older commit that adds a revision
  is refused by `migrate`. `copier update` brings the template's reworded boot-guard and
  reverse-cleanly comments.
- **`terp migrate check` exits 1 for an orphaned revision now**, where a traceback did before:
  a script that told the two apart by the exit code reads the printed refusal instead.

- **Every `ScheduleDefinition` declares `misfire=`.** It is a required keyword, so a schedule
  without one raises `TypeError` when the control plane is imported. Choose per schedule:
  `Misfire.RUN_ONCE` for work that is still worth doing late (a report, a sync, a cleanup),
  `Misfire.SKIP` for work that is not (a reminder for a meeting that has started). The leases and
  sync capabilities' helpers choose `RUN_ONCE` and take `misfire=` to choose otherwise.
- **A scheduler remembers only what its ledger keeps.** Wire
  `create_app(schedule_ledger=DatabaseScheduleLedger(), require_durable_schedules=
  settings.is_production)` from terp-cap-outbox, and run `terp migrate upgrade` for the outbox's
  new `outbox_schedule_fire` revision. Without it a restarted scheduler never sees the tick it
  missed, and `terp jobs scheduler` says so in its log. The first start records each schedule's
  baseline and runs nothing it does not know it owes.
- **A shared store you wrote yourself needs `ping()`** wherever a `require_shared_*` requires it:
  readiness asks it, and the boot (or, for the realtime broker, the promise) refuses a shared
  store that does not say how to reach it. Raise when the backend cannot be reached; terp-cap-redis'
  stores already do.
- **Bound your Redis client.** The stores keep redis-py's defaults, so a Redis that stops
  answering holds every request the rate limiter counts. Readiness's own probe is bounded;
  bound the client with the URL: `redis://host:6379/0?socket_timeout=2&socket_connect_timeout=2`.
- **A worker and a scheduler in a profile of your own** can be checked as the generator checks
  them: copy its heartbeat healthcheck from `terp guide deployment` or a render, and point
  dependants at `service_healthy`. Leave `TMPDIR` the same for the process and its check, and give
  a read-only root filesystem a writable `TMPDIR`.
- **On Celery**, set `worker_prefetch_multiplier=1`, and on Redis a `visibility_timeout` above your
  longest job: with late acknowledgement that is how long a dead worker's message waits.
- **`DrainResult` gains `released`**, and the worker's tally line ends with `released=N`; a tool
  that parses the line sees one more field.
- **To release with `terp release`, install `terp-cli[release]`** where `build` and `promote`
  run, and run `sign` from the signer image. A commit that vendors pre-release wheels under
  `.terp-dist/` is refused: release on a published framework version. Tag your built images
  `<name>:${TERP_RELEASE_TAG:?...}` in an `own` profile (`copier update` brings the template's),
  and give a build nothing but its context and Dockerfile.
- **Every compose command on the production profile needs `TERP_RELEASE_TAG`**: `up`,
  `run` (the first administrator's bootstrap), `down`, `logs`, `config`. Set a new Docker tag
  for every release (`git rev-parse --short=12 HEAD` is one), beside `SECRET_KEY` and
  `POSTGRES_PASSWORD`. To start the previous release again, set its tag and run `up -d --wait
  --no-build`: the profile builds the images it names, so `--build`, or a pruned image, would
  build the current checkout under the old tag. `copier update` brings the two `image:` lines;
  a service your app added on the backend image inherits the tagged name through `<<:
  *backend`. A tool that pulls release images by digest tags them
  `<project>-backend-prod:<tag>` and `<project>-frontend-prod:<tag>` before `up`. An
  executor's escape audit needs this release's fixed-interpolation list before an app pins it.
- **An app with the files capability and `"build": "own"`** takes the volume in
  `docker-compose.prod.yml` from `copier update`: the mount on `api` and `files-data` under
  `volumes:`. `deployment.json` is the app's, and no update touches it, so declare the volume
  there in the same change, or `terp verify --only deployment` keeps noting that `files-data`
  has no backup policy:

      "volumes": [
        { "id": "files-data",
          "mount": { "path": "var/files", "units": ["api"] },
          "backup": { "every": "P1D", "keep": "P30D" } }
      ]

  A unit of your own that reads stored files, a worker, mounts the same volume: add it to the
  profile and to `mount.units`. An app that already mounts a volume of its own at
  `/srv/var/files` keeps one of the two when it resolves the merge, and declares that one. A
  volume created by an image older than this release was made owned by root (the image had no
  `/srv/var/files` for Docker to copy the owner from) and stays so; hand it over once, with the
  release's `TERP_RELEASE_TAG` and secrets set, with `docker compose -f docker-compose.prod.yml
  run --rm --no-deps --user root api chown 10001 /srv/var/files`.
- **An app with the files capability and `"build": "generated"`** declares the same volume,
  with its `mount`, and runs `uv run terp deployment render`.
- **An app with single sign-on sets `OIDC_ALLOWED_EMAIL_DOMAINS` wherever it runs as
  production**, beside the other `OIDC_*` values: the email domains whose verified users get an
  account, comma-separated. With SSO configured and the list empty, a production boot is
  refused by name; with SSO not configured, the app boots without it. `copier update` rewrites
  the SSO block of `app/auth.py`, which is the template's: an app that changed it meets one
  merge there, and one that already passes its own `allowed_email_domains` or
  `provision_allowed` keeps it. Where a deployment renders `.app.env` from
  `environment.schema.json`, declare the variable there with the other `OIDC_*` values, and take
  it out of the development compose file's block in the same change, as that block says.
- **To have the framework own the build files**, take this release's `copier update` first
  (it records `deploy_build: own`), give each volume in `deployment.json` its `mount`, drop a
  `command` the generator renders itself (the migration step's, and a worker's or scheduler's
  that is the default), then run `uv run terp deployment adopt --build generated` and commit
  what it writes. In a template-shaped app at this template version it changes no build file.
  What the generator cannot render it refuses by name, and the app stays `own`. Never set the
  state with `copier update --data deploy_build=generated`: that update's old render still has
  the files, and copier would delete or conflict what the generator writes.
- **A generated app's framework update is `copier update`, the install, then `uv run terp
  deployment render`**, committed together. `terp upgrade --check` prints the render as its own
  step for such an app, and a missed render is red under `terp verify --only generated`.
- **An app without `deployment.json` can declare itself with `uv run terp deployment adopt
  --build own`**, which reads `docker-compose.prod.yml` and shows what it would write; review the
  roles it read, then add the backup policy the notes name.
- **`terp verify` gains a `generated` check in every profile**, category `build`; a driving tool
  that pins the check list from the manifest sees the new id. It is green for every app that
  has not declared `"build": "generated"`.
- **A `generator` block beside `"build": "own"` is refused**, and so is a volume's `mount` that
  names an undeclared unit or a path outside `var/`; a restated `mount` must be what the
  profile mounts.
- **`copier update` rewrites the three production build files once**, to the generator's render
  of the seed. An app that never edited them takes the update as it comes. One that did meets
  one merge, in these places only: the header of each file; the bases, now pinned by digest; the
  backend Dockerfile's sentence on which units its image backs; the web image's `npm ci
  --ignore-scripts` and the bundle built under `RUN --network=none npm run build
  --ignore-scripts`; and in the profile the header, the per-service comments, the first line
  (no longer the app's name), the api's healthcheck (the fixed probe on `127.0.0.1`, the path
  its argument), and the `env_file` lists on `migrate` and `api`. Keep your own services; they
  still inherit `.app.env` through `<<: *backend`. If your frontend's lock holds a package that
  needs its install script, keep `npm ci` without `--ignore-scripts` in your copy: the file is
  yours under `"build": "own"`.
- **An app that added a service on the backend image needs no healthcheck for it**, and
  should not write `healthcheck: {disable: true}`: Compose refuses to wait on a disabled check.
  A service of your own that serves HTTP declares its probe in the profile, as `api` does.
- **Base images move with framework releases now, and `copier update` removes Dependabot's
  `docker` entry** from `.github/dependabot.yml`, for every app: a pull request that bumped a
  base digest competed with the next framework release that moves it, and under `"build":
  "generated"` it would edit a generated file. Under `"build": "own"` the Dockerfiles are yours,
  and so is adding the entry back.
- **A worker that loops in a shell can run `terp jobs worker --forever` instead.** It drains,
  waits and drains again, and a stop ends it after the batch in flight, so the trap, the sleep
  and the `sh -c` go. Put `init: true` on the service, as the generator does, so the stop
  signal is forwarded.

- **Commit `uv.lock` and `frontend/package-lock.json`.** After `copier update`, the production
  images and the template's CI install exactly them and refuse a lock that disagrees with its
  manifest. `uv lock` and `npm --prefix frontend install` write them. An app that never
  committed them fails its CI's install step and its image build until it does.
- **`copier update` moves the server and the driver into `[project] dependencies`** and adds
  `DEP002 = ["uvicorn", "psycopg"]` to `[tool.deptry.per_rule_ignores]`. Keep both moves when
  resolving the update against your own dependencies, then run `uv lock`.
- **The production images need BuildKit**, the builder of every `docker compose` v2 build and of
  `docker build` since Docker Engine 23: they bind-mount uv and the app wheel from other stages
  (`RUN --mount=from=`) and copy the vendored packages through a pattern that may match nothing.
  A legacy builder (`DOCKER_BUILDKIT=0`) refuses them.
- **`terp verify` gains a `locks` check in every profile**, and it is red for an app with a
  `deployment.json` that declares units until both locks are committed and current. A driving
  tool that pins the check list from the manifest sees the new id with the category `build`.
- **A lock made against a package directory outside the checkout cannot build.** uv records
  where each package came from, so a lock made with `UV_FIND_LINKS=/some/dir` names that
  directory, which the image does not have. Vendor pre-release wheels under `.terp-dist/wheels`
  and lock with `--find-links .terp-dist/wheels`; the relative path is recorded as written.
- **An app that sends mail moves `MAIL_FROM` and `SMTP_HOST` from `required` to
  `"requiredIn": ["production"]`** in its `environment.schema.json`, and declares
  `SMTP_CA_FILE` (`terp guide mail` has the block). A deployment still refuses to go out
  without a relay; the development loop stops asking for one. The manifest is the app's own,
  so `copier update` does not make this change.
- **`copier update` pins the production database by digest.** The template's
  `docker-compose.prod.yml` now runs `postgres@sha256:b0f9…` where it ran `postgres:17-alpine`;
  an app that re-renders gets the pin with the rest of the template-owned profile. It is the
  same PostgreSQL 17 the tag named when the digest was read.
- **`terp-arch` depends on PyYAML**, to read the compose profile a deployment declaration
  describes. Every app already installs it through `terp-cli`.
- **`terp verify --only workbench` can turn red on a `workbench.json` it used to pass**, for the
  values listed under Changed: a reserved variable name, or a value it used to coerce or skip. The
  template has never written either; the message names the field and what it allows.
  `terp workbench adopt` shows what the compose file says a port variable is, if that is the fix.
- **`copier update` moves the backend image's build from `api` to `migrate` in
  `docker-compose.yml`**, and its `watch` rule from `pyproject.toml` to `uv.lock`. The file is
  the template's; keep both moves when you resolve the update. Two consequences reach past it.
  A service your app added on the backend image must keep `depends_on: migrate` (condition
  `service_completed_successfully`), or a rebuild recreates it and leaves it stopped, as it did
  every service before this release. And a tool that builds the backend image by naming `api`
  (`docker compose build api`) now builds nothing and still exits 0: name `migrate`, or build
  without a service name.
- **A tool that runs `docker compose watch` itself** keeps the stack and the watch on one
  configuration the way `terp docker dev` now does: after changing `.app.env`, `.env` or the
  compose file, stop `watch` and start it again, and never run `docker compose up` beside a
  running one.
- **Rotate with both lists, in order:** the old key into `SECRET_KEY_FALLBACKS` *and*
  `SECRET_KEY_DECRYPT_FALLBACKS` with the new one in `SECRET_KEY`, deploy, `terp secrets reseal`,
  drop the decrypt list once it reports nothing left, and drop the verify list once the longest
  signature lifetime has passed (`REFRESH_TOKEN_TTL_SECONDS` with refresh sessions, else 15
  minutes). A deployment midway through a rotation on the old single list adds its old key to
  `SECRET_KEY_DECRYPT_FALLBACKS` as well.
- **Production refuses a fallback list with a slip in it**: an entry that is `SECRET_KEY` itself or
  repeats another entry, as well as a weak one, in either list. A deployment that left its current
  key in `SECRET_KEY_FALLBACKS` no longer boots until the entry is removed.
- **Anything outside the app that verifies its access tokens with `SECRET_KEY` stops verifying new
  ones.** It must derive the same key — `derive_key(SECRET_KEY, b"terp.capabilities.auth.access-token.v1")`,
  base64url-encoded — or ask the app. A test that hand-signs a token with `SECRET_KEY` keeps
  passing while the token's `iat` is fresh.
- **A token an app mints itself for longer than 15 minutes survives a rotation for 15 minutes**
  under the old key, not for its whole lifetime.
- **`terp-core` requires `pydantic-settings>=2.7`**, the first release with `NoDecode`.
- **A template update brings the two declarations.** An app whose `environment.schema.json` and
  `.app.env.example` it rewrites gets both; an app that keeps its own adds them by hand to set the
  lists through a deploy pipeline.
- A reader that keys on `level` or `message` reads every line as before; `time`, `schema` and
  the event fields are new keys. A tool that parsed uvicorn's plain-text access line reads the
  `http.access` records instead.
- An app that logs each request itself now writes two lines per request: drop its own.
- An app started with `uvicorn.run(app)` from Python, rather than uvicorn's command line,
  composes before uvicorn configures its loggers; pass `log_config=None` to keep uvicorn's lines
  on the framework's handler.
- **`terp check` names every model field called like personal data that is not declared**
  (`personal_fields_are_declared`). Replace `Field(...)` with `Personal(...)` on the table and on
  each schema that declares the field, keyword for keyword, or justify a field that holds no
  person's data with the rule's marker and count it in `escape-hatch-budget.json`. No migration
  follows from either.
- `repr` and `str` of a Terp model with a declared field show `[PERSONAL]`, in a test's assertion
  output too: compare the field, not the rendering. A validation error from such a model no
  longer repeats its input in its text.
- A value logged under a declared field's name is withheld whatever it holds: `extra={"email":
  ...}` writes `[PERSONAL]` once any model declares `email` personal.
- **A revision already in an app's history can now be reported.** The rule reads every
  revision under `migrations/versions`, including the applied ones. A revision that renamed,
  tightened or constrained an existing table before this release needs
  `# arch-allow-no-destructive-migrations: <reason>` on the operation, and the app's
  `escape-hatch-budget.json` needs the new count. The reason records what was reviewed when
  the revision shipped. None of the framework's own histories needed one.

### Fixed

- **A database URL with a percent sign reaches the migration tooling intact.** Alembic keeps
  its options in a ConfigParser, which reads a bare `%` as an interpolation and refuses the
  value, and a URL is rendered with its special characters percent-encoded: a password's `@`
  as `%40`, a Windows path's drive colon as `%3A`. So `assert_migrations_current`, `terp migrate
  check` and `status` refused such a URL with "invalid interpolation syntax" before reading
  anything, the boot guard included. Every option is now escaped for the parser and reads back
  unchanged.
- **The restore drill's missing-client branch no longer raises a `NameError`.** It called a
  helper that did not exist; it now skips locally and fails where the lane declares it runs.

- **A production profile whose `build` is neither a path nor a mapping no longer crashes the
  deployment reader.** Compose refuses such a profile itself; the reader now leads nowhere for it
  instead of raising.

- **An upload into a generated app's files volume no longer fails on permissions.** Both
  template Dockerfiles run as a non-root user, and neither created `var/files`, the files
  capability's default storage root. A named volume mounted at a path the image does not have
  is created owned by root, so with `use_files` on, the first upload in the development stack
  failed with a permission error. The dev image now creates the directory inside the source
  tree it already hands to that user, and the production image creates `/srv/var/files`
  owned by it, so a volume mounted there can be written.
- **With the files capability on, the production profile keeps the files in a volume.** Only
  the development compose file mounted one, so in production the storage root was the api
  container's own filesystem, and a deploy that recreated the container took every stored file
  with it. With `use_files` the seed declaration now names `files-data`, mounted at `var/files`
  on `api` with a daily backup policy, and the profile mounts it there: the generator's render
  of that seed, held byte for byte like the default render, and by the copier round trip,
  where a render with files adopts `generated` with no build-file change. The volume is the
  runtime user's because the image makes the mount point owned by that user before it drops to
  it, and Docker gives an empty named volume the owner of the directory it is mounted over;
  template acceptance writes it as that user and reads it back from a second container. `terp
  verify --only deployment` on such a render no longer notes that its files live in a
  container's writable layer.
- **A render with single sign-on boots in production.** Its `app/auth.py` built
  `FederatedIdentityService(allow_provisioning=True)` at import with no allowlist, which a
  production boot refuses, so every production start of such an app failed, whether or not SSO
  was configured, with a message about an allowlist the template gave no way to set. The
  template now reads the allowlist from `OIDC_ALLOWED_EMAIL_DOMAINS` (comma-separated, in
  `.env.example` and forwarded by the development compose file), and provisions only while SSO
  is configured: with SSO off the app boots; with SSO configured it provisions verified users of
  the listed domains only, and refuses a production boot without the list, by name. Outside
  production the empty list still warns and provisions anyone the IdP verifies.
- **A dependency change brings every service on the rebuilt image back up.** The development
  compose file built the backend image from `api` and rebuilt it there. A `watch` rebuild
  recreates every container whose image changed and then starts only the rebuilt service and
  the services that depend on it (`pkg/compose/watch.go`, in Compose v2.40.3 and v5.5.1
  alike), so after `uv add` the API ran on the new image and `migrate`, `seed` and every other
  service on that image sat in `Created`: in the reference app the worker, the scheduler and
  the companion, stopped after every run on both versions, with no error anywhere. The image is now
  built, and watched, from `migrate`, which every backend service already waits for, so the
  rebuild starts all of them in order: the schema goes to head first, a new capability's tables
  included, then the rest. A template test derives what a rebuild starts from the dependency
  graph and holds every shipped workbench to it, and the reference app's lane makes the change
  under `watch` on the runner's Compose (`scripts/check_stack.py --rebuilds`).
- **One `uv add`, one rebuild.** The rule watched `pyproject.toml`, which `uv add` writes twice,
  before and after it resolves (0.2 to 1.3 s apart, measured, and over 500 ms whenever the
  resolution is not already cached), while `watch` batches only what arrives within 500 ms. A
  second write queued behind the first rebuild and fired a second one, and a second recreate of
  every backend service. The rule watches `uv.lock`, written once resolution is done, so one
  change is one rebuild, and an edit to `pyproject.toml` that changes no dependency rebuilds
  nothing.
- **A frontend dependency change no longer stops the backend, and a settings change is no
  longer undone.** `watch` loads the project once and converges the whole stack against that
  copy on every rebuild, recreating, and not starting, every service whose configuration
  differs from it. Two things made them differ. A settings change applied with
  `docker compose up -d` beside a running watch: the next frontend rebuild put every backend
  service back on the old values and left them stopped. And `up` itself: Compose v2's `watch`
  keeps a service's `env_file` list in the configuration it hashes and `up` drops it, so after
  any `up` beside it, a frontend rebuild recreated every service with an `env_file` and started
  none of them, with nothing changed at all (measured on v2.40.3; v5.5.1 loads the project the
  way `up` does, and there the same sequence left the backend alone).
  `terp docker dev` now watches the files the project is loaded from (the compose file, `.env`,
  every `env_file`) and, when one changes, stops `watch` and starts it again, so its own start
  applies the change with the hashes its rebuilds use. A settings change needs no command, and
  there is never an `up` beside the watch. `terp guide environment` says what such a change
  costs: both images checked against the build cache, `migrate` and `seed` run again (on
  purpose: every start runs them), and no session ends, because a recreate does not change
  `SECRET_KEY`.
- **A key rotation no longer signs everyone out at their next refresh.** The refresh lookup tries
  the current key's digest, then each `SECRET_KEY_FALLBACKS` entry's (`refresh_token_digests`),
  and stores the successor under the current key.
- **A key rotation no longer leaves sealed values unreadable**, nor fails every webhook delivery
  terminally, nor locks every enrolled user out at the second factor.
- **`Authorization: Bearer <token>` in free text kept the token.** The redaction pattern took
  the scheme word for the value, so `Bearer` was redacted and the credential after it was
  written. The scheme word now stays and the credential goes. Redaction also covers a cookie
  header's value, a URL's password and a `password=` / `client_secret:` / `api_key=` pair, and
  it now reads exception text: the traceback, and an exception logged as an argument. An
  object in `extra=` or `log_context` that the line writes through its text (an exception, a
  set, an object with its own `__str__`) is redacted as that text; a value that starts with `%`
  (`%40...`) is no longer taken for a message placeholder, which only a template still waiting
  for its arguments has; and a URL password holding an unencoded `/` is caught.
- **A test no longer sees the logging an earlier test's app configured.** `create_app`
  configures logging for the whole process, and terp-core's pytest plugin did not put it back:
  the first test to compose an app re-dressed pytest's own capture handlers with the JSON
  formatter and the redaction filters for the rest of the session, so a later test reading
  `caplog` got records without `.message`, and passed or failed by what had run before it. The
  root logger and its handlers, uvicorn's loggers and the process hooks are now one per-app
  runtime seam (`reset_logging_runtime`), snapshotted before each test and restored after it;
  the reset gives a handler the framework did not create its own formatter back. The JSON
  formatter also leaves `record.message` on the record, as `logging.Formatter` does.
- **No framework text claims more personal-data redaction than there is.** ADR 0005, ADR 0006,
  the logging module and the `no_adhoc_logging_config` rule's docstring and finding said "PII
  redaction" while the filter recognised secrets only. They now say what it does: secrets by
  name and shape, and personal data where a field is declared `Personal`. The Terp Standard's
  catalog entry for that rule made the same claim, and terp-spec 0.40.0 corrects it.
- **A refused duplicate wrote the personal values of the row into the log.** A unique
  constraint's 409 carried SQLAlchemy's message in `log_context`, which repeats the statement's
  parameters and the database's `Key (email)=(...) already exists`. The declared personal values
  of every row in flight are now withheld from it. And every engine the framework builds, the
  migration tooling's included, sets `hide_parameters`, so an error no service handles no longer
  writes the statement's parameters into its traceback.
- **A raw `DROP NOT NULL` is no longer read as a drop.** `ALTER TABLE ... ALTER COLUMN ...
  DROP NOT NULL` relaxes a column. It is the direction `alter_column(nullable=True)` spells,
  and that call always passed. The `ALTER TABLE ... DROP` pattern matched the word `DROP`
  anyway.
- **A revision whose file name begins with `_` was never read.** Alembic loads every `.py`
  file in `versions/` except `__init__.py` and an editor's `.#` lock file, so `_b2_hotfix.py`
  ran while every migration rule skipped it, and a drop in it passed the gate. The rules now
  read exactly the files Alembic loads, `tables_have_migrations` counts the same files as a
  module's migration, and `MigrationTree.has_revision_files` counts the same set: a tree whose
  one revision is `_b2_hotfix.py` is runnable, and a lock file no longer makes an empty tree
  look runnable. An app with such a revision can see findings it did not before.

## 0.34.0 — 2026-10-09

A refused single sign-on left no trace. An identity provider that sends no email claim for some
of its accounts, an allowlist one domain short, and a person who already has a local account all
ended in the same failed login, and the framework logged none of them, so telling them apart
meant reading the token's claims by hand. Each refusal now says why, to the operator.

And `terp verify` stopped at the first check whose tool was not installed, in a traceback that
named no check, and the checks after it never reported. A missing tool is now a red check that
says which one.

### Fixed

- **A refused federated login names its reason in the log.** `resolve_or_provision` still answers
  every refusal with the same `None`, so a response cannot be used to enumerate accepted domains
  or existing accounts. Each refusal is now also logged at WARNING as `federated_login_refused`,
  with a stable reason in the message and in `extra` (`federated_refusal`, beside
  `federated_issuer` and `federated_subject`): `linked_user_missing`, `linked_user_inactive`,
  `provisioning_disabled`, `no_email`, `email_unverified`, `domain_not_allowed`,
  `provision_gate_refused`, `email_in_use` or `awaiting_activation`. A missing address and an
  unverified one are told apart, and so are the domain allowlist and a `provision_allowed`
  refusal, because their fixes differ. The address itself is never logged: a domain refusal
  carries the domain (`federated_email_domain`), and a refusal about an account carries its id
  (`federated_user_id`), which for `email_in_use` is the account to `link` explicitly.
- **`terp verify` names a missing tool instead of crashing.** The route-types drift check, the
  API-client generation and the API-reference drift check spawned `npm` and `git` without the
  guard the manifest checks have. Running a profile where one of them was not installed, a
  backend-only image being the usual place, ended the whole run in a `FileNotFoundError`
  traceback, and every check after it went unrun and unreported. Each now answers like the
  rest: exit 127 and `npm: executable not found on PATH` (or `git: ...`). Without git, the
  API-reference drift check is red rather than skipped: whether its pair is tracked is git's
  answer, and reading the silence as "not tracked" would pass a comparison it never made. A
  test holds every spawn in `verify.py` to the one helper that answers a missing tool.

## 0.33.0 — 2026-10-06

Three things the owner saw in apps built on the framework. Shadows meant three things on one
scale, so the table floated above the cards beside it and the chrome did not float at all; a
block at rest is flat now (ADR 0172). With the blocks flat, a page's sections ran together, since
a section ended with the same room a card left its neighbour; sections stand further apart now
(ADR 0174). And the breadcrumb rebuilt its labels on every navigation, so a detail page printed
its parent's name and then its own; the trail keeps what it knows now (ADR 0173).

And a hardening pass over promises the framework made and did not yet hold. The frontend
boundary stopped at the module tree, so a component beside the modules could import a
stylesheet, set `style`, call `eval` and write `innerHTML` with no finding; every rule now
covers all of `src/` (ADR 0175). A canvas had nowhere to go, so a diagram-first app could size
one only with a style it may not write; `WorkspacePage` gives it the screen's height (ADR 0179).
Realtime reached only the process that published, so a job handler in `terp jobs worker`
published to nobody; there is a shared broker now, and a promise that refuses the per-process one
(ADR 0176). A vendor SDK's traffic met neither the egress allowlist nor the SSRF denylist; the
declaration can now be held at the socket (ADR 0177). A write could point a reference at another
tenant's row, or a soft-deleted one; every flush now holds references to the scope reads obey
(ADR 0178). And a chart's hidden data table made a page that fitted the screen scroll, and carried
the shell's sidebar away with it.

### Added

- **`RedisRealtimeBroker`, a realtime broker shared across processes (ADR 0176).** It ships in
  `terp-cap-redis[realtime]`, beside `RedisConnectionTicketStore`. A publish goes to Redis
  pub/sub, and every process holding a subscriber on that topic receives it: another replica's,
  or the web process's when a job handler in `terp jobs worker` published. Pub/sub is
  server-wide, so the channel names carry the database index; deployments that share a server
  and a database use distinct namespaces. Each subscriber holds its own pub/sub connection while
  its transport is open. A connection Redis drops (a consumer too far behind), one that stays
  silent past a ping, and one redis-py reconnected by itself end the stream as
  `SubscriptionEnded`, so the transport closes and the browser reconnects. Delivery stays
  fire-and-forget, as in process: a publish Redis does not take (connecting and the reply are
  each bounded at two seconds) is dropped with a warning in the log, and never fails the write
  that published it.
- **A realtime transport subscribes before it answers.** `RealtimeBroker.subscribe(channel)`
  starts a subscription and returns its messages once it is live; the default returns
  `stream(channel)`, and the Redis broker has Redis confirm the SUBSCRIBE first. SSE and the
  WebSocket handshake call it before their `200` / `accept`, so a subscription that cannot start
  answers `503` (`RealtimeUnavailableError`, code `realtime_unavailable`) or closes the socket
  `1013` before accept, and the browser backs off instead of reconnecting every second to a
  stream that ends at once.
- **`configure_realtime(require_shared_broker=True)`.** It promises that a publish in any process
  reaches a subscriber in any other. A per-process broker is refused at once if it is installed
  before or after the promise. The lazy default is refused at its first use, so a missing
  `configure_broker` fails the first publish instead of dropping it, and it is not installed, so
  wiring the shared broker afterwards still works. A later `configure_realtime` call that leaves
  the argument out keeps the promise; `False` or `reset_realtime_configuration()` withdraws it.
  `mark_shared_broker` and `is_shared_broker` follow core's `mark_shared_*` markers, for an app's
  own adapter.
- **`SubscriptionEnded`.** The broker ended a subscription and its client must reconnect.
  `BackpressureError` is now one kind of it, and the transports close on either.
- **`install_egress_guard`: the egress declaration held at the socket (ADR 0177).** A Python
  audit hook holds the process to `EgressGuard(hosts=..., infrastructure=...)`, whichever library
  makes the call. It holds the standard library's socket events on IPv4 and IPv6 sockets. A
  lookup of an undeclared hostname (`getaddrinfo`, `gethostbyname`, `gethostbyname_ex`) is refused
  before it is made. A connect or datagram (`connect`, `connect_ex`, `sendto`, `sendmsg`) into a
  private, loopback, link-local, site-local or metadata range is refused unless it is declared
  infrastructure (a hostname, an IP literal or a CIDR). A peer given by name, `localhost`
  included, is resolved by the guard and each of its addresses is held the same way. A resolved
  infrastructure name never sanctions a cloud metadata address; only a literal or a CIDR can. The
  refusal is `EgressRefusedError`, the egress client's 502, and deliberately not an `OSError`, so
  a library's own connection-error handling does not swallow it; the egress client reports it as
  a refusal, and under an async client (httpx on anyio) it can arrive inside an `ExceptionGroup`.
  `EgressGuard.for_policies(...)` builds the guard from the declared policies, and a policy with
  `allow_private_addresses` contributes its hosts as infrastructure. What it cannot hold is named:
  **uvloop** resolves and connects inside libuv with no audit event, so `install_egress_guard`
  raises `EgressGuardUnsupportedError` in a process that imports or runs it, and the hook refuses
  `import uvloop` after install. Native drivers that open their own sockets (libpq, gRPC's C core)
  are out of its reach, a public IP literal passes, a connect by name reaches DNS before its
  event, and on Windows asyncio's `socketpair` connects to loopback, so a new event loop is
  refused there unless loopback is declared.
- **`WorkspacePage` and `CanvasHost`: one canvas that fills the screen (ADR 0179).** A page
  archetype for work done on a surface: a diagram of nodes and connections, a plan, a board. It
  keeps the page band, and takes its trail as `parents`, as `DashboardPage` does. Below the
  band, the body takes every pixel the shell leaves: the shell's main area becomes a flex column
  only when it holds a workspace, so no other page changes. A loading, error or empty state in
  the canvas's place fills the same box, so the frame does not jump when the canvas arrives.
  Its slot admits one `CanvasHost`, a framework state and a `ConfirmDialog`. `CanvasHost` is a
  named region painted from tokens, clipped, with a 24rem floor outside a shell. It draws its
  one canvas child in an inner layer of a definite size, at 100% of it, so an `<svg>` scales by
  its `viewBox` and a canvas library's root that sizes itself to its container gets all of it;
  a second child would land below the first and be clipped. In a measured shell the host takes
  the full track, as the page's bands do. A canvas that takes keyboard focus shows the
  framework's focus ring on the host, where the clip cannot cut it away. A diagram drawn as an
  svg painted through token attributes needs no style and no escape hatch. A canvas library's
  own stylesheet is not covered: until the framework ships a bridge for one, it is a budgeted
  `terp-allow-no-style-imports` marker.

### Changed

- **A block at rest is flat (ADR 0172).** A card, a hub card, a figure (the headline too), a
  chart's frame, a dataview card, the table frame, the primary button and the login card cast no
  shadow any more. Each is told apart by its fill and its hairline. A shadow means a layer over
  the page: the tooltip and the toast (`--shadow-md`), and the popover, the combobox list, the
  dialog and the phone's nav drawer (`--shadow-lg`).
- **A page spaces its sections wider than their blocks (ADR 0174).** The page's gap between its
  header and its body's sections is `--space-6` (24px), up from `--space-4` (16px), which a
  `Grid` and the hub's cards keep between the blocks of one section. It is one value at every
  width. The summary band stays flush under the title band, and the sequence bar keeps the same
  room above it as the band leaves below.

### Fixed

- **A chart's hidden table no longer makes a page scroll.** `TrendChart`'s data table, its words
  for screen readers, is visually hidden, and the rule that hides it shrinks a box to 1px. A
  table's width and height are minimums, so marked on the table itself it kept its full size:
  placed absolutely below the chart, it stretched the document. A dashboard whose content fitted
  the screen could scroll, and the shell's sticky sidebar scrolled away with it, leaving the
  navigation short of the screen's bottom. The table is now hidden through a wrapper (the
  `chart-table` marker sits on a `div` around it), which takes the 1px box and clips the table. A
  computed check holds it: removing the hidden content no longer changes the page's height.
- **A breadcrumb keeps what it knows (ADR 0173).** The trail remembers the label it showed at
  each path for as long as the app runs. A detail page whose record is still loading shows the
  name it had at that path: on a tab of the detail, on a return to it, and on the parent crumb one
  level down. Only a place never seen before shows a placeholder, read as "Loading", never the
  parent's name. A crumb whose label arrives changes its words in place, and going one level
  deeper only adds a crumb. The packaged user and group details no longer title themselves with
  their parent while they load.
- **`terp guide realtime` says when the per-process default breaks.** It said "when you run more
  than one replica". It breaks with one replica too, once a job handler publishes from
  `terp jobs worker`. The topic now says so, and shows the wiring: both Redis adapters and the
  promise.
- **The SSRF denylist covers IPv6 site-local space (`fec0::/10`).** It is deprecated but still
  routable, and `ipaddress` does not count it as private, so an egress client call or a webhook
  delivery to it passed the check.
- **A reference stays inside the writer's row scope (ADR 0178).** Every flush looks up every
  reference it writes (all of them on an insert, the changed ones on an update) under the target
  model's row scope: soft delete, tenancy, and an opt-in owner read scope. It runs at the flush,
  so an autoflush or a sibling's commit cannot carry a reference past it, and a target inserted
  earlier in the same unit is found. Before, a row
  in one tenant could be written pointing at a row in another, because the foreign key only
  checks that the target exists. An out-of-scope target now fails exactly like a missing one,
  with the same 409 `ConflictError` in the same words, so the refusal does not reveal which rows
  exist elsewhere; the reason is in `log_context` only. An untouched pointer to a row that has
  since been soft-deleted does not block an unrelated edit. A target with no scope is left to the
  foreign key, with no extra query.
- **The frontend boundary covers all of `src/`, not only `src/modules/` (ADR 0175).** Every
  rule in `@terpjs/eslint-boundaries` applies to every app-authored file under `src/`: the raw
  elements, `style` and `className`, stylesheet imports, deep imports, `fetch` and the other raw
  transports, `innerHTML`, `dangerouslySetInnerHTML`, `eval` and unsafe links. Before this, all of
  them stopped at the module tree. A component in, say, `src/diagram/` did all of it with no
  finding, and a module that rendered it lint-passed too, so moving a file out of `modules/` was
  an escape hatch with no reason and no budget. Every script extension under `src/` is held, so
  a `.jsx` or `.mts` file is no way out either, and the escape-hatch budget counts its markers.
  `no-cross-module-imports` now reads both directions: a module never imports a sibling, and code
  outside every module never imports from one, so a shared file can no longer re-export one
  module's internals to another. The bootstrap's `import.meta.glob` of the modules is not an
  import and is untouched. The bootstrap (`src/main.tsx`) may import exactly the token
  pipeline's three stylesheets, `@terpjs/contract/tokens.css`, `./house-style.css` and
  `./theme.css`, matched exactly and case-sensitively (`./THEME.css`, `./theme.css?inline` and a
  nested `src/main.tsx` are refused), and is held to every other rule. A library's stylesheet is
  refused there as anywhere, and a stylesheet loaded through `import()` or `import.meta.glob` is
  refused like an imported one.
- **The READMEs name every capability.** The root README's architecture row left out `egress`,
  `leases`, `mfa` and `realtime`, and the capabilities README's list and table left out `mfa`
  and `realtime`. `test_docs_parity.py` now reads both against the packages that exist, so a new
  capability cannot ship unlisted.

### Upgrade notes

- **A detail page titled from its record passes `null` while it loads**:
  `title={record?.name ?? null}`, and the same for a parent crumb's `label`. `Page`'s `title` and
  `BreadcrumbItem.label` accept `null` (and read `""` the same way). A stand-in such as the
  parent's name is a known label, shown as one, so a page that keeps it keeps the flash.
- **Nothing on the page casts a resting shadow, and a theme cannot bring one back**: no rule reads
  a shadow token at rest. The three shadow tokens stay in the contract, and `--shadow-sm` is read
  by nothing in the framework's sheet now.
- **A page's sections sit 8px further apart, and a page grows by that much per section
  boundary.** An app that cancels the page's gap itself, with a negative margin in an escape
  hatch, follows it to `--space-6`. A section's title belongs to its block (a `Card`'s or a
  `DataView`'s `title`): a loose `Heading` as a body child of its own sits a section gap from what
  it names.
- **An app that publishes realtime messages from a job worker, or runs more than one replica,
  wires the shared broker.** Install `terp-cap-redis[realtime]` and, in the composition root
  the web process and the worker both run: `configure_broker(RedisRealtimeBroker.from_url(url))`,
  `configure_ticket_store(RedisConnectionTicketStore.from_url(url))`, and
  `configure_realtime(..., require_shared_broker=True)` where it runs as a deployment. Nothing
  changes for an app that sets none of it. `terp-cap-redis` now requires `redis>=5.0.1`, the
  first release with the asyncio `aclose()` the subscriber closes with.
- **A realtime broker adapter of an app's own whose subscription can fail to start overrides
  `subscribe`** and raises `SubscriptionEnded` there, so the transports refuse the browser rather
  than answer it. One that cannot fail needs no change: `subscribe` defaults to `stream`.
- **An app that calls a vendor SDK installs the egress guard.** In the composition root that the
  web process and the worker both run:
  `install_egress_guard(EgressGuard.for_policies(*policies, hosts=(sdk hosts), infrastructure=(db, redis, relay)))`.
  Everything the process reaches must then be declared, its own infrastructure included, so
  declare it before switching the guard on in production. Serve it with `uvicorn --loop asyncio`
  and run its worker and scheduler with `asyncio.run`: `uvicorn[standard]` picks uvloop by
  default, which the guard cannot see, so it refuses to start beside it. Nothing changes for an
  app that does not install it.
- **A write that points a reference out of its scope now fails with a 409.** That includes
  another tenant's row, a soft-deleted row, and, with `register_owner_read_scope`, another
  user's owned row. Such a write always pointed at something its author could not read. Code
  that did it on purpose, such as a seed linking rows across tenants or a job that runs with no
  tenant bound, sets the right `tenant_context` for each write. The 409 is worded like a missing
  target, on purpose; the log names `reference_out_of_scope`.
- **Code outside `src/modules/` is linted now, and may fail.** A helper, a page component or a
  replaced framework screen beside the modules meets the same rules a module always did, and so
  does a `.js`, `.jsx`, `.mjs`, `.cjs`, `.mts` or `.cts` file anywhere under `src/`. The fix
  is the module fix: compose the react-core primitives and the generated client, or justify the
  exception with a `terp-allow-*` marker and budget it. A bootstrap that imports a stylesheet
  other than the three is refused; move what it carried into `theme.css` as tokens.
- **Shared code that imports from a module is refused.** A file outside `src/modules/` that
  imports from `modules/<name>/` fails `no-cross-module-imports`. Move what the shared file needs
  out of the module, or keep the code inside the module that owns it. A bootstrap that imports a
  module by hand instead of through `import.meta.glob` is refused too; the glob is how modules
  are wired.
- **`BOUNDARY_SPEC.moduleFiles` is gone.** `terpBoundaries()` read it for the module-scoped
  block, which this release removes, so nothing reads it after this change and it would
  describe a scope that no longer exists. `BOUNDARY_SPEC.appFiles` is the scope of every
  rule; `bootstrapFiles` and `bootstrapStylesheets` describe the bootstrap's one allowance, and
  `sourceExtensions` the extensions `appFiles` names.

## 0.32.0 — 2026-10-05

The charts' first framework screen. The admin hub printed two totals on its cards; it is a
dashboard of the administration now (ADR 0171), which took a count the audit trail could not
give and a filter the users list did not have. A review of an app's screens on a desk and on a
phone found six things only the framework could change: tab strips that wrapped, night's loud
summary band, a band of figures three rows deep, a page size that changed nothing, a dash that
read as a broken bar, and badges that ran out of their column. And two upgrade frictions are
closed: a workbench from before 0.30.0 kept serving its first boot's frontend packages (#136),
and an upgrade's dry run disclosed nothing of what the update would do (#12).

### Added

- **The audit trail counts its activity per calendar day (ADR 0171).**
  `GET /api/v1/audit/activity?days=30&time_zone=Europe/Amsterdam` returns the last `days`
  calendar days of that zone, oldest first and ending today, as many days before them for a
  comparison, and the counts per kind of change and per type of record (the eight most changed)
  over the last `days`.
  A day is the zone's own, so one that daylight saving makes 23 or 25 hours long keeps its
  length; every day is counted in one query that reads the same on SQLite and PostgreSQL. It is
  admin-only like the trail, at most 90 days, and the operation is `audit.read_activity`.
- **The users list filters by status.** `GET /api/v1/users/?is_active=true` lists the active
  accounts and `false` the deactivated ones, and it narrows together with `?email=`.

### Changed

- **The admin hub is a dashboard (ADR 0171).** The summary band carries the active accounts as
  the headline, with the deactivated ones under them, the groups, and the trail's last seven days
  against the seven before. The area cards follow, then the trail per day for thirty days against
  the thirty before, and the kinds of change. Its dates are the viewer's: the hub sends the
  browser's time zone, and counts in UTC where the server's zone database does not know it. The
  area cards take as many tracks as there are cards. An `adminArea` selection still applies, and
  a dropped audit section takes its figure and both charts along.
- **A list of hub cards without figures keeps no figure row.** Each card reserved a row for a
  figure and a 10rem floor, so a row of bare cards ended in blank space. Beside a card that
  carries a figure, a bare card still keeps both and stays flush with it. A card whose figure
  arrives with a read passes `stat={<Stat value={null} />}` while it loads: with no `stat` at all
  it is bare until the figure lands, and the row then grows under the reader.
- **A tab strip is one line that scrolls where its tabs do not fit.** `Tabs` and `ModuleNav`
  wrapped, which on a phone put the second line's tabs under the first line's selected edge and
  the strip's rule under the second line. Each is one line now that scrolls sideways, with the
  current tab brought into the strip's view as it changes; the page never scrolls for it. Where
  the tabs fit, nothing moves.
- **Night's summary band is a tone of the page.** Its fill was the brand's soft tint, a saturated
  navy that made the band the loudest object on every night page, where in the other palettes it
  is the quietest fill on it. It is the surface with a fifth of the brand in it now, `#0d1d34`,
  about as far from the page as midday's band is from its own, and every ink on it gains contrast.
- **A band's figures sit closer on a phone.** Below the narrow cutover the rows of a `StatGroup`
  have half the gap and the summary band less padding, so a band of five figures no longer puts
  the page's content half a phone's height down. Two figures to a line stays.
- **A collection that fits its smallest page offers no page size.** A `DataView` whose rows all
  fit on its smallest page shows no rows-per-page control, which changed nothing there. The
  smallest page is the smaller of its smallest option and the page in force, so a view that
  `initialPageSize` or a restored state put on a smaller page, and that pages, keeps the control.
  The view and column controls stay at every size, and the page size stays while the total is
  still loading.
- **A figure with no value draws a quiet dash.** A `Stat` without a value printed the dash in the
  value's full ink and weight, which read as a broken bar. It is the subtle ink at normal weight
  now, marked `data-empty`; a headline keeps its own ink.

### Fixed

- **`terp verify` calls an empty `node_modules` missing, not "installed for a different
  platform".** A directory that holds none of the lockfile's platform-neutral packages (an
  install that never ran, or a freshly created mount point) was reported as a tree installed on
  another machine. That sent the reader, and an agent repairing on their behalf, looking for a
  platform mismatch that was not there. It now reads
  `frontend/node_modules is missing (the directory is there, but holds none of the lockfile's
  packages)`, with the same `npm --prefix frontend ci` fix. A tree that is merely incomplete still
  stays silent, as before.
- **The users list's email search is a literal match.** An `_` or a `%` in the search text went
  to `LIKE` unescaped, where both are wildcards, so a search for `team_a` also found `teamxa`.
- **A badge stays inside its container.** A `Badge` never wrapped and had no width cap, so a label
  longer than its column ran out of it, covered the next one and widened a phone's page. It wraps
  inside its container now: between words, and inside a word only when the word alone is wider
  than the container, so a table never squeezes a badge below its longest word. One line is still
  a pill, drawn exactly as before, and a wrapped badge is a rounded box.
- **`terp docker dev` brings a workbench from before 0.30.0 onto its `tmpfs` mask (#136).** 0.30.0
  made the frontend's `node_modules` mask a `tmpfs`, but a stack that was already up kept its old
  anonymous volume: Compose reattaches it on a recreate, and the dev server went on serving the
  first boot's packages with every container healthy. Before it starts, `terp docker dev` now
  finds a container whose mount at a path the compose file declares `tmpfs` is still a volume,
  removes that container and that one volume, and says so; Compose then creates both fresh. A
  named volume, a bind and every other volume are left alone. A removal that fails prints the
  command to run by hand.
- **An upgrade says where its effects show (#12).** `terp version`'s re-render recipe says that
  Copier's `--pretend` lists none of what the update rewrites, so the update is reviewed as its
  own diff on the clean tree the recipe already asks for, and that a conflict is left as markers
  in the file, or as a `*.rej` beside it under `--conflict rej`. Its container note says how a
  stack from before 0.30.0 catches up.
- **A re-render leaves the frontend's escape-hatch budget alone.** `frontend/escape-hatch-budget.json`,
  the ratchet `@terpjs/eslint-boundaries` reads, is seeded once and the app's afterwards, like the
  backend's budget beside it. The template's `{}` would have reset its counts.

### Upgrade notes

- **A non-English framework catalog of an app's own supplies eight new keys.**
  `adminHubActiveAccounts` ("Active accounts"), `adminHubDeactivated` ("{count} deactivated"),
  `adminHubChangesWeek` ("Changes, last {count} days"), `adminHubVsWeekBefore` ("vs the week
  before"), `adminHubChangesPerDay` ("Changes per day"), `adminHubLastDays` ("Last {count}
  days"), `adminHubDaysBefore` ("The {count} days before") and `adminHubChangesByKind` ("Changes
  by kind, last {count} days"). Keep the placeholders. `adminHubTotal` stays: the hub no longer
  reads it, and a catalog without it would be refused. An app on `LOCALE_NL` or `LOCALE_EN`
  changes nothing.
- **`terp-cap-audit` depends on `tzdata`**, the zone database the activity read resolves a time
  zone with on a host that has none of its own.
- **A badge's corners follow `--radius-lg`.** They followed `--radius-full`. On one line the two
  draw the same pill, so nothing moves unless a `theme.css` redeclares `--radius-lg`, which now
  rounds a badge too.
- **An operation catalog that names the audit capability's operations one by one refuses to
  boot** until it adds `AUDIT_READ_ACTIVITY`: a route may only declare an operation its app's
  catalog carries. Splat `*AUDIT_OPERATIONS` instead (ADR 0126), and the capability's next route
  will not refuse the boot either. A catalog that already splats changes nothing.
- **A workbench from before 0.30.0 that is started with plain `docker compose`** still serves its
  old frontend packages. Recreate the frontend once with
  `docker compose up -d --no-deps --force-recreate --renew-anon-volumes web`, then remove the
  volume it leaves orphaned (the example app's `web` holds three such masks, renewed together).
  `terp docker dev` does both itself.

## 0.31.0 — 2026-10-04

Friction reported from building on 0.30.0. A screen worked through one item after another had
nowhere for its previous and next links but the end of its body, where they moved with every item
and could not be links. The page band crammed a second line against its border and, on a phone,
put a single button on a row of its own; a tooltip ended at a table's edge or opened off the top
of the window; fields side by side did not line up; and three dark palettes named `dark`,
`midnight` and `twilight` read as one colour and two moods. And every page was one object
repeated: cards and collections on one white, a figure printed as a card's title over its
own number, nowhere to put the figures a page is about, and no section but equal columns. ADR
0169 decided how a page is composed from the shape of its data instead, and this release ships
all six of its phases: the figures and their band, the track templates, the charts, a record's
history and the dashboard. The palettes are held to how their text reads as well as to WCAG's
ratio (ADR 0170), so the dark ones lift their secondary text, links and badges, and every
control's edge clears 3:1. Every app's look moves with them.

### Added

- **A figure has a shape of its own: `Stat` and `StatGroup` (ADR 0169).** A `Stat` prints its
  `label` over a `value` in the app's locale through the `format` helpers (a string prints as
  written, `null` the dash), and optionally a `delta` — a pill carrying the change's sign, toned
  by the sentiment the caller declares (`"positive"`, `"negative"` or `"neutral"`: more
  rejections is up and bad, and only the module knows it) and read out as a word as well — a
  `trend` of labelled points drawn as a sparkline and read out as text, a `target` drawn with
  `Meter` against its range and bands, and a `caption`. On its own it is a tile on the surface;
  a `StatGroup` is one ruled row of figures with no tile each, and in a boxed card a lone figure
  takes the card as its frame. `headline` fills one figure with the brand colour, and in a row or
  a summary band every figure's label still reads on one line and its value on the next. Everything is SVG geometry and sheet rules — no inline style, so a strict
  `style-src` holds — and a figure is phrasing content, valid inside a `HubCard`'s link: the
  packaged admin hub's totals render through it.
- **A page has a band for its own figures: `summary` (ADR 0169 §4).** `Page` — and so every
  archetype — takes `summary`, rendered directly under the title band and full-bleed inside a
  shell on `--color-bg-summary`, a new token each palette ships at its brand soft tint: a
  `StatGroup`, a headline `Stat`, a `Badge` or a line of `Text`. It is data, so it is not
  rendered while the page loads or shows its error.
- **`Grid` lays out a section: `template` (ADR 0169 §2).** `"2:1"`, `"1:2"` and `"3:1"` put a main
  track beside a narrower one, and `"1:1"`, `"1:1:1"` and `"1:1:1:1"` are equal tracks. Every
  template gives up its tracks at the one cutover — to one track, the four-track set to two —
  which a fixed `columns` count does not, so a template is how a section is written and a row of
  four never clips on a phone. The types refuse a template beside a count.
- **The layout contract holds the page frame's two rules.** On every page under a contract, the
  plain `Page` included, a `summary` admits only `Stat`, `StatGroup`, `Badge` and `Text`, and at
  most one figure on the page is its `headline` — refused by the lint from the static JSX of a page
  element and by the frame from the rendered page, each with the fix in its message. The plain
  `Page`'s body stays as free as it was.
- **A collection reads as one (ADR 0169 §5).** `DataView` takes `title`: the collection's
  heading, with its count beside it once the repository has said how many there are, printed
  in the app's locale and part of the heading's name. A column takes `status`, a dot of the
  row's tone before the cell's word — the quiet form of a status column — or `bar`, its numbers
  drawn as `Meter`s against the largest value shown, each still printed, at a measure a table
  can afford beside its other columns. The packaged group
  screen's members and permissions are titled collections now, with the way to add to each in
  its toolbar; the users overview shows its status as dots and the groups overview its sizes as
  bars.
- **`DetailList` has a ruled grid: `layout="grid"`.** Each pair is a cell, its label above its
  value, as many to a row as fit, divided by hairline rules — a record's many short facts as a
  sheet you scan across.
- **`Alert` takes `actions`**, rendered inside the alert under its message. The module-access
  panel's offer to revoke a retired module's rung is one now, where it was a row of its own
  beside the alert.
- **Charts, under ADR 0158's contract (ADR 0169 §6).** `TrendChart` draws values over time as a
  line, an area or columns, with an optional comparison period dashed behind it — over columns,
  where behind them it would be hidden — on one index scale with the series, so a period still
  running stops short of the one it is compared with; a point between two gaps is a dot, and an
  axis of counts steps in whole numbers. `BarChart` compares categories, is itself the table of
  its data, and ends a long name at a third of its width; `ProportionBar` splits a whole into
  its parts with a legend that says each one's count and share; `StatusHistory` shows how the
  recent runs of something ended, also as a `DataView` cell (`history` on a column) and in a
  page's `summary` band. Every mark is SVG geometry coloured from the sheet — no inline style, so
  a strict `style-src` holds — every number goes through the `format` helpers, nothing is a
  dependency, and the chart ramp's colours are held to 3:1 against the surface.
- **A record shows its own history: `Timeline` (ADR 0169 §5).** Events in order on a line that
  joins them, each its words, its moment in the app's locale and an optional detail, the marker
  toned where the event changed a state. The audit trail's list takes `target_type` and
  `target_id`, so a screen can ask for one record's events, and the packaged user and group
  screens show theirs, newest first; the audit log's action column now says each action in the
  app's words as well.
- **A page that answers "how is the whole doing": `DashboardPage` (ADR 0169 §4).** Where an
  overview answers "how is each one doing", a dashboard puts its figures in the `summary` band
  and composes its body from the shape of its data: `Grid` sections, written with a template,
  holding figures and charts side by side, the `DataView` the figures summarise, a `Timeline`,
  an `Alert` where something needs action. Under the `standard` layout contract its body admits
  `Grid`, `Stack`, `Card`, `DataView`, the figure family, the chart family with
  `StatusHistory`, `Timeline`, `Divider`, `Text`, `Alert`, `ConfirmDialog` and the framework
  states — refused by the lint and by the frame like every other archetype's slot, each with
  the fix in its message. The contract admits any `Grid`; the template is the guide's ask.
- Ten framework strings come with the figures, the charts and the history — `statFavourable`,
  `statUnfavourable`, `statTrend`, `statusHistoryRuns`, `adminHubTotal`, `recordHistory` and the
  four `auditAction…` words — in the English and Dutch catalogs.
- **A page in a series steps through it from a bar that stays put (ADR 0168).** `Page` — and so
  every archetype — takes `sequence`: the series' `label`, the `previous` and `next` neighbours
  as `{ label, to }`, and an optional `position`. It renders a navigation bar after the page's
  article: the steps are router links with `rel="prev"` / `rel="next"` and the direction in their
  accessible name ("Previous: Order 1016"), the position reads "17 of 48", and an absent
  neighbour leaves its cell empty so the others never move. The bar sticks to the bottom of the
  viewport over the band's own surface; inside a shell it sits at the bottom of the content
  column on a short page and pins there on a long one, bleeding to the column's edges like the
  band at the top, so "next" is in one place for the whole series. While it is on the page the
  document keeps a focused control scrolled clear of it. A row of buttons at the end of the body
  had none of that, and an app could not build it: pinning is a style, and module code has none.
  Three framework strings come with it — `pageSequencePrevious`, `pageSequenceNext` and
  `pageSequencePosition` — in the English and Dutch catalogs.

- **Text is held to how it reads, not only to WCAG's ratio (ADR 0170).** Each pairing in
  `token-pairs.json` declares its `reading` — `body`, `secondary` or `incidental` — and the
  contrast gate holds it to APCA's lightness contrast for that reading (Lc 90, 75 and 60) as
  well as to the WCAG ratio. The token manifest publishes the floors as `apca`, with the APCA
  build they were measured under, so a theme editor or an agent can hold an app's own palette to
  them. WCAG's ratio alone flatters light text on a dark ground: every pairing passed it while
  the dark palettes' secondary text, links and badges read as low as Lc 41. The gate also fails
  a neutral ramp step that passes its neighbour.

### Changed

- **The page steps back and the data comes forward (ADR 0169 §3).** The page's ground is
  `--color-bg-canvas`, read for the first time by the body, the shell and the sign-in view;
  containers and chrome — a boxed `Card`, a `HubCard`, the profile card, the page band and the
  sequence bar — sit on `--color-bg-subtle`, a new token at the midpoint of canvas and surface in
  every palette; and the full `DataView` frame keeps the surface and gains `--shadow-md`, so the
  collection is the brightest object on a page. Every app's screens look different after the
  upgrade, by design.
- **The themes are named for the time of day (ADR 0167).** `midday` (was `light`), `twilight`,
  `evening` (was `dark`) and `night` (was `midnight`), plus `contrast` and `system`; the
  operating system's dark preference now selects `night`. `twilight` is a dimmed dark — violet-grey
  surfaces between `midday` and `evening` — where it used to sit almost as low as `dark`. Every
  earlier name is an alias rather than a break: a stored choice, `defaultTheme` and
  `layout-contract.json` resolve through `resolveTheme`, the pre-paint bootstrap resolves them the
  same way, the stylesheet compiles each alias into its theme's own rule, and the manifest and the
  layout schema publish them. The translation keys keep their names, so an app's own catalog
  still loads.
- **The page band is a wrapping line (ADR 0135, amended).** The action cluster shares the
  trail's line when the whole trail fits beside it, and otherwise drops to a line of its own and
  wraps its buttons there; badges and the lead line take the line after. The trail's line and the
  cluster's are a control tall and the band spends the one-line inset once, at its edges and
  between them, so a one-line band is the header's 48px and a wrapped one has no doubled gap. The
  badges and the lead line sit directly under the title as its subtitle, with the title's room
  below them, instead of a control-tall line of their own 42px down. A single "New" button no
  longer sits alone under a one-word title on a phone.
- **`PageActions` collapses by count as well as width.** Below the widest region an action with
  an icon drops its label only when the slot holds more than one action, and on a phone the
  supporting actions fold into the menu only when there are more than two. Only actions that
  render are counted, so `primary={canCreate && <Button>New</Button>}` with `canCreate` false is
  not one.
- **A `Card` header has the band's shape.** Title and actions share a line, the actions wrapping
  under the title when they do not fit, and the description takes a line of its own at full
  width instead of losing width to the actions beside it.
- **Fields line up side by side.** A `Grid` whose children are all fields shares a label line and
  a body line across each row, each label at the foot of its line above its control, and
  `FieldRow` does the same; the hint and the error sit in the field's body, so no shared line is
  ever empty. The accessible name is unchanged, and a click on the hint or the error is not a
  click on the control.
- **`DetailList` stacks by default**, label above value — the one layout with no
  label-to-value spacing to get wrong. `layout="inline"` brings the run back.
- **An identifier in a table cell stays on one line.** A `Code` in a DataView cell no longer
  breaks at a hyphen, where its chip became two chips on two lines; the column widens to it.
- **A DataView card's status slot loses its grey pill**, which showed as a second, wider pill
  around a `Badge`; plain status text keeps `--color-fg-muted`.
- **A new app's hub landing is a dashboard.** The `hub` layout scaffolds `/` as a
  `DashboardPage`: three key figures in its summary band — the dash, and a line saying they
  arrive with the first area's data, until a module gives each one its value — and the area
  cards in a three-track section below, one column on a phone. The generated `AGENTS.md` tells
  the agent to make them the app's live figures, one of them the headline. The process and
  portal landings are unchanged.

- **The dark palettes' secondary text reads (ADR 0170).** In `twilight`, `evening` and `night`
  the muted and subtle inks, links, the four status inks and the sidebar's muted text are lifted
  until each reads at its floor on every surface it sits on — night's lead line from Lc 44,
  its links from 52. Night's main text eases from Lc 101 to 95, the far end of comfortable on
  near-black, and midday's badges and links deepen by a shade. Every app's dark screens change,
  by design: secondary text sits closer to the main text, which stays brighter.
- **A page's lead line, a field's hint and a tile's description use the muted ink.** They are
  read, and the subtle ink is now for what orients rather than informs — a result count, a
  position, a timestamp — at a lower floor.
- **A danger button is a deep red with a white label in every palette (ADR 0170 §6).** The dark
  palettes filled it with the danger ink and labelled it in the surface's colour, at Lc 44 to 57;
  it is filled from tokens of its own now, `--color-status-danger-fill` and
  `--color-status-danger-fill-contrast` — the split ADR 0093 made for the accent.
### Fixed

- **A tooltip stays readable.** The bubble was a positioned child of its anchor, so a scroll
  container clipped it — a tooltip in a DataView cell ended at the table's edge — it wrapped to its
  trigger's width, and it always opened above, off the top of the window for a page band's action.
  It is portalled to the body, or into the dialog its trigger sits in, and placed from
  measurements: above if it fits, below if not, clamped inside the viewport, as wide as its
  message, and placed again when its text changes while it is open. Hovering onto the bubble
  still keeps it open (WCAG 1.4.13).
- **A platform error reads in the app's language.** The UI words a failure by its code and
  falls back to the backend's English sentence for a code it does not know, and the codes the
  core's middleware emits — the rate limiter's, the body-size limit's, the idempotency layer's
  and the JSON guard's — the unhandled-exception handler's `internal_error` and the core's lease
  and sealed-configuration refusals had no wording. So a Dutch screen said "Er is iets
  misgegaan." over "Too many requests; please retry later.". Each has wording in both catalogs
  now, four of them new strings, and the packaged admin screens' notices use it too, where they
  printed the backend's sentence as written. A gate reads every code the core emits from where
  it is emitted, so a code added there without wording fails the build; a weak password keeps
  its detail on purpose, since it names the policy's numbers. The capabilities' own codes are
  not covered yet.
- **An admin area without its access section has no access card.** `adminArea: { access: false }`
  removed the access screen's route and kept the hub's card that leads to it, because the hub
  only switched to its section-aware form when users, groups or audit was dropped.
- **Cards meet the edge in a DataView's card list.** The list padded every card 8px in from the
  edge it shares with the toolbar and the pagination; it has no padding of its own now.

- **A control's edge is visible.** Inputs, selects, secondary buttons, tiles, the menu trigger
  and the DataView's toggles and pager drew their outline in `--color-neutral-300`, at 1.4 to
  2.4:1 against their surface in four palettes — below the 3:1 SC 1.4.11 asks of a control's
  boundary. They draw it in `--color-border-strong` now, at 3:1 in every palette, and a hovered
  field's border is a step past it.
### Upgrade notes

- **A non-English framework catalog of an app's own supplies seventeen new keys.**
  `LocaleProvider` and `defineAppLocales` refuse a catalog that lacks any framework string, and
  this release adds `pageSequencePrevious` ("Previous: {label}"), `pageSequenceNext` ("Next:
  {label}"), `pageSequencePosition` ("{current} of {total}"), `statFavourable` ("favourable"),
  `statUnfavourable` ("unfavourable"), `statTrend` ("Over time: {points}"), `statusHistoryRuns`
  ("{label}, oldest first: {runs}"), `adminHubTotal` ("Total"), `recordHistory` ("History"),
  `auditActionCreated` ("Created"), `auditActionUpdated` ("Changed"), `auditActionDeleted`
  ("Deleted"), `auditActionDisclosed` ("Viewed"), `errorCodeRateLimited` ("Too many requests at
  once. Wait a moment and try again."), `errorCodeRequestTooLarge` ("This is too large to send.
  Make it smaller and try again."), `errorCodeInternalError` ("Something went wrong on the
  server. Try again in a moment.") and `errorCodeStillProcessing` ("This is still being
  processed. Wait a moment, then check again."). Add the seventeen, keeping the placeholders; an
  app on `LOCALE_NL` or `LOCALE_EN` changes nothing.
- **A `theme.css` that moves the page's backgrounds moves them as a set.** A token declared in
  `theme.css` does not recompute another, so a theme that redeclares `--color-bg-canvas` or
  `--color-bg-surface` redeclares `--color-bg-subtle` too, usually as their midpoint — otherwise
  its containers keep the shipped tone, between two rungs the app no longer has
  (`terp guide theming`). `--color-bg-summary` is likewise a value of its own: a theme that
  moves `--color-brand-primary-soft` for its brand moves the summary band's fill with it, or
  the band keeps the shipped blue; a theme that wants a calmer band moves it alone.
- **A per-palette selector in an app's `theme.css` uses the new theme names.** The theme toggle
  now writes `midday`, `evening` and `night` to the document, so a rule keyed on
  `[data-theme="light"]`, `[data-theme="dark"]` or `[data-theme="midnight"]` no longer matches.
  The aliases cannot cover this one — the old name is in the app's selector, not in the attribute
  — so rename the selectors. A stored choice and a `defaultTheme` written with an old name keep
  working.
- **An app on `system` shows `night` under a dark operating-system preference**, where it showed
  the slate palette — deliberately (ADR 0167 §2), and visible in every such app. A user who wants
  the slate palette picks `evening` in the theme toggle.
- **A `DetailList` without a `layout` now stacks.** Pass `layout="inline"` where the previous run
  of label and value is wanted.
- **An existing hub landing stays a `HubPage`.** The landing is the app's own code, so the
  upgrade does not touch it. To give it the dashboard's shape, render `DashboardPage` in place of
  `HubPage`, with its figures as the `summary` and its cards — list items — in a
  `<Grid as="ul" template="1:1:1">` (`terp guide layouts`).
- **A `theme.css` that retuned control borders redeclares `--color-border-strong`.** Controls
  no longer read `--color-neutral-300`, which still paints the scrollbar and disabled ink. One
  that recoloured the danger button through `--color-status-danger` sets
  `--color-status-danger-fill` instead, and its `-contrast` with it. A theme that moves a text
  ink checks it against the manifest's `apca` floors as well as the WCAG ratio
  (`terp guide theming`).
- **`Text tone="subtle"` is for what orients.** It is held to Lc 60; a note or a hint a reader
  has to take in is `tone="muted"`.

## 0.30.0 — 2026-10-02

Friction reported from upgrading apps to Terp 0.29.0. In the dev workbench: a first start
that asked a registry for an image only the workbench itself builds, and a frontend rebuild
that never reached the dev server it was meant for. On screen: a page title 0.28.0 had made the
size of a heading, and a lead line hidden at narrow widths that still took a row. The standard
moves to terp-spec 0.39.0, which catalogues the `httpx2` refusal this framework has enforced
since 0.29.0.

### Fixed

- **The dev workbench never pulls the backend tag it builds.** The backend services other
  than `api` (`migrate`, `seed`, and anything an app adds on the `x-backend` anchor) run an
  image tag only `api` builds, and a missing image is pulled by default, so a first
  `docker compose watch` — what `terp docker dev` runs — asked a registry for a tag no
  registry has and printed `pull access denied` before building it. Some Compose versions
  stop there. The anchor now says `pull_policy: never`, in the template and the example app;
  `api` stays the only service that builds the tag, and the production profile, which a
  deployment may pull, is unchanged.

- **A frontend rebuild reaches the running dev server.** The workbench masks the mounted
  checkout's `node_modules` so a host install cannot hand the Linux container a dependency
  built for another platform, and the mask was an anonymous volume — filled from the image
  on first use and reused on every recreate. So the dependency tree of the *first* boot
  survived every rebuild: a version bump rebuilt the image and restarted a container still
  running the old tree, with nothing reporting it. The template's `frontend/Dockerfile` now
  installs one level up, where no mount reaches, and the masks are `tmpfs`, empty on every
  start. The example app, whose dependencies are already hoisted, only changes its masks.

- **The page title is the trail's size again.** 0.28.0 set `page-title` to
  `--font-size-xl` and raised `--shell-header-height` from `3rem` to `3.5rem` to fit it: a
  24px leaf on 14px ancestors, against the band's own rule, and 8px more header in every app
  for a title that is chrome. Both are reversed: `page-title` is `--font-size-sm` semibold on
  the trail's line box and tracking, and the header is `3rem` again.

- **A hidden lead line takes no row.** A band whose only meta was a lead line kept two rows
  at every width, although the lead line is `display: none` below the second cutover: the
  empty group kept a grid track, the row gap and padding came with it, and at a phone width
  the lone title sat 6.8px above the band's centre. `Page` now stamps which meta it carries
  (`data-has-meta="badges"` or `"description"`); badges keep their row at every width, and a
  lead line alone is a one-row band until the `ROOMY` cutover.

### Changed

- **Certified against terp-spec 0.39.0.** The catalog half of ADR 0165 — `no_raw_outbound_http`
  refuses `httpx2` — is published; the four pins (`pyproject.toml`, `terp.arch.SPEC_VERSION`,
  `@terpjs/eslint-boundaries`'s dependency and its `SPEC_VERSION`) move to it.

## 0.29.0 — 2026-09-28

Friction reported from building apps on Terp 0.28.0. At the edges: a request body that could
still carry an infinite number past the control built to refuse one, an egress rule that did
not know the name the HTTP client now also ships under, and a kind of module route FastAPI
serves outside the permission guard. In the model: a module that only reads had no way to say
so, module code had no way to ask who was calling, and a test suite had to write down a
signing key to sign a token. On screen: a count of one read as plural, in English and in
Dutch. And in every generated project, a test run that warned about a dependency its own
template installed.

### Security

- **`no_raw_outbound_http` refuses `httpx2` (ADR 0165).** `httpx2` is `httpx` continued under
  a new name, API for API, and the rule refused `httpx` but had never heard of `httpx2`. A
  module could import it and reach the network with no allowlist, no SSRF check and no timeout
  policy, and nothing would say so. It is refused now, root and submodules, and sent to the
  egress capability like every other raw client.

- **A route on a module router that the guard cannot see is refused at boot (ADR 0166).**
  `create_app` guards a module by mounting its router with dependencies, and FastAPI attaches
  those to its own routes only. A plain Starlette route from `add_route`, a Starlette WebSocket
  route and a mount were served without them: in a module behind `Policy.default()`, an
  unauthenticated `POST` to either answered 200. The build-time `no_raw_app_routes` refused
  `add_route` and `mount` in app code but not `router.routes.append(...)`, and an allowance
  marker spent there reached nothing at runtime. `create_app` now refuses any such route on any
  module router, included routers too, with the fix in the message: a route decorator or
  `add_api_route`, and `route_policy(Policy.public(reason=...))` for a route anyone may call.

### Added

- **A module that only reads says so, and the boot holds it (ADR 0161).**
  `ModuleSpec(read_only=True)` declares that none of the module's routes writes. An
  authenticated module could not say that before: `Policy.public` refuses a write route, but
  nothing did for a module behind a login, so its read-only-ness lasted until someone added a
  `POST`. The substitute an app reaches for, a test that walks `router.routes` and fails on any
  method but `GET`, misses a route on an included sub-router, which FastAPI keeps nested
  rather than flattened.

  Declared, `create_app` refuses a route that answers `POST`, `PUT`, `PATCH` or `DELETE`
  (including one of several methods) or a WebSocket, on any router the module includes, unless
  it is declared `@read_only`. The refusal names the route's path and its handler. Every route
  that boots is one the runtime binder already marks read-only, so a write that reaches the
  chokepoint anyway fails closed. The declaration sits on `ModuleSpec`, not on `Policy`, so a
  per-route `route_policy(...)` cannot reopen it. Recipe: `terp guide policy`.

- **Module code asks who is calling through one dependency (ADR 0162).** A route gets a
  `Principal`, which carries an id, a role and a kind and no name a person would recognise.
  A module that had to say who did something — the operator on a decision it forwards — had
  to build its own `IdentityService` and look the user up, which wires a second copy of the
  composition root's and refuses a service account as unauthenticated.

  `caller: CallerDep`, from `terp.capabilities.identity`, gives `caller.name` (a user's email,
  or a service account's name) and `caller.id` (the key to store), read from the live row
  through the request's session. The principal's kind decides the table, and a principal whose
  account can no longer act — the row gone, the account deactivated, a service account past its
  expiry — is refused as unauthenticated, even behind a provider that does not check the store.
  Nothing to wire. Recipe: `terp guide capability`.

- **A test suite that signs tokens needs no key of its own (ADR 0163).** The development
  `SECRET_KEY` is ten bytes on purpose, so production refuses it by length as well as by name,
  and pyjwt warns on every token signed with an HMAC key under 32 bytes. Every suite that
  signed tokens therefore hard-coded a longer key, and the secret scan flags a key written into
  a test file. `terp.core.testing` now ships `terp_signing_key`, an autouse session fixture that
  replaces the default with a random key for the run and puts it back afterwards. A key the
  environment sets is left alone, and one a test sets with `monkeypatch` still wins. Nothing to
  install: every project on `terp-core` gets it through the plugin, as it gets runtime
  isolation. The example app and the framework's full-stack test drop the keys they set only
  to silence the warning.

### Fixed

- **A number too large for a double is refused like `Infinity` (ADR 0152, amended).** 0.28.0
  refused a JSON body that spelled `NaN`, `Infinity` or `-Infinity`, and its notes said such
  a value was no longer accepted anywhere. That was not true: `1e400` is a legal JSON number,
  and Python's decoder reads it as infinity without spelling a constant, so the middleware
  never saw it. A plain `float` field accepted it, an untyped mapping carried it to the
  service, and a constrained field that refused it answered with a 500, because the
  validation error quoted the infinity back and could not be encoded.

  The same strict parse now also checks every number with a fraction or an exponent, which is
  every number that can overflow, and answers one that decodes to infinity with the same typed
  422, `non_finite_number`. The detail names the literal (its first 24 characters) and says it
  is too large to represent. Integer literals need no check: they decode exactly, and pydantic
  refuses one too large for a `float` field with an ordinary 422. A `float` query or path
  parameter still accepts `inf`, `nan` and `1e400`, as ADR 0152 records.

- **A string that counts has a form per plural category (ADR 0164).** A DataView with one row
  said "1–1 of 1 results", and under `LOCALE_NL` "1–1 van 1 resultaten", because every framework
  string had one form for every count; the access pane's warning dodged it with "action(s)" and
  "actie(s)". The three count-bearing keys of `TerpStrings` — `dataViewResultsRange`,
  `dataViewSelectAllResults` and `accessUnexplainedRoutes` — are now `PluralText`, one form per
  CLDR plural category, and the form is chosen by the count under the active locale's
  `Intl.PluralRules`: "1–1 of 1 result", "1–1 van 1 resultaat", "1 action in this module has no
  description yet". A catalog, or a table handed to `UiTextProvider`, is refused when a
  count-bearing key is one string, has no `other` form, or names a form that is not a plural
  category. Which categories a language uses is not checked where the catalog loads, because
  that answer differs between browsers' plural data; the shipped catalogs are held to exactly
  their languages' forms by react-core's tests, and `other` answers for a form a catalog
  lacks. `usePlural` is exported for app code that renders one of these strings itself. A
  manifest's `FrameworkText` can no longer name a count-bearing key, and a DataView's
  per-instance override is still one string, rendered as given.

- **A generated project's tests no longer warn about `httpx` (ADR 0165).** Starlette's test
  client imports `httpx2` first and falls back to `httpx` with a `StarletteDeprecationWarning`:
  the fallback is deprecated. The template's test dependencies installed `httpx`, so every
  generated suite printed the warning on every run, and would have stopped importing
  `TestClient` once a lockfile refresh pulled in a starlette without the fallback. The
  template's dev group now installs `httpx2`. An existing app changes `httpx` to `httpx2` in its
  own dev group.

### Upgrade notes

- **Three framework strings take plural forms, wherever an app supplies them.** A catalog of
  any locale — English included — or a table handed to `UiTextProvider` that sets
  `dataViewResultsRange`, `dataViewSelectAllResults` or `accessUnexplainedRoutes` to a single
  string is refused, with a message naming the key. Write each as `{ one: "…", other: "…" }`,
  adding `zero`, `two`, `few` or `many` where the language has them. `LOCALE_NL` and `LOCALE_EN`
  already do, so an app on those that sets none of the three changes nothing. App code that
  read one of them from `useStrings()` as a string now gets the forms; choose one with
  `usePlural()`.

- **A module router that registers a plain Starlette route, a Starlette WebSocket route or a
  mount is refused at boot.** Register the route with a route decorator or `add_api_route`;
  one anyone may call declares `route_policy(Policy.public(reason=...))`. None of the
  framework's capabilities, its example app or its template did this.

- **An app module that imports `httpx2` is refused by `no_raw_outbound_http`.** Outbound HTTP
  goes through `terp.capabilities.egress`, as it already had to for `httpx`. A test that only
  needs FastAPI's `TestClient` imports nothing from `httpx2` itself and is unaffected.

- **A locale code must be a language tag.** `LocaleProvider` and `defineAppLocales` refuse a
  catalog keyed by a code that is not a BCP 47 tag, such as `en_US`, and say to write `en-US`.
  A code now chooses plural forms through `Intl.PluralRules`, which throws on such a code, so
  without the refusal the first DataView on the page would have failed instead (ADR 0164).

## 0.28.0 — 2026-09-28

Friction reported from building a record-heavy app on Terp. On screen: a record card whose
labels and values did not read as pairs, a row of form fields with no correct alignment, an
affordance repeated more often than the values it applied to, a bounded quantity with no way
to be drawn as one, and a DataView and a set of error messages that stayed in English under
another locale. At the edges: a JSON body that could raise a 500, a migration history that
could read as empty, a CLI that on Windows died on a character its pipe could not encode, and
a `terp dev` that on Windows never reloaded and anywhere bound a fixed pair of ports another
application could already hold. And in a freshly generated app, a
dependency check, a dialog test and a conformance job that could not pass. Beside the fixes,
the surface model is redrawn: every screen looks different, and no app has to change anything
to get it.

### Added

- **`Meter` — one bounded value, a quota used or a score against its range, as a bar with the
  value printed beside it** (ADR 0158, which also decides that no chart is built yet). An app
  could not draw one within the pattern: a bar whose length is a value needs CSS or `style`,
  and module code may write neither (ADR 0059). A raw `<meter>` in an app module is now refused by
  `frontend/token-styled-elements`, which names `Meter`; the Standard gains the element in
  0.38.0, and the framework refuses it ahead of that, as the Standard's floor allows.

  **The bar is the native `<meter>`, styled from the sheet.** The element carries its own
  semantics and the browser draws the proportion from its attributes, so nothing renders an
  inline width and there is no second element standing in for the first. Measured in
  Chromium, from the adopted sheet: fill and track paint exactly the tokens in all five
  themes, and a distinct fill still paints with forced colours on. Gecko draws its fill
  through `::-moz-meter-bar`. Those rules are written and pinned, but no lane runs Gecko, so
  they are unmeasured. Each engine's pseudo-elements sit in rules of their own: a selector
  list naming a pseudo-element the engine does not know is dropped whole, and measured,
  Chromium keeps every Blink rule and drops only the Gecko ones.

  **`label` names the meter and is not printed.** Every place a quantity sits already carries
  a visible caption: a `DetailList` term, a `Card` title, a `HubCard` title. So a meter goes
  inside one, and the standard layout contract, which is unchanged, refuses a meter loose in a
  detail body, where it would be a bar with no caption at all.

  **`format` is the `Intl.NumberFormatOptions` the `format` helpers already take**, in the
  app's locale, and it defaults to a percentage. A percentage is always the share of the range,
  so `value={74} max={100}` prints `74%`, where the bare Intl option prints `7,400%`. Any other
  style prints the value itself, and never clamped: an overrun reads `120%` against a bar the
  element has drawn full, because the text is where a reader learns the bar ran out of room. A
  range with no width prints the framework's dash, not an infinity.

  **One accessible element.** The printed copy is `aria-hidden` and handed to the meter as its
  `aria-valuetext`, so a screen reader hears `62%` once rather than `0.62`. The same holds for a
  `HubCard` link whose stat is a meter, whose name is computed from its content. Measured in
  Chromium: with the copy left in the tree the link read its value twice. axe cannot see any
  of this, because its meter-name rule selects `[role="meter"]` and never reaches the native
  element, so the accessibility lane now asks Chromium for the name of every meter it paints.

  **Bands are opt-in.** With none declared the bar is one colour, `--color-fg-accent` on a
  `--color-bg-inset` track. Declare `low`, `high` or `optimum` and the fill takes success,
  warning or danger by region. The region is the HTML standard's algorithm written out, and it
  agrees with Chromium's own choice for every band shape the standard distinguishes. It is
  computed rather than read from the browser because, unbanded, the browser files every value
  under "optimum", and styling by its choice would paint a bare quota in the success tone. The
  colour reinforces the printed value and never replaces words, because the region is not in
  the accessibility tree.

  Four non-text pairings join `token-pairs.json`, the accent and the three band tones against
  the track, and the contrast gate holds each to 3:1 in every theme. The brand fill was the
  other candidate and measures 1.98 to 2.66 against that track in the three dark themes.
  `--color-bg-inset` gets its first reader and leaves the unread-token list. The component
  renders no words of its own, so no `TerpStrings` entry was needed.

- **`QuietActions` — a value with an action attached, where the action is quiet until someone
  reaches for it.** A revision card carries five copyable digests, so it carried five copy
  buttons: five controls competing with five twelve-character chips that are themselves the
  thing a reader came to look at, and below the viewport cutover each button took a line of
  its own. The same shape turns up wherever a list row owns an action — a remove, an open, a
  pin — and an app cannot express it itself, because module code may write neither CSS nor
  `style` (ADR 0059) and a theme file carries tokens rather than component rules.

  **The space is reserved, not collapsed.** The action fades rather than appearing, so nothing
  on the row moves when a pointer arrives: a value that reflows under the cursor is a value
  you cannot click, and a row of them makes a card twitch as the mouse crosses it.

  Three things make it safe rather than merely quiet, and each closes a way this pattern is
  usually got wrong:

  - **It only hides where hovering is possible at all.** On a touch screen there is no hover
    to reveal anything, so an unconditional rule leaves the action permanently invisible and
    permanently tappable — a control that is operable and unfindable, which is worse than a
    busy row. The resting state sits behind `@media (hover: hover)`, which is the first
    hover-capability query in this sheet; it is a correctness gate rather than a refinement,
    and both halves are pinned so neither can be dropped without the other being noticed.
  - **It reveals on focus as well as hover**, through `:focus-within` on the row. Opacity does
    not remove an element from the tab order — which is correct, the action must stay
    reachable — so without this a keyboard user would be sent to a control they cannot see.
  - **It is in the accessibility tree at every moment.** Opacity is not `visibility` and not
    `display`, so the action is announced, named and operable throughout; what changes is only
    whether a sighted pointer user has to look at it.

  The actions are a **slot**, the same one `Card` publishes, rather than a convention about
  which children count as actions: "every `Button` inside" would be a rule a reader has to
  know before they can predict what a row does, and it would capture a button that happened to
  be part of the value.

  No `prefers-reduced-motion` clause was needed — that block already sets `transition: none`
  on every `[data-terp]` element, and the slot is one.

- **`FieldRow` — several `Field`s side by side, with their labels, their controls and their
  messages each on a shared line.** A field is as tall as its label, its control *and*
  whatever it has to say, so in a flex row neither alignment is right:

  - `align="end"` lines up the bottoms, which is the **messages**. A field that grows a hint
    lifts its own control above its neighbours', and a bare action button beside it sinks to
    the depth of the longest error on the row. Measured at 44px on a three-field row the
    moment one hint appeared — and it was five rows across four screens in the reporting app,
    so this is not an authoring slip anyone was going to stop making.
  - `align="start"` lines up the tops, which fixes the fields and breaks the button: with no
    label of its own it rides up level with the labels instead of the controls.

  Neither is a bug in `Stack`. A flex row aligns one **edge** of a box, and the thing that has
  to line up here is a band in the middle of it — which needs the boxes to share tracks rather
  than edges. So the row owns three rows and each field becomes a subgrid of them: the same
  instrument `DetailListGroup` already uses to share one label column across several lists,
  for the same reason. The alternative is every box measuring itself.

  Anything that is **not** a field lands on the control line — a remove button, an add button,
  a unit select beside an amount. It is a placement rather than a wrapper, so the child stays
  whatever it was, with its own element and its own accessible name.

  Below the framework's viewport cutover the row becomes one column at full width. Three
  controls and an action do not fit a phone at any gap, and that is also the width at which
  the alignment problem stops existing, so nothing is lost by dropping the shared tracks
  with it.

  Two mechanics are worth knowing because both were measured rather than reasoned:
  `display: contents` on the `<label>` is what lifts the label text and the control out of it
  so they can sit on separate lines — it changes the box tree, not the DOM, so the label still
  names the control — and the **row gap lives on the row, never on a field**. A subgrid takes
  its parent's gutters unless it declares its own, so a field that declared one spaced its own
  three lines while the row's other tracks kept the parent's, and a bare button then sat 2px
  above every control. That reads as a button which is *almost* aligned, which is harder to
  see than one that obviously is not.

### Changed

- **An in-flow block is an object again: a fill, on a canvas tinted away from it.** The
  surface model went frame-only last release — border and radius with the canvas showing
  through — and the reasoning was right about the defect and wrong about the fix. Cards were
  painting `--color-neutral-0`, the far end of the primitive ramp, so an app that themed its
  canvas got cards that did not follow. Naming the **semantic** `--color-bg-surface` answers
  that (a theme moves both ends together, which is what the `bg` family is for) while
  `variant="plain"` already answered the other half, a card dropped on something that is
  already a surface.

  What frame-only cost is the thing a screen is judged on. With canvas and surface a rounding
  error apart there is no object anywhere on the page: measured on the light theme, a table, a
  hub card and the page behind them all rendered `#f8fafc` inside an `#e2e8f0` hairline, which
  reads as a wireframe of an app rather than an app. Tinting the canvas alone does not fix it
  either — that just moves every object onto grey, and a data table with a grey ground reads
  as disabled. Both halves are one decision, so they move together: the canvas is `#eef1f6`
  and `card`, `hubcard-body`, `profile-card`, `resource-list-row`, `empty-state`,
  `dataview-card` and the full DataView's frame are surfaces on it.

- **The page's own name is the largest type on the page.** `page-title` renders at
  `--font-size-xl` where the band change had left it at `sm` — the same size as a table header,
  smaller than the button beside it, and exactly the size of the card titles of the sections
  under it, so on a hub every `HubCard` outranked the page it was on. The scale is 24 / 18 / 16
  / 14 again: page title, card title, body, description. The one-row band still holds its floor
  (`--shell-header-height`, now `3.5rem`) because the title takes the tight line-height step:
  measured, a hub's band and the app header above it are both 56.0px.

- **The active nav item wears the brand on its edge instead of behind its label.** It was a
  `--color-brand-primary-soft` fill under `--color-fg-accent` ink; in the three dark themes
  that soft is a real navy against a near-black sidebar, so the one selected item outweighed
  the page beside it. The fill is neutral now, the label is `--color-sidebar-fg`, and the brand
  survives as a 2px rail on the leading edge — an inset shadow, so nothing reflows on selection
  and the marker survives the collapsed icon rail, where the label is visually hidden.

- **A DataView's header row is a recess rather than a first row that happens to be shouting.**
  It takes the canvas step, inverting with the theme, and its two end cells round to the
  frame's radius so the fill does not square off corners the border curves. Its ink moved one
  step with it, to `--color-fg-muted` — a wash that dims its own label is not free, and at
  `--color-fg-subtle` the header measured 4.20:1 against it.

- **`--color-fg-subtle` is `#56647a` in the light theme.** At `#64748b` it cleared AA on a
  white surface by six hundredths (4.76:1) and failed against the tinted canvas at 4.20 — so
  every consumer that sits on the page rather than in a card went under: a DataView's result
  count, a section's lead line. It is 5.30 on the canvas and 6.00 on a surface now.

- **A `Field`'s hint and error render inside one `field-messages` box.** Two loose spans would
  take two of a `FieldRow`'s three lines, so a field carrying both would push its own messages
  line down and every other field's control with it. In one envelope they occupy the third
  line together and stack inside it, which is the arrangement they already had — a field
  outside a row is unchanged to the pixel.

  **The box is emitted only when there is something to say.** Emitted unconditionally it would
  add a grid row and a gap to every field carrying neither a hint nor an error, which is most
  of them, and the change would have arrived as a few pixels of drift on screens nobody
  touched. With the guard, such a field renders exactly the DOM it rendered before. The
  `aria-describedby` composition, the `aria-invalid` and the error's `role="alert"` all move
  unchanged, and `Field.test.tsx` asserts each of them across the move.

- **A UiText descriptor built from a function's parameters is refused (ADR 0157).**
  `terp/locale-catalogs-complete` inventories descriptors where they are written, and a
  helper such as `const msg = (id, message) => ({ id, message })` hid every call through
  it: the copy sat in a call's arguments, which the rule never read, so a target locale could
  miss the entry and the gate stayed green. The rule had allowed exactly this shape on
  purpose, as a possible business record. It now refuses an object whose `id` and `message`
  are both parameters of the enclosing function, and the message names both ways out: write
  the descriptor where the text is used, or build a record from the record
  (`record.id`, `record.text`), which stays allowed. So do a key into data
  (`ids.map((id) => ({ id, message: labels[id] }))`) and a helper that takes one
  descriptor object, whose call site is still inventoried. An app with a positional factory
  fails lint on upgrade.

- **App code no longer writes react-core's `data-terp` markers (ADR 0160).** Two controls trust
  them: the stylesheet selects on them (`[data-terp="card"]`), and the runtime layout contract
  identifies a slot's children by them. So `<div data-terp="card">` was styled as a Card without
  being one, a way around the `style` / `className` refusal that no attribute refusal saw, and it
  passed the runtime slot check as a Card. Nothing refused it. `terp/no-framework-markers` now
  does, across all of app `src/**`: `data-terp` and every `data-terp-*` name as a JSX attribute,
  as the key of a props object (an inline spread, a hoisted object, a `createElement` bag), as a
  literal name passed to `setAttribute`, `setAttributeNS` or `toggleAttribute`, and as a
  `dataset.terp…` assignment. Other data attributes (`data-testid`) and reading a marker stay
  allowed. The message names the fix: compose the component, and test a framework screen the app
  has replaced, such as its own sign-in, by the roles and accessible names it renders rather than
  by the markers the framework's screen carries. An app that writes a marker fails lint on
  upgrade; the governed opt-out is `// terp-allow-no-framework-markers: <reason>`.

- **`@terpjs/conformance` finds the sign-in screen and the shell by marker, in any language.**
  `login()` waited for a heading named "Sign in", filled fields labelled "Email" and "Password"
  and clicked a "Sign in" button, and `logout()` clicked a menu item named "Sign out". Those are
  English sentences, and the project template starts an app in Dutch, so a freshly generated
  app failed its own conformance suite on the login screen before it had any code of its own.
  Every element the helpers touch is now located by a `data-terp` marker from react-core's
  pinned inventory, as the account menu's trigger already was (ADR 0154).

  Four markers are new: `login-email`, `login-password` and `login-submit` around the sign-in
  form's controls, and `user-menu-sign-out` around the sign-out item. They are wrappers rather
  than attributes on the controls, because each control's own marker is its styling and an
  element carries one; they are `display: contents`, so they generate no box, and measured in
  Chromium every box on the login card and in the account menu is where it was.

  **The accessibility guarantee stays, without the language.** A name-based locator failed on
  an unlabelled field for free, and a marker alone would not. So each element a helper touches
  is asserted visible, exposing its role, and carrying a non-empty accessible name — an empty
  label now fails `login()` with `Received string: ""`, in any locale.

  `loginHeading(page)` and `primaryNavigation(page)` are new exports, so an app's own specs can
  assert the signed-out and signed-in states without restating a marker, and
  `submitLogin(page, credentials)` fills and submits the form without judging the outcome, for a
  spec about a sign-in that must be refused. The template's `auth.spec.ts` uses them.

  **For an app that already has specs of its own, nothing needs to change.** A spec that finds
  its own screens by their English names on an English interface keeps passing, and `login()`
  and `logout()` now also work on an interface in any other language. The one case that
  changes is an app that replaces the built-in sign-in screen (`renderTerpApp({ login })`).
  That screen is the app's own, and so are its sign-in steps: its specs sign in and out by the
  screen's own accessible names instead of calling `login()` and `logout()`, which drive the
  framework's screen only and, when it is not there, now fail saying so and naming the ways
  forward. The app does not copy the framework's markers onto its screen to be found: a
  `data-terp` marker is react-core's identity for a component, which the stylesheet and the
  layout contract key on, and app code does not write one (ADR 0160). Before, such an app could
  call `login()` only if its screen rendered the framework's English names.

### Fixed

- **An aligned `DetailList` puts a label and its value on one baseline.** `layout="aligned"`
  makes each row a `display: contents` box so the `<dt>` and the `<dd>` become grid items of
  the list itself — which is what shares the label column across rows, and also what leaves
  the two boxes under grid's default `stretch`. Both then start at the row's top and each
  text sits at the top of its own line box; the boxes are not the same height, because the
  term is a type step smaller than the value. So the label rode above the value it labels,
  measured at 4px on every row of a two-column card and unchanged by anything the caller
  could pass. The shared label column was the one axis the layout aligned, and the pair's
  own reading line was the one it did not.

  The list now declares `align-items: baseline`, in both of the shapes whose rows are grid
  items: the closed column counts in the wide-viewport block, and `columns="auto"`, which is
  a contents box at every width and would otherwise have been the single configuration where
  the label still rode high. Baseline rather than centre, and the difference appears on a
  value that wraps: a centred label drifts to the middle of a block it is not describing,
  while a baseline holds it on the line the value starts on. `inline` and `stacked` are
  untouched — neither makes a pair into grid items, so neither had the defect.

- **An aligned or stacked value no longer renders a step larger than the record beside it.**
  Muting the term moved one half of the pair to `--font-size-xs` and left the other at the
  inherited `--font-size-base`: 12px against 16px, two steps apart, far enough that a card of
  labelled values reads as two kinds of text rather than as a label and the thing it labels.
  Reported from the other end, as the value being too big for its label.

  The value takes `--font-size-sm`, which is not a fresh judgement about this component but
  the step every other dense record surface in the sheet already renders — a `DataView`
  header cell is `xs` and its body cell is `sm`, which is this same pair in a table, and
  `card-description`, `input` and `field-label-text` are all `sm`. An aligned detail list
  beside a table on one page was the outlier. `styles.test.ts` now asserts the two steps
  *against DataView's own*, so the two surfaces cannot drift apart silently.

  The rule sets the `<dd>`, so a value that declares its own size keeps it: a `<Text>` inside
  a value still renders at the step that `Text` asked for. A caller who wants the pair's step
  passes `size="sm"` or hands the value as a string.

- **A JSON body that spells `NaN` or `Infinity` is a 422, not a 500 — and is no longer
  accepted anywhere (ADR 0152).** JSON has no non-finite numbers, but Python's decoder
  accepts `NaN`, `Infinity` and `-Infinity`, and nothing above it refused them. Sent to a
  constrained field, `NaN` was refused and answered with a 500, because the validation error
  quotes the value back and it cannot be encoded. Sent to a plain `float` field, `Infinity`
  was accepted. Inside a `dict[str, Any]` field it reached the service untouched. A value
  that gets in also defeats the service's own checks: `NaN` compares false against
  everything, so "refuse when larger than the limit" lets it through.

  `create_app` now installs `NonFiniteJsonMiddleware` as the innermost security layer. Every
  body declared as JSON is parsed strictly, and one that uses any of the three constants is
  answered with a typed 422, `non_finite_number`, whose detail names the constant and the
  fix. It holds for every route and field type with nothing to declare. Malformed JSON keeps
  FastAPI's own `json_invalid` answer, and a body not declared as JSON is not read. A client
  that was sending these values was relying on a non-standard extension; the typed frontend
  client never could, since `JSON.stringify` writes them as `null`.

  Not covered: a `float` query or path parameter still accepts the strings `inf` and `nan`.
  Those errors encode fine, so no 500 occurs there, but the value is accepted. ADR 0152
  records why this change does not close it.

- **A migration history that cannot be read is refused, not reported as empty.** On
  Windows a path past 260 characters cannot be read unless long paths are enabled, and a
  capability installed in a deeply nested virtualenv hit exactly that. The `versions/`
  directory listed its revisions, then each file failed to stat and so was not counted.
  The history read as empty, `terp migrate upgrade` skipped it and printed `upgraded: []`,
  and the first query failed on a table that was never created. A listed revision that
  cannot be read now stops discovery. The message names the history, the file and, past the
  limit, its length, with the two fixes: a shorter path, or long paths enabled. `terp
  migrate` prints it as its answer and exits 2, instead of burying it under a traceback.

- **`terp inspect capabilities` names the command that lists what an installed capability
  holds.** The registry is built from packages, so it could say an app *has* identity and
  nothing about what the app had done with it. The identity line read "Persisted user store
  backing authentication", which led a reader to conclude an app had no machine credentials
  and pick the wrong way forward. The service accounts the app had issued were one command
  away, and nothing on the screen named that command.

  A capability can now declare an `inventory` command. For installed capabilities the text
  report prints it as `what this app has: uv run terp service-account list` (identity),
  `terp leases list` (leases) or `terp grant list <subject>` (access), and the JSON manifest
  carries it as `inventory`. The identity summary now names service accounts, and the entry
  points to `terp guide package-boundaries`, where their lifecycle is written down. A test
  parses every inventory command with the real CLI parser, so a renamed command cannot leave
  a dead instruction behind.

- **`terp` no longer dies on a Windows pipe because of a character cp1252 lacks.** On
  Windows a pipe or a file takes the ANSI code page, and a pipe is exactly how an agent, an
  editor task or a workbench reads the CLI. cp1252 has no `→`, so the line `terp dev`
  prints before starting the servers ended the command with `UnicodeEncodeError` before
  anything booted, and text the CLI does not author — a module's label, a finding quoting
  a source line — could do the same to any command. The entry point now switches standard
  output and error to UTF-8 wherever they are not already. A console and every Linux or
  macOS terminal are untouched. An undecodable file name prints as an escape instead of
  ending the command.

- **`terp dev` restarts the backend on Windows, however it was started (ADR 0156).** It ran
  uvicorn with `--reload`, whose reloader restarts its worker on Windows by sending a console
  Ctrl+C and then waiting, without a time limit, for the worker to exit. Started from
  anything that is not an interactive console (an agent's shell tool, an editor task, a
  workbench), that signal never stopped the worker. The reloader logged "Reloading..." and
  nothing after it, and the old code went on answering, edit after edit. `terp dev` now runs
  plain uvicorn and restarts it itself.
  - **What restarts it:** a change to a Python source of the app package or of any
    `[tool.terp.arch] app_packages` package — the same declaration the gate scans, and never
    `node_modules` or the virtualenv.
  - **How it stops:** on Windows, the process tree is ended with `taskkill /T`, which needs no
    console. The same stop fixes the frontend: `npm` runs through `cmd.exe` there, so a plain
    terminate used to leave Vite holding the web port.
  - **A backend that fails to import** after a half-written save waits for the next save
    instead of ending the session.
  - **Ctrl+C** stops everything cleanly.
  - **`terp dev`'s own lines** are flushed as they are written, instead of sitting in a
    pipe's buffer until the process ends.

- **`terp dev` answers on the checkout's own ports, the ones a workbench and compose use (ADR
  0134).** It bound a fixed 22100/21100. On a machine where another application held either
  port, it collided with that application. The same checkout also answered on one pair when a
  workbench started it and on another when an editor task ran `terp dev`, so a browser tab, the
  conformance suite or an agent pointed at the first pair talked to nothing.
  - **Which ports:** `terp dev` now takes the pair `terp ports` settles for the checkout. It
    adopts what a workbench or a person published in `.env`, otherwise reuses the checkout's
    claim, otherwise claims and publishes a free pair. `--port` and `--web-port` still win.
  - **When nothing can be claimed,** the fixed pair is used and the reason is printed.
  - **A port already held** when the start begins is refused before anything runs, naming
    `terp ports assign --reassign` and the flags.
  - **Vite runs with `--strictPort`,** so the frontend refuses a taken port instead of quietly
    moving to the next one.

- **A new project passes its own dependency check, and keeps passing as it grows.** A
  generated project declares `[tool.deptry]`, so `terp verify --profile full` runs deptry over
  it as a blocking check, and the code the platform writes into the project imports
  distributions the project does not declare. The template's own `app/seed.py` imports
  `sqlmodel` (and `app/auth.py` does too with SSO on); every module `terp new module`
  scaffolds imports `fastapi` and `sqlmodel`; every revision `terp migrate make` writes
  imports `alembic`, `sqlalchemy` and `sqlmodel`. All four arrive through `terp-core` and
  `terp-migrations`, and the template exempted only `terp` and `pydantic`, so deptry reported
  each one as a transitive dependency (DEP003). Measured on a fresh render: the merge bar was
  red before a single module existed, over `app/seed.py`, and red again over the module and
  its revision once one was scaffolded and migrated. The template-acceptance job never ran
  deptry, which is how it shipped.

  The four join `pydantic` in the template's DEP003 exemptions rather than being declared.
  They are the stack the platform is built on, and their versions are constrained through
  the terp-* release that brings them in, so declaring them directly would add a second
  constraint free to drift from it — the reasoning that already exempted `pydantic`. The
  exemption covers DEP003 alone: if the platform stopped installing one of them, an import
  of it would be DEP001 and still fail. Exempting names, rather than excluding the
  migrations directory, keeps deptry reading every revision, so an import added to one by
  hand that nothing declares is still reported.

  A new architecture suite reads what each writer produces — the template's Python sources,
  a module scaffolded under every profile, and a real autogenerated revision — and holds
  every import against the template's dependencies and deptry table, so an import added to
  any of them without a matching exemption fails the framework's own gate. The
  template-acceptance job now runs `uv run deptry .` over the grown hub project, and
  `terp guide dependency-hygiene` teaches the same table, checked against the template.

- **`columns="auto"` is no longer reported as untranslated copy.** DataView's own string
  keys (`columns`, `loading`, `pageOf` and the rest) were in `terp/no-untranslated-ui`'s list
  of JSX text attributes, so `<Grid columns="auto">`, `<DetailList columns="auto">` and
  `<img loading="lazy">` all read as copy, and an app could get past them only with an escape
  marker. Those names are text only as keys of a DataView `strings` object, which the rule
  still checks, so they leave the attribute list. `searchPlaceholder` and `actions`, which are
  real text props elsewhere, stay.

- **A generated app can unit-test a `ConfirmDialog`.** jsdom implements `<dialog>` but not
  `showModal()` or `close()`, and `ConfirmDialog` — the one dialog an app may render, since the
  boundary refuses a raw `<dialog>` — calls both. react-core polyfilled them in its own test
  setup and the setup file the template ships did not, so the first app test that opened a
  confirmation threw `showModal is not a function` from inside react-core.

  The polyfill now ships once, from the package: `installDialogPolyfill()` at a new
  `@terpjs/react-core/testing` subpath, which react-core's own setup and the template's
  `frontend/vitest.setup.ts` both call (ADR 0155). A subpath rather than the root, so a test
  helper cannot reach production code by extending an existing import and does not join the
  component catalog. The boundary's deep-import rule refuses package internals, not a declared
  export, and needed no change. The module imports nothing from the package, and
  `markers.test.ts` now holds every code entry but the root to that: the stylesheet reaches the
  page as a side effect of the component modules, so a second entry that reached one could
  render it unstyled. An app rendered earlier receives the call with `copier update`; one whose
  setup file has diverged adds the two lines react-core's README shows.

  It also does more than the copy it replaces, which only toggled `open`. Escape now fires a
  cancelable `cancel` at the topmost open modal and closes it unless that event is cancelled —
  the event `ConfirmDialog` handles Escape through — so an app test that presses Escape sees
  the dialog close, and a test of a pending dialog sees it stay. An Escape that a control
  inside the dialog already took (a `Combobox` closing its option list) is left alone, and a
  modal removed from the document is skipped, each as measured in Chromium. Focus movement and
  the inert page behind a modal are not reproduced, and the function says so: those stay with
  the Playwright suite.

  `template-acceptance` drops a probe into every rendered variant that confirms, cancels and
  escapes a `ConfirmDialog` flow, and runs the app's own `npm test` against the packed
  tarballs — until now no step in this repository ran a generated app's frontend unit tests.

- **A freshly generated app's CI is green before its first test exists.** The template
  declares `vitest run` as the frontend `test` script and ships no test file of its own; the
  first one arrives with the first `terp new module`. vitest answers an empty suite with
  exit code 1, and `terp verify --profile full` passed that straight through. So a new
  project's own CI failed at `frontend-tests` before anyone wrote a line, under a README
  that calls a fresh checkout gate-green, and next to a docstring that already called the
  state "mid-adoption, not broken". The check now reports it as a note naming
  `terp new module`, with vitest's own words kept so a mistyped test glob stays visible.
  A failing suite is still red.

- **A freshly generated app's conformance job can pass.** The template's CI job brings up the
  Docker workbench and runs the app's Playwright suite, and on a fresh app it could not have
  passed, for three reasons that were each enough. It never assigned the workbench's host ports,
  which the compose file requires (ADR 0134), so `docker compose up` stopped at `required
  variable WEB_PORT is missing a value`. The suite's config fell back to `localhost:5173`, the
  container's port rather than the host's, and nothing set the real address — so a running
  stack was never the one it drove, and on a developer's machine it drove whatever else happened
  to listen there. And its helpers looked for English names on a Dutch interface (see Changed).

  The job now runs `terp ports assign` before it starts the workbench, and when it fails it
  prints the containers' logs before it removes them, because `--wait` reports only that a
  container is unhealthy, never why. `terp verify --only conformance` hands the suite its
  address, read the way compose reads the port it publishes: `TERP_E2E_BASE_URL` if set,
  otherwise the app's web-port variable from the environment, then from `.env`. With no answer
  it refuses before the suite starts and names both fixes, rather than falling back to a port
  that may be another checkout's. The template's `conformance/playwright.config.ts` has no
  default address any more: run by hand, it asks for `TERP_E2E_BASE_URL` or for the suite to be
  run through `terp verify`.

  Nothing here could have seen it: `template-acceptance` never started the generated stack, and
  the framework's own conformance lane runs the example app, whose ports have defaults and whose
  interface is English. `template-acceptance` now proves that every variant's compose file
  refuses an unassigned checkout and resolves once ports are assigned, and on one variant runs
  the generated app's conformance job end to end, Docker workbench included. It runs the job
  from the rendered workflow, through `tools/run_workflow_job.py`, rather than a copy of its
  steps, so the job it proves is the job the app ships, and the runner refuses the workflow
  forms it does not implement rather than skipping them. The packages under test are staged in `.terp-dist/`,
  where the template's Dockerfiles already look for pre-release builds. The template's CI
  workflow and suite config also joined the files that may not dial a port outside the Terp
  range, which would have caught the stale one.

### Upgrade notes

- The dependency-check fix is in the template, so a newly generated project has it. An
  existing project keeps the `pyproject.toml` it was generated with: add `"fastapi",
  "sqlmodel", "sqlalchemy", "alembic"` to the `DEP003` list under
  `[tool.deptry.per_rule_ignores]`. A project that declared one of the four directly to
  quiet the check can drop that line again; the exemption is the shape the template ships.

- **A DataView speaks the app's language, and so does the document.** DataView's strings were
  a table of their own — English defaults that only a per-instance `strings` prop could change
  — so a locale catalog had no typed place to translate them, and the check that refuses a
  half-translated shell walked a table they were not in. Under `LOCALE_NL` every DataView said
  "Search…", "Rows per page" and "1–20 of 45 results", the framework's own users, groups and
  audit screens included, while the catalog was reported complete. They are now `TerpStrings`
  keys under a `dataView` prefix (`dataViewSearchPlaceholder`, `dataViewResultsRange`, …),
  `LOCALE_NL` translates them, and the `strings` prop still wins over the locale for the keys
  it names. The prefix is kept even where a key looks like one the table already had:
  `dataViewLoading` is "Loading…" where `loading` is "Loading...", and a translation may differ
  too.

  A DataView part rendered outside a `DataView` — a `DataViewPagination` under a hand-built
  table — was further behind still. With no provider above it, it read the context's default,
  which was the English set and a resolver that ignored the locale. The context now carries
  only an instance's overrides, so every part reads the active locale wherever it sits.

  `LocaleProvider` now also keeps `<html lang>` on the active locale, from mount and across
  every switch. Nothing set it before, and the template's `index.html` declared `en` while its
  `i18n.json` opens in `nl`, so a generated app presented a Dutch interface that a screen
  reader was told was English, and pronounced it as English throughout (WCAG 3.1.1). The
  template's document now declares `nl`, the example's keeps `en`, and
  `tests/architecture/test_template.py` holds each to the first locale its `i18n.json`
  declares. The write is an effect, so server rendering, which has no `document`, never
  reaches it.

  The source scan that guards against untranslatable literals now reads a table entry
  (`key: "Literal"`) as well as a default (`key = "Literal"`) for a key its file declares as
  `UiText`. That is the shape the DataView defaults had, and the reason the scan passed over
  them. ADR 0153.

- **The platform's own error codes, the audit screen's request label and the admin sidebar
  entry follow the locale too.** Looking for the same shape turned up three more. The wording
  for `permission_denied`, `stale_data` and the rest of the core `AppError` codes was
  `DEFAULT_ERROR_MESSAGES`, an English map that seeded its context, and a plain string
  resolves as-is, so a Dutch app told its users "You do not have permission to do this." It is
  `errorCode*` keys of `TerpStrings` now (`errorCodeStaleData`), translated by `LOCALE_NL`; an
  app's own `errorMessages` map still wins for any code it names, so an app that mapped a
  platform code only to see it in its own language can drop that entry. The audit screen's
  expanded row labelled the request id with a literal written into the screen, and reads
  `requestLabel` now.

  The admin area's sidebar entry still said "Admin" under `LOCALE_NL`, and a key was not the
  missing piece: `TerpStrings` already had `admin: "Beheer"`. The label was a literal in the
  packaged module's manifest, and a manifest's only text type was `UiText`, whose descriptor
  `message` is the app's source-locale text — framework English, in an app whose source locale
  is Dutch. `@terpjs/contract` now has `FrameworkText`, `{ framework: key }`, which
  `NavItem.label` accepts beside `UiText`: a key of the stack's framework-string table and no
  text, typed through `TerpFrameworkStrings`, which react-core merges `TerpStrings` into, so a
  misspelt key is a typecheck error at the manifest. `useUiText` reads it from the active table
  without handing it to the app's resolver, and throws on a key the table does not have. The
  packaged entry is `{ framework: "admin" }`, and reads "Beheer" under `LOCALE_NL` whatever the
  app's source locale is. Code of an app's own that narrows `NavItem.label` by hand stops
  typechecking; a label resolved through `useUiText()`, as the shell resolves it, needs no
  change. ADR 0153.

- **A non-English catalog of an app's own must now translate the new framework keys:**
  `dataView*`, `errorCode*` and `requestLabel`. `defineAppLocales` and `LocaleProvider` refuse
  a declared non-English locale whose framework strings leave a key out, and name the missing
  ones (ADR 0105), so a catalog that was complete against the previous table is refused on
  this release. That is intended: the alternative is every DataView and every platform error
  in the app back in English under a locale that claims to be complete. An app on the
  built-in `LOCALE_NL` needs no change. The English to translate from is the same keys of
  `DEFAULT_STRINGS`.

- **`DEFAULT_DATA_VIEW_STRINGS` and `DEFAULT_ERROR_MESSAGES` are removed.** Nothing in the
  tree read either except to seed its own context, and a public English-only default set is
  the defect waiting to be reused: anything built on it as a fallback renders English in every
  locale. Read `DEFAULT_STRINGS` for the English; pass the keys one view should say
  differently through that DataView's `strings` prop, and the codes an app words differently
  through `renderTerpApp`'s `errorMessages`.

- An existing project keeps the `index.html` it was generated with. Set its `<html lang>` to
  the first locale in `frontend/i18n.json`: the provider corrects the attribute at mount either
  way, but the static value is what a reader meets before the bundle runs.

- **Every screen looks different, and no app has to do anything to get it.** The surface model
  and the light theme's canvas both moved (see *Changed*), so an app that writes no CSS of its
  own — which is every app, since module code may write neither `style` nor `className` — picks
  the whole thing up on upgrade. There is no flag and no opt-out, deliberately: two defaults
  would mean two sets of baselines and two answers to "what does a Terp app look like".

  The one thing to check is a **`theme.css` that redefined `--color-bg-canvas` or
  `--color-neutral-50` to sit close to `--color-bg-surface`.** That was reasonable while blocks
  painted no fill and is now the one way to land back in the flat state: the objects will paint,
  and they will paint the same colour as the page. Move the two apart, or drop the override and
  take the framework's.

  An app that themed `--color-brand-primary-soft` for its sidebar should know that the active
  nav item no longer reads it — the fill is `--color-sidebar-accent` and the brand is the rail
  — so that override now only reaches the other consumers of the wash.

- **171 win32 and 185 linux workbench baselines were re-recorded**, in the browser build
  `.github/workflows/frontend.yml` pins. An app carrying its own visual baselines against
  react-core components will need the same.

- **An app with its own sign-in screen signs in from its own specs, and the template's
  conformance suite takes its address from the gate.** An app that supplies its own sign-in
  screen (`renderTerpApp({ login })`) owns that screen and writes its own sign-in steps: its
  specs sign in and out by the screen's own accessible names instead of calling `login()` and
  `logout()`, which drive the framework's screen and now fail naming both ways forward when it
  is not there (see *Changed*). Rendering the framework's `data-terp` markers on the app's
  screen is not one of them: app code does not write react-core's markers (ADR 0160). And
  `conformance/playwright.config.ts` has no default address any more: `copier update` brings
  the new config together with the CI steps that assign the workbench's ports and print its
  logs on a failure, and a suite run by hand goes through `uv run terp verify --profile release
  --only conformance` or sets `TERP_E2E_BASE_URL`.

## 0.27.0 — 2026-09-24

### Security

- **`no_raw_outbound_http` refuses `smtplib`.** The rule refused every route to the
  network an HTTP call takes and let the standard library's mail client through, so the
  first thing an agent writes when asked to send a mail passed the gate with every
  decision the rule exists to take away from a call site still at the call site:
  `smtplib` is unencrypted until `starttls()` is called, its default context verifies
  neither the certificate nor the name even then, `login()` sends the password in the
  clear to any server that advertises AUTH, and there is no timeout. The refusal carries
  its own remedy — the mail capability below — rather than the HTTP one, since
  `EgressClient` cannot speak SMTP. It was not added before because a refusal with no
  compliant path is a hole code goes around (ADR 0096); the path exists now (ADR 0150).

### Added

- **A second factor the platform owns (ADR 0151).** Authentication was password-only,
  with OIDC as the single way to delegate a second factor to somebody else's identity
  provider — so an application whose most dangerous surface is reached by an ordinary
  administrator password had nothing to offer unless its customer already ran an IdP.

  `terp-cap-mfa` ships TOTP enrolment, verification and single-use recovery codes.
  **RFC 6238 on the standard library**, because the specification publishes test vectors:
  correctness is checkable rather than asserted, which is what made hand-rolling twenty
  lines defensible instead of taking a dependency every consumer inherits. The shared
  secret is **sealed at rest** under an MFA-specific HKDF label — it *is* the factor and
  is never rotated by its owner, so a plaintext leak hands over every enrolled account
  silently — and unlike the webhook secret there is no legacy-plaintext tolerance,
  because no row here predates the control.

  **A code is spent once.** RFC 6238 puts that duty on the verifier, and it has to:
  a code is valid for its whole window, so "it verified" stays true for the same six
  digits for ninety seconds. The enrolment carries the step a verification last spent
  and refuses anything at or below it — *at or below*, because the drift window reaches
  one step back and refusing only the identical step would leave the previous code live.
  Confirming spends its step too, so the code that proved the secret arrived cannot be
  handed straight back as the first login factor.

  **Enrolment is two steps**: a secret is issued and gates nothing until a code generated
  from it comes back. A mis-scanned QR code treated as live is a lockout at the next
  login, which is the failure that makes an organisation turn the feature off. Recovery
  codes ship with the enrolment for the same reason, and there is deliberately **no
  administrative disable route** — an operator who can turn off somebody else's factor is
  the weakest link in the control.

  Login consults it through a new `second_factor` seam, and the access token now carries
  an RFC 8176 **`amr`** claim recording how the session was authenticated (`("pwd",)`, or
  `("pwd", "otp")`). The claim is omitted when empty rather than defaulted: a token minted
  without being told says nothing, and reading that silence as "password" would invent a
  fact the signature does not carry.

  **The code rides on the login body**, and `POST /login` answers a typed `mfa_required`
  401 so a client knows to prompt. The two-round-trip alternative was considered and not
  taken: a challenge credential is a second bearer token to mint, expire, revoke and leak,
  whose only job is to remember a password check from four seconds ago. The cost is
  stated rather than hidden — an attacker already holding a valid password learns from
  that refusal that the account has a factor.

  **An adopting application names itself** with one composition-root line,
  `configure_mfa_issuer("Acme")` — the issuer is the label an authenticator app prints
  beside the digits, and the only thing telling one unlabelled six-digit row from another
  on a phone that holds five. It is configuration and never client data: a caller who
  could set it could make their enrolment appear under the name of a system the victim
  trusts. An application that never calls it gets the framework's own name, not a blank.

  **Nothing changes for an application that does not wire the seam.** `LoginRequest`
  gains an optional `mfa_code` (additive), and two tables arrive with a migration.
  WebAuthn and step-up re-authentication are not here; `amr` is the half of step-up that
  had to exist first.

- **Sending e-mail: `terp-cap-mail` (ADR 0150).** A library capability: the application
  declares one relay in its composition root —
  `configure_mail(mail_settings_from_environment(os.environ))`, read from the fixed
  `MAIL_FROM` / `SMTP_HOST` / `SMTP_PORT` / `SMTP_SECURITY` / `SMTP_USERNAME` /
  `SMTP_PASSWORD` — registers `MAIL_SEND` in its job catalog, and a feature calls
  `send_mail(session, MailMessage(to=[...], subject=..., text=...))`.

  The relay is encrypted by default (STARTTLS, or TLS from the first byte), a relay that
  does not offer STARTTLS is refused rather than spoken to in the clear, the certificate
  and the name are always verified, and credentials are refused over an unencrypted
  connection in every environment. An unencrypted relay — the mail catcher of a
  development stack — and a production process with no relay at all both refuse a
  production boot; outside production, no relay means each message is logged (subject and
  recipient count only) instead of delivered.

  `send_mail` sends nothing itself. It enqueues the job on the caller's session, so called
  from a service's `_after_write` with the durable outbox wired, the mail commits or rolls
  back with the write it is about and `terp jobs worker` delivers it, retrying with backoff
  until it dead-letters. The `Message-ID` is fixed when the send is asked for, so a retry
  is the same message. Every message is from `MAIL_FROM` (a `Reply-To` is the per-message
  choice), is plain text, carries one-line headers and at most `MAX_RECIPIENTS`
  recipients, and says `Auto-Submitted: auto-generated`. `CapturingMailTransport` keeps
  messages instead of sending them, for an application's own tests. Recipe:
  `terp guide mail`.

### Fixed

- **The page band no longer sends a page's actions to a second line while the first one is
  empty.** A page carrying badges or a lead line moved its action cluster onto the meta row
  at every width, on the reasoning that the row was already being spent and that the trail
  would collect the whole first row in exchange. It never collected: the rule handing the
  trail that row was a child selector against `page-heading`, which is `display: contents`,
  so it matched nothing and the trail truncated exactly as early as before. Measured on a
  1280px viewport, an ordinary detail page — two crumbs, one badge, one button — put the
  button on line two with 1028px of free room beside the trail, and did the same at 1440.

  The cluster now keeps its place beside the trail at every width above the first cutover,
  with the meta group on the row beneath it, so where a page's actions live no longer
  depends on whether it happens to carry a badge. Below the cutover the band becomes a
  single column and the cluster takes a row of its own, because that is the width at which
  it genuinely cannot share a line with the title.

- **The band no longer sits its content on its own border.** `grid-auto-rows: 1fr` sized
  both lines to the taller one, so the taller line's item filled its track exactly; with the
  chrome row spending no block padding — it cannot, and still match the app header's height —
  the second row landed flush against the band's bottom edge. Measured 9px above the content
  and 0px below it on every two-row page. Rows are now sized to their content, and the block
  padding a one-row band cannot afford is spent on the bands that are already more than one
  row: 4px and 4px. A one-row band is unchanged, to the pixel, including one carrying the
  largest control this package ships.

- **A deep trail degrades by dropping ancestors, not by dissolving.** Every crumb carries
  `min-width: 0` and an ellipsis while the separators are `flex: 0 0 auto`, so a trail with
  no room left kept its chevrons and lost its labels. Measured at 360px on a six-crumb page:
  six labels under 8px, no page title on screen at all, and the action cluster overlapping
  the badges by 24px. Below the first cutover the trail now keeps the leaf and one ancestor,
  marks the elision, and drops the rest — which takes their separators with them.

- **Toasts render in the platform's own typeface.** This package declares the font family
  per root — on the app shell and on the login view — and never on `body`, so a box outside
  both inherits the user agent's default. The toast viewport is exactly that box: its
  provider wraps the router rather than living inside a page, and a context provider emits no
  DOM, so the viewport is a sibling of the shell and not a descendant. Every confirmation and
  every error the platform raised was set in a serif. The portalled popover panel already
  carried the declaration for the same reason; the toast was the one surface that escaped the
  shell without it.

- **`terp guide no_raw_outbound_http` no longer says there is no outbound HTTP
  capability.** The remedy was written before `terp-cap-egress` existed and kept telling
  an agent that a live fetch had no sanctioned implementation; it now sends each outbound
  shape to the capability that exists for it — egress for a host you can name, webhooks
  for subscriber deliveries, mail for e-mail — and names the one shape that still has no
  compliant path: a fetch from an arbitrary, user-supplied host.

- **Container logs no longer grow without a bound, and the database is no longer polled
  every five seconds.** Docker's default logging driver is not the same everywhere, and
  where it is `db` — one SQLite database per container — nothing in the default
  configuration caps it. Appending a line to a database that has grown to tens of
  megabytes scatters small synchronous writes across the whole file, which is enough to
  saturate a spindle on its own. The symptom is a host that gets slower the longer it has
  been up, with no single service to blame.

  Every service in the shipped compose files now logs through one anchor: `json-file`,
  10 MB per file, three files. One anchor rather than a block per service, because the
  failure being fixed is the *absence* of a cap, and a per-service copy is a place for
  the next service to forget one.

  The database healthcheck was the second half of the same problem. `pg_isready` opened a
  connection every five seconds for the life of the stack, each attempt writing its own
  log lines, to answer a question that stops changing within the first minute. It moves to
  `interval: 30s` with `start_period: 30s`, so the fast feedback lands where it is
  actually wanted — the stack coming up — instead of running at that rate forever.
### Upgrade notes

- **An application that imports `smtplib` fails the gate on this release**, wherever the
  import lives. Move the send to `terp-cap-mail`: `uv add terp-cap-mail`, then follow
  `terp guide mail`. A provider reachable only over its HTTP API keeps the same call
  sites through `configure_mail(settings, transport=...)` with a transport built on
  `terp.capabilities.egress`.

- The fix is in the template, so a newly generated project has it. An existing project
  keeps the compose files it was generated with: copy the `x-logging` anchor and the
  `logging: *container-logging` line on each service into `docker-compose.yml` and
  `docker-compose.prod.yml`, and widen the `db` healthcheck the same way. Nothing breaks
  if you leave it — the caps are the point, not a compatibility change.
## 0.25.0 — 2026-09-19

### Added

- **A read behind a grant records that it happened (ADR 0149).** The audit trail is
  emitted from the `BaseService` write chokepoint — which is what makes it unbypassable,
  and also what makes it **mutation-only**. Nothing anywhere recorded a read, so the trail
  answered *who changed what* and never *who looked*. For much of what applications hold —
  a connection profile with its host and credential references, a salary, a case file —
  looking is the entire harm, and a principal who can read those could enumerate them and
  leave nothing behind.

  ADR 0118 already supplied the seam (`emit_disclosure`, which opens its own session,
  clears the read-only request flag and emits *before* the data is handed over, so the
  record is the precondition of the disclosure rather than a report on it). What it did
  not supply was any reason for a route to call it, and **nothing in the platform did** —
  a search for callers returns the definition and its tests.

  `permission_gated_reads_disclose` requires a safe-method route gated by a named
  permission to call it. Not every read: a record per read of everything buries the one
  entry somebody will eventually need, which is what the `access` guide already says about
  auto-emitting. The signal is the author's own — a route carrying `require_permission(...)`
  is one where somebody decided the module's role tier could not express the decision — so
  the rule needs no new flag on `Permission` or `Policy`. Both spellings of the marker
  count, including the requirement declared in an endpoint signature, because a rule
  reading only `dependencies=` would exempt exactly the hand-wired routes.

  Writes are out of scope: they are already audited through the chokepoint. The escape
  hatch is a budgeted `# arch-allow-permission-gated-reads-disclose: <reason>`, and the
  genuine case for it is a grant that gates an *action* rather than a disclosure.

  **Build-time only, by recorded decision rather than omission.** A runtime control is
  constructible — refuse the response when a permission-gated safe method produced no
  disclosure — but the guard cannot write the record the rule asks for: it knows the
  principal, the module and the requirement, and not *what was disclosed*. Emitting
  automatically would satisfy the rule while answering the wrong question. Nothing in this
  repository has a permission-gated read, so no shipped behaviour changes; the rule is
  aimed at consumers, which is where the gap was found.

- **Provisioning an account is not admitting it (ADR 0142).**
  `FederatedIdentityService` could say whether it provisions, whose identities qualify,
  and at what rank the account lands — three admission rules evaluated once, producing an
  account that is live the instant it exists. There was no fourth answer: "let them ask,
  but not in yet." That is the ordinary shape for an internal tool, where anyone the
  directory vouches for may request an account and a human decides whether it opens.

  `provisioned_rank` looks like the escape and is not, because **the lowest rank is not
  "no access"**. A rung is a floor that modules read, so the bottom of the ladder is
  already whatever an application's `role:viewer` routes chose to expose — in a
  data-heavy application, routinely the whole read surface. Passing a raw integer below
  the lowest named rung leaves a principal with a rank no access model declares, no
  screen that explains the state, and a person looking at an application that silently
  does nothing.

  So the admission rule carried weight it was not shaped for. A domain allowlist is a
  statement about a *directory*, not about a person, and "everyone in these domains may
  read everything at the viewer floor" became a deployment's access policy by
  composition rather than by choice — on the day SSO was switched on, which is the day
  nobody is looking for it.

  ```python
  FederatedIdentityService(
      allow_provisioning=True,
      allowed_email_domains=("example.test",),
      provisioned_active=False,      # lands pending an administrator
  )
  ```

  A first login now writes the user row and its federated link and still returns
  `None`. The rows record that someone asked; they do not grant entry. Returning the
  user would have undone it — the `is_active` check guards the *linked* path, which a
  first login never reaches, so handing the row back would mint a session for an account
  that is inactive in the database, the one state a caller cannot notice because it
  receives a principal like any other.

  Every later attempt then takes the linked path and is refused by the same `is_active`
  check that holds a deactivated account, so activation is the single act that admits
  them: no second state, no `pending` column, and the administrator's existing control.
  The default stays `True` and a test pins it, because a flipped default is a silent
  lockout of every deployment that never asked for this.

  This does **not** watch the directory. An account admitted once stays admitted until
  someone deactivates it; membership that changes at the source is not noticed here.

- **`terp guide security` — the declaration `create_app` refuses a production boot over.**
  `SecurityConfig` is the one control-plane declaration with four production refusals
  behind it, and it had no recipe: 32 guide topics and none of them named the class, the
  per-prefix rate-limit map, or the docs opt-in. The refusal arrived at the deploy and the
  answer lived in a docstring. The new topic is in the same register as `passwords` — the
  wiring, each of the four refusals beside the declaration that answers it, and the two
  fields nothing refuses over and which therefore no gate can teach you about:
  `trusted_proxy_hops` ("name the proxy you actually run behind, or every caller collapses
  onto its address and your per-caller limits stop being per-caller"), and
  `expose_api_docs` as a deliberate choice to publish rather than a way to get the file.

  Paired with a coverage guard, because the point is that the *next* field cannot land
  unexplained: every public declaration owning a `production_problems()` must have every
  one of its fields named in an authored guide topic. Deliberately scoped to the authored
  topic bodies and not the whole guide surface — `changelog` is a generated topic whose
  body is the entire release notes, which name every one of these classes, so a guard over
  the full text would have passed with no topic written at all.

  And the refusal now routes to its own recipe: the `BootError` ends with
  `— see: terp guide security` (and `terp guide passwords`), the move a rule violation
  already makes when it prints the topic that fixes it.

- **`terp service-account list` and `terp service-account revoke` — a machine credential
  can now be administered, not only issued.** `ServiceAccountService.revoke()` and the
  `ServiceAccountRead` DTO both shipped in 0.5.0 and neither had a caller outside the
  framework's own tests. So a credential could be issued and never turned off: a leaked or
  stale secret had no supported revocation path, and "is this integration still running?"
  — the question `last_used_at` is written to answer, in a column the module docstring
  justifies by that question — had no surface anywhere that could ask it.

  `list` renders the DTO (so `hashed_secret` is structurally absent, not merely omitted)
  with rank, client id, expiry and last use, and takes `--expiring-within-days` for the
  question a renewal is actually planned from: the default expiry is a year, so the
  interval between "nobody is thinking about this" and "it is already broken" is the whole
  reason to ask early. Revoked accounts are hidden unless asked for — the row stays for the
  audit trail, and a list of every credential ever issued buries the live ones.

  `revoke` calls the service's own `revoke`, which bumps the token epoch and writes through
  the audited chokepoint, so outstanding access tokens stop working immediately rather than
  at their own convenience. It takes the name an operator actually has, the way `terp grant`
  already does.

  There is deliberately **no `rotate`**. The secret is write-once by decision (ADR 0088:
  "a lost secret is re-provisioned, not recovered"), and `ServiceAccountUpdate` says the
  same from the other side. Renewal is `create` then `revoke`, in that order — which is
  also the only order that does not interrupt the integration. Its absence is pinned by a
  test rather than left to memory.

  `ServiceAccountRead` is now exported from `terp.capabilities.identity`, so an app that
  does want its own admin page reuses the DTO instead of assembling a second answer to the
  same question.

- **`terp outbox dead-letters` — the outbox can now name what gave up, not just count it.**
  `last_error` is written by the worker inside `_finalize_failure`, beside
  `status = dead_lettered`, and a repository-wide search found no reader: no schema, no
  router, no CLI, no health field, no frontend. The platform recorded the cause of every
  dead letter and could not be asked for it — which costs exactly the moment it is most
  expensive, an incident where the operator can see that deliveries died and not why. Both
  sibling capabilities that own a retrying table already expose their per-row failure reason
  (webhooks' delivery log, sync's per-record log); the outbox was the one that did not.

  Newest first and bounded, with `--name` for the one integration an incident is usually
  about and `--since-days` for "is this still happening" after a fix goes out. The reader
  (`terp.capabilities.outbox.dead_letters`) returns a frozen `OutboxDeadLetter` rather than
  the ORM row, and the payload is deliberately not on it: the serialized envelope of the
  business write can carry anything at all, including something nobody meant to print at
  3am in a shared terminal.

  There is deliberately **no redrive**. ADR 0045 §1 and the model's own docstring fix the
  lifecycle as one-way — a row is inserted `pending` and only ever moves to `dispatched` or
  `dead_lettered` — so putting a dead letter back changes a recorded invariant rather than
  completing a capability, and it has real questions to answer first (what happens to
  `attempts` and `dead_lettered_at`, and whether the evidence of the first failure survives
  the retry). That belongs in an ADR with its own columns. The command says so where an
  operator will read it, and `terp guide outbox` says why.

- **`terp upgrade --check --format json` — the upgrade answer as data.** It was the one
  reporting command in the CLI with no machine-readable mode: `inspect control-plane`,
  `inspect access`, `inspect capabilities`, `inspect schema`, `guide --list`, `check` and
  `verify` all have one. Every field was already computed and then spent on prose, so any
  tool asking "is this app on a current platform?" had to answer it by reimplementing the
  question rather than by asking. The document is
  `{installed, current, target, covers_whole_set, stragglers, rerender_blocker, scaffold_ref, error}`.

  `covers_whole_set` is the field that matters and the one a version number cannot carry:
  "internally consistent at X" and "X, and the release does not cover every package" are
  different answers, and only the second is a reason to wait. `error` is separate from
  `target: null` for the same reason — "up to date" and "could not find out" must not be
  the same reading.

- **`terp guide changelog --since <version>`.** The notes are thousands of lines across
  dozens of releases and the topic returned all of them, with no version argument at all.
  The tool whose job is "read this before you upgrade" handed back a document nobody
  reads, which makes it a channel that carries nothing. `--since` renders only the
  releases after the reader's own version, and leads each one with its `### Security` and
  `### Upgrade notes` subsections — ordering, not filtering, so everything the release said
  is still there.

  `terp upgrade --check` now prints step 1 with the flag already filled in: it holds both
  the current and the target version and was printing a command that made the reader
  supply one.

- **`assert_migrations_reverse_cleanly` — the rollback plan is now rehearsed, not read.**
  Every Terp app's rollback plan is `terp migrate downgrade`, and the catalogued
  `alembic_downgrades_not_empty` rule proves only that each `downgrade()` body is not a
  lone `pass`. That is a source-level check. It cannot see a downgrade that dies on its
  first statement — easy to write, because batch mode re-applies the naming convention and
  a hand-written constraint name is often wrong — and it cannot see one that runs green
  and leaves a table behind for the next deploy to collide with. The forward direction has
  had an executed check since `assert_migrations_match_models` shipped; the reverse
  direction had reading.

  The helper upgrades to head, snapshots, downgrades to base, checks every package's
  `alembic_version_<label>` emptied **and that nothing was left behind**, upgrades again
  and compares. Both middle checks are deliberately in the middle: the second upgrade
  re-stamps every version table and rebuilds every dropped object, so afterwards a history
  that never went down is indistinguishable from one that went down and came back — and a
  down-and-up cycle usually converges to the same schema even when the downgrade forgot
  something, so comparing the two ends finds that either.

  The snapshot is read from the database's **own catalogue**, never through the SQLAlchemy
  inspector: `sqlite_master.sql` on SQLite, `pg_get_indexdef` / `pg_get_constraintdef` on
  PostgreSQL. Reflection is exactly the layer that drops a partial index's `WHERE`
  predicate and a CHECK's text, so a check built on it would be blind to the class of
  difference it exists to see, and green. Verified against a real PostgreSQL: the
  predicate and the CHECK both survive into the snapshot. The one normalisation is the
  emission order of a `CREATE TABLE`'s trailing `CONSTRAINT` run, which is not stable
  across two upgrades in one process and carries no meaning; column order is left as
  found.

  Its limit is stated in the docstring rather than left to be discovered: a defect both
  walks share is invisible to it — in particular a *forward* batch rebuild dropping a
  partial index's predicate, since the rebuild happens identically on the way back. That
  class is `assert_migrations_match_models`' job, which is why the two belong in the same
  suite rather than one standing in for the other.

- **`terp_db_url` and `terp_pg_url` — the two-dialect matrix is now a fixture a consumer
  can name.** ADR 0069 makes SQLite and PostgreSQL normative and the platform refuses an
  unverified dialect at runtime, so an app owner is told the matrix is real. The executed
  proof of it was a parametrized fixture in the framework's own private test tree, in no
  shipped distribution — so the platform's migrations were held to both dialects while a
  consumer's, which carry the business schema, could only ever be held to SQLite. Every
  hand-reasoned portability decision (a partial index's predicate, a CHECK's spelling, a
  conditional aggregate, how a UUID compares) sat in that gap.

  Both fixtures ship on terp-core's pytest plugin, so they need no `conftest.py` line.
  Behaviour is unchanged from the private copy: a test taking `terp_db_url` runs twice,
  and the PostgreSQL run skips unless `TERP_TEST_POSTGRES_URL` names a server — so an
  offline checkout is exactly as it was. The framework's own conformance suite now
  consumes the published fixture rather than a copy, which is what keeps the two from
  drifting.

- **A file carries what a scanner decided about it, and the deployment brings the scanner
  (ADR 0146).** The files capability already refused a media type outside the deployment's
  allowlist (ADR 0068) and bytes whose signature contradicted their declared type
  (ADR 0076). Neither is malware detection, and together they read like coverage: a
  signature check proves a PDF is shaped like a PDF, which is exactly what a malicious PDF
  also is.

  A platform cannot ship a scanner — which engine a deployment runs, whether it has a
  licence for one, and what it costs per upload are all deployment questions, and a
  capability that answered them would be forked by the first consumer that needed a
  different answer. What it can own is the **state**: `File.scan_state`,
  `register_file_scanner()` as the one composition-root line, and a gate that refuses to
  hand out bytes a scanner rejected. The scanner runs inside `FileService.store` and is
  handed the **stored** bytes — what a download would actually return — through an opener
  rather than a `bytes`, so a scanner needing only a header can stop early on a path that
  has taken care never to hold an upload whole.

  **Nothing changes for a deployment that wires no scanner.** There is no safe default
  available: a file cannot be `clean` without something having looked at it, so gating
  downloads on a verdict nothing will ever produce would make every already-stored file
  unreachable at upgrade. Such a deployment stores `not_scanned`, which is also what the
  migration backfills onto existing rows — not `clean`, the one value that would make the
  new column lie, in the direction that lets bytes out.

  **A rejected upload is quarantined rather than discarded**: the row is created and the
  blob stays, flagged and unservable. An operator needs to know what arrived and from
  whom, and the uploader is told by `scan_state` on the response. It also keeps the gate
  honest — a state nothing can reach is a comment, not a control. The gate sits in the
  service's read chokepoint rather than on the download route, so the serve-through
  delegation read (`load_for`) and any programmatic `load` are covered by the same
  decision; on the route, `load_for` would have gone on serving exactly the rejected bytes
  through another module's already-authorized row.

  `FileRead` gains `scan_state` (a caller refused a download is owed the reason);
  `FileUpdate` does not (a verdict a client could patch is not a verdict). One additive,
  backfilled, indexed column — the index because the question it answers is a listing one:
  *which stored files were never scanned*, asked on the day a scanner is finally wired.

  **Asynchronous scanning is deliberately not included, and the blocker is not local.**
  Recording a verdict after the row exists is a cross-owner maintenance write, and the
  platform has no supported route for one (`terp guide ownership`: *"Genuine cross-owner
  maintenance — NO SUPPORTED ROUTE TODAY"*). Shipping it anyway would have meant either
  writing outside the audited chokepoint or recording the file's owner as the author of a
  verdict they did not produce, and a security-relevant state change is the last place to
  do either. It stays a visible platform gap with a second concrete caller.

- **A route declares its own security posture, not its neighbours' (ADR 0148).**
  `create_app` mounts one `build_guard(spec.policy)` per module, so a `Policy` was a
  property of a whole router. `Policy.public_write` therefore made **every** route in its
  module unauthenticated — the ones that must be, and any route added beside them
  afterwards, silently. The only way to tighten one route inside a public module was to
  hang `require_permission` on it, which worked by a side effect explained in a comment
  rather than by anything in the policy API.

  **The platform was already paying for this.** The realtime capability is
  `Policy.public_write`, because an `EventSource` or `WebSocket` constructor cannot
  attach a bearer and the handshake redeems a one-use ticket instead. Under that policy
  sat `POST /tickets` — the endpoint that *mints* those tickets — carrying the comment
  *"the module guard already rejects this endpoint"*. It did not. The guard admitted
  everyone, and a hand-rolled `principal is None` check was the only thing in front of
  ticket minting; deleting it on the strength of that comment would have published the
  endpoint.

  `route_policy(policy)` is applied below the route decorator, beside `@operation`, and
  **replaces** the module's policy for that route — so a public module can carry a
  protected route and a protected module a public one. The guard and the access
  projection resolve it through **one** function (`effective_policy`), because a
  projection that kept describing the module while the gate enforced the route would show
  an administrator a matrix the system disagrees with.

  **Boot now refuses an undeclared route in a public module**, WebSockets included — a
  socket has no method after the upgrade and is treated as a write, so it is the route
  that least deserves to be public by inheritance. Every route in a public module ends up
  marked, which reads as ceremony until the next route arrives: that one fails at boot
  instead of being quietly published. A protected module needs no ritual; a route that
  declares nothing still resolves to its module's policy, so nothing changes for a module
  that was already correct.

  **`POST /api/v1/realtime/tickets` is no longer public**, and the committed
  authorization baseline records the narrowing in one line (`public` → `role:viewer`).
  VIEWER rather than the EDITOR a bare `Policy.default()` would impose: minting a ticket
  is a POST that subscribes, not one that changes anything, and the channel's own check
  is the authority that decides. Defaulting would have refused every VIEWER a realtime
  channel.

### Changed

- **The `a11y` assurance lane now says why it composes nothing.** It was
  `("a11y", "recommended", ())` — an empty composing tuple with no stated reason, sitting
  next to `test-adequacy`, which has one, while three neighbours shipped `required` with
  real checks in the same wave. The lane is honest (it emits `not-run`, never a false
  pass), so nothing was wrong; what was missing was the sentence that separates a
  deliberate gap from an oversight.

  Written now, in the register `test-adequacy` set: a11y asks whether the rendered UI is
  usable by someone not using a mouse and a pair of eyes, which is a question about pixels
  and a live accessibility tree. Every check in the release profile reads source or builds
  artifacts — `frontend-boundaries` constrains what is composed and says nothing about
  what a screen reader receives; `frontend-build` proves the bundle compiles. The evidence
  the lane needs is an axe pass over a running app, so its natural home is the
  `conformance` check, and wiring it has a real question underneath: **whose** screens are
  the subject. The framework renders none of its own, and a lane that failed the
  platform's release over an app's markup would be measuring the wrong thing. Until that
  is answered, `not-run` is the honest verdict — and it is not the same as forgotten.

- **`no_dynamic_sql` states what it sees.** The rule fires on one construct: a call whose
  callee name is `text`. That is SQLAlchemy's, and it is the shape a Terp app uses — but a
  package that does not model the schema it talks to, which is the usual reason a companion
  root exists, drives a DB-API cursor instead, and `cursor.execute(f"...")` is invisible to
  it however the statement was built. The title ("raw SQL text in app code must be a static
  literal") and `terp guide package-boundaries` ("not `no_dynamic_sql` — those now reach the
  second package") both read as blanket coverage.

  That shape is governed, just not by this rule: ADR 0085 §2 delegates it to ruff's bandit
  set, where `S608` is "SQL string construction", blocking in this repository and in every
  generated project, with an architecture test parsing the stanza so it cannot be quietly
  weakened. The rule is deliberately **not** widened to cover it — §1 says the catalog never
  grows an entry whose only content is what a stock analyzer already detects well. Both the
  docstring and the guide now say so, because the two lanes together are the coverage and
  either one read alone overstates.

- **`bespoke` stops reading like a layout contract.** `LAYOUT_CONTRACTS` has one key,
  `standard`, and its own description ended "a bespoke screen composes the plain `Page`" —
  the violation message said the same, and `contract: "bespoke"` is pinned by a test to
  throw. At speed both read as naming a second contract.

  Decided and recorded in ADR 0079 rather than left for the next reader: `bespoke` is not
  and should not become a declarable contract. A contract is declared once for the whole
  app and its content is per-archetype slot specs; an unconstrained entry would be a second
  spelling of declaring none, which the platform refuses elsewhere for the same reason. The
  word was doing adjective duty — a *bespoke screen* is one composing the plain `Page`,
  which the contract leaves alone by design — so both prose sites now say "a screen that
  needs no contract". The throw already named the known contracts; the test now asserts
  that half of the message too, so an author who reads `bespoke` as a value is told what
  the values are rather than only that this is not one.

- **The verify manifest publishes the vocabulary it was written with.** `--list --format
  json` emitted each check's `category` and stamped `terp_verify_manifest: 1`, and nothing
  told a consumer what the vocabulary was. "A category I have not seen" and "a document I
  should not trust" were therefore the same observation, and the safe-looking reading of
  the second is to fall back to a hardcoded list — which silently replaces the project's
  real gate with the tool's memory of an older one. `frontend-tests`, added in 0.23.0, is
  the worked example: a driving tool holding a five-category list has met one new word and
  can no longer file two checks it should be running.

  The manifest now carries a top-level `categories` array, and
  `tests/fixtures/verify-manifest.full.json` is checked in and held to the live manifest by
  the suite, so a consuming repository can assert its parser against the real shape. The
  category vocabulary was already pinned twice — the runtime constant and the suite's
  independent statement of it — and both copies sat on the same side of the boundary the
  seam was written for; this extends the pinning across it.

  ADR 0106 gains §5, stating what a consumer owes in return: degrade **per entry**, never
  wholesale; an unfamiliar category is filed under a documented fallback bucket and the
  check **still runs**; discard an entry only when it has no `id` or no `command`; never
  answer from a hardcoded copy. This extends §3 rather than reversing it — a refusal at
  the app-declaration boundary is loud and fixable by the author who wrote the line; a
  refusal at parse time in a consumer silently discards a gate definition the project did
  own.

- **The release-note subsection vocabulary is closed, and two of its names are
  load-bearing.** `### Security` marks a defect in the platform that a deployment may be
  carrying today; `### Upgrade notes` marks a change that refuses a posture an existing app
  may already hold. Those are the two kinds of release where the cost of not reading the
  notes is unbounded, and they were the two the channel could not mark — the census over
  the whole history was 32 Added, 26 Fixed, 21 Changed, 1 Removed, and exactly one each of
  Security and Upgrade notes, with no requirement on any of it.

  Both names are now read by name in two places (the `--since` renderer and the published
  release body), so the set is closed and checked: a release that says "Security fixes" or
  "Breaking changes" is a release whose most important half silently stops being findable.
  One pre-existing heading is recorded in a shrink-only allowlist rather than grandfathered
  in silently.

- **The published GitHub release body is the tag's own CHANGELOG section, not generated
  commit subjects.** `--generate-notes` publishes a different document from the one this
  repository writes, and the difference is the entire classification: the `### Security`
  narrative that explains a defect a deployment may be carrying reached nobody watching
  releases, while the commit titles did. The workflow now slices `## <version>` out of
  `CHANGELOG.md` and passes `--notes-file`, and refuses to publish a release whose notes
  nobody wrote.

- **A generated app is born with both migration directions covered, on both dialects.**
  `tests/test_architecture.py` gains `test_migrations_reverse_cleanly`, and the existing
  drift test moves from a hardcoded SQLite path onto `terp_db_url` — which matters most
  there, because SQLite does not report a foreign key's referential options, so against it
  Alembic compares constraints without them and an `ON DELETE` clause that changed is
  invisible.

  The generated CI workflow gains a `postgres:17-alpine` service and the env line that
  points the fixture at it, **on by default**. A commented-out service is an opt-in nobody
  is told about, and the point of shipping the fixture is that two-dialect testing stops
  being something each project has to think of; the block carries the reason and says what
  to delete to turn it off. `psycopg[binary]` joins the generated dev group for the same
  reason — without the driver the PostgreSQL half could only ever skip.

- **One outbound transport, and webhook delivery takes it instead of keeping its own
  (ADR 0144).**
  `no_raw_outbound_http` sends an author to the egress capability, and the argument it
  makes is arithmetic: the four things that must be right about an outbound request — no
  redirect followed, a bounded read, a pinned address, TLS verified against the *name*
  rather than the address it was pinned to — are right in as many places as there are
  clients. The capability shipped that as `EgressClient`, which owns a **policy**: an
  allowlist, a timeout, a response cap, the SSRF denylist. Webhook delivery could not
  take it, and not by oversight — its target is a URL a subscriber chose, so there is no
  allowlist to write. What it needed was the transport underneath the policy, and that
  was private. So it kept its own: build a request from the original URL, repoint the
  socket at the validated IP, refuse redirects — beside a near-identical copy inside the
  egress client, which is exactly the duplication the rule exists to argue against.

  `terp.capabilities.egress.send_pinned` is that transport, now public. `EgressClient`
  calls it, webhook delivery calls it, and the `terp-cap-webhooks` distribution no longer
  depends on an HTTP client at all — its `arch-allow-no-raw-outbound-http` budget entry
  is **removed rather than renewed**, which is the outcome a dated opt-out is supposed to
  reach. The OIDC capability's client is the other half of this, immediately below.

- **SSO provider calls leave through the egress capability, and the address rule is whose
  host it is (ADR 0145).** The OIDC capability held the platform's last two raw
  outbound-HTTP opt-outs. Routing it was not a substitution: `EgressClient` is a policy
  whose centre is an exact-hostname allowlist, and an IdP's endpoints are not properties
  of its issuer — they are fields in a discovery document fetched *from* it, and a
  provider in wide use answers discovery on one hostname, serves its token endpoint on a
  second and its JWKS on a third. An allowlist of the issuer host refuses two of the
  three calls a login makes, and the symptom is SSO failing at the first attempt after an
  upgrade. An allowlist the operator fills in by hand fails the same way with a worse
  shape: correct for whoever tried it, wrong for the next provider.

  So for this caller **the allowlist cannot be a constraint** — the hosts are not knowable
  until the document naming them has been read. It is kept as a *record* of who a provider
  talks to, which is what the egress observer and any egress audit see, and the constraint
  is the half of the policy that needs no advance knowledge: **the issuer's own host may
  resolve into a private range, and a host the discovery document introduced may not.**
  The operator named the issuer, so an IdP on the internal network is a deployment shape
  they chose and on-premises SSO keeps working unchanged; every other host arrives from
  the far end, and a party that can edit its own discovery document does not thereby get
  to choose which network this server reaches into. The scheme allowance follows the same
  principle: an `https` issuer admits only `https` endpoints, so a document cannot
  downgrade the leg that carries the client secret, while a plain-`http` issuer — already
  permitted outside production — admits both, so local development works.

  **Provider calls are SSRF-checked and address-pinned for the first time.** Nothing
  checked them before: a discovery document naming a loopback, RFC-1918 or cloud-metadata
  address was simply fetched, and at the token endpoint that meant posting the **client
  secret** to it.

  **Breaking:** `http_factory` is gone from `OIDCClient`, `build_oidc_router` and
  `build_oidc_module`, replaced by the egress `sender` / `resolve` / `observer` seams.
  There was no non-breaking version — the old parameter's type *is* an HTTP client, which
  is what the markers existed for. Code that injected a factory passes `sender=` instead;
  anything using a hostname it does not own should pass `resolve=` too, or the name goes
  to real DNS and a test can pass for the wrong reason.

  `terp-cap-oidc` drops `httpx`, declares `terp-cap-egress`, and now carries **no
  escape-hatch budget at all** — both markers removed rather than re-justified — so the
  capability rejoins the set that passes the whole harness outright. With webhook
  delivery's client gone in the same release, ADR 0117's recorded consequence
  (“`httpx` becomes a dependency of exactly one distribution”) is true for the first time
  since it was written. An SSO login is also now visible to the egress observer, where
  metering and egress auditing attach.

  **A webhook's reply is now bounded, at 1 MiB** — a real behaviour change, and the
  reason this duplication was worth removing rather than tolerating. The local transport
  read the subscriber's response **whole, with no bound at all**, while the egress one
  has capped its reads since it existed; two copies drift, and it is always the copy
  nobody is looking at that drifts. Nothing reads that body — a delivery is judged by its
  status code alone — so the cap is not a protocol limit but a bound on how much one
  endpoint can make a worker allocate. A receiver that answers a delivery with more than
  a megabyte now records a failed attempt and retries where it previously recorded a
  delivery.

- **The login lockout is gone; failed credentials now back the caller off (ADR 0147).**
  The throttle counted failures per account and, at five within fifteen minutes, locked
  the account for fifteen — refusing a **correct** password for the whole window, which
  its docstring described as a feature and a test asserted by name. That is the property
  that makes a lockout attackable rather than defensive: anyone who knew an email address
  could take its owner offline on demand, indefinitely, by failing five logins every
  quarter of an hour. One piece of state, shared between attacker and user, spendable by
  either.

  What replaces it delays the **attempt** and never marks anything unusable. A caller
  that keeps failing waits longer and longer; the moment a wait elapses the next attempt
  is judged on its merits. Someone who mistypes twice notices nothing and on the third
  notices two seconds, while a guesser doubles its wait every time.

  **The key is `(identifier, caller address)`**, which is what disarms the weapon: an
  attacker hammering an address from their own network slows themselves, and the
  account's real owner, arriving from somewhere else, has a counter of zero. An
  identifier-wide backstop remains for the distributed case, deliberately tuned to be a
  poor lever — **fifty** failures to engage, **five minutes** of effect, against the old
  five for fifteen.

  **`POST /auth/token` is throttled for the first time.** It shipped with nothing, on an
  argument that was right about lockouts and wrong about throttling. What that left
  behind was worse than the brute-force question: every attempt ran a memory-hard KDF —
  the real verification on a wrong secret, a dummy one on an unknown client id so the
  miss path costs the same and cannot be used as an oracle — so an unauthenticated
  caller could spend the server's CPU and memory with no valid credential at all. The
  backoff is checked **before** verification, so a refused attempt never reaches the KDF.

  **Breaking, on the wire and in the constructor.** The error code moves from
  `account_locked` to `too_many_attempts` (`AccountLockedError` survives as an alias of
  `TooManyAttemptsError`, so an existing `except` keeps compiling). A client showing
  *your account is locked, contact support* when the user needs to wait four seconds is
  describing a product that no longer exists, so the code had to move with the
  behaviour. `max_attempts` / `lockout` give way to `free_attempts` / `base_delay` /
  `max_delay` / `identifier_attempts`, and `check` / `record_failure` / `record_success`
  take an optional `source=`. Omitting it collapses to identifier-only backoff, which is
  correct for a caller whose identifier already carries the address — the OIDC callback
  key does, and needed no change.

  One trade is explicit rather than hidden: against a **single** source this is far
  stronger than the lockout, and against fifty sources it is weaker. That is the price of
  an account nobody can disable, and the backstop is what bounds it.

- **An application's rate-limit override outranks a capability's, at any depth (ADR 0143).**
  `_rate_limit_override_map` has always promised that `SecurityConfig.rate_limit_overrides`
  wins — "the root overrides the package … a capability's default is a floor it may move
  rather than a decision taken away from it". That was true while a capability keyed its
  declaration on its **mount**: the application's entry was the same dict key and replaced
  it. 0.23.0 re-keyed the auth capability by **route** (ADR 0140, so `/refresh` would stop
  being rationed at the rate chosen to make password guessing expensive), and because the
  limiter resolves by **longest matching prefix**, the capability's key became the longer
  one. From that release an application override on `/api/v1/auth` silently stopped
  applying: declared in source, visible in review, counted by nobody, with no warning, no
  error and no failing test.

  A root override now removes the capability-declared keys at or beneath its prefix before
  inserting itself, which is what "the root overrides the package" has to mean once the
  package can key deeper than the root does. The separator is part of the prefix, so
  `/api/v1/authority` is not beneath `/api/v1/auth` — without that an override silently
  uncaps an unrelated capability, the same defect one level along.

  **This is a behavioural change, not only a fix.** An application that already declares an
  override on a mount prefix has been running with an inert declaration; after this release
  it takes effect. If that number is loose and the deployment has been unknowingly protected
  by the bug, the protection goes. Production therefore states once, at boot, which
  capability limit the application is running above — naming the prefix, the new number and
  the routes it displaced — in the shape `_warn_unshared_idempotency_in_production`
  established. It is not a refusal: raising the number is a supported move, and
  `production_problems` already refuses the one move that never is (disabling a limit).

  The real defect was the missing test rather than the missing line: the displaced promise
  lived in a docstring, so ADR 0140's own suite was thorough about what it changed and
  silent about what it repealed. The tests added here assert the promise directly, so the
  next re-keying fails instead of quietly ending it.

- **The gate parses each file once per run instead of once per rule.** `check_app` ran
  every rule over the same tree and each rule walked and parsed it independently: on a
  32-file tree that was 2,354 `ast.parse` calls, because the redundancy factor is the
  rule count — 79 today, and only ever up. Cost was linear in two things that both only
  grow, and the consumer who feels it is the one with the biggest app.

  A memo scoped to one scan makes it 43 parses and roughly halves the wall clock (713 ms
  → 340 ms on the example app). The findings are identical, which is asserted against a
  deliberately dirty tree rather than a clean one — an empty list equalling an empty list
  proves nothing.

  Scoped to a run rather than cached on the module, and that is the whole design: a
  process-global cache would answer from a stale tree the moment anything rewrote a file
  between scans, which is what an editor, a workbench and this repository's own rule
  tests all do continuously. Keying on `st_mtime_ns` would paper over most of that and
  still lose to two writes inside one timestamp tick. Outside a run, `parse` and
  `iter_python_files` behave exactly as they always did.

### Fixed

- **The secret scan reported other branches' commits on your pull request.** `gitleaks
  detect` walks every ref in the clone unless told otherwise, and the checkout above it
  uses `fetch-depth: 0`, which fetches every remote branch. So one unmerged branch
  anywhere in the repository turned `generic-checks` red on every **other** open pull
  request, naming files and commits their authors had never touched — and nothing about
  the failure said where it came from, because the step reports a count and not the
  findings.

  That is a false positive with the worst possible shape for a security control: it
  arrives on somebody else's change, it cannot be fixed there, and the only way to make it
  go away is to stop reading the check. A control people learn to scroll past has already
  failed, whatever it would catch.

  The scan is now scoped with `--log-opts HEAD`. This narrows nothing that matters: every
  branch's own history is still scanned in full — main's on every push, a pull request's
  on its own run, and the merge ref carries the base — so a secret still cannot reach the
  default branch unscanned. Mutation-checked both ways: with the scope, a secret committed
  on the branch is still found; without it, five findings from an unrelated branch come
  back. A guard in `test_appsec_baseline.py` holds the scope, because the failure it
  prevents is invisible until somebody else pushes.
- **A control disabled on an ambient load, clicked by a test that waited on the page.**
  Four of react-core's own admin tests clicked the create form's submit button after
  awaiting nothing but the page heading. `UserCreate` gates that button on
  `creating || ladderLoading || role === ""`, and `role` is still `""` in the commit where
  `ladderLoading` first clears — the effect that picks the declared ladder's lowest rung
  runs after it — so the button is disabled for one commit longer than the access-model
  fetch takes, while the heading renders before either. jsdom raises no submit event at all
  for a click on a disabled control, so the click was **lost, not late**, and the failure
  surfaced several lines later on whatever was waiting for the POST's result, as "unable to
  find element" naming the wrong element.

  This is the flake two previous rounds of work diagnosed as machine contention. The async
  budget was widened twice (1s to 3s to 4s) and the suite was made serial; neither could
  close it, because no budget can wait for an event that was never raised. Contention is
  real and is a different thing — it widens the window such a race needs, and a serial run
  measurably helped — but a test waiting on the wrong thing fails on an idle machine too,
  just more rarely.

  The four tests now wait on the submit control being enabled, which is the condition that
  actually gates the click, and a new test holds the window open and pins it: heading up,
  control disabled, then enabled once the ladder lands. A fifth test of the same class (a
  menu item whose label comes from that same fetch, reached for synchronously) was found
  while measuring and is fixed with it. The recorded diagnoses in `vitest.setup.ts` and
  `vite.config.ts` now name the race as the cause and contention as the trigger, so nobody
  reaches for the tolerance levers a third time, and the general form is written into the
  generated app's test seam (`template/project/frontend/vitest.setup.ts`): a control
  disabled on an ambient async load must give a test something deterministic to wait on.

  With the cause removed, `fileParallelism: false` was re-measured on a four-vCPU machine —
  the class of runner it was added for — and the suite ran green nine times out of nine in
  parallel, in ~33s against ~80s serial. So the flag comes out of react-core and the wall
  clock is given back. It stays in the generated app's `vitest.config.ts`, whose argument is
  about jsdom weight in an app's own suite rather than about this race, now with the caveat
  that it is not a fix for a test that waits on the wrong thing.

- **A rejected realtime payload no longer kills the channel it arrived on.**
  `useRealtimeChannel` requires the app to hand-write a `validate` type guard for a payload
  whose authoritative shape the server already holds as the channel's `outbound_model` — and
  validates every publish against. Nothing checks the two against each other, so the
  realistic cause of a guard miss is not a hostile payload (the only author is the same
  deployment's own backend, behind a one-use ticket) but drift: a field added or an enum
  member widened on the server while the guard still describes the old shape.

  The hook answered that with a transport teardown. One rejected message set `stopped`,
  cancelled the retry timer and released the transport; the effect's deps never change on a
  bad message and the returned state exposes no reopen, so the channel was dead for the life
  of the mount. A message-level failure was being handled with a connection-level remedy,
  which discarded every later message too — including the ones the guard still accepted.

  The policy is now split. A payload the guard rejects is a **message** failure: it is
  dropped, reported once per connection on `error` with the channel named, and the transport
  stays open and keeps delivering. `status` moves to `"error"` only when the connection
  itself fails, where the bounded-backoff remint already handles it. `RealtimeChannelOptions.validate`
  — the one place an author reads before writing a guard — now states that it is the drift
  boundary and what happens when it falls behind, and the capability README and
  `terp guide realtime` say the same.

- **A code-split screen was torn down by the guard meant to protect it.** `buildAppRouter`
  refuses a routed view that renders no page archetype, and gave it a grace window first so a
  frame arriving a moment late was not mistaken for one that never arrives. That window was one
  macrotask — and one macrotask cannot hold the case the guard's own comment named. A lazily
  loaded inner component resolves over a *chunk fetch*, so its frame was unreachable inside the
  window by construction: every code-split view was refused, deterministically, and the slower
  the connection the more certain the refusal — on exactly the devices code splitting exists to
  serve. A view framing one ordinary `useEffect` later was a coin toss instead, because that
  commit goes through React's scheduler while the deadline is a timer, so a loaded machine could
  let the timer win. What the user saw in both cases was a correct screen replaced by an error.

  The window is now a named budget generous enough for a chunk over a slow link, and the
  reasoning sits on the constant rather than in a commit message: refusing early destroys a
  working screen in front of a user, refusing late only delays a message a developer reads, and
  between those two mistakes there is no contest. It is still a deadline — a chunk slower than
  the budget is still refused — and the constant says so instead of implying otherwise, which
  matters more here than it would elsewhere: unlike the layout contract, this control has no
  build-time half, so the budget is the whole of the judgement.

  Two regression tests pin the shapes that were failing: a frame arriving a timer later, and a
  frame arriving with a `lazy()` chunk. Both fail against the old window, which is also why the
  suite's most intermittent failure was intermittent — the existing test framed on the very next
  commit, so it passed on an idle machine and failed on whichever file CI happened to be busy
  with.

- **A test gate that dropped a release nobody had arrived for.** The access panel's suite holds
  the provenance read behind a gate so each step of the settling state machine is a decision the
  test takes rather than a race. `release()` resumed whatever was parked *at that instant* — and
  the tests reach it after waiting on a heading the panel renders before that read has left for
  the gate. When it had not, the release resumed nothing and the read arriving a moment later
  parked on a gate nobody would open again. The panel then held its pre-read state until the
  matcher gave up, and the report named an element that never appeared rather than the deadlock
  underneath it.

  Nothing in the test decided which of the two landed first, so it held on an idle machine and
  lost on a loaded one — which is how a latent deadlock gets filed as "CI being flaky". The gate
  now waits for a read to be parked before resuming it, and a regression test forces the losing
  order instead of hoping to catch it: it fails against the old gate at exactly the matcher
  budget, every time.

- **A capability's production refusal is no longer silent outside production, and the set
  of refusals the gate cannot see is no longer folklore.** Two capability constructors
  refuse a production boot — `FederatedIdentityService(allow_provisioning=True)` with no
  identity allowlist, and an OIDC provider with a plaintext issuer or redirect URI — and
  both said nothing at all outside production. An app in that state ran a green
  `terp verify --profile full` and found out at the deploy, which is the exact failure
  ADR 0128 was written to end, recurring one layer out from the control-plane declarations
  that lane reads.

  Both now decide by an environment-independent `production_problems()`, the same shape
  `ControlPlane` already exposes, so "would this configuration boot in production" is
  answerable off the production host instead of existing only inside a branch that runs
  there. The constructors still raise in production; outside it they warn, naming the
  state and what production does with it — permissive in the inner loop, never quiet.

  The part that keeps this from recurring is a record rather than a mechanism:
  `tests/architecture/test_production_refusals.py` asserts that every
  `settings.is_production`-conditional `raise` under `packages/backend/` is either reached
  by the production-readiness lane or listed with the reason it cannot be, one entry per
  raise. The count is part of the contract, because the carve-out that most needed
  recording — the durable audit sink, decided by a runtime argument the lane cannot see —
  lives inside `create_app`, which the lane otherwise models completely. The list starts
  with that already-documented carve-out, so it begins honest rather than as a blanket
  exemption.

- **The production-readiness lane no longer overstates what happens outside production.**
  Its failure text said all three control-plane refusals "only log a warning outside it".
  Only the background-writes one does; the security and password refusals are evaluated
  nowhere but inside the production branch. The argument the lane rests on is untouched —
  a green gate over this state still agrees with a deployment that will not start — but a
  gate that misdescribes the system it gates is one a reader stops trusting. The remaining
  asymmetry is named in the docstring as the separate, smaller gap it is.

- **The module-access panel no longer explains itself to the wrong reader.**
  `ModuleAccessPanel` rendered a heading, a description and an info notice on every user
  and every group detail screen of an application that declares no assignable module —
  the default, since a `ModuleSpec` opts in explicitly. The notice reads "no module in
  this application accepts a role of its own, so there is nothing to set here", which is
  true, unresolvable by anyone who can see it, and addressed to whoever writes the
  `ModuleSpec` rather than to the administrator looking at a person.

  It was also the panel's own rule, not applied to itself. Its docstring argues that a
  module which refuses "is not a gap the panel should explain … offering a control the
  server would refuse is worse than not offering one", and then it drew a whole section
  that offered nothing. The panel now renders nothing in that case.

  The condition is deliberately not `assignable.length === 0`. A rung held in a module
  that stopped accepting one can only ever be cleared here (ADR 0121), so the section
  stays whenever an orphaned row is present — and whenever either read failed, because a
  panel that could not read its rows has something to say even when it has nothing to
  offer.

- **The template trusted a proxy hop on a directly published API.**
  `template/project/control_plane/__init__.py` declared a flat `trusted_proxy_hops=1`, with
  a comment reasoning entirely about `docker-compose.prod.yml` — where only `web` publishes
  a port, so nginx really is the only way in — and offering "set it to 0 if you remove `web`
  and expose the API directly" as the escape. That condition does not describe the dev
  stack the same template ships, where `web` is present **and** `api` publishes
  `${API_PORT}:8000`. A request can therefore arrive there having passed no proxy at all,
  and a trusted hop lets that caller write their own `X-Forwarded-For` — not merely stepping
  out of their own rate-limit bucket but attributing their requests to somebody else's
  address, which poisons the login lockout and the OIDC callback throttle with it. Zero is
  the platform default precisely because an undeclared forwarding header is
  attacker-supplied. The template now declares `1 if get_settings().is_production else 0`,
  and a test pins both halves against the compose files they each describe.

- **The template shipped a conformance harness its own credential limit refuses.**
  `@terpjs/conformance`'s `login()` drives the real login screen, so a suite grows one real
  `POST /auth/login` per spec — against `RateLimit.credentials()`, thirty a minute, in its
  own bucket. The application's general `rate_limit` cannot absorb that, and by design: an
  override-matched path is counted in that override's own bucket (ADR 0115), so exhausting
  one family cannot 429 another. The failure does not read as a rate limit either — whichever
  spec crosses the line fails on a missing element, in a module with nothing to do with
  authentication, and a different one each run. The template now declares a non-production
  credential limit, keyed **per route** so `/refresh` keeps the exemption ADR 0140 gave it.

  This went unnoticed because this repository's own example app ships one auth spec: too
  small a suite to trip its own limit, where a real application's is not.

- **Frontend manifests re-declared backend permissions as unchecked string literals.**
  A client gates a route, a nav entry and a control on the same names the backend
  declares, spelled as bare strings. A renamed or re-floored permission then failed in
  one of two silent directions — over-gating, where a screen 403s for someone who may
  use it, or under-gating, where a link renders and every request behind it fails — and
  only a hand-written end-to-end test caught either. The platform had already solved this
  class twice, both times by putting the vocabulary in the contract the client is
  generated from: OpenAPI → `schema.d.ts` for data, manifests → `routes.gen.d.ts` for
  paths.

  `terp openapi` now emits `TerpPermission` and `TerpRole` as enums, so
  `openapi-typescript` turns them into string-literal unions, and
  `@terpjs/contract` exposes `TerpAccessVocabulary` for an app to hand those unions to.
  Six lines in the app narrow `ModuleRoute.permission`, `NavItem.permission`,
  `AuthorizedProps.permission` and `useHasPermission` — and they name *types*, not
  values, so unlike the strings they replace they cannot themselves drift. A misspelled
  permission then fails `npm run typecheck` at every site that used it.

  It degrades rather than imposes: an app that declares no vocabulary keeps plain
  `string`, which every app has today, so adopting is opt-in and skipping costs nothing.
  The scaffold deliberately does *not* ship the file — a freshly generated app declares
  no permissions, no `TerpPermission` schema is emitted (an empty enum would generate
  `never` and break every client that touched the type), and the recipe belongs at the
  moment the first permission exists. `terp guide permissions` carries it.

  The exported type is `TerpPermissionName`, `Terp`-first on purpose: `lib.dom.d.ts`
  declares a **global** `PermissionName` (the browser's `"geolocation" |
  "notifications" | …`), so a file using the short name and forgetting the import does
  not fail — it silently type-checks against the browser's vocabulary and then reports a
  union nobody in the app recognises. Writing this hit exactly that.

- **Backup and restore amounted to one sentence, on a stack whose recovery path runs
  through itself.** `docs/DEPLOYMENT.md` named the volume the state lives in, and that was
  the whole of it. Backup is the one operational control with no partial credit, and it is
  the last thing anyone writes.

  What makes it sharper here than in most stacks is the per-package layout. A Terp app's
  schema is not one history: every table-owning package keeps its own behind its own
  `alembic_version_<label>` table, and the boot guard refuses to start when any package's
  schema is behind. So a restore that loses one of those bookkeeping tables does not fail
  at restore time — every real table and every row arrives, and nothing complains. It
  fails at the next boot, with a message about pending migrations, which reads as a deploy
  problem rather than as a bad backup. ADR 0090 records that as a docstring aside; it is
  now three tests in the PostgreSQL conformance lane.

  A fully migrated database is dumped, restored into a *clean* second database — restoring
  over the source would prove nothing — and then booted: the same `assert_migrations_current`
  a deploy runs. Each of the thirteen histories must arrive with its revision intact. And
  the drill proves it is measuring something: a dump that omits one bookkeeping table
  restores without error and is then refused at boot, which is the failure mode in full.

  The lane installs a PostgreSQL client matching the pinned server, because `pg_dump`
  refuses a server newer than itself and the runner image's client trails it — without
  that the drill would *skip*, which is the worst available outcome for a backup check.

- **Nothing measured what a query costs, so an N+1 was found by a customer rather than by
  a test.** The gate makes a strong claim about what a Terp app cannot get structurally
  wrong and no claim at all about what it costs to run — and the absences reinforce each
  other: nothing on the server reports latency, so nothing in the suite asserts a bound.

  `terp.core.testing` now ships `count_queries(session)` and
  `assert_max_queries(session, limit, only=...)`. The failure shape they catch is dull
  and specific: an endpoint loads N rows and touches a relationship per row, so the count
  is 1 + N, the response is fine on the twelve rows the fixture creates, nothing in the
  code looks wrong, every test passes — until the table has real data in it.

  Statements, not seconds. The count is deterministic and small where a wall clock is
  neither, so the assertion survives a slow runner, a cold cache and a shared machine and
  still fails the moment a loop starts talking to the database. A failure prints every
  statement that ran, because "expected at most 2, got 14" without the fourteen is a
  puzzle — and the fourteen are almost always one SELECT with a different id, which is
  the whole diagnosis.

  `terp guide testing` carries the recipe, including the part that decides whether the
  test is worth anything: pick the limit from what the endpoint *should* do, not from
  what it currently does. A bound recorded from present behaviour passes forever and
  asserts nothing.

- **Capability discoverability was package-granular, so a shipped seam stayed invisible
  for thirteen releases.** `terp inspect capabilities` answered "do I have this
  capability", and at that granularity an installed-and-mounted capability looks
  finished. A seam the package grows *after* an app adopts it is then invisible from
  inside the project, permanently: `build_holder_router` — how a holder outside the
  process keeps a lease alive — shipped in 0.11.0, and an app on 0.24.0 still stated in
  four places that no such endpoint existed. At a release every day or two and a
  6,842-line changelog, no consumer reads the delta, and the one tool built to answer
  "what does the platform already offer" was answering a package-shaped question.

  For each installed capability the listing now prints `not used here`: the wiring points
  the package exports and this app's source never mentions. The JSON manifest carries
  both `seams` and `unwired_seams`, so a driving tool can tell "no seams" from "all seams
  wired".

  The seam list is **computed from each package's own `__all__`**, not curated. A
  hand-written list is a second place to forget, and forgetting is the entire failure
  here — so a capability that grows a seam gets it listed on the next run with no edit
  anywhere. The vocabulary is the platform's own (`build_*`, `register_*`, and the
  `*Store` / `*Queue` / `*Scheduler` / `*Middleware` / `*Resolver` suffixes), which keeps
  the report to wiring points rather than to all 391 exported names — most of which are
  operation ids, error types and status literals, and a report of 391 things is a report
  of nothing.

  It fails nothing. Most of what it lists are alternatives an app correctly did not take.

- **The framework exempted its own packages from the harness it ships.** The 500-line cap
  applies to every file of every consuming app; `core`, `arch`, `cli` and `migrations`
  were not self-scanned at all — roughly 38,000 lines outside the gate this repository
  sells, thirty of them in files over the cap.

  Two costs, and the second is the expensive one. A consumer who hits the cap and looks
  at the framework finds a 3,818-line file, so the rule reads as arbitrary rather than
  principled, and the first thing they ask for is an exemption. And the unscanned lines
  are where a real regression would live — `capabilities` were exactly this until they
  were scanned, and scanning them found two service bypasses.

  `migrations` now passes the whole harness outright, with no opt-outs. `arch` passes
  with a checked-in budget: six oversized rule modules and one build-time CLI diagnostic,
  each carrying a justified, greppable, shrink-only marker in place of a silent
  exemption.

  `core` (72 findings) and `cli` (124, of which 98 are `no_print` — a CLI prints) are not
  scanned yet, and `packages/backend/UNSCANNED.json` records exactly what each one finds
  so the debt is counted rather than invisible. That is deliberate: many of those
  findings are inherent to being the kernel — `no_app_instantiation` fires on
  `create_app`, whose whole job is to instantiate the app — and each needs a per-finding
  judgement, with some of them likely to be real bugs rather than exemptions. Stamping
  196 markers to turn the suite green is the budget-as-decoration failure the ratchet
  exists to prevent.

  The record is held like every other ratchet here: a count may fall and never rise, a
  new rule appearing fails, lowering a count without lowering the record fails, and a
  package that empties leaves the file and joins the scanned list.

- **Thirteen boot-time controls were named privately while a released standard cited them
  by name.** The Terp Standard's catalog names each fail-closed runtime control as the
  `runtime` enforcement ref of the rule it enforces, and sixteen of forty of those refs
  carried a leading underscore. Two incompatible positions, both paid for here: renaming
  a private validator inside `create_app` — a refactor the design explicitly permits —
  would have broken a catalog in a separate released repository, and a private name is
  unusable by any second implementation, which is the property stack-neutrality promises.

  `validate_declared_operations`, `freeze_app_route_registration`,
  `validate_policy_write_tiers` and ten more now carry their public spelling. They are
  **not** application API and are deliberately absent from `terp.core.__all__` — an app
  author never calls one; `create_app` does, once, at composition. Public here means
  "stable enough to be cited", not "for you", and the comment above them says so.

  The remaining two refs are methods on `BaseService`, where renaming would change what a
  subclass may call. The standard cites the class instead, which is both stable and
  accurate: the control is the audited write chokepoint that class owns.

  The cross-repository window this opens is self-closing. `_AWAITING_SPEC_REF_RENAME`
  lets this repository carry the new names while the published catalog still has the old
  ones — resolving the *public* symbol, so it permits a stale name and never a missing
  control — and `test_release_versions` refuses to cut a release while it is non-empty. A
  rot guard refuses an entry whose public counterpart does not exist, whose private name
  is still defined (the rename never happened), or that the published catalog no longer
  cites.

- **The gate had no way to say what it deliberately does not check, so every absence read
  as an oversight.** `terp verify --list` and the JSON manifest listed what runs and had
  no slot for what does not — and a decision already taken, recorded in an ADR nobody
  runs, was indistinguishable from a gap. The platform's whole proposition is that
  insecurity requires an explicit, greppable opt-out; the same standard now applies to the
  gate's own boundary.

  `VerifyNonGoal` is `VerifyCheck`'s sibling, rendered under "not checked here
  (deliberately)" in the listing and `not_checked_here` in the manifest. Every entry must
  end somewhere an author can go — what covers it, or what to run instead — so an omission
  with neither is refused by the suite rather than shipped as a shrug with a schema. A
  second check refuses a profile that both runs and disclaims the same id.

  Seeded with three. **Formatting** is stated as deliberately ungated, with `terp fmt` as
  the command: it already shipped, `--changed` by default and with `--check` written, and
  was reachable only from `--help`. `ruff format .` is the right formatter with the wrong
  blast radius — it rewrites files the current change never touched, and the diff reaching
  review is then part change and part churn, which for a platform whose consumers are
  largely agent-built is a review-integrity problem rather than a cosmetic one. (Measured
  while writing this: 279 of 604 files in this repository would be rewritten, and no
  single line-length reduces it, because different files were written at different widths.
  Gating the whole tree is a deliberate one-time convergence, not a wiring change — which
  is exactly why the decision belongs in the listing rather than in silence.) **The
  generic AppSec classes** — command injection, path traversal, unsafe deserialization,
  weak randomness, secrets-in-logs — name their delegation to ruff-bandit (ADR 0085).
  **Test efficacy** states plainly that `no_empty_tests` checks tests exist, and nothing
  here checks a test would fail if the code were wrong.

  `terp guide module` gains the formatting note, next to the commands an author already
  runs.

- **`no_raw_app_routes` refused the only composition an author reaches for, and named no
  alternative.** A module declares one flat router, which is a deliberate decision and a
  good one: the module's surface is one mounted, one-Policy thing. It is *not* a limit on
  how many routes a module may have — routes can be declared on that one router from any
  number of files — but nothing said so.

  So an author whose `router.py` outgrew the 500-line cap reached for
  `router.include_router(sub)`, met a refusal from a security-adjacent rule, and was left
  with two apparent exits: an escape-hatch marker, or splitting the module. Splitting a
  module splits a `Policy`, a `requires` edge, a nav group and a migration history —
  a large price for a file that got long.

  The rule is unchanged. The failure message now carries the seam (`from .router import
  router` in a sibling file, imported from `router.py`), and `terp guide module` gains a
  "when router.py gets long" section showing it. The recipe is appended to the
  `include_router` case only: a mounted sub-app has no such alternative, and offering it
  there would read as though the mount could be rewritten that way.

  The canonical five files are a required set, not a maximum — which the gate already
  allowed and nobody had written down.

- **`no_hardcoded_credentials` matched identifier names with no view of the value.**
  `TOKEN_ENV = "SOME_API_TOKEN"` is the *name* of a credential; `TOKEN_PATH =
  "/api/v1/auth/token"` is a URL path; `AUTH_TOKEN_FORMAT = "Bearer {token}"` is a wire
  format whose secret part is precisely the part that is not there. All three read as
  leaks, and the only exit was an escape-hatch marker on a security rule.

  The cost is not noise. The escape-hatch budget is the platform's only friction metric
  and its only ratchet, and a rule whose markers are usually nothing teaches a reviewer
  to give the one that is something the same glance. That is how a fail-closed control
  becomes decoration — the failure this rule exists to prevent, one level up.

  Five shapes are now exempt, each a statement about the **value**; the name list is
  untouched, because narrowing it would lose real findings. The enum-vocabulary case
  (unchanged); a name the module itself uses as an environment key
  (`os.environ[TOKEN_ENV]`), which is the module saying in code what the string is; a
  `_ENV` / `_PATH` / `_HEADER` name whose value matches the grammar that suffix implies;
  a `_FIELD` / `_COLUMN` / `_PARAM` / `_REFERENCE` name whose value spells the name
  itself; and a `_FORMAT` / `_TEMPLATE` / `_PATTERN` name whose value carries a
  substitution slot.

  That last one is stated by name for a reason. Deciding it on the value alone — any
  literal with a brace pair or a %-slot is a format — exempts the secrets that happen to
  contain one, and generated passwords and pasted service-account JSON do:
  `DB_PASSWORD = "aB3{xY9}qZ"` goes silently clean, and the literal-format scan does not
  cover it, because that only knows AKIA, ghp_, github_pat_ and PEM headers. The suffix
  costs nothing, because the name is what the author controls.

  Each grammar has to **refuse a password** to qualify, which is a sharper bar than
  "looks plausible": `hunter2` is a valid identifier, a valid header name and a valid
  environment variable name once upper-cased. So the conventions discriminate — an
  environment variable's name is multi-word, a path starts at a root, and a header's
  name is hyphenated *or* one of the registered single words (`Authorization`,
  `Authentication`, `Cookie`) — hyphen-only refused the header an app wiring a client
  actually names. `TOKEN_ENV = "HUNTER2"` is still a finding. Nothing here weakens the
  literal-format scan, which reads every string in the tree whatever name it is bound to,
  so a real key pasted into any of these shapes is still caught.

  Apps carrying `arch-allow-no-hardcoded-credentials` markers for these shapes can drop
  them and shrink their budget.

- **Every generated app shipped unpinned GitHub Actions and an unverified `gitleaks`
  binary.** This repository's own CI pins each action by digest and verifies the gitleaks
  download against a pinned SHA256 before running it. The workflow the template renders —
  the one artifact that reaches every client — did neither: seven actions by movable tag,
  and a `curl … | tar | sudo install` with nothing checking what arrived.

  That is the headline mandate inverted in the place it travels furthest. The unsafe path
  was the default, it was not greppable, it carried no budget entry, and it scales in the
  wrong direction: the more apps, the more copies, each already checked in and rarely
  re-read.

  The rendered workflow now pins every action by digest, verifies the gitleaks download,
  declares `permissions: contents: read` rather than inheriting whatever the client's
  repository defaults to, and checks out with `persist-credentials: false` so no token is
  left readable in `.git/config` by later steps. A generated app also ships
  `.github/dependabot.yml` covering actions, pip, npm (both manifests that pin
  `@terpjs/*`) and docker — pinning without an updater only trades a live supply-chain
  risk for a stale one, and a generated app is long-lived by definition.

  Two checks keep it true rather than true-once. `template-acceptance` now runs `zizmor`
  over the *rendered* workflow, so the artifact a client receives meets the bar this
  repository runs on itself — checking the `.jinja` source cannot see what copier produces
  from it. And a parity test refuses the two gitleaks pins drifting apart, because the
  failure mode is not that the template's digest is wrong, it is that it is silently a
  year old while this repository's moved on.

  `copier update` carries all of it. Both new files are template-owned, so an app that has
  edited neither takes them cleanly.

- **A mis-keyed secret in `environment.schema.json` was silently plaintext, and the gate
  stayed green (`terp verify --only env-seams`).** An app marks a declared variable
  write-only with `"format": "secret"`; that is what routes its value through sealed
  custody instead of storing it in plain records. The plausible mistake is
  `"secret": true` — the deploy side's own interface calls the concept "secret" and its
  authoring API takes `secret=True` — and the deploy side keeps its own field list and
  **drops** what it does not recognise rather than refusing it. So the key left nothing
  behind to disagree with: the variable was stored as an ordinary shared value, the
  manifest read as deliberate, and every check passed.

  That is the platform's central claim inverted. "Insecurity needs an explicit,
  greppable, budgeted opt-out" became "insecurity is a typo, and it is invisible" — in
  the one file that is the seam to the pipeline holding real credentials, written once
  per app and rarely re-read.

  Three checks close it, all in the app's own gate, where the edit happens:

  - **A property field outside the dialect is refused**, `"secret"` by name and with its
    exact fix. `$`-prefixed keys stay legal: they are JSON Schema's own annotation
    convention and the shipped manifests use `$comment` for exactly that.
  - **`format` has a closed vocabulary** — `secret`, `port`, `hostname`, `plain` — for
    the reason `resolvedBy` already has one. A near miss like `"secrt"` is not a weaker
    seal, it is no seal, and an open vocabulary cannot say so.
  - **A credential-shaped name must say which it is.** A variable whose last word is
    `SECRET`, `TOKEN`, `PASSWORD`, `PASSPHRASE`, `KEY` or `CREDENTIAL` — singular or
    plural — and declares no `format` is refused: silence there is indistinguishable
    from a decision.
    `"format": "secret"` seals it; `"format": "plain"` records that this one holds no
    credential — a public key, a sort key. One word, in the file and in the diff, which
    is the standard the platform applies to every other insecurity.


  **Upgrade note.** The dialect is closed, not merely spell-checked: the manifest is
  *authored* as JSON Schema, so an existing app that wrote a standard keyword on a
  declaration — `pattern`, `minLength`, `minimum`, `const`, `examples`, `deprecated` —
  now fails the gate. That is deliberate and is the same finding as `secret`: the deploy
  side has always dropped those fields, so a `"pattern"` on a declaration validates
  nothing and never did. Delete them. `$`-prefixed keys (`$comment`) stay legal.
  Adopting this will find things, and finding them is the point. `terp guide environment`
  carries the recipe.

### Upgrade notes

- **`too_many_attempts` replaces `account_locked` on the wire (ADR 0147).** The
  exception keeps its old name as an alias so an existing `except AccountLockedError`
  still compiles, but the error `code` a client receives changes. That is deliberate
  rather than incidental: a client that says *your account is locked, contact support*
  when the user needs to wait four seconds is showing them a different product than the
  one running. The remaining wait goes to `log_context` and not to the client — telling
  a caller exactly how slowed they are is telling a guesser, who is the only audience
  that can act on it. An application that renders the `code` should map the new one.

- **`OIDCClient` takes the egress seams, not an `http_factory` (ADR 0144/0145).**
  `OIDCClient`, `build_oidc_router` and `build_oidc_module` no longer accept
  `http_factory`; provider calls leave through the egress capability, so a test that
  injected an `httpx.Client` over a mock transport now injects the `sender` (and, where
  a name has to resolve, `resolve`). An app that never passed `http_factory` is
  unaffected, and gains the SSRF denylist, address pinning and bounded reads on the
  provider legs for the first time.

- **A realtime channel no longer closes itself on a payload its guard rejects.** If an app
  relied on `status === "error"` to notice a malformed or drifted payload, that signal now
  stays `"open"` and the reason appears on `error` instead: read the pair, not either half.
  `status` is the connection's verdict; `error` is the last reason of any kind. Nothing needs
  changing for an app that renders `error` when it is set.

## 0.24.0 — 2026-09-17

### Added

- **The gate scans every deployable, not only the mounted one (ADR 0141).**
  `assert_app_clean` took one root, so the code an application could hold to the eighty
  rules was exactly the package `create_app` mounts. Everything else in the repository
  was outside the gate by construction rather than by decision — and the thing that is
  outside is rarely a random remainder. A worker, a publisher, a CLI, a sidecar is
  disproportionately where a credential for a foreign system lives, where a connection is
  opened to a database nobody on the team administers, where a statement is assembled as
  text because the other schema is not modelled, and where the network is reached
  directly because no capability sits between the code and the wire. Those are the exact
  subjects of `no_hardcoded_credentials`, `no_dynamic_sql` and `no_raw_outbound_http`,
  which 0.22.0 had just widened past `app/modules/` on the argument that a security rule
  does not stop at a directory (ADR 0136). It still stopped at a root.

  `check_app` and `assert_app_clean` now take any number of roots. A bare path is still
  an app root on the call's `package`, so every existing call site means exactly what it
  meant. A second deployable is a `ScanRoot(path, package=..., kind=RootKind.COMPANION)`,
  and a project declares its own once:

  ```toml
  [tool.terp.arch]
  app_packages = ["control_plane"]   # more of the app; held to every rule
  companions = ["engine"]            # ships beside it, unmounted
  ```

  **`control_plane` is the case that reaches every app.** The scaffolded shape has had
  two Python packages since it existed, and `assert_app_clean("app", ...)` scanned one of
  them — so an app's permission, operation, event and job declarations have been outside
  the gate in every Terp application ever generated. The template now declares it, and
  the example app is scanned that way in this repository's own gate.

  `terp check` reads that with no flag — which is what lets `terp verify`, whose
  architecture command an app cannot add flags to, pick it up — and the test gate spreads
  the same declaration with `assert_app_clean("app", *declared_roots(), budget_path=...)`.
  One declaration rather than two is not tidiness: the escape-hatch budget is **shared**
  across the scanned roots, so a run that missed a declared root would count its markers
  as absent, read that as a win to lock in, and fail the ratchet.

  Which rules a root is held to is recorded per rule in `RULE_ROOT_KINDS`, in the same
  key space as `GUIDE_TOPIC_BY_RULE` and locked by the same kind of completeness
  meta-test. The line is not "security rules travel and the rest do not": **a rule
  applies to every root when its invariant holds for any Python that ships, and to app
  roots only when its invariant is a property of being a mounted Terp application** — of
  a module, a route, a response, a table, a migration, an event, a job, or the guarded
  session. Sixteen travel. A worker has no route whose response model could be wrong; it
  very much has a hardcoded credential, an f-string `text(...)`, a raw client, a naive
  `datetime` and a frozen dataclass holding a list.

  Two details that are decisions rather than mechanics. A rule the classification has
  never heard of runs **everywhere** — a rule firing where it does not belong leaves a
  file, a line and a fix, while a rule that quietly stops running leaves a green gate
  that proves nothing, and the second failure is the one that needed a security review to
  find. And a marker naming a rule its root never evaluates is now refused on its own
  line: an opt-out that opts out of nothing still reads like a governed exception in the
  budget, which is the same false assurance a scoped-out rule produces.

  `terp check --format json` grows a `roots` array — package, kind, and that root's own
  evaluated-rule inventory — so a green over a companion names the rules it is green
  about. `terp guide package-boundaries` loses the caveat it used to carry about not
  publishing such a run as a Terp Standard claim, because the report no longer overstates
  what it checked. The Terp Standard envelope (`--format check-report`) is unchanged:
  `app-check-report.schema.json` is the standard's shape and grows a field through the
  standard, not through a renderer.

  **Adopting this will fail a repository's gate the first time it declares a companion,
  and that is the point.** Sixteen rules arriving at once over a package nothing has ever
  scanned will find things that were violations the whole time. The fix is the usual one:
  move the code behind the seam, or justify the exception with a marker and budget it.
  No rule was added, so no catalog entry, no spec release and no pin bump: this is eighty
  existing rules reaching code they already applied to in principle, with the scope
  written down instead of assumed (ADR 0122).

## 0.23.0 — 2026-09-16

### Changed

- **A mount is not a cost class, so a rate-limit declaration is keyed by route (ADR 0140).**
  ADR 0138 let a module declare its own cap and keyed that declaration to the module's
  mount, copying how `max_request_bytes` scopes a body allowance. The auth mount is where
  the copy stops holding, and it is the mount the rule was written for.
  `RateLimit.credentials()` is thirty a minute and its justification is entirely about
  cost — a memory-hard hash on the miss paths too, which makes the route the cheapest
  place on the surface to spend the server's CPU. That is true of `/login` and `/token`.
  It is not true of `/refresh`, which reads a high-entropy cookie and rotates it for the
  price of a query, and which `TerpProvider` posts to on EVERY mount to restore a
  session — so its volume tracks page loads, not login attempts.

  Capping all four together rationed ordinary navigation at the rate chosen to make
  password guessing expensive. The end-to-end suite surfaced the mild version, its
  requests all coming from one runner address and its symptoms all looking like missing
  elements on pages that had merely been refused. The serious version is a shared egress
  address, where an office or a VPN exit is one caller and the application stops working
  after thirty page loads between them — the outcome `RateLimit.credentials()` itself
  names as the reason a per-address lockout cannot exist.

  `ModuleSpec.rate_limit` now takes a mapping of mount-relative path prefix to
  `RateLimit`, `"/"` being the mount itself; longest prefix wins, which is the resolution
  the limiter already performed, so this contributes finer prefixes rather than adding a
  second mechanism. Auth declares `/login` and `/token`; `/refresh` and `/logout` fall
  through to the application's general limit, which is still a cap. The SSO mount keeps
  `"/"`, because both of its routes are steps of one interactive sign-in and it really is
  one cost class. A key that is not a path prefix is refused at construction, since
  `"login"` would compose to `/api/v1/authlogin` and protect nothing while reading as
  declared.

- **The generated app's AppSec baseline turns pyflakes back on.** `[tool.ruff.lint]
  select = ["S"]` REPLACES ruff's default set rather than extending it, so naming the
  bandit rules silently switched off the `E4`/`E7`/`E9`/`F` group ruff runs when nothing
  is selected. `F` going quiet took F821 (undefined name) with it, which is a correctness
  rule rather than a tidiness one, along with F401 unused-import and F841 unused-variable.
  The result was a merge bar under which a file could carry a dead import, a dead local,
  or a genuinely misspelled name and pass everything: `terp.arch` answers architecture
  questions and the `S` rules answer security ones, and neither was ever going to look.
  The baseline is now `select = ["S", "F"]`, and both guards that pin it were updated to
  match: the generated app's own architecture test, and the platform's
  `tests/guardrails/test_appsec_baseline.py`, which holds the template to an EXACT
  select list rather than a superset. Dropping either half stays a visible, reviewed
  decision rather than a one-word edit. The excusals are unchanged -- no `F` code is ignored anywhere, and the
  test still refuses any ignore outside the three sanctioned `S` heuristics.

  It costs a fresh app nothing: the example app, which is the closest thing in this
  repository to a generated one, reports zero `F` findings. The platform's own packages
  are a separate matter -- they carry 21, several in CODEOWNERS-protected core -- and
  keep the narrower baseline until those are cleared on their own branch.

- **A published host port is assigned, not guessed (ADR 0134).** The template's dev stack gave
  its published ports in-range defaults, so two checkouts on one machine raced for the same
  number and the second to start lost — to a Compose error that named the port and neither the
  owner nor the remedy. Those ports are now required rather than defaulted: an unassigned
  checkout is refused with `required variable WEB_PORT is missing a value` and the command that
  settles it. `terp docker dev` assigns on demand, so the requirement stays invisible to anyone
  who never learns the command exists — shipping the refusal without that would have made the
  standalone path harder in the act of protecting it. `apps/example` keeps its in-range
  defaults, because the conformance workflow runs that dev stack with no `.env`: one checkout
  on an ephemeral runner, where the collision cannot occur. An in-range default stays legal for
  any app; what is no longer legal is a published port that answers neither question — a bare
  `${VAR}`, which Compose resolves to empty and then reports as a malformed port, naming
  neither the variable nor the fix.

- **The page band is a grid, and spends a second row only when one is earned (ADR 0135).** It
  was a wrapping flex row whose measured promise was that it matched the app header above it,
  and that promise held only while nothing in it was long. A deep trail widened the band until
  it wrapped — no crumb carried `min-width: 0` or an ellipsis, and flex collects items into
  lines using their *hypothetical* sizes, so the wrap always beat the truncation. Once there
  was a second line, `justify-content: space-between` had free space to distribute on it: a
  page that passed a fragment of buttons got them scattered across the full width, and a page
  that passed one cluster got it left-aligned on the row whose only job was to right-align it.
  That second failure was invisible for as long as the band stayed one row, because the left
  group absorbed every free pixel and left `space-between` nothing to do.

  The band now places by area. A page with badges or a lead line already spends a row on them,
  so the action cluster joining them there costs no height — and it buys the trail the whole
  first row, which is what stops a deep trail truncating at all. A page with neither keeps the
  single row and the measurement. Two lines are the same height (`grid-auto-rows: 1fr` resolves
  both to the taller one in a box whose height nobody declared), which costs 81px against the
  token's 48 where content-sized rows would have cost 64 — the price of the second row being a
  line rather than an afterthought. Crumbs may now be cut but never orphaned: both the list and
  its items are `nowrap`, the crumb text ellipsises, and a chevron can no longer be pushed onto
  the next line to point at nothing. The lead line is written as a correction rather than a
  rule — hidden at every width, shown again above the second cutover.

- **A second viewport cutover, and still no third media query.** `--breakpoint-lg` was
  published and never used. The band wants three regions, and the obvious spelling of a middle
  one is an `and` of a min and a max — which reintroduces the epsilon the first cutover
  refuses and needs a negation nested inside an `and` that Media Queries 3 cannot express. So
  the regions are two cutovers applied in cascade order: the narrow case is written
  unconditionally and each cutover corrects it upward. The middle region is what the first
  correction leaves standing when the second does not apply — never named, never queried, and
  so never able to disagree with its neighbours about who owns 768px or 1024px. Both literals
  stay gated against the tokens they mirror.

### Added

- **A `NOT NULL` column added to an existing table must back-fill the rows it meets
  (`not_null_columns_are_backfilled`).** Autogenerate writes
  `add_column(sa.Column('rank', sa.Integer(), nullable=False))` for a new non-nullable
  field, and that is the one line of a generated revision whose correctness the
  generator cannot judge: the statement succeeds against an empty database and fails
  against one that holds rows, because every row already there needs a value the
  statement never supplies. What made it worth a rule rather than a paragraph is where
  the failure lands. Every migration test upgrades a *fresh* scratch database — the
  reversibility test inserts nothing, the drift check inserts nothing — so the revision
  passes the suite, passes review, and then fails on the first environment with data,
  which is production, months after the commit that wrote it. The generated header says
  "please adjust!", and that is the single instruction in the file no gate could read.

  The check reads `upgrade()` only, and only `add_column`: `create_table` meets no
  rows, and neither does a column added to a table the same `upgrade()` creates, so
  both stay clean without a marker. Every spelling of the statement is covered — the
  direct call, a `batch_alter_table` block, and the keyword forms (`column=`,
  `table_name=`), because a safety net a keyword can switch off is not one — and a
  table name that is not a literal is read as one that may hold rows, since the
  populated table is the case the rule exists for. A
  `server_default` settles it; where no literal default is right, expand/contract
  across two releases does. `terp guide migrations` now carries the recipe, and
  `terp guide not_null_columns_are_backfilled` carries the decision path.

- **`Text` gains an emphasis step, which `tone` never had.** Every tone is a move *away*
  from the reader — `muted` and `subtle` recede, and the third option is not receding —
  so secondary copy was covered and the opposite case had nothing. That case is just as
  common: the number a stat card is about, the value in a definition row, the one word
  in a sentence carrying it. With no step for it the reach is for `size`, which says
  "this is bigger" when the thing meant is "this matters", and under the layout contract
  a screen cannot fall back on rendering a heading of its own either.

  `weight` takes `"normal" | "medium" | "semibold"` and reads the `--font-weight-*`
  tokens the sheet already publishes, so this exposes an axis the design system had
  rather than inventing one. It stays separate from `tone` because they are different
  things and they compose: a `medium` `muted` label above a `semibold` value is an
  ordinary pairing. `bold` is deliberately absent — body copy that needs 700 is a
  heading wearing a disguise.

  The base rule still states no `font-weight`, so a `Text` that asks for nothing keeps
  inheriting exactly what it inherited before the axis existed and no existing screen
  re-renders. (`tone`'s own doc comment called itself "ink weight", which was confusing
  before there was a weight and wrong once there is; it now says ink tone.)

- **A frontend unit-test seam, and a `frontend-tests` check that runs it.** A generated
  app had two frontend layers and no third: the type checker, and the Playwright suite in
  `conformance/`, which needs a running stack and answers "does the app work". Nothing
  ran the layer between them. So presentation logic — an empty state, an error branch, a
  formatter, a plural rule, a column definition — had nowhere to be tested that CI
  executes, and the choice was Playwright-against-a-live-backend or nothing. The
  `test-adequacy` assurance lane composed nothing for the frontend for the same reason:
  there was nothing to compose.

  The template now ships `vitest.config.ts` (jsdom, because in an app most of what is
  worth unit-testing renders), a setup file that registers the jest-dom matchers and
  cleans up between tests, a `test` script, and the four devDependencies behind them —
  the same versions this repository's own frontend packages use. `terp verify` runs it in
  `full` and `release`, conditional on the app declaring the script: an app rendered
  before the seam existed skips with a note rather than turning red on upgrade, while an
  app that declares a suite it cannot run is a failure, because that is the state worth
  catching. The check files under its own `frontend-tests` category rather than `build`,
  so a driving tool groups a failing test with test results instead of with compile
  errors.

  `terp new module` writes the view's first test beside the view, for the reason the
  backend test package is already written in the same breath (ADR 0119): a module whose
  default shape has no test owes a debt nobody mentioned. It asserts both sides of the
  empty state — the marker present and no rows — so wiring a real endpoint makes it fail
  honestly rather than keep passing against a list that never filled.

- **`terp ports` — one machine-scoped ledger for host ports (ADR 0134).** `assign`, `show`,
  `list` and `release` over a per-machine record, with assignment and publication as a single
  call: the pair is written beside the compose file that reads it, and `workbench.json` decides
  the names. A checkout that already publishes an answer is *adopted* rather than rewritten —
  the pair is recorded so no other checkout is handed it, and the file is left alone. That
  predicate is explicit because the first cut did the opposite: it wrote its own managed block
  into the same `.env` a workbench writes, and Compose takes the last definition of a name, so
  the two agreed only until either changed its mind and then the reader watched one port while
  the stack published the other. One definition, owned by whoever wrote it. `unmanaged` is left
  alone, `list` names a claim whose checkout is gone, and no `.env` ever carries a second
  definition of a name this command owns.

  A workbench still keeps its own assignment, so two authorities over one resource remain —
  what is now guaranteed is that they cannot diverge silently. The ledger only knows a checkout
  `terp` has been run in.

- **`PageActions` takes `secondaryActions`, and the cluster follows the viewport.** Supporting
  actions drop to icons alone in the middle region and fold into the overflow menu below the
  first cutover, above the page's own rare and destructive items. The primary action keeps its
  label at every width: it is the one thing the page is for, and a glyph or a menu line makes
  the main act of the screen a guess or a second tap. Folding an action into a menu needs it to
  be a description rather than an element — by the time a caller hands over a `<Button>` the
  label is inside someone else's tree and can only be shown or hidden — so the new prop takes
  the same tuple shape `overflow` already does. The existing `secondary` node is unchanged, and
  is now documented as the form that cannot follow the viewport.

### Security

Findings from a security review of the platform, each the same shape: a control that
reads as complete and stops one layer short of the case that matters.

- **Four security rules scanned nothing outside `modules/` (ADR 0136).**
  `no_hardcoded_credentials`, `no_dynamic_sql`, `no_raw_outbound_http` and
  `no_manual_table_schema` all opened by skipping every file no `modules/` path segment
  covered. The line reads like a package filter — it even takes `package` — but the
  helper behind it ignores that argument, so in an application the composition root, any
  shared helper, and any sibling deployable (a worker, a publisher, a CLI) were exempt.
  Those are the places a raw HTTP client is actually reached for, a bootstrap credential
  is actually written, and SQL is actually assembled by hand.

  Inside this repository it was worse: the suite that runs the consumer harness over
  every shipped capability asserts `check_app(cap_root) == []`, and no capability path
  contains `modules/` — so for these four rules the assertion passed over an empty file
  set. The harness had gone further than silence; three of its own tests asserted the gap
  as intended behaviour ("The rule follows app-module scope, not arbitrary helper
  files"). Those now assert the opposite, and each widened rule pins a violation placed
  outside `modules/`.

  **Adopting this release will fail some gates, and that is the point.** Everything it
  newly reports was always a violation of a rule the app declared it was holding itself
  to. Widening found four real cases here immediately, each escaped by proof rather than
  by narrowing the rule: the egress client is the seam the rule names, its `ssrf.py`
  resolves names in order to *check* them, the OIDC client speaks a protocol to an
  operator-configured endpoint, and the example dev seed password is meant to be
  published. Expect the name-shaped rule to produce false positives at the new reach —
  `token_type = "bearer"` is an OAuth 2.0 response field, not a secret — and answer them
  with a justified marker under the budget, which is what the governed opt-out is for.

- **The idempotency key scoped on `Authorization` alone.** Correct only while every
  authenticated route is bearer-authenticated. A route that authenticates by **cookie**
  sends no such header, so two callers hashed to one store key — and on a route with no
  body and no query, which is exactly the shape of a refresh endpoint, the request
  fingerprint matched too. The second caller to present a given `Idempotency-Key` was
  then served the first caller's stored response, which on that route is an access
  token. The key now folds in the `Cookie` header as well.

- **Two registry resets that disable a control were public API (ADR 0137).**
  `reset_scope_predicates` and `reset_object_authz_predicates` clear, in one call, the
  row-visibility predicates (the tenant filter) and every registered per-row write
  policy. No exception, nothing in the log: reads start returning rows they used to hide
  and refused writes start succeeding, with every architecture rule still passing. Both
  now live behind `terp.core._internal`, where `no_internal_imports` refuses a module
  import — the protection `allow_session_writes` has always had for the write chokepoint.
  The secrets call-site reset stays public: it is a registered per-app runtime seam, and
  resetting it makes decryption fail closed rather than open.

- **Nothing said the throttle store was per-worker.** The idempotency store has had a
  production warning for exactly this, on the argument that a promise quietly becomes
  false on the second replica. The throttle store carries two promises of that shape —
  the request rate limit and the per-account failed-login lockout — and had no such line,
  so N workers silently enforce N times the allowance. A five-attempt lockout becoming
  5 x N is the control least able to afford a silent multiplier.

- **`trusted_proxy_hops=0` behind a real proxy is a silent outage.** Zero is the only
  safe default, since an undeclared `X-Forwarded-For` is attacker-supplied. But left
  there behind a front proxy, every caller resolves to the proxy's own address, so the
  rate limit and every per-caller control become one bucket for the whole deployment that
  a single visitor can exhaust for everybody. The symptom is intermittent 429s under
  ordinary load, which reads as a limit set too low — raising it removes the symptom and
  keeps the bug. `ClientIpMiddleware` now says so once per process, and only when a
  request actually arrives carrying the header while no hops are declared, so a directly
  exposed app never sees it. The project template, which ships the proxy, declares
  `trusted_proxy_hops=1`.

- **JIT provisioning had no statement of whose identities it accepts.**
  `allow_provisioning=True` gated on a *verified* email, which checks the claim rather
  than who may hold one: point an app at a multi-tenant IdP — an app registration left
  open to any directory — and every gate still passes for an account nobody in the
  deployment has heard of. `FederatedIdentityService` now takes `allowed_email_domains`
  or a `provision_allowed` callback; both apply when both are given, matching is exact
  rather than by suffix, and production refuses `allow_provisioning=True` without one at
  construction rather than at the first stranger's login.

- **A mount that verifies credentials declares its own rate limit (ADR 0138).** Every
  route ran under the general limit, whose 240/minute default was sized for traffic where
  a request costs a query. A credential endpoint costs an Argon2 verification,
  memory-hard on purpose — and on the miss paths too, because an unknown subject must
  cost the same as a wrong secret or the timing enumerates accounts.
  `ModuleSpec.rate_limit` is the rate twin of `max_request_bytes`: auth and SSO declare
  `RateLimit.credentials()` (thirty a minute per caller), so installing the capability is
  the whole wiring. A module may tighten its mount and never exempt it.

- **OIDC provider reads were unbounded.** Discovery, JWKS and the token exchange were
  read with no size cap, so a hostile or merely misconfigured issuer could answer a login
  with a body as large as it liked and take the worker's memory with it — the timeout
  does not help, because the connection is never idle. All three are now streamed against
  `MAX_RESPONSE_BYTES` and refuse redirects explicitly.

- **`OwnedMixin` gates writes; nothing shipped the matching read filter.** The trait's
  own docstring has always said so — a post-load boolean cannot paginate a list, so
  visibility needs a row-scope predicate keyed on `owner_id` — and left writing that
  predicate to the app. An exercise left undone reads exactly like a control that is
  present, which is how the files capability came to describe itself as an "owner-scoped
  admin router" while `GET /`, `GET /{id}` and the download stream returned any file to
  any caller who cleared `ADMIN`. `register_owner_read_scope()` is now that predicate,
  one composition-root line, and the files docstring says plainly which half it has.

  Opt-in rather than the default, because it narrows what an already-authorized caller
  can see: a deployment whose administrators are meant to see each other's rows would
  find its screens quietly emptied by an automatic version. Unowned rows (written by a
  job, a migration, a seed) stay visible to everyone, matching the write gate, which does
  not restrict a row with no owner to protect; an actor-less read is not narrowed either,
  since there is no self to scope to and narrowing to nothing would make background work
  read an empty database rather than fail.

- **`SecurityHeaders` declares `Cache-Control: no-store`.** An API that mints bearer
  tokens was saying nothing about caching, leaving it to every intermediary's heuristics.
  Applied with `setdefault` like the rest, so a route that has already answered the
  question keeps its answer.

- **Who can reach what is pinned now, not merely reportable (ADR 0139).** The access
  graph has replayed enforcement since ADR 0121 — every allowance in it is `decide`'s own
  answer, from the function the kernel guard runs — so the platform could always *say* who
  may reach what. What nothing did was notice when the answer changed, and a widening is a
  one-line edit: a `Policy` moving from a named permission to a role tier, a
  `require_permission` dropped off a route, an endpoint added under a public mount, a
  role's rank changed. Each leaves every other gate green.

  `terp inspect access --format surface` renders the authority claim — the ladder, each
  permission's floor, and per module its policy plus each endpoint's requirement, grants
  and per-rung outcome — and the new `authz-surface` check diffs it against a committed
  `authz-surface.json`, reporting each difference as the change a reviewer has to approve
  ("requirement 'role:admin' -> 'viewer'", "now reachable by ['viewer']", "NEW endpoint —
  nothing has reviewed what it requires"). In `full` as well as `release`, because a
  widening is a merge-bar question.

  Adoption is one command and one commit; an app with no baseline is skipped with a note
  naming it, the shape `api-docs-drift` settled on, so upgrading never turns a gate red
  for a feature nobody wired. **Regenerating is not a fix** — the writer is a separate,
  explicit command and never a `--fix`, because the baseline is a review artifact and the
  diff belongs in a pull request where somebody says yes. `apps/example` adopts it, so the
  artifact is exercised by the suite rather than described by it.

- **The dependency audits moved into the `full` profile**, and **`secret-scanning` joined
  the release profile** as this toolchain's realisation of the standard's new required
  lane. The audits were release-only on the argument that advisory databases move
  independently of the code — right about the merge bar, wrong about the profile, because
  a consumer's CI runs `full`, so a known-vulnerable dependency reached nobody until a
  release someone remembered to cut. Secret scanning reads the object graph rather than
  the working tree, which is the half `no_hardcoded_credentials` cannot be: a credential
  committed and later removed is gone from the tree and still in the history. The
  generated CI gains a full-depth checkout and a `gitleaks` step.

### Fixed

- **The oversized-file seam proposal could name a cut that does not hold.** The message's
  value is that it hands the author the group to extract rather than a number, and its
  promise was that moving the named group leaves no dangling name behind. That promise was
  computed from a graph of top-level definitions alone, which is blind to three things:
  a name bound by tuple unpacking (`MIN_LEN, MAX_LEN = 1, 200`), a name bound inside a
  top-level `try` or `if TYPE_CHECKING` block, and a reference made from a module-level
  statement such as a registration call. A group reading one of those looks perfectly
  isolated in the graph while being pinned to the file in fact, and the author who follows
  the suggestion lands two modules importing each other -- the exact outcome the rule's own
  docstring says is worse than the bare cap.

  A candidate now survives a second reading of the whole file before it is proposed: the
  names the module binds anywhere (blocks and unpacking included) and the definitions named
  by module-level statements both disqualify it. The next independent group is named
  instead, and where none is, the message carries the cap alone -- which was already the
  documented behaviour for a file with no seam, now applied to the case where the seam is
  only apparent.

- **A shared `UiText` constant had no JSX-body spelling, and the refusal did not say so.**
  `<Trans {...DESCRIPTOR} />` is rejected by `locale-catalogs-complete`, correctly: the
  catalog is inventoried statically and a spread carries no attributes to read. But one
  descriptor used by two screens is an ordinary thing to want, and the message said only
  that static `id` and `message` attributes are required -- which reads as "do not share
  the constant" rather than "share it through the resolver". The sanctioned form was
  already exported and already used by this package's own components; it was simply named
  nowhere, in no message and no doc. The refusal for a spread now names it: `useUiText()`
  in the component, then the resolved constant where the copy goes. Every other
  non-static shape keeps the original wording, which is accurate for it.

- **`terp upgrade --check` recommended a re-render it never checked was runnable.** The
  provenance test behind that recommendation was a line scan for a `_commit:` key in the
  copier answers file. That is the first of the three things `copier update` needs, and it
  was the only one anything asked about: nothing checked that the recorded ref still
  resolves in the template the app was rendered from, or that the destination is a git
  checkout at all. Tags do get pruned, and an app unpacked from an archive carries the
  answers file without the history — so a confident seven-step recipe could die at its own
  step 3.

  The second-order effect is worse than the bad suggestion, and it is what makes this worth
  a check rather than a caveat. The two recipes are deliberately mutually exclusive, so a
  false positive does not merely print one unrunnable step: it **withholds the hand-pin
  recipe**, including the step that says to pin `@terpjs/*` in *every* manifest that
  declares one rather than only `frontend/package.json`. A stale `conformance/package.json`
  is precisely what that step exists to prevent — so the command anticipated the failure in
  a parenthetical and then withheld the line that prevents it. 0.21.0 set out to make this
  command followable in order; this was the hole left in that fix.

  Both new checks are local, and both rule a re-render out only on certain evidence —
  because reading "could not check" as "missing" would trade the old false positive for a
  false negative and send working apps to hand-pinning instead. So an app below its
  repository root is still a checkout (it has no `.git` of its own and updates fine), a
  template directory that is no repository is not a pruned tag (git declines that question
  rather than answering it), a remote `_src_path` is left alone because the answer needs the
  network, and a git that will not run settles nothing. When a re-render genuinely is ruled
  out, the scaffolding report stops offering `copier update` as well, and says which of the
  three obstacles it hit.

- **`NO_ACTION` was documented in a way that invited the opposite of what it does.** `terp
  guide references` described the five actions with `NO_ACTION` as "the database takes none;
  something above it owns this lifecycle", and then listed two consequences worth knowing —
  both of them about migrations and schema drift. Neither is the runtime one. A foreign key
  with no referential action is still enforced: `NO ACTION` and `RESTRICT` differ in
  deferrability, never in whether the parent delete is refused. Read literally, the old
  wording invited a reader to choose `NO_ACTION` for a service-owned lifecycle and expect a
  hard delete of the parent to succeed, and it will not.

  The guide, `AGENTS.md` and ADR 0133 §3 now say that `NO_ACTION` means the database takes no
  *corrective* action rather than that it stands aside, and they name the runtime consequence
  instead of leaving it to be discovered: `BaseService` turns the refusal into the uniform
  409 `ConflictError`, the same envelope as any other integrity conflict, and the service
  cascade the same guide recommends runs in `_after_write` — before the parent row is
  deleted, which is exactly what makes that ordering work. No behaviour changed. The
  soft-delete half of the guide was already precise about this; it was the hard-deletable
  parent the wording misled on.

## 0.22.0 — 2026-09-10

### Added

- **A stored reference now declares what a delete of its target does, and the platform
  does not pick for you.** Terp already answered two of the three things that can happen
  to a row somebody points at: concurrent change is covered by the mandatory OCC
  `version`, and key change cannot happen at all, because `BaseTable` mandates a UUID
  surrogate primary key. Deletion of the target was not covered, and the gap had a
  particular shape: every foreign key has a referential action whether or not anyone
  chose one, so a bare
  `invoice_id: uuid.UUID = Field(foreign_key="invoice.id")` is indistinguishable from a
  considered decision that the database should do nothing. The platform's own single
  foreign key was the clearest example — undeclared, with nothing recording whether that
  was deliberate.

  The sharper finding is that the gate already shipped could not see this either. The
  generated template's migration-drift test runs against SQLite, and Alembic
  compares foreign keys by a signature including their referential options **only** when
  the backend reflects those options. SQLite reports none, so it silently falls back to
  the option-less signature: every generated app has been running a green drift check
  that proves nothing about referential behaviour. That is fixed below, and it is the
  reason this rule exists rather than a tidier catalog.

  What the rule does **not** do is pick an action, and that is deliberate. Across a large
  application on the same stack — SQLModel over SQLAlchemy and Alembic, not a Terp app —
  the three actions appear in comparable volume: roughly 40% `CASCADE`, 30% `RESTRICT`,
  28% `SET NULL` over some four hundred declarations. No default would have been right,
  which is why what ships enforces the decision and never the choice.

  `terp.core` now ships `Ref` and `OnDelete`. `on_delete` is a **required keyword**, so
  a reference with no decision is a `TypeError` where the model is defined rather than a
  review finding somebody has to notice:

      class InvoiceLine(BaseTable, table=True):
          invoice_id: uuid.UUID = Ref("invoice.id", on_delete=OnDelete.CASCADE)

  All five SQL actions are accepted and the rule enforces only that one was *named* —
  `CASCADE` for a part of its parent, `RESTRICT` for something the parent must not
  vanish underneath, `SET NULL` for a pointer allowed to go slack. `OnDelete.NO_ACTION`
  is a full answer ("the database takes none; something above it owns this lifecycle")
  and deliberately emits **no** `ON DELETE` clause, for two reasons: a database reports
  its default action as absent rather than as those words, so emitting the literal would
  make every model-versus-database comparison report drift on that constraint forever;
  and adopting the declaration therefore costs **no migration**. The DDL is unchanged;
  what changes is that the source says the silence was chosen.

  The rule also refuses an action that **cannot fire**. `SoftDeleteMixin` makes a delete
  a stamp — `deleted_at` is set and the row stays — so no `DELETE` ever reaches a
  constraint pointing at it. `CASCADE`, `SET NULL` and `SET DEFAULT` against such a
  target are therefore all dead code, `SET NULL` most painfully: it does not fire, so the
  children keep a live, non-null pointer to a row the read scope now hides from every
  query, and the reference reads as broken rather than absent. `RESTRICT` and `NO_ACTION`
  stay available, and the reason is not that they are passive — it is that they only ever
  described the hard-delete path no request can reach, so they promise nothing that fails
  to happen. Declare one of those as the backstop and cascade the stamp from the owning
  service, which is the only layer that can see it.

  Two halves, as usual, and they see different things: the `terp.arch`
  `references_declare_delete_behaviour` rule reads the source, so it is the only one
  that can tell a chosen `NO ACTION` from an unchosen one, while
  `terp.core.assert_references_declare_delete_behaviour` audits live `MetaData`, so it
  sees foreign keys in spellings no source scan reaches. The audit is a function you
  call where the model set is known, deliberately not an unconditional `create_app`
  check: `SQLModel.metadata` is process-global and accumulates every table any test ever
  declares, so one ad-hoc test model with a bare foreign key would fail an unrelated
  later test. Recipes: `terp guide references`. See ADR 0133.

- **`terp guide append-only`**, for the immutability guarantees that already shipped and
  were not written down anywhere an author would find them. `BaseService.append_only`
  refuses every post-insert write at the audited chokepoint; the topic states what it
  covers, what it does not (it is a property of the service, not a database grant, and
  it is all-or-nothing per table — "editable until posted" is still your own code), and
  sets it beside its neighbours so the choice is legible before someone hand-rolls the
  wrong one: `@read_only` for a route, `SoftDeleteMixin` for a row that survives its own
  delete, `OnDelete.RESTRICT` for a row that blocks another's, `BaseUpdateSchema` for
  the concurrent writer.

- **`routeFieldErrors` is public**, and `terp guide forms` now says where a field-level
  error comes from. The loop had been closed since 0.21.0 and was invisible from the one
  place an author looks: `ApiError.fields` carries the envelope's per-field reasons keyed
  by dotted path, ready for `Field`'s `error` prop, and the forms recipe described the
  failure as `ApiError ({code, status, requestId})` — omitting the field that does the
  work. Its own example used an `errors.number` it never explained. A reader following
  that recipe concludes the seam does not exist and falls back to a generic toast for every
  rejected field, which is exactly what was reported.

  The recipe now names `fields`, shows the mapping end to end, and hands over the helper
  the packaged admin forms already used. `routeFieldErrors(error, rendered)` splits a
  failure into what this form can show and whether anything was `leftover` — and that
  second half is why it is worth shipping rather than describing. The naive version, "if
  `fields` is non-empty, set them and return", has a hole that stays invisible until it
  happens: a reason naming a field the form does not render sets state nobody reads *and*
  suppresses the toast on the way out, so the user presses Save and nothing appears at
  all. It was private pending a consumer outside `admin/`; an app wiring `fields` into its
  own forms is that consumer.
- **A UUID seam, because the browser's own is secure-context-only.** `crypto.randomUUID`
  is the clipboard trap again, one API over: `lib.dom` declares it unconditionally on
  `Crypto`, it exists only in a secure context, so on a plain-http origin the call is a
  **synchronous** `TypeError`. TypeScript reports nothing, and neither does CI — localhost
  *is* a secure context, so the entire class is invisible to the type checker, to review
  and to the test suite at once, and surfaces only in a deployment.

  What makes it a seam rather than a lesson is that the platform routes apps into it. The
  idempotency capability's contract is a **client-generated** `Idempotency-Key`, so an app
  adding retry-safety reaches for exactly this method — and the topology it breaks in is
  the one Terp ships: the compose files publish plain http, so any deployment reached by
  hostname is an insecure context. The recipe asked for a key and never said how to make
  one; it does now.

  `randomUuid()` from `@terpjs/react-core` uses the native generator where it exists and
  assembles the same v4 from `crypto.getRandomValues` — which is *not* secure-context-gated
  — where it does not, so the entropy is identical and only the assembly moves. There is
  deliberately no `Math.random` path: a UUID standing in for an idempotency key is a value
  a collision corrupts, and quietly degrading it to keep a call site quiet is the "it
  worked" the clipboard seam exists to refuse. With no `crypto` at all it throws
  `RandomUuidUnavailableError` rather than inventing one.

  Paired with `frontend/no-raw-random-uuid`, which refuses any access to
  `crypto.randomUUID` in app code — the member expression rather than only the call, since
  `const gen = crypto.randomUUID` is the same broken binding a line earlier, and the
  `window.`/`globalThis.`/`self.` prefixed, computed and destructured spellings with it.
  `crypto.getRandomValues` is untouched: it is not gated, it is not this defect, and the
  seam is built on it.

### Fixed

- **`assert_migrations_match_models` now documents the one thing it cannot see.**
  Autogenerate compares foreign keys by a signature that includes their referential
  options only when the backend reflects those options. PostgreSQL does; SQLite does not
  report them at all, so against a SQLite scratch database Alembic falls back to the
  option-less signature and an `ON DELETE` clause that changed — or was never chosen —
  is invisible. The generated app template runs that check against SQLite, so its drift
  test was silently not covering referential behaviour. The docstring says so now, and
  the template gained `test_references_declare_delete_behaviour` beside it, which reads
  the declaration on the models and needs no database at all.

- **The page band was three rows whenever a page had a description.** `Page` promises
  "badges and description sit after the title and actions at the right edge, all on that
  one line", and the sheet shipped the opposite. Measured in Chromium at 1024px, with a
  description too long for the space left beside the trail: a **76px** band instead of the
  header's 48, the `h1` pushed to the very top of it, the description **the full width of
  the band** on a line of its own, and the action cluster on a third.

  The description already declared `min-width: 0`, `overflow: hidden` and
  `text-overflow: ellipsis`, so the truncation looked wired — and none of it could ever
  run. Flex collects items into lines using their **hypothetical** main sizes and only
  then shrinks what is already on a line, so an `auto` basis wrapped the box before any of
  those three declarations got a chance; having reached a line of its own, it then had room
  and never ellipsised. `Card` hit exactly this and fixed it in 0.19.0 (`card-heading` is
  `flex: 1 1 0`); the page band kept the broken shape one component over. Both the heading
  and the lead line now declare a zero basis, which puts all three on one 48px row with the
  description ellipsised, and `styles.test.ts` records the measurement on both sides.

- **`DataView` asserted a result count while it was still loading.** The footer computed
  its range from a `totalCount` that started at `0`, so a fresh view read "0–0 of 0
  results" directly underneath its own five-row loading skeleton: a count stated with
  authority, beside a placeholder admitting there is no data yet, and wrong as often as
  not. A failed query showed the same thing, having been told nothing at all.

  `useDataViewQuery` now reports `totalCount` as `number | undefined` — unknown before the
  first answer, and unknown again after a failure, rather than a number carried over from
  a previous success. The footer renders no range and no pager while it is unknown, and
  keeps its box, so nothing moves when the count lands. This is the distinction
  `Resource.total` drew in 0.17.0 ("unknown is a real answer and must not render as zero"),
  one component over.

## 0.21.0 — 2026-09-10

### Added

- **The gate asks whether the app it just passed would boot in production.** Friction
  reported from a full upgrade of an app with background work: `terp verify --profile
  full` printed `profile full is green` on a tree whose production boot was already
  refused, and the only reason anyone noticed was that they had read the release notes
  and then run `terp jobs list` on a hunch.

  Three of the platform's boot refusals are decided entirely by what the control plane
  declares — an unsafe security config, a password policy with no strength floor, and
  background work naming no actor to stamp its writes with. Outside production each of
  them logs a warning and keeps booting, deliberately. Nothing sat between the two
  behaviours, so an app could carry an unqualified green through review and into a
  deployment that refuses to start, with every surface agreeing because none of them had
  a question about it.

  `production-readiness` now runs in all three profiles, beside `deploy-safety` and for
  the same reason one layer in. It reads the declared plane without building the app —
  one module import, no database — and reports all three refusals prefixed by which half
  declared them. The audit refusal is excluded on purpose: it turns on
  `create_app(audit_sink=...)`, a runtime argument the check cannot see, and a check that
  pretended to cover it would be worse than the honest gap. A tree with no
  `control_plane/` package skips with a note. See ADR 0128.

- **The job actor has a conventional address, so declaring background work no longer
  means hand-rolling its delivery.** ADR 0125 established that a declared job names the
  actor its writes are stamped with, and refused a platform-wide sentinel — rightly,
  because an FK-less constant resolves to no principal anywhere. But a decision about the
  default left the delivery to every app, and the delivery is not a free choice: the id
  belongs to a service principal in a particular database and one image runs against
  several, so it cannot be a source constant. Every app that declared a job wrote the
  same block — read a variable, parse a UUID, raise something useful when it is absent,
  thread it into the control plane.

  `Settings.JOB_SYSTEM_ACTOR_ID` is now a typed `uuid.UUID | None`, and `create_app`
  fills an unset `ControlPlane.job_system_actor_id` from it before the production refusal
  is read. An explicit field still wins. Unset in both places is unchanged: production
  refuses, development warns. This is an address, not an exemption — a variable nobody
  set supplies nothing. Declare it in `environment.schema.json` and
  `production-readiness` accepts the declaration, because a production principal's id is
  the last thing a gate's environment would hold. See ADR 0129.

- **The generated `AGENTS.md` teaches the rules that refuse a boot, and is gated against
  them.** The template's rulebook went seven releases without a word about the operations
  catalog or the job actor — the two things that would break an upgraded app's boot. It
  was not stale relative to the template; it was byte-identical to the template's own
  copy for that whole span, which is why nothing caught it. The only staleness anything
  checked was an app's copy against the template's.

  It now carries the operations catalog and its two halves, the job actor and where it
  comes from, that a module owes tests, the four production refusals a control plane can
  carry, the clipboard seam, the outbound-HTTP capability and `emit_disclosure` — and the
  `terp dev` line stops teaching 8000 and 5173, three releases after those ports moved
  into the range Terp owns. Two tests hold it there, both derived rather than hand-kept:
  one calls the platform's declaration-decided refusals and requires every identifier and
  sanctioned constructor they name to appear in the rulebook, and one compares the
  rulebook's guide-topic index against the CLI's registry. See ADR 0131.

- **An app's own operations live in a file no upgrade rewrites.** ADR 0126 set out to
  make the operation catalog need no edit on an upgrade, and the mechanism delivering
  that handed out a merge conflict in the very file the promise was about:
  `control_plane/operations.py` is template-owned, and the template's own docstring told
  authors to declare their operations there. One file, two halves, opposite ownership —
  so every `copier update` conflicted in it for any app with routes of its own.

  The app's half is now `control_plane/app_operations.py`, seeded once and never
  rewritten, exporting a typed `APP_OPERATIONS` the catalog splats beside the capability
  sets. Existing apps adopt it by moving their `OperationDefinition` constants across;
  nothing breaks until they do. See ADR 0130.

### Fixed

- **`terp upgrade --check` printed a recipe that could not be followed in the order it
  was printed.** Steps 2 to 4 edited the pins and ran both installers, which dirties the
  tree, and the re-render below them refuses a dirty tree — so the recipe's own earlier
  steps made its last step impossible, and following it meant stashing halfway through.
  The pin edits were also work the re-render does: the template owns `pyproject.toml` and
  both npm manifests, so a re-render writes every one of those pins itself.

  There is now one ordered sequence instead of a recipe plus a postscript, and which one
  you get depends on whether copier can run at all. An app with a recorded answers file
  is told to read the notes, clean the tree, re-render, resolve, sync **once**, confirm
  and verify; an app without one gets the hand-pin recipe, and only it does. The recipe
  names the two conflicts that arrive on every re-render and says which side wins, and it
  says what a containerised dev stack needs — a rebuild, not a reload.

  The scaffolding-drift report also stops asserting what it never checked. It said a
  release's fix to any template-owned file "is still waiting here" and named `AGENTS.md`
  as the example, which was a false alarm on an app whose `AGENTS.md` was byte-identical
  to the template's. Rendering and diffing is not available to that command — the
  template does not ship inside the CLI wheel — so the fix is the claim rather than the
  mechanism.

- **The lockstep gate reads the app's declared pins, not only its environment.**
  `platform-install` asked two different questions: for the frontend it held every
  manifest's declarations against the platform version, and for the backend it compared
  the installed distributions only against each other. So a tree whose `pyproject.toml`
  asked for one release over an environment installed at another was internally
  consistent and passed — a verdict about packages that are not the packages that will
  run, which is exactly what the check claims to refuse.

  Two ordinary routes there: someone repins and has not synced yet, which is the middle
  of every upgrade; or a container bakes the packages into its image and bind-mounts the
  source over them, so new code reloads against old libraries and dies on an import
  nowhere near its cause. The backend half now also reads `pyproject.toml` — both
  `[project]` dependencies and every dependency group, because `terp-arch` lives in the
  dev group and it is the gate itself. A requirement with no specifier is left alone:
  that is a workspace member or an editable install, where the manifest is not where the
  version lives.

- **A boot session check that gets no answer says so, instead of rendering nothing.** The
  bootstrap issues `POST /api/v1/auth/refresh` before anything renders, and a fetch to a
  dead proxy target does not fail — it hangs. So the promise never settled, `loading`
  stayed true for the lifetime of the page, and `RequireAuth` rendered its `pending`
  slot, which defaults to nothing: a blank page, an empty `#root`, three console
  messages, zero errors and zero warnings.

  The boot requests now carry `AbortSignal.timeout(BOOT_REQUEST_TIMEOUT_MS)` — boot only,
  because a file upload legitimately runs longer than any timeout that would help here.
  And there are three states where there were two: `AuthSession.unreachable()` is true
  when the check got no answer at all, a resolved response including a 401 is an answer,
  and `RequireAuth`'s new `unreachable` slot does *not* default to nothing. A login form
  that cannot possibly succeed is the wrong answer to a stopped backend. See ADR 0132.

  `AuthSession` gains a required `unreachable()`, so an app that hand-rolls its own
  implementation of that interface — a test double, most likely — adds one method
  returning `false`. Nothing that goes through `TerpProvider` is affected.

- **A readiness probe against the dev server stops answering for a dead API.** Vite
  serves `index.html` for any path it does not proxy, and serves it with a 200. Only
  `/api` was proxied, so `GET /health/ready` on the web origin — the address in the
  developer's browser, and the first thing anyone reaches for when a page comes up
  blank — answered success with a page body while the backend was down. `/health` joins
  `/api` in the proxy table of both the template's dev server and the reference app's.

## 0.20.0 — 2026-09-08

### Added

- **A capability publishes the operation set its routes declare, so a release that adds
  a route no longer refuses a mounted app's boot.** Friction reported from upgrading an
  app onto 0.19.0. A capability declares its operations inside its own package and the
  app folds them into the one `OperationCatalog` its control plane owns — but it did
  that by naming each operation, which makes the app's control plane an inventory of
  somebody else's router: a list of facts the app neither owns nor can see change. When
  ADR 0121 added four routes to `access`, every app that had named the previous three
  was refused at boot on upgrade, and the repair was to read the capability's source,
  find the four new constants and copy their names across.

  The failure does not read the way it behaves, which is worth being precise about: it
  is **not** the strict-coverage check. `create_app` refuses any route declaring an
  operation the catalog does not carry, and that check sits *above* the coverage dial
  because the no-drift half of ADR 0102 was never meant to be tunable. An app on
  `coverage=OFF` was refused exactly as an app on `STRICT` was, so turning coverage down
  never avoided it.

  Every capability that declares operations now exports `<CAP>_OPERATIONS` — a tuple in
  the order the capability declares them — and an app folds it in by splatting:

  ```python
  operations=(*AUTH_OPERATIONS, *ACCESS_OPERATIONS, NOTES_LIST, ...)
  ```

  The tuple grows with the capability's router, so the app's catalog grows with it and
  the upgrade needs no edit at all. `tests/architecture/test_capability_operations.py`
  holds every aggregate exhaustive against its own module, in both directions and
  parametrized off the source tree — so a capability that starts declaring operations is
  covered without an edit there — because an aggregate that can silently miss an entry
  is the same maintenance burden it removes, one indirection further away. The
  template's catalog drops from 35 named constants to 8 splats, the example app's from
  45 to 9, and both now read as "these capabilities, plus this app's own modules". ADR
  0126.

- **`OperationCatalog.entry_for`, and a boot refusal that names the repair that
  applies.** One message covered two opposite mistakes — an id the catalog never
  registered, and an id it registered with different wording — and then gave the advice
  for the second: "reference the catalog constant rather than constructing an
  OperationDefinition at the route". That is the right instruction for a same-id shadow
  and useless for the first case, where the route is fine and the app's catalog is
  simply missing an entry from a capability it mounts; a reader hitting the common
  failure was sent to inspect the rarer one. The two are now separate. A missing entry
  names the set to splat (derived from the operation id's own prefix) and states that
  the refusal is coverage-independent; a shadow quotes both wordings, the route's and
  the catalog's. `entry_for` is the lookup they branch on — the first of the helpers ADR
  0102 removed as readerless to come back with a consumer that needs it.

- **A boundary rule for `navigator.clipboard`, three releases after the seam that fixes
  it.** `copyText` / `useCopyToClipboard` shipped in 0.17.0 with the footgun written out
  in full: the API is typed as always present, is absent outside a secure context, and a
  direct call on a plain-http origin is a property access on `undefined` that throws
  **synchronously** — before any promise exists, so a `.catch` on the call never runs and
  neither does a `try` around an `await` that was never reached. TypeScript sees nothing
  wrong, and neither does a test on localhost.

  The seam existed, was documented, and was hand-rolled anyway — which is the finding
  worth keeping. Nothing said so at the point of writing: `fetch` has a rule,
  `XMLHttpRequest` has a rule, `sendBeacon` has a rule, and the one browser API here whose
  failure is *invisible* to the type checker had none. It has one now
  (`frontend/no-raw-clipboard`), and it refuses any **access** rather than only a call,
  since `const c = navigator.clipboard` is the same throw one line earlier — plus the
  `window.`/`globalThis.` prefixed, computed (`navigator["clipboard"]`) and destructuring
  (`const { clipboard } = navigator`) spellings, each of which binds the same `undefined`
  under a new name. The message names both seams rather than saying "don't", because a
  rule whose only compliant program is one that copies nothing would be obeyed by dropping
  the feature. The Standard's catalog entry and corpus land in its next release; until
  then the adapter's rule inventory is a superset of the pinned catalog, which is the
  staging window `findings.test.js` already allows.

- **A declared variable may name the services that see it — and the field is refused
  until the deploy side can render it.** One rendered `.app.env`, forwarded to every
  backend service through a shared anchor, meant a variable existed for whichever
  service needed it and every other service got it anyway. An app whose worker holds
  the credentials for a foreign system — an ERP, a payment provider, a customer's SQL
  Server — also handed them to its `api`, `migrate` and `seed` containers, which have
  no use for them and a much larger attack surface.

  What apps did about it is the evidence that mattered: they stopped using the seam. A
  second, hand-made env file, forwarded to the one service that needed it, governed by
  no manifest, rendered by no tool, visible to no check and unmanageable from Studio —
  routed around precisely for the values where it matters most.

  `{"services": ["worker"]}` on a declaration renders it into `.app.worker.env`, which
  only the services forwarding that file ever see. Two new offences, because they have
  different fixes: `unforwarded` (a defined service does not forward the file the value
  is rendered into, so the value exists and arrives nowhere) and `unknown-service` (the
  scope names a service no profile defines). `unforwarded` is easy to reach by accident
  and now says so — **YAML merge does not concatenate sequences**, so a service writing
  its own `env_file:` *replaces* the shared anchor's list instead of adding to it, and
  the template's anchor records that trap where an app will meet it. `unknown-service`
  is judged across the union of the profiles on purpose: a service that exists only in
  the workbench profile and deliberately not in production is correct, and flagging it
  would push the app back to the hand-made file.

  **The field is refused today, by name and with the fix.** This repository is only the
  *reader* of a manifest; Studio renders one, and Studio pins this framework by git ref
  rather than the other way round — so the dialect can grow a field here a release
  before Studio can honour it, and Studio *drops* a field it does not know rather than
  refusing it. An app that scoped a variable in that window would get a value that
  arrives in the workbench and silently never arrives in a managed environment: local
  green, production empty, nothing anywhere saying why. That is this seam's worst
  failure, reached through the field added to prevent a lesser one. So the dialect,
  both checks and the whole renderer ship and are exercised, `STUDIO_RENDERS_SCOPED_FILES`
  holds the window shut, and lifting it is one flag in the change that also moves Studio.
  ADR 0124 records the contract and names what has to move on that side.

  Two details worth knowing before you reach for it. The committed
  `.app.env.example` stays **one** file carrying every declared name — it is a template
  a human maintains, while the split is a rendering concern — so a scoped app uses
  `terp env init` rather than `cp .app.env.example .app.env`, which produces only the
  shared file. And `.gitignore` gains `.app.*.env` in both this repo and the template,
  because `.app.env` is an exact name and not a glob: without that line the one file
  that exists to hold a single worker's credentials would have been the one file in
  this seam that gets committed.

  An app that ignores the field pays nothing: no new file, no new output, and a
  byte-identical green check, pinned by a test rather than promised here.

### Changed

- **The gate is certified against Standard 0.33.0.** All four declarations ADR 0082 asks
  for move together — the `terp-spec==` pin, `terp.arch.SPEC_VERSION`, the
  `@terpjs/spec` dependency and the ESLint adapter's own `SPEC_VERSION` — with both
  lockfiles re-resolved, because `test_spec_lockfiles_resolved_the_pinned_release` reads
  each of them and refuses a skew against the pin.

  0.33.0 is the release that carries this repository's own two additions: the
  `frontend/no-raw-clipboard` entry for the rule shipped here ahead of its catalog, and
  the two entries that state a scope rather than change one — the actor stamp's fourth
  shape, and that `no-untranslated-ui` does not reach a comparison operand. Adopting it
  **closes the staging window**: the adapter's rule inventory was a superset of the pinned
  catalog while the entry was unpublished, and the corpus harness now runs 237 cases
  against 237 rather than tolerating 15 against 14.

- **A declared job or schedule names the actor its writes are stamped with, and
  production refuses to boot without one.** The platform said in **four** places that a
  user-less job runs as a system actor *so that its writes are never silently unstamped* —
  in `create_app`'s reference documentation, in `terp.core.scheduling` for a schedule, in
  `terp guide jobs`, and — found by grepping for the promise rather than by remembering
  where it was made — in the APScheduler capability's own module docstring, which is the
  page an author reads while wiring the thing that fires the schedule. `ControlPlane.job_system_actor_id` is what makes those sentences
  true and it defaulted to `None`: the only member of that aggregate without a
  `default_factory` producing a working value, while the eight beside it all build one.
  Nothing validated it, so a `ScheduleCatalog` full of entries with no system actor booted
  clean and then wrote rows whose `created_by_id` answered **nobody**.

  Found by running a schedule rather than by testing one, and that is the whole argument for
  a boot check: a unit test asserts the row exists, and an unattributed row exists. The
  failure is invisible to the suite and only becomes visible to whoever needs the trail,
  which is precisely when it can no longer be reconstructed. Two surfaces already reported
  the state and neither acted on it — `terp inspect` emits `"job_system_actor": <bool>`, and
  `terp jobs` printed the actor only when one *was* set, so the one human surface that
  reports this said nothing in exactly the state that now refuses a boot. **`terp jobs`
  now names it**, wrapped for a terminal, and reuses
  `ControlPlane.production_problems()` rather than paraphrasing it so an operator
  comparing this output against a boot refusal reads one sentence and not two. It stays
  silent when nothing is declared, because then there is nothing to refuse.

  `ControlPlane.production_problems()` now joins the security and password checks on the
  production boot path: at least one job or schedule declared and no actor is a `BootError`.
  Outside production the boot warns instead, names the field, and states what production
  does with the same state — and goes quiet when an actor is set, because a warning that
  cannot go quiet is noise. **An existing production app that declares background work and
  never set the field will refuse to boot after this upgrade;** that is the intent, and the
  fix is one field. A reserved sentinel actor was the other candidate and was rejected on
  the detail that first looked like an argument for it: the stamp columns are FK-less by
  design, so a constant would store fine and resolve to no principal anywhere, turning "no
  actor" into "an actor that cannot be looked up" — the same defect, harder to see. ADR
  0125.

  The first app it refused was this repository's own example, in `prod-smoke` rather
  than in review: it declares one job and had set no actor, so the reference
  implementation was shipping the defect it demonstrates. It now declares one. The
  template is unaffected, since a generated project declares no jobs, so an app that
  never enqueues anything sees no change in any environment.

- **Playwright 1.63, its screenshot container, and the five baselines the new chromium
  moved.** The last of the six majors held out of 0.19.0's frontend bump, and the one
  that could never have ridden along with the others: `@playwright/test` is not only a
  dependency here, it is half of a pair. The specimens are compared inside
  `mcr.microsoft.com/playwright:v<version>-noble` against baselines recorded in that
  image at `maxDiffPixels: 0`, and `specimens.spec.ts` reads the lockfile and the
  workflow and refuses a mismatch — so the package, the container tag and the committed
  PNGs move together or not at all.

  Chromium moved **five of 264 specimens**, on both platforms identically, and every one
  is a native form control the browser paints itself: the textarea's resize grip in the
  four `text-inputs` specimens, and a checkbox in the dataview column panel. 20 to 123
  pixels, ratio 0.01. The diff images are what settle it — the changed pixels sit on the
  grip and the checkbox, not on glyph edges, and nothing in the shells, tables, cards or
  type moved. That is a browser repainting its own widgets, not a layout regression, and
  it is the distinction a zero-tolerance baseline cannot make on its own.

  Two specimens that failed the first pass were 5s `toHaveScreenshot` timeouts rather
  than diffs and pass when run serially, so their baselines are untouched: a flaky
  re-record is how a real regression gets committed as the new truth.

- **A baseline mismatch keeps its renders.** It is the one failure in the frontend
  workflow whose evidence is an image, and the run discarded it: the log named the
  specimen and the pixel count, and the actual render lived and died inside the
  container. Recording new baselines then meant reproducing that container locally,
  which the workflow's own comment explains is not casually available — so the cost of
  a chromium bump was paid in exactly the place with the least to work with.
  `frontend.yml` now uploads `apps/workbench/test-results/` on failure. The linux
  baselines in this release were recorded through it.

- **Four of the frontend test stack's majors adopted: vitest 5, jsdom 30,
  @testing-library/jest-dom 7 and @types/node 26.** Held out of the grouped bump that
  became 0.19.0's frontend update, each on the grounds that a major needs its own
  evidence. This is that evidence, and it found one real incompatibility and one thing
  worth knowing about the tooling.

  Vitest 5's jsdom environment installs a `Request` **subclass** whose constructor
  pre-processes `init.body` for jsdom's Blob internals — it reads `_buffer`. The
  react-core setup deliberately replaces jsdom's `File` / `Blob` / `FormData` with
  Node's, because jsdom's do not survive Node's fetch, so that body is a Node `FormData`
  holding a Node `File` and the shim throws on it. Handed a jsdom `FormData` instead the
  shim does not recognise it as form data at all and serialises the body as a string, so
  the request leaves as `text/plain` — the multipart upload test fails either way, for
  two different reasons. The setup now unwraps that shim to the class it extends,
  restoring Node's own constructor, which serialises a Node `FormData` as multipart with
  a boundary. Guarded on the shim being present, so a later Vitest that stops wrapping
  makes it a no-op.

  The thing worth knowing: **vitest 5 paired with jsdom 29 silently runs a fifth of the
  suite.** All 65 files carrying `// @vitest-environment jsdom` are dropped, the
  remaining 16 pass, and the run reports success with exit 0 — no error, no skip count,
  nothing. `vitest list` still enumerates all 81, so discovery is fine and execution is
  not. Nothing declares the constraint that would have caught it either: vitest's
  `peerDependencies` say `jsdom: "*"`. The pair shipped here (5 + 30) runs all 80 files
  and 761 tests, but the shape of that failure is worth recording — a version mismatch
  in a test environment that presents as a green build.

### Fixed

- **`terp upgrade --check` states the re-render rule instead of three examples of it.**
  The scaffolding-drift report named `main.tsx`, `index.html` and `AGENTS.md` as the
  files a re-render would rewrite, and then said `theme.css`, `house-style.css` and
  `layout-contract.json` were *not* in that list. Both were illustrative; the shape read
  as exhaustive. So someone weighing whether a re-render would carry a fix to a file in
  neither list — `docker-compose.yml`, say, whose dev mounts 0.17.0 widened — could not
  answer it from the report, and could reasonably conclude the fix was undeliverable and
  reimplement it inside the app instead. The report now states the rule: a re-render
  rewrites **every** file the template owns, and names the seven that are seeded once
  because they carry the app's own content. Those seven are copier's `_skip_if_exists`,
  restated in the CLI because the template does not ship inside the wheel and the report
  has to answer offline — and held against `template/copier.yml` by a parity test, since
  a duplicate that can drift is worse than no list: it would say a file is yours in the
  same breath as a re-render overwriting it.

- **The component tests stop contending for the machine, which is what they were actually
  losing.** 0.20.0 raised Testing Library's budget from the 1000ms default to 3s on the
  evidence of five flakes in a day. Three seconds was not enough either, and neither was
  four: **four different fetch-bound assertions failed across four CI runs** — one on
  `main`, whose commit was a Python-only change — always "unable to find element", always
  one file of eighty-one, each passing on its own.

  Raising the budget was the wrong lever and its own comment had said so: *"enough on an
  idle machine and not on a loaded one"*. A jsdom + React + fetch file is heavy, a small
  runner has four vCPUs, and eighty-one of them at once starve each other's timers. So
  `fileParallelism: false` removes the cause rather than widening the tolerance, and it is
  cheap: the whole suite runs **81 files / 762 tests green in 134s**, measured, against a
  parallel run that failed one file in three.

  The budget stays at 4s, which is honest rather than load-bearing — it gives a legitimately
  slow chain room without approaching the ceiling. That ceiling is real: a toast
  auto-dismisses at 5s and several admin tests assert one synchronously after a wait, so
  `test_frontend_async_budget.py` holds `1000 < asyncUtilTimeout < DEFAULT_DURATION_MS <
  testTimeout` across the three files that declare them.

  `vite.config.ts` also described the budget as "the 5s `asyncUtilTimeout`" while the setup
  file configured 3s. It now names no number and points at the test that holds the ordering,
  because a comment that misstates the code it explains is worse than none.

- **`no-untranslated-ui` read a comparison operand as authored copy.** The walker took
  both sides of every `BinaryExpression` and `LogicalExpression`, so the literal in
  `status === "paused"` was reported as untranslated user-facing text and the ordinary React
  guard `{status === "paused" && <Trans …/>}` could not be written without hoisting the
  comparison into a variable above the JSX. In one feature slice that hoist was done
  **eighteen** times, which is the cost worth stating: the remedy is mechanical, repeats
  once per guard, and teaches an author that the gate's refusals are not to be read
  literally.

  A comparison renders neither operand — the expression evaluates to a boolean — and the
  walker already drew exactly this distinction three lines above, where the
  `ConditionalExpression` branch walks `consequent` and `alternate` and **not** `test`. So a
  ternary's condition was already exempt while the identical literal in an `&&` guard was
  not, which makes this a slip rather than a position. The boundary is now one operator
  table: a relational or equality operator renders nothing; `&&` renders its right operand
  and tests its left; `||`, `??` and `+` can render either side and keep the broad reading.

  No specification change: the catalog entry's intent is "static user-facing text", and a
  state token being compared is neither. `BinaryExpression` and `LogicalExpression`
  appeared **zero** times in this rule's tests, so nothing contracted either direction —
  eleven cases now do, in both, and four mutants of the operator table are killed by them
  (comparisons treated as copy again, `&&` walking both sides, `&&` walking the test
  instead of what renders, and `||` narrowed to one side).

- **The component tests' async budget outlived the machine they run on, and the fix has a
  ceiling nobody had written down.** Testing Library's `findBy*` and `waitFor` default to
  1000ms, and in these tests that second is not spent rendering: it covers a mocked fetch
  resolving, the state it sets, and the re-render that finally puts the text on screen.
  Enough on an idle machine, not enough on a loaded one — five failures across one day,
  four different tests, each passing alone and on a re-run, and one of them red in CI on a
  branch whose own change was fine. That is a day spent reading a diff that was never the
  cause.

  Raised rather than retried: a retry hides a genuinely intermittent product bug, whereas
  these assertions are not flaky in what they claim — the text does appear, and a matcher
  that waits longer asserts the same thing.

  The ceiling is the part worth recording, because the first attempt walked into it. A
  toast auto-dismisses after 5s, and several admin tests wait for a field error and then
  assert the toast **synchronously**. Setting the budget to 5s means a wait that resolves
  late enough leaves nothing for the next line to find — one flake traded for a worse one,
  since it reads as a product bug. So the budget sits between the two bounds at 3s, with
  `testTimeout` above both so a real failure is reported by the matcher, naming the element
  it could not find, rather than as an unhelpful "test timed out".

  All three bounds are asserted, and split by what each side can actually see.
  `async-budget.test.ts` runs inside the suite and holds that the `configure` call **took
  effect** — reading the number back out of the setup file would pass with the call deleted
  and the constant left behind. The ordering spans three files, so
  `test_frontend_async_budget.py` holds that from the Python side, the way this repository
  already holds its cross-file config invariants, and reads the toast duration out of
  `toast.tsx` rather than copying it: shortening it there fails the guard instead of
  quietly starting to dismiss toasts mid-test. react-core compiles with `types: []`, so
  reading files from the suite itself would need node types the package deliberately
  does not have.

- **A release can no longer discover mid-upload that one of its distributions has no
  PyPI project.** Trusted publishing can add a version to a project and cannot create
  one — PyPI answers a create attempt from an OIDC identity with `400 Non-user
  identities cannot create new projects` — and the upload is a single invocation over
  every distribution. So a new distribution does not fail the release cleanly: it fails
  it *part-way*, with the earlier siblings already published, and the lockstep `==`
  pins make that version uninstallable until the remainder goes up.

  0.19.0 released exactly that way. `terp-cap-egress` was new in it, five distributions
  were live before PyPI refused the sixth, and the release needed a hand-registered
  pending publisher, a per-package dispatch and a re-run to complete. Every leg is
  idempotent so the state was recoverable, but recovery is not the same as never
  entering it, and nothing said so first.

  `verify` now asks the index before anything is uploaded
  (`tools/check_pypi_projects.py`): a distribution with no project refuses the tag in
  seconds and prints the procedure — register the pending publisher, create the project
  through the manual per-package dispatch, re-run. It reports **every** missing
  distribution rather than the first, because one pending-publisher slot exists at a
  time and learning about the next one only after a re-run is the same loop again.
  It fails closed: an index that cannot answer refuses the release rather than assuming
  the projects are there.

  The check is push-only, which is the design and not an omission — the manual dispatch
  is *how* a project gets created, so guarding that path would wall off the escape hatch
  the refusal recommends.

- **An npm check's precondition reads the workspace that check actually uses.** Every
  manifest command whose argv starts with `npm` was judged by `frontend/node_modules`,
  whatever tree it operated in. An app has more than one: the template ships
  `frontend/` *and* `conformance/`, and the profile is open at the app end (ADR 0106),
  so a third is the app's business. The precondition was therefore wrong in both
  directions for the one shipped check that does not use the frontend.

  Refusing the wrong thing came first. `--only conformance` (`npm --prefix conformance
  test`) would not run until `frontend/` was installed, and named `npm --prefix
  frontend ci` as the fix — a tree the Playwright specs never touch, in a job with no
  other use for it. The template's own conformance job installs the conformance tree
  and only that, so as shipped it could not run the check it exists to run.

  Passing the wrong thing was worse. A *missing* `conformance/node_modules` cleared the
  guard untouched, because a project whose `frontend/package.json` it cannot find is one
  this function returns `None` for — so the check went straight into the raw `Cannot
  find module` trace that names neither cause nor fix. That is the exact failure the
  precondition was written for, reaching Node through the tree it never looked at.

  The workspace now comes from the argv's own `--prefix` (either spelling; no prefix
  means the project root, where `npm ci` is the fix and `npm --prefix . ci` would read
  as a typo), and the two frontend-only runners name their tree explicitly.
  `_node_modules_problem` takes it as a required argument rather than defaulting to
  `frontend`: the implicit default is what let every npm check silently inherit one
  tree's verdict. Each message now names the tree it read and the install command for
  that tree. `_terp_frontend_manifests` had already learned to discover both manifests
  instead of naming one; this is the same lesson, one function over.

## 0.19.0 — 2026-09-08

### Added

- **The egress capability the outbound-HTTP rule was already naming** (ADR 0117).
  `no_raw_outbound_http` refuses `httpx` / `requests` / `urllib3` / `aiohttp` and the
  `socket` / `http.client` escape routes in every application module — and in that
  module's tests and migrations, because it is a security rule — and told the author to
  use "a declared capability with SSRF protection". **There was no such capability.**
  Nineteen shipped and outbound HTTP was not one of them; the only guard in the tree was
  private to webhook delivery, raised a webhook's 422, and was reachable only by
  installing a capability whose purpose is something else.

  So the rule refused the common case and named a destination that did not exist — which
  is the shape ADR 0096 §4 already has a verdict for: a checked seam that does not cover
  the common case is a hole, because the compliant path is not available and code goes
  around it. The going-around is observable, as a foreign-system connector living in a
  third root package the architecture scanner never reaches. And it was not only an
  implementation gap: terp-spec's catalog makes it normative and its reference
  realisation already said outbound calls "go through a declared **egress** capability".
  The standard had named this package; it had not been written.

  `terp-cap-egress` is a **library** capability like `terp-cap-leases` — no router, no
  table, no auto-discovery. Outbound access is not something an app should acquire by
  installing a package; it declares an `EgressPolicy` and constructs an `EgressClient`,
  both visible in the composition root. The four things the rule calls per-call-site
  choices are now properties of that declaration:

  - **the allowlist** is exact hostnames and empty by default, so `api.example.com` does
    not admit `evil-api.example.com`, patterns are refused at construction, and
    forgetting to configure egress means egress does not work rather than works without
    limits;
  - **the SSRF denylist** applies to every resolved address and the connection is
    **pinned** to the one that passed, which is what closes the DNS-rebinding window
    between the check and the connect. Redirects are never followed, because a followed
    redirect is a second, unvalidated target;
  - **the timeout** is on the policy with no per-call override, and the response is
    bounded too — it is attacker-influenced input, and an unbounded read is an unbounded
    allocation;
  - **every attempt reaches an observer, refusals included.** That is where metering and
    egress auditing attach. It never sees a body, and an observer that raises cannot
    change what happened, because metering is not allowed to turn a completed call into
    a failed one.

  `allow_private_addresses` opens the denylist for a sanctioned internal target. It is a
  field in the composition root a reviewer can see rather than an exception inside the
  client, and it applies to the whole policy — if that is too coarse, the answer is two
  clients with two policies, not a per-call flag that puts the decision back where this
  capability exists to take it from.

  **Webhooks is the first consumer, and the denylist moved rather than being copied.**
  The forbidden-range table, the IPv4-mapped-IPv6 unwrapping, the pinned target and the
  fail-closed resolver now live in egress; webhooks keeps its 422 and the messages a
  subscriber sees. Copying would have been the smaller diff and the worse decision: two
  lists of forbidden network ranges drift, and the one that drifts is the one nobody is
  looking at. A capability with no consumers would also have repeated the original
  mistake in a new place.

  The rule's refusal now names the capability, what to declare and what the client does.
  `httpx` becomes a dependency of exactly one distribution. Of the two prerequisites ADR
  0111 §4 recorded for an application-declared AI capability — transport/timeouts/SSRF
  with a metering hook, and auditing the call — this is the first; the second is still
  open.

- **The audit trail can say who *saw* something** (ADR 0118). `AuditAction` was `created` /
  `updated` / `deleted`, emitted automatically from the `BaseService` write chokepoint — so
  "who changed this row" was answerable completely and "who read this row" was not
  answerable at all. An export that streams a payroll file, a download of a stored document,
  a screen that reveals a supplier's bank details behind a grant: each hands guarded data to
  a person, and each left no trace. Under most access-control regimes the disclosure is the
  reportable event, and the trail was recording the one thing usually recoverable from the
  data itself while omitting the one thing that is not.

  `terp.core.emit_disclosure(target_type=..., target_id=..., payload=...)` records it, with
  the new `AuditAction.DISCLOSED`. Adding a fourth verb is trivial; what made this worth an
  ADR is that the framework is built to prevent the write it needs, twice, and both refusals
  are correct in every other case. The request session refuses to persist outside the audited
  chokepoint (ADR 0015), and during a safe method the read-only guard refuses a write *even
  inside* it, because a request authorized at the read tier must not mutate (ADR 0028 §F2).
  A disclosure happens during a `GET`. So the record saying "this data was read" is refused
  by the guard whose job is to ensure a read changes nothing — a conflict only if you count
  the trail as business state, which it is not: it is the evidence that the read occurred.

  The seam therefore takes **no session** and owns its own transaction, inside the
  `fresh_write_scope()` a background job already uses (ADR 0038) — its own outermost unit of
  work at the envelope's authority rather than a participant in the request. That is also
  what makes the ordering guarantee real: it is called **before** the data is handed over, a
  sink that raises propagates, and the record is durable the moment the call returns, so a
  request that discloses and *then* fails has still left the trail. Recording afterwards
  would only ever promise to remember what was already given away.

  No migration: `action` is a bounded `AutoString(16)` with no native enum and no CHECK
  constraint, `disclosed` is nine characters, and a test pins the column bound against the
  value so that stops being true loudly rather than at the first INSERT. Emission stays
  deliberate — only the endpoint knows whether what it returns is guarded, and auto-emitting
  on every read would bury the reportable events under list traffic.

- **`Switch`, `Checkbox` and `RadioGroup` carry their own `hint` and `error`** (ADR 0120).
  `Field` is how this platform authors an accessible control: it wraps the control in a
  `<label>`, gives the hint and the error ids, points `aria-describedby` at them, and sets
  `aria-invalid` with a `role="alert"` on the error. These three could not use it. They label
  *themselves* — the first two with their own `<label>`, the group with a `<fieldset>` and
  `<legend>` — so nesting one in `Field` produces a `<label>` inside a `<label>`, which HTML
  forbids and browsers resolve by binding the control to the outer one.

  The consequence was not a slightly worse API but **no hint or error affordance at all**, and
  the guide said so, sending authors to a hint placed beside the control as loose text — which
  a screen reader never announces, because text next to a control is invisible unless something
  points at it — and to a form-level summary for errors. `RadioGroup` is where that stops being
  survivable: a boolean cannot hold a value its type refuses, but **a required choice can be
  left unset**, and the rejection had nowhere to go except a summary that never names which
  question was unanswered.

  Both props are now on all three, wired by the same hook `Field` uses, so the four cannot
  drift apart while looking alike. A caller's own `aria-describedby` is added to rather than
  replaced. For the group, the description and the invalid state sit on the `<fieldset>` — the
  thing left unanswered is the question, not any one radio, and marking each option would
  repeat the message on every arrow-key move.

  The affordance is a prop rather than a second `ControlField` component on purpose: a sibling
  to `Field` would create a choice a caller can get wrong, and getting it wrong renders nested
  labels silently. And the wrapper element is unconditional, which is the non-obvious part —
  rendering it only when there is a message changes the element type at that position when an
  error arrives, so React remounts the input and **an uncontrolled control loses its state at
  exactly the moment the form says something is wrong**. That is tested rather than asserted.

  Existing call sites are unchanged; both props are optional. The guide's "honest limitation"
  paragraph, which is what sent authors to the inaccessible workaround, is rewritten in the
  same commit.

- **A module owes tests, and the scaffold now writes them** (ADR 0119). `canonical_module_shape`
  requires five files and not one of them is a test, so a module could pass every structural
  rule in the Standard — mount routes, own a table, declare a policy — while shipping no tests
  of any kind. What makes that a Standard problem rather than a habit problem is what sat next
  to it: `terp scaffold` wrote exactly those five files and stopped. **An untested module was
  not a corner an application had to cut; it was the shape the platform handed out**, and the
  gate agreed with it. The nearest existing rule sharpens the point — `no_empty_tests` has an
  opinion about whether a test that exists can fail, and none about whether one exists.

  The new `modules_ship_tests` requires every wired module to have at least one test the
  project attributes to it. The decision it needed was never "are tests required"; it was
  *where they live*, and the two answers in the field disagreed — a per-module package under
  the project's `tests/`, and one flat `tests/` directory with a file named after each module.
  Both now satisfy the rule, and the asymmetry is the decision: `tests/<module>/test_*.py` is
  canonical, emitted by the scaffold and taught by `terp guide testing`, because a module
  accumulates test files and a directory holds them without a naming convention; the flat form
  is *recognised* rather than taught. Refusing it would have failed applications whose modules
  are in fact tested, whose only way through would be an escape marker reading "this module has
  no tests" — and **a gate satisfiable only by a false statement is worse than one that accepts
  the same true claim written two ways**. It would also have made the Standard require, on the
  day it shipped, a layout this repository's own example application does not use.

  Tests stay in the project's `tests/` tree rather than inside the module directory: that is
  where a test driving the composed app has to live, and where this repository keeps its own.
  `terp new module` now writes `tests/<name>/` with a real test — the manifest declares the
  module and its data layer, and writing requires more authority than reading — so a generated
  module is born conformant rather than owing a debt nobody mentioned. A module that genuinely
  has none takes `# arch-allow-modules-ship-tests: <reason>`, spending the app's escape-hatch
  budget, which is already a shrink-only ratchet: adoption needed no new mechanism.

  The reference application passes unchanged, which is the evidence the two-layout design was
  the right call — the blocker recorded against this work was four modules going non-conformant
  on day one, and it dissolves rather than being paid. The frontend half is deferred with its
  trigger stated in the ADR: its fifteen rules are ESLint rules, and ESLint cannot assert that
  a file is absent.

### Changed

- **terp-spec 0.32.0 adopted, which closes the window four rules were waiting in.**
  `modules_ship_tests` (ADR 0119) and the three module-role rules (ADR 0121) were
  implemented here before the standard could describe them — the order ADR 0116
  requires, because terp-spec cannot certify a catalog entry against a reference that
  does not yet carry the rule. They sat in `_AWAITING_SPEC_RELEASE` for exactly that
  window. 0.32.0 publishes all four catalog entries, so the four declarations move to
  it — the two pins and the two `SPEC_VERSION` constants — and the list is empty
  again. It has to be: `test_no_rule_awaits_a_spec_release` refuses a tagged release
  while anything is listed, and the staleness half refuses a name whose entry has
  since been published, so neither half of the window can be left open.

  0.32.0 also adds `test-adequacy` to the assurance-lane vocabulary, and a lane the
  standard declares is a lane this toolchain must report. Nothing in the release
  profile answers it — it asks whether the suite could have *failed*, and coverage
  reports which lines ran, not whether anything would notice them changing — so it
  composes no checks and is emitted `not-run`, the same shape `a11y` already has. A
  lane is never dropped and never counted as passed without evidence, so omitting it
  would have hidden it rather than reported it honestly.

- **The workbench images build on Python 3.14, and the supported range is a set of two
  rather than one literal.** Three of CI's four lanes already ran the suite on 3.14 while
  every image still built on 3.13 — the interpreter the framework tested and the one it
  shipped had quietly diverged. The parity test that should have caught that was the reason
  it could not be fixed: it asserted the exact string `FROM python:3.13-slim`, so any bump
  turned it red no matter how correct, and Dependabot's two halves of the bump sat open
  against it.

  The images now build on `python:3.14-slim` — all six declarations, dev and prod, example
  and template — and the invariant names the supported set instead of a version, holding
  what it actually cares about: every backend image agrees on one member of the set. That
  reaches two failures the single-line check could not see. A bump can land half-applied,
  the dev image on a version the prod image is not, and each file still reads fine on its
  own. And a stage can drift inside one file, `Dockerfile.prod` building wheels on one
  interpreter and running them on another, which is an ABI mismatch that surfaces when the
  image runs rather than when it is built.

  `requires-python` is unchanged at `>=3.13`, and that floor is now proved rather than
  declared: the new `lower-bound-interpreter` lane runs the whole suite on 3.13, so a
  3.14-only construct cannot reach PyPI under a declaration that still admits 3.13 — a
  break an installer would otherwise find first. The template-acceptance lane stays on 3.13
  for the same reason: it builds a generated project the way a user's machine would, and
  the floor is what a fresh `terp new` may assume.

## 0.18.0 — 2026-09-05

### Changed

- **The gate is measured against the standard it enforces.** The framework pinned
  `terp-spec==0.29.1` while the standard was at 0.30.0, and 0.30.0 is not an unrelated
  release: it is the one that turns two of `no_manual_ownership_checks`'s three recorded
  residuals into **required** behaviour, each contracted by a corpus case. Being stricter
  than the standard is allowed and the specification's changelog says so, so this was never
  a conformance failure — it is the reference implementation not being measured against the
  bar it had just raised.

  The cost is specific rather than theoretical. `terp.arch` reads the catalog from the
  *installed* package (ADR 0082), so the gate was certifying against the release that still
  permits what its own implementation refuses, and the two corpus cases written to hold that
  behaviour — a `jobs=` declaration bound to a name, and reach that follows a declared edge
  — never ran against the implementation that shipped it. A residual recorded as a permitted
  limit and a residual that has been closed read identically from inside a stale pin.

  Four declarations move together, which is what ADR 0082 asks: the `pyproject.toml` pin, the
  `@terpjs/spec` pin in `packages/frontend/eslint-boundaries/package.json`, and the two
  constants that report the certified version (`terp.arch.SPEC_VERSION` and the ESLint
  adapter's `SPEC_VERSION`). Both lockfiles are re-locked. Nothing else changed: the corpus
  harness is green on all 244 cases at 0.30.0 without touching a rule, which is the evidence
  that the pin was the whole of the gap.

### Added

- **A rate limit is scoped the way a body cap already is** (ADR 0115).
  `SecurityConfig.rate_limit` was one number for the whole application, and one number
  cannot be right for two kinds of endpoint. A credential endpoint wants single digits per
  minute per address; a page that loads thirty assets wants a limit one screen cannot
  exhaust. The value that ships is necessarily the loose one, because the tight one would
  break ordinary browsing — so the control was enabled, reported in headers, and set to a
  number chosen by whichever endpoint tolerates the least protection.

  `SecurityConfig` now takes `rate_limit_overrides`: a path prefix to its own `RateLimit`,
  longest prefix wins, everything unmatched keeps the global limit. The shape is
  deliberately the per-mount `max_request_bytes` map (ADR 0067) and `_RateLimits` is
  deliberately a near-copy of `_RequestSizeCaps` — the framework had already answered this
  question once for a different limit, and two controls that scope themselves to a path in
  two different ways would be two things to learn and two places to be wrong.

  **A scoped limit gets its own counter, and that is the substance rather than a detail.**
  The counter key carries the matched prefix. A scoped limit sharing the global counter
  would be a second *ceiling* on one tally rather than a separate *allowance*, so a burst
  of asset reads would still consume the budget a login needs — and the tighter you set the
  login's limit, the easier it would become to lock logins out. A limit that is easier to
  weaponise the more carefully it is set is worse than none.

  Three details that are decisions. A prefix is a **path** prefix, so `/api/v1/authorised`
  is not under `/api/v1/auth` (inherited from the body-cap resolver, along with its test).
  The `X-RateLimit-*` headers report the limit that **actually applied**, because a scoped
  limit a client cannot see is invisible until the moment it refuses — the same correction
  the 413 got when it started naming the cap that applied. And an override may lower or
  raise a limit but not **remove** one: `production_problems()` refuses a disabled override
  and names the prefix, because one path family exempted is the same hole as a disabled
  global limit and a quieter one, with the global limit still reading as enabled. A key
  that is not a path prefix is refused at construction, since it would match nothing and
  read to an auditor as a limit that had been applied.

  **Nothing changes for an app that declares no overrides.** The one observable difference
  is internal: the counter key gained a bucket segment (`rl::<ip>` where it was `rl:<ip>`).
  Invisible for the in-memory default; a deployment on a shared store sees each key start
  one fresh window on the deploy that ships this, and nothing beyond that.
- **Two rules over the error path, which was the one place an application improvises a
  message for a client and the one place nothing looked.** Everywhere else the shape of a
  response is declared — a response model, a schema, a serialiser — and the rules that
  guard those declarations cannot reach a string a handler builds on the spot. The
  clearest evidence that this was a gap rather than a preference: the security posture an
  application had to write for itself here was ahead of the standard, while everything
  else it enforced (naive datetimes, pagination, string caps, optimistic concurrency,
  write-role on mutations, hardcoded credentials, dynamic SQL) was already in the catalog.

  `errors_use_the_typed_envelope` refuses `raise HTTPException(...)` in an application
  module. A platform that promises one error envelope has to be the only thing that builds
  it: a module naming a status code and a message directly is a second, undocumented error
  contract for that one response, and a client then receives two shapes from one API with
  no way to tell which it is holding. Each instance is defensible on its own, which is
  exactly why the set of them accumulates. Raise an `AppError` subclass instead.

  `no_exception_text_in_responses` refuses a caught exception's own text in the message a
  client receives — `str(exc)`, `repr(exc)`, an f-string, `exc.args`, `%`-formatting, and
  `traceback.format_exc()`, in the positional message and in `detail=` / `message=` alike.
  A driver names the table and often the statement; a filesystem error names an absolute
  path and therefore the deployment layout; a connection error names an internal host.
  None of it is chosen, reviewed or versioned — it is a diagnostic string written for an
  operator reading a log, forwarded verbatim to whoever made the request.

  **The second rule is a split, not a prohibition, and the tests are where that is
  visible.** `raise NotFoundError("Order not found") from exc` is untouched, because the
  cause is the raise's cause and not one of its arguments — a rule that refused its own
  recommended remedy would be worse than no rule. `log_context={"cause": str(exc)}` is
  untouched because `terp.core` never serialises it: the operator keeps the driver's
  message and the caller does not get it. And a builtin raised inside a handler is left
  alone, because it is internal control flow that reaches a client only as a generic 500
  whose message the framework writes. Each of those is a test asserting silence, beside
  the six asserting a finding.

  Both rules look at a `raise` statement and nothing else — no cross-file resolution, no
  data flow, no guess about what a helper returns. The forms that fall outside are
  recorded as residuals in the standard rather than claimed: an alias-renamed HTTP error,
  an error built into a local name and raised a statement later, and a message helper
  called from the handler.

  The catalog half is terp-spec **0.31.0**, and the four declarations move with it. This
  raises the bar for every implementation: an application that passed 0.30.x can fail
  0.31.0.

- **`no_manual_actor_stamping` follows its own justification: writing a stamp is refused,
  gating on one is refused, reading one is not** (ADR 0114). The rule's prose said, in the
  docstring and the catalog entry both, that "only attribute access (set / compare) is
  policed" — a sentence that contradicts itself, since attribute access is the broad thing
  and set-or-compare the narrow one. The detector did the broad thing, so
  `if row.created_by_id is None` was refused by a rule whose stated reason is forgery, and
  so was returning the value in a dictionary or putting it in a log line.

  The cost was never the suppression comment. It was that a careful reader, told a rule
  forbids reading provenance and shown a sentence saying only set and compare are policed,
  correctly concludes the rule does not mean what it says — and then designs around a wall
  that was never there. A refusal wider than its own justification spends the credibility of
  every refusal beside it.

  The scope now follows the harm, and each of the three shapes has a one-line reason.
  **Assigning** or deleting forges the trail, because afterwards a hand-written stamp is
  indistinguishable from one `_save` wrote. **Comparing** against a principal is
  object-level authorization written inline — not forgery, but the hand-rolled version of
  what `OwnedMixin` applies at the write chokepoint, so it is refused on its own terms and
  the same expression inside a `where(...)` with it. **Reading** does neither, and the
  ordinary uses are what the trail is kept for. The boundary is what a comparison is
  *against*: a literal names no principal, so `is None` is a presence test rather than a
  decision.

  **The two sibling rules keep the broad reading, and that asymmetry is the decision rather
  than an oversight.** For `deleted_at`, `tenant_id` and `owner_id` a read is the first half
  of the harm — `if row.deleted_at is None` in module code *is* the hand-rolled scope
  predicate, and a load of `owner_id` is the first half of a per-row gate that leaks the day
  someone forgets it. No static check can tell those from a display read, and the direction
  to be wrong in differs: for a gate you must not under-refuse, for a provenance trail you
  must not over-refuse. Both sibling catalog entries now carry that sentence, so the breadth
  is recorded rather than inferred from a detector.

  terp-spec 0.31.0 carries the catalog half and three corpus cases contracting the new
  boundary in both directions; two residuals (a `setattr` stamp, a comparison written as
  `.in_` / `.is_`) are recorded rather than claimed. This is a contract change in the
  permissive direction: an application that failed on a stamp read passes, and nothing that
  passed starts failing.

### Fixed

- **Adding a rule no longer requires a main branch to be red** (ADR 0116). The two
  repositories' contracts were symmetric and, in combination, unsatisfiable. This
  repository's parity test compares its rules against the *installed* — pinned, published
  — catalog in both directions; terp-spec's `certify-against-reference` runs that same test
  from this repository's **default branch** against an unreleased catalog, deleting the pin
  first. So a new rule has to be on `main` before the standard can certify and release it,
  and for exactly that window `main` fails its own parity test. There was no ordering that
  avoided it: landing the framework first turned `main` red, landing the spec first turned
  certification red and needed an override on a protected branch, and the window lasted
  until a human approved the release.

  `_AWAITING_SPEC_RELEASE` is the allowance, and it is a shrink-only list like
  `corpus/PENDING.json` and the escape-hatch budget beside it. A rule missing from the
  installed catalog is still refused unless it is listed by name; a listed name must be a
  rule that really exists, so a rename cannot leave a hole behind a dead entry; and a listed
  rule whose entry has since been published is a failure rather than a no-op, because the
  window it was opened for has closed. `test_no_rule_awaits_a_spec_release` then refuses to
  cut a framework release while the list is non-empty — which is what makes it an allowance
  rather than a loophole: a rule may outrun its published entry across a merge and a
  publish, never into a release. That assertion is conditional on a tag being built, because
  asserting it always would fail every ordinary run for the whole length of the window it
  exists to permit — the same shape as `production_problems` being consulted only under
  `ENVIRONMENT == "production"`.

  During certification the assertion is trivially satisfied, because the catalog under test
  already carries the rule. The allowance is invisible to the job it exists to unblock.

- **The release runbook now names the order the two repositories move in.** Adopting a spec
  release was documented as four declarations and a re-lock, which is true and is not the
  hard part. The hard part is that the two pipelines are circularly coupled: the
  specification's certification job runs the framework's parity tests against the new
  catalog, so a new rule is red there until the framework carries the check, and the
  framework installs the *published* pin, so the same rule is red here until the
  specification version exists on the index. A pin that re-opened four days after it was
  closed is what a procedure with no written order produces, so the order is now written
  down beside the four declarations it applies to.

## 0.17.0 — 2026-09-04

### Changed

- **A hub card no longer moves when the pointer crosses it.** Hovering one lifted the card a
  pixel and gave it a shadow while the body's border and the title's colour went accent —
  four declarations over three elements, all reporting the same fact. The lift is the half
  that gets noticed, and not as polish. A hub is a grid of large targets, so a pointer on its
  way to one card sweeps across every card between here and there, and each one twitched as it
  passed; the effect on a full grid is a surface that ripples under the cursor. Motion in an
  interface earns its place by saying something the still frame cannot, and this said only
  where the pointer was, which the pointer already says.

  The hover state is the accent edge now, and nothing else. The shadow came off with the
  transform rather than separately, because a 1px rise and a 1px shadow are one effect —
  elevation — and half of an elevation reads as a rendering fault rather than as restraint.
  The title's accent came off because two properties saying one thing is how a hover state
  grows back into four; the border alone lands on the element the pointer is actually over,
  carries the same is-this-one signal the rest of the sheet uses, and moves no layout. Both of
  the card's transitions and the title's went with the properties they animated, leaving one:
  `border-color` on `hubcard-body`.

  **This change is invisible to both lanes, which is why its record is in the sheet's comments
  and its tests.** Screenshots capture a resting state and axe does not evaluate hover, so no
  visual baseline moves and no resting pixel changes — the diff is four declarations and three
  transitions coming out. An app that wants the lift back has the marker to do it: declare
  it from `theme.css` against `[data-terp="hubcard"]:hover`.

- **Every host port Terp binds by default moved into a range Terp owns.** A development
  stack is the one part of this framework that has to coexist with software it has never
  heard of, and 5173, 8000, 8080 and 3000 are exactly where that software lives. The
  defaults were therefore not a convention but a collision, and the symptom is diffuse:
  a stack that appears to start and answers somebody else's application, or refuses to
  bind at all with a message about an address already in use.

  The framework was also contradicting itself, which is what made this worth a release
  rather than a preference. A workbench that runs several projects at once has always
  allocated their host ports out of a Terp-owned range — its own comment gives the reason,
  naming those very ports as where foreign applications live — while the compose files it
  starts carried `${WEB_PORT:-5173}`. The two agreed only while the workbench was the thing
  doing the starting, and disagreed for every other way to run an app: a shell, an editor
  task, an agent, `terp dev`.

  So: `WEB_PORT` defaults to **21100**, `API_PORT` to **22100**, and the deployment
  profile's `WEB_PORT` to **23100**, in the template, in the example app, in
  `.env.example`, and in `terp dev` — which gains `--web-port` beside `--port` and now
  passes the frontend its port explicitly rather than leaving it to take Vite's own 5173.
  `vite.config.ts` pins `server.port` for the same reason, so a bare `npm run dev` lands
  in range too.

  **Container-internal ports are deliberately untouched.** Inside a Compose network 8000
  and 5173 cannot collide with anything, and every healthcheck, proxy target and process
  argument is written against them; moving those would be churn with no beneficiary. Only
  the host side of a published mapping changed.

- **`terp dev` tells the frontend where the backend is, instead of both sides
  hard-coding it.** `vite.config.ts` falls back to a literal API address when
  `TERP_API_PROXY` is unset, so moving the backend's port left a stale proxy target one
  edit away in a second file — and that failure is a frontend which loads perfectly and
  cannot reach its own API. `dev_plan` now derives `TERP_API_PROXY` from the port the
  command actually binds and passes it to the frontend process as an environment overlay
  (layered over the inherited environment, never replacing it: a dev server needs PATH,
  the virtualenv and the developer's own proxy settings). The literal in the config is now
  the last resort for a bare `npm run dev`, not a value either supported loop depends on.

- **The dev stack mounts the whole frontend, so the app's declarations are live again.**
  `frontend/src/main.tsx` imports `../layout-contract.json` and `../i18n.json` — one level
  *above* `src/`, which was the only thing mounted. Vite therefore resolved both to the
  copies baked into the image at build time, so editing nav groups, shell density, the
  default theme or the locale set changed nothing in the running stack. No error, no
  warning, no rebuild: the stack served last build's declaration and looked healthy doing
  it, and the same froze `vite.config.ts` and `tsconfig.json`.

  The half that makes it more than an inconvenience: the boundary lint reads the
  declaration from the **checkout** while the app reads the one in the image, so a change
  could pass every check and be absent from the thing the checks describe.

  Both the template and the example now bind `frontend/` with an anonymous volume masking
  `node_modules` — not optional, because the host's directory would otherwise shadow the
  image's and hand a Linux container a dependency built for the developer's own platform.
  `tests/architecture/test_dev_mounts_reach_what_is_imported.py` is the control: any import
  in the entry point that reaches outside `src/` has to land inside a mounted path, and the
  failure names the file.

- **`DataView` asks whether a row is expandable, instead of assuming every row is.**
  `renderExpanded` is one prop for the whole view, so declaring it drew a chevron on every
  row — including the rows with nothing behind it, where the only honest thing left to put
  there is a sentence saying so. `isRowExpandable` closes an asymmetry that was already
  inside one interface: `rowActions` four lines above it has taken a row all along. A
  predicate rather than "call `renderExpanded` and see if it returns null", which would
  build a subtree for every row on every render to answer a boolean, and run whatever the
  caller does in there as a side effect of drawing a chevron.

- **`useResource` carries the total the server already computed.** The backend has always
  sent it — the `Page` envelope is `{items, total, skip, limit}` — and the documented
  recipe for `list` unwrapped `.items` and dropped the rest, so every "showing N of M" and
  every "at least N" warning re-derived an answer with `items.length >= limit`: a heuristic
  standing in for a number. `list` may now return the page instead of the rows (a union, so
  every existing source keeps compiling), and `Resource.total` is `number | undefined`
  because the cursor envelope counts only when asked — unknown is a real answer and must
  not render as zero.

- **The database hint stopped teaching a fixed host port.** The commented-out `ports:`
  line in the template's `db` service showed `"5433:5432"` — a literal, in the range this
  release is moving away from, in the one place a reader looks when they want to attach a
  client. It now shows `"${DB_PORT:-21400}:5432"` and says to declare `DB_PORT` in
  `workbench.json` in the same change, which is what the workbench rule has always
  required of a published port.

### Added

- **A clipboard seam, because the browser's own is a trap.** `navigator.clipboard` is typed
  by `lib.dom` as always present and is absent outside a **secure context**, so on a plain
  http origin `navigator.clipboard.writeText(...)` is a property read on `undefined` — a
  *synchronous* `TypeError`, thrown before any promise exists, which no `.catch` on the call
  and no `try` around an unreached `await` will see. TypeScript reports nothing. The outcome
  is a button that does nothing and says nothing, found by a person clicking it rather than
  by any check, and the icon set has shipped a `clipboard` glyph the whole time.

  `copyText` and `useCopyToClipboard` wrap it once, with the `execCommand` path for the
  insecure contexts where the API is absent, and **report a refusal** — the whole defect was
  that the failure was silent, so a caller that ignores the answer has at least been given
  one. The hook adds the "Copied" acknowledgement, because a copy has no visible result and
  a control that does not acknowledge is indistinguishable from a broken one. Same shape as
  the download seam of ADR 0096 §3, for the same reason.

- **`Disclosure`: one labelled toggle over one region.** ADR 0099 refused an `Accordion` and
  a `Collapsible`, and both readings still hold — `<details>` is not a restricted element,
  so an app was never blocked, only unstyled. What changed is the discovery that the
  framework owned *half* of this pattern: row disclosure has a home in `DataView`, and the
  single value beside it had none, so "Technical details" was hand-built from a `Button`
  carrying `aria-expanded` and a body toggled next to it — twice, independently, each
  rewiring the same three attributes. This ships that control and nothing wider: no set, no
  policy over one. It renders a button and a region rather than `<details>`, whose open
  state is the browser's and fights a controlled prop, and it unmounts the panel while
  closed rather than hiding it.

- **`renderTerpApp` takes `errorMessages`.** `ErrorMessagesProvider`, `useErrorMessage` and
  `DEFAULT_ERROR_MESSAGES` were all exported and there was no way to register a map from the
  one-call bootstrap, which owns everything between the root and the router — so an app that
  wanted its own wording for a code, or any wording at all for a code its own backend
  modules define, had to abandon `renderTerpApp` for `TerpProvider` + `buildAppRouter`.

  Fourth instance of the shape `headerActions` and `logoDark` already name in that file, and
  the one that makes it a class rather than three oversights: a seam that exists, is
  documented, and cannot be reached from the entry point every app uses. A general
  `providers` wrapper slot would end the sequence and is declined — by ADR 0111's test it
  adds capability and removes legibility, since no tool could then know an app's provider
  stack. The typed option is the answer, one seam at a time.

- **A control that stops the ports drifting back.**
  `tests/architecture/test_dev_host_ports.py` reads every published mapping in the
  repository as data and requires its default to fall inside the range, refuses a bare
  literal host port outright, and greps for the conventional numbers — so a new file that
  publishes 5173 fails even though the test never named it. The bound cannot be applied
  centrally for the same reason ADR 0108's shutdown bound cannot: the host side of a port
  is written in the app's own compose file, its own Vite config, or a CLI default, and
  none of those routes through `create_app`.

- **A record's labels can share one measure across several lists, and one pair can leave it
  (ADR 0113).** `DetailList`'s aligned layout gives the labels a shared column, and three
  things could not live in that column. All three used to be answered by splitting the list or
  by hand-rolling a width, and each answer cost the alignment the component exists for.

  **`DetailItem.full` spans one pair across every track**, label above value — the same pair's
  narrow shape, asked for at one row rather than imposed on all of them. It is for the value
  that is a paragraph rather than a field, and what it replaces is closing the `<dl>`, rendering
  the wide thing and opening another. The rules that make a row a
  `display: contents` box exclude it by selector, and that shape is a correction rather than a
  flourish: a contents box generates no box, so
  `grid-column` on it is dropped and the span silently does not happen. Un-contents-ing the full
  row in a rule of its own was the first attempt, and that rule tied with the auto list's own
  contents rule and lost to source order — so `full` did nothing at all in an auto list, at any
  width, while the aligned specimen said everything was fine. An exclusion cannot lose that way,
  and a third contents rule added without one fails a test.

  **`DetailListGroup` shares one measured label column across several lists.** A record shown in
  sections is a list per section, because the sections have their own headings and a `<dl>`
  cannot carry a heading — and each list then measures its own label column, so three sections
  whose labels differ in width put their values on three different vertical lines. Measured:
  three distinct offsets on one card, none of them wrong by that list's own rules, which is why
  it reads as sloppy rather than broken and why nothing in the suite could have caught it. The
  group owns the track list and each aligned list inside becomes a `subgrid` of it, so every
  label in every list is measured against the same track: one line, verified at the pixel.

  A wrapper, and explicit rather than something `Card` infers from the lists it happens to
  contain — a card that wants two different label widths has to be able to say so, and a card
  has no business knowing about `<dl>` tracks. The lists have to be the group's OWN children:
  `subgrid` needs the element to be a grid item of the box that owns the tracks, so wrapping
  each heading-and-list section in a `Stack` — the obvious tidy-up — gives the shared measure
  back. The rule says so with a child combinator on purpose, because as a descendant selector it
  would reach the nested list and compute to `none` for want of a parent grid, taking that
  list's own label column with it. Nesting costs you the group; it does not break the list. It shares the measure for `layout="aligned"` at
  the default single column above the viewport cutover, and a `columns={2}` list keeps its own
  four tracks rather than being quietly folded into two. Where `subgrid` is unsupported the
  declaration is dropped and every list keeps its own tracks, which is exactly today's output —
  so it ships with no feature query and nothing to remove later.

  **`columns` takes `"auto"`**, which follows the CONTAINER rather than the viewport: the first
  thing in this component that answers the width it actually got rather than the width of the
  window, which is what a list inside a card inside a split pane needs. It closes the asymmetry
  the component's own notes recorded — `Grid` publishes `columns="auto"` and a closed
  one-or-two had no such escape, so the reflow had to be hand-rolled at one cutover. The closed
  counts keep that reflow: a number that silently became three would not be a number.

  Its floors are the behaviour rather than a detail, and two measurements set them. A zero floor
  makes an `auto-fit` repetition count unbounded — Chromium produced 35 pair repetitions,
  collapsed 31 to `0px` and put every pair on one row — so `auto` is the one place in this
  component that needs a real floor: 9rem of label and 13rem of value, a 22rem pair. And a 100%
  cap is not enough for a *pair*: `Grid`'s floor is `min(16rem, 100%)` because one track wider
  than its container overflows it, and two tracks at 100% each summed past the container and
  scrolled sideways. Each floor is therefore capped at a share of the track, measured across
  seven widths — three pairs at 1200px, two at 900px, one from 700px down, no sideways scroll at
  240px.

  All three are pinned in the workbench's computed lane, where a resolved layout can be read
  instead of inferred, and all three fail with the sheet reverted. The group's specimen is
  deliberately a pair — the same three sections stacked plainly beside the same three grouped —
  because neither half of that picture means anything alone.

### Fixed

- **The port move left three CI jobs dialling ports nothing was listening on.** Moving every
  published host port into the Terp-owned range moved the publishers and not their consumers:
  the conformance suite still drove `localhost:5173`, the production smoke test still curled
  `localhost:8080`, and two Playwright configs still defaulted to 5173. The stacks came up
  healthy and every request was refused at a closed port — the failure survives review exactly
  because nothing about the workflow looks wrong.

  The control that was supposed to prevent this only knew about publishing. It reads compose
  mappings and Vite settings, so it passed: neither a workflow's base URL nor an e2e config's
  default publishes anything. `test_nothing_dials_a_conventional_host_port` closes the other
  side, over the workflows and the e2e configs, and it is scoped to the app's HTTP surface for
  a reason found on its first run — a `postgresql://localhost:5432` in the gate is a runner
  service container, out of scope by the same sentence that exempts a database client mapping.
  The one place a `localhost` URL in a workflow is genuinely not the host is named rather than
  pattern-matched: a readiness probe that runs through `docker compose exec`, inside the
  container.

  Also the last line of the coverage gate: `terp dev`'s environment overlay was applied by a
  branch nothing executed, because the test beside it asserts the no-overlay half by reading
  the plan. A real child process now reports its own environment back through a file — the seam
  pipes no stdio, because a dev server's output belongs on the developer's terminal — and
  proves both halves: the plan's port beats an exported `TERP_API_PROXY`, and everything else
  the parent had survives.

- **The subheader is the height its token declares, on every page.** A `min-height` is only a
  height while nothing legal can beat it, and the page band's was not: a control is
  `--density-control-min-height` (2.25rem), so 36px of control plus the row's 8px of block
  padding plus its 1px border came to 53px against a floor of 3rem. The visible symptom is
  the one that was reported — a subheader that changes height from page to page, because a
  band with an action button was 53px and a band with only a title was 48px — and the app
  header above it was quietly in the same state: it always carries the sidebar toggle, so it
  was 53px too and `--shell-header-height` was 5px short of the header every app reads it to
  line something up with.

  Both rows now spend **no** block padding, so the content box is the floor less its border —
  47px, which clears every control this package ships, the 2.75rem `Button size="lg"`
  included. `--space-1` was the first answer and cleared only the default 2.25rem one: a band
  whose action button was large measured 53px again, the same defect four pixels away. The row
  centres its content, so a default control still sits with 5.5px above and below it and
  nothing about the ordinary band moves; what zero costs is the wrapped row's breathing room,
  where the two lines stay `--space-2` apart but the first starts at the border. **The app header is therefore 5px shorter than in 0.16.0** and
  the content below it moves up with it; the band no longer moves at all. Raising the token to
  fit the old padding was the other candidate and was declined: 3rem is published geometry an
  app can already move from its own `theme.css`, and a consumer reading it is entitled to the
  number being true. A band whose row WRAPS — a long title meeting a wide action cluster —
  still grows, which is the one case that should move it.

  Pinned in the workbench's computed lane, because this is exactly the fact a screenshot
  cannot state: a baseline can only say a row looks like the last picture of itself, never
  that it is the height a token declares. Both rows had baselines throughout.

- **Every crumb in the breadcrumb trail sits on one baseline.** The trail's leaf declared a
  line height of its own while its ancestor crumbs inherited `normal`, so a row that centres
  its items was centring two different line boxes — 19.00px against 18.19px at the trail's own
  font size — and the two could not share a baseline. The page's title ended up 0.59px above
  the crumb it hangs off, with the chevron between them centred on a third line. Sub-pixel, and
  it reads exactly as it was reported: the arrow and the last crumb sit slightly high.

  The trail now declares one line height for its whole subtree, from the published type scale,
  and the leaf inherits it. Declared rather than inherited is the second half of the fix rather
  than house style: `normal` is the *font's* own metric, so the size of the mismatch was
  whatever an app's typeface happened to say, and an app on a webfont with taller natural
  leading had a worse one than the system stack this was measured in.

  What is deliberately not corrected is the chevron's optical centring, which remains half a
  pixel high: its box centres on the line box while the crumb's ink centres a little lower,
  because a font's ascent carries more empty space above the caps than its descent leaves below
  the baseline. Correcting that means a nudge in `em` against ONE font's metrics, and the
  package renders `system-ui` — a correction that is right on Segoe UI is wrong on SF and on
  Roboto.
- **No white flash on reload for a viewer who chose a dark palette (ADR 0112).** The theme is a
  person's own choice, so it lives in `localStorage` and only script can read it — and the app's
  own bundle cannot do it in time. `index.html` ships an empty root element, so the browser
  paints before React has committed anything, and what it paints from is the token sheet's
  `:root`: the light palette. The viewer who follows their platform never saw this, because the
  sheet's `prefers-color-scheme` block is resolved before paint with no script at all, which is
  why the defect reads as intermittent until you notice it tracks an *explicit* choice.

  Every generated app now serves `frontend/public/theme-bootstrap.js`, wired into `index.html`
  by the template: a blocking, same-origin classic script that stamps the stored palette on
  `<html>` before the first paint and declares its `color-scheme` with it. Each of those
  adjectives is load-bearing and none is visible in review — `defer`, `async` or `type="module"`
  all run it after the parse and bring the flash back; an inline snippet works in the dev server
  and is silently refused by production's `script-src 'self'`; and the `color-scheme` half is
  what fixes *development*, where the token sheet is imported by the entry point and therefore
  arrives with the bundle, so the attribute alone has no palette to paint from.
  `tests/architecture/test_theme_bootstrap.py` holds all of it, including the three facts the
  script has to duplicate — the storage key, the theme list, and which palettes are dark — each
  against its source, so a sixth theme cannot ship without this file learning about it.

  Two notes for an existing app. The fix arrives with a **template update**: the script is
  framework-owned, so it is overwritten rather than skipped, and the `<script>` tag is added to
  `index.html` — an app whose document has diverged adds those two lines by hand. And an app
  that ships on a named palette declares it in BOTH places, because each answers at a different
  moment: `defaultTheme` in `layout-contract.json`, which is what the app applies, and the same
  name as `data-theme` on the `<html>` element, which is what paints it before the bundle
  exists. The attribute alone fails in the direction nobody expects — `ThemeProvider` defaults
  to following the platform, so it would REMOVE the attribute on mount and the app would open on
  its palette and then leave it. The bootstrap leaves a declared default alone and overrides it
  only for someone who has chosen. `terp guide theming`
  carries the recipe. There is no server rendering to enable or disable here, and adding it would
  not have helped: the choice is in `localStorage`, which a server cannot read.

## 0.16.0 — 2026-09-03

### Added

- **An app's API answers its own root with a signpost instead of a dead end.** A Terp app is
  two published addresses in development and an interface in front of an API in production,
  and `GET /` on the API belonged to nobody: no module can claim it (every module router is
  prefixed `/api/v1/<name>`) and route registration is frozen after composition, so nothing
  ever will. FastAPI therefore answered the most reliably reachable address the platform has
  with `{"detail":"Not Found"}` — a correct 404 which reads, to somebody who opened the wrong
  one of two ports in a browser, as an application that is broken. What follows is a search
  for a bug in code the reader did not write, and then a report against whichever tool
  started the stack. `/` now serves a small HTML page naming the app, saying that the
  interface is served separately on its own address, and linking the health paths plus
  `/docs` — the last only where those endpoints exist, since pointing at a hidden one
  relocates the dead end rather than removing it. Deliberately unstyled: the security
  middleware serves `default-src 'none'`, and weakening a real header to decorate a landing
  page would be a poor trade. Deliberately outside the OpenAPI document: a page for a human
  is not API surface, and including it would add a route to every generated client for
  something no client calls.

### Fixed

- **A field only a workbench reads, declared under a role no workbench looks up.** The
  declaration's `hostPortEnv` and `readinessPath` are resolved BY ROLE — a workbench asks
  which service has role `web`, then reads the variable that entry named. So the identical
  line under `role: "frontend"` is not a near-miss spelling, it is a field with no reader,
  and every symptom of that is silent: the check passes, the workbench finds no entry for
  the role it asked about, falls back to its own default, and the two agree for exactly as
  long as the declared value happens to equal that default. The day the app renames the
  variable, the workbench keeps setting the old name and starts a stack it can no longer
  find — which is the failure `workbench.json` exists to prevent, arriving through
  `workbench.json`. `terp verify --only workbench` now reports it, and names the vocabulary
  in the remedy so the reader is not told they are wrong without being told what is right.
  `KNOWN_ROLES` returns to carry that rule: it was dropped in 0.15.0 as a declared fact
  nobody consumed, which was true of this toolchain and not true of a workbench. The rule
  stays deliberately narrow — an unrecognised role on its own is still information nobody
  acts on yet, and a role carrying only fields nothing resolves by name (a comment, a note
  to the next reader) still passes untouched.

## 0.15.0 — 2026-09-02

### Added

- **An app declares which parts of its development topology are load-bearing.** A
  `docker-compose.yml` is edited constantly, increasingly by an agent, and a small part of
  it is load-bearing: which service serves the interface, which serves the API, and through
  which variables the host ports arrive. Change those and the app still builds, still runs
  and still passes every check — while no tool can find its way around it. `workbench.json`
  records that, `terp verify --only workbench` checks the record against reality, and the
  rule is *did you tell the truth about yourself*, never *are you built the approved way*.
  A service nobody declared, three APIs, no frontend, an optional container replaced by the
  app's own equivalent: all pass untouched. The escape ships with the rule —
  `{"unmanaged": true, "reason": "…"}` turns the check off and a workbench falls back to its
  configured commands. An app with no declaration passes as a no-op. (ADR 0110)
- **An app may drive its own development loop.** The declaration's optional `commands` block
  names how to start, stop and observe an app that is not the Compose shape a workbench
  assumes — Tilt, a devcontainer, a Makefile, bare processes. Only the shape is checked:
  whether `tilt up` is the right way to start this app is not something a file read can
  know. Before this, such an app had one option, `unmanaged: true`, which turns off every
  managed feature at once to buy the freedom to start differently; the difference now is
  between losing a workbench and configuring one. A slot left out is deliberately not
  filled in from the Compose defaults — an app that has said it is not Compose must never
  have `docker compose down --volumes` run against it because a repair button wanted to
  exist.
- **`terp verify --only deploy-safety`: a deployment safety envelope.** The inner loop and a
  deployment fail in opposite directions. A misconfigured dev stack does not come up and you
  find out in seconds; a misconfigured deployment comes up perfectly and you find out from a
  bill, a breach notification, or a column that is no longer there. A declaration cannot help
  when the danger is not a lie, so this enforces two properties instead: no datastore
  publishes a host port, and no credential is literal — including `${SECRET_KEY:-changeme}`,
  which reads as an interpolation and ships a known secret whenever the variable is unset.
  It constrains properties and never topology: any containers, any networking, any provider,
  any architecture passes, and nothing in the check asks how the app is built or where it
  deploys. The escape is a Compose `x-terp-allow` field on the service it excuses, with a
  required reason. Two invariants rather than five, because only two are decidable from a
  compose file and inventing checks for the rest would be theatre. (ADR 0111)
- **A healthcheck on the `web` service.** `db` and `api` had one and the frontend did not, so
  `docker compose up --wait` returned before the one service a person actually looks at was
  listening, and `depends_on: service_healthy` could not name it. It answers the liveness
  question — Vite binds its port before dependency pre-bundling settles — and it uses `node`
  rather than `wget` or `curl`, which `node:24-slim` does not ship.

### Changed

- **`terp verify`'s standard profiles gained two checks.** `workbench` is a no-op success for
  an app without a declaration, so adopting this release cannot redden a gate over a file the
  app has not got. `deploy-safety` reads `docker-compose.prod.yml`, which every templated app
  has — the template's own profile satisfies the envelope, so an app that has not introduced
  a published datastore or a literal credential is unaffected, and an app that has is being
  told something it needs to know.

### Upgrade notes

- `workbench.json` is seeded once and then owned by the app (copier `_skip_if_exists`),
  alongside `environment.schema.json` and `layout-contract.json`. `docker-compose.yml` is
  template-owned and three-way merged, so a merge that moves the app away from what its
  declaration says turns the check red and leaves the upgrade visibly unfinished rather than
  silently producing an app no tool can navigate.
- Existing apps have no `workbench.json` until they adopt one; every workbench-shaped feature
  degrades to the conventions the template has always used.

## 0.14.0 — 2026-09-01

### Fixed

- **The remedy for the background-job ownership gate was also the way through it.** Scheduled
  work runs as the system actor, which is deliberately not an ownership bypass, so a module
  that declares `jobs` may not bind a service over a model without `OwnedMixin`. Both
  refusals — the build check and the composition check — ended on the same advice:
  *declare the job and the unowned service on different modules*.

  That advice is sound exactly once. Modules are independent by default (ADR 0087), so the
  split really does sever the reach — **while no edge is declared**. One
  `ModuleSpec(requires=("docs",))` restores the call, reads like ordinary coupling, and
  neither check looked past its own module: the composition twin iterated `spec.services`, and
  the build clause matched a base name inside one directory. So an app that followed the
  message to the letter, then found it needed the service after all, added a line and got back
  exactly the authority the gate exists to withhold.

  Both halves now resolve the declared `requires` closure and ask what a job-declaring module
  can actually **reach**, transitively, so an intermediate module cannot launder it. The
  legitimate split — two modules, no edge — still passes, and both messages now say
  *with NO `requires` edge between them*, which is true for the first time.

  **The build half also stopped being a weaker approximation of the boot gate**, which is the
  other half of the same defect: where the two disagreed, the cheap check passed and the
  expensive one refused to start. `issubclass` follows the MRO and reads real objects; the
  static clause matched a **direct base name** and a **list-or-tuple literal**. So
  `class Doc(OwnedRecord)` over `OwnedRecord(OwnedMixin)` read as unowned and fired on an owned
  model, and `jobs=MODULE_JOBS` bound to a name was invisible while `spec.jobs` saw it
  perfectly. Ownership now resolves through the AST class graph, and any non-empty `jobs=`
  declares work (an empty literal and `None` still do not). Two of the three residuals recorded
  in terp-spec are thereby exceeded; they stay recorded, because a residual says what the
  corpus does not require and a reference implementation may be stricter. The third — a
  `ModuleSpec` that omits `services=` — is untouched.

  Cross-owner maintenance is still unsupported, and ADR 0109 makes that a position rather than
  an omission: the system actor will not become an implicit escalation, the
  `# arch-allow-no-manual-ownership-checks` marker will not be extended to the composition half
  (a comment cannot survive to where the property is checked), and the shape a supported route
  would take — an audited, scoped, time-bounded maintenance authority the write
  chokepoint recognises — is named there so it is not reinvented.

- **A hovered row painted over what the row was telling you.** A row's tone and its selection
  tint are painted on the `tr`; the table's hover wash is painted on the `td`, and a cell
  background paints *above* its row's. So pointing at a selected row repainted it
  `--color-interactive-hover` over `--color-interactive-selected` and it read as unselected,
  and pointing at a danger-toned row erased the tone outright. The wash is an affordance and
  the tone is data; an affordance may not overwrite what the row is saying.

  The selection half is this release's own doing and did not exist before it: while
  `--color-interactive-selected` and the wash both spelled `--color-neutral-50` the collision
  painted identically, and splitting the two apart made it visible. The tone half was live
  before that. **Neither could be caught by a picture** — the `dataview-selection` specimen renders
  `enableSelection` and selects nothing (`selectedIds` is internal state with no seeding prop),
  and no specimen hovers anything, because a screenshot lane does not move the pointer. The
  wash now excludes `:not([data-tone]):not([data-selected="true"])`, and the gate is a computed
  test that clicks a checkbox, moves the pointer off, samples, hovers and samples again. A
  guarded row shows no wash change and the cursor is what says it is hoverable there —
  which is what the rule's comment already claimed for the neutral tone, whose
  `--color-neutral-100` equals the wash in every theme. True by coincidence for one tone
  before; true by construction for all of them now.

- **A card's `actions` slot stopped being a header slot the moment the card had a
  description.** `Card` documents `actions` as "Optional right-hand slot in the header row" and
  delivered one only while `description` was unset. The heading declared `min-width: 0` and
  nothing else, so it computed `flex: 0 1 auto` and its hypothetical main size was the
  *max-content* width of a block holding a title **and** a sentence. Flex does line-breaking on
  hypothetical main sizes **before** it shrinks anything, so with the header's `flex-wrap` the
  heading claimed the whole line and the control wrapped underneath it. Measured on a screen
  whose cards each carry a title, a sentence and one button: a **103px** header with the button
  below the description, where the same component with the description removed rendered inline
  at **48px**. Same prop, two results, one sibling prop apart — and that inconsistency was the
  complaint rather than either result.

  The heading's flex base is `0` now, so both items fit on one line by construction and the
  heading grows into whatever the slot does not use. `min-width: 0` stays, because it answers a
  different half: a flex item's automatic minimum size is its content's, so a long unbreakable
  title would otherwise refuse to shrink past it.

  The header's `align-items` is now conditional, and the condition is deliberate. With a title
  alone `center` is right — the slot holds a control, so its box is a density step tall against
  a single line box, and `start` would leave the title riding above it. With two or three lines
  of description the same declaration floats the control in the middle of the block instead of
  beside the title it belongs to. So the alignment keys on `:has([data-terp="card-description"])`,
  the mechanism the disabled control-label states already use, rather than on a prop describing
  the DOM back to the sheet.

  No specimen paired a description with an action, which is why this shipped: one specimen had a
  title and a description, the page archetypes carry titles and actions, and nothing put all
  three in one picture. The gallery now does, both arrangements in one shot, because the pair is
  what makes the inconsistency legible.

- **In `layout="aligned"`, a label was typographically identical to its value.** The term
  measured **16px / weight 500 / near-black** — the value's own size, weight and ink.
  `layout="stacked"` had muted its term to the small step and the muted ink from the start;
  `aligned` never got the rule. So a card of four or five short labelled values rendered as a
  wall of bold text with nothing telling a reader which half of a pair to read first, which was
  the single biggest reason those screens read badly. Both non-inline layouts now share one
  rule: the small step, regular weight, muted ink.

  The default `inline` layout is deliberately excluded. There the term is half a sentence — the
  colon comes from a `::after`, not from the markup — and muting half a sentence is a different
  defect from the one this closes. Two layouts diverging was the bug; three converging would be
  another.

- **Every detail list spaced its rows at 4px, so nothing grouped.** `--space-1` between rows
  made the distance *within* a pair and the distance *between* pairs indistinguishable: five
  pairs read as ten equally-spaced lines. `aligned` and `stacked` now open to `--space-3`.
  `inline` keeps `--space-1` and no existing inline list moves — there a pair genuinely is one
  line of a paragraph, and 4px is the leading between lines of one block.

- **`DetailList` had no responsive behaviour at all.** No media query went anywhere near it, so
  `columns={2}` and `aligned` rendered the same tracks at every width. Two consequences, both
  measured. In a 565px card the aligned two-column form resolved to
  `70.7px 191px 76.3px 191px` — the two label tracks are independent `auto` tracks, so they
  sized 5.6px apart and nothing aligned with anything. At a 430px viewport the same list put
  four tracks in ~370px, and the value's `overflow-wrap: anywhere` then broke ordinary words
  mid-token: a parenthesised identifier came out over three lines, and a scheme-prefixed value
  split across two. The `anywhere` is right — it is what stops an unbreakable digest overflowing
  its column — so the fix was to stop asking a phone to hold four tracks.

  It is mobile-first now, through the framework's **one** existing cutover: one column with the
  term as a block above its value is the base rule and needs no query, and the shared label
  column and the two-pairs-per-row tracks live in the sheet's single wide-viewport block. The
  aligned label track is also capped — `minmax(0, max-content)` rather than a bare `auto`,
  which floored at min-content and made it the one track in this component that had never been
  floored at zero.

  Two notes for anyone extending it. A container query would be the more nearly right
  instrument and was declined on purpose: `@container` appears nowhere in this sheet, so
  introducing one for a single component is a mechanism change that wants its own record rather
  than a line in a defect fix, and the existing cutover covers the width the failure was
  measured at. And this is why `DetailList` reflows itself while `Grid` deliberately refuses to
  for a fixed `columns` count — `Grid` publishes `columns="auto"` as its responsive answer, and
  a closed one-or-two has no such escape.

- **One subscribed tab held every shutdown open forever.** A realtime channel's stream is a
  task with no end condition of its own — it closes when the client goes away, and staying
  open until then is the feature. `uvicorn`'s `timeout_graceful_shutdown` defaults to `None`,
  and `None` means wait for in-flight tasks. Nothing in the platform connected those two
  facts: the flag appeared in no file in the repository and all **seven** invocations that
  start a server were bare — the example's compose file, dev image and production image, the
  template's three counterparts, and `terp dev` itself. The example app registers two
  channels, so the reference implementation shipped the defect it demonstrates.

  The cost is ordinary rather than dramatic, which is why it survived. With one tab open the
  first backend edit hangs the reloader until someone restarts the container by hand — a
  symptom that reads as "the reloader is flaky", not as "the shutdown is unbounded". In
  production a restart blocks until the orchestrator gives up and sends `SIGKILL`, so the
  process is killed mid-write instead of closing its work.

  Every invocation now carries an explicit bound: **3 seconds** wherever `--reload` is on,
  because the reload loop pays the wait on every backend edit, and **8 seconds** in the four
  images, which sits under Compose's ten-second default `stop_grace_period` so the process
  exits on its own terms. `terp dev` is the one argv an app cannot edit, so it takes
  `--shutdown-timeout`; a non-positive value is refused rather than passed through, since
  uvicorn reads `0` as "cancel in-flight work immediately" and taking that silently would let
  an app think it had set a bound when it had disabled one.

  No runtime check can see an argv, so the control is a test. `test_serving_shutdown.py` pins
  each site and each value, and its last test greps every candidate file for an argv that
  starts a server without the flag — so a **new** way to serve fails even though the test
  never named it. That is the half that matters: the defect was never a wrong value, it was
  that nothing noticed there was no value.

  The same change records the capability, because that omission is why this went unnoticed.
  `terp-cap-realtime` ships in every tagged release and is exported from react-core's public
  surface, but no decision record described it, the word did not occur in this changelog once,
  and ADR 0008 still called the subsystem "future work". ADR 0108 is the record it never had,
  0008's sentence is corrected, the capability README gains a Serving section, and
  `terp guide realtime` — which did already cover the component — now says that mounting it
  changes how the app must be served.

- **Three checks reported success without doing the work.** Three defects of one species:
  something answers "fine" while the thing it names did not happen. Each was found by reading
  the code that produces the answer rather than by a failing run, because none of them could
  fail.

  **`api-docs-drift` was green while inert.** It asked whether a `docs/` directory existed,
  then compared with `git diff`, which reports nothing for an untracked file. Every app with
  documentation of its own — which is most of them — got a permanent green over a comparison
  that could not fail, plus two untracked files after every run. The adoption test is now
  whether the generated pair is **tracked**, answered before regenerating so an unadopted
  project is not littered with artifacts it never asked for. A half-tracked pair is a **red**
  rather than a skip: a diff over one of the two is the same failure in miniature. The diff
  also names the two artifacts instead of `docs/`, which fixes a second defect in the same
  function — an app's uncommitted edit to any of its own documentation was being reported as
  API drift.

  **The idempotency buffer enforced a second body cap that no declaration could raise.** The
  platform documents a per-mount `max_request_bytes` (ADR 0067) as the way to accept a larger
  body. `IdempotencyMiddleware` took its own `max_body_bytes` with a fixed 1 MiB default and
  `install_security_stack` never passed it — three lines under a docstring describing the very
  override map it was not forwarding. So a mount that raised its declared allowance passed the
  outer size limiter and was refused one layer in: the documented lever appeared to work and
  the endpoint still rejected real traffic. The prefix-to-cap resolution moves into one shared
  `_RequestSizeCaps` that both body-bounding middlewares hold, the composition root passes the
  map to both, and the 413 names the cap that actually applied.

  **The escape-hatch budget told a rule with a working opt-out that it had none.** The budget
  is keyed on the marker token (`arch-allow-<rule-with-hyphens>`) and the obvious mistake is to
  key it on the catalog rule name; that answered with "names no rule with a governed opt-out",
  a sentence describing a rule that ships no escape at all. It is how a careful reader came to
  believe a rule refused their design and set out to redesign around it. The message now
  recognises a rule name and states the key it wanted.

- **The breadcrumb trail lined up with nothing, on every desktop shell.** Reported from
  building an app whose chrome puts the trail where the eye lands first, and the complaint
  was not that it was indented but that it looked *wrong* — half a step off the header above
  it, close enough to read as a mistake rather than a margin.

  Three boxes stack in the shell's content column — `appshell-header`, `appshell-main` and
  `appshell-footer` — and the topmost content inside each starts at that box's inline
  padding edge. On a routed view the topmost content in `main` is `Page`'s breadcrumb trail,
  so the trail's left edge **is** main's gutter. The header declared `var(--space-4)` against
  `var(--space-6)` on the other two: two of the three already agreed and the header was the
  outlier, so the trail sat 8px right of the header's own sidebar toggle.

  Not a clean 8px either, which is why it read as broken rather than deliberate. The toggle is
  a 2.25rem box centring a `1em` glyph at `--font-size-sm`, so its **box** sat 8px left of the
  trail while its **glyph** sat 3px right of it: three edges in one column, no two of them
  agreeing. On a phone it was correct by coincidence — `main` steps down to `var(--space-4)`
  below the mobile breakpoint and met the header's fixed value there, which is also why the
  report only ever described desktop.

  The header now takes `var(--space-6)` with a mobile override back to `var(--space-4)`,
  mirroring main's own base-plus-variant pair, so the two agree at both variants deliberately
  instead of at one by accident. Block padding is untouched and stays under the
  `--shell-header-height` floor.

  **No baseline caught this and none could have**, which is the more useful half of the
  report. Every `app-shell` specimen recorded the misalignment as its expected picture on its
  first run: a screenshot says "this is what it looks like", never "these two edges are meant
  to be the same edge". So the fact is stated where a fact belongs — `keeps the content
  column's gutter one measure` reads the inline padding out of all three rule bodies (the
  shorthand's second value or an explicit `padding-inline`, since both spellings are in play),
  holds the desktop three and the mobile pair each to one value, names all of them in the
  failure message, refuses a literal in place of a spacing token, and refuses a mobile
  override that resolved back to the desktop value and left both rules dead weight.
  Reintroducing the old padding fails it with `appshell-header = var(--space-4),
  appshell-main = var(--space-6), appshell-footer = var(--space-6)`.

  Folding the three into one `--shell-gutter` was tried first and is deliberately not this
  fix. `tokens.guard.test.ts` refuses a fallback-less `var()` against anything `tokens.css`
  does not declare, so the property would have to be **published** as a contract token —
  which is shell geometry under ADR 0097 §1 and a new public knob, and wants a record of its
  own rather than arriving as the side effect of an alignment fix. What was missing here was
  the test, not the abstraction.

  Thirty baselines re-recorded, twenty linux and ten win32: the five desktop shell specimens
  in both themes on each platform, plus the five that exist for linux only. Nothing else in
  262 specimens moved, and the mobile shells are among the ones that did not — which is the
  fix's own evidence rather than a gap in it, since below the breakpoint the two gutters
  already agreed and there was nothing to correct. The win32 pairs moved by 459 and 463
  pixels against a `maxDiffPixels` of 0.

### Added

- **`DetailList` takes a `gap`,** as a step on the token spacing scale, like `Stack`, `Grid` and
  `Card` already did. Its absence is why the row distance above was unreachable rather than
  merely wrong: app modules may write neither `style` nor `className` (ADR 0059), so a detail
  list wanting looser rows had nowhere to say so.

  It sets the **row** gap only, and that is a guarantee rather than an implementation detail.
  The column gap is the label-to-value distance in `aligned` and the space between pair groups
  at two pairs per row, both owned by the layout — a caller who could set it would be reaching
  past the layout into its internals, and a `gap` shorthand would reset both. Unset stamps no
  attribute at all, so the layout's own default stands; there is no single default to compare
  against, unlike `Stack`'s and `Grid`'s.

### Changed

- **The page header said the same thing twice, and neither copy was chrome.** Reported from
  building an app whose page chrome puts the breadcrumb where the eye lands first. Two
  defects, one shape.

  *The name was printed twice.* The frame spent two rows: a crumb row with a 2rem floor,
  then an `h1`. `Page` built its trail as `[...breadcrumbs, { label: title }]` and then
  rendered `<h1>{title}</h1>`, so every `DetailPage` in every app showed its own name as the
  leaf crumb and again a couple of dozen pixels below it. That is a duplication in the
  component, not a matter of taste, and removing one of the two was the whole design
  question. The **trail** survives: it carries the path back up, which an `h1` cannot, and
  its leaf is a heading, which a crumb need not be. So `Breadcrumbs` takes `currentAs`, the
  leaf renders as the view's single `h1`, and the page's name appears exactly once.

  *And the band was a width, not chrome.* ADR 0097 §2 shipped "the band" as the page header
  keeping the article's full grid track while the body is capped at a measure. A header at
  track width with no border, no height and no slots is indistinguishable from a title row,
  so the shape that section's own first paragraph describes — a full-width band reading as
  one piece with the app header — was never actually available. It is now four declarations
  on the page header: a negative margin of one gutter each side so it reaches the content
  column's edge, that gutter back as padding, `min-height: var(--shell-header-height)` with
  `box-sizing: border-box`, and a bottom border. The band is the app header's height by
  *reading the app header's own token* rather than by agreeing with it.

  `badges` and `description` fill the room the second row used to take: status pills next to
  the title, then one short lead line, truncated rather than wrapped because the band has a
  height and prose that wraps would set it. Both render nothing when absent — a band that
  reserved space for slots no page filled would put a gap beside every title in every app.

  **Every page renders a trail, even one of a single crumb**, and that is the requirement
  rather than a simplification. An overview's title has to sit in the same boxes as a
  detail's or the name moves the moment you open a record: one code path rendering a bare
  `h1` and another rendering the `h1` inside `nav > ol > li` put the text at two slightly
  different places, and the transition showed it. A trail of one is the overview's title;
  append an ancestor and the same leaf slides right behind its parents, which is the only
  motion there should be. A unit test compares the heading's ancestor chain between the two.

  **`--shell-gutter` is published with it, and that was forced rather than chosen.** 0097 §2
  claimed a bleed "would need a negative margin and therefore an inline site". The negative
  margin is right; the inline site is not, because the sheet knows both variants. But the
  margin and the padding have to agree in sign across rules three hundred lines apart, and
  this release had just fixed a defect of exactly that species — the shell header at
  `--space-4` against main at `--space-6`, which put the trail 8px off the header on every
  desktop shell. So the gutter is a contract token under 0097 §1, one remap moves it for a
  phone (retiring the two base-plus-variant pairs the header and main each carried), and the
  header, main, the footer and the band all read it.

  **One thing genuinely moves, and it is the footer.** It carried `var(--space-6)` with no
  mobile override, so its inline padding stayed 1.5rem at every width while `main` stepped down
  to 1rem beside it; reading the gutter tightens it to 1rem on a phone, 8px left of where it
  was. That is the measure doing its job rather than a casualty of it — a footer indented
  past the content above it was the same disagreement the token exists to end — but no
  baseline covers it, because the 420x900 phone specimens put the footer below the fold. Said
  plainly here because it is invisible to every lane.

  **The chrome is keyed on being inside `appshell-main`,** which preserves 0097 §2's third
  consequence rather than trading it away: "it works with no shell above it at all" is still
  true and still tested. Standalone — the workbench, the unit tests — `Page` renders the
  same one-row band without the bleed, because a negative margin with no `main` to escape
  would drag it out of its container. A `measure="narrow"` frame (`FormPage`,
  `SettingsPage`) keeps the row and drops the chrome, because a form is capped with its
  header (ADR 0098 §3): a Save button a screen-width from its field is worse than one over
  it.

  **The chrome is not gated on the shell; only the bleed is.** Both halves started in one
  shell-keyed rule, which made the comment beside it ("standalone, the band is still a bordered
  row at the header's height") false and left the three new page-header specimens picturing a
  plain flex row that the prose called chrome. The border, the height floor and `border-box`
  are ungated and correct wherever `Page` renders; the negative margin and the inline gutter
  need an `appshell-main` to escape, and so does the surface, which under this release's own
  model a block only paints once it is chrome with an app header to pair with.

  `description` takes `UiTextNode` rather than `ReactNode`, like `EmptyState`'s own: it is
  user-facing prose, so it goes through the localization seam. Typed as a bare node it accepted
  a plain string that never reached the resolver — every other string on the band would
  translate and the lead line would stay in the source language. `badges` and `description` are
  filtered on renderability rather than on `undefined`, because the call a caller actually
  writes is `badges={isPublished && <Badge/>}`: testing `!== undefined` let `false` through, so
  the row existed, was empty, and put a gap beside the title — the exact invariant the band
  promises.

  0097 §2 is amended in place, by building it, which is this repo's convention for an ADR
  whose shape turned out to be narrower than the need. Seventy-two baselines: sixty
  re-recorded and twelve new, both platforms, covering the band with every slot filled, with
  a title alone, on a root page, and crowded by a long title against a wide action cluster.
  The measure lane's assertion changed from `header === article` to `header === article + 2 *
  gutter`, read from the live token rather than pinned at 1586, and that failing was the
  bleed's first proof.

- **A card painted a second colour to say what its border already said.** `Card` filled itself
  with `--color-neutral-0` over a canvas of `--color-neutral-50`, and six more in-flow blocks did
  the same: `HubCard`'s body, the profile card, a `ResourceList` row, an `EmptyState`, a
  `DataView` row rendered as a card, and the full `DataView`'s table frame. Two consequences, and
  neither was a matter of taste. A card dropped onto something that is itself a surface — a
  dialog, another card's body, a page whose canvas an app had themed — repainted it rather than
  sitting on it, which is the frame-inside-a-frame `variant="plain"` exists to escape. And an app
  that themed the canvas found that its blocks did not follow, because their fill named the other
  end of the ramp: the one token an app is most likely to set reached the page and nothing on it.

  An in-flow block is a frame now. Border, radius and padding are the whole of its chrome, and
  what shows through it is the canvas the page already paints — so a themed canvas reaches every
  block, and `variant="plain"` is the base rule minus a border and a padding rather than minus
  three declarations. Three kinds of element deliberately keep a fill, and the line between them
  is what makes the rest legible: an overlay has to be opaque over whatever it covers (`Dialog`,
  `Popover`, toasts, the `Combobox` list), a control needs a surface of its own to read as a
  control against the page (`Input`, `Select`, the secondary `Button`), and the login card is the
  one object on an otherwise empty canvas, where the fill IS the object.

  Every wash that was painting the canvas value moved with it, because on a block with no fill it
  painted nothing. The table's hover and its expanded panel, a code block, a neutral `Alert` and a
  disabled control step one place along the ramp to `--color-neutral-100` — already this sheet's
  hover wash for every control, and already inline `code`'s background, which the block form had
  been disagreeing with. One step along the ramp rather than a value per rule, because the dark
  themes invert it: the same step is darker than the canvas in light and lighter in dark, midnight
  and twilight, which is the direction a recess wants in each. `--color-bg-inset` cannot do that
  job — in those three themes it is declared AS the canvas value, so an inset named from it is the
  one thing that would disappear.

  Selection was the case with a real defect behind it. The band above a table and a selected row
  both painted `--color-neutral-50`, so the band that floats on the canvas painted a rectangle
  nobody could see, and a selected row was the same colour as a hovered one — the checkbox was
  carrying the whole signal. Both now read `--color-interactive-selected`: one mode, one colour,
  top to bottom. With the table's hover reading `--color-interactive-hover`, that family has its
  first two consumers and the unread-token ratchet in `tokens.guard.test.ts` drops from seventeen
  to fifteen. A new declared pairing (`muted-on-selection`) holds muted ink on the tint at AA in
  all five themes — **5.19:1** at its narrowest, in midnight — so the gate measures a surface no
  specimen may ever paint.

  One cost, recorded rather than discovered later: the hover wash and a neutral row tone now share
  `--color-neutral-100`, so hovering a neutral-toned row shows no change of wash. The pointer is
  what says the row is hoverable there. Every specimen that paints one of these blocks re-recorded
  in both platform baseline sets.

- **The type scale was flat at the top, where it matters most.** The single `<h1>` of a view
  rendered at `--font-size-lg` (**18px**) against a card title at `--font-size-base`
  (**16px**) against 16px body copy — one step from the page title to a section heading, and a
  section heading the same size as the prose beneath it. `--font-size-xl` (**24px**) had shipped
  with exactly one reader, so the top of the scale existed and the page that most needs it was
  not using it. A card title takes `lg`, which with 16px body copy and a 14px description
  yields three steps of one published scale rather than three sizes that happen to differ.

  **The page title is the exception, and it is one this entry originally did not make.** It
  took `xl` here, and then the page header became a band later in this same release — see
  *The page header said the same thing twice* below. In a band the title is chrome rather
  than a masthead: it is the breadcrumb trail's leaf, so it renders semibold at the trail's
  own size. `xl` therefore keeps the two readers it had beside the page title
  (`heading[data-size="xl"]`, `login-title`), which is what stops the top of the scale from
  going unread, and `tokens.guard.test.ts` holds that end.

  No prop, and no per-app knob. An app that wants otherwise redefines the two markers from its
  own unlayered `theme.css`, which is what the cascade-layer architecture exists to allow: this
  sheet carries no `!important`, so an app beats it without one (ADR 0094).

  The `line-height` literals on both rules are untouched. Converting them to the published
  scale changes rendered metrics across a dozen components and is a typography pass with its own
  baselines — the ratchet in `tokens.guard.test.ts` holds the count in the meantime.

## 0.13.1 — 2026-08-31

### Fixed

- **The dev server's framing declaration reached the wrong browsers, twice.** 0.13.0 let a
  workbench declare itself as a project dev server's one permitted embedder. Two things about
  that were wrong, and both presented identically: a blank preview pane behind Chromium's
  `localhost refused to connect.`, on an app that was correctly configured.

  **It accepted one origin, and a workbench has several names.** The reasoning was "a preview
  pane has exactly one embedder" — true of a pane, false of a workbench. The same machine
  answers as `localhost`, as `127.0.0.1`, as its own hostname and as a LAN address, and a
  browser's `frame-ancestors` check compares exact strings. Whoever's address bar said a
  different spelling was refused. `TERP_DEV_FRAME_ANCESTORS` now takes a whitespace-separated
  **list of exact origins** (CSP's own syntax): each element validated against the same
  anchored pattern, duplicates collapsed, the count capped at eight, and one bad element
  refusing the whole value rather than being silently dropped. The wildcard ban is unchanged —
  a bounded list of exact origins is not what it was about.

  **And the policy was cacheable.** The document went out with `Cache-Control: no-cache`, which
  means "revalidate before reusing", not "do not reuse". Vite answers a revalidation with a bare
  `304`, RFC 9111 keeps the headers a 304 omits, and the ETag is derived from the document body
  — which does not change when the policy does. So a browser that had visited before an upgrade
  went on enforcing the policy from before it, indefinitely. The dev document now sends
  `Cache-Control: no-store`: a security header whose cache key does not include the header must
  not be cacheable at all.

  Both halves were measured rather than reasoned about, and ADR 0107 records the runs. With two
  of three embedder origins declared, both listed origins frame and the third is still blocked.
  With the policy flipped from deny to allow while the body stayed byte-identical, `no-cache`
  left the frame **blocked** and `no-store` framed it.

  Worth knowing for anyone diagnosing the same symptom: no server-side check can see the cache
  case. A workbench reading the app's header over HTTP gets the fresh policy while the browser
  holds a stale one, so there is nothing to compare — which is why the fix is to make the header
  uncacheable rather than to detect the divergence.

## 0.13.0 — 2026-08-31

### Added

- **ADR 0107 — the dev server names who may frame it.** 0.12.0 mirrored production's origin
  rules into the Vite dev server so that a CDN script fails on the first run rather than at
  deploy. It copied `frame-ancestors 'none'` along with the rest, and that is the one
  directive whose correct value differs between the two audiences: production's document is
  served to a browser, development's is served to a browser *inside a workbench preview
  pane*. So the dev server refused the only thing that ever embeds it.

  The failure was unreadable, which is the worse half. Chromium blocks the frame with
  `ERR_BLOCKED_BY_RESPONSE` and paints `localhost refused to connect.` — a sentence about a
  network failure, over a healthy stack on a published port that opens perfectly in a new
  tab. The directive also bought nothing the mirror was for: a CDN script is caught by
  `script-src`, an external stylesheet by `style-src`, a cross-origin fetch by `connect-src`.

  **`frame-ancestors` in the dev server is now declared rather than literal.**
  `TERP_DEV_FRAME_ANCESTORS` carries exactly one origin; unset, blank or malformed keeps
  `'none'`, so a hand-run `terp docker dev` still gets the strict posture and the escape is
  a visible, greppable declaration (ADR 0103's shape, not a relaxation). The origin cannot
  be a literal in a template — it is a deployment fact, `http://localhost:8420` on a laptop
  and an HTTPS name behind a reverse proxy — so it arrives at runtime. The compose
  workbench passes `${TERP_DEV_FRAME_ANCESTORS:-}` into the `web` service.

  One origin, never a list and never a wildcard: a preview pane has exactly one embedder, so
  a list buys no capability, and `*` would let any page on the network frame a dev server
  holding a signed-in session. The value is validated against an anchored
  `^https?://host[:port]$` rather than forwarded, because the policy is assembled by joining
  on `"; "` — an unanchored value carrying a trailing `; script-src *` would append its own
  directives and rewrite the whole policy.

  **Production is untouched:** the nginx policy of ADR 0104 still says
  `frame-ancestors 'none'`, unconditionally and with no knob. ADR 0104 §4's claim of exact
  origin parity now carries this one named exception.

  Measured in Chromium rather than reasoned about: unset gives `ERR_BLOCKED_BY_RESPONSE`,
  the declared origin frames, and a *different* declared origin is still blocked — the
  declaration is scoped to the origin named, not a blanket permission. ADR 0107 records the
  run.

- **A house style gets an address of its own.** A styling tool that manages several apps had
  nowhere to write: both files it needs — `frontend/src/theme.css` and
  `frontend/layout-contract.json` — are handed to the app as its own, and the rulebook sends
  every agent there to change how the app looks. So an organisation-wide rollout and an
  app's own tweak were the same bytes, and one of them always lost.

  `frontend/src/house-style.css` is that address: empty, tool-owned, imported between the
  framework's tokens and the app's own `theme.css`, so the cascade is tokens → house → app
  and the app's layer wins per token. A house can restyle every app it manages without
  touching a file the app owns, and an app that must differ says so in `theme.css` and keeps
  saying it, because nothing writes there any more.

  The rulebook and `terp guide theming` gain the one sentence an agent needs: never edit
  `house-style.css`, and to depart from a house style declare the token in `theme.css`. The
  agent writes most of the code, and a rule it cannot read is not a rule.

### Fixed

- **`copier recopy --overwrite` silently reverted an app's whole appearance.**
  `copier.yml`'s `_skip_if_exists` listed neither stylesheet nor the layout contract, so a
  re-render — which a legacy-migration path runs — restored the template's empty overlay and
  its `{"contract": "standard"}` declaration, undoing every token and every shell key the app
  had chosen. Silently: no error, and nothing in the diff explaining why the app went back to
  the default palette. All three are skipped now, and `terp version` no longer lists
  `theme.css` and `layout-contract.json` among the files a re-render owns, because it no
  longer does.

## 0.12.0 — 2026-08-30

### Added

- **ADR 0102 — a route declares the operation it performs.** An app's audit trail, its permission
  screens and its access graph all wanted the same sentence — *what does this endpoint do for the
  person calling it* — and each was deriving it separately from the method and the path. That
  derivation is guesswork the moment a route is anything but plain CRUD, and three consumers
  guessing separately drift apart from each other as well as from the truth.

  So it is declared, once, as a typed constant: `@operation(NOTES_DELETE)` on the route, with
  `OperationDefinition` living in the app's own operations catalog beside its permissions.
  `build_crud_router(...)` takes one per generated route. A declared operation feeds OpenAPI's
  `summary` and `operation_id`, so the generated client is named after what the endpoint does
  rather than after the Python closure that happened to implement it, and it travels in the access
  graph for anything reading the app from outside.

  **Coverage is the app's own choice, and the guarantee once chosen is unconditional.** An
  `OperationCatalog` opts into `strict`, and only then does a mounted route with no declared
  operation refuse the boot. What is never optional is *drift*: wherever an operation IS named, it
  must be a catalog constant, never a bare string or a value built inline — the same shape
  `events_reference_catalog` already holds the event bus to. Both halves share one runtime seam and
  are mirrored at build time by `backend/operations_reference_catalog` and
  `backend/routes_declare_operation` (terp-spec 0.29.1).

  The open question ADR 0102 shipped with is settled in the same release: **an operation id is an
  i18n message id**, so an operation's wording joins the localization contract below rather than
  sitting outside it. The example app demonstrates the whole of it — every operation it declares,
  its own and every mounted capability's, has a Dutch entry keyed by the operation id. Those
  translations belong to the app: a capability ships the operation, not its wording, so an app
  translates the ids it mounts.

- **ADR 0106 — an app extends the verify profile.** `terp verify` is documented as the single
  answer to "what does green mean", and that was true of the platform's checks and false of the
  app's: `PROFILES` was a literal an app could select from and never add to. An app with a check of
  its own — a sidecar package outside the default scan, a drift check on an artifact it generates —
  had to put it in a pytest wrapper or a CI step, both outside the command that defines green.

  `[[tool.terp.verify.checks]]` in the app's own `pyproject.toml` declares one: an id, a command, a
  profile to join, a category, and the input globs a change-aware runner needs to prove a rerun
  unnecessary. Every branch of the reader fails closed, because a gate that silently drops a check
  it could not parse is worse than the gap it was opened to fill. An app check may not take a
  platform check's id, and a command carrying an unquoted `&&` or `||` is refused outright: checks
  run as a fixed argv with no shell, so a separator would arrive as an argument and the check would
  report the first command's verdict — a green for something nobody ran.

- **`terp env` — the inner loop's missing command.** Both halves of the platform had a values story
  for a deployed environment and neither had one for the machine the code is written on, where the
  documented route was `cp .app.env.example .app.env` and a text editor. Six subcommands — `init`,
  `set`, `unset`, `list`, `check`, `example` — with the manifest as the allow-list in all of them:
  an undeclared name is refused unless `--declare` makes it real in the same breath, because a
  value under a name `environment.schema.json` does not carry reaches no deployed environment at
  all. A declared secret's value is never printed, and `example` generates the committed template
  from the declarations, so the parity `env-seams` checks is satisfied by running a command instead
  of hand-maintaining a third file.

- **ADR 0105 — localization is a checked contract.** `frontend/no-untranslated-ui` refuses static
  user-facing copy that is not a `UiText` descriptor or `Trans` — bare JSX text, rendered
  expression branches, accessibility text, toast feedback — and `frontend/locale-catalogs-complete`
  refuses a catalog that is missing a key another locale has. A half-translated app used to be
  discoverable only by reading it in the other language.

- **An undrained outbox can say so.** The platform's own durable queue had no operator surface:
  with no worker running, rows sat `pending` forever and the app looked healthy. The reaper cannot
  cover it by construction — it scans lapsed claims, and work nobody claimed has no claim to lapse.
  `terp outbox backlog` reports the queue, and capabilities can register a health detail surfaced
  at `GET /health/detail`. That endpoint is **opt-in and off by default**
  (`create_app(expose_health_detail=True)`): `/health` is mounted outside the policy guard so an
  orchestrator probe can always reach it, and queue depths are business signal.

- **`dependency-hygiene` joins the merge bar, blocking.** deptry answers "is every distribution this
  app imports actually declared", conditional on the app carrying a `[tool.deptry]` section, and it
  is wired into the template rather than only run on the platform itself — the recurring shape ADR
  0106 names, where a generic concern is delegated to a tool the platform never wires for apps.

- **ADR 0103 — the ideology, written down.** Enforce one pattern; never limit a capability. Escape
  by explicit, greppable, budgeted declaration. The design centre is someone building through an
  agent who cannot themselves evaluate a security trade-off. It had governed every decision here
  for a long time without being stated anywhere a new contributor — or a new agent — could read it.

### Changed

- **ADR 0104 — the SPA document carries its own security headers, and the token stylesheet stops
  needing `unsafe-inline`.** `@terpjs/react-core` delivers design tokens through
  `adoptedStyleSheets` instead of an injected `<style>`, which removes the last reason the served
  policy had to allow inline content: the template's production CSP is now `style-src 'self'`.
  Development still carries `'unsafe-inline'`, because Vite injects imported CSS as a `<style>`
  element and its Fast Refresh preamble is inline — but the dev server now serves production's
  ORIGIN rules, so a CDN or a stray origin fails immediately rather than at deploy time.

- **The pinned Terp Standard moves to 0.29.1**, which is the release carrying the two operations
  rules above and the two localization rules.

### Fixed

- **A request whose method was in neither method set could write at the read tier.** The
  read/write split decided authority by membership in one list, with no answer for a method in
  neither, and an unrecognised method fell through to the read tier while still reaching a write.
  Its sibling: the two sets disagreed about case, which reopened the same gap the first fix closed.

- **A WebSocket route escaped both halves of the operations control.** `iter_route_registrations`
  yielded the HTTP verbs and not `@router.websocket(...)`, so a websocket handler was structurally
  invisible to the build-time rule even though the boot check had always covered it — strict
  coverage would have refused a boot the gate called clean.

- **`WARN` coverage was `OFF` wearing a different name**, and the operations catalog carried four
  members nothing read.

- **The CRUD factory named every module's routes after its own closures**, so two modules built by
  the factory produced colliding `operation_id`s in the generated client.

- **`path_id_params_are_uuid` missed an imperative route and any keyword-only parameter.** Found
  while migrating the last three route rules onto the one shared route walk that replaced the same
  traversal written out six times.

- **A generated app could not boot**, and the example app could not import in production and only
  in production: its operations catalog folded in capabilities the production image does not
  install, so the import failed before the app served a request while running fine in the workspace
  where every package is present.

- **`env-seams` now reads `.app.env.example`** — the one file in that seam a human maintains was the
  only one nothing validated.

- **The ownership refusal names routes that exist.** It pointed at a "reviewed maintenance-authority
  capability" that does not ship. It now names the two routes that do work, and states plainly that
  the build half and the composition half are **not equally escapable**: the budgeted
  `# arch-allow-no-manual-ownership-checks` marker clears the gate, and `create_app` cannot read a
  source comment, so taking the marker alone leaves an app that passes `terp check` and then refuses
  to boot. Genuine cross-owner maintenance has no supported route through either half today; that
  gap is now stated rather than papered over with an opt-out that does not reach.

- **`terp env` writes `.app.env` owner-only.** It is the one file in that seam holding real secret
  values — the example is committed with them blank, and every deployed environment keeps its own in
  a sealed store — and it was being written at default permissions, readable by every other account
  on the machine. The deploy path already held itself to owner-only for the same content.

- **A throttled conformance run says so**, instead of failing as a timeout on an unrelated locator.

## 0.11.0 — 2026-08-25

### Added

- **`EmptyState` takes `size="compact"`.** The default is sized to be the only thing on a
  page: generous padding, a 2rem glyph, centred. That is right for an empty list and wrong
  the moment a screen has two of them — stacked, they were 480px of chrome repeating a
  sentence, and the emptiness of one section is not the page's headline. Compact keeps the
  frame and the wording and lays it out as a row, glyph beside the text rather than above it.
  The attribute is stamped only for `compact`, because the full-page block's geometry IS the
  base rule — the shape `Button`'s sizes and the shell's density already take.

- **`Combobox` takes `multiple`: a set-valued field, as a mode rather than a component.**
  There was no sanctioned control for a set, and the absence did not stop anyone — it
  produced comma-separated text boxes, one of them with its legal values listed in a grey
  hint beside it. That last shape is the argument: a closed enum rendered as free text loses
  the validation the value set could have enforced, the hint is documentation the input
  cannot honour, and every consumer downstream parses a string where an array was meant.

  `multiple` is a **discriminated union**, so it decides `value`, `defaultValue` and
  `onChange` together: a plain string handed to a multiple combobox — or an array to a single
  one — is a typecheck error rather than a runtime surprise. Selections render as removable
  tokens; the listbox reports `aria-multiselectable`; each token's remove control is a real
  button and a real tab stop whose accessible name carries the option ("Remove Netherlands"),
  with Backspace-on-empty as an addition rather than the mechanism, because a shortcut is
  discoverable only to someone who already knows it.

  Three behaviours are decisions, not details: **the list stays open on pick and the filter
  clears** (picking one member of a set is almost never the last thing a user wants, and
  closing each time makes three choices three round trips); **a controlled set shows what the
  prop says, not what was clicked** (the same invariant single mode already had); and token
  order follows the **selection** rather than the option list, because a row that reorders
  itself moves the target the user was about to click.

  ADR 0099 §"Amendment" records why this passes that ADR's own bar. Read literally it does
  not: the test is "a component that cannot name a consumer in this framework", and the
  framework's own set-valued screen grants permissions one at a time into a table, which is a
  designed pattern rather than a workaround. It passes on the reasoning §1 used for the two
  components that ADR did build — *the consumers were already there, written twice* — because
  two independent observations of the same defect, each with a named loss, is not
  speculation. Multi-select was never among the thirteen refusals, so this is an omission
  from that survey rather than a re-proposal.

  Deliberately absent: tag *creation* (both observed cases were closed sets, and free entry
  is a different control with a different validation story), drag-reordering, and a
  `Select multiple` — the native multi-select affordance is undiscoverable, and two answers
  to one question is how a component surface stops being honest.

- **A holder that is not this process is a first-class holder now: leases gain a heartbeat,
  a read-back, and a test fixture.** Three gaps reported from adopting the lease seam, all
  one cause — every operation took the granted `Lease` value, whose `epoch` is the fence, so
  the seam assumed the holder is the process that acquired it and is still in memory. An app
  whose worker speaks HTTP (claims in one request, works, reports in another) satisfied none
  of that, and nothing in the API said so: it simply could not be satisfied otherwise.

  **`POST /api/v1/custody/{kind}/{key}/heartbeat`** — so custody comes with liveness.
  Without it a foreign holder's lease degraded to a plain deadline, which is most of what
  the hand-rolled staleness timeout this seam replaced already was. It is a **second
  `ModuleSpec`** (`leases.holder_module(resolve_holder=...)`), not a fourth endpoint on the
  admin router: that router is an operator's window at `ADMIN` with a documented refusal to
  offer a force-release, and a worker proving it is alive is not an operator. The auth
  capability already ships this shape — public-write login beside a `Policy.default()`
  `me` — so two audiences in one capability is precedent rather than invention.

  Its policy is `VIEWER`/`VIEWER`, **deliberately weaker than the default asks of a write**:
  the only thing a heartbeat can change is the expiry of a lease the caller already holds,
  so demanding `EDITOR` would make a worker that leases a resource in order to READ it
  consistently take a write privilege it has no business holding — a gate that looks
  stricter while granting more. What authorizes it instead is the app's own
  `HolderResolver` (principal → holder id; only the app knows what its workers are called,
  and guessing is how an endpoint trusts a holder id the caller merely asserted) plus the
  `epoch` fence, so a late heartbeat from a process already reaped and re-granted extends
  nothing. The worst a stale holder can do is learn that it lost the lease.

  **`lease_for(session, resource, *, holder=None)`** — custody readable by resource, on the
  store contract so both implementations answer identically. `release_lease` also needs the
  granted value, so a holder finishing in a different request than it claimed in could not
  release early; the workaround, letting the TTL lapse with an idempotent recovery, leaves
  every *completed* unit of work in the expired view for the reaper, which puts finished
  work beside genuinely stuck work in exactly the triage list that exists to separate them.
  `holder` narrows the read, and passing it is the safe path rather than a convenience: an
  unnarrowed read returns whoever holds the resource **now**, which after an expiry may be a
  successor, and releasing that is the theft the fence exists to prevent.

  **`terp_leases`** joins `terp_events` and `terp_audit` in `terp.core.testing`. The seam
  fails closed by design (no default store, because a per-process lease would let two
  workers hold one resource) and that cost was unbudgeted: the first lease call in a test
  process raises, so adopting leases broke every service-level test touching a claim, and
  the app's remedies were to reach for the non-public `configure_leases` or compose a whole
  runtime for a test that wanted one store. The fixture also carries the clock, because a
  reaper cannot be tested any other way — a lease expires by the passage of time, so a test
  that cannot move time can only assert nothing has lapsed yet. The in-memory store stays
  unmarked, so `require_durable_leases=True` still refuses it: this makes a lease testable,
  not durable.

  ADR 0095 §§9–11 record all three, and what the amendment deliberately does not add: no
  force-release, no holder-facing lease listing, and no platform-chosen heartbeat interval
  (how often a holder reports is a property of the work it is doing).

- **`terp verify` runs the app's own declared package boundaries, so the guide and the
  profile stop contradicting each other.** `terp guide package-boundaries` tells an app to
  express a package boundary as import-linter contracts and then run `uv run lint-imports`
  in CI; this profile is documented as exactly what CI enforces. Both could not be true for
  any app that followed the guide, and the app paid the difference: it wrote a pytest
  wrapper shelling out to the console script so `uv run pytest` would cover it, or it
  forgot the second command and shipped a declared boundary that nothing verified.

  The new `package-boundaries` check fires whenever `[tool.importlinter]` is present, in
  all three profiles, immediately after Terp's own rules — the pairing the guide already
  described as "two commands, not one", now one. Declaring contracts is the whole adoption
  step; there is no second command to remember and no workflow to edit, because the
  template's CI runs `terp verify --profile full` and delegates the list.

  **Declared-but-unrunnable is a RED, not a skip**, and that is the asymmetry worth
  stating: an app with no contracts skips with a note (an upgrade must never fail a gate
  for a seam the app never wired), but an app that declares contracts without installing
  the linter has a boundary nothing can check, and reporting that as a pass is the exact
  failure this check exists to remove. The table is read as TOML rather than matched as
  text, so `[[tool.importlinter.contracts]]` alone is enough — it creates the table — and
  the word inside a comment is not.

### Changed

- **The dev server's silent watcher failure is documented, and its flag is findable.**
  Vite watches for file events and some filesystems deliver them unreliably or not at all.
  The failure is silent: the server keeps serving the last build it saw, so a frontend edit
  appears to have had no effect and nothing reports an error — long enough to screenshot a
  screen that no longer exists in the source, and to conclude a change did nothing.
  The escape hatch already existed (`TERP_DEV_FORCE_POLLING`, read by `vite.config.ts`) and
  was reachable only by reading the Compose file that sets it, with a comment scoping the
  problem to "Docker Desktop mounts, volume-backed checkouts". It is not Docker-only — a
  plain Windows checkout on a synced or virtualised drive drops events too. The generated
  README now names the symptom before the flag, because the symptom is what someone has in
  hand when they need it.
- **`Tabs` renders a single usable tab as bare content**, with no tablist and no tabpanel. A
  tab set over one tab spends a row of the screen to offer nothing, and to a screen reader it
  is worse than decorative: it announces "tab 1 of 1" and the only affordance is already
  selected. Dropping the panel with it is correct rather than convenient — a tabpanel exists
  to be labelled by the tab that reveals it, and there is nothing left to reveal.
  A single **disabled** tab keeps its chrome, deliberately: there the tab set is carrying
  real information (this section exists and is unavailable), and rendering its content bare
  would show what the caller marked unreachable.
- `apps/workbench/.playwright-browsers/` is gitignored. It is needed rather than optional on
  Windows — the default location under `%LOCALAPPDATA%` is refused execution by Group Policy
  on a managed machine, so recording the win32 half of a baseline pair requires
  `PLAYWRIGHT_BROWSERS_PATH` pointing somewhere policy allows. 700MB, and it was not ignored.

- **The DataView's surface belongs to the table, not to the whole view.** It used to wrap
  everything — one card holding the toolbar, the table and the pagination, divided by a
  border under the toolbar and another over the pagination. That reads as three bands of one
  object, and it cost twice: the table's cells sat flush against the outer frame with nothing
  but cell padding between the first column's text and the card edge, and the toolbar's
  controls sat inside a surface they do not belong to.

  The surface moves down one level, onto whatever occupies the table's slot, and the toolbar
  and pagination float on the page background. The table becomes the object; the controls
  above and below it become controls. This also dissolves the flush-to-the-edge problem
  rather than padding around it — the table's own frame is the edge now, and
  `--density-cell-pad-x` is already the inset from it.

  The alternative was keeping the card and adding inline padding to the table inside it.
  Rejected: it fixes the symptom by making the card thicker, leaves the toolbar inside a
  surface it is not part of, and leaves two nested frames whenever the view is empty.

  Consequences worth stating rather than discovering. The toolbar's own background and
  divider are gone, and its previous justification is answered rather than dropped: that
  background existed so the **embedded** variant would not show the page canvas through the
  band, and showing what is behind it is now the intent in both variants — the page in the
  full variant, the app's own card in the embedded one. The toolbar's inline padding is gone
  too, because it aligned the controls with the table's first *cell*, and the alignment
  target is now the frame, whose position does not move with density. Selection mode keeps
  its fill, since it marks a mode, but as a surface of its own with its own padding and
  radius. And the empty state keeps its dashed frame: with no card around it there is nothing
  left to duplicate, and a dashed frame is the right marking for the slot where a table would
  be.

- **`AppShell` renders no footer unless the app asks for one.** It used to default to a
  muted line with the app's own title — on every screen of every app, restating what the
  header and the browser tab already say, and costing vertical space on exactly the viewports
  with least of it. `footer` is the switch now: pass content to get a footer, pass nothing to
  get none. The `contentinfo` landmark goes with it, which is the right half to lose — an
  empty landmark is somewhere a screen-reader user can navigate to and find nothing.

### Fixed

- **The first screen of every Terp app had two unlabelled inputs.** `LoginView`'s email and
  password fields were labelled by placeholder alone — no `<label>`, no `aria-label`, no
  `Field`. A placeholder is not an accessible name and it vanishes the moment someone types,
  so the field a user is halfway through filling had nothing identifying it (WCAG 3.3.2), and
  neither input could be found by `getByLabel` — making the one screen every app ships the
  one screen its own tests could not address by name.
  The framework's answer was already in the package: `Field` wraps a control in a `<label>`,
  which is why it needs no id wiring, and its own docstring calls it "the centralized,
  accessible way every module authors inputs". Both fields now use it. The `autoComplete`
  tokens stay, and the comment recording them is deliberately left in place because it dates
  the omission: an autocomplete token was considered for these fields and a label was not.
  The existing test reached for `getByPlaceholderText`, which was itself the symptom — a
  placeholder was the only handle these inputs had. It addresses them by label now.
- **The breadcrumb trail marked an ancestor as the current page.** On every detail route the
  trail emitted two `aria-current="page"` — one on the crumb for the parent listing, one on
  the current crumb — plus a stray `.active` class and `data-status="active"` that made an
  ancestor look like the page you are on.
  The cause is worth recording because the fix already existed twelve lines away. The
  shell's own `renderLink` pins `activeOptions={{ exact: true }}` and its comment explains
  exactly why: *"Prefix matching is what broke that: it marked every ancestor active, so
  `/settings` and `/settings/users` were both current at `/settings/users`."* The renderer
  published through `NavLinkContext` — the one `Breadcrumbs` and `HubCard` use, whose entire
  job is rendering ancestors — was left on the router's default prefix matching. Now exact,
  so a crumb is current only when it IS the URL, and the current crumb is a span rather than
  a link.
- **A table's header typography depended on whether the column was sortable.** Any table
  mixing sortable and non-sortable columns rendered its header row in two treatments at
  once: the plain `th` uppercase with 0.04em tracking, the sortable one sentence case with
  none, side by side. `font: inherit` on the sort button is not enough — the `font` shorthand
  carries neither `text-transform` nor `letter-spacing`, and the UA stylesheet resets both on
  form controls. Both are now inherited explicitly.
  The screenshot lane could not have caught it: it needs one specimen with both kinds of
  column in a single table, and every specimen had one kind or the other.
- **The column sort control was a 17px-tall target in a 34px cell.** Half the cell went
  unused by the most-used control in a data app, clearing WCAG 2.5.8 only through the
  spacing exception. The button's block padding now mirrors the header cell's and is pulled
  back out by a negative margin, so it fills the cell it sits in. No layout moves — the
  button grows into padding the `th` already reserved.
- **A generated app was briefed on three page archetypes when six ship.** `FormPage`,
  `SettingsPage` and `SplitPage` shipped in 0.10.0 and four documents went on listing
  `Page` / `OverviewPage` / `DetailPage` / `HubPage`, including the template's own
  `AGENTS.md` — so a new app and its agents were told half the archetypes exist.
  Held by a gate now, and **the unit is one enumeration rather than one file**, which is the
  whole gate: a per-file check passes as soon as the file mentions every name *somewhere*, so
  a document carrying two lists satisfies it with one of them correct. That is not
  hypothetical — it is what the first version of this gate did, and emptying one of
  `template/AGENTS.md`'s two lists left it green. The set is read from the layout contract,
  where it is already normative, because a list maintained in the gate is the thing that went
  stale in the first place.
- **`layout.manifest.json` is reachable through its export and not through the path it looks
  like.** The subpath `@terpjs/react-core/layout.manifest.json` resolves; the file sits at
  `src/layout.manifest.json` inside the package, so a literal
  `node_modules/@terpjs/react-core/layout.manifest.json` is a 404. ADR 0100 now says so,
  because of who that artifact is for: two of the three consumers it names — an agent with
  file access, and a human — reach for the path before the resolver, and a 404 there reads as
  "this release does not publish it" rather than "look one directory down".
- **A passing check's adoption hint reached nobody, for one of the three checks that skip.**
  The runner prints a passing check's output only when it carries the `note:` prefix, which
  is what makes an ok-but-skipped hint visible in the mode humans read. `routes-drift` and
  the API-client skip carried it; `api-docs-drift` did not, so *docs/ not committed - drift
  check skipped (commit docs/ to enable)* existed only in `--format json`'s `output_tail`.
  A silent opt-in announced in machine mode does not get adopted, and the hint IS the
  adoption mechanism.
  Fixed for that check and then held for the class: the gate now asserts the prefix on
  **every** adoptable skip rather than on one of them, because the failure mode is a newly
  added skipping check, which no test of an existing check can see. The distinction it
  keeps is *adoptable* versus *inapplicable* — `no frontend/ - route types not applicable`
  stays plain on purpose, since a backend-only app has nothing to turn on.
- **`terp smoke` could not run any app on the per-module schema layout — the command that
  exists to answer "is it my app or my environment?" was unavailable to a whole class of
  app.** Per-module schemas are PostgreSQL-only (ADR 0070) and this command substitutes a
  throwaway SQLite, so the platform refused its own combination: not a degraded run, no run
  at all, and no answer to either half of the question.
  The layout is now translated the way container paths and container addresses already
  are — and only when the substituted database cannot honour it, so `--database-url`
  pointing at a real PostgreSQL preserves the app's own layout and translates nothing.
  Every translation is also **announced** now (`SmokePlan.translations`), which the two
  existing ones were not: a run whose configuration this command moved is not evidence
  about the configuration the app ships, and a reader comparing a green smoke against a red
  deployment has to be able to see which knob was turned.

- **Eight framework strings could not be translated, and the guard that should have caught
  them was structurally unable to.** `locale.test.tsx` asserts every framework string is
  translated in every shipped locale, and it passed at 100% the whole time — because it walks
  the string TABLE. A hardcoded `aria-label="Clear selection"` never becomes a `TerpStrings`
  key, so "every framework string is translated" and "this control cannot be translated at
  all" were both true at once. That is what "translations are not always present" looks like
  from inside an app: most of the chrome localises, a few controls stubbornly do not, and
  nothing goes red.

  Routed through the table now, with Dutch: the Combobox's clear control and its two listbox
  messages, the DatePicker's two month steppers, and both date pickers' placeholders.

  **Two defect shapes, and the second is the one that survives review.** A hardcoded
  attribute is obvious once you look. A `UiText` prop *defaulted to a plain string* is not:
  the prop is translatable, the default is not, and an app that never passes it shows English
  in every locale, because a plain string resolves as-is and no resolver can reach it. The fix
  is not a descriptor default either — it is to leave the default `undefined` and fall back to
  a `TerpStrings` key at the use site, so the app's own catalogue answers when the caller says
  nothing. Four of the eight were this shape.

  A new source-walking gate closes the round trip, and it earned its place immediately: it
  found the two `DatePicker` placeholders that this entry's first pass had missed. Both halves
  are mutation-proven. Its allowlist has three entries and is deliberately not a migration
  baseline — the chrome is already routed, so a growing list would mean the opposite of what
  the gate is for.
- **A tooltip rendered below content, sometimes.** `[data-terp="tooltip"]` wrote
  `z-index: 1` with a comment arguing it was "a local lift within a stacking context rather
  than a place in the app-wide order". That is sound about its anchor and wrong about the
  page: `tooltip-anchor` is only `position: relative`, which establishes **no stacking
  context**, so the `1` competed in the root context against a sticky header at 30 and an
  open popover at 60 — and lost. "Sometimes, not always" is exactly what a level that depends
  on whichever ancestor happens to create a context looks like. It reads `--z-index-tooltip`
  now.

  Held by a new ratchet, because a published scale with nothing guarding it is a convention
  rather than a contract: every `z-index` in the sheet must read the scale or be a **recorded
  local lift** with its reason. One entry qualifies — the DataView column resizer, which
  really is scoped to its cell. Mutation-proven: putting the tooltip back to a bare `1` fails
  it by name.

  Not fixed by this, and worth knowing: an ancestor with `overflow: hidden` still clips an
  absolutely positioned tooltip whatever its level. The remedy is the one `popover-panel`
  already uses — `position: fixed` with measured coordinates — and it is a change to the
  component, not to the sheet.

- **The DataView drew a double border along its last row, and across its own rounded
  corners.** The `full` variant carries a 1px border and a radius; the last row's
  `border-bottom` sat a pixel inside it, and with no `overflow: hidden` it ran straight
  through the bottom corners. The `full` variant's own comment had already named this and
  deferred it to "its own commit" — this is that commit. The last row draws no bottom border,
  which is the fix rather than clipping the container: `overflow: hidden` there would trap the
  horizontal scroll container and any overlay a cell renders, which is why that comment
  refused it.

- **A DataView's empty state drew a second frame inside the first.** `DataView` renders a
  bare `EmptyState`, whose dashed border landed a pixel inside the view's solid one — two
  rectangles, one dashed and one not, describing the same box. Nested in a DataView the block
  now draws no frame of its own; it keeps its glyph, wording and padding, because only the
  frame was duplicated.

## 0.10.0 — 2026-08-25

### Added

- **ADR 0101 — a development-only channel into a running app.** A tool that embeds an app in an
  iframe cannot see into it, by design, so an operator watching their own app has to DESCRIBE the
  button they want changed. The information was already there and already closed: every
  sanctioned component stamps `data-terp`, and the inventory is a pinned list with a ratchet
  failing in both directions on a name added or removed. What was missing was a way to ask.

  `@terpjs/react-core` now installs a `postMessage` listener that answers questions about the
  page's own structure — and the first decision is the one everything else rests on: **it exists
  only in a development build.** The module sits behind `import.meta.env.DEV`, which a production
  build folds to `false` and strips the module with, so a deployed app carries no listener at
  all. Not a disabled one, not a configurable one. The same mechanism the template already uses
  for its dev sign-in credentials, and the same reasoning.

  The tool speaks first and the FIRST one wins: the app records the origin and the window of the
  first well-formed handshake and answers that one alone. First-come rather than validated,
  because there is nothing here to validate against — a preview URL is built by overwriting the
  path and clearing the query, so there is no channel to configure an origin through, and the two
  are deliberately different origins in the first place. The opaque `"null"` is refused outright,
  being what a sandboxed iframe, a `file://` page and a `data:` URL all report. The window is kept
  as well as the origin because `window.parent` is the embedder only when there IS one: open the
  app in a tab and a reply addressed there reaches nobody while looking like it worked.

  A reply carries three things and they are named exhaustively: markers, tag names, and the route
  path. No text, no values, no attributes. The route path is on that list rather than glossed over
  — `/records/42` carries an identifier, and an earlier draft of this entry said "structure, never
  content" while sending it. A rectangle used to leave too; nothing consumed it, so it does not.
  Markers and tags are checked against the shape every name in the inventory has and a step that
  fails is dropped, because this code cannot tell a component's marker from a string an app put in
  the same attribute. Asserted rather than described, in two directions — the test serialises a
  whole reply and fails if the words on the page appear in it, and it pins the reply's KEYS,
  because serialising cannot see a field somebody adds later.

  ADR 0006's quadruple is deliberately incomplete and §5 names which halves and why: there is
  nothing for a build-time rule to check, because this is not something an app writes, and
  nothing for an escape hatch to be an exception to.

  Every refusal has a mutation behind it and all of them are red; `previewBridge.test.ts` is the
  list. Four took a second attempt, each a gate that passed with the bug in place: an unreachable
  null guard no test could reach (the state model now carries the asker in the select-mode
  variable itself, so the branch is gone rather than untested); the reply TARGET, which nothing
  asserted was the asker rather than `"*"`; the reply DESTINATION, asserted through a spy that
  jsdom makes equal to `window`, so a reply that would reach nobody in a real tab looked correct;
  and the single-installer scan, which globbed `.tsx` only while most of the package is `.ts` —
  proved blind by adding a call to a `.ts` module and watching it stay green.

- **ADR 0100 — the layout declaration is one document, and the standard says so.** The template
  shipped a defect written as advice. `frontend/layout-contract.json` has governed the
  `terp/layout-contract` lint rule since ADR 0079; the runtime half read nothing from it and took
  a `layoutContract` string in TypeScript instead. So a scaffolded app declared one fact twice,
  and `main.tsx` said so three lines above the duplicate: *"keep the two in sync"*. That is an
  unenforced invariant with a human assigned to it — delete either side and the app keeps a
  build-time rule with no runtime check, or a runtime check no lint agrees with, and nothing
  reports the mismatch. The same sentence was in `template/AGENTS.md`, the generated app's own
  `AGENTS.md`, the react-core README and the option's doc comment: four copies of an instruction
  to maintain a duplicate.

  The app now imports the file and passes it in (`renderTerpApp({ layout })`), so both halves
  read the same bytes, and it carries the shell's shape under `shell` —
  `density`, `navPlacement`, `contentWidth`. Those three shipped in this release as bootstrap
  options only, which made the shape of an app's shell reachable by editing code and by nothing
  else; declaring them in a file is what lets a tool read and rewrite them.

  **Three refusals, fail closed when the router is composed**, beside the duplicate-nav-group
  refusal already there. A value outside its enum, because a JSON file is not typechecked and
  `"density": "compakt"` would otherwise reach the shell as an attribute value nothing styles. A
  key this release does not read, at either level — the cost is real and the right way round: an
  app is told the release cannot honour a key rather than told nothing while the key sits in the
  file looking effective. And one fact declared twice, INCLUDING when both sources agree, which is
  the tempting exemption and is declined: two sources holding the same value is exactly the state
  that rots, and once the file is what tools edit, the tool becomes the one making a change that
  does nothing. Every conflict is named at once, with both values.

  Opt-in and non-exclusive per ADR 0009: an app passing no declaration is on exactly its previous
  path, and `layoutContract: "standard"` alone stays legal.

  **The typing was measured, and the obvious version was wrong.** `resolveJsonModule` types an
  imported JSON string as `string`, never as its literal, so declaring the unions on the
  declaration interface would have shipped a template that stops typechecking the moment an app
  filled the shell section in — the one thing the section is for. Checked with a real `tsc` run
  before choosing, then re-checked that a filled-in file compiles. Which means the runtime enum
  check is not defence in depth: it is the only check that key ever gets.

  The vocabulary is normative in the standard as `layout-declaration.schema.json` (spec 0.26.1),
  splitting portable from per-stack the way `restricted-surface.json` does — `contract` is a plain
  string because contract names are per-stack, while a density means the same thing anywhere. This
  stack's resolver is parity-tested against those enums in both directions, enforcing rather than
  skipped, and verified to enforce by drifting one enum.

  **The palette an app opens on joins the same document** (amendment, same release). It was
  left out on the grounds that it is appearance rather than layout — a real distinction and
  the wrong one to act on, because `defaultTheme` was exactly as unreachable to a
  file-editing tool as `density` was. It is a TOP-LEVEL key rather than a `shell` key, and
  the reason is the portable/per-stack split rather than the taxonomy: `shell`'s defining
  property is a normatively fixed vocabulary, and palette names are a stack's own to publish.
  So it follows `contract`'s half of that split — a plain string, values in the catalog
  entry's non-normative reference field, one reserved portable name (`system`, the viewer's
  own platform preference). The enum is the framework's existing `THEMES` registry, imported
  rather than restated, which is what moved the theme names into `themes.ts` — a leaf module
  with no React and no DOM, so a resolver whose job is validating a JSON file does not pull
  the icon set and the component stylesheet in behind it. An unknown palette is refused, not
  fallen back on: `data-theme="midnite"` matches no block, so the app would render the base
  palette with nothing anywhere reporting that the file was ignored.

  Six mutations, all red, over the six lines that carry the key from the file to the `<html>`
  attribute — including the two a resolver unit test cannot see (the value handed to
  `ThemeProvider`, and the key's presence in the explicit set the resolver compares against),
  which are gated on the rendered attribute instead.

  **`shell.navGroups` joins the document too, and it is its first nested shape.** A navigation
  group spans modules, so no module can own one — which left the app's own code as the only
  place one could be declared, and the order of an app's navigation out of reach of anything
  that edits files. It goes UNDER `shell` while the palette above does not, and one test
  decides both: `shell` holds the keys whose vocabulary the standard fixes normatively. Palette
  names are a stack's own to publish; what a navigation group's fields are called and mean is
  the same anywhere, and only the values are the app's.

  An entry is `id`, `label` and an optional integer `order`. `label` is a plain `string` where
  the runtime `NavGroup` has `string | null`, and `""` is how a file spells `null` — the
  standard's minimal validator cannot express "string or null", and
  optional-with-absent-meaning-none would have given back the very property the runtime type was
  chosen for: that having no label is a decision the declaration STATES rather than a key
  someone forgot. An empty `id` is refused here and accepted by `groupNav`, which is the same
  split this release already draws between a render-time fallback that must stay total and a
  compose-time refusal that must not. Duplicate ids are refused where they always were, in
  `buildAppRouter` — which now reads the RESOLVED list, so one message covers a duplicate from
  the file and one from the option alike.

  Twelve mutations, all red, and two of them only after the assertion meant to catch them was
  rewritten — both were tests that passed with the bug. One compared `aria-label` /
  `aria-labelledby` ATTRIBUTES against `""`, which an unmapped empty label never produces: it
  produces a label element containing nothing and a list pointing at it, so the list claims a
  name and has none, which no attribute check and no role-name query can see. The other declared
  the groups in the order they were meant to render in, so with the sort key dropped they tied
  at zero and the stable sort returned the assertion's own expectation.

  **And the vocabulary is now published, so a tool can read it from the app it is editing.**
  `@terpjs/react-core` exports `./layout.manifest.json`: this document's schema with the
  per-stack value sets filled in, which puts it in every app's `node_modules` beside the
  resolver that enforces it. The inversion is the point — an unknown key is REFUSED at compose
  time, so a tool working from its own idea of the vocabulary writes a key in good faith and the
  app stops starting. Reading it out of the app removes the guess. Same artifact ADR 0093 §4
  published for tokens, same stated audience.

  Hand-written and gated rather than generated, for the reason the theme union is: generating it
  would need a TypeScript loader in a build step this package does not have, and the titles and
  descriptions an operator reads in a form are not derivable from source at all.
  `layout.manifest.test.ts` holds every machine fact in it to the literal it mirrors — and the
  export subpath too, because a rename would leave every other assertion green while the
  published path 404s in the only place the file is ever read. Seven mutations, all red.

  **An adversarial review of the three additions above found twenty-two things, and two of
  them were defects rather than claims.** `renderTerpApp`'s explicit option set omitted
  `navGroups` while `buildAppRouter`'s carried it, so the two resolve calls did not receive the
  same options and a groups conflict declared through the entry point apps use was invisible —
  the author fixed the conflict it did name, re-ran, and hit a second one, which is exactly what
  naming every conflict at once exists to prevent. And `ThemeProvider` read a stored `"system"`
  as "nothing stored", so a declared palette overrode a person's own choice to follow their
  platform on every reload, while the menu reported the app's palette as active; that was
  survivable while `defaultTheme` was an option a handful of apps passed and became the
  documented behaviour of a documented key the moment any app could declare it in a file.

  Four of the rest were tests that passed with the bug. The forwarding gate asserted a refusal
  `renderTerpApp` now raises itself, before the router is reached, so it stayed green with the
  line it guards deleted. The manifest gate asserted that every property declares *a* type,
  never *which*, and never compared the emptiness floors: retyping the group list to an object
  and the sort key to a string left all eleven assertions green while the resolver refuses both
  by name. Its required pair was compared against a copy of itself rather than against the
  resolver. And a router test's comment named a mutation that test cannot observe. All four are
  now real, with ten mutations over the fixes, all red. ADR 0100 carries the full account,
  including the sentences in its own earlier amendments that were untrue.

  **`shell.brand` is the last of the things an app could only say in its own source**, and the
  one with a tool already waiting for it: an operator uploads a logo, and there was nowhere to
  put the answer except that app's TypeScript. Two optional paths, `logo` and `logoDark` —
  PATHS rather than elements, which is the whole reason it can be declared at all, since a file
  is something a tool can put somewhere and a rendered element is not. The bootstrap options
  stay legal for an app that wants an inline SVG or a component.

  The dark counterpart is declared rather than derived, because a mark with fixed colours
  cannot survive a dark background and nothing here can tell whether a given file can. Neither
  key is required: requiring the counterpart would force every app to claim a second asset it
  may not have.

  The duplicate refusal lives in `buildAppRouter` rather than the resolver, and it is the first
  key where that is true — the two sides are a path and a rendered element, which are not
  comparable, so the message names the slots instead of pretending to compare them.

  The template's commented example is the part worth reading: it showed
  `logo: <img src="/logo.svg" alt="" />`, which is exactly the shape a tool cannot write. It
  now shows the two lines of JSON. Nine mutations, all red.

  Two mutations, both red, on the two lines that carry the file to where it matters: pointing the
  shell back at the raw option (the resolver runs and its answer is discarded), and deleting the
  forwarding line from the one-call entry point. The first also closes a gap two comments in this
  repo name and neither closed — nothing asserted that ANY shell option reaches the shell.

  ADR 0100 §6 records what is deliberately NOT built: a build-time validator. `@terpjs/spec` is a
  dev dependency of the lint package, so a lint rule cannot read the standard's schema in a
  consumer's app; validating there needs either a new runtime dependency for every app or a third
  copy of one enum table. Declined on balance, with the condition that would change it.

- **ADR 0099 — the component gap, and the thirteen things that are not in it.** Eighteen candidate
  components were raised against `@terpjs/react-core`. Six shipped; thirteen are refused, and the
  refusals are the product rather than a by-product. A decision that lives only in someone's head
  gets re-proposed every few months and costs the same survey each time, so each one is written
  down with the evidence that decided it and with what would change its mind.

  The test is the one the framework has applied since ADR 0096 §4: a component that cannot name a
  consumer **in this framework** is declined, and "an app might want it" is not a consumer. It
  cuts both ways — `Avatar` and the `Code block` substitution were built precisely because their
  consumers already existed, written twice.

  Declined: `Skeleton`, `Progress`, `Accordion`, `Collapsible`, `ButtonGroup`, a standalone
  breadcrumb, a standalone pagination, a second table, a code viewer, a JSON viewer, a diff viewer,
  a download primitive, and `FieldArray`. Several were already shipped under another name; several
  had no surface in the framework to apply to at all.

  The form seam is refused with them, and the measurement is the argument: `minLength`, `maxLength`
  and `pattern` appear **zero times** across the package, the example app and the template. The one
  client-side constraint in the codebase is prose — a hint reading "At least 16 characters" on an
  input that could carry `minLength={16}`. The validation gap was four unwritten HTML attributes,
  not a missing library, and what was genuinely missing was the server's per-field message.

  A `zod` / `react-hook-form` dependency is refused on two grounds that survive scrutiny — the
  usual one, that react-core has no runtime dependencies, is simply false; it has two. react-core
  publishes SOURCE, so a form library's types enter its public surface and an app on a different
  major gets two instances where `instanceof` fails silently; and the library's value is
  uncontrolled-input performance on large forms, while the largest packaged form is three fields.

- **`restrictedElementGuidance` gains its second entry, for `table`.** ADR 0096 §4's precedent:
  "use ConfirmDialog" was wrong advice for an edit form and the fix was the sentence, not the rule.
  "Use DataView" is wrong advice for a static five-row table unless it names the recipe —
  `variant="embedded"` plus `new InMemoryDataViewRepository(rows, { getRowId, getValue })`. An
  author who
  reads advice that does not fit reaches for the raw element, so the lint message is where that
  decision has to live.

- **`Input type="password"` grows a reveal toggle.** Four password fields ship in this package and
  the example app, none of them could be revealed, and no app could add the affordance itself: the
  toggle needs a positioned wrapper and `BOUNDARY_SPEC` refuses both `style` and `className` in
  module files. That is the `Button.fullWidth` case exactly — a shape the framework can produce and
  its consumers cannot ask for.

  The TYPE decides, so there is no new export and no new prop. The sheet already states the rule
  this follows, about `input` and `textarea`: "only their geometry differs, so the element type
  carries that — no second attribute for a distinction the tag name already makes." A
  `PasswordInput` would be the `LoadingButton` mistake, a second name for one `<input>`.

  The toggle wears the existing `iconbutton` marker rather than a new one — it already gets the
  shared transition, hover wash and disabled treatment from that rule — so the sheet's enumeration
  of its wearers goes from sixteen to seventeen in the three places that count them. One new
  marker, `input-password`, for the wrapper; two new glyphs, `eye` and `eye-off`; two new strings.

  **The risk was never the toggle.** `Input` stops returning a bare `<input>` for one value of
  `type`, and `Field` clones its control to inject `aria-describedby` and `aria-invalid` while the
  sheet's invalid border is `input[data-terp="input"][aria-invalid="true"]` — a single-element
  selector. Spread the props onto the wrapper and the attribute lands on one element while the
  marker sits on another, the selector matches neither, and every password field with a hint or an
  error silently loses its red border. There is one such field in the example app today. The spread
  goes to the inner input, and a test pins it there.

  Riding along, because it is the same four fields: none of them declared an autocomplete token, so
  no password manager offered to fill or save the sign-in form. `username` and `current-password`
  on the login screen; `new-password` where an admin sets someone else's, which is never the
  browser's own saved credential.

  Five mutations, five reds: the props spread onto the wrapper, the toggle's accessible name
  removed (ten axe failures, which is how that lane earns its place here), the toggle left as a
  submit button — one click from posting the form it sits in — every input wrapped rather than only
  password, and the padding reservation deleted so the glyph sits on top of the value.

- **Density reaches the shell, and the comfortable island exists (ADR 0094 §4, ADR 0098 §5).** `AppShell`
  takes `density`, threaded through `buildAppRouter` and `renderTerpApp`: one attribute on the
  shell root, from which every control height and cell padding follows by token inheritance,
  with no prop on anything below.

  Shipping that alone would have created a defect, and `DataView`'s own docstring had been
  describing it for two releases: *"inside an already-compact subtree, `density="comfortable"`
  does not make [anything comfortable] … until the shell takes a density of its own."*
  Comfortable was the **absence** of an attribute, and an absence cannot override an ancestor.
  That was harmless while nothing could make an ancestor compact. A shell density makes
  `AppShell density="compact"` + `DataView density="comfortable"` a legal combination that
  silently does nothing — the shape this phase keeps refusing, most recently in the union
  that makes `Select`'s two forms mutually exclusive. (A running tally was written into five
  places in one commit and two of them said three. A citation keeps where a count rots.)

  So comfortable gained named tokens and a rule of its own, which is the vocabulary ADR 0094
  deferred *until something asked*. The mechanism is the compact rule mirrored, and it composes
  through **inheritance rather than specificity**: the nearest ancestor carrying either
  attribute sets the live tokens for its subtree, so an island simply re-sets them, and the two
  selectors never match the same element so they never compete. Unlayered, for the compact
  rule's reason — inside a layer it would lose to the contract's own `:root` values whenever the
  attribute lands on `<html>`.

  Zero-diff by construction and checked as such: the comfortable values *are* the `:root`
  values, so stamping the attribute where nothing above is compact computes exactly what it
  computed before — all **236** existing baselines byte-identical at that commit, including
  `dataview-compact`.
  What the island costs is one specimen with two tables, because one table cannot show an
  island: deleting the rule collapses them into each other and repaints 20,274 pixels.

- **The sidebar paints from its own colour family, three releases after that family shipped
  (ADR 0098 §6).**
  `--color-sidebar-bg` / `-fg` / `-muted` / `-accent` / `-border` were declared in **all five
  themes** and read by **nothing** — twenty-five declarations, zero readers. That is the offence
  `--color-fg-on-brand` was deleted for; the difference is that there the vocabulary was wrong,
  and here it was right and the readers were missing. So wiring is the fix and deleting would
  have been the mistake. It went unnoticed because `tokens.guard.test.ts` tracked three token
  families and `--color-` was not one of them; it tracks this one now, as an empty list.

  Mostly inert, **recounted** rather than estimated: **fifteen** of the twenty-five already
  equalled the neutral the sheet was reading — background, foreground and border agree in every
  theme except the light background. Ten move, in three groups, and an earlier draft of this
  entry named two of them: it counted the resting declarations and forgot that `accent` is one
  of the five.

  The light sidebar goes `#ffffff` → `#f8fafc`, the faint separation from the canvas that every
  dark theme already had and light never did. The nav link's resting ink dims in every theme —
  light `#334155` → `#475569`, dark `#e2e8f0` → `#b4c0d0` — which is the deliberate half: a
  sidebar's resting links are secondary to the page, and the active one should carry the weight.
  And the **hover wash** changes in four themes: every one but light, where the two values
  already agree.

  Verified as a transformation rather than accepted as a diff, and the light/dark asymmetry is
  what makes it checkable. Light repaints **205,159 px** on each of the three full-shell
  specimens and **54,353** on the collapsed rail — a narrower sidebar, less area, consistent
  with a *background* change. Dark repaints **666** and **164** — three hundred times smaller,
  consistent with only the link ink moving, which is exactly what the token values predict since
  dark's background, border and foreground are byte-identical to the neutrals they replaced.
  `app-shell-mobile` does not move at all: its sidebar renders only when the drawer is open.

  **One** pairing is newly declared — the hovered link — measured before being declared rather
  than after. The resting link and the brand were already in `token-pairs.json` as
  `sidebar-muted-text` and `sidebar-text`, declared when the family shipped and gated ever
  since against tokens nothing read; a first draft added byte-identical duplicates of both,
  which would have reported one defect twice and inflated the coverage count. All of them
  measure 7.24:1 light, 7.94 dark, 7.50 midnight, 7.60 twilight and 18.42 for `contrast`
  against its AAA floor. A further pairing was **withdrawn**: the
  sidebar's edge against the canvas fails a 3:1 non-text floor in four themes — 1.18:1 light,
  1.35 midnight, 1.50 twilight and 1.72 dark, with only `contrast` clearing it at 7.00 — and
  it should, because
  WCAG 1.4.11 covers UI components and graphical objects needed to understand content, and a
  decorative separator beside a surface that already differs in background is neither. Declaring
  it would have forced darkening a decorative line in five themes for no accessibility gain. The
  reason is recorded in `token-pairs.json` so it is not re-added.

- **`defaultDrawerOpen`, and four rules get their first picture.** Below the breakpoint the
  sidebar renders only while `drawerOpen` is true, which is internal state with no way in — so
  the drawer's `position: fixed`, its `100dvh`, its z-index and shadow, and the backdrop's
  `inset: 0` have shipped unpainted since they were written. `styles.test.ts` asserts them as
  text with "no baseline can hold it" beside them, and that was true: a per-specimen viewport is
  not enough, because `app-shell-mobile` already renders at 420×900 and shows the drawer
  **closed**. This is the same door `defaultCollapsed` opened for the icon rail, where four
  rules were likewise unpainted behind it.

  `overlay: true`, and not as a precaution: the drawer is `position: fixed` and the backdrop is
  `inset: 0`, so an element shot would clip to the card and record the page behind them.

- **Skip to content, which the shell owns because the shell owns the landmarks (ADR 0098 §7).** There was no
  skip link and `main` had no id. The same change also named the desktop `aside`, which looked
  like a third fix and was not: the `nav` immediately inside it already carries that exact
  string, so the landmark list gained a "Primary" complementary containing a "Primary"
  navigation. Reverted to mobile-only, where the `dialog` role demands a name. Naming the aside
  is a separate decision with a string to choose, not a side effect of adding a skip link.

  The half that decides whether it works is where focus lands. Following a fragment link sets
  the browser's sequential-navigation starting point but leaves `document.activeElement` on
  `<body>` unless the target is focusable — so a skip link over a plain `<main id>` scrolls the
  viewport, leaves focus in the chrome, and sends the next Tab straight back into the navigation
  it exists to skip. It looks correct in a screenshot and under a manual click. `main` carries
  `tabIndex={-1}`, and the keyboard lane asserts the landing rather than the reaching; removing
  it puts `activeElement` at `null` and fails.

  The target also must not paint the shared focus ring. `main` carries a `data-terp` marker and
  now a `tabIndex`, which together put it in scope of `[data-terp]:focus-visible` — so following
  the link outlined the entire content column, header to footer, plus a 3px halo. The ring says
  which *control* takes the next keystroke; a scroll target that took focus programmatically is
  not one.

  The visible rule sits in `terp.state`, which is load-bearing rather than filing: the resting
  half is the shared visually-hidden block in `terp.base`, and a selector list takes the
  specificity of the member that **matches** — here `[data-terp="appshell-skip-link"]` at
  (0,1,0), the same weight as the un-hiding rule. (A first draft cited the list's (0,3,0)
  member, which is the collapsed-rail selector and never matches a skip link; on that reading
  the two rules would have been a source-order coin flip rather than a layer decision.) Layer
  order settles it with nothing to reason about.

  `--z-index-skip-link` (45) sits above the sticky header and its backdrop so it is not painted
  under the chrome it overlaps, and below the drawer because nothing paints over an open modal.
  Stacking order does **not** keep it out of the drawer's focus trap and a first draft claimed
  it did — z-index has no bearing on tab order. The link is simply **not rendered** while the
  drawer is open: the drawer is `aria-modal` and the column below it is `inert`, so a link that
  sits outside both and points *at* the inert subtree is the one element contradicting each of
  them, and with the drawer open there is nothing to skip to anyway.

  The id is **per shell instance** (`useId`), not a module constant. A constant is wrong wherever
  two shells mount together — every one renders `<main id="terp-main">` and a link to it, so each
  link jumps to the first shell on the page. The workbench catalogue is exactly that page. It was
  also documented as an exported `MAIN_CONTENT_ID` and never re-exported from the entry point, so
  the one argument for sharing it had no consumer either.

- **Nav and route visibility is declarative data, and it gates the route as well as the link
  (ADR 0097 §5, amended in 4e).** `NavItem` and `ModuleRoute` take `permission`, a named grant
  from `CurrentUser.permissions`, **ANDed** with the `role` they already had.

  0097 specified `visible: (ctx) => boolean`. A function cannot live on the manifest — it is
  stack-agnostic, serialisable, and a generator emits it — so the predicate had to become data.
  The interesting part is what the data can honestly say. 0097's `NavContext` named module
  grants, per-module role ranks, superuser and internal-versus-external; `CurrentUser` carries
  **none** of the four. It carries `role_rank`, `role_name` and `permissions`, and the last is
  the general mechanism the decision never named. So the context is two fields built from what
  `/me` actually returns, rather than four built from a wish.

  The AND is not a design choice, it is a mirror: a server `Policy` carrying a `Permission`
  enforces the permission's role floor **and** the grant, which is the same reasoning the
  `Authorized` component's own `permission` prop already records. Reusing that shape means the
  navigation gains the gate the buttons already have instead of a second vocabulary for one idea.
  No combinator, and the decisive reason is on the server: `AuthzRef` is one ref per read and one
  per write, so an any-of on the client could express a gate no `Policy` can declare, and a
  client gate with no possible server counterpart can only drift from the endpoint it mirrors.

  **It is declared on `ModuleRoute` too, and that is the half worth insisting on.** A nav-only
  gate hides the link and leaves the route reachable by URL, which is not a weaker form of
  authorization but the appearance of one. `role` has never had that asymmetry — it is declared
  on both — and `permission` does not get to introduce it. The mutation that removed the route
  gate left the entire suite green, which is how the missing test was found.

  `visibleNav`'s context is a **required** argument, and the break is deliberate. Optional would
  have been source-compatible and silently wrong: an existing two-argument caller would fail
  closed on every item that gained a `permission` and quietly drop links from a sidebar with no
  error anywhere. Required turns it into a typecheck error at the one call site each app has.
  Listed here with the icon union as the release's breaking changes.

  Fails closed three ways, each with a test: signed out (rank is null before permissions are
  consulted), an unknown or misspelled name, and an app that mounts no grant capability — whose
  empty list must hide everything that names a permission rather than waving it through. Five
  mutations, five reds, including the two that started green.

- **The shell decides which nav item is current, and the router is told rather than asked
  (ADR 0097 §6, amended in 4e).** `AppShell` takes `activePath`, resolves the set once, and
  passes `active` on the link context it already had. `buildAppRouter` supplies the router's
  pathname and pins every nav `Link` to `activeOptions: { exact: true }` with the shell's verdict
  as `aria-current`.

  That pinning is the whole mechanism, and it is one line doing the work of a new attribute and a
  new rule. `aria-current` is not among the props `useLinkProps` destructures, so a value passed
  in survives into the anchor; the router's own active props are spread **last**, but only when
  it considers the link active. Under exact matching, "the router considers this active" implies
  the link's path equals the URL — the longest possible match, hence always the item the shell
  picked. **The router can agree or stay silent; it cannot name a second current item.** Prefix
  matching is what broke that, and it was the default: at `/settings/users` both `/settings` and
  `/settings/users` carried `aria-current="page"` and both painted.

  **No new attribute, no new rule, and no baseline moved** — all 244 byte-identical. An earlier
  draft stamped `data-active` on the `<li>` the shell owns and added a rule for it; that was
  wrong three ways, and worth recording because each one was invisible until it was written down.
  The retained `a[aria-current="page"]` rule still painted the *loser*, since the router marked
  every prefix-active link. The new selector weighed (0,1,2) against that rule's (0,2,1), so it
  would have **lost** on the winner too. And a child combinator contradicts the sheet's own
  documented decision beside the nav rule — *"the link element belongs to the caller's router …
  there is no element here to stamp"* — and breaks outright with react-core's own `Link`, which
  wraps its anchor in a span.

  `ModuleNav` adopts the same predicate and the same pinning, which closes the divergence its
  own rule's comment described and deferred to "the navigation model". Its tabs gain `exact` too,
  and the default is now the **prefix**, so a detail route under a tab keeps that tab lit instead
  of blanking the strip.

  One fix travels with it, for a regression the same commit introduces: reading the pathname
  makes `Shell` re-render on every navigation, where before it re-rendered only when the session
  changed. `Outlet` is memoised with no props so a plain re-render stops at that boundary, but a
  **context value** punches straight through a memo bailout — and this one is used *as a
  component*, so an unstable identity remounts every in-app link in the tree on each navigation.
  The published renderer is memoised, and a test asserts reference equality across a navigation
  rather than asserting that a render happened.

  Five mutations, five reds: the router left prefix-matching, the verdict not passed to the link,
  the shell inventing a path when not told one, first-match instead of the set verdict, and the
  memoisation removed.

  **A routed shell specimen is deliberately not added.** It would photograph the sheet's
  `aria-current` rule, which nine existing baselines already photograph, and the thing it alone
  could prove — that the shell picks the right item — is a DOM property four memory-router tests
  now assert directly and far more precisely than a picture can. It would also have cost a new
  `ready` field on the specimen record, because both lanes wait on an element that is visible on
  first paint while the router's first render is asynchronous, so the a11y lane's single
  `analyze()` could have returned a clean run over an empty box.

- **One predicate decides which nav item is current, and it is a property of the SET
  (ADR 0097 §6, amended in 4e).** `isNavItemActive` and `activeNavPath` ship as pure functions
  with no consumer yet — the shell and `ModuleNav` adopt them next — because the shape of the
  answer was worth settling on its own.

  The framework had two notions of "active" and they disagreed: `ModuleNav` compared
  `pathname === item.to` raw while the `Link` it rendered compared through the router, and the
  sheet's own comment beside the rule said so and deferred the fix to "the navigation model".
  What that comment did not know is that the interesting problem is **arity**, not comparison.
  "At most one item is current" is a property of the whole set, and a router computes
  `isActive` per link with no knowledge of siblings — so a nav listing `/settings` and
  `/settings/users` gets **two** links the router considers active at `/settings/users`, two
  `aria-current="page"` attributes and two painted tabs. A screen reader says "current page"
  twice and neither link is wrong on its own terms. This ships today, in every app: the
  packaged `/admin` item sits alongside the example app's `/admin/grants` and
  `/admin/webhooks`.

  Per-item `exact` is not the fix, which is worth stating because it was the first answer:
  turn it on to stop that and `/settings/appearance` — a real route that is not itself a nav
  item — lights nothing at all. **Longest segment-aligned match wins** handles both, and
  `NavItem.exact` is offered for the narrower job it is actually good at: a landing page that
  should own only itself.

  Two details that each removed a special case rather than adding one. Matching on **segments**
  rather than string prefixes means `/` claims nothing but itself, which retires the
  hand-written `exact: item.to === "/"` the router adapter carried — that flag was working
  around a prefix test the adapter did not have. And normalising both operands the way the
  router does (collapse repeated slashes, then drop a trailing one) means the root needs no
  rule of its own: `//foo` was the single shape a segment test would have let through, and an
  earlier draft special-cased the root and justified it with `/profile`, which the segment test
  already rejects. Six mutations, six reds, including one that stayed green first time and
  showed the justification was wrong.

  Search and hash are ignored on purpose: a nav tab's identity is its path, so filtering a list
  must not unhighlight the tab the user is standing on.

- **The brand seam: a box, a mark per appearance, a favicon — and no third slot
  (ADR 0098 §9).** Three things were missing from the brand and only two of them turned out to
  be slots.

  **A box.** The brand link handed whatever it was given straight into a flex row, so an app's
  asset sized itself and an oversized one was clipped by the sidebar's `overflow-x: hidden` with
  nothing to say so — in the 4rem rail, which is where a mark most needs to survive.
  `--shell-brand-size` is published as a fifth shell token and the mark renders inside it.
  Zero-diff: the default `TerpMark` is 28px and the token is `1.75rem`, so the box is exactly the
  size of the thing that used to be the flex item, and all 242 existing baselines are
  byte-identical.

  **A mark per appearance, because a brand is not a `currentColor` glyph.** Every bundled icon
  strokes in `currentColor` and themes for free; a company mark usually cannot, and a dark-ink
  one is invisible on three of the five shipped themes — so an app with a real logo could not
  use them. `logoDark` renders a second mark and the **stylesheet** picks. Not React, and that is
  load-bearing: the theme is `<html data-theme>`, which an app may set with no `ThemeProvider`
  mounted, and a React branch would fail by showing the wrong mark rather than by failing.

  Which themes count as dark is the part that would rot — a list in the framework stylesheet
  goes stale the first time a theme is added, silently and on the new theme only. `themes.json`
  already requires an `appearance` and the token build already emits `color-scheme` from it, so
  it now emits `--appearance-show-light` / `--appearance-show-dark` from the same field. A sixth
  theme cannot forget to answer.

  That pair is a **mechanism, not a design token**, and saying so cost two widened gates — the
  right price, because both were stating something true and now state it more precisely.
  Geometry stays theme-invariant *except* this pair, subtracted by name rather than by prefix;
  the manifest names every base-root token *except* this pair, because a theme editor offering
  `block` / `none` offers a way to break the switch rather than a way to theme anything. The
  list is hand-written rather than imported from the generator that emits it, or every future
  addition would approve itself. A **new** gate covers what a subtraction cannot: every theme
  must declare both halves and show exactly one, since a theme declaring only `show-light` would
  inherit the other and display both marks. Four mutations, four reds.

  **No third slot**, and the refusal is the useful part. A separate collapsed mark was on the
  list until the rail was looked at: the rail already separates the two halves of a brand,
  because `logo` is the mark and `title` is the wordmark, and collapsing hides the title. An app
  whose logo is a wide lockup should split it that way rather than supply a third asset — and
  the only thing missing for that to work was the box.

  **The tab is the other half of the seam.** The template's `index.html` declared no icon, which
  in a single-page app is worse than a 404: the browser's default request for `/favicon.ico` is
  answered with `index.html`, so it gets HTML where it asked for an image and falls back to a
  generic mark with nothing logged anywhere. The template ships `public/favicon.svg` and links
  it, and the file carries both appearances in its own `prefers-color-scheme` block — a favicon
  is a separate document that never sees the page's tokens, so `var(--color-brand-primary)`
  there would resolve to nothing and paint an empty square. Gated in both directions, and the
  `main.tsx` comment now names both places a mark lives instead of one.

- **The shell can put its navigation in the header, and moving it moves its surface with it
  (ADR 0098 §8).** `AppShell` has had exactly one shape — a full-height sidebar collapsing to an
  icon rail — which is right for the app it was built against and wrong for the one the template
  already offers to generate. The `portal` preset is "a personal landing for customers, staff or
  suppliers"; it gets 15rem of permanent chrome for three destinations, and an app cannot opt
  out, because it may write neither `style` nor `className` and the shell took no say in the
  matter. `navPlacement="header"` renders the same brand, the same nav and the same user menu in
  the header, and no sidebar at all.

  **Desktop-only, and the attribute says so.** Below the breakpoint both placements are the
  drawer — a horizontal row of links does not fit 420px, and the drawer exists already, focus
  trap and all. The shell derives the attribute from the viewport rather than stamping it from
  the prop, the way it already derives `data-collapsed`, which is what frees every rule keyed on
  it from a `[data-variant="desktop"]` guard: the attribute is absent whenever it would not be
  true.

  **The header becomes the sidebar surface**, which is one declaration where six overrides would
  have gone. The brand, its title, the resting link, the hover wash and the active link all read
  `--color-sidebar-*` already, so moving the *surface* carries the family with it. It is also the
  only reading that survives theming: an app painting its sidebar navy gets a navy header with
  the same legible ink, where per-property overrides would have handed it navy ink on a white
  header. The check that the mechanism is right rather than merely short is that **the contrast
  gate needs nothing new** — the declared sidebar pairings are still exactly the pairings in
  play. In the shipped themes it moves almost nothing: `--color-sidebar-bg` equals
  `--color-neutral-0` in four of the five.

  **No toggle, and the user menu moves with the nav.** The toggle carries `aria-expanded`, so
  rendering it with no sidebar would announce a state about an element that does not exist; the
  brand takes its slot. The user menu goes to the end of the header group — losing it is the
  failure a placement prop invites, since it is where an app puts sign-out.

  **`defaultCollapsed` is `never` under `"header"`,** because a legal combination that silently
  does nothing is the shape this phase keeps refusing. The same fact has a second half that a
  type cannot cover: the rail choice is *persisted*, so a user who had collapsed the sidebar
  before the app moved its nav would get icon-only links in a header with room for labels, and
  the attribute that normally reveals the rail state lands nowhere. `railCollapsed` forces false,
  with a test that fails on the leak — one of five mutations run against the five new
  assertions, all five red.

  Two baselines added, none changed: every existing shell specimen is byte-identical, because
  the attribute is absent unless an app asks. The third of the three new rules —
  `overflow: visible` on the header-placed nav — no baseline can hold, and it is a fix rather
  than a reset: the sidebar's nav is a vertical scroll container, and a computed `overflow-y`
  other than `visible` forces `overflow-x` to `auto` as well, so in a header, where the box is
  exactly one link tall, that scroller can never scroll and its only effect is clipping a focused
  link's outline and ring on both edges. The computed lane asserts the **pair** — `visible` in
  the header, `auto` in the sidebar — because a rule that set `visible` everywhere would satisfy
  half of it while quietly taking the sidebar's scrolling away.

- **`renderTerpApp` passes `headerActions` through.** The slot has existed on `AppShell` all
  along; reaching it meant abandoning the one-call bootstrap for `TerpProvider` +
  `buildAppRouter`. A slot that exists and is unreachable from the entry point every app uses.

- **Three archetypes, and the fourth is declined (ADR 0098).** `FormPage`,
  `SettingsPage` and `SplitPage` + `SplitPane`, each in both halves of the layout-contract table,
  each with a specimen and both platform baselines.

  **`Page` gains `measure`,** and `FormPage` / `SettingsPage` default it on. `"narrow"` caps the
  whole frame — header included — at 32rem, which is the opposite of the shell's content measure
  one rule above it, and deliberately: a wide page with a narrow column wants its title spanning
  the track, because the band is what tells you the page is wider than its text. A form does not.
  A Save button a screen-width from the field it saves is worse than one sitting over it.

  32rem is not a new number. It is exactly what `admin-form` declares on both packaged create
  screens and what `ProfileView`'s card carries — and 4b already named that card as *a page
  measure wearing a card's clothes*. So this is the mechanism three surfaces were each
  hand-rolling; folding them into it is the follow-up rather than part of shipping it.

  **`SplitPage` is built on `HubPage`, not on `DetailPage`,** and that is the decision worth
  knowing. The obvious shape for two panes is one body slot holding two children — but the
  runtime check takes a single slot owner and reads `article.children`, so two panes would be two
  indistinguishable entries in one slot. Teaching the contract two slots per archetype was the
  invasive option. Instead the panes are the governed thing: the archetype owns the row element
  and admits `SplitPane` in it and nothing else, exactly as `HubPage` owns its grid and admits
  `HubCard`. `verifySlotChildren`, the mirrored table's shape and the message builder are all
  untouched. It therefore provides no `LayoutSlotContext` — for `HubPage`'s reason: the row
  carries a marker no allow table names, so a slot context above it would refuse every split page
  on its own body.

  The slots refuse three things on purpose, and each refusal is the useful half. A **bare `Field`
  at the top of a form body**, because a run of fields cannot be submitted — Enter does nothing
  without a `<form>`, and the house spelling of one is `Stack as="form"`; admitting `Field` would
  sanction the screen that looks finished and cannot be used by keyboard. A **collection in a
  settings body**, because a settings screen whose body is a table is an overview with the wrong
  chrome. And **anything but a `SplitPane`** inside a split.

  **`DashboardPage` is declined,** the phase's sixth refused duplicate. `HubPage`'s own docstring
  already calls a card carrying a `stat` a lightweight dashboard, and its grid is
  `repeat(auto-fit, minmax(min(16rem, 100%), 1fr))` with `grid-auto-rows: 1fr` — a uniform
  equal-height tile grid, which is what a dashboard of tiles is. What a real dashboard needs
  beyond that is *spanning* tiles, and `Grid` refused `span` in 4b. So a `DashboardPage` today
  would be `HubPage` with non-navigable tiles: two names for one grid, which is the
  `LoadingButton` mistake. It earns its place the day spans do.

  The split's keyboard contract is asserted as **two** claims, because the obvious one cannot
  fail for the reason it names. Asserting that Tab visits the list before the detail is a fact
  about DOM order, and CSS cannot change it — so `row-reverse`, `direction: rtl` or a
  `grid-column` putting the detail first would each leave it green while the screen read
  backwards, which is exactly the WCAG 1.3.2 / 2.4.3 failure. The second claim is geometric: the
  list pane must paint left of the detail in two columns and above it when stacked. Verified by
  mutation with an `order: -1` on the detail pane — a CSS-only change the DOM assertion passes
  and the pair does not.

  Two things about that lane were wrong before they were right, both caught by its own guards. A
  round eight tab steps wrapped past the end of the document and began a second pass; bounding it
  to the panes' own focusable count then under-reached, because a breadcrumb link and a page
  action sit ahead of them. It walks one full document cycle and filters. And the first version of
  the split specimens had **nothing focusable in either pane** — plain spans in the list, a bare
  card beside it — so the sequence under test was empty and the assertion vacuous. A master-detail
  list whose rows cannot be activated is also not one.

  117 specimens now, 234 baselines per platform, 585 axe runs.

- **The shell's geometry is four published tokens, and the content measure exists at last
  (ADR 0097 §1, §2).** The two sidebar widths and the header's floor were literals in the
  sheet, and there was **no content max-width and no way to add one** — so a wide table
  stretched edge to edge on a large monitor with no measure control anywhere in the framework.

  `--shell-sidebar-width-expanded`, `--shell-sidebar-width-collapsed`, `--shell-header-height`
  and `--shell-content-max-width`, in one `shell` family so the manifest carries them as one
  category and an app tunes them together from its own unlayered `theme.css` with **no prop at
  all**. Tokens rather than props is the decision and it is not stylistic: four CSS lengths as
  props are four inline styles on the shell root, which is 0094 §3's permanent-inline kind — so
  the ledger would have grown by four for something that is not a measured value but a theming
  knob. As tokens the guard refuses one the contract has not published, and the Studio gains
  four manifest controls for free. Wiring the three existing literals was **provably** inert:
  the token values *are* the literals, and all 224 baselines stayed byte-identical on both
  platforms.

  The measure ships behind `contentWidth` on the shell (also on `buildAppRouter` and
  `renderTerpApp`), default `"full"`, which stamps nothing — the density prop's shape, for the
  density prop's reason: full width is what the sheet already does, so an attribute for it
  would match no rule. With it absent, not one declaration applies.

  **The measure and the subheader band are one declaration, not two features.** A full-width
  band only reads as a band once the column beside it is narrower, and `[data-terp="page"]` is
  *already* a single-column grid — so the band is the page's existing `<header>` keeping the
  track while its siblings take the measure. No new element, no new marker, no portal. Both
  alternatives were rejected on facts rather than taste: a body wrapper (`display: contents`
  included) becomes the sole entry in `article.children` and fails every governed page closed,
  because that slot check is a DOM traversal; and `createPortal` needs a container that exists
  when the child renders, so the shell could only publish one through state — first commit
  local, second commit in the band, a one-frame jump on every navigation.

  One thing stated rather than left to be discovered: "full width" is the full width of the
  article's own track. `appshell-main`'s padding sits outside it, so this is a measure within
  the content column, not a bleed to the window edge — which would need a negative margin and
  therefore an inline site.

  And the specimen needed 1920, which was arithmetic rather than preference and was measured
  rather than predicted. The rule fires only once the article's track exceeds the 80rem
  measure, and the track is far narrower than the window: 1280 gives article 898 / body 898,
  1600 gives 1218 / 1218, and only 1920 gives 1538 / 1280. **Both** the pinned viewport and the
  obvious wider one would have recorded a green baseline over a declaration that never fired. A
  predicted figure had said 1632/352px by subtracting only the sidebar and the main padding;
  the specimen's own box and the scrollbar gutter come off too. Moving the measure one step
  (80rem → 72rem) now repaints 42,296 pixels on exactly those two baselines and fails the
  computed lane.

  `tokens.guard.test.ts` tracks the `--shell-` family from the day it shipped, as an empty
  list: a fifth shell token with no reader lands there and has to justify itself. That is the
  offence `--color-fg-on-brand` was deleted for, and it went unnoticed for a release because
  only three families were tracked at all.

- **The two governed archetypes and the packaged admin screens get their first pictures, and
  one of them found a defect on its first run (ADR 0079, ADR 0097).** `OverviewPage` and
  `DetailPage` had **zero** pixel coverage, and the three admin markers — `admin-form`,
  `admin-section-title`, `admin-payload` — had no baseline on either platform and were never
  rendered by the axe lane. That is how five base styles survived the whole 0094 migration
  inside views both ratchets read as clean; the sheet's own comment on that block says so.
  Six specimens close it across this section: 113 specimens, 226 baselines per platform and 565
  axe runs.

  `Page` itself was never the gap — `page-header`, `page-loading` and `page-error` picture it
  directly. What had no picture is either archetype that *wraps* it, and with it the body shape
  the contract actually admits: `overview-page` renders a lead `Text`, a `Divider` and a
  `DataView`, which is the widening 4b shipped and which no specimen had ever rendered inside a
  governed body. Three body children also put two of the page grid's gaps in frame, where
  `page-header`'s single child only ever exercised the header-to-body one.

  Two of the three admin specimens are a different *kind* of specimen from the third.
  `admin-user-create` mounts the **real** packaged screen, in a memory router carrying the real
  `/admin/...` paths — it renders nothing that waits on a response, because the form only POSTs
  on submit. `GroupDetail` and `AuditLogAdmin` load on mount, and those two reproduce the
  surface the sheet styles instead.

  The reason recorded for that at first was wrong and is worth correcting rather than quietly
  restating: it claimed a mock server would breach the registry's no-live-data rule. The
  workbench **already has one** — `workbench-mock-auth` in its vite config answers the auth
  boot with a fixed user, and its own comment calls that the determinism rule applied to the
  session. So extending it with audit and group fixtures is the better long-term answer, not a
  forbidden one. What is actually in the way is the **axe lane**: it reads the tree once, with
  no stability retry and no wait for data, so a run that scoped the loading frame would pass on
  an empty `DataView` and report nothing — worse than no coverage, because it looks like
  coverage. Closing it means teaching that lane to wait for a row, which is a harness change.

  And the one claim a reproduced surface cannot make — that the *real* component keeps the
  payload's scroll container reachable — is asserted in `admin.test.tsx` instead, against the
  packaged screen with a real row expanded. The audit fixture serves one row now for exactly
  that; the note explaining why it served none is replaced by the test.

  And `admin-payload` had to be built twice, which is the reusable part. The first version
  rendered the payload inside a real expanded `DataViewTable` row and **gated nothing**:
  measured, the `<pre>` came out 1594px with `scrollWidth === clientWidth`, so it never
  scrolled — it grew, and pushed the table from 1232 to 1626. A `<td>` under `table-layout:
  auto` is shrink-to-fit, so nothing constrains the box, and `overflow-x: auto` on a box that is
  never narrower than its content is inert. The picture looked like coverage either way.
  Constrained to 34rem, the same content gives 544 against a 1594 scroll width, and deleting the
  never narrower than its content is inert. The picture looked like coverage either way.
  Constrained to 34rem, the same content gives 544 against a 1594 scroll width, and deleting the
  declaration now repaints both baselines by ~91,500 pixels *and* fails the computed lane.

  "Inert in production" would be too strong, and an earlier draft of this entry said it.
  `DataView` renders **cards** below the 768px breakpoint, and the expanded panel then lands in
  a plain block div where the payload fills its container and scrolls exactly as the specimen
  does. So the declaration is live on a phone and does nothing in a desktop table cell — which
  is also what makes the `tabIndex` below a live fix rather than a precaution. The desktop half
  waits on the DataView's expanded-cell width model, with the column-sizing work.

- **An exported page archetype with no slot-table entry was a green build (ADR 0079).**
  `verifySlotChildren` returns null for a slot the table does not name, and the lint rule
  early-returns the same way — so an archetype exported *without* an entry is silently
  ungoverned by **both** halves of the control: no error, no warning, and a governed app renders
  it with the body slot wide open. Nothing asserted the two lists agreed, which made "forgot the
  table entry" indistinguishable from "deliberately unconstrained".

  Three assertions, derived from the entry point's own exports rather than restating a list —
  a list is the thing that was missing. A new archetype joins the check by existing, and has to
  take a slot or name its reason; a slot naming an archetype nobody exports fails the other
  direction. The plain `Page` is the one excused entry, for the contract's own reason: it is the
  bespoke pressure valve. The vacuity guard earned itself immediately, catching that
  `/^[A-Z]\w*Page$/` cannot match `"Page"` — after the leading capital there is no `Page` left
  to match, so the derived list was silently one short.

- **`Select` takes typed options, so a closed enum stops needing a local wrapper.** It accepted
  raw `<option>` children and nothing else, so every enum meant one hand-written element per
  member *plus* `setStatus(event.target.value as Status)` on the way out — and the cast is
  exactly where a wrong value gets in. It now also takes `options: SelectOption<T>[]` with a
  typed `onValueChange`, inferring `T` from the list, plus a `placeholder` that renders the
  disabled empty-valued leading row every app was writing by hand.

  `SelectOption<T>` carries the type parameter `ComboboxOption` does not; widening `Combobox` to
  match is additive and can follow the day something asks. The two forms are a **union**, not
  two optional props: rendering `options` while silently ignoring `children` would be a prop
  that works in one branch and does nothing in the other, which is the defect shape found twice
  in one release — so the combination does not typecheck at all. Verified by mutation in the
  example app, where a `"dong"` typo now reports *Type '"dong"' is not assignable to type
  'TaskStatus'. Did you mean '"doing"'?* instead of shipping an option nobody can select.

  Both readers were converted in the same commit and the packaged form's baseline is
  byte-identical, but only one of them exhibits the typed half: `UserCreate`'s rank ladder is
  `String(rank)`, so `T` degrades to `string` there and no cast was removed, because that file
  never had one. The cast the feature exists to remove is the app-side
  `setStatus(event.target.value as Status)`, and the example app is where it goes.

  Three things about the type were each found by breaking the alternative, and none of them is
  cosmetic. `onValueChange` sits **outside** the union: inside it the prop has two signatures,
  TypeScript cannot contextually type a parameter across a union of signatures, and
  `onValueChange={(value) => …}` came back as an implicit `any` — invisible to anyone passing a
  function by reference, which is how it survived the first attempt. Its parameter is
  `NoInfer`, because otherwise the *callback* becomes the inference site on the raw-children
  branch: `<Select onValueChange={setStatus}><option value="dong"/></Select>` took `T` from the
  callback and never compared the children to it, allowing precisely the typo the prop is for.
  And `value` is `NoInfer` too, or a wrong value widens the parameter it is checked against.

  Two shapes the first version broke and this one keeps, both unused in the repo and therefore
  caught by probing the type rather than by the suite: a `multiple` select with a
  `readonly string[]` value, and a numeric `value`. Narrowing them bought nothing, since `T`
  can only come from an options list. A `<Select>` with neither options nor children compiles
  too — `children` is optional, not required.

- **A fourth workbench lane, for values the other three cannot see:
  `visual/computed.spec.ts` (ADR 0097).** The screenshot lane runs with
  `animations: "disabled"` — deliberately, so the spinner keyframes do not make every run
  differ — and the cost of that was never written down: **every duration and easing in the
  sheet is invisible to it.** A transition at 150ms, at 400ms, or gone entirely produces
  byte-identical baselines, and axe reads a static tree, so neither lane says anything about
  a computed value.

  That gap has a sharp edge, which is what made the lane necessary rather than nice. A
  `var()` inside a shorthand that fails to substitute makes the whole declaration invalid at
  computed-value time and falls back to the property's initial value — `transition: all 0s
  ease 0s`. Every element still paints identically at rest, every baseline still passes, axe
  still finds nothing, and every transition in the package is silently dead. A structural
  test proves the sheet *names* a token; only reading the resolved value separates the two.

  Three tests, and it also gates two claims the sheet had only made in a comment: that
  reduced motion reaches a marked element, a nav link **and** a breadcrumb link — the last
  two bare `<a>`s the block reaches only through selectors of their own, one of which it had
  silently failed to reach before — and that the scrollbar gutter is really reserved. Scoped
  like the keyboard lane: cases where the resolved value IS the contract, and nothing else.
  It runs as its own CI step, never in one pool with the others.

- **A specimen can declare a viewport of its own, which retires two text-only gates on the
  shell (ADR 0097).** The workbench pins 1280x900 so a baseline cannot depend on a window
  size. The cost, which `styles.test.ts` had been stating in as many words: anything that only
  applies at a width the pin is not was out of reach of both lanes, so the shell's mobile
  geometry and the sidebar's `flex-shrink` were asserted as text because "no baseline can hold
  it" was true.

  Two specimens hold them now, and both were confirmed to paint their subject rather than
  assumed to. `app-shell-mobile` (420x900) is the first picture of the mobile variant anywhere;
  moving `appshell-main`'s tightened padding one step to the desktop value repaints 1,309 pixels
  there and nothing else. `app-shell-narrow` (820x900) is the band just above the breakpoint
  where `flex-shrink: 0` is the only thing holding the rail at 15rem; removing it repaints
  124,797 pixels there and leaves the other three shell specimens untouched.

  The second carries the lesson: a narrower window was **not enough**. A flex row under no
  pressure never asks an item whether it may shrink, so the specimen renders a wide `DataView`
  rather than a paragraph — with the paragraph it would have been a green baseline over an
  unexercised declaration. Adding both left all 164 existing baselines byte-identical on both
  platforms, so the per-specimen promise survives a per-specimen viewport.

  Still text-only, and a viewport cannot fix it: the drawer's own geometry and its backdrop
  render only while `drawerOpen` is true, which is internal state with no way in — the wall
  `defaultCollapsed` was added to get past for the icon rail, where four rules had shipped
  unpainted behind it.

- **`Button` gains `size`, `loading` and `fullWidth`, and the framework's own sign-in screen
  stops working around their absence (ADR 0097).** It had `variant` and `icon` and nothing
  else, and the gaps were paid for in ways that show what a missing prop costs. Full width was
  reachable only as `style={{ width: "100%" }}`, which app modules may not write (ADR 0059) —
  a shape the framework could produce and its consumers could not ask for, and one `LoginView`
  had to reach through a rule on its button *group* instead. A busy submit was hand-rolled out
  of `disabled` plus a swapped label, with no spinner and no `aria-busy`.

  All three are attributes with a rule each, so all three are themeable and none adds an
  inline style — the ledger stays at nine sites. Two decisions inside that are worth knowing.
  `data-size` is stamped only for `sm` and `lg`, because the standard control's geometry IS
  the base rule, exactly as "comfortable" is the token sheet's `:root` value and the attribute
  for it matches no rule. And the two sizes are a `calc()` off `--density-control-min-height`
  rather than heights of their own, which is what makes size and density compose without
  either knowing about the other: measured, a small button in a compact subtree comes out 4px
  shorter, the token's own step.

  `loading` sets `disabled` too, so a second click cannot start the same request twice, and it
  wins over an explicit `disabled={false}`. Its cursor is the one non-obvious part: a loading
  button is also `:disabled`, and that rule lives in `terp.state`, so a `data-loading` rule in
  `terp.base` loses on layer order and the cursor silently stays `not-allowed` — telling a user
  "you may not" where the truth is "not yet". Verified in a browser, because no lane had ever
  held a cursor at all: Playwright paints no pointer into a screenshot.

  `LoginView` now passes the props on all four of its buttons and the group rule retires.
  Zero-diff, and checked rather than assumed: all 168 existing baselines byte-identical on
  both platforms.

- **The layout vocabulary: `Grid`, responsive `Stack` props, `padding`, `Divider`, a plain
  `Card`, the prose primitives, and `DetailList` as a real grid (ADR 0097).** The last of the
  diagnosis's three structural blockers, and the only one that was a *capability* ceiling rather
  than a quality one. App modules may not write `style` or `className`, so anything not
  expressible as nested `Stack`s was not awkward to build — it was **unbuildable**. A
  fifteen-field form shipped as one long vertical run because two columns could not be
  expressed, in an app whose escape-hatch budgets were both `{}` across three thousand lines.
  The guard rails held perfectly; the ceiling was the framework's.

  **`Grid`** takes a fixed 1–4 columns or `"auto"` (the default), and `auto` is the responsive
  answer with no breakpoint at all: a track floor reflows the grid to whatever its *container*
  can hold, which is what a caller usually means and more nearly right than a viewport query.
  `minColumn` is a four-step scale rather than a length, for the reason `gap` is a token index —
  so there are no arbitrary widths. No `span`, and therefore no twelve-column option: a span
  system needs a child component to carry it, and `columns={12}` without one is twelve narrow
  cells rather than a layout system.

  **`Stack`** gains `padding` — the dimension whose absence meant a padded region was reachable
  only through a `Card`, which brought a border and background whether or not they were wanted —
  and `{ narrow, wide }` pairs for `direction` and `gap`. **One cutover, not a scale:** the pair
  changes over exactly where the shell becomes a drawer and the DataView becomes cards, so a
  toolbar reflows when the chrome around it does.

  **The prose primitives** — `Heading`, `Text`, `Code`, `Link` — close a narrower and worse gap
  than "no typography". A module could always render a `<p>`; what it could not do was give it
  any treatment, because a bare element carries no marker for a rule to reach. Bare prose in a
  module is text the app can never theme, and the framework's own generated home page shipped
  exactly that. `Heading` separates `level` from `size`, so a visually small `h2` needs no wrong
  element, and offers no level 1 at all: `Page` renders the single `h1` of every routed view.

  **`Divider`** is an `<hr>`, so the separation reaches the accessibility tree rather than only
  the pixels — and it is `Separator` under its other name, shipped once. **`Card
  variant="plain"`** keeps the heading and drops the box, for a titled region inside something
  that is already a surface; boxed, a section whose body is a `DataView` gets a border inside a
  border and the table loses its full width.

  **`DetailList`** becomes a real grid: `layout="aligned"` puts every label in a shared column,
  `"stacked"` puts it above its value, and `columns` takes two pairs per row. `inline` stays the
  default, because every governed detail screen already renders one.

  **Two components were deliberately not shipped, and that is the more useful half.** `Section`
  and `Surface` were both on the list and both turn out to be `Card` with declarations removed —
  `Card` already renders a `<section>` with an `<h3>`, a description, an actions slot and
  children stacked on the token scale. A `Section` would have meant six more markers describing
  the same DOM; a `Surface` is a `Card` with no title, which `Card` already is. What the list
  was pointing at was the chrome, not a component, so it is a variant: three declarations, no
  new markers, and usable in governed bodies immediately because the contract already admits
  `Card`.

  Every new prop is a closed set and becomes a `data-*` attribute with a rule each, so the
  inline-style ledger stays at **nine sites** and every one of these is themeable from an app's
  `theme.css`. Nothing an existing app renders changes: every default stamps no attribute, and
  all 190 baselines were byte-identical on both platforms through the whole phase.

- **The layout contract widens, on both halves, and the asymmetry is the decision (ADR 0079,
  ADR 0097).** Shipping `Grid` without this would have shipped a component no governed page
  could use — and only a copier-generated project has the contract switched on, so the example
  app could not have detected it. `Grid` is admitted to **detail** bodies and not overview ones:
  an overview body is a data collection, and a grid of summary cards is a hub, which has its own
  archetype. `Divider` and `Text` join both. `Heading` joins neither, deliberately — a heading
  in a governed body must **own** its section, and `Card` is how a section is owned; a bare
  heading with siblings after it is a grouping the check cannot see. Both halves of the table
  stay byte-equal, and the asymmetry is pinned by tests rather than left to the data.

- **The navigation gains groups, and the app declares them (ADR 0097 §5, amended in 4e).**
  `NavGroup` (`{ id, label, order }`) lands on the stack-agnostic manifest, `NavItem` gains
  `group` and `order`, and `groupNav` ships as a pure function with no consumer yet — the shell
  adopts it next. Landing the model on its own because every interesting decision here is about
  what happens when a declaration is *missing*, and those were worth settling before anything
  rendered them.

  A group spans modules — a "Sales" group holds items contributed by several of them — so no
  module can own its label or its position. That is why it is the one part of the navigation
  model that is **not** on a module manifest, and it is the defect ADR 0097 names in its own
  Context: sidebar order is "an accident of `import.meta.glob` key order".

  **Additive by construction rather than by intention.** An app that declares no groups gets one
  section holding exactly the items it passed, in the order it passed them — `groups` defaults to
  empty, every item falls into the default bucket, and a stable sort over keys that are all 0 is
  the identity function. That is the code path, not a promise about it.

  Four rules, each a decision about an absence:

  **An item naming an undeclared group falls open into the ungrouped bucket.** The app declares
  groups; a module declares items and ships on its own schedule, so an id with no declaration yet
  is the ordinary state of a module the app has not finished adopting. The two ways to be wrong
  are not symmetric: an ungrouped link is in the wrong place and works, a dropped link is a
  screen the user cannot reach with nothing saying why. Nothing warns about it either — this is
  a state the design calls normal, and a diagnostic for a normal state teaches people to ignore
  diagnostics.

  **A group left empty renders nothing at all.** Reachable on a first render rather than in
  theory: the packaged `/admin` entry declares `role: "admin"`, so a group holding it is empty
  for everyone else once `visibleNav` has run. A label over a void names a place the user is
  being refused and cannot see.

  **The ungrouped bucket is emitted LAST**, and this is the rule that changed under review. It
  was specified first, and the case that overturned it is the case every app has. The packaged
  admin area is appended after an app's own manifests, so its nav entry renders last today — and
  no app authors that entry, so no app can give it a `group`. Emitting the bucket first would
  hoist it to the top of the sidebar the moment an app declared its first group, with no way to
  put it back. Emitting last leaves it exactly where it is. The trade is real and stated: an app
  that groups a *minority* of its items sees the ungrouped majority sink below them — which is
  app-authored, visible on first render, and fixed in one line with
  `{ id: "main", label: null, order: -1 }`, since a `null` label renders no heading and the group
  becomes pure positioning. The admin case has no such fix, which is what made it decisive.

  **Absent `order` is 0, everywhere, and the sort is stable.** Not `Infinity` — a single numbered
  item would then leap above an entire unnumbered list, breaking the additivity above. Absent-is-0
  is CSS `order` semantics exactly, which is the vocabulary a token-styled framework already
  speaks.

  A duplicate group id is not an error in `groupNav`: the first declaration wins and the function
  stays total, so a render can never throw. `buildAppRouter` refuses it at composition time
  instead, where an authoring error can be reported once rather than on every frame.

  Nine mutations, nine reds, each killing its own gate. Two of them exist because the first draft
  of the gate could not fail: "sorts stably" is unfalsifiable by *deleting* the sort, since
  `Array.prototype.sort` is stable by specification and a tied array comes out in declaration
  order either way — the comparator that does reorder ties is
  `((a.order ?? 0) - (b.order ?? 0)) || -1`, measured here to reverse a tied array at every
  length from two upward. And "sorts on order" only separates `?? 0` from `?? Infinity` if the
  fixture carries a **positive** order beside an absent one.

  No DOM and no CSS in this commit, so no baseline can move and the visual lanes are not
  implicated.

- **The shell renders navigation groups, and the label is not a heading (ADR 0097 §5, amended in
  4e).** `AppShell` takes `navGroups`, threaded through `buildAppRouter` and `renderTerpApp`. Each
  section is a `<div data-terp="appshell-nav-group">` holding an optional label and the list it
  names; an app that declares no groups gets one wrapper around the list it already had, and
  every one of the 121 existing baselines was byte-identical afterwards on both placements — which
  is the claim "this adds no pixels" reduced to evidence.

  **No heading element, and no lane in this repo could have argued the other way.**
  `typography.tsx` refuses `Heading level={1}` to keep the document outline for the routed view's
  title, and the sidebar renders before `<main>` — so a heading per group would sit above every
  page's `h1`, on every page in the product. axe cannot see it: `heading-order` is a best-practice
  rule, outside the tags the accessibility lane runs, and `h2` then `h1` is a *decrease*, which
  the rule passes anyway. A `<span>` with `aria-labelledby` on the `<ul>` says the same thing to a
  screen reader and nothing to the outline. The id comes from `useId`, because the workbench
  renders three shells on one page and a shared id would make the second shell's label resolve
  into the first — a wrong accessible name rather than a missing one, which nothing reports.

  **The group separator is the sheet's first `+` combinator, and scoping it is load-bearing.**
  The separation between groups is `margin-block-start` on an adjacent sibling: a block-axis
  margin between stacked blocks in the sidebar, and a **cross-axis** margin on a flex item in the
  header row, where it would push every group after the first down and grow the sticky header with
  it. It is therefore scoped to the sidebar marker — which the mobile drawer also carries,
  correctly, since below the breakpoint a header-placement app has only the drawer. The collapsed
  rail replaces it with a divider, because the label is visually hidden there and a divider is
  what is left of a label once the text is gone.

  That defect was found by review rather than by a lane, and **no screenshot could have caught
  it**: the header-groups specimen is new, and Playwright *writes* a missing baseline before
  failing, so its first recording would have captured the bug and called it the truth. It is
  gated by a computed-value assertion — the second group's resolved `margin-block-start` is `0px`
  in the header and `16px` in the sidebar, and each group's first link shares a `top` — which is
  red before the scoping and green after.

  **The group label is `--font-letter-spacing-wide`'s first reader.** The token ledger had it
  listed as unread with the comment "for the uppercase-label treatment nothing in the package
  uses"; this is that treatment, so it takes 0.08em from the published scale instead of adding a
  third bare literal to a sheet whose literals are pinned as an exact multiset. The unread list is
  now empty. That is the ledger working as designed: it named the reader before the reader
  existed, so the new rule had one obvious right answer.

  **Baselines are linux-only for the four new specimens, and that is now data rather than
  folklore.** Chrome and chrome-headless-shell are blocked by group policy on the machine these
  were authored on, leaving the container CI compares in as the only recorder. Left unrecorded,
  that is not a gap but a trap: a missing baseline is written and then fails, `__screenshots__`
  is in no ignore file, and the README says `git add -A` — so a Windows developer produces a full
  set of unverified baselines that look exactly like real ones in review. The set is named in
  `LINUX_ONLY`, skipped off linux, and held to the actual directory contents by a test, so a name
  removed without recording its `win32` halves turns the suite red instead of silently writing
  them. The pre-existing 242-against-238 gap is named for the first time by the same test.

  One real change beyond the additive path: a nav with **no visible items** now renders no
  wrapper and no list, where it used to render an empty `<ul>`. That is the same
  section-with-no-items rule reaching its degenerate case rather than a second decision. It moves
  nothing — an empty grid list has no height — and it takes an empty `list` role back out of the
  accessibility tree. Reachable whenever `visibleNav` gates every item away.

  Thirteen mutations, thirteen reds. One of them was invalid on the first attempt and looked like
  a pass — swapping the label's `<span>` for an `<h2>` without its closing tag fails to compile,
  so the run went red with *zero* failing tests and proved nothing about the gate. Rewritten and
  re-run, it kills exactly the assertion it should. Four lanes: 253 screenshots, 626 axe runs,
  7 keyboard, 10 computed.

- **Icon names are checked, and the tool built to catch silent no-ops contained one
  (ADR 0097 §5, amended in 4e).** `@terpjs/contract` publishes `ICON_NAMES` as data with
  `IconName` derived from it, so `NavItem.icon` and `Icon`'s `name` are checked names: a typo is
  a typecheck error where it used to be a picture of nothing.

  **The evidence came from the workbench itself.** Its icon gallery rendered
  `<Icon name="close" />`. There is no `close` glyph — it is `x` — so the specimen showed nine
  glyphs and one empty cell with a caption underneath, and its baseline recorded the blank and
  passed for several releases. Nothing could have caught it: a missing glyph and a glyph that is
  not there are the same picture, axe has nothing to say about an element that renders no
  content, and the name was a plain `string`. Reintroducing the typo is now a build failure.

  So the type lands on `Icon` and **not** on `NavIcon`, and the difference is the failure mode
  rather than the audience. `NavIcon` falls back to the label's initial in a tile — visible,
  designed, and gated by a specimen of its own — so an unknown name there produces something, and
  its `name` stays `string`. `Icon` rendered nothing, and silence is the thing the type exists to
  make impossible. The same reasoning types the two internal lookup tables that feed `Icon`
  (the theme picker's and the toast's), which are exactly where a typo would have gone unseen.

  **Held by `satisfies`, not by a parity test.** `satisfies Record<IconName, ReactNode>` on the
  glyph table is exhaustive in both directions at compile time — a glyph whose name is not
  declared is an excess-property error, a declared name with no glyph is a missing-property
  error — which is strictly stronger than the test ADR 0097 §5 asked for, since a test can only
  run after a build that already succeeded. The exported `ICON_GLYPHS` stays a string-keyed
  record so `NavIcon` can keep indexing it with a `string`.

  **`as const` is guarded, because losing it would leave everything compiling and checking
  nothing.** Without it `IconName` widens to `string` and every check built on it still passes.
  It is pinned by a deliberate `@ts-expect-error` assigning an invalid name: drop the `as const`
  and the directive becomes *unused*, which TypeScript reports as an error. That guard cannot be
  built out of a scan of the name set, because the scan would be built out of the thing being
  checked.

  Six mutations, six reds, each naming itself in the diagnostic: the missing `as const`
  (`Unused '@ts-expect-error' directive`), a glyph with no declared name, a declared name with no
  glyph, a manifest naming an icon that does not exist, a lookup table holding an unchecked name,
  and the original `close` typo reintroduced.

  One baseline pair moved — the icon gallery, now showing ten glyphs instead of nine and a
  blank — and the two stale `win32` copies were **deleted** rather than left behind, with `icons`
  added to the `LINUX_ONLY` set. A baseline whose content is a known defect is worse than no
  baseline: it certifies the bug. Every other baseline was byte-identical.

- **A 422 reaches the field it is about (`ApiError.fields`).** `Field` has shipped an `error` prop
  since the form primitives landed — with a `field-error` marker, an `aria-describedby`, an
  `aria-invalid` and a style rule for all of it — and nothing in this package could produce the
  value. Across the framework, the example app and the workbench, every `error=` on a `Field` was
  a test or a specimen. The rendering half of field-level validation was complete and the half
  that supplies it did not exist.

  The reason was one function. `unwrap`'s `structuredDetail` walked the envelope's reason list,
  computed each reason's field path from `loc`, and then discarded the pair with
  `messages.join("; ")`. The information arrived at the client and was thrown away two lines
  later, so the only thing a form could do with a rejection was float
  `email: Email address is already registered` above an untouched email input.

  `ApiError` now carries `fields`, a frozen record keyed by dotted path, and
  `Object.keys(error.fields).length > 0` is the test for "this belongs on the form". `message` is
  additive-beside rather than replaced: the existing string is what every other caller shows.

  *Correction, from the review of this entry:* "byte-unchanged in every case" was too strong on two
  counts. A `detail` array whose entries spell `loc` as an already-dotted string now prefixes the
  message where it previously did not, and a later commit deliberately changed the message again by
  stripping only a LEADING `body` / `query` / `path` — the old output for `["body", "path"]` was
  wrong. Unchanged for every shape FastAPI actually emits; not unchanged in every case.

  **Both spellings of a reason are read, because the backend documented one branch for both.**
  `terp.core.ErrorDetail` says its shape "deliberately mirrors FastAPI's own 422 detail entries
  ... so a frontend handles both with one branch", and no such branch existed — `unwrap` named
  `details` in a doc comment and never read the key. FastAPI emits `loc` as an array and
  `ErrorDetail` emits it already dotted, so `fieldPath` takes both. Handling only the array would
  have kept half of that promise while claiming all of it, which is the same defect this entry is
  about, one layer down.

  **A reason with no field still reaches the user.** `ErrorDetail` documents an empty `loc` as a
  supported case for something about the request as a whole, and a record keyed by field has
  nowhere to put it, so it stays in `message` exactly as before. A field that fails twice keeps
  the server's first reason and leaves the rest in the message; overwriting would show the last,
  which is no more correct and reads as arbitrary.

  **The error is announced, not only described.** `field-error` was a plain span reachable only
  through `aria-describedby`, which is read when focus reaches the control — so a rejection
  arriving on submit, after focus has left the field, was silent. It now carries `role="alert"`.
  The two are not redundant: they fire at different moments, and a submit-time rejection only has
  the second. No marker changed and no rule moved, because `markers.test.ts` scans `data-terp`
  and the sheet holds no `[role=]` selector that could match a span.

  Three of the package's four forms are converted (`UserCreate`, `GroupCreate`, and both forms on
  `GroupDetail`). `UserDetail` is not: it has no form — its only `Field` is a `ConfirmDialog`
  description — and the delete and revoke handlers keep their toasts, which is where an
  unattributed failure belongs. On `GroupDetail` the key is named rather than inferred from
  whichever reason came first, because neither form submits only what the user typed: adding a
  member posts a `user_id` resolved from the typed email, and granting posts the group's own
  `subject_id` beside the permission. A reason about either of those is not something the one
  visible input can be edited to fix.

  One message that is not a 422 moved with them: the member form's "no account matches that
  email", which the client decides after the directory lookup returns nothing. It is still a
  statement about the email just typed, on a form whose only input is that email, so leaving it
  a toast would have had one form answer server reasons on the field and client reasons above
  it. The routing follows what a message is about, not where it came from.

  The failure path had no test at all, which is how the seam stayed open for two releases. It has
  one now, and it asserts on two different strings on purpose: `Field` shows the server's bare
  `msg` while the toast shows the joined `path: msg` sentence, so asserting only the first would
  stay green if both appeared — three channels for one problem being exactly what this change set
  out to stop. It uses a uniqueness violation rather than a malformed address, because
  `type="email"` rejects a malformed one before any request leaves (jsdom enforces that too, which
  is how the first draft of the test failed). What survives the HTML constraint attributes is
  precisely what only the server knows, and that is the class of reason this channel carries.

  Nine mutations, nine reds: the dotted-string arm of `fieldPath` deleted, `details` left unread
  beside a string `detail`, `details` capturing the message slot that `detail` already fills,
  last-reason-wins instead of first, a keyless reason filed under the empty-string key, the record
  left unfrozen, `role="alert"` removed, `fields` forced empty so the form falls back to a toast,
  and the unresolvable-email message put back above the input it is about.

- **Dates and numbers render in the app's locale (`format.ts`).** Seven places in this package
  formatted a date with `toLocaleDateString()` or `toLocaleString()` and no locale argument, which
  asks the *browser* what language to use. An app that ships one language through `LocaleProvider`
  therefore rendered its own admin tables in whatever the visitor's OS was set to — one row above a
  `DatePicker` that got it right, because the correct helper already existed, private, three
  functions deep in a file about calendars.

  `useFormatDate`, `useFormatDateTime` and `useFormatNumber` read the app's locale from context and
  are `useCallback`-stable, so a column list built in a `useMemo` can depend on one without
  rebuilding every render. `formatDate`, `formatDateTime` and `formatNumber` take the locale
  explicitly, for a caller that already has one or is not a component. An absent or unparseable
  value renders as an em dash: `new Date("whenever")` yields an Invalid Date whose `format` throws
  a RangeError, so one malformed row from an API would otherwise take down a whole table.

  **The shape is adopted, not invented, and that is why it costs no baseline.** `DatePicker`'s
  private `formatDate` was the only *general-purpose* locale-correct date rendering in the package —
  `formatFullDate`, `formatMonth` and `weekdayNames` beside it are locale-correct too, and stay,
  being calendar parts — so it defines the house shape; it moved to `format.ts` unchanged and `DatePicker` imports it back. All four lanes
  are byte-identical. The three helpers that stayed behind — a spoken day, a grid caption, a column
  header — are calendar parts rather than general formatting.

  **The two cell renderers were quietly two.** `DataViewTable` had a private `formatCell` and
  `DataViewCardList` inlined the same three lines; they agreed, so nothing caught that a change to
  either would render a row one way on a desktop and another on a phone. They are one
  `useCellFormatter` now, and it has a `Date` branch — `accessor` returns `unknown`, so a `Date` is
  type-legal and `String(value)` puts
  `Tue Jul 07 2026 14:00:00 GMT+0200 (Central European Summer Time)` in a table cell. Nothing in
  this tree returns one today, which is precisely why it was worth closing before an app found it.

  **One gate had to be rewritten because a mutation proved it worthless.** The first version
  rendered a Dutch `LocaleProvider` and asserted the Dutch spelling — and passed with the hook
  ignoring its locale entirely, because the machine running the suite resolves to `nl-NL`, so
  `formatDate(value, undefined)` and `formatDate(value, "nl")` are the same string. It would have
  failed on an English host and passed on a Dutch one, which is worse than no test. The hook tests
  now render two app locales and compare them against **each other**, which no host can satisfy
  while the locale is being dropped. `DatePicker`'s own suite has carried a comment about this
  hazard since it was written; the trap is real enough to catch someone who had read it.

  Seven mutations, seven reds: `useFormatDate` and `useFormatNumber` each ignoring the app locale,
  `toDate` no longer rejecting an Invalid Date, the em dash replaced by an empty string,
  `formatDateTime` dropping its time of day, `useCellFormatter` losing its `Date` branch, and the
  audit column put back on `toLocaleString()`.

- **The Standard moves to 0.26.1, and the document it adds is the one this release
  writes.** `layout-declaration.schema.json` is normative and stack-neutral now: the file
  an app checks in to declare its layout — the page contract it opts into, and with it
  `shell.contentWidth`, `shell.density`, `shell.navPlacement`, `shell.navGroups`,
  `shell.brand` and a top-level `defaultTheme` — is described by the Standard rather than
  by one stack's template. The framework's half of it is above (ADR 0100); this pin is what
  makes the document's shape the Standard's rather than ours, and therefore what lets a
  second stack write the same file.

  **0.26.1 rather than 0.26.0, and the difference is the whole point of the pin.** 0.26.0
  announced that schema and shipped it in neither artifact — the file went into the spec's
  repository and into neither of its packaging manifests, so no wheel and no npm tarball
  carried it. A standard consumed as a distribution (ADR 0086) that a consumer cannot read
  is not normative for anyone. Worse, the absence was silent here: this repo's parity test
  for that schema skipped when the pinned spec carried none, written for the window before
  the schema existed and indistinguishable afterwards from a test that passed. That guard is
  now an assertion — a missing schema is the failure it looks like — and the spec side gained
  a gate holding both packaging manifests to its own directory in both directions.

  No new rules: 82 still, 69 backend and 13 frontend. `frontend/layout-contract` changes
  what it *says* rather than what it refuses — an opted-in app's archetype body slots still
  admit only the contract's components — but where the opt-in is declared is now normative,
  and a key declared both in the document and in the app's own code is refused rather than
  resolved by an invisible precedence.

  Both pins move together, as ADR 0082 requires: `terp-spec==0.26.1` and `@terpjs/spec`
  0.26.1, with `terp.arch.SPEC_VERSION` and the ESLint adapter's `SPEC_VERSION` beside
  them — four constants a test holds to one value.

- **`terp --help` was hiding five subcommands, and the listing is where people start.**
  `terp inspect` was registered without `help=`, which makes argparse leave it — and four of
  its five subcommands (`jobs`, `access`, `schema`, `capabilities`) — out of the top-level
  listing: reachable, documented in `terp guide`, and invisible to whoever opens `--help`
  first. Every subcommand in the tree now declares `help=`, and the gate walks the whole tree
  rather than checking the one instance, so the next omission fails wherever it happens.

  `terp guide` gains `--list` — topics as plain data, one per line, or `--format json`
  splitting topics from architecture-rule names — and a `theming` topic, because the CLI had
  nothing to say about changing an app's look while the framework ships five palettes, a
  published token manifest and a declarable brand mark.

  Three `--format json` help strings described the machine-readable output as "structured, for
  Studio", naming a tool built on the core from inside the core — the inversion this layering
  exists to prevent, since the core is what a tool is optional to. Reworded to name no product,
  with a test refusing that product's name case-insensitively anywhere in `terp --help`'s tree.
  Corrects the counts that had rotted beside the gap, too: "five palettes" and "three dark
  themes" hardcoded into the template's `AGENTS.md`, `main.tsx` and `theme.css` and into
  react-core's README, a base-profile capability list missing `groups` in two places and
  inventing a `projects` capability that has never existed in a third, and the generated app's
  `AGENTS.md` claiming the theme toggle lives in the user menu when it is in the shell header.

- **Both contrast bars are published data now, not a constant inside the gate.**
  `tokens.manifest.json` gains `minimumContrast` per theme — 4.5 for four palettes and 7 for
  the high-contrast one — and a top-level `nonTextMinimumContrast` of 3. A tool that edits an
  operator's palette can hold it to the bars this framework holds its own to rather than
  hardcoding 4.5 and guessing at the non-text case, which is the position a consumer reading
  `nonTextPairs` with no bar was left in: invent a requirement or ignore the section, both
  wrong in a way that reads green.

  The non-text bar is ONE number rather than one per theme, and the placement is the claim.
  WCAG 2.1 defines no AAA tier for non-text contrast, so the bar does not move with a theme's
  raised text floor — the high-contrast theme promises 7:1 for reading and still owes 3:1 for
  a component boundary. Published per theme it would read as a per-theme choice.
  `tokens.contrast.test.js` reads both back, so neither bar has a second home.

### Changed

- **The audit payload was a `Code block` written out a second time, and is one now.** `admin-payload`
  was a `<pre>` with a background, a radius and `overflow-x: auto` — the same component as `Code`'s
  block form, differing by a neutral, a border and a line-height. Its own call site gave the game
  away: the comment above it cited `Code`'s rationale for the `tabIndex` it was copying. The screen
  renders `<Code block>` now, the marker is retired and the inventory goes 201 to 200.

  Retiring a marker is not a one-file change, and the coupling is circular by design. `markers.test.ts`
  pins the rendered set equal to the inventory, so dropping the render forces the entry out; a second
  assertion refuses a sheet rule for a marker nothing renders, so that forces the rule out; and the
  workbench specimen wrote its own literal `<pre>` under the same marker, which no scan of the package
  can see — left alone it would have rendered unstyled and failed the computed lane on `overflow-x`.
  Seven files across two packages. Both directions are mutation-checked.

  Two baselines re-recorded on both platforms. The delta is exactly the three declarations that
  differed, and the specimen keeps its id: it names the surface it pictures, not a marker.

- **One initials tile, replacing two (`Avatar`), and the marker inventory went DOWN.** The tile was
  two sheet rules of eleven declarations each — `profile-avatar` and `user-menu-avatar` — identical
  but for a width, a height and a font size. That is not two components; it is one component the
  framework happened to ship twice under two names, so the move is to collapse rather than to add.
  Markers went 201 to 200.

  This is the mirror image of the `Section` / `Surface` refusals, and the reason is worth keeping
  straight: those were declined for having no consumer, and this is built because it had two of
  them, already written, already diverging in nothing but three numbers.

  `from` takes an email or a name and derives the initials; `initials` overrides it; `size` is a
  closed `sm` / `md`. **No `src`** — `/me` returns email, role name and role rank and carries no
  avatar URL, so an image slot would be a prop with nothing behind it, additive the day the payload
  grows one. The tile stays `aria-hidden`: the name it abbreviates is rendered beside it in both
  places, and announcing "JD" before "jane.doe@example.com" is a puzzle rather than information.
  `userInitials` moved with it and is re-exported under its old name, because the tile needed one
  home and the published name did not need to move.

  Zero pixels, which was the whole constraint: the merged rule keeps 3.5rem/lg as its base and the
  small variant restates exactly the three declarations that differ. All 242 screenshots byte-
  identical.

  The trap here was not in the component. `user-menu-avatar` was the `ready` selector for three
  workbench specimens, so retiring the marker without touching them would not have failed a test —
  it would have HUNG three Playwright specimens at `waitFor` with no useful message. The survey
  that scoped this work listed five files to update and did not include the workbench at all.
  Three mutations, three reds, and the third is that one: the retired marker put back in a `ready`
  selector, verified as a real failure rather than a theory.

- **A declared column width is a step now, and it finally does something (breaking:
  `DataViewColumnMeta.width`).** `meta.width` was `number | string` and twenty-two columns across
  this package and the example app declared one. None of them had any effect. Under
  `table-layout: auto` a specified width is a *preference* the algorithm shrinks to fit, which the
  workbench had already measured and written down: three columns hinted at 700px each recorded a
  baseline that fit the box exactly. The hint was decorative for two releases, and no lane could
  see it, because a column that ignores its declared width looks exactly like a column that has
  one.

  `width` is now `ColumnWidth` — `"xs" | "sm" | "md"` — emitted as `data-width` on the `th` and
  bound in the sheet as `min-inline-size` at 5rem / 6.5rem / 9.5rem. A minimum, because that is the
  one thing auto layout cannot take away. In rem, so a declared track follows the root font size
  rather than one display's pixels; the 40px/56px system columns keep theirs, being chrome rather
  than content, and converting them is a density pass with its own baselines.

  **Three steps, and the absent ones are the argument.** `lg` and a content-hugging step were both
  drafted and dropped: nothing declares either, and by the same bar this phase has been applying to
  components, a step with no consumer is a published union member that exists to be guessed at. A
  step is additive to add and breaking to remove. The twenty-two sites map onto three bands —
  90/100 to `xs`, 110/120 to `sm`, 160/170 to `md` — and every floor is at or below the width its
  author had already asked for, so nothing gained a minimum larger than the number it replaced.

  **A user's resize replaces the step rather than fighting it.** `min-inline-size` beats an inline
  `width`, so a column dragged below its declared step would have sprung back and the resizer would
  have read as broken — a defect the change would have introduced on its way to fixing another. The
  attribute is simply not emitted once a column has been resized: the declared track and the user's
  own width are exclusive by construction, so the two never meet in the cascade.

  It ships with the evidence it was missing. A new specimen renders one character per cell and a
  two-letter header, so nothing about the content can account for the widths, and both baselines
  are recorded on win32 and linux. Two computed-lane measurements read the numbers back: the three
  floors hold and are strictly increasing, and a real pointer drag takes `md` below its own step.
  Deleting one rule fails the sheet gate, the measurement AND repaints the baseline by ~570 pixels.

  Four mutations, four reds, and the second is the one that matters: turning the floor back into a
  `width` leaves every rule present and the picture wrong, which is precisely the state the last two
  releases shipped in.

- **The navigation model closes without a badge, and that is a decision (ADR 0097 §5, amended in
  4e).** ADR 0097 listed `badge` among the fields `NavItem` would gain. It will not gain one, and
  the shell does not get a `badges` prop either. No code changes; this is here because an app
  author reading that decision would otherwise be waiting for a field that is never coming.

  The manifest half is the easy half: a `ModuleManifest` is a build-time literal, so a live count
  cannot live in one by construction, and what remains is a static string — "New" that never stops
  being new and that nothing ever clears.

  The shell-prop half fails for a better reason. A `badges` map keyed by path would be perfectly
  reachable, and the objection people reach for does **not** apply: a key naming an item this user
  cannot see should render nothing, which is the same fail-open behaviour a declared-but-
  unreferenced group already has. It fails because a nav badge needs four decisions and the shell
  has strictly less information than the caller for every one — the **tone** (five exist; whether
  `3` is informational or dangerous is domain knowledge), the **collapsed rail** (no room for a
  pill at 4rem, so either the count is discarded or the shell overrides `Badge`'s own padding and
  font size, reaching into another component's internals), **`aria-live`** (a count changing inside
  a navigation landmark either interrupts on every change or changes silently, and which is right
  depends on urgency the shell cannot see), and the **content type** (a `ReactNode` cannot be
  interpolated into the rail's `title` attribute; a `string` forces the shell to build the `Badge`
  and reopens tone).

  The seam that answers all four already exists and is unreachable, which is the part worth
  recording. `AppShell.renderLink` receives the item, the rendered children and `collapsed` — but
  `buildAppRouter` supplies it, and neither entry point exposes it. That is the same shape this
  ADR's own Context complains about for `headerActions`, one slot over. It is deliberately not
  fixed here: exposing the renderer wholesale would let an app replace the link that 4e's active
  predicate just made load-bearing, and quietly get two current items again. A narrower per-item
  decoration slot is the shape that would work, and it has no asker — no capability this framework
  ships produces a count, and neither the packaged admin area, the example app nor the project
  template has anything to put in a badge.

- **Every transition in the framework stylesheet is timed off the published motion scale,
  so moving a motion token now moves something (ADR 0097).** The seven motion tokens
  shipped in 0.7.0 and nothing read them: the sheet wrote `150ms ease` 28 times and
  `100ms ease` once across sixteen declarations while reading a motion token zero times. An
  app could set `--motion-duration-fast` from its `theme.css` and watch nothing happen, and
  a Studio editor built from the token manifest would have offered four duration controls
  that moved nothing.

  Inert by construction, and the values were checked rather than assumed:
  `--motion-duration-fast` **is** `150ms`, `--motion-duration-instant` **is** `100ms` and
  `--motion-easing-standard` **is** `ease`, so all 29 literals mapped onto a token pair and
  no computed value changed — 164 baselines and 406 axe runs unmoved.

  Four tokens stay unread and are now named as an exact list rather than resolved either
  way, because both resolutions are worse than the record:
  `--motion-duration-base`, `--motion-duration-slow`, `--motion-easing-entrance` and
  `--motion-easing-exit` map onto no literal in the sheet. Deleting them is a contract
  change, since the manifest publishes them; giving them readers means shipping overlay
  entrance and exit animations, which is a behaviour change wearing a token wiring's
  clothes. The spinner's `0.8s` stays a literal: a rotation period is not an interaction
  step, and the scale tops out at 400ms.

- **The scrollbar gutter is reserved, so a page no longer shifts sideways when content
  crosses the fold (ADR 0097).** `scrollbar-gutter: stable` joins the reset layer's
  existing `html` rules, next to the themed scrollbars. Navigating from a screen that fits
  to one that scrolls used to change the width of the content box by the scrollbar's width,
  moving the header, the table and the centred sign-in card with it.

  **This one moves pixels, and it moves them everywhere:** it narrows every scroll-free page
  by the gutter. Measured in the workbench at exactly 10px on 162 of 164 baselines, with
  **zero** height changes across 31 distinct size pairs — a uniform shave, nothing reflowed —
  and the re-record was verified as that transformation rather than accepted as a diff. The
  only baselines that changed without resizing are the eleven overlay specimens, which are
  viewport shots at a fixed 1280x900, so a narrower page moves their content instead. It is
  layered, so an app that would rather have the jump turns it off from its own unlayered
  `theme.css`.

  One honest limit came out of measuring it: **the harness's Chromium reserves no layout
  space for the viewport scrollbar at all.** With the declaration removed, a solo specimen
  page and the many-screens-tall catalog both report a root box of 1280 in a 1280 viewport.
  So there is no jump in that browser to prevent, an assertion that the two page shapes
  agree would pass identically before and after, and the lane can witness the reservation
  but not the benefit. The benefit is real on the browsers that take scrollbar space, which
  is most desktop Chrome and Firefox on Windows and Linux — the users, just not the lane.

- **The published type scale gets its first readers, and the reconciliation it does *not* do is
  now a number.** `--font-line-height-*` and `--font-letter-spacing-*` shipped in 0.7.0 read by
  nothing — the motion-token shape again, resolved differently because the facts differ. Every
  motion literal mapped exactly onto a token, so wiring those was inert. Here the sheet writes
  line heights of 1.2, 1.25, 1.3, 1.4 and 1.5 while the scale offers 1.2, 1.35, 1.5 and 1.7:
  **only 8 of 32 literals map.** Converting those eight and leaving thirteen is a
  half-migration; converting the rest changes rendered line heights across a dozen components,
  which is a typography pass with its own baselines rather than something done in passing.

  New components have nothing depending on their metrics, so the prose primitives take the scale
  as published and six of the seven tokens now have consumers. What remains is tracked rather
  than hoped for: the unread-token gate generalises from motion to any tracked family, and gains
  a ledger of the bare `line-height` / `letter-spacing` literals as an exact multiset — so a new
  rule adding a 27th bare line height has to use a token or come and say why.

- **The one viewport cutover is spelled in one place.** It was written twice, verbatim, as
  `const MOBILE_BREAKPOINT = "(max-width: 768px)"` in both `AppShell` and `DataView` — the
  duplication the diagnosis named — and the responsive `Stack` rules would have made a third
  copy, in the stylesheet, where the first two could not see it. It now lives in one module,
  which both components and the sheet take it from, held against the published
  `--breakpoint-md` by a gate that also refuses a fourth copy.

  The literal cannot become a `var()` and that is worth stating: CSS forbids a custom property
  in a media-query condition and `matchMedia` takes a string, so reading the token would mean a
  layout read on every mount, broken under SSR. And the sheet's query is
  `not all and (max-width: 768px)` — the *complement* of the components' string rather than a
  second literal — so the two halves partition the viewport by construction instead of by a
  chosen epsilon, and the shell's existing behaviour at exactly 768px is untouched.

### Fixed

- **A final adversarial review of the whole phase, and the two defects it found in what had already
  shipped.** Sixty agents over eight dimensions; 20 findings refuted on inspection, 31 upheld, four
  more from a completeness sweep. The two that mattered were both in code that was green on every
  lane.

  **A single column drag switched the new declared tracks off for the whole table.** A resize
  snapshots every rendered width so the other columns do not jump when the layout flips to fixed —
  and then committed that snapshot. So `columnSizing` gained a pixel width for every column, the
  "a resized column drops its declared step" rule fired for all of them at once, and every
  `min-inline-size` stopped applying. Permanently, for any app with a view-state repository. One
  click on any handle, no movement required, and the feature shipped the day before was off. Only
  the dragged column is committed now. The test that was supposed to cover this asserted the
  dragged column and nothing else, so it passed throughout; it asserts the neighbours now.

  **A password field was named after the button inside it.** `Field` wraps its control in a
  `<label>`, a label takes its name from everything in it, and the reveal toggle is a descendant
  with an `aria-label` — so Chromium computed the accessible name of that input as
  "Password Show password". A WCAG 2.5.3 failure, and a sentence no voice-control user can see to
  say. `Field` points `aria-labelledby` at the label's own text span now, so the name is exactly
  the label.

  The test that should have caught it is the more useful half. `toHaveAccessibleName("Password")`
  passed in jsdom, because `dom-accessibility-api` does not walk into a descendant's `aria-label` —
  the environment was wrong in the same direction as the code, so the assertion certified the bug.
  The unit test pins the wiring and says why it cannot pin the name; the name is asserted in a real
  engine in the computed lane.

  Smaller, and all verified by mutation: the reveal toggle encoded its state twice (`aria-pressed`
  *and* a swapping name, which announce "hidden" and "shown" together) and as a side effect fell
  outside the shared hover guard, which excludes `[aria-pressed="true"]` — the attribute is gone,
  which also makes the sheet's "aria-pressed appears at exactly two sites" enumeration true again.
  The toggle stayed enabled inside a disabled field. A revealed password became a spellchecked,
  autocorrected, autocapitalised text input. Edge draws its own reveal control inside every
  password field, on top of ours. `Avatar` documented `from` as "an email or a name" while
  splitting on email separators only, so "Jane Doe" gave "J". `DatePicker` kept three unmemoised
  formatters, one of them running once per day cell — 42 per render — in the file the performance
  fix had lifted its fourth out of.

  And the Turkish case-folding test was green under the exact defect it was written for. It typed a
  capital `I`; the original code folded needle and label the same way, which is self-consistent, so
  the option still matched. The real failure needs a lowercase `i` — dotted, as a keyboard produces
  it — against a label folded to dotless. It asserts both now, because each catches a half the
  other cannot see.

  Six claims corrected. The lint guidance ADR 0099 §4 introduced told authors
  `InMemoryDataViewRepository` "needs only `getRowId`"; `getValue` is required, so the recipe as
  written does not compile — corrected in the lint message, twice in the ADR and in the entry
  above. `Menu.tsx` still said sixteen iconbutton wearers and that the marker has no base rule.
  The base-rule roll-call had lost `avatar` entirely when the two it replaced were removed, so the
  merged tile's rule was checked by nothing. The scan's own claim that nothing asks the host a
  question the app has answered was falsified by `localeCompare`, which sorts every in-memory
  DataView by the visitor's collation — now covered, with the one live site listed and argued
  rather than quietly excluded.

- **`@terpjs/conformance`'s sign-out helper could not find the account menu, and CI had no way to
  say so.** `logout()` located the trigger by the accessible name "Account menu". That stopped
  being the button's name when the expanded trigger started taking its name from the user's email
  and role instead — deliberately, because an `aria-label` replaces subtree text in the accessible
  name and hid what the user could see (WCAG 2.5.3, Label in Name). Only the collapsed icon rail
  still carries a label. Every app composing the base profile inherited the broken helper.

  It reaches for `data-terp` now, which is the stable axis: the marker inventory is pinned by
  exact equality and a rename is a release note, while the name legitimately varies with the shell
  state and with who is signed in. A new architecture check holds the other half of that bargain —
  every marker the suite names must be one the package actually renders — and refuses to pass
  vacuously if the suite ever stops using markers at all.

  The gap that let it through is worth more than the fix. The break landed in a commit that then
  sat unpushed behind thirty-five others, and the only lane that can see this coupling boots
  Postgres, the API and the web app in Docker — so it runs in CI and nowhere else. Thirty-six
  commits of green local gates said nothing, because none of them could.

- **An adversarial review of the three entries above, and what it found.** Forty-two candidate
  findings, twenty-nine refuted on inspection, thirteen upheld. The four defects worth naming here
  because each is a way the new code could be wrong in front of a user:

  **A 422 could light up the wrong input, or none.** The field path dropped `body` / `query` /
  `path` at every position rather than only the leading one, so `["body", "path"]` — a webhook's
  own `path` field — produced an empty key and highlighted nothing, and `["body", "config", "body"]`
  highlighted `config`. While the path only shaped a sentence this was cosmetic; the moment it
  chose a control it stopped being. A field named after something on `Object.prototype` was also
  dropped outright, because the first-wins guard asked `=== undefined` of a plain object.

  **And a form could swallow a failure whole.** "If `fields` is non-empty, set them and return"
  suppressed the toast on the way out, so a reason naming a field the form does not render set
  state nobody reads and reported nothing at all: the user presses Save and the screen does not
  move. Three verifiers refuted this as unreachable, and for the three packaged endpoints they were
  right — but `GroupDetail` already handled it correctly by naming its key, so the same package
  contained both the right shape and the wrong one, and the wrong one is what an app copies.

  **Search folded case by asking the host what case means.** `Combobox` used the locale-aware fold
  on both the needle and the labels. Folded against a Turkish host `Italy` becomes `ıtaly` and does
  not contain the `i` the user typed, so every option with a capital I vanished for a Turkish
  visitor and nobody else. Folding both sides identically does not save it: the needle comes from a
  keyboard and the haystack from a server. The locale scan's exemption for that method family is
  gone, and its rule generalised to *nothing asks the host a question the app has already
  answered*.

  **And the locale fix was about seventy times slower per call than the code it replaced.** An
  explicit `new Intl.DateTimeFormat(…)` gets none of the caching V8 gives `toLocaleDateString()`:
  9072 ms against 131 ms over 200 000 calls. Every table cell goes through it, so a 200-row table
  with three date columns paid 600 constructions a render for a change whose visible effect is the
  month being spelled `jul`. The formatters are cached by locale now. Nothing observable changed in
  either direction, which is why only a reviewer asking what the new code costs would ever find it.

  Three gates were asleep and are awake: the Date-in-a-cell test rendered one locale on an nl-NL
  host — the exact worthlessness the same file's header warns about, twenty lines above it; the
  card renderer, whose divergence from the table was the entire reason the cell formatter was
  extracted, had no test at all; and the shared instant was not zone-safe past UTC+12, so one
  assertion would have failed in Kiritimati and nowhere else. The scan's regex could not see
  `Intl.NumberFormat()` without `new`, and now tests itself against seventeen literal spellings
  rather than only against repository contents.

  Corrections to the entries above, rather than quiet edits: `message` is not "byte-unchanged in
  every case" (see the note there), `DatePicker`'s helper was the only *general-purpose*
  locale-correct date rendering rather than the only one, and `ErrorDetail` has no *production*
  producer — the architecture suite constructs two.

- **The example app formatted its dates in the visitor's locale too, and now nothing can.** Five
  more columns across the admin, explorer and files screens called `toLocaleDateString()` or
  `toLocaleString()` with no argument. They go through the framework's helpers, which also makes
  the dogfood app the proof that the new exports are reachable from outside the package.

  The guard is the point of the commit. A repo-wide scan refuses a locale-sensitive formatter
  invoked with no argument anywhere under `packages/frontend`, `apps` or `template`, because no
  runtime control in this repository can see that defect: no admin screen has a specimen, nothing
  asserted a rendered date, and on a Dutch host the wrong answer and the right answer are the same
  string. Passing an explicit `undefined` through a helper stays legal -- that is the documented
  fallback for a caller with no provider; what is refused is the argument never being offered.

  Four mutations, four reds, and two of them are about the scan rather than the code: a converted
  column reverted, the allowlist emptied, the tree list pointed somewhere that does not exist, and
  the pattern blinded. The last two matter because a scan over nothing passes everything. The
  blinded pattern is caught by the stale-allowlist test rather than the main one, which is a
  property worth keeping: an allowlist entry that stops matching is a canary for the regex.

- **The last of the phases 1-4 review: three ledgers that were smaller than they read, and a
  guard that could not see half the tokens it was pointed at.** No behaviour changes — all of
  this is the gate surface catching up with the sheet it describes.

  **The token guard was blind to any token name containing a digit.** Its published-token regex
  was `[a-z-]+`, which stops at the first numeral — so every step of every published scale (all
  nine neutrals, the five chart colours, and every `--space-N` and `--font-size-N` had a family
  been tracked) was invisible to a test whose entire job is naming tokens nothing reads. Found
  by pointing it at the semantic colour layer and watching it report ten of seventeen. Widened
  to `[a-z0-9-]+`; the mutation that proves it is a new unread `--color-chart-6`, which the old
  regex could not have seen at any count.

  **Seventeen published `--color-` tokens have no reader anywhere in the sheet** — four surface
  tokens, three borders, three interactive states, the five-step chart ramp and two neutrals.
  The guard's own comment had already admitted `--color-` was untracked and then left it that
  way. They are booked now, as one family rather than four: `--color-bg-`, `--color-border-`,
  `--color-interactive-` and `--color-chart-` are each read by *nothing*, and the assertion
  requires a tracked family to publish more than it books — a deliberate "is the prefix right?"
  check that a wholly-unread family would trip. None of the seventeen is a defect on its own;
  they are a vocabulary that shipped ahead of its consumers, and the point of booking them is
  that the list can only shrink from here.

  **The base-rule roll-call covered 162 of 201 markers**, so a third of the sheet's base blocks
  could be deleted with only the screenshot lane noticing — and only for a marker some specimen
  happens to paint. `markers.test.ts` cannot see a deleted rule either: removing a block only
  shrinks the styled set, which still satisfies both of its directions. The 32 unlisted markers
  that have a standalone base rule are listed now. Seven that do not are named with the reason,
  in the shape the file already uses: `appshell-nav-group` declares nothing on its own, four
  DataView cell markers are styled through descendants and attribute variants, and the two
  drawer focus sentinels appear only in the shared visually-hidden selector list. (The review
  put that number at five; it is seven — the sentinels were missed.)

  **Five reachable declarations had their presence pinned but not their values.** Two disabled
  paints reachable through published props (`Combobox` and `DatePicker` both take `disabled`)
  and painted by no specimen, and the split archetype's `sm` and `lg` list widths, which apply
  at the pinned viewport and have no picture — `md` is the only one a specimen renders. Their
  values could have been changed to anything. Pinned in the shape the Button-size and gap-step
  roll-calls already use: assert the declared value, not just that the rule exists.

- **Two more from the review, both about a rule reaching the wrong thing.**

  **Long-form prose ran full-bleed in a measured shell.** The content measure is a child-star
  rule on the page's body children, and `Markdown` is `display: contents` — so the rule matched
  the markdown wrapper and then had nothing to apply a width to, because a non-inherited property
  on a boxless element is dropped. The one component whose entire purpose is long-form text was
  the one component the measure could not reach. A reach-through caps its blocks instead.

  The wrapper's own comment made this easy to miss: it argued the wrapper was free because
  "nothing in this sheet uses" a child-star selector — which the measured-width rule, shipped
  later in the same phase, had already falsified. The comment now records what changed rather
  than the claim that stopped being true.

  **The account menu painted from a family the contrast gate cannot measure it in.** The trigger
  renders inside the sidebar — and inside the header group under `navPlacement="header"`, which
  takes the sidebar surface — but read `--color-neutral-900`, so its ink against
  `--color-sidebar-bg` was a pairing in play that `token-pairs.json` had no way to name. Reading
  `--color-sidebar-fg` instead puts it under `sidebar-text`, already declared, so the gate now
  covers it with **no new entries**: the fix was to read the family the component sits on, not to
  declare more pairings. Provably zero-diff — the two tokens are byte-equal in all five themes,
  and all 256 baselines were byte-identical afterwards.

  The role marker needed more care and got it. `UserMenu` renders that span twice — once in the
  trigger and once in the portalled panel, which lives in `document.body` where the sidebar
  palette does not apply — so it is scoped rather than swapped: the sidebar copy takes
  `--color-sidebar-muted` and the panel keeps its neutral. The sheet already argues that exact
  split for the drawer's close button.

  One existing assertion had to be re-aimed rather than changed: the test pinning the markdown
  wrapper to `display: contents` located its rule with a plain `indexOf` on the marker, which now
  finds the reach-through selector first. It matches the standalone rule exactly now. The
  assertion was right and its aim was not — which is the same failure mode as a gate that cannot
  fail, one step earlier.

- **Three interaction defects from the phases 1-4 review, all of them in what happens after the
  pointer or the keyboard arrives.** None was reachable by any of the four lanes: the screenshot
  lane shoots a resting page, axe reads a static tree, and the keyboard lane visits neither
  component.

  **The tooltip could not be dismissed and could not be hovered** — two of the three clauses of
  WCAG 1.4.13 (Content on Hover or Focus, level AA). There was no key handler of any kind, so a
  bubble covering the content beneath it could only be escaped by moving away from the control
  the user was reading about; Escape closes it now, bound on the document because the
  pointer-opened case has no focus anywhere near the component. And the bubble declared
  `pointer-events: none`, which makes the Hoverable clause impossible by construction — a tooltip
  long enough to need reading could not be read by anyone tracking with a pointer or working
  under magnification. That is gone, and the close is delayed briefly so the visual gap between
  trigger and bubble can be crossed; re-entering cancels it.

  `Tooltip` also gains `defaultOpen`, the affordance `AppShell.defaultCollapsed` and
  `defaultDrawerOpen` already are, and a specimen that uses it. The bubble's entire style
  block — surface, ink, radius, shadow and measure — was reachable only by hovering or focusing,
  so **every declaration in it was painted by nothing**: it could have been changed or deleted
  with no gate saying anything. It has a baseline now (linux only).

  **Tab out of a popover panel landed past every piece of page content.** The panel is portalled
  to the end of `document.body`, and `Popover` had an Escape-only key handler — so the
  sequential-navigation starting point stayed inside a node at the wrong end of the document:
  Tab left the panel and continued from there, and Shift+Tab landed on the last focusable element
  on the page rather than back on the control that opened it. `Menu` has implemented the APG
  contract for exactly this all along, and documents the failure at its own call site; `Popover`
  carried the same portal without it. Tab now closes the panel and restores focus to the trigger
  first, then lets the browser's default action run from there. Deliberately not a focus trap —
  a popover is a non-modal disclosure, and trapping would be a stronger promise than it makes.

  **The pager dropped keyboard focus at the moment it arrived.** Each of the four page buttons
  has a bound condition recomputed from what its own click just changed, so pressing "next" until
  the last page disabled the very control being operated — and a disabled element cannot hold
  focus, so the browser dropped it to `<body>`. A keyboard user paging to the end lost their
  place in the document exactly when they got there. The buttons stay focusable and announce
  `aria-disabled` instead, with the handler inert on the bound, and the sheet paints
  `[aria-disabled="true"]` identically to `:disabled` — verified: every existing baseline was
  byte-identical afterwards.

- **Two lanes were auditing something other than what they claimed, and neither could say so.**
  Both came out of the phases 1-4 review — one from a reviewer, one from measuring a lane against
  itself — and both are the same shape: a check that runs, passes, and reads the wrong thing.

  **The accessibility lane audited loading frames.** Both browser lanes wait for
  `[data-specimen="<id>"]` before reading a specimen, and that wrapper always contains the title
  paragraph and is visible on first paint — so for a specimen whose content arrives over the wire,
  waiting for it proves nothing about the component underneath. The screenshot lane survives that
  by accident, because `toHaveScreenshot` reshoots until two consecutive frames match. The axe
  lane calls `.analyze()` once, with no stability retry, so it audited whatever frame it found.
  Measured: `resource-list` holds 97 characters at analyze time and 118 a beat later, and its
  three row actions had never been read by axe at all — a clean run over a loading frame,
  reported as coverage, across **twelve** specimens.

  A specimen now declares `ready`, a selector both lanes wait for, and the twelve asynchronous
  ones have one. A thirteenth cannot be added without one: a source-scanning test refuses any
  specimen that mounts `SignedIn` or a packaged admin screen and declares no `ready`. This is the
  field 4e's design specified for the routed specimen, applied where it turned out to matter more.

  Worth stating plainly, because it is the honest result: with the wait in place all 626 axe runs
  still pass. The fix closed a blind spot rather than catching a bug — those twelve components
  are clean, and now that is something the suite has actually established.

  **The reduced-motion audit read one layer of two.** It walked `terp.base` for transition
  declarations and never touched `terp.state`, where every hover, focus and selected treatment
  lives. The single transition that exists there passed only because its selector happens to
  appear in the explicit allow-list, which is luck rather than coverage. Its "is this selector
  marked" heuristic was wrong in a way that widened the hole: the test asks whether the selector
  ends in a bare element name preceded by whitespace, and `[data-terp="card"] span:hover` ends in
  `:hover` — the character before the final run is a colon — so it scored as marked and was waved
  through. It walks both layers now and strips trailing pseudo-classes before applying the test.
  Verified with exactly that rule: green twice over before, red now, naming the selector.

- **Six more from the phases 1-4 review, and one of them was in a gate written the day before.**
  The second pass down the same audit. Each was re-verified from source, and each ships with the
  mutation that turns its gate red.

  **The account menu hid the name it was displaying.** `UserMenu`'s expanded trigger renders the
  user's email and role as visible text *and* carried `aria-label="Account menu"` — and an
  `aria-label` replaces subtree text in the accessible name, so the two things a user could see
  were exactly the two things the name did not contain (WCAG 2.5.3, Label in Name). The label now
  applies only to the collapsed icon rail, where the avatar initials are `aria-hidden` and the
  button would otherwise have no name at all. `Menu.triggerLabel` becomes optional to allow it,
  and its docblock states the obligation: a trigger that renders its own visible label must not
  carry one.

  **The baseline ratchet could not see a half-recorded specimen.** The `LINUX_ONLY` check compared
  sets of specimen *names*, built by stripping the `light-`/`dark-` prefix — which collapses a
  specimen's two PNGs into one member, so a directory that lost exactly one of the pair still
  compared equal. It compares filenames now. Found one commit after that gate was written, which
  is the argument for auditing a gate the same way as the code it guards.

  **A focused checkbox washed out its own card.** The `:focus-within` brand tint is guarded on
  `data-clickable` for table rows and was not for cards — but a card list stamps `data-clickable`
  only when `onRowClick` is set, while the selection checkbox renders on `selectionEnabled` alone.
  In a selectable-but-not-clickable list, focusing a checkbox painted the whole card brand-soft
  and buried its `data-tone`. Focus is not selection, and a card that does nothing when clicked
  has no "activate me" state to advertise.

  **The shell's density tied with the contract instead of beating it.** `[data-density="compact"]`
  on `<html>` weighs (0,1,0) — exactly what the contract's own unlayered `:root` weighs — so only
  the order the two sheets happened to load decided the winner. A production build extracts
  `tokens.css` to a `<link>` that precedes the injected sheet, so react-core won by construction
  and the exposure was the dev server and any host loading the tokens late. Each selector now
  ships a `:root`-qualified copy at (0,2,0) alongside the bare one, which stays for a density
  island on a subtree.

  **A tab value with a space cost the tabpanel its name.** `Tabs` interpolated the caller's raw
  `value` into element ids. A value is caller data and an id is an IDREF, so `"my tab"` turned
  `aria-labelledby` into a list of two tokens, neither of which resolved. Nothing reported it —
  axe sees a well-formed reference to nothing, and the visible tab still reads correctly. Ids key
  on the tab's index now, which is the same refusal to interpolate caller strings that the shell's
  nav-group labels already write out.

  **`RadioGroup` accepted `children` and wired none of them.** The `options` branch injects
  `name`, `checked`, `disabled` and `onChange`; `{children}` was rendered raw, so two child
  `Radio`s shared no group name and were independently checkable — a radio group that is not one.
  The prop was undocumented, untested, unspecimened and had no caller in the repo, so it is
  removed rather than wired.

  **Deferred, with the reason.** `Icon`'s `size` sizes the wrapper box but never the glyph, so
  `size="2rem"` renders a ~20px glyph in a 32px box. The fix is one property, but it repaints the
  theme toggle, the language switcher, every toast and the drawer close button across specimens
  that hold `win32` baselines — and Windows Chrome is blocked by group policy here, so those
  baselines cannot be re-recorded. Trading one cosmetic defect for a set of knowingly-wrong
  baselines on a platform this machine cannot record is the worse deal; it wants a commit from a
  machine that can record both.

- **A review of phases 1-4 found five defects, and the most interesting one was in the review.**
  A seven-lens audit over the design-system overhaul, every finding re-verified against source
  before it was acted on. Five survived and are fixed here; the rest are recorded or refused.

  **A `checked` control with no `onChange` froze silently.** `Checkbox`, `Switch` and `Radio`
  each passed an `onChange` handler unconditionally, which suppresses React's own "you provided
  a `checked` prop to a form field without an `onChange` handler" guard — so a caller who pinned
  the value and forgot the handler got a control that looked operable, never changed, and said
  nothing about it. `Select` already documents that exact hazard at its own call site and avoids
  it; the other three now do the same.

  **Hovering an invalid field removed its error border.** The input hover rule weighed (0,4,0)
  against the `aria-invalid` danger border's (0,2,0), both unlayered against each other inside
  `terp.state`, so resting a pointer on a field that had just failed validation repainted it
  neutral — for exactly as long as the user was pointing at the thing they needed to fix. The
  aggressor is narrowed with `:not([aria-invalid="true"])`, which is this sheet's convention.

  **`logoDark` was unreachable from both entry points, and the template told every new app to
  pass it.** The third slot to exist on the shell and not be forwarded, after `headerActions` —
  which ADR 0097's own Context complains about. This one was worse than unreachable: the project
  template documents `logoDark` inside a `renderTerpApp` call, so the example a new app copies
  did not typecheck. Forwarded from both `buildAppRouter` and `renderTerpApp`.

  **An acceptance gate on the layout contract could not fail.** Two tests asserted that a legal
  composition is *not* refused with `await waitFor(() => expect(queryByTestId("refused"))
  .toBeNull())`. `waitFor` retries until its callback stops throwing, so a callback asserting
  something is ABSENT passes on its first attempt — before `Page`'s `setTimeout(0)` slot check
  has run at all. It waited for nothing. One of the two also iterated two archetypes and asserted
  once at the end, and `cleanup()` cancelled the first archetype's pending check, so the
  OverviewPage half was never reached either way. Both now flush a macrotask inside `act` before
  asserting; verified by putting a `Grid` — which the OverviewPage slot table does not admit —
  into a governed overview body and watching it go from green to red.

  **The React peer range promised a version on which the mobile drawer's containment did not
  exist.** The drawer marks the page column `inert` and `aria-hidden`. Measured with
  `renderToStaticMarkup` against both renderers: on React 18.3.1 `inert={true}` is **dropped**
  with a warning while `aria-hidden` renders fine, which is the worst half of the pair — a
  subtree announced as hidden to assistive technology with every control in it still focusable
  and clickable. The declared peer range was `^18.3.0 || ^19.0.0`, so that was a supported
  configuration.

  The review proposed `inert=""` as the fix. **Measuring it is the only reason it did not ship:**
  on React 19.2.8 an empty string is dropped in turn, warning that it "will treat the attribute
  as if it were false" — so the proposed fix would have removed the containment on the major
  every app here actually runs, in order to restore it on one none of them use. No spelling is
  correct and quiet on both. The defect was therefore the promise rather than the attribute, and
  the peer range narrows to `^19.0.0` — **a breaking change for any consumer on React 18.3**, and
  the honest one: the alternative is claiming support for a configuration where a modal drawer
  does not contain focus.

- **Two workbench specimens were nondeterministic, and had recorded the wrong state.** The split
  specimens put a `ResourceList` in the list pane with `renderActions`, which `ResourceList`
  wraps in `<Authorized action="write">` — so the rows rendered only once the auth boot's two
  round-trips resolved. The baselines committed with them caught the state *without* the
  actions: 385px tall against 430 once the session landed.

  `toHaveScreenshot` cannot see this. It keeps shooting until two consecutive frames match, so
  it stabilises on whichever state it finds and reports both as settled — which is why the
  recording and the comparison disagreed while each was individually stable.

  The rule that follows is narrower than the registry's "no live data", and worth having
  explicitly: a specimen **may** sit behind the auth seam, because the dev server's own
  `workbench-mock-auth` plugin answers it with a fixed user — but nothing it *renders* may
  depend on that session having resolved. `SignedIn` alone is fine; `Authorized` content inside
  it is not. Both panes now use plain buttons and need no session at all.

- **`ResourceList`'s optional title renders a second `h1`, and an unstyled one.** Found while
  composing the split's list pane. The prop's own doc says to omit it under a `Page` "whose title
  is the `h1`" — and passing it there does exactly what that warns about: a second `h1` in the
  document outline, at the UA default size, visibly *larger* than the page's own title at
  `font-size-lg`. It is the same shape `admin-section-title` exists to fix for `h2`.

  Not fixed here, and the reason is worth stating rather than leaving as silence: that `h1`
  carries no `data-terp` marker and no rule, so neither the marker inventory nor the base-rule
  roster can see it, and giving it either moves the existing `resource-list` baselines. That is
  its own change with its own picture. The split specimens use the documented shape — no title,
  since `SplitPane`'s `label` is already the pane's accessible name.

- **The audit payload was a scroll container no keyboard could reach.** `admin-payload` declares
  `overflow-x: auto`, so a wide payload scrolls — and the `<pre>` carried no `tabIndex`, which is
  the WCAG 2.1.1 failure axe reports as `scrollable-region-focusable`. `Code` block already
  carries one for exactly this reason, with a comment at the site saying so; the audit screen's
  `<pre>` predates it and nothing connected the two.

  Found by the axe lane on the first run in which a specimen rendered the marker at all, which
  is the point of the coverage above rather than a coincidence: those three admin markers had
  never been rendered by that lane, in any theme.

  **Live rather than latent, on a phone.** A first draft of this entry called it latent, on the
  strength of the measurement showing the payload never scrolls inside a desktop table cell.
  That measurement is about one of the two layouts: below 768px `DataView` renders cards, the
  expanded panel lands in a plain block div, and the payload becomes a real scroll container
  with a ~200-character line in a ≤768px box. So a keyboard user on a narrow viewport could not
  reach it, which is the case the fix answers. On desktop it currently adds a tab stop to a box
  that does not yet scroll — the honest cost, and it resolves when the expanded-cell width model
  lands.

  Gated on the real component, which the workbench cannot do: a specimen writes its own `<pre>`
  with its own literal `tabIndex`, so every lane there stays green with the attribute deleted
  from `AuditLogAdmin`. `admin.test.tsx` renders the packaged screen and expands a row.

- **A `Link`'s caller attributes reached a wrapper instead of the anchor, and two layout
  primitives had no list reset.** Both are the same shape — something that worked in one branch
  and silently did nothing in the other.

  `Link` placed the caller's attributes on its wrapper for an in-app path and on the anchor for
  an external one, so the same `aria-label` either named the link or vanished, decided by
  whether the destination started with a slash. On a `<span>` around a link an `aria-label` is
  ignored: the link keeps its content as its accessible name and the caller's intent disappears
  with no error. The cause was a real constraint — `NavLinkRenderer` took `{ to, children }` and
  nothing else — so the seam gains one optional key for attributes bound for the anchor. An
  implementation that destructures only the first two stays source-compatible. The *marker*
  deliberately does not travel that way: a renderer that ignores the key would leave an unstyled
  link with no error, and a component's styling hook cannot depend on a caller honouring a seam.

  `Stack` and `Grid` both document `as="ul"` and neither reset the UA list styling, so the
  documented use rendered bulleted and indented. `hubpage-grid` and `resource-list-items` already
  carry that reset because both are *always* lists; these two are lists only when asked, and no
  specimen rendered either as one — so nothing could notice. Fixing it moved none of the 214
  existing baselines.

  And a `Link` to a bare relative path is refused rather than silently reloading the page:
  `to="records"` fell through to the external branch and rendered a relative anchor, skipping the
  router's guard. Every route a manifest declares is absolute.

- **A long unbreakable value no longer pushes a `DetailList` past its container.** The diagnosis
  named the missing alignment and cited "nine pairs including two 64-character digests"; the
  digests were the actual defect and it took two goes. An implicit grid column is `auto`, which
  floors at *min-content*, so the track needed `minmax(0, 1fr)` — the same declaration `Grid`'s
  fixed counts need for the same reason. That was not enough, and the specimen said so rather
  than a review: a 64-character digest has nothing to break at, so it overflowed the column
  whatever the column's floor. `overflow-wrap: anywhere` on the value is the fix — the same
  answer `profile-email` already uses for a long address, where the sheet notes it as
  unobservable because that screen's session is a fixed short one.

## 0.9.0 — 2026-08-21

### Added

- **The query string joins the checked route table: `search` on a manifest route,
  `useRouteSearch`, and `search` on `useTerpNavigate` (ADR 0096).** Friction
  reported from building a control-plane-plus-worker app on Terp, and the sharpest
  item in that report.

  `useTerpNavigate` took `to` and `params`. A list screen's filters, its sort and
  its page cursor all live in the **query string** — so every screen with a filter
  had to reach for the router's own `useNavigate` / `useSearch`, and lost path and
  param checking on the way out. The reporting app had five of six screens outside
  the seam. The guarantee ADR 0092 bought was therefore missing on the majority of
  screens, which is close to the worst possible distribution: it held exactly where
  a typo was least likely.

  A route declares its keys and `terp routes` emits a second table:

  ```ts
  { path: "/records", view: "List", search: ["status", "page"] }
  ```
  ```tsx
  const { status, page } = useRouteSearch("/records");
  void navigate({ to: "/records", search: { status: "open" } });
  ```

  Three limits, each deliberate. **Keys, not types** — every value is
  `string | undefined`, because a query parameter is text and is absent until set;
  parsing `page` is the screen's business, and a validation language in a manifest
  would sit away from the screen that reads the value. **Replace, not merge** —
  clearing a filter means sending the key as `undefined`, and a merge would keep the
  old value, so "clear" would silently not clear. **Only declared keys are
  returned** — a stray key someone hand-typed into the URL cannot reach a screen's
  logic. A route that declares nothing refuses `search` outright; before
  `terp routes` has generated, the shape stays loose, so an app that has not adopted
  is unaffected.

- **`GET /me` reports the caller's named permissions, so a UI can hide exactly what
  the server would refuse.** `useCan` compares role *rank*, because rank was all the
  wire carried. A screen whose write needs a named grant (`definitions.publish`) had
  nothing to ask: it hid by rank as a proxy and handled the 403 anyway — showing a
  button it knew might fail, or hiding one the user was entitled to. Both are wrong,
  and neither is detectable from the client.

  `CurrentUser.permissions` is filled through a registry seam
  (`register_permission_projector`), not an import: the access capability registers
  its grant lookup at import exactly as a scope predicate does, so auth and identity
  never import the capability that owns grants, and an app that mounts none projects
  an empty tuple. On the frontend, `usePermissions()` / `useHasPermission(name)` read
  it and `Authorized` takes an optional `permission` **alongside** `action` — both
  must pass, which is what the server does (a `Policy` carrying a `Permission`
  enforces the rank floor *and* the grant), so a UI checking one of the two would
  disagree with the endpoint in one direction or the other.

  It is a **display** input and says so in three places. The guard re-checks every
  request; a client that treats the list as authority has moved the gate to the wrong
  side of the wire.

- **`useEndpointDownload` — downloading an artifact the backend generates.**
  `useFileDownload` covers a stored file id. An evidence bundle or a CSV export has
  none, and the only routes to it were a raw `fetch` (refused: one typed egress path)
  or a raw `<a href>`, which carries no bearer token and so 401s or silently saves an
  error page under the intended filename. The reported outcome was the feature being
  dropped rather than built.

  It goes through the session client, so the base URL, the bearer token and the
  credentials are the client's, and a non-2xx **rejects** instead of saving the error
  body. `saveBlob` is the blob-to-anchor dance extracted once, with the object-URL
  revoke in a `finally` — the leak every hand-rolled copy forgets — and
  `useFileDownload` now uses it too. An unfilled `{placeholder}` fails closed rather
  than requesting a literal `{id}`.

- **`terp guide package-boundaries` — the recipe for an app with a second top-level
  package.** A worker that cannot run under the gate (a legacy-DB connector, a
  device, a non-Python runtime) lives beside `app/`, and the two must not import each
  other. The report wanted `terp check` to own that contract; the answer is
  import-linter, which is what the platform already uses for its own layer-0
  keystone, and which fails with the offending import chain rather than a file:line.
  The topic writes out the three contracts, the two-command gate (`terp check` over
  `app/`, `lint-imports` over both), and the point that neither package may import
  the other but **both may import a third** — which is how a shared contract package
  replaces twin modules pinned against drift by a test.

- **Expiring, fenced custody of work: `terp.core.leases` + `terp-cap-leases`, and a
  reaper that puts the row back (ADR 0095).** Friction reported from building
  queue-shaped work on Terp, twice, from two directions that turned out to be one
  missing primitive.

  First: a row a crashed worker took stays taken. A worker flips a request to
  `claimed` and is then killed — OOM, a rescheduled pod, a dropped connection.
  Nothing in the schema records *who* took it or *until when*, so nothing can tell
  "still working" from "died three hours ago", and the only recovery is a
  hand-written `UPDATE` by somebody with database access. Second: nothing enforces
  "at most one active run per pipeline". Exclusivity *while a holder is alive* is
  expressible today (a partial unique index, an optimistic-concurrency claim); what
  is not is exclusivity **with an expiry** — and without the expiry, the mutex has
  the first problem.

  The evidence that decided it came from neither report. `terp-cap-sync`'s own
  service docstring had been carrying this since it shipped: *"a job that dies
  mid-loop leaves a `running` run whose work already committed per-record; the next
  successful run supersedes its cursor — reaping stale runs is a follow-up."* Two
  independent occurrences, one of them in the framework's own flagship consumer
  capability, is the bar for promoting a pattern to a primitive.

  A lease is a resource (an opaque `(kind, key)` — `LeaseResource.for_row(row)`, or
  `LeaseResource("pipeline", pk)` for a mutex on something that is not a row at
  all), a holder, an expiry, and an **epoch fence**. The fence is the part that is
  easy to leave out and expensive to omit: expiry alone establishes that a holder
  *may* have died, and does nothing about one that merely **paused** and wakes after
  its own deadline to finish work a successor already took over. Every fenced
  statement carries `AND epoch = :epoch`, and only a grant increments it, so a
  superseded holder's renew, release and forfeit all match zero rows.

  Take it inside the write that claims the row and the two can never disagree:

  ```python
  class RequestService(BaseService[RunRequest, ...]):
      def _after_write(self, session, entity, action):
          if entity.status == CLAIMED:
              hold_lease(session, LeaseResource.for_row(entity),
                         holder=self.worker_id, ttl_seconds=60)
  ```

  A resource somebody else holds raises `LeaseHeldError` *inside* the write unit, so
  the row never reaches `claimed` at all — no compensating update to forget. Inside a
  work loop, `guard.heartbeat()` is cheap (it writes only past the lease's half-life)
  and **raises** `LeaseLostError` rather than returning a boolean a caller can forget
  to check, because losing a lease means a successor may already be doing this work.

  **This seam has no default store, on purpose.** Every other store seam here
  (idempotency, throttle, cache) ships a safe in-process default, because degrading
  one costs a re-execution or a cache miss. Degrading a lease costs *two workers
  running the same work at once* — the exact thing it exists to prevent — and the
  in-memory version cannot deliver the headline feature at all, since its state dies
  with the very process whose crash the lease exists to survive. So the default is
  `None`, the first lease call fails closed naming the missing wiring, and an app
  that wants leases names its store: `create_app(lease_store=DatabaseLeaseStore(),
  require_durable_leases=settings.is_production)`. That boot guard refuses the
  in-memory store *and* `None`.

  **The reaper is the half only your domain can write.** An expired lease frees a
  resource; it does not free the work, and no generic mechanism knows whether the
  right answer is "queue it again", "close it failed" or "leave it for a human". So
  `register_lease_reaper(kind, recovery)` declares it once, and each cycle runs the
  recovery **and** forfeits the lease in one transaction — the domain's own audited
  `_save` nests into the reaper's write unit, so a recovery is as traceable as any
  other mutation. A kind with no reaper is simply *released*, which is the correct
  shape for a pure mutex. The cycle ships as a declared `leases.reap` job with a
  `lease_reap_schedule` helper, so it runs on whatever an app already operates —
  APScheduler, Celery beat, a `CronJob` — with no new daemon to deploy. A reaper that
  only exists as a command is a reaper somebody has to remember to schedule.

  `terp leases list --expired` names the holder and the deadline — the distinction a
  bare `claimed` column cannot make — and calls out, per kind on the page, any kind
  with **no** registered recovery, because "nothing reaped it" and "nobody declared a
  recovery for it" look identical on the rows alone and the second is the mistake an
  author actually makes. `terp leases reap` runs the same bounded, fenced cycle the
  job runs. There is deliberately no force-release, in the CLI or the admin router:
  taking a live lease from a holder that may still be running is the split brain the
  fence exists to prevent. Recipe: `terp guide leases`.

- **Two declared token pairings for danger text, and a third gate that counts inline
  style sites rather than style objects.** `--color-status-danger` has been painted as
  text in three places — a `Field`'s error line, a failed create, a failed sign-in — and
  neither pairing was declared, so the contrast gate measured it nowhere and axe only
  where a specimen happened to paint it. `danger-on-card` and `danger-on-canvas` measure
  5.29:1 at worst across the five themes and clear AAA in `contrast`, so they declare a
  fact rather than open a ratchet. They matter most for the surfaces no lane can reach:
  the sign-in error is set only inside a `catch`, so no specimen can render it, and a
  declared pairing is the only gate such a surface will ever have.

  The third gate exists because the other two were narrower than they looked, and four
  of the packaged admin views proved it — they carried five base styles through the whole
  migration while both ratchets read clean. The unmarked-surface worklist names files
  with **no** marker at all, and every admin view rendered none, so each read as a view
  composition and was excluded by the list's own rule; the style-object ledger counts
  declarations annotated `CSSProperties`, and four of these were call-site literals with
  the fifth an unannotated object. `INLINE_STYLE_SITES` counts sites per file, so the
  only way out of it is to render no inline style — and the nine that remain are named
  one by one, each either a measured value the sheet has no business owning or a caller's
  own `style` forwarded to a root. Verified by putting one back: the new check names the
  file while the old ledger stays silent.

  Two claims in those gates were corrected in passing, both false before this release
  touched them: `styles.test.ts` said three inline box-shadows remained and named
  `AppShell`'s drawer and `DataViewCardList`'s card, which had both migrated releases
  earlier — there is now none anywhere, which is what the shared focus ring's retired
  escalation actually rests on. And `ui/Button.test.tsx` cited the login screen's
  full-width submit as an example of a legitimate inline escape; a fixed 100% is layout
  policy rather than a measured value, and it is a rule on the form now.

- **Three workbench specimens and per-lane scripts.** `resource-list-error` paints the
  failed-create message, whose ink had no baseline in any theme; `page-loading` and
  `page-error` paint the frame's two async states, which `LoadingState` and `ErrorState`
  had only ever been photographed outside of — and `page-error` sets both props at once,
  because `error` winning over `isLoading` is a documented behaviour with no other gate.
  81 specimens, 573 checks.

  Both of the page specimens render inside a fixed-height **grid** wrapper, and that is
  load-bearing rather than tidy: `Page`'s grid declares `align-content: start`, which is
  unobservable while the article is content-height, so the declaration would otherwise
  have moved into the sheet with no baseline able to see it. Confirmed by mutation — it
  fails those four baselines and nothing else.

  The scripts are `visual:screens`, `visual:a11y` and `visual:keyboard`, and they close a
  contradiction the workbench README carried: it warned that a red `color-contrast`
  result is only evidence when the lane had the machine to itself, and then offered
  `npm run visual`, which starts all three lanes in one worker pool. That is the
  contention condition, met a third time here — three twilight specimens failed together
  on a full run, the axe lane alone passed all 81, and the identical full command passed
  573 on the next attempt. CI never met it, because the workflow runs the three lanes as
  three separate steps. A scheduling rule with no command behind it is obeyable only by
  remembering it.

- **The Standard moves to 0.25.0, and the lease rule it adds is enforced from this
  release.** `backend/no_manual_lease_columns` refuses an application table that
  declares its own lease bookkeeping — a holder column paired with an expiry, a
  heartbeat stamp, or an equivalent claim deadline. **An existing app with a
  queue-shaped table can newly fail its own gate**, which is the point: the pattern is
  refused because the hand-rolled form reliably omits the half that makes a lease safe,
  and until this release there was nothing to use instead.

  The check itself was already here. `terp.arch`'s `check_no_manual_lease_columns`
  shipped with the lease seam, and the Standard had no entry for it — so the framework
  implemented a rule its own pinned spec did not catalogue, and the gate said so:
  *rules shipped without a spec/catalog/backend entry*. That is a lockstep failure
  rather than a design question, and the fix is the release that was already staged.

  Both pins move together, as ADR 0082 requires: `terp-spec==0.25.0` and
  `@terpjs/spec` 0.25.0, with `terp.arch.SPEC_VERSION` and the ESLint adapter's
  `SPEC_VERSION` alongside them — four constants a test holds to one value. The
  Standard is now 82 rules, 69 backend and 13 frontend; the escape hatch is
  `# arch-allow-no-manual-lease-columns: <reason>` and the recipe is
  `terp guide leases`.

### Changed

- **The styling migration is finished: the last five view components and the packaged
  admin screens take their base styles from the shipped stylesheet, so every screen an
  app renders is now restyleable from `theme.css`.** 0.8.0 moved every *component* and
  said, as a count, that five modules still declared base style objects. Those five were
  the view components — the page frame itself, the sign-in screen, the profile screen,
  the module tab strip and the standard listing screen — which is to say the parts an
  app sees most and could reach least. `Page` alone is the frame under every routed
  view, `HubPage`, `OverviewPage` and `DetailPage` included.

  **28 new markers, 159 to 187**, and the two ratchets that tracked the work are empty:
  23 module-scope style objects to zero, and the unmarked-surface worklist from four
  files to none. Zero pixel movement throughout, on both platforms — each component
  measured against the baselines on its own, and every diff intentional or nothing.

  The families an app's `theme.css` can now target: `page`, `page-header`,
  `page-breadcrumbs`, `page-heading` and `page-title` for the frame; `login-view`,
  `login-card`, `login-brand`, `login-title`, `login-form`, `login-sso`,
  `login-separator`, `login-separator-rule` and `login-error` for the signed-out
  screen; `profile-card`, `profile-avatar`, `profile-email` and `profile-role`;
  `module-nav-list` and `module-nav-link`; `resource-list-create`,
  `resource-list-error`, `resource-list-empty`, `resource-list-items` and
  `resource-list-row`; and `admin-form`, `admin-section-title` and `admin-payload` for
  the packaged admin area. `module-nav` and `resource-list` had markers already and get
  a base rule for the first time.

  `DetailPage` and `OverviewPage` deliberately take **no** marker, and that is a
  decision rather than an omission. Each is a context provider wrapped around `Page`
  and renders no element at all, so there is nothing to mark without inventing a box —
  and the box is precisely what must not exist there. `Page`'s runtime slot check reads
  its article's DOM children, so a wrapper around the body becomes the sole body-slot
  child, matches no allow table, and refuses every governed page fail-closed;
  `display: contents` is no escape, because that check is a DOM traversal and the node
  is in the collection whether or not it generates a box. The same edge decides that
  `Page`'s header stays a `<header>` element: the check drops it by tag name, so marking
  it as a `<div>` — which is what marking an element normally looks like — would put it
  back into the body set. Only a copier-generated project has the contract switched on,
  so the example app could not have detected either.

- **`ModuleNav`'s active tab is styled from `data-active`, not from the `aria-current`
  beside it.** Both attributes are on the element and the component sets both from one
  boolean, so the ARIA one looks like the better key — it is what the selected `Tabs`
  tab uses. It is wrong here for a fact about the router rather than a matter of taste:
  TanStack's link props spread the router's own active props **last**, after the
  caller's, so on a `Link` the router has the final word on `aria-current`. That makes
  this the breadcrumb defect's exact shape, and the rule it produced holds — reuse a
  semantic only where the component is its sole author.

  The sharper half is that the two notions of "active" are not the same predicate, and
  they diverge in **both** directions. `activeOptions.includeSearch` defaults to true, so
  with exact matching the router also requires an exact query-string match while
  `ModuleNav` compares the pathname alone — there the router is narrower, and keying on
  `aria-current` would have withheld the accent edge from the tab a user is standing on
  whenever a filter is in the URL. But the router compares paths through
  `removeTrailingSlash` and `ModuleNav` compares them raw, so on a trailing slash the
  router is active and `ModuleNav` is not — and the accent edge goes missing on a tab the
  router calls current. That second case is a real defect rather than a consequence of
  this change: the inline styling it replaced read the same `isActive`, so the behaviour
  is unchanged and it is the navigation model's to fix.

- **The sign-in screen's separator ink moves from `--color-neutral-500` to
  `--color-fg-subtle`, so midnight and twilight repaint it slightly.** The two tokens
  are byte-identical in light and dark, so nothing moves in the two themes with
  baselines; the other two get the value the contrast gate has been measuring all along.
  Only `--color-fg-subtle` has a declared pairing, which is the whole point — this is
  the rest of the migration that moved seventeen sheet rules in 0.8.0, not a new
  argument. The "or" is `aria-hidden` but it is visible text, so it is held to AA rather
  than treated as an ornament.

- **The `<dialog>` refusal now names the alternative instead of only naming
  `ConfirmDialog`.** Reported as "a ban with no replacement is only obeyable by not
  building the feature" — with a request for a general `Dialog`. We are not shipping
  one, and the reason is the reporting app's own code comment: it built the editor in
  an expanded row instead and recorded that *"it turns out to be the better shape
  anyway: the row stays visible, so the finding that sent the author here is still on
  screen while they fix it."* The feature was built, differently and better; shipping
  a general modal would remove the pressure that produced that.

  What was genuinely broken is the wording. "Use ConfirmDialog" is right for a
  confirmation and wrong advice for an edit form, and an author who reads it for one
  concludes the framework is missing something and the rule cannot be obeyed. With no
  severity dial (ADR 0059) the message *is* the control — it is the only thing between
  a refused build and a correct fix. The refusal now names a routed page or an
  expanded row, and asks for a report rather than a raw `<dialog>` if neither fits.
  `BOUNDARY_SPEC.restrictedElementGuidance` carries it, so any other element whose
  named replacement does not fit every case can say so; every element without an entry
  keeps its plain one-line refusal.

### Fixed

- **`terp-cap-sync` no longer strands a `running` run, and no longer lets two
  reconciles of one source overlap.** The deferred follow-up its own docstring
  admitted to is closed rather than reworded: a reconcile now holds a lease on
  `(tenant_scope, entity_type)` for its whole run — on the *source*, because that is
  what must not overlap, and because a lease on a row that does not exist yet cannot
  serialise the decision to create it. A competing reconcile is refused with
  `LeaseHeldError` and retries on its next tick instead of opening a second run
  against the same external system; one that dies mid-loop has its lease lapse and
  its abandoned run closed `failed` with the reason on the row, so the source becomes
  retryable. The heartbeat fails closed, so a worker that stalled past its expiry
  stops rather than finishing over its successor. Leasing is **optional** here: an app
  that wired no lease store reconciles exactly as before, so adopting it is a decision
  about operational guarantees and never a migration.

- **A failed sign-in was announced to nobody.** The error on the signed-out screen was a
  plain paragraph: it appeared, it was red, and for anyone who could not see it nothing
  had happened at all — the form simply sat there with the credentials still in it. It
  carries `role="alert"` now, which `ResourceList`'s error has had since it existed, and
  one attribute covers both the failed-credentials and the failed-SSO path. The
  regression it prevents is the sort no lane can see: the assertion moved from finding
  the text to finding the alert, and the text was always there.

  Not fixed, and named because it is the same debt the toast viewport carries: the region
  mounts together with its content, so a screen reader that was not already observing it
  can still miss the insertion. The durable shape is a region that is always present and
  empty until it has something to say, and that belongs with the toast's next change.

## 0.8.0 — 2026-08-20

The second half of the frontend design system: components stop carrying their
base styles as inline `style={}` and move them into the injected stylesheet,
keyed on the `data-terp` / `data-variant` attributes every component root
already stamps (ADR 0094).

### Changed

- **Every component's base styles have moved out of inline `style={}` and into the
  shipped stylesheet, keyed on the `data-terp` / `data-variant` attributes each
  component root already stamped — so for the first time an app's `theme.css` can
  restyle the framework rather than only recolour it.** This is the release's
  largest change, and it is very nearly invisible: component after component landed
  with **zero pixel movement** across the workbench's per-specimen baselines, which is
  the evidence that a declaration moved rather than changed. What changes is what an
  app can say.

  Very nearly, not entirely — and the exceptions are deliberate rather than fallout,
  so they are listed instead of averaged away. Two are visible in an app: a batch
  action's leading glyph sits **4px** closer to its label, because the hand-rolled
  wrapper was replaced by `Button`'s own already-ruled icon slot; and the DataView
  toolbar's active layout toggle gains an accent border, because a `neutral-100` wash
  measures 1.09–1.16:1 against the band and an ink difference alone made a
  state on two icon-only controls colour-only (SC 1.4.1 and 1.4.11). One is
  density-only: the toolbar's inline padding now reads `--density-cell-pad-x`, which is
  identical at comfortable and 4px tighter at compact — the toolbar was already named
  as a reader of that token while the value was a literal. The rest were workbench
  fidelity fixes, where a baseline had been showing something an app never saw.

  Before this, an app could redefine a token's *value* and nothing else. Card
  padding, control height, table row height, spacing rhythm and every interaction
  state were frozen in the package, because an inline style attribute outranks any
  author rule in any layer. That is also why the shipped stylesheet needed
  `!important` on every state rule it had: **35 declarations at 0.7.0, now ZERO**. Not one
  rule in the shipped sheet outranks an app's `theme.css` any more, which is the
  whole point: for *important* declarations the layer order reverses and unlayered
  styles sort last, so an escalation did not merely outrank an app's stylesheet — it
  made that one declaration unthemeable. The last five came off with `AppShell`,
  which blocked them all on its own. `54` source files carried a style object; `20` do — and that number is deliberately
  the coarse one, because a file keeps its place in it for a single measured value the
  sheet has no business owning. The finer measure is per file and gated: **five** modules
  still declare a module-scope base style object, **23** between them, asserted as exact
  equality so a partial migration has to move the number.

  The mechanism an app should know about is the **cascade layer**, because it is
  what makes overriding pleasant rather than a fight. The sheet is ordered
  `@layer terp.reset, terp.base, terp.state, terp.motion`, and an app's `theme.css`
  is **unlayered** — an unlayered author declaration beats a layered one whatever
  its specificity, so a `theme.css` rule wins against any framework rule without
  `!important` and without out-specifying it. Exactly one rule inside the sheet is
  unlayered too, for the same reason: the `data-density="compact"` re-scoping, which
  inside a layer would lose to the contract's own `:root` token values and silently
  do nothing.

  The corollary is worth stating because it reframes the `!important` count from a
  tax into a wall. For *important* declarations the layer order **reverses**, and
  unlayered styles sort last — so a layered `!important` beats an unlayered
  `!important`. Measured in a browser against this sheet: with the focus ring
  escalated, a `theme.css` rule lost both with and without `!important`; with it
  retired, the same rule wins either way. An escalation does not merely outrank an
  app's stylesheet, it makes that one declaration **unthemeable**. Which is why
  every retirement in this release is a feature and not tidying.

  Specificity is *not* the mechanism, and the difference cost real defects during
  the migration: `[data-terp]:focus-visible` and
  `[data-terp="button"][data-variant="primary"]` both weigh (0,2,0), so only source
  order separates them, and the focus ring is declared first — the moment the
  primary button's resting shadow became a rule in the same layer, a keyboard-focused
  primary button stopped showing a ring at all. States live in `terp.state` above
  `terp.base` precisely so a state rule wins on layer order rather than on luck.

- **The `data-terp` marker vocabulary has grown, and two markers have moved.** Markers
  are the join between a component and both its styling and the layout contract's
  runtime slot check, so the inventory is pinned by a test and belongs in a release
  note. It went from **45 names at 0.7.0 to 159** — 114 new markers, none removed,
  because a component cannot take its base styles from the sheet until every part of
  it a rule needs to reach is addressable.

  They arrive in families, and an app's `theme.css` can target any of them: **31** for
  the DataView cluster (its table cells, cards, pagination, row actions, view-options
  panel, toolbar, scroll container, skeleton and error inset), **12** for the app
  shell (its root, sidebar, drawer backdrop, brand row and title, nav list and labels,
  content column, header, header group, main and footer), **3** for the hub (the page
  grid, and a card's heading row and icon tile), and the rest for the form fields, the
  framework states, `Combobox` and the calendar. Twenty-five arrived with the overlays
  and the chrome, and those are worth naming individually because they are the batch
  in which two markers also *moved*:
  `calendar-grid`; `menu-trigger`, `menu-item-icon`, `menu-item-check`;
  `page-actions`; `theme-toggle`, `theme-toggle-label`, `language-switcher`,
  `language-switcher-label`; `user-menu`, `user-menu-avatar`, `user-menu-identity`,
  `user-menu-email`, `user-menu-role`, `user-menu-header`; `toast`,
  `toast-viewport`, `toast-icon`, `toast-body`, `toast-title`; `dialog-body`,
  `dialog-title`, `dialog-description`, `dialog-actions`; and `markdown`.

  **Two markers moved, and both matter to a `theme.css`.**

  `Menu`'s trigger button was `data-terp="iconbutton"` and is now
  `data-terp="menu-trigger"`. It shared that marker with nine visually unrelated
  buttons — the shell's two header toggles, four pagination arrows, a toast
  dismisser, the combobox's clear button, the calendar's two month arrows — while
  overriding every one of the marker's declarations inline, so nothing keyed on
  `iconbutton` could describe it. A `theme.css` targeting `[data-terp="iconbutton"]`
  expecting to reach a menu trigger needs the new name.

  And `data-terp="calendar-week"` changed what it names. It was on the month grid —
  one element holding all 42 day cells — and now names each of the six week rows,
  with the grid itself becoming `calendar-grid`. That split is what made the ARIA
  grid valid (see **Fixed**), so a rule written against `[data-terp="calendar-week"]`
  now applies six times rather than once.

  Three attribute vocabularies also widened. A toast's tone is `data-tone`, the same
  attribute `Badge` and `Alert` use, so one tone means one thing package-wide — with
  `toast.error()` painting as `data-tone="danger"`, because the shared vocabulary is
  {neutral, info, success, warning, danger} and a fourth synonym would leave
  `[data-terp="toast"][data-tone="danger"]` silently matching nothing. A destructive
  menu item is `data-destructive="true"`; its disabled treatment stays `:disabled`,
  because the element is a real button carrying the real attribute. And a
  `Popover` panel now carries `data-owner`, naming the component whose panel it is:
  the panel is portalled to `document.body`, so a per-component panel geometry has
  nothing to hang on otherwise.

- **Three components name their own rendered root without adding an element to
  anyone's layout.** `ThemeToggle`, `LanguageSwitcher` (inline variant) and
  `UserMenu` return a bare `Menu`, so their root was `Popover`'s wrapper and read
  `data-terp="popover"` — indistinguishable from any other popover and unreachable
  from a stylesheet. `Popover` and `Menu` now accept the root's marker as a prop, and
  each component names itself with `data-variant` separating its variants. `Markdown`
  returned a fragment with no root at all; it now has a wrapper whose single rule is
  `display: contents`, which generates no box — so its blocks remain individual items
  of any parent `Stack` and the diff is zero by construction, while descendant
  selectors become possible for the first time. A prose-rhythm block wrapper remains a
  later, deliberate change.

- **Stacking levels read the tokens published for them.** `--z-index-popover` and
  `--z-index-toast` had no readers while `Popover` hardcoded 60 and the toast
  viewport hardcoded 100; the combobox listbox was the family's only reader and
  pointed at `--z-index-drawer`, one level below where an anchored panel belongs.
  `AppShell`'s three followed with its own migration, and they were the family's
  remaining gap: `--z-index-drawer` had no reader anywhere while the one element that
  wanted it — the shell's mobile drawer — hardcoded 50, and `--z-index-backdrop` and
  `--z-index-sticky` had none either. All three are read now, and gated, because a
  hardcoded number would move no baseline and read as correct.

- **The seventeen sheet rules that painted `--color-neutral-500` as secondary ink now
  paint `--color-fg-subtle`, so the token the contrast gate measures is the token the
  sheet applies.** `token-pairs.json` has always declared `subtle-on-surface`, and its
  background half was exact — `--color-bg-surface` and `--color-neutral-0` carry the
  same value in all five themes, as do `--color-bg-canvas` and `--color-neutral-50`.
  The foreground half was not: the raw ramp step and the semantic ink diverge in two
  palettes (midnight `#7d8590` against `#8b949e`, twilight `#9d90b8` against `#a294bd`),
  so in those themes the gate measured 6.15 and 5.71 on a card while the sheet painted
  5.07 and 5.41. Nothing was illegible — the point is that a gate aimed at a token
  nothing paints is where the next token move goes unnoticed. This is the rest of the
  migration the calendar entry below describes, not a new argument.

  The rule for which ink goes where is unchanged and now has no exceptions:
  `--color-fg-subtle` where the ink lands on a plain surface, `--color-fg-muted` where
  it can land on a tinted one, because subtle fails AA against three of the six washes a
  DataView card can carry. All seventeen were checked against it before moving; none is
  text on a tinted surface. Five are icon buttons whose glyph can reach a toned row or a
  neutral-100 hover, which are graphical objects at SC 1.4.11's 3:1 and reach 4.26 in
  the worst theme — and those pairings are now declared, so that is measured rather than
  argued. Repaints nothing the picture-taking lanes can see: light and dark
  are byte-identical between the two tokens and the screenshot lane covers exactly those
  two, confirmed green on both platforms. Midnight and twilight get slightly darker
  secondary ink.

### Added

- **`defaultOpen` on `Combobox`, `DatePicker` and `DateRangePicker`.** The same
  uncontrolled-open shape `Popover` and `Menu` have always taken, so a filter
  panel can ship with its list already open — and so the subtree can be rendered
  deterministically at all. That second reason is why it lands now: the combobox
  listbox and the calendar have been styled from the framework stylesheet since
  the first half of this migration, and **neither had ever been painted by
  either visual lane**, because `open` was internal state with no way in. Some
  sixteen shipped rules were changeable without any gate noticing. The combobox
  opens with its cursor on the selection rather than nowhere, which is the state
  focusing the box produces.

- **Density is a token family, a prop, and one attribute away.** The contract
  declares live `--density-control-min-height` (2.25rem), `--density-cell-pad-y`
  and `--density-cell-pad-x` (0.75rem) plus explicit `--density-compact-*`
  counterparts (2rem, 0.5rem, 0.5rem) — root-only geometry like every other
  scale, published in the manifest. The react-core sheet re-scopes the live
  tokens under `[data-density="compact"]`, so a subtree root stamped with that
  attribute tightens everything beneath it that reads one: control height for
  `Button`, `Input`, `Select` and the date-picker trigger, cell padding for the
  DataView's cells, cards and bars. A `theme.css` can move either value set
  app-wide.

  `DataView` takes a `density` prop for it. `"compact"` stamps the attribute;
  `"comfortable"` stamps **nothing**, because comfortable is what the token sheet
  declares on `:root` and an attribute for it would match no rule — so the
  absence of the attribute *is* the comfortable case, and the one thing not yet
  expressible is a comfortable island inside a compact subtree. The shell's own
  density prop lands with the shell.

  The cell-padding pair is worth one sentence of history, because it is the
  clearest illustration of the rule this release applies twice: it was declared
  one release earlier, no rule read it, and it was deleted in the same release
  that deleted `--color-fg-on-brand` for the same offence. A token the manifest
  advertises and nothing applies is a knob that does nothing. It is back here, in
  the same commit as its readers.

- **The workbench's `linux` screenshot baselines, so the visual lane runs in CI for the
  first time.** Baselines are split by platform because font rasterisation differs
  between Windows and Linux by more than any tolerance worth keeping, and only the
  `win32` set had ever been recorded — so CI ran the accessibility and keyboard lanes
  and skipped the one lane that compares pixels. Every "no baseline moved" claim in this
  release, including the headline one above, was until now a human claim produced on one
  machine. 156 baselines recorded in `mcr.microsoft.com/playwright:v1.62.0-noble` from a
  clean export of the tree, matching the `win32` filenames exactly; the whole suite green on
  the recording run, and green again on a second run comparing against the recorded set — the
  second run being the half that matters, because a baseline that only passes the run that
  wrote it is not a baseline.

  CI runs the lane inside that same image rather than on the runner directly. A GitHub
  runner shares Ubuntu's kernel with the image but not its font packages, and fonts are
  the entire reason the sets are split — comparing outside the environment that recorded
  would have made the lane noise on its first run. The image tag now has to track the
  pinned Playwright version: a mismatch presents as every baseline failing at once, and
  the instinct that provokes is to re-record, which would bury it.

- **A `nonTextPairs` section in `token-pairs.json`, held to SC 1.4.11's 3:1.** Three
  ratios had been measured, found to matter, and then written into `styles.ts` as prose,
  because the file carried text pairings only and bolting a second kind onto `textPairs`
  would have meant one list held to two bars. Why prose was not enough is on this
  release's own record: the focus ring shipped at 1.67:1 for as long as its value was
  something a person had to remember to check. Ten entries, measured in all five
  themes — the contract suite goes from 193 tests to 248.

  What is left out is the half that keeps the file honest. The focus ring's translucent
  halo is excluded, because the opaque outline is the indicator and the shadow is
  reinforcement around it; the active toggle's `neutral-100` fill is excluded at 1.10,
  which is the whole reason that rule carries a border; and neither the toggle's border
  against the toolbar band nor the focus ring on a card is an entry, because both name the
  same two tokens as the *text* pairing `accent-on-surface`, which holds them to 4.5 and
  would go red first. Declaring them again at 3:1 would add cases that cannot fail and
  overstate what the ratchet covers. A test refuses that restatement rather than leaving it
  to review, because the first draft of this section made exactly that mistake. Asserting a
  ratio WCAG does not ask for is how a data file teaches people to ignore it, which is
  already why dividers are absent from `textPairs`.

  The `--color-neutral-300` control boundary is a real failure rather than a formality —
  1.42 to 2.36 across the surfaces a bordered control sits on, in four of the five
  themes. It is recorded rather than fixed, because the fix is the token value and moving
  it repaints every bordered control in the package, which is a decision about how the
  framework looks and not a side effect of adding a gate. `BELOW_UI` holds all eight at
  their measured floors so the debt can only shrink, and the contrast theme clearing the
  same pairing at 10.37 is what shows the fix is a value rather than a structure. The
  allowance is guarded by *pairing* rather than by theme, unlike the text ratchet: every
  palette inherited the same 300-step boundary, so restricting by theme would have
  backdated a debt none of them chose, while restricting by pairing forbids new debt just
  as firmly.

### Fixed

- **The generated CI no longer fails a green conformance run because the seed
  container finished.** `docker compose up -d --wait api web seed` listed a
  one-shot alongside the long-lived services, and `--wait` reports *any*
  container that exits — including with status 0 — as a failure
  ([docker/compose#10596](https://github.com/docker/compose/issues/10596)). The
  workbench came up correctly (db → migrate → seed → api + web, every service
  healthy), `seed` did its job, exited 0, and the step failed with exit code 1
  before Playwright ever started — so an app whose whole gate was green saw a red
  conformance job with no test output and an empty report artifact. The
  scaffolded workflow now waits only on the services that stay up and runs the
  one-shot after them:

  ```yaml
  docker compose up -d --wait api web
  docker compose run --rm seed
  ```

  `api` already depends on `migrate` with `service_completed_successfully`, so
  the ordering is unchanged. The framework's own `conformance.yml` and the
  `terp verify` hint for the `conformance` check carry the same recipe. Existing
  apps are not migrated automatically — apply the two lines to
  `.github/workflows/ci.yml`.

- **`terp verify --only env-seams` now judges `environment.schema.json`'s own
  shape, so an app can no longer pass its gate with a manifest the deploy side
  refuses.** The reader that renders the declared variables into `.app.env` is
  fail closed on the *whole file*: one defect anywhere and every declaration —
  the app's secrets included — disappears from the environment form and is never
  rendered. That verdict used to be given only there, which put it a deploy (and
  often a different machine) away from the edit that caused it. It happened: an
  authoring agent explained `OIDC_REDIRECT_URI` well and wrote a `description`
  past 500 characters, `terp verify --profile full` stayed green, and the app
  lost its manifest — MariaDB password and all — with nothing in the gate, the
  guide or the shipped manifest's own `$comment` mentioning a length limit.

  The check now reports every defect at once (the reader raises on the first,
  which would cost an author one gate run per mistake), naming the subject the
  way the deploy-side message does — `OIDC_REDIRECT_URI.description must be a
  string of at most 500 characters (it is 501)` — and states the consequence,
  not just the rule. The dialect it judges against lives in
  `terp.cli.envschema`: the `type`/`properties`/`required` shape, at most 50
  variables, UPPER_SNAKE names, platform-owned and `VITE_*` names refused,
  `type`/`title`/`description`/`format`/`group`/`resolvedBy` as strings of at
  most 500 characters, `resolvedBy` in `host | container | browser`, and `enum`
  as at most 50 strings of at most 200 characters. There is no package the two
  sides can share, so the limits are mirrored with matching wording and held
  equal case by case in `tests/architecture/test_cli_env_seams.py`.

  The shape verdict is given *before* the seam verdict: a manifest that is
  refused declares nothing, so reporting which seam supplies its variables would
  answer a question that no longer applies and name the wrong fix. Still a plain
  read of checked-in files — no Docker daemon, no `docker` binary. `terp guide
  environment` grows the limits and the reason the 500-character cap is the one
  an authoring agent walks into.

- **The calendar was three defects deep, and nothing in the repo could see any
  of them.** Its `role="grid"` held all 42 day buttons as *direct*
  `role="gridcell"` children with no `role="row"` between them, which is an
  invalid ARIA grid on two counts at once — a `grid` must own rows, and a
  `gridcell` must be owned by one — so no screen reader could report a day's
  position and axe rated it critical. Its roving cursor moved `tabIndex` and
  nothing else: the focus effect carried an empty dependency list, so an arrow
  key moved which cell was *marked* focusable while the browser's focus, the
  focus ring and every assistive technology stayed on the day the calendar
  opened on. And days outside the visible month were dimmed with
  `opacity: 0.45`, which composites the body ink against the panel to a colour
  that fails WCAG AA in **all five themes** (measured: light 2.93:1, dark
  3.93:1, midnight 4.25:1, twilight 4.05:1, contrast 3.36:1); they now take
  `--color-fg-subtle`, which is 4.76:1 at worst and — unlike a composite of one
  token over another — is a pairing `token-pairs.json` declares, so the static
  contrast gate measures it from here on. The weekday initials move to the same
  semantic token for the same reason: they sat on the raw `--color-neutral-500`
  step, which two palettes deliberately lift `--color-fg-subtle` above, and the
  weekday row is `aria-hidden`, so an undeclared pairing there is permanently
  invisible to axe.

  Worth stating why all three survived this long, because it generalises: the
  calendar only exists inside an open `Popover`, nothing in the repo opens one,
  and the visual baselines capture the resting state. So the component had no
  picture in either lane and axe never reached its subtree — the same blind spot
  that hid `NavIcon`'s fallback tile in 0.7.0. The week rows are real elements
  rather than `display: contents`, and the geometry is unchanged: the month box
  keeps the row gap, each row keeps its seven equal columns and the column gap,
  both from the one token the flat grid used for both axes, so all 42 cell boxes
  and the panel size measure byte-identical before and after. Opacity also
  dimmed the cell's *background*, so an out-of-month day that is selected or
  inside a range used to render as a washed-out chip and now paints at full
  strength — a selected day should read as selected whichever month owns it.

### Removed

- **`Menu`'s `triggerStyle` and `panelStyle`, and `Popover`'s `panelStyle`.** An
  inline-style prop on a framework component is an escape hatch that exists only
  while the stylesheet cannot reach the thing, and a marked root reaches both: the
  trigger by descending from the root, the portalled panel through its `data-owner`.
  `UserMenu` was the last consumer of all three.

- **`--color-fg-on-brand` is deleted from the token vocabulary.** It was
  declared in all five themes and read by nothing: the on-brand ink already has
  a name, `--color-brand-primary-contrast`, and 0.7.0's accent split settled
  that it is the *only* token allowed on a brand-primary surface. A second,
  unread token for the same concept was dead vocabulary every theme had to keep
  filling. No component and no declared pairing referenced it, so nothing an
  app renders changes; a `theme.css` that set it was setting a variable nothing
  consumed, and still is — just without the manifest suggesting otherwise.

## 0.7.0 — 2026-08-18

Two bodies of work, and the larger one repaints every app — read **Changed**
first.

That larger one is the first half of the frontend design system. The ceiling it
addresses was never a missing-components problem: react-core consumed raw ramp
steps directly, so there was no `--surface`, no `--border`, no
`--muted-foreground`, a third theme meant re-deriving every mapping by hand, and
an app's `theme.css` could redefine token *values* and nothing else. This release
lays the semantic layer over the ramp without removing it, publishes the
vocabulary as machine-readable data for the first time, ships five themes where
there were two, and clears every contrast defect the instrumentation found on the
way — including one that turned out to be a defect in the vocabulary rather than
in a colour.

The smaller one is friction reported from an app whose workbench would not boot.
The defect was one variable resolving to the wrong address, and every layer that
could have said so stayed quiet: the gate did not read the seam, compose reported
an exit code without the log that explained it, and there was no way to run the
boot chain without a Docker daemon to find out which half was broken.

### Changed

- **The four light status tones darken, so badge and alert copy reaches AA.**
  `--color-status-success` `#16a34a` → `#15803d`, `warning` `#d97706` →
  `#b45309`, `danger` `#dc2626` → `#b91c1c`, `info` `#0284c7` → `#0369a1` —
  each a step down its own Tailwind ramp, so the palette keeps its provenance
  instead of gaining four bespoke values. They measured 3.07:1 to 4.41:1 against
  their own soft backgrounds and now measure 4.79:1 to 5.91:1. Every `Badge` and
  `Alert` in every app changes colour; nothing changes shape.

- **The accent is two tokens, and `--color-brand-primary` now means only one of
  them.** It was serving as a filled surface behind
  `--color-brand-primary-contrast` (`Button`, avatars, the selected day, the
  brand mark) *and* as ink or a boundary on the app's own surfaces (the selected
  tab, the active nav item, the sub-nav underline, the spinner, the selected
  combobox option, hub-card hover, the input focus ring, and `accent-color` on
  `Checkbox`/`Radio`/`Switch`). In a dark theme those pull one token in opposite
  directions — the surface use needs it dark enough to hold a white label, the
  ink use needs it light enough to read on a dark canvas — and no value satisfies
  both. The dark button label at 3.68:1 and the dark selected tab at 3.98:1 were
  therefore one defect with two symptoms.

  `--color-brand-primary` is now the accent as a *filled surface*, and the only
  thing that may sit on it is `--color-brand-primary-contrast`.
  `--color-fg-accent` is the accent as *ink or a boundary* against one of the
  app's own surfaces. Thirteen call sites inside react-core moved to the ink
  token; the four genuine filled-surface uses did not. **The dark primary button
  label stays white** — the split is what makes flipping it to near-black
  unnecessary, and flipping a shipped label is a visible identity change.

  An app that themed `--color-brand-primary` keeps working and keeps controlling
  every filled accent surface, but no longer controls accent *text*; set
  `--color-fg-accent` alongside it to move both. The dark accent surface deepens
  (`#3b82f6` → `#1d4ed8`) so the white label reaches 6.70:1, and the dark accent
  wash deepens slightly to give the ink room — it was at 4.52:1, which is not a
  margin.

- **`accent-color` on `Checkbox`, `Radio` and `Switch` follows the ink token,
  not the surface token.** The browser picks the check and thumb colour itself,
  so the contrast that matters is the control against the page. Left on the
  surface token these three would have regressed from 3.98:1 to 2.83:1 against
  the dark canvas the moment that token deepened — a fix creating a defect two
  components away, and one no declared pairing would have caught.

### Fixed

- **A pinned theme was overridden by the OS dark preference.** The token sheet's
  `prefers-color-scheme` block was scoped `:root:not([data-theme='light'])`,
  which was equivalent while `light` and `dark` were the only themes and became a
  defect the moment a third existed: it matches `[data-theme='contrast']`,
  outranks it on specificity — two compound parts against one — and so laid the
  dark colours over a theme the app had explicitly pinned whenever the OS
  preferred dark. It now matches the *absence* of the attribute, which is the
  only form that stays correct as themes are added, and that shape is asserted by
  a test rather than left to the generator's comment.

- **Every theme block now declares `color-scheme`.** Without it, native chrome
  the framework cannot restyle — the `<select>` option popup, a natively drawn
  scrollbar, a text caret — renders from the wrong palette: a white popup over a
  black page. This was previously unverifiable rather than merely unchecked,
  because the shared reader behind the token gates returned custom properties
  only, so a `color-scheme` assertion would have passed vacuously.

- **The five contrast defects in the shipped sheet are cleared, and both
  allowance lists are empty.** Light `warning` (3.07:1), `success` (3.15:1),
  `info` (3.84:1) and `danger` (4.41:1) badge copy, and the dark primary button
  label (3.68:1), all cleared 3.0 for large text and failed 4.5 for normal text —
  and badge copy and button labels are normal text. Every declared pairing in
  every theme now reaches AA, `contrast` reaches AAA on all nineteen, and axe
  finds no contrast violation in any of the 155 specimen runs it now performs
  across all five themes.

- **`.app.env` could never supply a variable a compose `environment:` block also
  names — and nothing said so.** Compose resolves `environment:` over
  `env_file:`, so a declared variable listed in both takes its value from the
  developer's gitignored `.env` and the `.app.env` Studio renders is discarded.
  Not merely a stale-override risk: with **no `.env` at all**, `FOO: ${FOO:-}`
  still wins with an empty string, so there is no configuration in which the
  declared value arrives — while the generated AGENTS.md tells apps never to edit
  `.app.env` because "Studio owns environment-specific values". The template's
  compose files now state the precedence rule where the block is written, and
  `.env.example` says what it is and is not for.

- **A passing check's adoption hint is no longer announced only in machine
  mode.** `routes-drift` passes by *skipping* on an app that has not adopted
  route types (ADR 0092), and the "add `"routes": "terp-routes"`" hint reached
  only `--format json`'s `output_tail` — an opt-in nobody is told about does not
  get adopted. Output prefixed `note:` now prints in text mode on a pass too;
  everything else stays quiet, because a passing check's output is otherwise a
  whole test log.

- **`terp docker dev` no longer passes compose's contentless failure straight
  through.** A failed one-shot surfaced as `service "x" didn't complete
  successfully: exit 1` — twice, because two waiters observe one failed
  condition — while the cause (`Connection refused`) sat in a container log
  nobody was told to read. The command owns the topology, so on a non-zero exit
  it now reads `compose ps`, names every service that exited non-zero (once,
  however many waiters reported it) and prints its last 50 lines. Best-effort by
  construction: a daemon that has gone away must not replace the real error with
  an error about diagnosing it.

- **`copier update` no longer overwrites generated-and-committed artifacts with
  the scaffold's stubs.** `frontend/src/routes.gen.d.ts` is written by `terp
  routes` from the app's own module manifests and the template's copy is a
  one-route stub, so an update replaced a whole route table with `"/"` and turned
  every typed navigation into a compile error nowhere near its cause;
  `environment.schema.json` and `escape-hatch-budget.json` are the app's own
  declarations and ratchet, and the template's are empty. All three are now
  `_skip_if_exists`. Documentation the app also edits stays updatable on purpose
  — an app that never receives a corrected explanation is how several of these
  seams came to be misunderstood.

### Added

- **A semantic token layer, over the primitive ramp rather than instead of it.**
  97 → 112 tokens. `--color-bg-*`, `--color-fg-*`, `--color-border-*` and
  `--color-interactive-*` name what a colour is *for*; a `--color-sidebar-*`
  namespace lets the shell sit on its own elevation and read as chrome rather
  than content; `--color-chart-1` … `-5` give charts a palette where there was
  none. Also added, all theme-invariant and therefore declared once in `:root`:
  z-index (the shell hardcoded 30/40/50, `Popover` 60 and toasts 100 — a
  collision surface), breakpoints (the `768px` query was duplicated verbatim in
  `AppShell` and `DataView`), motion durations and easings, line-height,
  letter-spacing and border-width. Space gained 5/7/10/12/16/20 and font size
  gained 2xl/3xl/display; both stopped short before, which is why a page `h1`
  rendered at 1.125rem with no display size above it.

  `--color-neutral-*` and the rest of the ramp stay public and keep working, so
  an app themed against them is untouched. Semantic tokens carry explicit
  per-theme values rather than aliasing the ramp — that is what lets the ramp
  change later without dragging every semantic name with it.

- **`@terpjs/contract/tokens.manifest.json`** — the token vocabulary as
  machine-readable data, exported from the package for the first time. Every
  token with its category, its value in every theme, and whether any theme
  overrides it; the theme list itself; and the foreground/background pairings the
  contrast gate enforces. Three consumers could not get this any other way: a
  theme editor had to hard-code its own list because `tokens.json` is
  Style-Dictionary-shaped and was never exported, an agent editing a theme had to
  infer names out of `node_modules` with no way to tell which tokens are safe to
  theme or which must stay legible against which, and a human had no list at all.
  Generated in the same run as the stylesheet from the same sources, so the two
  cannot disagree, and CI diffs both.

- **Five themes: `light`, `dark`, `midnight`, `twilight` and `contrast`.**
  `midnight` is near-black with cooler neutrals for low light and OLED;
  `twilight` is warm violet-tinted, and its neutrals sit in a different hue
  family, which is what proves a theme is a palette and not a lightness setting;
  `contrast` is high-contrast light, and every one of its declared text pairings
  reaches AAA rather than AA. Each is a complete colour set — a theme that
  forgets a colour is refused, not silently inherited.

  Themes are registered in `themes.json` rather than discovered by file, because
  four things about a theme cannot be read off its source: which theme the OS
  dark preference selects, whether it reads light or dark to native chrome, what
  contrast it promises, and what to call it. A theme may declare a floor above
  AA, which is how `contrast` earns its name by measurement instead of by
  description.

- **`ThemeProvider`, `ThemeToggle` and `Theme` widen to all five, plus
  `system`.** `defaultTheme="midnight"` is how an app ships on a named theme —
  one prop, no other change. The toggle offers every shipped theme with its own
  glyph and a translated label in both bundled locales. The `Theme` union stays a
  hand-written copy rather than reading the manifest at runtime, because
  react-core publishes unbuilt TypeScript and imports nothing but React;
  resolving a sibling package's JSON module would change the consumption model
  for every consumer. A parity test holds the copy to the published list in both
  directions — a theme the sheet ships that the union omits is a palette no app
  can select, and a theme the union offers that the sheet has no block for sets
  `data-theme` to a value nothing matches while the control reports the choice
  took.

- **`--color-fg-accent`** — see **Changed**. The accent as ink or a boundary on
  the app's own surfaces, split out of `--color-brand-primary` because one token
  cannot serve both roles and reach AA in a dark theme.

- **`terp upgrade --check` reports how far an app's scaffolding trails its
  packages.** An app could sit on current libraries, seven-releases-old
  scaffolding and a third version in `node_modules` at once — still working
  around a slot restriction a later release lifted, briefed by a stale
  `AGENTS.md` from the narrower contract — with every gate green throughout. Two
  of those three records were already gated; the template ref was not, and no CLI
  module was aware it existed. It is a report and not a gate, because scaffolding
  legitimately lags a release: three shapes get three answers, and the up-to-date
  case is reported too, since when the packages are current nothing else in the
  toolchain mentions the scaffolding again.

- **`terp verify --only env-seams`** — a new check in every profile, and in the
  template's CI. It reports a declared variable that a compose `environment:`
  block overrides, naming the variable, the file, the services and which seam
  wins; and a `"resolvedBy": "container"` variable whose value is a loopback
  address. Both readings are of checked-in files, so it needs **no Docker
  daemon and not even the `docker` binary** (`docker compose config` is a worse
  oracle despite being daemon-free: it inlines `env_file` into `environment`,
  erasing the distinction being reported). One finding per variable with every
  affected service listed, never one per service — a shared backend anchor puts
  the same override on every service that merges it, and restating one fact six
  times with the recipe repeated buries what is actually wrong.

- **`"resolvedBy": host | container | browser` in `environment.schema.json`.** An
  address is resolved by exactly one party and one value cannot be right for two:
  `127.0.0.1:8000` is the API from a shell and the container's *own* loopback
  from inside the compose network. It is not derivable from a variable's name or
  type, which is why an app can follow the pattern the template appears to teach
  and still be wrong — `OIDC_REDIRECT_URI` is a legitimate `.env` forward
  precisely because the **browser** resolves it. The manifest now records the
  distinction so the check can enforce it instead of guessing. The framework
  reads the annotation from the manifest directly, so the check works on any
  Studio; the matching Studio release stops stripping it from its own view of the
  manifest and refuses an unrecognised value rather than silently opting the
  variable out of the loopback check.

- **`terp smoke`** — the workbench's backend boot chain, in-process, with no
  Docker daemon: migrate, seed, the API, and every one-shot the app added, in
  `depends_on` order against a throwaway SQLite file. It answers "is this my app
  or is this my environment?", which previously meant hand-assembling that chain
  by reading the topology out of `docker-compose.yml` and translating each
  container path and container address by hand. Both translations are read from
  the compose file, never guessed: a bind mount says what `/app/app` means here,
  and `http://api:8000` — a name that resolves only on the compose network — is
  pointed at the port the API was actually bound to. Services that are not the
  backend image are skipped (Postgres is replaced by SQLite; the Vite dev server
  says nothing about whether the backend boots), which is what removes the daemon
  requirement and lets it run in CI. `--plan` prints the translated chain without
  running it.

- **`terp guide environment`** — the two seams, the direction of precedence, the
  host/container/browser distinction, and what to do when a feature adds a
  variable. The generated AGENTS.md carries the rules and points here.

- **`.app.env.example` in the template.** `.app.env` does not exist in a fresh
  checkout and `env_file` is `required: false`, so its absence was invisible: all
  of local development ran on `.env` plus compose defaults, and the first time a
  value actually diverged was in a Studio-managed environment — the worst place
  to meet the precedence rule. `cp .app.env.example .app.env` makes the inner
  loop use the seam production uses.

## 0.6.1 — 2026-08-14

Friction reported from an app weighing — and then taking — the 0.6.0 upgrade:
the notes that are supposed to justify an upgrade could not be read until after
it, and the release's new rule was simultaneously over- and under-broad in ways
that only surfaced against a real schema graph.

### Fixed

- **`schemas_avoid_positional_tuples` now judges the wire shape, not the
  spelling — and reports every offence in one boot.** Three defects in the
  0.6.0 rule, found together:

  *The runtime half missed the exact shape it exists for.* Its walk over model
  annotations kept only bare classes, so a discriminated-union member — not
  `isinstance(_, type)` — stopped the walk dead, and a `prefixItems` field
  inside that member sailed through unflagged. The boot check now validates the
  **generated OpenAPI document itself**: whatever route a type takes into the
  contract — a union member, a type alias, a generic parameter, a custom
  `__get_pydantic_core_schema__` — its schema is in the document, and a
  positional array shape (`prefixItems`, or the list form of `items`) is
  refused there. That is also what this rule's runtime half was documented to
  do all along.

  *It refused variadic tuples, which are not positional.* `tuple[X, ...]` emits
  byte-identical JSON Schema to `list[X]` — it is the immutable spelling of a
  homogeneous sequence, the natural annotation for a frozen value object — so
  refusing it forced source rewrites with provably zero wire effect while the
  message asserted something false. Both halves now exempt it (the document
  check gets this for free: nothing positional is emitted); a fixed tuple
  nested *inside* one (`tuple[tuple[str, int], ...]`) is still refused.

  *The runtime half raised on the first offence.* An app with many offending
  fields was handed fix-one-reboot-repeat, once per field. One boot now names
  every offending location in a single error, so the whole cleanup is priced
  before the first edit.

- **The lockstep gate now covers the frontend half.** `platform-install` read
  only `metadata.distributions()` — backend wheels — so an app with
  `@terpjs/react-core` pinned a release behind `terp-core` passed the gate and
  the full profile green: a fresh CI install would build the frontend against a
  platform combination that was never released, with the gate as evidence. The
  changelog's "the gate enforces the lockstep" claim was, for an app,
  unenforced on the npm side. The check now also reads **every** app manifest
  that declares a `@terpjs/*` package (discovered, never a named list — the
  template ships pins in both `frontend/package.json` and
  `conformance/package.json`) plus the installed copy under `node_modules` when
  present, so repinning without reinstalling is caught too. `@terpjs/spec` is
  excluded on the same grounds as `terp-spec`: its own release cadence. The
  upgrade recipe's step 3 now names both manifests instead of only the frontend
  one.

- **`terp upgrade --check` now says how to read the *target's* notes, not the
  installed ones.** The release notes ship inside the terp-core wheel so that
  `terp guide changelog` answers offline — which also means the installed copy
  ends at the installed version and structurally cannot describe the release the
  upgrade recipe asks you to judge. Step 1 of the recipe said "read what
  changed" and pointed at that copy; on an app at 0.5.x with 0.6.0 available,
  the step was impossible at the exact moment it mattered, and the reader's only
  move was to go hunting for the repository. Step 1 now prints
  `uvx --from terp-cli==<target> terp guide changelog`: an ephemeral CLI
  resolved from the same index (terp-cli pins terp-core exactly, so the target's
  CHANGELOG comes with it) that prints the target's notes without touching the
  app's environment or its pins. `terp guide changelog` itself now states where
  its notes end and prints the same escape hatch, for the reader who starts
  there instead of at the upgrade check.

### Added

- **Every distribution now says where it comes from.** No terp-\* wheel carried
  `[project.urls]`, so "where do these packages come from" — the first question
  of the hunt above — was answerable only by searching. Every backend pyproject
  now declares `Repository` and `Changelog` URLs, so `pip show terp-core`
  answers it in one step; the npm packages already carried `repository`, and the
  release gate now holds both halves
  (`tests/architecture/test_release_versions.py`).

  Requires spec `0.24.0`.

## 0.6.0 — 2026-08-14

### Added

- **A schema field can no longer cross the wire as a positional tuple
  (`backend/schemas_avoid_positional_tuples`).** A tuple-annotated field serialises
  into the contract as an array whose element types are positional (`prefixItems`, or
  the list form of `items`), and client generators disagree on that shape — so an app
  that exposes a tuple anywhere in its API cannot type its own calls against its own
  API. The reason this earns a rule is the failure mode, not the frequency: the error
  surfaces at the *call site* as an opaque generic mismatch, nowhere near the field
  that caused it, naming two types that print identically unless error truncation is
  disabled. It is a one-line fix per field once you know, and an afternoon until you
  do. Compliant shapes are a nested schema with named fields (when the positions
  differ in meaning) or a homogeneous `list[...]` (when they do not).

  Two layers, and each catches what the other cannot. The build-time half
  (`terp.arch`) reads the annotation and follows a tuple through unions, containers
  and mapping values, so `list[tuple[str, str]]` is caught as readily as a bare one.
  The runtime half walks the composed route table at boot and refuses a positional
  array in the generated document — which also covers a tuple arriving through a type
  alias, a generic parameter, or a custom `__get_pydantic_core_schema__`, none of
  which a source scan can see. Scope is the API boundary only: a DTO, or any model
  used as a request body or response; a tuple in service-internal code is untouched.
  Requires spec `0.23.0`.

- **Route paths and params are checked at compile time, from generated types (ADR 0092).**
  0.5.10 closed half of this: `useRouteParam` stopped a typo'd param from silently reading
  `undefined` *at runtime*. The other half is why the ADR exists — the router is built at
  runtime from the module manifests, so TanStack's type registry is empty and **nothing**
  could check a route path or a param name; a typo'd path was a dead link that shipped
  green, against the platform's own line that a red typecheck means the app does not work.
  The manifests are static data, so the check is now generated from them:
  - `terp routes` (a `terp-routes` bin from `@terpjs/contract`) parses each
    `src/modules/<name>/module.tsx`, reads the `path` literals out of every
    `defineModuleManifest(...)`, and writes a **committed** `src/routes.gen.d.ts` that
    augments `TerpRouteTable` — deduped, sorted, LF-only, so a committed artifact diffs
    cleanly.
  - Three checked seams consume it: `useRouteParams("/records/:recordId")` (exact, per
    route), `useRouteParam(name)` (checked against every declared param name), and
    `useTerpNavigate()` (an undeclared path is a type error; a parameterised route requires
    its params, in the manifest's `:id` spelling, translated to the router's `$id`).
  - `routes-drift` gates it in every verify profile, ordered **before** the typecheck: a
    stale table otherwise reads as a pile of errors in the app's own screens when the real
    fault is one unregenerated artifact. `--check` re-renders and compares, so it needs no
    git, catches a hand-edit, and prints the command that fixes it. `terp dev` regenerates
    as a preflight beside the OpenAPI export.
  - Extraction fails closed: a `path` that is not a plain string literal is refused with
    its file and line, never skipped. A partial table is worse than none — it turns a real
    path into a type error and teaches authors to distrust the check.
  - Opt-in for an existing app: with no `routes` script wired, the preflight and the gate
    are no-op successes carrying the adoption hint (the shape `api-docs-drift` has for an
    uncommitted `docs/`), so upgrading the framework cannot break `terp dev` or turn a gate
    red. The template ships the script, the committed table and the CI step, so a new app
    is gated from its first commit.

  Two things this deliberately does not do. The table covers the app's own manifests only,
  so it never drifts because a dependency's internals changed; packaged-area screens (the
  admin area) read their params through an internal untyped helper, since an app that
  declares no params of its own must not fail on framework code it does not own. And the
  guarantee is itself gated — a compile-time assertion in the example app fails if the
  check ever stops being a check, because that failure is otherwise invisible.

## 0.5.10 — 2026-08-14

Friction reported from building registry and catalog modules on Terp — the
frontend batch. The common shape: the platform had the right opinion and made the
author work around it — a sanctioned component the contract refused, a singleton read
spelled as a one-element list, a normal state spelled as exception control flow, and a
whole class of routing mistakes no layer could turn red.

### Added

- **`useRouteParam` — the fail-closed route-param read (ADR 0092).** `buildAppRouter`
  realises routes at runtime from manifests, so TanStack's type registry is empty in
  every Terp app: no route path or param name is checked anywhere, and the idiomatic
  read was an unchecked cast — `useParams({ strict: false }) as { recordId?: string }`
  — carried by the framework's own admin detail screens. A typo silently yielded
  `undefined` and shipped green, against the platform's own "a red typecheck means the
  app does not work". `useRouteParam("recordId")` returns the declared param and throws
  a directive error for an undeclared name; both admin screens adopt it. The full fix —
  a committed, drift-gated `routes.gen.d.ts` in the `terp openapi` shape — is designed
  in ADR 0092 and lands separately.
- **`useRecord` — the singleton counterpart of `useResource`.** Every detail screen
  spelled its one record as a one-element collection (`list: async () =>
  [unwrap(await client.GET(...))]`, then `items[0]`) — including both packaged admin
  detail screens, now converted. `useRecord({ get }, deps)` returns
  `{ item, loading, error, cause, reload, mutate }`, implemented over `useResource` so
  the two state machines cannot drift. A `get` resolving `null` is a normal absent
  state, not an error — compose with `unwrapOptional`.
- **`unwrapOptional` — absence as data on the client.** `GET .../latest` answering 404
  is a normal state for a snapshot nobody published yet, but expressing it meant
  `try/catch` around `unwrap` filtering on `status === 404` at every call site.
  `unwrapOptional` returns the data, or `null` on a 404, and throws the same `ApiError`
  for every other failure — `BaseService.find` (0.5.9) beside `get`, answered for the
  client.
- **`DataView` rows carry their own state: `getRowTone`.** A validation-driven table
  could only express "this row is refused" as a Badge inside some column — the wrong
  altitude; the *row* is in that state, not one of its cells. `getRowTone={(row) =>
  tone | null}` tints the row/card with the tone's soft token (the exact tokens `Badge`
  uses, so the vocabulary stays one) and stamps `data-tone`; a toned row outranks the
  selection tint.

### Changed

- **`Card` is now allowed directly in `OverviewPage` / `DetailPage` body slots
  (`standard` layout contract).** The README called `Card` "the sanctioned visual
  separation between sections" while the contract refused it in every governed body
  slot — the two disagreed, and the workaround (wrap it in a `Stack`) cost one
  structure-free element. The allowlists now include it, and the previously
  undocumented nesting rule is stated where the contract lives: both halves govern the
  slot's **direct children only**; an allowed container's subtree is the app's to
  compose.
- **`InMemoryDataViewRepository.searchFields` is compile-checked against `getValue`.**
  A misspelled entry resolved to `undefined` for every row, so search silently never
  matched it — no error at any layer. The options are now generic over the field union:
  annotate `getValue`'s field parameter (`(row, field: keyof Ticket & string) =>
  row[field]`) and `searchFields` is checked at compile time (`NoInfer` keeps a typo
  from widening the union). An unannotated `getValue` keeps today's unchecked-`string`
  behavior, so no existing code changes. A runtime dead-field warning was considered
  and rejected: a legitimately optional field that is `undefined` for every current row
  is indistinguishable from a typo.

### Fixed

- **`NavLinkContext` / `useNavLink` are actually importable.** 0.5.4's changelog listed
  them as published, but they were never exported from the package barrel — an app
  could not import what the changelog promised. Exported, with `NavLinkRenderer`.
- **The `DataViewRepository` doc example compiles.** The JSDoc example omitted the
  required `getValue` option; it (and the quick-start) now show the annotated pattern
  that makes `searchFields` compile-checked.
- **`terp seed --seed` says what it is.** The help read as "override where the seed
  lives"; it is a *stage selector* — point it at any `callable(session)` the app
  exposes (`terp seed --seed app.demo:install`) to run only that stage. Help text and
  module docstring now say so; a workbench that already seeded the baseline never needs
  a second full pass.

## 0.5.9 — 2026-08-13

Friction reported from building a publish validator on Terp. All three fixes
share a shape: a platform default that is right for most code and slightly wrong for
code that **reports** rather than aborts — a validator owing its caller every reason at
once, and a route that judges a document instead of storing one. Each moves a guarantee
out of prose or absent code and into something the platform states and enforces.

### Added

- **`ErrorDetail` puts structured reasons in the error envelope.** An `AppError`'s
  `code` classifies the refusal; it cannot also classify each *reason* for it. A
  validator that reported three problems at once therefore flattened three stable
  codes and three document paths into one English `detail`, and the only way for a UI
  to highlight the field that failed was to substring-match prose — a contract nobody
  promised and every message edit breaks. `AppError(..., details=[ErrorDetail(code,
  loc, msg), ...])` now renders a `details` array beside `detail`, shaped like
  FastAPI's own 422 entries so a frontend handles both in one branch. Strictly
  additive: an error carrying no details renders exactly the three documented keys, so
  every existing client is unaffected.
- **`BaseService.find` resolves a row without raising.** Asking "does this id resolve
  *for this caller*?" was spelled `try: … get(…) … except NotFoundError: return None`,
  re-implemented in every service that composes a sibling — and an `except` that later
  grows to span two lookups starts swallowing the wrong one with no sign. `find`
  returns `Model | None` through the *same* `base_query` as `get`, so absence becomes
  data without widening what a caller may see; `get` is now `find(...)` plus the
  raise. Reach for `get` when absence ends the request, `find` when it is one input
  among several.
- **`@read_only` declares "unsafe verb, pure computation".** Terp derives write
  authority from the HTTP method, which is right for almost every route and blind to
  one: the handler that is a `POST` because its *input* is a body, not because it
  writes — validating a candidate document, previewing an import, costing a plan.
  Such a route was pure only by the absence of a write, a guarantee made of missing
  code that holds until an edit adds a line and that no rule and no reviewer is
  prompted to check. `terp.core.read_only` states the intent and both halves of the
  platform enforce it: the new `declared_read_only_routes_do_not_write` rule refuses a
  decorated handler that calls a mutating service method, and `create_app`'s read-only
  binder marks the request read-only so the `BaseService` chokepoint refuses a write
  the rule could not see statically. The same argument `append_only = True` answers for
  a table, answered for a route. Authorization is deliberately untouched — a decorated
  `POST` is still authorized at the write tier, because declaring purity narrows what
  the handler may do, never what the caller must hold.

## 0.5.8 — 2026-08-13

Friction reported from building two modules on Terp, all of the same shape: the
platform knew the answer and made the author find it. Every fix here moves a message
from diagnosis to prescription.

### Added

- **`append_only = True` on a service states that a table is immutable once written.**
  A ledger row, an immutable revision, a captured snapshot achieved immutability by
  *not mounting an update route* — a guarantee that lives in the absence of code and
  evaporates the day someone adds one, with nothing to review against. Declaring it
  puts the refusal at the write chokepoint instead: `update` / `delete` and any
  bespoke `_save` of an existing row fail closed with the uniform 409, whatever the
  route surface looks like. The wrong thing is no longer the easy thing.
- **`terp fmt` formats the files this change touched, not the whole tree.** `ruff
  format .` is the right formatter with the wrong blast radius: on a project whose
  history predates the current ruff version it rewrites files the change never
  touched, so the review diff arrives half signal and half churn and the author's only
  recourse is to `git checkout` each unrelated file — a manual step at exactly the
  moment they were automating one. `terp fmt` defaults to the git-changed set
  (modified, staged, untracked), takes `--check` for the CI shape, and keeps `--all`
  for the deliberate whole-tree pass. Outside a git work tree it formats nothing
  rather than everything.

### Changed

- **The write chokepoint dumps JSON-column fields in JSON mode.** A typed value object
  stored in a JSON column — the natural shape for a document a module validates once
  and stores whole — was dumped in pydantic's *python* mode, so a `UUID` / `datetime` /
  `Enum` inside it reached the JSON serializer as a Python object and died at `flush`
  with `TypeError: Object of type UUID is not JSON serializable`: a message naming
  neither the field, nor the column, nor the fix (a `PlainSerializer` annotation the
  guide never mentioned). The chokepoint knows the column types, so it now dumps
  exactly the JSON-backed fields in `json` mode and leaves every other column its
  native Python value.
- **`terp migrate make` answers both of its walls, in one paste.**
  Autogenerate needs a database at head to diff against, and the settings default is
  in-memory SQLite, so every module author meets this refusal once per module —
  forever, and the recipe was theirs to invent. It now prints the exact two commands
  that work against a throwaway file database (with the PowerShell spelling), names
  the label they passed, and points at `--no-autogenerate` for the hand-authored case.
  The *second* wall got the same treatment: the file database the first refusal sends
  you to is empty, therefore behind head, so `make` failed again — and answering with
  "run `terp migrate status`" would have made one intent cost three round trips. The
  behind-head error now leads with `upgrade` then `make`, spelled against the database
  URL the author is already using. Both recipes are in `terp guide migrations`, so an
  author who reads first meets neither.
- **`no_oversized_python_files` proposes a cut, not just a number.** Naming the cap
  leaves the expensive half — finding the seam — to the author, using information the
  checker already has: it parsed the file, so the connected components of its
  top-level definitions are free. The violation now names the largest group of
  definitions that nothing outside it references, which is a group that can move as a
  unit without leaving a dangling name behind. When a file's definitions all reference
  one another there is no honest seam, and the message stays the bare cap rather than
  inventing a cut that would produce two coupled files instead of one long one.
- **`module_dependency_graph_is_acyclic` reads real imports, not only declarations.**
  A cycle closed by an import whose `ModuleSpec(requires=...)` entry had not been added
  yet was invisible to the gate and surfaced at app startup as a circular-import
  traceback — which names files, not the design mistake, and arrives minutes after the
  edit that caused it. The graph is now declared edges *union* actual imports, so the
  cycle is reported the moment it is written; the message names the cycle path and
  offers an app-level contracts module as the place to lift the vocabulary the two
  modules disagree over.
- **`terp guide service` prices the cost of a pure validator.** A validator that needs
  a fact from another module's table is the common case, and with no pattern written
  down the tempting answer is to hand the validator a session — putting a read outside
  the chokepoint and making it untestable without a database. The guide now shows the
  constructor-threading shape: the calling service looks the fact up, the validator
  stays pure, and the sibling dependency is visible in the manifest as a declared edge.

## 0.5.7 — 2026-08-12

A seam for a feature that lives one layer up: Terp Studio's Themes settings screen
needs a file to write a chosen theme into, and until now there wasn't one.

### Added

- **The frontend starter ships an empty `theme.css` overlay, imported right after
  `@terpjs/contract`'s tokens.** Studio applies a theme to a scaffolded project by
  overwriting one file with a `:root { --token: value; ... }` block; without a
  dedicated file, applying a theme meant hand-editing `main.tsx` or inventing a
  per-project convention. `theme.css` starts empty — the project renders with the
  framework's default tokens until a theme is applied — and only ever redefines the
  tokens a theme customises, so the normal CSS cascade covers everything else. Hand
  edits are safe: Studio only applies a theme when the workspace has no uncommitted
  changes, and the change lands as a normal, reviewable edit, never an auto-commit —
  but they are overwritten the next time a theme is applied.

## 0.5.6 — 2026-08-12

Deployments get a database they can choose, and four silences get a voice. The thread
running through it: the platform already knew the thing, and only said it somewhere
nobody was standing — or, in three cases, said nothing at all until an app hit it.

### Added

- **The production profile reads `DATABASE_URL` from a seam.** It was hardcoded to the
  bundled `db` sidecar, so the only supported topology was the one the profile shipped
  with, and a client who already operates PostgreSQL — a cluster, a DBA, a managed cloud
  database with its own backup and DR regime — had to fork the profile, which moves a
  deployment concern into application source and diverges forever. One line changes:
  `DATABASE_URL: ${DATABASE_URL:-postgresql+psycopg://…@db:5432/…}`. Unset is
  byte-identical to before (`docker compose up` by hand still works with nothing else
  configured); set points the app at any PostgreSQL, and an override drops the
  then-unused sidecar. `POSTGRES_PASSWORD` keeps its fail-fast `:?` guard where it
  belongs — on the `db` service — so a bundled deployment still refuses to start without
  it. Pinned in both the template and the example profile by
  `tests/architecture/test_prod_profile.py`.
- **Production says out loud when idempotency is per worker.** A per-instance store is
  *correct* for a single production instance, so refusing it outright would break a
  deployment that is not wrong — but its absence was silent, and the failure when the
  assumption stops holding is the worst kind: scaling to a second replica turns "this
  mutation runs once" into "once per worker a retry happens to land on", with no error,
  no failed request, and nothing connecting the duplicate rows back to the `--scale` that
  caused them. Boot now states the property it is actually running with and names
  `create_app(require_shared_idempotency_store=True)` as the flag that turns it into a
  refusal. A deployment that already holds the guarantee is not nagged, and local runs
  say nothing.
- **`terp_audit`, the test seam events already had.** A service-level test asserting on a
  durable audit trail found `select(AuditEvent)` returning `[]` — the default sink only
  logs, so nothing was ever written, and *an assertion about an empty result passes*. The
  test reported that audit worked; what it had established was that no sink was
  installed. `terp_audit` (typed `InstallAudit`, the twin of `InstallEvents`) closes the
  asymmetry, and `terp guide testing` now says what an empty audit assertion actually
  proves.
- **`terp guide soft-delete`.** `OwnedMixin` has `ownership` and `TenantScopedMixin` has
  `tenancy`; the third trait had no topic at all, so its rules were only findable after
  you had already made the mistake.

### Fixed

- **`terp migrate make` no longer answers the first question in raw Alembic.** `terp new
  module x` then `terp migrate make x` is the documented workflow, and on the settings
  default (in-memory SQLite) it failed in a 25-line traceback ending in "Target database
  is not up to date" — which names neither the cause nor the fix, and never says
  `DATABASE_URL`. Authoring a revision is a script-tree job, but *autogenerating* one
  diffs the live database; the stateful-command set is now conditional, so
  `make --no-autogenerate` still works with no database configured while the default
  gets the same readable refusal `upgrade` and `check` already give. A
  configured-but-behind database gets `DatabaseBehindForAutogenerateError`, raised in the
  orchestrator so a direct `terp.migrations.make` caller (Studio) gets it too.
- **`SoftDeleteMixin` stops telling you to write the filter the gate refuses.** Its
  docstring still said core installs no global filter and "the caller filters
  `deleted_at IS NULL` explicitly" — true when the trait was written, false since
  `apply_row_scope` took the filter over, and the worst kind of stale: an agent composing
  the mixin reads the mixin, and this one sent it to hand-write the exact predicate
  `no_manual_scope_filtering` refuses. A test pins the docstring to the behaviour
  asserted in the same file.
- **`@terpjs/conformance` now publishes compiled JavaScript.** It exported `./src/index.ts`
  like its siblings, but unlike them it is loaded by Playwright's runner from inside
  `node_modules`, where Node refuses to strip types at all — so an installing app got
  "No tests found" while this repo, whose own suite imports `../src`, saw nothing wrong.
  `prepack` builds the artifact and CI asserts it exists.
- **A generated app's CI generates its typed client before type-checking.** The client is a
  build artifact and git-ignored, so a fresh checkout has none; Vite erases type-only
  imports, so `build` passed and only `tsc` failed — invisible on the blank scaffold and a
  permanent failure the moment a module first calls the API.
- **The lockstep ratchet reads every template manifest, not one named path.** The
  conformance suite pins `@terpjs/conformance` in a second `package.json.jinja` that no
  test looked at; it sat four releases stale. Manifests are now discovered, and a test
  asserts the discovery is not quietly empty.

## 0.5.5 — 2026-08-11

A CLI that can answer "which Terp is this?", a gate that refuses to answer anything when
the install is incoherent, and a release pipeline that can no longer half-publish. The
theme is the same in all three: the platform knew something and only said it where nobody
was listening.

### Added

- **`terp --version`.** Reports the whole lockstep set, not one number — every installed
  `terp-*` distribution, discovered from the environment rather than a hand-kept list, and
  any package that disagrees named with the fix. Terp is pinned by hand across two
  manifests, so the natural failure is a forgotten pin leaving one package a release
  behind, and until now nothing detected it.
- **`terp guide changelog`.** This file, from an installed app: an upgrade you cannot read
  about is one you will not take.
- **`terp upgrade --check`.** Whether a newer Terp exists, without editing a manifest to
  find out.
- **`terp inspect capabilities` reports each capability's version**, so a mixed install is
  visible from the surface that lists what is installed.
- **`platform-install` check in every `terp verify` profile.** A mixed set is a forgotten
  pin, not a supported combination, so a gate run against it proves nothing in either
  direction — a green is not evidence and a red may belong to the mismatch. `terp
  --version` had warned about this since earlier in this release; a warning inside a
  command nobody runs before shipping is not a control. It now refuses, first, and the
  generated project's CI runs the same check before spending the gate.
- **`forwarded_filters_are_declared`.** A filter forwarded to a service that never
  declared it silently returned unfiltered rows. Enforced at runtime *and* build time.

### Fixed

- **A read filter named but valued `None` no longer skips its own declaration check.** The
  name was checked after the value, so the fail-open path was reachable with an empty
  filter.
- **The release can no longer publish to one registry and not the other.** PyPI and npm
  are both immutable, so a version only one accepted can neither be completed nor
  withdrawn — it is burned while still being pinnable, and a lockstep release burns it for
  all sixteen distributions at once. `publish-npm` now runs after `publish-pypi`, the leg
  that builds an artifact and can therefore fail on one, so a rejection leaves nothing
  published and the version free to re-cut. The PyPI publisher pin also moved forward: it
  was frozen at a digest whose bundled twine rejects the metadata today's build backend
  emits, which is exactly how `terp-spec` 0.21.0 was lost.
- **The backend build contexts carry the files the packages force-include.** `terp-core`
  force-includes the repo-root `CHANGELOG.md` (so `terp guide changelog` works from an
  installed app), which fails the image build outright in a context that copies only
  `packages/`. Nothing local catches this: neither the gate nor CI's gate job builds a
  wheel.

## 0.5.4 — 2026-07-31

Five findings from the first app to build real screens on the frontend surface, plus the
tooling half of 0.5.3's isolation story. Every one of them was silent: a documented route
that never matched, a link that reloaded the page, an envelope field CI keys off that was
never a count, a guide teaching an API that does not compile, and a green strict run that
proved less than it looked like.

### Added

- **`--terp-report-runtime-installs`.** Strict isolation resets *before* fixtures run, so
  an autouse installer in a project's own `conftest.py` hands every test a runtime it
  never asked for and a strict run agrees every time — the blind spot 0.5.3 could only
  warn about in prose. The flag compares the state each test starts from with the state
  it ends with and reports, per seam, the tests that installed it. Read the shape of the
  answer: one or two test ids under a seam is a test installing what it needs; every id
  in a package under one seam is a fixture installing it for them.
- **`routerPath()` (`@terpjs/react-core`).** The route spelling the contract documents
  (`/things/:id`) now mounts, alongside TanStack's own `$id`.
- **`NavLinkContext` / `useNavLink()` (`@terpjs/react-core`).** Published by
  `buildAppRouter`, so framework chrome can link through the router.

### Changed

- **`Breadcrumbs` and `HubCard` link through the router by default.** They previously
  emitted a raw `<a href>` — the construct the boundary lint refuses in module code — so
  every crumb click was a full page reload. Passing `renderLink` still overrides; outside
  a Terp router the anchor remains the fallback.
- **`Badge` takes its text as children**, the way every other component in the catalog
  does. `label` keeps working; the two are mutually exclusive in the type.
- **The boundary lint's machine envelope states the verdict** (`"ok": true | false`).
  `terp_findings` was always a *format version* (ADR 0083), but a field named like a
  count, sitting next to `findings`, was read as one by every first reader — including
  CI. The version stays; the answer is now next to it.
- **`terp guide dataview` teaches the real API.** Three of its lines did not compile
  (`InMemoryDataViewRepository` options, a `keyField` prop that never existed, column
  keys). The guide's snippets are now a typechecked `.tsx` fixture pinned to the guide
  text by a test, so neither half can move without the other.
- **`@terpjs/contract`'s `ModuleRoute.path` documents the translation** each adapter
  performs, instead of an example that only worked in one of them.

## 0.5.3 — 2026-07-31

Four findings from the first app to adopt 0.5.2's shipped test isolation, fixed where
they belong: three in the isolation story itself, one in `terp migrate`.

### Added

- **Strict test isolation (`terp_strict_isolation`).** Snapshot-and-restore is faithful,
  and that is its blind spot: a runtime installed *before* the first test — a stray
  `import app.main` at collection time, a module-scope `create_app()` — is part of the
  snapshot, so it is restored before every test and covers every test equally. The suite
  stays green together and red alone, and 0.5.2's autouse fixture could not see it,
  because nothing had leaked. Set `terp_strict_isolation = true` (or pass
  `--terp-strict-isolation`) and the snapshot is followed by a reset: every test starts
  from the platform baseline, so a test that only ever passed on ambient state fails
  where it stands. It is opt-in because a suite may *deliberately* compose once at
  import, and the platform does not break that under anyone; new projects from the
  template start with it on, and the framework now runs its own suites that way.

### Changed

- **`terp_events` carries a real signature.** The fixture that exists so an app never
  has to import the non-public `configure_events` was handing back a
  `Callable[..., None]` wrapper typed `(catalog: object, *, dispatcher: object | None)`
  — no completion, and no type error for the wrong catalog. It now *is*
  `configure_events`, typed as the exported `InstallEvents` protocol
  (`EventCatalog`, `EventDispatcher | None`), so the app pays nothing for the
  indirection. Annotate the fixture parameter `InstallEvents`.

- **`terp migrate` refuses an in-memory database.** With no `DATABASE_URL` configured,
  the settings default is in-memory SQLite — so `terp migrate upgrade` printed
  `upgraded: [...]` against a database that ceased to exist when the process did, and
  `terp migrate check`, one line later in the same shell, reported the app behind its
  code. Both outputs were true; the pair was actively misleading, which is worse than
  either failure alone. The stateful commands (`upgrade`, `downgrade`, `stamp`,
  `status`, `check`, `adopt-schemas`, `grant-runtime`) now refuse an in-memory URL —
  any spelling of it — and name the fix. The script-tree half (`make`, `merge`,
  `heads`, `upgrade --sql`) never needed a database and is unaffected.

- **`terp guide testing` leads with what you must still do yourself.** The topic opened
  with "you get isolation for free — no conftest.py line, no opt-in" and only reached
  "isolation does not *install* a runtime your test needs" in the fourth bullet. That
  distinction is the entire migration, and the headline read as "delete your conftest".
  Inverted, with a per-seam table (all six: restored automatically vs installed by you).

## 0.5.2 — 2026-07-31

Four things an app could get wrong with no failure to look at. A declaration that
reality does not back, a reality no declaration mentions, and a test suite whose green
depends on collection order all share one shape: nothing breaks, so nobody looks. This
release turns each of them into a refusal at the earliest moment the answer is complete.

### Added

- **Process-global runtime isolation ships with the platform.** `terp-core` now
  registers a pytest plugin (`terp.core.testing`, under `pytest11`), so every app gets
  the `terp_runtime_isolation` autouse fixture without a `conftest.py` line — plus
  `terp_events` (switch the bus on for one test) and `terp_default_runtime` (state the
  baseline instead of inheriting it). `create_app` installs six runtimes into process
  globals, and in a test process the last app composed is still installed when the next
  test runs: a unit test against a bare engine inherits a durable audit sink, and a test
  asserting an event was emitted can pass only because an earlier import configured the
  bus. The framework had always carried the fixture in its own repo-root `conftest.py`
  and never shipped it, so every app had to first meet the hazard as a suite that passes
  together and fails alone. The fixture snapshots and restores rather than resetting, so
  an existing suite pays nothing. Seams register themselves
  (`terp.core.runtime`), and the gate holds the registry against the kernel's own
  `reset_*_runtime` functions so a seventh seam cannot be added and quietly left out.

- **A declaration no base reads is refused** — at class definition (`TypeError`) and
  again at boot (`BootError`). A service that sets `event_map` but forgot to inherit
  `EventEmittingService` is real, correct, reviewed, and does nothing. A base names what
  it consumes (`consumes_declarations`); the kernel needs no knowledge of any
  capability's declaration to spot an inert one. The boot check is not redundant with
  the class check: `__init_subclass__` can only compare against the bases imported so
  far, and "forgot to inherit the base" is usually "never imported the capability", so
  boot is the first point where the answer is complete.

- **A subscription with no handler is refused at boot.** `ModuleSpec.subscribes` says
  the module reacts to an event, while the handler registers as a side effect of
  importing its file. Forget that import — the most ordinary refactor there is — and the
  manifest keeps claiming the subscription while the module hears nothing: no error, no
  log line, just work that never happens. The event-bus registry now reports what it is
  listening for, and `create_app` refuses a claim nothing backs.

- **`backend/emitted_events_are_declared`** (Terp Standard 0.20.0) — a module emits only
  the events its `ModuleSpec` declares. The `emits` list is the module's published
  contract: what the control plane validates, what an operator reads, what another team
  subscribes against. An undeclared emit makes it quietly untrue — the event really does
  go out. Build-time only by recorded decision: an emit call carries no module identity,
  so only the source layout knows which manifest owed the declaration.

### Fixed

- **`terp guide events` names its own package.** The recipe used `EventEmittingService`
  and `LifecycleEventMap` without saying they live in a separate distribution; it now
  gives the line (`uv add terp-cap-eventbus`). It also shows the compliant *conditional*
  emit — the lifecycle map only answers "every write of this shape emits this event",
  and with no shape written down for a state transition the tempting move is to emit
  from a router or a task, outside the write's transaction. Extend `_after_write`, where
  the map already lives.

- **Coverage is measured from process start.** `pytest --cov` instruments after pytest
  has loaded its `pytest11` entry-point plugins, so the kernel imported by terp-core's
  new testing plugin ran untraced and the gate read 89 %. The gate now runs
  `coverage run -m pytest`, and the plugin keeps its own `terp.core` imports inside the
  fixtures so it is never the thing that forces the issue.

- **Pinned spec: 0.20.0**, which catalogs `emitted_events_are_declared`.

## 0.5.1 — 2026-07-30

### Fixed

- **`terp verify` reads the libc gate npm installs by.** The `node_modules` platform
  diagnosis matched a lockfile entry on `os` and `cpu` only. A Linux bundler ships a
  `-gnu` *and* a `-musl` binding for the same os/cpu and npm installs exactly one, so on
  a glibc container the musl packages read as absent and the diagnosis failed all three
  frontend checks on a perfectly healthy tree — before the real command ran, so it also
  hid whatever the truth was, and its prescribed `npm ci` could never clear it. An entry
  constrained to the other flavour is now absent by design, like any other
  foreign-platform entry. A check that cries wolf is worse than no check.

## 0.5.0 — 2026-07-30

Modules get a declared way to depend on each other, machines get a credential of their
own, and least privilege gets cheaper than widening a role. Three questions an app used
to answer by hand — "may this module import that one?", "is this caller a person?",
"how do I grant one permission?" — become platform answers with a check behind them.

### Added

- **A module may declare a dependency on a sibling** (ADR 0087). `ModuleSpec.requires`
  gains its second, larger meaning: the exhaustive list of siblings this module may
  import. An undeclared sibling import stays refused
  (`backend/no_cross_module_imports`); a declared one is allowed, but only into the
  dependency's public surface (`backend/cross_module_imports_use_public_surface`) and
  only if the graph stays acyclic (`backend/module_dependency_graph_is_acyclic`, also
  refused at boot). The alternative was what every real app does instead: a
  hand-rolled seam per edge, invisible to review.
- **A machine is a first-class subject kind** (ADR 0088). Service accounts get a signed
  `kind` claim and a client-credentials grant at `POST /token`, so which store answers
  a token is decided by what the credential *is* rather than by lookup order. Machine
  tokens are revocable on the same epoch mechanism as user sessions, and a credential
  carries an end date by default.
- **`terp grant`** (ADR 0089) — grant, list and revoke a permission by the name an
  operator already uses (an email, a service-account name), validated against the app's
  own catalog and written through the audited service. A grant below the permission's
  minimum role warns loudly instead of storing a row that can never fire.
- **`terp inspect capabilities`** — the adoptable-capability surface, marked with what
  this app already has and what one `uv add` would add. The registry is pinned against
  the real packages, so it cannot drift.
- **Declared request-scoped filters and sorts on `BaseService`** — a service names the
  columns a caller may narrow or order a read by, and the comparison each one permits.
  Anything undeclared is refused rather than ignored, and no filter can widen past the
  service's own scoping.
- **`backend/table_ownership_is_not_split`** (ADR 0090) — a table's model and the
  migration that creates it must live in the same package. Split them and per-package
  scoping hides the table from *both* histories, so drift detection goes quiet on a
  table nobody migrates.
- **`terp guide permissions`** — when to reach for a permission instead of a role.

### Fixed

- **`terp verify` names the cause when `node_modules` came from another platform.** The
  gate died with a raw Node stack naming neither cause nor fix; the lockfile already
  records which optional binary belongs on which platform, so the diagnosis is exact.
- **The production nginx `/api` upstream is substituted at start-up**, so one image
  serves both compose (service name) and a runtime that co-locates the containers in
  one pod (localhost).
- **The 100 % coverage bar is restored.** Coverage only ran in CI, so a batch of work
  accumulated 35 uncovered lines. Two of them turned out to be unreachable guards and
  were removed rather than pragma'd.

### Changed

- **Pinned spec: 0.19.0**, which catalogs the three dependency rules and the owning-package rule.
- **The advertised platform surface is drift-proof** — what the docs claim Terp offers
  is checked against what it ships.

## 0.4.0 — 2026-07-29

A wrong database schema stops being a silent failure. A migration history that was
rewritten rather than extended is refused at build time, a database holding a revision
the code no longer defines is refused at boot, and every generated app gets that boot
guard instead of only the example app.

### Added

- **`backend/migration_history_is_intact`** — a migration history must be one unbroken
  chain from a single first revision, with every revision reachable from it. A deleted
  or renamed parent, a second baseline, and a closed cycle each strand every database
  that applied the old chain, while a database rebuilt from the rewritten history stays
  perfectly consistent with the models — so no drift check can see it.
- **`assert_no_orphaned_revisions`** — the runtime half: an app refuses to serve against
  a database holding a revision the code no longer defines, and reports that distinctly
  from "behind on migrations", because the two need opposite fixes.

### Fixed

- **Generated apps install the migration boot guard.** `migration_check` was wired into
  the example app only, so a rendered project served against a wrong schema until the
  first request that touched the affected table.
- **`terp check` is scoped to the app package** instead of also walking vendored and
  tooling directories.
- **Generated projects pin LF line endings.** On a Windows checkout Git rewrote every
  container-written file to CRLF, turning a real 281/7 change into a 948/674 commit and
  defeating review-by-diff and `git blame`.
- **Self-naming enum members are no longer flagged as hardcoded credentials.**

### Changed

- **Pinned spec: 0.18.0**, whose migration-history rule requires a real baseline.
- **One vitest major across the whole workspace**, and the high-severity frontend
  advisories are cleared.

## 0.3.0 — 2026-07-27

The Terp Standard becomes a dependency you install rather than a repository you
clone, and the deep-import rule starts guarding the scope the packages are
actually published under.

### Fixed

- **`frontend/no-deep-imports` refuses the published scope.** The rule only ever
  matched `@terp/*/src/*` and `@terp/*/dist/*`, so from the moment the frontend
  packages were renamed to `@terpjs/*` an
  `import x from "@terpjs/react-core/src/…"` walked straight past the one rule
  meant to stop it. Deep imports of the published packages are refused again.

### Changed

- **The Terp Standard is consumed as a published package** (ADR 0086). The
  backend resolves `terp-spec` from PyPI and the boundary lint resolves
  `@terpjs/spec` from npm, both pinned by version instead of a git tag — no
  `[tool.uv.sources]` entry and no `github:` dependency. `test_repo_split_readiness`
  now proves both lockfiles resolved the pinned release from a registry, and
  the two ecosystems may not drift apart.
- **Pinned spec: 0.16.0**, which records every rule's enforcing tool under the
  `@terpjs/*` scope the packages publish under.

## 0.2.0 — 2026-07-27

Second release: the enforcement harness grows fifteen rules, and the frontend
stops leaking the host's chrome and locale into a themed app.

### Added

- **Fifteen new architecture rules in `terp.arch`**, each catalog-attributed to the
  Terp Standard and each shipping its `uv run terp guide <rule>` fix recipe:
  - *Time* — `no_naive_datetime` (a naive `datetime` is a silent bug in a
    multi-region app) and `datetime_columns_are_timezone_aware` (a column that
    drops the offset loses the fact permanently).
  - *Optimistic concurrency* — `update_schemas_inherit_base_update_schema` and
    `no_manual_version_assignment`, closing the two ways an app can bypass the
    lost-update guard.
  - *Query correctness* — `offset_queries_declare_ordering` (an unordered
    `OFFSET` silently repeats and skips rows across pages) and
    `path_id_params_are_uuid`.
  - *Migrations* — `alembic_downgrades_not_empty`, so a downgrade path is real
    rather than a stub that pretends to roll back.
  - *Source hygiene* — `no_print`, `no_star_imports`, `no_eval_or_exec`,
    `no_blocking_sleep`, `no_mutable_default_args`, `no_todo_fixme`,
    `no_empty_tests` and `no_oversized_python_files`.

### Changed

- **Terp Standard pinned to v0.14.0** (from v0.13.0) in both consumers — the
  `terp-spec` distribution and `@terpjs/eslint-boundaries` — with the
  `SPEC_VERSION` constants moved in lockstep.
- **npm publishing now uses Trusted Publishing (OIDC)**; the long-lived
  `NPM_TOKEN` secret is gone from the release pipeline.

### Fixed

- **Native browser chrome now follows the token palette.** `color-scheme` is
  declared for both themes, so the `<select>` option popup, natively-drawn
  scrollbars and text carets stop rendering light chrome inside a dark app;
  scrollbars are themed to match.
- **Rows-per-page is a themed menu, not a native `<select>`** — the one control
  in `DataView` that still opened OS-drawn chrome.
- **A stray horizontal scrollbar in `DataViewTable`**, caused by the column
  resize handle being offset past the table's own edge.

### Upgrading from 0.1.0

The fifteen new rules apply to your app the moment you bump. Expect
`uv run terp check` to report findings that 0.1.0 never looked for — each names
the file, the line and the fix recipe. Under 0.x this ships as a minor bump, but
budget it as real migration work rather than a drop-in upgrade.

## 0.1.0 — 2026-07-23

First tagged release of the platform: the secure-by-default backend kernel
(`terp.core`), the base-profile + opt-in capabilities, the `terp.arch` enforcement
harness, the `terp` CLI, packaged per-package Alembic migrations, the frontend contract
(`@terp/contract`) and the first frontend stack (`@terp/react-core` + boundary lint +
conformance suite), the copier client template, the Docker dev workbench, and the
production deployment profile (multi-stage wheel images + hardened compose profile +
`docs/DEPLOYMENT.md`). See ADRs 0001–0082, including the new `terp-cap-redis` shared-store adapters for Redis-backed idempotency, throttling, and cache state.

Late additions on that line:

- **Background jobs preserve row ownership.** The ownership architecture rule
  now rejects a job-bearing app module whose declared CRUD service model omits
  `OwnedMixin`, and `create_app` refuses the same shape at composition. A system
  actor remains an audit identity, not blanket cross-owner maintenance authority;
  such workflows stop for a reviewed maintenance capability instead of deleting
  the owner gate.
- **Centralized first-run frontend design system.** `@terp/react-core` now owns
  stable control typography and intrinsic button sizing, icon-only themed
  preference menus, body-portaled/clamped overlays, normalized number inputs,
  compact page headers, equal-track `HubCard`s, and record-labelled DataView
  navigation. `AppShell` now has a home-linked brand, fixed-size collapsed icon
  slots, a scrollbar-free rail, and a scroll-locked/focus-contained mobile
  drawer; its `renderLink` receives an additive third context argument with the
  framework-owned expanded/collapsed styles (existing two-argument callbacks
  remain valid), and `renderBrandLink` is optional. Packaged users/groups admin
  now follows overview -> dedicated create/detail routes with breadcrumbs,
  page actions and confirmation-gated destructive changes. Nested `HubPage`s
  accept `parents`; the inherited `breadcrumbs` prop remains a compatibility
  alias.
- **`terp verify` — the one-command gate over declared profiles.** The project's
  whole verification surface as data: `--profile quick` (static enforcement:
  architecture gate, boundary lint, typecheck), `full` (the merge bar: + backend
  tests, the delegated AppSec baseline, the production build — exactly the
  template CI's blocking checks), `release` (+ API-docs drift, black-box
  conformance). `--list` prints the manifest a driving tool configures its gate
  from (id, category, command, input scope per check); `--only <check>` runs a
  subset (the change-scoped rerun seam); `--format json` emits the `terp_verify`
  envelope with every Terp Standard check report the checks published carried
  structurally.
- **Check reports (Terp Standard v0.7.0, `app-check-report.schema.json`).**
  `terp check --format check-report` and `terp-boundaries-lint --format
  check-report` emit the spec's self-describing check report — the certified
  `spec_version`, the checker identity, the run verdict, the evaluated-rule
  inventory as catalog ids, and findings in the finding format's shape
  (`fix_hint` = the `terp guide` recipe) — so a consumer joins per-rule verdicts
  to the catalog through one contract on both surfaces. The legacy
  `--format json` report and `terp_findings` envelope keep their published
  shapes; the certified spec version is a build-time constant
  (`terp.arch.SPEC_VERSION`, `SPEC_VERSION` in `@terp/eslint-boundaries`) held
  equal to the pinned spec release by the framework gate.
- **App-declared environment variables.** Every app ships an
  `environment.schema.json` manifest (empty by default) declaring the run-time
  variables it reads beyond the platform-owned set; both compose profiles
  forward the declared keys through one optional `env_file` seam (`.app.env`,
  `required: false`, gitignored/dockerignored). Deploy pipelines render exactly
  the declared keys — undeclared variables stay impossible, secret-marked ones
  stay out of plain records. Guarded by `test_prod_profile.py` /
  `test_compose_workbench.py`.
- **Per-rule verdicts are joinable to the Terp Standard (ADR 0083).**
  `terp check --format json` now publishes `rules` — the evaluated-rule
  inventory that matches the execution mode (the live registry; the budget
  ratchet only when a budget was supplied) — so a driving tool (the Studio's
  spec matrix) can join verdicts to catalog ids without ever claiming "pass"
  for a rule the pinned toolchain never ran. On the frontend, the new
  `terp-boundaries-lint` bin (the analog of `terp check --format json`)
  replaces the `eslint . && terp-boundaries-budget` chain: it runs the app's
  own ESLint config **and** the escape-hatch budget ratchet in one command
  (both halves always run — drift can no longer hide behind a failing lint)
  and publishes one findings envelope on stdout — the evaluated inventory
  (`catalogRuleIds()`), a `not_applicable` list for opt-in rules the app has
  not enabled (`frontend/layout-contract` without a checked-in
  `layout-contract.json`), findings attributed to stack-neutral catalog ids
  via `catalogRuleId` (budget drift as `frontend/escape-hatch`), and an
  `unattributed` bucket that is surfaced, never dropped — while the human
  report stays on stderr. `terp-boundaries-budget --format json` emits the
  same envelope standalone. The template and example lint script is now
  `terp-boundaries-lint`.

- **The two-layer doctrine is classified per rule (ADR 0084, Terp Standard
  v0.5.0).** Every catalog entry now carries a mandatory, machine-checked
  `runtime.applicability` (`required` / `not-applicable` / `deferred`): 21
  rules declare their fail-closed runtime control (15 controls that already
  existed — the write-chokepoint strip, the session re-scope, the boot
  validators, the catalog chokepoints — are now *declared* instead of
  folklore), 31 source-form rules are exempt with per-rule rationales, and 6
  known seam gaps are explicit `deferred` entries (including pagination and
  the missing-migration-history case, whose previously declared "runtime
  halves" did not actually refuse those violations). Tests fail closed on a
  missing, contradictory, or unresolvable classification, and the blanket
  "every rule has a runtime half" wording is retired from the platform docs.
  The spec repository's CI gains a `certify-against-reference` job that runs
  this repo's parity + corpus certification against every candidate spec
  change, closing the pinned-release adoption gap from the other side.

- **The Terp Standard's AppSec scope is explicit and the generic baseline is
  enforced (ADR 0085).** The catalog claims Terp-specific secure-architecture
  rules, not complete application security: generic vulnerability classes a
  stock analyzer detects well (command injection, unsafe deserialization,
  weak crypto randomness) are delegated to the mandatory ruff-bandit (`S`)
  baseline the platform repo already runs — and generated projects now
  inherit it (template `pyproject.toml` config + blocking CI step + an
  in-project ratchet that parses the stanza and pins the CI step), with
  `tests/guardrails/test_appsec_baseline.py` holding the delegation in place
  fail-closed and the template-acceptance job running the baseline on
  rendered output. Classes no stock analyzer detects (path traversal,
  secrets in logs, browser-storage auth material) stay addressed
  constructively, never claimed as detected. Baseline findings stay
  tool-attributed, never mapped to catalog ids.
