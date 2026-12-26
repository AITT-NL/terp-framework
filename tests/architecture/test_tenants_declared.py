"""An app with tenants says for each module whether it is per tenant, and shows it (ADR 0284)."""

from __future__ import annotations

import ast
import dataclasses
import pathlib
import uuid
from collections.abc import Callable
from typing import Any, ClassVar

import pytest
from fastapi import APIRouter
from sqlmodel import Field, Session

from terp.capabilities.access import ModuleRoleService
from terp.capabilities.identity import IdentityService
from terp.capabilities.tenancy import Memberships
from terp.capabilities.tenancy.members import TenantsService
from terp.cli.access import build_access_graph_for_app, render_access_graph
from terp.core import (
    ADMIN,
    EDITOR,
    PER_TENANT,
    VIEWER,
    BaseService,
    BaseTable,
    ModuleAccess,
    ModuleSpec,
    Policy,
    Principal,
    Role,
    RowAccess,
    app_wide,
    route_policy,
)
from terp.core.authz_changes import authority_changes
from terp.core.authz_surface import authz_surface
from terp.core.db import get_engine
from terp.core.handing_out import HandingOut
from terp.core.tenants import TenantRequiredError

from .tenant_office import (
    MODEL,
    SEND,
    CountryService,
    InvoiceService,
    Numbered,
    NumberedUpdate,
    Office,
    compose,
    countries,
    invoices,
)


def _by_module(app: Any) -> dict[str, dict]:
    return {module["name"]: module for module in build_access_graph_for_app(app)["modules"]}


class SharedInTenant(BaseTable, table=True):
    """Not of one tenant, and its module is: so the table says why."""

    __tablename__ = "tenant_office_shared"
    row_access: ClassVar[RowAccess] = RowAccess.shared(reason="everybody picks from the same list")
    tenancy: ClassVar = app_wide(reason="the same kinds of invoice for every tenant")
    number: str = Field(max_length=50)


class SharedInTenantService(BaseService[SharedInTenant, Numbered, NumberedUpdate]):
    model = SharedInTenant


# --------------------------------------------------------------------------- #
# what stops the app from starting
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("spec", "says"),
    [
        (lambda: countries(tenancy=None), "module 'countries' does not say whether it is per tenant"),
        (lambda: countries(services=(InvoiceService,)), "'countries' is app-wide and the rows of its table 'Invoice'"),
        (lambda: invoices(services=(CountryService,)), "every tenant would see the rows of its table 'Country'"),
    ],
    ids=["says nothing", "a tenant's rows app-wide", "shared rows per tenant"],
)
def test_an_app_with_tenants_does_not_start_when_a_module_leaves_open_whose_rows_it_has(
    spec: Callable[[], ModuleSpec], says: str
) -> None:
    with pytest.raises(RuntimeError, match=says):
        compose(spec())
    compose(spec(), tenancy=None), "an app without tenants is asked nothing"


def test_every_module_that_does_not_fit_is_named_at_once() -> None:
    with pytest.raises(RuntimeError) as refused:
        compose(invoices(tenancy=None), countries(tenancy=None))
    assert "'invoices'" in str(refused.value) and "'countries'" in str(refused.value)


def test_a_shared_table_in_a_module_per_tenant_says_why_on_the_table() -> None:
    compose(invoices(services=(InvoiceService, SharedInTenantService)))


@pytest.mark.parametrize("said", [PER_TENANT, "per tenant", None], ids=["per tenant", "a word", "nothing"])
def test_only_a_reason_makes_a_table_shared(monkeypatch: pytest.MonkeyPatch, said: object) -> None:
    monkeypatch.setattr(SharedInTenant, "tenancy", said)
    with pytest.raises(RuntimeError, match="SharedInTenant"):
        compose(invoices(services=(InvoiceService, SharedInTenantService)))


@pytest.mark.parametrize("reason", ["", "   "])
def test_app_wide_needs_a_reason(reason: str) -> None:
    with pytest.raises(ValueError, match="says why"):
        app_wide(reason=reason)


def test_a_module_says_it_with_the_two_words_there_are() -> None:
    with pytest.raises((TypeError, ValueError), match="tenancy"):
        countries(tenancy="per tenant")


def test_what_an_app_passes_by_position_keeps_its_place() -> None:
    """``read_only`` was the twelfth and still is: ``tenancy`` is taken by name only."""
    old = [field.name for field in dataclasses.fields(ModuleSpec) if not field.kw_only]
    assert (old.index("tenant_scoped"), old.index("read_only")) == (10, 11)
    assert "tenancy" not in old


def test_a_module_that_runs_the_platform_is_app_wide_for_the_reason_it_gave() -> None:
    platform = ModuleAccess.platform_only(reason="it is about every account")
    compose(countries(tenancy=None, access=platform))
    with pytest.raises((TypeError, ValueError, RuntimeError), match="tenan"):
        compose(countries(tenancy=PER_TENANT, access=platform, services=()))


def test_the_modules_that_manage_tenants_come_with_the_app_and_only_once() -> None:
    memberships = Memberships(IdentityService())
    assert {"tenancy", "tenancy_members"} <= set(_by_module(compose(tenancy=memberships)))
    assert not any("tenancy" in name for name in _by_module(compose(invoices(), tenancy=None)))


# --------------------------------------------------------------------------- #
# what the record and the commands show
# --------------------------------------------------------------------------- #
def test_the_access_view_shows_which_modules_are_per_tenant_and_why_the_others_are_not() -> None:
    app = compose(invoices(), countries())
    shown = _by_module(app)
    assert shown["invoices"]["tenancy"] == {"per_tenant": True, "reason": None}
    assert shown["countries"]["tenancy"] == {"per_tenant": False, "reason": "every tenant uses the same list"}
    assert shown["tenancy"]["tenancy"]["per_tenant"] is False
    text = render_access_graph(build_access_graph_for_app(app))
    assert "\n  tenants each has its own" in text and "every tenant uses the same list" in text


def test_an_app_without_tenants_shows_nothing_of_them_and_its_record_stays_as_it_was() -> None:
    app = compose(invoices(), countries(), tenancy=None)
    assert all("tenancy" not in module for module in _by_module(app).values())
    assert "\n  tenants " not in render_access_graph(build_access_graph_for_app(app))
    record = authz_surface(build_access_graph_for_app(app))
    assert not any("per_tenant" in entry for entry in record["modules"])


def test_the_record_tells_per_tenant_and_each_change_of_it_asks_for_a_look() -> None:
    def record(**changes: object) -> dict:
        return authz_surface(build_access_graph_for_app(compose(invoices(**changes), countries())))

    before, after = record(), record(tenancy=app_wide(reason="now for everybody"), services=())
    for was, now, says in ((before, after, "no longer per tenant"), (after, before, "is per tenant now")):
        found = [entry for entry in authority_changes(was, now) if "per tenant" in entry["change"]]
        assert len(found) == 1, found
        (change,) = found
        assert change["widens"] is True and says in change["change"], change
    assert authority_changes(before, before) == []


# --------------------------------------------------------------------------- #
# what the browser hears about the caller
# --------------------------------------------------------------------------- #
def test_the_browser_hears_in_which_tenant_somebody_works_and_what_they_are_there(terp_module_db) -> None:
    office = Office()
    terp_module_db()
    person, nobody = office.person(), office.person(VIEWER)
    north, south = office.tenant("North", p=(person, ADMIN)), office.tenant("South", p=(person, VIEWER))

    def me(by: object, **where: object) -> dict:
        status, answer = office.asks("GET", "me/", by=by, **where)
        assert status == 200
        return answer

    def where(answer: dict) -> tuple[object, bool]:
        return answer["tenancy"]["current"], answer["tenancy"]["several"]

    in_north, in_south = me(person, in_=north), me(person, in_=south)
    assert where(in_north) == ({"id": str(north), "name": "North", "role_name": "admin"}, True)
    assert where(in_south) == ({"id": str(south), "name": "South", "role_name": "viewer"}, True)
    # In each module that is per tenant and in no other, and apart from what they were given in a module.
    both = {"invoices", "tenancy_members"}
    assert in_north["tenancy"]["module_ranks"] == dict.fromkeys(both, ADMIN.rank)
    assert in_south["tenancy"]["module_ranks"] == dict.fromkeys(both, VIEWER.rank)
    assert in_north["module_ranks"] == {}
    assert ("terp.members.manage" in in_north["permissions"], "terp.members.manage" in in_south["permissions"]) == (True, False)
    outside = {"terp.users.read", "terp.tenants.read", "terp.access.read"}
    assert not outside & set(in_north["permissions"]), "whoever runs a tenant runs nothing outside it"
    assert me(person)["tenancy"] == {"current": None, "several": True, "module_ranks": {"invoices": 0, "tenancy_members": 0}}, "still to choose"
    assert where(me(nobody)) == (None, False)
    office.leaves(person, south)
    assert where(me(person)) == ({"id": str(north), "name": "North", "role_name": "admin"}, False)


def test_the_browser_hears_that_a_role_in_the_tenant_is_gone(terp_module_db) -> None:
    office = Office()
    terp_module_db()
    person = office.person()
    office.tenant("North", p=(person, Role("gone", rank=77)))
    told = office.asks("GET", "me/", by=person)[1]["tenancy"]
    assert (told["current"]["role_name"], set(told["module_ranks"].values())) == (None, {0})


def test_the_browser_hears_of_a_role_inside_a_module_only_where_it_counts(terp_module_db) -> None:
    office = Office()
    terp_module_db()
    person = office.person()
    north, south = office.tenant("North", p=(person, VIEWER)), office.tenant("South", p=(person, VIEWER))
    with Session(get_engine()) as session:
        ModuleRoleService().assign(session, person.id, "invoices", EDITOR.rank)
        ModuleRoleService().assign(session, person.id, "countries", EDITOR.rank)

    def told(**where: object) -> tuple[dict, bool]:
        answer = office.asks("GET", "me/", by=person, **where)[1]
        return answer["module_ranks"], SEND.name in answer["permissions"]

    assert told(in_=north) == ({"invoices": EDITOR.rank}, True), "countries takes no roles of its own"
    assert told() == ({}, False), "with none chosen the guard refuses, so nothing is promised"
    with Session(get_engine()) as session:
        ModuleRoleService().assign(session, person.id, "invoices", 77)
    assert told(in_=south) == ({"invoices": 0}, False), "a rank the app declares no more gives nothing"


def test_a_role_in_the_app_promises_nothing_per_tenant_before_there_is_a_tenant(terp_module_db) -> None:
    office = Office()
    terp_module_db()
    editor = office.person(EDITOR)

    def told(**where: object) -> set[str]:
        return {SEND.name, "terp.members.read"} & set(office.asks("GET", "me/", by=editor, **where)[1]["permissions"])

    assert office.asks("POST", "invoices/send", by=editor) == (403, "no_tenant")
    assert told() == set()
    north = office.tenant("North", p=(editor, VIEWER))
    assert office.asks("POST", "invoices/send", by=editor, in_=north) == (200, "sent")
    assert told(in_=north) == {SEND.name}


def test_both_people_who_open_every_screen_for_terp_verify_work_in_one_tenant(terp_module_db) -> None:
    from terp.cli.backend_reads_child import sign_in

    office = Office()
    terp_module_db()
    admin = sign_in(office.app)
    lowest = sign_in(office.app, beside=admin)
    for person, role in ((admin, "owner"), (lowest, "guest")):
        by = Principal(id=person.id, role=next(one for one in office.model.roles if one.name == role))
        told = office.asks("GET", "me/", by=by)[1]["tenancy"]
        assert (told["current"]["id"], told["current"]["role_name"], told["several"]) == (str(admin.tenant), role, False)


def test_a_right_that_the_whole_app_asks_for_too_is_told_without_a_tenant(terp_module_db) -> None:
    router = APIRouter()

    @router.post("/", response_model=str)
    @route_policy(Policy(read=VIEWER, write=SEND))
    def send() -> str:
        return "sent"

    letters = ModuleSpec(
        name="letters", router=router, policy=Policy.default(), tenancy=app_wide(reason="the app sends its own letters")
    )
    office = Office(letters)
    terp_module_db()
    editor = office.person(EDITOR)
    assert office.asks("POST", "letters/", by=editor) == (200, "sent")
    assert SEND.name in office.asks("GET", "me/", by=editor)[1]["permissions"]


def test_an_app_that_keeps_no_tenants_itself_gets_none_from_terp_verify(terp_module_db) -> None:
    from terp.cli.backend_reads_child import sign_in

    office = Office(tenancy=None)
    terp_module_db()
    admin = sign_in(office.app)
    with Session(get_engine()) as session:
        assert TenantsService().list(session, skip=0, limit=1)[1] == 0
    assert sign_in(office.app, beside=admin).tenant == admin.tenant


def test_a_role_in_a_tenant_is_handed_out_where_there_is_one(terp_module_db) -> None:
    """The routes always have one. Code of an app that asks from an app-wide module may not."""
    terp_module_db()
    with Session(get_engine()) as session, pytest.raises(TenantRequiredError):
        HandingOut(session=session, model=MODEL, caller=uuid.uuid4(), rank=ADMIN.rank).tenant_role(VIEWER.rank)


def test_the_browser_hears_nothing_of_tenants_from_an_app_without_them(terp_module_db) -> None:
    office = Office(tenancy=None)
    terp_module_db()
    assert office.asks("GET", "me/", by=office.person(EDITOR))[1]["tenancy"] is None


def test_an_app_whose_guard_was_never_told_of_tenants_keeps_working(terp_module_db) -> None:
    """``tenancy=`` is a choice of the app: the same modules run without it, on the role in the app."""
    app_without = Office(tenancy=None)
    terp_module_db()
    viewer = app_without.person(VIEWER)
    assert app_without.asks("GET", "countries/", by=viewer) == (200, [])
    assert app_without.asks("GET", "countries/", by=viewer, in_="anything") == (200, []), "and asks no header"


def test_every_module_of_the_framework_says_what_it_is_and_none_is_forgotten() -> None:
    """Each can be mounted in an app with tenants as it is, also the ones that a function makes."""
    home = pathlib.Path(__file__).parents[2] / "packages/backend/capabilities"
    made_in: dict[str, int] = {}
    for path in sorted(home.glob("*/src/terp/capabilities/**/*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "ModuleSpec":
                said = {keyword.arg for keyword in node.keywords}
                platform = "platform_only" in ast.unparse(node)
                assert "tenancy" in said or platform, f"{path.relative_to(home)}:{node.lineno} does not say it"
                made_in[path.parent.name] = made_in.get(path.parent.name, 0) + 1
    assert len(made_in) >= 12, made_in
