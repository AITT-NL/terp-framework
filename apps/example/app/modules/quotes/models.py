"""The four rules that govern a stored quote."""

from decimal import Decimal
from typing import ClassVar

from sqlmodel import Field

from terp.capabilities.tenancy import TenantScopedMixin
from terp.core import (
    BaseTable,
    Derived,
    Invariant,
    RowAccess,
    Rules,
    SoftDeleteMixin,
    Transitions,
    col,
)

from control_plane.modules.quotes import QUOTES_APPROVE, QUOTES_PLACE


def net_margin(revenue, material_cost, labour_cost):
    return revenue - material_cost - labour_cost


class Quote(BaseTable, TenantScopedMixin, SoftDeleteMixin, table=True):
    __tablename__ = "sales_quote"
    row_access: ClassVar[RowAccess] = RowAccess.shared(
        reason="a tenant's quotes are its sales team's common work; tenancy keeps other "
        "tenants out, and the transition permissions decide who places and approves one"
    )

    note: str = Field(default="", max_length=500)
    status: str = Field(default="draft", max_length=16)
    discount_pct: Decimal = Field(default=Decimal(0), max_digits=5, decimal_places=2)
    revenue: Decimal = Field(default=Decimal(0), max_digits=12, decimal_places=2)
    material_cost: Decimal = Field(default=Decimal(0), max_digits=12, decimal_places=2)
    labour_cost: Decimal = Field(default=Decimal(0), max_digits=12, decimal_places=2)
    margin: Decimal = Field(default=Decimal(0), max_digits=12, decimal_places=2)

    rules: ClassVar[Rules] = Rules(
        Transitions(
            "quotes.status-flow",
            "status",
            initial="draft",
            moves={
                ("draft", "approved"): QUOTES_APPROVE,
                ("approved", "draft"): QUOTES_APPROVE,
                ("approved", "ordered"): QUOTES_PLACE,
            },
            says="A quote starts in draft and needs approval before it can be ordered.",
        ),
        Invariant(
            "quotes.discount-ceiling",
            col("discount_pct") <= Decimal("25.00"),
            says="A discount above 25% is refused.",
        ),
        Invariant(
            "quotes.draft-archive",
            col("deleted_at").is_null() | col("status").equals("draft"),
            says="Only a draft quote can be archived.",
        ),
        Derived(
            "quotes.margin",
            "margin",
            net_margin(col("revenue"), col("material_cost"), col("labour_cost")),
            says="Margin is revenue less material and labour costs.",
        ),
    )
