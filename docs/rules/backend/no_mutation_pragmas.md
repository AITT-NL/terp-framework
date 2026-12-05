# `backend/no_mutation_pragmas`

**A line is left out of mutation testing only with a counted reason**

> Generated from the catalog by `tools/generate_rule_docs.py` — do not
> edit by hand; the parity test holds this page to
> `packages/backend/arch/src/terp/arch/catalog/backend/no_mutation_pragmas.json`.

## Why this rule exists

mutmut's `# pragma: no mutate` takes a line out of the diff-mutation check's question, so no mutant is made there and none can survive. That is right for one case only: an equivalent mutant, a change no test can tell apart because the two lines mean the same thing, that no rewrite of the line removes. Anywhere else it silences the check rather than answering it, so it stands only beside a marker that says why the two are equivalent, counted in the escape-hatch budget.

## How Terp realises this

A comment token holding both `pragma:` and `no mutate` is refused, which is every form mutmut honours: the bare pragma, `block`, and `start` .. `end`. The bare pragma, alone or with a reason after a colon, may stand beside the marker. `block` (a statement and all it holds) and `start` .. `end` (a run of lines) take a region out, lines later changes write included, where a marker is counted once, so no marker excuses them. Text inside a string or docstring is not a comment and is not matched.

## If you really need an exception

Add a justified marker on (or immediately above) the line, and record it
in your app's escape-hatch budget:

```
# arch-allow-no-mutation-pragmas: <reason>
```

An unjustified marker is itself a violation, and marker counts must
exactly match the checked-in budget (which can only shrink).

## Enforcement

- Checked while the app runs? No — this is a property of the written source only; the build-time check is the control, by recorded decision.
- `build-time`: `terp.arch` — `check_no_mutation_pragmas`
