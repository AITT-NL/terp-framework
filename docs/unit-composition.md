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
