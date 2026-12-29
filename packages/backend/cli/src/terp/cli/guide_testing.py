"""The `terp guide testing` topic."""

from terp.cli.guide_backend_calls import PARAGRAPH as CALLS
from terp.cli.guide_backend_reads import PARAGRAPH as READS
from terp.cli.guide_testing_rules import RULES

TOPIC = "\n".join(("""\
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
- A test that mounts one module, whose table a background job of another module reaches,
  mounts that other module too: create_app([module, nightly_module]).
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
""", CALLS, READS, """\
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

A SUITE THAT BUILDS ITS APP FOR EVERY TEST changes its fixtures, not its tests. Keep the
names the tests ask for, and let the plugin build the app and migrate the database once:

      @pytest.fixture
      def db_engine(terp_db_engine):       # was: create_engine + create_all or upgrade
          return terp_db_engine

      @pytest.fixture
      def app_db(terp_app):                # was: build() + the get_session override
          return terp_app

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

A PASSWORD IS HASHED ONCE IN A RUN. Argon2 is slow on purpose: a hash or a check takes
0.1 to 0.2 second of processor time. With the auth capability installed, the
`terp_passwords_hashed_once` fixture (autouse, once per session) keeps what the real hasher
answered. So a password that many tests use is hashed once per worker, and each pair of a
password and a stored hash is checked once. What a test stores is a normal hash, so never
put a cheaper hasher in place. Each hash of a password within one test is a new one, as in
a deployment, so a test sees code that hashes again. The next test gets the same ones
again; no test gets the hash that a fixture of a module or a session stored. A suite that
needs a new hash every time turns it off in the conftest.py in the PROJECT ROOT (one in
tests/ does not cover app/tests):

      @pytest.fixture(autouse=True, scope="session")
      def terp_passwords_hashed_once():
          pass                             # this suite wants a new hash every time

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
""", RULES, """\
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
  lines the change writes are judged, so a weak spot it did not write is not its debt, nor is
  an argument that stood in the call before you added yours. A test is a file where pytest
  collects tests ([tool.pytest.ini_options] testpaths, `tests` when none is declared); a
  module anywhere else is judged, whatever it is named.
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
  A test that writes files makes a folder of its own (`mkdtempSync`): the check runs several
  copies of the tests at the same time, and in one shared folder they change each other's files
  and the answer.

  SPLIT A LONG FRONTEND MUTATION CHECK IN CI. For a large change across many files, give
  each job a separate clean checkout of the same commit, with the same locked installs,
  generated client and type check as the ordinary check. Set TERP_RULES_BASE_REF to the
  full change base commit in every job. Choose one unique RUN_ID for this attempt.
  For example, run one job for each PART from 1 through 4 with its own empty directory
  outside the checkout. Run this command in each job.

      uv run terp frontend-mutation --part "$PART" --parts 4 --run-id "$RUN_ID" --results "$OUT"

  Each file stays in one part, including all its written ranges. The split balances
  nonblank lines. Each nonempty part runs the whole Vitest baseline, so small changes
  can cost more to split and a single large file still runs in one job. Require every
  job to succeed, even when a part has no files. Give the final job all the part-N.txt
  files from those jobs in one fresh directory, with no other files. In another clean
  checkout of the same commit with the same CLI and change base, run the collector.

      uv run terp frontend-mutation --collect --parts 4 --run-id "$RUN_ID" --results "$OUT"

  The collector checks that every assignment is present for this run. CI must enforce
  job success and artifact provenance. Receipts are unsigned. On retry use a fresh run ID
  and rerun every part. In GitHub Actions include both the run ID and run attempt,
  download the receipts into one directory and make the required gate run even after a
  failed job. It must fail if any required job failed, was cancelled or was skipped.
  Keep the rest of the full profile in CI. The ordinary
  `terp verify` command and release checks always run their own checks.

TWO FIXTURES, ONE SEAM. A seam holds one runtime, so the last install wins - and pytest
decides "last" from the FIXTURE GRAPH, not from the order of your test's parameters. A tap
that installs a recording dispatcher after the catalog fixture must DEPEND on it:
      @pytest.fixture
      def emitted(events_runtime: None, terp_events: InstallEvents) -> list[object]:
          ...
Getting it the wrong way round is silent: the tap installs first, the catalog fixture
overwrites it, and the recorder simply records nothing.
"""))
