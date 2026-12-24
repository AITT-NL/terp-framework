"""The persisted ``User`` table (identity capability).

``role`` is stored as the integer value of :class:`terp.core.Roles` (which is an
``IntEnum``), keeping the column a plain integer. ``token_version`` is the per-user
**token epoch** (ADR 0031): every issued access token carries the value it was minted
with, and bumping the column (on deactivate / role change / password reset / logout)
invalidates every outstanding token for that user at once.

``RefreshToken`` is the rotating refresh-token store (ADR 0054): one row per issued
refresh token, keyed by its keyed HMAC digest (never the raw token), grouped into a
``family_id`` so reuse-detection can revoke a whole login at once.

``FederatedIdentity`` links a user to an external SSO identity (ADR 0058): one row per
``(issuer, subject)`` pair — the stable OIDC identifier — unique so one external
identity can never resolve to two users. ``hashed_password`` is nullable so an SSO-only
user holds no local credential (password login refuses such users).

``ServiceAccount`` is the non-human subject (ADR 0088): a machine credential that
carries its own role, epoch and expiry, so an integration never has to borrow a
person's account.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import ClassVar

from sqlalchemy import UniqueConstraint
from sqlmodel import Field

from terp.core import BaseTable, Personal, Roles, RowAccess, UtcDateTime


class User(BaseTable, table=True):
    __tablename__ = "identity_user"
    row_access: ClassVar[RowAccess] = RowAccess.shared(
        reason="the directory of people: sign-in, administration and every reference to a person "
        "read it"
    )

    email: str = Personal(max_length=320, index=True, unique=True)
    hashed_password: str | None = Field(default=None, max_length=256, nullable=True)
    role: int = Field(default=int(Roles.VIEWER))
    is_active: bool = Field(default=True)
    token_version: int = Field(default=0, nullable=False)


class RefreshToken(BaseTable, table=True):
    """A single rotating refresh token (ADR 0054) — stored by digest, never in the clear.

    The raw token lives only in the caller's httpOnly cookie; here it is a keyed HMAC
    digest (``token_hash``). Rotation consumes a token (``used_at``) and mints a successor
    in the same ``family_id``; a logout / deactivate / reuse-detection sets ``revoked_at``.
    ``expires_at`` is the per-token idle window; ``family_expires_at`` the absolute cap the
    whole family shares; once it has passed, a later sign-in removes the row (ADR 0267).
    """

    __tablename__ = "identity_refresh_token"
    row_access: ClassVar[RowAccess] = RowAccess.shared(
        reason="read only by the sign-in flow, by the token presented; never listed to a caller"
    )

    user_id: uuid.UUID = Field(index=True, nullable=False)
    # NULL retains compatibility for pre-epoch families and direct store callers.
    # Login/SSO routers always supply the captured epoch, including successors.
    token_version: int | None = Field(default=None, nullable=True)
    family_id: uuid.UUID = Field(index=True, nullable=False)
    token_hash: str = Field(max_length=128, index=True, unique=True, nullable=False)
    expires_at: datetime = Field(sa_type=UtcDateTime(), nullable=False)  # type: ignore[call-overload]
    family_expires_at: datetime = Field(sa_type=UtcDateTime(), nullable=False, index=True)  # type: ignore[call-overload]
    used_at: datetime | None = Field(default=None, sa_type=UtcDateTime(), nullable=True)  # type: ignore[call-overload]
    revoked_at: datetime | None = Field(default=None, sa_type=UtcDateTime(), nullable=True)  # type: ignore[call-overload]


class AccountToken(BaseTable, table=True):
    """One self-service account request's token (ADR 0196): its digest, never the token.

    The token itself is sealed, carrying what redeeming it needs, and is sent in a mail;
    this row is what makes it single-use (``used_at``) and expiring (``expires_at``), and
    writing it is the audited write that queues the mail. It holds no address and names no
    account, so a request writes the same row whether or not the address has an account.
    """

    __tablename__ = "identity_account_token"
    row_access: ClassVar[RowAccess] = RowAccess.shared(
        reason="read only by the account flows, by the token presented; never listed to a caller"
    )

    purpose: str = Field(max_length=16, nullable=False)
    token_hash: str = Field(max_length=128, index=True, unique=True, nullable=False)
    expires_at: datetime = Field(sa_type=UtcDateTime(), nullable=False)  # type: ignore[call-overload]
    used_at: datetime | None = Field(default=None, sa_type=UtcDateTime(), nullable=True)  # type: ignore[call-overload]


class ServiceAccount(BaseTable, table=True):
    """A non-human principal: an integration that calls the API in its own name (ADR 0088).

    A machine has no email, no password and no browser, so it cannot use any of the
    login paths above. Without a row of its own it has to borrow a person's account —
    and since nobody wants to debug a permission error at 3am, the account it borrows
    is an admin. This table exists so the honest option is also the easy one.

    It is deliberately shaped like ``User`` where it matters: ``role``, ``is_active``
    and ``token_version`` mean exactly the same thing and are enforced by exactly the
    same code, so a service account is authorized and revoked like any other subject
    rather than through a second, weaker path. ``hashed_secret`` holds the client
    secret under the same password hasher; the plaintext exists once, at creation.

    ``expires_at`` is the one thing users do not have. A machine credential outlives
    the person who created it and the ticket that justified it, so it carries an end
    date by default — a credential nobody remembers is a credential nobody revokes.
    """

    __tablename__ = "identity_service_account"
    row_access: ClassVar[RowAccess] = RowAccess.shared(
        reason="machine accounts are administered together, as the people in the directory are"
    )

    name: str = Field(max_length=128, nullable=False)
    description: str | None = Field(default=None, max_length=512, nullable=True)
    client_id: str = Field(max_length=64, index=True, unique=True, nullable=False)
    hashed_secret: str = Field(max_length=256, nullable=False)
    role: int = Field(default=int(Roles.VIEWER))
    is_active: bool = Field(default=True)
    token_version: int = Field(default=0, nullable=False)
    expires_at: datetime | None = Field(default=None, sa_type=UtcDateTime(), nullable=True)  # type: ignore[call-overload]
    last_used_at: datetime | None = Field(default=None, sa_type=UtcDateTime(), nullable=True)  # type: ignore[call-overload]


class FederatedIdentity(BaseTable, table=True):
    """One user's link to one external SSO identity (ADR 0058).

    Keyed by the OIDC-stable ``(issuer, subject)`` pair — **never** by email, which an
    IdP can reassign (the account-takeover vector ADR 0058 refuses). The unique
    constraint means one external identity resolves to at most one user.
    """

    __tablename__ = "identity_federated_identity"
    row_access: ClassVar[RowAccess] = RowAccess.shared(
        reason="read only by the sign-in flow, by the provider's subject; never listed to a caller"
    )
    __table_args__ = (
        UniqueConstraint("issuer", "subject", name="uq_identity_federated_issuer_subject"),
    )

    user_id: uuid.UUID = Field(index=True, nullable=False)
    issuer: str = Field(max_length=512, nullable=False)
    subject: str = Field(max_length=255, nullable=False)
