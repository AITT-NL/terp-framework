"""``Ticket`` DTOs — compose the kernel schema bases and cap every input string.

Match editable table defaults on Create. Repeat string caps on both input
schemas. For example, use label: str = Field(default="", max_length=80) on
the table, Create and Update, and label: str on Read. Updates exclude unset
fields, so omission preserves the stored value. Allow None only when the
column can be cleared. Keep business bounds on the table so a refusal carries
the rule ID even on a partial update.
"""

from __future__ import annotations

import datetime
import uuid

from sqlmodel import Field

from terp.core import BaseSchema, BaseUpdateSchema


class TicketCreate(BaseSchema):
    name: str = Field(max_length=200)
    notes: str = Field(default="", max_length=400)


class TicketUpdate(BaseUpdateSchema):
    name: str = Field(default_factory=str, max_length=200)
    notes: str = Field(default_factory=str, max_length=400)
    # `version: int` is inherited and required (optimistic concurrency).


class TicketRead(BaseSchema):
    id: uuid.UUID
    name: str
    notes: str
    version: int
    created_at: datetime.datetime
    updated_at: datetime.datetime
