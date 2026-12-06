# 0236 — A decision made in code is verified by its owner's examples, run through its operation

- **Status:** Accepted on 2026-12-05, built for the release after framework 0.50.0. *What is
  built* names the tests that hold each part. *Not done* names what this decision leaves for
  later.
- **Date:** 2026-12-05.
- **Relates:** [ADR 0233](0233-a-module-names-the-business-decisions-its-owner-reviews.md),
  which calls a custom entry *described*; [ADR 0234](0234-a-modules-decision-set-is-in-the-reviewed-record-and-its-owner-accepts-each-decision-made-in-code.md),
  whose revision of a custom entry excludes its code; [ADR 0230](0230-a-declared-business-rule-holds-every-write-that-touches-it-and-its-owner-accepts-each-revision.md),
  the rule examples and confirmations this extends; [ADR 0232](0232-a-change-adds-no-mutant-its-tests-miss-on-the-lines-it-writes.md),
  which already holds the implementation's lines to their tests. The shape is terp-spec
  0.53.0's rules-examples contract. Supersedes nothing.

## Decision

1. **A decision example is a call of the decision's operation and the answer its owner
   expects.** It lives in `rules-examples.json` beside the rule examples, with `decisionId` in
   place of `ruleId`, and the two share one id space:
   - `request`: the call's `path` parameters, `query` and JSON `body`, each where it has one;
   - `given`: optional steps that set the call up, each an `operation` and its `request`. Each
     runs through the route that declares its operation and must be accepted. A path parameter
     can name a field of an earlier step's answer, `{"given": 0, "field": "id"}`;
   - `grants`: the permissions of the one caller who makes every call;
   - `expected`: `accepted`, with `values` the answer's JSON object must hold, or `refused`,
     with the error envelope's `code` as `reason`.

   It is hashed with `example_content_hash` and confirmed by an approval entry with the subject
   `example`, as a rule example is. Only its owner confirms it.
2. **Every call goes through the app's routes, never around them.**
   `terp.core.testing.run_decision_example(app, client, example, grant=...)` finds the custom
   entry in a module the app composes and calls the one route that declares its operation, at
   the path the app serves it. It refuses by name an operation that no route declares, that
   more than one declares, or whose route answers more than one method. It refuses a path the
   example fills wrongly. Each path value is percent-encoded, and one its route would not take
   as one value (a `/` outside a `:path` parameter, a `.` or `..` segment, an empty one) is
   refused by name: written raw, it would send the call to another route, whose refusal could
   pass for the decision's. `client` must call `app`. `grant` gives the client's caller one
   permission. An example that grants none needs none. The answer is held to `expected`, and
   an `AssertionError` names the call and what it answered. A refusal is an error status with
   the envelope whose `code` is `reason`.
3. **Verified is what a run at this revision shows.** `decision_examples()` gives the app's
   test its parameters, each marked `terp_decision_example` with its id and revision. The
   `decision-examples` check, in the full and release profiles, does three things:
   - it composes the app in a fresh interpreter for its custom entries;
   - it reads the examples and their confirmations;
   - it runs exactly the marked tests. With `--terp-decision-report`, terp's pytest plugin
     records how each example's test ended.

   A test that passes without `run_decision_example` having checked the answer is recorded as
   *unchecked*, never as passed. What counts is what ran: `run_decision_example` records the
   revision of the fields it ran, so a test that replaced the expectation, built the example
   by hand or edited it in place ran another revision than its marker names, and is
   unchecked too when it passes (and failed when it fails, never answered otherwise). It runs a copy of the example taken on entry, so nothing the test does
   while it runs (in `grant`, or in a route) changes what is checked. A test that fails is
   recorded as **answered otherwise** when the decision's call, in the test's own call
   phase, answered other than its owner expects for the revision its marker names; any other
   failure (a missing grant, a refused given step, an expectation that is neither accepted
   nor refused, a failure in teardown) is **failed**, the graver of the two. A path value
   reaches its operation's route only as a value the route's own pattern matches, so a
   `uuid` parameter given no UUID is refused by name rather than sent to no route. A custom entry is **verified** when it has a confirmed example
   and every confirmed example passed in this run. Otherwise it is **described**. The check is
   red when:
   - a confirmed example failed, ran unchecked, was skipped or did not run;
   - an example names no custom entry of the app;
   - an example's content changed since its `contentHash` was written;
   - the examples or the run cannot be read, or the app's decision sets disagree with what it
     declares.

   A proposed example runs and counts for nothing. One whose call answered otherwise is a
   note for its owner, who decides whether the example or the code is right; one whose test
   failed is a note that names it as code to write, which asks its owner nothing.
4. **The check's fields name the outcome as data**, as each rules check does, so a workbench
   never reads it from the prose. `decision_examples_state` is `not_applicable` (no decision
   made in code), `unreadable` (what the check reads cannot be trusted), `failing` (a confirmed
   example did not pass), `described` (an entry has no confirmed example) or `verified` (every
   entry is). `decision_states` lists each custom entry with its module, its state and its
   examples, each with its status (`confirmed` or `proposed`) and how its test ended
   (`failed`, `answered otherwise`, `unchecked`, `skipped` or `passed`, gravest first).
5. **Evidence its owner confirmed that a change replaced is named for the owner.** A change
   that edits or removes a failing confirmed example, then writes its new hash, leaves the
   check green: the new revision is proposed, and its decision reads described. So
   `rules-approvals` compares each decision example confirmed at a pin it compares with the
   tree, and names each one the tree does not hold confirmed in `decision_evidence_changes`
   (its commit, decision, example and both revisions): one whose revision changed or is gone,
   and one whose confirmation the ledger no longer records, which keeps its revision. It names
   these as it names a rule and its confirmed evidence that changed together. For a rule, the rule's own revision is the control, so
   only evidence that changes with it is named, a withdrawn confirmation included. A decision's revision excludes its code, so
   any change to its confirmed evidence is named. It is a note, as for a rule: what the
   owner reads, not a failure.

## Context

A custom entry (ADR 0233) says what code decides: the builder's sentence, the operation whose
route makes the decision, and the function that makes it. The framework does not read that
code. ADR 0234 puts the entry's revision in front of its owner, but the revision excludes the
code, so a change inside the function leaves the entry as it was. The owner accepts a sentence,
and nothing checked that the code does what it says.

A declared rule covers the same need in two halves: the framework enforces the expression, and
confirmed examples are the oracle that it means what the owner meant. A decision made in code
has only the second half, so its examples are all the evidence there can be. The plan sets the
bar: an entry reads *described, not verified* until confirmed examples pass at the revision
under review.

A decision often needs state before its call: a freight rate for a stored quote needs the
quote. The example sets it up through the app's own operations, not by writing rows, so the
row and the decision both pass every check a real call passes.

## What is built

- **The contract.** `packages/spec/` 0.53.0: the decision example in `rules-examples.schema.json`,
  its valid and invalid fixtures, and the readers' shared revision test. Every pin moves with it.
- **The test seam.** `terp.core._decision_examples`, exported from `terp.core.testing` as
  `DecisionExample`, `decision_examples` and `run_decision_example`, with the plugin's report
  option.
- **The check.** `terp.cli.decision_examples.verify_decision_examples` and the
  `decision-examples` entry of `terp.cli.verify_checks`. In `terp.cli.decisions`,
  `inspect_in_fresh_interpreter`, and `run_python`, through which the `decisions` check and this
  one start their child interpreters. The rule examples' reader now passes over decision
  examples and refuses an id used twice across both kinds. `evidence_changes` in
  `terp.cli.rule_evidence_changes` names a decision's confirmed evidence that changed.
- **The guide.** `terp guide business-rules`, *Verify a decision made in code*.
- **Held by:**
  - `tests/architecture/test_decision_examples.py`: the reading, each refusal of the call, the
    given steps and the answer fields they feed, the grants, and the run's record of each outcome;
  - `tests/architecture/test_decision_examples_check.py`: a project on disk whose check finds a
    decision verified and one described. A code change under an unchanged revision fails it,
    and so does a confirmed example no test checked. It also holds each reason the check is
    red, the order of the profiles and the guide;
  - `tests/architecture/test_rule_evidence_changes.py`: a decision example is not a rule's
    evidence, and a decision's confirmed example that changed or went is named, whatever its
    decision's revision did.

## Not done

- **No state in the record or in `terp inspect decisions`.** Verified is a property of a run,
  not of the record: code that changes under an unchanged revision is exactly what the run
  catches. Inspect shows the entry as described, as ADR 0233 does.
- **No example is generated.** A tool may propose inputs, never outcomes (plan §4.3, §7).
- **No mutation grading of decisions made in code.** Diff-scoped mutation (ADR 0232) already
  holds the implementation's lines to the tests that run them, these included.
- **The readers.** Studio shows each entry's state from the check's fields, and the runner
  carries terp-spec 0.53.0, before an app on this framework records a decision example.
- **The example app confirms nothing.** Its quotes module names no decision made in code, and
  only an owner confirms an example.

## Alternatives

- **Call the decision's function directly.** It would test the function its author named, not
  the call that makes the decision: the guard, the validation and the route in front of it
  would be outside the evidence.
- **Set the example up with rows by table.** A row written around the service has skipped the
  checks a real write passes, so the decision would be judged on state the app could not hold.
- **Record verified in `rules-surface.json`.** The record changes only when its content does,
  and a function's body is not its content.
- **Count any passing marked test.** A test that never called the operation would verify the
  decision. *Unchecked* keeps it out.
