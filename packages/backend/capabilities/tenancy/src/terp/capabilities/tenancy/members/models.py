"""The tenants of an app, and who belongs to which one with which role (ADR 0284).

``subject_id`` has no foreign key, as a grant's has none: a person and a service account are both
a subject, and this package does not import the store of either.
"""

from __future__ import annotations

import uuid
from typing import ClassVar

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, col

from terp.core import BaseTable, OnDelete, Ref, RowAccess, app_wide
from terp.core.tenants import ModuleTenancy


class Tenant(BaseTable, table=True):
    """A part of the app with people and rows of its own. Closed, nobody works in it any more."""

    __tablename__ = "tenancy_tenant"
    row_access: ClassVar[RowAccess] = RowAccess.shared(
        reason="the tenants are the structure of the app, which whoever may manage them manages together"
    )

    name: str = Field(max_length=200, unique=True, index=True)
    is_active: bool = Field(default=True)


class TenantMember(BaseTable, table=True):
    """One fact: *subject ``subject_id`` has the role at rank ``role`` in tenant ``tenant_id``*."""

    __tablename__ = "tenancy_member"
    row_access: ClassVar[RowAccess] = RowAccess.shared(
        reason="who belongs to a tenant is managed together by whoever may manage its members"
    )
    tenancy: ClassVar[ModuleTenancy] = app_wide(
        reason="the guard reads it to find out which tenant a request is about, so before there is one"
    )
    __table_args__ = (UniqueConstraint("tenant_id", "subject_id", name="uq_tenancy_member_tenant_subject"),)

    tenant_id: uuid.UUID = Ref("tenancy_tenant.id", on_delete=OnDelete.NO_ACTION)
    subject_id: uuid.UUID = Field(index=True)
    role: int


#: The tenant of a membership, for the queries of this package.
MEMBER_OF = col(TenantMember.tenant_id)  # arch-allow-no-manual-scope-filtering: this IS the table that says who belongs to which tenant; the guard reads it before one is bound, so the central filter cannot hold it
