"""Framework-owned end-to-end coverage of the bundled capability stack.

The bundled capabilities (auth login/logout, users admin, access grants, the audit
log) and the tenancy middleware are otherwise exercised only by ``apps/example``. This
suite assembles the *same* stack from framework packages alone over an in-memory
database, so ``terp.*`` reaches full coverage without the dogfood, keeping the example
purely additive (the STATUS self-coverage gap, ADR 0035). It mirrors the example wiring:
the revocable identity provider, the durable audit sink, the permission enforcer, and
``TenantMiddleware`` through the sanctioned ``create_app`` middleware seam (ADR 0021).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine
from starlette.middleware import Middleware

from terp.core import (
    VIEWER,
    AuthenticationError,
    ControlPlane,
    OperationCatalog,
    Permission,
    PermissionDeniedError,
    PermissionModel,
    Roles,
    create_app,
    get_session,
)
from terp.core._internal.session_guard import WriteGuardedSession, record_write

import terp.capabilities.access.models  # register Grant table
import terp.capabilities.audit.models  # register AuditEvent table
from terp.capabilities.audit.models import AuditEvent
import terp.capabilities.identity.models  # noqa: F401 - registers the User table
from terp.capabilities.access import (
    ACCESS_ASSIGN_MODULE_ROLE,
    ACCESS_CREATE_GRANT,
    ACCESS_DELETE_GRANT,
    ACCESS_GET_MODEL,
    ACCESS_GET_SUBJECT,
    ACCESS_LIST_GRANTS,
    ACCESS_REVOKE_MODULE_ROLE,
    AccessService,
    enforce_permission,
    require_permission,
)
from terp.capabilities.audit import AUDIT_OPERATIONS, persist_audit
from terp.capabilities.auth import (
    AUTH_LOGIN,
    AUTH_LOGOUT,
    build_login_module,
    create_access_token,
    tenant_from_bearer,
)
from terp.capabilities.identity import IdentityService
from terp.capabilities.tenancy import TenantMiddleware
from terp.capabilities.users import (
    USERS_DEACTIVATE,
    USERS_GET,
    USERS_LIST,
    USERS_PROVISION,
    USERS_REACTIVATE,
    USERS_RESET_PASSWORD,
    USERS_UPDATE,
    UserProvision,
    UsersService,
)
from terp.capabilities.users.router import module as users_module
from terp.capabilities.access.router import module as access_module
from terp.capabilities.audit.router import module as audit_module

from .write_fixtures import seed_row

# This suite's own operation catalog: exactly the operations the four mounted
# modules (login, users, access, audit) declare on their routes (ADR 0102). The
# no-drift half of that control is unconditional -- a mounted route that declares
# an operation absent from the catalog fails the boot regardless of coverage --
# so this fixture needs it even though the suite itself is not testing operations.
_OPERATIONS = OperationCatalog(
    operations=(
        AUTH_LOGIN,
        AUTH_LOGOUT,
        USERS_LIST,
        USERS_PROVISION,
        USERS_GET,
        USERS_UPDATE,
        USERS_DEACTIVATE,
        USERS_REACTIVATE,
        USERS_RESET_PASSWORD,
        ACCESS_LIST_GRANTS,
        ACCESS_CREATE_GRANT,
        ACCESS_DELETE_GRANT,
        ACCESS_GET_MODEL,
        ACCESS_GET_SUBJECT,
        ACCESS_ASSIGN_MODULE_ROLE,
        ACCESS_REVOKE_MODULE_ROLE,
        # The audit capability's whole set, splatted (ADR 0126): it gained a route in 0.32.0,
        # and naming its operations one at a time refused this boot until it was added here.
        *AUDIT_OPERATIONS,
    )
)

# The one permission this suite grants over HTTP. The grants endpoint refuses a
# permission the app does not declare, so the fixture declares it -- that is the
# contract rather than a workaround: a grant of a string nothing checks is a silent
# no-op. The floor is VIEWER, which makes it grant-only (ADR 0016).
_REPORTS_EXPORT = Permission("reports.export", min_role=VIEWER)

_PASSWORD = "correct horse battery"  # 12+ chars, 2 classes; satisfies the default policy


@pytest.fixture
def engine() -> Iterator[Engine]:
    db = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(db)
    try:
        yield db
    finally:
        SQLModel.metadata.drop_all(db)
        db.dispose()


@pytest.fixture
def app(engine: Engine) -> Iterator[FastAPI]:
    """The bundled stack: login + users + access + audit, tenant-aware, audited."""
    identity = IdentityService()
    users = UsersService()
    application = create_app(
        [
            build_login_module(
                identity.authenticate,
                tenant_resolver=lambda s, p: None,
                token_version_resolver=identity.token_version_for,
                revoke_sessions=users.revoke_sessions,
            ),
            users_module,
            access_module,
            audit_module,
        ],
        principal_provider=identity.principal_provider(),
        audit_sink=persist_audit,
        permission_enforcer=enforce_permission,
        middleware=[Middleware(TenantMiddleware, resolve_tenant=tenant_from_bearer)],
        control_plane=ControlPlane(
            operations=_OPERATIONS,
            permissions=PermissionModel(permissions=(_REPORTS_EXPORT,)),
        ),
    )

    def _session() -> Iterator[Session]:
        with WriteGuardedSession(engine) as session:
            yield session

    application.dependency_overrides[get_session] = _session
    try:
        yield application
    finally:
        application.dependency_overrides.clear()


def _provision(engine: Engine, email: str, role: Roles) -> uuid.UUID:
    with Session(engine) as session:
        user = UsersService().create(
            session, UserProvision(email=email, password=_PASSWORD, role=role)
        )
        return user.id


def _client(app: FastAPI, subject: uuid.UUID, role: Roles) -> TestClient:
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_access_token(subject=subject, role=role)}"
    return client


# --------------------------------------------------------------------------- #
# auth login / logout + identity authenticate / token epoch
# --------------------------------------------------------------------------- #
def test_login_logout_round_trip_and_revocation(app: FastAPI, engine: Engine) -> None:
    _provision(engine, "admin@x.test", Roles.ADMIN)
    anon = TestClient(app)
    ok = anon.post("/api/v1/auth/login", json={"email": "admin@x.test", "password": _PASSWORD})
    assert ok.status_code == 200, ok.text
    token = ok.json()["access_token"]
    bearer = {"Authorization": f"Bearer {token}"}
    assert TestClient(app).get("/api/v1/users/", headers=bearer).status_code == 200
    assert anon.post("/api/v1/auth/logout", headers=bearer).status_code == 204
    # The epoch bumped at logout: the old token is now rejected mid-session.
    assert TestClient(app).get("/api/v1/users/", headers=bearer).status_code == 401
    bad = anon.post("/api/v1/auth/login", json={"email": "admin@x.test", "password": "wrong-credential"})
    assert bad.status_code == 401
    assert anon.post("/api/v1/auth/logout").status_code == 204  # unauthenticated logout = no-op


# --------------------------------------------------------------------------- #
# users admin surface (router + service)
# --------------------------------------------------------------------------- #
def test_users_admin_lifecycle(app: FastAPI, engine: Engine) -> None:
    admin = _provision(engine, "admin@x.test", Roles.ADMIN)
    _provision(engine, "admin2@x.test", Roles.ADMIN)  # a 2nd admin so demote/deactivate is allowed
    c = _client(app, admin, Roles.ADMIN)

    created = c.post("/api/v1/users/", json={"email": "e@x.test", "password": _PASSWORD, "role": int(Roles.EDITOR)})
    assert created.status_code == 201
    uid = created.json()["id"]
    assert "hashed_password" not in created.json()
    assert c.get("/api/v1/users/").json()["total"] >= 3
    assert c.get(f"/api/v1/users/{uid}").json()["email"] == "e@x.test"

    version = c.get(f"/api/v1/users/{uid}").json()["version"]
    patched = c.patch(f"/api/v1/users/{uid}", json={"role": int(Roles.VIEWER), "version": version})
    assert patched.status_code == 200
    assert c.post(f"/api/v1/users/{uid}/deactivate").json()["is_active"] is False
    assert c.post(f"/api/v1/users/{uid}/reactivate").json()["is_active"] is True
    assert c.post(f"/api/v1/users/{uid}/reset-password", json={"password": _PASSWORD}).status_code == 200


def test_users_self_and_last_admin_guards(app: FastAPI, engine: Engine) -> None:
    admin = _provision(engine, "solo@x.test", Roles.ADMIN)
    c = _client(app, admin, Roles.ADMIN)
    # Self-deactivate is refused; sole admin cannot be removed either.
    assert c.post(f"/api/v1/users/{admin}/deactivate").status_code == 409
    other = _provision(engine, "ed@x.test", Roles.EDITOR)
    assert c.post(f"/api/v1/users/{other}/deactivate").json()["is_active"] is False


# --------------------------------------------------------------------------- #
# access grants router + audit log router
# --------------------------------------------------------------------------- #
def test_access_grants_and_audit_log(app: FastAPI, engine: Engine) -> None:
    admin = _provision(engine, "admin@x.test", Roles.ADMIN)
    c = _client(app, admin, Roles.ADMIN)
    subject = uuid.uuid4()
    created = c.post("/api/v1/access/grants", json={"subject_id": str(subject), "permission": "reports.export"})
    assert created.status_code == 201
    grant_id = created.json()["id"]
    assert c.get("/api/v1/access/grants", params={"subject_id": str(subject)}).json()["total"] == 1
    # A permission this app does not declare is refused, not stored: the endpoint makes
    # the same check `terp grant add` has made since ADR 0089, and answers with the
    # catalog so a permission editor can offer the real choices.
    refused = c.post(
        "/api/v1/access/grants",
        json={"subject_id": str(subject), "permission": "reports.exprot"},
    )
    assert refused.status_code == 400
    codes = {detail["code"] for detail in refused.json()["details"]}
    assert codes == {"undeclared_permission", "declared_permission"}
    assert any(
        detail["loc"] == "reports.export" for detail in refused.json()["details"]
    )
    assert c.get("/api/v1/access/grants", params={"subject_id": str(subject)}).json()["total"] == 1
    assert c.delete(f"/api/v1/access/grants/{grant_id}").status_code == 204
    assert c.get("/api/v1/audit/").json()["total"] >= 1  # grant + provision were audited


def test_audit_log_narrows_to_the_record_a_screen_is_about(app: FastAPI, engine: Engine) -> None:
    """A detail screen shows its record's own history (ADR 0169's timeline): the trail filtered
    by target type and id, newest first, and nothing about any other record."""
    admin = _provision(engine, "admin@x.test", Roles.ADMIN)
    c = _client(app, admin, Roles.ADMIN)
    first = c.post("/api/v1/users/", json={"email": "one@x.test", "password": _PASSWORD, "role": int(Roles.EDITOR)})
    other = c.post("/api/v1/users/", json={"email": "two@x.test", "password": _PASSWORD, "role": int(Roles.EDITOR)})
    uid = first.json()["id"]
    assert c.post(f"/api/v1/users/{uid}/deactivate").status_code == 200

    mine = c.get("/api/v1/audit/", params={"target_type": "User", "target_id": uid}).json()
    assert {event["target_id"] for event in mine["items"]} == {uid}
    assert [event["action"] for event in mine["items"]] == ["updated", "created"]
    assert mine["total"] == 2

    # Either filter narrows alone. The trail holds a group's event too, so a type filter that
    # was ignored would show it: a check that the users' events were all present could not tell.
    # This app mounts no groups router, so the group's event is written as the sink would.
    group_id = str(uuid.uuid4())
    with Session(engine) as session:
        seed_row(session, AuditEvent(action="created", target_type="Group", target_id=group_id))
        session.commit()
    users = c.get("/api/v1/audit/", params={"target_type": "User"}).json()
    assert {event["target_type"] for event in users["items"]} == {"User"}
    assert {event["target_id"] for event in users["items"]} >= {uid, other.json()["id"]}
    groups = c.get("/api/v1/audit/", params={"target_type": "Group"}).json()
    assert [event["target_id"] for event in groups["items"]] == [group_id]
    # The type and the id are both conditions: this user's id under the group type is nothing.
    assert c.get("/api/v1/audit/", params={"target_type": "Group", "target_id": uid}).json()["total"] == 0
    assert c.get("/api/v1/audit/", params={"target_id": str(uuid.uuid4())}).json()["total"] == 0
    # Bounded like every other filter, so a query string cannot ask the database anything long.
    assert c.get("/api/v1/audit/", params={"target_id": "x" * 129}).status_code == 422


def test_refusing_a_grant_fails_closed_when_the_app_exposes_no_control_plane() -> None:
    """The defensive half of the catalog check, on the ADR 0016 pattern.

    `create_app` always records the control plane on `app.state`, so no composed app can
    reach this branch — which is exactly why it needs a test rather than a comment. The
    equivalent guard branch for a missing `permission_enforcer` is tested the same way
    (`test_permission_write_denied_when_no_enforcer_installed`) and for the same reason:
    fail-closed code nothing exercises is fail-closed code nobody knows still works.

    Called directly rather than over HTTP because a bare app has no `AppError` handler
    either — the refusal would surface as a 500 and the test would be asserting the wrong
    thing.
    """
    from terp.core import ValidationFailedError
    from terp.capabilities.access.router import _refuse_undeclared

    planeless = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    with pytest.raises(ValidationFailedError) as caught:
        _refuse_undeclared(planeless, "anything.at.all")
    assert [detail.code for detail in caught.value.details] == ["no_control_plane"]


def test_unauthenticated_is_denied(app: FastAPI) -> None:
    assert TestClient(app).get("/api/v1/users/").status_code == 401


# --------------------------------------------------------------------------- #
# unit: access service + require_permission dependency
# --------------------------------------------------------------------------- #
def test_access_service_revoke_and_permissions(engine: Engine) -> None:
    with Session(engine) as session:
        service = AccessService()
        subject = uuid.uuid4()
        assert service.revoke(session, subject, "absent") is False  # nothing to remove
        service.grant(session, subject, "a.b")
        assert service.permissions_for(session, subject) == {"a.b"}
        from terp.core import EDITOR, Permission

        dep = require_permission(Permission("a.b", EDITOR))
        with pytest.raises(AuthenticationError):
            dep(session=session, principal=None)
        from terp.core import Principal

        with pytest.raises(PermissionDeniedError):
            dep(session=session, principal=Principal(id=uuid.uuid4(), role=Roles.EDITOR))
        dep(session=session, principal=Principal(id=subject, role=Roles.EDITOR))  # holds it -> no raise
        assert enforce_permission(session, subject, "a.b") is True


# --------------------------------------------------------------------------- #
# unit: identity service + base-service conflict mapping
# --------------------------------------------------------------------------- #
def test_identity_authenticate_paths(engine: Engine) -> None:
    identity = IdentityService()
    with Session(engine) as session:
        UsersService().create(
            session, UserProvision(email="i@x.test", password=_PASSWORD, role=Roles.EDITOR)
        )
        assert identity.authenticate(session, "i@x.test", _PASSWORD) is not None
        assert identity.authenticate(session, "i@x.test", "wrong-credential") is None
        assert identity.authenticate(session, "missing@x.test", _PASSWORD) is None
        assert identity.token_version_for(session, identity.authenticate(session, "i@x.test", _PASSWORD)) == 0


def test_authenticate_refusals_burn_a_dummy_verify(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every pre-verify refusal path equalizes timing (no user-enumeration side channel)."""
    import terp.capabilities.identity.service as identity_service_module

    burned: list[bool] = []
    monkeypatch.setattr(
        identity_service_module, "verify_password_dummy", lambda: burned.append(True)
    )
    identity = IdentityService()
    with Session(engine) as session:
        UsersService().create(
            session, UserProvision(email="t@x.test", password=_PASSWORD, role=Roles.EDITOR)
        )
        # Unknown email → dummy verify.
        assert identity.authenticate(session, "missing@x.test", _PASSWORD) is None
        assert len(burned) == 1
        # Inactive account → dummy verify.
        row = identity.get_by_email(session, "t@x.test")
        row.is_active = False
        record_write(session, row, "fields", "is_active")
        session.commit()
        assert identity.authenticate(session, "t@x.test", _PASSWORD) is None
        assert len(burned) == 2
        # SSO-only user (no local credential) → dummy verify.
        row.is_active = True
        row.hashed_password = None
        record_write(session, row, "fields", "is_active", "hashed_password")
        session.commit()
        assert identity.authenticate(session, "t@x.test", _PASSWORD) is None
        assert len(burned) == 3


def test_verify_password_dummy_builds_lazily_and_reuses_the_hash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One hash for all refusals: hashing on each would make a refusal cost more than a check.

    Counted on a stand-in: a test session keeps the hasher's answers (ADR 0261), so a hash that
    is built again is the same string.
    """
    from terp.capabilities.auth import hashing

    hasher = Mock()
    monkeypatch.setattr(hashing, "_password_hash", hasher)
    monkeypatch.setattr(hashing, "_dummy_hash", None)
    hashing.verify_password_dummy()  # first call builds the dummy hash
    assert hashing._dummy_hash is hasher.hash.return_value
    hashing.verify_password_dummy()  # second call reuses it
    assert (hasher.hash.call_count, hasher.verify.call_count) == (1, 2)


def test_duplicate_email_maps_to_conflict(engine: Engine) -> None:
    from terp.core import ConflictError

    with Session(engine) as session:
        UsersService().create(session, UserProvision(email="dup@x.test", password=_PASSWORD, role=Roles.EDITOR))
        with pytest.raises(ConflictError):
            UsersService().create(session, UserProvision(email="dup@x.test", password=_PASSWORD, role=Roles.EDITOR))


def test_one_mailbox_is_one_account_in_any_spelling(engine: Engine) -> None:
    # The unique index is on the exact spelling, and provisioning did not fold case, so an
    # administrator could open a second account for a mailbox self-service had (ADR 0196).
    from terp.capabilities.users import UserAdminUpdate
    from terp.capabilities.users.service import AddressTakenError

    service = UsersService()
    with Session(engine) as session:
        member = service.create(session, UserProvision(email="Member@Example.test", password=_PASSWORD, role=Roles.VIEWER))
        other = service.create(session, UserProvision(email="other@example.test", password=_PASSWORD, role=Roles.VIEWER))
        with pytest.raises(AddressTakenError):
            service.create(session, UserProvision(email="member@example.test", password=_PASSWORD, role=Roles.VIEWER))
        with pytest.raises(AddressTakenError):
            service.update(session, other.id, UserAdminUpdate(email="MEMBER@example.test", version=other.version))
        assert service.ensure_user(
            session, UserProvision(email="member@EXAMPLE.test", password=_PASSWORD, role=Roles.VIEWER)
        ).id == member.id
        # An account may respell its own address.
        respelled = service.update(session, member.id, UserAdminUpdate(email="member@example.test", version=member.version))
        assert respelled.email == "member@example.test"


def test_the_demo_login_is_provisioned_once_and_signs_in(engine: Engine) -> None:
    # The template's seed holds no credential: it asks for the framework's demo login.
    from terp.capabilities.auth import verify_password
    from terp.capabilities.auth._demo import DEMO_PASSWORD

    service = UsersService()
    with Session(engine) as session:
        admin = service.ensure_demo_user(session, email="admin@example.test", role=int(Roles.ADMIN))
        again = service.ensure_demo_user(session, email="admin@example.test", role=int(Roles.ADMIN))
        assert again.id == admin.id
        assert verify_password(DEMO_PASSWORD, admin.hashed_password)


def test_production_refuses_the_demo_password_wherever_it_is_set(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The value is the framework's own and published, so a deployment must never hold it.

    Refused where every password and secret is hashed, so neither the seed's helper nor a
    create, a reset or an app's own code that came by the value can set it in production.
    """
    from terp.core import WeakPasswordError
    from terp.core.config import settings

    from terp.capabilities.auth import hash_password
    from terp.capabilities.auth._demo import DEMO_PASSWORD

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    service = UsersService()
    with Session(engine) as session:
        with pytest.raises(WeakPasswordError) as refused:
            service.ensure_demo_user(session, email="admin@example.test", role=int(Roles.ADMIN))
        assert "terp user create" in refused.value.message
        assert [reason.code for reason in refused.value.details] == ["password_too_common"]
        with pytest.raises(WeakPasswordError):
            service.create(session, UserProvision(email="b@example.test", password=DEMO_PASSWORD, role=Roles.VIEWER))
    assert hash_password(_PASSWORD)  # any other password is hashed as before

    monkeypatch.setattr(settings, "ENVIRONMENT", "local")
    assert hash_password(DEMO_PASSWORD)  # development is where it belongs


def test_users_update_guards_and_session_writes(engine: Engine) -> None:
    from terp.core import StaleDataError

    from terp.capabilities.users import UserAdminUpdate
    from terp.capabilities.users.service import LastAdminError, SelfAdminActionError

    service = UsersService()
    with Session(engine) as session:
        admin = service.create(session, UserProvision(email="a@x.test", password=_PASSWORD, role=Roles.ADMIN))
        # A stale version is refused before any epoch bump.
        with pytest.raises(StaleDataError):
            service.update(session, admin.id, UserAdminUpdate(role=Roles.ADMIN, version=admin.version + 5))
        # Demoting the only admin (and self-demotion) is refused.
        with pytest.raises(SelfAdminActionError):
            service.update(session, admin.id, UserAdminUpdate(role=Roles.VIEWER, version=admin.version), actor_id=admin.id)
        with pytest.raises(LastAdminError):
            service.update(session, admin.id, UserAdminUpdate(role=Roles.VIEWER, version=admin.version))
        # revoke_sessions bumps the epoch (logout write-back).
        before = service.get(session, admin.id).token_version
        service.revoke_sessions(session, admin.id)
        assert service.get(session, admin.id).token_version == before + 1
        with pytest.raises(LastAdminError):  # deactivating the sole admin (no actor) is refused
            service.set_active(session, admin.id, active=False, actor_id=None)


def test_last_admin_count_locks_the_admin_rows_for_update() -> None:
    """The admin-count guard locks the active-admin rows (``FOR UPDATE``) inside the
    same transaction as the demotion / deactivation write, so two instances mutating
    admins concurrently serialise **at the database** — the multi-instance half of the
    last-admin invariant (review L3). The in-process ``RLock`` only covers a single
    process (SQLite dev/test, where ``FOR UPDATE`` is a no-op); this build-time pin
    keeps the row lock from being silently dropped.
    """
    from sqlalchemy.dialects import postgresql

    captured: list[object] = []

    class _Result:
        def all(self) -> list[object]:
            return [object()]

    class _SpySession:
        def exec(self, statement: object) -> _Result:
            captured.append(statement)
            return _Result()

    count = UsersService()._active_admin_count(_SpySession())  # type: ignore[arg-type]
    assert count == 1
    compiled = str(captured[0].compile(dialect=postgresql.dialect()))  # type: ignore[attr-defined]
    assert "FOR UPDATE" in compiled


def test_build_get_principal_validator_rejects() -> None:
    from starlette.requests import Request

    from terp.capabilities.auth import build_get_principal, create_access_token

    token = create_access_token(subject=uuid.uuid4(), role=Roles.EDITOR)
    request = Request({"type": "http", "headers": [(b"authorization", f"Bearer {token}".encode())]})
    provider = build_get_principal(token_validator=lambda s, c: False)
    assert provider(request, object()) is None  # validator fails -> unauthenticated
    garbage = Request({"type": "http", "headers": [(b"authorization", b"Bearer not.a.jwt")]})
    assert provider(garbage, object()) is None  # undecodable token -> unauthenticated


# --------------------------------------------------------------------------- #
# unit: tenancy context + the registered row-scope predicate
# --------------------------------------------------------------------------- #
def test_tenant_context_and_scope_predicate() -> None:
    from sqlmodel import Field, select

    from terp.capabilities.tenancy import (
        TenantScopedMixin,
        current_tenant_id,
        require_tenant,
        tenant_context,
    )
    from terp.capabilities.tenancy.context import TenantContextError
    from terp.capabilities.tenancy.models import _tenant_scope_predicate

    assert current_tenant_id() is None
    with pytest.raises(TenantContextError):
        require_tenant()  # no tenant bound -> fail closed

    class _Row(TenantScopedMixin, table=True):
        __tablename__ = "framework_stack_scoped_row"
        id: int = Field(default=None, primary_key=True)

    # Unbound: the predicate filters everything out (false()); bound: it scopes by tenant.
    assert "false" in str(_tenant_scope_predicate(_Row, select(_Row))).lower()
    with tenant_context(uuid.uuid4()):
        assert require_tenant() is not None
        assert "tenant_id" in str(_tenant_scope_predicate(_Row, select(_Row)))
