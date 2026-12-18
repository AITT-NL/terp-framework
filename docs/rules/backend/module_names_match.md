# `backend/module_names_match`

**Each declaration identifies its owning module**

> Generated from the catalog by `tools/generate_rule_docs.py` — do not
> edit by hand; the parity test holds this page to
> `packages/backend/arch/src/terp/arch/catalog/backend/module_names_match.json`.

## Why this rule exists

A module must keep its identity when moved. A mismatched directory, catalog, migration label or declared name can attach another module’s data or authority to it.

## How Terp realises this

Use the same module name in the manifest, declaration file and migration label. Start local declarations with the module name and a dot. New table names use a double underscore as their separator.

## If you really need an exception

Add a justified marker on (or immediately above) the line, and record it
in your app's escape-hatch budget:

```
# arch-allow-module-names-match: <reason>
```

An unjustified marker is itself a violation, and marker counts must
exactly match the checked-in budget (which can only shrink).

## Enforcement

- Checked while the app runs? Yes — the framework also enforces this while the app runs (fail closed).
- `build-time`: `terp.arch` — `check_module_names_match`
- `runtime`: `terp.core` — `validation_errors`
