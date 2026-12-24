"""The part of `terp guide testing` about declared business rules."""

RULES = """\
CHECK A DECLARED DECIMAL INVARIANT

Start with `uv run terp guide business-rules` to bind multiple rules on a model.

      from decimal import Decimal
      from typing import ClassVar
      from sqlmodel import Field
      from terp.core import BaseTable, Invariant, Rules, col

      class Quote(BaseTable, table=True):
          discount_pct: Decimal = Field(max_digits=5, decimal_places=2)
          rules: ClassVar[Rules] = Rules(
              Invariant("quote.discount-ceiling", col("discount_pct") <= 25,
                        says="A discount above 25% is refused."),
          )

Run `terp inspect schema --format json` from the application root. Find the table's
rule by ID and read its comparison, bound column type and contentHash. Exercise the
service with 25.00 and 25.01. The first saves. The second raises ValidationFailedError
with the rule ID, field and owner sentence. Read the row in a fresh session to check
the refusal. An unrelated edit to a historical 30% quote passes. Changing it to 29%
fails. A custom service gets the same checks when it saves through _save.

CHECK A DRAFT-ONLY ARCHIVE

      archive = Invariant(
          "quote.archive",
          col("deleted_at").is_null() | col("status").equals("draft"),
          says="Only draft quotes can be archived.",
      )

Attach archive to the Rules of a SoftDeleteMixin table. Compose declared conditions
with &, | and ~. Use equals or not_equals on non-nullable text, and is_null for a
nullable value. Inspect displays the full expression and both input columns.

With two historical quotes at a 30% discount, archive the draft through the service.
Read its stored timestamp and discount in a fresh session. Archiving the approved
quote returns 400 with quote.archive. A fresh service read still finds the approved
quote at its previous version. The discount ceiling is checked when its input changes.

REVIEW A BUSINESS RULE CHANGE

      terp inspect schema --format surface
      terp inspect schema --compare-rules rules-surface.json   # when the pin exists
      terp verify --profile full --only rules-surface

On first adoption, show the live surface to the owner and save the reviewed output
as rules-surface.json. Add "rules-surface" to
[tool.terp.verify] pinned to require the file. Full and release both compare
the live rules against it. To review a change after the working file has
already been updated, keep the previous revision in a separate file:

      git show origin/main:rules-surface.json > previous-rules.json
      terp inspect schema --compare-rules previous-rules.json

For a discount ceiling raised from 25 to 30, the review shows that values
above 25 through 30 inclusive now pass this rule. Other rules still apply.
Review the owner's sentence and the executable condition together. Updating
the pin records the declaration. The business owner separately records a decision
in rules-approvals.json. Protect that file with required owner review. An entry
in its approvals array has subject "rule", id, contentHash, outcome ("accepted"
or "retired"), approvedBy and approvedAt (a UTC timestamp ending in Z).
The document has schemaVersion 1. Copy the exact hash from the verification report.

      terp verify --profile full --only rules-approvals --format json
      terp verify --profile release --only rules-approvals

Full lists outstanding decisions. Release requires them. A wording change needs
fresh acceptance. Removing an ID needs retirement against each removed revision
at the change base and previous release, even if the last pin was deleted.
Generated CI supplies TERP_RULES_BASE_REF from the event. The generated release
workflow resolves the previous published release to a commit. Other release
systems should supply TERP_RULES_RELEASE_REF (or "none" for the first release).
Offline verification compares the working tree with HEAD and the change base,
and uses the nearest reachable version tag before HEAD for the release baseline.
Supply explicit commit IDs for another branch or release convention.

CHECK STORED BUSINESS RULES

      terp rules check-data
      terp rules check-data --format json

Run this against a migrated copy of the database to preview a rule change, or
after a data migration. The command uses TERP_MIGRATION_DATABASE_URL, then
DATABASE_URL. An explicit --database-url takes precedence. Give the PostgreSQL
role read access across tenants. The scan refuses a row policy that hides rows.

Each rule reports its checked and failing row counts. Findings name row IDs,
reason codes and affected numeric columns. JSON includes the exact rule hash.
The scanner checks stored invariants and membership in the declared states.
It computes derived columns in dependency order, then compares each expected
value with storage. A failed calculation marks downstream results unavailable.
The scan includes archived rows. It reads stored numerics before ORM rounding
and can report only the precision the database retained.

Exit 0 means the scan completed with no findings, 1 means it found affected
rows, and 2 means the scan was incomplete. A repair is a separate migration.

CHECK A ROUNDING BOUNDARY

      payable = Derived("quote.payable", "payable",
                        (col("gross") - col("fee")).rounded(mode="half_even"),
                        says="Round the net amount to cents, ties to even.")

The mapped payable column supplies the decimal places. For a two-place output,
1.245 rounds to 1.24 and 1.255 rounds to 1.26. Test both signs and a carry that
overflows the output. Inspect shows the places and mode. For a custom service
write, import round_to_column from terp.core and use
round_to_column(Quote.payable, value, mode="half_even") before assigning it.

CHECK A DECLARED CALCULATION

      from terp.core import Derived, col

      def net_margin(revenue, material, labour):
          return revenue - material - labour

      margin_rule = Derived("quote.margin", "margin",
                            net_margin(col("revenue"), col("material_cost"), col("labour_cost")),
                            says="The margin is revenue less material and labour costs.")

Include margin_rule in the table's Rules. Give each field explicit decimal precision
and scale. Omit margin from the create and update schemas. The service computes it
before its write hook runs. Inspect shows the bound subtraction and output field.
Save revenue 100.00 and costs 37.40 and 22.50. A fresh read should give 40.10.
Patch only labour_cost to 23.50. A fresh read should now give 39.10.

CHECK A DECLARED STATUS TRANSITION

      from terp.core import Transitions

      flow = Transitions("quote.simple-flow", "status", initial="draft",
                         moves={("draft", "closed"): None}, says="Drafts can be closed.")

Include flow in the table's Rules and give status a model default of "draft".
None means the move uses the authorization of the enclosing write. Inspect shows
the initial state and each allowed move. Create a draft, close it, then try
reopening it. The last write returns 409 and a fresh read still shows "closed".

To require a grant, map the move to a typed Permission from the control plane,
for example moves={("draft", "approved"): APPROVE}. Register APPROVE in the
control plane's PermissionModel.permissions. Include APPROVE in the owning
ModuleSpec.permissions and configure create_app(permission_enforcer=enforce_permission).
List the custom service in the owning ModuleSpec.services. Its owner also applies
when another module exposes the table. A single generated CRUD module can supply
the owner when no service is listed. Inspect prints the permission beside the
move. Try it without the grant, read the unchanged row after 403, then grant
APPROVE to the same subject and retry. The subject also needs its role floor.

A mounted request supplies its principal and session. A trusted worker that has
authenticated its principal can use the same check around a custom service call:

      with bind_transition_principal(app, session, principal):
          quotes.approve(session, quote_id)

An actor ID on a queued job alone cannot establish its role. Grant checks read
the live store on each move, including a second save in the same transaction.

"""
