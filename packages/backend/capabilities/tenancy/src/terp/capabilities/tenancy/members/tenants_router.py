"""``/tenancy``: the tenants of the app. Opening, renaming and closing them, and who runs each.

There is no delete. A closed tenant lets nobody in and keeps its rows, and can be opened again.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session

from terp.core import (
    SIGNED_IN,
    AuthenticationError,
    HandingOutDep,
    ModuleAccess,
    ModuleSpec,
    NotFoundError,
    Page,
    PaginationDep,
    Policy,
    Principal,
    SessionDep,
    WriteSessionDep,
    get_principal,
    operation,
    route_policy,
)

from terp.capabilities.tenancy.context import tenant_context
from terp.capabilities.tenancy.members._people import account, members_read
from terp.capabilities.tenancy.members.models import Tenant
from terp.capabilities.tenancy.members.operations import (
    TENANTS_ADD_ADMINISTRATOR,
    TENANTS_CREATE,
    TENANTS_GET,
    TENANTS_LEAVE,
    TENANTS_LIST,
    TENANTS_MINE,
    TENANTS_UPDATE,
)
from terp.capabilities.tenancy.members.permissions import TENANTS_MANAGE, TENANTS_READ
from terp.capabilities.tenancy.members.schemas import (
    AdministratorAdd,
    MemberRead,
    OwnTenantRead,
    TenantCreate,
    TenantRead,
    TenantUpdate,
)
from terp.capabilities.tenancy.members.service import MembersService, TenantsService

if TYPE_CHECKING:
    from terp.capabilities.tenancy.members.memberships import Accounts

_NAME = Query(None, max_length=200, description="Only tenants whose name contains this text.")


def _read(tenant: Tenant, member_count: int, is_own: bool) -> TenantRead:
    return TenantRead(
        id=tenant.id,
        name=tenant.name,
        is_active=tenant.is_active,
        member_count=member_count,
        is_own=is_own,
        version=tenant.version,
        created_at=tenant.created_at,
        updated_at=tenant.updated_at,
    )


def build_tenants_module(accounts: Accounts) -> ModuleSpec:
    """The module that manages the tenants of the app."""
    router = APIRouter(tags=["tenancy"])
    service, members = TenantsService(), MembersService()

    def read(session: Session, caller: uuid.UUID, *tenants: Tenant) -> list[TenantRead]:
        ids = [tenant.id for tenant in tenants]
        counts, own = service.member_counts(session, ids), service.own(session, caller, ids)
        return [_read(tenant, counts.get(tenant.id, 0), tenant.id in own) for tenant in tenants]

    @router.get("/", response_model=Page[TenantRead])
    @operation(TENANTS_LIST)
    def list_tenants(
        session: SessionDep,
        pagination: PaginationDep,
        handing_out: HandingOutDep,
        name: str | None = _NAME,
        is_active: bool | None = Query(None, description="Only open tenants (true) or closed ones (false)."),
    ) -> Page[TenantRead]:
        rows, total = service.list(
            session,
            skip=pagination.skip,
            limit=pagination.limit,
            filters={"name": name or None, "is_active": is_active},
        )
        return Page[TenantRead].of(read(session, handing_out.caller, *rows), total, pagination)

    @router.post("/", response_model=TenantRead, status_code=201)
    @operation(TENANTS_CREATE)
    def create_tenant(payload: TenantCreate, session: WriteSessionDep, handing_out: HandingOutDep) -> TenantRead:
        first = None
        if payload.administrator is not None:
            role = handing_out.model.administrator_role.rank
            handing_out.role(role)
            first = account(accounts, session, payload.administrator), role
        return read(session, handing_out.caller, service.open(session, payload.name, first=first))[0]

    @router.get("/mine", response_model=Page[OwnTenantRead])
    @route_policy(Policy(read=SIGNED_IN, write=SIGNED_IN))
    @operation(TENANTS_MINE)
    def list_own_tenants(
        session: SessionDep,
        pagination: PaginationDep,
        name: str | None = _NAME,
        principal: Principal | None = Depends(get_principal),
    ) -> Page[OwnTenantRead]:
        if principal is None:
            raise AuthenticationError()
        rows, total = service.of(
            session, principal.id, name=name, skip=pagination.skip, limit=pagination.limit
        )
        return Page[OwnTenantRead].of([OwnTenantRead(id=row.id, name=row.name) for row in rows], total, pagination)

    @router.get("/{tenant_id}", response_model=TenantRead)
    @operation(TENANTS_GET)
    def get_tenant(tenant_id: uuid.UUID, session: SessionDep, handing_out: HandingOutDep) -> TenantRead:
        return read(session, handing_out.caller, service.get(session, tenant_id))[0]

    @router.patch("/{tenant_id}", response_model=TenantRead)
    @operation(TENANTS_UPDATE)
    def update_tenant(
        tenant_id: uuid.UUID, payload: TenantUpdate, session: WriteSessionDep, handing_out: HandingOutDep
    ) -> TenantRead:
        return read(session, handing_out.caller, service.update(session, tenant_id, payload))[0]

    @router.post("/{tenant_id}/administrators", response_model=MemberRead, status_code=201)
    @operation(TENANTS_ADD_ADMINISTRATOR)
    def add_administrator(
        tenant_id: uuid.UUID, payload: AdministratorAdd, session: WriteSessionDep, handing_out: HandingOutDep
    ) -> MemberRead:
        role = handing_out.model.administrator_role.rank
        handing_out.role(role)
        tenant = service.get(session, tenant_id)
        subject = account(accounts, session, payload.email)
        with tenant_context(tenant.id):
            held = members.of(session, subject)
            # Somebody with a higher role there keeps it. One the app declares no more is not higher.
            keeps = held is not None and held.role >= role and handing_out.model.has_rank(held.role)
            member = held if keeps else members.give(session, subject, role)
        return members_read(accounts, session, [member])[0]

    @router.delete("/{tenant_id}/administrators/me", status_code=204)
    @operation(TENANTS_LEAVE)
    def leave_tenant(tenant_id: uuid.UUID, session: SessionDep, handing_out: HandingOutDep) -> None:
        # Here and not with the other members: there a write counts only while its writer still belongs.
        with tenant_context(service.get(session, tenant_id).id):
            if (own := members.of(session, handing_out.caller)) is None:
                raise NotFoundError()
            members.delete(session, own.id)

    return ModuleSpec(
        name="tenancy",
        router=router,
        services=(TenantsService,),
        access=ModuleAccess.platform_only(
            reason="who may work in which tenant is decided for the whole app, above any single module",
        ),
        policy=Policy(read=TENANTS_READ, write=TENANTS_MANAGE),
    )


__all__ = ["build_tenants_module"]
