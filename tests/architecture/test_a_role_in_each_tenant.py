"""Somebody works in several tenants with a role in each, and nowhere else (ADR 0284)."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextvars import Context

import pytest
from fastapi import APIRouter, Depends, Request
from sqlmodel import Session

from terp.capabilities.access import ModuleRoleService, require_permission
from terp.capabilities.tenancy import tenant_context
from terp.capabilities.tenancy.members import MembersService, TenantsService
from terp.capabilities.tenancy.members.schemas import TenantUpdate
from terp.core import (
    ADMIN,
    EDITOR,
    PER_TENANT,
    VIEWER,
    ModuleSpec,
    Policy,
    Principal,
    Role,
    SecurityConfig,
    SessionDep,
    WriteSessionDep,
)
from terp.core.db import get_engine
from terp.core.request_authorization import request_authorization
from terp.core.security import CorsPolicy
from terp.core.tenants import TENANT_HEADER

from .test_structured_logs import captured
from .tenant_office import GUEST, OWNER, SEND, Claim, Diary, InvoiceService, Numbered, Office, seed


@pytest.fixture
def office(terp_module_db: Callable[..., None]) -> Office:
    made = Office()
    terp_module_db()
    return made


# --------------------------------------------------------------------------- #
# who gets in where
# --------------------------------------------------------------------------- #
def test_a_role_counts_in_its_own_tenant_and_only_there(office: Office) -> None:
    person = office.person()
    north, south = office.tenant("North", p=(person, EDITOR)), office.tenant("South", p=(person, VIEWER))

    assert office.asks("POST", "invoices/", by=person, in_=north, number="n1") == (200, "n1")
    assert office.asks("POST", "invoices/", by=person, in_=south, number="s1") == (403, "permission_denied")
    assert office.asks("GET", "invoices/", by=person, in_=north) == (200, ["n1"])
    assert office.asks("GET", "invoices/", by=person, in_=south) == (200, []), "another tenant's rows stay there"


@pytest.mark.parametrize("role", [VIEWER, EDITOR, ADMIN, OWNER], ids=lambda role: role.name)
def test_a_role_in_a_tenant_gives_nothing_in_a_module_for_the_whole_app(office: Office, role: Role) -> None:
    person = office.person()
    north = office.tenant("North", p=(person, role))
    for method, path, body in (("GET", "countries/", {}), ("POST", "countries/", {"number": "NL"}), ("GET", "users/", {})):
        assert office.asks(method, path, by=person, in_=north, **body) == (403, "permission_denied")


def test_a_role_in_the_app_counts_in_each_tenant_somebody_belongs_to_and_in_no_other(office: Office) -> None:
    runs_the_app = office.person(ADMIN)
    north, south = office.tenant("North", p=(runs_the_app, VIEWER)), office.tenant("South")
    assert office.asks("POST", "invoices/", by=runs_the_app, in_=north, number="n1")[0] == 200
    assert office.asks("GET", "invoices/", by=runs_the_app, in_=south) == (403, "not_a_member")


def test_a_role_in_the_tenant_holds_a_permission_that_comes_with_it(office: Office) -> None:
    editor, viewer = office.person(), office.person()
    north = office.tenant("North", e=(editor, EDITOR), v=(viewer, VIEWER))
    office.grant(viewer, "invoices.other")
    assert office.asks("POST", "invoices/send", by=editor, in_=north) == (200, "sent")
    assert office.asks("POST", "invoices/send", by=viewer, in_=north) == (403, "permission_denied")
    office.grant(viewer, SEND.name)
    assert office.asks("POST", "invoices/send", by=viewer, in_=north) == (200, "sent"), "or somebody is granted it"


def test_a_check_of_the_route_itself_counts_the_role_in_the_tenant_of_the_caller_and_of_nobody_else(
    terp_module_db: Callable[..., None],
) -> None:
    """``require_permission`` asks what the guard asked, and whoever asks about another gets no tenant role."""
    router = APIRouter()

    @router.get("/", response_model=str, dependencies=[Depends(require_permission(SEND))])
    def read() -> str:
        return "asked"

    @router.get("/ranks/{subject}", response_model=str)
    def ranks(subject: uuid.UUID, request: Request, session: SessionDep) -> str:
        context = request_authorization(request)
        assert context is not None and context.module_rank is not None
        return str(context.module_rank(active_session=session, subject_id=subject))

    office = Office(
        ModuleSpec(name="asked", router=router, policy=Policy.default(), permissions=(SEND,), tenancy=PER_TENANT)
    )
    terp_module_db()
    editor, viewer = office.person(), office.person()
    north = office.tenant("North", e=(editor, EDITOR), v=(viewer, VIEWER))
    assert office.asks("GET", "asked/", by=editor, in_=north) == (200, "asked")
    assert office.asks("GET", "asked/", by=viewer, in_=north) == (403, "permission_denied")
    assert office.asks("GET", f"asked/ranks/{viewer.id}", by=viewer, in_=north) == (200, "10")
    assert office.asks("GET", f"asked/ranks/{editor.id}", by=viewer, in_=north) == (200, "0")


def test_the_higher_one_counts_of_a_role_in_the_tenant_and_one_in_the_module(office: Office) -> None:
    person = office.person()
    north = office.tenant("North", p=(person, VIEWER))
    with Session(get_engine()) as session:
        ModuleRoleService().assign(session, person.id, "invoices", EDITOR.rank)
    assert office.asks("POST", "invoices/", by=person, in_=north, number="n1")[0] == 200
    office.joins(person, north, EDITOR)
    with Session(get_engine()) as session:
        ModuleRoleService().assign(session, person.id, "invoices", VIEWER.rank)
    assert office.asks("POST", "invoices/", by=person, in_=north, number="n2")[0] == 200


def test_a_role_in_the_tenant_that_the_app_declares_no_more_gives_nothing(office: Office) -> None:
    person = office.person()
    north = office.tenant("North", p=(person, Role("gone", rank=999)))
    assert office.asks("GET", "invoices/", by=person, in_=north) == (403, "permission_denied")


# --------------------------------------------------------------------------- #
# which tenant a request is about
# --------------------------------------------------------------------------- #
def test_whoever_belongs_to_one_tenant_need_not_name_it(office: Office) -> None:
    person = office.person()
    office.tenant("North", p=(person, EDITOR))
    assert office.asks("POST", "invoices/", by=person, number="n1") == (200, "n1")


def test_whoever_belongs_to_several_is_asked_which_and_not_put_in_one(office: Office) -> None:
    person = office.person(ADMIN)
    office.tenant("North", p=(person, EDITOR))
    office.tenant("South", p=(person, EDITOR))
    assert office.asks("POST", "invoices/", by=person, number="?") == (403, "tenant_required")


def test_whoever_belongs_to_none_hears_that(office: Office) -> None:
    assert office.asks("GET", "invoices/", by=office.person(ADMIN)) == (403, "no_tenant")


@pytest.mark.parametrize("named", ["North", "", str(uuid.UUID(int=1))])
def test_a_name_that_is_no_tenant_of_the_caller_lets_nobody_in(office: Office, named: str) -> None:
    person = office.person(ADMIN)
    office.tenant("North", p=(person, ADMIN))
    assert office.asks("GET", "invoices/", by=person, in_=named) == (403, "not_a_member")


def test_a_closed_tenant_lets_nobody_in_and_does_not_count_as_a_choice(office: Office) -> None:
    person, runs_the_app = office.person(), office.person(ADMIN)
    north, south = office.tenant("North", p=(person, EDITOR)), office.tenant("South", p=(person, VIEWER))
    assert office.asks("PATCH", f"tenancy/{north}", by=runs_the_app, version=1, is_active=False)[0] == 200
    assert office.asks("GET", "invoices/", by=person, in_=north) == (403, "not_a_member")
    assert office.asks("GET", "invoices/", by=person) == (200, []), "South is the only one left"
    assert office.asks("PATCH", f"tenancy/{north}", by=runs_the_app, version=2, is_active=True)[0] == 200
    assert office.asks("GET", "invoices/", by=person, in_=north)[0] == 200
    assert south != north


def test_leaving_a_tenant_counts_at_once(office: Office) -> None:
    person = office.person()
    north = office.tenant("North", p=(person, EDITOR))
    assert office.asks("GET", "invoices/", by=person, in_=north)[0] == 200
    office.leaves(person, north)
    assert office.asks("GET", "invoices/", by=person, in_=north) == (403, "not_a_member")


def test_nobody_signed_in_is_asked_to_sign_in_and_a_public_route_asks_nobody(office: Office) -> None:
    north = office.tenant("North")
    assert office.asks("GET", "invoices/", by=None, in_=north) == (401, "authentication_required")
    assert office.asks("GET", "invoices/price", by=None) == (200, "10")
    assert office.asks("GET", "invoices/price", by=office.person()) == (200, "10"), "also without a tenant"


def test_a_page_for_the_whole_app_reads_the_rows_of_the_callers_tenant_and_no_others(office: Office) -> None:
    person = office.person()
    north, south = office.tenant("North", p=(person, EDITOR)), office.tenant("South", p=(person, EDITOR))
    office.asks("POST", "invoices/", by=person, in_=north, number="n1")
    assert office.asks("GET", "countries/invoices", by=person, in_=north) == (200, ["n1"])
    assert office.asks("GET", "countries/invoices", by=person, in_=south) == (200, [])
    for named in (None, uuid.uuid4()):
        assert office.asks("GET", "countries/invoices", by=person, in_=named) == (200, []), "no tenant, no rows"


# --------------------------------------------------------------------------- #
# whose rows somebody sees
# --------------------------------------------------------------------------- #
def test_the_administrator_of_a_tenant_sees_every_private_row_of_that_tenant_and_of_nothing_else(office: Office) -> None:
    boss, colleague = office.person(), office.person()
    north = office.tenant("North", b=(boss, ADMIN), c=(colleague, EDITOR))
    south = office.tenant("South", b=(boss, VIEWER), c=(colleague, EDITOR))
    for tenant, number in ((north, "north"), (south, "south")):
        seed(Claim(number=number, tenant_id=tenant, owner_id=colleague.id))
    seed(Diary(number="private", owner_id=colleague.id))

    assert office.asks("GET", "invoices/claims", by=boss, in_=north) == (200, ["north"])
    assert office.asks("GET", "invoices/claims", by=boss, in_=south) == (200, []), "only a viewer there"
    assert office.asks("GET", "invoices/diaries", by=boss, in_=north) == (200, []), "it belongs to no tenant"
    assert office.asks("GET", "invoices/claims", by=colleague, in_=south) == (200, ["south"])
    # On a page for the whole app the role in the tenant gives nothing, so only one's own rows are there.
    assert office.asks("GET", "countries/claims", by=boss, in_=north) == (200, [])
    assert office.asks("GET", "countries/claims", by=colleague, in_=north) == (200, ["north"])


# --------------------------------------------------------------------------- #
# what changes while a request is under way
# --------------------------------------------------------------------------- #
def _slow_invoice(meanwhile: Callable[[], None]) -> ModuleSpec:
    """A route that writes an invoice while somebody else does *meanwhile*."""
    router = APIRouter()

    @router.post("/", response_model=str)
    def write(payload: Numbered, session: WriteSessionDep) -> str:
        with ThreadPoolExecutor(1) as other:
            other.submit(Context().run, meanwhile).result()
        return InvoiceService().create(session, payload).number

    return ModuleSpec(name="slow", router=router, policy=Policy.default(), tenancy=PER_TENANT)


@pytest.mark.parametrize("what", ["left", "lowered", "closed", "nothing"])
def test_a_write_is_refused_when_its_writer_lost_the_tenant_before_it_was_kept(
    terp_module_db: Callable[..., None], what: str
) -> None:
    where: dict[str, object] = {}

    def meanwhile() -> None:
        person, north = where["person"], where["north"]
        assert isinstance(person, Principal) and isinstance(north, uuid.UUID)
        with Session(get_engine()) as session, tenant_context(north):
            if what == "left":
                member = MembersService().of(session, person.id)
                assert member is not None
                MembersService().delete(session, member.id)
            elif what == "lowered":
                MembersService().give(session, person.id, VIEWER.rank)
            elif what == "closed":
                TenantsService().update(session, north, TenantUpdate(version=1, is_active=False))

    office = Office(_slow_invoice(meanwhile))
    terp_module_db()
    person = office.person()
    north = office.tenant("North", p=(person, EDITOR), other=(office.person(), VIEWER))
    where.update(person=person, north=north)

    answer = office.asks("POST", "slow/", by=person, in_=north, number="late")

    reader = office.person()
    office.joins(reader, north, VIEWER)
    kept = answer[0] == 200
    assert kept is (what == "nothing"), answer
    if what != "closed":
        assert office.asks("GET", "invoices/", by=reader, in_=north) == (200, ["late"] if kept else [])


# --------------------------------------------------------------------------- #
# what is said about it
# --------------------------------------------------------------------------- #
def test_the_log_names_the_tenant_of_a_request_and_why_somebody_was_refused(office: Office) -> None:
    person = office.person()
    north = office.tenant("North", p=(person, VIEWER))
    with captured() as lines:
        office.asks("GET", "invoices/", by=person, in_=north)
        office.asks("GET", "invoices/", by=person, in_=uuid.uuid4())
    seen = [(line.get("tenant"), line["guard"]["reason"]) for line in lines if line.get("event") == "http.access"]
    assert seen == [(str(north), "allowed_in_module"), (None, "not_a_member")]


def test_a_browser_on_another_origin_may_name_the_tenant() -> None:
    assert TENANT_HEADER in CorsPolicy(allow_origins=("https://app.example.test",)).allow_headers
    assert SecurityConfig().cors.allow_headers.count(TENANT_HEADER) == 1


def test_a_guest_in_the_app_is_nothing_outside_their_tenants(office: Office) -> None:
    """The role the tests give everybody: it opens no page of its own."""
    assert office.asks("GET", "countries/", by=office.person(GUEST)) == (403, "permission_denied")
