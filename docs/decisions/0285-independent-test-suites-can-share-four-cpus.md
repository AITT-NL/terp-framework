# 0285 — Independent test suites can share four CPUs

- Proposed on 27 December 2026. Amends [0260](0260-terp-verify-runs-its-static-checks-side-by-side.md) for projects that opt in.
- Related to [0258](0258-a-mutant-that-ran-out-of-time-is-not-a-caught-one-and-the-mutation-checks-ask-less.md). Tests in `tests/architecture/test_verify_pairs.py`.

## Decision

Leave test and mutation checks sequential by default. On a dedicated Linux worker, an app that has proven the two sides independent may add this setting to its existing table in `pyproject.toml`.

```toml
[tool.terp.verify]
paired_checks = ["tests"]
```

The two choices are independent. Add `"mutations"` to the list only after validating mutation results under load. Remove the key to roll back or use an older CLI. Old CLIs reject unknown keys. Neither choice changes the checks selected, a check's applicability, report order or the criteria for passing.

- In full and release, `tests` overlaps backend and frontend unit tests. The frontend suite can start before decision examples. Decision examples run alone after both, and screen checks still follow. The app must have no dependency on the previous order.
- `mutations` overlaps the two changed-line mutation checks after the test phase. A single selected member always runs alone. Additional project commands never join a pair. The quick profile is unchanged.
- Only a worker with exactly four effective CPUs, visible cgroup v2 limits, at least 100 spare process slots and 2 GiB available memory qualifies. Both disposable threads must establish disjoint two-CPU masks before either suite starts. Children inherit these masks. A denied mask or insufficient resources leaves both suites in the original sequence. These are admission checks. Memory and PID availability can change later.
- Normal red results remain in the report. An internal error or interruption stops subsequent work and ends running descendants. Once either check starts there is no serial retry. A Vitest test or hook wall timeout reported as a kill now leaves the mutation check red with an unfinished mutant, including in sequential runs.

## Evidence and limits

A small app rendered from the hub layout ran 9 backend and 2 frontend tests with 4 Python and 6 frontend mutants. An in-process prototype ran those four checks with warm dependencies in eight matched rounds on each CPU budget. The order alternated. Four CPUs saved a median 20.6% of elapsed time and won all eight comparisons. The test phase alone used 39.8% more peak proportional memory. Two CPUs took 2.5% longer overall, including a 20.3% slowdown during mutations. Host load varied. These are measurements of the selected checks on this fixture, not an estimate for the full profile.

The implementation ran the same fixture with decision examples and screen checks included. With the equality assertion removed from each suite, both the serial and paired runs found one survivor in each language. Delaying the comparison mutant past Vitest's own limit yielded an unfinished mutation and a failing check.

Use one verification at a time on the worker. There is no host-wide admission service. Confirm the suites share no writable data, ports, databases or generated files. Check tool-specific worker counts, memory and timeouts with representative changes. Keep mutations sequential where tests rely on wall time or custom timeout plugins. Verify a known survivor on both sides under load before opting in. The runner cannot infer whether an arbitrary failed assertion came from contention. A larger suite or an asymmetric change may run faster sequentially.
