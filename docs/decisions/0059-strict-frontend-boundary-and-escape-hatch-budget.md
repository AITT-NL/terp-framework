# 0059 — Strict-only frontend boundary gate with a governed escape-hatch budget

## Status

Accepted; amended by
[ADR 0217](0217-app-components-can-own-a-scoped-stylesheet.md): an app component may own
a sibling CSS Module, and `className` names one of its classes. Amended by
[ADR 0246](0246-the-parts-of-a-component-have-roles-and-an-apps-look-is-its-own.md)
(2026-12-19): its two checks on the sheets an app already has report before they refuse. A
role's value of the wrong type is reported for one release and then refused; a token name the
manifest does not list is reported, and whether it is ever refused is decided later. A report
counts toward neither the lint's exit code nor the check report's verdict. Every other
violation is still an error.

Amended on 2026-12-27: the two layers of the page archetype are development and
`terp verify --profile full`. A production build no longer refuses a routed view without one; the last
section says why.

## Context

The frontend boundary rules (`@terp/eslint-boundaries`, design §7.1.5) enforced the
component surface only partially: raw `<button>`/`<input>`/`<select>`/`<textarea>`, the
`style` attribute, raw `fetch`, deep imports and cross-module imports were refused, but a
module could still hand-author layout through `className` + its own stylesheet, render a
raw `<table>`/`<dialog>`/`<form>`, hard-link in-app routes with `<a href="/...">`, or route
a view that skipped the page archetypes entirely. Worse, the copier template's CI never ran
the lint, so a generated project carried the rules but never enforced them.

Two shaping questions were raised: should the enforcement extend to framework consumers
(not just this monorepo), and should there be **modes** (e.g. an optional-but-default
"strict" mode)?

## Decision

**No modes.** Every Terp app is born from the template — there are no existing codebases to
migrate — so a severity dial would only institutionalize drift. The frontend gate mirrors
the backend gate exactly: one fixed rule set, every violation an error, always. If a genuine
brownfield story ever appears, a warn-only mode can be added then.

The full layout/component system is enforced on the app-authored surface (`src/modules/**`):

- raw `button`/`input`/`select`/`textarea`/`table`/`dialog`/`form` are refused, each mapped
  to its `@terp/react-core` component (`Button`, `Input`, `Select`, `Textarea`, `DataView`,
  `ConfirmDialog`, `Stack as="form"`);
- `style` **and** `className` attributes are refused, and module-authored stylesheet imports
  are refused — styling flows from the design tokens, layout from the react-core primitives;
- in-app anchors (`<a href="/...">`) are refused — routing goes through the stack's `Link`;
- every routed view must render a page archetype (`Page`, `OverviewPage`, `DetailPage`,
  `HubPage`). Two layers: `buildAppRouter` refuses an unframed view at runtime (fail closed,
  via a marker `Page` sets during render), and the react-core suite proves the control bites.

**Granularity comes from the governed escape hatch** (the design-§8 mechanism, ported): a
justified `// terp-allow-<rule>: <reason>` comment on (or immediately above) a violating
line suppresses that rule there; an unjustified marker is itself reported. Marker counts
must **exactly** match the app's checked-in `escape-hatch-budget.json` — a rise needs a
justified bump in the same change, a drop must be lowered to lock in the win
(`terp-boundaries-budget`, run by `npm run lint` after eslint).

Consumers get all of this by construction: the template ships the eslint config, the empty
budget, the lint script, and a CI `frontend` job that runs `npm run lint`.

## Consequences

- One enforced way to build screens, for the monorepo and every generated app alike; the
  boundary spec stays declared as data, so a future stack adapter inherits the same rules
  and escape-hatch semantics.
- Opt-outs are visible, greppable, justified, and monotonically shrinking — never a mode.
- The `<rule>` in a marker is the reported ruleId (`no-restricted-syntax`,
  `no-cross-module-imports`, ...), keeping suppression aligned with what the linter says.
- Scaffolded starter views now frame themselves in `OverviewPage`, matching the runtime
  control from the first render.

## Amendment (2026-12-27): a production build shows a screen without a page archetype

The refusal came two seconds after a screen was opened, and it could not tell a missing page from a
slow answer. A screen that showed "loading" or a good error message without a page around it was
replaced by an error in front of the person who used it, and the whole app went with it.

- **In development `buildAppRouter` still refuses such a screen**, with the same message.
- **`terp verify --profile full` is the second layer.** It opens the app's screens, in the profiles
  `full` and `release` and not in the default `quick`
  ([ADR 0257](0257-verified-means-every-read-and-every-screen-was-opened-once.md)), and is red on one
  that never shows a page. It says so by itself too, so it does not depend on the router's refusal. A
  screen that it could not open is named, and not judged. It answers a screen's requests at once and
  without an error, so it does not see a loading or error state that has no page around it. Development
  refuses such a state when it lasts longer than two seconds.
- **A production build shows the screen as it is.** This was never an access check: the role and the
  permission of a route are checked before its screen is made, in every build.
- **A screen that throws no longer takes the app away.** The router puts a page in its place that says so
  and offers to reload, and the menu stays. That holds for this refusal, and for the refusal of a
  layout contract (ADR 0079), which is unchanged and still speaks in every build.

The rule is the same: every routed view renders a page archetype.
