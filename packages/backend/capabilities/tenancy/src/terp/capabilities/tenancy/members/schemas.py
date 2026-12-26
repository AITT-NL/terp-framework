"""What the tenancy routes take and answer."""

from __future__ import annotations

import datetime
import uuid

from sqlmodel import Field

from terp.core import BaseSchema, BaseUpdateSchema, Personal


class TenantCreate(BaseSchema):
    name: str = Field(min_length=1, max_length=200)
    #: The e-mail address of an account that runs it from the start. Without one it is empty.
    administrator: str | None = Personal(default=None, max_length=320)


class TenantUpdate(BaseUpdateSchema):
    # Left out, a field is ``None`` here and keeps its value; an explicit null is refused.
    name: str = Field(default_factory=lambda: None, min_length=1, max_length=200)
    is_active: bool = Field(default_factory=lambda: None)


class TenantRead(BaseSchema):
    id: uuid.UUID
    name: str
    is_active: bool
    member_count: int
    is_own: bool
    """Whether the caller belongs to it, so whether they can leave it."""
    version: int
    created_at: datetime.datetime
    updated_at: datetime.datetime


class OwnTenantRead(BaseSchema):
    """A tenant to its own people: what they need to choose it, and no more."""

    id: uuid.UUID
    name: str


class AdministratorAdd(BaseSchema):
    email: str = Personal(max_length=320)


class MemberAdd(BaseSchema):
    #: Of an account that exists. A tenant opens no accounts.
    email: str = Personal(max_length=320)
    role: int = Field(ge=0)


class MemberUpdate(BaseUpdateSchema):
    role: int = Field(ge=0)


class MemberRead(BaseSchema):
    id: uuid.UUID
    subject_id: uuid.UUID
    #: The address of the account or the name of the service account; ``None`` when it is gone.
    name: str | None = Personal(default=None)
    role: int
    version: int
    created_at: datetime.datetime
    updated_at: datetime.datetime


__all__ = [
    "AdministratorAdd",
    "MemberAdd",
    "MemberRead",
    "MemberUpdate",
    "OwnTenantRead",
    "TenantCreate",
    "TenantRead",
    "TenantUpdate",
]
