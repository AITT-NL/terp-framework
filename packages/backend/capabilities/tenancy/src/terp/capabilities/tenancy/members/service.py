"""Keep the tenants and their people, through the audited writes every other table has (ADR 0284)."""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence

from sqlalchemy import ColumnElement
from sqlmodel import Session, col, func, select

from terp.core import AuditAction, BaseService, ConflictError, FilterField, write_transaction

from terp.capabilities.tenancy.context import require_tenant, tenant_context
from terp.capabilities.tenancy.members.models import MEMBER_OF, Tenant, TenantMember
from terp.capabilities.tenancy.members.schemas import MemberAdd, MemberUpdate, TenantCreate, TenantUpdate


class MembersService(BaseService[TenantMember, MemberAdd, MemberUpdate]):
    """The people of the current tenant. Without one bound it raises, and it never sees another's."""

    model = TenantMember

    def business_filters(self) -> Sequence[ColumnElement[bool]]:
        return (MEMBER_OF == require_tenant(),)

    def of(self, session: Session, subject: uuid.UUID) -> TenantMember | None:
        """What *subject* is in this tenant, if anything."""
        return session.exec(self.base_query().where(TenantMember.subject_id == subject)).first()

    def add(self, session: Session, subject: uuid.UUID, role: int) -> TenantMember:
        """Let *subject* belong to this tenant, with the role at rank *role*."""
        if self.of(session, subject) is not None:
            raise ConflictError("This account belongs to the tenant already. Change its role instead.")
        member = TenantMember(tenant_id=require_tenant(), subject_id=subject, role=role)
        return self._save(session, member, AuditAction.CREATED)

    def give(self, session: Session, subject: uuid.UUID, role: int) -> TenantMember:
        """The same for a subject who may belong to it already: it then has that role from now on."""
        member = self.of(session, subject)
        if member is None:
            return self.add(session, subject, role)
        if member.role == role:
            return member
        member.role = role
        return self._save(session, member, AuditAction.UPDATED)


class TenantsService(BaseService[Tenant, TenantCreate, TenantUpdate]):
    model = Tenant
    filterable = (FilterField("name", Tenant.name, op="contains"), FilterField("is_active", Tenant.is_active))

    def __init__(self) -> None:
        self._members = MembersService()

    def open(
        self, session: Session, name: str, *, first: tuple[uuid.UUID, int] | None = None, id: uuid.UUID | None = None
    ) -> Tenant:
        """Make the tenant *name*, with *first*, a subject and a rank, in it. All of it or nothing.

        *id* is for a tenant whose rows exist already, from before the app kept its tenants here.
        """
        made = Tenant(name=name) if id is None else Tenant(id=id, name=name)
        self._refuse_taken(session, name)
        with write_transaction(session):
            tenant = self._save(session, made, AuditAction.CREATED)
            if first is not None:
                with tenant_context(tenant.id):
                    self._members.add(session, *first)
        return tenant

    def update(self, session: Session, entity_id: uuid.UUID, data: TenantUpdate) -> Tenant:
        if data.name is not None:
            self._refuse_taken(session, data.name, by_another_than=entity_id)
        return super().update(session, entity_id, data)

    def _refuse_taken(self, session: Session, name: str, *, by_another_than: uuid.UUID | None = None) -> None:
        """Say in words what the unique name would only refuse. It stays the one that decides."""
        if (found := self.named(session, name)) is not None and found.id != by_another_than:
            raise ConflictError("There is a tenant with this name already. Give this one another name.")

    def named(self, session: Session, name: str) -> Tenant | None:
        return session.exec(self.base_query().where(Tenant.name == name)).first()

    def member_counts(self, session: Session, tenants: Sequence[uuid.UUID]) -> Mapping[uuid.UUID, int]:
        """How many belong to each of *tenants*, in one query."""
        found = session.exec(
            select(MEMBER_OF, func.count()).where(MEMBER_OF.in_(tenants)).group_by(MEMBER_OF)
        ).all()
        return dict(found)

    def own(self, session: Session, subject: uuid.UUID, tenants: Sequence[uuid.UUID]) -> set[uuid.UUID]:
        """Those of *tenants* that *subject* belongs to, also when they are closed."""
        found = session.exec(select(MEMBER_OF).where(TenantMember.subject_id == subject, MEMBER_OF.in_(tenants)))
        return set(found.all())

    def of(
        self, session: Session, subject: uuid.UUID, *, name: str | None, skip: int, limit: int
    ) -> tuple[list[Tenant], int]:
        """The open tenants *subject* belongs to, by name."""
        query = self.base_query().where(
            col(Tenant.is_active).is_(True),
            col(Tenant.id).in_(select(MEMBER_OF).where(TenantMember.subject_id == subject)),
        )
        if name:
            query = query.where(col(Tenant.name).icontains(name, autoescape=True))
        return self._paginate(session, query.order_by(col(Tenant.name)), skip=skip, limit=limit)


__all__ = ["MembersService", "TenantsService"]
