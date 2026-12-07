from sqlmodel import Field
from terp.core import BaseTable, OwnedMixin


class Claim(BaseTable, OwnedMixin, table=True):
    amount_cents: int = Field(ge=0)
    note: str = Field(default="", max_length=500)
