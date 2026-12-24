# 0258 — A mutant that ran out of time is not a caught one, and the mutation checks ask less

- **Status:** Proposed. *What is built* names the tests that hold each part.
- **Date:** 2026-12-23
- **Amends:** [ADR 0232](0232-a-change-adds-no-mutant-its-tests-miss-on-the-lines-it-writes.md),
  decision 1 (a mutant that times out was detected), decision 3 (mutmut ran every mutant of a
  function that holds a changed line) and decision 8 (a time-out was detected, and a mutant only
  the type check refuses was red).

## Problem

`diff-mutation` and `frontend-diff-mutation` make small faults, mutants, in the lines a change
writes, and ask whether a test fails on each.

- Both counted a mutant whose tests ran out of time as caught. The limit was on the clock. On a
  busy machine healthy tests reach it too, so the busier the machine, the greener the check.
- `diff-mutation` started one worker for each CPU of the host, also in a container that may use
  two. That alone made tests run out of time.
- It ran every mutant of a function the change touches, and then judged only those on the changed
  lines.
- `frontend-diff-mutation` spent most of its time on mutants that change the wording of a text, or
  that the app's own type check refuses in the same profile.
- A report showed ten findings and only counted the rest.

## Decision

**1. A mutant is caught when a test fails on it, when it crashes the test process, or when it never
ends. "Never ends" is judged on processor time, not on the clock.** A busy machine makes a test
take much longer. It hardly changes the processor time the test uses.

- Python: a pytest plugin, `terp.core._testing_clock`, notes the processor time of each test on the
  untouched code. On a mutant the test may use 20 times that, and at least 10 seconds. It may also
  use at least 5 times what the heaviest test used, because the first test of a process sets up the
  fixtures the session shares. The system ends a test past its limit with another signal than
  mutmut's own limit does, so the exit code tells the two apart.
- Frontend: a Stryker plugin, `terp_stryker.mjs`, runs Stryker's own vitest runner and watches the
  processor time. A mutant may use 30 seconds, and three times what its tests are expected to take.
  Its time-out carries a reason. A time-out of Stryker's clock carries none.

**2. A mutant whose tests ran out of time on the clock has no verdict, and the check is red.** The
report names these apart from the mutants no test notices, and says what to do. The clock is now
far away: at least 150 seconds for mutmut, and 300 seconds more than Stryker expects. What still
reaches it is a very busy machine, or a test that waits for something that no longer comes.

**3. The same holds for memory.** A test of a mutant may use 512 MiB more private memory than the
untouched run needed at its peak. A program that a test starts inherits the limit, so where the
largest such program needed more, its need counts. A loop that fills a list then gets a
`MemoryError`, its test fails, and it is caught. The limit never goes above one the process already
has, and where the system refuses it or does not say what a process uses, there is none. A process
that the system ended for lack of memory has no verdict. In the frontend each test process has a
limit of its own, which Node sets. A process that reaches it ends itself, which is a crash, and
Stryker tries once more. Only a process that was killed from outside has no verdict.

**4. No limit works while the tools time the untouched code.** A slow test turns nothing red.

**5. `diff-mutation` runs the mutants it judges, and no other.** It asks mutmut which mutants it
makes and which lines each one changes, and names those that touch a changed line. When there is
none, the check is not applicable and starts no test. The number of them is compared with mutmut's
record afterwards, and a listed mutant without a result is red.

**6. It uses no more workers than there are CPUs for it**: the least of the CPUs the process may run
on and each quota of its container, rounded down, and at least one. Stryker needs nothing here,
because Node follows a quota by itself.

**7. The wording of a text is not asked about.** mutmut's three mutants of a string and Stryker's
`StringLiteral` are left out. The frontend report says how many texts it left out. A text in a
condition is still asked about through the condition: for `status == "paid"` there is still
`status != "paid"`. Object literals are still asked about, because many of them are behaviour: a
filter sent to the API, a sort order, a prefilled form.

**8. A frontend mutant that the app's own type check refuses is answered, and counted apart.** The
type check blocks in the same profile. The plugin asks the app's own `typescript` whether the
changed file gets more errors than it had. It puts the mutant's text in the place of the old, once
as it is and once in brackets, and only an expression that gets errors both ways is refused: in
`a ?? b ?? c` the mutant of the first two is `(a && b) ?? c`, which compiles, and without the
brackets it does not. **Where no test covers the mutant it stays red**, so a new file without a test
cannot pass because types refuse its mutants. When that TypeScript does not offer the service the
plugin uses, every mutant goes to the tests.

**9. A red report lists every place at its end**, by file and line, with what to do. The first ten
findings are also shown with their diff. `terp verify` keeps the end of a long report, so the list
and the next step are always in it.

An app installs nothing for this and edits nothing. Its counted markers keep working.

## Limits

- **Windows** has no timer on processor time and no such memory limit. A loop that never ends is
  red there as out of time, not caught.
- **A system without `/proc`**, such as macOS, has the limit in processor time and not the one in
  memory.
- **A suite with a test that uses more than 30 seconds of processor time.** Each test may then use
  more than 150 seconds, five times that, and the clock can end a loop that never ends first. The
  check is then red without a verdict, not green. A limit in the test itself answers it.
- **A program that a test starts and that sets far more memory aside than it uses**, over 512 MiB
  more, can fail under the memory limit. What it used is known, and not what it set aside.
- **A program that a test starts** is not counted in the test's processor time. When it never ends,
  the clock ends the test, and that is red.
- **vitest has a limit of its own for each test**, 5 seconds on the clock by default. On a machine
  with far too little processor time a healthy test can fail on it. That counts as caught, as it
  did before.
- **The type check reads the changed file only.** A mutant that causes an error in another file goes
  to the tests.
- **One member of a list of texts** is no longer asked about, such as `"late"` in
  `["open", "late"].includes(status)`. A test for that case is still worth writing.
- **A small container.** The memory a mutant may add is per worker. Two workers fit in 2 GiB for an
  ordinary app. With less, the system may end a process, and the check is red without a verdict.

## Consequences

- A check that was green because tests ran out of time can now be red. The gaps were there before.
- The frontend check takes less time: 1,387 seconds of processor time where it took 3,893, on an app
  with 1,094 mutants on the written lines. That was with four CPUs on a very busy machine.
- `diff-mutation` takes less time where a change writes a few lines of a large function. Where every
  line is new it takes about as long as before, and it can take somewhat longer: it asks about
  fewer mutants, but starts one test process for each CPU it may use, where it started one for each
  CPU of the host.
- `tools/framework_mutation.py`, the framework's weekly run, counts as it did: its record is a
  number that both kinds of ending are part of.
  Amended by [ADR 0274](0274-the-weekly-mutation-run-asks-what-main-gained-and-lists-what-no-test-notices.md):
  the record is gone, and running out of time is no verdict there either.
- `terp verify` no longer says that nothing checks whether a test would fail (`test-efficacy` in its
  list of what it does not check). It says which part is asked, and which is not.

## What is built

- `terp.cli.diff_mutation` and `terp.cli.diff_mutation_frontend`, their shared report in
  `terp.cli.diff_mutation_report`, and `terp.cli.cpus`. Held by
  `tests/architecture/test_diff_mutation.py`, with the real mutmut: an endless loop, a loop that
  fills a list in a test and in a fixture, a wait that never ends, also as the only answer, a slow
  test on the untouched code, a test that starts a large program, a process with a memory limit of
  its own, the mutants that run and the workers, a mutant that starts above the changed line, a
  change no mutant touches, texts, and thirty places in a report. By
  `tests/architecture/test_diff_mutation_frontend.py`: every status Stryker gives, the configuration
  and the reports. By `tests/architecture/test_usable_cpus.py`: made-up container quotas.
- `terp.core._testing_clock`, held by `tests/architecture/test_testing_clock.py`. Only this check
  loads it. An ordinary test run does not have it.
- `terp_stryker.mjs`, run with the real Stryker by the template-acceptance job: a mutant the type
  check refuses, an untested file, a loop whose fault lies outside the loop, and faults inside a
  chain of `??` and of `&&`, which the type check must not refuse.

## Not done

- **No result is kept between runs**, as ADR 0232 says. It was measured on an app whose build ran
  the frontend check three times. Between every two runs the screens and the shared test helper had
  changed, so a memory that is safe would have saved nothing.

## Alternatives

- **Try a time-out again, alone and with a longer limit.** Not needed: with processor time the first
  run gives the verdict, also on a busy machine.
- **Call every time-out red.** A loop that never ends is a real catch, and a test cannot fail on it
  quickly.
- **`@stryker-mutator/typescript-checker`.** It is one more package in every app. On that app it
  took 142 seconds, against 66 for the plugin's own check, which did not look in brackets yet. That
  second look adds about half to its processor time. The package refuses a few mutants more, those
  with an error in another file.
- **No type check of mutants.** On that app every mutant it refuses is also killed by a test. The
  tests need longer to say so.
- **Leave out object literals as well.** Most of those the type check does not refuse are behaviour.
