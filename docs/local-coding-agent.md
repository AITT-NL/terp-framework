# Coding with a local model

Use `terp agent` from a development checkout to propose small changes to an existing
Python module. It can also scaffold the starting module with the standard generator.
The model cannot invoke tools, apply its patch, run checks, commit or approve changes.

## Start with a trusted development environment

Install `terp-cli[agent]` at your project's Terp version as a development dependency.
Start a trusted OpenAI-compatible server on `127.0.0.1:1234`. Check its logging,
retention and upstream routing before sharing source. The client connects only to
IPv4 loopback via Terp egress. A local server can still forward requests elsewhere.
Use `--port` to select another local port. An optional `TERP_AGENT_TOKEN` supplies the
bearer header. Keep it in the process environment.

```sh
terp agent models
terp agent init --model local/model-id
terp agent create module rooms --profile owner-private
```

Replace `local/model-id` with the exact ID returned by the server. Init creates
`.terp-agent.json` in the project root and refuses to overwrite an existing file.
It stores only the model ID. Check that ID before using someone else's project,
especially if the server loads models on demand. A command-line `--model` overrides
`TERP_AGENT_MODEL`, which overrides the file. Either override lets you skip init.

Choose an access profile deliberately with `terp guide access`. The create command
runs `terp new module`, including its normal filesystem writes. Follow its mounting
and migration instructions. For an existing module, skip creation.

## Give the model a smaller change

Run `terp agent context` to print the same offline reference included in the system
prompt. It reads schema defaults and signatures from installed packages. No model or
application import is needed to print it. You can paste it into another coding tool.

```sh
terp agent implement rooms "Strip outer whitespace and reject blank names" --validator name --dry-run
terp agent implement rooms "Strip outer whitespace and reject blank names" --validator name --output name.patch
```

In validator mode only `schemas.py` goes to the model. The answer supplies the
body of a single function. The CLI generates the import and pre-validation methods
in the matching Create and Update classes and emits a diff. The field must already
exist in both classes. Review the body as arbitrary code before applying the diff.
Try null, omission, oversized values and valid updates in an isolated test environment.

`--inference auto` recognizes Qwen and Inkling at the start of the final model ID
component. It requests disabled thinking on Qwen and low reasoning on Inkling.
Use `--inference generic` to omit both optional parameters or explicitly select
`qwen` or `inkling` for an alias. Server support varies. `--max-tokens` accepts
128 through 8192 and defaults to 6144. A truncated reply is always refused.

## Preview and propose

```sh
terp agent implement rooms "Add notes capped at 400 characters to the table and create, update and read schemas. Default to an empty string on create. Keep updates optional." --file models.py --file schemas.py --dry-run
```

Read the request before sending. The preview includes your task and the complete
contents of `models.py`, `schemas.py`, `service.py`, `router.py` and `module.py` from
`app/modules/rooms`. Use `--root` and `--package` for another scaffold location.
**The file flags limit proposed edits. All five files still go to the server.**
Remove sensitive data first. Tasks can also appear in shell history. Keep tokens,
production logs and personal information out of source, prompts and diagnostics.

Repeat without `--dry-run` and add `--output rooms.patch` to save a new UTF-8 diff.
Without an output path the diff goes to stdout. Only the first four files can
change, with all four requested by default. Keep the scope small. The JSON user
message is capped at 24,000 bytes and the answer at 6,144 tokens. Size the server
context for both. Incomplete answers, unexpected filenames and Python syntax
errors are refused. A syntactically valid patch can still be dangerous or wrong.

## Review and verify

1. Inspect every hunk. Check authorization, tenant isolation, ownership, audit,
   validation, migrations and version handling. Treat model text as untrusted.
2. On a clean branch, run `git apply --check rooms.patch` from the project root.
   Only after approval, apply the reviewed patch with `git apply rooms.patch`.
3. Add feature tests for defaults, 400 and 401 characters, updates, stale versions
   and access by a different user. Run `pytest tests/rooms` including the generated
   access tests. Update the migration and API contract as needed.
4. Ask for advisory feedback or supply a sanitized failure description. Each command
   reads the current source on disk. A pending patch is invisible to the model.

```sh
terp agent review rooms "Check for inconsistent limits and unauthorized writes"
terp agent repair rooms "An update incorrectly accepts 401 characters of notes" --file schemas.py --output fix.patch
terp agent check --profile quick
terp agent check --profile full
```

Review repairs the same way. Check calls `terp verify` and returns its exit status.
Run it only in a trusted checkout because verification can execute project code.
Use `--list` to inspect the checks first. Keep all required CI and release gates.

## Compare models

Start each model from a separate copy of the same scaffold. Keep the request,
profile, server limits and test suite fixed. Record the model ID, quantization,
context size and whether the first proposal passed without edits. Count malformed
answers, failed assertions and repair attempts separately. Try a tenant-private
module as a second case and test cross-tenant access explicitly. A passing example
does not establish that a model can maintain every access profile or module.
