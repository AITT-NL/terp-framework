# 0228 — An app cuts its signed release in its own CI, and its key stays in a key service

- **Status:** Proposed on 2026-11-30, and revised the same day after three rounds of adversarial
  review (see *Debate*). All four of its parts are built:
  - the framework's release pipeline publishes the signer image, attested, with its release
    table filled. Decision 6 was amended for it, since no tagged tree can hold the digest of an
    image built from it;
  - `terp release kms-sign` signs with Azure Key Vault, and the OIDC request variables are kept
    from every program but the signer;
  - the template carries the release workflow, and `docs/DEPLOYMENT.md` the setup. The images go
    to GitHub's registry only, for now (see *Open*);
  - the release lane signs a release through `kms-sign` against a fake vault, and `terp promote`
    takes it.

  *What is built* names the four parts and the tests that hold each. Decision 1 was amended on
  2026-12-02: a deploy tool starts a release by making the tag, and dispatches the workflow only
  to run a tag again.
- **Date:** 2026-11-30.
- **Relates:** builds on
  [ADR 0187](0187-in-the-generated-state-the-framework-renders-the-build-files.md), whose
  `terp release build`, `gate` and `sign` and whose signer image this puts to work for an app,
  and which leaves "who signs and where the key lives" outside itself. Also builds on
  [ADR 0200](0200-a-release-is-signed-only-over-a-green-release-profile.md), whose green profile
  `sign` still requires. Rotating the release key follows
  [ADR 0189](0189-sealing-and-signing-retire-a-key-on-their-own-clocks.md) by analogy: that ADR
  governs other keys, and its clocks fit this one.

## Context

ADR 0187 built the three release jobs and the signed manifest, and the framework's own release
lane runs them in CI with a throwaway key. An app rendered from the template cannot run them
yet, for three reasons:

- **The template has no release workflow.** Its `.github/` holds `ci.yml` and Dependabot's
  file. No job builds, gates or signs.
- **The signer image is not published.** Its Dockerfile says nothing publishes it yet, and its
  release table is empty, so it would sign nothing that pins a published `terp-arch`. ADR 0187
  names the release pipeline's work: "publish it by digest with provenance, fill the release
  table, and pin git".
- **`sign` holds no key.** `--signer <argv>` is the production path, and `--sign-key <file>` is
  refused without `--test-key`. Where the key lives is the deploy tool's to say, and nothing says
  it for an app.

A deploy tool that takes these releases verifies each envelope against the builder keys enrolled
for the app. The protocol it speaks accepts Ed25519 and ECDSA P-256. The key services an app's
owner can keep a key in sign differently:

- **Azure Key Vault** signs with ECDSA P-256 and has no Ed25519.
- **AWS KMS** signs Ed25519 only over a raw message of at most 4096 bytes. A release manifest
  records each image's digest, its packages' and SBOM's digests and the gate's assurance, so even
  a small app's runs past that. Its pre-hashed form, Ed25519ph, is another signature, which a
  plain Ed25519 verifier refuses.
- **Google Cloud KMS** signs Ed25519 over the raw message. Its documentation does not say whether
  a size limit applies.
- **ECDSA P-256** is signed over a SHA-256 digest by all three, so any manifest can be signed.

## Decision

1. **The template gains a release workflow, `.github/workflows/release.yml`.** It runs on a
   pushed tag `v*`, and on `workflow_dispatch` run on such a tag's ref, so that a release tag
   can be cut again.
   - A deploy tool starts a release by making the tag. A tag made through GitHub's REST API with
     a person's token starts `on: push: tags` as a pushed one does.
   - It dispatches the workflow only to run a tag again: a dispatch on a tag just made would
     build and sign that tag a second time.
   - (Amended on 2026-12-02. The decision first had a deploy tool start a release by
     dispatching the workflow on the tag, before a tag made through the API was known to start
     the run.)

   It has four jobs, each on a fresh GitHub-hosted runner, chained by job outputs and artifacts:
   `build`, `gate`, `sign` and `publish`. No two jobs share a host, so `sign` records `--hosts
   separated` (ADR 0187, *Hosts*). The trust base of that word is GitHub's hosted runner: a fresh
   VM per job, discarded after it.

2. **Only a release tag reaches the key, and only reviewed code holds it.** A login federated to
   a GitHub environment alone is not enough. GitHub issues that environment's token to any
   workflow, on any ref, that names it: a branch's edited `ci.yml`, a dispatch on a branch, or a
   tag carrying its own `release.yml`. So the key is reached under four conditions together:
   - **The `release` environment admits only tags matching `v*`**, by its deployment tag policy.
     A job on any other ref is refused that environment, and its token with it.
   - **A tag ruleset limits who may create, move or delete a `v*` tag** to the repository's
     release managers. Whoever may tag may release; nobody else can make a ref the environment
     admits.
   - **The key service trusts the `release` environment only**, through a federated credential
     on the subject `repo:<owner>/<repo>:environment:release`, in the exact form GitHub writes it
     for the repository, which may carry the owner's and the repository's numeric ids
     (`repo:<owner>@<id>/<repo>@<id>:...`); the key service matches it exactly. Where it can match
     a claim by pattern, it also requires `job_workflow_ref` to name this repository's
     `.github/workflows/release.yml` at a `refs/tags/v*` ref.
   - **Release managers review what runs with the key.** A ruleset on the default branch requires
     a release manager's review (by `CODEOWNERS`) for `.github/**` and for the files that pin
     `terp-cli` and the signer image. A tagged commit's own `release.yml`, every action it calls
     and the signer it pins all run in `release`, and `job_workflow_ref` names the same path
     whatever that file holds. A required review alone is not enough, because it is not voided
     when new commits arrive. So the same ruleset also requires a pull request before merging,
     with no bypass for writers; dismisses stale approvals when new commits are pushed; and
     requires approval of the most recent reviewable push. `CODEOWNERS` lives in `.github/`,
     where `.github/**` covers it and GitHub reads it first. The tag decides when the key is
     used, and this review decides what code uses it. That holds because release managers tag
     only commits on the reviewed default branch, which no ruleset can enforce, so it is
     theirs to keep.

   **What stays possible.** Anyone who may dispatch the workflow may run it on any existing `v*`
   tag, so an old release can be signed again with today's key. Its gate runs again, and the
   tag is one a release manager made. A `v*` tag made before the ruleset existed is such a tag
   too, and the setup guide lists them for the owner to keep or delete.

   **The plan requirement.** A private repository needs a GitHub plan that enforces deployment
   tag policies on environments, and tag and branch rulesets. On a plan without them, these
   conditions cannot hold, and the setup guide says that such a repository must not give the key
   service its trust. It does not soften them into a check the workflow runs on itself, because
   an edited workflow drops that check.

3. **Each job holds only its own credential.** This is ADR 0187's split, made concrete:
   - **`build`** holds `contents: read` and the registry's push credential, and its build
     containers hold nothing. It uses no cache, and hands the pushed digests on as job outputs.
     Outputs are read from the job itself, not from an artifact another job could rewrite.
   - **`gate`** holds `contents: read` and the registry's pull credential, and runs the release
     profile with the services the template's CI gate runs. It holds no push credential and no
     way to the key. It runs app code, which may reach the job's own artifact and cache tokens.
     So the images `sign` reads come from `build`'s outputs, which the gate cannot alter. The
     gate's document stays the gate's word, as ADR 0187 has it: app code the gate runs could
     alter it, and `sign` holds it to the commit's pinned `terp-cli` (ADR 0200) and no further.
   - **`sign`** holds `contents: read`, since `sign` reads the commit's tree and history from git
     itself, plus the pull credential and `id-token: write`. It runs in the `release` environment,
     uses no cache, and runs `terp release sign` from the signer image on a runner where no app
     code ran.
   - **`publish`** holds `contents: write`, and nothing else. It attaches `release.dsse.json`, the
     manifest and the SBOMs, as `sign` wrote them, to a GitHub release for the tag. The envelope
     keeps the name `sign` gives it, so a deploy tool finds it by that name and knows a release
     by its content, never by the GitHub release's name.

   **Registry credentials are short-lived where the registry allows.** GitHub's own registry takes
   the job's token, with `packages: write` in `build` and `packages: read` in `gate` and `sign`. A
   registry that offers a federated login gets that. A long-lived registry credential is a
   secret of the `release` environment only, never a repository secret. A repository secret is
   readable by any workflow, the reason decision 7 gives for refusing a key in one.

4. **`terp release kms-sign` is the signer.** It is a framework command the signer image carries,
   used as `--signer` (a JSON argument list). It:
   1. reads the pre-authentication encoding on standard input, as `sign` hands it;
   2. hashes the encoding with SHA-256;
   3. obtains its own access token, by asking GitHub for the job's OIDC token from the request
      variables the job passes into the signer's container, and exchanging it with the key
      service's directory, so nothing outside the command holds the token. While the job runs,
      those variables can mint such a token, so `sign` hands them to the signer's process alone:
      its git calls, the generator and the sandbox get none of them;
   4. asks the key service to sign the digest with an ECDSA P-256 key;
   5. converts the answer to the DER-encoded signature `sign` and every verifier check, and
      writes it in standard base64, as `sign` decodes strictly;
   6. prints `{"keyid", "sig"}`, the `keyid` being the hex SHA-256 of the public key's DER
      SubjectPublicKeyInfo. The command takes that public key as an argument, the same PEM `sign`
      names in `--public-key`, since a sign-only permission cannot read the key back. It checks
      that the signature verifies under that key before it prints.

   **Azure Key Vault comes first.** It answers ES256 as a raw `r || s` in base64url, and the
   command converts that. Other services join behind the same command as `kms-sign <service>`,
   each with its own answer form; AWS KMS and Google Cloud KMS already answer DER. The vault's URL
   and the key's name are arguments. The identity the login yields holds only the key's `sign`
   permission, on that one key. The token it gets expires on the directory's clock, about an
   hour, not at the job's end; it lives only in the command's memory. The private key never leaves
   the service. `sign` still verifies the envelope against `--public-key` before it writes
   anything.

   **Moving the key is a change of adapter and of variables, never of format.** The command's
   adapter for a service (`KeyService`) does one thing: it turns a SHA-256 digest into a DER
   signature. The hashing, the check, the key's id and the output stay the command's.
   - A key moved to another cloud's key service, or to a signing server of the owner's own,
     comes with an adapter for it.
   - A server of one's own takes the same job OIDC token as it is, and checks its issuer and
     its subject, the `release` environment, itself.
   - The workflow names the service and the key in repository variables (decision 5). Moving
     changes those variables and enrols the new public key with the deploy tool. The old key
     is retired on its own clock (ADR 0189, by analogy).
   - Nothing is re-rendered, and `sign`, the envelope and the runner stay as they are, since
     all they see is an ECDSA P-256 key.

5. **Configured at run time, not at render.**
   - Repository variables name the registry, the key service, its vault and key, and the public
     key (PEM) `sign` verifies against.
   - The template asks no copier question for any of it, so a change needs no re-render.
   - The workflow runs only on a release tag or a dispatch on one. Unconfigured, it fails at its
     first step with one sentence that names what to set. An app that never cuts a release this
     way is never red for it, and one that tags a release without configuring it is.

6. **The framework's release pipeline publishes the signer image first.** It publishes the image
   by digest with provenance and fills its release table, ADR 0187's open item.
   - The image is built from the wheels the release published, each checked against what the
     index serves, and its release table is filled from the index. It is pushed by digest, the
     framework's release workflow attests its build provenance, and only then is it tagged with
     the release's tag, never `latest`.
   - The attestation is worth what the framework's own tag rules are worth: whoever may make a
     `v*` tag there may run an edited `release.yml` under that name. So the framework repository
     holds itself to decision 2's tag ruleset: only release managers create, move or delete a
     `v*` tag.
   - The template's `sign` job runs the signer of the newest framework release, found when it
     runs, and never the version the app pins: an app cannot choose its own verifier (ADR 0187
     decision 6), and the signer's release table carries every release from its floor up. `build`
     runs `terp release build` from the same newest release, the operator's toolchain, never
     the app's environment.
   - The template cannot render the digest: the template is part of the tagged commit the image
     is built from, and no tree can hold the digest of an image built from it.
   - Before it runs the image, `sign` verifies the attestation: the framework's `release.yml`,
     at that release's tag, built the digest the tag names. It then runs the image by that
     digest and never by the tag, so a tag moved afterwards changes nothing that runs.
   - (Amended on 2026-11-30, twice. The decision first said the template renders the digest;
     when part 1 was built, that it names the image by the version the app pins. The review of
     part 3 showed that lets an app choose its verifier by its pin.)
   - Until the image is published, the template does not gain the workflow.

7. **No private key in a CI secret.** `--sign-key` stays a test-only path. A long-lived key in a
   repository secret can be copied out by any workflow that reads the secret. That is what its
   refusal exists to prevent, and a signer script that read such a secret would be the same key
   file in another form.

## What is built

In this order, each its own pull request:

1. The release pipeline publishes the signer image by digest with provenance, and fills its
   release table. It is held by a test that the published digest is the one built from the
   tagged commit. **Built:** `release.yml`'s `build-signer` and `attest-signer`, and
   `tools/signer_release_table.py`. They are held by `test_release_workflow.py`,
   `test_signer_release_table.py` and `test_signer_context.py`.
2. `terp release kms-sign azure-key-vault`. It is held, against a fake directory and a fake vault
   with no network, for:
   - the digest of the encoding it signs;
   - the conversion of `r || s` to a DER signature in standard base64, which `sign`'s own check
     accepts;
   - the `keyid`, from the public key it is given;
   - the token exchange, and that only the signer's process receives the OIDC request variables;
   - a refusal for a key that is not P-256, an answer that is not a signature, and a missing
     OIDC request variable, each in one sentence.
3. The template's workflow, its `DEPLOYMENT.md` section with the setup (the environment's tag
   policy, the tag ruleset, the review ruleset with its four settings and `CODEOWNERS`, the
   federated credential, the plan
   requirement, the `v*` tags that predate the ruleset), and the template's
   `AGENTS.md` line. A template test holds the workflow's shape:
   - no `id-token` outside `sign`, and `sign` in the `release` environment;
   - no `contents: write` outside `publish`, and `packages: write` only in `build`;
   - no cache in `build` or `sign`;
   - hosted runner labels only;
   - no `pull_request` or `pull_request_target` trigger;
   - every action pinned by commit SHA.

   **Built:** `template/project/.github/workflows/release.yml`, copied into every app as it is
   (a GitHub expression is Jinja's syntax too), the setup in `docs/DEPLOYMENT.md` ("Releasing
   from the app's own CI"), and golden rule 14 in the template's `AGENTS.md`. They are held by
   `test_template_release_workflow.py`, which runs the workflow's own shell for the ref and
   variable check and for the signer's lookup. It also holds that:
   - `build` and `sign` run the newest framework release's tools, and no step of either runs
     the app's environment;
   - `sign` verifies the signer's attestation before it runs the image by the attested digest;
   - the OIDC request variables are passed into the signer's container by name, and nowhere
     else. GitHub gives them to every step of `sign`, none of which runs the app's code;
   - `publish` attaches only the files `sign` wrote, by their SHA-256s.

   A job's own token may read the framework's public attestations from another organisation's
   repository: a first real run, in a repository outside the framework's organisation, verified
   the signer's attestation with it (2026-12-02). The step still fails closed where it cannot.
4. The release lane signs one release through `kms-sign` against the fake vault, and verifies it
   with `terp promote`.

   **Built:** `tests/release_lane/fake_vault_signer.py` runs as `sign --signer` in the signer
   image. What `kms-sign` does with a key runs as it is: the Azure adapter, the token exchange,
   the conversion to DER, and the check against the public key. Its command line is held by
   `test_release_kms_sign.py` instead. Only the network is replaced, by a fake GitHub OIDC
   endpoint, directory and vault holding a P-256 key. Each refuses a request without the token,
   the assertion, the registration or the key the lane gives.
   - The lane hands the OIDC request variables to the container, so the request token is
     checked to reach the signer through `sign`.
   - `test_a_release_signed_through_a_key_service_is_one_promote_takes_by_that_key_alone` holds
     that the envelope verifies under the P-256 key and carries release `a`'s images.
   - It also holds that `terp promote` refuses the envelope with the lane's Ed25519 key, before
     anything runs, and verifies it by the P-256 key's id. Promoted over release `b`, it then
     has every unit run `a`'s signed images.

   The egress client cannot reach a fake vault on the loopback, by design, so the fake is put
   in place in the signer's own process.

## Alternatives

- **One job for all three.** It is simpler, but `build` and `sign` would then run on the host
  where the gate ran the app, which ADR 0187 rules out.
- **A reusable `sign` workflow in a separate, protected repository, pinned by commit SHA.** The
  key service would then trust that workflow's `job_workflow_ref`, whatever the app's repository
  holds. It is stronger against a writer of the app's repository, and it is the pattern the SLSA
  generators use. But it is a second repository for every owner to keep. Decision 2's review
  ruleset confines what runs with the key to code a release manager approved, which is what the
  separate repository would add. Kept as the next step for an owner who cannot keep that review
  apart from the app's writers.
- **Keyless signing (Sigstore).** A short-lived certificate bound to the workflow's identity
  replaces the long-lived key. But the deploy tool verifies against builder keys it enrols, which
  keyless signing has none of. Taking it would change the deploy protocol's trust model, and that
  is not this ADR's to change.
- **An Ed25519 key in a key service.** Azure has none, AWS cannot sign a manifest this size, and
  Google does not say.
- **An Ed25519 key in a CI secret.** Refused in decision 7.
- **Copier questions for the registry and the key.** A change would need a re-render, and none of
  these values is a secret, so a repository variable serves better.

## Debate

One round of adversarial review, before anything was built:

- **The environment alone guarded the key** (blocking). GitHub issues an environment's token to
  any ref's workflow that names it, so any writer could have had the vault sign an arbitrary
  manifest and skip ADR 0200's gate. Answered by decision 2: the tag policy, the tag ruleset, the
  subject, and the plan requirement.
- **`sign` lacked `contents: read`.** It reads the commit's tree and history itself. Answered in
  decision 3.
- **The conversion is Azure's, not every service's.** Base64url is not the standard base64 `sign`
  decodes. The token outlives the job, and how it reaches the signer's container was unsaid.
  Answered in decision 4, where the command does the exchange itself.
- **Registry credentials as repository secrets** contradicted decision 7's own reason. Answered
  in decision 3.
- **Dependabot does not follow an image digest inside a workflow.** Answered in decision 6: the
  signer is the newest framework release's, found when the workflow runs, and its attestation
  names the digest.
- **The risks that were missing.** The gate's app code shares a runner with the job's tokens. The
  hosted runner is the trust base. The template test was too narrow. Keyless signing was not
  weighed. Each is answered above.

The second round, on the revision:

- **The tag decides when, not what** (blocking, narrowed). A writer without tag rights could still
  change `release.yml` on the default branch and have it run with the key at the next tag.
  Answered by decision 2's fourth condition: release managers review `.github/**` and the pins.
- **Old tags.** A dispatch can sign an old tag again. This is now stated, and the setup lists the
  tags that predate the ruleset.
- **The OIDC request variables can mint a token**, so they reach the signer alone. Answered in
  decision 4, and held by a test.
- **A sign-only permission cannot read the public key**, so `kms-sign` takes it as an argument.
- **The gate's document is the gate's word** and can be altered by the app code the gate runs. The
  text now says so instead of claiming the opposite.
- **`build` writes packages.** The template test's permission line is now exact.
- **Rulesets on private repositories need the same plan** as the environment's tag policy. The plan
  requirement now names both.

The third round closed a gap in the review condition. A required review is not voided by
commits pushed after it, so a writer could have had a harmless change approved and then pushed
an edited `release.yml` to the same pull request. The ruleset's settings above close it.

## Open

- **A registry other than GitHub's.** The workflow pushes to `ghcr.io/<owner>/<repo>` with each
  job's own token. Another registry needs its credential in the `release` environment, where
  `build` and `gate` do not run, or a federated login of its own. Each is a change to the
  workflow, and none is built yet.
- **The signer's third-party distributions are resolved when it is built.** Each is installed by
  its hash, as `uv export` gives it. The framework commits no lock, so nobody reviews that set
  before an image carrying it is attested. A lock kept for the signer alone would let a change to
  it be reviewed like any other.
- **The release table's earlier versions are the index's word.** The signer checks this
  release's wheels against the ones the release built. Earlier `terp-arch` releases are taken
  as the index lists them. Each wheel's PEP 740 provenance, which names the workflow that
  uploaded it, would make them this repository's word too.
- **git in the signer image is not pinned.** It is the one apt installs from Debian's current
  archive. Debian's signatures vouch for it, but two builds may carry two versions. Pinning it
  to a snapshot of the archive would make every pull request's CI depend on the snapshot
  service. So it waits for a measured need, as the app images' system packages do (ADR 0187).
- AWS KMS and Google Cloud KMS behind `kms-sign`.
- Provenance attestations for the app's images, beside the signed manifest.
- A deploy tool enrols the key before the first release it signs. Rotation follows ADR 0189 by
  analogy: enrol the new key, sign with it, then retire the old one on its own clock.
