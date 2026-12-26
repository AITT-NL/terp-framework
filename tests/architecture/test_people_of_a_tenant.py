"""Who opens tenants and who says who belongs to them, through the routes that do it (ADR 0284)."""

from __future__ import annotations

import uuid
from collections.abc import Callable

import pytest
from sqlmodel import Session, select

from terp.capabilities.audit import AuditEvent, persist_audit
from terp.capabilities.identity.models import ServiceAccount
from terp.capabilities.tenancy.members import Tenant
from terp.core import ADMIN, EDITOR, VIEWER, PermissionModel, Principal, Role
from terp.core.db import get_engine

from .tenant_office import GUEST, MODEL, OWNER, Office, seed

MEMBERS = "tenancy_members/"


@pytest.fixture
def office(terp_module_db: Callable[..., None]) -> Office:
    made = Office()
    terp_module_db()
    return made


def _named(answer: tuple[int, dict]) -> dict[str | None, int]:
    assert answer[0] == 200, answer
    return {row["name"]: row["role"] for row in answer[1]["items"]}


# --------------------------------------------------------------------------- #
# the tenants of the app
# --------------------------------------------------------------------------- #
def test_whoever_runs_the_app_opens_a_tenant_with_somebody_who_runs_it(terp_module_db: Callable[..., None]) -> None:
    office = Office(audit_sink=persist_audit)
    terp_module_db()
    root, boss = office.person(ADMIN), office.person(email="boss@example.test")

    status, made = office.asks("POST", "tenancy/", by=root, name="North", administrator="Boss@Example.test")

    assert (status, made["name"], made["is_active"], made["member_count"]) == (201, "North", True, 1)
    assert _named(office.asks("GET", MEMBERS, by=boss)) == {"boss@example.test": ADMIN.rank}
    assert office.asks("GET", f"tenancy/{made['id']}", by=root) == (200, made)
    with Session(get_engine()) as session:
        kept = {(row.target_type, row.action) for row in session.exec(select(AuditEvent)).all()}
    assert kept == {("Tenant", "created"), ("TenantMember", "created")}


def test_a_tenant_whose_administrator_has_no_account_is_not_opened_halfway(office: Office) -> None:
    root = office.person(ADMIN)
    answer = office.asks("POST", "tenancy/", by=root, name="North", administrator="nobody@example.test")
    assert answer == (404, "no_such_account")
    assert office.asks("GET", "tenancy/", by=root)[1]["total"] == 0


def test_two_tenants_cannot_have_one_name(office: Office) -> None:
    root = office.person(ADMIN)
    assert office.asks("POST", "tenancy/", by=root, name="North")[0] == 201
    assert office.asks("POST", "tenancy/", by=root, name="North")[0] == 409
    status, south = office.asks("POST", "tenancy/", by=root, name="South")
    assert (status, south["member_count"]) == (201, 0)
    assert office.asks("PATCH", f"tenancy/{south['id']}", by=root, version=1, name="North")[0] == 409
    assert office.http.post("/api/v1/tenancy/", json={"name": "North"}).json()["detail"].startswith("There is a tenant")
    for version, name in ((1, "South"), (1, "West")):
        status, changed = office.asks("PATCH", f"tenancy/{south['id']}", by=root, version=version, name=name)
        assert (status, changed["name"]) == (200, name), "its own name is not taken"


def test_the_list_of_tenants_is_searched_and_counts_the_people_of_each(office: Office) -> None:
    root, one, two = office.person(ADMIN), office.person(), office.person()
    north, _ = office.tenant("North", a=(one, VIEWER), b=(two, EDITOR)), office.tenant("South", a=(one, VIEWER))
    assert office.asks("PATCH", f"tenancy/{north}", by=root, version=1, is_active=False)[0] == 200

    def found(query: str = "") -> dict[str, int]:
        return {row["name"]: row["member_count"] for row in office.asks("GET", f"tenancy/{query}", by=root)[1]["items"]}

    assert found() == {"North": 2, "South": 1}
    assert found("?name=ort") == {"North": 2}
    assert found("?is_active=true") == {"South": 1}


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_the_administrator_of_a_tenant_manages_no_tenants(office: Office, method: str) -> None:
    boss = office.person()
    north = office.tenant("North", b=(boss, OWNER))
    body = {"name": "Mine"} if method == "POST" else {}
    assert office.asks(method, "tenancy/", by=boss, in_=north, **body) == (403, "permission_denied")


def test_everybody_finds_the_open_tenants_they_belong_to_and_no_others(office: Office) -> None:
    root, person = office.person(ADMIN), office.person()
    north, south = office.tenant("North", p=(person, VIEWER)), office.tenant("South", p=(person, VIEWER))
    office.tenant("Theirs", r=(root, VIEWER))

    def mine(query: str = "") -> list[str]:
        status, page = office.asks("GET", f"tenancy/mine{query}", by=person)
        assert (status, page["total"]) == (200, len(page["items"]))
        assert all(set(row) == {"id", "name"} for row in page["items"])
        return [row["name"] for row in page["items"]]

    assert mine() == ["North", "South"]
    assert (mine("?name=SOU"), mine("?name=%25"), mine("?name=their")) == (["South"], [], [])
    office.asks("PATCH", f"tenancy/{north}", by=root, version=1, is_active=False)
    assert mine() == ["South"]
    assert office.asks("GET", "tenancy/mine", by=None) == (401, "authentication_required")
    assert south


# --------------------------------------------------------------------------- #
# the people of one tenant
# --------------------------------------------------------------------------- #
def test_the_administrator_of_a_tenant_manages_its_people_and_nobody_elses(office: Office) -> None:
    boss, person = office.person(email="boss@example.test"), office.person(email="p@example.test")
    north, south = office.tenant("North", b=(boss, ADMIN)), office.tenant("South", p=(person, VIEWER))

    status, made = office.asks("POST", MEMBERS, by=boss, in_=north, email="P@example.test", role=EDITOR.rank)
    assert (status, made["name"], made["role"]) == (201, "p@example.test", EDITOR.rank)
    assert _named(office.asks("GET", MEMBERS, by=boss, in_=north)) == {"boss@example.test": 30, "p@example.test": 20}
    assert office.asks("POST", MEMBERS, by=boss, in_=north, email="p@example.test", role=VIEWER.rank)[0] == 409

    changed = office.asks("PATCH", f"{MEMBERS}{made['id']}", by=boss, in_=north, version=1, role=VIEWER.rank)
    assert (changed[0], changed[1]["role"]) == (200, VIEWER.rank)
    assert office.asks("PATCH", f"{MEMBERS}{made['id']}", by=boss, in_=north, version=1, role=20) == (409, "stale_data")

    elsewhere = office.joins(person, south, VIEWER)
    for method, body in (("PATCH", {"version": 1, "role": 10}), ("DELETE", {})):
        assert office.asks(method, f"{MEMBERS}{elsewhere}", by=boss, in_=north, **body) == (404, "not_found")
    assert office.asks("GET", MEMBERS, by=boss, in_=south) == (403, "not_a_member")

    assert office.asks("DELETE", f"{MEMBERS}{made['id']}", by=boss, in_=north) == (204, None)
    assert _named(office.asks("GET", MEMBERS, by=boss, in_=north)) == {"boss@example.test": 30}
    assert office.asks("GET", "invoices/", by=person, in_=south)[0] == 200, "still in the other one"


@pytest.mark.parametrize(("role", "reads"), [(VIEWER, 403), (EDITOR, 403), (ADMIN, 200), (OWNER, 200)], ids=str)
def test_the_people_of_a_tenant_are_managed_by_its_administrator_only(office: Office, role: Role, reads: int) -> None:
    person = office.person()
    north = office.tenant("North", p=(person, role))
    assert office.asks("GET", MEMBERS, by=person, in_=north)[0] == reads
    office.person(email="new@example.test")
    added = office.asks("POST", MEMBERS, by=person, in_=north, email="new@example.test", role=VIEWER.rank)
    assert added[0] == (201 if reads == 200 else 403)


def test_nobody_gives_a_role_above_their_own_in_the_tenant_or_touches_who_has_one(office: Office) -> None:
    boss, owner, person = office.person(), office.person(), office.person(email="p@example.test")
    north = office.tenant("North", b=(boss, ADMIN), o=(owner, OWNER))
    kept, own = office.joins(owner, north, OWNER), office.joins(boss, north, ADMIN)
    refused = (403, "exceeds_own_authority")

    assert office.asks("POST", MEMBERS, by=boss, in_=north, email="p@example.test", role=OWNER.rank) == refused
    assert office.asks("PATCH", f"{MEMBERS}{kept}", by=boss, in_=north, version=1, role=VIEWER.rank) == refused
    assert office.asks("DELETE", f"{MEMBERS}{kept}", by=boss, in_=north) == refused
    under = office.joins(person, north, VIEWER)
    assert office.asks("PATCH", f"{MEMBERS}{under}", by=boss, in_=north, version=1, role=OWNER.rank) == refused
    assert office.asks("PATCH", f"{MEMBERS}{own}", by=owner, in_=north, version=1, role=OWNER.rank)[0] == 200


def test_nobody_changes_or_ends_their_own_place_so_a_tenant_is_never_left_to_nobody(office: Office) -> None:
    for person in (office.person(), office.person(ADMIN)):
        north = office.tenant(f"Of {person.id}", p=(person, ADMIN))
        own = office.joins(person, north, ADMIN)
        assert office.asks("DELETE", f"{MEMBERS}{own}", by=person, in_=north) == (409, "own_membership")
        answer = office.asks("PATCH", f"{MEMBERS}{own}", by=person, in_=north, version=1, role=VIEWER.rank)
        assert answer == (409, "own_membership")


def test_whoever_runs_the_app_leaves_a_tenant_they_helped(office: Office) -> None:
    root, boss = office.person(ADMIN), office.person()
    north, south = office.tenant("North", r=(root, ADMIN), b=(boss, ADMIN)), office.tenant("South", r=(root, ADMIN))
    assert office.asks("DELETE", f"tenancy/{north}/administrators/me", by=boss, in_=north) == (403, "permission_denied")

    def own() -> dict[str, bool]:
        rows = office.asks("GET", "tenancy/", by=root)[1]["items"]
        alone = [office.asks("GET", f"tenancy/{row['id']}", by=root)[1] for row in rows]
        assert alone == rows
        return {row["name"]: row["is_own"] for row in rows}

    office.tenant("West", b=(boss, ADMIN))
    assert office.asks("PATCH", f"tenancy/{south}", by=root, version=1, is_active=False)[1]["is_own"], "closed, and still theirs"
    assert own() == {"North": True, "South": True, "West": False}

    assert office.asks("DELETE", f"tenancy/{north}/administrators/me", by=root, in_=north) == (204, None)

    assert own() == {"North": False, "South": True, "West": False}
    assert office.asks("PATCH", f"tenancy/{south}", by=root, version=2, is_active=True)[0] == 200
    assert office.asks("GET", MEMBERS, by=root, in_=north) == (403, "not_a_member")
    assert office.asks("GET", MEMBERS, by=root, in_=south)[1]["total"] == 1, "only out of the one they named"
    assert office.asks("GET", MEMBERS, by=boss, in_=north)[1]["total"] == 1
    for gone in (north, uuid.uuid4()):
        assert office.asks("DELETE", f"tenancy/{gone}/administrators/me", by=root) == (404, "not_found")


def test_a_role_the_app_does_not_declare_is_refused_with_the_ones_it_does(office: Office) -> None:
    boss, _ = office.person(), office.person(email="p@example.test")
    north = office.tenant("North", b=(boss, ADMIN))
    own = office.joins(boss, north, ADMIN)
    for method, path, body in (
        ("POST", MEMBERS, {"email": "p@example.test", "role": 15}),
        ("PATCH", f"{MEMBERS}{own}", {"version": 1, "role": 15}),
    ):
        assert office.asks(method, path, by=boss, in_=north, **body) == (400, "validation_failed")
        said = office.http.request(method, f"/api/v1/{path}", json=body, headers={"Terp-Tenant": str(north)}).json()
        assert [(item["loc"], item["msg"]) for item in said["details"]][1:] == [
            (str(role.rank), role.name) for role in sorted(MODEL.roles, key=lambda role: role.rank)
        ]


def test_nobody_is_added_who_has_no_account_and_a_service_account_only_by_a_command(office: Office) -> None:
    boss = office.person(email="boss@example.test")
    north = office.tenant("North", b=(boss, ADMIN))
    machine = ServiceAccount(name="importer", client_id="importer", hashed_secret="x", role=GUEST.rank)
    seed(machine)
    with Session(get_engine()) as session:
        found = session.exec(select(ServiceAccount)).one()
    for email in ("nobody@example.test", "importer"):
        assert office.asks("POST", MEMBERS, by=boss, in_=north, email=email, role=10) == (404, "no_such_account")
    gone = uuid.uuid4()
    office.joins(Principal(id=found.id, role=GUEST), north, VIEWER)
    office.joins(Principal(id=gone, role=GUEST), north, EDITOR)
    assert _named(office.asks("GET", MEMBERS, by=boss, in_=north)) == {
        "boss@example.test": 30, "importer": 10, None: 20,
    }


# --------------------------------------------------------------------------- #
# making somebody the administrator of a tenant
# --------------------------------------------------------------------------- #
def test_whoever_runs_the_app_gives_a_tenant_an_administrator_and_lowers_nobody(office: Office) -> None:
    root, person, owner = office.person(ADMIN), office.person(email="p@example.test"), office.person(email="o@example.test")
    north = office.tenant("North", p=(person, VIEWER), o=(owner, OWNER))
    path = f"tenancy/{north}/administrators"

    assert office.asks("POST", path, by=root, email="p@example.test")[1]["role"] == ADMIN.rank
    assert office.asks("GET", MEMBERS, by=person, in_=north)[0] == 200
    assert office.asks("POST", path, by=root, email="o@example.test")[1]["role"] == OWNER.rank
    assert office.asks("POST", path, by=root, email="nobody@example.test") == (404, "no_such_account")
    missing = f"tenancy/{uuid.uuid4()}/administrators"
    assert office.asks("POST", missing, by=root, email="p@example.test") == (404, "not_found")
    assert office.asks("POST", path, by=person, in_=north, email="p@example.test") == (403, "permission_denied")


def test_a_role_that_the_app_declares_no_more_is_not_kept_in_place_of_the_administrators(office: Office) -> None:
    root, person = office.person(ADMIN), office.person(email="p@example.test")
    north = office.tenant("North", p=(person, Role("gone", rank=77)))
    assert office.asks("GET", MEMBERS, by=person, in_=north) == (403, "permission_denied")
    made = office.asks("POST", f"tenancy/{north}/administrators", by=root, email="p@example.test")
    assert (made[0], made[1]["role"]) == (201, ADMIN.rank)
    assert office.asks("GET", MEMBERS, by=person, in_=north)[0] == 200


def test_whoever_manages_tenants_without_running_the_app_makes_no_administrators(
    terp_module_db: Callable[..., None],
) -> None:
    """An app may let an editor open tenants. That does not let the editor hand out a higher role."""
    from terp.capabilities.tenancy import TENANTS_MANAGE

    office = Office(
        model=PermissionModel(
            roles=MODEL.roles, permissions=MODEL.permissions, administrator=ADMIN,
            platform=(TENANTS_MANAGE.assign(EDITOR),),
        )
    )
    terp_module_db()
    editor, _ = office.person(EDITOR), office.person(email="p@example.test")
    refused = (403, "exceeds_own_authority")
    assert office.asks("POST", "tenancy/", by=editor, name="North", administrator="p@example.test") == refused
    status, made = office.asks("POST", "tenancy/", by=editor, name="North")
    assert status == 201
    path = f"tenancy/{made['id']}/administrators"
    assert office.asks("POST", path, by=editor, email="p@example.test") == refused


# --------------------------------------------------------------------------- #
# the account of somebody who runs a tenant
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("closed", [False, True], ids=["open", "closed"])
def test_an_account_that_holds_more_in_a_tenant_is_not_managed_by_somebody_who_does_not(
    terp_module_db: Callable[..., None], closed: bool
) -> None:
    """Otherwise a support desk could reset the password of a tenant's administrator and be them."""
    from terp.capabilities.users import USERS_MANAGE

    office = Office(
        model=PermissionModel(
            roles=MODEL.roles, permissions=MODEL.permissions, administrator=ADMIN,
            platform=(USERS_MANAGE.assign(EDITOR),),
        )
    )
    terp_module_db()
    desk, boss, member, root = office.person(EDITOR), office.person(), office.person(), office.person(ADMIN)
    north = office.tenant("North", b=(boss, ADMIN), m=(member, EDITOR))
    if closed:
        assert office.asks("PATCH", f"tenancy/{north}", by=root, version=1, is_active=False)[0] == 200

    def resets(who: Principal) -> tuple[int, object]:
        return office.asks("POST", f"users/{who.id}/reset-password", by=desk, password="correct horse battery")

    assert resets(boss) == (403, "exceeds_own_authority")
    assert resets(member)[0] == 200
    office.joins(desk, north, ADMIN)
    assert resets(boss)[0] == 200, "who holds the same may"


def test_a_table_of_tenants_keeps_one_place_per_person(office: Office) -> None:
    from sqlalchemy.exc import IntegrityError

    from terp.capabilities.tenancy.members import TenantMember

    person = office.person()
    north = office.tenant("North", p=(person, VIEWER))
    with pytest.raises(IntegrityError):
        seed(TenantMember(tenant_id=north, subject_id=person.id, role=10))
    with pytest.raises(IntegrityError):
        seed(Tenant(name="North"))
