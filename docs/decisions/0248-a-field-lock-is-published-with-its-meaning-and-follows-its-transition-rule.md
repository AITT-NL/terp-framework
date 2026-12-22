# 0248 — A field lock is published with its meaning, and follows its transition rule

- **Status:** Proposed on 2026-12-22. Accepted when it is merged. *What is built* names the
  tests that hold each part.
- **Date:** 2026-12-22.
- **Relates:** amends decision 1 of
  [ADR 0230](0230-a-declared-business-rule-holds-every-write-that-touches-it-and-its-owner-accepts-each-revision.md),
  which names three kinds of rule: there are four. The record is compared at start
  ([ADR 0231](0231-a-deployed-app-declares-the-business-rules-its-record-holds-or-it-does-not-start.md))
  and its contracts are published from this repository
  ([ADR 0235](0235-the-contracts-are-published-from-this-repository.md)).

## Context

The rule most owners ask for after "who may approve this" is "and then nobody changes it". An
`Invariant` cannot say it, because it reads one version of a row and the rule is about two. A
permission cannot say it either, because the rule holds for everybody. `LockedFields` says in
which states of a status column some fields can change, and the framework holds every write to
it.

A rule only counts as declared once its owner can read it and accept it. So the record needs a
form for a lock, and every tool that reads the record must know what the form means. Three
questions had no obvious answer: how a reader knows that the enforcement still means what the
record says, whether a lock changes when the status flow around it does, and whether a lock may
hold in the state a row starts in.

## Decision

1. **A lock is rule kind `locked_fields`, at semantics version 1.** Its body names the state
   column, the editable states and the fields. The contracts go to 0.56.0, which defines what a
   lock accepts, which locks a reader refuses, and how two records compare
   (`packages/spec/docs/business-rules.md`, *A lock on fields*).
2. **Published cases hold the meaning, not a digest of the code.** The contracts carry
   decision cases: a stored row, the saves of one transaction and the outcome. The framework
   replays all of them through a real service, on both databases. Changing the outcome of a
   case is semantics version 2.
3. **A lock depends on its transition rule's revision.** A move back from `ordered` to `draft`
   opens every ordered row for a change, and the lock reads the same as before. With the
   dependency the owner is asked again, and the review says in which state a field became
   easier or harder to change. When nothing changed for the fields, it says that.
4. **The initial state may be locked.** Creating a row then sets the fields for good, or until
   a move leads to an editable state. Every text that explains such a lock says so. A lock that
   leaves no state locked is refused when the app starts.
5. **A reader supports pairs of a kind and a semantics version.** One that enforces, approves
   or compares refuses the whole record when it meets a pair it does not know. An inspector may
   show the rest, if it names the unknown rule in the same place.
6. **A tool that cannot judge a lock names the lock it left out.** `terp rules mutate` does not
   measure one, `terp rules check-data` cannot prove one from a stored row, and the bounds
   check does not combine one with a row condition. None of them reports it as clean.

## Consequences

- An older reader refuses a record with a lock. A release of the framework that can write the
  kind therefore waits for the Terp Studio release that reads it (`docs/RELEASING.md`).
- Rewording the sentence of a transition rule also gives its locks a new revision, and the
  owner accepts them again. Asking once too often is the safer mistake.
- An app that declares no lock is unchanged, record included.
- Raw SQL is outside the guarantee: a migration, a script or a database client can change a
  locked field. A service cannot, because the request session refuses raw SQL with or without a
  lock (ADR 0204).

## What is built

- **The contract.** `packages/spec/locked-fields.fixtures.json` and the reference reader in
  `packages/spec/tests/test_locked_fields.py`, written from the page and not from the
  framework. Contracts 0.57.0 corrects the page, adds cases and ships the page in both
  packages.
- **The meaning.** `tests/architecture/test_locked_contract.py` replays every decision case.
  `tests/architecture/test_locked_refusals.py` holds which refusal answers and what an ignored
  one does, and `tests/architecture/test_locked_fields_concurrency_postgres.py` has two
  transactions save one row at the same time.
- **The record and its dependency.** `tests/architecture/test_locked_fields.py`.
- **The readers.** `terp.cli.rule_locks` refuses and compares
  (`tests/architecture/test_rule_locks.py`), and `terp.cli.rule_text` explains
  (`tests/architecture/test_lock_review.py`).
- **Nothing else about the table.** A lock reads the stored values of an archived row too, so
  such a row can be saved as it could without a lock
  (`tests/architecture/test_locked_transaction.py`). `no_internal_imports` keeps that read out
  of an app's reach.
- **The guide.** `terp guide field-locks`, whose model and request test run as printed in
  `tests/architecture/test_guide_snippets.py`.

## Not done

- **An answer to "may this user change this field now".** A form learns it from the refusal.
- **Locks on references and timestamps.**
- **One operation that reopens, changes and approves a row.** It is three transactions.
- **A proof that a lock and a row condition can hold together.**

## Alternatives

- **A digest of the evaluator in the record.** Any edit of that code, also one that changes no
  outcome, would give every lock a new revision. Deployed apps would refuse to start and owners
  would be asked to accept a rule that did not change.
- **No dependency, because a lock is judged without reading the graph.** A new move could then
  open locked rows while the lock's acceptance stands.
- **Refuse a lock on the initial state.** "Set when it is received, and changed only during a
  correction" is a real rule.
