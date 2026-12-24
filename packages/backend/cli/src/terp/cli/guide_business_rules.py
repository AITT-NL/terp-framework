"""The installed authoring recipe for declared business rules."""

from terp.cli.guide_rule_examples import EXAMPLES

_DECLARE = """\
Declared business rules

Start in the app root. Run `uv run terp inspect schema --format surface` to see
the existing rule IDs, sentences, columns, formulas, moves and revision hashes.
Prefer a declaration for a decision about one stored row. Custom service methods
remain available for cross-row queries, external calls and other orchestration.
Save their changes through BaseService so the table's declarations still run.
Fields that stay fixed in some states, such as after approval: terp guide field-locks.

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

Preview a date rule on one scaffolded table with an empty Decisions() from the Git root:

    terp rules date-order bookings --start starts_on --end ends_on --same-day allow --empty-end allow

Use a required start date. Choose allow or reject for each policy. Review the
JSON diff, then repeat with --apply REVISION to edit models.py and module.py.
Refresh the preview after any edit. Check existing rows with terp rules check-data.
The owner's separate approval and the checks above still apply.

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
mode such as .rounded(mode="half_even") on the expression. Map the table with one
class: a second one would skip the rules, so the app refuses to start.

What a condition can say: <, <=, > and >= bound a decimal, integer, date or
datetime column, as in col("discount_pct") <= 25, col("capacity") >= 1 and
col("opens_on") >= date(2026, 1, 1). A datetime bound carries its zone, such as
datetime(2026, 1, 1, tzinfo=UTC). The same operators compare two columns of one
type: col("ends_at") > col("starts_at"). A date can stand a number of days from
another: col("ends_on") >= col("starts_on") + timedelta(days=2), or
col("due_on") <= col("issued_on") + timedelta(days=30). It takes whole days, between
two date columns. col("status").equals("draft") and .not_equals("void") test a text
column, and col("closed_at").is_null() tests a nullable one. Join them with &, | and ~.

A comparison on a nullable column says what an empty value means, in the same
condition: col("ends_at").is_null() | (col("ends_at") > col("starts_at")). A row
the condition cannot decide, because a compared value is empty, is refused.

There is no == on a column (use .equals), no ordering of text, no distance in hours
or months and no rule relative to now. So "starts in the future" or "ends within
eight hours" is checked in the service: override create or update, raise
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

shows each module's level, where it comes from, and each decision. For the app's own
modules it also names each function their files define, with its file and line, and the
entry that describes it. It leaves out a route whose body only hands its request to one
standard service method, and it does not judge the rest. When a business decision stands
in that list, declare it as a rule; where the language cannot say it, name it with Custom.

The app refuses to start, in every environment, when a set names a rule no table
declares or one on a table another module writes, leaves out a rule of a
declaration-first module, or gives a Custom entry a rule's id or an operation none
of the module's routes declare.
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

"""

_REVIEW = """\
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

TOPIC = _DECLARE + EXAMPLES + _REVIEW
