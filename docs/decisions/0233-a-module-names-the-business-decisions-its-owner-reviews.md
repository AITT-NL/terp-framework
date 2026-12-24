# 0233 — A module names the business decisions its owner reviews

- **Status:** Accepted on 2026-12-05, built for the release after framework 0.50.0. Decision 9
  amended on 2026-12-06: declaration-first is the default. *What is built* names the tests that
  hold each part. *Not done* names what this decision leaves for later. Decision 6 is extended
  by [ADR 0269](0269-the-view-of-a-module-names-the-code-it-has-of-its-own.md): the view also
  names the functions of the app's own modules. The levels stay as they are here.
- **Date:** 2026-12-05.
- **Relates:** [ADR 0230](0230-a-declared-business-rule-holds-every-write-that-touches-it-and-its-owner-accepts-each-revision.md),
  whose declared rules a decision set names; [ADR 0231](0231-a-deployed-app-declares-the-business-rules-its-record-holds-or-it-does-not-start.md),
  the start comparison a set's record will join; [ADR 0009](0009-authoring-model-and-opinionation-boundary.md),
  under which custom Python stays an ordinary way to build business behaviour; and the
  [backend adoption proposal](../internal/drafts/backend-adoption-and-custom-code.md), whose
  three levels this builds. Supersedes nothing.

## Decision

1. **A module declares its decision set on its `ModuleSpec`.** `decisions=` takes one of three
   values, one per level of the adoption proposal:
   - `Decisions("quotes.margin", Custom(...))` is **declaration-first**: the module names each
     business decision its owner reviews, and every rule its tables declare is among them.
     `Decisions()` is a declaration-first module that makes no business decision yet, and says
     so rather than leaving it unsaid.
   - `Decisions.selective()` mixes declared rules and code, with no claim that the rules are the
     module's whole logic.
   - `Decisions.code_only()` declares no rule: the module's logic is reviewed in its code. A level
     turns no rule off, so a code-only module's tables declare none.

   A module with no set is what every module was before this decision: it is not asked about.
   The set belongs to the module, never to a table, because a module can make decisions and own
   no tables: a carrier quote computed for a caller and never stored.
2. **An entry is a declared rule's id or a `Custom` entry, and one id names one decision.** A
   string names a rule a table the module writes declares; the framework evaluates the
   expression the owner reads, so the view calls it *enforced*. `Custom(id, says=, operation=,
   implementation=)` describes a decision made in Python. `operation` is the
   `OperationDefinition` a route of the module declares, never its id as a string, so a rename
   moves both. `implementation` is a module-level function or a method of a module-level class,
   recorded as `module:qualname` with its file and line, so a reader finds the code the sentence
   describes. The framework does not read that code, so the view calls the entry *described*.
3. **The tables a module writes are the ones its services bind, else its generated routes.** The
   same reading decides which module's permission a status move names, so a rule and a decision
   about it have one owner.
4. **`create_app` refuses a set that disagrees with its module's rules, in every environment.**
   It names each of these, and the remedy:
   - an id no table declares a rule by;
   - a rule on a table another module writes;
   - a `Custom` entry whose id is a declared rule's;
   - a `Custom` entry whose operation no route of the module declares;
   - an id two modules name;
   - a code-only module whose tables declare a rule;
   - a declaration-first module that leaves out a rule its tables declare.

   Every environment, where ADR 0212 and ADR 0231 refuse only outside local: those compare the
   process with a record that can differ between environments, and this compares two
   declarations in the same source, which no environment makes agree.
5. **The project records the level its own modules take when they declare none.**
   `[tool.terp] decisions` in `pyproject.toml` holds one of the three level names. It reaches
   each of the app's own modules that declares no set: each `ModuleSpec` a
   `<package>/modules/<name>/module.py` under the project defines, by the spec's name, which its
   directory need not share. A module that inherits declaration-first and declares no set is a problem to
   fix: it names its decisions, `Decisions()` while it makes none, or chooses another level.
   Only the CLI reads the record. The runtime half of the control is decision 4, which holds
   every set a module declares; the inheritance is held at build time, because a running app
   reads no `pyproject.toml` and cannot tell its own modules from a capability's.
6. **`terp inspect decisions` shows each of the app's own modules and each module with a set.**
   For each: the level, where it comes from (the module, the project's record, or neither), each
   entry with how far it is trusted, and each rule its tables declare with whether the set names
   it. A selective module lists its rules under a line saying the view makes no claim that they
   are its whole logic. `--format json` gives the same as data. It exits 1 on any problem, a
   refused composition and an unreadable record included.
7. **The `decisions` check of `terp verify` holds the same, in `full` and `release`.** It runs
   the inspection in a fresh interpreter and is red on any problem. Where no module states a
   level and the project records none, it is a note. On its own it is
   `terp verify --profile full --only decisions`.
8. **`terp new module` records the level in the manifest it writes.** `--decisions <level>`
   chooses it; without it the project's record does; without either the module is
   declaration-first (decision 9). A declaration-first module starts with `Decisions()`, its
   empty inventory.
9. **Declaration-first is the default.** `terp new module` falls back to it in a project that
   records no level, so a new module starts with `Decisions()`, in a new project and an older
   one alike. A project keeps another level by recording it. The template records no level:
   copier gives a file no way to tell a new project from an update (`_copier_operation` reaches
   only exclusions and tasks, and a task would make every copy trust the template to run code),
   so a level the template wrote would reach every project that exists at its next `copier
   update`, and hold each of its modules that declares none to it, an inventory and an owner's
   review that upgrade did not ask for. A module written by hand that declares no level is
   therefore reported by the `decisions` check rather than held, in a new project too.
   Settled on 2026-12-06, when the platform's owner asked for the open decisions to be made for
   the long term rather than wait on the trial the adoption proposal set before the default.
   Three things decide it. What the proposal made the default wait for is built: a module
   records its set, inspection shows it, the record carries it and its owner accepts each
   decision made in code (ADR 0234), and confirmed examples verify one (ADR 0236). The default
   reaches only a new module, never one that exists, and it is one line to change back. And every
   module a new project writes at a level that claims nothing is one its owner later has to
   inventory by hand. The trial still runs (*Not done*): what it measures is what an owner finds
   in a declaration-first module's review, which is evidence about the review, and its result
   can still move the default back.

## Context

A declared rule says what one table holds. Nothing said which business decisions a module
makes, or whether its declared rules were all of them. An owner reading `rules-surface.json`
could not tell "this module's pricing is these four rules" from "these four rules and the rest
in a service method". The adoption proposal describes three levels a team chooses per module,
and the design's open question was where a module's set lives, given that a module can own
decisions and no tables.

The example app's quotes module now names its four rules. Leaving the margin out of its set
while the margin rule is declared refuses the start, which is the plan's check that a
declaration-first inventory covers every declared rule.

The check at start costs 0.34 ms on the example app (15 modules, four rules).

## What is built

- **The declaration and the check at start.** `terp.core.decisions`: `Decisions`, `Custom`,
  `DecisionLevel`, `decision_problems` and `decision_set_refusal`, called by `create_app`.
  `ModuleSpec.decisions` refuses anything but a `Decisions` value. Held by
  `tests/architecture/test_decision_sets.py`, one test per problem of decision 4, the
  refusals at construction and the recorded implementation.
- **The inspection and the check.** `terp.cli.decisions`: the view, its text and JSON forms,
  the project's record, and `verify_decisions`, which `terp verify` runs as the `decisions`
  check. Held by `tests/architecture/test_inspect_decisions.py` over the project in
  `tests/fixtures/decisions/`: the levels and where each comes from, a refused composition, an
  unreadable record, and a scaffolded module under each level, each composed and checked in a
  fresh interpreter.
- **The scaffold.** `terp new module --decisions`, held by
  `test_the_manifest_records_the_modules_decision_level` and
  `test_an_unreadable_project_level_refuses_before_writing` in
  `tests/architecture/test_cli_scaffold.py`.
- **The default.** The scaffold's fallback, held by
  `test_a_project_the_template_writes_starts_its_modules_declaration_first` in
  `tests/architecture/test_inspect_decisions.py`, which holds the template to recording no
  level, scaffolds a module in a project that records none and holds template acceptance to
  doing the same on a rendered project: its first module records `Decisions()` and
  `terp verify --profile full --only decisions` holds it.
- **The example.** `apps/example/app/modules/quotes/module.py` declares its set.
- **The guide.** `terp guide business-rules` says what each level claims, how to name a
  decision made in code, and what each refusal asks.

## Not done

- **The set in the record** is [ADR 0234](0234-a-modules-decision-set-is-in-the-reviewed-record-and-its-owner-accepts-each-decision-made-in-code.md):
  `rules-surface.json` carries each set, the start compares it, and the owner accepts each
  decision made in code and retires one that leaves review.
- **No custom entry is *verified for this revision*.** That needs examples a person confirmed,
  run through the named operation at the revision under review.
- **The trial of decision 9.** An owner who is not told which changes were planted reviews a
  declaration-first module: a moved threshold, a decision moved to code, a decision removed
  from review, and a rule approved by its own author. It needs a person, so the platform does
  not run it; the plan's Phase 2b and Phase 5 items say what it records.

## Alternatives

- **Declare the set on the table, beside `Rules(...)`.** A module that owns no tables could
  then make no decision, and a decision made in code belongs to no table.
- **A file of its own, read beside the code.** It would be a second statement of what the Python
  declares, free to drift from it, and it could not refer to the operation and the function it
  names.
- **Name the operation and the implementation by string.** A rename would leave the entry
  pointing at nothing until something read it. An object is resolved when the module is
  imported, and the record still names it as text.
- **Hold the project's level at start too.** The runtime would have to read `pyproject.toml`,
  which an image need not carry, and to know which modules are the app's own.
- **Hold sets only at build time.** The set and the rules are in the process that serves, so
  the comparison costs nothing there, and an app that never runs `terp verify` is held too.
- **Wait for the trial before the default** (this decision's first form). The trial measures
  the review, not whether a module should name its decisions, and while it waits every new
  project writes modules that claim nothing. The default is one line to change back.
- **Keep the scaffold's fallback selective where a project records no level.** The framework's
  default would then depend on how old a project is. An older project keeps selective by
  recording it, which the upgrade notes say.
- **Have the template record declaration-first** (this decision's second form). It would hold
  a module written by hand in a new project, but copier writes the same line into every project
  that exists at its next update, where it holds every module that declares no level. Writing
  it only on copy takes a copier task, which every copy would then have to trust to run code.
