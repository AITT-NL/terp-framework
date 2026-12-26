"""What ``create_app(tenancy=...)`` asks, answered from the two tables of this package (ADR 0284)."""

from __future__ import annotations

import uuid
from collections.abc import Collection, Mapping, Sequence
from contextlib import AbstractContextManager
from typing import Protocol

from sqlmodel import Session, col, select

from terp.core import ModuleSpec
from terp.core.tenants import TenantAccess

from terp.capabilities.tenancy.context import current_tenant_id, tenant_context
from terp.capabilities.tenancy.members.members_router import build_members_module
from terp.capabilities.tenancy.members.models import MEMBER_OF, Tenant, TenantMember
from terp.capabilities.tenancy.members.tenants_router import build_tenants_module


class Accounts(Protocol):
    """Where the app keeps its accounts. ``IdentityService`` is one."""

    def account_id(self, session: Session, email: str) -> uuid.UUID | None:
        """The account with this e-mail address."""
        ...

    def account_names(self, session: Session, ids: Collection[uuid.UUID]) -> Mapping[uuid.UUID, str]:
        """What to call each of *ids*: an address, or the name of a service account."""
        ...


class Memberships:
    """The tenants of the app and who belongs to them, for ``create_app(tenancy=...)``."""

    def __init__(self, accounts: Accounts) -> None:
        #: Where ``terp tenant`` looks somebody up too.
        self.accounts = accounts
        #: Mounted by ``create_app``: ``/tenancy`` for the app, ``/tenancy_members`` for one tenant.
        self.modules: Sequence[ModuleSpec] = (build_tenants_module(accounts), build_members_module(accounts))

    def tenants_of(
        self, session: Session, subject: uuid.UUID, *, only: uuid.UUID | None = None
    ) -> Sequence[TenantAccess]:
        """The open tenants *subject* belongs to: *only* that one, or else the first two by name."""
        query = (
            select(Tenant.id, Tenant.name, TenantMember.role)
            .join(TenantMember, MEMBER_OF == col(Tenant.id))
            .where(TenantMember.subject_id == subject, col(Tenant.is_active).is_(True))
        )
        query = query.order_by(col(Tenant.name)).limit(2) if only is None else query.where(Tenant.id == only)
        return [TenantAccess(*row) for row in session.exec(query).all()]

    def ranks_of(self, session: Session, subject: uuid.UUID) -> Mapping[uuid.UUID, int]:
        """The rank *subject* has in every tenant, closed ones too."""
        held = select(MEMBER_OF, TenantMember.role).where(TenantMember.subject_id == subject)
        return dict(session.exec(held).all())

    def bind(self, tenant: uuid.UUID | None) -> AbstractContextManager[None]:
        return tenant_context(tenant)

    def current(self) -> uuid.UUID | None:
        return current_tenant_id()


__all__ = ["Accounts", "Memberships"]
