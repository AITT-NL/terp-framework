# 0247 — The gate runs on every CPU and measures every process

- **Status** Accepted
- **Date** 2026-12-21
- **Related decisions** 0003, 0091

## Problem

The gate ran its 10,881 tests in one process. On GitHub's four-CPU runner that took
about 23 minutes on every pull request, and the oldest-interpreter job about 15 to 20
more, while three of the four CPUs stayed idle.

Coverage measured only that one process. A tool under `tools/` that a test runs as a
subprocess was never measured, even though `[tool.coverage.run] source` names `tools/`
so that those scripts are held to the same bar as `terp.*`. Three lines of the coding
benchmark's runner had no test, and the gate could not see it.

## Decision

Run the suite with `pytest -n auto`, one xdist worker per CPU, in the gate, the
release gate and the oldest-interpreter job.

Measure every Python process the suite starts. `[tool.coverage.run]` sets
`parallel = true` and `patch = ["subprocess"]`, so each worker and each subprocess
starts coverage at interpreter start and writes its own data file. The gate is now
three commands: `coverage run -m pytest -n auto`, `coverage combine`,
`coverage report`. Coverage still starts before pytest loads its entry-point plugins,
so the import-time lines of terp-core's pytest plugin (ADR 0091) are traced.

A stand-in `terp` package that a test writes under its temporary directory and runs in
a subprocess is a fixture, not framework code. `omit` excludes pytest's temporary
directories.

A parametrized test's ID must be the same in every worker. xdist refuses to start when
workers collect different tests, so a random value belongs in the test body or behind
an explicit `ids=`, never in a generated ID.

## Consequences

- On four CPUs the suite ran 3.7 times as fast in a local trial (41 to 11 minutes on a
  loaded host, coverage included).
- A test that shares state with a test running beside it can now fail intermittently.
  A test that needs a port, a file or a database creates its own.
- `coverage report` alone reads no data. The documented commands include `combine`.
- Code that only runs in a subprocess now counts toward the 100% bar.
