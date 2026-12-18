# Inspect the units of an application

From a trusted app, run `terp unit manifest notes > notes.json`. This uses
the same application imports as `terp inspect module notes`. Bind the module
to its own declaration file first. The output includes the tables it owns,
the original table names recorded during upgrade and its concrete dependencies.
A subscriber depends on the publisher. Exporting a publisher does not pull
all its subscribers into a new app.

Use `terp unit resolve notes.json access.json --cut notes` to combine manifests.
The resolver reads only JSON and writes a deterministic JSON report. Supply
every dependency, including capabilities and interfaces. Its order puts
dependencies before consumers. Check `omitted` for optional extensions and
`crossing` for both directions of a proposed split.

The [manifest contract](../packages/spec/docs/unit-manifest.md) defines the six
kinds. A provider swap requires a trusted conformance runner. The resolver
never runs a command provided by a unit.

## Copy a module as source

Work with two trusted, reviewed apps. Run these commands in the source app.

```sh
terp inspect module notes
terp module export notes ../notes-source
terp module export notes ../notes-source --apply
```

Read the exported source, including the control-plane declarations and migration
history. The directory includes `unit.json`, the inventory and review items in
`transfer.json`, and the source files in their app-relative locations. The hashes
catch a changed file during a local handoff. They cannot establish who wrote it.
Do not install an untrusted export. Inspection imports the source application,
and adding inspects modules already in the trusted destination. The installer
does not run incoming code.

In the receiving app, preview the proposed copy before applying it.

```sh
terp module add ../notes-source
terp module add ../notes-source --apply
```

The two apps need matching package names, compatible locale catalogs and
the template's explicit registration and mount lists. Pass the list directly
to one `create_app` call in the same scope. The installer checks the wiring
on that call. Review computed lists or custom app factories manually.
The resolver checks module dependencies and the capabilities declared
directly in the receiving project's dependencies. A capability used by an import also counts. The
preview names missing app wiring. In particular, an app adopting the example
`notes` module supplies event dispatch, permission enforcement and per-module
role resolution. Review those decisions in the receiving app.

For a frontend module, install the receiving app's frontend dependencies first.
The add command uses its local `terp-routes --check-add` to read the TypeScript
manifests. It refuses overlapping routes before copying. The example notes
page and a fresh template's home page both use `/`. In a working copy of the
source, give notes a separate path such as `/notes`, adjust navigation and
links, then export again. A locale change also requires reviewing existing
source messages and target translations. Run the frontend linter after
updating the catalogs.

Review `realtimeClients` in the preview. It lists TypeScript files that
mention `useRealtimeChannel`. This is a pointer for review. It can include
comments and cannot find every wrapper. For example, notes listens to
`system.notices`. To keep live notices, install `terp-cap-realtime`, register
the channel and operations, and configure the receiving app's identity and
session providers. See `apps/example/app/main.py` and `apps/example/app/realtime.py`.
If the app does not use this feature, remove the subscription and alert from
its copy. The notes API works independently of the notification channel.

The receiving app now owns the source, tests, translations and registrations.
Check the listed shared pytest fixtures, event subscribers and exception
budgets. The command leaves the shared test setup, role grants and budgets
alone. Refresh the listed generated files and access snapshot, then run the
receiving app's tests and verification gate. Plan any data movement separately.
The command copies revisions and never executes them or moves data.

## Check a transfer before installing it

From a trusted source app, run the following against an existing trusted receiver.
Use the receiving release's CLI and an environment that can inspect both apps.

```sh
terp module verify inventory --portable ../receiver
```

The command exports into a temporary directory in a separate Python process.
This keeps two packages both named `app` and their model registries apart.
It then runs the ordinary `add` preview against the receiver, removes the
temporary export and prints the files, review items and remaining checks.
A refusal exits unsuccessfully. A successful result says `preflight-only`.
No source is installed, migrations applied or tests run by this preview.
As with other inspection commands, trusted app imports can have side effects.

### Compatibility

Run export and add with matching installed Terp releases. The source directory
records `compatibility` in `transfer.json`. Re-export older bundles. The checks
compare the active Python environment's lockstep distributions, evaluate project
dependency markers and check applicable framework and capability pins. A disabled
dependency cannot supply a required capability. The independently released
standard retains its own version. Frontend transfers also require installed
`@terpjs/contract` and `@terpjs/react-core` on both sides, at that same release.
Workspace installations hoisted into an ancestor are supported.

The preview uses the active interpreter for both apps. It does not activate the
receiver's virtual environment. Repeat the add preview in the actual receiver
environment. The comparison covers the installed framework packages and active
declarations. It cannot certify third-party Python or npm packages, arbitrary
imports into shared app code, feature settings or the meaning of the data.
Review these in a disposable copy before adopting the module. Matching versions
also cannot establish provenance.

### Rehearse a clean install in the framework checkout

After `npm ci`, with Copier, uv and Python 3.15 available, run
`bash tools/check_module_portability.sh`. The trial renders two fresh apps
and a small Python environment from this checkout. Both frontends use the
checkout's installed npm workspace. It creates a module and a SQLite revision,
compares the preview against the installed files and module manifest, refuses
a second install and upgrades an empty database. It regenerates the receiving
app's schema, access surface, client and routes, runs the receiving app tests, checks
types and lint, and builds the UI. The scaffold's list has no data connection.
An app with a connected list also needs a signed-in browser test against its API.

## Find source modules and presets locally

Point `terp unit catalog` at a directory of reviewed exports or presets.
Try `terp unit catalog presets` from the framework checkout. Each immediate
child can contain either a module export (`unit.json` and `transfer.json`)
or a preset (`units/*.json` and its checked `plan.json`). The catalogue reads
JSON only. It reports required units and declared versions for an export,
and resolves each preset independently, including optional omissions.
Duplicate names, links, mixed formats and stale plans stop the listing.

The catalogue is for discovery. A listing does not verify payloads, establish
publisher identity or execute installation. Inspect a source directory and
use `terp module add <directory>` in the receiver to check the actual copy.
To use the sidebar preset, follow its [example](../presets/chat-sidebar/README.md).

A preset with an embedded copy of a module declaration is checked against any
same-named export in this catalogue. A changed declaration requires a new plan.
This check only rejects stale copies. The listing cannot install the preset.

A module's Python imports of Terp capabilities also record the dependency kind.
An app module with the same name cannot supply a missing capability. For explicit
`ModuleSpec.requires`, the receiving factory must mount the required specs.
Review nonliteral capability filters and expanded factory options manually.
Keep tests in `tests/<module>/` when two module names would otherwise claim
the same flat test file. Export refuses linked source trees.

### Rehearse your own full-stack export

The same checkout can exercise a **trusted** export. Review its source first.
This runs the module's code, migrations and tests with your local privileges.
Use a development environment with test configuration. The disposable app
and SQLite database isolate the test data, but do not sandbox code.

```sh
bash tools/check_module_portability.sh --trusted-export ../inventory
```

The trial targets the default frontend-enabled template and its capabilities.
A module that needs extra dependencies, hooks or fixtures may require a
different receiver. Inspect the failure before adapting that receiver. The
trial leaves the supplied export alone and removes its temporary project on
exit. It compares all copied source bytes and the reconstituted manifest,
checks duplicate rejection, exercises the receiving app's full test directory,
then generates and tests the frontend. A missing shared TypeScript import can
pass the transfer preview and fail type checking here. A page outside its
archetype's allowed layout can compile and fail lint here. Keep authenticated
browser checks and production database checks in the app's own test plan.
