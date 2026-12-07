# 0237 — The template is published as a repository generated from this one

- **Status:** Accepted on 2026-12-07. The owner chose to publish the template as a repository
  of its own. The choices below were made under the owner's standing delegation, and merging
  this change accepts them.
- **Date:** 2026-12-07.
- **Relates:** [ADR 0063](0063-lockstep-release-and-publish-pipeline.md) (one tag releases
  everything; the template is now one more thing it releases), and
  [ADR 0187](0187-in-the-generated-state-the-framework-renders-the-build-files.md) decision 4 (an update
  renders the old template version with the recorded answers, which needs the old version to
  exist).

---

## Decision

1. **The template's source stays in `template/`.** It changes with the framework in one pull
   request and one CI run, and the framework's template tests render it from there.
2. **Each release publishes it to `AITT-NL/terp-template`.** The published repository has
   `template/` at its root and takes no commits of its own. `tools/build_template_repo.sh`
   synthesizes its history from this repository's:
   - one commit for each first-parent framework commit that changed `template/`, with that
     commit's identity, dates and subject and a `terp-framework-commit:` trailer;
   - every release tag, on `template/` as of that tag.

   Every input comes from the framework's history, so the result is deterministic. A release
   whose first-parent line passes through the commit the published `main` was built from
   reproduces that history as its prefix. A release whose line does not, does not. That happens
   when an earlier release was tagged on a branch that changed `template/`, and `main` went on
   without that branch on its first-parent line. It has happened twice in this repository's
   history, before v0.10.0 and before v0.19.0.
3. **The push only adds.** It is atomic and never forced. `main` must fast-forward, and a tag
   already published never moves. Anything else is refused with a message that names
   `docs/RELEASING.md`, before the release's GitHub Release. A push that is certain to be
   refused is refused earlier, before anything is published, while the version can still be
   tagged again. On a tag, `verify`, which every publish job waits for, reads the published
   repository (`tools/check_template_history.py`) and refuses the release when:
   - it cannot read the repository;
   - the repository holds a newer release;
   - the commit the published `main` was built from is not on this release's first-parent line.
4. **The credential reaches one repository and meets no repository code.** It is a deploy key
   with write access to terp-template alone, held as `TEMPLATE_DEPLOY_KEY` in the `release`
   environment.
   - `build-template` runs the script and holds no credential.
   - `publish-template` holds the key. It checks nothing out and only downloads the built
     history and pushes it, to GitHub's pinned host key.
5. **It publishes after PyPI, beside npm.** An app the template renders installs the release
   from both registries. `publish-template` waits for PyPI and enters the `release` environment
   together with `publish-npm`, so they share one approval.
6. **The release checks what it published.** `check-template` waits until both registries
   serve the release, then:
   - runs the README's quickstart against terp-template, verbatim except for `--defaults` on its
     one `copier copy`;
   - runs the app's own `terp verify --profile full` in what it rendered;
   - updates the previous release's app to this one and finds no conflict.

   The GitHub Release waits for it.
7. **The quickstart renders from the published repository.** An app starts with
   `uvx copier copy gh:AITT-NL/terp-template my-app` and follows releases with
   `uvx copier update`.
8. **The published repository carries the framework's `LICENSE` and `NOTICE`.** Copier renders
   `project/` alone, so an app does not receive them.

## Context

Copier reads a template from the root of a repository. The template is a folder in the
framework's, so the quickstart's `copier copy gh:AITT-NL/terp-framework/template` was "repository
not found". 0.51.0's first fix rendered from a checkout's `template/` folder. That works, but an
app rendered from a folder records no template version, so `copier update` could never bring it
a later release. A developer without Studio could start an app, and not keep it current.

Studio has always rendered from a VCS-backed template: its image runs the same script over a
full framework clone at its pin. Its tests hold the synthesis: second-parent release commits,
identity, determinism and the tags the build places. The determinism was measured before this
decision. A build from framework v0.44.0 reproduced the template repository in a Studio image
built at that release, every commit and every tag the image holds. A build from v0.50.0 kept
that history as its prefix and carried every release tag. So the published repository holds the
very commits Studio's apps recorded, and such an app can move to it with its `_commit` intact.

## Alternatives considered

- **Move the template's source to its own repository.** The template and the framework code it
  needs would land in two pull requests and two releases. The framework's template tests would
  test a copy, and the template's pins could fall behind the framework they name. Rejected: two
  sources for one thing.
- **Split the history with another tool (`git subtree split`, `filter-repo`).** Either is
  deterministic in its own way, but not in this script's. Studio's apps record this script's
  hashes, and a different method would give every one of them a `_commit` the published
  repository does not hold. Rejected.
- **Let terp-template pull from the framework with its own token.** It needs no cross-repository
  credential. But its workflow file would be a commit in a tree that must be `template/`, or it
  would live on a default branch, which the repository's page shows instead of the template.
  Rejected.
- **A GitHub App token instead of a deploy key.** Its tokens are short-lived. But it is one more
  App to create and one more private key to hold in the same environment, and a deploy key
  already reaches one repository. Chosen against for now. Worth revisiting if releases come to
  use an App for other things.
- **Publish after npm.** The order would be strict, but the run would park for a third approval.
  A release approved twice and then left alone would then never publish its template. The
  failure it guards against, npm refusing the release after PyPI took it, is the one
  `docs/RELEASING.md` already recovers by re-running `publish-npm`. Rejected.

## Consequences

- **The owner sets terp-template up once before the next release.** The repository must be
  created empty, with its deploy key, the `TEMPLATE_DEPLOY_KEY` secret and a ruleset that keeps
  `main` and the tags from moving (`docs/RELEASING.md`, "The template repository"). Without the
  repository, `verify` refuses the release before anything is published. Without the key or the
  secret, the release publishes PyPI and npm and stops at `publish-template`, and re-running the
  failed jobs once they exist completes it.
- **Releases are tagged on `main`.** A release tagged on a branch that changed `template/` leaves
  the next release off its line, and `verify` refuses that one until it is tagged again on a
  commit whose first parents pass through it (`docs/RELEASING.md`, "If verify refuses the
  template history").
- **The synthesis is a published interface.** A change to how `tools/build_template_repo.sh`
  makes a commit changes every hash and strands every app. `test_template_repo_build.py`
  recomputes the chain with the plumbing it has always used, and the push refuses a history
  that is not a fast-forward.
- **Who may make a `v*` tag is who may publish a template**, as for the signer image
  (`docs/RELEASING.md`, GHCR). The tag ruleset that limits it covers this too.
- **Studio's copy of the script goes once its pin passes this release.** Studio builds its own
  template from its pin with a copy of the script that is the same apart from its header
  comment, so the two produce the same hashes. Once Studio pins a release that carries
  `tools/build_template_repo.sh`, it runs that and drops its copy. That release is 0.52.0 or
  later: 0.51.0's script, like Studio's copy, carries every tag, and `spec-v0.53.0` stands on
  0.51.0's own commit, so an app rendered from a build pinned there records
  `_commit: spec-v0.53.0`, a tag the published repository does not hold. 0.52.0's script
  carries `vX.Y.Z` tags only.
- **Text that quotes the first fix's quickstart changes.** The public site quotes the checkout
  commands of 0.51.0's first fix, which never shipped in a release. It quotes the published
  source once this release is out.
