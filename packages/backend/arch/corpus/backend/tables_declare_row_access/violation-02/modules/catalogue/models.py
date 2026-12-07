from typing import ClassVar

from sqlmodel import Field
from terp.core import BaseTable, RowAccess


EVERYONE = RowAccess.shared(reason="the catalogue every signed-in user works from")


class Category(BaseTable, table=True):
    row_access: ClassVar[RowAccess] = EVERYONE

    name: str = Field(max_length=100)
