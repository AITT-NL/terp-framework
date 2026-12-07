from typing import ClassVar

from sqlmodel import Field
from terp.core import BaseTable, OwnedMixin, Roles, RowAccess


class Claim(BaseTable, OwnedMixin, table=True):
    row_access: ClassVar[RowAccess] = RowAccess.owner()

    amount_cents: int = Field(ge=0)


class Receipt(BaseTable, OwnedMixin, table=True):
    row_access: ClassVar[RowAccess] = RowAccess.owner(seen_by=Roles.ADMIN)

    filename: str = Field(max_length=255)
