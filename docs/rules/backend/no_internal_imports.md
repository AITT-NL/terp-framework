# `backend/no_internal_imports`

**Modules import only the platform's public surface, never its internal namespaces**

> Generated from the catalog by `tools/generate_rule_docs.py` — do not
> edit by hand; the parity test holds this page to
> `packages/backend/arch/src/terp/arch/catalog/backend/no_internal_imports.json`.

## Why this rule exists

The public surface is the platform's contract: it is documented, versioned, and stable. An internal namespace is free to move or change shape at any release, and it exposes seams (raw session plumbing, guard internals) whose direct use bypasses the framework's controls — so a module that reaches into it is coupled to undocumented internals and can silently sidestep the secure defaults.

## How Terp realises this

Import from the terp.core public surface. terp.core._internal is refused however a module names it: imported (from terp.core import _internal too), imported by a string, read as an attribute of the framework, or as one part of a dotted or module:attr path in a string (pkgutil.resolve_name, operator.attrgetter). So is a kernel-only control of the owner read filter (ADR 0238) that a public module imported, and the request binder factory that binds whichever principal it is handed: imported from it, read as its attribute, or named in a string. A string put together from literals (+, %, an f-string, str.join) is read whole, and text with whitespace in it is prose, not a path. Every file under the root is read, tests/ and migrations/ included.

## If you really need an exception

Add a justified marker on (or immediately above) the line, and record it
in your app's escape-hatch budget:

```
# arch-allow-no-internal-imports: <reason>
```

An unjustified marker is itself a violation, and marker counts must
exactly match the checked-in budget (which can only shrink).

## What the check is not required to catch

A check precise enough to have no false positives has limits. This
rule's limits are recorded as data (its corpus's `RESIDUALS.json`), so
where detection ends is a statement rather than a guess:

- a control or an internal module named by a string the source does not spell out (built from anything but literals put together with `+`, `%`, an f-string or `str.join`, read from a file or a setting, or passed in from another module) is not required to be seen
- a framework module bound in another file (`from app.wiring import kernel`, where `kernel` is `terp.core`) is not required to be followed to an `_internal` attribute: the rule reads one file at a time, and follows a name only through plain assignments
- an object reached through the interpreter's state rather than by a name (the garbage collector's references, a context's variables, a function's `__globals__` of a module the file did not name) is not required to be seen
- a framework module's private helper that serves or seals for what it is handed, reached by its underscore name (the realtime router's message runners, which serve the ticket they are handed; the files capability's link sealing domain), is not required to be seen: the rule refuses the controls and the public functions that bind a reader by name, and an underscore name is not surface the framework gives an app

**These are not exemptions.** The rule governs those forms exactly as it
governs any other — a checker is simply not required to find them, so
review is the control there. The list only shrinks: closing one means
adding the corpus case that contracts it.

## Enforcement

- Checked while the app runs? No — this is a property of the written source only; the build-time check is the control, by recorded decision.
- `build-time`: `terp.arch` — `check_no_internal_imports`
