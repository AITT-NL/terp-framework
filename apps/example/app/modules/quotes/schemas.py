"""Quote inputs, versioned partial edits and the persisted result."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import ConfigDict
from sqlmodel import Field

from terp.core import BaseSchema, BaseUpdateSchema


class QuoteCreate(BaseSchema):
    model_config = ConfigDict(extra="forbid")

    note: str = Field(default="", max_length=500)
    status: str = Field(default="draft", max_length=16)
    discount_pct: Decimal = Decimal(0)
    revenue: Decimal = Decimal(0)
    material_cost: Decimal = Decimal(0)
    labour_cost: Decimal = Decimal(0)


class QuoteUpdate(QuoteCreate, BaseUpdateSchema):
    """Only supplied inputs are applied. Margin is always computed on save."""


class QuoteRead(BaseSchema):
    id: UUID
    tenant_id: UUID
    created_at: datetime
    updated_at: datetime
    version: int
    note: str
    status: str
    discount_pct: Decimal
    revenue: Decimal
    material_cost: Decimal
    labour_cost: Decimal
    margin: Decimal
    available_transitions: list[str] = Field(default_factory=list)
