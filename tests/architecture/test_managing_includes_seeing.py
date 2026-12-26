"""Who may manage something also sees it, and ``GET /me`` says exactly what is open (ADR 0283)."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import replace

import pytest
from fastapi import APIRouter
from sqlmodel import Session

from terp.capabilities.access import AccessService, ModuleRoleService
from terp.capabilities.audit import AUDIT_READ
from terp.capabilities.identity import User
from terp.capabilities.users import USERS_MANAGE, USERS_READ
from terp.core import (
    ADMIN,
    EDITOR,
    VIEWER,
    ControlPlane,
    ModuleSpec,
    Permission,
    PermissionModel,
    Policy,
    Principal,
    Role,
)
from terp.core.authz import build_access_model
from terp.core.authz_changes import authority_changes
from terp.core.authz_surface import authz_surface
from terp.core.db import get_engine
from terp.core.platform_permissions import platform_permission, platform_permissions
from terp.capabilities.users.router import module as users_module

from .test_platform_permissions import (
    EXPORT,
    OWN,
    App,
    _notes,
    _open,
)
from .write_fixtures import seed_row

CLOSED = {"email": "new@example.test", "password": "correct horse battery", "role": 10}


def _signs_in(app: App, role: Role) -> uuid.UUID:
    with Session(get_engine()) as session:
        user = User(email=f"{uuid.uuid4().hex}@example.test", hashed_password="x", role=role.rank)
        seed_row(session, user)
        session.commit()
        app.caller = Principal(id=user.id, role=role)
        return user.id


def _says(app: App) -> dict[str, object]:
    return app.http.get("/api/v1/me/").json()


# --------------------------------------------------------------------------- #
# managing includes seeing
# --------------------------------------------------------------------------- #
def test_every_right_to_manage_brings_the_one_to_see_the_same() -> None:
    included = {asked.name: asked.includes for asked in platform_permissions() if asked.includes}
    assert included == {name: name.replace(".manage", ".read") for name in included}
    assert set(included) == {asked.name for asked in platform_permissions() if asked.name.endswith(".manage")}


def test_a_role_that_may_manage_accounts_sees_them_with_one_line(terp_module_db: Callable[..., None]) -> None:
    app = _open(terp_module_db, PermissionModel(platform=(USERS_MANAGE.assign(EDITOR),)))

    assert [app.reads("users/", role) for role in (VIEWER, EDITOR, ADMIN)] == [403, 200, 200]
    assert app.http.post("/api/v1/users/", json=CLOSED).status_code == 201


@pytest.mark.parametrize("first", [True, False], ids=["seeing first", "managing first"])
def test_what_is_said_about_seeing_never_takes_away_what_managing_brings(first: bool) -> None:
    said = (USERS_READ.assign(ADMIN), USERS_MANAGE.assign(EDITOR, min_role=VIEWER))
    model = PermissionModel(platform=said if first else said[::-1])
    held = {p.name: (p.min_role, p.held_from) for p in model.platform}
    assert held == {USERS_READ.name: (VIEWER, EDITOR), USERS_MANAGE.name: (VIEWER, EDITOR)}


def test_seeing_stays_wider_where_the_app_says_so() -> None:
    model = PermissionModel(platform=(USERS_READ.assign(VIEWER), USERS_MANAGE.assign(ADMIN, min_role=EDITOR)))
    held = {p.name: (p.min_role, p.held_from) for p in model.platform}
    assert held[USERS_READ.name] == (VIEWER, VIEWER)


def test_a_grant_to_manage_lets_somebody_see_and_a_grant_to_see_does_not_let_them_manage(
    terp_module_db: Callable[..., None],
) -> None:
    app = _open(terp_module_db, PermissionModel(platform=(USERS_MANAGE.assign(ADMIN, min_role=EDITOR),)))
    for granted, answers in ((USERS_READ, (200, 403)), (USERS_MANAGE, (200, 201))):
        app.caller = Principal(id=uuid.uuid4(), role=EDITOR)
        assert app.reads("users/", EDITOR) == 403
        with Session(get_engine()) as session:
            AccessService().grant(session, app.caller.id, granted.name)
        opened = app.http.post("/api/v1/users/", json=CLOSED).status_code
        assert (app.reads("users/", EDITOR), opened) == answers
        assert app.reads("users/", VIEWER) == 403, "a grant never lifts over the floor"


def test_the_floor_of_managing_goes_with_the_seeing_it_brings(terp_module_db: Callable[..., None]) -> None:
    """Seeing can be granted to a viewer here. Managing can not, and so it brings a viewer nothing."""
    model = PermissionModel(
        platform=(USERS_READ.assign(ADMIN, min_role=VIEWER), USERS_MANAGE.assign(ADMIN, min_role=EDITOR))
    )
    app = _open(terp_module_db, model)
    with Session(get_engine()) as session:
        AccessService().grant(session, app.caller.id, USERS_MANAGE.name)
    assert [app.reads("users/", role) for role in (VIEWER, EDITOR)] == [403, 200]


def test_the_role_that_runs_the_app_sees_what_it_manages_whoever_else_the_app_names(
    terp_module_db: Callable[..., None],
) -> None:
    """The app names a higher role for seeing and leaves managing to its administrator."""
    owner = Role("owner", rank=90)
    model = PermissionModel(roles=(VIEWER, EDITOR, ADMIN, owner), platform=(USERS_READ.assign(owner),))
    app = _open(terp_module_db, model)
    assert [app.reads("users/", role) for role in model.roles] == [403, 403, 200, 200]
    assert [right.name for right in model.platform] == [USERS_READ.name], "and says no more than the app did"


def _surface_of(model: PermissionModel, *specs: ModuleSpec) -> dict:
    return authz_surface(build_access_model(ControlPlane(permissions=model), specs))


def _seen() -> ModuleSpec:
    """A module of the app that asks for the framework's right to see accounts, and for nothing else."""
    router = APIRouter()

    @router.get("/", response_model=str)
    def seen() -> str:
        return "accounts"

    return ModuleSpec(name="seen", router=router, policy=Policy(read=USERS_READ, write=ADMIN))


def test_a_grant_that_gives_another_one_too_is_a_widening_in_the_record() -> None:
    sees = USERS_READ.assign(ADMIN, min_role=VIEWER)
    before = _surface_of(PermissionModel(platform=(sees,)), _seen())
    after = _surface_of(PermissionModel(platform=(sees, USERS_MANAGE.assign(ADMIN, min_role=EDITOR))), _seen())

    assert [item.get("includes") for item in after["permissions"]] == [USERS_READ.name, None]
    assert [change["widens"] for change in authority_changes(before, after)] == [True]
    assert [change["widens"] for change in authority_changes(after, before)] == [False]


def test_saying_what_was_so_already_is_no_widening() -> None:
    """The administrator manages accounts and sees them, whether the app writes it down or not."""
    sees = USERS_READ.assign(ADMIN, min_role=VIEWER)
    before = _surface_of(PermissionModel(platform=(sees,)), _seen())
    said = _surface_of(PermissionModel(platform=(sees, USERS_MANAGE.assign(ADMIN))), _seen())
    assert [change["widens"] for change in authority_changes(before, said)] == [False]


def test_a_permission_that_gives_another_one_from_now_on_is_a_widening() -> None:
    model = PermissionModel(platform=(USERS_MANAGE.assign(ADMIN, min_role=EDITOR), USERS_READ.assign(ADMIN)))
    after = _surface_of(model, _seen())
    before = {**after, "permissions": [{k: v for k, v in p.items() if k != "includes"} for p in after["permissions"]]}
    assert [change["widens"] for change in authority_changes(before, after)] == [True]


def test_the_record_of_who_may_do_what_shows_the_seeing_too() -> None:
    before, after = (
        build_access_model(ControlPlane(permissions=model), [users_module])
        for model in (PermissionModel(), PermissionModel(platform=(USERS_MANAGE.assign(EDITOR),)))
    )
    (listed,) = [
        endpoint for endpoint in after["modules"][0]["endpoints"]
        if endpoint["methods"] == ["GET"] and endpoint["path"].endswith("users/")
    ]
    assert [rung["allowed"] for rung in listed["by_role"]] == [False, True, True]
    assert any(change["widens"] for change in authority_changes(authz_surface(before), authz_surface(after)))


def test_one_that_includes_another_names_one_that_is_there() -> None:
    with pytest.raises(ValueError, match="declared twice, in two ways"):
        platform_permission("terp.users.manage", label=USERS_MANAGE.label, includes=AUDIT_READ)


# --------------------------------------------------------------------------- #
# what the browser is told
# --------------------------------------------------------------------------- #
def test_the_browser_hears_of_the_rights_a_role_holds_and_of_the_grants_that_work(
    terp_module_db: Callable[..., None],
) -> None:
    model = PermissionModel(platform=(USERS_MANAGE.assign(ADMIN, min_role=EDITOR), AUDIT_READ.assign(EDITOR)))
    app = _open(terp_module_db, model)
    for role, says in ((VIEWER, []), (EDITOR, [AUDIT_READ.name, USERS_MANAGE.name, USERS_READ.name])):
        person = _signs_in(app, role)
        with Session(get_engine()) as session:
            AccessService().grant(session, person, USERS_MANAGE.name)
        assert _says(app)["permissions"] == says


def test_a_grant_from_before_the_name_was_the_frameworks_shows_nothing(terp_module_db: Callable[..., None]) -> None:
    app = _open(terp_module_db, PermissionModel())
    person = _signs_in(app, EDITOR)
    with Session(get_engine()) as session:
        for name in (USERS_MANAGE.name, "notes.gone"):
            AccessService().grant(session, person, name)
    assert _says(app)["permissions"] == ["notes.gone"]
    assert app.reads("users/", EDITOR) == 403


def test_the_browser_hears_of_a_permission_held_by_a_role_inside_the_module(
    terp_module_db: Callable[..., None],
) -> None:
    app = _open(terp_module_db, PermissionModel(permissions=(EXPORT,)), _notes(Policy.default(), needs=EXPORT))
    person = _signs_in(app, VIEWER)
    assert _says(app)["permissions"] == []
    with Session(get_engine()) as session:
        ModuleRoleService().assign(session, person, "notes", ADMIN.rank)
    assert _says(app)["permissions"] == [EXPORT.name]


def test_a_role_inside_one_module_opens_nothing_elsewhere(terp_module_db: Callable[..., None]) -> None:
    """The grant needs an editor. This viewer is one in the notes, and accounts are not notes."""
    model = PermissionModel(permissions=(EXPORT,), platform=(USERS_MANAGE.assign(ADMIN, min_role=EDITOR),))
    app = _open(terp_module_db, model, _notes(Policy.default()))
    person = _signs_in(app, VIEWER)
    with Session(get_engine()) as session:
        AccessService().grant(session, person, USERS_MANAGE.name)
        ModuleRoleService().assign(session, person, "notes", EDITOR.rank)
    assert _says(app)["permissions"] == []
    assert app.reads("users/", VIEWER) == 403


def test_the_browser_hears_nothing_of_a_policy_no_route_is_under(terp_module_db: Callable[..., None]) -> None:
    """The module only reads. What a write there would ask for opens nothing."""
    spec = replace(_notes(Policy(read=VIEWER, write=EXPORT)), permissions=())
    app = _open(terp_module_db, PermissionModel(permissions=(EXPORT,)), spec)
    person = _signs_in(app, VIEWER)
    with Session(get_engine()) as session:
        ModuleRoleService().assign(session, person, "notes", ADMIN.rank)
    assert _says(app)["permissions"] == []


def test_the_browser_hears_of_what_a_route_that_writes_asks_for(terp_module_db: Callable[..., None]) -> None:
    spec = replace(_notes(Policy(read=VIEWER, write=EXPORT)), permissions=())

    @spec.router.post("/export", response_model=str)
    def export() -> str:
        return "exported"

    app = _open(terp_module_db, PermissionModel(permissions=(EXPORT,)), spec)
    person = _signs_in(app, VIEWER)
    assert _says(app)["permissions"] == []
    with Session(get_engine()) as session:
        ModuleRoleService().assign(session, person, "notes", ADMIN.rank)
    assert _says(app)["permissions"] == [EXPORT.name]


@pytest.mark.parametrize(("rank", "hears"), [(ADMIN.rank, [EXPORT.name]), (35, [])], ids=["a role", "no role"])
def test_the_browser_hears_of_what_the_policy_of_the_module_asks_for(
    terp_module_db: Callable[..., None], rank: int, hears: list[str]
) -> None:
    """Also when the module does not list the permission as its own."""
    spec = replace(_notes(Policy(read=EXPORT)), permissions=())
    app = _open(terp_module_db, PermissionModel(permissions=(EXPORT,)), spec)
    person = _signs_in(app, VIEWER)
    with Session(get_engine()) as session:
        ModuleRoleService().assign(session, person, "notes", rank)
    assert _says(app)["permissions"] == hears
    assert app.reads("notes/", VIEWER) == (200 if hears else 403)


def test_the_browser_hears_the_ranks_a_screen_can_ask_for_by_name(terp_module_db: Callable[..., None]) -> None:
    roles = (*OWN.roles, VIEWER, Role("editor", rank=60))
    app = _open(terp_module_db, PermissionModel(roles=roles))
    _signs_in(app, OWN.roles[0])
    said = _says(app)
    assert said["role_ranks"] == {"guest": 5, "viewer": 10, "editor": 60}, "staff and owner are above the caller"
    assert said["administrator_rank"] == 90


def test_a_model_with_an_own_permission_only_is_left_as_it_is() -> None:
    model = PermissionModel(permissions=(Permission("a.b", min_role=VIEWER),))
    assert (model.platform, model.usable({"a.b", "other"}, 10), model.usable({"a.b"}, 5)) == ((), {"a.b"}, frozenset())
