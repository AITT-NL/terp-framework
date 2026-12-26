# 0274 — The weekly mutation run asks what main gained, and lists what no test notices

- **Status:** Proposed on 2026-12-24. Accepted when it is merged. *What is built* names the tests
  that hold each part. The section *The front end* was added on 2026-12-25.
- **Date:** 2026-12-24.
- **Amends:** [ADR 0232](0232-a-change-adds-no-mutant-its-tests-miss-on-the-lines-it-writes.md),
  decision 10. The framework still runs its mutation run every week. It no longer asks about every
  line, keeps no record of counts, and is no longer red for what it finds.
- **Relates:** [ADR 0258](0258-a-mutant-that-ran-out-of-time-is-not-a-caught-one-and-the-mutation-checks-ask-less.md),
  whose limits and whose reading of a verdict this run now shares with the check an app has.

## Context

The run went twice, on 12 and 19 December 2026. It took 192 and 301 minutes, was red both times, and
never said anything about a test.

- **No result was kept.** Each shard wrote its results into a hidden folder. The upload leaves hidden
  folders out, and was told not to mind a missing file. So the last job found no results at all.
- **Most shards judged nothing.** mutmut runs the suite once on code it has rewritten and not
  changed, and stops at the first test that fails there. Some tests do, and are right: they read the
  source of a function, or look at who called it. `terp.core` could not be imported at all, because
  pydantic calls one of its methods while the class is still being made.
- **The rest took too long.** mutmut makes about 100,000 mutants of the framework, and a machine with
  four processors asks about 0.7 of them a second.
- **Nobody could use the outcome.** In the shards that did finish, 17 to 22 percent of the mutants
  stayed unnoticed. One number for each package does not say which line got worse.
- **It would have counted as caught what was not.** Running out of time counted as caught. The
  process the mutants start from had not run a test, so the limits of ADR 0258 would have been the
  least there are, and a healthy test that needs longer would have ended as a catch.

## Decision

1. **The run asks about the lines of code main gained** since the last scheduled run that answered
   everything, **and about the places that are open.** Each scheduled run, red or green, keeps a file
   with those places and with the commit the next run asks from. That is its own commit when every
   package answered, and else the commit it asked from itself. So a week that failed is asked again
   by the next, however many fail in a row, and what it did find is not lost. A run that ended
   before it could write the file is passed over. Nothing is written into the repository. GitHub
   keeps the file for 90 days. Without one, as the first time, the run asks about seven days and
   knows no open place.
2. **One job for each package**: core, the capabilities, migrations, arch and the CLI. A job asks at
   most 2,000 mutants. When there are more, it draws them. The places left open and the new lines
   each get half, and what the other does not need. The outcome says how many were not asked.
   Mutants of new lines that were not drawn are not asked later, unless the week failed. An open
   place that was not drawn stays on the list. Each week draws others. The first run over a full
   week, on 25 December 2026, asked at most 3,000. It asked 0.6 a second of the CLI, 0.4 of core and
   0.2 of the capabilities, and core was stopped after 100 minutes with 2,192 answers. So a job now
   asks fewer and is stopped after 240 minutes.
3. **A test that fails on rewritten, unchanged code is set aside**, and the run goes on without it.
   It cannot tell a change from the rewriting. The outcome names it with its message. When more than
   1 in 100 tests are set aside, the package has no answer: the rest is then not the suite that
   judges a change.
4. **Caught means that a test failed, crashed or never ended**, by the processor time it used.
   Running out of time on the clock, and being ended from outside, are no verdict, as ADR 0258 says
   for apps. Such a place is listed apart and asked again. What a test may use rests on what it used
   on the untouched code: every process that ran tests hands its notes over.
5. **Red means that a package could not answer.** The reason is the first line of its outcome: the
   suite could not run, a mutant that was asked has no result, or too many tests were set aside.
6. **What no test notices is one GitHub issue, and no failure.** Each scheduled run brings it up to
   date, and closes it when nothing is left. A place stays in it until a test notices it or the line
   is gone. A package that could not answer keeps the places it had, and what it found before it
   stopped is in the summary of the run only: its lines are asked again. The issue gives the file
   and the line, and links to the run, which says what each change was.
7. **No pull request waits for any of this.**
8. **By hand** (`workflow_dispatch`) it asks one package or all, the same lines or every line. The
   outcome is then in the summary of the run only. It changes neither the issue nor the commit the
   next run asks from. On your own machine,
   `uv run python tools/framework_mutation.py run --package core --since origin/main` answers for a
   branch before it is merged.
9. **Two jobs need nothing but Python**: the one that finds the commit and the one that adds up. The
   second may write issues. It installs no package, so no package's code runs with that permission.

The run now has a PostgreSQL server. Without one, every test that needs a server was skipped, and
the code only those tests reach had no test.

## The front end

The front end of an app is asked about the lines a change writes (`frontend-diff-mutation`, ADR
0258). The three packages every one of those front ends is built on were asked nothing. They are now
three more rows of the same job: `contract`, `eslint-boundaries` and `react-core`. The decisions
above hold for them too, with these differences.

1. **Stryker asks them**, with the configuration, the plugin and the reading of a verdict of the
   check an app has. So the type check may answer, a text is not asked about, and
   `// Stryker disable next-line <mutator>: <reason>` is the one way to excuse a line.
2. **Stryker's copy of a package stands beside the package.** From there the modules of the
   repository's root and the packages next to it are found. The tool removes the copy, also when
   Stryker was stopped. The package in the checkout is not changed. One run at a time asks the front
   end of a checkout, and a second one is refused. Else the run that ends first could take the copy
   of the other away, and healthy tests of that one would fail and count as catches.
3. **Only these rows install Stryker**, at one exact version that stands in
   `tools/frontend_mutation.py`. It is not in `package.json`: every pull request would install 176
   more packages, and `npm audit` would judge a pull request by a tool that runs on Saturdays. The
   job that installs it may read the repository, has no secret and keeps no credentials.
4. **The limit is 1,500 lines**, and not a number of mutants: Stryker says which changes there are
   only by trying them. When there are more, pieces of at most 40 lines are drawn, half of them for
   the places left open. The outcome says how many lines were not asked.
5. **A test that reads the source of a file as text is set aside**, as in decision 3: Stryker
   rewrites the files it asks about. The first run, on the unchanged code, goes on past a failure to
   find every such test. A mutant is played up to the first failure. vitest finds a mutant's tests
   by the end of their name, so a healthy test whose name fits one that is set aside goes with it. A
   test file of which no test ran is no answer.
6. **A place has no function name.** The list gives the file and the line, and the head of the issue
   counts by file.
7. **Stopped before it is done, Stryker has no answer at all.** It writes its report at the end, and
   a row is stopped after 240 minutes. The limit leaves room for that. Beside other work, the 594
   new lines of one week in `eslint-boundaries` took 15 minutes on two processors, and the 425 of
   `react-core` took 9 on four.
8. **`--whole` means the same**: every line, without a limit.

**The same lines give the same answers.** At first they did not. Five test files of
`eslint-boundaries` wrote in a folder with a fixed name. Stryker runs several test processes in one
copy of the package, so one run removed what another was reading. A healthy test failed, and a
change that no test notices counted as caught. Each of these files now makes a folder of its own. A
test in `test_frontend_mutation_weekly.py` looks in every test file of the three packages for a
folder under `node_modules/.cache`, or in the system's temporary folder, that is not made with
`mkdtempSync`. It does not see a folder with a fixed name in another place. `terp guide testing`
gives an app the same advice.

`conformance` is left out. It gains few lines, and its suite is a set of browser tests that run
elsewhere.

## What is built

- `tools/framework_mutation.py` asks one package. `tests/architecture/test_framework_mutation.py`
  holds, on a scratch checkout: the lines a commit adds, edits, renames and removes, a place above,
  below and inside a change, the draw, mutmut's configuration and each exit code. It holds with the
  real mutmut: a test that is set aside while the others judge, a mutant that never ends and is
  caught, a slow and healthy test that catches nothing, a fault of the plugin that ends the run, and
  too many tests set aside.
- `tools/mutation_plugin.py` is the pytest plugin that sets a test aside and hands the notes over.
  It also compiles the rewritten code once, before the workers start. mutmut writes a function once
  more for each of its mutants, so the function that builds the command line, with 948 lines and
  1,304 mutants, became a file of 59 MB. Compiled in every process, that was more memory than there
  is. Only this run loads the plugin. Held by `tests/architecture/test_mutation_plugin.py`.
- `tools/mutation_report.py` finds the commit, adds the packages up and writes the issue. It finds
  the issue by its author and a mark in its text, so one that a person wrote is left alone. Held by
  `tests/architecture/test_mutation_report.py`, with `.github/workflows/mutation.yml`: its packages,
  its permissions, the folders it keeps and its time limits.
- `tools/frontend_mutation.py` asks a front-end package, and installs Stryker.
  `tools/stryker_set_aside.mjs` is the plugin that sets a test aside. Held by
  `tests/architecture/test_frontend_mutation_weekly.py`, with a stand-in for Stryker: which files
  and lines are asked, the configuration, each way a mutant ends, and each reason for no answer. The
  plugin runs there with Node. The real Stryker runs in the weekly run only.
- `tools/mutation-record.json` is gone, with the commands `check` and `record`.

## Limits

- **A line that no mutant can be made of is not asked about**, as in ADR 0232. One more line is left
  out here by its text: the one pydantic runs while the class is being made.
- **Every line of the CLI is more than one job on GitHub can ask.** A run by hand stops in time, is
  red, and shows what it found until then. On your own machine it has no limit.
- **Every line of `react-core` is more than one job on GitHub can ask, too.** It has 27,518 lines of
  code. At the 0.85 seconds a line measured for one week, that is more than six hours. A run that is
  stopped shows nothing, because Stryker has no answer then. Ask it on your own machine.
- **Code that a test starts as a program of its own is not followed.** mutmut learns which test runs
  a function inside pytest's own process only, and asks no other test about it. Stryker makes its
  change only in the process that runs the test. So a line can be listed although such a test
  notices the change: as one that no test runs, or, when another test reaches it inside pytest's
  process, as one that survived. The issue and the summary say so.
- **After 90 days without a scheduled run that wrote its file, the list begins again**, with what
  main gained in seven days.
- **A test that fails only sometimes** can be set aside when it fails on the untouched code, and can
  count as a catch when it fails on a mutant.

## Alternatives

- **Every line every week, in smaller shards.** At least 40 hours of machine time, and thousands of
  places nobody reads. For one package it stays possible by hand.
- **A record that only shrinks.** It cannot say which line, and a new weak line can hide behind an
  old one that was repaired.
- **Red when a line is unnoticed.** A red run on a Saturday belongs to nobody. An app's own check
  stays strict, because there the change and its writer are at hand.
- **Naming the tests to leave out by hand.** The next such test would end the run again.
- **Repairing those tests for mutmut.** They are right: what they hold is the source.
- **Asking the front end on every pull request.** Sixty lines of `react-core` took two to four
  minutes on four processors that other work used too. Whoever changes a package can ask for the
  branch by hand.
- **Keeping verdicts between runs.** ADR 0232, *Not done*, still holds.
