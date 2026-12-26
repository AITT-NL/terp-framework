"""Identity service — the ``authenticate`` backing for auth.

``authenticate`` looks a user up by email, verifies the password, and resolves the
user's stored rank to a :class:`~terp.core.Role` **through the app's
``PermissionModel``** — so a consumer-defined role (any rank the model registers)
authenticates without being coerced to the fixed three-tier ``Roles`` enum. The
model defaults to the compatibility ladder, so a 3-tier app needs no wiring; a
richer app passes its own ``PermissionModel`` (e.g. the control plane's). A rank the model
does not register is refused with ``undeclared_role`` (ADR 0265).

It also backs **session revocation** (ADR 0031): :meth:`token_is_current` is the
``TokenValidator`` a revocable principal provider runs every request (the user must
exist, be active, and carry the current token epoch), and :meth:`principal_provider`
returns the one-call revocable ``get_principal`` the bundled stack wires by default.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Collection, Mapping

from sqlmodel import Session, col, select

from terp.capabilities.auth import (
    AuthenticatedPrincipal,
    AccessTokenClaims,
    CurrentUser,
    SubjectKind,
    build_get_principal,
    verify_password,
    verify_password_dummy,
)
from terp.core import (
    AuthenticationError,
    PermissionDeniedError,
    PermissionModel,
    Principal,
    project_module_ranks,
    project_permissions,
)

from terp.capabilities.identity.declared_role import declared_role
from terp.capabilities.identity.models import FederatedIdentity, ServiceAccount, User
from terp.capabilities.identity.service_accounts import ServiceAccountService


class IdentityService:
    def __init__(
        self,
        permission_model: PermissionModel | None = None,
        service_accounts: ServiceAccountService | None = None,
    ) -> None:
        self._permission_model = permission_model or PermissionModel.default()
        self._service_accounts = service_accounts or ServiceAccountService(
            self._permission_model
        )

    def get_by_email(self, session: Session, email: str) -> User | None:
        """The user *email* names: the spelling as given, or else its lower-cased form.

        A self-service account is stored lower-cased and compared without regard to case
        (ADR 0196), so a sign-in that spells the address with capitals must still reach it.
        The spelling as given wins where both exist, so an account provisioned with capitals
        keeps signing in as it was written. One query, two spellings: the miss costs no
        second round trip that the dummy verify would then have to cover.
        """
        spellings = (email, email.lower())
        found = session.exec(select(User).where(col(User.email).in_(spellings))).all()
        return next((user for user in found if user.email == email), None) or next(iter(found), None)

    def get_by_id(self, session: Session, user_id: uuid.UUID) -> User | None:
        return session.get(User, user_id)

    def account_id(self, session: Session, email: str) -> uuid.UUID | None:
        """The account with this address, for a package that keeps no accounts itself (ADR 0284)."""
        user = self.get_by_email(session, email.strip())
        return None if user is None else user.id

    def account_names(self, session: Session, ids: Collection[uuid.UUID]) -> Mapping[uuid.UUID, str]:
        """What to call each of *ids*: a person's address, or a service account's name.

        Two queries for a page of them. One that is gone is not in the answer.
        """
        people = session.exec(select(User.id, User.email).where(col(User.id).in_(ids))).all()
        machines = session.exec(
            select(ServiceAccount.id, ServiceAccount.name).where(col(ServiceAccount.id).in_(ids))
        ).all()
        return {**dict(machines), **dict(people)}

    def authenticate(
        self, session: Session, email: str, password: str
    ) -> Principal | None:
        user = self.get_by_email(session, email)
        if user is None or not user.is_active:
            # Burn a dummy Argon2 verify so an unknown/inactive email costs the same
            # as a real credential check — otherwise the response-time difference is
            # a remote user-enumeration side channel.
            verify_password_dummy()
            return None
        if user.hashed_password is None:
            # An SSO-only user (ADR 0058) holds no local credential: password login is
            # refused outright — there is nothing to verify, and accepting any input
            # here would turn federated accounts into passwordless local ones. The
            # dummy verify keeps the refusal timing-indistinguishable from a wrong
            # password, so the SSO-only status of an account does not leak either.
            verify_password_dummy()
            return None
        if not verify_password(password, user.hashed_password):
            return None
        return self._principal_from(user)

    def principal_for_id(self, session: Session, user_id: uuid.UUID) -> Principal | None:
        """Resolve an **active** subject's principal by id — the ``/refresh`` analog of
        :meth:`authenticate` (ADR 0054).

        ``/refresh`` has no password to check; it has a rotated ``user_id``. This rebuilds
        the :class:`~terp.core.Principal` (role resolved from the store through the app's
        ``PermissionModel``) only for a still-**active** user, so a deactivated subject
        cannot refresh into a fresh access token even in the window before the revoke lands
        — defense in depth atop the refresh-family revoke wired on deactivation.
        """
        user = self.get_by_id(session, user_id)
        if user is None or not user.is_active:
            return None
        return self._principal_from(user)

    def principal_for_federated(
        self, session: Session, issuer: str, subject: str
    ) -> Principal | None:
        """Resolve an **active** subject's principal by federated identity (ADR 0058).

        The SSO analog of :meth:`authenticate`: an OIDC callback has no password, it has
        the validated ID token's ``(issuer, subject)`` pair. This follows the
        ``identity_federated_identity`` link — never an email match, which an IdP can
        reassign (the account-takeover vector) — and rebuilds the principal only for a
        still-**active** linked user, so a deactivated subject cannot log in via SSO.
        """
        link = session.exec(
            select(FederatedIdentity).where(
                FederatedIdentity.issuer == issuer,
                FederatedIdentity.subject == subject,
            )
        ).first()
        if link is None:
            return None
        return self.principal_for_id(session, link.user_id)

    def principal_for_user(self, session: Session, user: User) -> Principal:
        """The typed principal for an already-resolved **live** *user* row.

        The public composition seam an SSO wiring uses after
        ``FederatedIdentityService.resolve_or_provision`` hands back a user: the stored
        rank resolves to a named role through the app's ``PermissionModel``, exactly as
        ``authenticate`` does.
        """
        del session  # symmetric signature with the other resolvers; the row is live
        return self._principal_from(user)

    def _principal_from(self, user: User) -> Principal:
        """Build the typed principal for *user*, resolving its stored rank to a role."""
        return AuthenticatedPrincipal(
            id=user.id,
            role=declared_role(self._permission_model, user.id, user.role),
            token_version=user.token_version,
        )

    def current_user(self, session: Session, principal: Principal) -> CurrentUser:
        """The authenticated caller's own identity — the ``GET /me`` resolver (ADR 0044).

        Wired as the auth ``CurrentUserResolver`` via
        ``build_me_module(IdentityService(...).current_user)``. It reads the **live** row
        for ``principal.id`` and resolves its stored rank to a named role through the
        app's ``PermissionModel`` — so ``/me`` reflects the store and the wire carries both
        the numeric ``role_rank`` and a display ``role_name``. A missing row (a token for a
        since-removed subject reaching the *stateless* provider) is rejected as
        unauthenticated rather than rendered.
        """
        if principal.kind != SubjectKind.USER:
            raise PermissionDeniedError()
        user = self.get_by_id(session, principal.id)
        if user is None:
            raise AuthenticationError()
        role = declared_role(self._permission_model, user.id, user.role)
        return CurrentUser(
            id=user.id,
            email=user.email,
            role_rank=role.rank,
            role_name=role.name,
            # The caller's named grants, through the projection seam (ADR 0096) rather than
            # an import of the access capability: identity owns *who you are*, not what you
            # may do, and an app that mounts no grant capability projects nothing.
            permissions=project_permissions(session, user.id),
            # And the rungs the caller holds per module (ADR 0121), through the mirror seam.
            # Without them the packaged UI gated on the global rank alone, so a module the
            # caller could reach *only* through a per-module rung stayed hidden — the guard
            # honoured an authority the interface could not see, which is a control built on
            # one side of the wire.
            module_ranks=project_module_ranks(session, user.id),
        )

    def token_version_for(self, session: Session, principal: Principal) -> int:
        """Validate the live authority against the authenticated snapshot (ADR 0031).

        The login builder compares this epoch to the captured one; it never replaces
        the authenticated epoch with a later one. A missing/inactive subject, changed
        role, or principal without an authenticated snapshot fails closed.
        """
        if not isinstance(principal, AuthenticatedPrincipal) or principal.kind != "user":
            raise AuthenticationError()
        # Select scalar columns so an identity-map copy cannot hide a committed
        # demotion or credential reset from the snapshot check.
        current = session.exec(
            select(User.token_version, User.role, User.is_active).where(User.id == principal.id)
        ).first()
        if (current is None or not current.is_active or current.role != principal.role.rank
                or current.token_version != principal.token_version):
            raise AuthenticationError()
        return current.token_version

    def token_is_current(self, session: Session, claims: AccessTokenClaims) -> bool:
        """Whether *claims* still authorize a live session — the revocation check.

        The ``TokenValidator`` a revocable principal provider runs on every request: the
        subject must still exist, be **active** (the mid-session ``is_active`` re-check —
        a deactivated user is rejected at once, not at next login), **and** carry the
        user's **current** token epoch (a deactivate / demote / re-tenant / password-reset
        / logout bumps it, instantly invalidating older tokens). One indexed primary-key
        lookup answers all three.

        A machine subject (ADR 0088) is routed to the service-account store by the token's
        signed ``kind`` rather than by trying both tables, so which store answers is
        decided by what the credential *is*, not by lookup order. An unrecognised kind
        authorizes nothing.
        """
        if claims.kind is SubjectKind.SERVICE:
            return self._service_accounts.token_is_current(session, claims)
        if claims.kind is not SubjectKind.USER:
            return False
        user = session.get(User, claims.subject, populate_existing=True)
        return (
            user is not None
            and user.is_active
            and user.token_version == claims.token_version
        )

    def principal_provider(self) -> Callable[..., Principal | None]:
        """The one-call **revocable** ``get_principal`` seam for ``create_app``.

        Wires :meth:`token_is_current` into ``build_get_principal``, so the bundled stack
        gets prompt revocation + the mid-session ``is_active`` re-check with a single
        ``principal_provider=IdentityService(...).principal_provider()`` — and the
        returned provider is marked, so ``create_app(require_token_revocation=True)``
        accepts it (ADR 0031).
        """
        return build_get_principal(token_validator=self.token_is_current)
