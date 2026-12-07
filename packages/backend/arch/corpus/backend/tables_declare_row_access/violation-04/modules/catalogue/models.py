from typing import ClassVar

from sqlmodel import Field
from terp.core import BaseTable, RowAccess


class Category(BaseTable, table=True):
    row_access: ClassVar[RowAccess] = RowAccess.shared(reason="   ")

    name: str = Field(max_length=100)
