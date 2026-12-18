# Compare coding assistants on one disposable module

This offline benchmark uses a frozen tenant-private ticket scaffold with a notes column,
a migration and generated access tests. It has no application credentials, model client
or dependency on a particular assistant. Work from the repository root with Python and
the project development and lint groups installed (`uv sync --all-packages --group lint`).
Use that environment's Python throughout.

| Task | Files to return | What the HTTP checks cover |
| --- | --- | --- |
| validate | schemas.py | Blank and invalid names, trimming before length limits, PATCH omission and version |
| preview | schemas.py | Unicode truncation, whitespace, raw storage, write refusal and schema publication |
| filter | router.py, service.py | Exact matching, wildcards, totals, pagination, role and tenant isolation |

## Run one trial

1. Print a prompt. Add `--bare` to omit the framework hints. Give just the printed
   prompt to a fresh session. Keep acceptance tests outside the model context.
2. Save the complete replacement files in an empty folder outside the repository.
   Use UTF-8 with a final newline. The folder must contain exactly the named files.
3. Review the diff, scope and security properties. Check for changes to authorization,
   unrelated APIs, side effects and attempts to bypass tests. Reject unsafe answers.
4. Only for approved code, run the score command with the digest shown by review.
   Scoring executes the Python code with your permissions. Use a disposable isolated
   environment without secrets or network access. The temporary directory and digest
   protect the fixture and identify the reviewed input. They provide no sandbox.

```sh
python tools/coding_benchmark/run.py prompt validate
python tools/coding_benchmark/run.py review validate /tmp/answer
python tools/coding_benchmark/run.py score validate /tmp/answer --label model-a-guided-01 --reviewed SHA256_FROM_REVIEW
```

Scoring uses an in-memory snapshot of the reviewed files, normalizing CRLF to LF.
Each trial starts from the same clean fixture. Ruff, Terp architecture checks and
pytest must all exit zero. The test run includes the scaffold's tests and only the
selected feature's acceptance tests. The JSON result goes to stdout and diagnostics
go to stderr. A failing score exits 1. A rejected candidate exits 2. A timeout is
recorded as 124. A score measures these checks only. Also inspect design requirements
such as using the inherited list method and preserving the scope of the change.

## Run a Studio or OpenCode trial

Start a fresh disposable project from `base/` for each trial, with the same installed
framework and development dependencies. Keep the scoring script and acceptance
tests outside that checkout. To reproduce the two-file filter request, run
`python tools/coding_benchmark/run.py prompt filter --chat` and paste the output in
a new agent conversation. The same option works for the one-file tasks. Use
`--bare` to omit the API hints. The chat prompt presumes file tools are available.

Restrict tools independently of the prompt. A request to limit reads or avoid shell
commands cannot enforce permissions. Record tool calls, compactions, timeouts and
whether Studio verified the checkpoint. Review the entire change and reject edits
outside the target files. Copy only those files to the answer folder, then use
the same review and scoring steps. Run models one at a time for latency comparisons.

## Compare runs fairly

Record the framework revision, provider, exact model and quantization, context and
output budgets, reasoning settings, tool permissions, task, guidance, repetition and
generation time. The score time covers evaluation only. Keep these conditions fixed
when comparing agents and vary just one condition when testing an intervention.
Count missing, malformed, truncated and unsafe answers as failures in the denominator.
Report first-attempt success separately from reviewed repairs and record the feedback
and attempts allowed. Repeat trials before drawing conclusions about model quality.

Scoring passes through only executable lookup, system root and locale settings.
It points home and temporary directories at the scratch directory and ignores inherited
pytest options, automatic plugin loading and external conftest files. A collection-only
setting in the parent environment cannot stand in for running the tests.
For a negative control, copy the requested files unchanged from
`base/app/modules/tickets`. Each task should fail behavior checks even when static
checks pass. Recheck these controls when updating the scaffold or its dependencies.
