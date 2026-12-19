# 0245 — A redesign is announced, and an app can wait for it

- **Status:** Proposed.
- **Date:** 2026-12-19.
- **Relates:**
  - Amends [ADR 0237](0237-the-template-is-published-as-a-repository-generated-from-this-one.md)
    for a release that is not tagged on `main`, here a *line release* (decision 4):
    - decision 3: such a release may be older than the newest release, and it adds only its tag;
    - decision 6: `check-template` renders it by its tag;
    - decision 7: an app on a line follows it with `copier update --vcs-ref`;
    - the consequence that releases are tagged on `main`.
  - Keeps [ADR 0063](0063-lockstep-release-and-publish-pipeline.md): a line release is one
    version for every package.
  - Keeps the consequence of [ADR 0093](0093-semantic-token-layer-and-named-themes.md) that every
    app repaints when it upgrades. This ADR decides when the app learns of it, and how long it can
    put it off.
  - Extends [ADR 0214](0214-a-maintenance-report-says-what-an-app-should-maintain-and-is-no-gate.md):
    `terp upgrade --check` and `terp maintenance` report the app's line.

## Context

App owners report that their app looks different after an upgrade they took for something
else. The versions are not drifting. An app pins every `terp-*` distribution with `==` and every
`@terpjs/*` package to one minor version, a lockfile holds both, and `terp upgrade --check` only
reports. The change comes with an upgrade the app chose.

### When the framework's appearance changes

The Linux screenshot baselines (`apps/workbench/visual/__screenshots__/linux/`, 190 specimens in
midday and 190 in night) record what each component shows. Each release since 0.21.0 was compared
with the release it descends from. A baseline that is changed, removed or renamed with changes
counts. A new specimen and a pure rename do not.

- **Nine of the 33 releases changed a screenshot:** 0.22.0, 0.23.0, 0.27.0, 0.28.0, 0.30.0 to
  0.33.0, and 0.44.0. Each of them also changed `react-core`'s `styles.ts`.
- **The palette changed value in four of them:** 0.28.0 (19 tokens), 0.30.0 (1), 0.31.0 (47) and
  0.32.0 (1). Each count is the tokens whose value changed in a palette both releases have, with
  0.31.0's renamed palettes matched to their earlier names. Each change came with a rewrite of
  `styles.ts` of 64 to 1,268 added lines.
- **From 0.34.0 to 0.52.0, four screenshots changed,** all in 0.44.0.
- **Two changes to `styles.ts` changed no screenshot.** 0.46.0 moved rules onto role tokens that
  kept the values they replaced, and 0.50.0 added a new component's rules.
- **No Playwright upgrade in that period changed a screenshot:** 0.36.0, 0.41.1 and 0.43.0. The
  one since 0.52.0 (#410, 1.65.1 to 1.66.0) repainted two.

Since 0.52.0, 45 pull requests have merged on `main`. Four of them touched the palette,
`styles.ts` or the screenshots. One of the four, #388, changed 45 tokens, 836 lines of
`styles.ts` and all 380 Linux screenshots at once. The other 41 are unrelated, and the next
release carries all 45.

So the framework's appearance changes in redesigns: a few releases close together that move the
palette and the component rules as one design. Between redesigns it is close to still. An app
that needs anything else from a redesign's release takes the redesign with it.

### What an app owner lacks

- **A warning.** The changelog's subsections are a closed set (`Added`, `Changed`, `Deprecated`,
  `Fixed`, `Removed`, `Security`, `Upgrade notes`; `tests/architecture/test_release_versions.py`).
  `terp guide changelog --since` leads with `Security` and `Upgrade notes` only. A redesign is
  described in prose, between the backend entries, and nothing requires that it be described.
- **A way to wait.** Every release is the newest one, and a security fix arrives only in a release
  that may also carry a redesign. The release pipeline publishes only the newest line. A fix
  release for an older line, `v0.52.1` cut from `v0.52.0`, fails as follows. The template steps
  were also simulated:
  - **The template repository.** After the next minor, `verify` refuses the fix release because
    terp-template "holds a newer release" (`tools/check_template_history.py`). Before the next
    minor, the fix release publishes, and `verify` then refuses the next minor: its first-parent
    line no longer passes through the commit terp-template's `main` was built from.
  - **npm.** `npm publish` runs without `--tag` under npm 12.0.2. npm refuses a version lower than
    one it holds unless it is given a tag ("Cannot implicitly apply the "latest" tag …"). npm
    publishes after PyPI, so a fix release would stop with the version on one registry only.
  - **`check-template`.** It runs the README's quickstart, which renders the newest release, and
    refuses unless the app recorded this release (`tools/check_published_template.py`). The
    GitHub Release waits for it, so a fix release's notes would never be published.
  - **Images and the GitHub Release.** The example images are pushed as `:latest`, and the
    GitHub Release is created and edited without `--latest=false`.
  - **The upgrade report.** `terp upgrade --check` and `terp maintenance` name only the newest
    release, and their recipe, a bare `copier update`, renders the newest release.
  - **The changelog guide.** `terp guide changelog --since <version>` stops with
    "no release … in these notes" when the installed notes do not carry the version.
  - **CI.** It runs for `main` only.

### Why the appearance is not frozen instead

The first remedy considered was to hold an app's palette still: a full copy of the tokens in each
app, or dated palettes the framework ships and an app pins. Four facts rule it out.

- **A copy in `theme.css` removes the house style.** `theme.css` loads last (ADR 0225), so a copy
  there overrides the house style.
- **A copy anywhere in the app breaks a palette added later.** `tokens.css` declares midday under
  `:root` and every other palette under `[data-theme='<name>']`, both at the same specificity. A
  copy that loads later therefore wins with midday's values over a palette the framework adds
  after the copy was made.
- **A palette kept by the framework would sit under the next redesign's component rules.** Every
  palette change so far came with a rewrite of those rules. The pinned app would show a
  combination nobody designed and no screenshot covers.
- **Studio writes a house style against one manifest, the newest.** Its theme editor drops an
  override equal to the newest default (`ThemesSection.tsx`), and its stylesheet writer chooses
  selectors from that manifest's palettes. A house style would apply differently in a pinned app.

What an app can be given without those costs is notice of a redesign, and time before it has to
take one.

## Decision

### 1. A change an app would see is announced, under `Looks different`

`Looks different` joins the changelog's closed set of subsections, and joins `Security` and
`Upgrade notes` as a subsection that is read by name:

- `terp guide changelog --since` leads with it;
- the GitHub Release body, which is the tag's own section, carries it.

Each entry says what changed, where an app sees it, and which specimens show it. A renderer
upgrade that repaints specimens is also an entry, which says that an app shows no difference.

- **The release checks that the subsection is there.** `tools/check_looks_different.py` compares
  the Linux baselines at the release's tag with those at the release it descends from (`git
  describe --tags --abbrev=0 --match 'v[0-9]*' <tag>^`). A baseline that is changed, removed or
  renamed with changes counts. A new specimen and a pure rename do not. The check refuses the
  release when anything counts and the version's section has no `### Looks different`.
  - It checks that the subsection exists. What the entries say is the author's responsibility,
    and the reviewer's.
  - It runs in `verify`, which has the full history and refuses before anything is published, as
    `check_pypi_projects.py` and `check_template_history.py` do. The release manager runs it
    before tagging (`docs/RELEASING.md`, step 1).
  - It reads the Linux baselines only, because the win32 lane is not kept current: since 0.52.0
    none of its 366 changed, against all 380 on Linux.
- **The rule was replayed on every release since 0.21.0.** It asks for the subsection in exactly
  the nine releases listed in Context, the renamed baselines of 0.31.0 included. No release
  changed only by adding specimens or renaming them. Today it would ask the next release for its
  redesign, whose screenshots include #410's two.
- **The release shows the change.** The GitHub Release attaches one archive with the before and
  after of each changed midday screenshot. The archive is taken from the two tags, so
  `github-release` fetches the earlier one.

### 2. A redesign ships in a release of its own

A redesign is a change to the palette's values, or to the component rules, that changes how most
screens look. The owner names it in the pull request that brings it. Shipping it works in three
steps:

1. Release what `main` holds.
2. Merge the redesign.
3. Release it.

Merging to `main` pauses from the first tag until the redesign's release has published, a
re-tagged release included. That covers the merge automation and manual merges alike.

The redesign's section carries the redesign and its `Looks different` part only. The release
before it then holds everything except the redesign, so an app that stays there gives up nothing
else. Follow-up corrections to a redesign are ordinary releases with their own `Looks different`
part. They open no second line.

### 3. The release before a redesign is kept on a line for 90 days

The release before a redesign gets a **line**: a branch `release/<major>.<minor>` starting at its
tag, released as the line's next patch version, in lockstep. The line closes 90 days after the
redesign's release.

- **What the line carries:**
  - every item a release on `main` lists under `Security` that applies to the line;
  - the dependency updates the line's own audits flag (`pip-audit` in its CI, and
    `terp maintenance`'s advisories).
- **Timing.** A line release is prepared with the `main` release that carries its security item,
  and tagged with it. The `main` release's notes describe the defect, so line apps are not left
  exposed after the details are public.
- **The first line release also carries the pipeline, workflow and CLI changes of decision 4.**
  A tag runs the workflows of the tagged commit, and an app on the line runs the line's own CLI.
  These changes are the one exception to "security only".
- **Contracts.** The line pins its contracts release. A fix that needs a change to the contracts
  cannot be carried, because contracts are released from `main` (`spec-release.yml`). Its
  `main` release says so under `Upgrade notes`.
- **Cherry-pick only.** `main` is never merged into a line, and a line is never merged into
  `main`. Either merge would carry the redesign one way or the line's history the other.
- **Moving and leaving.**
  - An app moves along the line with `copier update --vcs-ref v<major>.<minor>.<patch>`.
  - An app leaves the line for a release that carries every security item the line has. In
    practice that is the newest release: a line item can come from a release later than the
    redesign, and an older target would drop it.

The cost is real. `Security` appears in 14 of the 33 releases since 0.21.0, so during a window
the line needs about one release for every two or three on `main`. Each one takes the release's
two approvals.

### 4. A line release publishes without disturbing the newest release

Each requirement below was found by reading the pipeline. The template repository steps were
checked on a copy of the repository with no remote, using the release workflow's own refspecs,
local bare repositories as terp-template, and copier 9.19.1 for the apps.

- **The template repository.**
  - **How a line release builds and pushes.** It builds the template history from `main`'s tip
    and pushes only its own tag. `main` does not move, and no published tag moves.
  - **Why build from `main`.** Built from `main`, the line's tag becomes a side commit, which is
    how every later `main` build makes it. Built on its own line, it becomes a chain commit with a
    different parent and identity.
  - **Why not build from the commit terp-template's `main` was built from.** When the line opens
    before the next minor, that commit is the line's own start. The build then skips the line's
    tags as newer than its HEAD (simulated).
  - **Simulated without this rule.** The line's tag sat on a changelog commit after the template
    change, and the next `main` release was refused because the tags differed.
  - **Simulated with this rule.** 0.53.0, 0.52.1, 0.52.2 and 0.54.0 all published, with the line
    released both before and after the next minor. The 0.54.0 build reproduced both line tags bit
    for bit. An app was updated 0.52.0 → 0.52.1 → 0.52.2 → 0.53.0 → 0.54.0 with no conflict and
    no rejected hunk.
  - **Only its own tag.** Every release pushes its own tag. Tags terp-template already holds are
    pushed only when they are identical, and `check_template_history.py` compares them before
    anything is published. Today a `main` release pushes every release tag in its checkout, which
    could publish a line tag whose own release has not published yet.
  - **One release at a time.** Release runs share a concurrency group.
  - **A build made at a line commit**, such as a template Studio bakes, carries no release tag
    with a higher version than the line's. Today it carries the later `main` releases, and
    `copier copy` renders the newest of them, which is the redesign.
- **`check-template`** renders a line release with `--vcs-ref <tag>`. The verbatim quickstart is
  checked for releases from `main`. Its choice of the previous release, the newest older tag by
  version, already gives the line's previous release.
- **npm, images and the GitHub Release.** A release that is not the highest version:
  - publishes to npm with `--tag release-<major>.<minor>`;
  - does not push `:latest`;
  - is created and edited with `--latest=false`.

  A line release that is the highest version, before the next minor ships, keeps the defaults.
- **The changelog.** `main` records each line release's section in version order, below the next
  minor, when the line release ships. `terp guide changelog --since` accepts a patch version
  whose `<major>.<minor>.0` the notes carry, so its guard against a mistyped version stays.
- **The upgrade report.** `terp upgrade --check` and `terp maintenance` name the newest release on
  the app's line beside the newest release. They find it with the package tools they already use,
  constrained to the line: ADR 0214 keeps an HTTP client out. For an app on a line, the recipe is
  `copier update --vcs-ref` to the line's newest release. Before it recommends leaving the line,
  the report warns when the target lacks a security item the line carries.
- **CI** runs on pushes and pull requests to `release/**`, under the same branch protection as
  `main`. An ageing line will turn its online audits red. That is the signal decision 3 relies
  on.
- **`docs/RELEASING.md`** gains the line procedure.
- **Studio (terp-studio, alongside).** Studio upgrades an app with `copier update` to its own
  image's template, without `--vcs-ref`. For an app on a line, Studio needs `--vcs-ref` and a
  template source that holds line releases made after its image. That is a change to Studio's
  upgrade design, not a side task.

### 5. The next release

`main` already holds a redesign (#388) beside 41 unrelated merges, so the next release cannot
carry it alone.

- Its section gets a `Looks different` part, written by hand. It covers the palette, the
  component rules, the phone header, theme and language moving into Settings, DataView's cards,
  and #410's renderer change.
- 0.52 can get its line after the next release has shipped. The template steps were simulated in
  that order, and the other changes of decision 4 do not depend on it. An app that wants to wait
  stays on 0.52.

## What it does not do

- **It does not stop a redesign.** An app sees the change when it takes the redesign's release.
  If it wants security fixes, that is at the latest 90 days after the redesign ships.
- **It does not see what no specimen shows.** The check compares screenshots. A component that no
  specimen shows can change without a `Looks different` entry being required.
- **It does not carry other fixes onto the line.** The line takes security fixes and flagged
  dependency updates only. Other fixes and new features come with the redesign's release.
- **It does not carry a fix that needs a contracts change.**
- **It does not split the release.** A line release is one version for every package (ADR 0063).

## Alternatives not taken

- **Holding the palette still**, as a copy in the app or as dated palettes the framework keeps
  (Context).
- **A line for every release.** It holds every app still, at the cost of a line per release.
  Appearance changes in redesigns, so a line is opened only before one.
- **Holding back `@terpjs/*` while upgrading `terp-*`.** The release is one version (ADR 0063).
  The frontend packages also carry the typed client for the API of the same version.
- **Reverting #388 so that the redesign can ship alone.** The four design merges since 0.52.0 sit
  among 41 others, and taking them out and landing them again risks more than it saves. A line
  for 0.52 gives an app the same choice.

## Consequences

- **An app owner** reads every redesign under `Looks different`, in `terp guide changelog --since`
  and on the release page, with the screenshots before and after. The owner can stay on the
  release before it for 90 days and still receive security fixes.
- **Decision 1 is small and stands alone.** It is one checker, one subsection, the guide's
  ordering and an archive on the release page.
- **Decisions 3 and 4 are a substantial piece of work, and a running cost:**
  - the template build and push rules, and the concurrency group;
  - `check-template`;
  - the npm, image and GitHub Release rules;
  - the changelog guide;
  - the upgrade report;
  - CI on lines;
  - Studio's upgrade design;
  - a line release with two approvals for about every second or third `main` release in a window.
- **A redesign** pauses merging to `main` between two releases.
- **A release from `main` publishes as it does today,** except that it pushes only its own tag.

## What waits

1. **The window's length.** 90 days is proposed; the owner sets it.
2. **The order of building.** Decision 1 first, because it stands alone. Decisions 3 and 4 when
   the owner wants the first line, which for 0.52 can follow the next release.
3. **Before-and-after images for the win32 lane,** if that lane is ever brought up to date.
