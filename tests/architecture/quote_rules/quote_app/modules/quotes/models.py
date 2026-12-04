"""One quote table for the invariant and derived rule contracts."""

from decimal import Decimal
from typing import ClassVar
from sqlmodel import Field
from terp.core import BaseTable, Derived, Invariant, Rules, Transitions, col


def ceiling(field, limit):
    return field <= limit


def net_margin(revenue, material, labour):
    return revenue - material - labour


CEILING = "quote.discount-ceiling"
SENTENCE = "A discount above 25% is refused."


class RuleQuote(BaseTable, table=True):
    __tablename__ = "quote"
    discount_pct: Decimal = Field(max_digits=5, decimal_places=2)
    note: str = ""
    status: str = Field(default="draft", max_length=16)
    revenue: Decimal = Field(default=Decimal(0), max_digits=12, decimal_places=2)
    material_cost: Decimal = Field(default=Decimal(0), max_digits=12, decimal_places=2)
    labour_cost: Decimal = Field(default=Decimal(0), max_digits=12, decimal_places=2)
    margin: Decimal = Field(default=Decimal(0), max_digits=12, decimal_places=2)

    rules: ClassVar[Rules] = Rules(
        Invariant(
            "quote.nonnegative-margin",
            col("margin") >= 0,
            says="The margin covers the costs.",
        ),
        Transitions(
            "quote.simple-flow",
            "status",
            initial="draft",
            moves={("draft", "closed"): None},
            says="Drafts can be closed.",
        ),
        Derived(
            "quote.margin",
            "margin",
            net_margin(col("revenue"), col("material_cost"), col("labour_cost")),
            says="The margin is revenue less material and labour costs.",
        ),
        Invariant(
            "quote.floor",
            col("discount_pct") >= 0,
            says="Discounts must be nonnegative.",
        ),
        Invariant(
            CEILING, ceiling(col("discount_pct"), Decimal("25.00")), says=SENTENCE
        ),
    )
