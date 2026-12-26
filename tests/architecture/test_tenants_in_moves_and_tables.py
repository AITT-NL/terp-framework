"""A role in a tenant also decides which moves somebody makes, and every table is judged (ADR 0284)."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from types import SimpleNamespace
from typing import ClassVar

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Field

from terp.capabilities.identity import IdentityService
from terp.capabilities.tenancy import Memberships, TenantScopedMixin, TenantScopedService
from terp.capabilities.tenancy.members.tenants_router import build_tenants_module
from terp.core import (
    EDITOR,
    PER_TENANT,
    VIEWER,
    AuditAction,
    AuthenticationError,
    BaseTable,
    ModuleSpec,
    Permission,
    PermissionModel,
    Policy,
    RowAccess,
    Rules,
    Transitions,
    WriteSessionDep,
    app_wide,
    build_crud_router,
    get_session,
    route_policy,
)
from terp.core.tenants import tenancy_refusal

from .tenant_office import MODEL, Country, CountryService, InvoiceService, Numbered, NumberedUpdate, Office, seed

APPROVE = Permission("permits.approve", min_role=VIEWER, held_from=EDITOR)


class Permit(BaseTable, TenantScopedMixin, table=True):
    __tablename__ = "tenant_office_permit"
    row_access: ClassVar[RowAccess] = RowAccess.shared(reason="the people of a tenant decide on its permits together")
    number: str = Field(max_length=50)
    status: str = Field(default="asked", max_length=16)
    rules: ClassVar[Rules] = Rules(
        Transitions(
            "permit.flow", "status", initial="asked", moves={("asked", "approved"): APPROVE},
            says="A permit is asked for before it is approved.",
        )
    )


class PermitService(TenantScopedService[Permit, Numbered, NumberedUpdate]):
    model = Permit


def _permits() -> ModuleSpec:
    router = APIRouter()

    @router.post("/{permit_id}/approve", response_model=str)
    @route_policy(Policy(read=VIEWER, write=VIEWER))
    def approve(permit_id: uuid.UUID, session: WriteSessionDep) -> str:
        """Everybody of the tenant may ask; the move itself says who may do it."""
        service = PermitService()
        permit = service.get(session, permit_id)
        permit.status = "approved"
        return service._save(session, permit, AuditAction.UPDATED).status

    return ModuleSpec(
        name="permits", router=router, services=(PermitService,), permissions=(APPROVE,),
        policy=Policy.default(), tenancy=PER_TENANT,
    )


@pytest.mark.parametrize("role", [VIEWER, EDITOR], ids=["viewer there", "editor there"])
def test_the_role_in_the_tenant_decides_about_a_move(terp_module_db: Callable[..., None], role) -> None:
    office = Office(
        _permits(),
        model=PermissionModel(roles=MODEL.roles, permissions=(*MODEL.permissions, APPROVE), administrator=MODEL.administrator),
    )
    terp_module_db()
    person = office.person()
    north, south = office.tenant("North", p=(person, role)), office.tenant("South", p=(person, EDITOR))
    here, there = Permit(number="n1", tenant_id=north), Permit(number="s1", tenant_id=south)
    ids = here.id, there.id
    seed(here)
    seed(there)

    answer = office.asks("POST", f"permits/{ids[0]}/approve", by=person, in_=north)

    assert answer == ((200, "approved") if role is EDITOR else (403, "permission_denied"))
    assert office.asks("POST", f"permits/{ids[1]}/approve", by=person, in_=north) == (404, "not_found")
    assert office.asks("POST", f"permits/{ids[1]}/approve", by=person, in_=south) == (200, "approved")


def test_every_table_in_the_folder_of_a_module_is_judged_not_only_the_one_of_a_service() -> None:
    """A table without a service would otherwise be shared by every tenant without anybody saying so."""
    package = Country.__module__
    spec = SimpleNamespace(
        name="office", tenancy=PER_TENANT, access=None, router=None, services=(), ownership=SimpleNamespace(package=package)
    )
    refused = tenancy_refusal([spec])  # type: ignore[list-item]
    assert refused is not None
    assert "'Country'" in refused and "'Diary'" in refused and "'Invoice'" not in refused
    spec.tenancy = app_wide(reason="one for everybody")
    refused = tenancy_refusal([spec])  # type: ignore[list-item]
    assert refused is not None
    assert "'Invoice'" in refused and "'Claim'" in refused and "'Country'" not in refused
    spec.ownership = SimpleNamespace(package=package.removesuffix("ice"))
    assert tenancy_refusal([spec]) is None, "a folder whose name only begins the same is another module"  # type: ignore[list-item]


def test_a_table_belongs_to_the_module_whose_folder_it_is_in_and_not_to_the_one_around_it() -> None:
    inner = Country.__module__
    outer = inner.rpartition(".")[0] or inner
    around = SimpleNamespace(
        name="around", tenancy=app_wide(reason="one for everybody"), access=None, router=None, services=(),
        ownership=SimpleNamespace(package=outer),
    )
    within = SimpleNamespace(
        name="within", tenancy=app_wide(reason="one for everybody"), access=None, router=None, services=(),
        ownership=SimpleNamespace(package=inner),
    )
    refused = tenancy_refusal([around, within])  # type: ignore[list-item]
    assert refused is not None
    assert "module 'within' is app-wide and the rows of its table 'Invoice'" in refused
    assert "module 'around' is app-wide and the rows of its table 'Invoice'" not in refused


def test_a_table_with_generated_routes_only_is_judged_too() -> None:
    routes = build_crud_router(
        CountryService(), read_schema=Numbered, create_schema=Numbered, update_schema=NumberedUpdate
    )
    spec = ModuleSpec(name="lands", router=routes, policy=Policy.default(), tenancy=PER_TENANT)
    refused = tenancy_refusal([spec])
    assert refused is not None and "every tenant would see the rows of its table 'Country'" in refused


def test_a_table_is_judged_where_its_service_is_declared_and_not_by_the_folder_it_is_in() -> None:
    around = SimpleNamespace(
        name="around", tenancy=app_wide(reason="one for everybody"), access=None, router=None, services=(),
        ownership=SimpleNamespace(package=Country.__module__),
    )
    invoices = SimpleNamespace(
        name="invoices", tenancy=PER_TENANT, access=None, router=None, services=(InvoiceService,), ownership=None
    )
    refused = tenancy_refusal([around, invoices])  # type: ignore[list-item]
    assert refused is not None
    assert "'Invoice'" not in refused and "module 'around' is app-wide and the rows of its table 'Claim'" in refused


def test_the_routes_ask_who_somebody_is_also_when_nothing_guards_them(terp_module_db: Callable[..., None]) -> None:
    app = FastAPI()
    app.include_router(build_tenants_module(IdentityService()).router)
    app.dependency_overrides[get_session] = lambda: None
    with pytest.raises(AuthenticationError):
        TestClient(app).get("/mine")


def test_the_tenant_of_the_work_at_hand_is_the_one_that_is_bound() -> None:
    memberships, tenant = Memberships(IdentityService()), uuid.uuid4()
    with memberships.bind(tenant):
        assert memberships.current() == tenant
        with memberships.bind(None):
            assert memberships.current() is None
    assert memberships.current() is None
