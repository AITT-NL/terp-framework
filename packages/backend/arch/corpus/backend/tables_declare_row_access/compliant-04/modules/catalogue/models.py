from typing import ClassVar

import terp.core
from sqlmodel import Field


class Category(terp.core.BaseTable, table=True):
    row_access: ClassVar[terp.core.RowAccess] = terp.core.RowAccess.shared(
        reason="the catalogue every signed-in user works from"
    )

    name: str = Field(max_length=100)
