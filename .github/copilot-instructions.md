# Copilot instructions — Terp

Instructions for AI coding agents working on the **Terp** platform itself — the
maintained core, the opt‑in capabilities, and the enforcement harness.

## These repositories are public

`terp-framework` and `terp-spec` are public on GitHub, and every backend
distribution, frontend package and the contracts package (`packages/spec/`, which came
here from `terp-spec`, ADR 0235) publishes to PyPI and npm.

**Never name a downstream application, its owner, or its client** in code,
comments, identifiers, tests, docs, ADRs, the CHANGELOG, a commit subject or
body, or a PR title or description. Describe the friction and the evidence, never
the reporter -- "an app whose worker speaks to a legacy database", not the
project or the person who found it.

This is a dual-context hazard, not a contributor one: it happens when one session has a
Terp repository and an application built on Terp open at once, and a real detail gets
quoted rather than invented.

Get it right the first time. Git history keeps the original text, the commit list
shows the original subject, and a name that reaches a published package cannot be
edited out of it -- only the whole release can be withdrawn.

Four places it actually gets in: release note (`changelog.d/`) narrative intros, ADR Context
sections, commit subjects and bodies, and test docstrings quoting a real example.
Invent a neutral example instead (`SOME_API_BASE_URL`). If the point cannot be
made without naming someone, it is not general enough for a platform repository.

## Enforced invariants

Enforced by fail‑closed runtime controls **and** build‑time tests — never weaken
a guard to make a change pass:

| Vector | Guard |
|---|---|
| `terp.core` layer‑0 boundary (imports nothing above itself) | [tests/architecture/test_core_boundary.py](../tests/architecture/test_core_boundary.py) |
| Placeholder namespace regressions | [tests/guardrails/test_no_placeholder_namespace.py](../tests/guardrails/test_no_placeholder_namespace.py) |

## Terp conventions

- **Namespace `terp.*`** (never `platform.*`). Modules import only the
  `terp.core` public surface + their declared capabilities — never
  `terp.core._internal`, never a sibling module.
- **Base classes** — `BaseTable`, `BaseSchema` / `BaseUpdateSchema`,
  `BaseService`. Don't redeclare `id` / `created_at` / `updated_at` / `version`.
- For a stored row decision, follow `uv run terp guide business-rules` and the owner-review
  instructions in `AGENTS.md`.
- **Secure by default** — declare a `ModuleSpec` with a `Policy`; routers mount
  behind a deny‑by‑default guard. Raise typed `AppError`s; paginate lists
  (`Page[T]`); cap every `str` field's length.
- **Two‑layer enforcement** — a rule whose invariant is observable at runtime is
  a fail‑closed runtime control *and* a build‑time test; never make the test the
  only control for such a rule. A source‑form rule is build‑time‑only by recorded
  decision: the rule catalog classifies every rule
  (`runtime.applicability`, ADR 0084) and tests fail closed on a missing or
  contradictory classification.

## Reviewing shared record changes

Check existing consumers, the rendered module, both sets of agent instructions and an
executable example. Look for `WriteSessionDep` on projected writes and a denial
in `assert_permission_matrix` for every restricted mutation. Review both endpoints
of a `RowAccess.related` path and who can edit the link. Verify authority again when
saving. The UI can use `available_transitions` and `useVersionedEditor` to show the
current choices and preserve the draft while the record changes.

## Frontend conventions

Frontend UI composes the **`@terpjs/react-core` component surface** — see the catalog in
[packages/frontend/react-core/README.md](../packages/frontend/react-core/README.md).
Enforced by `@terpjs/eslint-boundaries` (strict-only, no modes — ADR 0059) in every source file
under `src/`, not only in `src/modules/` (ADR 0175): token‑styled
primitives only (no raw `<button>`/`<input>`/`<select>`/`<textarea>`/`<table>`/`<dialog>`/
`<form>`), the generated client only (no raw `fetch` / `XMLHttpRequest` / `WebSocket` /
`EventSource` / `sendBeacon`), data collections via `DataView`
([dataview README](../packages/frontend/react-core/src/dataview/README.md)),
design‑token styling (a `style` attribute, a `className` attribute that is not a CSS Module's
own class, and global stylesheet imports are refused in all app source — layout via `Stack` / `Grid` / the page archetypes,
or a component's sibling `Name.module.css`, default-imported, read only as `className={styles.x}`
on a native element, whose local classes, layout and type properties and paint the lint reads:
ink `--color-fg-default` / `-muted` / `-subtle`, surfaces `--color-bg-canvas` / `-surface` /
`-subtle`, `--color-border-*` borders, with ink and type only on an element that holds the app's
own text, ADR 0217; `src/main.tsx` alone imports the token pipeline's three stylesheets, and
`./house-style.css` and `./theme.css` hold tokens and same-origin `@font-face` only, ADR 0225), independent modules (no module imports a sibling, and no code
outside the modules imports into one), in-app links via the router (no raw
`<a href="/...">`), every routed view framed by a page archetype (refused in
development and by `terp verify --profile full` otherwise), optional slot-typed layout contracts (ADR 0079: a checked-in
`layout-contract.json`, which the bootstrap imports and passes as `layout` (declaring it a
second way is refused), constrains each archetype's body
slot to the contract's components, enforced by the `terp/layout-contract` lint half and
a fail-closed runtime DOM check — recipe: `terp guide layouts`),
`UiText` text props, no deep imports, and frontend security defaults
(`dangerouslySetInnerHTML` / DOM HTML-injection sinks / `eval()` / `javascript:` URLs
are refused; static `target="_blank"` needs `rel="noopener"` — use `Markdown` for rich
text). The one governed opt-out is a justified
`// terp-allow-<rule>: <reason>` marker counted against the app's `escape-hatch-budget.json`.

Localization is enforced src-wide: app copy uses `{ id, message }` descriptors or `Trans`, every
target entry is checked in `frontend/i18n.json`, and a new non-English locale supplies a complete
framework `TerpStrings` catalog as well as app messages. Missing/malformed entries and bare or
undocumented verbatim source copy fail the lint/runtime contract; implement the translations in
the same change instead of weakening either guard.

Source of truth: [AGENTIC_PLATFORM_DESIGN.md](../AGENTIC_PLATFORM_DESIGN.md);
decisions in [docs/decisions/](../docs/decisions/). The rule catalog +
violation corpus (ADRs 0080/0081) live here, beside the checkers (ADR 0203): the
backend catalog in `packages/backend/arch/src/terp/arch/catalog/`, the frontend one
in `packages/frontend/eslint-boundaries/catalog/`, each corpus beside its package. A
new rule ships its check, its catalog entry, its corpus cases and its regenerated rule
page (`python tools/generate_rule_docs.py`) in one pull request. The contracts more
than one program reads live in `packages/spec/` (ADR 0235): a package of their own
(`terp-spec` / `@terpjs/spec`, own `VERSION`, released by a `spec-vX.Y.Z` tag), with no
`terp` import and no dependency, consumed as a package, never a repo-relative path
(ADR 0082). A contract and its framework reader land in one pull request.
A change that a user of Terp may notice brings its release note as a file,
`changelog.d/<short-name>.<type>.md` ([how](../changelog.d/README.md)). Never write in
`CHANGELOG.md` or its two copies: a release fills them (ADR 0286).
Run the gate with `uv run coverage run -m pytest -n auto`, then `uv run coverage
combine`, then `uv run coverage report` — all three, since the 100% bar is a
separate control and a plain `pytest` run passes without it, and the report reads
only combined data (ADR 0247). Never `pytest --cov` (see `pyproject.toml` for why).
