from typing import ClassVar

from sqlmodel import Field
from terp.core import BaseTable, OwnedMixin, RowAccess


AUDIENCE = "the whole office"


class Notice(BaseTable, OwnedMixin, table=True):
    row_access: ClassVar[RowAccess] = RowAccess.owner_writes(reason=f"posted for {AUDIENCE}")

    title: str = Field(max_length=200)
