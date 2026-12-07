"""``projects`` table model — a tenant-scoped resource (rows isolated per tenant).

Composes the tenancy capability's
:class:`~terp.capabilities.tenancy.TenantScopedMixin`: ``tenant_id`` is stamped on
create by the scoped service, and every read is filtered to the caller's tenant by
the registered scope predicate (ADR 0017) — the module writes no
``WHERE tenant_id = ...`` clause.
"""

from __future__ import annotations

from typing import ClassVar

from sqlmodel import Field

from terp.capabilities.tenancy import TenantScopedMixin
from terp.core import BaseTable, RowAccess


class Project(BaseTable, TenantScopedMixin, table=True):
    """A tenant-scoped project.

    ``id`` / ``created_at`` / ``updated_at`` / ``version`` are inherited from
    ``BaseTable``; ``tenant_id`` from ``TenantScopedMixin``.
    """

    __tablename__ = "project"
    row_access: ClassVar[RowAccess] = RowAccess.shared(
        reason="a tenant's projects are its members' common work; tenancy keeps other tenants out"
    )

    name: str = Field(max_length=200, index=True)
