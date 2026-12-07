from typing import ClassVar

from sqlmodel import Field
from terp.core import BaseSchema, BaseTable, RowAccess


class Category(BaseTable, table=True):
    row_access: ClassVar[RowAccess] = RowAccess.shared(
        reason="the catalogue every signed-in user works from and keeps current"
    )

    name: str = Field(max_length=100)


class CategoryRead(BaseSchema):
    name: str
