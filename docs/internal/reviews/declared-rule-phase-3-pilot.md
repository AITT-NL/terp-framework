# Phase 3 declared-rule pilot

Keep example coverage advisory in quick verification and run targeted mutation on demand for changed rules. Five controlled changes to the worked quote exposed two omissions in the coverage check. After correcting those omissions, quick verification signalled all five. Operation replay still demonstrated whether the application’s actual assertions caught a changed service decision.

## What the examples detected

Each run kept the synthetic, application-owned expectations fixed. The expression run checked examples with typed inputs in memory. The operation run selected matching pytest parameters, ran the original declaration, then ran the same operation with one changed validator. The quote tests checked HTTP responses and committed state. The expense tests reloaded the row through the service. These measurements used SQLite. A skipped database parameter contributes no detection.

| Fixture | Static criteria with a proposed example | Detected in memory | Additional edits detected by operations | Edits tried |
| --- | ---: | ---: | ---: | ---: |
| Worked quote | 17 / 17 | 9 | 9 | 18 |
| Signed rounding | 8 / 8 | 4 | 0 | 4 |
| Expense requiring a receipt | 4 / 4 | 3 | 1 | 4 |

A separate repeat used both SQLite and a disposable PostgreSQL 17 instance. Each database detected all ten stateful edits. Both runs completed every selected case.

The ten additional detections were two archive changes, seven changes to moves or grants, and one relaxed expense limit. The expense create cases both pass at the higher limit. Its update to 25.01 without a receipt supplies the distinguishing refusal. These are deliberately injected faults. All detections in this table have proposed example evidence.

## Five changes measured by both methods

In a fresh copy of the example app for each row, change only `app/modules/quotes/models.py`. Run the static check with the example data held fixed. Count a signal when an applicable criterion loses its last matching example or an existing expectation disagrees. This definition keeps a missing owner confirmation separate from a missing test input. For mutation, start with the original app and the corresponding single edit. A detection requires an independent observation.

| Single change | Static check before review | Static check after the fix | Detection by the examples |
| --- | --- | --- | --- |
| Raise the discount ceiling from 25 to 26 | Missing new boundary examples | Same | In-memory refusal at 25.01 |
| Omit labour cost from the margin | Two recorded amounts disagree | Same | In-memory margin examples |
| Remove draft → approved | Remaining criteria still covered | Two move outcomes disagree | Approval and missing-grant HTTP cases |
| Drop the grant on draft → approved | Remaining criteria still covered | Missing-grant refusal disagrees | Missing-grant HTTP case |
| Add draft → ordered without a grant | Missing move examples | Missing examples and a conflicting recorded refusal | Draft-to-ordered HTTP case |

The earlier static check found three of five. Removing an edge also removed its acceptance criterion. Removing a grant removed its denial criterion. The checker now compares recorded move outcomes even when that criterion disappears. A grant can still be denied by its role floor, so the mere presence of that grant does not establish a contradiction. The two additional signals bring the static result to five of five. Mutation contributed two additional detections before this fix and zero unique detections after it on this paired sample.

## Multiplication control

| Independent case | Distinct, nonzero operands | Output after dropping quantity | Detection |
| --- | --- | ---: | --- |
| 1 × 3 = 3 | Satisfied | 3 | Survives |
| 2 × 3 = 6 | Satisfied | 3 | Detected |

The executable control uses the static operand criterion and the pilot’s normal edit generator and grader. Multiplication is confined to this measurement fixture. The versioned runtime calculation grammar supports subtraction and explicit rounding. If multiplication enters that grammar, add a criterion for a case whose expected result differs from the retained operand. [Control cases](../../../tests/architecture/test_rule_pilot_comparison.py)

## Time and review effort

Times are wall-clock seconds on one development machine. Static and pure timings include CLI startup and give the median of three fresh processes. Operation timings include startup and one complete SQLite run per fixture. They are indicative and depend on migrations, application startup and the selected tests.

| Fixture | Static verification | In-memory mutation | Mutation with selected operation tests |
| --- | ---: | ---: | ---: |
| Worked quote | 4.01 s | 2.71 s | 214.84 s |
| Signed rounding | 2.93 s | 2.08 s | All four edits detected in memory |
| Expense | 2.79 s | 1.93 s | 6.42 s |

Review effort is counted in items presented for inspection. Across the three unchanged fixtures the static report presented 29 criteria and 29 distinct proposal records to review. The mutation reports classified 26 edits using 26 distinct proposed examples and left zero survivor questions after operation replay. In the separate multiplication control the first case left one question about a dropped quantity. A reviewer can inspect each detection’s example IDs and, for operation tests, the exact pytest nodes. These counts measure the workload shown by the tools. Owner time, owner accuracy and defect prevalence in applications remain unmeasured.

## Phase 3 review

A synthetic discount example that accepts 30.00 exposed a false coverage result. The
25.00 and 25.01 boundary cases were both confirmed, so the quick check previously
reported complete coverage. It now reports the conflicting example and its revision
status. Formula coverage also checks supplied prior results, including intermediate
calculations. Historical-edit criteria include compound conditions that can reject
an active row. A calculated condition may need a concrete example to establish
that such a row is attainable.

Operation replay now checks the recorded prior values, normalized changes and kind
of write on both runs. An assertion during a different write or an unexercised
move supplies no detection. Repeating the worked quote and expense runs on SQLite
and PostgreSQL detected the same ten stateful edits on each database. All the
selected cases completed. The rounding control still detected four edits in memory.

## Reproduce

From the repository root, run the commands below. Set up the usual disposable test databases for any dialects you want to measure. For the other static and in-memory runs, substitute `tests/fixtures/rounding` or `tests/fixtures/expense` for `apps/example`.

```sh
uv run terp verify --root apps/example --only rule-examples --format json
uv run terp rules mutate --app-root apps/example --all --format json
uv run terp rules mutate --app-root apps/example --all --operation-test tests/test_quotes_rules.py::test_rule_example --format json
uv run terp rules mutate --app-root tests/fixtures/expense --all --operation-test tests/test_expense_operation.py --format json
uv run pytest tests/architecture/test_rule_pilot_comparison.py
```

For day-to-day use, supply a rule ID or a previous rule surface to narrow the run. Review surviving inputs with the owner and record the independently supplied outcome through the existing example approval workflow.
