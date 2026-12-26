"""End-to-end (ADR 0054): rotating refresh tokens over the shipped example composition.

Drives ``main.build()`` (which wires the refresh seams + ``require_refresh=True``), so it
proves the whole path over real HTTP: login sets an httpOnly refresh cookie, ``/refresh``
rotates it for a fresh access token, a replayed (spent) token trips reuse-detection and
kills the family, and logout / deactivate / password-reset revoke the refresh tokens too —
so a revoked session cannot refresh its way back in.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from identity_fixtures import FixtureUsers, refresh_row
from terp.capabilities.identity import RefreshToken, RefreshTokenService, User, remove_expired
from terp.capabilities.users import UsersService
from terp.core import AuthenticationError, Roles, settings, write_transaction

_COOKIE = "terp_refresh"


def _login(app_db: FastAPI, email: str, password: str) -> TestClient:
    client = TestClient(app_db)
    response = client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert response.status_code == 200, response.text
    client.headers["Authorization"] = f"Bearer {response.json()['access_token']}"
    return client


# --- login + refresh happy path --------------------------------------------- #
def test_login_sets_an_httponly_refresh_cookie(app_db: FastAPI, make_user) -> None:
    make_user("cookie@example.com", "correct horse battery", Roles.EDITOR)
    client = TestClient(app_db)
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "cookie@example.com", "password": "correct horse battery"},
    )
    assert response.status_code == 200
    assert response.cookies.get(_COOKIE)  # the rotating refresh token rides a cookie
    set_cookie = response.headers["set-cookie"].lower()
    assert "httponly" in set_cookie
    assert "path=/api/v1/auth" in set_cookie


def test_refresh_rotates_for_a_fresh_access_token(app_db: FastAPI, make_user) -> None:
    make_user("rot@example.com", "correct horse battery", Roles.EDITOR)
    client = _login(app_db, "rot@example.com", "correct horse battery")

    refreshed = client.post("/api/v1/auth/refresh")
    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.json()["token_type"] == "bearer"
    # The new access token authenticates a real request.
    client.headers["Authorization"] = f"Bearer {refreshed.json()['access_token']}"
    assert client.get("/api/v1/notes/").status_code == 200


def test_refresh_without_a_cookie_is_unauthenticated(app_db: FastAPI) -> None:
    assert TestClient(app_db).post("/api/v1/auth/refresh").status_code == 401


def test_refresh_with_an_unknown_cookie_is_unauthenticated(app_db: FastAPI) -> None:
    client = TestClient(app_db)
    client.cookies.set(_COOKIE, "not-a-real-refresh-token")
    assert client.post("/api/v1/auth/refresh").status_code == 401


# --- rotation + reuse-detection --------------------------------------------- #
def test_a_replayed_refresh_token_revokes_the_whole_family(
    app_db: FastAPI, make_user, monkeypatch, caplog
) -> None:

    # Grace 0: any replay of a spent token is theft (no benign-race window in this test).
    monkeypatch.setattr(settings, "REFRESH_ROTATION_GRACE_SECONDS", 0)
    make_user("theft@example.com", "correct horse battery", Roles.EDITOR)
    client = _login(app_db, "theft@example.com", "correct horse battery")
    stolen = client.cookies[_COOKIE]

    # The legitimate client rotates once (spending `stolen`, receiving a successor).
    first = client.post("/api/v1/auth/refresh")
    assert first.status_code == 200
    successor = client.cookies[_COOKIE]
    assert successor != stolen

    # Replaying the spent token is the theft signal: it is refused AND kills the family,
    # and the security event is surfaced to operators via a structured warning.
    attacker = TestClient(app_db)
    attacker.cookies.set(_COOKIE, stolen)
    with caplog.at_level("WARNING", logger="terp.capabilities.identity.refresh"):
        assert attacker.post("/api/v1/auth/refresh").status_code == 401
    assert any("refresh_token_reuse_detected" in r.getMessage() for r in caplog.records)

    # The legitimate successor is now dead too — the whole family was revoked.
    legit = TestClient(app_db)
    legit.cookies.set(_COOKIE, successor)
    assert legit.post("/api/v1/auth/refresh").status_code == 401


def test_a_racing_rotation_within_the_grace_window_is_benign(
    app_db: FastAPI, make_user
) -> None:
    # Two tabs sharing the cookie jar (or a client retry after a lost response) present the
    # same token twice in quick succession. Within REFRESH_ROTATION_GRACE_SECONDS that is a
    # benign race, not theft: both rotations succeed and the family stays alive.
    make_user("tabs@example.com", "correct horse battery", Roles.EDITOR)
    client = _login(app_db, "tabs@example.com", "correct horse battery")
    shared = client.cookies[_COOKIE]

    first = client.post("/api/v1/auth/refresh")
    assert first.status_code == 200

    other_tab = TestClient(app_db)
    other_tab.cookies.set(_COOKIE, shared)
    second = other_tab.post("/api/v1/auth/refresh")
    assert second.status_code == 200  # honoured, not a family kill

    # Both successors remain live: each tab can keep refreshing independently.
    assert client.post("/api/v1/auth/refresh").status_code == 200
    assert other_tab.post("/api/v1/auth/refresh").status_code == 200


# --- revocation ties in ------------------------------------------------------ #
def test_logout_clears_the_cookie_and_kills_refresh(app_db: FastAPI, make_user) -> None:
    make_user("out@example.com", "correct horse battery", Roles.EDITOR)
    client = _login(app_db, "out@example.com", "correct horse battery")
    cookie = client.cookies[_COOKIE]

    assert client.post("/api/v1/auth/logout").status_code == 204

    # The refresh token is dead after logout — a re-login is required, not a silent refresh.
    replay = TestClient(app_db)
    replay.cookies.set(_COOKIE, cookie)
    assert replay.post("/api/v1/auth/refresh").status_code == 401


def test_deactivation_kills_refresh(app_db: FastAPI, make_user, db_session) -> None:
    uid = make_user("gone@example.com", "correct horse battery", Roles.EDITOR)
    client = _login(app_db, "gone@example.com", "correct horse battery")
    cookie = client.cookies[_COOKIE]

    # Deactivate through the app-wired service (the same one /logout uses): it revokes the
    # refresh families alongside the access-token epoch.
    UsersService(refresh_revoker=RefreshTokenService().revoke_all_for_user).set_active(
        db_session, uid, active=False
    )

    replay = TestClient(app_db)
    replay.cookies.set(_COOKIE, cookie)
    assert replay.post("/api/v1/auth/refresh").status_code == 401


def test_admin_password_reset_kills_refresh_over_the_api(app_db: FastAPI, make_user) -> None:
    admin_id = make_user("admin@example.com", "correct horse battery", Roles.ADMIN)
    victim_id = make_user("victim@example.com", "correct horse battery", Roles.EDITOR)
    victim = _login(app_db, "victim@example.com", "correct horse battery")
    cookie = victim.cookies[_COOKIE]

    admin = _login(app_db, "admin@example.com", "correct horse battery")
    reset = admin.post(
        f"/api/v1/users/{victim_id}/reset-password",
        json={"password": "a brand new correct passphrase"},
    )
    assert reset.status_code == 200, reset.text

    # The victim's refresh cookie is dead after the admin reset (a compromise-response path).
    replay = TestClient(app_db)
    replay.cookies.set(_COOKIE, cookie)
    assert replay.post("/api/v1/auth/refresh").status_code == 401
    assert admin_id != victim_id  # (distinct users; keeps the last-admin invariant satisfied)


def test_refresh_rechecks_the_subject_is_still_active(app_db: FastAPI, make_user, db_session) -> None:
    uid = make_user("race@example.com", "correct horse battery", Roles.EDITOR)
    client = _login(app_db, "race@example.com", "correct horse battery")

    # Simulate a race/partial wiring: the refresh token row is still live, but the subject
    # itself has gone inactive. `/refresh` must rebuild an ACTIVE principal from the store,
    # so it refuses instead of minting a fresh access token from a live cookie alone.
    inactive = FixtureUsers().deactivate_at_current_epoch(db_session, uid)
    assert not inactive.is_active and inactive.token_version == 0

    assert client.post("/api/v1/auth/refresh").status_code == 401


# --- a session from before the epoch of its account was stored ----------------- #
def test_an_older_session_goes_on_at_the_epoch_of_its_own_account(
    db_session: Session, make_user
) -> None:
    """It takes that epoch at its first renewal, and is held to it from then on."""
    service = RefreshTokenService()
    # Another account, stored first and at another epoch.
    UsersService().revoke_sessions(db_session, make_user("other@example.test", "correct horse battery"))
    user_id = make_user("older@example.test", "correct horse battery")
    older = service.issue(db_session, user_id)
    assert refresh_row(db_session, older).token_version is None

    renewed = service.rotate(db_session, older)

    assert renewed is not None
    assert (renewed.user_id, renewed.token_version) == (user_id, 0)


def test_an_older_session_of_a_deactivated_account_ends(db_session: Session, make_user) -> None:
    service = RefreshTokenService()
    user_id = make_user("closed@example.test", "correct horse battery")
    older = service.issue(db_session, user_id)
    FixtureUsers().deactivate_at_current_epoch(db_session, user_id)

    assert service.rotate(db_session, older) is None

    row = refresh_row(db_session, older)
    db_session.refresh(row)
    assert row.revoked_at is not None


# --- service-level expiry (idle + absolute family cap) ----------------------- #
def test_rotate_refuses_an_idle_expired_token(db_session, make_user, advance_refresh_clock) -> None:
    service = RefreshTokenService()
    user_id = make_user("idle@example.test", "correct horse battery")
    raw = service.issue(db_session, user_id)
    row = refresh_row(db_session, raw)
    now = advance_refresh_clock(settings.REFRESH_TOKEN_TTL_SECONDS)
    assert row.expires_at.replace(tzinfo=UTC) == now < row.family_expires_at.replace(tzinfo=UTC)
    assert service.rotate(db_session, raw) is None


def test_rotate_refuses_a_token_at_the_family_absolute_cap(
    db_session, make_user, advance_refresh_clock, monkeypatch,
) -> None:
    service = RefreshTokenService()
    user_id = make_user("capped@example.test", "correct horse battery")
    monkeypatch.setattr(settings, "REFRESH_FAMILY_TTL_SECONDS", 60)
    raw = service.issue(db_session, user_id)
    advance_refresh_clock(59)
    successor = service.rotate(db_session, raw)
    assert successor is not None
    now = advance_refresh_clock(1)
    row = refresh_row(db_session, successor.token)
    assert row.expires_at.replace(tzinfo=UTC) == now == row.family_expires_at.replace(tzinfo=UTC)
    assert service.rotate(db_session, successor.token) is None


# --- the rows of ended sessions (ADR 0267) ------------------------------------ #
def _store_sessions_ending_at(engine: Engine, moments: Iterable[datetime]) -> list[str]:
    """One stored token for each moment, each a session of its own; their digests, in order."""
    rows = [
        {
            "id": uuid.uuid4(), "created_at": moment, "updated_at": moment, "version": 1,
            "user_id": uuid.uuid4(), "family_id": uuid.uuid4(), "token_hash": uuid.uuid4().hex,
            "expires_at": moment, "family_expires_at": moment,
        }
        for moment in moments
    ]
    with engine.begin() as connection:
        connection.execute(RefreshToken.__table__.insert(), rows)
    return [row["token_hash"] for row in rows]


def _stored(engine: Engine) -> set[str]:
    with Session(engine) as session:
        return set(session.exec(select(RefreshToken.token_hash)).all())


def _one_session_of_each_kind(
    service: RefreshTokenService, session: Session, user_id: uuid.UUID
) -> list[str]:
    """A session with a used and an unused token, and one that was signed out; their digests."""
    first = service.issue(session, user_id)
    rotation = service.rotate(session, first)
    assert rotation is not None
    signed_out = service.issue(session, user_id)
    service.revoke_presented(session, signed_out)
    rows = [refresh_row(session, raw) for raw in (first, rotation.token, signed_out)]
    assert [(row.used_at is None, row.revoked_at is None) for row in rows] == [
        (False, True), (True, True), (True, False),
    ]
    return [row.token_hash for row in rows]


def test_a_sign_in_removes_the_sessions_that_ended_and_no_row_of_a_running_one(
    app_db: FastAPI, db_engine: Engine, db_session: Session, make_user, advance_refresh_clock
) -> None:
    user_id = make_user("returns@example.test", "correct horse battery")
    service = RefreshTokenService()
    ended = _one_session_of_each_kind(service, db_session, user_id)
    advance_refresh_clock(settings.REFRESH_FAMILY_TTL_SECONDS // 2)
    running = _one_session_of_each_kind(service, db_session, user_id)
    advance_refresh_clock(settings.REFRESH_FAMILY_TTL_SECONDS // 2 + 1)
    assert _stored(db_engine) == {*ended, *running}

    client = _login(app_db, "returns@example.test", "correct horse battery")

    signed_in = refresh_row(db_session, client.cookies[_COOKIE]).token_hash
    assert _stored(db_engine) == {*running, signed_in}


def test_a_session_is_removed_from_the_moment_it_ends_and_not_before(
    db_engine: Engine, db_session: Session, advance_refresh_clock
) -> None:
    service = RefreshTokenService()
    ends_at = advance_refresh_clock(0) + timedelta(hours=1)
    (digest,) = _store_sessions_ending_at(db_engine, [ends_at])

    assert advance_refresh_clock(3599) < ends_at
    service.issue(db_session, uuid.uuid4())
    assert digest in _stored(db_engine)

    assert advance_refresh_clock(1) == ends_at
    service.issue(db_session, uuid.uuid4())
    assert digest not in _stored(db_engine)


@pytest.mark.parametrize("zone", ["Pacific/Auckland", "America/New_York"])
def test_a_session_ends_at_the_same_moment_whatever_the_clock_of_the_host_shows(
    db_engine: Engine, db_session: Session, monkeypatch: pytest.MonkeyPatch, zone: str
) -> None:
    now = datetime.now(UTC)
    _ended, runs = _store_sessions_ending_at(db_engine, [now - timedelta(hours=1), now + timedelta(hours=1)])
    try:
        with monkeypatch.context() as host:
            host.setenv("TZ", zone)
            time.tzset()
            removed = remove_expired(db_session, RefreshToken)
    finally:
        time.tzset()
    db_session.commit()

    assert (removed, _stored(db_engine)) == (1, {runs})


def test_one_sign_in_removes_at_most_a_thousand_rows_and_the_oldest_first(
    db_engine: Engine, db_session: Session, advance_refresh_clock
) -> None:
    service = RefreshTokenService()
    now = advance_refresh_clock(0)
    # Stored with the youngest first, so the order of the table is not the order wanted.
    digests = _store_sessions_ending_at(
        db_engine, (now - timedelta(minutes=age) for age in range(1, 1002))
    )

    service.issue(db_session, uuid.uuid4())
    left = _stored(db_engine) & set(digests)
    assert len(left) == 1
    assert left == {digests[0]}

    service.issue(db_session, uuid.uuid4())
    assert len(_stored(db_engine) & set(digests)) == 0


def test_a_used_token_of_a_running_session_is_still_noticed_after_other_sign_ins(
    db_engine: Engine, db_session: Session, make_user, advance_refresh_clock
) -> None:
    service = RefreshTokenService()
    used = service.issue(db_session, make_user("keeps@example.test", "correct horse battery"))
    rotation = service.rotate(db_session, used)
    assert rotation is not None
    now = advance_refresh_clock(settings.REFRESH_ROTATION_GRACE_SECONDS + 1)
    (ended,) = _store_sessions_ending_at(db_engine, [now])
    service.issue(db_session, uuid.uuid4())
    assert ended not in _stored(db_engine)

    assert service.rotate(db_session, used) is None

    successor = refresh_row(db_session, rotation.token)
    db_session.refresh(successor)
    assert successor.revoked_at is not None


def test_a_sign_in_that_is_refused_removes_nothing(
    db_engine: Engine, db_session: Session, make_user
) -> None:
    user_id = make_user("changed@example.test", "correct horse battery")
    before = _store_sessions_ending_at(db_engine, [datetime.now(UTC) - timedelta(days=1)])

    with pytest.raises(AuthenticationError):
        RefreshTokenService().issue(db_session, user_id, token_version=7)
    db_session.commit()

    assert _stored(db_engine) == set(before)


def test_a_sign_in_that_is_rolled_back_puts_the_rows_back(
    db_engine: Engine, db_session: Session
) -> None:
    before = _store_sessions_ending_at(db_engine, [datetime.now(UTC) - timedelta(days=1)])
    counted: list[int] = []

    with pytest.raises(RuntimeError, match="the rest of the sign-in failed"):
        with write_transaction(db_session):
            RefreshTokenService().issue(db_session, uuid.uuid4())
            counted.append(len(db_session.exec(select(RefreshToken.id)).all()))
            raise RuntimeError("the rest of the sign-in failed")

    assert counted == [1], "the new row, and no longer the ended one"
    assert _stored(db_engine) == set(before)


def test_a_refused_row_of_the_caller_is_not_taken_for_a_refused_removal(
    db_engine: Engine, db_session: Session, caplog
) -> None:
    """What waits in the session is written first. When the database refuses that, the caller
    hears it: only the removal itself may fail without a word to them."""
    ends_at = datetime.now(UTC) + timedelta(days=1)
    (digest,) = _store_sessions_ending_at(db_engine, [ends_at])
    db_session.add(RefreshToken(
        user_id=uuid.uuid4(), family_id=uuid.uuid4(), token_hash=digest,
        expires_at=ends_at, family_expires_at=ends_at,
    ))

    with pytest.raises(IntegrityError, match="token_hash"):
        remove_expired(db_session, RefreshToken)
    assert caplog.records == []


def test_only_rows_of_the_two_token_tables_can_be_removed(db_session: Session, make_user) -> None:
    """The removal writes no audit record, so it is no way to delete anything else."""
    make_user("stays@example.test", "correct horse battery")
    with pytest.raises(KeyError):
        remove_expired(db_session, User)
    assert len(db_session.exec(select(User.id)).all()) == 1


def test_purge_expired_removes_every_ended_row_at_once_and_returns_how_many(
    db_engine: Engine, db_session: Session, make_user
) -> None:
    service = RefreshTokenService()
    user_id = make_user("retained-family@example.test", "correct horse battery")
    live_raw = service.issue(db_session, user_id)
    now = datetime.now(UTC)
    _store_sessions_ending_at(db_engine, (now - timedelta(minutes=age) for age in range(1001)))

    assert service.purge_expired(db_session) == 1001

    # The rows are gone for every other session too, and the running session still rotates.
    assert _stored(db_engine) == {refresh_row(db_session, live_raw).token_hash}
    assert service.rotate(db_session, live_raw) is not None
    assert service.purge_expired(db_session) == 0


def test_purge_expired_sends_one_delete_and_reads_no_row(
    db_engine: Engine, db_session: Session
) -> None:
    now = datetime.now(UTC)
    _store_sessions_ending_at(db_engine, [now - timedelta(days=1), now - timedelta(days=2)])
    sent: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany) -> None:
        sent.append(statement.split()[0].upper())

    event.listen(db_engine, "before_cursor_execute", record)
    try:
        RefreshTokenService().purge_expired(db_session)
    finally:
        event.remove(db_engine, "before_cursor_execute", record)

    assert sent == ["DELETE"]
    assert _stored(db_engine) == set()


@contextmanager
def _statements(engine: Engine) -> Iterator[list[str]]:
    """What is sent to the database meanwhile."""
    sent: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany) -> None:
        sent.append(" ".join(statement.split()))

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield sent
    finally:
        event.remove(engine, "before_cursor_execute", record)


def test_a_sign_in_reads_none_of_the_rows_it_removes(db_engine: Engine, db_session: Session) -> None:
    """There can be a thousand of them, and nobody asks which they were."""
    now = datetime.now(UTC)
    _store_sessions_ending_at(db_engine, [now - timedelta(days=1), now - timedelta(days=2)])

    with _statements(db_engine) as sent:
        assert remove_expired(db_session, RefreshToken) == 2

    (asked,) = [statement for statement in sent if "identity_refresh_token" in statement]
    assert asked.startswith("DELETE ")
    assert " RETURNING " not in asked


def test_a_refused_renewal_asks_for_one_ended_token_and_not_for_all(
    db_engine: Engine, db_session: Session, make_user
) -> None:
    """A session of weeks has thousands, and a tab that was left open goes on asking."""
    service = RefreshTokenService()
    signed_out = service.issue(db_session, make_user("out@example.test", "correct horse battery"))
    service.revoke_presented(db_session, signed_out)

    with _statements(db_engine) as sent:
        assert service.rotate(db_session, signed_out) is None

    (asked,) = [statement for statement in sent if "revoked_at IS NOT NULL" in statement]
    assert " LIMIT " in asked


def test_the_moment_a_session_ends_is_indexed_in_the_migrated_database(db_engine: Engine) -> None:
    indexes = inspect(db_engine).get_indexes("identity_refresh_token")
    assert ["family_expires_at"] in [index["column_names"] for index in indexes]


def test_the_release_before_runs_on_the_database_with_that_index(db_engine: Engine) -> None:
    """The upgrade recorded the revision as one that only adds (ADR 0185)."""
    with db_engine.connect() as connection:
        kind = connection.execute(
            text("SELECT kind FROM terp_migration_window WHERE revision = '5e7a1c93d0b6'")
        ).scalar_one()
    assert kind == "expand"


def test_refresh_revoker_failure_rolls_back_the_user_epoch(db_session: Session, make_user) -> None:
    uid = make_user("atomic@example.com", "correct horse battery", Roles.EDITOR)

    def broken_revoker(session: Session, user_id: uuid.UUID) -> None:
        raise RuntimeError("refresh store unavailable")

    service = UsersService(refresh_revoker=broken_revoker)
    try:
        service.reset_password(db_session, uid, "new correct horse battery")
    except RuntimeError as exc:
        assert str(exc) == "refresh store unavailable"
    else:  # pragma: no cover - defensive guard; the assertion above is the expected path
        raise AssertionError("broken refresh revoker should abort the user update")

    db_session.rollback()
    user = db_session.get(User, uid)
    assert user is not None
    assert user.token_version == 0
