"""The framework's packages ask for a named right, and the app says who holds it (ADR 0283)."""

from __future__ import annotations

import importlib
import pathlib
import re
import uuid
from collections.abc import Callable
from types import SimpleNamespace

import pytest
from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from sqlmodel import Session

from terp.capabilities.access import (
    AccessService,
    enforce_permission,
    require_permission,
    resolve_module_rank,
)
from terp.capabilities.audit import AUDIT_OPERATIONS, AUDIT_READ
from terp.capabilities.audit.router import module as audit_module
from terp.capabilities.auth import AUTH_OPERATIONS, build_me_module
from terp.capabilities.identity import IdentityService, User
from terp.capabilities.users import USERS_MANAGE, USERS_OPERATIONS, USERS_READ, UsersService
from terp.capabilities.users.router import module as users_module
from terp.capabilities.users.service import LastAdminError
from terp.cli.access import build_access_graph, render_access_graph
from terp.cli.control_plane_view import inspect_control_plane
from terp.cli.grants import _catalog, _resolve_permission, _without_effect
from terp.core import (
    ADMIN,
    EDITOR,
    SIGNED_IN,
    VIEWER,
    ControlPlane,
    ModuleAccess,
    ModuleSpec,
    OperationCatalog,
    Permission,
    PermissionModel,
    Policy,
    Principal,
    Role,
    create_app,
    route_policy,
)
from terp.core.authz import build_access_model
from terp.core.authz_changes import authority_changes
from terp.core.authz_surface import authz_surface
from terp.core.db import get_engine
from terp.core.module_spec import decide
from terp.core.permissions import AuthorizationRequirement
from terp.core.platform_permissions import (
    PlatformPermission,
    SignedIn,
    platform_permission,
    platform_permissions,
)

from .write_fixtures import seed_row

GUEST, STAFF, OWNER = Role("guest", rank=5), Role("staff", rank=50), Role("owner", rank=90)
#: An app that knows none of the framework's three role names.
OWN = PermissionModel(roles=(GUEST, STAFF, OWNER))
EXPORT = Permission("notes.export", min_role=VIEWER, held_from=ADMIN)


class App:
    def __init__(self, model: PermissionModel, *extra: ModuleSpec) -> None:
        self.caller = Principal(id=uuid.uuid4(), role=model.lowest_role)
        self.http = TestClient(
            create_app(
                [users_module, audit_module, build_me_module(IdentityService(permission_model=model).current_user), *extra],
                principal_provider=lambda: self.caller,
                control_plane=ControlPlane(
                    permissions=model,
                    operations=OperationCatalog(
                        operations=(*USERS_OPERATIONS, *AUDIT_OPERATIONS, *AUTH_OPERATIONS)
                    ),
                ),
                permission_enforcer=enforce_permission,
                module_rank_resolver=resolve_module_rank,
            )
        )

    def reads(self, path: str, role: Role) -> int:
        self.caller = Principal(id=self.caller.id, role=role)
        return self.http.get(f"/api/v1/{path}").status_code


def _open(terp_module_db: Callable[..., None], model: PermissionModel, *extra: ModuleSpec) -> App:
    app = App(model, *extra)
    terp_module_db()
    return app


# --------------------------------------------------------------------------- #
# who gets in
# --------------------------------------------------------------------------- #
def test_an_app_that_says_nothing_gives_each_right_to_its_administrator(terp_module_db) -> None:
    app = _open(terp_module_db, PermissionModel.default())
    assert [app.reads("users/", role) for role in (VIEWER, EDITOR, ADMIN)] == [403, 403, 200]


def test_an_app_with_role_names_of_its_own_uses_the_packages_as_they_are(terp_module_db) -> None:
    app = _open(terp_module_db, OWN)
    assert [app.reads("users/", role) for role in OWN.roles] == [403, 403, 200]


def test_the_app_names_the_role_that_runs_it(terp_module_db) -> None:
    app = _open(terp_module_db, PermissionModel(roles=OWN.roles, administrator=STAFF))
    assert [app.reads("users/", role) for role in OWN.roles] == [403, 200, 200]


def test_a_right_goes_to_the_role_the_app_gives_it_and_to_nobody_elses(terp_module_db) -> None:
    app = _open(terp_module_db, PermissionModel(platform=(USERS_READ.assign(EDITOR),)))
    assert [app.reads("users/", role) for role in (VIEWER, EDITOR, ADMIN)] == [403, 200, 200]
    assert app.reads("audit/", EDITOR) == 403


def test_a_right_somebody_was_granted_lets_them_in_and_the_role_needs_no_grant(terp_module_db) -> None:
    app = _open(terp_module_db, PermissionModel(platform=(AUDIT_READ.assign(ADMIN, min_role=EDITOR),)))
    before = [app.reads("audit/", role) for role in (VIEWER, EDITOR, ADMIN)]
    with Session(get_engine()) as session:
        AccessService().grant(session, app.caller.id, AUDIT_READ.name)

    after = [app.reads("audit/", role) for role in (VIEWER, EDITOR, ADMIN)]

    assert (before, after) == ([403, 403, 200], [403, 200, 200]), "a grant never lifts over the floor"


def test_everybody_with_an_account_reads_their_own_whatever_their_role_is_called(terp_module_db) -> None:
    app = _open(terp_module_db, OWN)
    with Session(get_engine()) as session:
        user = User(email="guest@example.test", hashed_password="x", role=GUEST.rank)
        seed_row(session, user)
        session.commit()
        app.caller = Principal(id=user.id, role=GUEST)

    answer = app.http.get("/api/v1/me/").json()

    assert (answer["role_ranks"], answer["administrator_rank"], answer["permissions"]) == ({"guest": 5}, 90, [])


def test_a_policy_nobody_resolved_lets_nobody_in() -> None:
    policy = Policy(read=SIGNED_IN, write=USERS_MANAGE)
    highest = Role("highest", rank=10**9)
    assert [decide(policy, method=method, role=highest).allowed for method in ("GET", "POST")] == [False, False]


# --------------------------------------------------------------------------- #
# held_from, for a permission of the app
# --------------------------------------------------------------------------- #
def _notes(policy: Policy | None, *, needs: Permission | None = None, own: Policy | None = None) -> ModuleSpec:
    router = APIRouter()

    @router.get("/", response_model=str, dependencies=[Depends(require_permission(needs))] if needs else [])
    @(route_policy(own) if own else lambda endpoint: endpoint)
    def export() -> str:
        return "notes"

    return ModuleSpec(
        name="notes", router=router, policy=policy, permissions=(EXPORT,),
        access=ModuleAccess(label="Notes", assignable=True),
    )


@pytest.mark.parametrize("on", ["the module", "the route"])
def test_a_role_that_holds_a_permission_needs_no_grant_and_a_lower_one_does(terp_module_db, on: str) -> None:
    spec = _notes(Policy(read=EXPORT)) if on == "the module" else _notes(Policy.default(), needs=EXPORT)
    model = PermissionModel(permissions=(EXPORT,))
    app = _open(terp_module_db, model, spec)

    assert [app.reads("notes/", role) for role in (VIEWER, EDITOR, ADMIN)] == [403, 403, 200]

    graph = build_access_model(ControlPlane(permissions=model), [spec])
    (endpoint,) = graph["modules"][0]["endpoints"]
    assert [rung["reason"] for rung in endpoint["by_role"]] == ["grant", "grant", "allowed"], "the view agrees"


def test_a_role_inside_the_module_holds_the_permission_too() -> None:
    required = AuthorizationRequirement.from_permission(EXPORT)
    policy = Policy(read=EXPORT)

    inside = decide(policy, method="GET", role=VIEWER, module_rank=lambda: ADMIN.rank)
    below = decide(policy, method="GET", role=VIEWER, module_rank=lambda: EDITOR.rank, holds_permission=lambda _: False)

    assert (inside.allowed, below.allowed, below.reason) == (True, False, "grant")
    assert (required.min_rank, required.held_rank) == (VIEWER.rank, ADMIN.rank)


LOOSER = Permission("notes.export", min_role=VIEWER, held_from=VIEWER)


@pytest.mark.parametrize("module", [Policy(read=LOOSER), Policy.default(), Policy.public(reason="read by everybody"), None])
def test_an_app_does_not_start_where_a_policy_names_another_holder_than_was_declared(module: Policy | None) -> None:
    """Also for the policy of one route, which replaces the module's."""
    spec = _notes(module, own=None if module and module.read_requirement.name == EXPORT.name else Policy(read=LOOSER))
    errors = ControlPlane(permissions=PermissionModel(permissions=(EXPORT,))).validation_errors([spec])
    assert [error for error in errors if "with another held_from" in error], errors


def test_a_route_that_requires_another_holder_than_was_declared_lets_nobody_in(terp_module_db) -> None:
    app = _open(terp_module_db, PermissionModel(permissions=(EXPORT,)), _notes(Policy.default(), needs=LOOSER))
    assert [app.reads("notes/", role) for role in (VIEWER, EDITOR, ADMIN)] == [403, 403, 403]


# --------------------------------------------------------------------------- #
# what may not be declared
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("declare", "why"),
    [
        (lambda: Permission("a.b", min_role=ADMIN, held_from=VIEWER), "ranks below its min_role"),
        (lambda: PermissionModel(administrator=STAFF), "administrator role 'staff' is not one of"),
        (lambda: PermissionModel(permissions=(Permission("a.b", min_role=VIEWER, held_from=STAFF),)), "unregistered role 'staff'"),
        (lambda: PermissionModel(permissions=(Permission("terp.audit.read", min_role=VIEWER),)), "are the framework's"),
        (lambda: PermissionModel(platform=(Permission("terp.audit.read", min_role=VIEWER),)), "is no authority of a loaded"),
        (lambda: PermissionModel(platform=(PlatformPermission("terp.no.such", "No").assign(ADMIN),)), "is no authority of a loaded"),
        (lambda: PermissionModel(platform=(AUDIT_READ.assign(ADMIN), AUDIT_READ.assign(EDITOR))), "duplicate permission"),
        (lambda: platform_permission("audit.read", label="Read"), "needs a name that starts with"),
        (lambda: platform_permission("terp.audit.read", label=" "), "needs a name that starts with"),
        (lambda: platform_permission("terp.audit.read", label="Something else"), "declared twice, in two ways"),
        (lambda: platform_permission("terp.users.manage", label=USERS_MANAGE.label), "declared twice, in two ways"),
    ],
    ids=lambda value: value if isinstance(value, str) else "",
)
def test_a_declaration_that_would_mislead_is_refused(declare: Callable[[], object], why: str) -> None:
    with pytest.raises(ValueError, match=why):
        declare()


def test_declaring_the_same_right_again_is_the_same_right() -> None:
    assert platform_permission("terp.audit.read", label=AUDIT_READ.label) == AUDIT_READ
    assert AUDIT_READ in platform_permissions()


def test_the_browser_knows_the_same_rights_by_name() -> None:
    """A screen that names one with a spelling fault would be closed to everybody, and say nothing."""
    capabilities = pathlib.Path(__file__).parents[2] / "packages" / "backend" / "capabilities"
    for declares in sorted(capabilities.glob("*/src/terp/capabilities/**/permissions.py")):
        inside = declares.with_suffix("").parts[declares.parts.index("src") + 1 :]
        importlib.import_module(".".join(inside))
    source = (capabilities.parents[1] / "frontend" / "contract" / "src" / "manifest.ts").read_text()
    union = source.partition("export type PlatformPermissionName =")[2].partition(";")[0]

    assert re.findall(r'"(terp\.[^"]+)"', union) == [declared.name for declared in platform_permissions()]


def test_a_model_without_roles_still_stands() -> None:
    """A test double may have none; there is then nothing to resolve to, and nobody to let in."""
    empty = PermissionModel(roles=())
    asked = AuthorizationRequirement.unresolved("platform", "terp.audit.read")
    assert (empty.resolve(asked), empty.held_by_role(10)) == (asked, ())


def test_signed_in_can_prefer_a_role_the_app_has() -> None:
    prefers = Policy(read=SignedIn(rather="editor"), write=SIGNED_IN)
    assert prefers.resolved(PermissionModel.default()).read_requirement.label == "role:editor"
    assert prefers.resolved(OWN).read_requirement.label == "role:guest"


# --------------------------------------------------------------------------- #
# the last account that runs the app
# --------------------------------------------------------------------------- #
def test_the_last_account_of_the_role_that_runs_the_app_stays(terp_module_db) -> None:
    _open(terp_module_db, PermissionModel(roles=OWN.roles, administrator=STAFF))
    with Session(get_engine()) as session:
        account = User(email="only@example.test", hashed_password="x", role=STAFF.rank)
        seed_row(session, account)
        session.commit()
        with pytest.raises(LastAdminError):
            UsersService().set_active(session, account.id, active=False)


# --------------------------------------------------------------------------- #
# the record of who reaches what
# --------------------------------------------------------------------------- #
def test_another_administrator_role_is_in_the_record_even_when_every_right_is_assigned() -> None:
    """It decides who hands out what, so a lower one lets more people do that."""
    given = tuple(right.assign(OWNER) for right in platform_permissions())
    by_owner, by_staff = (
        _surface(PermissionModel(roles=OWN.roles, permissions=(), platform=given, administrator=role), export=None)
        for role in (None, STAFF)
    )

    (change,) = authority_changes(by_owner, by_staff)
    assert (change["widens"], "None -> staff" in change["change"]) == (True, True)
    (back,) = authority_changes(by_staff, by_owner)
    assert back["widens"] is False
    assert "administrator" not in by_owner, "a record from before is still the same"


def _surface(model: PermissionModel, *, export: Permission | None = EXPORT) -> dict:
    notes = () if export is None else (_notes(Policy(read=export)),)
    return authz_surface(build_access_model(ControlPlane(permissions=model), [users_module, audit_module, *notes]))


def _with(*platform: Permission, export: Permission = EXPORT) -> PermissionModel:
    return PermissionModel(permissions=(export,), platform=platform)


def test_the_record_of_an_app_that_says_nothing_names_its_administrator() -> None:
    (audit, _notes_module, users) = _surface(_with())["modules"]
    assert (audit["policy"]["read"], users["policy"]["write"]) == ("role:admin", "role:admin")


@pytest.mark.parametrize(
    ("was", "now", "widens"),
    [
        (_with(), _with(AUDIT_READ.assign(EDITOR)), True),
        (_with(), _with(AUDIT_READ.assign(ADMIN, min_role=VIEWER)), True),
        (_with(AUDIT_READ.assign(EDITOR)), _with(), False),
        (_with(AUDIT_READ.assign(ADMIN, min_role=EDITOR)), _with(AUDIT_READ.assign(EDITOR)), True),
        (_with(AUDIT_READ.assign(ADMIN, min_role=EDITOR)), _with(), False),
        (_with(), _with(export=Permission(EXPORT.name, min_role=VIEWER, held_from=EDITOR)), True),
        (_with(export=Permission(EXPORT.name, min_role=VIEWER)), _with(), True),
        (_with(), _with(export=Permission(EXPORT.name, min_role=VIEWER)), False),
    ],
    ids=["to a role", "to a grant", "back to the administrator", "from a grant to a role", "from a grant to the administrator", "a lower holder", "a first holder", "no holder"],
)
def test_the_record_says_whether_more_people_get_in(was: PermissionModel, now: PermissionModel, widens: bool) -> None:
    changes = authority_changes(_surface(was), _surface(now))
    assert changes and any(change["widens"] for change in changes) is widens


# --------------------------------------------------------------------------- #
# what `terp` says about it
# --------------------------------------------------------------------------- #
def test_inspect_says_who_holds_each_right_of_the_framework() -> None:
    model = _with(AUDIT_READ.assign(ADMIN, min_role=EDITOR), USERS_READ.assign(EDITOR))
    text = render_access_graph(build_access_graph(ControlPlane(permissions=model), [audit_module]))

    assert "  terp.audit.read  admin+, or editor+ with a grant  Read the audit trail\n" in text
    assert "  terp.users.read  editor+  See every account\n" in text
    assert "  terp.users.manage  admin+  Open, change and close accounts  (by default)\n" in text
    assert "  notes.export  admin+, or viewer+ with a grant" in text


def test_the_control_plane_view_names_the_role_a_module_asks_for(monkeypatch) -> None:
    plane = ControlPlane(permissions=_with(USERS_READ.assign(EDITOR)))
    monkeypatch.setitem(__import__("sys").modules, "own_plane", SimpleNamespace(control_plane=plane))
    text = inspect_control_plane("own_plane:control_plane", modules=["terp.capabilities.users.router:module"])

    assert "users  read=role:editor  write=role:admin" in text
    assert "terp.users.read  editor+, editor+ without a grant" in text


def _cli_app(model: PermissionModel) -> SimpleNamespace:
    return SimpleNamespace(state=SimpleNamespace(terp_control_plane=ControlPlane(permissions=model)))


def test_a_grant_nobody_needs_is_refused_with_the_role_that_holds_it() -> None:
    app = _cli_app(_with(AUDIT_READ.assign(ADMIN, min_role=VIEWER), USERS_READ.assign(EDITOR)))
    catalog = _catalog(app, to_give=True)

    assert catalog == {"terp.audit.read": "viewer", "notes.export": "viewer"}
    # What an old grant names is looked up among all there is: it is not stale, only of no use.
    everything = _catalog(app)
    assert {**everything, **catalog, "terp.users.read": "editor"} == everything
    assert everything["terp.users.manage"] == "admin"
    assert _resolve_permission(app, catalog, "terp.audit.read") == "terp.audit.read"
    with pytest.raises(SystemExit, match="'terp.users.read' comes with the role 'editor'"):
        _resolve_permission(app, catalog, "terp.users.read")
    with pytest.raises(SystemExit, match="'terp.users.manage' comes with the role 'admin'"):
        _resolve_permission(app, catalog, "terp.users.manage")
    with pytest.raises(SystemExit, match="unknown permission 'nothing.here'"):
        _resolve_permission(app, catalog, "nothing.here")


def test_a_public_route_that_asks_for_a_permission_is_not_open_to_everybody() -> None:
    """Whoever holds it by their role gets in. Somebody without an account does not."""
    spec = _notes(Policy.public(reason="read by everybody"), needs=EXPORT)
    (endpoint,) = _model(PermissionModel(permissions=(EXPORT,)), spec)["modules"][0]["endpoints"]
    assert [rung["reason"] for rung in endpoint["by_role"]] == ["grant", "grant", "allowed"]


def _model(model: PermissionModel, *specs: ModuleSpec) -> dict:
    return build_access_model(ControlPlane(permissions=model), specs)


def test_a_grant_the_role_already_holds_says_so(terp_module_db) -> None:
    _open(terp_module_db, _with())
    with Session(get_engine()) as session:
        seed_row(session, User(email="chief@example.test", hashed_password="x", role=ADMIN.rank))
        session.commit()
        said = _without_effect(_cli_app(_with()), session, "chief@example.test", EXPORT.name)
    assert said is not None and "that role holds 'notes.export' already" in said
