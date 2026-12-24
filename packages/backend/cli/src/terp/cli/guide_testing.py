"""The `terp guide testing` topic."""

TOPIC = """\
Testing a Terp app (process-global runtime isolation)

START HERE: TEST A MODULE THROUGH ITS ROUTES. `terp new module invoices` writes
tests/invoices/test_invoices_access.py, which already does this; write every route test
the same way. It needs no conftest.py and no running server:

tests/invoices/test_invoices_routes.py

```python
import uuid

from fastapi.testclient import TestClient
from terp.core import Principal, Roles, create_app

from app.modules.invoices import models
from app.modules.invoices.module import module


def test_a_viewer_reads_but_cannot_create(terp_module_db) -> None:
    terp_module_db(models.Invoice)
    caller = Principal(id=uuid.uuid4(), role=Roles.EDITOR)
    client = TestClient(create_app([module], principal_provider=lambda: caller))
    created = client.post("/api/v1/invoices/", json={"name": "First"})
    assert created.status_code == 201

    caller = Principal(id=uuid.uuid4(), role=Roles.VIEWER)
    refused = client.post("/api/v1/invoices/", json={"name": "Second"})
    assert refused.status_code == 403
    assert refused.json()["code"] == "permission_denied"
    listed = client.get("/api/v1/invoices/")
    assert listed.json()["items"] == [created.json()]
```

- terp_module_db is a fixture of terp-core's pytest plugin: an SQLite file of this
  test's own, holding the tables of the models you pass, related ones together.
- principal_provider=lambda: caller reads `caller` when each request arrives, so
  assigning it again changes who sends the next request: the author, a peer with the
  same role, a lower role. Each request runs what production runs: the Policy, row
  access, the declared rules and the error envelope, whose "code" names the refusal.
- A module that declares a Permission, requires a capability or names an operation is
  composed the way app/main.py composes it. Pass the same pieces, and call
  terp_module_db() with no models AFTER create_app, so it creates every table the
  composed app registered, the capabilities' grants and users included:
      from terp.capabilities.access import enforce_permission
      from control_plane import control_plane
      app = create_app([module], principal_provider=lambda: caller,
                       control_plane=control_plane, discover_capabilities=True,
                       permission_enforcer=enforce_permission)
      terp_module_db()
  Grant a permission the way an administrator does, through the route, to the
  Principal that should hold it (here `editor`):
      caller = Principal(id=uuid.uuid4(), role=Roles.ADMIN)
      client.post("/api/v1/access/grants",
                  json={"subject_id": str(editor.id), "permission": "invoices.approve"})

EVERY WIRED MODULE OWES AT LEAST ONE TEST (`modules_ship_tests`). The canonical module
shape is five production files, so until this rule a module could mount routes, own a
table and declare a policy with no test of any kind -- and `terp scaffold` emitted
exactly those five, so untested was the shape the platform handed out, not a corner an
app had to cut. WHERE they go:
      tests/<module>/test_*.py        the scaffolded shape; `terp new module` writes it
      tests/test_<module>_*.py        a flat file per module; recognised, not taught
  Both satisfy the rule. The directory is what the scaffold emits, because a module
  accumulates test files and a directory holds them without anyone inventing a naming
  convention; the flat form is recognised because refusing it would fail an app whose
  modules ARE tested, whose only way out would be a marker reading "no tests" (ADR 0119).
  Tests live in the project's tests/ tree, NOT inside the module directory -- a test that
  drives the composed app has to live where the app fixtures are.
  A module that genuinely has none takes
  `# arch-allow-modules-ship-tests: <reason>`, which spends the app's escape-hatch
  budget -- a shrink-only ratchet, so the debt is counted and cannot grow quietly.
  The rule asks only that the tests EXIST and are attributable. Whether they are any
  good is `no_empty_tests` (a body that cannot fail is not a test) and your coverage gate.

TEST WHAT REMAINS AFTER A REFUSED WRITE. Exercise a custom operation through the route
or service your application actually exposes. First show that a permitted caller can
make the change. To test a refusal, change just the condition that should cause it.
For example, have two edits start from the same version of a record. The first
succeeds. The second submits a different value with the older version.

      # client is signed in and path names an existing record it may edit.
      original = client.get(path)
      assert original.status_code == 200
      version = original.json()["version"]
      saved = client.patch(path, json={"name": "First edit", "version": version})
      assert saved.status_code == 200
      assert saved.json()["name"] == "First edit"
      assert saved.json()["version"] > version

      refused = client.patch(path, json={"name": "Late edit", "version": version})
      assert refused.status_code == 409
      assert refused.json()["code"] == "stale_data"
      stored = client.get(path)
      assert stored.status_code == 200
      assert stored.json() == saved.json()

  Use a fresh request or database session so the check sees what was committed.
  Compare the fields the operation promises to preserve if the response also contains
  computed, time-dependent values. For a refused create, check the collection through
  a caller who can see the target rows. If the operation promises to enqueue work
  only on success, also check the durable queue for that operation.

COUNT THE QUERIES A LIST ROUTE RUNS. The gate says a great deal about what your code
cannot get structurally wrong and nothing about what it costs to run, and the shape that
bites is dull: an endpoint loads N rows and touches a relationship per row, so the count
is 1 + N. The response is fine on the twelve rows your fixture creates, nothing in the
code looks wrong, every test passes -- until the table has real data in it.

      from terp.core.testing import assert_max_queries

      def test_listing_invoices_does_not_scale_with_rows(client, session):
          with assert_max_queries(session, 2, only="FROM invoice"):
              client.get("/api/v1/invoices/")

  Statements, not seconds: the count is deterministic and small where a wall clock is
  neither, so this survives a slow runner and still fails the moment a loop starts
  talking to the database. `count_queries(session)` is the same thing without the
  assertion, for when you want to look. A failure prints every statement that ran,
  because "expected at most 2, got 14" without the fourteen is a puzzle -- and the
  fourteen are almost always one SELECT with a different id, which is the diagnosis.

  PICK THE LIMIT FROM WHAT THE ENDPOINT SHOULD DO, not from what it currently does. A
  bound recorded from present behaviour passes forever and asserts nothing. The number
  is a claim about the SHAPE of the query, and the claim is that adding a row to the
  fixture must not change it -- so write the test with several rows in the fixture, or
  it cannot tell the two apart.

EVERY READ IS OPENED ONCE FOR YOU. `terp verify --only backend-reads` starts the app on a
scratch SQLite database, asks each GET operation as an administrator, saves two example
rows through each of your POST operations (the required fields, then every field) and
asks again. An error nobody handled is red, with a line of your code. A field whose
limits do not say what it takes needs an example, or its table stays empty:
      region: str = Field(max_length=2, schema_extra={"examples": ["NL"]})
  A read of another system is named, not opened: test it with a stand-in. When that system
  is away, answer with a declared error; an unhandled one is a 500 in production too.
  The check asks if a read opens, never if it is right. That stays your test's work.

PROVE THE SEED IS DETERMINISTIC. `terp seed` may run on every boot and a fresh
environment is seeded from nothing, so a seed owes two things: a second run on the same
database writes NOTHING, and two fresh databases it seeds hold the SAME data. Comparing
rows as stored cannot show the second, because a fresh run does not repeat what a write
generates: every id is a new uuid4, every timestamp is now, a password hash has a new
salt, and every owner, actor stamp and audit target carries some row's new id.
`seed_checksum` compares the BUSINESS columns instead, by one rule:
      left out   a table's own single-column primary key, and every DateTime column
      reduced    a PHC hash ($argon2id$v=19$m=..$<salt>$<digest>) to scheme and params
      resolved   a value that is some row's UUID key (a foreign key, a text reference,
                 a JSON payload) to that row's table and business columns
      kept       everything else, a Date included; rows are compared as a set
and `generated=True` keeps every column as stored, which is how "nothing was written"
is asked:

      from terp.core.testing import seed_checksum

      def test_the_seed_is_deterministic(terp_db_url):
          engine = create_engine(terp_db_url)
          SQLModel.metadata.create_all(engine)
          run_the_seed(engine)
          first, stored = seed_checksum(engine), seed_checksum(engine, generated=True)
          run_the_seed(engine)                       # the second run is a no-op
          assert seed_checksum(engine, generated=True) == stored
          SQLModel.metadata.drop_all(engine)
          SQLModel.metadata.create_all(engine)
          run_the_seed(engine)                       # and a fresh database agrees
          assert seed_checksum(engine) == first

  A seed that fails it reads the clock, a random value or whichever row comes back first.
  Write through the real services, look each row up by its natural key before creating
  it (UsersService.ensure_user does), and derive any id the seed must choose with uuid5.
  `terp_db_url` runs it on PostgreSQL too.

TEST THE COMPOSED APPLICATION. The pytest plugin supplies the standard layout
defaults. terp_app_factory returns app.main.build and terp_migrate provides upgrade
against the app package in the project root. For a different layout, override
either callback in tests/conftest.py with @pytest.fixture(scope="session").
Request terp_app for a TestClient and terp_db_engine for setup. Each
worker builds once per factory, migrates once per callback and dialect, and binds
requests to a private SQLite copy per case. To cover both dialects in a test module:

      @pytest.fixture
      def terp_test_db_url(terp_migrated_db_url):
          return terp_migrated_db_url

Point TERP_TEST_POSTGRES_URL at a dedicated scratch server that permits CREATE DATABASE.
Use terp_db_url for migrations from empty. Reused apps require fixed configuration,
routes, middleware and copyable custom state. Build fresh for startup, background
tasks or mutable external stores. Install separate per-test fakes for external
providers such as mail after terp_app, even in a test that never reads the fake.
Close all test clients and sessions within each test.

CHOOSE THE RUNTIME EACH TEST NEEDS:
      * whole runtime -> compose per test (START HERE) or request terp_app above
      * only the event bus -> the `terp_events` fixture, which installs a catalog
        (and dispatcher) for the duration of one test:
            terp_events(event_catalog, dispatcher=dispatch_in_process)
        Annotate it `InstallEvents` (exported from terp.core.testing) - it carries
        configure_events' real signature, so a wrong catalog is a type error.
      * only the DURABLE AUDIT SINK -> the `terp_audit` fixture (annotate it
        `InstallAudit`), because the default sink only LOGS:
            from terp.capabilities.audit import persist_audit
            terp_audit(AuditPolicy.default(), sink=persist_audit)
        Without it, `select(AuditEvent)` returns [] and an assertion about an empty
        result PASSES - the test reports that audit works and has established only
        that nothing was installed. If a durable-audit assertion is passing suspiciously
        quietly, the sink is the first thing to check.
      * asserting on what was written to a FAKE/bare session -> `terp_default_runtime`,
        which states the baseline instead of assuming it. Without it a composed app's
        durable audit sink quietly adds audit rows to the session under assertion.
Deleting a conftest that INSTALLS something is not part of adopting the plugin.

WHAT YOU GET FOR FREE. terp-core ships a pytest plugin (terp.core.testing, registered
under pytest11) whose autouse fixture SNAPSHOTS every runtime before a test and
RESTORES it after. No conftest.py line, no opt-in. Without it a suite goes
order-dependent: green together, red alone - the sharpest failure mode there is,
because the green is the wrong answer.

SIGNING TOKENS NEEDS NO KEY OF YOUR OWN. The same plugin's `terp_signing_key` fixture
(autouse, once per session) replaces the development SECRET_KEY with a random 64-character
one while the default is in place, and puts the default back afterwards. So a test that
calls create_access_token signs with a strong key and pyjwt does not warn. Never write a
key into a test file: it is a credential-shaped literal the secret scan flags. A key the
environment sets, or one a test sets with monkeypatch, is left as it is.

THE SIX SEAMS. create_app installs six process globals per app; in a test process they
outlive the app that installed them. Restored automatically -- but installed by you:

      seam         what create_app installs        who installs it in a test
      audit        audit policy + durable sink     compose the app, or `terp_audit`
      events       event catalog + dispatcher      compose the app, or `terp_events`
      jobs         job catalog + queue             compose the app
      scheduling   schedule catalog                compose the app
      passwords    password policy                 compose the app, else the default
      secrets      the decrypt call site           compose the app (a secrets capability)

STRICT MODE. Restoring is faithful, which is also its blind spot: a runtime installed
BEFORE the first test (a stray `import app.main` at collection time, a module-scope
create_app()) is part of the snapshot, so it is restored before every test and covers
every test equally - green together, red alone, with nothing having leaked. Strict mode
follows the snapshot with a RESET, so every test starts from the platform baseline and
a test that only ever passed on ambient state fails where it stands:
      [tool.pytest.ini_options]
      terp_strict_isolation = true          # or: pytest --terp-strict-isolation
New projects start with it on, and the framework runs its own suites that way. Switching
it on in an existing suite can turn a green red - that red is the finding, not the
regression: the test was reading a runtime it never installed. Install it explicitly;
never re-order the suite.

AND READ THE GREEN HONESTLY. Strict mode resets BEFORE fixtures run, so it can only see
installs that happen before the suite. An autouse fixture that installs a runtime for a
whole package is invisible to it - every test gets a bus it never asked for, and strict
mode agrees with you every time. So: a green strict run does NOT mean your installs are
precise, only that none of them happen before the suite. Ask the other half instead:
      uv run pytest --terp-report-runtime-installs
which reports, per seam, the tests that installed it. Read the SHAPE of the answer: one or
two ids under a seam is a test installing what it needs; every id in a package under one
seam is a fixture installing it for them. Then make that installer NAMED and non-autouse,
and let the tests that emit request it. The ones that then fail were the ones being carried.

Pytest and local development refuse an ORM commit with changes outside a service or
framework writer. Staging and production log one warning to terp.core.writes after a
successful commit. To let a test suite commit and collect migration findings, run
      uv run pytest --terp-report-writes
The summary lists the test ID, mapped model and changed column names. It includes ORM
writes made by fixtures and framework services on plain SQLModel and request sessions.
It follows the outer session commit and discards rolled-back savepoints. Raw SQL and
bulk statements are outside its scope. When the ORM writes an unloaded column and its
prior value is unknown, the report includes the column even if the assignment was a no-op.
To keep refusal enabled while collecting the summary, run
      uv run pytest --terp-report-writes --terp-validate-writes
During a reporting run, a test or fixture can require refusal with terp_validate_writes. A custom service method can call _save again after changing a row.
A framework writer accounts for its specific insert, changed fields or delete. Move
ordinary fixture writes through the service. Seed historical imports as migration data.
A refusal names the model and columns. Service and job owners roll the transaction
back. A caller that owns a plain session must roll it back before starting another unit.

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

A CHANGE'S TESTS NOTICE ITS LINES BREAKING (`diff-mutation`, ADR 0232). Coverage says a line
ran, not that any test would fail if it were wrong. `terp verify --profile full` (and the
release profile) runs mutmut on the lines a change writes: it makes one small fault at a time
(`>` for `>=`, `-` for `+`, a constant moved by one), runs the tests that reach that
function, and is red for every fault on those lines that no test failed on:
      app/prices.py:12: app.prices.x_capped__mutmut_1 survived every test that runs it
          -    if value > ceiling:
          +    if value >= ceiling:
  The report shows the first ten and lists every place at its end.
  RAN OUT OF TIME OR MEMORY is red as well, and says nothing about your tests: the machine was
  too busy or too small to finish. Run the check again when less is running. If the same line
  comes back, its test waits for something that no longer comes, or a program the test starts
  does not end: give that wait a limit in the test, so that it fails. A loop that never ends is
  caught without that: a test may use 20 times the processor time it took on your code, and at
  least 10 seconds (ADR 0258).
  The change is the one the business-rule checks read: TERP_RULES_BASE_REF in CI, else the
  merge base with the default branch. A file Git does not track yet is new in full. Only the
  lines the change writes are judged, so a weak spot it did not write is not its debt. A
  test is a file where pytest collects tests ([tool.pytest.ini_options] testpaths, `tests`
  when none is declared); a module anywhere else is judged, whatever it is named.
  FIX IT WITH A TEST that tells the two apart -- here, a value equal to the ceiling. If the
  two cannot be told apart they are two spellings of one thing: write the line once
  (`min(value, ceiling)`). Only where neither works may a PERSON mark the line
  `# pragma: no mutate`, with `# arch-allow-no-mutation-pragmas: <why the two are
  equivalent>` on it or the line above, counted in escape-hatch-budget.json
  (`no_mutation_pragmas`). Never an agent's call. `# pragma: no mutate block`, `start` and
  `end` take a whole region out, lines later changes write included, so no marker excuses them.
  NOT JUDGED, AND NAMED IN EVERY REPORT: a function mutmut makes no mutant of -- a decorated
  one (a route handler), a method of a nested class, one defined under an `if`, `try`, `with`
  or loop. Test what it calls, where the logic belongs anyway. A changed line no mutant
  touches (a declaration, a docstring) is counted. A change with nothing else to ask about
  is "not applicable". The wording of a text is not asked about either: assert a text that
  matters. A text in a condition still is (`==` for `!=`).
  mutmut is a dev dependency (`uv add --dev "mutmut>=3.10.0,<4"`). Terp writes the one
  configuration into a scratch copy of the working tree and runs the suite there, so an
  app's own [tool.mutmut] is refused, and a test that reads a file Git ignores fails in
  the copy, as does one that reads outside the project: generate it in a fixture instead.
  To inspect source text, read paths under the terp_source_root pytest fixture. It points to
  the project root in ordinary pytest and a pristine snapshot in diff-mutation. Import app
  code normally to exercise its behaviour. A test module importing terp.arch is included
  when it requests this fixture. Legacy architecture modules still run under `terp check`.
  THE FRONTEND HALF (`frontend-diff-mutation`) asks the same of the lines a change writes
  under frontend/src (the tests vitest collects, `*.test.ts` and `*.test.tsx`, `.d.ts` files
  and what Git ignores aside), with Stryker and its vitest runner, which the template's
  frontend devDependencies carry (`npm --prefix frontend install --save-dev
  "@stryker-mutator/core@^10.1.1" "@stryker-mutator/vitest-runner@^10.1.1"` for an older
  app). Stryker makes the mutants that lie wholly within the written lines, so one that spans
  a line the change did not write is not asked about. It runs the whole vitest suite, so a
  written file no test imports is red ("no test covers it"), and a frontend with no test at
  all is red. A fault your own type check refuses needs no test where a test covers the line;
  the report counts those. Terp writes its configuration, so a Stryker configuration file of
  the app's own (frontend/stryker.config.* or stryker.conf.*, with or without a leading dot)
  is refused.
  The answer is the same: the test first, then the line written once. Only a person may add
  `// Stryker disable next-line <mutator>: <why>`, with `// terp-allow-no-mutation-pragmas:
  <why the two are equivalent>` on the line above it, counted in
  frontend/escape-hatch-budget.json (`frontend/no-mutation-pragmas`). A disable without
  `next-line` holds until a `restore` or the end of the file, so no marker excuses it.

TWO FIXTURES, ONE SEAM. A seam holds one runtime, so the last install wins - and pytest
decides "last" from the FIXTURE GRAPH, not from the order of your test's parameters. A tap
that installs a recording dispatcher after the catalog fixture must DEPEND on it:
      @pytest.fixture
      def emitted(events_runtime: None, terp_events: InstallEvents) -> list[object]:
          ...
Getting it the wrong way round is silent: the tap installs first, the catalog fixture
overwrites it, and the recorder simply records nothing.
"""
