from typing import ClassVar

from sqlmodel import Field
from terp.core import BaseTable, RowAccess


class SharedRecord(BaseTable):
    row_access: ClassVar[RowAccess] = RowAccess.shared(reason="reference data")


class Tag(SharedRecord, table=True):
    name: str = Field(max_length=50)
