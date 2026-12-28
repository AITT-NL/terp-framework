# Releasing Terp

Terp releases **in lockstep** (ADR 0063): one tag `v<version>` publishes every backend
distribution to PyPI, every frontend package to npm, and the production example images
to GHCR, then creates the GitHub Release. The pipeline is
[`.github/workflows/release.yml`](../.github/workflows/release.yml); the gate refuses a
drifted version at build time (`tests/architecture/test_release_versions.py`).

## One-time registry setup

### PyPI — trusted publishing (OIDC, no token)

The unprivileged `build-pypi` job builds **all** backend distributions and transfers
the resulting bytes as a short-lived workflow artifact. Only then does `publish-pypi`
enter the `release` environment, download those pre-built bytes, and upload them through
one trusted-publishing exchange. It never checks out the repository, installs
dependencies, invokes a build backend, or runs shell code while holding the OIDC token.
Every PyPI project must trust the same publisher identity. On
<https://pypi.org/manage/account/publishing/> add a (pending) publisher **per project
below**, each with:

- **Owner:** `AITT-NL` · **Repository:** `terp-framework`
- **Workflow:** `release.yml`
- **Environment:** `release`

Projects (one publisher each — the distribution names, not the repository name):

| Kernel & tooling | Capabilities |
|---|---|
| `terp-core` | `terp-cap-access`, `terp-cap-audit`, `terp-cap-auth`, `terp-cap-egress`, `terp-cap-eventbus`, `terp-cap-files`, `terp-cap-groups`, `terp-cap-identity`, `terp-cap-jobs-celery`, `terp-cap-leases`, `terp-cap-mail`, `terp-cap-mfa`, `terp-cap-oidc`, `terp-cap-outbox`, `terp-cap-realtime`, `terp-cap-redis`, `terp-cap-scheduler-apscheduler`, `terp-cap-sync`, `terp-cap-tenancy`, `terp-cap-users`, `terp-cap-webhooks` |
| `terp-arch` | |
| `terp-cli` | |
| `terp-migrations` | |

A pending publisher becomes the project on first publish. **All projects must exist
before the first tag**: the lockstep `==` pins mean a partially published release is
uninstallable until every sibling is on the index (`skip-existing: true` makes a
re-run complete the remainder).

`verify` now asks the index that question before anything is uploaded
(`tools/check_pypi_projects.py`, push-only), so a distribution with no project
refuses the release in seconds and names the procedure below. It is a preflight, not
a fix: creating the project is still the manual sequence, and the check is deliberately
absent from the dispatch path because that path is how a project gets created. Before
it existed the answer arrived mid-upload — 0.19.0 published five distributions, then
stopped on `terp-cap-egress`, which was new.

#### Bootstrapping brand-new projects (per-package publish)

PyPI's *pending* publisher is keyed by `(owner, repository, workflow, environment)` and
that tuple must be **unique** — since every Terp project shares the exact same identity,
you can register a pending publisher for only **one** not-yet-existing project at a time.
So the very first publish of each project is done one at a time, through the manual
per-package entry point of the same workflow:

1. On <https://pypi.org/manage/account/publishing/>, register the pending publisher for a
   single project (the four fields above; **PyPI Project Name** = the distribution name,
   e.g. `terp-core`).
2. Run the release workflow manually against that project — either in the Actions UI
   (**release → Run workflow → branch `main` → `package`**) or from the CLI:

   ```bash
   gh workflow run release.yml -f package=packages/backend/core
   ```

   This runs the full gate, then builds **only** that distribution outside the privileged
   job and publishes its transferred artifact through the same trusted-publishing step
   (same `release` environment), so it is attested exactly like a tagged release. It
   creates the project and converts the pending publisher to an **active** one bound to
   the project. The workflow refuses a manual publish from any branch other than the
   repository's default branch.
3. Once the project exists, its active publisher no longer occupies the single pending
   slot — register the next project's pending publisher and repeat.

The dispatch publishes to PyPI only; it never publishes npm, pushes images, or creates a
GitHub Release (those legs stay tag-only). Use the same entry point later to **backfill**
a single distribution whose upload failed mid-release
(`gh workflow run release.yml -f package=packages/backend/capabilities/<name>`).

Since ADR 0203 the rules live here: the backend catalog in `terp-arch`, the frontend catalog
in `@terpjs/eslint-boundaries`, their corpora beside those packages, and the runtime security
cases in `tests/runtime_security/`. **A rule lands in one pull request in this repository**,
with its catalog entry, its corpus cases and its regenerated rule page
(`python tools/generate_rule_docs.py`), and no contracts release is involved.

### The contracts: `terp-spec` / `@terpjs/spec` (ADR 0235)

The contracts more than one program reads live in `packages/spec/`: the deployment, workbench
and layout declarations, the resolved deployment, the check-report and findings formats, the
assurance profile, the dependency audit and risk acceptance, the business-rule records and the
conversation stream. They keep their own version (`packages/spec/VERSION`, with its own
`CHANGELOG.md`) and their own release, and the lockstep `v*` release never builds or publishes
them. Up to 0.52.0 they were released from AITT-NL/terp-spec.

**Changing a contract** is one pull request with the framework code that writes or reads it.
Bump `packages/spec/VERSION` and add its `CHANGELOG.md` entry (pre-1.0: a changed or added
contract bumps the minor, prose the patch). Once a version is out, a change to a file it ships
cannot skip that bump: where PyPI or npm carries `packages/spec/VERSION`, every file the wheel
and the tarball ship must equal that release's, by content (`tools/check_spec_shipped.py`, in
the `contracts` job of `ci.yml`, in `spec-release.yml` and in the platform release). The
registries keep the bytes they took and the contracts' release skips a version they carry, so a
shipped file changed under a published version would reach no app. What no manifest ships is
not compared: the suite, the changelog, and the README and license npm packs on its own. Then
move **nine** declarations with the version: the four pins (`pyproject.toml`'s dev group,
`packages/backend/cli/pyproject.toml`, and the `package.json` of
`packages/frontend/eslint-boundaries` and `packages/frontend/react-core`),
the two constants that name the check-report format the toolchain writes
(`terp.arch.SPEC_VERSION` and the ESLint adapter's `SPEC_VERSION` in
`packages/frontend/eslint-boundaries/src/spec.js`), and the `SPEC_RELEASE` of
the three mirrored contracts (`terp.arch.deployment`, `terp.arch.workbench` and
`terp.arch.deployment.resolved_check`, the resolved deployment's), which moves with the version
even when the release leaves their files as they were; copy over any file it changed. Then
re-lock (`uv lock`, and `npm install` for `package-lock.json`, which links `@terpjs/spec` to the
workspace). `test_repo_split_readiness.py`, `test_check_json.py` and the three mirror tests fail
the build if any of them skew. The `SPEC_RELEASE` an app's release records is the one a runner
keys on, so the runner must read a contracts release before an app pinning a framework that
names it is deployed. It reads the ones it carries and, from runner 0.7.0, a newer one that
leaves the deployment schema as it was. Studio must read a new kind of rule before a framework
release can write it, because an owner approves rules there. It also takes the contracts over
from their tag before it pins a framework release that names them.

**Releasing the contracts** comes before the framework release that pins them: `terp-cli`
depends on `terp-spec` at run time, and the platform release's `verify` job refuses a tag whose
pinned contracts release is not on PyPI and npm (`tools/check_spec_published.py`). From a
commit on `main` whose `packages/spec/VERSION` is `X.Y.Z`:

```bash
git tag spec-vX.Y.Z <commit> && git push origin spec-vX.Y.Z
```

`spec-release.yml` then holds the tag to `VERSION` and to merged history, runs the contracts'
suite at that commit, refuses a version a registry already carries with other bytes than the
tree's, publishes PyPI before npm (both idempotent, so a failed run is re-run as is), and
makes a GitHub Release from the CHANGELOG section that never takes the platform's "latest".
One-time setup, by the owner, before the first `spec-v*` tag:

- **PyPI**: on the `terp-spec` project's publishing settings, add a trusted publisher: owner
  `AITT-NL`, repository `terp-framework`, workflow `spec-release.yml`, environment `release`.
- **npm**: set `@terpjs/spec`'s trusted publisher to the same identity.
- **GitHub**: allow `spec-v*` tags in the `release` environment's deployment rule (below).
- **Required checks**: add the `contracts` job of `ci.yml` to `main`'s branch protection.

The assurance profile and the two dependency contracts have no byte copy in `terp-arch`.
`terp.cli.dependency_risk` reads a dependency audit and a risk acceptance with the schemas'
patterns, fields and limits restated. `test_dependency_risk.py`
holds those constants to the pinned release and runs its fixtures through the reader. It also
breaks the pinned schemas one change at a time at every field of a valid document, and requires
the reader to refuse each document the schema refuses. `test_dependency_scan.py` validates what
a scan writes, and `test_cli_verify.py` every assurance claim the toolchain composes. So a
release that adds or moves a rule fails there until the reader or the writer applies it,
wherever one of the values those tests try breaks that rule. Read the schema diff between the
two pins as well: a rule no tried value breaks is one only a reader notices.

**An assurance lane may be realised here ahead of the release that declares it.** The lane
vocabulary is pinned in two places — the schema's enum and `ASSURANCE_LANES` here — and
`test_assurance_lanes_mirror_the_pinned_spec_vocabulary` holds them equal against the
installed release. A lane realised here first goes in `_AWAITING_SPEC_RELEASE` in
`tests/architecture/test_cli_verify.py`, and comes out when the pin reaches the release that
declares it; `test_no_lane_awaits_a_spec_release_it_already_had` fails on a name left behind.

**Check what the contracts release actually ships, not what its changelog says it ships.** A
schema declared in `packages/spec/` but missing from its packaging manifests installs as an
absence, and an absence is what a skip-guarded parity test reads as a pass — terp-spec
0.26.0 shipped exactly that way and needed 0.26.1 to carry the file it announced.

### GitHub — the `release` environment

Create an environment named `release` (Settings → Environments). `publish-pypi`,
`publish-npm` and `publish-template` run in it; the PyPI trusted publishers above bind to it,
and it holds the template's deploy key (below). Configure **Deployment branches and
tags** as **Selected branches and tags**, allowing only the default branch (`main`),
release tags (`v*`) and the contracts' release tags (`spec-v*`, ADR 0235). Require reviewers: a tag release and a manual per-package publish
both cross a registry trust boundary and should have an explicit approval gate. Disable
administrator bypass. Prefer an independent organization-member reviewer with
self-review prevention; GitHub does not accept an external collaborator for that role.

### npm — the `@terpjs` scope, via trusted publishing (OIDC, no token)

1. Ensure the npm account owns the `@terpjs` organization/scope.
2. On <https://www.npmjs.com/> add a trusted publisher to each of `@terpjs/contract`,
   `@terpjs/eslint-boundaries`, `@terpjs/react-core` and `@terpjs/conformance`, with the
   same identity the PyPI publishers use: owner `AITT-NL`, repository `terp-framework`,
   workflow `release.yml`, environment `release`.

**No `NPM_TOKEN` secret.** `publish-npm` upgrades npm past 11.5.1 and exchanges the job's
`id-token` for a short-lived registry credential, exactly as `publish-pypi` does — so there
is no long-lived npm credential stored anywhere, and provenance is emitted automatically
rather than asked for. An earlier version of this runbook told the operator to create an
automation token and store it here; a secret nothing reads is worse than no secret, because
it looks like the thing granting the access.

Provenance still requires each `package.json`'s `repository.url` to match this repository —
they point at `git+https://github.com/AITT-NL/terp-framework.git`.

### GHCR — nothing to configure

`publish-images` authenticates with the workflow's `GITHUB_TOKEN` (`packages: write`).
It publishes the **example app's** production images
(`ghcr.io/aitt-nl/terp-example-backend`, `…-frontend`); client projects build their own
images from the published packages. Ensure organization settings allow Actions to
create packages.

`build-signer` publishes the **signer image**, `ghcr.io/aitt-nl/terp-signer:v<version>`, the
same way (ADR 0228 decision 6). It is pushed by digest; `attest-signer` attests its build
provenance, and only then does `tag-signer` give it the release's tag. An app's release
workflow, in the app's own repository, runs the signer of the newest framework release,
whatever version the app pins. So the package must be **public**. GitHub creates a package
private and offers no API to change that. After the first release that publishes it, open the
package's settings once and change its visibility to public. Until then, an app's release
workflow cannot pull it.

**Who may make a `v*` tag is who may make a signer.** An app trusts a signer image because its
attestation says this repository's `release.yml` built it at a `v*` tag. Anyone who can create,
move or delete such a tag can run an edited `release.yml` under that name. So a tag ruleset
on this repository must limit creating, updating and deleting `refs/tags/v*` to the release
managers. Without it, the attestation proves less than an app's workflow relies on.

### The template repository (ADR 0237)

Each release pushes `template/`'s history to `AITT-NL/terp-template`, the repository the
template's quickstart renders from (`TEMPLATE_REPOSITORY` in `release.yml`). Before the first
release that does, set it up once. Until the repository exists, `verify` refuses every release
before anything is published.

1. **Create `AITT-NL/terp-template`, public and empty.** Add no README, licence or
   `.gitignore`: the first push brings the whole history, and a commit GitHub made is one no
   release made, which `verify` refuses. Give it a description that
   says where to change it, for example "The Terp app template, published from terp-framework's
   `template/` at every release. Change it there." Turn off Issues, Wikis and Projects.
2. **Make a key pair for it alone:**

   ```bash
   ssh-keygen -t ed25519 -N "" -C "terp-framework release to terp-template" -f terp-template-deploy
   ```

3. In terp-template, open **Settings → Deploy keys → Add deploy key**. Paste
   `terp-template-deploy.pub` and tick **Allow write access**. It is the only key with write
   access to the repository, and it reaches no other.
4. In this repository, open **Settings → Environments → `release` → Environment secrets**.
   Add `TEMPLATE_DEPLOY_KEY` with the contents of `terp-template-deploy` (the private half).
   Then delete both files. Only `publish-template` reads it, and that job checks nothing out and
   runs no code of this repository's.
5. Give terp-template a ruleset that blocks force pushes to `main` and deleting it, and that
   restricts updating and deleting tags. The release never forces and never moves a tag, so
   the ruleset costs it nothing. What the ruleset stops is anyone else doing either: an app
   records a tag and a commit, and a moved one is an app `copier update` can no longer follow.

Without the repository or the secret, a release still publishes PyPI and npm. It then stops at
`publish-template` with a refusal that names this section, before its GitHub Release. Set both
up and re-run the failed jobs.

## Cutting a release

1. Bump the version and write the release notes ("Version bumps", below), and merge that.
   `uv run pytest tests/architecture/test_release_versions.py` proves the lockstep.
   If the release adds a distribution, bootstrap its PyPI project first (above);
   `uv run python tools/check_pypi_projects.py` answers that locally, and `verify`
   refuses the tag if you skip it.
2. Confirm CI is green on `main` at the release commit — and if you check locally first,
   run the command the workflow runs, not an approximation of it:

   ```bash
   uv run coverage run -m pytest -n auto && uv run coverage combine && uv run coverage report
   ```

   `pytest` alone is not the gate. Coverage is `fail_under = 100`, so a passing suite and a
   passing gate are different claims: 0.15.0's first tag failed on six uncovered statements
   with every test green. Nothing published (the publish jobs skip when `verify` fails, so
   the version was not burned), but the tag had to be moved and re-pushed.
3. Tag `main` and push (do **not** pre-create a GitHub Release in the UI — the workflow
   creates it after all three publishes succeed). `verify` refuses the tag while a release note
   still waits in `changelog.d` ("If a release note is left", below). A release tagged on a
   branch that changed `template/` leaves the next release unable to publish its template
   (ADR 0237):

   ```bash
   git tag v0.1.0
   git push origin v0.1.0
   ```

4. Watch the `release` workflow: `verify` (tag ↔ version, the template history + the full
   gate, both stacks) fans out to `build-pypi` and `publish-images`, and `publish-npm` runs **after**
   `publish-pypi` rather than beside it — the serialization is deliberate and the reason is
   below. `build-signer` also waits for `publish-pypi`, since it builds the signer image from
   the wheels PyPI now serves, checked against the index, and fills its release table from the
   index; `attest-signer` then attests the digest it pushed, and `tag-signer` tags it.
   `build-template` synthesizes the template's history beside the gate, and `publish-template`
   pushes it to terp-template once PyPI holds the release. It enters the `release` environment
   together with `publish-npm`, so the two share one approval. `check-template` then runs the
   template's quickstart against the published repository. It waits for both registries to serve
   the release, runs the app's own `terp verify --profile full`, and updates the previous
   release's app to this one. Then `github-release` publishes the tag's authored notes.
   Both publish jobs enter the `release` environment, and the run parks **twice** — once
   before `publish-pypi` and again before `publish-npm`. Expect to approve two deployments
   for one release. GitHub shares an approval between jobs that enter a protected
   environment *together*, and `publish-npm` needs `publish-pypi`, so it enters later and
   counts as its own deployment. This runbook said "the approval is per run, not per job"
   until 0.15.0 released and it parked the second time; the sentence mattered because the
   warning below is that a version only one registry accepted can neither be completed nor
   withdrawn, and approving once then walking away lands in exactly that state.
5. Verify installability from a clean project: `uv add terp-core terp-cli` and
   `npm install @terpjs/react-core` resolve at the new version. Give npm a few minutes
   first: it accepts a publish and serves the version some minutes later (0.31.0 took about
   four), and until then the version 404s and `latest` still names the previous release. And
   ask it past your own cache, with `npm install --prefer-online`, or `npm view` answers from
   the copy it fetched before the publish, which reads exactly like a publish that failed.

### If a publish job fails partway

Fix the cause (usually a missing trusted publisher or scope permission) and re-run the
failed jobs from the same tag run: the PyPI upload (`skip-existing`), the npm loop
(version-exists check), and the GitHub Release step are all idempotent, so a re-run
publishes only what is still missing.

`build-signer` can be re-run on its own for a week, as long as the distributions it takes
are kept. Re-run **only the failed jobs**, never every job. A re-run of every job builds the
distributions again, while the index keeps the first upload, so the signer's check then finds
the index serving other wheels than the run built, and refuses. A re-run pushes a new digest,
which `attest-signer` attests and `tag-signer` tags. A digest pushed earlier but never
attested is one no app's workflow runs, and no tag names it. If the table step says the index
does not serve a wheel yet, re-run it once PyPI does. If it says the index serves another wheel
and no job rebuilt it, stop: someone else uploaded that file, and no signer may carry it until
you know who.

The two registry legs run in sequence, PyPI first, so a failure there leaves npm
untouched. That ordering is deliberate and load-bearing: both registries are immutable,
so a version only one of them accepted can neither be completed nor withdrawn — the
number is burned for every published artifact while still being pinnable (each
distribution in the table above, and each `@terpjs/*` package). PyPI goes
first because it is the leg that publishes a built artifact and can therefore fail on
one. (`terp-spec` 0.21.0 is the worked example of the alternative.)

### If a release note is left

Between releases, notes wait in `changelog.d`. On a tag, `verify` refuses one that is left there
(`tools/release_notes.py check-release`) and names the files. It usually means that a pull request
was merged after the notes were written. Nothing has been published, so the version can still be
tagged again. Delete the tag. Then, on a branch from `main`, take back what the first run did and
write the section again, now with every note:

```bash
git push origin :refs/tags/vX.Y.Z && git tag -d vX.Y.Z
git checkout <the commit that wrote the notes>^ -- CHANGELOG.md changelog.d
uv run python tools/release_notes.py write X.Y.Z
```

Merge that, and tag again. If the pull request was merged after the release commit, you can also
tag the release commit itself. It holds no waiting note, and the late change goes into the next
release.

### If verify refuses the template history

On a tag, `verify` reads terp-template before anything is published
(`tools/check_template_history.py`). When it refuses, nothing has been published, and the version
can still be tagged again. Its message names one of these causes:

- **It cannot read the repository.** The repository does not exist yet, or it is private. Set it
  up as in "The template repository", and re-run the workflow.
- **Its `main` carries no `terp-framework-commit:` trailer.** The repository was created with a
  README or a licence, so a commit that no release made is on it. Before the first release, delete
  the repository, create it again empty, and re-run the workflow.
- **It already holds a newer release.** Publishing an older one would move its `main` back.
  Release a version newer than the one the message names.
- **The commit its `main` was built from is not on this release's first-parent line.** The
  template's history follows the release's first parents. An earlier release was tagged on a
  branch that changed `template/`, and `main` went on without that branch on its first-parent
  line. Delete the refused tag, then tag the release again on a commit whose first parents pass
  through the published release, and move `main` to that commit. A pull request cannot do this:
  its merge commit puts `main` first again. A release manager pushes it:

  ```bash
  git push origin :refs/tags/vX.Y.Z   # the refused tag: nothing was published from it
  git switch --detach vPREV           # the newest release terp-template holds
  git merge --no-ff -m "Carry vPREV on main's first-parent line" origin/main
  git push origin HEAD:main           # a fast-forward: the merge descends from main
  git tag vX.Y.Z && git push origin vX.Y.Z
  ```

- **It names a commit this checkout does not hold.** `verify`'s checkout lost the whole history.
  Put `fetch-depth: 0` back.

### If the template push is refused

`publish-template` never forces, and `verify` has already checked that this release's first-parent
line passes through what terp-template's `main` was built from. So the push is a fast-forward that
adds commits and tags and moves none, and a refusal means one of these:

- **The key cannot write.** `TEMPLATE_DEPLOY_KEY` is missing, is another key, or its public half
  was added without write access. Fix it as above, and re-run the job.
- **The history changed.** `main` in terp-template is not an ancestor of this build, or one of
  its tags names another commit than this build's tag of the same name. The synthesis in
  `tools/build_template_repo.sh` changed, or a tag in this repository was moved. Stop: every
  app made from the template records those commits, and forcing would strand them.
  `tests/architecture/test_template_repo_build.py` holds the synthesis; find what changed it,
  and put it back.

A re-run publishes the same history, so a push that already landed answers "Everything
up-to-date".

`check-template` runs after the push, so the template is already public when it fails. If it says
a registry does not serve the release yet, re-run it. If the quickstart, the app's gate or the
update fails, the published release does not do what its README says: fix it in a patch
release, which publishes on top.

## Version bumps

Bump **every** backend `pyproject.toml`, every frontend `package.json` and the template
pins, and write the release notes, in one commit — the gate enforces the lockstep. One command
turns the notes that wait in `changelog.d` into the new section of `CHANGELOG.md`, refreshes the
two copies that ship with `terp-core`, removes the files, and stages all of it (ADR 0286):

```bash
uv run python tools/release_notes.py write <new-version>
```

Read the section before you commit it. Then tag `v<new-version>`.

Leave the contracts' pins (`terp-spec==`, `@terpjs/spec`) alone even where they read like the old
version: they follow `packages/spec/VERSION`, not the lockstep (ADR 0235), and
`test_every_spec_pin_names_the_contracts_version` refuses one moved with it.
