"""Small table whose legacy rows can disagree with three kinds of declarations."""

from decimal import Decimal
from typing import ClassVar

from sqlalchemy import Column, Numeric
from sqlmodel import Field
from terp.core import BaseTable, Derived, Invariant, Rules, SoftDeleteMixin, Transitions, col


class StoredQuote(SoftDeleteMixin, BaseTable, table=True):
    __tablename__ = "scan_quote"
    tenant: str
    status: str = Field(max_length=40)
    gross: Decimal = Field(
        sa_column=Column("gross amount", Numeric(8, 3), nullable=False)
    )
    fee: Decimal = Field(max_digits=8, decimal_places=2)
    net: Decimal = Field(max_digits=5, decimal_places=2)
    copied: Decimal = Field(max_digits=5, decimal_places=2)
    discount: Decimal = Field(max_digits=5, decimal_places=2)
    rules: ClassVar[Rules] = Rules(
        Derived(
            "scan.net",
            "net",
            (col("gross") - col("fee")).rounded(mode="half_even"),
            says="Round the net amount to cents.",
        ),
        Derived(
            "scan.copy", "copied", col("net"), says="The copy carries the net amount."
        ),
        Invariant(
            "scan.discount",
            col("discount") <= Decimal("25"),
            says="Limit the discount.",
        ),
        Invariant(
            "scan.nonnegative",
            col("net") >= 0,
            says="The stored net amount is nonnegative.",
        ),
        Transitions(
            "scan.flow",
            "status",
            initial="draft",
            moves={("draft", "ordered"): None},
            says="A draft can be ordered.",
        ),
    )
