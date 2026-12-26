"""Users service — admin management over the identity ``User`` store.

Builds on identity's persisted ``User``: every write routes through the audited
``BaseService`` chokepoint, so admin provisioning, role/email edits, deactivation,
and password resets each land an audit record (and a soft-delete-style
deactivation is preferred over a hard delete). Passwords are hashed via the auth
capability. Reads (``list`` / ``get``) are inherited unchanged.

A safety invariant guards the admin surface itself: an action that would leave the
system with **no active administrator** — deactivating or demoting the last active
admin — is refused (fail-closed), so an admin can never lock every administrator
out of managing accounts. An administrator is whoever has the role that runs the app
(``PermissionModel.administrator``, ADR 0283).
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from threading import RLock
from typing import ClassVar

from sqlalchemy import func
from sqlmodel import Session, select

from terp.capabilities.auth import hash_password
from terp.capabilities.auth._demo import DEMO_PASSWORD
from terp.core import AppError, AuditAction, BaseService, ConflictError, FilterField, Roles, StaleDataError, validate_password

from terp.core.handing_out import active_permission_model
from terp.core.request_authorization import consume_write_credential

from terp.capabilities.identity import User
from terp.capabilities.users.schemas import UserAdminUpdate, UserProvision


def _administrator_rank() -> int:
    """From which rank up an account runs the app: its own administrator role (ADR 0283)."""
    return active_permission_model().administrator_role.rank



_logger = logging.getLogger("terp.capabilities.users.service")


class LastAdminError(AppError):
    """409 — the action would leave the system with no active administrator."""

    status_code = 409
    code = "last_admin_protected"
    default_message = (
        "This action would remove the last active administrator and is refused; "
        "promote or activate another administrator first."
    )


class AddressTakenError(ConflictError):
    """409 — another account holds this address, in some spelling.

    ``Member@example.test`` and ``member@example.test`` reach one mailbox, so they are one
    address, and one address is one account (ADR 0196).
    """

    status_code = 409
    code = "address_taken"
    default_message = (
        "Another account already has this address. Addresses are compared without regard to "
        "case, so a different spelling of it is the same address."
    )


class SelfAdminActionError(AppError):
    """409 — an administrator may not deactivate or demote their own account."""

    status_code = 409
    code = "self_admin_action_protected"
    default_message = (
        "Administrators cannot deactivate or demote their own administrator account; "
        "ask another active administrator to perform this action."
    )


#: The rank an account opened by its own holder gets, before anybody has given it a role.
SIGN_UP_RANK = int(Roles.VIEWER)


class UsersService(BaseService[User, UserProvision, UserAdminUpdate]):
    model = User
    _admin_invariant_lock: ClassVar[RLock] = RLock()

    #: What the admin list narrows by: part of an address, and whether the account is
    #: active -- which is how the admin hub counts its active accounts without counting a
    #: page in the browser.
    filterable = (
        FilterField("email", User.email, op="contains"),
        FilterField("is_active", User.is_active),
    )

    def __init__(
        self, refresh_revoker: Callable[[Session, uuid.UUID], None] | None = None
    ) -> None:
        """Optionally wire a *refresh_revoker* (ADR 0054).

        When supplied, every audited user security update also revokes the user's
        refresh-token families in ``_after_write``, so a logout / deactivate / demote /
        password-reset kills *both* the access-token epoch and the refresh cookie in the
        same transaction, and a deletion revokes the families with the row. Unwired (the
        default), revocation is ADR 0031's epoch-only behaviour, unchanged.
        """
        self._refresh_revoker = refresh_revoker

    def create(self, session: Session, data: UserProvision) -> User:
        """Provision a new user (password hashed), audited via the write chokepoint.

        The credential boundary enforces the app's ``PasswordPolicy`` (ADR 0032): a weak
        password is refused with the uniform ``WeakPasswordError`` before it is hashed; the
        DTO's ``max_length`` stays the separate DoS cap.
        """
        validate_password(data.password)
        self._refuse_taken_address(session, data.email)
        user = User(
            email=data.email,
            hashed_password=hash_password(data.password),
            role=int(data.role),
        )
        return self._save(session, user, AuditAction.CREATED)

    def get_by_email(self, session: Session, email: str) -> User | None:
        """Find a user by email, or ``None`` — the lookup the bootstrap / seed paths share."""
        return session.exec(select(User).where(User.email == email)).first()

    def get_by_address(self, session: Session, email: str) -> User | None:
        """The account *email* reaches, compared without regard to case, or ``None``.

        Self-service asks this rather than :meth:`get_by_email`: ``Member@example.test`` and
        ``member@example.test`` reach one mailbox, so an exact match would let a second
        account open for it (ADR 0196). Both sides are folded by the database, so the stored
        address and the asked one are compared by one rule.
        """
        return session.exec(select(User).where(func.lower(User.email) == func.lower(email))).first()

    def list_matching(
        self, session: Session, *, email: str, skip: int, limit: int
    ) -> tuple[list[User], int]:
        """Paginated users whose email contains *email* (case-insensitive).

        The directory-lookup primitive behind the admin surface's ``?email=``
        filter: member pickers and admin searches resolve an account by typing
        part of its address instead of paging through the whole directory.
        It is the declared ``email`` filter, so it reads as the list route does.
        """
        return self.list(session, skip=skip, limit=limit, filters={"email": email})

    def ensure_user(self, session: Session, data: UserProvision) -> User:
        """Idempotent provisioning: return the existing user for ``data.email``, else create one.

        The create-if-absent primitive for bootstrap and seed paths (``terp user create`` /
        ``terp seed``): the lookup + audited create live here once, so a caller never
        re-implements the query. An already-present user is returned untouched (no password
        reset, no role change), so re-running a seed is a safe no-op.
        """
        existing = self.get_by_address(session, data.email)
        if existing is not None:
            return existing
        return self.create(session, data)

    def ensure_demo_user(self, session: Session, *, email: str, role: int) -> User:
        """The development seed's demo login for *email*, provisioned once (idempotent).

        Its password is the one the template's dev sign-in fills in, and it is the
        framework's, not the app's: a seed that calls this holds no credential of its own,
        so it needs no escape from ``no_hardcoded_credentials``. Production refuses it
        wherever a password is set (``hash_password``), and ``terp seed`` refuses to run
        there at all; a real deployment bootstraps its first admin with ``terp user create``.
        """
        return self.ensure_user(
            session, UserProvision(email=email, password=DEMO_PASSWORD, role=role)
        )

    def _refuse_taken_address(self, session: Session, email: str, *, but: uuid.UUID | None = None) -> None:
        """Refuse *email* when an account other than *but* holds it, in any spelling."""
        holder = self.get_by_address(session, email)
        if holder is not None and holder.id != but:
            raise AddressTakenError()

    def update(
        self,
        session: Session,
        entity_id: uuid.UUID,
        data: UserAdminUpdate,
        *,
        actor_id: uuid.UUID | None = None,
    ) -> User:
        """Admin edit (email / role) with OCC — refusing to demote the last admin.

        A role or email change is security-relevant (a demotion, or an email change that
        re-tenants the user), so it bumps the token epoch in the **same** write — revoking
        the user's outstanding tokens at once (ADR 0031) instead of leaving the old rank /
        tenant live for the access-token lifetime.
        """
        with self._admin_invariant_lock:
            user = self.get(session, entity_id)
            if data.role is not None and int(data.role) < _administrator_rank():
                if actor_id is not None and user.id == actor_id:
                    raise SelfAdminActionError()
                if self._is_last_active_admin(session, user):
                    raise LastAdminError()
            # Do the OCC check before bumping the token epoch. Bumping first leaves a
            # dirty object behind if the stale-version check raises; a later commit on the
            # same session could otherwise revoke sessions even though the update failed.
            if user.version != data.version:
                raise StaleDataError()
            if data.email is not None:
                self._refuse_taken_address(session, data.email, but=user.id)
            patch = self._without_managed_columns(data.model_dump(exclude_unset=True))
            for key, value in patch.items():
                setattr(user, key, value)
            self._bump_token_version(user)
            return self._save(session, user, AuditAction.UPDATED)

    def set_active(
        self,
        session: Session,
        user_id: uuid.UUID,
        *,
        active: bool,
        actor_id: uuid.UUID | None = None,
    ) -> User:
        """Deactivate / reactivate a user (audited) — preferred over a hard delete.

        Deactivating the last active administrator is refused, so there is
        always somebody left who can manage the app. A deactivation also bumps the
        token epoch, so the user's outstanding tokens stop working at once — defense in
        depth atop the principal seam's mid-session ``is_active`` re-check (ADR 0031).
        """
        with self._admin_invariant_lock:
            user = self.get(session, user_id)
            if not active:
                if actor_id is not None and user.id == actor_id:
                    raise SelfAdminActionError()
                if self._is_last_active_admin(session, user):
                    raise LastAdminError()
                self._bump_token_version(user)
            user.is_active = active
            return self._save(session, user, AuditAction.UPDATED)

    def reset_password(
        self, session: Session, user_id: uuid.UUID, new_password: str
    ) -> User:
        """Set a new password for a user (hashed, audited).

        Resetting the password revokes the user's outstanding tokens (the epoch bump),
        so a live session on the old credential cannot survive the reset (ADR 0031).
        """
        validate_password(new_password)
        user = self.get(session, user_id)
        user.hashed_password = hash_password(new_password)
        self._bump_token_version(user)
        return self._save(session, user, AuditAction.UPDATED)

    def create_verified(
        self,
        session: Session,
        *,
        email: str,
        hashed_password: str,
        active: bool,
        role: int | None = None,
    ) -> User:
        """Create the account a proven address asked for (ADR 0196), at the viewer rank or at *role*.

        The address was proven by redeeming a token mailed to it, and the password was given
        with that redemption, held to the policy and hashed there, so it is the mail
        reader's choice and never the requester's. *active* is ``False`` for an app that
        admits new accounts by approval: ADR 0142's inactive state, which an administrator's
        activation lifts.
        """
        user = User(
            email=email,
            hashed_password=hashed_password,
            role=SIGN_UP_RANK if role is None else role,
            is_active=active,
        )
        return self._save(session, user, AuditAction.CREATED)

    def close_account(self, session: Session, user_id: uuid.UUID, *, remove: bool) -> None:
        """Close an account at its holder's request (ADR 0196); every session ends with it.

        The last active administrator is refused, as a deactivation is. Each outcome is one
        audited write, so a close never stops halfway:

        - ``remove=False``: the account is deactivated, its password cleared, its address
          replaced and its token epoch moved, which also revokes its refresh families. The
          row stays for references and the trail; the person's data goes.
        - ``remove=True``: the row is deleted, and its refresh families are revoked with it.
          When a reference the app declared refuses the delete, or the ``refresh_revoker``
          raises a conflict, the delete's own write has rolled back, so nothing has changed, and
          the account is closed the first way instead. A warning says so once that is saved. The
          person's data goes either way. When that second write fails too, the error reaches the
          caller and the account is as it was.

        With ``remove=True``, an account that somebody else saved since this transaction read
        it is neither removed nor scrubbed: 409 ``stale_data``, and the same call again closes
        it (ADR 0254). With ``remove=False`` it is closed as it is found.
        """
        def lock_subject() -> None:
            self._hold(session, user_id)

        with self._admin_invariant_lock:
            user = self.get(session, user_id)
            if self._is_last_active_admin(session, user):
                raise LastAdminError()
            refused: ConflictError | None = None
            if remove:
                try:
                    with consume_write_credential(session, user_id, lock_subject):
                        self.delete(session, user_id)
                except StaleDataError:
                    raise  # Somebody saved the account since it was read. No reference refused.
                except ConflictError as exc:
                    refused = exc
                    user = self.get(session, user_id)
                else:
                    return
            with consume_write_credential(session, user_id, lock_subject):
                user.is_active = False
                user.hashed_password = None
                user.email = f"closed-{user.id.hex}@closed.invalid"
                self._bump_token_version(user)
                self._save(session, user, AuditAction.UPDATED)
            if refused is not None:
                _logger.warning(
                    "closing account %s: a reference refused deleting its row, or the "
                    "refresh_revoker raised a conflict, so it was scrubbed instead. To let a "
                    "closed account's row be deleted, declare OnDelete.CASCADE or "
                    "OnDelete.SET_NULL on that reference (ADR 0133); to keep the row, declare "
                    "AccountDeletion.SCRUB (ADR 0196). %s",
                    user_id,
                    refused.log_context.get("integrity_error", ""),
                )

    def revoke_sessions(self, session: Session, user_id: uuid.UUID) -> None:
        """Invalidate a user's outstanding tokens — the logout / forced-logout write.

        Bumps the token epoch through the audited chokepoint, so every token minted
        before this is rejected at its next request (ADR 0031). The auth capability's
        ``/logout`` route wires this as its ``revoke_sessions`` seam (auth does not own
        the store it must write).
        """
        user = self.get(session, user_id)
        self._bump_token_version(user)
        self._save(session, user, AuditAction.UPDATED)

    def _after_write(self, session: Session, entity: User, action: AuditAction) -> None:
        """Join refresh-token revocation to the audited user write (ADR 0054).

        ``BaseService._save`` calls this after staging the ``identity_user`` update + audit
        record and before the single outer commit. That makes the access-token epoch bump,
        audit trail, and refresh-family revocation one atomic write unit; if any part raises,
        none commits. ``_remove`` calls it before it deletes the row, with the same effect.

        An update has written the account's row by the time the families are locked. A deletion
        has not, so it locks the row here first: two writes that took the two in opposite orders
        would wait for each other.
        """
        super()._after_write(session, entity, action)
        if action is AuditAction.CREATED or self._refresh_revoker is None:
            return
        if action is AuditAction.DELETED:
            self._hold(session, entity.id)
        self._refresh_revoker(session, entity.id)

    @staticmethod
    def _hold(session: Session, user_id: uuid.UUID) -> None:
        """Lock the account's row until the write ends, where the database supports it."""
        session.exec(select(User.id).where(User.id == user_id).with_for_update()).first()

    @staticmethod
    def _bump_token_version(user: User) -> None:
        """Advance the token epoch (ADR 0031); refresh families revoke in ``_after_write``.

        The refresh-token revoker (when wired) runs from :meth:`_after_write`, inside the
        same ``BaseService._save`` transaction as the audited user update.
        """
        user.token_version += 1

    def _is_last_active_admin(self, session: Session, user: User) -> bool:
        """True when *user* is an active admin and no other active admin remains."""
        if not (user.is_active and user.role >= _administrator_rank()):
            return False
        return self._active_admin_count(session) <= 1

    def _active_admin_count(self, session: Session) -> int:
        """Count active admins, locking those rows where the database supports it."""
        admins = session.exec(
            select(User)
            .where(User.is_active, User.role >= _administrator_rank())  # type: ignore[arg-type]
            .with_for_update()
        ).all()
        return len(admins)
