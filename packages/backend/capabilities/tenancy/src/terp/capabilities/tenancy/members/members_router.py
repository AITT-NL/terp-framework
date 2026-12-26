"""``/tenancy_members``: who belongs to the tenant this request is about, and with which role.

Per tenant, so the administrator of one tenant manages its people without being anything in the app.
Nobody gives a role above their own there, or changes somebody who has one (ADR 0283).
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from fastapi import APIRouter

from terp.core import (
    PER_TENANT,
    ConflictError,
    HandingOutDep,
    ModuleSpec,
    Page,
    PaginationDep,
    Policy,
    SessionDep,
    WriteSessionDep,
    operation,
)
from terp.core.handing_out import HandingOut

from terp.capabilities.tenancy.members._people import account, members_read, refuse_undeclared_role
from terp.capabilities.tenancy.members.models import TenantMember
from terp.capabilities.tenancy.members.operations import (
    MEMBERS_ADD,
    MEMBERS_LIST,
    MEMBERS_REMOVE,
    MEMBERS_UPDATE,
)
from terp.capabilities.tenancy.members.permissions import MEMBERS_MANAGE, MEMBERS_READ
from terp.capabilities.tenancy.members.schemas import MemberAdd, MemberRead, MemberUpdate
from terp.capabilities.tenancy.members.service import MembersService

if TYPE_CHECKING:
    from terp.capabilities.tenancy.members.memberships import Accounts


class OwnMembershipError(ConflictError):
    """409: the caller would change their own role, or leave. Then a tenant could be left to nobody.

    Whoever manages the tenants of the app leaves one they helped through ``/tenancy``.
    """

    code = "own_membership"
    default_message = "You cannot change your own role or take yourself out. Ask another administrator."


def _judged(member: TenantMember, handing_out: HandingOut) -> TenantMember:
    """*member*, unless they hold more here than the caller does, or are the caller."""
    if member.subject_id == handing_out.caller:
        raise OwnMembershipError()
    handing_out.tenant_role(member.role)
    return member


def build_members_module(accounts: Accounts) -> ModuleSpec:
    """The module that manages the people of one tenant."""
    router = APIRouter(tags=["tenancy"])
    service = MembersService()

    @router.get("/", response_model=Page[MemberRead])
    @operation(MEMBERS_LIST)
    def list_members(session: SessionDep, pagination: PaginationDep) -> Page[MemberRead]:
        rows, total = service.list(session, skip=pagination.skip, limit=pagination.limit)
        return Page[MemberRead].of(members_read(accounts, session, rows), total, pagination)

    @router.post("/", response_model=MemberRead, status_code=201)
    @operation(MEMBERS_ADD)
    def add_member(payload: MemberAdd, session: WriteSessionDep, handing_out: HandingOutDep) -> MemberRead:
        refuse_undeclared_role(handing_out.model, payload.role)
        handing_out.tenant_role(payload.role)
        member = service.add(session, account(accounts, session, payload.email), payload.role)
        return members_read(accounts, session, [member])[0]

    @router.patch("/{member_id}", response_model=MemberRead)
    @operation(MEMBERS_UPDATE)
    def update_member(
        member_id: uuid.UUID, payload: MemberUpdate, session: WriteSessionDep, handing_out: HandingOutDep
    ) -> MemberRead:
        refuse_undeclared_role(handing_out.model, payload.role)
        member = _judged(service.get(session, member_id), handing_out)
        handing_out.tenant_role(payload.role)
        return members_read(accounts, session, [service.update(session, member.id, payload)])[0]

    @router.delete("/{member_id}", status_code=204)
    @operation(MEMBERS_REMOVE)
    def remove_member(member_id: uuid.UUID, session: SessionDep, handing_out: HandingOutDep) -> None:
        service.delete(session, _judged(service.get(session, member_id), handing_out).id)

    return ModuleSpec(
        name="tenancy_members",
        router=router,
        services=(MembersService,),
        tenancy=PER_TENANT,
        policy=Policy(read=MEMBERS_READ, write=MEMBERS_MANAGE),
    )


__all__ = ["OwnMembershipError", "build_members_module"]
