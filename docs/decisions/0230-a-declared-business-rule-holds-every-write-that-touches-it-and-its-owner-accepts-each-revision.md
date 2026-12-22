# 0230 — A declared business rule holds every write that touches it, and its owner accepts each revision

- **Status:** Accepted on 2026-12-04, with framework 0.49.0, where it is built. *What is built*
  names the tests that hold each part. *Not done* names what the design asks for and this
  release does not yet do. Framework 0.50.0 builds two items of that list: the comparison at
  start ([ADR 0231](0231-a-deployed-app-declares-the-business-rules-its-record-holds-or-it-does-not-start.md))
  and the rule revisions in the audit record.
- **Date:** 2026-12-04.
- **Relates:** the write unit of
  [ADR 0038](0038-base-service-commit-ownership.md), which decision 4 tightens; the guarded write
  path of [ADR 0015](0015-runtime-write-guarded-session.md); the pinned record of who can reach
  what ([ADR 0139](0139-who-can-reach-what-is-pinned-not-merely-reportable.md),
  [ADR 0209](0209-a-new-app-pins-who-can-reach-what-and-the-check-names-each-widening.md)), which
  `rules-surface.json` follows; personal data
  ([ADR 0190](0190-a-field-declares-itself-personal.md)); the two verified dialects
  ([ADR 0069](0069-verified-database-dialects-and-schema-direction.md)); and
  [ADR 0203](0203-the-rules-belong-to-the-framework-and-only-the-contracts-are-neutral.md), under
  which the record formats live in terp-spec. The design notes are
  `docs/internal/drafts/declared-business-rules-design-and-plan.md`. Supersedes nothing.

## Decision

1. **A table declares its business rules, and nothing else holds them.** A table names them
   in `rules: ClassVar[Rules] = Rules(...)`. There are three kinds, and
   [ADR 0248](0248-a-field-lock-is-published-with-its-meaning-and-follows-its-transition-rule.md)
   adds a fourth, `LockedFields`:
   - `Invariant`, a condition on the row;
   - `Derived`, a decimal column computed from the row's own columns;
   - `Transitions`, the initial value of a text column and the moves it may make.

   Each rule has a stable id, an owner sentence (`says`) and an optional source. The mapper
   binds them when the table is mapped, and refuses at that point:
   - a rule on a column the table does not have;
   - a numeric column without declared precision;
   - two rules writing one column, or a cycle between them;
   - a formula whose scale its target cannot hold;
   - a second class on the table, whichever of the two comes first. A save is held to the
     rules of the class it saves, so a class without them would skip them.

   A `rules` attribute that holds rule declarations in any other shape (a bare `Invariant`, a
   list or tuple of rules, the `Rules` class itself) is refused too, because none of them would
   ever be checked. Any other attribute named `rules`, such as a column or a method, is the
   model's own.
2. **`_save` judges the proposed row, and a write that leaves a rule's columns alone is not
   judged by it.** Before the row and its audit record are staged:
   - each `Derived` output is computed in dependency order;
   - each `Invariant` is checked when the row is new or one of its inputs changed;
   - each `Transitions` column compares the last validated value with the new one.

   "Changed" is measured against the last value the writer accepted in the transaction. So a
   rule tightened later does not make every older row uneditable.

   The same holds for a calculated column. A save that changes none of a `Derived` rule's
   inputs keeps the stored output, which an earlier formula may have produced, and a value
   written to the output is put back. Recomputing history is a data migration that a team
   writes on purpose. `terp rules check-data` lists the rows that still hold an old result.
3. **A refusal says whose verdict it is.** A false invariant or a new row outside the initial
   state is a `ValidationFailedError`, and an undeclared move is a `ConflictError`. Either way
   the detail carries the rule's id, the column, and the owner sentence.

   A value its column cannot hold is not the rule's verdict, and carries no rule id. That
   covers a decimal outside the column's precision or scale, an output too wide for its
   target, and a value of the wrong type. Such a detail carries the envelope's own code,
   `validation_failed`, as `round_to_column`'s refusal does. Its `loc` names the field, and its
   message names the column's precision and scale and, for excess scale, `round_to_column`. A
   client, an example test or a measurement that reads a detail's code as a rule's refusal is
   then never told a rule refused what the column refused.
4. **A write refused inside a write unit refuses the unit.** A nested `_save` or `_remove`
   stages its row and its audit record before anything can refuse it: a rule, its own hook,
   or the audit sink. A hook that catches the refusal and carries on used to leave all of that
   in the session, and the outermost write committed it. Commit validation refused the
   unaccepted row only in local development and tests. A row refused after the writer had
   accepted it, for example by its own hook, was not refused even there.

   So the write unit, given its session, holds a nested refusal against the session's
   transaction. That transaction's commit raises the refusal again, in every environment and
   for every committer: the outermost `_save`, a lease reaper, a job. The outermost write then
   rolls back, and the client gets the response the refusal would have given uncaught.

   That holds for the service's writes, the ones that stage before they can be refused. The
   capability stores that open a unit of their own (the outbox, leases, webhooks, sync and
   refresh tokens) check a row before they stage it, or stage it inside a savepoint, and open
   the unit without a session.

   Rolling back a savepoint around the refused write discards the refusal with the work. That
   is the sanctioned way to try a write and carry on without it. Releasing the savepoint
   carries the refusal to the transaction around it.
5. **The declared rules have a reviewed record, and the owner accepts each revision.**
   - `terp inspect schema --format surface` renders the rules with a content hash per rule.
     The committed `rules-surface.json` is their reviewed record, and `rules-surface` is red in
     full and release while the code differs from it.
   - `rules-approvals.json` records, per rule id and content hash, the owner's acceptance or
     retirement, and the examples they confirmed.
   - `rules-approvals` names the decisions still waiting in full, and is red on them in release.
   - An app that declares rules has adopted them, record or not. First adoption starts with
     an empty previous set, so each declared rule waits for the owner's acceptance until it
     has one. Until now an app with live rules and no record was "not applicable", even in
     release: it could ship every rule without one decision.

## Context

An app that stores a quote, an order or a balance holds rules about it: a discount ceiling, a
margin computed from costs, the moves an order may make. Written by hand in each service, they
are invisible to anyone but a developer reading code. An owner cannot review them, a tool
cannot list them, and a second service method writing the same table can forget them.

Declared on the table, the framework enforces them where every write lands, and a reader reads
them as data. The owner is then asked about the rule itself, not about code.

Reviewing the first release surfaced four places where the runtime did less than this design
says, and one where the release gate did:

- A hook that caught a nested refusal committed the refused row in staging and production
  (decision 4).
- An unrelated edit recomputed every calculated column. That rewrote outputs an earlier formula
  had stored, and refused the edit when today's formula judged the result (decision 2).
- A precision refusal carried the rule's id, so it read as the rule refusing (decision 3).
- A `rules` attribute holding declarations outside `Rules(...)` bound nothing, and said nothing
  (decision 1).
- An app with no record of its rules released without any owner decision (decision 5).

## What is built

- **Binding and refusal at mapping.** `terp.core.rules`, held by
  `tests/architecture/test_declared_calculations.py`:
  `test_binding_refuses_ambiguous_writes_cycles_managed_fields_and_loss_of_scale`, and
  `test_rules_held_in_any_shape_but_rules_refuse_to_bind_and_a_rules_column_is_the_models`.
  One class for each table: `test_a_table_with_rules_is_mapped_by_one_class` in
  `tests/architecture/test_declared_invariants.py`.
- **Judging the proposed row.**
  - Invariants: `tests/architecture/test_declared_invariants.py`.
  - Calculations: `tests/architecture/test_declared_calculations.py`, including
    `test_an_edit_that_leaves_every_input_alone_keeps_a_historical_output`. The examples check
    replays an update the same way (`terp.cli.rule_formula_examples`), held by
    `tests/architecture/test_formula_rule_examples.py`.
  - Transitions and archive: `test_declared_transitions.py` and `test_declared_archive.py`.
  - Each runs on SQLite and on PostgreSQL.
- **Whose verdict a refusal is.** The code a precision, overflow or type refusal carries is held
  in:
  - `test_custom_write_checks_precision_before_driver_rounding`;
  - `test_custom_writes_recompute_spoofed_output_and_refuse_rounded_inputs_or_overflow`;
  - `test_service_rounds_before_commit_and_rolls_back_on_carry`;
  - `test_new_rows_and_either_changed_field_are_checked`.
- **A refused write refuses its unit.**
  - The code: `enter_write_unit(session)` in `terp.core._internal.session_guard`, and
    `CommitValidation.refuse_unit` and `_before_commit` in `terp.core._commit_validation`.
  - The tests in `tests/architecture/test_refused_write_unit.py` cover a refusal caught one
    write deep and two writes deep, a released savepoint and a rolled-back one. Each runs in
    the commit mode of staging and production, and in that of local development.
  - In `test_declared_invariants.py`, `test_a_rule_refusal_a_hook_catches_commits_nothing`.
- **The record and the decisions.** `terp.cli.rules_surface` and `terp.cli.rules_approvals`,
  held by `tests/architecture/test_rules_surface_review.py` and
  `tests/architecture/test_rule_approvals.py`. That includes
  `test_rules_declared_with_no_record_wait_for_the_owner_and_hold_a_release`.
- **The audit record names the rules that judged its write (0.50.0).** Each binding reports
  whether it judged the write: a new row, or a change to a column it reads, to its calculated
  output or to its status. `validate_row_rules` returns those rules' ids with the content hashes
  of the revisions that ran, and `_save` hands them to `emit_audit` as `AuditRecord.rules`. The
  record attests what ran; whether its owner accepted that revision is the release check's to
  hold. A refusal carries the revision of each rule whose verdict it is in its log context,
  which its `error.app` line writes and its response never does; a value its column cannot
  hold is no rule's verdict (decision 3), and names none. The durable sink stores them in
  `audit_event.rules`, a nullable column its own migration adds without recreating the
  append-only table. Held by `tests/architecture/test_rule_audit.py`, on SQLite and on
  PostgreSQL.

## Not done

- **The deployed rules are compared with their record at start since 0.50.0**
  ([ADR 0231](0231-a-deployed-app-declares-the-business-rules-its-record-holds-or-it-does-not-start.md)),
  as ADR 0212 compares the routes. Production does not yet refuse a revision its owner has not
  accepted; ADR 0231's *Not done* says what that waits on.
- **Commit validation still only logs outside local development and tests.** That is the
  second of the three steps in the design. Decision 4 does not wait for the third: a nested
  refusal is refused everywhere already.
- **`no_manual_derived_writes`, the build-time half against assigning a calculated column by
  hand, is not in the catalog.** A hand-written value is put back or recomputed at runtime
  (decision 2), so it is never stored. Whether the rule joins the catalog waits for evidence
  (ADR 0122).
- **A new app does not pin `rules-surface`.** Decision 5 holds an app that declares rules to
  its owner's decisions without the pin. With the pin, a missing record is refused too.

## Alternatives

- **Undo a caught nested write instead of refusing the unit.** The framework could expunge a
  pending row or expire a changed one. But by the time the refusal is caught, the write may
  have staged an audit record, flushed a nested write of its own, or queued an event, and
  undoing part of that is a partial commit. A savepoint already does it whole, where the
  caller asks for it.
- **Recompute a calculated column on every save.** That keeps the stored value in step with
  today's formula. But it rewrites history on the first unrelated edit, which the design gives
  to a deliberate data migration. It also refuses the edit when today's formula breaks an
  invariant the old value satisfied.
- **Give a precision refusal a code of its own.** A new slug would be a new contract for
  clients. `round_to_column` already answers a value its column cannot hold with
  `validation_failed`, and a field-level `loc` is what a form needs.
- **Refuse every non-`Rules` attribute named `rules`.** That would break a model with a column
  or a method of that name, for nothing: only a declaration that would go unchecked is a risk.
- **Pin `rules-surface` in the template.** That refuses a missing record in every new app, but
  leaves an app without the pin free to release unreviewed rules. Decision 5 holds every app
  that declares rules. The pin stays a choice an app makes, with the record it then requires.
