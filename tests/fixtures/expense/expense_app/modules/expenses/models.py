"""Expenses above 25.00 require a receipt date."""

from datetime import date
from decimal import Decimal
from typing import ClassVar

from sqlmodel import Field

from terp.core import BaseTable, Invariant, Rules, col


class Expense(BaseTable, table=True):
    amount: Decimal = Field(max_digits=7, decimal_places=2)
    receipt_date: date | None = None
    rules: ClassVar[Rules] = Rules(
        Invariant(
            "expenses.receipt",
            (col("amount") <= Decimal("25.00")) | ~col("receipt_date").is_null(),
            says="An expense above 25.00 requires a receipt date.",
        )
    )
