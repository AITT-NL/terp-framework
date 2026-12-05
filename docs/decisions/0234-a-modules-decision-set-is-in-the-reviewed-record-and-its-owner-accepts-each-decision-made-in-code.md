# 0234 — A module's decision set is in the reviewed record, and its owner accepts each decision made in code

- **Status:** Accepted on 2026-12-05, built for the release after framework 0.50.0. *What is
  built* names the tests that hold each part. *Not done* names what this decision leaves for
  later.
- **Date:** 2026-12-05.
- **Relates:** [ADR 0233](0233-a-module-names-the-business-decisions-its-owner-reviews.md),
  whose decision sets this records; [ADR 0230](0230-a-declared-business-rule-holds-every-write-that-touches-it-and-its-owner-accepts-each-revision.md),
  the record and the approvals it extends; [ADR 0231](0231-a-deployed-app-declares-the-business-rules-its-record-holds-or-it-does-not-start.md),
  the start comparison it extends; the [backend adoption proposal](../internal/drafts/backend-adoption-and-custom-code.md),
  whose change review it builds. The shape is terp-spec 0.52.0's rules declaration and approvals
  contracts. Supersedes nothing.

## Decision

1. **`rules-surface.json` holds each module's decision set.** `modules` names each module that
   declares a set, with its level, in name order. `decisions` lists each decision a
   declaration-first module names, in id order:
   - a rule entry, `{id, module, kind: "rule"}`, whose revision is the rule's own;
   - a custom entry, `{id, module, kind: "custom", says, operation, implementation,
     contentHash}`, with a revision of its own.

   Each key is absent where it would be empty, so an app with no set writes the record it
   wrote before.
2. **A custom entry's revision is its sentence, module, operation and implementation.** It is the
   contract's hash with the subject `decision`. Neither the file and line its code sits on nor
   the code itself is part of it. ADR 0233 calls the entry *described*: the framework does not
   read that code, so a change inside it leaves the revision as it was.
3. **Writing the record composes the app.** `terp inspect schema --format surface` composes
   `app.main:build`, or the factory `--app` names. It records the sets of the modules the app
   composes, which are the ones `create_app` compares at start. A project without the factory
   file has no app to compose and records no set. An app that does not compose is a record that
   cannot be written, never one written without its sets.
4. **The `rules-surface` check compares the sets like rules, and names each change for the
   module's owner:**
   - a module's level;
   - a decision added, or no longer tracked;
   - a decision moved to custom code under the same id, or back to a declared rule;
   - a custom entry's new sentence, operation, implementation or module.

   `--format json` and the verify fields carry `module_changes` and `decision_changes` beside
   `rule_changes`. A record whose sets disagree with themselves is refused, not compared:
   - a decision of a module the record does not hold as declaration-first;
   - a rule entry with no rule;
   - a custom entry under a rule's id;
   - a custom entry whose hash disagrees with its record.
5. **The app compares its sets with the record when it starts**, as ADR 0231 compares its rules.
   `create_app` passes the modules it composed. Outside `ENVIRONMENT=local`, any difference is a
   `BootError` that names the gravest first, rules and sets together. In local development it is
   a warning. A set is built in Python as a rule is, so it can differ where the app runs as a
   rule can.
6. **The owner accepts each revision of a decision made in code, and retires one that leaves
   review.** `rules-approvals` asks for an entry with subject `decision` and outcome `accepted`
   for each custom revision in the record. It asks for `retired` for the last revision of a
   custom decision that a compared pin holds and the record no longer does. The pins are the
   ones the check already compares rules with: the base of the change, the working base, and
   at release the previous release. A decision leaves review when:
   - it is removed from its set, the module's last one included;
   - it moves to a declared rule;
   - its module leaves declaration-first.

   A decision moved from a declared rule to code under the same id needs two entries: the
   rule's revision retired, which the rule approvals already ask, and the decision's accepted.
   A ledger that holds only decision entries opts the app in, as one rule entry does.
7. **No entry approves a level.** A rule entry has no revision of its own, and a level is not a
   revision. A level move changes the record, so the `rules-surface` check is red until the
   record is written again, in a change a reviewer sees. The approvals check also names each
   module whose level moved since a pin it compares, beside the entries it asks for.

## Context

ADR 0233 let a module name the decisions its owner reviews, and left the set out of the record:
the rules declaration contract admitted no property it did not name. terp-spec 0.52.0 adds
`modules`, `decisions` and the approval subject `decision`.

The adoption proposal asks the review to show changes to the named set as well as to the rules.
Moving the margin to Python under its id should read "now calculated in custom code". Removing it
should read "no longer tracked". Returning a module to code only should show which decisions
leave review together. It also asks that retiring a tracked decision record its id and its last
hash with the outcome `retired`, including the module's last entry.

The example app's quotes module names its four rules. Its record now holds that set, four rule
entries. They need no new approval, because a rule entry's revision is the rule's.

## What is built

- **The record.** `Custom.surface_record` and `decision_surface` in `terp.core.decisions`, and
  `decision_content_hash` in `terp.core.rules`. `composed_decisions` in `terp.cli.decisions`, and
  the `--app` option of `terp inspect schema`.
- **The review and the check.** `terp.cli.rules_surface`: `_decisions_of`, `_decision_changes`,
  and the review text and fields.
- **The start.** `startup_rules_refusal(local=, specs=)` and `decision_differences` in
  `terp.core.rules_surface`, called by `create_app` with the modules it composed.
- **The approvals.** `terp.cli.rules_approvals`: `decision_reviews` and the level notes.
- **Held by** `tests/architecture/test_decision_record.py`:
  - the record and its revision;
  - each start difference, gravest first, and an unreadable set;
  - the wiring through `create_app`;
  - each self-contradiction the reader refuses, and each change the owner reads;
  - the app composed in process, and one that does not compose;
  - a project whose record the CLI writes and whose deployed start refuses a changed sentence;
  - in Git history, a custom decision accepted, one retired when it leaves its set, a level
    move named, a rule moved to code under its id, and a module's last decision retired.
- **The example.** `apps/example/rules-surface.json` holds the quotes module's set. The prod
  smoke starts the example's image on it.

## Not done

- **No custom entry is *verified for this revision*.** That needs confirmed examples run through
  the named operation (the plan's Phase 5, ADR 0233).
- **No approval subject for a level.** The owner reviews a move in the record. If the trial finds
  owners miss one, a contract release adds a subject for it.
- **The readers' contracts.** Studio and the runner read the record against the contracts they
  carry. Each moves to terp-spec 0.52.0 before an app on this framework records a set.
- **The declaration-first default** (ADR 0233 decision 9), after the trial.

## Alternatives

- **A record of its own for the sets.** It would need a second start comparison and a second
  review, and the change that moves a margin from a rule to code would span two files.
- **Read the sets from the module manifests without composing the app.** The record would hold
  what the files declare, not the modules the app composes, which is what the start compares.
- **An approval entry for each tracked rule.** A rule entry's revision is the rule's, which its
  owner already accepts.
- **Retire a custom revision when it changes.** A rule retires only when it leaves, and its new
  revision is accepted. Decisions read the same way, so one ledger reads alike for both.
