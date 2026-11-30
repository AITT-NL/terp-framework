# 0228 — An app cuts its signed release in its own CI, and its key stays in a key service

- **Status:** Proposed on 2026-11-30. Nothing of it is built yet; *What is built* names the pull
  requests in their order.
- **Date:** 2026-11-30.
- **Relates:** builds on
  [ADR 0187](0187-in-the-generated-state-the-framework-renders-the-build-files.md), whose
  `terp release build`, `gate` and `sign` and whose signer image this puts to work for an app,
  and which leaves "who signs and where the key lives" outside itself. Also builds on
  [ADR 0200](0200-a-release-is-signed-only-over-a-green-release-profile.md), whose green
  profile `sign` still requires. Key rotation follows
  [ADR 0189](0189-sealing-and-signing-retire-a-key-on-their-own-clocks.md).

## Context

ADR 0187 built the three release jobs and the signed manifest, and the framework's own release
lane runs them in CI with a throwaway key. An app rendered from the template cannot run them
yet, for three reasons:

- **The template has no release workflow.** Its `.github/` holds `ci.yml` and Dependabot's
  file. No job builds, gates or signs.
- **The signer image is not published.** Its Dockerfile says nothing publishes it yet, and its
  release table is empty. So the image would sign nothing that pins a published `terp-arch`.
  ADR 0187 names the release pipeline's work: "publish it by digest with provenance, fill the
  release table, and pin git".
- **`sign` holds no key.** `--signer <argv>` is the production path, and `--sign-key <file>` is
  refused without `--test-key`. Where the key lives is the deploy tool's to say, and nothing says
  it for an app.

A deploy tool that takes these releases verifies each envelope against the builder keys enrolled
for the app. The protocol it speaks accepts Ed25519 and ECDSA P-256. The key services an app's
owner can keep a key in sign differently:

- Azure Key Vault signs with ECDSA P-256 and has no Ed25519.
- AWS KMS signs Ed25519 only over a raw message of at most 4096 bytes. A release manifest is
  larger: the deploy protocol's golden one is 5252 bytes. Its pre-hashed form, Ed25519ph, is
  another signature, which a plain Ed25519 verifier refuses.
- Google Cloud KMS signs Ed25519 over the raw message, with a size limit its documentation does
  not state.
- ECDSA P-256 is signed over a SHA-256 digest by all three, so any manifest can be signed.

## Decision

1. **The template gains a release workflow, `.github/workflows/release.yml`.** It runs on a
   pushed tag `v*`, and on `workflow_dispatch` with the tag as its input, so a deploy tool can
   start a release. It has four jobs, each on a fresh GitHub-hosted runner, chained by
   artifacts: `build`, `gate`, `sign` and `publish`. No two jobs share a host, so `sign` records
   `--hosts separated` (ADR 0187, *Hosts*).

2. **Each job holds only its own credential.** This is ADR 0187's split, made concrete:
   - `build` holds the registry's push credential, scoped to the app's repositories, and
     `contents: read`. Its build containers hold nothing.
   - `gate` holds the registry's pull credential and `contents: read`, and runs the release
     profile with the services the template's CI gate runs. It holds no push credential and no
     way to the key.
   - `sign` holds the pull credential and `id-token: write`, and nothing else. The `id-token`
     lets it reach the key service through the cloud's federated trust, which trusts this job's
     environment only. It runs `terp release sign` from the signer image, on a runner where no
     app code ran.
   - `publish` holds `contents: write`, and nothing else. It attaches `release.dsse.json`, the
     manifest and the SBOMs, as `sign` wrote them, to a GitHub release for the tag. The envelope
     keeps the name `sign` gives it, so a deploy tool finds it by that name and knows a release
     by its content, never by the GitHub release's name.

3. **`terp release kms-sign` is the signer.** It is a framework command the signer image
   carries, used as `--signer` (a JSON argument list).
   - It reads the pre-authentication encoding on standard input, as `sign` hands it.
   - It hashes the encoding with SHA-256, and asks the key service to sign the digest with an
     ECDSA P-256 key.
   - It converts the service's raw `r || s` answer to the DER form `sign` and every verifier
     check.
   - It prints `{"keyid", "sig"}`. The `keyid` is the hex SHA-256 of the public key's DER
     SubjectPublicKeyInfo.

   Azure Key Vault comes first. The vault's URL and the key's name are arguments, and the access
   token comes from the environment the `sign` job's federated login gives it. The private key
   never leaves the service, and the token lasts the job. Other key services join behind the
   same command as `kms-sign <service>`. `sign` still verifies the envelope against
   `--public-key` before it writes anything.

4. **Configured at run time, not at render.**
   - Repository variables name the registry, the key service, its vault and key, and the
     public key (PEM) `sign` verifies against.
   - Repository secrets hold the two registry credentials.
   - The template asks no copier question for any of it, so a change needs no re-render.
   - Unconfigured, the workflow stops at its first step with one sentence that names what to set.
     A rendered app that never releases this way is never red for it.

5. **The framework's release pipeline publishes the signer image first.** It publishes the image
   by digest with provenance and fills its release table, ADR 0187's open item. The app's
   workflow pins that digest, and Dependabot proposes the next one. Until the image is published,
   the template does not gain the workflow.

6. **No private key in a CI secret.** `--sign-key` stays a test-only path. A long-lived key in a
   repository secret can be copied out by any workflow that reads the secret. That is what its
   refusal exists to prevent, and a signer script that read such a secret would be the same key
   file in another form.

## What is built

In this order, each its own pull request:

1. The release pipeline publishes the signer image by digest with provenance, and fills its
   release table. It is held by a test that the published digest is the one built from the
   tagged commit.
2. `terp release kms-sign azure-key-vault`. It is held, against a fake vault with no network,
   for:
   - the digest of the encoding it signs;
   - the DER form of the signature, which `sign`'s own check accepts;
   - the `keyid`;
   - a refusal for a key that is not P-256, an answer that is not a signature, and a missing
     token, each in one sentence.
3. The template's workflow, its `DEPLOYMENT.md` section, and the template's `AGENTS.md` line. A
   template test holds each job's permissions:
   - no `id-token` outside `sign`;
   - no write outside `publish`;
   - no registry push outside `build`.
4. The release lane signs one release through `kms-sign` against the fake vault, and verifies it
   with `terp promote`.

## Alternatives

- **One job for all three.** It is simpler, but `build` and `sign` would then run on the host
  where the gate ran the app, which ADR 0187 rules out.
- **An Ed25519 key in a key service.** Azure has none. AWS cannot sign a manifest this size, and
  Google's limit is unknown.
- **An Ed25519 key in a CI secret.** Refused in decision 6.
- **Copier questions for the registry and the key.** A change would need a re-render, and none
  of these values is a secret, so a repository variable serves better.

## Open

- AWS KMS and Google Cloud KMS behind `kms-sign`.
- Provenance attestations for the app's images, beside the signed manifest.
- A deploy tool enrols the key before the first release it signs. Rotating it follows ADR 0189:
  enrol the new key, sign with it, then retire the old one on its own clock.
