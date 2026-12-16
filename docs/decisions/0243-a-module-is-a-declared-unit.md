# 0243 — A module is a declared unit

- **Status:** Proposed.
- **Date:** 2026-12-14.
- **Relates:** proposes an amendment to [ADR 0002](0002-control-plane-and-auditable-module-authority.md)
  on how the app divides its control plane into files. Extends the operation sets of
  [ADR 0126](0126-a-capability-publishes-its-operation-set.md) and the division between
  template and app in [ADR 0130](0130-an-apps-own-operations-live-outside-the-template-catalog.md).
  Keeps the one-way edges of [ADR 0087](0087-declared-module-dependency-edges.md)
  and the single history per table of [ADR 0090](0090-a-table-has-one-owning-history.md).

## Context

Take `notes` out of the example app. Which files go with it? What changes in the files
that stay? Who still expects to hear that a note was created?

The two directories are easy to find. `terp new module` writes `app/modules/<name>/` and,
for a module with a frontend, `frontend/src/modules/<name>/`. It writes
`tests/<name>/` too. A flat `tests/test_notes_api.py` counts just as well
([ADR 0119](0119-a-module-owes-tests-and-the-standard-recognises-two-places-to-keep-them.md)).
The author still adds the module to the list in `app/main.py` and makes the first migration.
Until it is listed the backend serves none of its routes.[^scaffold]

There are about ten more places to look. In the example, `control_plane/` has
`operations.py`, `permissions.py`, `events.py`, `jobs.py` and `schedules.py`. The notes router
imports its operations and its delete permission from the first two. The service emits an
event from the third. Both `tasks` and a handler outside either module subscribe to it.
That second handler queues webhook deliveries.[^notes]

The translations are in `frontend/i18n.json`. An opt-out counts against the app's or the
frontend's `escape-hatch-budget.json`. The module leaves entries in `authz-surface.json`
and in generated files such as `openapi.json` and `frontend/src/routes.gen.d.ts`.[^shared]
The JSON from `terp inspect control-plane` shows the subscriptions of each module
supplied with `--module`. `terp inspect schema` shows tables and foreign keys. The person
moving the module still has to put the whole list together by hand.[^views]

**The app owns the authority by design.** Under ADR 0002 a module “may not define
roles, mint permission strings, invent event names”. A reviewer can read the declarations
in one place. Two agents adding unrelated modules can also end up editing the same lines.
ADR 0130 already keeps `copier update` from overwriting a generated app's operations.
All its modules still share `control_plane/app_operations.py`. Editing the template's
catalog for each new module would undo that protection.[^template]

The policy rule looks up names in just `control_plane/permissions.py`. The operations rule
checks the form of a reference and already searches the directory for strict coverage.
Neither tells us which module a declaration belongs to.[^rules] A capability publishes
its operations as a set. Jobs have no corresponding `*_JOBS` set. The example folds in
`*WEBHOOKS_OPERATIONS` but names `WEBHOOK_DELIVER` by hand.[^jobs]

**The checks catch a clash once the modules are together.** Boot refuses a repeated
module or capability name, which also protects the route prefix `/api/v1/<name>`. The catalogs
refuse duplicate operation ids and permission, event, job and schedule names as they are
built. Migration discovery takes an app module's label from its directory and refuses a
repeated label.[^duplicates] Two apps can pass separately and fail on the first attempt
to compose them.

A module can claim a permission explicitly. Its dotted prefix is still “a convention no
gate enforces”. A table has an owning history and no required prefix. The table that
`notes` owns is called `note`.[^ownership]

**One part of the boundary is declared already.** `ModuleSpec.requires` names both a
capability that must be present and a sibling the module may import. The build rule
recognises siblings by directory name. Boot checks the names of the composed specs and
refuses missing dependencies and cycles. A directory and its spec can have different
names.[^edges] ADR 0087 foresaw splitting the field. It stays whole here.

Splitting an app, merging two, installing a module from a catalogue and swapping one for
another all start with those three questions about `notes`. Even if no catalogue ever
ships, a reviewer should be able to read one module's authority in one small diff, and two
agents should be able to make two such changes independently.

## Decision

### 1. Authority stays in `control_plane/`, one file per module

The app declares a module's authority in `control_plane/modules/<module>.py`. For example,
`control_plane/modules/notes.py` exports the typed sets `NOTES_OPERATIONS`,
`NOTES_PERMISSIONS`, `NOTES_EVENTS`, `NOTES_JOBS` and `NOTES_SCHEDULES`. A schedule belongs
here for the same reason a job does. It has a name and points at a typed job the app must
have registered.[^schedules]

The per-module files have a directory of their own because a module name is any lowercase
identifier. Directly under `control_plane/`, a module called `operations` would share the
template-owned catalog's file, and one called `app_operations`, `events` or `security`
would share a file the app already keeps for another purpose.[^template] Inside
`control_plane/modules/`, a module name maps to exactly one file. The only other file there
is the package's empty `__init__.py`. `terp new module` accepts any identifier today, so
`__init__` would pass. The change that lands this decision therefore refuses a module name
that starts with an underscore, both in the scaffold and in the check of decision 2. Its
regression test scaffolds a module named `__init__` and expects a refusal that names the rule.

The app owns the per-module files and says which sets to include. The template owns
the catalogs and folds in each set whole, as it does for a capability's operations
under ADR 0126. Each capability that declares jobs publishes a `*_JOBS` set.
The `policy_refs_resolve` and `operations_reference_catalog` rules resolve a reference
against the registry it came from, which may be any Python module under `control_plane/`.
A name found in a different file cannot satisfy the reference. For each rule, a
regression test imports a name that exists only in a different control-plane file.
The build check must refuse that reference and accept it when the import names the
file that exports it.

The change that lands this decision carries a regression test. It scaffolds a module
named `operations`, applies a template update, and checks three things. The module's
declarations survive in `control_plane/modules/operations.py`. The template's
`control_plane/operations.py` is the template's own. The catalog registers each of the
module's operations exactly once.

Only the division into files changes in ADR 0002. The app still defines the roles and
registers the authority, all in one directory for review. The module imports typed
objects and declares which it uses. **No later change may read this amendment as
permission for a module to declare its own authority.**

### 2. Every name a module declares starts with the module's name

Operation ids, permission names, event names, job names, schedule names and translation
keys start with the declaring module's `ModuleSpec.name` followed by a dot. The migration
label is the module name itself. A reference keeps the declaring module's name. The
subscription in `tasks` still names `notes.note.created`.[^notes]

A module therefore has one name. Its directory under `app/modules/`, its
`ModuleSpec.name`, the stem of its file in `control_plane/modules/` and its migration
label must be identical, and `terp inspect module <name>` takes that name. Today the
build rule and migration discovery read the directory while boot reads the spec, and
the two can differ.[^edges] The build rule and the boot check each refuse a module whose
names differ, and the refusal gives both names and the remedy. For example, “The module
in `app/modules/notes/` declares `ModuleSpec(name="memo")`. Rename the directory to
`memo` or name the spec `notes`.” The change that lands this decision uses a fixture
whose four names are all `notes` and verifies that it passes both checks. Three separate
fixtures each change one name to `memo`, leaving the other three as `notes`. One changes
`ModuleSpec.name`, one changes the control-plane filename to `memo.py`, and one changes
the migration label. Each fixture is otherwise valid. The build rule and the boot check
must each refuse every mismatched fixture with a message that identifies the mismatched
field, gives both names and states the remedy.

For table names the rule starts with **new tables only**. Record the existing names
against their owners on upgrade. That list can only shrink. No table has to be renamed.
The prefix on a new table must identify its owner unambiguously, even when a module name
contains an underscore. Checking only for the name followed by an underscore would
let both `sales` and `sales_order` claim `sales_order_line`.

A build rule checks each module on its own. The same check runs at boot against the
declarations being composed, including translation keys when the frontend starts.
Each refusal gives the offending name, the module and the remedy. For example, “The
`notes` module declares the job `tasks.digest`. Name it `notes.digest` or refer to the
job declared for `tasks`.” Backend naming refusals reached during `create_app`'s
declaration checks join the
boot report described by [ADR 0222](0222-a-refused-start-names-every-refusal-at-once.md).
The frontend reports a translation-key refusal at its own startup. A regression test
starts each with a valid backend job and a wrongly prefixed frontend key. The backend
starts, and the frontend refuses with the key, its declaring module and the remedy.

For the names this rule covers, two conforming modules can now clash only on the module
name. Existing table names must still be compared. Capabilities need a separate pass.
The `users` set includes `accounts.sign_up`, the `me` mount declares `auth.me`, and
`groups` owns `user_group`.[^capabilities] Deciding which names travel together waits
until a capability is itself declared as a unit.

### 3. A module's footprint is on record

Two read-only commands build on `terp inspect control-plane` (ADR 0002, item 7).

- **`terp inspect module <name>`** lists every file and declaration that belongs to the
  module. It gives the backend and frontend files, the control-plane file and its sets,
  the tests in either layout, the translation keys, tables, migration label and history.
  It identifies the entries in shared files, including the mount, the markers counted
  against each budget and the outputs to regenerate. It shows both ends of every edge in
  and out, through `requires`, event subscriptions, foreign keys and jobs, including the
  schedules that enqueue them. A reference to a permission or an operation declared for
  another module is an edge too. A route can import a sibling's permission from
  `control_plane/` without importing the sibling, and removing that sibling would leave
  the route with a broken reference.
- **`terp inspect cut <a>,<b>`** puts the named modules on one side and the rest of the
  app on the other. It lists every edge crossing that line, in either direction, and
  where each end is declared. For `terp inspect cut notes,tasks` the subscription in
  `tasks` stays inside. The one in `app/webhooks.py` crosses. A reader looking only at
  `requires` would miss it.[^notes]

The change that lands these commands carries a regression test. Its fixture has a route
in one module that guards itself with a permission declared in
`control_plane/modules/<other>.py` and has no other edge to that module: no `requires`, no
import of it, no event, job or foreign key. `terp inspect module` for either module
reports the edge with both ends, the consuming route and the permission's declaration.
Run `terp inspect cut` once with each module selected on its own. In each run the
crossing list includes the edge with both ends. With both modules selected, the edge
is absent from the crossing list. Repeat the fixture with an operation reference in
place of the permission reference and make the same assertions for both commands.

Neither command moves a file, changes a declaration or touches the data.

**Implementation of decision 3.** Both commands take `--app-root` and print text
or `--json`. A cut reports `crossing` and `inside` separately. The module name
comes from the manifest. The directory still names its migration history and
tests. The commands import the same trusted declarations and models as the
control-plane and schema inspections. They read the composition root as source
so inspection runs no startup migration check. They include unmounted manifests
and direct subscriptions in files the app imports only at startup.

A declaration in `control_plane/modules/<name>.py` belongs to that module.
Routes refer to operations and permissions through the endpoint and its resolved
dependency tree. For shared catalogs, operation ids with a known module prefix
identify their owner. Otherwise the inspector uses route and manifest claims,
event emitters and job handlers before falling back to a naming convention. The report gives locations in the
existing shared catalogs. It adds no naming check and moves no authority.

### 4. A module is the first of six kinds of unit

Decisions 1 to 3 are the first step, and they stand on their own. The six kinds share
one model in the work that follows.

| Kind | What it declares |
|---|---|
| Capability | A mechanism with no business nouns ([ADR 0060](0060-projects-is-example-code-base-profile-closure.md)). |
| Interface | A versioned contract and its conformance suite. |
| Provider | A unit that meets an interface. |
| Module | A business noun. |
| Extension | The extension points it fills on another unit. |
| Preset | A named list of units and their settings. |

All six share one manifest with a `kind` field. Several programs will read it, so the
schema and fixtures belong to `terp-spec` ([ADR 0111](0111-flexibility-is-bounded-by-legibility-not-by-capability.md),
decision 5, and [ADR 0186](0186-a-declaration-vocabulary-lives-in-the-spec.md)). They
share decision 2's naming rule, one graph of what each needs and provides, and one
installer. That graph is where `requires` will split. No feature gets an installer, a
catalogue or a repository of its own.

To **add**, insert a unit and check the graph. To **swap**, show that both providers
pass the same interface's conformance suite. A **split** is a plan for a cut through the
graph. A **merge** takes the union of two sets of units. Under the common naming rule
only unit names can clash, with the one exception decision 2 keeps: a table name recorded
before the rule. A merge compares each recorded table name with every table name in
the other input. The merge test pairs a recorded name with the same name owned by a
different module, first as a recorded table and then as a new table that follows its
owner's prefix rule. In both cases the merge must refuse in either input order and
name the table and both owners.

A shared surface knows its extension points and none of its features. Each feature is
an extension that says what it needs and which points it fills. Composition refuses an
unmet need by name. Only an extension that declares itself optional may be left out,
and then composition says which one and why. Nothing goes missing silently (ADR 0111).

## Alternatives not taken

- **Put authority in the module's own directory.** A module could mint the permission
  its own route asks for. That reverses ADR 0002 and sends the reviewer into every module.
- **Keep the prefix a convention.** The first time the two catalogs are built together
  can be the first boot after a merge or an install. By then the author has already
  moved the code.
- **Give a feature its own installer or repository.** A templates repository of separately
  versioned packages for one shared UI feature would give us a second way to install code
  and a second meaning of “template”. Installing a dependency does not add its source to
  the app's scan roots ([ADR 0141](0141-the-gate-scans-every-deployable-not-only-the-mounted-one.md)).
  Framework packages ship in lockstep ([ADR 0063](0063-lockstep-release-and-publish-pipeline.md)).[^trust]
  Independently published code needs a trust model first.

## Consequences

- Decisions 1 and 2 each reach existing apps as a template change. Each takes one
  `copier update` and one codemod per app. The codemod changes the app's half of the
  split in ADR 0130. The template can still deliver a correction to every catalog.
- Some names outlive the source change. Grants store permission names, the outbox stores
  job and event names, and a migration label names the `alembic_version_<label>` table.
  An upgrade that changes one must account for the stored names too.[^stored]
- The runtime changes little for decision 1. The duplicate checks stay. Boot still
  refuses a shadow, a reference with the right name and a different value.[^shadows]
- Each control ships with its build check, a catalog entry recording runtime applicability,
  compliant and violating corpus cases, a rule page and a `terp guide` topic. Observable
  invariants also get a fail-closed runtime check. Decision 1 checks the source of an
  import at build time. Boot checks the resulting typed reference against the app's catalog.
  The template, the scaffold and the example app adopt the same form in the change that requires it.

## What waits

- **Once decisions 1 to 3 have landed**, the unit manifest schema goes into `terp-spec`.
  `terp module export` and `terp module add` copy a module as source. The receiving app
  owns the copy and its gate checks it.
- **When the `Assistant` port is built**, use it to pilot declared interfaces and
  their conformance suites.
  [ADR 0192](0192-a-conversation-is-a-capability-and-the-assistant-is-the-apps.md),
  decision 3, proposes `[claude]`, `[agui]` and an app's own assistant as providers.
- **When ADR 0192's `Conversation` family grows beyond the composer**, pilot extension
  points there.[^composer] Its own attachments, effort, context fill, questions and queue
  ship as extensions. Under decision 9, the workbench keeps its own UI, imports no
  framework UI and proves conformance against the spec's fixtures.
- **When there is an outside publisher**, decide packaged modules, version ranges and
  trust tiers.
- **When a real split or merger calls for it**, use the sockets of
  [ADR 0181](0181-terp-supplies-the-inside-of-a-deployable.md) to plan separate databases
  or a merger of live apps, including mapping identities and re-encrypting secrets.

[^scaffold]: [`cli/scaffold.py:364`](../../packages/backend/cli/src/terp/cli/scaffold.py#L364-L399),
    [`cli/scaffold.py:426`](../../packages/backend/cli/src/terp/cli/scaffold.py#L426-L446),
    [`app/main.py.jinja:4`](../../template/project/app/main.py.jinja#L4-L8),
    [`rules/structure.py:117`](../../packages/backend/arch/src/terp/arch/rules/structure.py#L117-L125)
    and [`tests/test_notes_api.py:1`](../../apps/example/tests/test_notes_api.py#L1).
[^notes]: In the example, [`control_plane/__init__.py:14`](../../apps/example/control_plane/__init__.py#L14-L30),
    [`notes/router.py:20`](../../apps/example/app/modules/notes/router.py#L20-L27),
    [`notes/module.py:32`](../../apps/example/app/modules/notes/module.py#L28-L37),
    [`notes/service.py:17`](../../apps/example/app/modules/notes/service.py#L17-L22),
    [`control_plane/events.py:32`](../../apps/example/control_plane/events.py#L32-L38),
    [`tasks/module.py:10`](../../apps/example/app/modules/tasks/module.py#L10-L18)
    and [`app/webhooks.py:21`](../../apps/example/app/webhooks.py#L21-L27).
[^shared]: [`frontend/i18n.json:170`](../../apps/example/frontend/i18n.json#L170-L177),
    [`rules/budget.py:84`](../../packages/backend/arch/src/terp/arch/rules/budget.py#L84-L96),
    [`eslint-boundaries/src/budget.js:3`](../../packages/frontend/eslint-boundaries/src/budget.js#L3-L9),
    [`authz-surface.json:715`](../../apps/example/authz-surface.json#L715-L725),
    [`openapi.json:4545`](../../apps/example/openapi.json#L4545-L4547),
    [`notes/module.tsx:8`](../../apps/example/frontend/src/modules/notes/module.tsx#L8-L10)
    and [`routes.gen.d.ts:14`](../../apps/example/frontend/src/routes.gen.d.ts#L1-L14).
[^views]: [`cli/__init__.py:2767`](../../packages/backend/cli/src/terp/cli/__init__.py#L2766-L2776),
    [`cli/__init__.py:2597`](../../packages/backend/cli/src/terp/cli/__init__.py#L2592-L2599),
    [`cli/schema.py:144`](../../packages/backend/cli/src/terp/cli/schema.py#L144-L154)
    and [`cli/schema.py:267`](../../packages/backend/cli/src/terp/cli/schema.py#L267-L277).
[^template]: [`copier.yml:34`](../../template/copier.yml#L34-L42),
    [`app_operations.py:34`](../../template/project/control_plane/app_operations.py#L31-L36)
    and [`operations.py.jinja:44`](../../template/project/control_plane/operations.py.jinja#L44-L56).
[^rules]: [`rules/authz.py:453`](../../packages/backend/arch/src/terp/arch/rules/authz.py#L441-L454),
    [`rules/operations.py:49`](../../packages/backend/arch/src/terp/arch/rules/operations.py#L49-L62)
    and [`rules/operations.py:133`](../../packages/backend/arch/src/terp/arch/rules/operations.py#L133-L147).
[^jobs]: [`webhooks/__init__.py:93`](../../packages/backend/capabilities/webhooks/src/terp/capabilities/webhooks/__init__.py#L93-L95),
    [`control_plane/operations.py:114`](../../apps/example/control_plane/operations.py#L106-L114)
    and [`control_plane/jobs.py:38`](../../apps/example/control_plane/jobs.py#L38).
[^duplicates]: In the kernel, [`app.py:449`](../../packages/backend/core/src/terp/core/app.py#L449-L460),
    [`operations.py:125`](../../packages/backend/core/src/terp/core/operations.py#L119-L125),
    [`permissions.py:157`](../../packages/backend/core/src/terp/core/permissions.py#L157-L161),
    [`permissions.py:304`](../../packages/backend/core/src/terp/core/permissions.py#L298-L305),
    [`events.py:130`](../../packages/backend/core/src/terp/core/events.py#L125-L130),
    [`jobs.py:210`](../../packages/backend/core/src/terp/core/jobs.py#L205-L210),
    [`scheduling.py:178`](../../packages/backend/core/src/terp/core/scheduling.py#L173-L178),
    [`discovery.py:66`](../../packages/backend/core/src/terp/core/_internal/discovery.py#L60-L68)
    and [`migrations.py:196`](../../packages/backend/core/src/terp/core/migrations.py#L186-L207).
[^ownership]: [`core/module_spec.py:391`](../../packages/backend/core/src/terp/core/module_spec.py#L391-L398),
    [`rules/migrations.py:538`](../../packages/backend/arch/src/terp/arch/rules/migrations.py#L538-L549)
    and [`notes/models.py:20`](../../apps/example/app/modules/notes/models.py#L20).
[^edges]: [`rules/dependencies.py:62`](../../packages/backend/arch/src/terp/arch/rules/dependencies.py#L58-L65),
    [`rules/dependencies.py:113`](../../packages/backend/arch/src/terp/arch/rules/dependencies.py#L113-L122),
    [`core/module_spec.py:400`](../../packages/backend/core/src/terp/core/module_spec.py#L400-L405),
    [`core/app.py:433`](../../packages/backend/core/src/terp/core/app.py#L433-L446)
    and [`cli/decisions.py:53`](../../packages/backend/cli/src/terp/cli/decisions.py#L50-L54).
[^schedules]: [`core/scheduling.py:131`](../../packages/backend/core/src/terp/core/scheduling.py#L131-L144)
    and [`core/control_plane.py:163`](../../packages/backend/core/src/terp/core/control_plane.py#L163-L176).
[^capabilities]: [`users/operations.py:34`](../../packages/backend/capabilities/users/src/terp/capabilities/users/operations.py#L33-L69),
    [`auth/router.py:449`](../../packages/backend/capabilities/auth/src/terp/capabilities/auth/router.py#L449-L470),
    [`auth/operations.py:31`](../../packages/backend/capabilities/auth/src/terp/capabilities/auth/operations.py#L31)
    and [`groups/models.py:31`](../../packages/backend/capabilities/groups/src/terp/capabilities/groups/models.py#L30-L32).
[^trust]: [`cli/__init__.py:2263`](../../packages/backend/cli/src/terp/cli/__init__.py#L2263-L2268),
    [`cli/__init__.py:2335`](../../packages/backend/cli/src/terp/cli/__init__.py#L2335-L2337)
    and [`test_release_versions.py:3`](../../tests/architecture/test_release_versions.py#L3-L8).
[^stored]: [`access/models.py:47`](../../packages/backend/capabilities/access/src/terp/capabilities/access/models.py#L40-L47),
    [`outbox/queue.py:61`](../../packages/backend/capabilities/outbox/src/terp/capabilities/outbox/queue.py#L59-L85)
    and [`core/migrations.py:68`](../../packages/backend/core/src/terp/core/migrations.py#L65-L68).
[^shadows]: [`core/app.py:795`](../../packages/backend/core/src/terp/core/app.py#L785-L803),
    [`core/app.py:1921`](../../packages/backend/core/src/terp/core/app.py#L1911-L1922)
    and [`core/control_plane.py:138`](../../packages/backend/core/src/terp/core/control_plane.py#L138-L161).
[^composer]: [`react-core/src/index.ts:92`](../../packages/frontend/react-core/src/index.ts#L92-L93).
