"""An account that goes takes its sessions with it, in one write (ADR 0196, ADR 0054).

The example does not mount the accounts module, so it is mounted here beside the example's own
sign-in and ``/me``, with the wiring ``main.build()`` uses. The caller is the signed-in person,
judged by the provider that asks the store about the account on every request.
"""

from __future__ import annotations

import dataclasses
import uuid
from collections.abc import Callable, Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlmodel import Session, select

from app import auth, main
from control_plane import control_plane
from terp.capabilities.audit import AuditEvent
from terp.capabilities.identity import RefreshToken, RefreshTokenService, User
from terp.capabilities.mail import MAIL_SEND, CapturingMailTransport, MailSettings, configure_mail, reset_mail
from terp.capabilities.users import (
    AccountDeletion,
    SelfService,
    UserProvision,
    UsersService,
    build_accounts_module,
)
from terp.core import ConflictError, InMemoryThrottleStore, InProcessJobQueue, JobCatalog, Roles
from terp.core._internal.session_guard import WriteGuardedSession
from terp.core.jobs import reset_jobs_runtime

_PASSWORD = "correct horse battery staple"
_LEAVING, _STAYING = "leaving@example.test", "staying@example.test"


@pytest.fixture
def terp_test_db_url(terp_migrated_db_url: str) -> str:
    return terp_migrated_db_url


@pytest.fixture
def app_that(db_engine: Engine) -> Iterator[Callable[[AccountDeletion], FastAPI]]:
    """The example's sign-in and ``/me`` beside self-service accounts that close as declared."""
    configure_mail(
        MailSettings(sender="Accounts <noreply@example.test>", host="smtp.example.test"),
        transport=CapturingMailTransport(),
    )

    def build(deletion: AccountDeletion) -> FastAPI:
        accounts = build_accounts_module(
            SelfService(
                reason="members close their own accounts",
                users=auth._users,
                throttle_store=InMemoryThrottleStore(),
                link_base="https://app.example.test",
                deletion=deletion,
            )
        )
        return main._create(
            auth.login_module,
            auth.me_module,
            accounts,
            title="closing an account",
            capability_names=main._BASE_CAPABILITIES,
            plane=dataclasses.replace(control_plane, jobs=JobCatalog((*control_plane.jobs.jobs, MAIL_SEND))),
            job_queue=InProcessJobQueue(session_factory=lambda: WriteGuardedSession(db_engine)),
        )

    yield build
    reset_mail()
    reset_jobs_runtime()


def _signed_in(app: FastAPI, email: str) -> TestClient:
    device = TestClient(app, raise_server_exceptions=False)
    answer = device.post("/api/v1/auth/login", json={"email": email, "password": _PASSWORD})
    assert answer.status_code == 200, answer.text
    device.headers["Authorization"] = f"Bearer {answer.json()['access_token']}"
    return device


def _close(device: TestClient) -> tuple[int, str]:
    answer = device.post("/api/v1/accounts/me/close", json={"password": _PASSWORD})
    return answer.status_code, answer.text


def _account(engine: Engine, user_id: uuid.UUID) -> tuple[str, bool, bool] | None:
    """The address, whether it is active and whether it has a password; ``None`` without a row."""
    with Session(engine) as session:
        row = session.exec(select(User).where(User.id == user_id)).first()
        return None if row is None else (row.email, row.is_active, row.hashed_password is not None)


def _scrubbed(user_id: uuid.UUID) -> tuple[str, bool, bool]:
    return f"closed-{user_id.hex}@closed.invalid", False, False


def _sessions(engine: Engine, user_id: uuid.UUID) -> list[str]:
    with Session(engine) as session:
        rows = session.exec(select(RefreshToken).where(RefreshToken.user_id == user_id)).all()
        return ["live" if row.revoked_at is None else "ended" for row in rows]


def _audited(engine: Engine, user_id: uuid.UUID) -> list[str]:
    with Session(engine) as session:
        rows = session.exec(select(AuditEvent).where(AuditEvent.target_id == str(user_id))).all()
        return sorted(str(row.action) for row in rows)


@pytest.mark.parametrize("deletion", list(AccountDeletion))
def test_who_closes_the_account_is_told_so_and_every_session_ends(
    app_that, db_engine: Engine, make_user, deletion: AccountDeletion
) -> None:
    app = app_that(deletion)
    leaving, staying = make_user(_LEAVING, _PASSWORD), make_user(_STAYING, _PASSWORD)
    phone, laptop, somebody_else = (_signed_in(app, email) for email in (_LEAVING, _LEAVING, _STAYING))
    assert [device.get("/api/v1/me/").status_code for device in (phone, laptop)] == [200, 200]

    assert _close(phone) == (204, "")

    kept = None if deletion is AccountDeletion.REMOVE else _scrubbed(leaving)
    assert _account(db_engine, leaving) == kept
    assert _sessions(db_engine, leaving) == ["ended", "ended"]
    for device in (phone, laptop):
        assert device.get("/api/v1/me/").status_code == 401
        assert device.post("/api/v1/auth/refresh").status_code == 401
    # Control: nobody else is signed out.
    assert _sessions(db_engine, staying) == ["live"]
    assert somebody_else.get("/api/v1/me/").status_code == 200


def test_a_reference_that_refuses_the_removal_leaves_a_scrubbed_account_without_a_session(
    app_that, db_engine: Engine, make_user, caplog: pytest.LogCaptureFixture
) -> None:
    app = app_that(AccountDeletion.REMOVE)
    leaving = make_user(_LEAVING, _PASSWORD)
    phone, laptop = _signed_in(app, _LEAVING), _signed_in(app, _LEAVING)
    with db_engine.begin() as connection:
        # A table the app's models do not hold, so building the module could not see it.
        column = "UUID" if db_engine.dialect.name == "postgresql" else "CHAR(32)"
        connection.exec_driver_sql(
            f"CREATE TABLE elsewhere (user_id {column} REFERENCES identity_user (id) ON DELETE RESTRICT)"
        )
        connection.exec_driver_sql("INSERT INTO elsewhere SELECT id FROM identity_user")

    with caplog.at_level("WARNING", logger="terp.capabilities.users.service"):
        assert _close(phone) == (204, "")

    assert _account(db_engine, leaving) == _scrubbed(leaving)
    assert _sessions(db_engine, leaving) == ["ended", "ended"]
    assert laptop.get("/api/v1/me/").status_code == 401
    (warning,) = [r.getMessage() for r in caplog.records if r.name == "terp.capabilities.users.service"]
    assert "a reference refused deleting its row" in warning
    assert f"closing account {leaving}:" in warning
    reason = "elsewhere" if db_engine.dialect.name == "postgresql" else "FOREIGN KEY"
    assert reason in warning.partition("(ADR 0196)")[2], "the database's own reason stands at the end"


def test_an_account_that_is_deleted_ends_its_sessions_in_the_same_write(
    app_that, db_engine: Engine, make_user
) -> None:
    """``delete`` on the service: what an app's own administrator route or a job calls."""
    app = app_that(AccountDeletion.REMOVE)
    leaving, staying = make_user(_LEAVING, _PASSWORD), make_user(_STAYING, _PASSWORD)
    device, _ = _signed_in(app, _LEAVING), _signed_in(app, _STAYING)

    with WriteGuardedSession(db_engine) as session:
        UsersService(refresh_revoker=RefreshTokenService().revoke_all_for_user).delete(session, leaving)

    assert _account(db_engine, leaving) is None
    assert (_sessions(db_engine, leaving), _sessions(db_engine, staying)) == (["ended"], ["live"])
    assert device.get("/api/v1/me/").status_code == 401


@pytest.mark.parametrize("closing", [True, False], ids=["close_account", "delete"])
def test_sessions_that_cannot_be_ended_keep_the_account(
    app_that, db_engine: Engine, make_user, closing: bool
) -> None:
    """One write: when the sessions cannot be ended, nothing has changed."""
    app = app_that(AccountDeletion.REMOVE)
    leaving = make_user(_LEAVING, _PASSWORD)
    device = _signed_in(app, _LEAVING)
    before = (_account(db_engine, leaving), _sessions(db_engine, leaving), _audited(db_engine, leaving))

    def ends_them_and_fails(session: Session, user_id: uuid.UUID) -> None:
        RefreshTokenService().revoke_all_for_user(session, user_id)
        raise RuntimeError("the store of the sessions is not there")

    users = UsersService(refresh_revoker=ends_them_and_fails)
    raised: list[str] = []
    with WriteGuardedSession(db_engine) as session:
        try:
            users.close_account(session, leaving, remove=True) if closing else users.delete(session, leaving)
        except RuntimeError as exc:
            raised.append(str(exc))

    assert raised == ["the store of the sessions is not there"]
    assert before == (_account(db_engine, leaving), _sessions(db_engine, leaving), _audited(db_engine, leaving))
    assert device.get("/api/v1/me/").status_code == 200


@pytest.mark.parametrize("times", [2, 1], ids=["every time", "once"])
def test_the_log_says_scrubbed_only_when_it_was_and_blames_no_reference_alone(
    db_engine: Engine, make_user, caplog: pytest.LogCaptureFixture, times: int
) -> None:
    """The app's own ``refresh_revoker`` raises the conflict here; no reference refused."""
    leaving = make_user(_LEAVING, _PASSWORD)
    before = (_account(db_engine, leaving), _audited(db_engine, leaving))
    called: list[uuid.UUID] = []

    def in_conflict(session: Session, user_id: uuid.UUID) -> None:
        called.append(user_id)
        if len(called) <= times:
            raise ConflictError("the store of the sessions is busy")

    refused = False
    with caplog.at_level("WARNING", logger="terp.capabilities.users.service"):
        with WriteGuardedSession(db_engine) as session:
            try:
                UsersService(refresh_revoker=in_conflict).close_account(session, leaving, remove=True)
            except ConflictError:
                refused = True

    said = [r.getMessage() for r in caplog.records if r.name == "terp.capabilities.users.service"]
    if times == 2:
        assert refused and before == (_account(db_engine, leaving), _audited(db_engine, leaving))
        assert said == []
    else:
        assert not refused and _account(db_engine, leaving) == _scrubbed(leaving)
        assert len(said) == 1 and "refresh_revoker" in said[0] and "scrubbed instead" in said[0]
        assert said[0].partition("(ADR 0196).")[2].strip() == "", "no database refused, so there is no reason of one"


def test_a_new_account_has_no_sessions_to_end(db_session: Session) -> None:
    ended: list[uuid.UUID] = []
    users = UsersService(refresh_revoker=lambda session, user_id: ended.append(user_id))

    created = users.create(db_session, UserProvision(email=_STAYING, password=_PASSWORD, role=Roles.VIEWER)).id
    assert ended == []
    users.delete(db_session, created)
    assert ended == [created]
