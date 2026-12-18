"""``tickets`` table model — composes the kernel ``BaseTable`` (UUID + timestamps + OCC)."""

from __future__ import annotations

from typing import ClassVar

from sqlmodel import Field

from terp.capabilities.tenancy import TenantScopedMixin
from terp.core import BaseTable, RowAccess


class Ticket(BaseTable, TenantScopedMixin, table=True):
    """``id`` / ``created_at`` / ``updated_at`` / ``version`` are inherited — never redeclared."""

    __tablename__ = "ticket"
    # Who sees and changes these rows (`terp guide ownership`): the answer the profile means.
    row_access: ClassVar[RowAccess] = RowAccess.shared(
        reason="scaffolded with the tenant-private profile: tenancy keeps other tenants' "
        "rows out, and within a tenant every caller the module's policy admits "
        "reads and changes every row"
    )

    name: str = Field(max_length=200, index=True)
    notes: str = Field(default="", max_length=400)
