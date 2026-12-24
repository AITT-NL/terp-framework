"""The ``terp guide rule-examples`` topic: what an example shows, and which ones a rule needs."""

TOPIC = """\
Examples for declared rules and decisions

An example is one write or one request with the outcome its owner expects. Declare the rule first:
terp guide business-rules. The quote in the examples below is the one that guide declares.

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
offset an example writes. Two dates a rule sets days apart are asked for at that
distance: for + timedelta(days=2), 2 days after starts_on accepted and 1 day refused.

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

"""
