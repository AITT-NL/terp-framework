"""The identity-side refresh-token store (ADR 0054): issue, rotate, revoke.

Auth owns the refresh *mechanics* (generation, keyed digest, cookie); this owns the
*rows*. It is wired into the auth login/refresh builders as the refresh seams (issue at
login, rotate at ``/refresh``) and into ``UsersService`` as the family revoker, so a
logout / deactivate / demote / password-reset kills the refresh tokens too — closing the
door a bare access-epoch bump would leave open (a still-live refresh cookie could otherwise
mint a fresh access token and defeat the revocation).

Writes ride the audited write unit (``enter_write_unit``), exactly like the durable
outbox / webhooks delivery infra: refresh tokens are session infrastructure, not an
audited domain aggregate, so they persist through the guarded chokepoint without a
``BaseService`` audit record of their own.

A sign-in also removes the rows of sessions that ended, a bounded number each time, so the
table holds what the running sessions need and no job has to clean it (ADR 0267).
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, delete
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from terp.capabilities.auth import (
    RefreshRotation,
    generate_refresh_token,
    refresh_token_digest,
    refresh_token_digests,
)
from terp.core import AuthenticationError, settings
from terp.core._internal.session_guard import enter_write_unit, record_write  # arch-allow-no-internal-imports: rotating refresh-token session infra must ride the audited write unit; the scope primitive is _internal so app modules cannot open it

from terp.capabilities.identity.models import AccountToken, RefreshToken, User

_logger = logging.getLogger("terp.capabilities.identity.refresh")

#: How many ended rows one sign-in, or one request for an account mail, removes at most.
_REMOVED_AT_ONCE = 1000

#: The tables :func:`remove_expired` may delete from, and the column that says when a row ended.
_ENDS_AT = {RefreshToken: RefreshToken.family_expires_at, AccountToken: AccountToken.expires_at}


def _as_utc(value: datetime) -> datetime:
    """A datetime as timezone-aware UTC; a naive one is taken as UTC.

    The token's columns are ``UtcDateTime`` (ADR 0205), so a value read back from them is
    aware already and this changes nothing for it.
    """
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _delete(
    session: Session, model: type[RefreshToken] | type[AccountToken], rows: ColumnElement[bool]
) -> int:
    with enter_write_unit():
        result = session.execute(delete(model).where(rows), execution_options={"synchronize_session": False})  # arch-allow-mutations-emit-audit: removes token rows that ended, session infra without an audit record of its own; rides enter_write_unit, not BaseService
    return int(result.rowcount)


def remove_expired(
    session: Session,
    model: type[RefreshToken] | type[AccountToken],
    *,
    limit: int | None = _REMOVED_AT_ONCE,
) -> int:
    """Delete rows of *model* that can never be used again; return how many (ADR 0267).

    A refresh token's row goes when its whole session has ended, never when only the token was
    used or revoked: those rows are how a replay is noticed. An account token's row goes when
    it has expired.

    At most *limit* rows go, the ones that ended first. A row another transaction holds is
    left for the next call, so two sign-ins never wait for each other. When a table of the app
    refers to one of them without ``ON DELETE CASCADE`` or ``SET NULL``, the database refuses to
    delete it. Then they all stay and the log says so: the caller's own write goes on.

    With ``None`` every ended row goes, one that is held is waited for, and a refusal is raised.

    It joins the caller's write and never commits: a caller that rolls back keeps the rows.
    """
    ends_at = col(_ENDS_AT[model])
    ended = ends_at <= datetime.now(UTC)
    if limit is None:
        return _delete(session, model, ended)
    oldest = select(model.id).where(ended).order_by(ends_at).limit(limit)
    # This first writes what waits in the session, so it stays outside the ``try``: a refusal
    # of that is about the caller's own row, and the caller hears it.
    savepoint = session.begin_nested()
    try:
        with savepoint:
            return _delete(session, model, col(model.id).in_(oldest.with_for_update(skip_locked=True)))
    except IntegrityError as exc:
        # The constraint's name and nothing else: the driver's text may repeat a row (ADR 0253).
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        _logger.warning(
            "expired_rows_kept: %s keeps rows that ended, because the database refused to delete "
            "them (constraint %s). A reference to this table needs ON DELETE CASCADE or SET NULL "
            "(ADR 0267)",
            model.__tablename__,
            constraint or "not named by the database",
        )
        return 0


class RefreshTokenService:
    """Issue / rotate / revoke rotating refresh tokens (ADR 0054)."""

    def issue(
        self, session: Session, user_id: uuid.UUID, *, token_version: int | None = None
    ) -> str:
        """Open a new refresh-token family for *user_id*; return the raw token to cookie.

        In the same transaction it removes up to 1,000 rows of sessions that ended (ADR 0267).
        """
        now = datetime.now(UTC)
        family_expires_at = now + timedelta(seconds=settings.REFRESH_FAMILY_TTL_SECONDS)
        with enter_write_unit() as outermost:
            if token_version is not None and not self._epoch_is_current(session, user_id, token_version):
                raise AuthenticationError()
            raw = self._mint(session, user_id, uuid.uuid4(), family_expires_at, now, token_version)
            remove_expired(session, RefreshToken)
            self._commit_if_outermost(session, outermost)
        return raw

    def rotate(self, session: Session, raw_token: str) -> RefreshRotation | None:
        """Validate and single-use rotate *raw_token*, or ``None`` when it must be refused.

        On success the presented token is consumed and a successor in the same family is
        returned. A token that is unknown, expired, or from an expired family is refused.
        A token spent within the last ``REFRESH_ROTATION_GRACE_SECONDS`` is treated as a
        **benign race** (two tabs refreshing, a client retry after a lost response) and
        rotates into a fresh successor instead of punishing the user. Past that window,
        **replaying a spent or revoked token is treated as theft** and revokes the whole
        family (reuse-detection), so a stolen copy cannot outlive the legitimate one.

        The token is found under the current key's digest or under a
        ``SECRET_KEY_FALLBACKS`` one (ADR 0189), so a key rotation signs nobody out; its
        successor is always stored under the current key.
        """
        digests = refresh_token_digests(raw_token)
        now = datetime.now(UTC)
        with enter_write_unit() as outermost:
            row = session.exec(
                select(RefreshToken)
                .where(RefreshToken.token_hash.in_(digests))  # type: ignore[attr-defined]
                .with_for_update()
            ).first()
            if row is None:
                return None
            # Read once, here: the commit below expires the row, and as soon as it has released
            # the lock another person's sign-in may remove it (ADR 0267).
            user_id, family_id = row.user_id, row.family_id
            family_revoked = session.exec(
                select(RefreshToken.id).where(
                    RefreshToken.family_id == family_id,
                    RefreshToken.revoked_at.is_not(None),  # type: ignore[attr-defined]
                ).limit(1)
            ).first() is not None
            # A concurrent rotation may insert a successor after logout's family
            # scan. Any revoked ancestor remains a family tombstone until the shared
            # absolute expiry, so that late successor cannot reopen the session.
            if family_revoked or (
                row.used_at is not None and not self._within_reuse_grace(row, now)
            ):
                # A revoked family or spent token replayed outside the race window —
                # the theft signal. Kill the whole family and surface it to operators: this is a
                # security event, not a routine 401.
                self._revoke_family(session, family_id, now)
                self._commit_if_outermost(session, outermost)
                _logger.warning(
                    "refresh_token_reuse_detected: revoked refresh-token family "
                    "%s for user %s (ADR 0054 reuse-detection)",
                    family_id,
                    user_id,
                )
                return None
            if _as_utc(row.expires_at) <= now or _as_utc(row.family_expires_at) <= now:
                return None
            token_version = row.token_version
            if token_version is None:
                # Promote an existing family on its first post-upgrade rotation.
                # Capture before minting/resolving a principal: reading a new epoch
                # afterwards would let a concurrent reset reopen the session. Whether the
                # account is active is asked below, for this family as for every other.
                token_version = session.exec(
                    select(User.token_version).where(User.id == user_id)
                ).first()
            if token_version is None or not self._epoch_is_current(
                session, user_id, token_version
            ):
                self._revoke_family(session, family_id, now)
                self._commit_if_outermost(session, outermost)
                return None
            if row.used_at is None:
                row.used_at = now
                session.add(row)  # arch-allow-mutations-emit-audit: refresh-token session infra (like the outbox) rides enter_write_unit, not BaseService — it is not a BaseTable domain aggregate
                record_write(session, row, "fields", "used_at")
            new_raw = self._mint(
                session, user_id, family_id, _as_utc(row.family_expires_at), now, token_version
            )
            self._commit_if_outermost(session, outermost)
            return RefreshRotation(user_id=user_id, token=new_raw, token_version=token_version)

    def revoke_presented(self, session: Session, raw_token: str) -> None:
        """Revoke the presented token's entire family, including live successors.

        Used by cookie-only logout. A spent or expired member can still identify
        its family, but possession of it never revokes another family or changes
        the subject's global access-token epoch. Unknown cookies are a no-op.
        """
        with enter_write_unit() as outermost:
            row = session.exec(
                select(RefreshToken)
                .where(RefreshToken.token_hash.in_(refresh_token_digests(raw_token)))
                .with_for_update()
            ).first()
            if row is not None:
                self._revoke_family(session, row.family_id, datetime.now(UTC))
                self._commit_if_outermost(session, outermost)

    def revoke_all_for_user(self, session: Session, user_id: uuid.UUID) -> None:
        """Revoke every live refresh token for *user_id* (logout / deactivate / reset).

        Wired as ``UsersService``'s refresh-revoker, so it runs in the same flow that bumps
        the access-token epoch — one security event kills both credentials.
        """
        now = datetime.now(UTC)
        with enter_write_unit() as outermost:
            rows = session.exec(
                select(RefreshToken).where(
                    RefreshToken.user_id == user_id,
                    RefreshToken.revoked_at.is_(None),  # type: ignore[attr-defined]
                ).with_for_update()
            ).all()
            self._revoke_rows(session, rows, now)
            self._commit_if_outermost(session, outermost)

    def purge_expired(self, session: Session) -> int:
        """Delete every row whose family absolute lifetime has passed; return the count.

        A refresh-token row is dead weight once its ``family_expires_at`` is in the past:
        it can never rotate again, and reuse-detection no longer needs it (a replay past the
        family cap is refused as expired before the spent-token check matters). Spent and
        revoked rows *inside* a live family are deliberately kept — they are the tripwire
        reuse-detection fires on. Nothing has to call this: every sign-in removes up to 1,000
        of these rows (ADR 0267). It empties an old table in one go, and raises when the
        database refuses that.
        """
        with enter_write_unit() as outermost:
            removed = remove_expired(session, RefreshToken, limit=None)
            self._commit_if_outermost(session, outermost)
        return removed

    @staticmethod
    def _within_reuse_grace(row: RefreshToken, now: datetime) -> bool:
        """Whether *row* was spent recently enough to be a benign race, not a replay."""
        if row.used_at is None:  # pragma: no cover - guarded by the caller
            return False
        grace = timedelta(seconds=settings.REFRESH_ROTATION_GRACE_SECONDS)
        return now - _as_utc(row.used_at) <= grace

    def _mint(
        self,
        session: Session,
        user_id: uuid.UUID,
        family_id: uuid.UUID,
        family_expires_at: datetime,
        now: datetime,
        token_version: int | None,
    ) -> str:
        """Create one token row in *family_id*; return the raw token (stored only by digest)."""
        raw = generate_refresh_token()
        expires_at = min(
            now + timedelta(seconds=settings.REFRESH_TOKEN_TTL_SECONDS), family_expires_at
        )
        token = RefreshToken(
            user_id=user_id,
            token_version=token_version,
            family_id=family_id,
            token_hash=refresh_token_digest(raw),
            expires_at=expires_at,
            family_expires_at=family_expires_at,
        )
        session.add(token)  # arch-allow-mutations-emit-audit: refresh-token session infra (like the outbox) rides enter_write_unit, not BaseService — it is not a BaseTable domain aggregate
        record_write(session, token, "append")
        return raw

    @staticmethod
    def _epoch_is_current(session: Session, user_id: uuid.UUID, token_version: int) -> bool:
        current = session.exec(
            select(User.token_version, User.is_active).where(User.id == user_id)
        ).first()
        return current is not None and current.is_active and current.token_version == token_version

    def _revoke_family(self, session: Session, family_id: uuid.UUID, now: datetime) -> None:
        """Revoke every live token in *family_id* — reuse-detection's blast radius."""
        rows = session.exec(
            select(RefreshToken).where(
                RefreshToken.family_id == family_id,
                RefreshToken.revoked_at.is_(None),  # type: ignore[attr-defined]
            ).with_for_update()
        ).all()
        self._revoke_rows(session, rows, now)

    @staticmethod
    def _revoke_rows(
        session: Session, rows: Sequence[RefreshToken], now: datetime
    ) -> None:
        """Stamp *rows* revoked at *now* and stage them for the enclosing write unit."""
        for row in rows:
            row.revoked_at = now
            record_write(session, row, "fields", "revoked_at")
        session.add_all(rows)  # arch-allow-mutations-emit-audit: refresh-token session infra revocation write; rides enter_write_unit, not BaseService

    @staticmethod
    def _commit_if_outermost(session: Session, outermost: bool) -> None:
        """Commit only the outermost refresh write; a nested one joins the outer unit."""
        if outermost:
            session.commit()  # arch-allow-mutations-emit-audit: a standalone refresh-token write is its own committed unit; a nested one defers to the outer BaseService commit


__all__ = ["RefreshTokenService", "remove_expired"]
