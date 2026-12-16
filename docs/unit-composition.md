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
