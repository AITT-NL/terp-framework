"""``terp inspect access`` — the Access Graph (module / endpoint / data layers).

Proves the three-layer contract the Studio visualizes: module policy, per-endpoint
effective requirement, and the data layer's row-visibility / write-authority traits,
combined into one stable JSON document (plus a human text rendering). The example
app is the fixture: journals (OwnedMixin), projects (TenantScopedMixin), notes
(plain BaseService), tasks (SoftDeleteMixin).
"""

from __future__ import annotations

import json
import pathlib
import sys

import pytest

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_CLI_SRC = _REPO_ROOT / "packages" / "backend" / "cli" / "src"
sys.path.insert(0, str(_CLI_SRC))

from terp.cli import inspect_access, main
from terp.cli.access import build_access_graph, render_access, render_access_graph

_MODULES = (
    "app.modules.journals.module:module",
    "app.modules.notes.module:module",
    "app.modules.projects.module:module",
    "app.modules.tasks.module:module",
)


def _with_example_on_path(call):
    example_root = _REPO_ROOT / "apps" / "example"
    sys.path.insert(0, str(example_root))
    try:
        return call()
    finally:
        sys.path.remove(str(example_root))


def _graph() -> dict:
    return json.loads(
        _with_example_on_path(
            lambda: inspect_access(
                "control_plane:control_plane", modules=_MODULES, fmt="json"
            )
        )
    )


def _module(graph: dict, name: str) -> dict:
    return next(m for m in graph["modules"] if m["name"] == name)


def test_access_graph_json_contract_top_level() -> None:
    graph = _graph()
    assert set(graph) == {
        "roles",
        "permissions",
        "administrator",
        "platform",
        "modules",
        "scope_predicates",
        "object_authz_predicates",
        "kernel_routes",
        "omitted_routes",
        "undeclared_subscribers",
    }
    assert [role["name"] for role in graph["roles"]] == ["viewer", "editor", "admin"]
    assert [role["rank"] for role in graph["roles"]] == [10, 20, 30]
    assert [m["name"] for m in graph["modules"]] == sorted(m["name"] for m in graph["modules"])


def test_access_graph_endpoint_layer_maps_verbs_to_requirements() -> None:
    graph = _graph()
    notes = _module(graph, "notes")
    assert notes["prefix"] == "/api/v1/notes"
    assert notes["policy"] == {
        "public": False,
        "authenticated": True,
        "read": "role:viewer",
        "write": "role:editor",
    }
    by_key = {
        (endpoint["path"], method): endpoint
        for endpoint in notes["endpoints"]
        for method in endpoint["methods"]
    }
    # `requirement` is what distinguishes these two, and it is the only thing that
    # ever did: the guard picks the read or the write requirement by method, so the
    # same path under GET and POST resolves to different authority. There is no
    # read/write field to assert — it was computed from `methods`, which is asserted
    # right here in the key, so it restated what the reader already had.
    listing = by_key[("/api/v1/notes/", "GET")]
    assert listing["requirement"] == "role:viewer"
    creating = by_key[("/api/v1/notes/", "POST")]
    assert creating["requirement"] == "role:editor"
    assert creating["extra_permissions"] == []
    assert "kind" not in listing and "kind" not in creating, (
        "the method-derived read/write field is gone; nothing reads it and it only "
        "ever repeated `methods`"
    )


def test_access_graph_data_layer_reports_owner_trait_and_warning() -> None:
    journals = _module(_graph(), "journals")
    (model,) = journals["models"]
    assert model["model"] == "Journal"
    assert model["traits"]["owned"] is True
    assert model["traits"]["tenant_scoped"] is False
    assert "owner" in model["write_authority"]
    # The honest gap: journals declares RowAccess.owner_writes, so OwnedMixin is the write
    # gate only and every admitted caller reads every row — the graph must say so.
    assert any("writes only" in warning for warning in journals["warnings"])
    assert "owner" not in model["read_scope"]


def test_access_graph_data_layer_reads_what_each_table_declared() -> None:
    """The read scope and the warnings follow the table's own RowAccess, not its traits alone.

    An owner table is read-scoped to its owner (and says which role reads every row), so it
    carries no "writes only" warning; a table that declares nothing is named as the one
    create_app refuses. Stand-in models keep the global metadata untouched: the graph reads
    only the declaration and the table's name.
    """
    from types import SimpleNamespace

    from fastapi import APIRouter

    from terp.core import ControlPlane, ModuleSpec, PermissionModel, Policy, Roles, RowAccess

    def _service(name: str, **attrs: object) -> type:
        table = SimpleNamespace(fullname=name.lower())
        model = type(name, (), {"__tablename__": name.lower(), "__table__": table, **attrs})
        return type(f"{name}Service", (), {"model": model})

    spec = ModuleSpec(
        name="ledger",
        router=APIRouter(),
        policy=Policy.default(),
        services=(
            _service("Claim", row_access=RowAccess.owner()),
            _service("Receipt", row_access=RowAccess.owner(seen_by=Roles.ADMIN)),
            _service("Draft"),
        ),
    )
    (module,) = build_access_graph(ControlPlane(permissions=PermissionModel()), [spec])["modules"]
    scopes = {model["model"]: model["read_scope"] for model in module["models"]}
    assert scopes == {
        "Claim": ["owner"],
        "Receipt": ["owner (all rows from admin)"],
        "Draft": [],
    }
    assert not any("writes only" in warning for warning in module["warnings"])
    (undeclared,) = [w for w in module["warnings"] if "declares no row access" in w]
    assert undeclared.startswith("Draft: ")
    assert "terp guide ownership" in undeclared


def test_access_graph_data_layer_reports_tenant_trait() -> None:
    projects = _module(_graph(), "projects")
    (model,) = projects["models"]
    assert model["traits"]["tenant_scoped"] is True
    assert "tenant" in model["read_scope"]
    assert "tenant-context" in model["write_authority"]


def test_access_graph_reports_registered_predicates_by_name() -> None:
    graph = _graph()
    assert any(
        "_journal_visibility_predicate" in name for name in graph["scope_predicates"]
    )
    assert any("tenancy" in name for name in graph["scope_predicates"])


def test_access_graph_warns_when_module_declares_no_services() -> None:
    from fastapi import APIRouter

    from terp.core import ControlPlane, ModuleSpec, PermissionModel, Policy

    router = APIRouter()

    @router.get("/")
    def listing() -> dict:  # never called
        return {}

    spec = ModuleSpec(name="widgets", router=router, policy=Policy.default())
    graph = build_access_graph(
        ControlPlane(permissions=PermissionModel()), [spec]
    )
    (module,) = graph["modules"]
    assert any("not visualizable" in warning for warning in module["warnings"])


def test_access_graph_marks_route_level_permission_dependencies() -> None:
    from fastapi import APIRouter, Depends

    from terp.capabilities.access import require_permission
    from terp.core import (
        ControlPlane,
        EDITOR,
        ModuleSpec,
        ModuleAccess,
        Permission,
        PermissionModel,
        Policy,
    )

    approve = Permission(
        "widgets.approve", min_role=EDITOR, label="Approve a widget for release"
    )
    # Declared without a label, to pin the null branch: a viewer must be able to tell an
    # unlabelled permission from a missing key, which is why the projection emits null
    # rather than omitting the field.
    retire = Permission("widgets.retire", min_role=EDITOR)
    router = APIRouter()

    @router.post("/approve", dependencies=[Depends(require_permission(approve))])
    def approve_widget() -> dict:  # never called
        return {}

    spec = ModuleSpec(
        name="widgets",
        router=router,
        policy=Policy.default(),
        permissions=(approve,),
        access=ModuleAccess(label="Widgets", assignable=True),
    )
    graph = build_access_graph(
        ControlPlane(permissions=PermissionModel(permissions=(approve, retire))), [spec]
    )
    assert graph["permissions"] == [
        {
            "name": "widgets.approve",
            "min_role": "editor",
            "held_from": None,
            "label": "Approve a widget for release",
        },
        {"name": "widgets.retire", "min_role": "editor", "held_from": None, "label": None},
    ]
    # The module edge, so a permission editor can put the row under `widgets` rather than
    # inferring ownership from the dotted prefix. `retire` is declared but unclaimed, which
    # is what makes this an assertion about the claim and not about the catalog.
    assert graph["modules"][0]["permissions"] == ["widgets.approve"]
    # And whether the module takes part at all, with the text a pane renders.
    assert graph["modules"][0]["access"] == {
        "assignable": True,
        "label": "Widgets",
        "platform_reason": None,
    }
    (module,) = graph["modules"]
    (endpoint,) = module["endpoints"]
    assert endpoint["extra_permissions"] == ["widgets.approve"]
    # And the per-rung outcome folds that route-level requirement in. The module `Policy`
    # here is `Policy.default()`, so an editor clears the write tier — but the route also
    # carries `require_permission`, and a view has no subject, so no rung may be reported
    # as plainly allowed. Reporting `allowed` would be the pane disagreeing with the gate.
    assert endpoint["by_role"] == [
        {"role": "viewer", "allowed": False, "reason": "rank"},
        {"role": "editor", "allowed": False, "reason": "grant"},
        {"role": "admin", "allowed": False, "reason": "grant"},
    ]


def test_the_model_reports_a_websocket_route_and_leaves_nesting_to_the_reconciliation() -> None:
    """A WebSocket is guarded by the module policy, so the projection has to report it.

    Found by review, along with a nesting claim that turned out to be right about the symptom
    and wrong about the fix — see the assertion below.

    The WebSocket half is the part that *is* fixed: an `isinstance(route, APIRoute)` filter
    dropped every `APIWebSocketRoute`, though the same module policy guards it. It is gated at
    the write tier, because that is what the guard does with a connection that has no HTTP
    method after the upgrade.
    """
    from fastapi import APIRouter, WebSocket

    from terp.core import ControlPlane, ModuleSpec, Policy
    from terp.core.authz import build_access_model

    child = APIRouter()

    @child.get("/nested-leaf", response_model=str)
    def leaf() -> str:  # never called
        return "x"

    parent = APIRouter()
    parent.include_router(child)

    @parent.get("/top", response_model=str)
    def top() -> str:  # never called
        return "x"

    @parent.websocket("/live")
    async def live(ws: WebSocket) -> None:  # never called
        return None

    model = build_access_model(
        ControlPlane(), [ModuleSpec(name="m", router=parent, policy=Policy.default())]
    )
    (module,) = model["modules"]
    # The nested route is deliberately absent, not forgotten: `include_router` keeps the child
    # as a wrapper carrying no prefix, so a descent recovers the routes but not the paths they
    # are served under — it reported `/api/v1/m/nested-leaf` for a route served under whatever
    # prefix the parent gave it. A view naming a path that does not exist is worse than one
    # that omits it, so coverage is asserted where it can be truthful: the audit graph
    # reconciles against `app.openapi()` and alarms on anything uncovered.
    assert [endpoint["path"] for endpoint in module["endpoints"]] == [
        "/api/v1/m/live",
        "/api/v1/m/top",
    ]

    websocket = next(e for e in module["endpoints"] if e["path"].endswith("/live"))
    assert websocket["methods"] == []
    assert websocket["requirement"] == "role:editor"
    assert [row["allowed"] for row in websocket["by_role"]] == [False, True, True]


def test_the_projection_sees_a_permission_declared_in_the_endpoint_signature() -> None:
    """The other half of the same evasion: a view that cannot see a requirement reports it away.

    `route.dependencies` holds only the route-decorator form, so a `require_permission` in the
    endpoint signature was invisible here and every rung came back plainly `allowed` — on a
    route where an ungranted caller gets a 403. Found by review.
    """
    from fastapi import APIRouter, Depends

    from terp.core import VIEWER, ControlPlane, ModuleSpec, Permission, PermissionModel, Policy
    from terp.core.authz import build_access_model

    from terp.capabilities.access import require_permission

    act = Permission("widgets.act", min_role=VIEWER, label="Act on a widget")
    router = APIRouter()

    @router.post("/act", response_model=str)
    def do_act(_: None = Depends(require_permission(act))) -> str:
        return "ok"

    model = build_access_model(
        ControlPlane(permissions=PermissionModel(permissions=(act,))),
        [ModuleSpec(name="gated", router=router, permissions=(act,), policy=Policy.default())],
    )
    (endpoint,) = model["modules"][0]["endpoints"]
    assert endpoint["extra_permissions"] == ["widgets.act"]
    assert [row["reason"] for row in endpoint["by_role"]] == ["rank", "grant", "grant"]


def test_a_public_route_gated_by_a_grant_is_not_reported_as_allowed() -> None:
    """`Policy.public_write` + `require_permission` is the documented grant-not-tier pattern.

    The example app's own gated fixture uses it, justified as "gated by a fine-grained grant,
    not a role". For such a route the module guard admits everyone while the route-level
    dependency still answers 401 unauthenticated and 403 ungranted — so reporting the rungs as
    `allowed` was the pane disagreeing with the gate, inside the one function written to stop
    that. Found by review; the fold had excluded public policies.
    """
    from fastapi import APIRouter, Depends

    from terp.core import (
        VIEWER,
        ControlPlane,
        ModuleSpec,
        Permission,
        PermissionModel,
        Policy,
    )
    from terp.core.authz import build_access_model

    from terp.capabilities.access import require_permission

    act = Permission("widgets.act", min_role=VIEWER, label="Act on a widget")
    router = APIRouter()

    @router.post("/act", response_model=str, dependencies=[Depends(require_permission(act))])
    def do_act() -> str:  # never called
        return "ok"

    spec = ModuleSpec(
        name="gated",
        router=router,
        permissions=(act,),
        policy=Policy.public_write(reason="gated by a fine-grained grant, not a role"),
    )
    model = build_access_model(
        ControlPlane(permissions=PermissionModel(permissions=(act,))), [spec]
    )
    (endpoint,) = model["modules"][0]["endpoints"]
    assert endpoint["requirement"] == "public"
    assert endpoint["extra_permissions"] == ["widgets.act"]
    assert [(row["allowed"], row["reason"]) for row in endpoint["by_role"]] == [
        (False, "grant"),
        (False, "grant"),
        (False, "grant"),
    ]

    # And a genuinely public route — no route-level permission — still reports public, without
    # which the assertion above passes against a fold that simply never reports `public`.
    open_router = APIRouter()

    @open_router.get("/health", response_model=str)
    def health() -> str:  # never called
        return "ok"

    probe = ModuleSpec(
        name="probe", router=open_router, policy=Policy.public(reason="liveness probe")
    )
    open_model = build_access_model(ControlPlane(), [probe])
    (open_endpoint,) = open_model["modules"][0]["endpoints"]
    assert all(row["allowed"] for row in open_endpoint["by_role"])
    assert {row["reason"] for row in open_endpoint["by_role"]} == {"public"}


def test_access_graph_renders_public_policy() -> None:
    from fastapi import APIRouter

    from terp.core import ControlPlane, ModuleSpec, PermissionModel, Policy

    router = APIRouter()

    @router.get("/")
    def probe() -> dict:  # never called
        return {}

    spec = ModuleSpec(
        name="health", router=router, policy=Policy.public(reason="health probe")
    )
    graph = build_access_graph(ControlPlane(permissions=PermissionModel()), [spec])
    (module,) = graph["modules"]
    assert module["policy"]["public"] is True
    assert module["policy"]["public_reason"] == "health probe"
    (endpoint,) = module["endpoints"]
    assert endpoint["requirement"] == "public"
    text = render_access(ControlPlane(permissions=PermissionModel()), [spec])
    assert "policy public (health probe)" in text


def test_access_graph_surfaces_missing_policy_and_empty_predicate_edges(
    monkeypatch,
) -> None:
    """Fail-visible edges the example app never exercises: a module with no
    Policy (boot would refuse it), a declared service whose ``model`` is not a
    table, an empty row-scope registry, and a named object-authz predicate. The
    graph and its text rendering must surface each — never silently drop them."""
    from fastapi import APIRouter

    from terp.cli import access as access_mod
    from terp.core import (
        ControlPlane,
        EDITOR,
        ModuleSpec,
        Permission,
        PermissionModel,
    )

    def _demo_object_authz() -> bool:  # reported by name only, never invoked here
        return True  # listed in the graph, not called

    # App-wide predicate registries are global; pin them for a deterministic view.
    monkeypatch.setattr(access_mod, "registered_scope_predicates", lambda: ())
    monkeypatch.setattr(
        access_mod,
        "registered_object_authz_predicates",
        lambda: (_demo_object_authz,),
    )

    class _ServiceWithoutModel:
        model = None  # not a table type -> the data layer skips this entry

    router = APIRouter()

    @router.get("/")
    def listing() -> dict:  # never called
        return {}

    spec = ModuleSpec(
        name="orphan",
        router=router,
        services=(_ServiceWithoutModel,),
        policy=None,  # no Policy declared -> deny-by-default at mount time
    )
    plane = ControlPlane(
        permissions=PermissionModel(
            permissions=(Permission("orphan.approve", min_role=EDITOR),)
        )
    )

    graph = build_access_graph(plane, [spec])
    (module,) = graph["modules"]
    assert module["policy"] is None
    assert module["models"] == []
    (endpoint,) = module["endpoints"]
    assert endpoint["requirement"] == "denied (no policy declared)"
    assert any("deny-by-default" in warning for warning in module["warnings"])

    text = render_access(plane, [spec], fmt="text")
    assert "orphan.approve  editor+" in text
    assert "policy <missing> (boot refuses this module)" in text
    assert "Row-scope predicates (app-wide)\n  <none registered>" in text
    predicate_name = f"{_demo_object_authz.__module__}.{_demo_object_authz.__qualname__}"
    assert f"  {predicate_name}" in text


def test_access_graph_text_rendering_smoke() -> None:
    output = _with_example_on_path(
        lambda: inspect_access("control_plane:control_plane", modules=_MODULES)
    )
    assert "Access graph" in output
    assert "Module journals" in output
    assert "read-scope: tenant" in output
    assert "write-authority: owner" in output
    assert "Row-scope predicates (app-wide)" in output


def test_main_inspect_access_prints_graph(capsys) -> None:
    _with_example_on_path(
        lambda: main(
            [
                "inspect",
                "access",
                "--module",
                "app.modules.notes.module:module",
                "--format",
                "json",
            ]
        )
    )
    graph = json.loads(capsys.readouterr().out)
    assert [m["name"] for m in graph["modules"]] == ["notes"]


def test_inspect_access_reports_incomplete_inventory_without_a_traceback(monkeypatch, capsys):
    from terp.core import BootError

    def incomplete(*args, **kwargs):
        raise BootError("Missing service for table receipts")

    monkeypatch.setattr("terp.cli.inspect_access", incomplete)
    with pytest.raises(SystemExit) as exc:
        main(["inspect", "access", "--app", "app.main:app"])
    assert exc.value.code == 1
    assert capsys.readouterr().err == "Missing service for table receipts\n"


def test_inspect_access_rejects_wrong_object_type() -> None:
    with pytest.raises(SystemExit):
        _with_example_on_path(
            lambda: inspect_access("app.modules.notes.module:module")
        )


_EXAMPLE_ROOT = str(_REPO_ROOT / "apps" / "example")


def _app_graph() -> dict:
    from terp.cli.access import build_access_graph_for_app

    def _build():
        from app.main import build

        return build_access_graph_for_app(build())

    return _with_example_on_path(_build)


def test_access_graph_for_app_covers_the_whole_composed_surface() -> None:
    # The leak the hand-passed --module form has: a composed app mounts client
    # modules AND every discovered capability router; --app must report them all.
    graph = _app_graph()
    names = {m["name"] for m in graph["modules"]}
    assert {"access", "audit", "groups", "users", "files", "webhooks"} <= names
    assert {"auth", "me", "notes", "tasks", "projects", "journals"} <= names
    # Fail-closed reconciliation against app.openapi(): nothing mounted is missing.
    assert graph["omitted_routes"] == []
    # Every registered event handler's event is declared by SOME module
    # (tasks declares NOTE_CREATED, covering the app-level webhook fan-out too).
    assert graph["undeclared_subscribers"] == []
    # Every reachable non-module surface is surfaced, never silently dropped:
    # the kernel health routes AND the schema-hidden FastAPI docs routes.
    kernel_paths = {r["path"] for r in graph["kernel_routes"]}
    assert {"/health/live", "/health/ready"} <= kernel_paths
    assert {"/openapi.json", "/docs", "/redoc"} <= kernel_paths
    # A discovered capability's endpoint carries its real per-endpoint requirement.
    groups = next(m for m in graph["modules"] if m["name"] == "groups")
    listing = next(e for e in groups["endpoints"] if e["path"] == "/api/v1/groups/")
    assert "admin" in listing["requirement"]


def test_inspect_access_app_mode_json_reports_every_capability(capsys) -> None:
    main(
        [
            "inspect",
            "access",
            "--app",
            "app.main:build",
            "--app-root",
            _EXAMPLE_ROOT,
            "--format",
            "json",
        ]
    )
    graph = json.loads(capsys.readouterr().out)
    names = {m["name"] for m in graph["modules"]}
    assert {"groups", "users", "audit", "files", "webhooks", "access"} <= names
    assert graph["omitted_routes"] == []


def test_inspect_access_app_mode_text_lists_kernel_routes(capsys) -> None:
    main(
        [
            "inspect",
            "access",
            "--app",
            "app.main:build",
            "--app-root",
            _EXAMPLE_ROOT,
        ]
    )
    out = capsys.readouterr().out
    assert "Kernel / unauthenticated routes" in out
    assert "/health/live" in out
    assert "Module groups" in out


def test_build_access_graph_for_app_rejects_a_non_terp_app() -> None:
    from fastapi import FastAPI

    from terp.cli.access import build_access_graph_for_app

    with pytest.raises(ValueError, match="not composed by terp.core.create_app"):
        build_access_graph_for_app(FastAPI())


def test_access_graph_flags_a_mounted_route_absent_from_the_graph() -> None:
    # The fail-visible half: a route the composed app serves but the recorded specs
    # do not cover must appear under omitted_routes, never vanish.
    from fastapi import APIRouter, FastAPI

    from terp.cli.access import build_access_graph_for_app, render_access_graph
    from terp.core import ControlPlane, PermissionModel

    app = FastAPI()
    router = APIRouter()

    @router.get("/")
    def ghost() -> dict:  # never called
        return {}

    app.include_router(router, prefix="/api/v1/ghost")
    app.state.terp_module_specs = ()
    app.state.terp_control_plane = ControlPlane(permissions=PermissionModel())

    graph = build_access_graph_for_app(app)
    assert graph["omitted_routes"] == [{"path": "/api/v1/ghost/", "methods": ["GET"]}]
    text = render_access_graph(graph, fmt="text")
    assert "OMITTED served routes" in text
    assert "/api/v1/ghost/" in text


def test_access_graph_flags_nested_router_routes_instead_of_dropping_them() -> None:
    # A route on a NESTED included router is served (it is in app.openapi()) but the
    # spec-level endpoint extraction is flat — it must surface as an omitted-route
    # alarm, never silently vanish from the permission report.
    from fastapi import APIRouter, FastAPI

    from terp.cli.access import build_access_graph_for_app
    from terp.core import ControlPlane, ModuleSpec, PermissionModel, Policy

    nested = APIRouter()

    @nested.get("/nested")
    def deep() -> dict:  # never called
        return {}

    parent = APIRouter()

    @parent.get("/")
    def top() -> dict:  # never called
        return {}

    parent.include_router(nested, prefix="/deep")
    app = FastAPI()
    app.include_router(parent, prefix="/api/v1/widgets")
    app.state.terp_module_specs = (
        ModuleSpec(name="widgets", router=parent, policy=Policy.default()),
    )
    app.state.terp_control_plane = ControlPlane(permissions=PermissionModel())

    graph = build_access_graph_for_app(app)
    (module,) = graph["modules"]
    assert [e["path"] for e in module["endpoints"]] == ["/api/v1/widgets/"]
    assert graph["omitted_routes"] == [
        {"path": "/api/v1/widgets/deep/nested", "methods": ["GET"]}
    ]


def test_access_graph_flags_what_the_openapi_document_never_lists() -> None:
    """The reconciliation reads the route table, not ``app.openapi()``.

    A route declared with ``include_in_schema=False`` is served and is not in that
    document, and neither is a WebSocket route, a plain route or a mount. On a router
    included inside a module's router each one was in no module's endpoints and in no
    ``omitted_routes`` either: served, and reported nowhere.
    """
    from fastapi import APIRouter, FastAPI, WebSocket
    from starlette.responses import PlainTextResponse
    from starlette.routing import Mount, Route

    from terp.cli.access import build_access_graph_for_app
    from terp.core import ControlPlane, ModuleSpec, PermissionModel, Policy

    nested = APIRouter()

    @nested.get("/hidden", include_in_schema=False)
    def hidden() -> dict:  # never called
        return {}

    @nested.websocket("/socket")
    async def socket(websocket: WebSocket) -> None:  # never called
        await websocket.close()

    async def plain(request: object) -> PlainTextResponse:  # never called
        return PlainTextResponse("")

    nested.routes.append(Route("/plain", plain, methods=["GET"]))
    nested.routes.append(Mount("/files", app=FastAPI()))

    parent = APIRouter()

    @parent.get("/", include_in_schema=False)
    def top() -> dict:  # never called
        return {}

    @parent.websocket("/live")
    async def live(websocket: WebSocket) -> None:  # never called
        await websocket.close()

    parent.include_router(nested, prefix="/deep")
    app = FastAPI()
    app.include_router(parent, prefix="/api/v1/widgets")
    app.state.terp_module_specs = (
        ModuleSpec(name="widgets", router=parent, policy=Policy.default()),
    )
    app.state.terp_control_plane = ControlPlane(permissions=PermissionModel())

    assert "/api/v1/widgets/deep/hidden" not in app.openapi()["paths"]
    graph = build_access_graph_for_app(app)
    (module,) = graph["modules"]
    # The module's own routes are covered whether the document lists them or not.
    assert [(e["path"], e["methods"]) for e in module["endpoints"]] == [
        ("/api/v1/widgets/", ["GET"]),
        ("/api/v1/widgets/live", []),
    ]
    assert graph["omitted_routes"] == [
        {"path": "/api/v1/widgets/deep/files/*", "methods": ["*"]},
        {"path": "/api/v1/widgets/deep/hidden", "methods": ["GET"]},
        {"path": "/api/v1/widgets/deep/plain", "methods": ["GET", "HEAD"]},
        {"path": "/api/v1/widgets/deep/socket", "methods": []},
    ]


def test_access_graph_lists_a_schema_hidden_api_route_outside_the_api_prefix() -> None:
    """A hidden route on the app itself is a kernel route like any other served there."""
    from fastapi import FastAPI

    from terp.cli.access import build_access_graph_for_app
    from terp.core import ControlPlane, PermissionModel

    app = FastAPI()

    @app.get("/internal", include_in_schema=False)
    def internal() -> dict:  # never called
        return {}

    app.state.terp_module_specs = ()
    app.state.terp_control_plane = ControlPlane(permissions=PermissionModel())

    graph = build_access_graph_for_app(app)
    assert {"/internal"} <= {route["path"] for route in graph["kernel_routes"]}
    assert graph["omitted_routes"] == []


def test_access_graph_reports_mounted_sub_applications() -> None:
    # app.mount() bypasses the ModuleSpec policy guard entirely — the graph must
    # show the mount as reachable-but-unguarded surface, never omit it.
    from fastapi import FastAPI

    from terp.cli.access import build_access_graph_for_app
    from terp.core import ControlPlane, PermissionModel

    app = FastAPI()
    app.mount("/static", FastAPI())

    @app.get("/ping")
    def ping() -> dict:  # never called
        return {}

    app.state.terp_module_specs = ()
    app.state.terp_control_plane = ControlPlane(permissions=PermissionModel())

    graph = build_access_graph_for_app(app)
    mounts = [r for r in graph["kernel_routes"] if r["path"] == "/static/*"]
    assert len(mounts) == 1
    assert "not policy-guarded" in mounts[0]["note"]
    # The schema-hidden docs routes are reported alongside it, and a direct
    # (top-level APIRoute) endpoint surfaces through the OpenAPI reconciliation.
    kernel_paths = {r["path"] for r in graph["kernel_routes"]}
    assert kernel_paths >= {"/openapi.json", "/docs", "/ping"}


def test_inspect_access_app_mode_inserts_a_fresh_app_root(tmp_path) -> None:
    # A fresh app_root (not yet on sys.path) exercises the path insertion; the bad
    # app reference then fails closed after the insert (mirrors terp openapi).
    with pytest.raises(SystemExit):
        inspect_access(app=":app", app_root=str(tmp_path))


def test_access_graph_alarms_undeclared_event_subscribers(monkeypatch) -> None:
    # A registered handler for an event NO module declares subscribing to is
    # executable drift — alarmed in the graph and the text rendering.
    from fastapi import FastAPI

    from terp.capabilities.eventbus import registry
    from terp.cli.access import build_access_graph_for_app, render_access_graph
    from terp.core import ControlPlane, PermissionModel

    def _ghost_handler(envelope) -> None:  # never invoked
        ...

    monkeypatch.setattr(
        registry, "registered_handlers", lambda: {"notes.created": [_ghost_handler]}
    )
    app = FastAPI()
    app.state.terp_module_specs = ()  # nothing declares subscribes
    app.state.terp_control_plane = ControlPlane(permissions=PermissionModel())

    graph = build_access_graph_for_app(app)
    (alarm,) = graph["undeclared_subscribers"]
    assert alarm["event"] == "notes.created"
    assert alarm["handlers"] == [f"{__name__}.{_ghost_handler.__qualname__}"]
    text = render_access_graph(graph, fmt="text")
    assert "UNDECLARED event subscribers" in text


def test_access_graph_carries_a_declared_operation_and_null_without_one() -> None:
    """The graph reports what a route *does*, so a view need not guess from its name.

    Both halves matter. The declared label is the authored answer a permission view
    should render; `null` for an undeclared route is what lets that view fall back to
    the route name deliberately, instead of a missing key being indistinguishable from
    a route that declined to declare.
    """
    from fastapi import APIRouter

    from terp.core import (
        ControlPlane,
        ModuleSpec,
        OperationCatalog,
        OperationDefinition,
        Policy,
        operation,
    )

    delete_op = OperationDefinition(id="widgets.delete", label="Delete a widget")
    router = APIRouter()

    @router.delete("/{widget_id}", status_code=204)
    @operation(delete_op)
    def remove(widget_id: str) -> None: ...

    @router.get("/", response_model=str)
    def undeclared() -> str:
        return "x"

    spec = ModuleSpec(name="widgets", router=router, policy=Policy.default())
    plane = ControlPlane(operations=OperationCatalog(operations=(delete_op,)))
    graph = build_access_graph(plane, [spec])

    endpoints = {
        tuple(e["methods"]): e for e in graph["modules"][0]["endpoints"]
    }
    declared = endpoints[("DELETE",)]["operation"]
    assert declared == {"id": "widgets.delete", "label": "Delete a widget"}
    assert endpoints[("GET",)]["operation"] is None


# --------------------------------------------------------------------------- #
# What a list offers: the declarations of a service, beside the service
# --------------------------------------------------------------------------- #
_NOTHING_DECLARED = {
    "filters": [],
    "sort": [],
    "default_sort": ["created_at", "id"],
    "measures": [],
    "dimensions": [],
    "time_buckets": [],
}


def _listed_graph(*, set_later: dict[str, object] | None = None, **declared: object) -> dict:
    """The graph of one module whose service declares *declared* over the users table.

    A class with a wrong filter or sort is refused where it is defined. *set_later* is set on
    the finished class: nothing looks at that, so a wrong declaration can still get here.
    """
    from fastapi import APIRouter

    from terp.capabilities.identity import User
    from terp.core import BaseService, ControlPlane, ModuleSpec, Policy

    service = type("ListedService", (BaseService,), {"model": User, **declared})
    for name, value in (set_later or {}).items():
        setattr(service, name, value)
    spec = ModuleSpec(
        name="people", router=APIRouter(), policy=Policy.default(), services=(service,)
    )
    return build_access_graph(ControlPlane.default(), [spec])


def _listed(**declared: object) -> dict:
    ((entry,),) = [module["models"] for module in _listed_graph(**declared)["modules"]]
    assert {"list", "append_only"} <= set(entry), f"the entry has only {sorted(entry)}"
    return entry


def test_a_service_shows_which_filters_sorts_and_figures_its_list_offers() -> None:
    from sqlalchemy import func

    from terp.capabilities.identity import User
    from terp.core import FilterField, SortField
    from terp.core.aggregation import Dimension, Measure, TimeBucket

    entry = _listed(
        filterable=(
            FilterField("active", User.is_active),
            FilterField("q", User.email, op="contains"),
            FilterField("from", User.created_at, op="gte", zone="Europe/Amsterdam"),
            FilterField("mail", func.lower(User.email)),
        ),
        sortable=[SortField("address", User.email)],
        default_sort=("-address",),
        measures=(Measure("people"), Measure("roles", User.role, "count_distinct")),
        dimensions=(Dimension("role", User.role),),
        time_buckets=(TimeBucket("joined", User.created_at, steps=("month",)),),
    )
    assert entry["list"] == {
        "filters": [
            {"name": "active", "column": "is_active", "op": "eq"},
            {"name": "q", "column": "email", "op": "contains"},
            {"name": "from", "column": "created_at", "op": "gte", "zone": "Europe/Amsterdam"},
            {"name": "mail", "column": "lower(identity_user.email)", "op": "eq"},
        ],
        "sort": [{"name": "address", "column": "email"}],
        "default_sort": ["-address"],
        "measures": [
            {"name": "people", "column": None, "op": "count"},
            {"name": "roles", "column": "role", "op": "count_distinct"},
        ],
        "dimensions": [{"name": "role", "column": "role"}],
        "time_buckets": [{"name": "joined", "column": "created_at", "steps": ["month"]}],
    }
    json.dumps(entry)


def test_a_service_that_declares_nothing_shows_empty_lists_and_the_order_it_gives() -> None:
    entry = _listed()
    assert set(entry) == {
        "model", "table", "service", "traits", "read_scope", "write_authority",
        "list", "append_only",
    }
    assert entry["list"] == _NOTHING_DECLARED
    assert entry["append_only"] is False
    assert _listed(append_only=True)["append_only"] is True


def test_no_default_sort_at_all_is_the_order_the_service_gives() -> None:
    assert _listed(default_sort=None)["list"] == _NOTHING_DECLARED


def test_an_append_only_that_code_works_out_is_null_and_the_text_says_so() -> None:
    declared = {"append_only": property(lambda self: False)}
    assert _listed(**declared)["append_only"] is None
    text = render_access_graph(_listed_graph(**declared))
    assert "    append-only: worked out in code\n" in text
    assert "never changed" not in text


def test_one_text_as_default_sort_is_one_key() -> None:
    from terp.capabilities.identity import User
    from terp.core import SortField

    entry = _listed(sortable=(SortField("address", User.email),), default_sort="-address")
    assert entry["list"]["default_sort"] == ["-address"]


@pytest.mark.parametrize(
    ("declaration", "key"),
    [("filterable", "filters"), ("sortable", "sort"), ("default_sort", "default_sort")],
)
def test_a_declaration_code_works_out_is_null_and_the_text_says_so(
    declaration: str, key: str
) -> None:
    declared = {declaration: property(lambda self: ())}
    assert _listed(**declared)["list"] == {**_NOTHING_DECLARED, key: None}
    text = render_access_graph(_listed_graph(**declared))
    assert text.count("worked out in code") == 1


@pytest.mark.parametrize("declared", [("email",), "email", None], ids=["item", "text", "none"])
def test_a_wrong_declaration_does_not_break_the_command(declared: object) -> None:
    entry = _listed(set_later={"sortable": declared})
    assert entry["list"]["sort"] == [{"name": None, "column": None}]
    text = render_access_graph(_listed_graph(set_later={"sortable": declared}))
    assert "    sorts: <not readable>\n" in text


@pytest.mark.parametrize(
    ("declaration", "key", "label", "more"),
    [
        ("filterable", "filters", "filters", {"op": None}),
        ("sortable", "sort", "sorts", {}),
        ("measures", "measures", "figures", {"op": None}),
    ],
)
def test_a_model_column_where_a_declaration_belongs_does_not_break_the_command(
    declaration: str, key: str, label: str, more: dict[str, object]
) -> None:
    """A mapped column has a ``name`` and a method ``op``, and is still none of these.

    A dimension or a time bucket of another kind never comes this far: its class is refused.
    """
    from terp.capabilities.identity import User

    graph = _listed_graph(set_later={declaration: (User.created_at,)})
    ((entry,),) = [module["models"] for module in graph["modules"]]
    assert entry["list"][key] == [{"name": None, "column": None, **more}]
    assert json.loads(render_access_graph(graph, "json"))["modules"][0]["models"] == [entry]
    assert f"    {label}: <not readable>\n" in render_access_graph(graph)


def test_a_name_a_column_and_a_step_that_are_no_text_do_not_break_the_command() -> None:
    from terp.capabilities.identity import User
    from terp.core import SortField
    from terp.core.aggregation import TimeBucket

    keyed = type("Keyed", (), {"key": object(), "__str__": lambda self: "keyed"})()
    graph = _listed_graph(
        set_later={"sortable": (SortField(5, User.email), SortField("a", keyed))},
        time_buckets=(TimeBucket("joined", User.created_at, steps=(5,)),),
    )
    offers = json.loads(render_access_graph(graph, "json"))["modules"][0]["models"][0]["list"]
    assert offers["sort"] == [{"name": None, "column": "email"}, {"name": "a", "column": "keyed"}]
    assert offers["time_buckets"][0]["steps"] == ["5"]
    text = render_access_graph(graph)
    assert "    sorts: <not readable> on email; a on keyed\n" in text


def test_a_dimension_where_a_time_bucket_belongs_does_not_break_the_command() -> None:
    from terp.capabilities.identity import User
    from terp.core.aggregation import Dimension

    graph = _listed_graph(time_buckets=(Dimension("joined", User.created_at),))
    offers = json.loads(render_access_graph(graph, "json"))["modules"][0]["models"][0]["list"]
    assert offers["time_buckets"] == [{"name": None, "column": None, "steps": []}]
    assert "    figures over time: <not readable>\n" in render_access_graph(graph)


def test_a_service_of_another_kind_claims_no_list() -> None:
    from terp.cli.access import _model_json

    entry = _model_json(type("Reader", (), {"model": type("Row", (), {})}))
    assert "list" in entry and entry["list"] is None
    assert entry["append_only"] is False


def test_the_text_form_shows_what_a_list_offers() -> None:
    from terp.capabilities.identity import User
    from terp.core import FilterField, SortField
    from terp.core.aggregation import Dimension, Measure, TimeBucket

    text = render_access_graph(
        _listed_graph(
            filterable=(
                FilterField("is_active", User.is_active),
                FilterField("from", User.created_at, op="gte", zone="Europe/Amsterdam"),
            ),
            sortable=(SortField("address", User.email),),
            default_sort=("-address",),
            measures=(Measure("people"), Measure("roles", User.role, "count_distinct")),
            dimensions=(Dimension("role", User.role),),
            time_buckets=(TimeBucket("joined", User.created_at),),
            append_only=True,
        )
    )
    assert (
        "    filters: is_active eq; from gte on created_at (days in Europe/Amsterdam)\n"
        "    sorts: address on email\n"
        "    order when none is asked: -address\n"
        "    figures: people count; roles count_distinct on role\n"
        "    figures per: role\n"
        "    figures over time: joined on created_at (day, week, month)\n"
        "    append-only: a row is never changed or deleted\n"
    ) in text
    quiet = render_access_graph(_listed_graph())
    assert "    order when none is asked: created_at, id\n" in quiet
    for absent in ("filters:", "sorts:", "figures", "append-only"):
        assert absent not in quiet


def test_a_document_an_earlier_release_wrote_is_still_shown_as_text() -> None:
    graph = _listed_graph(append_only=True)
    ((entry,),) = [module["models"] for module in graph["modules"]]
    del entry["list"], entry["append_only"]
    try:
        text = render_access_graph(graph)
    except KeyError as missing:
        raise AssertionError(f"the text form needs {missing}") from missing
    assert "  data User (identity_user)" in text
    assert "order when none" not in text and "append-only" not in text


def test_a_service_of_the_framework_shows_the_filters_it_declares() -> None:
    from terp.capabilities.users import UsersService
    from terp.cli.access import _model_json

    entry = _model_json(UsersService)
    assert "list" in entry, f"the entry has only {sorted(entry)}"
    assert entry["list"] == {
        **_NOTHING_DECLARED,
        "filters": [
            {"name": "email", "column": "email", "op": "contains"},
            {"name": "is_active", "column": "is_active", "op": "eq"},
        ],
    }


def test_the_example_app_shows_a_list_for_every_service_a_module_declares() -> None:
    entries = [entry for module in _app_graph()["modules"] for entry in module["models"]]
    assert {"NoteService", "QuoteService"} <= {entry["service"] for entry in entries}
    assert all(entry.get("list") == _NOTHING_DECLARED for entry in entries)


def test_the_authority_record_says_nothing_about_lists() -> None:
    """``--format surface`` is a committed record a person approves; it stays as it was."""
    surface = render_access_graph(_app_graph(), "surface")
    assert surface.strip() == (_REPO_ROOT / "apps/example/authz-surface.json").read_text(
        encoding="utf-8"
    ).strip()
