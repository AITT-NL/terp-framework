"""A small app with tenants for the tests of ADR 0284: invoices and claims per tenant, countries for all."""

from __future__ import annotations

import uuid
from typing import Any, ClassVar

from fastapi import APIRouter
from fastapi.testclient import TestClient
from sqlmodel import Field, Session, SQLModel

from terp.capabilities.access import ACCESS_OPERATIONS, AccessService, enforce_permission, resolve_module_rank
from terp.capabilities.auth import AUTH_OPERATIONS, build_me_module
from terp.capabilities.identity import IdentityService, User
from terp.capabilities.tenancy import TENANCY_OPERATIONS, Memberships, TenantScopedMixin, TenantScopedService, tenant_context
from terp.capabilities.tenancy.members import MembersService, TenantsService
from terp.capabilities.users import USERS_OPERATIONS
from terp.capabilities.users.router import module as users_module
from terp.core import (
    ADMIN,
    EDITOR,
    PER_TENANT,
    VIEWER,
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    ControlPlane,
    ModuleAccess,
    ModuleSpec,
    OperationCatalog,
    OwnedMixin,
    Permission,
    PermissionModel,
    Policy,
    Principal,
    Role,
    RowAccess,
    SessionDep,
    WriteSessionDep,
    app_wide,
    create_app,
    route_policy,
)
from terp.core.db import get_engine
from terp.core.tenants import TENANT_HEADER

from .write_fixtures import seed_row

#: What somebody has who is nothing in the app outside their tenants.
GUEST = Role("guest", rank=1)
OWNER = Role("owner", rank=40)
SEND = Permission("invoices.send", min_role=VIEWER, held_from=EDITOR)
MODEL = PermissionModel(roles=(GUEST, VIEWER, EDITOR, ADMIN, OWNER), permissions=(SEND,), administrator=ADMIN)


class Invoice(BaseTable, TenantScopedMixin, table=True):
    __tablename__ = "tenant_office_invoice"
    row_access: ClassVar[RowAccess] = RowAccess.shared(reason="the people of a tenant send its invoices together")
    number: str = Field(max_length=50)


class Claim(BaseTable, TenantScopedMixin, OwnedMixin, table=True):
    __tablename__ = "tenant_office_claim"
    row_access: ClassVar[RowAccess] = RowAccess.owner(seen_by=ADMIN)
    number: str = Field(max_length=50)


class Diary(BaseTable, OwnedMixin, table=True):
    """Of the whole app, and still read from a module that is per tenant."""

    __tablename__ = "tenant_office_diary"
    row_access: ClassVar[RowAccess] = RowAccess.owner(seen_by=ADMIN)
    number: str = Field(max_length=50)


class Numbered(BaseSchema):
    number: str = Field(max_length=50)


class NumberedUpdate(BaseUpdateSchema):
    number: str = Field(default_factory=lambda: None, max_length=50)


class InvoiceService(TenantScopedService[Invoice, Numbered, NumberedUpdate]):
    model = Invoice


class ClaimService(TenantScopedService[Claim, Numbered, NumberedUpdate]):
    model = Claim


class DiaryService(BaseService[Diary, Numbered, NumberedUpdate]):
    model = Diary


class Country(BaseTable, table=True):
    __tablename__ = "tenant_office_country"
    row_access: ClassVar[RowAccess] = RowAccess.shared(reason="everybody uses the same countries")
    number: str = Field(max_length=50)


class CountryService(BaseService[Country, Numbered, NumberedUpdate]):
    model = Country


class Numbers(BaseSchema):
    numbers: list[str]


def _numbers(service: Any, session: Session) -> Numbers:
    return Numbers(numbers=sorted(row.number for row in service.list(session, skip=0, limit=100)[0]))


def invoices(**changes: Any) -> ModuleSpec:
    """Per tenant: read by a viewer, written by an editor, sent by whoever holds ``invoices.send``."""
    router = APIRouter()

    @router.get("/", response_model=Numbers)
    def read(session: SessionDep) -> Numbers:
        return _numbers(InvoiceService(), session)

    @router.post("/", response_model=str)
    def write(payload: Numbered, session: WriteSessionDep) -> str:
        return InvoiceService().create(session, payload).number

    @router.post("/send", response_model=str)
    @route_policy(Policy(read=VIEWER, write=SEND))
    def send() -> str:
        return "sent"

    @router.get("/claims", response_model=Numbers)
    def claims(session: SessionDep) -> Numbers:
        return _numbers(ClaimService(), session)

    @router.get("/diaries", response_model=Numbers)
    def diaries(session: SessionDep) -> Numbers:
        return _numbers(DiaryService(), session)

    @router.get("/price", response_model=str)
    @route_policy(Policy.public(reason="the price list is on the website"))
    def price() -> str:
        return "10"

    return ModuleSpec(
        **{
            "name": "invoices",
            "router": router,
            "services": (InvoiceService, ClaimService),
            "permissions": (SEND,),
            "policy": Policy.default(),
            "tenancy": PER_TENANT,
            "access": ModuleAccess(label="Invoices", assignable=True),
        }
        | changes
    )


def countries(**changes: Any) -> ModuleSpec:
    """One for the whole app: read by a viewer, written by an editor."""
    router = APIRouter()

    @router.get("/", response_model=Numbers)
    def read(session: SessionDep) -> Numbers:
        return _numbers(CountryService(), session)

    @router.post("/", response_model=str)
    def write(payload: Numbered, session: WriteSessionDep) -> str:
        return CountryService().create(session, payload).number

    @router.get("/invoices", response_model=Numbers)
    @route_policy(Policy(read=GUEST, write=EDITOR))
    def of_the_tenant(session: SessionDep) -> Numbers:
        """What the caller's tenant has, for a page that is not per tenant itself."""
        return _numbers(InvoiceService(), session)

    @router.get("/claims", response_model=Numbers)
    @route_policy(Policy(read=GUEST, write=EDITOR))
    def claims_of_the_tenant(session: SessionDep) -> Numbers:
        return _numbers(ClaimService(), session)

    return ModuleSpec(
        **{
            "name": "countries",
            "router": router,
            "services": (CountryService,),
            "policy": Policy.default(),
            "tenancy": app_wide(reason="every tenant uses the same list"),
        }
        | changes
    )


def compose(*specs: ModuleSpec, model: PermissionModel = MODEL, **changes: Any) -> Any:
    """The app, with or without tenants, and whoever ``office.caller`` is as its caller."""
    settings = {
        "control_plane": ControlPlane(
            permissions=model,
            operations=OperationCatalog(
                operations=(*USERS_OPERATIONS, *ACCESS_OPERATIONS, *AUTH_OPERATIONS, *TENANCY_OPERATIONS)
            ),
        ),
        "permission_enforcer": enforce_permission,
        "module_rank_resolver": resolve_module_rank,
        "tenancy": Memberships(IdentityService(permission_model=model)),
    } | changes
    return create_app(specs, **settings)


class Office:
    """The app, its people and tenants, and who asks in which tenant."""

    def __init__(self, *extra: ModuleSpec, model: PermissionModel = MODEL, **changes: Any) -> None:
        self.caller: Principal | None = None
        self.model = model
        me = build_me_module(IdentityService(permission_model=model).current_user)
        self.app = compose(
            invoices(), countries(), users_module, me, *extra,
            model=model, **{"principal_provider": lambda: self.caller} | changes,
        )
        self.http = TestClient(self.app)

    def person(self, role: Role = GUEST, *, email: str | None = None) -> Principal:
        with Session(get_engine()) as session:
            user = User(email=email or f"{uuid.uuid4().hex}@example.test", hashed_password="x", role=role.rank)
            seed_row(session, user)
            session.commit()
            return Principal(id=user.id, role=role)

    def tenant(self, name: str, **people: tuple[Principal, Role]) -> uuid.UUID:
        with Session(get_engine()) as session:
            tenant = TenantsService().open(session, name).id
            for person, role in people.values():
                self.joins(person, tenant, role)
            return tenant

    def joins(self, person: Principal, tenant: uuid.UUID, role: Role) -> uuid.UUID:
        with Session(get_engine()) as session, tenant_context(tenant):
            return MembersService().give(session, person.id, role.rank).id

    def leaves(self, person: Principal, tenant: uuid.UUID) -> None:
        with Session(get_engine()) as session, tenant_context(tenant):
            member = MembersService().of(session, person.id)
            assert member is not None
            MembersService().delete(session, member.id)

    def grant(self, person: Principal, permission: str) -> None:
        with Session(get_engine()) as session:
            AccessService().grant(session, person.id, permission)

    def asks(
        self, method: str, path: str, *, by: Principal | None, in_: uuid.UUID | str | None = None, **body: object
    ) -> tuple[int, Any]:
        """The status, and the refusal's code or the answer (the numbers themselves, of a list)."""
        self.caller = by
        headers = {} if in_ is None else {TENANT_HEADER: str(in_)}
        answer = self.http.request(method, f"/api/v1/{path}", json=body or None, headers=headers)
        said = answer.json() if answer.content else None
        if answer.status_code >= 400:
            return answer.status_code, said["code"]
        return answer.status_code, said["numbers"] if isinstance(said, dict) and "numbers" in said else said


def seed(row: SQLModel) -> None:
    with Session(get_engine()) as session:
        seed_row(session, row)
        session.commit()


__all__ = [
    "GUEST",
    "MODEL",
    "OWNER",
    "SEND",
    "Claim",
    "ClaimService",
    "Country",
    "CountryService",
    "Diary",
    "DiaryService",
    "Invoice",
    "InvoiceService",
    "Office",
    "compose",
    "countries",
    "invoices",
    "seed",
]
