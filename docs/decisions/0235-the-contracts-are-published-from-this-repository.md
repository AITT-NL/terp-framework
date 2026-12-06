# 0235 — The contracts are published from this repository

- **Status:** Accepted on 2026-12-05 by the owner. Reverses one point of
  [ADR 0203](0203-the-rules-belong-to-the-framework-and-only-the-contracts-are-neutral.md): the
  owner's choice of 2026-11-07 that the contracts are published from their own repository. The
  rest of 0203 stands.
- **Date:** 2026-12-05.
- **Amends:** [ADR 0203](0203-the-rules-belong-to-the-framework-and-only-the-contracts-are-neutral.md)
  decision 3, [ADR 0082](0082-repo-split-readiness-spec-as-a-package.md) and
  [ADR 0086](0086-publish-the-terp-standard-to-pypi-and-npm.md), as the table below says.
- **Relates:** keeps [ADR 0111](0111-flexibility-is-bounded-by-legibility-not-by-capability.md)
  decision 5 (a declaration two programs read lives in a shared package) and
  [ADR 0186](0186-a-declaration-vocabulary-lives-in-the-spec.md) decision 4 (readers first,
  writers last), both of which are about the package, not where its source lives.

---

## Decision

The contracts (the `terp-spec` distribution on PyPI and `@terpjs/spec` on npm) move into this
repository at `packages/spec/`. Everything that made them a separate unit stays, and is now held
by a test instead of by a repository boundary:

1. **The package is unchanged.** Same names, same layout, same `terp_spec.spec_dir()` accessor,
   no dependencies and no `terp.*` import. Studio and the runner still read the contracts without
   depending on the framework: they copy the bytes of a release, as they do today.
2. **Its version stays its own.** `packages/spec/VERSION` is the contracts' semver, outside the
   lockstep, with its own `CHANGELOG.md` whose top entry equals it. A runner keys what it reads
   on that version and the schema's hash (ADR 0187, decision 6), so the version and its meaning
   do not change.
3. **It is released by its own tag.** A `spec-vX.Y.Z` tag runs `.github/workflows/spec-release.yml`:
   the tag must equal `VERSION` and point at merged history, the contracts' suite runs at that
   commit, PyPI publishes before npm, both legs are idempotent, and a GitHub Release follows the
   registries. The lockstep `v*` release never builds or publishes the contracts.
   **A published version is immutable in the tree too.** Both registries keep a release as it
   was published, and an idempotent leg skips a version a registry already carries, so a shipped
   file changed under an unchanged `VERSION` would reach no app. Where a registry carries
   `packages/spec/VERSION`, `tools/check_spec_shipped.py` compares every file the wheel and the
   tarball ship with the tree's, by content, and refuses a difference, naming the files and the
   remedy: a new `VERSION` and its CHANGELOG entry. It runs in the `contracts` job of `ci.yml`,
   in `spec-release.yml`'s `verify` before anything is published, and in the platform release
   beside the check of decision 5. A version neither registry carries is not compared.
4. **The framework reads the copy in the tree.** `terp-spec` is a uv workspace member and
   `@terpjs/spec` an npm workspace member. Every pin of either in this repository names
   `packages/spec/VERSION`, and the lockfiles resolve it from the workspace. A contract change and
   the code that writes or reads it land in one pull request. That pull request merges before its
   release exists, since the tag must point at merged history, so every job that installs the
   framework the way an app does builds the contracts from the tree beside the framework's own
   wheels: template acceptance, the example's images, the signer image and the release lane.
5. **A framework release ships only against a published contracts release.** `terp-cli` depends
   on `terp-spec` at run time, so an app installs it. The lockstep release's `verify` job runs
   `tools/check_spec_published.py`, which refuses the tag unless both registries carry the pinned
   release, and names the remedy: push `spec-vX.Y.Z` first.
6. **The isolation is a test, and a job.** `tests/architecture/test_repo_split_readiness.py`
   holds that nothing under `packages/spec/` imports `terp`, declares a dependency or reaches
   outside its directory (in its Python, and in the paths its two manifests name), and that the
   framework reaches the contracts only through `terp_spec.spec_dir()` or `@terpjs/spec`
   resolution, never a path, whether it spells `packages/spec` as one string or in segments.
   Those scans know the spellings they were written for, so the `contracts` job of `ci.yml`
   copies `packages/spec` alone to a directory outside the checkout and there runs the
   contracts' own suite (pytest alone), `uv build` and `npm pack --dry-run`. A path written to
   climb from the package into the repository around it, however it is spelled, resolves beside
   the copy instead, where the repository's files are not, and fails there.
7. **The terp-spec repository stops at 0.52.0.** That is its last release. Its history is not
   imported: it stays readable in that repository, which is archived. A copy of the history would
   carry whatever an old commit holds into a second public repository, and a later scrub is
   incomplete by construction.

## Context

ADR 0203 moved the rules here because a rule, its check and its corpus belong in one pull request,
and it kept the contracts as a separate package because Studio and the runner must not import
`terp.*`. That second reason is about the package. Where its source lives was settled on
2026-11-07 in favour of a repository of its own. A month on:

- **Most contracts releases since the split carried a feature built here.** Nine releases in four
  weeks, 0.44.0 to 0.52.0: among them the generator's recipes (ADR 0198), the resolved
  deployment, the dependency audit, the assurance profile's lanes, the business-rule records
  (ADR 0230) and the decision set (ADR 0233). Each such feature was a contracts pull request, a
  tag, two registry publishes, a repin here, and a copy in Studio and in the runner.
- **The contracts became a run-time dependency.** `terp-cli` validates the rules record with
  `terp_spec.spec_dir()`, so every app installs the package. ADR 0186's reason for the byte
  mirrors in `terp-arch` (the package was only a development dependency) no longer holds.
- **The split needed machinery of its own.** `tests/architecture/spec_copies.py` and three mirror
  tests exist so a copy here can run ahead of the published pin, with `SPEC_RELEASE` restated in
  the sources that carry one.
- **The readers copy from two places.** Studio and the runner take the schemas and fixtures from
  terp-spec and the deployment corpus from this repository: Studio keeps a lock for each, and the
  runner records both sources for every release it carries.
- **No other reader exists.** The package is installed by this repository and by the apps it
  generates. Studio and the runner copy bytes. No party outside the platform consumes it.

## What this amends

| ADR | Withdrawn | Kept |
|---|---|---|
| 0203 | Decision 3's "published from its own repository" (2026-11-07) | The contracts as a separate, dependency-free package; the names `terp-spec` / `@terpjs/spec`; everything else |
| 0082 | The split-ready layout in which the spec lives in another repository | Consumption as a package, never a path; a dependency-free accessor; the contracts' own suite |
| 0086 | Publishing from the terp-spec repository, and the framework resolving the release from a registry | Trusted Publishing, PyPI before npm, idempotent publish jobs, pinning one exact version |

## Consequences

- **Owner steps, by hand.** Both registries tie Trusted Publishing to a repository, a workflow
  file and an environment. Before the first `spec-v*` tag: on PyPI, add a publisher to the
  `terp-spec` project for `AITT-NL/terp-framework`, workflow `spec-release.yml`, environment
  `release`; on npm, set `@terpjs/spec`'s trusted publisher to the same. The `release`
  environment allows `main` and `v*` tags only, so `spec-v*` joins its deployment rule, and the
  `contracts` job of `ci.yml` joins `main`'s required checks. Until then the publish jobs are
  refused, so nothing half-publishes. After the first release from here succeeds, archive
  `AITT-NL/terp-spec` with a README pointing here.
- **Order of the move.** terp-spec 0.52.0 is tagged from its own repository first, and this
  repository pins it. The schemas, fixtures and accessor here are that release's, byte for byte;
  the manifests, the README and the suite's prose name the new home, which the next release
  publishes. The two tests that held terp-spec's own workflows move here as
  `tests/architecture/test_spec_release_workflow.py`, held to the workflow that replaces them.
- **Readers.** Studio's and the runner's copy scripts take the contracts and the corpus from one
  framework checkout at a `spec-v*` tag, and their locks record that commit. Commits recorded
  from terp-spec stay resolvable in the archived repository.
- **Not done here.** The mirrors in `terp-arch` and the `SPEC_RELEASE` machinery can go: a copy
  can no longer run ahead of a pin that lives in the same tree. That is a later change, made once
  the business-rule work in flight on those files has landed. Whether `conversation-events`,
  which only Studio reads, belongs in this package is a separate question.

## Alternatives considered

- **Keep the separate repository.** Rejected for the costs in Context. It would be right again if
  a party outside the platform came to depend on the contracts on its own schedule.
- **Drop the package and let readers copy from the framework's sources.** Rejected, as in ADR 0203:
  Studio and the runner must not import `terp.*`, and a dependency-free package with fixtures
  every reader runs is how three programs agree.
- **Fold the contracts' version into the lockstep.** Rejected. A runner keys what it reads on the
  contracts' version; moving it every framework release would make it refuse releases whose
  contracts did not change.
- **Import the history with `git subtree`.** Rejected, for decision 7's reason.
