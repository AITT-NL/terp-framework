from typing import ClassVar

from sqlmodel import Field
from terp.core import RowAccess

from app.modules.notices.base import OwnedRecord


class Notice(OwnedRecord, table=True):
    row_access: ClassVar[RowAccess] = RowAccess.shared(reason="a board everyone reads")

    title: str = Field(max_length=200)
