"""Refresh-family revocation survives a successor inserted behind a row-lock wait.

The real READ COMMITTED schedule requires PostgreSQL. ``terp_pg_url`` creates a
scratch database and uses the repository's ordinary skip/required-lane contract.

The rest holds a sign-in's removal of ended sessions (ADR 0267) to what stands beside it: a row
another transaction holds, a renewal that is about to answer, and a table of an app that refers
to a session.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from queue import Queue

import pytest
from sqlalchemy import Column, Engine, ForeignKey, Integer, MetaData, Table, event, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlmodel import Session, SQLModel, create_engine, select
from starlette.requests import HTTPConnection

from terp.capabilities.auth import RefreshRotation, refresh_token_digest
from terp.capabilities.identity import (
    AccountToken,
    RefreshToken,
    RefreshTokenService,
    User,
    remove_expired,
)
from terp.capabilities.users import UsersService
from terp.capabilities.users.account_tokens import AccountTokenService
from terp.core import AuditAction, StaleDataError
from terp.core._internal.session_guard import WriteGuardedSession
from terp.core.db import _isolated_test_engine
from terp.core.logging import RedactingFilter
from terp.core.request_authorization import bind_credential_check, retain_authorization

from .write_fixtures import seed_row


@pytest.mark.parametrize("issued_epoch", [None, 0], ids=["legacy-family", "bound-family"])
def test_cookie_logout_refuses_a_successor_inserted_while_revocation_waits(
    terp_pg_url: str, monkeypatch: pytest.MonkeyPatch, issued_epoch: int | None
) -> None:
    engine = create_engine(
        terp_pg_url,
        isolation_level="READ COMMITTED",
        connect_args={"options": "-c lock_timeout=10000 -c statement_timeout=15000"},
    )
    SQLModel.metadata.create_all(engine, tables=[User.__table__, RefreshToken.__table__])
    refresh = RefreshTokenService()
    with Session(engine) as session:
        user = User(email="concurrent-session@example.test")
        seed_row(session, user)
        session.commit()
        user_id = user.id
        ancestor = refresh.issue(session, user_id, token_version=issued_epoch)
        first_rotation = refresh.rotate(session, ancestor)
        assert first_rotation is not None
        successor = first_rotation.token
        unrelated_family = refresh.issue(session, user_id, token_version=0)

    rotation_holds_row = threading.Event()
    allow_rotation_to_finish = threading.Event()
    logout_has_connection = threading.Event()
    errors: Queue[BaseException] = Queue()
    rotations: Queue[RefreshRotation | None] = Queue()
    logout_pid: Queue[int] = Queue()
    original_mint = refresh._mint

    def pause_before_successor_insert(*args, **kwargs):
        # rotate() already holds its presented successor's FOR UPDATE lock.
        # It has validated the family, but has not inserted the next token yet.
        rotation_holds_row.set()
        assert allow_rotation_to_finish.wait(10), "revocation never reached the held row"
        return original_mint(*args, **kwargs)

    monkeypatch.setattr(refresh, "_mint", pause_before_successor_insert)

    def rotate() -> None:
        try:
            with Session(engine) as session:
                rotations.put(refresh.rotate(session, successor))
        except BaseException as exc:
            errors.put(exc)

    def logout() -> None:
        try:
            with Session(engine) as session:
                logout_pid.put(session.scalar(text("SELECT pg_backend_pid()")))
                logout_has_connection.set()
                refresh.revoke_presented(session, ancestor)
        except BaseException as exc:
            errors.put(exc)

    rotating = threading.Thread(target=rotate, daemon=True)
    logging_out = threading.Thread(target=logout, daemon=True)
    try:
        rotating.start()
        assert rotation_holds_row.wait(10), "rotation never acquired its row lock"
        logging_out.start()
        assert logout_has_connection.wait(10), "logout never opened its connection"
        pid = logout_pid.get_nowait()

        # A client-side event before execute is insufficient: the SELECT's server
        # snapshot must actually precede the late INSERT. Observe the real lock
        # wait before allowing the rotation to commit on its other connection.
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as observer:
            deadline = time.monotonic() + 10
            while True:
                wait_type = observer.execute(
                    text("SELECT wait_event_type FROM pg_stat_activity WHERE pid = :pid"),
                    {"pid": pid},
                ).scalar_one()
                if wait_type == "Lock":
                    break
                assert time.monotonic() < deadline, "logout never blocked on the rotating row"
                assert errors.empty(), "a concurrent operation failed before the lock wait"
                allow_rotation_to_finish.wait(0.01)
        allow_rotation_to_finish.set()
        rotating.join(10)
        logging_out.join(10)
        assert not rotating.is_alive() and not logging_out.is_alive(), "refresh race did not finish"
        if not errors.empty():
            raise errors.get_nowait()
        late_rotation = rotations.get_nowait()
        assert late_rotation is not None
        monkeypatch.setattr(refresh, "_mint", original_mint)

        with Session(engine) as session:
            late_row = session.exec(
                select(RefreshToken).where(
                    RefreshToken.token_hash == refresh_token_digest(late_rotation.token)
                )
            ).one()
            # The SELECT that waited held an older snapshot and really missed C.
            assert late_row.revoked_at is None
            assert session.get(User, user_id).token_version == 0
            assert refresh.rotate(session, late_rotation.token) is None
            session.refresh(late_row)
            assert late_row.revoked_at is not None
            assert refresh.rotate(session, unrelated_family) is not None
    finally:
        allow_rotation_to_finish.set()
        rotating.join(10)
        if logging_out.ident is not None:
            logging_out.join(10)
        engine.dispose()


def test_a_sign_in_leaves_an_ended_row_another_transaction_holds_and_does_not_wait(
    terp_pg_url: str,
) -> None:
    """Two sign-ins at the same moment never wait for each other's clean-up (ADR 0267)."""
    engine = create_engine(terp_pg_url, connect_args={"options": "-c lock_timeout=2000"})
    SQLModel.metadata.create_all(engine, tables=[User.__table__, RefreshToken.__table__])
    refresh = RefreshTokenService()
    ended = datetime.now(UTC) - timedelta(days=1)

    def stored() -> set[str]:
        with Session(engine) as session:
            hashes = session.exec(select(RefreshToken.token_hash)).all()
        return {digest for digest in hashes if digest in {"held", "free"}}

    try:
        with Session(engine) as session:
            for digest in ("held", "free"):
                seed_row(session, RefreshToken(
                    user_id=uuid.uuid4(), family_id=uuid.uuid4(), token_hash=digest,
                    expires_at=ended, family_expires_at=ended,
                ))
            session.commit()
        with Session(engine) as holder:
            holder.exec(
                select(RefreshToken.id).where(RefreshToken.token_hash == "held").with_for_update()
            ).one()
            with Session(engine) as session:
                refresh.issue(session, uuid.uuid4())
            assert stored() == {"held"}
        with Session(engine) as session:
            refresh.issue(session, uuid.uuid4())
        assert stored() == set()
    finally:
        engine.dispose()


def test_purge_expired_waits_for_an_ended_row_another_transaction_holds(terp_pg_url: str) -> None:
    """Every ended row goes, so a held one is waited for and not left behind (ADR 0267)."""
    engine = create_engine(terp_pg_url, connect_args={"options": "-c lock_timeout=200"})
    SQLModel.metadata.create_all(engine, tables=[User.__table__, RefreshToken.__table__])
    refresh = RefreshTokenService()
    ended = datetime.now(UTC) - timedelta(days=1)
    try:
        with Session(engine) as session:
            for digest in ("held", "free"):
                seed_row(session, RefreshToken(
                    user_id=uuid.uuid4(), family_id=uuid.uuid4(), token_hash=digest,
                    expires_at=ended, family_expires_at=ended,
                ))
            session.commit()
        with Session(engine) as holder:
            holder.exec(
                select(RefreshToken.id).where(RefreshToken.token_hash == "held").with_for_update()
            ).one()
            with Session(engine) as session, pytest.raises(OperationalError, match="lock timeout"):
                refresh.purge_expired(session)
        with Session(engine) as session:
            assert refresh.purge_expired(session) == 2
    finally:
        engine.dispose()


def test_a_token_that_is_being_spent_is_not_removed_in_that_moment(terp_pg_url: str) -> None:
    """Its link expired while the password was hashed. The row is held until it is marked as
    used, so somebody else's request for a mail leaves it alone (ADR 0267)."""
    engine = create_engine(terp_pg_url, connect_args={"options": "-c lock_timeout=2000"})
    SQLModel.metadata.create_all(engine, tables=[AccountToken.__table__])
    removed: list[int] = []

    class Spending(AccountTokenService):
        def _save(self, session: Session, entity: AccountToken, action: AuditAction) -> AccountToken:
            with Session(engine) as other:
                removed.append(remove_expired(other, AccountToken))
                other.commit()
            return super()._save(session, entity, action)

    try:
        with Session(engine) as session:
            seed_row(session, AccountToken(
                purpose="reset", token_hash="expired just now",
                expires_at=datetime.now(UTC) - timedelta(seconds=1),
            ))
            session.commit()
            row = session.exec(select(AccountToken)).one()
            Spending().consume(session, row)
        assert removed == [0]
        with Session(engine) as session:
            assert session.exec(select(AccountToken)).one().used_at is not None
            assert remove_expired(session, AccountToken) == 1
    finally:
        engine.dispose()


def _when_it_commits(session: Session, action: Callable[[], object]) -> list[BaseException | None]:
    """Run *action* once, right after *session* commits; what it raised, or ``None``, is added.

    It runs in a thread of its own, as another request does: whether a write is the outermost
    one is kept for each context, so in this thread it would join the write that commits.
    """
    outcome: list[BaseException | None] = []

    def attempt() -> None:
        try:
            action()
        except BaseException as exc:
            outcome.append(exc)
        else:
            outcome.append(None)

    def committed(_session: Session) -> None:
        if not outcome:
            other = threading.Thread(target=attempt, daemon=True)
            other.start()
            other.join(15)

    event.listen(session, "after_commit", committed)
    return outcome


def _ends_now(engine: Engine, family_id: uuid.UUID) -> None:
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE identity_refresh_token SET family_expires_at = :ended WHERE family_id = :family"),
            {"ended": datetime.now(UTC) - timedelta(seconds=1), "family": family_id},
        )


@pytest.mark.parametrize("signed_out", [True, False], ids=["signed-out", "renewed"])
def test_a_renewal_is_answered_when_a_sign_in_removes_its_row_right_after_its_commit(
    terp_pg_url: str, caplog: pytest.LogCaptureFixture, signed_out: bool
) -> None:
    """The session ends and another person signs in, before the renewal has given its answer."""
    engine = create_engine(terp_pg_url, connect_args={"options": "-c lock_timeout=10000"})
    SQLModel.metadata.create_all(engine, tables=[User.__table__, RefreshToken.__table__])
    refresh = RefreshTokenService()
    try:
        with Session(engine) as session:
            user = User(email="renews@example.test")
            seed_row(session, user)
            session.commit()
            user_id = user.id
            raw = refresh.issue(session, user_id, token_version=0)
            if signed_out:
                refresh.revoke_presented(session, raw)
            digest = refresh_token_digest(raw)
            family_id = session.exec(
                select(RefreshToken.family_id).where(RefreshToken.token_hash == digest)
            ).one()

        def another_person_signs_in() -> None:
            _ends_now(engine, family_id)
            with Session(engine) as other:
                refresh.issue(other, uuid.uuid4())

        answer: object = "no answer"
        failure: Exception | None = None
        with Session(engine) as session:
            outcome = _when_it_commits(session, another_person_signs_in)
            with caplog.at_level("WARNING", logger="terp.capabilities.identity.refresh"):
                try:
                    answer = refresh.rotate(session, raw)
                except Exception as exc:
                    failure = exc

        assert outcome == [None], "the other sign-in ran, and succeeded"
        with Session(engine) as session:
            assert session.exec(
                select(RefreshToken.id).where(RefreshToken.family_id == family_id)
            ).all() == [], "it removed the rows of the session that ended"
        assert failure is None
        logged = [record.getMessage() for record in caplog.records]
        if signed_out:
            assert answer is None
            (line,) = logged
            assert "refresh_token_reuse_detected" in line
            assert str(family_id) in line and str(user_id) in line
        else:
            assert isinstance(answer, RefreshRotation)
            assert (answer.user_id, answer.token_version, logged) == (user_id, 0, [])
    finally:
        engine.dispose()


def _two_ended_sessions_and_a_reference(engine: Engine) -> list[RefreshToken]:
    """Two ended sessions, and a table of an app that refers to the older one without saying
    what a deletion does."""
    now = datetime.now(UTC)
    SQLModel.metadata.create_all(engine, tables=[User.__table__, RefreshToken.__table__])
    with Session(engine, expire_on_commit=False) as session:
        ended = [
            RefreshToken(
                user_id=uuid.uuid4(), family_id=uuid.uuid4(), token_hash=uuid.uuid4().hex,
                expires_at=now - timedelta(days=age), family_expires_at=now - timedelta(days=age),
            )
            for age in (2, 1)
        ]
        for row in ended:
            seed_row(session, row)
        session.commit()
    device = Table(
        "app_device",
        MetaData(),
        Column("id", Integer, primary_key=True),
        Column("session_id", ForeignKey(RefreshToken.__table__.c.id, name="app_device_session")),
    )
    with engine.begin() as connection:
        device.create(connection)
        connection.execute(device.insert().values(session_id=ended[0].id))
    return ended


def _stored(engine: Engine) -> set[str]:
    with Session(engine) as session:
        return set(session.exec(select(RefreshToken.token_hash)).all())


def test_a_sign_in_succeeds_while_a_table_of_the_app_refers_to_an_ended_session(
    terp_db_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    """The database refuses the removal. The rows stay, the log names the rule, and nobody is
    kept out by it (ADR 0267)."""
    refresh = RefreshTokenService()
    signed_in: list[str] = []
    refused: list[IntegrityError] = []
    with _isolated_test_engine(terp_db_url) as engine:
        ended = _two_ended_sessions_and_a_reference(engine)
        with caplog.at_level("WARNING", logger="terp.capabilities.identity.refresh"):
            for _ in range(3):
                try:
                    with WriteGuardedSession(engine) as session:
                        signed_in.append(refresh_token_digest(refresh.issue(session, uuid.uuid4())))
                except IntegrityError as exc:
                    refused.append(exc)

        assert refused == []
        assert _stored(engine) == {*(row.token_hash for row in ended), *signed_in}
        names_the_constraint = engine.dialect.name == "postgresql"  # SQLite's driver does not

    assert len(caplog.records) == 3
    for record in caplog.records:
        assert RedactingFilter().filter(record), "as the app's own log writes it"
        assert "identity_refresh_token" in record.getMessage()
        assert ("app_device_session" in record.getMessage()) is names_the_constraint
        for row in ended:
            for value in (row.id, row.id.hex, row.user_id, row.family_id, row.token_hash):
                assert str(value) not in str(vars(record))


def test_a_refused_removal_says_that_no_row_went(terp_db_url: str) -> None:
    with _isolated_test_engine(terp_db_url) as engine:
        ended = _two_ended_sessions_and_a_reference(engine)
        with WriteGuardedSession(engine) as session:
            assert remove_expired(session, RefreshToken) == 0

        assert _stored(engine) == {row.token_hash for row in ended}


def test_purge_expired_is_refused_while_a_table_of_the_app_refers_to_an_ended_session(
    terp_db_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Somebody asked for every ended row, so they get the refusal, not a line in the log."""
    with _isolated_test_engine(terp_db_url) as engine:
        ended = _two_ended_sessions_and_a_reference(engine)
        with WriteGuardedSession(engine) as session, pytest.raises(IntegrityError):
            RefreshTokenService().purge_expired(session)

        assert _stored(engine) == {row.token_hash for row in ended}
    assert caplog.records == []


@pytest.mark.parametrize("remove", [True, False], ids=["removed", "scrubbed"])
def test_an_account_is_held_while_whoever_closes_it_is_checked_once_more(terp_pg_url: str, remove: bool) -> None:
    """A sign-out elsewhere was there before that check, or waits until the account is closed."""
    engine = create_engine(terp_pg_url)
    SQLModel.metadata.create_all(engine, tables=[User.__table__, RefreshToken.__table__])
    held: list[bool] = []

    def checked_once_more(_session: Session) -> bool:
        with Session(engine) as other:
            asked = select(User.id).where(User.id == user_id).with_for_update(nowait=True)
            try:
                other.exec(asked).one()
            except OperationalError:
                held.append(True)
            else:
                held.append(False)
        return True

    try:
        with Session(engine) as session:
            user = User(email="closes@example.test")
            seed_row(session, user)
            session.commit()
            user_id = user.id
        request = HTTPConnection({"type": "http"})
        bind_credential_check(request, user_id, checked_once_more)
        with WriteGuardedSession(engine) as session:
            retain_authorization(request.scope, session, lambda _session: True)
            UsersService().close_account(session, user_id, remove=remove)
    finally:
        engine.dispose()
    assert held == [True]


def test_an_account_that_is_deleted_while_its_sessions_are_ended_elsewhere_is_deleted(
    terp_pg_url: str,
) -> None:
    """Both writes hold the account's row before its sessions, so neither waits for the other
    in turn: the deletion goes through, and the sign-out finds that the account changed."""
    engine = create_engine(terp_pg_url, connect_args={"options": "-c lock_timeout=10000"})
    SQLModel.metadata.create_all(engine, tables=[User.__table__, RefreshToken.__table__])
    refresh = RefreshTokenService()
    signed_out: list[BaseException | None] = []
    waited: list[bool] = []

    def sign_out() -> None:
        try:
            with Session(engine) as session:
                UsersService(refresh.revoke_all_for_user).revoke_sessions(session, user_id)
        except BaseException as exc:
            signed_out.append(exc)
        else:
            signed_out.append(None)

    other = threading.Thread(target=sign_out, daemon=True)

    def ends_them_while_somebody_signs_out(session: Session, subject: uuid.UUID) -> None:
        refresh.revoke_all_for_user(session, subject)
        session.flush()
        other.start()
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as observer:
            deadline = time.monotonic() + 10
            waiting = text(
                "SELECT count(*) FROM pg_stat_activity"
                " WHERE datname = current_database() AND wait_event_type = 'Lock'"
            )
            while not observer.execute(waiting).scalar_one() and time.monotonic() < deadline:
                time.sleep(0.01)
            waited.append(bool(observer.execute(waiting).scalar_one()))

    failure: Exception | None = None
    try:
        with Session(engine) as session:
            user = User(email="deleted@example.test")
            seed_row(session, user)
            session.commit()
            user_id = user.id
            refresh.issue(session, user_id, token_version=0)
        with Session(engine) as session:
            try:
                UsersService(ends_them_while_somebody_signs_out).delete(session, user_id)
            except Exception as exc:
                failure = exc
        assert waited == [True], "the sign-out waited for the deletion"
        other.join(15)
        assert failure is None
        assert [type(outcome) for outcome in signed_out] == [StaleDataError]
        with Session(engine) as session:
            assert session.exec(select(User)).all() == []
            assert [row.revoked_at is None for row in session.exec(select(RefreshToken))] == [False]
    finally:
        if other.ident is not None:
            other.join(15)
        engine.dispose()
