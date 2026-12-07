"""An orders module that names its two rules and one decision made in code."""

from decimal import Decimal
from typing import ClassVar

from fastapi import APIRouter
from sqlalchemy.orm import registry
from sqlmodel import Field

from terp.core import (
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    Custom,
    Decisions,
    Derived,
    Invariant,
    ModuleSpec,
    Policy,
    RowAccess,
    Rules,
    col,
)
from terp.core.operations import OperationDefinition
from terp.core.routing import operation

ESTIMATE = OperationDefinition("orders.estimate", "Estimate an order's freight")


class FixtureBase(BaseTable, registry=registry()):
    pass


class FixtureOrder(FixtureBase, table=True):
    __tablename__ = "fixture_order"
    row_access: ClassVar[RowAccess] = RowAccess.shared(
        reason="a fixture's orders, read and changed by every caller the policy admits"
    )
    discount_pct: Decimal = Field(default=Decimal(0), max_digits=5, decimal_places=2)
    revenue: Decimal = Field(default=Decimal(0), max_digits=12, decimal_places=2)
    cost: Decimal = Field(default=Decimal(0), max_digits=12, decimal_places=2)
    margin: Decimal = Field(default=Decimal(0), max_digits=12, decimal_places=2)
    rules: ClassVar[Rules] = Rules(
        Invariant(
            "orders.discount-ceiling",
            col("discount_pct") <= Decimal("25.00"),
            says="A discount above 25% is refused.",
        ),
        Derived("orders.margin", "margin", col("revenue") - col("cost"), says="Margin is revenue less cost."),
    )


class OrderCreate(BaseSchema):
    discount_pct: Decimal = Decimal(0)


class OrderPatch(BaseUpdateSchema):
    discount_pct: Decimal | None = None


class Orders(BaseService[FixtureOrder, OrderCreate, OrderPatch]):
    model = FixtureOrder


class FreightRead(BaseSchema):
    freight: int


def freight_for(weight: int) -> int:
    return weight * 2


router = APIRouter()


@router.get("/estimate", response_model=FreightRead)
@operation(ESTIMATE)
def estimate(weight: int = 1) -> FreightRead:
    return FreightRead(freight=freight_for(weight))


FREIGHT = Custom(
    "orders.freight-estimate",
    says="Freight is twice the weight.",
    operation=ESTIMATE,
    implementation=freight_for,
)

module = ModuleSpec(
    name="orders",
    router=router,
    services=(Orders,),
    policy=Policy.default(),
    decisions=Decisions("orders.discount-ceiling", "orders.margin", FREIGHT),
)
