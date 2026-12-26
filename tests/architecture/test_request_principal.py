"""A request works out its caller once, and everything in it reads that one answer (ADR 0276).

The guard asks the app's principal provider and records the caller it decided on.
``Depends(get_principal)`` reads that record, wherever in the route it stands. The override
map of a composed app stays empty, because FastAPI rebuilds the dependency list of every
request while there is an entry in it.
"""

from __future__ import annotations

import asyncio
import datetime
import secrets
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Annotated, Any

import anyio.to_thread
import fastapi.dependencies.utils as fastapi_dependencies
import httpx
import pytest
from fastapi import APIRouter, Depends, FastAPI, Header, WebSocket
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine
from starlette.middleware import Middleware
from starlette.types import ASGIApp, Receive, Scope, Send

from terp.capabilities.access import require_permission
from terp.capabilities.auth import (
    build_get_principal,
    create_access_token,
    decode_access_token,
    tenant_from_bearer,
)
from terp.capabilities.auth import get_principal as auth_get_principal
from terp.capabilities.tenancy import TenantMiddleware, current_tenant_id
from terp.core import (
    VIEWER,
    AuthenticationError,
    BootError,
    ControlPlane,
    ModuleSpec,
    Permission,
    PermissionModel,
    Policy,
    Principal,
    Roles,
    SessionDep,
    create_app,
    get_principal,
    get_session,
    idempotent_replay,
    route_policy,
)
from terp.core._internal.session_guard import WriteGuardedSession
from terp.core.config import settings
from terp.core.pagination import CursorPaginationDep, PaginationDep

_CALLER = Principal(id=uuid.UUID(int=5), role=Roles.ADMIN)
_OTHER = Principal(id=uuid.UUID(int=6), role=Roles.ADMIN)
_PUBLIC = Policy.public_write(reason="a fixture that asks who is calling without a token")

Caller = Annotated[Principal | None, Depends(get_principal)]


@pytest.fixture(autouse=True)
def _signing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "SECRET_KEY", secrets.token_urlsafe(32))


def _number(principal: Principal | None) -> int | None:
    return None if principal is None else principal.id.int


def _bearer(number: int, **claims: Any) -> dict[str, str]:
    token = create_access_token(subject=uuid.UUID(int=number), role=Roles.ADMIN, **claims)
    return {"Authorization": f"Bearer {token}"}


def _who(policy: Policy | None = None) -> ModuleSpec:
    """A module with one read that answers with the caller's number."""
    router = APIRouter()

    @router.get("/", response_model=dict)
    @route_policy(policy or Policy.default())
    def who(principal: Caller) -> dict:
        return {"caller": _number(principal)}

    return ModuleSpec(name="who", router=router, policy=policy or Policy.default())


class _Counted:
    """A principal provider that counts how often it is asked."""

    def __init__(self, principal: Principal | None = _CALLER) -> None:
        self.asked = 0
        self.principal = principal

    def __call__(self) -> Principal | None:
        self.asked += 1
        return self.principal


# --------------------------------------------------------------------------- #
# The override map stays empty
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("environment", ["local", "staging"])
def test_a_composed_app_has_no_dependency_override(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setattr(settings, "ENVIRONMENT", environment)
    app = create_app([_who()], discover_capabilities=False, principal_provider=_Counted())
    assert dict(app.dependency_overrides) == {}


def test_no_request_rebuilds_the_dependency_list(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(
        create_app([_who()], discover_capabilities=False, principal_provider=_Counted())
    )
    rebuilt: list[object] = []
    real = fastapi_dependencies.get_dependant

    def counted(**arguments: Any) -> Any:
        rebuilt.append(arguments["call"])
        return real(**arguments)

    monkeypatch.setattr(fastapi_dependencies, "get_dependant", counted)
    assert client.get("/api/v1/who/").json() == {"caller": 5}
    assert rebuilt == []


def test_clearing_the_overrides_leaves_sign_in_as_it_was() -> None:
    app = create_app([_who()], discover_capabilities=False, principal_provider=_Counted())
    app.dependency_overrides.clear()
    assert TestClient(app).get("/api/v1/who/").json() == {"caller": 5}


# --------------------------------------------------------------------------- #
# The provider runs once, and its answer reaches everything
# --------------------------------------------------------------------------- #
def test_the_provider_runs_once_for_a_route_that_asks_who_is_calling() -> None:
    provider = _Counted()
    client = TestClient(
        create_app([_who()], discover_capabilities=False, principal_provider=provider)
    )
    assert client.get("/api/v1/who/").json() == {"caller": 5}
    assert provider.asked == 1


def test_a_provider_that_takes_a_session_runs_once() -> None:
    asked: list[object] = []

    def provider(session: SessionDep) -> Principal:
        asked.append(session)
        return _CALLER

    client = TestClient(
        create_app([_who()], discover_capabilities=False, principal_provider=provider)
    )
    assert client.get("/api/v1/who/").json() == {"caller": 5}
    assert len(asked) == 1


def _noting(seen: list[tuple[str, int | None]], where: str) -> Callable[..., None]:
    def note(principal: Caller) -> None:
        seen.append((where, _number(principal)))

    return note


def test_the_caller_reaches_every_place_a_route_can_ask_from() -> None:
    seen: list[tuple[str, int | None]] = []

    def deep(principal: Caller) -> int | None:
        return _number(principal)

    inner = APIRouter(dependencies=[Depends(_noting(seen, "inner router"))])

    @inner.get("/x", response_model=dict, dependencies=[Depends(_noting(seen, "route"))])
    async def x(
        principal: Caller,
        again: Annotated[Principal | None, Depends(get_principal, use_cache=False)],
        below: int | None = Depends(deep),
    ) -> dict:
        return {"caller": _number(principal), "again": _number(again), "below": below}

    outer = APIRouter(dependencies=[Depends(_noting(seen, "outer router"))])
    outer.include_router(inner, prefix="/i", dependencies=[Depends(_noting(seen, "include"))])
    app = create_app(
        [ModuleSpec(name="m", router=outer, policy=Policy.default())],
        discover_capabilities=False,
        principal_provider=lambda: _CALLER,
    )
    answer = TestClient(app).get("/api/v1/m/i/x")
    assert answer.json() == {"caller": 5, "again": 5, "below": 5}
    assert sorted(seen) == [
        ("include", 5), ("inner router", 5), ("outer router", 5), ("route", 5),
    ]


def test_a_named_permission_is_judged_for_the_caller(monkeypatch: pytest.MonkeyPatch) -> None:
    from terp.capabilities.access import AccessService

    asked: list[int] = []

    def has_permission(_self: object, _session: object, subject: uuid.UUID, _name: str) -> bool:
        asked.append(subject.int)
        return True

    monkeypatch.setattr(AccessService, "has_permission", has_permission)
    permission = Permission("a.read", VIEWER)
    router = APIRouter()

    @router.get("/", response_model=dict, dependencies=[Depends(require_permission(permission))])
    def read() -> dict:
        return {"ok": True}

    app = create_app(
        [
            ModuleSpec(
                name="a", router=router, policy=Policy.default(), permissions=(permission,)
            )
        ],
        discover_capabilities=False,
        principal_provider=lambda: _CALLER,
        control_plane=ControlPlane(permissions=PermissionModel(permissions=(permission,))),
    )
    assert TestClient(app).get("/api/v1/a/").json() == {"ok": True}
    assert asked == [5]


def test_a_websocket_gets_the_caller() -> None:
    provider = _Counted()
    router = APIRouter()

    @router.websocket("/ws")
    async def socket(websocket: WebSocket, principal: Caller) -> None:
        await websocket.accept()
        await websocket.send_json({"caller": _number(principal)})
        await websocket.close()

    app = create_app(
        [ModuleSpec(name="rt", router=router, policy=Policy.default())],
        discover_capabilities=False,
        principal_provider=provider,
    )
    with TestClient(app).websocket_connect("/api/v1/rt/ws") as connection:
        assert connection.receive_json() == {"caller": 5}
    assert provider.asked == 1


def test_a_replayed_answer_is_authorized_for_the_caller_of_the_replay() -> None:
    authorized: list[int | None] = []
    executed: list[int | None] = []

    def authorizer(principal: Caller) -> None:
        authorized.append(_number(principal))

    router = APIRouter()

    @router.post("/", response_model=dict)
    @idempotent_replay(authorize=authorizer)
    def create(principal: Caller) -> dict:
        executed.append(_number(principal))
        return {"caller": _number(principal)}

    app = create_app(
        [ModuleSpec(name="orders", router=router, policy=Policy.default())],
        discover_capabilities=False,
        principal_provider=auth_get_principal,
    )
    client = TestClient(app)
    first, second = _bearer(5), _bearer(6)
    for headers, replayed in ((first, None), (first, "true"), (second, None)):
        answer = client.post("/api/v1/orders/", headers={**headers, "Idempotency-Key": "k"})
        assert answer.status_code == 200, answer.text
        assert answer.headers.get("idempotency-replayed") == replayed
        assert answer.json() == {"caller": 5 if headers is first else 6}
    assert authorized == [5, 5, 6]
    assert executed == [5, 6]


def test_two_requests_at_the_same_moment_keep_their_own_caller() -> None:
    """Both guards have run before either route asks who is calling."""
    meet = threading.Barrier(2, timeout=5)
    router = APIRouter()

    def after_guard() -> None:
        meet.wait()

    @router.get("/", response_model=dict, dependencies=[Depends(after_guard)])
    def who(principal: Caller) -> dict:
        return {"caller": _number(principal)}

    app = create_app(
        [ModuleSpec(name="who", router=router, policy=Policy.default())],
        discover_capabilities=False,
        principal_provider=auth_get_principal,
    )

    async def both() -> list[dict]:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            answers = await asyncio.wait_for(
                asyncio.gather(
                    client.get("/api/v1/who/", headers=_bearer(5)),
                    client.get("/api/v1/who/", headers=_bearer(6)),
                ),
                timeout=10,
            )
            return [answer.json() for answer in answers]

    assert asyncio.run(both()) == [{"caller": 5}, {"caller": 6}]


# --------------------------------------------------------------------------- #
# Where nobody is signed in, nobody is
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("headers", "caller"),
    [
        (lambda: {}, None),
        (lambda: _bearer(5), 5),
        (lambda: _bearer(5, expires_in=datetime.timedelta(seconds=-1)), None),
        (lambda: {"Authorization": _bearer(5)["Authorization"][:-6] + "damage"}, None),
        (lambda: {"Authorization": "Basic abc"}, None),
    ],
    ids=["no token", "valid", "expired", "damaged", "another scheme"],
)
def test_a_public_route_knows_its_caller_only_from_a_valid_token(
    headers: Callable[[], dict[str, str]], caller: int | None
) -> None:
    client = TestClient(
        create_app([_who(_PUBLIC)], discover_capabilities=False,
                   principal_provider=auth_get_principal)
    )
    assert client.get("/api/v1/who/", headers=headers()).json() == {"caller": caller}


def test_a_guarded_route_without_a_token_ends_at_the_guard() -> None:
    seen: list[tuple[str, int | None]] = []
    router = APIRouter()

    @router.get("/", response_model=dict, dependencies=[Depends(_noting(seen, "route"))])
    def read() -> dict:
        seen.append(("body", None))
        return {}

    app = create_app(
        [ModuleSpec(name="a", router=router, policy=Policy.default())],
        discover_capabilities=False,
        principal_provider=auth_get_principal,
    )
    assert TestClient(app).get("/api/v1/a/").status_code == 401
    assert seen == []


def test_a_provider_that_raises_ends_the_request_before_the_route() -> None:
    seen: list[tuple[str, int | None]] = []
    router = APIRouter()

    @router.get("/", response_model=dict, dependencies=[Depends(_noting(seen, "route"))])
    @route_policy(_PUBLIC)
    def read() -> dict:
        seen.append(("body", None))
        return {}

    def provider() -> Principal:
        raise RuntimeError("the store does not answer")

    app = create_app(
        [ModuleSpec(name="a", router=router, policy=_PUBLIC)],
        discover_capabilities=False,
        principal_provider=provider,
    )
    client = TestClient(app, raise_server_exceptions=False)
    assert client.get("/api/v1/a/").status_code == 500
    assert seen == []


def _signed_in(principal: Caller) -> Principal:
    if principal is None:
        raise AuthenticationError()
    return principal


def test_a_provider_whose_own_parameter_is_missing_never_reaches_the_route() -> None:
    reached: list[int] = []
    router = APIRouter()

    @router.get("/", response_model=dict)
    def read(principal: Caller) -> dict:
        reached.append(1)
        return {"caller": _number(principal)}

    @router.get("/signed-in", response_model=dict)
    def signed_in(principal: Principal = Depends(_signed_in)) -> dict:
        reached.append(1)
        return {"caller": _number(principal)}

    def provider(x_user: Annotated[int, Header()]) -> Principal:
        return Principal(id=uuid.UUID(int=x_user), role=Roles.ADMIN)

    client = TestClient(
        create_app(
            [ModuleSpec(name="a", router=router, policy=Policy.default())],
            discover_capabilities=False,
            principal_provider=provider,
        )
    )
    assert client.get("/api/v1/a/").status_code == 422
    # A dependency that asks for the caller runs with none, and refuses in its own way.
    assert client.get("/api/v1/a/signed-in").status_code == 401
    assert reached == []
    assert client.get("/api/v1/a/", headers={"X-User": "9"}).json() == {"caller": 9}


def test_without_a_guard_nobody_is_signed_in() -> None:
    """A bare app around two composed ones: each knows its own caller, the outer one none."""
    outer = FastAPI()

    @outer.get("/who", response_model=dict)
    def who(principal: Caller) -> dict:
        return {"caller": _number(principal)}

    signed_in = create_app(
        [_who(_PUBLIC)], discover_capabilities=False, principal_provider=lambda: _CALLER
    )
    outer.mount("/one", signed_in)
    outer.mount("/two", create_app([_who(_PUBLIC)], discover_capabilities=False))
    client = TestClient(outer)
    assert client.get("/who").json() == {"caller": None}
    assert client.get("/one/api/v1/who/").json() == {"caller": 5}
    assert client.get("/two/api/v1/who/").json() == {"caller": None}
    assert client.get("/who", headers=_bearer(5)).json() == {"caller": None}

    # A test that mounts a module without create_app still puts its caller in this way.
    outer.dependency_overrides[get_principal] = lambda: _OTHER
    assert client.get("/who").json() == {"caller": 6}


# --------------------------------------------------------------------------- #
# The seam an app's tests use
# --------------------------------------------------------------------------- #
def test_an_override_of_the_seam_changes_the_route_and_not_the_guard() -> None:
    app = create_app(
        [_who()], discover_capabilities=False, principal_provider=auth_get_principal
    )
    app.dependency_overrides[get_principal] = lambda: _OTHER
    client = TestClient(app)
    assert client.get("/api/v1/who/").status_code == 401
    assert client.get("/api/v1/who/", headers=_bearer(5)).json() == {"caller": 6}


def test_an_override_of_the_seam_signs_in_where_the_app_has_no_provider() -> None:
    app = create_app([_who()], discover_capabilities=False)
    client = TestClient(app)
    assert client.get("/api/v1/who/").status_code == 401
    app.dependency_overrides[get_principal] = lambda: _OTHER
    assert client.get("/api/v1/who/").json() == {"caller": 6}


def test_an_override_of_the_apps_provider_changes_the_guard_and_the_route() -> None:
    app = create_app(
        [_who()], discover_capabilities=False, principal_provider=auth_get_principal
    )
    app.dependency_overrides[auth_get_principal] = lambda: _OTHER
    client = TestClient(app)
    assert client.get("/api/v1/who/").json() == {"caller": 6}
    app.dependency_overrides[auth_get_principal] = lambda: None
    assert client.get("/api/v1/who/", headers=_bearer(5)).status_code == 401


def test_an_override_of_the_session_reaches_the_provider_and_the_route() -> None:
    engine = create_engine("sqlite://")
    used: list[Session] = []

    def sessions() -> Iterator[Session]:
        with Session(engine) as session:
            used.append(session)
            yield session

    seen: list[object] = []

    def provider(session: SessionDep) -> Principal:
        seen.append(session)
        return _CALLER

    router = APIRouter()

    @router.get("/", response_model=dict)
    def read(session: SessionDep, principal: Caller) -> dict:
        seen.append(session)
        return {"caller": _number(principal)}

    app = create_app(
        [ModuleSpec(name="a", router=router, policy=Policy.default())],
        discover_capabilities=False,
        principal_provider=provider,
    )
    app.dependency_overrides[get_session] = sessions
    try:
        assert TestClient(app).get("/api/v1/a/").json() == {"caller": 5}
        assert len(used) == 1
        assert all(session is used[0] for session in seen)
    finally:
        engine.dispose()


def test_a_replaced_session_is_asked_for_before_there_is_a_caller() -> None:
    """The guard needs the session to decide, so a session cannot ask what it decided."""
    asked: list[int | None] = []

    def by_the_seam(principal: Caller) -> object:
        asked.append(_number(principal))
        return object()

    def by_the_provider(
        principal: Annotated[Principal | None, Depends(auth_get_principal)],
    ) -> object:
        asked.append(_number(principal))
        return object()

    app = create_app(
        [_who()], discover_capabilities=False, principal_provider=auth_get_principal
    )
    client = TestClient(app)
    app.dependency_overrides[get_session] = by_the_seam
    assert client.get("/api/v1/who/", headers=_bearer(5)).json() == {"caller": None}
    app.dependency_overrides[get_session] = by_the_provider
    assert client.get("/api/v1/who/", headers=_bearer(5)).json() == {"caller": 5}
    assert asked == [None, 5]


def test_a_deployed_app_refuses_an_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    app = create_app([_who()], discover_capabilities=False, principal_provider=_Counted())
    for seam in (get_principal, get_session):
        with pytest.raises(BootError, match="after create_app"):
            app.dependency_overrides[seam] = lambda: _OTHER
    assert TestClient(app).get("/api/v1/who/").json() == {"caller": 5}


# --------------------------------------------------------------------------- #
# The token is checked once, and only for this request and this token
# --------------------------------------------------------------------------- #
@pytest.fixture
def decoded(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every token the auth capability's dependencies had checked."""
    checked: list[str] = []

    def counted(token: str) -> Any:
        checked.append(token)
        return decode_access_token(token)

    monkeypatch.setattr("terp.capabilities.auth.deps.decode_access_token", counted)
    return checked


class _Between:
    """A layer of the app's own between the tenant middleware and the guard."""

    def __init__(self, app: ASGIApp, *, change: Callable[[Scope], Scope]) -> None:
        self.app = app
        self.change = change

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self.app(self.change(scope), receive, send)


def _tenant_app(
    provider: Callable[..., Principal | None],
    *layers: Callable[[Scope], Scope],
    before: tuple[Callable[[Scope], Scope], ...] = (),
) -> FastAPI:
    router = APIRouter()

    @router.get("/", response_model=dict)
    @route_policy(_PUBLIC)
    async def who(principal: Caller) -> dict:
        tenant = current_tenant_id()
        return {"caller": _number(principal), "tenant": None if tenant is None else tenant.int}

    return create_app(
        [ModuleSpec(name="who", router=router, policy=_PUBLIC)],
        discover_capabilities=False,
        principal_provider=provider,
        middleware=[
            *(Middleware(_Between, change=change) for change in before),
            Middleware(TenantMiddleware, resolve_tenant=tenant_from_bearer),
            *(Middleware(_Between, change=change) for change in layers),
        ],
    )


_PROVIDERS = pytest.mark.parametrize(
    "provider",
    [auth_get_principal, build_get_principal(token_validator=lambda _session, _claims: True)],
    ids=["stateless", "revocable"],
)


@_PROVIDERS
def test_the_tenant_layer_and_the_provider_check_a_token_once(
    decoded: list[str], provider: Callable[..., Principal | None]
) -> None:
    client = TestClient(_tenant_app(provider))
    headers = _bearer(5, tenant=uuid.UUID(int=9))
    assert client.get("/api/v1/who/", headers=headers).json() == {"caller": 5, "tenant": 9}
    assert len(decoded) == 1
    # The next request starts with nothing remembered, the same token or not.
    assert client.get("/api/v1/who/", headers=headers).json() == {"caller": 5, "tenant": 9}
    assert len(decoded) == 2
    assert client.get("/api/v1/who/").json() == {"caller": None, "tenant": None}
    assert len(decoded) == 2


def _with_authorization(scope: Scope, headers: dict[str, str]) -> list[tuple[bytes, bytes]]:
    kept = [(name, value) for name, value in scope["headers"] if name != b"authorization"]
    return kept + [(name.lower().encode(), value.encode()) for name, value in headers.items()]


@_PROVIDERS
@pytest.mark.parametrize("copied", [False, True], ids=["same scope", "copied scope"])
def test_another_token_on_the_same_request_is_checked_again(
    decoded: list[str], provider: Callable[..., Principal | None], copied: bool
) -> None:
    second = _bearer(6, tenant=uuid.UUID(int=10))

    def exchange(scope: Scope) -> Scope:
        target = dict(scope) if copied else scope
        target["headers"] = _with_authorization(scope, second)
        return target

    client = TestClient(_tenant_app(provider, exchange))
    first = _bearer(5, tenant=uuid.UUID(int=9))
    assert client.get("/api/v1/who/", headers=first).json() == {"caller": 6, "tenant": 9}
    assert [f"Bearer {token}" for token in decoded] == [
        first["Authorization"], second["Authorization"],
    ]


@_PROVIDERS
def test_a_token_that_is_taken_away_signs_nobody_in(
    provider: Callable[..., Principal | None],
) -> None:
    def remove(scope: Scope) -> Scope:
        return {**scope, "headers": _with_authorization(scope, {})}

    client = TestClient(_tenant_app(provider, remove))
    answer = client.get("/api/v1/who/", headers=_bearer(5, tenant=uuid.UUID(int=9)))
    assert answer.json() == {"caller": None, "tenant": 9}


def test_a_refused_token_is_checked_again(decoded: list[str]) -> None:
    client = TestClient(_tenant_app(auth_get_principal))
    answer = client.get("/api/v1/who/", headers={"Authorization": "Bearer damaged"})
    assert answer.json() == {"caller": None, "tenant": None}
    assert decoded == ["damaged", "damaged"]


@_PROVIDERS
def test_a_token_that_expires_on_the_way_signs_nobody_in(
    provider: Callable[..., Principal | None],
) -> None:
    """A body can take minutes to arrive: the token is still valid when the caller is decided."""

    def mint(scope: Scope) -> Scope:
        lifetime = datetime.timedelta(seconds=2)
        headers = _bearer(5, tenant=uuid.UUID(int=9), expires_in=lifetime)
        return {**scope, "headers": _with_authorization(scope, headers)}

    def outlive(scope: Scope) -> Scope:
        time.sleep(2.1)
        return scope

    client = TestClient(_tenant_app(provider, outlive, before=(mint,)))
    assert client.get("/api/v1/who/").json() == {"caller": None, "tenant": 9}


@pytest.mark.parametrize(("left", "checks"), [(1, 1), (0, 2)], ids=["a second before", "at its end"])
def test_what_was_checked_counts_until_the_second_the_token_ends(
    decoded: list[str], monkeypatch: pytest.MonkeyPatch, left: int, checks: int
) -> None:
    """In that second the token is refused, so an earlier answer about it counts no more."""
    headers = _bearer(5, tenant=uuid.UUID(int=9))
    ends = decode_access_token(headers["Authorization"].removeprefix("Bearer ")).expires_at
    clock = SimpleNamespace(time=lambda: float(ends - left))
    monkeypatch.setattr("terp.capabilities.auth.deps.time", clock)
    TestClient(_tenant_app(auth_get_principal)).get("/api/v1/who/", headers=headers)
    assert len(decoded) == checks


def test_a_retired_key_stops_counting_on_the_way_as_well(monkeypatch: pytest.MonkeyPatch) -> None:
    """After a change of key the old one counts for a short time, however long the token lives."""
    monkeypatch.setattr(
        "terp.capabilities.auth.tokens.FALLBACK_VERIFY_WINDOW", datetime.timedelta(seconds=2)
    )
    current, retired = settings.SECRET_KEY, secrets.token_urlsafe(32)
    monkeypatch.setattr(settings, "SECRET_KEY_FALLBACKS", [retired])

    def mint(scope: Scope) -> Scope:
        settings.SECRET_KEY = retired
        headers = _bearer(5, tenant=uuid.UUID(int=9), expires_in=datetime.timedelta(hours=8))
        settings.SECRET_KEY = current
        return {**scope, "headers": _with_authorization(scope, headers)}

    def outlive(scope: Scope) -> Scope:
        time.sleep(2.1)
        return scope

    at_once = TestClient(_tenant_app(auth_get_principal, before=(mint,)))
    assert at_once.get("/api/v1/who/").json() == {"caller": 5, "tenant": 9}
    late = TestClient(_tenant_app(auth_get_principal, outlive, before=(mint,)))
    assert late.get("/api/v1/who/").json() == {"caller": None, "tenant": 9}


def test_when_a_token_expires_says_nothing_about_its_subject() -> None:
    """Two tokens of one subject still compare equal, whenever they were made."""
    claims = [
        decode_access_token(
            _bearer(5, expires_in=datetime.timedelta(minutes=minutes))["Authorization"][7:]
        )
        for minutes in (1, 5)
    ]
    assert claims[0] == claims[1]
    assert claims[1].expires_at - claims[0].expires_at in (239, 240, 241)


# --------------------------------------------------------------------------- #
# What never waits is not handed to a thread
# --------------------------------------------------------------------------- #
def test_a_list_hands_only_what_can_wait_to_a_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    router = APIRouter()
    loops: list[threading.Thread] = []
    worked: list[tuple[str, threading.Thread]] = []

    class NotedSession(WriteGuardedSession):
        def __enter__(self) -> Any:
            worked.append(("session opened", threading.current_thread()))
            return super().__enter__()

        def __exit__(self, *exc: Any) -> None:
            worked.append(("session closed", threading.current_thread()))
            super().__exit__(*exc)

    monkeypatch.setattr("terp.core.db.WriteGuardedSession", NotedSession)

    @router.get("/pages", response_model=dict)
    def pages(pagination: PaginationDep, _session: SessionDep) -> dict:
        worked.append(("endpoint", threading.current_thread()))
        return {"skip": pagination.skip, "limit": pagination.limit}

    @router.get("/cursors", response_model=dict)
    def cursors(pagination: CursorPaginationDep) -> dict:
        worked.append(("endpoint", threading.current_thread()))
        return {"limit": pagination.limit}

    def provider() -> Principal:
        return _CALLER

    app = create_app(
        [ModuleSpec(name="rows", router=router, policy=Policy.default())],
        discover_capabilities=False,
        principal_provider=provider,
    )
    handed: list[str] = []
    real = anyio.to_thread.run_sync

    async def noted(call: Any, *arguments: Any, **options: Any) -> Any:
        loops.append(threading.current_thread())
        handed.append(getattr(getattr(call, "func", call), "__qualname__", repr(call)))
        return await real(call, *arguments, **options)

    monkeypatch.setattr(anyio.to_thread, "run_sync", noted)
    client = TestClient(app)
    assert client.get("/api/v1/rows/pages?skip=3&limit=4").json() == {"skip": 3, "limit": 4}
    assert client.get("/api/v1/rows/cursors?limit=4").json() == {"limit": 4}
    plain = [name.rsplit(".", 1)[-1] for name in handed]
    # What can ask the database still goes to a thread, once for each of the two requests.
    assert (plain.count("provider"), plain.count("guard")) == (2, 2)
    # So do the session and the endpoint: none of them ran where the event loop runs.
    assert [step for step, _ in worked] == ["session opened", "endpoint", "session closed"] * 2
    assert [step for step, thread in worked if thread in loops] == []
    never_wait = ("check_mode", "_pagination_dep", "_cursor_pagination_dep")
    assert [name for name in plain if name in never_wait] == []
