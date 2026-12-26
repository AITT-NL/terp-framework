"""Auth request/response DTOs."""

from __future__ import annotations

import uuid

from sqlmodel import Field

from terp.core import BaseSchema, Personal


class LoginRequest(BaseSchema):
    email: str = Personal(max_length=320)
    password: str = Field(max_length=256)
    #: A second-factor code, where the account has one. Optional because most
    #: accounts do not, and because a client cannot know in advance whether this
    #: one does: it posts the pair, is told a factor is required, and posts again
    #: with the code. See ``MfaRequiredError`` for why that is one route rather
    #: than a challenge token.
    mfa_code: str | None = Field(default=None, max_length=32)


class ClientCredentialsRequest(BaseSchema):
    """A machine integration's credential pair — the ``POST /token`` body (ADR 0088).

    The non-interactive analog of :class:`LoginRequest`. Both fields are generated,
    high-entropy strings; the caps are generous enough for a rotated-format secret and
    still bound the input.
    """

    client_id: str = Field(max_length=128)
    client_secret: str = Field(max_length=512)


class AccessToken(BaseSchema):
    access_token: str  # arch-allow-schemas-exclude-sensitive-fields: the bearer token the login endpoint exists to mint
    token_type: str = "bearer"  # arch-allow-no-hardcoded-credentials: OAuth 2.0's own response field naming the token's SCHEME, not a secret — the value is the literal the RFC fixes


class NativeSession(AccessToken):
    """What ``/native/login`` and ``/native/refresh`` answer (ADR 0195).

    The access token as ``/login`` returns it, plus the refresh token in the body, because a
    native client has no browser to hold an ``HttpOnly`` cookie for it. The client keeps the
    refresh token in the operating system's keychain or keystore and presents it once: every
    refresh rotates it, and replaying a rotated one past ``REFRESH_ROTATION_GRACE_SECONDS``
    revokes the whole session family (inside it, the replay is honoured as a retried request,
    as it is for a cookie).
    """

    refresh_token: str  # arch-allow-schemas-exclude-sensitive-fields: the refresh token a native client stores in its keychain; these routes exist to hand it over, once per rotation


class NativeRefreshRequest(BaseSchema):
    """The ``/native/refresh`` and ``/native/logout`` body: the client's refresh token (ADR 0195).

    A token is 43 URL-safe characters (256 bits); the cap bounds the input with room to
    spare and refuses nothing a real token can be.
    """

    refresh_token: str = Field(min_length=1, max_length=128)


class CurrentTenant(BaseSchema):
    id: uuid.UUID
    name: str
    role_name: str | None = None
    """What the caller is there. ``None`` when the app declares that role no more: it gives nothing."""


class CurrentTenancy(BaseSchema):
    """Where the caller works, in an app with tenants (ADR 0284)."""

    current: CurrentTenant | None = None
    """The tenant this request is about, or ``None``: the caller has to choose one, or has none."""

    several: bool = False
    """Whether there is another one to choose. ``GET /tenancy/mine`` lists them."""

    module_ranks: dict[str, int] = {}
    """The caller's role in the current tenant, for each module that is per tenant.

    Beside ``CurrentUser.module_ranks``, which are the roles somebody gave them inside one module:
    in a module the highest counts of ``role_rank`` and what both say about it. Without a current
    tenant each of them is 0, and nothing counts there, whatever the other two say.
    """


class CurrentUser(BaseSchema):
    """The authenticated caller's own identity — the ``/me`` (who-am-I) response.

    The frontend's session contract pairs this with :class:`AccessToken`. It is the
    server-validated current identity (resolved through the wired principal provider —
    the revocable one in the bundled stack), so it reflects the live store, not just the
    token's claims. The caller's role is on the wire as both the numeric ``role_rank``
    (the comparable primitive, ADR 0004 / 0022) and a human-readable ``role_name``.
    """

    id: uuid.UUID
    email: str = Personal()
    role_rank: int
    role_name: str
    permissions: tuple[str, ...] = ()
    """The caller's effective permission names, for the UI to gate on (ADR 0096).

    Rank alone was not enough to hide what the server would refuse. A screen whose write
    needs a *named* grant (``definitions.publish``) could only compare rank, so it hid by a
    proxy and handled the 403 anyway — showing a button it knew might fail, or hiding one
    the user was entitled to. This is the same set the guard enforces, projected for
    display, so a UI can hide exactly what would be refused.

    What the caller's role holds without a grant is in here too, the framework's own
    authorities included (``terp.users.read``, ADR 0283). It is a *display* input,
    never an authorization decision: the server re-checks every request, and a client that
    trusts this list has moved the gate to the wrong side of the wire.
    """

    module_ranks: dict[str, int] = {}
    """The rung the caller holds in each module they hold one in (ADR 0121).

    The frontend half of per-module authority. Rank alone was not enough here either, and in
    the more dangerous direction: the guard raises a caller's authority inside a module they
    hold a rung in, so a UI gating on the global rank alone hid a module the caller could
    actually reach and never rendered the button they were entitled to. A control that exists
    on one side of the wire only is half-built.

    The effective rank in a module is the higher of ``role_rank`` and the entry here, which is
    what the guard computes — so a client applying it agrees with the server by construction
    rather than by coincidence. Absent modules are simply not held.

    Empty for an app that mounts no assignment capability, and a *display* input on exactly
    the same terms as ``permissions``: the guard re-resolves on every request.
    """

    role_ranks: dict[str, int] = {}
    """The app's own roles up to the caller's highest one, by name (ADR 0283).

    A screen that asks for a role by name needs its rank to compare, and only the app knows
    which roles there are. ``viewer``, ``editor`` and ``admin`` are in here whenever the app has
    them. Another role that is not in here is above the caller, or does not exist.
    """

    administrator_rank: int | None = None
    """The rank of the role that runs the app, so a screen for it needs no fixed number."""

    tenancy: CurrentTenancy | None = None
    """Where the caller works and what they are there, or ``None`` for an app without tenants."""


__all__ = [
    "AccessToken",
    "ClientCredentialsRequest",
    "CurrentTenancy",
    "CurrentTenant",
    "CurrentUser",
    "LoginRequest",
    "NativeRefreshRequest",
    "NativeSession",
]
