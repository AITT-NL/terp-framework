"""Nobody hands out more than they hold (ADR 0283), through the routes that do the handing out."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from contextvars import Context
from threading import Thread

import pytest
from fastapi import APIRouter
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from terp.capabilities.access import (
    ACCESS_MANAGE,
    ACCESS_OPERATIONS,
    ACCESS_READ,
    AccessService,
    ModuleRoleService,
    enforce_permission,
    resolve_module_rank,
)
from terp.capabilities.access.router import module as access_module
from terp.capabilities.groups import (
    GROUPS_MANAGE,
    GROUPS_OPERATIONS,
    GROUPS_READ,
    GroupCreate,
    GroupsService,
)
from terp.capabilities.groups.router import module as groups_module
from terp.capabilities.identity import User
from terp.capabilities.users import (
    USERS_MANAGE,
    USERS_OPERATIONS,
    USERS_READ,
    UserAdminUpdate,
    UsersService,
)
from terp.capabilities.users.router import module as users_module
from terp.core import (
    ADMIN,
    EDITOR,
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
)
from terp.core.db import get_engine
from terp.core.handing_out import HandingOut, handing_out
from terp.core.routing import MUTATING_METHODS

from .write_fixtures import seed_row

BOARD = Role("board", rank=40)
DELETE = Permission("notes.delete", min_role=VIEWER)
APPROVE = Permission("notes.approve", min_role=EDITOR)
SEAL = Permission("notes.seal", min_role=BOARD)
VOTE = Permission("notes.vote", min_role=VIEWER, held_from=BOARD)
#: Editors manage accounts, grants and groups here, so an editor is who could climb.
MODEL = PermissionModel(
    roles=(VIEWER, EDITOR, ADMIN, BOARD),
    permissions=(DELETE, APPROVE, SEAL, VOTE),
    platform=tuple(
        asked.assign(EDITOR, min_role=VIEWER)
        for asked in (USERS_READ, USERS_MANAGE, ACCESS_READ, ACCESS_MANAGE, GROUPS_READ, GROUPS_MANAGE)
    ),
)
_PASSWORD = "correct horse battery"


def _notes() -> ModuleSpec:
    router = APIRouter()

    @router.get("/", response_model=str)
    def read() -> str:
        return "notes"

    return ModuleSpec(
        name="notes", router=router, policy=Policy.default(),
        permissions=(DELETE, APPROVE, SEAL, VOTE), access=ModuleAccess(label="Notes", assignable=True),
    )


class Office:
    """The composed app, who asks, and what is put in its tables beforehand."""

    def __init__(self, *extra: ModuleSpec) -> None:
        self.caller = Principal(id=uuid.uuid4(), role=EDITOR)
        self.app = create_app(
            [users_module, groups_module, access_module, _notes(), *extra],
            principal_provider=lambda: self.caller,
            control_plane=ControlPlane(
                permissions=MODEL,
                operations=OperationCatalog(operations=(*USERS_OPERATIONS, *GROUPS_OPERATIONS, *ACCESS_OPERATIONS)),
            ),
            permission_enforcer=enforce_permission,
            module_rank_resolver=resolve_module_rank,
        )
        self.http = TestClient(self.app)

    def as_(self, role: Role) -> Office:
        self.caller = Principal(id=uuid.uuid4(), role=role)
        return self

    def account(self, role: Role) -> uuid.UUID:
        with Session(get_engine()) as session:
            user = User(email=f"{uuid.uuid4().hex}@example.test", hashed_password="x", role=role.rank)
            seed_row(session, user)
            session.commit()
            return user.id

    def group(self) -> uuid.UUID:
        with Session(get_engine()) as session:
            return GroupsService().create(session, GroupCreate(name=uuid.uuid4().hex)).id

    def grant(self, subject: uuid.UUID, permission: Permission) -> uuid.UUID:
        with Session(get_engine()) as session:
            return AccessService().grant(session, subject, permission.name).id

    def rung(self, subject: uuid.UUID, role: Role) -> None:
        with Session(get_engine()) as session:
            ModuleRoleService().assign(session, subject, "notes", role.rank)

    def asks(self, method: str, path: str, **body: object) -> tuple[int, str | None]:
        answer = self.http.request(method, f"/api/v1/{path}", json=body or None)
        refused = answer.status_code >= 400
        return answer.status_code, answer.json()["code"] if refused else None


REFUSED = (403, "exceeds_own_authority")


@pytest.fixture
def office(terp_module_db: Callable[..., None]) -> Iterator[Office]:
    office = Office()
    terp_module_db()
    yield office


# --------------------------------------------------------------------------- #
# every route that changes authority asks
# --------------------------------------------------------------------------- #
#: The two that hand nothing out: a new group is empty, and a name or a description is no right.
_HANDS_NOTHING_OUT = {"create_group", "update_group"}


def _asks(route: APIRoute) -> bool:
    return any(dependency.call is handing_out for dependency in route.dependant.dependencies)


@pytest.mark.parametrize("module", [users_module, groups_module, access_module], ids=lambda spec: spec.name)
def test_every_route_that_changes_authority_compares_it_with_the_callers(module: ModuleSpec) -> None:
    writes = [route for route in module.router.routes if set(route.methods) & MUTATING_METHODS]
    assert writes
    silent = {route.endpoint.__name__ for route in writes if not _asks(route)}
    assert silent == _HANDS_NOTHING_OUT & {route.endpoint.__name__ for route in writes}


# --------------------------------------------------------------------------- #
# accounts
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("caller", "role", "answer"),
    [
        (EDITOR, VIEWER, (201, None)), (EDITOR, EDITOR, (201, None)), (EDITOR, ADMIN, REFUSED),
        (ADMIN, ADMIN, (201, None)), (ADMIN, BOARD, REFUSED), (BOARD, BOARD, (201, None)),
    ],
    ids=lambda value: value.name if isinstance(value, Role) else str(value),
)
def test_an_account_opens_with_at_most_the_role_of_who_opens_it(
    office: Office, caller: Role, role: Role, answer: tuple[int, str | None]
) -> None:
    body = {"email": "new@example.test", "password": _PASSWORD, "role": role.rank}
    assert office.as_(caller).asks("POST", "users/", **body) == answer
    with Session(get_engine()) as session:
        stored = session.exec(select(User.role).where(User.email == "new@example.test")).all()
    assert stored == ([role.rank] if answer == (201, None) else [])


#: Each way to manage an account that exists: the method, the path after its id, and the body.
_MANAGING = {
    "change": ("PATCH", "", {"email": "changed@example.test", "version": 1}),
    "deactivate": ("POST", "/deactivate", {}),
    "reactivate": ("POST", "/reactivate", {}),
    "reset-password": ("POST", "/reset-password", {"password": _PASSWORD}),
}


@pytest.mark.parametrize("way", _MANAGING)
@pytest.mark.parametrize("holds", ["a higher role", "a grant", "a rung", "a group's grant", "no more"])
def test_an_account_that_holds_more_is_not_the_callers_to_manage(office: Office, way: str, holds: str) -> None:
    target = office.account(ADMIN if holds == "a higher role" else VIEWER)
    if holds == "a grant":
        office.grant(target, DELETE)
    if holds == "a rung":
        office.rung(target, ADMIN)
    if holds == "a group's grant":
        group = office.group()
        office.grant(group, DELETE)
        with Session(get_engine()) as session:
            GroupsService().add_member(session, group, target)
    method, path, body = _MANAGING[way]

    assert office.asks(method, f"users/{target}{path}", **body) == ((200, None) if holds == "no more" else REFUSED)
    # The role that runs the app manages it all the same. Another such account stays active.
    office.account(ADMIN)
    if way == "change" and holds == "no more":
        body = {**body, "version": 2}
    assert office.as_(ADMIN).asks(method, f"users/{target}{path}", **body) == (200, None)


def test_what_the_caller_holds_too_does_not_put_an_account_out_of_reach(office: Office) -> None:
    target = office.account(VIEWER)
    office.grant(target, DELETE)
    office.rung(target, ADMIN)
    office.grant(office.caller.id, DELETE)
    office.rung(office.caller.id, ADMIN)

    assert office.asks("POST", f"users/{target}/deactivate") == (200, None)


def test_nobody_raises_an_account_above_their_own_role(office: Office) -> None:
    target = office.account(VIEWER)

    assert office.asks("PATCH", f"users/{target}", role=ADMIN.rank, version=1) == REFUSED
    assert office.asks("PATCH", f"users/{target}", role=EDITOR.rank, version=1) == (200, None)


def test_the_callers_own_account_is_theirs(office: Office) -> None:
    """Its rung is higher than the caller's role, and nobody gets anything they did not have."""
    own = office.account(EDITOR)
    office.rung(own, ADMIN)
    office.caller = Principal(id=own, role=EDITOR)

    assert office.asks("PATCH", f"users/{own}", email="me@example.test", version=1) == (200, None)


def test_an_account_that_is_not_there_is_not_found(office: Office) -> None:
    assert office.asks("POST", f"users/{uuid.uuid4()}/deactivate") == (404, "not_found")


# --------------------------------------------------------------------------- #
# grants
# --------------------------------------------------------------------------- #
def test_a_grant_gives_and_takes_only_what_the_caller_holds(office: Office) -> None:
    subject = office.account(VIEWER)
    body = {"subject_id": str(subject), "permission": DELETE.name}
    held = office.grant(office.account(VIEWER), DELETE)

    assert office.asks("POST", "access/grants", **body) == REFUSED
    assert office.asks("DELETE", f"access/grants/{held}") == REFUSED
    office.grant(office.caller.id, DELETE)
    assert office.asks("POST", "access/grants", **body) == (201, None)
    assert office.asks("DELETE", f"access/grants/{held}") == (204, None)


def test_the_role_that_runs_the_app_grants_what_it_does_not_hold_itself(office: Office) -> None:
    body = {"subject_id": str(uuid.uuid4()), "permission": DELETE.name}
    assert office.as_(ADMIN).asks("POST", "access/grants", **body) == (201, None)


@pytest.mark.parametrize("above", [SEAL, VOTE], ids=lambda permission: permission.name)
def test_a_right_of_a_higher_role_is_not_the_administrators_to_grant(office: Office, above: Permission) -> None:
    body = {"subject_id": str(uuid.uuid4()), "permission": above.name}
    assert office.as_(ADMIN).asks("POST", "access/grants", **body) == REFUSED
    assert office.as_(BOARD).asks("POST", "access/grants", **body) == (201, None)


def test_a_right_that_was_granted_to_the_administrator_is_theirs_to_grant(office: Office) -> None:
    office.as_(ADMIN).grant(office.caller.id, VOTE)
    body = {"subject_id": str(uuid.uuid4()), "permission": VOTE.name}
    assert office.asks("POST", "access/grants", **body) == (201, None)


def test_a_grant_the_callers_role_is_too_low_to_use_is_not_theirs_to_give(office: Office) -> None:
    office.as_(VIEWER).grant(office.caller.id, ACCESS_MANAGE.assign(EDITOR, min_role=VIEWER))
    office.grant(office.caller.id, APPROVE)
    office.grant(office.caller.id, DELETE)
    body = {"subject_id": str(uuid.uuid4())}

    assert office.asks("POST", "access/grants", **body, permission=APPROVE.name) == REFUSED
    assert office.asks("POST", "access/grants", **body, permission=DELETE.name) == (201, None)


def test_a_grant_of_a_permission_that_is_no_longer_declared_is_the_administrators_to_take(office: Office) -> None:
    stale = office.grant(uuid.uuid4(), Permission("gone.long", min_role=VIEWER))
    office.grant(office.caller.id, Permission("gone.long", min_role=VIEWER))

    assert office.asks("DELETE", f"access/grants/{stale}") == REFUSED
    assert office.as_(ADMIN).asks("DELETE", f"access/grants/{stale}") == (204, None)


# --------------------------------------------------------------------------- #
# roles inside one module
# --------------------------------------------------------------------------- #
def test_a_rung_is_given_and_taken_up_to_the_callers_own(office: Office) -> None:
    subject = uuid.uuid4()
    path = f"access/subjects/{subject}/module-roles/notes"

    assert office.asks("PUT", path, role_rank=ADMIN.rank) == REFUSED
    assert office.asks("PUT", path, role_rank=EDITOR.rank) == (200, None)
    office.rung(subject, ADMIN)
    assert office.asks("PUT", path, role_rank=VIEWER.rank) == REFUSED, "it takes a higher one away"
    assert office.asks("DELETE", path) == REFUSED
    office.rung(office.caller.id, ADMIN)
    assert office.asks("PUT", path, role_rank=VIEWER.rank) == (200, None)
    assert office.asks("DELETE", path) == (204, None)
    assert office.asks("DELETE", path) == (204, None), "nothing is there to compare"


# --------------------------------------------------------------------------- #
# groups
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("holds", ["a grant", "a rung", "no more"])
def test_a_group_that_holds_more_is_not_the_callers_to_fill_empty_or_delete(office: Office, holds: str) -> None:
    group, member = office.group(), office.account(VIEWER)
    with Session(get_engine()) as session:
        GroupsService().add_member(session, group, member)
    if holds == "a grant":
        office.grant(group, DELETE)
    if holds == "a rung":
        office.rung(group, ADMIN)
    more = holds != "no more"

    added = office.asks("POST", f"groups/{group}/members", user_id=str(office.account(VIEWER)))
    assert added == (REFUSED if more else (201, None))
    assert office.asks("DELETE", f"groups/{group}/members/{member}") == (REFUSED if more else (204, None))
    assert office.asks("DELETE", f"groups/{group}") == (REFUSED if more else (204, None))


# --------------------------------------------------------------------------- #
# somebody else writes between the question and the write
# --------------------------------------------------------------------------- #
def _in_between(monkeypatch: pytest.MonkeyPatch, question: str, happens: Callable[[], None]) -> None:
    """Let *happens* take place right after the route asked *question*, as another request would do it."""
    asked = getattr(HandingOut, question)
    failed: list[BaseException] = []

    def beside() -> None:
        try:
            Context().run(happens)
        except BaseException as error:  # noqa: BLE001 - shown by the assertion below
            failed.append(error)

    def asks_and_then(self: HandingOut, *args: object, **kwargs: object) -> None:
        asked(self, *args, **kwargs)
        other = Thread(target=beside)
        other.start()
        other.join()
        assert not failed, failed

    monkeypatch.setattr(HandingOut, question, asks_and_then)


CHANGED = (409, "stale_data")


@pytest.mark.parametrize("way", _MANAGING)
def test_an_account_that_is_promoted_in_between_is_not_changed(
    office: Office, monkeypatch: pytest.MonkeyPatch, way: str
) -> None:
    target = office.account(VIEWER)

    def promoted() -> None:
        with Session(get_engine()) as session:
            version = UsersService().get(session, target).version
            UsersService().update(session, target, UserAdminUpdate(role=ADMIN.rank, version=version))

    if way == "reactivate":
        with Session(get_engine()) as session:
            UsersService().set_active(session, target, active=False)
    _in_between(monkeypatch, "subject", promoted)
    method, path, body = _MANAGING[way]
    assert office.asks(method, f"users/{target}{path}", **body) == CHANGED
    with Session(get_engine()) as session:
        kept = session.get_one(User, target)
        assert (kept.role, kept.is_active, kept.hashed_password) == (ADMIN.rank, way != "reactivate", "x")
        assert kept.email != "changed@example.test"


@pytest.mark.parametrize("before", [VIEWER, None], ids=["another role", "none"])
@pytest.mark.parametrize("method", ["PUT", "DELETE"])
def test_a_rung_that_is_replaced_in_between_stays(
    office: Office, monkeypatch: pytest.MonkeyPatch, method: str, before: Role | None
) -> None:
    subject = uuid.uuid4()
    if before is not None:
        office.rung(subject, before)
    _in_between(monkeypatch, "module_role", lambda: office.rung(subject, ADMIN))
    body = {"role_rank": EDITOR.rank} if method == "PUT" else {}
    status, _ = office.asks(method, f"access/subjects/{subject}/module-roles/notes", **body)

    if method == "DELETE" and before is None:
        assert status == 204, "nothing was there to ask about, and nothing is taken away"
        return
    assert status == 409
    with Session(get_engine()) as session:
        assert ModuleRoleService().highest_rank(session, subject, "notes") == ADMIN.rank


# --------------------------------------------------------------------------- #
# what somebody does to their own authority
# --------------------------------------------------------------------------- #
def test_somebody_gives_up_a_right_of_their_own(office: Office) -> None:
    own = office.grant(office.caller.id, DELETE)
    assert office.asks("DELETE", f"access/grants/{own}") == (204, None)


def test_somebody_leaves_the_group_their_right_came_from(office: Office) -> None:
    group = office.group()
    office.grant(group, DELETE)
    own = office.account(EDITOR)
    office.caller = Principal(id=own, role=EDITOR)
    with Session(get_engine()) as session:
        GroupsService().add_member(session, group, own)
    assert office.asks("DELETE", f"groups/{group}/members/{own}") == (204, None)


def test_somebody_lowers_and_gives_up_their_own_rung(office: Office) -> None:
    office.rung(office.caller.id, ADMIN)
    path = f"access/subjects/{office.caller.id}/module-roles/notes"
    assert office.asks("PUT", path, role_rank=EDITOR.rank) == (200, None)
    assert office.asks("DELETE", path) == (204, None)


# --------------------------------------------------------------------------- #
# what counts as held
# --------------------------------------------------------------------------- #
def test_a_rung_at_a_rank_the_app_declares_no_more_gives_the_caller_nothing(office: Office) -> None:
    with Session(get_engine()) as session:
        ModuleRoleService().assign(session, office.caller.id, "notes", 35)
    path = f"access/subjects/{uuid.uuid4()}/module-roles/notes"

    assert office.asks("PUT", path, role_rank=ADMIN.rank) == REFUSED
    assert office.asks("PUT", path, role_rank=EDITOR.rank) == (200, None)


def test_a_machine_hands_out_what_it_holds_and_no_more(office: Office) -> None:
    office.caller = Principal(id=uuid.uuid4(), role=EDITOR, kind="service")
    office.grant(office.caller.id, DELETE)
    body = {"subject_id": str(uuid.uuid4())}

    assert office.asks("POST", "access/grants", **body, permission=DELETE.name) == (201, None)
    assert office.asks("POST", "access/grants", **body, permission=APPROVE.name) == REFUSED


def test_who_may_manage_may_hand_out_the_seeing_that_comes_with_it(office: Office) -> None:
    office.as_(VIEWER).grant(office.caller.id, ACCESS_MANAGE.assign(EDITOR, min_role=VIEWER))
    office.grant(office.caller.id, USERS_MANAGE.assign(EDITOR, min_role=VIEWER))
    body = {"subject_id": str(uuid.uuid4())}

    assert office.asks("POST", "access/grants", **body, permission=USERS_READ.name) == (201, None)
    assert office.asks("POST", "access/grants", **body, permission=GROUPS_READ.name) == REFUSED
