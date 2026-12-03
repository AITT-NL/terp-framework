# 0229 — The signed release carries the app's environment schema

- **Status:** Proposed on 2026-12-02, and built with it: `terp release sign` carries the file,
  and `terp promote` holds it. *What is built* names the tests that hold each part. Noted on
  2026-12-03: the verdict decision 2 takes covers the strict reading of JSON too.
- **Date:** 2026-12-02.
- **Relates:** extends the release manifest of
  [ADR 0187](0187-in-the-generated-state-the-framework-renders-the-build-files.md) decision 6
  (its `inputs`, which `sign` recomputes from the commit's tree), in the way
  [ADR 0194](0194-an-apps-api-contract-is-a-committed-file.md) carries the API contract. Reads the
  dialect of `environment.schema.json` that `terp verify --only env-seams` checks. Holds to
  [ADR 0228](0228-an-app-cuts-its-signed-release-in-its-own-ci-and-its-key-stays-in-a-key-service.md)
  decision 3: the gate's document is the gate's word, and `sign` reads the tagged tree itself.
  Supersedes nothing.

## Decision

1. **`sign` carries the app's environment schema.** Where the signed commit holds
   `environment.schema.json`, the manifest's `inputs.environmentSchema` carries it as every
   carried file is carried: its path, its SHA-256 and its content. Where the commit holds none,
   the key is left out, as the contract's is, and the manifest is what it was. An app that has
   not adopted the seam declares nothing.
2. **A schema the readers refuse is not signed.** `sign` takes the verdict on the manifest's
   shape, which Terp Studio's reader applies and `env-seams` reports, over the bytes the commit
   holds, and refuses the release where it finds anything. The refusal names each finding and
   the remedy. A schema committed as a symbolic link is refused as the contract's is.
   - `sign` applies the rules of the framework release it runs, the newest (ADR 0228 decision
     6). The gate applies those of the app's pinned `terp-cli`. Where a later release added a
     rule, such as a name becoming platform-owned, the gate passes and `sign` refuses, and the
     refusal says that updating the pin shows the finding.
   - `sign` does not take `env-seams`' seam findings, which concern the app's compose files,
     not what the manifest carries.
   - (Noted on 2026-12-03. The verdict now covers the strict reading of JSON that Terp Studio
     holds a carried schema to before its dialect, as the runner will: nesting deeper than 64,
     counted on the text first, is the whole verdict, and below it a key written twice in one
     object, `NaN` or an infinity, and a lone surrogate are each a finding. Every number is
     read as its text, as Studio reads it. Python's own reader takes all four, so a schema that
     declared a variable secret and then plain could be signed, and then be refused by the
     deploy tool. The decision is unchanged: these are readers' refusals it already named.
     Holding the verdict and Studio's reader to one shared fixture in terp-spec, rather than to
     cases written on each side, is a follow-up.)
3. **`terp promote` holds a carried schema to its SHA-256**, as it holds every carried file.
4. **The manifest's version does not change.** Every reader of a manifest reads the keys it
   names and passes others by: `terp promote`, and the deploy tools that read one. So a manifest
   with the key breaks no reader, and one without it reads as before.

## Context

A deploy tool gives an app's services the variables the app declares, and no others. A target's
own fields and the platform's generated secrets sit in the same records as the app's values, but
are not the app's, and must not reach its services.

So the tool must know which names the app declares, for the release it deploys:
- **Read from a workspace, the names can drift from the release.** The workspace may hold an
  edit made after the release was cut.
- **Read from the release's tree, they need a fetch.** The tool needs a checkout or the
  repository's API at the release's commit, a credential it otherwise does not need.
- **The signed manifest already carries the files the release was cut from:** the declaration,
  every profile, and the API contract. The schema is one more.

The builder signs it with the rest. So the tool reads the names from the release itself, under
the signature it already verifies.

A schema in the manifest must also be one the readers take. Terp Studio's reader refuses the
whole file on its first defect, so a carried schema it refuses would give the app none of its
variables, secrets included.
- The release profile runs `env-seams`, which refuses such a schema.
- `sign` takes the gate's document as the gate's word alone: app code the gate runs could alter
  it (ADR 0228 decision 3).
- `sign` reads the tagged tree from git itself, so it holds the schema to the reader's verdict
  too, by the newest rules, which a reader of today applies.

## What is built

- **The verdict over bytes.** `terp.cli.envfindings`:
  - `schema_findings` takes the verdict over a manifest's bytes;
  - `manifest_findings` gives it for the project's file, the way `env-seams` and `terp env`
    always have.
  - The rule for each declaration stays in `terp.cli.envschema` (`property_findings`), which was
    at the package's size limit.
  - A file nested deeper than Python's JSON reader goes is a finding, where it was a traceback.
  - Held in `tests/architecture/test_cli_env_seams.py` by
    `test_a_manifests_bytes_get_the_verdict_its_file_gets`,
    `test_a_manifest_nested_past_the_json_reader_is_a_finding_not_a_traceback` and
    `test_a_manifest_that_cannot_be_read_is_a_finding`.
  - The strict reading of the text (2026-12-03), held in the same file by the tests of its
    section *the manifest's text*, from
    `test_a_variable_declared_twice_is_refused_rather_than_read_as_its_last_declaration` to
    `test_a_file_written_for_findings_is_refused_quickly_with_a_bounded_list`, by
    `test_a_manifest_nested_past_the_json_reader_is_a_finding_not_a_traceback`, and by its rows
    in `test_every_refusal_the_deploy_side_makes_is_named_by_the_gate`. Numbers read as their
    text by every reader of the schema (`terp.cli.envjson`), and written back so by
    `terp env set --declare`, are held in `tests/architecture/test_cli_env_file.py` too.
- **The carried file.** `terp.cli.release.manifest.carried_environment_schema`, written into
  `inputs` by `sign`. Held by `tests/architecture/test_release_environment_schema.py`:
  - the file carried, and nothing without one;
  - a link refused;
  - a schema with findings refused, one that is not UTF-8 among them, and (2026-12-03) one that
    declares a variable twice and one that holds `NaN`;
  - the carried file held to its SHA-256 by `parse`.

  And by `tests/architecture/test_release_sign.py`: a signed release carries the commit's
  schema, and a commit whose schema the readers refuse is not signed.

- **The guide.** `docs/DEPLOYMENT.md`, *Releasing and promoting*, says what `sign` carries and
  refuses, and how to check a schema before tagging.

## Alternatives

- **Carry the declared names only.** The tool also needs each name's `format`, so that a secret
  is never handled as plain configuration, and where it is required. The file carries both, and
  carried whole it is byte for byte the commit's, held to its SHA-256 like every carried file.
- **Write the key as `null` where the commit has no schema.** A reader could then tell an app
  that declares nothing from a manifest signed before this ADR. No reader acts on the
  difference: both mean no declared variable. The contract's precedent leaves the key out.
- **Leave the verdict to the gate.** The gate's document is the gate's word, and the gate runs
  app code. A refused schema would be signed and refused at every deploy, one defect at a time.
- **A new manifest version.** Every reader passes an unknown `inputs` key by, so no reader needs
  one. A version change would refuse every manifest at every older `terp promote`, for nothing.

## Open

- **How a deploy tool uses it** is the tool's own: Terp Studio reads the names to choose which
  of an environment's values a release job carries. Whether a runner holds a job's values to
  the schema, and refuses one the app does not declare, is that runner's to decide.
