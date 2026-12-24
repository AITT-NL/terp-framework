# 0271 — A declared condition sets two dates a number of days apart

- **Status:** Proposed on 2026-12-24. Accepted when it is merged. Held by
  `tests/architecture/test_date_distances.py`.
- **Date:** 2026-12-24.
- **Amends:** [ADR 0241](0241-a-declared-condition-compares-two-columns-and-bounds-integers-and-dates.md),
  *Not done*, "Arithmetic on dates". That record left it out because the published grammar has no
  interval literal. The grammar does have a sum and a whole number, and those are enough for a
  distance in days. Every other decision of ADR 0241 stays, rules relative to now included.
- **Relates:** [ADR 0230](0230-a-declared-business-rule-holds-every-write-that-touches-it-and-its-owner-accepts-each-revision.md)
  (when an invariant is judged, and the record its owner accepts),
  [ADR 0235](0235-the-contracts-are-published-from-this-repository.md) (the contracts, which this
  does not change).

## Context

"A booking is at least two days long" could not be declared. A condition compares two dates, but
could not say how far apart they are. The refusal sent the author to the service. A check there has
no sentence the owner accepts, no examples and no place in the reviewed record, and it has to be
repeated in `create` and in `update`.

## Decision

1. **A date column can stand a number of whole days from another date column.**

       Invariant("stays.two-days", col("ends_on") >= col("starts_on") + timedelta(days=2), says=...)

   Every ordering works, and so do a minus, `timedelta(days=2) + col("starts_on")` and the moved
   column on the left. The result is a comparison like any other: it joins with `&`, `|` and `~`,
   and a nullable column still needs its `.is_null()` test.

2. **The moved column always stands right in the record**, so writing it on the left or on the
   right gives one record and one hash. Moving the other column the other way
   (`starts_on <= ends_on - 2 days`) means the same and is another record, as `a < b` and `b > a`
   already are. A distance of no days is the plain comparison. The record uses the published
   grammar as it is: `{"op": "+", "left": <column>, "right": {"op": "integer", "value": 2}}`, with
   `-` for a date that many days earlier. A rule without a distance keeps its record and its hash,
   and `semanticsVersion` stays 1.

3. **`timedelta`, not a bare number.** `+ 2` does not say what it counts. It is refused where it is
   written, with the form to write instead. So are 36 hours, a difference
   (`(a - b) >= timedelta(days=2)`), a constant on the other side, two moved sides, and more days
   than the calendar has. A date-time, integer or decimal column is refused when the table is
   mapped, by name. A `Derived` formula takes no moved date.

4. **A row is judged by day numbers.** The moved date itself is never made, because a date near the
   end of the calendar has no date two days later. Such a row gets a verdict like any other.

5. **The tools work at the distance.**
   - *Examples.* `terp verify` asks for the same cases as for two compared columns: at the
     distance, a day to the side where the verdict changes, and each column moved alone across it.
     It says them in days: "ends_on 1 day after starts_on".
   - *Mutants.* Inclusive against exclusive, one day more, one day less, and the sides swapped. A
     strict comparison of dates means the inclusive one a day further, so two mutants with one
     meaning count once. The examples at the distance and a day beside it tell the others apart
     from the rule.
   - *Consistency.* The check also tries dates that are apart by each distance in the rules it
     weighs together. As for any comparison of two columns, it proves that a row exists and never
     that none does.
   - *Text.* `terp inspect schema` and the review print `ends_on >= starts_on + 2 days`.

## How it is built

`Comparison` gets a field `days`, which is 0 for every other comparison. `col(...) + timedelta(...)`
gives a small value that can only be one side of a comparison, and is gone once the comparison is
made. So each tool that looks for a comparison of two columns still finds one, and only the places
that measure, write or read the distance changed.

## Not done

- **Rules about today.** "Not in the past" depends on when somebody saves, not on the row. A row
  that was right would become wrong by waiting, and an example would have no fixed outcome. The
  refusal sends such a rule to the service, as ADR 0241 decided.
- **Hours, months and business days.** A day between two instants depends on the zone: a day on
  which the clock changes has 23 or 25 hours. A month has no fixed length.
- **A distance to a constant.** `col("ends_on") >= date(2026, 1, 3)` says it already.
- **The contracts' prose.** Their next release can add that a date plus a whole number is the date
  that many days later. The schema needs no change.

## Alternatives

- **A node of its own for a moved column.** Every tool that reads a condition would need a branch
  for it, and a forgotten branch would be a rule that nothing judges.
- **`(col("ends_on") - col("starts_on")) >= timedelta(days=2)` as a second spelling.** A
  subtraction is a formula over numbers here, and one rule would have two ways to be written.
- **A CHECK constraint in the database.** ADR 0241 rejected it for every rule, for reasons that
  still hold.
