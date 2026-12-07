from typing import ClassVar

from sqlmodel import Field
from terp.core import RowAccess

from app.modules.notices.base import OwnedRecord


class Notice(OwnedRecord, table=True):
    row_access: ClassVar[RowAccess] = RowAccess.owner_writes(
        reason="a notice is posted for everyone the policy admits to read; only "
        "its poster changes it"
    )

    title: str = Field(max_length=200)
