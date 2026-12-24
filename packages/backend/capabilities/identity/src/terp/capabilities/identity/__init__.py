"""terp.capabilities.identity — the persisted user store + authentication backing.

Provides a ``User`` model, an ``IdentityService`` (CRUD + ``authenticate``), and
the DTOs the login flow needs. It backs the auth capability's login flow (the app
wires ``IdentityService().authenticate`` as the authenticator) and is the store
that the ``terp-cap-users`` capability administers.

It also owns the **non-human** subject: ``ServiceAccount`` +
``ServiceAccountService`` back the client-credentials grant (ADR 0088), so a
machine integration authenticates as itself instead of borrowing an operator's
login — and is authorized and revoked through exactly the same machinery.

This is a **library** capability: it ships no router (user administration lives in
``terp-cap-users``), so it is imported directly rather than discovered.
"""

from __future__ import annotations

from terp.capabilities.identity.caller import Caller, CallerDep, current_caller
from terp.capabilities.identity.federated import (
    FederatedIdentityLink,
    FederatedIdentityService,
    FederatedIdentityUpdate,
    ProvisionGate,
)
from terp.capabilities.identity.models import (
    AccountToken,
    FederatedIdentity,
    RefreshToken,
    ServiceAccount,
    User,
)
from terp.capabilities.identity.refresh import RefreshTokenService, remove_expired
from terp.capabilities.identity.schemas import ServiceAccountRead, UserRead
from terp.capabilities.identity.service import IdentityService
from terp.capabilities.identity.service_accounts import ServiceAccountService

__all__ = [
    # Who is calling, as a person names them (ADR 0162): the one supported way for module
    # code to say who did something, instead of a second IdentityService built in a module.
    "Caller",
    "CallerDep",
    "current_caller",
    "FederatedIdentity",
    "FederatedIdentityLink",
    "FederatedIdentityService",
    "FederatedIdentityUpdate",
    "ProvisionGate",
    "IdentityService",
    "AccountToken",
    "RefreshToken",
    "RefreshTokenService",
    "ServiceAccount",
    # Exported beside ``UserRead`` because it is the safe face of a machine credential
    # and there was no way to reach it: the DTO was declared, carried ``expires_at`` and
    # ``last_used_at``, and had no reader anywhere. An app that wants its own admin page
    # should reuse this rather than assemble a second answer to the same question — and
    # get the guarantee that comes with it, that ``hashed_secret`` is not on it.
    "ServiceAccountRead",
    "ServiceAccountService",
    "User",
    "UserRead",
    # Removes token rows that ended, and only from this package's two token tables (ADR 0267).
    "remove_expired",
]
