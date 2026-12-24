# 0241 — A declared condition compares two columns, and bounds integers and dates

- **Status:** Accepted on 2026-12-11, when the owner asked for it to be built. Built as
  described under *What is built*.
- **Date:** 2026-12-11.
- **Amended by:** [ADR 0271](0271-a-declared-condition-sets-two-dates-a-number-of-days-apart.md)
  (2026-12-24): a condition can set two dates a number of whole days apart.
- **Relates:** extends [ADR 0230](0230-a-declared-business-rule-holds-every-write-that-touches-it-and-its-owner-accepts-each-revision.md)
  (the rule kinds, when an invariant is judged, and whose verdict a refusal is) and the design
  notes it cites, `docs/internal/drafts/declared-business-rules-design-and-plan.md`, whose
  §3.1 already gives `ends_on >= starts_on` as an invariant. The record shape is the one
  `packages/spec/rules-declaration.schema.json` publishes
  ([ADR 0203](0203-the-rules-belong-to-the-framework-and-only-the-contracts-are-neutral.md),
  [ADR 0235](0235-the-contracts-are-published-from-this-repository.md)). The two verified
  dialects are those of [ADR 0069](0069-verified-database-dialects-and-schema-direction.md).
  Supersedes nothing.

---

## Context

The first slices of the rule language built one comparison: a column against a constant.
`<=` and `>=` bound a decimal column, and `.equals` and `.not_equals` test a text column.
The design always meant more. Its table of invariants lists `discount_pct <= 25` beside
`ends_on >= starts_on`. The published record already holds both: a comparison node takes any
expression on either side, `<` and `>` are in its operator list, and `integer`, `date` and
`datetime` literals are in its grammar. Only the framework's builder, binder, evaluator and
the tools that read a condition stop at a decimal or text column against a constant.

The rules people ask for first fall exactly in that gap:

- a booking ends after it starts;
- a room's capacity is at least 1;
- the quantity on hand never drops below zero;
- a payment is due on or after the day the invoice is issued.

A smaller coding model, asked to build a booking module, wrote
`Invariant(..., col("starts_at") < col("ends_at"))`, which failed with a bare Python
`TypeError`. A bound such as `col("capacity") >= 1` on an integer column failed at mapping,
with a message about decimal precision. The next release refuses each form where it is
written, and says to check the rule in the service instead. That is honest, but it sends the
most common rules, which are also the edge cases a careful author adds unprompted, out of the
declared set. A rule written in the service has no owner sentence and no confirmed examples.
It is not in the reviewed record, and no mutation run tests it. The framework cannot suggest
its edge cases either, which is what `terp verify` does for a declared bound.

## Decision

1. **A comparison compares a column with a constant, or with another column of the same
   type.** The operators are `<`, `<=`, `>` and `>=`. The types are decimal, integer, date
   and datetime:

       Invariant("booking.ends-after-start", col("ends_at") > col("starts_at"), says=...)
       Invariant("room.capacity-positive", col("capacity") >= 1, says=...)
       Invariant("invoice.due-after-issue", col("due_on") >= col("issued_on"), says=...)

   - Two decimal columns may differ in precision and scale. The comparison is exact.
   - The two sides of a column comparison must be of the same type. Decimal against integer,
     and date against datetime, are refused when the table is mapped, naming both types.
   - Text keeps `.equals` and `.not_equals` against a constant. Ordering text depends on
     collation, so `<` on text stays refused.
   - Python's `==` on a column is still a dataclass comparison, not a condition. The
     declaration-time refusal stays and names `.equals`.

2. **A bound on a constant extends to integer, date and datetime columns.** The constant must
   fit its column, or the table is refused when it is mapped:
   - an integer bound is a Python `int` within the column's range;
   - a date bound is a `date`;
   - a datetime bound is an aware `datetime`, recorded as a UTC instant.

   The record carries the literal the spec already defines: `{"op": "integer"}`,
   `{"op": "date"}` or `{"op": "datetime"}`. A decimal bound is unchanged.

3. **`<` and `>` are accepted wherever `<=` and `>=` are.** The record keeps the operator as
   written. The owner reads what was declared, and `<` and `<=` are different revisions
   with different hashes. Each type the language compares has a smallest step:
   - a decimal column, one unit of its scale;
   - an integer, 1;
   - a date, one day;
   - a datetime, one microsecond.

   So a tool that reasons about bounds reads `x < L` as `x <= L` less one step. It never
   needs a second kind of bound.

4. **A nullable column may be an operand only where the condition says what null means.**
   - The binder refuses a comparison on a nullable column unless the same condition tests
     that column with `.is_null()`. The refusal names the column and shows the form:

         col("ends_at").is_null() | (col("ends_at") > col("starts_at"))

   - Evaluation is three-valued. A comparison with a null operand is unknown. `&`, `|` and
     `~` follow Kleene's logic, and a row passes only when its condition is true. So a row
     whose condition comes out unknown is refused, never accepted by default.
   - No existing record changes meaning. Today a comparison binds only to a non-nullable
     column, so no bound rule can see a null operand. The rule's `semanticsVersion` stays 1,
     and the spec's prose gains the null rule.

5. **A two-column comparison is judged as every invariant is.** It runs on create, and on an
   update that changes either column (ADR 0230, decision 2). A refusal is a 400
   `validation_failed` carrying the rule's id, column and sentence, as for any other
   invariant. A value its column cannot hold is still no rule's verdict.

6. **Every tool that reads a condition reads the new forms, or says it cannot decide.**
   - *Examples.* `rule-examples` proposes the cases a bound needs today: the limit, accepted,
     and the first value past it, refused. It does the same on integer, date and datetime
     bounds. A column comparison gets three cases:
     - the two columns equal, accepted or refused by the operator;
     - one step apart on the refused side;
     - on update, each column moved alone across the other.

     A nullable operand adds its null case. These are the edge cases this ADR exists for,
     and `terp verify --profile quick` already lists what is missing.
   - *Bounds that exclude each other.* `bound_conflicts` compares floors and ceilings per
     column for every bounded type, after reading a strict bound by decision 3.
   - *Consistency.* A constant comparison partitions its column's values, as a decimal bound
     does today. A condition with a two-column comparison is reported as undecided, never as
     passing, as the design asks of a condition the check cannot decide.
   - *Mutation.* The mutants a bound has today apply to the new types: inclusive against
     exclusive, the bound moved by one step each way, and the direction reversed. A column
     comparison also gets its operands swapped. Each mutant must be killed by a confirmed
     example or an operation test, as now.
   - *Review.* The record diff explains a moved integer, date or datetime bound the way it
     explains a moved decimal one, by naming the values that now pass or fail. `terp rules
     check-data` lists the stored rows a new or tightened comparison refuses.
   - *Text.* `terp inspect schema` renders both sides of a comparison.

7. **The guidance follows the language.** The declaration-time refusal lists the new
   vocabulary. It still names the service for what stays outside, under *Not done*.
   `terp guide business-rules`, `col`'s docstring and `terp guide api` say the same.

## What is built

- **terp-core.** `ColumnRef`'s four comparison operators accept a column, a decimal, an
  integer, a date or a datetime, and `Comparison` reads the columns on both sides. The binder
  types each operand from its mapped column and refuses what decisions 1, 2 and 4 refuse,
  naming the constant or the `.is_null()` test it needs. An integer constant must fit the
  column's type, capped at the record's exact integers. A datetime constant must be aware and
  hold its UTC instant. The evaluator is Kleene's three-valued logic, and only a true
  condition passes. A naive datetime a service writes is read as UTC, as `UtcDateTime` stores
  it (ADR 0205). The record writes the second column, or the typed literal, with a datetime as
  its UTC instant.
- **terp-cli.** A new module, `rule_steps`, holds each type's step and reads a bound as the
  last value it accepts. Every tool that reads a condition uses it:
  - *Examples.* A bound that is not an inclusive decimal one is reported in `boundaries`
    from the condition's leaves. A two-column comparison is reported in a new
    `column_comparisons` list: equal, one step apart on the side that changes the outcome,
    and each column moved alone on update. Two decimals step by the finer scale.
  - *Bounds and review.* `bound_conflicts` and the moved-bound note compare last accepted
    values. A note says when a changed bound accepts the same values, such as `< 10` and
    `<= 9` on an integer.
  - *Consistency.* A typed constant partitions its column. A column in a two-column comparison
    also takes its type's origin and a step either side. A group with a two-column comparison
    is undecided, and keeps only the `variable` verdicts a row on that grid proves. The
    historical-edit case reads that verdict.
  - *Mutants.* A bound gets inclusive against exclusive, the limit a step either way and the
    direction reversed. A decimal bound's limit still moves by 1, as before. The reversed
    mutant is new for decimal bounds too. A column comparison gets inclusive against
    exclusive and its operands swapped; reversing it would be the same edit. The normal form
    reads a strict bound and a negation as their inclusive twins. A witness search with a
    column comparison that finds no row reports `unresolved`, not `equivalent`.
  - *Text.* `terp inspect schema` and the review render `<`, `>` and each typed literal.
  - `terp rules check-data` needed no change: it judges a stored row through the core binding.
- **Guidance.** The refusal, `col`'s docstring (which `terp guide api` prints) and
  `terp guide business-rules` state the new vocabulary, the nullable form and the examples
  each form asks for.
- **Evidence.**
  - `tests/architecture/test_declared_comparisons.py` covers each type through HTTP and a
    service write, with check-data and the record against the contract. Its write tests
    passed on SQLite and on PostgreSQL 17.
  - `tests/architecture/test_column_comparison_rule_tools.py` covers each tool. In it, the
    two examples a column comparison asks for, equal and one step apart, kill both mutants
    of `ends_at > starts_at`.

## Not done

- **The spec patch.** The schema needed no change, so the fixture with a two-column
  comparison and the prose for decision 4's null rule wait for the next spec release. Until
  then the null rule is stated here and in `terp guide business-rules`.
- **The smaller model's rerun.** Whether the booking task now lands its rule in the declared
  set, with its examples listed, is measured after this ships.
- **Arithmetic on dates.** "Due within 30 days of issue" is `due_on <= issued_on + 30 days`.
  It needs an interval literal and date arithmetic, which the spec's grammar does not have.
  That is a spec change, and the most likely next request. Until then it stays in the
  service. *Built since for two date columns, in the grammar as it is, by [ADR 0271](0271-a-declared-condition-sets-two-dates-a-number-of-days-apart.md).*
- **Rules relative to now.** "A booking starts in the future" depends on when the write
  happens, not on the row. The design keeps rules over time in code (§3.1), and this keeps
  them there.
- **Mixed types and text ordering.** Integer against decimal, date against datetime, and `<`
  on text, by decision 1.
- **A column compared with another column's text.** `.equals(col(...))` between two text
  columns is rare enough to wait for a case.
- **Deciding consistency across column comparisons.** Whether `a <= b` and `b < a` can both
  hold is decidable, but this reports it as undecided first and waits for evidence that the
  check is worth its cost.

## Alternatives

- **Leave these rules in the service.** That is today's state, with a clear refusal since
  the declaration started naming the service. It keeps the language small. But the rules it
  leaves out are the ones most worth an owner's review and the framework's edge cases, and
  they are the ones an agent writes first.
- **Allow `<` and `>` only between two columns.** For a constant, `<=` and `>=` already
  say everything, because each bounded type is discrete at its column. But two vocabularies
  are one more thing for an author to learn. Decision 3 costs one normalization in each tool
  that reads a bound.
- **Refuse nullable operands outright, as bounds do today.** That is simpler. But an open
  end (a booking without an end yet, a contract without a termination date) is common.
  Refusing it sends the rule back to the service. Decision 4 admits it and makes the author
  say what null means.
- **Treat unknown as passing, as an SQL CHECK constraint does.** That accepts a row the
  condition never judged, and it would make the rule's verdict depend on where it runs.
  Refusing unknown fails closed, and the guarded form says what null means.
- **Enforce these rules with database CHECK constraints.** The dialects differ in what a
  CHECK may say. A CHECK carries no owner sentence and no examples, and nothing judges the
  proposed row before it is staged, which is where a refusal names its rule today.
