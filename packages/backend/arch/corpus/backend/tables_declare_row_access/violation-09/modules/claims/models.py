from typing import ClassVar

from sqlmodel import Field
from terp.core import BaseTable, OwnedMixin

from app.access import RowAccess


class Claim(BaseTable, OwnedMixin, table=True):
    row_access: ClassVar[RowAccess] = RowAccess.owner()

    note: str = Field(default="", max_length=500)
