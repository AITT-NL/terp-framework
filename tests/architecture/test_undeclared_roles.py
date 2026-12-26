"""An account holds a role its app declares, and says so in words where it does not (ADR 0265).

An account's role is stored as a rank, and the app declares which ranks exist. The two part
when an app stops declaring a role that accounts still have, or when an account is given a rank
nobody declared. These tests hold both ends: the users API, the two commands and the
composition refuse a rank the app does not declare and name the ones it does, and every way to
sign in answers an account that has one with a sentence its owner can act on.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from terp.capabilities.auth import (
    AUTH_OPERATIONS,
    AuthenticatedPrincipal,
    build_login_module,
    create_access_token,
    hash_password,
)
from terp.capabilities.identity import (
    FederatedIdentity,
    IdentityService,
    RefreshTokenService,
    ServiceAccount,
    ServiceAccountService,
    User,
)
from terp.capabilities.mail import (
    MAIL_SEND,
    CapturingMailTransport,
    MailSettings,
    configure_mail,
    reset_mail,
)
from terp.capabilities.users import (
    USERS_OPERATIONS,
    SelfService,
    UsersService,
    build_accounts_module,
)
from terp.capabilities.users.router import module as users_module
from terp.core import (
    ADMIN,
    AuditAction,
    BootError,
    ControlPlane,
    InMemoryThrottleStore,
    InProcessJobQueue,
    JobCatalog,
    OperationCatalog,
    PermissionDeniedError,
    PermissionModel,
    Policy,
    Principal,
    Role,
    Roles,
    create_app,
)
from terp.core._internal.session_guard import WriteGuardedSession
from terp.core.app import build_guard, register_error_handlers
from terp.core.db import get_session

from .test_structured_logs import captured
from .write_fixtures import seed_row

_PASSWORD = "correct horse battery"
_EMAIL = "person@example.test"
#: A rank no model in this file declares.
_NOWHERE = 55
_SENTENCE = (
    "This account has a role that this app does not have. "
    "Ask an administrator to give it another role."
)
#: An app with roles of its own: none has the viewer's rank.
_OWN = PermissionModel(roles=(Role("member", rank=15), Role("lead", rank=25), Role("admin", rank=30)))


@pytest.fixture
def engine() -> Iterator[Engine]:
    db = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(db)
    yield db
    db.dispose()


@pytest.fixture
def mail() -> Iterator[None]:
    configure_mail(
        MailSettings(sender="Accounts <noreply@example.test>", host="smtp.example.test"),
        transport=CapturingMailTransport(),
    )
    yield
    reset_mail()


def _account(engine: Engine, rank: int, *, email: str = _EMAIL) -> uuid.UUID:
    with Session(engine) as session:
        user = User(email=email, hashed_password=hash_password(_PASSWORD), role=rank)
        seed_row(session, user)
        session.commit()
        return user.id


def _give(engine: Engine, account: uuid.UUID, rank: int) -> None:
    """Give *account* another rank, as a release that stops declaring a role leaves it."""
    with engine.begin() as connection:
        table = SQLModel.metadata.tables["identity_user"]
        connection.execute(table.update().where(table.c.id == account).values(role=rank))


def _served(engine: Engine, app: FastAPI) -> TestClient:
    def _session() -> Iterator[Session]:
        with WriteGuardedSession(engine) as session:
            yield session

    app.dependency_overrides[get_session] = _session
    return TestClient(app, raise_server_exceptions=False, base_url="https://testserver")


def _client(engine: Engine, model: PermissionModel | None = None) -> TestClient:
    """The bundled sign-in and the users API of an app that declares *model*."""
    model = model or PermissionModel.default()
    identity = IdentityService(model)
    machines = ServiceAccountService(model)
    refresh = RefreshTokenService()
    users = UsersService(refresh_revoker=refresh.revoke_all_for_user)
    app = create_app(
        [
            build_login_module(
                identity.authenticate,
                token_version_resolver=identity.token_version_for,
                revoke_sessions=users.revoke_sessions,
                refresh_issuer=refresh.issue,
                refresh_rotator=refresh.rotate,
                refresh_revoker=refresh.revoke_presented,
                principal_resolver=identity.principal_for_id,
                authenticate_client=machines.authenticate_client,
                service_token_version_resolver=machines.token_version_for,
            ),
            users_module,
        ],
        principal_provider=identity.principal_provider(),
        control_plane=ControlPlane(
            permissions=model,
            operations=OperationCatalog(operations=(*AUTH_OPERATIONS, *USERS_OPERATIONS)),
        ),
    )
    return _served(engine, app)


def _administrator(engine: Engine, client: TestClient) -> TestClient:
    account = _account(engine, int(Roles.ADMIN), email="administrator@example.test")
    client.headers["Authorization"] = f"Bearer {create_access_token(subject=account, role=Roles.ADMIN)}"
    return client


def _is_the_refusal(answer: Any) -> None:
    assert (answer.status_code, answer.json().get("code"), answer.json().get("detail")) == (
        403,
        "undeclared_role",
        _SENTENCE,
    )


# --------------------------------------------------------------------------- #
# Signing in with a role the app does not declare
# --------------------------------------------------------------------------- #
def test_a_sign_in_says_that_the_account_has_a_role_the_app_does_not_have(engine: Engine) -> None:
    _account(engine, _NOWHERE)
    client = _client(engine)

    _is_the_refusal(client.post("/api/v1/auth/login", json={"email": _EMAIL, "password": _PASSWORD}))


def test_a_wrong_password_learns_nothing_about_the_role(engine: Engine) -> None:
    _account(engine, _NOWHERE)
    client = _client(engine)

    answer = client.post("/api/v1/auth/login", json={"email": _EMAIL, "password": "another password"})

    assert (answer.status_code, answer.json()["code"]) == (401, "authentication_required")


def test_a_refresh_says_it_too_once_the_app_stopped_declaring_the_role(engine: Engine) -> None:
    account = _account(engine, int(Roles.EDITOR))
    client = _client(engine)
    signed_in = client.post("/api/v1/auth/login", json={"email": _EMAIL, "password": _PASSWORD})
    assert signed_in.status_code == 200, signed_in.text
    assert client.post("/api/v1/auth/refresh").status_code == 200, "control: the session refreshes"

    _give(engine, account, _NOWHERE)

    _is_the_refusal(client.post("/api/v1/auth/refresh"))


def test_a_service_account_is_answered_like_a_person(engine: Engine) -> None:
    client = _client(engine)
    with Session(engine) as session:
        account = ServiceAccount(
            name="nightly-sync",
            client_id="nightly-sync-client",
            hashed_secret=hash_password(_PASSWORD),
            role=_NOWHERE,
        )
        seed_row(session, account)
        session.commit()
        machine = account.id

    with captured() as lines:
        answer = client.post(
            "/api/v1/auth/token",
            json={"client_id": "nightly-sync-client", "client_secret": _PASSWORD},
        )

    _is_the_refusal(answer)
    contexts = [line["context"] for line in lines if line.get("event") == "error.app"]
    assert [context["account_id"] for context in contexts] == [str(machine)]


def _federated(identity: IdentityService, session: Session, user: User) -> object:
    return identity.principal_for_federated(session, "https://login.example.test", "subject-1")


def _provisioned(identity: IdentityService, session: Session, user: User) -> object:
    return identity.principal_for_user(session, user)


def _own_identity(identity: IdentityService, session: Session, user: User) -> object:
    caller = AuthenticatedPrincipal(id=user.id, role=Roles.VIEWER, token_version=0)
    return identity.current_user(session, caller)


@pytest.mark.parametrize("resolve", [_federated, _provisioned, _own_identity])
def test_every_other_way_to_a_caller_is_refused_with_the_same_words(
    engine: Engine, resolve: Callable[[IdentityService, Session, User], object]
) -> None:
    account = _account(engine, _NOWHERE)
    with Session(engine) as session:
        link = FederatedIdentity(user_id=account, issuer="https://login.example.test", subject="subject-1")
        seed_row(session, link)
        session.commit()
        user = session.get(User, account)
        assert user is not None

        with pytest.raises(Exception) as refused:
            resolve(IdentityService(), session, user)

    assert isinstance(refused.value, PermissionDeniedError)
    assert (refused.value.code, refused.value.message) == ("undeclared_role", _SENTENCE)
    assert refused.value.log_context["account_id"] == str(account), "the log says whose role it is"


def test_the_log_names_the_account_its_rank_and_the_declared_ranks(engine: Engine) -> None:
    account = _account(engine, _NOWHERE)
    client = _client(engine, _OWN)

    with captured() as lines:
        answer = client.post("/api/v1/auth/login", json={"email": _EMAIL, "password": _PASSWORD})

    contexts = [line.get("context") for line in lines if line.get("event") == "error.app"]
    assert contexts == [{"account_id": str(account), "role_rank": _NOWHERE, "declared_ranks": [15, 25, 30]}]
    # The ranks are for the log, not for the caller. The id is random, and its digits say nothing.
    shown = {key: value for key, value in answer.json().items() if key != "request_id"}
    assert shown == {"code": "undeclared_role", "detail": _SENTENCE}


def test_a_role_of_the_apps_own_signs_in(engine: Engine) -> None:
    _account(engine, 15)
    client = _client(engine, _OWN)

    answer = client.post("/api/v1/auth/login", json={"email": _EMAIL, "password": _PASSWORD})

    assert answer.status_code == 200, answer.text


# --------------------------------------------------------------------------- #
# The users API
# --------------------------------------------------------------------------- #
_LADDER = [
    {"code": "undeclared_role", "loc": "role", "msg": f"no role has rank {_NOWHERE}"},
    {"code": "declared_role", "loc": "10", "msg": "viewer"},
    {"code": "declared_role", "loc": "20", "msg": "editor"},
    {"code": "declared_role", "loc": "30", "msg": "admin"},
]


def test_creating_a_user_with_an_undeclared_role_is_refused_with_the_declared_ones(engine: Engine) -> None:
    client = _administrator(engine, _client(engine))

    refused = client.post(
        "/api/v1/users/", json={"email": _EMAIL, "password": _PASSWORD, "role": _NOWHERE}
    )

    body = refused.json()
    assert (refused.status_code, body.get("code"), body.get("details")) == (400, "validation_failed", _LADDER)
    assert client.get("/api/v1/users/", params={"email": _EMAIL}).json()["total"] == 0


def test_giving_a_user_an_undeclared_role_is_refused_and_a_declared_one_is_not(engine: Engine) -> None:
    client = _administrator(engine, _client(engine))
    account = f"/api/v1/users/{_account(engine, int(Roles.VIEWER))}"

    refused = client.patch(account, json={"role": _NOWHERE, "version": 1})

    body = refused.json()
    assert (refused.status_code, body.get("code"), body.get("details")) == (400, "validation_failed", _LADDER)
    assert client.get(account).json()["role"] == int(Roles.VIEWER)
    given = client.patch(account, json={"role": int(Roles.EDITOR), "version": 1})
    assert (given.status_code, given.json()["role"]) == (200, int(Roles.EDITOR))


def test_another_change_to_an_account_with_an_undeclared_role_is_accepted(engine: Engine) -> None:
    """The role is asked about when it is sent; an account can be repaired in any order."""
    client = _administrator(engine, _client(engine))
    account = f"/api/v1/users/{_account(engine, _NOWHERE)}"

    changed = client.patch(account, json={"email": "renamed@example.test", "version": 1})

    assert (changed.status_code, changed.json()["email"]) == (200, "renamed@example.test")


def test_the_users_api_asks_the_apps_own_roles(engine: Engine) -> None:
    client = _administrator(engine, _client(engine, _OWN))

    given = client.post("/api/v1/users/", json={"email": _EMAIL, "password": _PASSWORD, "role": 15})
    # The rank the request leaves out is the viewer's, which this app does not declare.
    refused = client.post("/api/v1/users/", json={"email": "other@example.test", "password": _PASSWORD})

    assert given.status_code == 201, given.text
    assert refused.status_code == 400, refused.text
    assert [detail["msg"] for detail in refused.json()["details"][1:]] == ["member", "lead", "admin"]


def test_an_app_put_together_by_hand_has_no_roles_to_ask(engine: Engine) -> None:
    app = FastAPI()
    register_error_handlers(app)
    assert users_module.router is not None
    guard = build_guard(
        Policy(read=ADMIN, write=ADMIN), principal_provider=lambda: Principal(id=uuid.uuid4(), role=ADMIN)
    )
    app.include_router(users_module.router, prefix="/api/v1/users", dependencies=[Depends(guard)])

    answer = _served(engine, app).post(
        "/api/v1/users/", json={"email": _EMAIL, "password": _PASSWORD, "role": _NOWHERE}
    )

    assert answer.status_code == 201, answer.text


# --------------------------------------------------------------------------- #
# An app whose visitors open their own accounts
# --------------------------------------------------------------------------- #
def _composed(
    engine: Engine,
    model: PermissionModel,
    *,
    requires_approval: bool,
    users: type[UsersService] = UsersService,
    role: Role | None = None,
) -> FastAPI:
    return create_app(
        [
            build_accounts_module(
                SelfService(
                    reason="members open their own accounts",
                    users=users(refresh_revoker=RefreshTokenService().revoke_all_for_user),
                    throttle_store=InMemoryThrottleStore(),
                    link_base="https://app.example.test",
                    requires_approval=requires_approval,
                    role=role,
                )
            )
        ],
        job_queue=InProcessJobQueue(session_factory=lambda: WriteGuardedSession(engine)),
        control_plane=ControlPlane(
            permissions=model,
            jobs=JobCatalog([MAIL_SEND]),
            operations=OperationCatalog(operations=USERS_OPERATIONS),
        ),
    )


class _Renamed(UsersService):
    """An app's own service that opens accounts as the framework does."""


class _Members(UsersService):
    """An app's own service that gives a visitor a role of the app."""

    def create_verified(self, session: Session, *, email: str, hashed_password: str, active: bool) -> User:
        user = super().create_verified(session, email=email, hashed_password=hashed_password, active=active)
        user.role = 15
        return self._save(session, user, AuditAction.UPDATED)


@pytest.mark.usefixtures("mail")
@pytest.mark.parametrize("users", [UsersService, _Renamed])
def test_an_app_that_opens_accounts_by_itself_declares_the_role_they_get(
    engine: Engine, users: type[UsersService]
) -> None:
    refusal = ""
    try:
        _composed(engine, _OWN, requires_approval=False, users=users)
    except BootError as exc:
        refusal = str(exc)

    assert "module 'accounts'" in refusal
    assert "rank 10" in refusal
    assert "'member' (15), 'lead' (25), 'admin' (30)" in refusal
    assert "SelfService(role=...)" in refusal
    assert "requires_approval=True" in refusal


@pytest.mark.usefixtures("mail")
@pytest.mark.parametrize("requires_approval", [True, False])
def test_an_app_names_the_role_of_who_opens_their_own_account(engine: Engine, requires_approval: bool) -> None:
    member = Role("member", rank=15)

    assert _composed(engine, _OWN, requires_approval=requires_approval, role=member)
    for other in (Role("stranger", rank=12), Role("guest", rank=15)):
        with pytest.raises(BootError, match=rf"opens accounts as '{other.name}' \({other.rank}\), and this app"):
            _composed(engine, _OWN, requires_approval=requires_approval, role=other)
    with pytest.raises(ValueError, match="keep one of the two"):
        _composed(engine, _OWN, requires_approval=requires_approval, role=member, users=_Members)


@pytest.mark.usefixtures("mail")
@pytest.mark.parametrize(
    ("model", "requires_approval"),
    [(_OWN, True), (PermissionModel.default(), False), (PermissionModel.default(), True)],
    ids=["an-administrator-gives-the-role", "the-role-is-declared", "both"],
)
def test_an_app_whose_new_accounts_get_a_role_starts(
    engine: Engine, model: PermissionModel, requires_approval: bool
) -> None:
    app = _composed(engine, model, requires_approval=requires_approval)

    assert "/api/v1/accounts/verify" in app.openapi()["paths"]


@pytest.mark.usefixtures("mail")
def test_an_app_that_gives_new_accounts_a_role_itself_is_not_asked_for_another(engine: Engine) -> None:
    """Its own service names the role, so the start does not judge it by the framework's."""
    refusal = None
    try:
        _composed(engine, _OWN, requires_approval=False, users=_Members)
    except BootError as exc:
        refusal = str(exc)
    assert refusal is None

    with WriteGuardedSession(engine) as session:
        _Members().create_verified(session, email=_EMAIL, hashed_password=hash_password(_PASSWORD), active=True)
        signed_in = IdentityService(_OWN).authenticate(session, _EMAIL, _PASSWORD)
    assert signed_in is not None and signed_in.role == Role("member", rank=15)
