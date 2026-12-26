"""Self-service accounts (ADR 0196): open, prove, recover and close, with the failures designed out.

Each guarantee the ADR lists is held here against a real composition: the users and identity
services on SQLite, the inline job queue delivering mail to a capturing transport, and the
routes mounted from ``build_accounts_module``. The negative cases are the point: an address
that has an account is indistinguishable from one that has none, a token works once and
expires, a closed account keeps no session, and a half-configured module is refused.
"""

from __future__ import annotations

import re
import threading
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import Column, ForeignKey, Integer, MetaData, Table
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from terp.core import (
    AuditAction,
    InMemoryThrottleStore,
    InProcessJobQueue,
    JobCatalog,
    Principal,
    RateLimit,
    Role,
    Roles,
    StaleDataError,
    get_principal,
    mark_shared_throttle_store,
    settings,
)
from terp.core._internal.session_guard import WriteGuardedSession, record_write
from terp.core.app import register_error_handlers
from terp.core.audit import reset_audit_runtime, set_audit_sink
from terp.core.db import get_session
from terp.core.jobs import configure_jobs, reset_jobs_runtime

from terp.capabilities.auth import LoginThrottle, hash_password, verify_password
from terp.capabilities.identity import AccountToken, IdentityService, RefreshToken, RefreshTokenService, User
from terp.capabilities.mail import MAIL_SEND, CapturingMailTransport, MailMessage, MailSettings, configure_mail, reset_mail
from terp.capabilities.users import (
    USERS_OPERATIONS,
    AccountDeletion,
    AccountMessages,
    SelfService,
    UsersService,
    build_accounts_module,
)
from terp.capabilities.users import account_tokens, accounts, service

from .write_fixtures import seed_row, seed_rows

_PASSWORD = "a long and unremarkable passphrase"
_SIGN_UP = "/api/v1/accounts/sign-up"
_VERIFY = "/api/v1/accounts/verify"
_RESET = "/api/v1/accounts/password-reset"
_CONFIRM = "/api/v1/accounts/password-reset/confirm"
_CLOSE = "/api/v1/accounts/me/close"


@pytest.fixture
def engine() -> Iterator[Any]:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def mail(engine: Any) -> Iterator[CapturingMailTransport]:
    """The relay and the inline queue: a sent mail lands in the transport during the request."""
    captured = CapturingMailTransport()
    configure_jobs(
        JobCatalog([MAIL_SEND]), queue=InProcessJobQueue(session_factory=lambda: WriteGuardedSession(engine))
    )
    configure_mail(MailSettings(sender="Accounts <noreply@example.test>", host="smtp.example.test"), transport=captured)
    yield captured
    reset_mail()
    reset_jobs_runtime()


#: The mail a row this file writes by hand is queued with: a token row is recorded only with
#: the mail its write queues (ADR 0196).
_ROW_MAIL = MailMessage(to=["row@example.test"], subject="A row this test writes", text="Written by hand.")


def _declaration(**overrides: Any) -> SelfService:
    values: dict[str, Any] = {
        "reason": "members open their own accounts from the mobile app",
        "users": UsersService(refresh_revoker=RefreshTokenService().revoke_all_for_user),
        "throttle_store": InMemoryThrottleStore(),
        "link_base": "https://app.example.test",
    }
    values.update(overrides)
    return SelfService(**values)


def _client(engine: Any, *, principal: Principal | None = None, **overrides: Any) -> TestClient:
    module = build_accounts_module(_declaration(**overrides))
    app = FastAPI()
    register_error_handlers(app)
    assert module.router is not None
    app.include_router(module.router, prefix="/api/v1/accounts")

    def _session() -> Iterator[Session]:
        with WriteGuardedSession(engine) as session:
            yield session

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_principal] = lambda: principal
    return TestClient(app, raise_server_exceptions=False)


def _rows(engine: Any, model: type[Any]) -> list[Any]:
    with Session(engine) as session:
        return list(session.exec(select(model)).all())


def _user(engine: Any, email: str, *, password: str | None = _PASSWORD, role: Roles = Roles.VIEWER) -> uuid.UUID:
    with Session(engine) as session:
        user = User(email=email, hashed_password=hash_password(password) if password else None, role=int(role))
        seed_row(session, user)
        session.commit()
        return user.id


def _token_in(message: Any) -> str:
    match = re.search(r"#token=(\S+)", message.get_content())
    assert match is not None, message.get_content()
    return match.group(1)


def _token(mail: CapturingMailTransport) -> str:
    return _token_in(mail.sent[-1])


# --------------------------------------------------------------------------- #
# open and prove
# --------------------------------------------------------------------------- #


def test_a_sign_up_mails_a_token_and_creates_nothing_until_it_is_redeemed(engine: Any, mail: CapturingMailTransport) -> None:
    client = _client(engine)
    response = client.post(_SIGN_UP, json={"email": "new@example.test"})
    assert (response.status_code, response.json()) == (202, {"status": "accepted"})
    assert _rows(engine, User) == [], "an unproven address leaves no account"
    (sent,) = mail.sent
    assert sent["To"] == "new@example.test" and sent["Subject"] == "Confirm your address"
    assert "https://app.example.test/account/verify#token=" in sent.get_content(), "the token rides the fragment"
    assert "new@example.test" not in _token(mail), "the token is sealed, not readable"
    (row,) = _rows(engine, AccountToken)
    assert (row.purpose, row.used_at) == ("sign_up", None)
    assert "user_id" not in AccountToken.model_fields, "a row names no account, whatever the address"


def test_redeeming_the_token_opens_the_account_at_the_viewer_rank_and_only_once(engine: Any, mail: CapturingMailTransport) -> None:
    client = _client(engine)
    client.post(_SIGN_UP, json={"email": "new@example.test"})
    token = _token(mail)
    opened = client.post(_VERIFY, json={"token": token, "password": _PASSWORD})
    assert (opened.status_code, opened.json()) == (201, {"active": True})
    (user,) = _rows(engine, User)
    assert (user.email, user.role, user.is_active) == ("new@example.test", int(Roles.VIEWER), True)
    assert user.hashed_password is not None and verify_password(_PASSWORD, user.hashed_password)
    assert _rows(engine, AccountToken)[0].used_at is not None
    again = client.post(_VERIFY, json={"token": token, "password": _PASSWORD})
    assert (again.status_code, again.json()["code"]) == (400, "invalid_token")


def test_redeeming_the_token_gives_the_role_the_app_named(engine: Any, mail: CapturingMailTransport) -> None:
    client = _client(engine, role=Role("guest", rank=5))
    client.post(_SIGN_UP, json={"email": "guest@example.test"})
    assert client.post(_VERIFY, json={"token": _token(mail), "password": _PASSWORD}).status_code == 201
    assert [user.role for user in _rows(engine, User)] == [5]


def test_an_account_opens_at_the_rank_of_a_sign_up_and_not_at_the_one_of_any_new_account(
    engine: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The start of an app asks whether it declares this rank, so it is this one the account gets."""
    monkeypatch.setattr(service, "SIGN_UP_RANK", 15)
    with WriteGuardedSession(engine) as session:
        UsersService().create_verified(session, email="new@example.test", hashed_password="x", active=True)
    assert [user.role for user in _rows(engine, User)] == [15]


def test_whoever_asks_cannot_choose_the_password_the_account_opens_with(engine: Any, mail: CapturingMailTransport) -> None:
    client = _client(engine)
    requesters_own = "the requester's own long passphrase"
    # A sign-up has no password field; one sent anyway is not read.
    assert client.post(_SIGN_UP, json={"email": "victim@example.test", "password": requesters_own}).status_code == 202
    mailbox_choice = "the mailbox holder's own long passphrase"
    assert client.post(_VERIFY, json={"token": _token(mail), "password": mailbox_choice}).status_code == 201
    (user,) = _rows(engine, User)
    assert user.hashed_password is not None and verify_password(mailbox_choice, user.hashed_password)
    assert not verify_password(requesters_own, user.hashed_password), "the requester cannot sign in to it"


def test_an_app_that_approves_accounts_opens_them_inactive(engine: Any, mail: CapturingMailTransport) -> None:
    client = _client(engine, requires_approval=True)
    client.post(_SIGN_UP, json={"email": "held@example.test"})
    assert client.post(_VERIFY, json={"token": _token(mail), "password": _PASSWORD}).json() == {"active": False}
    assert _rows(engine, User)[0].is_active is False


def test_a_second_token_for_a_redeemed_address_is_refused(engine: Any, mail: CapturingMailTransport) -> None:
    client = _client(engine)
    for _ in range(2):
        client.post(_SIGN_UP, json={"email": "twice@example.test"})
    first, second = (_token_in(sent) for sent in mail.sent)
    assert client.post(_VERIFY, json={"token": first, "password": _PASSWORD}).status_code == 201
    assert client.post(_VERIFY, json={"token": second, "password": _PASSWORD}).status_code == 400


def test_two_spellings_of_one_mailbox_are_one_address(engine: Any, mail: CapturingMailTransport) -> None:
    _user(engine, "member@example.test")
    client = _client(engine)
    client.post(_SIGN_UP, json={"email": "Member@Example.test"})
    (notice,) = mail.sent
    assert notice["Subject"] == "You already have an account", "a case variant is the same address"
    sealed = account_tokens.seal_account_token("sign_up", {"e": "MEMBER@example.test"}, ttl=timedelta(hours=1))
    with WriteGuardedSession(engine) as session:
        account_tokens.AccountTokenService().record(
            session, sealed, purpose="sign_up", ttl=timedelta(hours=1), mail=_ROW_MAIL
        )
    assert client.post(_VERIFY, json={"token": sealed, "password": _PASSWORD}).status_code == 400
    assert [u.email for u in _rows(engine, User)] == ["member@example.test"], "no second account for one mailbox"
    client.post(_RESET, json={"email": "MEMBER@example.test"})
    assert mail.sent[-1]["Subject"] == "Reset your password", "and a reset reaches the account in any case"


def test_a_sign_up_for_an_address_with_an_account_answers_the_same_way(engine: Any, mail: CapturingMailTransport) -> None:
    _user(engine, "taken@example.test")
    client = _client(engine)
    taken = client.post(_SIGN_UP, json={"email": "taken@example.test"})
    free = client.post(_SIGN_UP, json={"email": "free@example.test"})
    assert (taken.status_code, taken.json()) == (free.status_code, free.json())
    notice = mail.sent[0]
    assert notice["Subject"] == "You already have an account" and "#token=" not in notice.get_content()
    assert [row.purpose for row in _rows(engine, AccountToken)] == ["sign_up", "sign_up"], "the same write either way"


def test_a_weak_password_at_redemption_opens_nothing_and_leaves_the_token_usable(engine: Any, mail: CapturingMailTransport) -> None:
    client = _client(engine)
    client.post(_SIGN_UP, json={"email": "weak@example.test"})
    token = _token(mail)
    response = client.post(_VERIFY, json={"token": token, "password": "short"})
    assert (response.status_code, response.json()["code"]) == (422, "weak_password")
    assert _rows(engine, User) == [] and _rows(engine, AccountToken)[0].used_at is None
    assert client.post(_VERIFY, json={"token": token, "password": _PASSWORD}).status_code == 201


def test_a_token_is_checked_before_the_password_so_a_guess_is_always_a_failed_redemption(
    engine: Any, mail: CapturingMailTransport
) -> None:
    response = _client(engine).post(_VERIFY, json={"token": "a-guess", "password": "short"})
    assert (response.status_code, response.json()["code"]) == (400, "invalid_token")


@pytest.mark.parametrize("address", ["nobody", "someone@intranet", "a" * 250 + "@example.test", "two@example.test, three@example.test"])
@pytest.mark.parametrize("path", [_SIGN_UP, _RESET])
def test_a_malformed_address_is_refused_at_the_boundary_without_repeating_it(
    engine: Any, mail: CapturingMailTransport, caplog: pytest.LogCaptureFixture, path: str, address: str
) -> None:
    with caplog.at_level("DEBUG"):
        response = _client(engine).post(path, json={"email": address})
    assert response.status_code == 422, "a 422 that names the field, never a 500"
    (problem,) = response.json()["detail"]
    assert problem["loc"][-1] == "email" and address not in problem["msg"]
    assert address not in caplog.text, "the refused address is personal data and is not logged"
    assert mail.sent == [] and _rows(engine, AccountToken) == []


def test_a_token_that_is_damaged_foreign_or_unknown_is_refused(engine: Any, mail: CapturingMailTransport) -> None:
    client = _client(engine)
    reset_token = account_tokens.seal_account_token("reset", {"u": str(uuid.uuid4()), "v": 0}, ttl=timedelta(hours=1))
    unrecorded = account_tokens.seal_account_token("sign_up", {"e": "x@example.test"}, ttl=timedelta(hours=1))
    for token in ("not-a-token", reset_token, unrecorded):
        response = client.post(_VERIFY, json={"token": token, "password": _PASSWORD})
        assert (response.status_code, response.json()["code"]) == (400, "invalid_token"), token


def test_an_expired_token_is_refused(engine: Any, mail: CapturingMailTransport, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(engine)
    client.post(_SIGN_UP, json={"email": "late@example.test"})
    token = _token(mail)
    later = datetime.now(UTC) + timedelta(hours=25)
    monkeypatch.setattr(account_tokens, "_utc_now", lambda: later)
    assert client.post(_VERIFY, json={"token": token, "password": _PASSWORD}).status_code == 400
    assert _rows(engine, User) == []


def test_a_seal_past_its_expiry_is_refused_even_when_its_row_is_live(engine: Any, mail: CapturingMailTransport) -> None:
    expired = account_tokens.seal_account_token("sign_up", {"e": "seal@example.test"}, ttl=timedelta(seconds=-1))
    with WriteGuardedSession(engine) as session:
        account_tokens.AccountTokenService().record(
            session, expired, purpose="sign_up", ttl=timedelta(hours=1), mail=_ROW_MAIL
        )
    assert _client(engine).post(_VERIFY, json={"token": expired, "password": _PASSWORD}).status_code == 400
    assert _rows(engine, User) == [], "the seal's own expiry refuses it, not only the row's"


def test_a_row_past_its_expiry_is_refused_even_when_the_seal_still_opens(engine: Any, mail: CapturingMailTransport) -> None:
    client = _client(engine)
    client.post(_SIGN_UP, json={"email": "stale@example.test"})
    with Session(engine) as session:
        (row,) = session.exec(select(AccountToken)).all()
        row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        record_write(session, row, "fields", "expires_at")
        session.commit()
    assert client.post(_VERIFY, json={"token": _token(mail), "password": _PASSWORD}).status_code == 400


# --------------------------------------------------------------------------- #
# recover
# --------------------------------------------------------------------------- #


def test_a_reset_request_answers_the_same_for_any_address_and_sends_each_one_message(
    engine: Any, mail: CapturingMailTransport
) -> None:
    _user(engine, "member@example.test")
    _user(engine, "sso@example.test", password=None)
    client = _client(engine)
    addresses = ("member@example.test", "nobody@example.test", "sso@example.test")
    answers = [client.post(_RESET, json={"email": email}) for email in addresses]
    assert {(r.status_code, str(r.json())) for r in answers} == {(202, "{'status': 'accepted'}")}
    assert [sent["To"] for sent in mail.sent] == list(addresses), "one message each, whatever the address"
    link, *notices = mail.sent
    assert "/account/reset#token=" in link.get_content()
    assert all(n["Subject"] == "No password to reset" and "#token=" not in n.get_content() for n in notices)
    rows = _rows(engine, AccountToken)
    assert [(row.purpose, row.used_at) for row in rows] == [("reset", None)] * 3, "the same row for every address"


@pytest.mark.parametrize("path", [_SIGN_UP, _RESET])
@pytest.mark.parametrize("email", ["member@example.test", "nobody@example.test"])
def test_a_request_removes_the_tokens_that_expired_whatever_the_address(
    engine: Any, mail: CapturingMailTransport, path: str, email: str
) -> None:
    """A request leaves a row, and takes away those no link can use any more (ADR 0267)."""
    _user(engine, "member@example.test")
    now = datetime.now(UTC)
    kept = {"open": now + timedelta(minutes=1), "spent, not expired": now + timedelta(minutes=1)}
    gone = {"expired": now - timedelta(seconds=1), "spent and expired": now - timedelta(days=1)}
    with Session(engine) as session:
        for name, expires_at in {**kept, **gone}.items():
            used_at = now - timedelta(days=2) if name.startswith("spent") else None
            seed_row(session, AccountToken(purpose="reset", token_hash=name, expires_at=expires_at, used_at=used_at))
        session.commit()
    recorded: list[tuple[AuditAction, str]] = []
    set_audit_sink(lambda _session, record, _policy: recorded.append((record.action, record.target_type)))
    try:
        assert _client(engine).post(path, json={"email": email}).status_code == 202
    finally:
        reset_audit_runtime()

    left = {row.token_hash for row in _rows(engine, AccountToken)}
    new = account_tokens.account_token_digests(_token(mail))[0] if "#token=" in mail.sent[-1].get_content() else None
    assert len(left) == 3 and set(kept) < left and (new is None or new in left)
    assert recorded == [(AuditAction.CREATED, "AccountToken")], "the request is recorded, the clean-up is not"


def test_one_request_removes_at_most_a_thousand_expired_tokens_and_the_oldest_first(
    engine: Any, mail: CapturingMailTransport
) -> None:
    now = datetime.now(UTC)
    with Session(engine) as session:
        seed_rows(session, (
            AccountToken(purpose="reset", token_hash=f"{age} minutes", expires_at=now - timedelta(minutes=age))
            for age in range(1, 1002)
        ))
        session.commit()
    client = _client(engine)

    assert client.post(_RESET, json={"email": "nobody@example.test"}).status_code == 202
    assert [row.token_hash for row in _rows(engine, AccountToken) if row.expires_at < now] == ["1 minutes"]

    assert client.post(_RESET, json={"email": "nobody@example.test"}).status_code == 202
    assert [row.token_hash for row in _rows(engine, AccountToken) if row.expires_at < now] == []


@pytest.mark.parametrize("path", [_VERIFY, _CONFIRM])
def test_a_link_that_expires_while_it_is_redeemed_still_works(
    engine: Any, mail: CapturingMailTransport, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    """Hashing the password takes a moment. In it the link expires, and somebody else's request
    for a mail removes its row (ADR 0267)."""
    client = _client(engine)
    if path == _CONFIRM:
        _user(engine, "late@example.test", password="an older passphrase of theirs")
    client.post(_SIGN_UP if path == _VERIFY else _RESET, json={"email": "late@example.test"})
    token = _token(mail)
    others: list[int] = []

    def somebody_else_asks_for_a_mail() -> None:
        with Session(engine) as session:
            for row in session.exec(select(AccountToken)).all():
                row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
                session.add(row)
                record_write(session, row, "fields", "expires_at")
            session.commit()
        others.append(client.post(_RESET, json={"email": "nobody@example.test"}).status_code)

    def slowly(password: str) -> str:
        other = threading.Thread(target=somebody_else_asks_for_a_mail)
        other.start()
        other.join(15)
        return hash_password(password)

    monkeypatch.setattr(accounts if path == _VERIFY else service, "hash_password", slowly)
    answer = client.post(path, json={"token": token, "password": _PASSWORD})

    assert others == [202]
    assert answer.status_code == (201 if path == _VERIFY else 204), answer.text
    (user,) = _rows(engine, User)
    assert verify_password(_PASSWORD, user.hashed_password)
    assert client.post(path, json={"token": token, "password": _PASSWORD}).status_code == 400


def test_a_request_succeeds_while_a_table_of_the_app_refers_to_an_expired_token(
    engine: Any, mail: CapturingMailTransport, caplog: pytest.LogCaptureFixture
) -> None:
    """The database refuses the clean-up. The token stays, the log says why, and the mail goes out
    all the same (ADR 0267)."""
    expired = AccountToken(
        purpose="reset", token_hash=uuid.uuid4().hex, expires_at=datetime.now(UTC) - timedelta(days=1)
    )
    with Session(engine, expire_on_commit=False) as session:
        seed_row(session, expired)
        session.commit()
    note = Table(
        "app_note",
        MetaData(),
        Column("id", Integer, primary_key=True),
        Column("token_id", ForeignKey(AccountToken.__table__.c.id, name="app_note_token")),
    )
    with engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")  # as the framework's own engine does
    with engine.begin() as connection:
        note.create(connection)
        connection.execute(note.insert().values(token_id=expired.id))
    client = _client(engine)

    with caplog.at_level("WARNING", logger="terp.capabilities.identity.refresh"):
        answers = [client.post(_RESET, json={"email": f"{name}@example.test"}) for name in ("a", "b", "c")]

    assert [answer.status_code for answer in answers] == [202, 202, 202]
    assert [sent["To"] for sent in mail.sent] == ["a@example.test", "b@example.test", "c@example.test"]
    stored = {row.token_hash for row in _rows(engine, AccountToken)}
    assert len(stored) == 4 and expired.token_hash in stored
    warnings = [record for record in caplog.records if record.name == "terp.capabilities.identity.refresh"]
    assert ["identity_account_token" in record.getMessage() for record in warnings] == [True] * 3
    for value in (expired.id, expired.id.hex, expired.token_hash):
        assert str(value) not in str([vars(record) for record in warnings])


def test_a_relay_that_is_down_fails_every_reset_request_alike(engine: Any, mail: CapturingMailTransport) -> None:
    """With the inline queue, a mail is sent inside the request; every case sends one, so an
    outage answers every address the same way, and no case is told apart by it."""
    from terp.capabilities.mail import MailDeliveryError

    def refusing(message: Any) -> None:
        raise MailDeliveryError()

    configure_mail(MailSettings(sender="Accounts <noreply@example.test>", host="smtp.example.test"), transport=refusing)
    _user(engine, "member@example.test")
    client = _client(engine)
    answers = [client.post(_RESET, json={"email": email}) for email in ("member@example.test", "nobody@example.test")]
    assert [r.status_code for r in answers] == [502, 502]
    assert answers[0].json()["code"] == answers[1].json()["code"] == "mail_delivery_failed"


def test_a_reset_token_sets_the_password_once_and_ends_every_session(engine: Any, mail: CapturingMailTransport) -> None:
    user_id = _user(engine, "member@example.test")
    with WriteGuardedSession(engine) as session:
        RefreshTokenService().issue(session, user_id)
    client = _client(engine)
    client.post(_RESET, json={"email": "member@example.test"})
    token = _token(mail)
    new = "another long and unremarkable passphrase"
    assert client.post(_CONFIRM, json={"token": token, "password": new}).status_code == 204
    (user,) = _rows(engine, User)
    assert user.hashed_password is not None and verify_password(new, user.hashed_password)
    assert user.token_version == 1
    assert all(row.revoked_at is not None for row in _rows(engine, RefreshToken)), "refresh families revoked"
    reset_row = next(row for row in _rows(engine, AccountToken) if row.purpose == "reset")
    assert reset_row.used_at is not None, "the reset row is spent, beside the epoch it moved"
    again = client.post(_CONFIRM, json={"token": token, "password": "yet another long passphrase here"})
    assert (again.status_code, again.json()["code"]) == (400, "invalid_token")


def test_a_reset_token_dies_with_any_revocation_after_it_was_mailed(engine: Any, mail: CapturingMailTransport) -> None:
    user_id = _user(engine, "member@example.test")
    client = _client(engine)
    client.post(_RESET, json={"email": "member@example.test"})
    with WriteGuardedSession(engine) as session:
        UsersService().revoke_sessions(session, user_id)
    assert client.post(_CONFIRM, json={"token": _token(mail), "password": "a new and long passphrase"}).status_code == 400


def test_a_reset_token_for_no_account_or_a_forged_subject_is_refused(engine: Any, mail: CapturingMailTransport) -> None:
    client = _client(engine)
    client.post(_RESET, json={"email": "nobody@example.test"})
    decoy = _token(mail) if "#token=" in mail.sent[-1].get_content() else None
    assert decoy is None, "an address with no account gets no token"
    forged = account_tokens.seal_account_token("reset", {"u": "not-a-uuid", "v": 0}, ttl=timedelta(hours=1))
    with WriteGuardedSession(engine) as session:
        account_tokens.AccountTokenService().record(
            session, forged, purpose="reset", ttl=timedelta(hours=1), mail=_ROW_MAIL
        )
    for token in (forged, "not-a-token"):
        assert client.post(_CONFIRM, json={"token": token, "password": "a new and long passphrase"}).status_code == 400


def test_a_weak_new_password_leaves_the_reset_token_usable(engine: Any, mail: CapturingMailTransport) -> None:
    _user(engine, "member@example.test")
    client = _client(engine)
    client.post(_RESET, json={"email": "member@example.test"})
    token = _token(mail)
    assert client.post(_CONFIRM, json={"token": token, "password": "short"}).status_code == 422
    assert client.post(_CONFIRM, json={"token": token, "password": "a new and long passphrase"}).status_code == 204


# --------------------------------------------------------------------------- #
# close
# --------------------------------------------------------------------------- #


def test_closing_an_account_takes_the_password_scrubs_it_and_ends_every_session(engine: Any, mail: CapturingMailTransport) -> None:
    user_id = _user(engine, "leaving@example.test")
    with WriteGuardedSession(engine) as session:
        RefreshTokenService().issue(session, user_id)
    client = _client(engine, principal=Principal(id=user_id, role=Roles.VIEWER))
    mistyped = client.post(_CLOSE, json={"password": "not the password"})
    # A 403 that names the fix, never a 401: a client takes a 401 for an expired session,
    # refreshes, replays and signs the person out for a mistyped password.
    assert (mistyped.status_code, mistyped.json()["code"]) == (403, "password_not_confirmed")
    assert client.post(_CLOSE, json={"password": _PASSWORD}).status_code == 204
    (user,) = _rows(engine, User)
    assert (user.is_active, user.hashed_password, user.token_version) == (False, None, 1)
    assert user.email == f"closed-{user_id.hex}@closed.invalid", "the person's address is gone"
    assert all(row.revoked_at is not None for row in _rows(engine, RefreshToken))


class _SecondFactor:
    """A second factor enrolled for the users it names, whose one good code is 246810."""

    def __init__(self, *enrolled: uuid.UUID) -> None:
        self.enrolled = set(enrolled)
        self.checked: list[str] = []

    def is_enrolled(self, session: Session, user_id: uuid.UUID) -> bool:
        return user_id in self.enrolled

    def verify(self, session: Session, user_id: uuid.UUID, code: str) -> bool:
        self.checked.append(code)
        return code == "246810"


def test_closing_an_account_with_a_second_factor_asks_for_a_code_from_it(engine: Any, mail: CapturingMailTransport) -> None:
    user_id = _user(engine, "leaving@example.test")
    factor = _SecondFactor(user_id)
    client = _client(engine, principal=Principal(id=user_id, role=Roles.VIEWER), second_factor=factor)
    # The password first, as without one: a wrong password never reaches the factor.
    mistyped = client.post(_CLOSE, json={"password": "not the password", "mfa_code": "246810"})
    assert mistyped.json()["code"] == "password_not_confirmed" and factor.checked == []
    # Each a 403 that names the fix, never a 401, which a client takes for an expired session.
    asked = client.post(_CLOSE, json={"password": _PASSWORD})
    assert (asked.status_code, asked.json()["code"]) == (403, "second_factor_required")
    wrong = client.post(_CLOSE, json={"password": _PASSWORD, "mfa_code": "000000"})
    assert (wrong.status_code, wrong.json()["code"]) == (403, "second_factor_not_confirmed")
    assert [user.is_active for user in _rows(engine, User)] == [True]
    assert client.post(_CLOSE, json={"password": _PASSWORD, "mfa_code": "246810"}).status_code == 204
    assert [user.is_active for user in _rows(engine, User)] == [False]
    assert factor.checked == ["000000", "246810"]


def test_an_account_without_an_enrolled_factor_closes_with_its_password(engine: Any, mail: CapturingMailTransport) -> None:
    user_id = _user(engine, "leaving@example.test")
    client = _client(engine, principal=Principal(id=user_id, role=Roles.VIEWER), second_factor=_SecondFactor())
    assert client.post(_CLOSE, json={"password": _PASSWORD}).status_code == 204


def test_an_app_that_removes_accounts_deletes_the_row(engine: Any, mail: CapturingMailTransport) -> None:
    user_id = _user(engine, "leaving@example.test")
    with WriteGuardedSession(engine) as session:
        RefreshTokenService().issue(session, user_id)
    client = _client(engine, principal=Principal(id=user_id, role=Roles.VIEWER), deletion=AccountDeletion.REMOVE)
    assert client.post(_CLOSE, json={"password": _PASSWORD}).status_code == 204
    assert _rows(engine, User) == []
    assert all(row.revoked_at is not None for row in _rows(engine, RefreshToken)), "no family is left live"


@pytest.mark.parametrize(("on_delete", "named"), [("RESTRICT", "RESTRICT"), (None, "NO ACTION"), ("NO ACTION", "NO ACTION")])
def test_removal_is_refused_at_build_while_a_mapped_reference_would_refuse_the_delete(
    mail: CapturingMailTransport, on_delete: str | None, named: str
) -> None:
    """The app decides what its reference does when an account goes when it builds the module,
    not when a person's close finds out."""
    import sqlalchemy as sa

    reference = sa.Table(
        "example_reference",
        SQLModel.metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Uuid, sa.ForeignKey("identity_user.id", ondelete=on_delete)),
    )
    try:
        with pytest.raises(ValueError, match=rf"example_reference\.user_id \({named}\)") as refused:
            build_accounts_module(_declaration(deletion=AccountDeletion.REMOVE))
        assert "OnDelete.CASCADE" in str(refused.value) and "AccountDeletion.SCRUB" in str(refused.value)
        # Control: a scrub deletes nothing, so the same reference is no obstacle to it.
        build_accounts_module(_declaration(deletion=AccountDeletion.SCRUB))
    finally:
        SQLModel.metadata.remove(reference)


@pytest.mark.parametrize("on_delete", ["CASCADE", "SET NULL", "set default"])
def test_removal_builds_beside_a_reference_that_lets_the_row_go(mail: CapturingMailTransport, on_delete: str) -> None:
    import sqlalchemy as sa

    reference = sa.Table(
        "example_reference",
        SQLModel.metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Uuid, sa.ForeignKey("identity_user.id", ondelete=on_delete), nullable=True),
        sa.Column("other_id", sa.Uuid, sa.ForeignKey("identity_account_token.id")),
    )
    try:
        assert build_accounts_module(_declaration(deletion=AccountDeletion.REMOVE)).name == "accounts"
    finally:
        SQLModel.metadata.remove(reference)


def test_a_removal_a_reference_refuses_closes_the_account_by_scrubbing_it(
    mail: CapturingMailTransport, caplog: pytest.LogCaptureFixture
) -> None:
    """One write either way: the refused delete changes nothing, and the scrub then closes it.

    The reference is one the app's metadata does not hold (a table another program owns), so
    building the module could not see it; the close is where it is met."""
    import sqlalchemy as sa

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    sa.event.listen(engine, "connect", lambda connection, _: connection.execute("PRAGMA foreign_keys=ON"))
    SQLModel.metadata.create_all(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE example_reference (id INTEGER PRIMARY KEY, user_id CHAR(32) "
            "REFERENCES identity_user (id) ON DELETE RESTRICT)"
        )
    user_id = _user(engine, "leaving@example.test")
    with engine.begin() as connection:
        connection.exec_driver_sql("INSERT INTO example_reference (id, user_id) VALUES (1, ?)", (user_id.hex,))
    client = _client(engine, principal=Principal(id=user_id, role=Roles.VIEWER), deletion=AccountDeletion.REMOVE)
    with caplog.at_level("WARNING", logger="terp.capabilities.users.service"):
        assert client.post(_CLOSE, json={"password": _PASSWORD}).status_code == 204
    (user,) = _rows(engine, User)
    assert (user.is_active, user.hashed_password, user.email) == (False, None, f"closed-{user_id.hex}@closed.invalid")
    assert "scrubbed instead" in caplog.text and "leaving@example.test" not in caplog.text
    engine.dispose()


def test_an_account_that_somebody_saved_since_it_was_checked_is_not_closed(engine: Any) -> None:
    """No reference refused here (ADR 0254), so the account is not scrubbed either: 409, nothing has changed, and the same call again closes it."""
    user_id, users = _user(engine, "leaving@example.test"), UsersService()
    with Session(engine) as session:
        assert users.get(session, user_id).is_active  # an app's own check, which does not hold the row
        with Session(engine) as other:
            users.revoke_sessions(other, user_id)
        with pytest.raises(StaleDataError):
            users.close_account(session, user_id, remove=True)
        (user,) = _rows(engine, User)
        assert (user.is_active, user.email) == (True, "leaving@example.test")
        users.close_account(session, user_id, remove=True)
    assert _rows(engine, User) == []


def test_an_account_that_keeps_its_row_is_closed_whoever_saved_it_last(engine: Any) -> None:
    user_id, users = _user(engine, "leaving@example.test"), UsersService()
    with Session(engine) as session:
        assert users.get(session, user_id).is_active
        with Session(engine) as other:
            users.revoke_sessions(other, user_id)
        users.close_account(session, user_id, remove=False)
    (user,) = _rows(engine, User)
    assert (user.is_active, user.hashed_password) == (False, None)


def test_closing_is_refused_without_a_session_a_password_or_an_active_account(engine: Any, mail: CapturingMailTransport) -> None:
    assert _client(engine).post(_CLOSE, json={"password": _PASSWORD}).status_code == 401
    sso = _user(engine, "sso@example.test", password=None)
    response = _client(engine, principal=Principal(id=sso, role=Roles.VIEWER)).post(_CLOSE, json={"password": "x"})
    assert (response.status_code, response.json()["code"]) == (409, "account_signs_in_elsewhere")
    ghost = _client(engine, principal=Principal(id=uuid.uuid4(), role=Roles.VIEWER))
    assert ghost.post(_CLOSE, json={"password": _PASSWORD}).status_code == 401


def test_account_closure_requires_a_human_caller(engine: Any, mail: CapturingMailTransport) -> None:
    service = Principal(id=uuid.uuid4(), role=Roles.ADMIN, kind="service")
    response = _client(engine, principal=service).post(_CLOSE, json={"password": _PASSWORD})
    assert (response.status_code, response.json()["code"]) == (403, "permission_denied")


def test_the_last_administrator_cannot_close_their_own_account(engine: Any, mail: CapturingMailTransport) -> None:
    admin = _user(engine, "admin@example.test", role=Roles.ADMIN)
    response = _client(engine, principal=Principal(id=admin, role=Roles.ADMIN)).post(_CLOSE, json={"password": _PASSWORD})
    assert (response.status_code, response.json()["code"]) == (409, "last_admin_protected")


# --------------------------------------------------------------------------- #
# back off, never lock out
# --------------------------------------------------------------------------- #


def test_repeated_requests_and_failed_redemptions_back_off(engine: Any, mail: CapturingMailTransport) -> None:
    client = _client(engine)
    statuses = [client.post(_RESET, json={"email": "flood@example.test"}).status_code for _ in range(8)]
    assert 429 in statuses and statuses[0] == 202, statuses
    guesses = [client.post(_VERIFY, json={"token": f"guess-{n}", "password": _PASSWORD}).status_code for n in range(8)]
    assert guesses[0] == 400 and 429 in guesses, guesses
    closing = _client(engine, principal=Principal(id=_user(engine, "c@example.test"), role=Roles.VIEWER))
    attempts = [closing.post(_CLOSE, json={"password": "wrong"}).status_code for _ in range(8)]
    assert attempts[0] == 403 and 429 in attempts, attempts
    # A wrong code from the second factor is counted as a wrong password is.
    enrolled = _user(engine, "f@example.test")
    guessing = _client(engine, principal=Principal(id=enrolled, role=Roles.VIEWER), second_factor=_SecondFactor(enrolled))
    codes = [guessing.post(_CLOSE, json={"password": _PASSWORD, "mfa_code": f"{n:06d}"}).status_code for n in range(8)]
    assert codes[0] == 403 and 429 in codes, codes


@pytest.mark.parametrize("path", [_SIGN_UP, _RESET])
def test_requests_about_an_address_never_hold_up_its_sign_in(engine: Any, mail: CapturingMailTransport, path: str) -> None:
    # A shared store is the common deployment. Requests about an address counted under the
    # address itself, the key sign-in's backstop reads, so enough callers asking once each
    # locked its owner out of signing in. They count in a namespace of their own now.
    store = InMemoryThrottleStore()
    client = _client(engine, throttle_store=store)
    for caller in range(50):
        asker = TestClient(client.app, client=(f"10.2.0.{caller}", 50000))
        assert asker.post(path, json={"email": "owner@example.test"}).status_code == 202
    LoginThrottle(store=store).check("owner@example.test", source="10.9.9.9")  # not backed off


def test_bad_tokens_from_many_callers_never_hold_up_an_honest_one(engine: Any, mail: CapturingMailTransport) -> None:
    """The redemption counter is each caller's own (ADR 0147): no state is shared to spend."""
    client = _client(engine)
    client.post(_SIGN_UP, json={"email": "honest@example.test"})
    token = _token(mail)
    for caller in range(60):
        guesser = TestClient(client.app, client=(f"10.1.{caller // 250}.{caller % 250}", 50000))
        assert guesser.post(_VERIFY, json={"token": f"guess-{caller}", "password": _PASSWORD}).status_code == 400
    honest = TestClient(client.app, client=("10.9.9.9", 50000))
    assert honest.post(_VERIFY, json={"token": token, "password": _PASSWORD}).status_code == 201


# --------------------------------------------------------------------------- #
# the declaration and the module
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"reason": "  "}, "requires a non-empty justification"),
        ({"link_base": "ftp://app.example.test"}, "absolute http"),
        ({"link_base": "https://app.example.test/?next=1"}, "absolute http"),
        ({"verify_path": "account/verify"}, "verify_path must start"),
        ({"reset_ttl": timedelta(days=2)}, "reset_ttl must be positive"),
        ({"sign_up_ttl": timedelta(0)}, "sign_up_ttl must be positive"),
    ],
)
def test_a_declaration_that_cannot_be_honoured_is_refused(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _declaration(**overrides)


def test_the_module_is_refused_without_a_relay(mail: CapturingMailTransport) -> None:
    reset_mail()
    with pytest.raises(ValueError, match="call configure_mail"):
        build_accounts_module(_declaration())
    configure_mail(MailSettings(sender="a@example.test", host="smtp.example.test"), transport=mail)
    module = build_accounts_module(_declaration())
    assert tuple(module.jobs) == (MAIL_SEND,), "a boot whose catalog lacks MAIL_SEND is refused"
    assert dict(module.rate_limit) == dict.fromkeys(
        ("/sign-up", "/verify", "/password-reset", "/password-reset/confirm", "/me/close"),
        RateLimit.credentials(),
    )


def test_a_store_each_worker_keeps_is_accepted_and_said_out_loud(
    mail: CapturingMailTransport, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # The platform's own stance (ADR 0036): a per-instance store is correct for one
    # instance, so refusing it would break something that is not wrong. Production too.
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    with caplog.at_level("WARNING", logger="terp.capabilities.users.accounts"):
        build_accounts_module(_declaration())
    assert "PER WORKER" in caplog.text
    caplog.clear()
    with caplog.at_level("WARNING", logger="terp.capabilities.users.accounts"):
        build_accounts_module(_declaration(throttle_store=mark_shared_throttle_store(InMemoryThrottleStore())))
    assert "PER WORKER" not in caplog.text, "a shared store is the answer, so nothing is said"


def test_plaintext_links_are_refused_in_production_and_said_out_loud_elsewhere(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("WARNING", logger="terp.capabilities.users.self_service"):
        plaintext = _declaration(link_base="http://app.example.test")
    assert "REFUSED" in caplog.text
    assert plaintext.production_problems() == [
        "SelfService.link_base must be https in production, got 'http://app.example.test' (a "
        "page loaded over plaintext can be rewritten to read the token from the link)"
    ], "the verdict is answerable off the production host"
    assert _declaration().production_problems() == []
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    with pytest.raises(ValueError, match="must be https in production"):
        _declaration(link_base="http://app.example.test")
    assert _declaration().link_base == "https://app.example.test"


def test_every_route_declares_a_published_operation_and_none_is_discovered(mail: CapturingMailTransport) -> None:
    from terp.capabilities.users import module as discovered
    from terp.core.routing import declared_operation

    module = build_accounts_module(_declaration())
    assert module.router is not None
    declared = {declared_operation(route.endpoint) for route in module.router.routes if isinstance(route, APIRoute)}
    assert None not in declared and len(declared) == 5
    assert declared <= set(USERS_OPERATIONS), "an app that splats USERS_OPERATIONS can boot STRICT"
    assert discovered.router is not None
    assert not [route for route in discovered.router.routes if "sign-up" in getattr(route, "path", "")], (
        "the auto-discovered users module never carries the self-service routes"
    )


def test_the_api_description_keeps_the_five_routes_together(engine: Any, mail: CapturingMailTransport) -> None:
    paths = _client(engine).app.openapi()["paths"]
    tags = [operation.get("tags") for path in paths.values() for operation in path.values()]
    assert tags == [["accounts"]] * 5


def test_an_app_writes_its_own_mail_copy(engine: Any, mail: CapturingMailTransport) -> None:
    messages = AccountMessages(sign_up_subject="Bevestig je adres", sign_up_text="Open {link}; geldig: {lifetime}.")
    client = _client(engine, messages=messages, sign_up_ttl=timedelta(minutes=30))
    client.post(_SIGN_UP, json={"email": "nl@example.test"})
    (sent,) = mail.sent
    assert sent["Subject"] == "Bevestig je adres" and "geldig: 30 minutes." in sent.get_content()


@pytest.mark.parametrize(
    ("ttl", "words"),
    [
        (timedelta(hours=24), "24 hours"),
        (timedelta(hours=1), "1 hour"),
        (timedelta(minutes=90), "90 minutes"),
        (timedelta(minutes=1), "1 minute"),
        (timedelta(seconds=59), "less than a minute"),
    ],
)
def test_a_mail_never_promises_more_time_than_the_link_has(ttl: timedelta, words: str) -> None:
    from terp.capabilities.users.accounts import _lifetime

    assert _lifetime(ttl) == words


# --------------------------------------------------------------------------- #
# the token itself
# --------------------------------------------------------------------------- #


def test_a_token_opens_only_for_its_own_purpose_and_only_while_it_lives() -> None:
    token = account_tokens.seal_account_token("sign_up", {"e": "a@example.test"}, ttl=timedelta(hours=1))
    opened = account_tokens.open_account_token("sign_up", token)
    assert opened is not None and opened["e"] == "a@example.test"
    assert account_tokens.open_account_token("reset", token) is None
    domain = account_tokens._DOMAIN
    for body in ("not json", "[1]", '{"p": "sign_up"}', '{"p": "sign_up", "x": "soon"}'):
        assert account_tokens.open_account_token("sign_up", domain.seal(body)) is None, body


def test_a_token_stored_before_a_key_rotation_is_still_found(monkeypatch: pytest.MonkeyPatch) -> None:
    before = account_tokens.account_token_digests("t")[0]
    monkeypatch.setattr(settings, "SECRET_KEY_FALLBACKS", [settings.SECRET_KEY])
    monkeypatch.setattr(settings, "SECRET_KEY", "a-different-and-sufficiently-long-secret-key-value")
    assert before in account_tokens.account_token_digests("t")[1:]


def test_an_account_opened_with_capitals_signs_in_in_any_spelling(engine: Any, mail: CapturingMailTransport) -> None:
    """ADR 0196 decision 2. The row is stored lower-cased, and the identity lookup tries the
    address as written and then lower-cased, so the spelling at sign-in does not matter. An
    account provisioned with capitals keeps signing in as it was written, and lower-cased too."""
    client = _client(engine)
    client.post(_SIGN_UP, json={"email": "Member@Example.test"})
    assert client.post(_VERIFY, json={"token": _token(mail), "password": _PASSWORD}).status_code == 201
    assert [u.email for u in _rows(engine, User)] == ["member@example.test"], "stored in the one spelling"
    _user(engine, "Admin@Example.test")
    identity = IdentityService()
    with Session(engine) as session:
        for spelling in ("member@example.test", "Member@Example.test", "MEMBER@EXAMPLE.TEST"):
            assert identity.authenticate(session, spelling, _PASSWORD) is not None, spelling
        assert identity.authenticate(session, "Admin@Example.test", _PASSWORD) is not None, "as provisioned"
        assert identity.authenticate(session, "nobody@example.test", _PASSWORD) is None

