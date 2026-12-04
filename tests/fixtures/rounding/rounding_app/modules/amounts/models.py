"""Two policies for recording the same raw amount to whole cents."""

from decimal import Decimal
from typing import ClassVar

from sqlmodel import Field

from terp.core import BaseTable, Derived, Rules, col


class Amount(BaseTable, table=True):
    raw: Decimal = Field(max_digits=8, decimal_places=3)
    payable: Decimal = Field(max_digits=7, decimal_places=2)
    upper_cent: Decimal = Field(max_digits=7, decimal_places=2)
    rules: ClassVar[Rules] = Rules(
        Derived(
            "amounts.payable",
            "payable",
            col("raw").rounded(mode="half_even"),
            says="Round the payable amount to the nearest cent, ties to even.",
        ),
        Derived(
            "amounts.upper-cent",
            "upper_cent",
            col("raw").rounded(mode="ceiling"),
            says="Use the smallest whole-cent amount greater than or equal to the raw amount.",
        ),
    )
