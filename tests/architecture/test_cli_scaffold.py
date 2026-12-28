"""Phase 5 CLI scaffolding: ``terp new module``, ``terp api-docs``, ``terp check``.

Verifies the agent-facing authoring tools: a scaffolded module is *canonical* (passes
every architecture rule but the migration step, which `terp migrate make` completes),
the generated API contract reflects the live kernel, and `terp check` runs the gate.
"""

from __future__ import annotations

import ast
import importlib
import pathlib
import runpy
import sys

import pytest

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_CLI_SRC = _REPO_ROOT / "packages" / "backend" / "cli" / "src"
sys.path.insert(0, str(_CLI_SRC))

from terp.arch import check_app
from terp.cli import api_docs, main, new_module
from terp.cli.apidocs import _kind, _summary
from terp.cli.profiles import profile_names
from terp.cli.scaffold import _model_name, _singular, new_module_message

_MODULE = "app/modules/invoices"
_SLOTS = {
    f"{_MODULE}/{part}"
    for part in ("__init__.py", "models.py", "schemas.py", "service.py", "router.py", "module.py")
}
# The module's tests are part of what a scaffold owes (ADR 0119): a generated module used
# to be born untested, because the scaffold wrote the five production files and stopped.
_TEST_SLOTS = {"tests/invoices/__init__.py", "tests/invoices/test_invoices_module.py", "tests/invoices/test_invoices_access.py"}


def _written(paths, root: pathlib.Path) -> set[str]:
    """Paths relative to the project root — where a file landed, not just its name.

    Comparing basenames would let `__init__.py` in two different directories collapse
    into one entry, so a file written to the wrong place would still pass.
    """
    return {p.relative_to(root).as_posix() for p in paths}


def test_scaffold_patch_distinguishes_omission_from_null(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, terp_module_db,
) -> None:
    import uuid

    from fastapi.testclient import TestClient

    from terp.core import Principal, Roles, create_app

    new_module("parcels", root=tmp_path, package="patch_app", profile="role-gated")
    monkeypatch.syspath_prepend(str(tmp_path))
    spec = importlib.import_module("patch_app.modules.parcels.module").module
    (service,) = spec.services
    terp_module_db(service.model)
    admin = Principal(id=uuid.uuid4(), role=Roles.ADMIN)
    client = TestClient(create_app([spec], principal_provider=lambda: admin))
    schema = client.get("/openapi.json").json()["components"]["schemas"]["ParcelUpdate"]
    assert schema["required"] == ["version"]
    assert schema["properties"]["name"]["type"] == "string"
    assert schema["properties"]["name"]["maxLength"] == 200

    url = "/api/v1/parcels/"
    created = client.post(url, json={"name": "original"})
    assert created.status_code == 201
    row = created.json()
    path = url + row["id"]
    for invalid in (None, "x" * 201):
        response = client.patch(path, json={"version": row["version"], "name": invalid})
        assert response.status_code == 422
        assert client.get(path).json() == row
    unchanged = client.patch(path, json={"version": row["version"]}).json()
    assert unchanged["name"] == "original"
    changed = client.patch(path, json={"version": unchanged["version"], "name": "edited"})
    assert changed.json()["name"] == "edited"


def test_singularize_and_model_name() -> None:
    assert _singular("invoices") == "invoice"
    assert _singular("billing") == "billing"
    assert _model_name("invoices") == "Invoice"
    assert _model_name("billing") == "Billing"


@pytest.mark.parametrize(
    ("name", "model"),
    [("s", "S"), ("false", "FalseRecord")],
)
def test_generated_python_compiles_for_edge_names(
    tmp_path: pathlib.Path, name: str, model: str
) -> None:
    paths = new_module(name, root=tmp_path)
    for path in paths:
        compile(path.read_text(), str(path), "exec")
    models = ast.parse((tmp_path / "app" / "modules" / name / "models.py").read_text())
    assert [node.name for node in models.body if isinstance(node, ast.ClassDef)] == [model]


def test_frontend_recipe_uses_the_schema_and_route_exported_by_the_module(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from terp.core import create_app

    (tmp_path / "frontend/src/modules").mkdir(parents=True)
    new_module("purchase_orders", root=tmp_path, package="recipe_app")
    monkeypatch.syspath_prepend(str(tmp_path))
    spec = importlib.import_module("recipe_app.modules.purchase_orders.module").module
    api = create_app([spec]).openapi()
    route = api["paths"]["/api/v1/purchase_orders/"]["post"]
    assert route["operationId"].startswith("create_purchase_order_")
    read_ref = route["responses"]["201"]["content"]["application/json"]["schema"]["$ref"]
    assert read_ref == "#/components/schemas/PurchaseOrderRead"
    view = (tmp_path / "frontend/src/modules/purchase_orders/PurchaseOrdersList.tsx").read_text()
    assert 'list: async () => unwrap(await client.GET("/api/v1/purchase_orders/", {})),' in view
    assert f'components["schemas"]["{read_ref.split("/")[-1]}"]' in view


def test_new_module_writes_the_canonical_slots_and_the_test_package(
    tmp_path: pathlib.Path,
) -> None:
    paths = new_module("invoices", root=tmp_path)
    assert _written(paths, tmp_path) == _SLOTS | _TEST_SLOTS
    module = tmp_path / "app" / "modules" / "invoices"
    assert (module / "models.py").read_text().count("class Invoice(BaseTable") == 1
    assert "ModuleSpec" in (module / "module.py").read_text()


def test_new_module_never_clobbers_a_test_someone_already_wrote(
    tmp_path: pathlib.Path,
) -> None:
    """Scaffolding into a project that already has tests for that name leaves them alone.

    The module directory is refused outright if it exists, but the test package is not
    the module's to own: someone may have written the tests first, or deleted a module
    and kept them. Overwriting there would destroy work the scaffold did not create.
    """
    mine = "def test_mine() -> None:\n    assert my_thing() == 1\n"
    existing = tmp_path / "tests" / "invoices" / "test_invoices_module.py"
    existing.parent.mkdir(parents=True)
    existing.write_text(mine, encoding="utf-8")

    paths = new_module("invoices", root=tmp_path)

    assert existing.read_text(encoding="utf-8") == mine
    assert existing not in paths, "an untouched file must not be reported as created"


def test_new_module_emits_frontend_when_app_present(tmp_path: pathlib.Path) -> None:
    # A frontend app is detected by frontend/src/modules; the module then spans both stacks.
    (tmp_path / "frontend" / "src" / "modules").mkdir(parents=True)
    paths = new_module("invoices", root=tmp_path)
    assert _written(paths, tmp_path) == _SLOTS | _TEST_SLOTS | {
        "frontend/src/modules/invoices/module.tsx",
        "frontend/src/modules/invoices/module.test.tsx",
        "frontend/src/modules/invoices/title.ts",
        "frontend/src/modules/invoices/InvoicesList.tsx",
        "frontend/src/modules/invoices/InvoicesList.test.tsx",
        "frontend/src/modules/invoices/useInvoicesEditor.ts",
        "frontend/src/modules/invoices/InvoicesCreateForm.tsx",
        "frontend/src/modules/invoices/InvoicesCreateForm.test.tsx",
    }
    frontend = tmp_path / "frontend" / "src" / "modules" / "invoices"
    assert "defineModuleManifest" in (frontend / "module.tsx").read_text()
    assert 'name: "invoices"' in (frontend / "module.tsx").read_text()
    view = (frontend / "InvoicesList.tsx").read_text()
    assert "export function InvoicesList" in view
    # The starter view composes the shared ResourceList + useResource primitives (the blessed
    # pattern, so a scaffolded module matches the reference example) ...
    assert "ResourceList" in view
    assert "useResource" in view
    # ... framed by a page archetype (in development buildAppRouter refuses a routed view without one) ...
    assert "OverviewPage" in view
    # ... and documents the typed-client pattern for the app's own endpoints.
    assert "useTerpClient<paths>()" in view

    # The view arrives with its first test, for the same reason the backend module
    # arrives with a test package (ADR 0119): a module whose default shape has no test
    # owes a debt nobody mentioned. It asserts both sides of the empty state -- the
    # settled message present AND no rows -- so wiring a real endpoint makes it fail honestly
    # rather than keep passing against a list that never filled.
    spec = (frontend / "InvoicesList.test.tsx").read_text()
    assert "import { InvoicesList } from \"./InvoicesList\";" in spec
    assert "findByText(DEFAULT_STRINGS.emptyList)" in spec
    assert "resource-list-items" in spec
    assert 'queryByRole("alert")' in spec
    # Every line the module writes is one its tests hold, or `frontend-diff-mutation` is red on
    # the change that adds it (ADR 0232). The acceptance job measures that with Stryker.
    assert 'findByText("First")' in spec
    declared = (frontend / "module.test.tsx").read_text()
    assert 'routes: [{ path: "/invoices", view: "InvoicesList" }],' in declared
    assert 'expect(moduleTitle.id).toBe("invoices.title");' in declared
    assert "expect(moduleTitle.message).toMatch(/\\S/);" in declared


@pytest.mark.parametrize("profile", profile_names())
def test_a_new_list_asks_what_the_policy_of_its_module_asks(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, profile: str
) -> None:
    from terp.core import ADMIN, EDITOR

    (tmp_path / "frontend/src/modules").mkdir(parents=True)
    # A name of its own for each profile: the tables of all of them share one metadata.
    name = f"{profile.replace('-', '_')}_papers"
    new_module(name, root=tmp_path, package="list_app", profile=profile)
    monkeypatch.syspath_prepend(str(tmp_path))
    for loaded in [key for key in sys.modules if key.split(".")[0] == "list_app"]:
        monkeypatch.delitem(sys.modules, loaded)
    policy = importlib.import_module(f"list_app.modules.{name}.module").module.policy
    asked = {EDITOR.rank: "", ADMIN.rank: ' action="admin"'}[policy.write_requirement.min_rank]
    (view,) = (tmp_path / "frontend/src/modules" / name).glob("*List.tsx")
    assert f'<ResourceList module="{name}"{asked}\n' in view.read_text()


def test_every_list_of_the_example_app_names_its_module() -> None:
    modules = _REPO_ROOT / "apps/example/frontend/src/modules"
    lists = {
        path.relative_to(modules).as_posix(): path.read_text(encoding="utf-8")
        for path in modules.glob("*/*.tsx")
        if "<ResourceList" in path.read_text(encoding="utf-8")
    }
    assert len(lists) == 4
    unnamed = [name for name, source in lists.items() if f'module="{name.split("/")[0]}"' not in source]
    assert not unnamed


def test_new_module_skips_frontend_without_app(tmp_path: pathlib.Path) -> None:
    paths = new_module("invoices", root=tmp_path)
    assert _written(paths, tmp_path) == _SLOTS | _TEST_SLOTS
    assert not any(p.suffix == ".tsx" for p in paths)


def test_new_module_no_frontend_flag_skips_frontend(tmp_path: pathlib.Path) -> None:
    (tmp_path / "frontend" / "src" / "modules").mkdir(parents=True)
    paths = new_module("invoices", root=tmp_path, frontend=False)
    assert not any(p.suffix == ".tsx" for p in paths)
    assert "npm --prefix frontend test" not in new_module_message("invoices", paths)


def test_new_module_message_mentions_openapi_when_frontend(tmp_path: pathlib.Path) -> None:
    (tmp_path / "frontend" / "src" / "modules").mkdir(parents=True)
    paths = new_module("invoices", root=tmp_path)
    message = new_module_message("invoices", paths)
    assert "invoices.title in frontend/i18n.json" in message
    assert "terp openapi" in message
    # Both halves of the codegen pipeline: exporting the contract alone leaves
    # the typed client stale — the npm generate step must be taught too.
    assert "npm --prefix frontend run generate" in message
    assert "npm --prefix frontend test -- src/modules/invoices/" in message
    assert "/api/v1/invoices/" in message


def test_new_module_refuses_existing_frontend_module(tmp_path: pathlib.Path) -> None:
    (tmp_path / "frontend" / "src" / "modules" / "invoices").mkdir(parents=True)
    with pytest.raises(SystemExit):
        new_module("invoices", root=tmp_path)


def test_scaffold_passes_every_rule_but_migrations(tmp_path: pathlib.Path) -> None:
    new_module("invoices", root=tmp_path)
    violations = check_app(tmp_path, package="app")
    # The only outstanding item is the first migration (run `terp migrate make`).
    assert {v.rule for v in violations} == {"tables_have_migrations"}


def test_scaffold_modules_import_and_build_an_app(tmp_path: pathlib.Path) -> None:
    # The scaffold is runnable, not just lint-clean: every slot imports and the
    # ModuleSpec mounts under create_app (catches a stray expression in a template).
    # A unique package avoids clashing with the example app's `app` on sys.path.
    new_module("invoices", root=tmp_path, package="genapp")
    sys.path.insert(0, str(tmp_path))
    try:
        for slot in ("models", "schemas", "service", "router", "module"):
            importlib.import_module(f"genapp.modules.invoices.{slot}")
        from terp.core import create_app

        spec = importlib.import_module("genapp.modules.invoices.module").module
        assert create_app([spec]) is not None
    finally:
        sys.path.remove(str(tmp_path))
        for name in [m for m in sys.modules if m.startswith("genapp")]:
            del sys.modules[name]


@pytest.mark.parametrize(
    ("recorded", "chosen", "expression"),
    [
        (None, None, "decisions=Decisions()"),  # the framework's default (ADR 0233 decision 9)
        ("selective", None, "decisions=Decisions.selective()"),  # the project's level reaches it
        ("selective", "declaration-first", "decisions=Decisions()"),  # an explicit choice wins
        (None, "code-only", "decisions=Decisions.code_only()"),
    ],
)
def test_the_manifest_records_the_modules_decision_level(
    tmp_path: pathlib.Path, recorded: str | None, chosen: str | None, expression: str
) -> None:
    if recorded:
        (tmp_path / "pyproject.toml").write_text(f'[tool.terp]\ndecisions = "{recorded}"\n')
    main(["new", "module", "billing", "--root", str(tmp_path), *(["--decisions", chosen] if chosen else [])])
    manifest = (tmp_path / "app/modules/billing/module.py").read_text()
    assert expression in manifest and "from terp.core import Decisions, ModuleSpec, Policy" in manifest
    comment = manifest.split("services=(BillingService,),\n", 1)[1].split("    decisions=", 1)[0].splitlines()
    assert all(line.startswith("    # ") for line in comment)
    if expression == "decisions=Decisions()":
        assert len(comment) == 1 and "id of each rule in models.py" in comment[0] and "Custom(...)" in comment[0]
    router = (tmp_path / "app/modules/billing/router.py").read_text()
    access_test = "tests/billing/test_billing_access.py"
    assert access_test in router and (tmp_path / access_test).is_file()
    assert {v.rule for v in check_app(tmp_path, package="app")} == {"tables_have_migrations"}


def _said_in_models(root: pathlib.Path, name: str) -> list[str]:
    """What the generated table says below its one field."""
    source = (root / "app/modules" / name / "models.py").read_text(encoding="utf-8")
    return source.split("    name: str = Field(max_length=200, index=True)\n", 1)[1].splitlines()


@pytest.mark.parametrize("profile", profile_names())
@pytest.mark.parametrize("level", ["declaration-first", "selective", "code-only"])
def test_a_new_module_says_where_a_rule_goes_where_it_is_written(
    tmp_path: pathlib.Path, level: str, profile: str
) -> None:
    """The table shows a rule and the service sends its author there, unless the tables declare none."""
    new_module("invoices", root=tmp_path, profile=profile, decisions=level)
    service = (tmp_path / "app/modules/invoices/service.py").read_text(encoding="utf-8")
    beside = service.split("    model = Invoice\n", 1)[1].splitlines()
    comment = _said_in_models(tmp_path, "invoices")
    if level == "code-only":
        assert (comment, beside) == ([], [])
    else:
        assert beside == [
            "    # A rule about one row goes on its table in models.py, so that every write keeps it",
            "    # (terp guide business-rules). A rule about other rows, or about today, goes here",
            "    # (terp guide service).",
        ]
        assert 0 < len(comment) <= 4 and all(line.startswith("    # ") for line in comment)
        said = "\n".join(comment)
        assert "terp guide business-rules" in said
        # Only a set that names its rules has a place for the id.
        assert ("module.py" in said) == (level == "declaration-first")
    assert {v.rule for v in check_app(tmp_path, package="app")} == {"tables_have_migrations"}


@pytest.mark.parametrize("profile", profile_names())
def test_the_rule_a_new_table_shows_works_once_its_marks_are_gone(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, profile: str
) -> None:
    from terp.core import create_app, declared_rules

    name = f"{profile.replace('-', '_')}_notes"
    package = f"ruleapp_{profile.replace('-', '')}"
    new_module(name, root=tmp_path, package=package, profile=profile)
    module = tmp_path / package / "modules" / name
    models = (module / "models.py").read_text(encoding="utf-8")
    assert "    # rules: ClassVar[Rules] = Rules(\n" in models, "the new table shows no rule"
    before, shown = models.split("    # rules: ", 1)
    rule = "    rules: " + shown.replace("\n    # ", "\n    ")
    (module / "models.py").write_text(
        before.replace("from terp.core import BaseTable, ", "from terp.core import BaseTable, Invariant, Rules, col, ")
        + rule,
        encoding="utf-8",
    )
    manifest = (module / "module.py").read_text(encoding="utf-8")
    (module / "module.py").write_text(manifest.replace("Decisions(),", f'Decisions("{name}.name"),'), encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    spec = importlib.import_module(f"{package}.modules.{name}.module").module
    assert create_app([spec]) is not None  # each rule the table declares is named, and nothing else is
    (service,) = spec.services
    (declared,) = declared_rules(service.model)
    assert declared["id"] == f"{name}.name"


def test_an_unreadable_project_level_refuses_before_writing(tmp_path: pathlib.Path) -> None:
    (tmp_path / "pyproject.toml").write_text('[tool.terp]\ndecisions = "all"\n')
    with pytest.raises(SystemExit, match=r"cannot scaffold 'billing': \[tool.terp\] decisions is 'all'"):
        new_module("billing", root=tmp_path)
    assert not (tmp_path / "app").exists()


def test_new_module_refuses_overwrite(tmp_path: pathlib.Path) -> None:
    new_module("invoices", root=tmp_path)
    with pytest.raises(SystemExit):
        new_module("invoices", root=tmp_path)


@pytest.mark.parametrize("profile", profile_names())
def test_every_profile_scaffold_passes_the_gate(
    tmp_path: pathlib.Path, profile: str
) -> None:
    # A profile is a preset over existing primitives: whichever the user picks,
    # the output stays canonical — only the first migration remains outstanding.
    new_module("invoices", root=tmp_path, profile=profile)
    violations = check_app(tmp_path, package="app")
    assert {v.rule for v in violations} == {"tables_have_migrations"}


@pytest.mark.parametrize(
    ("profile", "name", "mixins", "service_base", "row_access"),
    [
        ("shared", "test_clients", set(), "BaseService", "shared"),
        ("role-gated", "widgetsrolegated", set(), "BaseService", "shared"),
        ("owner-private", "widgetsownerprivate", {"OwnedMixin"}, "BaseService", "owner"),
        ("tenant-private", "middlewares", {"TenantScopedMixin"}, "TenantScopedService", "shared"),
        ("tenant-owner", "principals", {"OwnedMixin", "TenantScopedMixin"}, "TenantScopedService", "owner"),
        ("owner-writes", "bookings", {"OwnedMixin"}, "BaseService", "owner_writes"),
        ("tenant-owner-writes", "tenant_middlewares", {"OwnedMixin", "TenantScopedMixin"},
         "TenantScopedService", "owner_writes"),
    ],
)
def test_profile_scaffolds_compile_to_the_declared_primitives(
    tmp_path: pathlib.Path, profile: str, name: str, mixins: set[str], service_base: str, row_access: str,
    terp_module_db,
) -> None:
    # Each profile must mount, enforce its contract, and run its generated HTTP test even
    # when the table class shares a name with TestClient, Middleware or Principal.
    package = f"genapp_{profile.replace('-', '')}"
    new_module(name, root=tmp_path, package=package, profile=profile)
    sys.path.insert(0, str(tmp_path))
    try:
        from terp.core import create_app

        spec = importlib.import_module(f"{package}.modules.{name}.module").module
        assert create_app([spec]) is not None
        generated = runpy.run_path(str(tmp_path / "tests" / name / f"test_{name}_access.py"))
        generated["test_access_through_the_module_routes"](terp_module_db)
        (service,) = spec.services
        model_mro = {klass.__name__ for klass in service.model.__mro__}
        assert model_mro & {"OwnedMixin", "TenantScopedMixin"} == mixins
        assert service_base in {klass.__name__ for klass in service.__mro__}
        # The table says who sees its rows, in the form its profile means (ADR 0238): an
        # owner table reads only the owner's rows, and a wider one says why in a sentence
        # the profile wrote, not a placeholder left for someone to fill in.
        declared = service.model.row_access
        assert declared.kind == row_access and declared.seen_by is None
        if row_access == "owner":
            assert declared.reason is None
        else:
            assert declared.reason.startswith(f"scaffolded with the {profile} profile: ")
            assert "every row" in declared.reason
    finally:
        sys.path.remove(str(tmp_path))
        for module_name in [m for m in sys.modules if m.startswith(package)]:
            del sys.modules[module_name]


@pytest.mark.parametrize(("rows", "scope", "profile"), [
    ("owner", "tenant", "tenant-owner"),
    ("owner", "application", "owner-private"),
    ("owner-writes", "tenant", "tenant-owner-writes"),
    ("owner-writes", "application", "owner-writes"),
    ("shared", "tenant", "tenant-private"),
    ("shared", "application", "shared"),
])
def test_row_choices_generate_the_named_profile(
    tmp_path: pathlib.Path, rows: str, scope: str, profile: str
) -> None:
    actual, expected = tmp_path / "chosen", tmp_path / "named"
    main(["new", "module", "invoices", "--root", str(actual),
          "--row-access", rows, "--tenant-scope", scope])
    paths = new_module("invoices", root=expected, profile=profile)
    assert {p.relative_to(actual) for p in actual.rglob("*") if p.is_file()} == {
        p.relative_to(expected) for p in paths
    }
    for path in paths:
        assert (actual / path.relative_to(expected)).read_bytes() == path.read_bytes()


@pytest.mark.parametrize("options", [
    ["--row-access", "owner"],
    ["--tenant-scope", "tenant"],
    ["--profile", "shared", "--row-access", "owner", "--tenant-scope", "tenant"],
])
def test_ambiguous_access_choices_fail_before_scaffolding(tmp_path: pathlib.Path, options: list[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["new", "module", "invoices", "--root", str(tmp_path), *options])
    assert exc.value.code == 2
    assert list(tmp_path.iterdir()) == []


def test_role_gated_profile_writes_the_admin_policy(tmp_path: pathlib.Path) -> None:
    new_module("invoices", root=tmp_path, profile="role-gated")
    module_py = (tmp_path / "app" / "modules" / "invoices" / "module.py").read_text()
    assert "Policy(read=VIEWER, write=ADMIN)" in module_py


def test_tenant_profile_message_teaches_the_tenancy_wiring(
    tmp_path: pathlib.Path,
) -> None:
    paths = new_module("invoices", root=tmp_path, profile="tenant-private")
    message = new_module_message("invoices", paths, profile="tenant-private")
    assert "create_app(..., tenancy=Memberships(identity))" in message
    assert "tenancy=PER_TENANT," in (tmp_path / "app/modules/invoices/module.py").read_text(encoding="utf-8")
    assert "terp guide tenancy" in message
    # The table's reason says what tenancy does for it: one literal, however it is wrapped.
    models = ast.parse((tmp_path / "app/modules/invoices/models.py").read_text(encoding="utf-8"))
    (reason,) = [
        node.value
        for node in ast.walk(models)
        if isinstance(node, ast.Constant) and str(node.value).startswith("scaffolded with")
    ]
    assert "tenancy keeps other tenants' rows out" in reason


@pytest.mark.parametrize("profile", profile_names())
def test_every_profile_message_says_the_row_access_it_wrote(
    tmp_path: pathlib.Path, profile: str
) -> None:
    # The next-steps note names the answer the table now gives, and where to change it; the
    # old note told an owner-private author to register a read filter the kernel now applies.
    paths = new_module("invoices", root=tmp_path, profile=profile)
    message = new_module_message("invoices", paths, profile=profile)
    models = (tmp_path / "app" / "modules" / "invoices" / "models.py").read_text(encoding="utf-8")
    (expected,) = [
        form
        for form in ("RowAccess.owner()", "RowAccess.owner_writes(", "RowAccess.shared(")
        if form in models
    ]
    assert expected.rstrip("(") in message
    assert "terp guide ownership" in message
    assert "scope predicate" not in message


_OWNED = {"core_model_mixins": ("OwnedMixin",)}


@pytest.mark.parametrize(("fields", "refusal"), [
    ({**_OWNED, "row_access": "shared", "reason": "everyone"}, "need OwnedMixin"),
    ({"row_access": "owner"}, "need OwnedMixin"),
    ({"row_access": "owner_writes", "reason": "everyone reads"}, "need OwnedMixin"),
    ({"row_access": "shared"}, "give a reason"),
    ({**_OWNED, "row_access": "owner_writes"}, "give a reason"),
    ({**_OWNED, "row_access": "owner", "reason": "everyone"}, "give a reason"),
])
def test_a_profile_cannot_contradict_its_own_traits(fields: dict[str, object], refusal: str) -> None:
    from terp.cli.profiles import ModuleProfile

    with pytest.raises(ValueError, match=refusal):
        ModuleProfile(name="contradicts", summary="", policy_imports=(), policy_expr="", **fields)


def test_unknown_profile_fails_closed(tmp_path: pathlib.Path) -> None:
    with pytest.raises(SystemExit):
        new_module("invoices", root=tmp_path, profile="wide-open")


def test_new_module_rejects_bad_name(tmp_path: pathlib.Path) -> None:
    with pytest.raises(SystemExit):
        new_module("1bad", root=tmp_path)
    with pytest.raises(SystemExit):
        new_module("class", root=tmp_path)


def test_new_module_message_lists_next_steps() -> None:
    msg = new_module_message("invoices", [pathlib.Path("a"), pathlib.Path("b")])
    assert "terp migrate make invoices" in msg
    assert "terp guide business-rules" in msg
    assert "2 files" in msg


def test_cli_new_module_prints_summary(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["new", "module", "billing", "--root", str(tmp_path)])
    assert (tmp_path / "app" / "modules" / "billing" / "service.py").exists()
    assert "Scaffolded module 'billing'" in capsys.readouterr().out


def test_cli_next_steps_follow_the_project_and_package(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "escape-hatch-budget.json").write_text("{}")
    (tmp_path / "authz-surface.json").write_text("{}")
    main(["new", "module", "orders", "--root", str(tmp_path), "--package", "warehouse"])
    message = capsys.readouterr().out
    assert (tmp_path / "warehouse/modules/orders/module.py").is_file()
    assert "warehouse/main.py" in message
    assert "from warehouse.modules.orders.module import module" in message
    assert "terp migrate make orders --app-root warehouse --package warehouse" in message
    assert "terp openapi --app warehouse.main:app" in message
    assert "terp check --package warehouse --budget escape-hatch-budget.json" in message
    assert "terp inspect access --app warehouse.main:app --format surface > authz-surface.json" in message
    assert "npm --prefix" not in message


@pytest.mark.parametrize("package", ["invalid-folder", "company.api", "class"])
def test_new_module_refuses_an_unimportable_package_before_writing(
    tmp_path: pathlib.Path, package: str
) -> None:
    with pytest.raises(SystemExit, match="Python import package"):
        new_module("orders", root=tmp_path, package=package)
    assert list(tmp_path.iterdir()) == []


def test_api_docs_generate_contract(tmp_path: pathlib.Path) -> None:
    paths = api_docs(tmp_path)
    md = (tmp_path / "platform-api.md").read_text()
    pyi = (tmp_path / "terp_core.pyi").read_text()
    assert {p.name for p in paths} == {"platform-api.md", "terp_core.pyi"}
    assert "class BaseService: ..." in pyi
    assert "def create_app" in pyi
    # The stub carries the *real* signature, not a content-free `(*args, **kwargs)`.
    assert "(*args: Any, **kwargs: Any)" not in pyi
    assert "def create_app(" in pyi
    assert "BaseService" in md
    # The stub must be valid Python (parseable) — a real type-checkable contract.
    ast.parse(pyi)


def test_apidocs_kind_and_summary() -> None:
    assert _kind(int) == "class"
    assert _kind(api_docs) == "function"
    assert _kind(7) == "value"
    assert _summary(lambda: None) == ""  # no docstring -> empty headline


def test_cli_api_docs_writes_files(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["api-docs", "--out", str(tmp_path)])
    assert "wrote" in capsys.readouterr().out


def test_cli_check_passes_on_the_example_app(capsys: pytest.CaptureFixture[str]) -> None:
    example = _REPO_ROOT / "apps" / "example"
    main(["check", "--root", str(example), "--budget", str(example / "escape-hatch-budget.json")])
    assert "clean" in capsys.readouterr().out
