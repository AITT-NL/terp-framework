"""The installed authoring recipe for declared business rules."""

TOPIC = """\
Declared business rules

Start in the app root. Run `uv run terp inspect schema --format surface` to see
the existing rule IDs, sentences, columns, formulas, moves and revision hashes.
Prefer a declaration for a decision about one stored row. Custom service methods
remain available for cross-row queries, external calls and other orchestration.
Save their changes through BaseService so the table's declarations still run.

The path, in order. Each step's check names what the next one needs:

1. Declare the rule on its table (Author a rule, below) and name its id in the
   module's Decisions(...).
2. Generate the migration for any new column (`terp guide migrations`).
3. Run `uv run pytest tests/<module> -q`. A declaration the runtime refuses fails
   here with its fix. Add a request test per move or limit, accepted and refused
   (Exercise the decision, below).
4. Run `uv run terp verify --profile quick`. Its notes list the examples each rule
   still needs, by move or limit, with the expected outcome. Prepare them in
   rules-examples.json (Keep the cases, below).
The pin (rules-surface.json) and the confirmations (rules-approvals.json) are the
owner's to record. Run verify to learn what it wants rather than reading how it works.

Author a rule

From a fresh app, run `uv run terp new module quotes`. The two files below bind
four rules on one table. When extending an existing model, retain its table
name, fields, tenant or ownership traits, row access (`terp guide ownership`),
and existing rules.

control_plane/quote_permissions.py

```python
from terp.core import EDITOR, Permission

APPROVE = Permission("quotes.approve", min_role=EDITOR, label="Approve a quote")
```

app/modules/quotes/models.py

```python
from decimal import Decimal
from typing import ClassVar

from sqlmodel import Field
from terp.core import (
    BaseTable, Derived, Invariant, RowAccess, Rules, SoftDeleteMixin, Transitions, col,
)

from control_plane.quote_permissions import APPROVE


def net_margin(revenue, material, labour):
    return revenue - material - labour


class Quote(BaseTable, SoftDeleteMixin, table=True):
    row_access: ClassVar[RowAccess] = RowAccess.shared(
        reason="quotes are the sales team's common work: everyone the policy admits reads "
        "and changes them")

    name: str = Field(max_length=200, index=True)
    status: str = Field(default="draft", max_length=16)
    discount_pct: Decimal = Field(default=Decimal(0), max_digits=5, decimal_places=2)
    revenue: Decimal = Field(default=Decimal(0), max_digits=12, decimal_places=2)
    material_cost: Decimal = Field(default=Decimal(0), max_digits=12, decimal_places=2)
    labour_cost: Decimal = Field(default=Decimal(0), max_digits=12, decimal_places=2)
    margin: Decimal = Field(default=Decimal(0), max_digits=12, decimal_places=2)

    rules: ClassVar[Rules] = Rules(
        Invariant("quotes.discount-ceiling", col("discount_pct") <= 25,
                  says="A discount above 25% is refused."),
        Invariant("quotes.draft-archive", col("deleted_at").is_null() | col("status").equals("draft"),
                  says="Only a draft quote can be archived."),
        Transitions("quotes.status-flow", "status", initial="draft",
                    moves={("draft", "approved"): APPROVE},
                    says="Approving a draft quote requires the approval grant."),
        Derived("quotes.margin", "margin",
                net_margin(col("revenue"), col("material_cost"), col("labour_cost")),
                says="Margin is revenue less material and labour costs."),
    )
```

The helper builds an expression from symbolic columns when the model is loaded.
Give each rule a stable ID and an owner-readable sentence. Declare precision
and scale on decimal fields. If the result needs rounding, use an explicit
mode such as .rounded(mode="half_even") on the expression.

What a condition can say: <, <=, > and >= bound a decimal, integer, date or
datetime column, as in col("discount_pct") <= 25, col("capacity") >= 1 and
col("opens_on") >= date(2026, 1, 1). A datetime bound carries its zone, such as
datetime(2026, 1, 1, tzinfo=UTC). The same operators compare two columns of one
type: col("ends_at") > col("starts_at"). col("status").equals("draft") and
.not_equals("void") test a text column, and col("closed_at").is_null() tests a
nullable one. Join them with &, | and ~.

A comparison on a nullable column says what an empty value means, in the same
condition: col("ends_at").is_null() | (col("ends_at") > col("starts_at")). A row
the condition cannot decide, because a compared value is empty, is refused.

There is no == on a column (use .equals), no ordering of text, no arithmetic on
dates and no rule relative to now. So "due within 30 days of issue" or "starts in
the future" is checked in the service: override create or update, raise
ValidationFailedError, then return the super() call. The declaration refuses the
other forms and names this.

Check that declared limits can hold together

    uv run terp verify --only rule-bounds --format json

Quick, full and release compare standalone floors and ceilings on each decimal,
integer, date and datetime column of the same table. A strict bound counts as the
inclusive one a step inside it: < 10 on an integer column is <= 9. A discount floor of 25.01 and ceiling of 25.00 leave
no permitted value. The check fails and names both rules and limits. A floor
and ceiling of 25.00 share that one value. With several bounds on a column,
bound_conflicts reports the highest floor and lowest ceiling. A tie uses the
first rule ID in alphabetical order.

The check reads live declarations and works before examples or a pin exist.
For connected row conditions, invariant_relationships reports whether a rule
can succeed and fail while the others hold. An empty intersection fails.
Redundancy is advisory because historical rows may violate peer rules.
Calculated fields, comparisons of two columns and groups beyond the comparison
budget are undecided.
transition_reachability lists paths' reachable and unreachable states from
the declared initial state, assuming each required grant is available.
A disconnected move may still serve a historical row.

Wire the grant and the API

- In control_plane/__init__.py include APPROVE in PermissionModel(permissions=...).
  In the quote's module.py claim the same object in ModuleSpec.permissions,
  list QuoteService in services and include "access" in requires. Preserve
  existing grants, services, dependencies and the module's Policy.
- In app/main.py mount the module and pass permission_enforcer=enforce_permission
  to create_app. Import enforce_permission from terp.capabilities.access.
  A declared move needs its named grant and role floor. A move mapped to None
  uses the enclosing write's authorization. See `uv run terp guide permissions`.
- Expose the editable inputs in the create and update DTOs. Put margin only in
  the read DTO. Use the existing service and versioned updates. For new or
  changed columns follow `uv run terp guide migrations`.

Name the module's decisions

A module's manifest says how much of its business logic its rules cover (ADR 0233).
`terp new module` writes the level: --decisions when given, else the project's
[tool.terp] decisions in pyproject.toml, else declaration-first, in a new project
and an older one alike. Choosing a lower level is the owner's call.

- decisions=Decisions("quotes.discount-ceiling", "quotes.draft-archive",
  "quotes.margin", "quotes.status-flow") is declaration-first. It names each
  business decision the owner reviews, and every rule the module's tables declare
  is among them. Decisions() is a module that makes none yet.
- decisions=Decisions.selective() mixes rules and code and claims nothing about
  what the rules leave out.
- decisions=Decisions.code_only() declares no rule, so its tables declare none.

Name a decision made in Python with Custom, beside the rule ids:

    FREIGHT = Custom("quotes.freight-estimate", says="Freight follows the carrier schedule.",
                     operation=ESTIMATE_FREIGHT, implementation=freight_for)

operation is the OperationDefinition the route that makes the decision declares,
and implementation the module-level function or method that makes it. A rule is
enforced; a Custom entry is described, because the framework does not read the
code its sentence describes. One id names one decision.

    uv run terp inspect decisions

shows each module's level, where it comes from, and each decision. The app refuses
to start, in every environment, when a set names a rule no table declares or one on
a table another module writes, leaves out a rule of a declaration-first module, or
gives a Custom entry a rule's id or an operation none of the module's routes declare.
`uv run terp verify --profile full --only decisions` holds the same, and refuses a
module that takes declaration-first from [tool.terp] decisions and declares no set.
The project's level reaches each module a <package>/modules/<name>/module.py defines.
A level never turns a rule off: a module moving to code only retires its rules first.

rules-surface.json records the sets too (ADR 0234): each module that declares one,
with its level, and each decision a declaration-first module names. Writing the
record composes app.main:build to read them (--app names another factory). The
rules-surface check and the app's start compare them like rules, and the review
names what moved: a new sentence, a decision now made in custom code, one no longer
tracked, a module at another level. A Custom entry has a revision of its own, so
rules-approvals asks its owner to accept it, with subject "decision", and to retire
the last revision of one that leaves review or moves to a declared rule. No entry
approves a level: the owner reviews a move in the record, and the approvals check
names it.

Verify a decision made in code

A Custom entry stays described until its owner's examples pass through its
operation (ADR 0236). A decision example in rules-examples.json names it by
decisionId and says what to call: the request's path parameters, query and JSON
body, the given steps that set it up through their own operations, and the answer
its owner expects, accepted with values its JSON holds or refused with its code:

    {"id": "quotes.freight-of-ten", "decisionId": "quotes.freight-estimate",
     "request": {"query": {"weight": 10}}, "grants": [],
     "expected": {"outcome": "accepted", "values": {"freight": 20}}}

A path parameter can name a field of an earlier given step's answer, as
{"given": 0, "field": "id"}. Compute its contentHash with example_content_hash, as
for a rule example below; only its owner confirms it, with subject "example". One
test runs them all, through the routes the app composes, never around them:

    from terp.core.testing import decision_examples, run_decision_example

    @pytest.mark.parametrize("example", decision_examples())
    def test_decision_example(example, ...):
        run_decision_example(app, client, example, grant=...)

client is TestClient(app), and grant gives its caller one permission; an example
that grants none needs none. Pass the example as given: one whose fields a test
replaced is not the one its owner confirmed, and the run is of the example as the
test handed it over. `uv run terp verify --profile full --only decision-examples`
runs exactly these tests and shows each Custom entry as verified, when it has a
confirmed example and each one passed at this revision, or as described. A confirmed
example that fails, is skipped, or whose test passed without run_decision_example
checking its owner's answer is red. A proposed one runs, and the check tells two
endings apart: a call that answered other than its owner expects is their question,
whether the example or the code is right; a test that failed before or after that
(a missing grant, a refused given step) is code to write. A failing confirmed example
is the code's to fix: an edited one is a new revision its owner has not confirmed, and
rules-approvals names it for them, as it names a confirmation the ledger no longer
records.

Exercise the decision

Run the module's pytest cases through the normal write API. Try 25.00% and
25.01%, and a historical 30% quote receiving a name edit, a change to 29%,
and a correction to 25%. Check that 100.00 less 37.40 and 22.50 gives 40.10,
then patch one cost. Try approval with and without its grant and archive a
draft and an approved quote. After a refusal read the row and its version in a
fresh session. See `uv run terp guide testing` for the expected outcomes.

Keep the cases in rules-examples.json so the request tests and inspection use the
same inputs and expected outcomes. To prepare a case with an owner-supplied
expectation, build its record and compute its revision:

    from terp.core.rules import example_content_hash

    example = {
        "id": "quotes.discount-over-limit", "ruleId": "quotes.discount-ceiling",
        "operation": "create", "changes": {"discount_pct": "25.01"}, "grants": [],
        "expected": {"outcome": "refused", "reason": "validation_failed"},
    }
    example["contentHash"] = example_content_hash(example)

Store the records together in {"schemaVersion": 1, "examples": [...]}.
Use decimal strings. For an update include the prior row's relevant fields in
before and only the requested patch in changes.
Boundary examples need the inputs read by their rule, not every required field
of the table. The request test supplies other required fields in its fixture.
Keep unrelated edits in the separate historical cases described below.

    uv run terp inspect schema --format json
    uv run terp verify --only rule-examples

Inspection lists each example, its expected outcome, status and confirmations.
Only the owner confirms the exact example ID and contentHash in rules-approvals.json
(subject "example", outcome "confirmed", approvedBy and approvedAt). Editing the
case creates a proposed revision. Inspection shows the new hash if the file still
holds the old one. Correct the example record before requesting confirmation.
An app can confirm examples before it adopts a rule pin.

The quick check looks for confirmed examples at a literal decimal limit and at
the first value on its refused side. A ceiling of 25.00 accepts 25.00 and
refuses 25.01. A floor of 5.00 accepts 5.00 and refuses 4.99 on a column with
two decimal places. At the column's storage extreme, only the representable
cases apply. An update at a boundary needs a distinct, representable prior value.
For an invariant on a calculated column, write its source inputs in changes.
On a partial update, put the existing operands in before. Verify runs the
declared formulas in dependency order, including rounding. A source edit that
leaves every input of the invariant unchanged earns no boundary credit.
The JSON field calculatedInputs maps each calculated column to its writable
source columns. Put a calculated value in expected.values to assert the result.

For the nonnegative-margin rule, revenue "100.00" less costs "37.40" and
"62.60" gives margin "0.00" and the create is accepted. Keep those amounts
in before and change the second cost to "62.61". The resulting margin is
"-0.01", so the edit must be refused with "validation_failed". Verify checks
the two boundaries from the costs. The HTTP test checks the refusal and the
stored quote version.

The check also looks for an accepted unrelated edit to a row already above a
ceiling or below a floor. On a soft-delete table, the row must still be active
when the edit starts.
For example, put the historical discount and old note in before, and the new
note in changes. Omit the discount from changes. If expected.values includes
the discount, it must match the stored value. The JSON result lists these cases
under historical_edits. For a compound condition, record each input and an unrelated
change on an active row that fails the whole condition. For calculated inputs include
the stored output and the original operands. Verify asks for a historical case when
it can establish that such a row is possible. The checker reads the patch using standard request
conventions, including trimming text and requiring offsets on timestamp text.
A confirmed example at the accepted limit can omit its stored value or name the
limit explicitly. Run the request tests to exercise application-specific input
handling and verify the stored row. Missing confirmations are advisory. A recorded
acceptance or validation refusal that disagrees with the linked invariant appears in
invariant_disagreements, including when the boundary examples are complete.

For a Derived formula, put every writable input in changes and the independently
expected result in expected.values. Use distinct, nonzero inputs. For example,
revenue "100.00", material_cost "37.40" and labour_cost "22.50" give margin
"40.10". Chained formulas take their original writable inputs. The checker
recomputes intermediate values in the same order and precision as a service save.

For a formula with several inputs, also show a one-input edit. Put all original
inputs and the original calculated result in before. Changing material_cost alone
to "40.10" should leave the other inputs intact and produce margin "37.40".
The old and new results must differ to demonstrate recalculation. Use inspect
to review these records. In verify JSON, formulas lists the matching examples.
An accepted case with complete inputs and a recorded result that disagrees with
the calculation appears in formula_disagreements, even when other examples cover
the criteria. Review the declaration and expectation with the owner. This finding
is advisory in quick, full and release.

For a formula that rounds to the nearest cent, give the owner exact ties to
review. With half_even, 1.245 becomes 1.24 and 1.255 becomes 1.26. The first
case distinguishes half_up (1.25), the second distinguishes half_down (1.25).
The same tests work for negative amounts. Write the independently expected final
amount in expected.values. Keep enough input precision to express the tie.

In the formulas array, each rounding_boundary names its path, places, mode and
comparedMode. A case counts when changing that one rounding step changes the
final outcome. For half_up or half_down, the comparison is with half_even.
A calculated input is recomputed from its writable inputs. Each rounding step
belongs to the rule that declares it.

For ceiling, floor, up (away from zero) and down (toward zero), show both
sides of a whole output unit with positive and negative inputs. With thousandths
rounded to cents using ceiling, record 1.239 → 1.24, 1.241 → 1.25,
-1.241 → -1.24 and -1.239 → -1.23. Above and below follow the number line.
In verify JSON, directed_rounding_boundary names the sign, side and stepsPerUnit
for the rounding operand. A step is the smallest fractional spacing at the
declared scale, taking repeated and calculated inputs into account. If only
half units are reachable between whole units, supply one midpoint per sign.
An operand that always falls on whole units needs no boundary example. The
report compares ceiling with floor and up with down, then checks the final result.

For a state change, use operation "update". Put the stored status in before, the
requested destination in changes and the actor's effective grant names in grants.
For example, "approved" to "ordered" with "quotes.place" should be accepted.
The same move without that grant should be refused with reason "permission_denied".
For each starting state of a declared move, give one undeclared destination and
expect "conflict". Several moves from that state can share the conflict example.
An unchanged status is an ordinary edit. The JSON transitions array lists each
criterion and its proposed and confirmed example IDs. Run the request with the
intended role and tenant to check the response and the committed row.

For is_null(), show the rule inputs with the field null and with a present value.
On create, write a nullable input explicitly in changes. On update, an omitted
field keeps the value in before. Supply enough of before to show that at least
one input of the rule actually changes. An empty string, zero and false are
present values when the column accepts them. In a compound condition choose
inputs that let this particular null test decide the outcome.

For the worked quote, approve a draft with deleted_at null in before. The patch
changes status, and the active quote stays unarchived. Then try operation
"archive" on an approved quote with empty changes. The service supplies the
timestamp and the owner example expects "validation_failed". Archiving a draft
succeeds through the status clause, so it cannot cover either null-test case.
Read null_tests in the JSON report for each condition path and its matching
example IDs. These criteria use the declared row inputs, including the soft-delete stamp
and any calculated operands.

For equals("draft") and not_equals("draft"), supply one case with the literal
and one with a different value. Text comparison is case-sensitive. On archive
the service sets deleted_at, so the worked quote's status decides the result.
Archiving a draft succeeds. An ordered quote gets "validation_failed" and
keeps its version. A live edit that passes through the null clause provides
no evidence for the status comparison. Read text_comparisons in verify JSON
for the field, operator, literal, condition path and matching example IDs.
The states "equal" and "different" describe the value compared to the literal.
The expected outcome also takes negation and the surrounding condition into account.

For a floor or ceiling inside a compound condition, or one on an integer, date or
datetime column, or one written with < or >, inspect boundaries in verify JSON.
Each row gives the condition path, operator, declared limit, exact example value
and expected outcome. Use the last value the bound accepts and the first value
outside it, one step away: a unit of the decimal scale, 1, a day or a microsecond.
Negation reverses the outcomes. Record the other condition inputs so this
comparison decides the write.

For a comparison of two columns, inspect column_comparisons in verify JSON. Show
the two columns equal, and one step apart on the side that changes the outcome.
For col("ends_at") > col("starts_at"), equal is refused and ends_at a microsecond
after starts_at is accepted. On update, move each column alone across the other:
an edit that only moves starts_at past ends_at is refused, and so is one that
only moves ends_at before starts_at. Datetimes compare as instants, whatever
offset an example writes.

Prepare this checklist before adding optional cases. Each compared column needs
its own update; an integer-bound update does not replace a date-comparison update.

    criterion                inputs to record
    equal columns            both values equal, with the rule's expected outcome
    one step apart           both values, one step on the side that changes the outcome
    update the left alone    both values in before; only the left in changes
    update the right alone   both values in before; only the right in changes
    nullable input           null and present, with the other inputs that decide the rule
    integer floor/ceiling    the last accepted integer and first refused integer

For the two update cases, start with non-null compared values that satisfy the
comparison, then move one across the other so it no longer holds. Starting with
null and replacing it by a refused date tests null handling, but does not cover
moving that column across the other. Keep null handling as its own example.

For col("closes_on").is_null() | (col("closes_on") >= col("opens_on")),
these five proposed records cover the null test and all four comparison cases.
Compute each contentHash with example_content_hash before storing them. Only the
owner confirms them; proposed cases are still listed in verify JSON.

```json
[
  {"id": "periods.no-close", "ruleId": "periods.order", "operation": "create",
   "changes": {"opens_on": "2026-03-01", "closes_on": null}, "grants": [],
   "expected": {"outcome": "accepted"}},
  {"id": "periods.equal", "ruleId": "periods.order", "operation": "create",
   "changes": {"opens_on": "2026-03-01", "closes_on": "2026-03-01"}, "grants": [],
   "expected": {"outcome": "accepted"}},
  {"id": "periods.day-before", "ruleId": "periods.order", "operation": "create",
   "changes": {"opens_on": "2026-03-01", "closes_on": "2026-02-28"}, "grants": [],
   "expected": {"outcome": "refused", "reason": "validation_failed"}},
  {"id": "periods.move-close", "ruleId": "periods.order", "operation": "update",
   "before": {"opens_on": "2026-03-01", "closes_on": "2026-03-02"},
   "changes": {"closes_on": "2026-02-28"}, "grants": [],
   "expected": {"outcome": "refused", "reason": "validation_failed"}},
  {"id": "periods.move-open", "ruleId": "periods.order", "operation": "update",
   "before": {"opens_on": "2026-03-01", "closes_on": "2026-03-02"},
   "changes": {"opens_on": "2026-03-03"}, "grants": [],
   "expected": {"outcome": "refused", "reason": "validation_failed"}}
]
```

For example, an expense above 25.00 requires a receipt date. With receipt_date null,
25.00 passes and an edit to 25.01 gets "validation_failed". With a receipt date,
25.01 passes through the receipt clause. That case covers the receipt date check.
The two examples without a receipt date cover the decimal boundary.

Review the change

For first adoption, preview the surface on stdout or capture it in a separate
proposal file for the owner. After review, save the reviewed output as
rules-surface.json and add "rules-surface" to the pinned list under
[tool.terp.verify] alongside existing pins.

    uv run terp inspect schema --format surface

For edits, compare the live rules against the existing pin before changing it.
The comparison describes differences. To fail on drift, use verify.

    uv run terp inspect schema --compare-rules rules-surface.json --format json
    uv run terp verify --profile full --only rules-surface --only rules-approvals --format json

When a pinned rule and one of its previously confirmed examples change together,
read rule_and_evidence_changes in the rules-approvals result. It names both
revisions, including a removed example, and an example whose confirmation the
change withdrew, which keeps its revision. Read transition_disagreements in the
rule-examples check when a stored move expectation conflicts with the declaration.

Read rules_state and approval_state in the JSON checks. On an app with no
rules-surface.json, rules_state is "not_pinned". approval_state is "not_adopted"
only while the app declares no rules: each live declaration is "pending" until
the owner accepts it, with or without a pin. "matches" describes the pin.
The release check requires owner acceptance of the exact active revisions and
retirement of removed revisions, so an app that declares rules is held to them
before it has a pin. Only the owner records those decisions in rules-approvals.json,
and recording one needs the reviewed rules-surface.json beside it.
Never rewrite either file just to clear a failing check.

    uv run terp verify --profile release --only rules-approvals --format json

The deployed app reads rules-surface.json too. When it starts, it compares the rules
its process declares with the record in its working directory (ADR 0231). The image
the deployment generator renders copies the record to /srv; an app with a Dockerfile
of its own adds COPY rules-surface.json ./ after its source roots. Outside
ENVIRONMENT=local a difference refuses the start and names each rule that differs:
"in the record, and not declared here", "declared differently from the record" with
the parts that moved, or "declared here, and not in the record". In local
development the same difference is a warning. A rule declared under a condition, or
a model the app imports only after it starts, shows up here. An app that declares
rules and carries no record starts with a warning, never as a checked one.

Each audit record names the rules that judged its write, by id, with the contentHash
of the revision that ran: every rule of a new row, and on an update the rules whose
columns, calculated output or status it changed. The audit API serves them as "rules"
on each event, so a stored value can be traced to the limit in force when it was
written. The record says what ran, not that its owner accepted it; the release check
holds that. A refusal's log line names the revision of each rule whose verdict it is,
under "context"; its response does not. A value its column cannot hold is no rule's
verdict, and its refusal names none.

Measure the examples for a changed rule

    uv run terp rules mutate --rule quotes.margin --format json
    uv run terp rules mutate --compare-rules previous-surface.json

The advisory pilot runs typed examples against one edited expression at a time.
Read baselineDisagreements first. A detection names the proposed and confirmed
examples separately. Surviving edits with a witness give synthetic inputs for
the owner to decide. Equivalent and duplicate edits do not count as detections.
Unresolved means the analysis could not establish a difference. A move edit is
graded against the rule's update examples where the declaration alone decides
the step: an undeclared move conflicts, and a missing grant is
permission_denied. A writer refused while holding the grant met the
permission's role floor, so that example settles no edit. A move edit no
example tells apart is operation_required, with the question an example would
answer: add that example, or name an operation test. Stateful effects need an
operation test. Run the app's normal pytest setup on a
disposable test database. Pass an app-relative file or test function that takes the
unchanged example record as a pytest parameter. From the worked quote app run

    uv run terp rules mutate --rule quotes.status-flow --operation-test tests/test_quotes_rules.py::test_rule_example --format json

The worker selects cases for that rule and checks the original first. It installs
one edited validator in a fresh pytest process for writes matching the recorded
operation, prior values and normalized changes. A move without a matching replay
is unresolved. Each application test supplies the grants and asserts the outcome.
Read operationEvidence for the exact tests that detected the edit, passed, were
skipped or could not establish a result. Only a failing assertion after a changed
service decision can detect an edit. Collection and fixture failures stay visible.

Check existing data

    uv run terp rules check-data --format json

For a change affecting existing rows, scan a migrated database with approved
cross-tenant read access. Exit 0 means the scan completed cleanly, 1 means row
findings, and 2 means an incomplete scan. This reads stored values including
archived rows. Exercise transition history and grants through write requests.
"""
