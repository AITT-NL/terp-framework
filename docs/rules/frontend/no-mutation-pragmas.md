# `frontend/no-mutation-pragmas`

**A line is left out of mutation testing only with a counted reason**

> Generated from the catalog by `tools/generate_rule_docs.py` — do not
> edit by hand; the parity test holds this page to
> `packages/frontend/eslint-boundaries/catalog/frontend/no-mutation-pragmas.json`.

## Why this rule exists

Stryker's `// Stryker disable` comment takes lines out of the frontend-diff-mutation check's question, so the mutants there are ignored and none can survive. That is right for one case only: an equivalent mutant, a change no test can tell apart because the two lines mean the same thing, that no rewrite of the line removes. Anywhere else it silences the check rather than answering it, so it stands only beside a marker that says why the two are equivalent, counted in the escape-hatch budget. The backend twin is `backend/no_mutation_pragmas`, over mutmut's pragma.

## How Terp realises this

A comment token holding `Stryker disable`, matched without regard to case, is refused on each line that holds it: `disable next-line` and `disable all`, for any mutators, in a line or a block comment. Only `Stryker disable next-line <mutators>`, which takes one line out, may stand beside the marker; any other disable holds until a `restore` or the end of the file, lines later changes write included, where a marker is counted once, so no marker excuses it. `// Stryker restore` is left alone, since it only ends a disable. Text inside a string or a template literal is not a comment and is not matched.

## If you really need an exception

Add a justified marker on (or immediately above) the line, and record it
in your app's escape-hatch budget:

```
// terp-allow-no-mutation-pragmas: <reason>
```

An unjustified marker is itself a violation, and marker counts must
exactly match the checked-in budget (which can only shrink).

## Enforcement

- Checked while the app runs? No — this is a property of the written source only; the build-time check is the control, by recorded decision.
- `build-time`: `@terpjs/eslint-boundaries` — `terp/no-mutation-pragmas`
