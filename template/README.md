# `template/` — client repo skeleton (Phase 5)

A [copier](https://copier.readthedocs.io/) template for new Terp client applications: a
runnable full-stack repo with `create_app` wired to a base-profile control plane, a
discovered capability stack (auth · identity · users · access · audit), one example
module in the canonical five-slot shape, and a React frontend (Vite + `@terpjs/react-core`)
with a matching, auto-discovered module slot — plus CI, `AGENTS.md`, and an architecture
test.

## Use it

```bash
uvx copier copy gh:AITT-NL/terp-template my-app   # the newest release
cd my-app && git init -q && uv sync
npm --prefix frontend install   # frontend deps
# who can reach which route, pinned: write it once and commit it
uv run terp inspect access --app app.main:build --format surface > authz-surface.json
uv run terp check --budget escape-hatch-budget.json   # the architecture gate
git add -A && git commit -qm "Start from the Terp template"
```

Then `uv run terp dev` runs the API and the frontend together. `terp` is installed into the
app's own environment by `uv sync`, so it runs through `uv run`. The app's CI runs
`uv run terp verify --profile full`, which is red until `authz-surface.json` is committed; the
generated app's own README says what the file records and when to write it again.

A later framework release reaches the app with `uvx copier update`, run in the app on a clean
working tree: copier merges what the template changed since the release the app was made from
(`_commit` in `.copier-answers.yml`) into the app as it is now.

The template is written in `template/` in [terp-framework](https://github.com/AITT-NL/terp-framework)
and published at each release to [terp-template](https://github.com/AITT-NL/terp-template), a
repository with `copier.yml` at its root, one commit for each change to that folder and every
release's tag (ADR 0237). Change it in the framework: the published repository takes no
commits of its own. Each release renders its quickstart above from the published repository and
updates the previous release's app to it before the release is announced.

Inputs (see `copier.yml`): `project_name`, `project_slug`, `layout`, the capability
toggles, and `deploy_build`, which says who writes the production build files: `own`
(the template, merged on every update) or `generated` (the framework renders them from
`deployment.json` with `terp deployment render`, and updates leave them alone; ADR 0187).
An existing app changes it with `terp deployment adopt`, never `copier update --data`. The rendered
sources live under `project/` (`_subdirectory: project`), so this README and the
top-level `AGENTS.md` stay out of the generated repo. `terp new module <name>` adds
further modules against the same shape.
