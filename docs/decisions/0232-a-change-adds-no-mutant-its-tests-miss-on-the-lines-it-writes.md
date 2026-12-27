# 0232 — A change adds no mutant its tests miss, on the lines it writes

- **Status:** Accepted on 2026-12-05, with framework 0.50.0, where it is built. Decisions 9
  and 10 added on 2026-12-06. *What is built* names the tests that hold each part. *Not done*
  names what this decision leaves for later. Decision 3 repaired on 2026-12-27: a mutant is
  judged by the lines it alters, where mutmut's own place for it asked about more.
- **Date:** 2026-12-05.
- **Amended by:** [ADR 0258](0258-a-mutant-that-ran-out-of-time-is-not-a-caught-one-and-the-mutation-checks-ask-less.md)
  (2026-12-23), decisions 1, 3 and 8: a mutant whose tests ran out of time has no verdict and is
  red, only the judged mutants run, the wording of a text is not asked about, and the frontend's
  own type check answers the mutants it refuses.
- **Amended by:** [ADR 0274](0274-the-weekly-mutation-run-asks-what-main-gained-and-lists-what-no-test-notices.md)
  (2026-12-24), decision 10: the weekly run asks about what main gained, keeps no record, and is
  red only when it could not answer.
- **Relates:** [ADR 0230](0230-a-declared-business-rule-holds-every-write-that-touches-it-and-its-owner-accepts-each-revision.md),
  whose change base this check reads; [ADR 0119](0119-a-module-owes-tests-and-the-standard-recognises-two-places-to-keep-them.md), which asks
  that tests exist, where this asks what they notice; [ADR 0059](0059-strict-frontend-boundary-and-escape-hatch-budget.md),
  under which the check blocks or does not run; and [ADR 0103](0103-the-ideology-one-pattern-enforced-escapable-by-proof.md),
  under which an escape is a person's, never quiet. Supersedes nothing.

## Decision

1. **`terp verify --profile full` and `--profile release` run `diff-mutation`, and it answers
   the `test-adequacy` lane.** For each Python line a change adds or edits, it asks whether a
   test would fail if that line were wrong. A mutant (one small change to a line: `<` for `<=`,
   `and` for `or`, a constant moved by one) that alters a changed line is detected when a test
   fails on it, it times out, or it crashes the test process. It is red when it survives every
   test that runs it, when no test runs it, and when it was skipped, caught only by a type check
   or not run at all: a verdict the check cannot read is not a pass. The red report names each
   mutant by file, line and key, shows its diff, and says what answers it.
2. **The change is the one the business-rule checks read.** `TERP_RULES_BASE_REF` in CI (the
   pull request's base, or the commit before a push), else the merge base with the default
   branch, else the last commit on it; with no commit, everything. A file Git does not track yet
   is new in full; a rename counts only its edits; a deleted line leaves nothing to mutate. The
   scanned roots are the arch gate's (`app` and every declared root, nested ones included), less
   migrations and the directories pytest collects tests from (its `testpaths`, `tests` when the
   project declares none), and a blank or comment-only line is no part of the question. A test
   is a file where the runner collects tests, never a file named like one: a module elsewhere is
   code to judge whatever its name (`conftest.py`, `test_rates.py`), so no name takes code out
   of the question. A line the change did not write is not its debt, so an old weak spot in a
   function the change touches does not fail it. In the `release` profile the change is the
   release's last one, as it is for the rules' revisions: every change before it was judged when
   CI merged it, against the pull request's base or the commit before the push.
3. **mutmut is the realisation, and Terp writes its one configuration.** The check copies the
   working tree (the files Git tracks or would track) into a scratch directory, appends a
   `[tool.mutmut]` table to the copy's `pyproject.toml` that names the changed files and the
   app's test paths, and runs `mutmut run` there with the project's own interpreter, naming
   only the functions that hold a changed line. mutmut selects each mutant's tests by which
   ones ran its function, and stops at the first that fails; the check then reads mutmut's
   per-mutant record and judges only the mutants that alter a changed line. Which lines those are
   it reads by holding the mutant's text beside the function's. mutmut's own place (its source
   span) is the expression that changed, and for an argument emptied or left out that is the
   whole call: an app that added one line to the template's `create_app(...)` answered for every
   argument the template wrote. That span is used only where mutmut's copy of the function cannot
   be found in the file, since it asks about more lines and never about fewer. A finding names the
   first changed line its mutant alters. An app's own `[tool.mutmut]` is refused, because a second configuration is a second
   place to take code out of the question. mutmut is a dev dependency, in the template from
   this release, held to `>=3.10.0,<4`: 3.10 is the release the check is built and tested
   against, and a major release may move the record it reads.
4. **Tests can inspect a pristine copy of the changed source.** Tests request the
   `terp_source_root` pytest fixture for reading files and import application code normally
   to exercise its behaviour. The fixture points to the project root in ordinary pytest.
   The mutation runner takes a snapshot before writing its configuration or instrumenting
   files. Legacy modules that import the architecture gate and omit the fixture still run
   under `terp check` and `backend-tests`. The mutation report lists their exclusion.
5. **What mutmut does not mutate is named, with the reason, and gives no verdict.** mutmut
   mutates a module-level function and a method of a module-level class. It does not mutate a
   decorated function (a lone `staticmethod` or `classmethod` aside), such as a route handler; a
   method of a nested class; a function defined under an `if`, a `try`, a `with` or a loop;
   `__new__`, `__getattribute__` or `__setattr__`; or a function it finds nothing in to change.
   The check mirrors that selection, held against mutmut's own on every case, and every report
   names each changed function of those kinds by file, line and reason. When the change writes
   nothing else, or no mutant touches a changed line, the check passes as not applicable, so the
   lane reads not-run rather than passed. A green report also counts the changed lines no mutant
   touched.
6. **mutmut's `# pragma: no mutate` is refused, unless a person says why.** The pragma takes a
   line out of the question, so a mutant there can never survive. The `no_mutation_pragmas`
   catalog rule refuses it except beside `# arch-allow-no-mutation-pragmas: <why the two are
   equivalent>`, counted in the escape-hatch budget. It is for one case: an equivalent mutant
   (one no test can tell apart, because the two forms mean the same) that no rewrite of the line
   removes. The report and `terp guide testing` say to write the test first, then to write the
   line once, and that the marker is a person's decision, never an agent's. mutmut's region
   forms (`# pragma: no mutate block`, a statement and all it holds; `start` .. `end`, a run of
   lines) are refused with no marker that excuses them: a marker is counted once, and a region
   would excuse every line in it, lines later changes write included. The finding is marked
   unwaivable on its own (`ArchViolation.waivable`), because the rule has a marker for its
   one-line form.
7. **A check that cannot reach a verdict is red and says what would let it.** mutmut missing or
   outside the supported range (with the `uv add` line), no Git checkout, a change base Git does
   not know, a scanned root that is not there, a file that does not parse or is not UTF-8, a
   path Git quotes, and a suite that cannot run in the copy, with mutmut's own output and the
   three ways a test fails there: it reads a file Git ignores, one outside the project, or the
   app's own source.
8. **The frontend's half is `frontend-diff-mutation`, in the same profiles and the same lane,
   and Stryker is its realisation.** It asks the same question of the lines a change adds or
   edits under `frontend/src`, with the same change base: script files (`.ts`, `.tsx`, `.js`,
   `.jsx` and their module forms), less tests as the template's `vitest.config.ts` collects them
   (`*.test.ts`, `*.test.tsx`), declaration files and what Git ignores (the generated client).
   As in Python, a test is where the runner collects one, never a name: a `helpers.spec.ts` or a
   file under `__tests__/` is code to judge. Terp writes the one configuration into a scratch
   directory (the vitest runner, per-test coverage, a JSON report) and hands Stryker each run of
   written non-blank lines as a `mutate` range, naming its file by its absolute path; an app's
   own Stryker configuration file (any name Stryker reads by itself,
   `{,.}stryker{.conf,.config}.*`) is refused. Stryker makes a mutant only when it lies wholly
   within a range, so here a mutant that spans a written line and one the change did not write
   is not made, where in Python it is judged when it alters a written line: a block-statement
   mutant of a whole function is not this change's question when the change edited one line of
   it. Stryker runs the whole suite once, not only the tests vitest finds related to the written
   files (`related: false`), so a file no test imports is still asked about, and each of its
   mutants is red as covered by no test. Killed, timed out and a run-time error are detected;
   surviving every covering test, no covering test, a type-check-only catch and not run are red,
   with file, line, mutator and diff; a frontend with no test at all is red, since nothing can
   detect a mutant. Stryker's `// Stryker disable next-line` comment takes a line's mutants out
   (Stryker reports them ignored): the report counts each one, and the frontend lint rule
   `no-mutation-pragmas` refuses the comment except beside `// terp-allow-no-mutation-pragmas:
   <why the two are equivalent>`, counted in the frontend's escape-hatch budget, as decision 6
   does for Python. A disable without `next-line` holds until a `restore` or the end of the
   file, so, like mutmut's region forms, no marker excuses it. `@stryker-mutator/core` and
   `@stryker-mutator/vitest-runner` are frontend dev dependencies in the template, at `^10.1.1`:
   another major, or either one missing, is refused with the install line. With no `frontend/`
   (an API-only app) the check is not applicable, and so it is when the change writes no
   frontend code or no mutant lies within what it writes.

9. **No run-time budget, no mutation in `quick`, and `test-adequacy` stays recommended**
   (settled 2026-12-06, on the measurements under *Context*). The check takes as long as its
   tracing run plus the mutants of the written lines; a cap would turn a slow machine red
   without a verdict, so none is set. `quick` is the per-edit static checks, and this one runs
   the suite at least twice. The Terp Standard's `test-adequacy` lane stays `recommended`:
   Terp's own `full` profile already runs and blocks on both checks, and the lane's requirement
   is a claim to every other implementation of the standard, which cannot reach a verdict
   outside a Git checkout.
10. **The framework runs a full mutation run of itself weekly, held to a record that only
    shrinks** (settled 2026-12-06).
    Amended by [ADR 0274](0274-the-weekly-mutation-run-asks-what-main-gained-and-lists-what-no-test-notices.md):
    it asks about the lines main gained, one job for each package, and lists what no test notices
    in one issue. There are no shards and no record any more. What follows is what was decided
    before. `.github/workflows/mutation.yml` runs
    `tools/framework_mutation.py` over each package (`core`, `arch`, `cli`, `migrations` and
    the capabilities), split into shards by a stable hash of each file's path so a new file
    never moves an old one, every shard with the whole suite selected. A last job adds the
    shards up and holds each package to `tools/mutation-record.json`: more mutants that no test
    detects than the record holds is red and names the functions that hold most of them; a
    package with no record, or a shard that did not finish (mutmut failed, or a mutant was not
    run), is red and says so; fewer passes and says how to lower the record, which `record`
    does and never raises. The record holds each package's count, not each function's,
    because a rename would move a function's count to a name the record has never seen. The
    run has no PostgreSQL server, so the tests that need one skip on every run alike and the
    counts compare. The copy lays each package's `src/terp` out where mutmut imports mutated
    code from, beside the original layout the tests read files from, and is a Git checkout of
    what is tracked, so a test that asks Git sees what it would in CI; the lock, which is not
    tracked, is copied beside it untracked, and the contracts package is imported from the
    copy, found where the package itself lies (ADR 0082). A test that starts an interpreter of
    its own imports the copy's code too, and inherits the mutant under test. Each run of the
    suite, the one that finds which tests reach a function, the clean one and each mutant's, is
    in a process none of the others ran in, forked from one that has only collected the tests:
    a test that declares a table in its body cannot run twice in one process, and mutmut's
    default would run every test in the process it then forks each mutant from. A shard has a
    time of its own, inside its job's: when it runs out, mutmut is told to stop, keeps each verdict it saved, and the
    shard uploads what it found, which the last job names as unfinished.

    The counts compare only between runs the same tools measured, because another mutmut can
    make other mutants of the same line. The record names the mutmut and Python that measured
    it, each shard names its own, and a run with other tools, or with shards that disagree, is
    red. `record` then takes a new baseline: the record holds only what the new tools measured,
    larger counts included, and nothing the old tools measured. That is the one time a count
    grows, and it follows a change of tools someone made in the lock, in a reviewed change,
    never a change of tests. The first run's counts are recorded by a maintainer, from its
    results, as such a baseline.

## Context

The spec's `test-adequacy` lane named diff-scoped mutation testing as its reference realisation,
and `terp verify` emitted the lane as not-run because nothing answered it. Coverage cannot: it
says a line ran, not that anything would notice it changing, and the framework's 100% line bar
(ADR 0003) is not offered to applications because the cheapest way to reach a percentage is a
test that runs a line and checks nothing (the draft plan's §4.1).

The draft plan settled the bar in §4.5: a ratchet, not a percentage. A score over the whole
codebase lets a new survivor hide behind old kills, and running every mutant on every change
costs mutants times test time. Judging only the lines a change writes makes the cost follow the
change and the debt follow its author.

mutmut selects tests by function, not by line, so the line selector is this check's own: it
names the functions to mutate and judges the mutants that alter a changed line. mutmut's
own Git change detection was not used, because it picks its own base and mutates whole functions;
`mutate_only_covered_lines` was not used, because it would drop exactly the changed lines no test
runs, which are the first finding this check exists to make.

Decision 5 leaves a way out that is named but not counted: a function written as a decorated
one, or nested, is not asked about. Counting it would make every route handler a finding with no
answer but the pragma, and a handler is where the framework asks for little logic. Naming it in
every report keeps it visible to the reviewer of the change, and the plain way to have it judged,
moving the logic into a function the handler calls, is the one the guide teaches.

Stryker, unlike mutmut, takes line ranges (decision 8), so the frontend's half needs no
selector of its own beyond the written lines. A range is given as a Stryker pattern, which
Stryker reads as a glob, and it refuses a glob beside a range. A router's `[id].tsx`, or a
checkout under a directory named `work(1)`, holds glob characters, and Stryker turns a backslash
into a slash, so none can be escaped. Each such character is written as a class of one (`[[]`,
`[(]`), which minimatch reads as that character alone and not as a glob; the path is given
whole, so the checkout's own directories are written the same way. Matching the character with
`?` would not do, since `?` is itself a glob. A brace cannot be written as a class, because
minimatch expands `{a,b}` before it reads one, so a path holding a brace is refused with the
rename that answers it.

The tests are the runner's, in both halves. A file named like a test is not one unless the
runner collects it, so taking files out by name (`*.spec.*`, `__tests__/`, `conftest.py`) would
have taken out code no test ever runs, with a name as the only key.

The check is build-time only. What it judges is a property of the tests, which the running app
cannot observe; the `no_mutation_pragmas` catalog entry records that as `not-applicable`
(ADR 0084).

Measured on a scratch project, a change of one tested function runs in about 3 seconds. On the
example app, a one-line change to `TaskService.list` ran in 255 seconds, against 126 for the
plain suite on the same machine (four cores, SQLite). It made 13 mutants on the changed line,
and two survived: `skip=None` and `limit=None`, because no test of the tasks list notices the
page's offset or size being dropped. Most of the time is mutmut running the whole selected suite
once under tracing to learn which tests run which function. The example has no pytest
configuration of its own (it runs under the framework's), so the measurement passed it the
framework's options, and deselected the one test that reads the framework's CI files, which a
copy of the example does not hold.

On the framework itself (measured 2026-12-06, four cores): mutmut makes 100,488 mutants of its
source, 16,080 in `core`, 17,168 in `arch`, 47,503 in `cli`, 4,260 in `migrations` and 15,477
across the capabilities. `terp.core.decisions` alone, run against its two test files, made 334
mutants, killed 253 and left 81 undetected, at 14.7 mutants a second; the whole run took
48 seconds. A run with the whole suite selected first traces that suite once, which takes the
gate's own time (about 25 minutes here), and then runs each mutant against the tests of its
function, so a full run of the framework is hours, and no single change should pay for it.

## What is built

- **The check.** `terp.cli.diff_mutation`, with its line selector in
  `terp.cli.diff_mutation_lines`, dispatched from `terp verify` as `diff-mutation` in
  the `full` and `release` profiles and composed into `test-adequacy`. Held end to end, with the
  real mutmut on a scratch Git project, by `tests/architecture/test_diff_mutation.py`: a green
  change; a red change with a surviving and an untested mutant; a change no test runs at all; a
  project below its repository's root; a change under a nested declared root; a path with a
  space; a suite that runs the architecture gate over a budgeted marker; each change with
  nothing to ask about, with the functions it names; a suite that cannot run in the copy; and
  each way the check refuses to reach a verdict. The functions it mutates and their names are
  held against mutmut's own `mutate_file_contents`. The profile and the `test-adequacy` lane
  (its composition and its emitted status) are held in `tests/architecture/test_cli_verify.py`.
  The template-acceptance job runs the check on every render, over a change of its own.
- **The frontend's half.** `terp.cli.diff_mutation_frontend`, dispatched as
  `frontend-diff-mutation` in the same profiles and lane, with the written-line selector shared
  through `terp.cli.diff_mutation_lines`. Held by `tests/architecture/test_diff_mutation_frontend.py`
  against reports the real Stryker 10.1.1 wrote (`tests/fixtures/stryker/`): a green change, a
  red one with its diffs, the configuration it writes, the ranges handed to Stryker (only the
  written lines, by absolute path, with a file name and a checkout directory Stryker would read
  as a glob, and a brace refused), a mutant no test covers, an excused mutant, each way there is
  nothing to judge, a frontend with no test, and each refusal. The template-acceptance job runs
  it with the real Stryker on every render that has a frontend: a module `terp new module` writes
  is green on the change that adds it, a tested function in `[id].ts`, on a line a comment opens,
  is green, and a new file no test imports is red and named.
- **The frontend rule.** `no-mutation-pragmas` in `@terpjs/eslint-boundaries`, with its catalog
  entry, corpus and rule page, held by the frontend catalog and corpus tests (a marker excuses
  `disable next-line`; one above a disable that holds past its next line is still refused).
- **The rule.** `no_mutation_pragmas` in `terp.arch.rules.hygiene`, with its catalog entry,
  corpus and rule page, held by `test_no_mutation_pragmas` in
  `tests/architecture/test_arch_harness.py` (a marker excuses the one-line pragma and none
  excuses a region form) and the catalog and corpus tests.
- **The template.** mutmut in the dev group, Stryker and its vitest runner in the frontend's
  dev dependencies, the CI step that sets the change base named for the checks that read it,
  and both checks in the agent rulebook's list of what a test failure cannot explain.
- **The guide.** `terp guide testing` says what a finding means and how to answer it.
- **The framework's full run** (decision 10).
  Amended by [ADR 0274](0274-the-weekly-mutation-run-asks-what-main-gained-and-lists-what-no-test-notices.md),
  whose *What is built* says what is there now. What follows is what was built before.
  `tools/framework_mutation.py`, its record
  `tools/mutation-record.json` and `.github/workflows/mutation.yml`, held by
  `tests/architecture/test_framework_mutation.py`: every file of a package in exactly one
  shard, the copy's layout and its mutmut configuration, a shard run and the results it writes
  (with a stand-in for mutmut), a shard out of time stopped and still written, how a recorded
  exit code is counted, a count above the record red with the functions named, one below it
  green with the way to lower it, a package with no record and a shard with no verdict red, the
  record refusing to grow, other tools red and a new baseline only from them, the command line,
  and the workflow's schedule, matrix (every shard of every package), the shard's own time
  inside its step's, and record job.

## Not done

- **No result is kept between runs.** mutmut caches verdicts by function hash in its `mutants/`
  directory, which the scratch copy discards, so every run pays the tracing run again; Stryker's
  incremental mode is off for the same reason. Keeping
  it is safe only once the cache is keyed on everything a verdict depends on, the tests included.
- **The framework does not run the check per change.** Its weekly run (decision 10, amended by
  ADR 0274) lists what no test notices within a week; the per-change form waits until mutmut can keep its map of which
  test runs which function between runs, since today every run traces the whole suite first.
- **The record is empty until the first full run.** A maintainer records it from that run's
  results (`python tools/framework_mutation.py record --results <the run's artifacts>`).
  Amended by [ADR 0274](0274-the-weekly-mutation-run-asks-what-main-gained-and-lists-what-no-test-notices.md):
  there is no record any more, and no such command.
- **What mutmut does not mutate is not judged** (decision 5). That is mutmut's limit; it is said,
  never passed over, and not counted.
- **An argument on a line of its own is not asked about when only the call around it changes.** A
  change that calls another function with the same arguments wrote one line, and answers for that
  one, as decision 2 has it and as Stryker's ranges already do in the frontend.

## Alternatives

- **A mutation score per application.** A new survivor hides behind old kills, and a score
  invites the cheapest tests that move it.
- **Mutate every function a change touches and judge them whole.** An old survivor in a long
  function would fail the change that edited one line of it.
- **Let an app configure mutmut.** A second configuration is a second place to exclude code from
  the question, and the pragma, counted, is the one way to do that.
- **Allow the pragma with a reason in the comment alone.** A reason no budget counts is a quiet
  escape, and an agent can write one.
- **Run in `quick`.** That profile is the per-edit static checks; this one runs the suite at
  least twice.
- **Run `diff-mutation` on every framework pull request.** Each run would trace the framework's
  whole suite before its first mutant (about 25 minutes on four cores), on top of the gate;
  the weekly run catches the same growth within a week at no cost to a pull request.
- **Hold each function's survivors in the framework's record.** A rename moves a function's
  count to a name the record has never seen, so a refactor that changed nothing a test notices
  would be red.
- **Fail the weekly run when it finds fewer than the record.** A count measured by tests is not
  a defect when it improves; the run says how to lower the record instead.
- **A time budget for `full`.** See decision 9.
