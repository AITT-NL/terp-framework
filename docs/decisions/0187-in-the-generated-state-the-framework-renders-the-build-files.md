# 0187 — In the generated state the framework renders the build files, and a release is signed by a job that never runs the app

- **Status:** Proposed. Revised after four rounds of adversarial review (see *Debate*). Built in
  0.35.0, as decision 8's second to sixth pull requests. The second: the tables and the
  kind recipe, the generator (`terp.arch.deployment.generate`) with its golden samples,
  properties and import allowlist, the truth rule's compose unescaping, `terp jobs worker
  --forever`, the `--ignore-scripts` measurement, and the template's three build files replaced
  by the seed's render. The third: the mirror of the Terp Standard's schema with the two words,
  the reader accepting `generated` together with the rule
  `deployment_generated_files_match_their_render`, `terp verify --only generated` and `terp
  deployment render [--check]`, and the truth rule's restated mount. The fourth: the copier
  question, the `.jinja` seed, the `_exclude` entries, Dependabot, the upgrade recipe, the
  template's `AGENTS.md` and README, `terp deployment adopt`, the answers agreement made red for
  answers that predate the question, the round trip in template acceptance and the generated
  reference lane. The fifth: `terp release build`, `gate` and `sign`, the manifest, DSSE, the
  signer image and `terp promote`'s changes, held by `test_release_*.py` and
  `test_signer_context.py` with throwaway keys. The sixth: the release lane,
  `tests/release_lane/`, which runs all of it on a Docker engine in CI's `release-lane` job
  (held to that job by `test_ci_release_lane.py`), and the four fixes its first runs found; see
  *How it was built*. Held by
  `tests/architecture/test_deployment_generator.py`,
  `test_deployment_generated.py`, `test_deployment_adopt.py`, `test_copier_round_trip.py`,
  `test_dockerignore.py`, `test_deployment_truth.py`, `test_cli_jobs.py`, `test_cli_version.py`,
  `test_prod_profile.py`, `test_template_build_inputs.py`, `test_template.py`,
  `test_compose_workbench.py` and `test_reference_app.py`. The two words and the rule ship in
  terp-spec 0.40.0, which is not published yet, so the spec pins stay where they are; see *How
  it was built*. Amended 2026-10-22 by
  [ADR 0191](0191-readiness-asks-the-stores-a-deployment-requires-and-a-worker-reports-a-heartbeat.md):
  a worker and a scheduler are checked on the heartbeat their own loop writes (decision 5, and
  decision 9's open item on their health, which it settles). Amended 2026-11-04 by
  [ADR 0200](0200-a-release-is-signed-only-over-a-green-release-profile.md), proposed and built
  in 0.36.1: the gate records
  every check of the release profile beside its assurance document, and `sign` signs only over
  a green profile whose claim holds, reading the gate's document in the version the commit's
  pinned `terp-cli` writes (decision 6). Amended 2026-11-08 by
  [ADR 0198](0198-a-static-site-is-a-web-unit-the-framework-builds-from-a-recipe-it-owns.md),
  accepted that day and built in 0.40.0: a web unit that names the `static-site` recipe gets a
  fourth generated file, `site/Dockerfile.prod`, and is the one second web unit that renders
  (decisions 1 and 5); the site image's SBOM is read from `site/package-lock.json` (decision
  6); and the fixed list gains the site's port and image (decision 9). Amended 2026-11-08 for
  0.41.0: a web image's SBOM is read from the lock that image installs, and a web image with
  none is refused; and `terp promote` checks the schema hash of its own release and refuses a
  word an older declaration's release does not have (both decision 6). Amended 2026-11-23 by
  [ADR 0219](0219-a-release-builds-its-conformance-suite-into-an-image-of-its-own.md), proposed
  that day: a checkout that commits `conformance/package-lock.json` gets a fifth generated file,
  `conformance/Dockerfile.prod`, on a fifth base, Playwright's; the plan builds it as an image no
  service runs; and `sign` records it as `outputs.suite` (decision 6). Amended 2026-11-24 by
  [ADR 0220](0220-a-deploy-tools-edge-adds-its-hop-and-a-release-records-the-framework-it-runs.md),
  proposed that day: `sign` records the `terp-core` the lock pins as `inputs.framework`, and
  refuses a lock that pins no single one (decision 6). Amended 2026-12-23 by
  [ADR 0263](0263-a-health-check-costs-little-and-an-image-ships-pythons-library-compiled.md), proposed
  that day: the fixed probe asks over a socket instead of with `urllib`, the backend image also
  ships Python's own library compiled, a web image runs two nginx workers (decisions 1 and 2), and
  a heartbeat is checked every 15 seconds instead of every 10 (decision 5).
- **Date:** 2026-10-21
- **Relates:** amends [ADR 0062](0062-production-deployment-profile.md) decisions 1 to 4, on top
  of its 2026-10-21 amendment; amends [ADR 0184](0184-a-deployment-declares-its-units.md)
  decision 9 (`terp release` becomes three jobs; `terp promote` gains an envelope and an escape
  audit) and, for the new `generated` check only, decision 5's never-red list; is the record ADR
  0184 decision 4 promised for `"build": "generated"`, and settles three of its open items (the
  adoption command, the manifest's signature format, how `terp promote` gets its key). Builds on
  [ADR 0185](0185-a-release-declares-the-schema-window-it-accepts.md) (the per-release tag),
  [ADR 0110](0110-an-app-declares-which-parts-of-its-dev-topology-are-load-bearing.md),
  [ADR 0111](0111-flexibility-is-bounded-by-legibility-not-by-capability.md) (the degradation
  test), [ADR 0141](0141-the-gate-scans-every-deployable-not-only-the-mounted-one.md),
  [ADR 0092](0092-typed-route-params.md) (generate, commit, gate),
  [ADR 0063](0063-lockstep-release-and-publish-pipeline.md),
  [ADR 0124](0124-a-declared-variable-may-name-the-services-that-see-it.md),
  [ADR 0084](0084-runtime-applicability-classification.md),
  [ADR 0080](0080-terp-standard-rule-catalog-and-violation-corpus.md),
  [ADR 0082](0082-repo-split-readiness-spec-as-a-package.md),
  [ADR 0024](0024-health-endpoints-and-pool-config.md),
  [ADR 0104](0104-the-spa-document-carries-its-own-security-headers.md) and
  [ADR 0150](0150-mail-leaves-through-one-declared-relay.md). Supersedes nothing.

---

## Context

ADR 0184 put `generated` in the schema from its first release; every toolchain still refuses it
("this toolchain cannot honour generated; upgrade, or declare own"). This is the generator it waits
for.

In the `own` state, where every declared app sits today, the template owns `Dockerfile.prod`,
`frontend/Dockerfile.prod` and `docker-compose.prod.yml`, and every `copier update` merges them
three ways into whatever the app made of them. An app that grows a worker, a scheduler, a companion
or a files volume edits the template's profile and conflicts on every update after. Nothing
guarantees the files build, install the audited locks or keep secrets out. And the hardening that
shipped with ADR 0184 (lock-exact installs, layers, no cache mounts, a `.dockerignore` held path by
path to `.gitignore`, `terp verify --only locks`) reaches such an app only as a merge.

The constraints:

- **Consumers read committed files at fixed paths:** deploy-safety reads `docker-compose.prod.yml`,
  the profile and build-input tests read the Dockerfiles, `terp docker dev` and `terp smoke` need
  the profile, and Terp Studio's release build today builds both production Dockerfiles and refuses
  when either is missing.
- **The declaration is agent-editable**, and compose interpolates `${...}`. The schema's
  health-path pattern admits `$`, `'`, `(` and `;`.
- **Cutting a release runs the app:** its tests and conformance suite in the gate, the dev stack the
  suite needs, install-time code of its dependencies, its build backend and bundler configuration
  during the build. A change that reaches a release, an agent's or a locked typosquat's, runs there.
  Whatever holds the signing key, and whatever writes into the build context, must not run it.
- **Rollback must not depend on the framework version** a release was cut with.
- **A framework update is a change like any other**, made in a copy, checked, and published; a
  missed re-render must turn that copy red.
- **The manifest needs a signature format** (decision 6 settles on DSSE) and must record the Terp Standard
  release its declaration was validated against.

## Decision

**1. Three generated files; the template's own three are their render of the seed.**

| Path | Rendered when | From |
|---|---|---|
| `Dockerfile.prod` | a unit runs the backend image (no `kind`, role not `web`) | nothing in the declaration in this version: a constant of the framework release, with the base-image table's digests |
| `frontend/Dockerfile.prod` | a `web` unit | the same |
| `docker-compose.prod.yml` | always | the declaration, the project name, the datastore table and its kind recipes |

A generator-owned path the declaration renders nothing for must be absent. A tool that builds both
Dockerfiles unconditionally (Studio's release build today) cannot release a generated app without a
`web` unit until it builds only what the units need; until then `terp release` alone can.

**The Dockerfiles take no declaration input in this version.** The system-package table ships
empty, lifecycle-script exceptions wait for a measured need, a volume mounts only at `var/files`
(the mount point the image already makes), and the backend image carries no `HEALTHCHECK`: the
profile probes each `api` unit on its declared liveness path and each worker and scheduler on
the heartbeat its loop writes (ADR 0191), and any other unit that serves no request has no check
at all (decision 5).

**The template's files are the render of the seed** (`db`, `migrate`, `api`, `web`, `"build":
"generated"`), held byte for byte by a test, with the slug left as the template's placeholder. So
template and generator cannot drift, a hardening change is made once, and adopting `generated` in
a template-shaped app at the same template version changes no build file. That holds for every
answer the seed renders on: with the files capability on, the seed also declares the files
volume, and the template's profile is the render of that seed (amended in 0.35.0; *How it was
built*). Becoming that render
changes the template once, in these places, and an `own` app that edited the same lines meets them
as one merge:

- **Both Dockerfiles:** a header true in both states, and bases pinned by digest from the
  base-image table instead of by tag.
- **`Dockerfile.prod`:** "the same image backs the one-shot `migrate` job and the `api` server"
  becomes "every unit built from the checkout but the web tier". The image drops its
  `HEALTHCHECK`, which every unit on it inherited: a worker, a scheduler or a companion serves no
  HTTP, so each turned unhealthy and `docker compose up --wait`, which a deploy runs, failed
  every deployment of a profile that ran one (measured, *Consequences*). And it ships its
  bytecode: the dependencies are compiled in the dependency stage and the two source roots after
  they are copied, each in its own layer, with `python -m compileall --invalidation-mode
  checked-hash` (PEP 552), which records a hash of the source rather than an mtime, so the same
  lock compiles to the same bytes. The image's user cannot write the environment and
  `PYTHONDONTWRITEBYTECODE` stays, so before this every process start compiled the platform
  again: on a loaded host, importing the app took about 11.5 s where it took about 2 s compiled;
  on a quiet one, the platform's import is 6.2 s against 3.2 s (*How it was built*).
- **`frontend/Dockerfile.prod`:** `npm ci --ignore-scripts`, and `npm run build --ignore-scripts`
  under `RUN --network=none`. Measured before it was made (*Consequences*): nothing in the
  template's lock or the reference app's needs a lifecycle script.
- **The profile:** a declaration-neutral header pointing to `terp guide deployment` in place of the
  seed's topology and its override advice; per-service comments that state only what is true of
  their element; no `project_name` on the first line; the `api` healthcheck passing its path to a
  fixed probe as an argument; and `migrate` and `api` each listing `.app.env` then `.app.<id>.env`
  while `x-backend` keeps `.app.env`, so services an app added still inherit it.
  `test_prod_backend_forwards_app_declared_env` changes deliberately for those two lists; `web`
  keeps no environment file and its fixed healthcheck. The comments are ASCII, as every rendered
  byte is (decision 2), so the template's dashes and ellipsis become hyphens and dots.
- ADR 0185's per-release tag, `TERP_RELEASE_TAG` on both image names, arrives through the
  generator when that ADR is built; it is that ADR's change.

The header, identical in each file:

```
# Rendered by `terp deployment render` from deployment.json (ADR 0187). Where deployment.json
# says "build": "generated" this file is the generator's: change deployment.json and render
# again, never this file. Under "build": "own" it is the app's to change.
```

**Inputs, a closed list:** `deployment.json` through the typed reader; `[project].name` from
`pyproject.toml`, used verbatim and refused when compose or Docker would not accept it as a project
or repository name; whether `frontend/package-lock.json` exists, the one fact of the tree it needs
(a `web` unit is built from it, decision 5); and the framework release's tables in `terp-arch`,
passed in rather than read: the datastore table, a new
base-image table (the template pins the same digests, held by a test), a new system-package table
(empty), and a new framework-internal kind recipe per datastore kind (its data path, its
healthcheck, its own environment such as `POSTGRES_USER`, the `:?`-required `POSTGRES_PASSWORD` and
`POSTGRES_DB`, and the variable backend units reach it through). Not inputs: the locks (the
Dockerfiles copy them; `locks` checks them), `environment.schema.json` (each backend unit loads
`.app.env` and `.app.<id>.env`, both optional), companion roots (they ship inside the app wheel
because `[tool.hatch.build.targets.wheel]` lists them), the clock, the environment, git, the
network, the app's code.

**Environment files stay out of git and the image, checked by path.** The two ignore files stay the
template's. In the generated state the `generated` check asks only whether `.env`, `.app.env` and
`.app.<id>.env` for each unit that loads one are ignored by git and left out of the build context,
using git's own `check-ignore` and a matcher with Docker's own semantics (character classes,
negated classes, `**`, exceptions, parent exclusion). A pattern either cannot read is a finding,
never a crash.

**Two new words** (decision 8): `generator.systemPackages`, valid only beside `"build":
"generated"`, refused beside `own`, every name refused against the empty table with the allowed
list; and `volumes[].mount`, `{"path": "var/files", "units": [...]}`, a restatement the truth rule
checks in the `own` state (any path inside `var/`) and a rendered, required field in the
`generated` state (only `var/files`).

*Considered and rejected.*
- **Committing nothing.** Breaks every consumer, and no reviewer sees what runs.
- **Generating only the profile.** A generated app could then edit its Dockerfiles, and the build
  guarantee would mean nothing; taking them out of the merge is generating them, even as constants.
- **Keeping the template hand-written**, held to the generator structurally. Two authors of one
  text drift where the test does not read.
- **Comments copied from the template as fixed text.** Many are true only of the seed.
- **Normalising the project name** (`_` to `-`). The render would differ from the template for
  every slug the template already renders; refusing what compose and Docker refuse is enough.
- **Declaration inputs to the Dockerfiles now** (system packages from a dated archive, script
  exceptions, other mount paths, a declared image healthcheck). No exit test needs them, and each
  adds machinery and an escaping surface.
- **Per-Dockerfile ignore files, a `.gitignore` block, or holding the two ignore files to each other
  in an app.** The hardened files already carry the patterns; the first two add a second author,
  the third reddens edits that leak nothing.

**2. Plain Python emitters in `terp-arch`, byte-stable, one encoder per grammar.**

`terp.arch.deployment.generate` is a pure function from the reader's `Declaration`, the project
name, the lock's presence and the tables to a map of path to bytes, or to refusals in the
reader's finding shape; all files or none. It imports the standard library's text tools and the
reader's own modules only - the reader and the tables, which the caller loads - held by an import
allowlist test, and does no I/O. Its version is `terp-arch`'s, which ADR 0063 keeps lockstep.

**Byte-stable:** UTF-8, ASCII-only (`\uXXXX`, and `\UXXXXXXXX` above U+FFFF, inside quoted
scalars), LF, one final newline, no trailing whitespace, a fixed key order, units and volumes in
declaration order, sorted where order means nothing, no timestamp, path or version in a file.
Written and compared as bytes; the template's `.gitattributes` keeps `eol=lf`.

**The template's structure:** commands and healthcheck tests as flow sequences of double-quoted
strings; the backend image, `.app.env` and the four platform values in `x-backend`, merged with
`<<:` as today; `x-logging` by alias; per-unit lists written on the unit. The backend `build:` sits
on the `api` unit when one runs the image, else on the first backend unit.

**Escaping:**
- **Compose:** a command element, a health path and a mount path are always double-quoted with
  every `$` doubled, so compose never interpolates them. A unit or volume id (whose pattern excludes
  `$`, whitespace and YAML punctuation), and a scalar built only from ids, the project name and
  fixed text, may stand plain where YAML 1.1 and 1.2 both read it as a string and, when it starts
  with an id, that id does not start with a digit. A scalar that starts with the project name
  ends in fixed text (`-prod`) no YAML type has, so it stands as the template writes it whatever
  the name's first character. The emitter types every fragment as fixed text or a value and
  decides quoting on the finished scalar.
- **Dockerfile:** no declaration value in this version; when one comes, only inside an exec-form
  array and through a pattern that refuses a leading `-`.
- **The health path** is the argument of a fixed probe (`python -c "import sys, urllib.request;
  urllib.request.urlopen('http://127.0.0.1:8000' + sys.argv[1])" <path>`); the schema's leading
  `/` keeps it from moving the host.

**The `DATABASE_URL` seam stays** in `x-backend`:
`${DATABASE_URL:-postgresql+psycopg://app:${POSTGRES_PASSWORD}@<database id>:5432/app}`, so an
environment can point elsewhere without a commit; `${DATABASE_URL:?...}` and no `POSTGRES_PASSWORD`
under `externalDatabase`, and the same where no unit runs a database at all.

**The truth rule reads a profile as compose does:** `$$` is one `$`; `$name` and `${...}` are
interpolations that never equal a declared literal; any other `$` is literal. Today it compares raw
strings and would call a correct render untrue.

*Considered and rejected.*
- **Copier partials.** No offline render for the check, no typing of values, and copier would
  still merge the output.
- **Jinja in `terp-cli`.** One unfiltered `{{ }}` is an injection, behind the CLI's whole
  dependency set.
- **`yaml.safe_dump`.** Output moves with the PyYAML version and cannot carry the header.
- **Writing every service in full without the merge key.** A shape change every `own` app would
  merge for nothing.

**3. A check of its own refuses a copy that is not the render.**

`deployment_generated_files_match_their_render` is a `terp.arch` rule, static-bespoke,
`runtime.applicability: not-applicable` (the app never reads its build files; the deploy-boundary
controls are the signing job's render and the executor's escape audit). `terp verify --only
generated` runs it in every profile, category `build`, like `routes-drift`, with the scope the
three files, `deployment.json`, `pyproject.toml` (which pins `terp-arch`), `.gitignore`,
`.dockerignore` and the copier answers file; `terp check` runs it too. It is its own check, not
part of `deployment`, for the reason `locks` is: a stale render contradicts nothing the declaration
says.

In the generated state it is red when the declaration cannot be rendered (the generator's refusal,
word for word); when a generator-owned file differs from the render (a short diff, and the fix);
when a generator-owned path the render does not produce exists; when an environment file is not
ignored (decision 1); when the project name is one compose or Docker would refuse; and when `build`
and the template answer disagree, which includes an answers file that records no answer at all:
it comes from a template version that does not ask, whose every update still renders the three
files over the generator's. It is silent for an
undeclared, `own`, `unmanaged` or unreadable declaration, and for the agreement question when the
app has no answers file. It notes, never red, a profile `terp release` will refuse under ADR 0184
decision 9 (no migration step and not exactly one `api` unit).

**It amends ADR 0184's never-red list for this check only:** a shape the generator cannot render is
red under `--only generated` because the app chose a state that promises a render; it stays never
red under `--only deployment`. The refusal names `own` as the way out, so ADR 0111's degradation
test holds.

`terp deployment render` writes atomically or refuses with the generator's findings; `--check` runs
the rule. A person changes a generated file by changing `deployment.json`, the project name or the
framework version, then renders and commits both. The only escape is the whole app,
`terp deployment adopt --build own`; there is no per-file escape and no marker.

**`build` is the app's to choose**, so a guarantee that must hold lives elsewhere: a deploy tool's
environment policy, "accepts generated releases only", checked against the signed manifest's
`build`, with a change of state shown on the plan a person approves. `terp promote` offers it as
`--require-generated`. It is deploy policy, so ADR 0184 keeps it out of `deployment.json`.

*Considered and rejected.*
- **Rendering in `terp verify`.** A gate that writes hides the change from review.
- **Under `--only deployment`.** A non-truth refusal on a red list ADR 0184 closed on truth.
- **Rendering again in `terp promote` and every executor.** It ties rollback to the exact framework
  version; the independent render belongs where the version always matches, in `sign` (decision 6).

**4. The template stops rendering the files for a generated app; adoption flips one recorded
answer.**

- **`deploy_build`**, a copier question (`own` by default, `generated`), recorded in the answers
  file. No validator: copier does not expose the operation inside one, and validators run on
  recorded answers during updates. A fresh `generated` render is red until `terp deployment render`
  runs, which fails closed; the render needs `frontend/package-lock.json` beside a `web` unit,
  and the template ships no lock, so the first render follows `npm --prefix frontend install`.
  The seed becomes `deployment.json.jinja` taking `build` from the answer; its `_exclude` entry
  still keeps an update from creating it (verified on copier 9.16).
- **`project_slug` gets no copier validator**, because copier runs validators on recorded answers
  during every update, and one would cut an app off from every template fix. A name compose or
  Docker would refuse is refused instead by `adopt` and by `--only generated`.
- **`_exclude`** gains one entry per generator-owned file under `deploy_build == 'generated'`, so an
  update neither renders nor merges them. Each is anchored at the root (`/Dockerfile.prod`): an
  unanchored pattern matches at any depth, and `Dockerfile.prod` would also match
  `frontend/Dockerfile.prod`.
- **Dependabot's `docker` entry is removed for every app**: base digests move with framework
  releases, and the file says it is the app's to edit.
- **The upgrade report and recipe** list the generator-owned files and add `uv run terp deployment
  render` after the sync; the template's `AGENTS.md` says the same. A tool that runs agent commands
  from a closed list needs a profile for the render.
- **A framework update of a generated app** is `copier update`, the install, `terp deployment
  render` and the check, in the copy the update is made in; a missed render is red there.

**`terp deployment adopt`** (ADR 0184's open command name) writes and prints the diff; `--dry-run`
only prints.
- `--build own` on an undeclared app writes `deployment.json` from the resolved profile, pins table
  digests for datastores the app added, and refuses by name a service on an image neither built nor
  in the table (`unmanaged` is the way out). It reads only what the profile says: a datastore by
  the table's repository and the version its tag names (its `image:` line moved to the table's
  digest in the same change); a service built from the checkout by what it does (`web` when its
  build reads `frontend/`, `one-shot` when it does not restart, `worker` and `scheduler` by `terp
  jobs`, `api` when it runs the image's own command, with the framework's health routes, and
  otherwise its own name as the role); `dependsOn` restricted to declared units; a volume a
  declared unit mounts, with its mount where that is one path inside `var/`. A command the
  generator renders by default for the role is not restated, so the result also adopts
  `generated`. What a profile cannot say (a backup policy, `env`, sizes) is named in a note, and
  the result is held to the truth rule before anything is written. An `unmanaged` file is
  replaced the same way.
- `--build generated` needs a readable, true, renderable declaration and scaffolding from a template
  version with the question. It sets `build` and the answer (nothing else in the answers file),
  renders, deletes generator paths the declaration does not produce, and prints the diff: empty for
  a template-shaped app at the same version. It also refuses an environment file git or the build
  context would carry, so it never leaves a state `--only generated` is red for.
- `--build own` on a generated app sets both back and changes no file.
- `--unmanaged "<reason>"` writes ADR 0184's opt-out, and records `own` for an answer that said
  `generated`: the build files are the app's again, and the template resumes merging into them.

The answer is written, not passed to copier: copier's update renders the old version with the
*recorded* answers, so with `generated` recorded the files read as the app's own and are left alone,
from the first update on. That needs no template source, network, git or clean tree. Reversed, the
old render has the template's files again and the kept files merge as any `own` app's do. The
round trip has been run on copier 9.16.

*Considered and rejected.*
- **`copier update --data deploy_build=generated`.** Its old render has the files and its new one
  does not, so copier deletes or conflicts what the generator is about to write.
- **The template reading `build` from `deployment.json`** through copier's external data. A newer
  copier, every update depending on the declaration parsing, and the same old-render problem.
- **A conditional Dependabot file**, or `_skip_if_exists` for the generated files.

**5. What the generator expresses, and what it refuses.**

It refuses what it cannot render faithfully and never what it would rather not. No backup, no
frontend, no API, three `api` units, `instances: "many"`, no scheduler and an unknown role with a
command all render; safety and completeness stay ADR 0184's deploy-boundary check and the deploy
tool's.

| Unit | Image | Command if none declared | Health | Restart | Dependants wait for |
|---|---|---|---|---|---|
| `kind` | table digest | the image's | the recipe's | `unless-stopped` | `service_healthy` |
| `api` | backend | the image's (uvicorn, port 8000) | its `livenessPath`, probed | `unless-stopped` | `service_healthy` |
| `web` | frontend | the image's; none may be declared | the template's, fixed | `unless-stopped` | `service_healthy` |
| `worker` | backend | `terp jobs worker --forever` | its heartbeat, probed (ADR 0191) | `unless-stopped`, `init` | `service_healthy` |
| `scheduler` | backend | `terp jobs scheduler` | its heartbeat, probed (ADR 0191) | `unless-stopped`, `init` | `service_healthy` |
| `one-shot` | backend | the migration step | none (it exits) | `"no"` | `service_completed_successfully` |
| other role | backend | required | none | `unless-stopped`, `init` | `service_started` |

**Health is never a check that cannot fail, and never a disabled one.** A deploy waits with
`docker compose up -d --wait`, and Compose (2.40, measured) refuses a container that turns
unhealthy and a service whose check is disabled ("has no healthcheck configured"), and waits for
a service with no check until it runs. So a unit that serves no request has no check, in the
profile or in the image, and is ready once it runs, unless its command writes a heartbeat.

*Amended by ADR 0191.* `terp jobs worker ... --forever` and `terp jobs scheduler ...` write one
from their own loop, saying when it was written and how stale it may grow, so a unit running
either command, declared or the role's default and under any role, is checked on it: a fixed
probe, standard library only, given the role as its one argument, every 10 seconds. It fails
when the heartbeat is older than the bound its writer declared or is missing, so it is a check
that can fail: a loop stuck in one job stops beating. Its dependants wait for `service_healthy`,
as for every checked unit. A single drain, a companion or any other command writes none and keeps
no check, because a check of a heartbeat nobody writes could only ever fail.

- **Images:** `<project>-backend-prod` and `<project>-frontend-prod`, with ADR 0185's `:?`-required
  `TERP_RELEASE_TAG` once that is built. They are the hardened ones, constant in this version.
- **The migration step** is the one-shot without a command (`terp migrate upgrade --app-root
  /srv/app`, to which ADR 0185 adds no option). A one-shot declaring `terp migrate upgrade` is
  refused ("drop `command`: the generator owns the migration step"), as is a second one-shot
  without a command.
- **The web tier** proxies to the one `api` it depends on, or the only one; `API_UPSTREAM` is
  rendered only when that id is not `api`. It publishes `${WEB_PORT:-23100}:8080` and loads no
  environment file. Amended by ADR 0202: a declaration with no web tier and one `api` unit
  publishes that unit on `${API_PORT:-23200}:8000`, since it is then the only way in;
  several api units with nothing in front of them are refused.
- **Environment:** `.app.env` and the four platform values from `x-backend`; `.app.env` then
  `.app.<id>.env` listed on each backend unit. A file a variable names (`SMTP_CA_FILE`, say) is the
  environment's to mount; the generator renders none.
- **Volumes:** a `kind` unit's data in `<id>-data` at its recipe's path; a declared volume at
  `/srv/var/files` on the units its `mount` names, under a comment saying who owns it: the
  backend image makes the mount point owned by the user it runs as, and Docker gives an empty
  named volume the owner of the directory it is mounted over.
- **Never rendered:** `instances`, `size`/`sizes`, `env`, `migrations`, `stateful`, `backup`. A size
  is the smallest a unit runs at; the environment chooses one, and an executor applies it.
- **Logging:** the template's json-file driver, 10 MB by three files, on every service.

**Refused, each with its own message:** a `compose.file` other than `docker-compose.prod.yml`, or
any override; `externalDatabase` beside a `database` unit; a `database` or `store` unit without
`kind`; two `database` units or two stores of one kind; the migration-step cases above; a role with
no default and no command; a `web` unit without `frontend/` and its lock, with a command, or with no
single `api` to proxy to; two `web` units; an `api` unit without both health paths; a `dependsOn`
cycle, or one naming a unit the declaration does not have (a generated profile runs only declared
units); a `kind` under a role other than its table entry's, or a kind this release has no recipe
for; a volume without `mount`, a mount path other than `var/files`, a mount on a unit not on the
backend image, a second volume a unit mounts at a path one already holds (Compose 2.40 mounts
only the last and drops the others without a word, measured; amended in 0.35.0), or a volume id
equal to a `kind` unit's `<id>-data`;
any system package; a unit id
that is not a lowercase compose name; and (the reader) a `generator` block beside `own`. What the
generator refuses, the app can build in the `own` state.

*Considered and rejected.*
- **A Dockerfile fragment or "run this too" hook.** Arbitrary build code inside a vouched-for build.
- **Rendering a shell string** (a worker loop). The loop moves into `terp jobs worker --forever`.
- **Refusing an app with no `api` unit.** With no probe in the image and none on a unit that
  serves no request, the render is faithful; refusing it would be a topology rule.
- **Disabling the image's probe on each unit that serves no request**, as this record first
  said. Compose then refuses to wait on that unit at all, so every deploy of a profile with a
  worker failed as surely as with the inherited probe.
- **A probe that always passes** (`exit 0`, or a process check that cannot fail while the
  container runs). It would claim a liveness nobody measured.
- **Rendering sizes as limits, or inferring start order.** A limit would cap production at its
  minimum; inferred order is a second, hidden source.

**6. `terp release` is three jobs: build from a pristine tree, gate without credentials, sign
without running the app.**

ADR 0184 decision 9's exact SHA, fresh bases and no shared cache or tag stay; an image carries no
label for ADR 0185. What changes is who can touch what: no job that runs the app outside a build
container holds a credential, or writes into what is built.

**Hosts.** Each job runs on a fresh host or VM that is discarded after it, and `build` and `sign`
never run on a host where the gate, or any app code outside a build container, has run. Where a
deployment cannot separate them (one operator's machine running all three), the guarantee becomes
"the host is trusted", and the manifest records that the jobs were not separated. `build` runs from
the operator's toolchain image, as `sign` does, and never installs the app's environment on its
host. Build containers get no ambient identity: no metadata endpoint or other credential the
registry or the signer trusts is reachable from them, and the build job's own identity cannot sign.

**`terp release build`** builds from a pristine context of the SHA (BuildKit's git context, or a
`git archive` of the SHA). The app's code runs only inside BuildKit's build containers, which hold
no credential and no secret mount. It uses a builder created for the job and removed after it,
`--pull`, no cache import or export, and pushes under `<repository>:<tag>`, the tag being the
release's `TERP_RELEASE_TAG` value, with a credential scoped to the release. `npm run build` runs
under `RUN --network=none`. BuildKit's own metadata output carries the pushed digests straight to
`sign`. It refuses, from data, an undeclared or `unmanaged` app, a tree holding `.terp-dist/`, and a lock
naming a path source.

**`terp release gate`** checks the SHA out and runs `terp verify --profile release` with npm
scripts off, then reads the schedule catalog (`terp inspect jobs`) from the pushed image pulled by
digest, with a pull credential scoped to this release's repositories, and run with `--network
none`, read-only, as its non-root user. It holds no push credential and no key, and nothing it
writes reaches an image. Its assurance document and the schedules go to `sign` as its word.

**`terp release sign`** is the operator's own toolchain: an image the framework's release pipeline
builds and hash-locks, at its newest version. It reads the SHA's tree and history from git and the
images from the registry as data, and runs nothing of the app.

1. It repeats `build`'s refusals, and takes the release tag from the driving tool directly (or
   derives it from the commit and the inputs), never from another job.
2. It validates the declaration with its own reader, which accepts any spec release up to its own
   with the same `schemaVersion`, and recomputes `inputs` from the tree, parsing `uv.lock` as data
   (or running uv with `--no-config --offline --no-python-downloads`).
3. In the generated state it renders the generator's files with the generator of the version the
   SHA pins: `terp-arch==<pin>` from a fixed index, checked against wheel hashes the signer image
   carries for every release from a supported floor up, run in a subprocess that cannot reach the
   signer. If the framework's release workflow publishes PEP 740 attestations for `terp-arch`,
   `sign` verifies the wheel's attestation against that workflow instead and the hash list goes. A
   pin below the floor is refused. A committed file that differs is refused.
4. It checks each digest from `build`'s metadata in the registry.
5. In a sandbox that cannot reach the signer and returns data, it reads the backend image. Each file
   under `/srv/app` and `/srv/control_plane`, and each file the app wheel's `RECORD` lists (but its
   `.dist-info`), must equal the tree's, and each tree file the build context admits under those
   roots must be present. The one exception is the bytecode the build compiles there: each
   `__pycache__` file must be the checked-hash compile of a tree file, whose source hash its
   header carries, and the sandbox compiles that file with the image's own interpreter and
   compares the bytes. A wheel that maps files to other paths (`force-include`) is refused as a
   shape `sign` cannot compare, not read as tampering. The installed distributions must equal the
   lock's runtime set plus the app. Every other file under `/srv/.venv` must be one an installed
   distribution's `RECORD` lists, with the SHA-256 recorded there; bytecode compiled from such a
   file for the image's interpreter; or one the environment is made with (`pyvenv.cfg`, which
   must not add the base's own site-packages, its marker files, `lib64`, the interpreter links in
   `bin` and the activation scripts). So a `.pth` file, or a `sitecustomize` or `usercustomize`
   module, that no `RECORD` lists is refused, and so is any file in `/srv` outside the two roots
   and the environment. The image's entrypoint, command, environment, user, working directory,
   healthcheck, volumes, stop signal and shell must be what the Dockerfile makes of the
   configuration of the base it pins, replayed from its text. Not compared: a dependency's files
   beyond its own `RECORD`, which the build writes too (holding them to the lock takes each wheel
   the lock pins); the content of the bytecode compiled from them; the activation scripts' text,
   which runs only when sourced; files outside `/srv`, which a layer above the base's could still
   change; and the web bundle. Those rest on the lock's hashes and on `build`'s isolation. It
   computes the SBOM (the backend's from its filesystem, the web image's from
   `frontend/package-lock.json`, which `npm ci` installs exactly), scans it for known
   vulnerabilities, and runs the secret scan over the history reachable from the SHA, all data.
6. It signs.

**The manifest** is one JSON object, `"schemaVersion": 1`, serialised with sorted keys, no
whitespace, UTF-8 and no floats. Its sections say who vouches for what:

- **`inputs`**, recomputed by `sign` from the tree: `commit` (SHA, tree hash); `releaseTag` (the
  value `TERP_RELEASE_TAG` takes, ADR 0185); `projectRoot` (the project's place in the checkout)
  and `developmentProfile` (the development compose file a deploy tool holds apart, ADR 0184
  decision 6);
  `toolchain` (the signer's version, and the `terp-cli` and `terp-arch` versions the SHA pins);
  `spec` (the Terp Standard release the app pins, through its `terp-arch` mirror, which the
  signer's reader accepts, and that schema's SHA-256); `build`;
  `generator` (in the generated state: the version that rendered, the project name, each owned
  file's SHA-256); `declaration` and `profiles` (path, SHA-256 and content, base file then
  overrides); `baseImages`; `datastores`; `locks` (path and SHA-256); `buildArgs`
  (`SOURCE_DATE_EPOCH`); `platform`; and `fetches`, derived statically (the base images'
  registries, the sources `uv.lock` records, the hosts in `package-lock.json`, the index the build
  backend comes from).
- **`outputs`**, checked by `sign`: per image its repository, manifest digest, image id,
  installed-package list digest, SBOM digest, scan and secret-scan results; per profile service the
  release will run, its image by digest; per unit, its image digest.
- **`collected`**, other jobs' word: the schedule catalog and the gate's assurance document (the
  gate's), the build's provenance (the build job's), and the operator's statement of whether the
  jobs ran on separate hosts. Nothing in the manifest decides whether a rollback is restore-free:
  the target's own `terp migrate check`, run from its signed image, does (ADR 0185 decision 6).

**DSSE.** `payloadType` `application/vnd.terp.release-manifest.v1+json`, the payload's bytes in
base64, signatures over DSSE's pre-authentication encoding, `keyid` the hex SHA-256 of the public
key's DER form, verified before parsing; Ed25519 and ECDSA P-256. `sign` holds no key: `--signer
<argv>` is the production path; `--sign-key <file>` refuses unless `--test-key` is given. Who signs
and where the key lives stay outside this ADR. `cryptography` becomes an optional extra of
`terp-cli`; without it `sign` and `promote` refuse to run, never skipping a verification.

**Reproducible in what can be compared:** two cold builds of one commit with one tag give
byte-identical `inputs` and identical installed lists. Identical image digests are measured, not
promised. Compiling bytecode changes neither: it adds `__pycache__` files and installs nothing,
and checked-hash bytecode takes no time or mtime from the build.

**`terp promote` changes in five ways, and no others.** It accepts only that envelope and verifies
it against `--public-key <file>` (repeatable) before reading. It accepts any `spec` release up to
its own with the same declaration `schemaVersion`, reads the declaration with its own reader against
the manifest's own `datastores` record rather than its own table (so a datastore version a newer
table retired still rolls back), and refuses only a newer spec release. With `--require-generated` it refuses a manifest whose `build` is not
`generated`. In the generated state it audits the carried profile without rendering it: over the
parsed scalars and keys, never the text, every `$` is half of a `$$` or opens one of the
generator's fixed interpolations, a closed list of variable and place the framework publishes and
only extends (`terp.arch.deployment.generator.fixed_interpolations`, applied by
`escape_findings`); the nested `DATABASE_URL` default is parsed exactly; any YAML tag is refused. It runs
compose with an allowlisted environment, never its own.

*Amended 2026-11-08, built in 0.41.0.* A web image's SBOM is read from the lock that image
installs, whatever the build state. The release jobs chose a web image's lock by the
`generator.recipes` word, which the reader refuses beside `own`, so under `own` every web image
was planned with `frontend/package-lock.json`, and a site built by the app's own Dockerfile was
signed with the SPA's packages as its SBOM. Each web image's lock is now the `package-lock.json`
beside its Dockerfile, else the one at the root of its build context
(`terp.cli.release._plan.npm_lock_of`). The plan refuses a web image with neither, naming both
paths and `npm install` as the remedy, and `sign` repeats the refusal (step 1), since an SBOM
read from nothing lists no package. That includes a web image that installs nothing from npm,
such as one whose own Dockerfile copies pages built elsewhere into nginx: this release has no
way to declare one, so it is refused. The manifest records exactly the planned locks under
`inputs.locks` and their hosts under `fetches.npm`, and `terp verify`'s lock check and npm audit
hold the same set, asked of the same rule (`terp.cli.release._plan.web_npm_locks`). A generated
app's two web Dockerfiles stand beside the locks they install, so its plan is what it was.

*Amended 2026-11-10.* "The lock that image installs" was more than the code did: the lock was
chosen by position, beside the Dockerfile and then at the root of the build context, and
nothing compared that with the lock the Dockerfile copies. Under `own`, a Dockerfile kept apart
from its lock took any other lock at the context root, and `sign` signed that lock's packages
as the image's SBOM. The plan now reads the Dockerfile, as text: the lock is the
`package-lock.json` it copies from its build context (`terp.cli.release._npm_lock`). A
Dockerfile that copies two, or one the commit does not hold, is refused. Only one that names
none (`COPY . .`) falls back to position, and then one of the two places may hold a lock, never
both. The refusal no longer offers `npm install` as the remedy: run where no `package.json`
stands, it writes a lock with no package, which passed the plan and signed an empty SBOM. A
lock with no dependency is still a lock an image may install, so emptiness alone is not
refused. A generated app's two web Dockerfiles copy the locks beside them, so its plan is what
it was.

*Amended 2026-11-08, built in 0.41.0.* `terp promote` reads every release up to its own with the
one schema its `terp-arch` holds, its own release's, so it checks the two things reading an older
declaration with that schema cannot. When the release the manifest names is its own,
`inputs.spec.schemaSha256` must be the SHA-256 of the schema it holds, the hash `sign` records of
the pinned wheel's schema; a release named as this one that was checked against another schema is
refused. When the release is older, a carried declaration that uses a word that release does not
have is refused, because the newer schema would honour what the release's own reader refuses: one
small table in `terp-arch`, `terp.arch.deployment.standard.WORDS_SINCE`, maps each word added after
terp-spec 0.40.0 (the release the signer's floor mirrors) to the release that introduced it, and
holds `generator.recipes` (terp-spec 0.45.0) today. Each refusal names its remedy, cutting the
release again with a toolchain at the right release. An executor that carries several releases
reads each with its own; one that carries one, as `terp promote` does, holds an older declaration
to the words its release has.

*Considered and rejected.*
- **Gate, build and sign in one job**, or **build after the gate in its worktree.** The gate runs
  the app and can write into the build context; either way the signer would vouch for code nobody
  reviewed.
- **`sign` at the version the SHA pins.** The app would choose its verifier, and a fixed `sign`
  would reach an app only when it upgraded.
- **Signing the SBOM and package list another job produced.** `sign` reads the same facts as data.
- **Refusing every `spec` release `promote` does not carry.** Rollback across a spec-pin move would
  need the old CLI again.
- **JWS or a canonical-JSON signature.** DSSE signs bytes and is the one format an executor reads.

**7. Amendments.**

- **ADR 0062.** Its 2026-10-21 amendment stands in both states. Decision 1: bases pinned by digest
  from the table in both states, the bytecode compiled at build time, and no `HEALTHCHECK` in the
  backend image; the template's backend file is the seed's render and, in this version, the
  generated file is that same constant. Decision 2: `npm ci --ignore-scripts` and a
  build without hooks in both states, once measured. Decision 3: the template's profile is the
  seed's render with decision 1's changes; a generated profile is the declaration's render, so "the
  same topology as the dev workbench" no longer binds it, while `ENVIRONMENT=production`, the
  required secrets, no seed, restart policies and healthchecks are generator invariants. Decision
  4: the build-time half gains the template equality, the golden files and their properties.
  Decision 5 is unchanged.
- **ADR 0184.** Decision 9's `terp release` is decision 6's three jobs, and `terp promote` gains
  decision 6's five changes; decision 5's never-red list does not bind `--only generated`.

In the `own` state the declaration only describes, and copier merges as today. In the generated
state the profile is the declaration's render, so the truth rule holds by construction, and it
keeps running for its app-side half (health paths served, migration labels owned).

**8. Six pull requests, each leaving main green, held by golden files.**

1. **The Standard:** `generator.systemPackages`, `volumes[].mount`, their fixtures, and the catalog
   entry, riding ADR 0184's first spec release if it has not shipped.
2. **The generator and the template as its render:** the three tables and the recipes, the
   generator with its goldens, properties and import allowlist, the truth rule's compose
   unescaping, `terp jobs worker --forever`, the `--ignore-scripts` measurement, and the template
   replaced by the seed's render with exactly decision 1's changes. If the measurement finds a
   needed script, the template keeps scripts on and an exception word follows on its own (it
   found none). The reader still refuses `generated`.
3. **The wiring:** both spec pins and the mirror; the reader accepting `generated`; the rule and
   `--only generated`; `terp deployment render`; then the spec's reference SHA. `generated` is never
   accepted without its drift check.
4. **The template and adoption:** the question, the `.jinja` seed, the
   `_exclude` entries, Dependabot, the upgrade recipe, `AGENTS.md`, and `adopt`; template acceptance
   runs the copier round trip both ways and refuses scaffolding that predates the question; the
   reference app gains a generated lane.
5. **Release and promote:** the three jobs, the signer image in the release pipeline, the manifest,
   DSSE, and promote's changes, with throwaway keys and a job-local registry. Tests prove that
   `sign` runs no app code (it signs a release whose app fails on import) and refuses an image
   whose app layer differs from the tree.
6. **The lanes:** two cold builds compared; the shipped set against the lock; a generated reference
   app moved up one minor and rolled back by promoting the previous release (from the second
   framework release carrying the generator).

**Golden samples**, each a `deployment.json`, a project name, optional tables and the exact
expected files: `seed` (expected files are the template's own); `grown` (the reference shape:
worker, scheduler, companion, files volume, a size table that renders nothing); `no-frontend`;
`no-api` (a migration step and a worker); `no-api-no-migration` (renders, with the check's note
that `terp release` will refuse it); `external-database`; `hostile-values` (`$`, `${SECRET_KEY}`,
`$$`, `$!`, quotes, backslashes, shell metacharacters, non-ASCII and above U+FFFF in commands; `$`
and `'` in health paths; ids `no`, `true`, `1e3`, `0o17`); `store` (an injected test table);
`renamed` (no template names, `api` not first); `no-database` and `datastore-only` (no seam, no
backend image); and one refusal sample per refusal. Over all of
them: byte-identical renders across processes and hash seeds; the truth rule, deploy-safety and
`promote`'s escape audit pass; the production-profile and build-input invariants hold; every `FROM`
is a table digest; plain scalars read back as strings under YAML 1.1 and 1.2. A Docker lane runs
`docker compose config` over `hostile-values` and gets every value back literally.

**9. Open.**

- **Python build-time code** (the app's build backend, resolved at build time; dependencies with no
  wheel) runs inside `build`'s containers, as in the template. A locked build backend and a
  wheels-only rule are a later change to both states.
- **`collected` facts** stay other jobs' word until they can be read without running the app.
- **The fixed-interpolation list** grows with ADR 0185's `TERP_RELEASE_TAG`, at the `image` of
  any service. Executors must carry the new list
  before an app may pin the release that extends it: a release-train item. The signer image is the
  same kind of item for every declared app, `own` included: its reader must know the app's spec
  release, and (until PEP 740 attestations replace the list) it carries the wheel hash of each
  `terp-arch` it may render with, so it is updated before any app can release on a newer framework
  version. The order is executors first, then the signer, then the app's pin.
- **The ignore check needs git.** In a tree with no git work tree it notes rather than judges.
- **System packages, script exceptions, other mount paths** wait for a measured need; the first
  package also needs a pinned source two cold builds read alike.
- **Worker and scheduler health**, which waited for ADR 0024's heartbeat, is settled by ADR
  0191: each is checked on the heartbeat its own loop writes (decision 5, amended).
- **One platform per release.** Bit-for-bit images stay a measurement: the web image is one,
  and the backend image is one but for uv's record of when it found the app wheel (*How it was
  built*, the sixth pull request).
- **Signing keys, the environment policy, and which key an environment trusts** are the deploy
  tool's. `terp promote` deploys any release a key it is given verifies, whichever app it was cut
  from, so an environment takes only one app's releases by trusting only that app's key.
- **The deploy-safety audit over a resolved plan** is a separate request.

## Consequences

- A generated app meets a framework update as a re-render, never a merge conflict, and grows by
  declaring.
- The template's build files are written once, by the generator; adopting `generated` in a
  template-shaped app changes no build file. Making the template the render is itself one merge for
  `own` apps that edited the listed lines.
- No job that holds a credential or a key runs the app outside a build container; `sign` checks
  what ships from data, and the manifest says what it could not check.
- Promotion and rollback do not depend on the framework or spec version a release was cut with.
- Every declaration value reaches compose as a literal.
- The vocabulary grows by two words and the Standard by one rule: one spec release, one framework
  release and a reference-SHA move.
- What the generator cannot express sends an app to `own`, never to a failed deploy.
- **No lifecycle script runs in the web image, by measurement.** On 2026-10-21 a fresh template
  render and the reference app render were each installed (`npm install`, the published
  `@terpjs` 0.34 packages) and their web image built twice from a cold builder, once with the
  template's install and build as they were and once with `npm ci --ignore-scripts` and
  `RUN --network=none npm run build --ignore-scripts`. Both locks hold 251 packages; one,
  `fsevents`, declares an install script, and it is macOS-only and never installed on Linux.
  Neither app declares a pre- or post-script. Both builds succeeded both ways, and each pair of
  bundles was byte for byte the same (six files, compared by SHA-256). So the template turned
  scripts off with no exception word; an app whose lock does need one keeps its frontend
  Dockerfile as its own under `own`.
- **A deploy's `up --wait` passes, by measurement.** On Compose 2.40.3 a container whose image
  check probes a server it does not run turns unhealthy and `up -d --wait` exits 1; a service
  with `healthcheck: {disable: true}`, with or without an image check, makes it exit 1 with
  "has no healthcheck configured"; a service with no check in the image or the profile is
  waited for until it runs, and the command exits 0. The reference app, whose production
  profile is the `grown` render, built from this tree (wheels and render staged as CI's
  reference variant stages them) came up with `up -d --wait` exiting 0 in 61 s: db, api and web
  healthy, the worker, the scheduler and the companion running, the migration step exited, the
  entrypoint answering. Before, every such deploy failed.
- **The backend image ships checked-hash bytecode, by measurement.** Two cold builds of the
  reference app's dependency stage gave the same 1355 `.pyc` files byte for byte from the same
  sources, and the image installs the same 57 distributions with and without compiling. Timing
  the platform's import (the CLI, the control plane and three capabilities) five times in one
  image on one host: median 3.2 s with the shipped checked-hash bytecode, 3.4 s unchecked-hash,
  2.9 s timestamp-based, 6.2 s with none. Checked-hash keeps nearly all of the gain and is the
  only one of them whose bytes do not depend on when a file was written. A package the wheel
  installs beside the two source roots (a companion's) is not compiled in this version.

## Debate

Four rounds of adversarial review changed this record; the fourth found nothing new of weight.

**Round one.**
- The signing key left the job that runs the app: release split into jobs, and `sign` runs no app
  code.
- The executor and promote no longer render again; that tied rollback to a framework version.
  `promote` audits escaping, and the independent render moved to `sign`.
- `.app.env` stayed in `x-backend`: moving it would have silently stripped it from every service an
  `own` app added (shown by a three-way merge).
- The template-equals-render claim was made true: `build:` on `api`, neutral comments, `web` without
  an environment file, every template change listed.
- An environment policy, not the app's choice, decides whether only generated releases run.
- The ignore check asks about concrete files only.
- The Dockerfiles take no declaration input in this version; apt rendering is gone.
- Smaller: no copy-time validator; a check of its own, static-bespoke, with the never-red amendment
  stated; compose's own unescaping; `\U` escapes and a two-resolver check; four more refusals;
  static `fetches`; the scan and the `cryptography` refusal; Studio's two-Dockerfile limit named;
  Dependabot's `docker` entry removed; six pull requests.
- Kept against the review: an app with no `api` unit renders.

**Round two.**
- The build moved before the gate, from a pristine tree, with app code only in build containers;
  the gate holds no credential; digests go from `build` to `sign` directly; `sign` compares the
  image's app files with the tree, and states that the web bundle rests on the build's isolation.
- `promote` accepts any spec release up to its own; refusing unknown ones had brought the rollback
  coupling back.
- `sign` is the operator's own hash-locked image; the SHA's pin is used only for the render, from
  pinned hashes, in a subprocess, above a floor; uv and the layer readers cannot reach the signer.
- Smaller: `web`'s healthcheck fixed as the template's; the kind recipe carries the datastore's own
  environment; the heads label rules rollback out and the target's own check rules it in; the
  secret scan moved into `sign`; the release tag and the step-one refusals taken by `sign` itself;
  the escape audit over parsed values with tags refused; git's own `check-ignore` and a Docker
  matcher that reports what it cannot read; the no-api-no-migration case noted and sampled; the
  project name used verbatim; silence without an answers file.

**Round three.**
- The host separation the three jobs rest on is stated: fresh, discarded hosts, `build` and `sign`
  never where app code ran, and a recorded "trusted host" where a deployment cannot separate them;
  `build` runs from the operator's toolchain image and never installs the app's environment.
- The image comparison is one-directional plus presence, so a tracked file the context excludes is
  not a false refusal; a wheel that remaps paths is refused as uncomparable.
- `promote` reads a carried declaration against the manifest's own datastores, so a retired
  datastore version still rolls back.
- Smaller: the heads stage and the bundle build run without network, the label's two-pass mechanism
  and the build containers' lack of ambient identity are stated; `sign` names its reader and the
  signer train item covers `own` apps; PEP 740 attestations may replace the hash list; the secret
  scan covers history; no copier validator on the slug, which `adopt` and `--only generated` refuse
  instead, so no update is blocked; the check's scope restored; the gate's pull credential scoped.

**Round four** found nothing new of blocker or serious severity; three minors were taken: `spec`
records the release the app pins, the heads output is shape- and size-checked before it becomes a
label, and an `own` app without a `heads` stage releases unlabelled rather than being refused.

**After the rounds**, a review of ADR 0185 removed the `heads` stage, its second pass, the image
labels, the migration heads in `collected` and every reliance on them: a rollback is classified by
the target's own `terp migrate check`, which needs none of them, and the tag is `TERP_RELEASE_TAG`.
`buildArgs` lost `TERP_VERSION`, which only the label read.

## How it was built

Decision 8's second, third and fourth pull requests, in 0.35.0.

- **The tables** live in `terp.arch.deployment.tables`: `base-images.json` (the four bases the
  Dockerfiles name, each by digest with the tag it was read from, sources recorded in
  `BASE_IMAGE_SOURCES`), `system-packages.json` (`{"packages": {}}`), and the `postgres` recipe.
  Each table is refused outright in any other shape.
- **The generator** is `terp.arch.deployment.generate`. The template's three files are its
  render of the seed, written from it and held byte for byte; a copier render of the template
  with its default answers equals the generator's render of that render's own declaration and
  project name, file for file. Its Dockerfiles take no declaration value: every sample renders
  the template's.
- **The golden samples** are `tests/architecture/generator_goldens/`: `grown`, `no-frontend`,
  `no-api`, `no-api-no-migration`, `external-database`, `hostile-values`, `store`, `renamed`,
  `no-database` and `datastore-only`, each a declaration, its sample record and the exact
  profile, and 31 refusal samples, one per refusal. `seed`'s expected files are the template's
  own. Over every sample: the same bytes in processes with hash seeds 0, 1, 4242 and random;
  every plain scalar a string under PyYAML (YAML 1.1) and the 1.2 core schema; every command,
  liveness path and mount back as declared after compose's unescaping; the truth rule,
  deploy-safety and the escape audit silent and no YAML tag; ADR 0062's invariants; ASCII, LF,
  one final newline. The Docker lane ran `docker compose config` (Compose 2.40) over
  `hostile-values` and got every value back literally, with the environment's `HOME` and
  `SECRET_KEY` set and never substituted; and `up -d --wait` over the reference app's `grown`
  render, built for real, which exited 0 (*Consequences*). A test holds what made it pass:
  no rendered service disables a check, and the backend image carries none.
- **The reference app** carries the template change as an `own` app would: its production
  profile is now the `grown` sample's render, held equal by a test, so its worker runs
  `terp jobs worker --forever` in both profiles and its worker, scheduler and companion no
  longer inherit the backend image's HTTP healthcheck, which had reported each of them
  unhealthy and failed every `up --wait` of that profile.
- **The wiring** (the third pull request). terp-arch's mirror of
  `deployment-declaration.schema.json` is the Terp Standard's with the two words, byte for byte,
  and its test compares the two the moment the pin reaches the release that carries them. The
  pins do not move here: terp-spec 0.40.0 is not published, so the three deployment rules stay
  listed as awaiting that release, and certification was reproduced with the spec's checkout
  substituted for the pinned release: the catalog and corpus parity tests pass, the new rule's
  11 cases among them, and so do the fixtures' field checks. `generated` is read from the same
  commit that adds its drift check. The reader names a `generator` block beside `own` at the
  block, resolves a system package against the table it is given (the corpus case's own, or this
  release's), and refuses a mount that names an undeclared unit; the truth rule holds a restated
  mount to the profile, its path read against `/srv`. The rule asks git itself whether there is
  a work tree (`git rev-parse --is-inside-work-tree`) before it asks `git check-ignore`, so a
  `.git` git cannot read is no work tree and is noted, and its `.dockerignore` matcher was held
  file for file to what Docker's builder lets into a context (`docker build -o type=local` over
  a context of every rule's cases). A golden sample is now read through the reader. The
  generator's golden files and the reference app's profile are pinned to LF by
  `.gitattributes`, since a byte comparison must hold on a Windows checkout that converts line
  endings.
- **The template and adoption** (the fourth pull request). The copier question `deploy_build`,
  the seed as `deployment.json.jinja`, three anchored `_exclude` entries, and no Dependabot
  `docker` entry, as decision 4 says. `terp deployment adopt` is `terp.cli.deployment_adopt`, and
  its reading of an undeclared app's profile `terp.cli.deployment_declare`; the truth rule and the
  build-path check take a profile already resolved, so a declaration that pins a datastore is
  judged against the profile it will write before either is written. The answers agreement is
  red for answers that record no `deploy_build`, where the third pull request noted it: nothing
  could record the answer before the question existed. `terp upgrade --check` prints the render
  as its own step for a generated app, and the guide, the template's `AGENTS.md` and its README
  give the same recipe. `tools/copier_round_trip.py` is the round trip, run on copier 9.16
  against a template repository of four revisions built from `template/`, every step held to
  the exact files it changed: copy with `own`; adopt `generated` (the answers file and
  `deployment.json`, no build file); update to the same revision (nothing); drop the web unit
  and render (the declaration, the profile, `frontend/Dockerfile.prod` removed); update to a
  newer revision whose `Dockerfile.prod` changed (the README and the answers file, no build
  file, the removed file not created again); restore the web unit and render; adopt `own` (the
  answers file and `deployment.json`); update to the next revision (the README, the answers file
  and `Dockerfile.prod`, which takes that revision's line and not the previous one's: the last
  render merged as the app's edit). A `generated` copy has no build file until the render,
  which writes the template's own bytes; scaffolding that predates the question is refused,
  writes nothing, and adopts with no build-file change once an update records `deploy_build:
  own`. The reference app's declaration restates no command the generator renders itself and
  says where its files volume is mounted, so its `reference-generated` lane adopts with no
  build-file change and is then held to `terp verify --only generated`, its suite and `docker
  compose config`.
- **Release and promote** (the fifth pull request). `terp.cli.release`: `build`, `gate`, `sign`
  and `promote`, one module each, beside the parts they share. Where decision 6 left a choice,
  the simplest secure one was taken, and these are the choices:
  - *The pristine tree* is git's object store: `rev-parse`, `ls-tree` and `cat-file --batch`,
    no `git archive`, which applies `export-ignore`, `export-subst` and a checkout's line-ending
    conversion, so the context would not be the commit's bytes. A release is cut from the full
    object name only; a branch, a tag or a prefix moves. The project is the repository root
    (`inputs.projectRoot` is `.`); a project in a subdirectory waits for a need.
  - *The builder* is `moby/buildkit` pinned by digest (v0.34.1), created per job with the
    docker-container driver and removed in a `finally`; builds run `--pull --no-cache
    --provenance=false --sbom=false` with `rewrite-timestamp=true`, so each name is one image
    manifest whose digest is the one signed. `--registry-http` admits a plain-HTTP registry on
    the loopback only, the job-local one. A build that says more than its context and its
    Dockerfile (an argument, a target, a secret) is refused, and so is a built image whose name
    does not read `TERP_RELEASE_TAG`.
  - *The gate* reads the schedules with `terp inspect control-plane --format json` (where the
    catalog's schedules are; `terp inspect jobs` lists jobs), from the image pulled by digest
    and run sealed, after it checked the image's user is not root; its docker client gets a
    configuration directory of its own, holding only the pull credential it is given. `sign`
    refuses a gate whose release-assurance claim does not hold.
  - *The terp-arch the commit pins* is fetched from the index's JSON API (or a directory of
    wheels) through the egress capability and held to the SHA-256 the signer's release table
    carries (`/etc/terp/terp-arch-releases.json` in the image); its Terp Standard release, its
    schema's SHA-256 and its datastore table are read from the wheel as files, and its generator
    runs as `python -I -S` with nothing on its path but that wheel and a copy of PyYAML. The
    floor is 0.35.0, the first release that renders; the table is empty until a release is
    published, so the release pipeline fills it.
  - *The registry* is read over the OCI distribution API through
    `terp.capabilities.egress.EgressClient`, one declared client per host: HTTPS, the SSRF
    denylist, a bounded read, a bearer-token challenge answered with optional credentials, and
    a blob store's redirect followed without the credential. Every manifest and blob is held to
    its digest; `sign` checks the configuration, the platform and that the tag still names the
    digest.
  - *The sandbox* is a process, `python -I -m terp.cli.release._sandbox <task>`, handed its
    input on stdin, the OS's and docker's variables and nothing of the signer's, in a scratch
    directory; it computes and `sign` judges. Its tasks read the image (layers applied with
    whiteouts, opaque directories and hard links, in memory), compile the bytecode's sources,
    ask OSV's batch API, and run gitleaks over the git directory itself (so no working-tree
    configuration applies) with the `.gitleaksignore` the commit carries. *The image's own
    interpreter* is the base the Dockerfile's last stage is built from, pinned by digest, run
    with no network, read-only and as nobody (`python3 -I -S`, `py_compile` checked-hash with
    `compileall`'s file names), on an image whose first layers are that base's: so no byte the
    build produced runs. A bytecode file anywhere else under the two roots, or in the app
    wheel's installed packages, is a finding.
  - *What sign refuses to sign over*: any difference from the tree, the lock, a `RECORD` or the
    Dockerfile, a wheel that maps files elsewhere (`force-include`, `sources`, a nested `packages` entry), and a secret
    in the history. Known vulnerabilities are recorded per image, not refused: blocking on them
    is the gate's `dependency-audit` lane and the environment's policy.
  - *Which image is the web tier* comes from the commit's plan, never from the build document,
    which another job wrote.
  - *Promote* writes the carried files into `--project-dir`, refusing a path that would leave
    it, runs compose with `--project-directory` and only the variables the carried profile
    names, the engine's and the operating system's, then the signed `TERP_RELEASE_TAG`. The
    migration step runs as `compose run --rm --no-deps` once, and the rest start with `up -d
    --wait --no-build --pull never --no-deps`, so nothing starts it again. The reading of every
    `alembic_version_*` table is taken in the step's own service and image, with its
    environment, and journalled in `<dir>/.terp/versions-before-<tag>.json`. A deploy that
    fails on unchanged tables is restore-free to undo; `--undo-to <envelope>` starts that
    release after its own check (the step's command with `upgrade` as `check`). `--rollback` is
    restore-based without `--restored`, and with it the target's own check must pass first. A
    service under a compose `profiles:` key is not part of a release.
  - *The signer image* is `packages/backend/cli/signer/Dockerfile`, built in CI from
    `tools/signer_context.py`'s context: terp-cli with its `release` extra installed with
    `--require-hashes --no-deps`, the framework's wheels pinned by the SHA-256 of the wheels CI
    built, gitleaks and the docker client copied from images pinned by digest, the base the
    table's Python. The release pipeline still has to publish it by digest with provenance,
    fill the release table from the published terp-arch wheels, and pin git, which apt installs.
  The tests: `sign` signs a release whose `app/main.py` raises on import, under an audit hook
  that sees no import of the app; it refuses an image whose app layer differs from the tree,
  and each way `test_release_compare.py` changes one (a planted file, a missing one, a link, a
  bytecode file that is not the compile, another interpreter's, a base the image is not built
  on, a wheel file, an extra distribution, another version); two signs of one commit give
  byte-identical `inputs`; a manifest with no signature, a broken one, one by another key and
  one whose image changed under the signature are refused before promote runs a single
  command, and an image whose id is not the signed one before compose. Each guard was mutated
  and its test seen to fail. What only an engine could show ran in the sixth pull request
  (*The lanes*, below).
- **The files volume and the production boot** (later in 0.35.0, amending decision 1 and
  decision 5's volume line, contradicting neither). The template's production profile had no
  volume behind the files capability's storage root, so with `use_files` the stored files lived
  in the api container. The seed now renders on that answer too: `deployment.json.jinja`
  declares `files-data`, mounted at `var/files` on `api` with a daily backup policy, inside a
  `use_files` block, and `docker-compose.prod.yml.jinja` carries the generator's render of that
  seed in two blocks of the same answer (the mount on `api` and the top-level volume). The
  byte-for-byte test renders both answers, resolving the blocks as copier's Jinja does, without
  a Jinja engine; the copier round trip gains a fourth app, a copy with `use_files` that adopts
  `generated` with no build-file change and passes `terp deployment render --check`. The
  generator's mount gains its three-line ownership comment, so the `grown` and
  `hostile-values` samples and the reference app's profile carry it. The ownership itself is
  the image's (`mkdir -p /srv/var/files && chown appuser /srv/var/files` before `USER`) and
  Docker's copy of the mount point's owner into an empty named volume; template acceptance
  proves it on Docker for the variant with files, writing the volume as the image's user and
  reading it back from a second container. The same change has template acceptance boot every
  render in production mode (`tools/production_boot.py`), against a PostgreSQL service, which
  found the template's single sign-on wiring refused by every production boot; the template
  now renders the federated allowlist from `OIDC_ALLOWED_EMAIL_DOMAINS`. Measured on Docker
  Desktop (Engine 29.1.3, Compose 2.40.3), the hub variant's step run as CI runs it, after its
  gate, its production boot against PostgreSQL 17 (all three cases) and its grown module: the
  backend image built in 38 s, and `up -d --wait api` came back healthy in 20 s with SSO
  configured and its allowlist set (`/health/ready` 200; the SSO route mounted, answering 502
  for the unreachable test issuer). The api ran as uid 10001 on a mount owned by 10001, wrote
  its file, and a second container read it back.
- **What Compose does with two volumes at one mount point** (amending decision 5's refusal):
  measured on Compose 2.40.3, it does not refuse them. `config` and `up` both succeed, and the
  service gets the last volume declared at the path alone; only the engine refuses a duplicate
  mount point, and Compose never hands it both. The refusal stands, for that reason, and
  `test_deployment_generator.py` runs `docker compose config` over such a profile so the reason
  the refusal gives cannot drift from what Compose does.
- **The lanes** (the sixth pull request). `tests/release_lane/` runs `terp release` and `terp
  promote` on a Docker engine, locally and in CI's `release-lane` job. The gate deselects it
  (`-m release_lane`); the job sets `TERP_REQUIRE_RELEASE_LANE`, so a runner without an engine
  fails it rather than skipping it, as the PostgreSQL lane does. Every name it gives the engine
  starts with one prefix. Its subject is the generated reference app: rendered as every lane
  renders it and adopted with `terp deployment adopt --build generated`, its terp-*
  distributions locked from a job-local index and its `@terpjs` packages taken from the same
  index by URL (a `.terp-dist/` is refused), its images pushed to a job-local `registry:2`
  pinned by digest. No published framework release carries the generator yet, and the tree's
  packages still say 0.34.0, below the floor `sign` reads (`FLOOR`, 0.35.0, which stays): so
  "one minor up" is two releases built from the tree, 0.35.0 and 0.36.0, with every lockstep
  pin rewritten and nothing else, served from a job-local PEP 503 index; the signer's release
  table carries their two terp-arch wheels. The gate's `terp verify --profile release` runs
  the app's own suite and conformance stack, which are the app's subject: the lane hands the
  gate a passing claim and runs the half that needs an engine. Measured on Docker Desktop 29.1
  (the containerd image store, Compose 2.40, buildx 0.30) with BuildKit v0.34.1:
  - *Where a job-local service listens.* Published on a loopback port chosen explicitly, a
    registry or an index answers the operator's process, BuildKit's build steps (on the
    engine's host network, where `--registry-http` puts the builder) and the engine, at one
    address. An ephemeral port (`-p 127.0.0.1::5000`) does too on Linux, but on Docker Desktop
    the engine's host network is a VM's and the build step's connection was refused. The lane
    chooses its ports; the deployment guide says to.
  - *Build.* Each release, both images cold, took 60 to 80 s on an otherwise idle engine and
    110 to 260 s beside other lanes. BuildKit's metadata carried `containerimage.digest` and
    `containerimage.config.digest`, each name was one OCI image manifest, `rewrite-timestamp`
    clamped every file the build wrote to the commit's time, and the builder made for the job
    was gone after it.
  - *Two cold builds of one commit and tag*, into two registry paths so both stay signable:
    byte-identical `inputs` (14 KB), identical installed lists (57 Python
    distributions, 251 npm packages) and the same web image digest. The backend digests differ,
    in one layer and two files: the app wheel's `uv_cache.json`, where `uv pip install`
    records when it found the wheel (the file's change time, which no build setting moves and
    `touch` cannot reset), and the `RECORD` row that hashes it. Every other layer is the same,
    the dependency layer's bytecode included. Dropping that file in `Dockerfile.prod` would
    make the backend image bit for bit too; it changes every app's build file, so it is left
    to a decision of its own.
  - *Gate.* The schedule catalog, read from each pushed image pulled by digest and run sealed
    as its non-root user, took 4 to 20 s.
  - *Sign*, from the signer image built as CI builds it: 13 to 53 s per release, holding the app
    layer and its bytecode to the tree (recompiled by the base image's interpreter, byte for
    byte), the installed set to the lock, the SBOMs to OSV (no known vulnerability) and the
    history to gitleaks. The lane also holds the image's own interpreter's list of what is
    installed to `sign`'s and to the lock's runtime set as `uv export` resolves it. An image
    with one more layer that rewrote `/srv/app/main.py`, pushed under a tag of its own beside
    the web image, was refused with that file named.
  - *Promote*, of exactly the signed digests (12 to 50 s each): up one minor, 0.35.0 then
    0.36.0, then back by promoting 0.35.0's envelope again. Its step found every history at its
    own heads and applied nothing, a row written under 0.35.0 survived both moves, and the seven
    version tables read before each step stayed the same. A release whose migration fails
    part-way, which PostgreSQL rolls back whole, was undone with `--undo-to`: the reading was
    unchanged, so the previous release started again after its own check, without a restore.
    An envelope whose payload was changed under its signature was refused before a command
    ran, and an undo onto a local tag moved to another image before compose.
  - *Compose, as assumed.* `run --entrypoint python` read the version tables with the step's
    environment files; `up -d --wait --no-deps` started every service but the step, which left
    no container; and on the containerd store an image's local id is its manifest's digest,
    which promote accepts beside the configuration's.
  - *What the first runs found*, each fixed with a test that failed first: the signer image did
    not build (pip took the published terp-arch 0.34.0 wheel for the tree's, so the framework
    wheels are now named by file); `sign` from the image read no checkout (git refused a
    repository its user does not own, so its git calls, and gitleaks, now say the named one is
    safe); the sandbox refused every layer over 4 MB (a client made for the first manifest held
    every later request to its limit); and promote's refusal of a changed local image named
    only the digest the classic store shows. The signer image is run with the engine's socket
    and its group (`--group-add`), which its header and the deployment guide now say, and CI's
    signer job builds it as the lane does.
