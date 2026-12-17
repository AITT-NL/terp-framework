"""``build_crud_router`` (Tier-C sugar, ADR 0023): the generated CRUD routes are secure + complete.

One factory call produces the five canonical routes over a ``BaseService`` + DTOs;
this exercises the full lifecycle (create / list / get / update / delete) plus the
404 and optimistic-concurrency (409) paths, all returning the read DTO.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Field, Session, SQLModel, create_engine

from terp.core import (
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    ControlPlane,
    ModuleSpec,
    OperationCatalog,
    OperationDefinition,
    Policy,
    route_policy,
    build_crud_router,
    create_app,
    get_session,
)
from terp.core.routing import declared_operation


class _Widget(BaseTable, table=True):
    __tablename__ = "crud_widget"
    name: str = Field(max_length=100)


class _WidgetCreate(BaseSchema):
    name: str = Field(max_length=100)


class _WidgetUpdate(BaseUpdateSchema):
    name: str | None = Field(default=None, max_length=100)


class _WidgetRead(BaseSchema):
    id: uuid.UUID
    name: str
    version: int


class _WidgetService(BaseService[_Widget, _WidgetCreate, _WidgetUpdate]):
    model = _Widget


@pytest.fixture
def client() -> Iterator[TestClient]:
    engine: Engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    router = build_crud_router(
        _WidgetService(),
        read_schema=_WidgetRead,
        create_schema=_WidgetCreate,
        update_schema=_WidgetUpdate,
        tags=["widgets"],
    )
    app = create_app(
        [
            ModuleSpec(
                name="widgets",
                router=_publish(router),
                policy=Policy.public_write(reason="factory under test"),
            )
        ]
    )

    def _override() -> Iterator[Session]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = _override
    try:
        yield TestClient(app)
    finally:
        engine.dispose()


def _publish(router: APIRouter) -> APIRouter:
    """Declare every factory-built route public (the fixtures probe them tokenless).

    A generated route has no decorator to carry the declaration, so the marker is
    applied to the endpoint directly -- `route_policy` is an ordinary function and the
    decorator form is only sugar. A real public module built from a factory would do the
    same thing in its composition root.
    """
    for route in router.routes:
        endpoint = getattr(route, "endpoint", None)
        if endpoint is not None:
            route_policy(Policy.public_write(reason="factory under test"))(endpoint)
    return router


def test_full_crud_lifecycle(client: TestClient) -> None:
    created = client.post("/api/v1/widgets/", json={"name": "one"})
    assert created.status_code == 201
    body = created.json()
    widget_id = body["id"]
    assert body["name"] == "one" and body["version"] == 1

    listing = client.get("/api/v1/widgets/").json()
    assert listing["total"] == 1
    assert [w["name"] for w in listing["items"]] == ["one"]

    got = client.get(f"/api/v1/widgets/{widget_id}")
    assert got.status_code == 200 and got.json()["name"] == "one"

    updated = client.patch(
        f"/api/v1/widgets/{widget_id}", json={"name": "two", "version": 1}
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "two" and updated.json()["version"] == 2

    assert client.delete(f"/api/v1/widgets/{widget_id}").status_code == 204
    assert client.get(f"/api/v1/widgets/{widget_id}").status_code == 404


def test_get_missing_is_404(client: TestClient) -> None:
    assert client.get(f"/api/v1/widgets/{uuid.uuid4()}").status_code == 404


def test_stale_update_conflicts_409(client: TestClient) -> None:
    created = client.post("/api/v1/widgets/", json={"name": "x"}).json()
    stale = client.patch(
        f"/api/v1/widgets/{created['id']}", json={"name": "y", "version": 999}
    )
    assert stale.status_code == 409


def test_routes_are_named_after_the_entity_not_after_the_closure() -> None:
    """The factory's routes carry the entity's name, as a hand-written router does.

    Left to FastAPI the names come from the closures inside the factory, so every
    factory-built module produced `list_items` / `get_item` / `delete_item` — the
    same five names for every entity, indistinguishable in the access graph and
    carried into the exported OpenAPI, where `generate_unique_id` builds each
    operationId from the route name. A permission view built on those names can
    only say "delete an item" about every module in the app.

    The fixtures deliberately avoid `Item`, and include a plural the naive rule
    gets wrong (`company` -> `companies`, not `companys`) and a multi-word entity,
    so the assertion cannot pass by coincidence.
    """

    def names_for(dto_name: str) -> set[str]:
        read = type(dto_name, (BaseSchema,), {"__annotations__": {}})
        router = build_crud_router(
            _WidgetService(),
            read_schema=read,
            create_schema=_WidgetCreate,
            update_schema=_WidgetUpdate,
        )
        return {route.name for route in router.routes}

    assert names_for("ProjectRead") == {
        "list_projects",
        "create_project",
        "get_project",
        "update_project",
        "delete_project",
    }
    # A `y` plural the +s rule would botch, and a CamelCase entity that has to
    # become snake_case rather than staying one word.
    assert "list_companies" in names_for("CompanyRead")
    assert "get_sync_run" in names_for("SyncRunRead")
    # A module-private DTO is normal input; the underscore is not part of the name.
    assert "list_widgets" in names_for("_WidgetRead")
    # A DTO that does not follow the *Read convention keeps its whole name.
    assert "get_widget_summary" in names_for("WidgetSummary")


def test_declares_operations_for_each_of_the_five_routes() -> None:
    """ADR 0102 §7: the factory can declare what each of its five routes does.

    Verified end-to-end through create_app's exported OpenAPI (not the route object
    directly), so this proves the whole chain: the factory stamps the declaration,
    create_app's boot validator confirms it against the catalog, and phase 4's
    _apply_declared_operations populates the summary/operationId a client actually
    sees from it.
    """
    ops = {
        "list": OperationDefinition(id="widgets.list", label="List widgets"),
        "create": OperationDefinition(id="widgets.create", label="Add a widget"),
        "get": OperationDefinition(id="widgets.get", label="View a widget"),
        "update": OperationDefinition(id="widgets.update", label="Edit a widget"),
        "delete": OperationDefinition(id="widgets.delete", label="Remove a widget"),
    }
    router = build_crud_router(
        _WidgetService(),
        read_schema=_WidgetRead,
        create_schema=_WidgetCreate,
        update_schema=_WidgetUpdate,
        list_operation=ops["list"],
        create_operation=ops["create"],
        get_operation=ops["get"],
        update_operation=ops["update"],
        delete_operation=ops["delete"],
    )
    spec = ModuleSpec(
        name="widgets",
        router=_publish(router),
        policy=Policy.public_write(reason="factory under test"),
    )
    plane = ControlPlane(operations=OperationCatalog(operations=tuple(ops.values())))
    app = create_app([spec], control_plane=plane)
    paths = app.openapi()["paths"]
    assert paths["/api/v1/widgets/"]["get"]["summary"] == "List widgets"
    assert paths["/api/v1/widgets/"]["get"]["operationId"] == "widgets.list"
    assert paths["/api/v1/widgets/"]["post"]["summary"] == "Add a widget"
    assert paths["/api/v1/widgets/{item_id}"]["get"]["summary"] == "View a widget"
    assert paths["/api/v1/widgets/{item_id}"]["patch"]["summary"] == "Edit a widget"
    assert paths["/api/v1/widgets/{item_id}"]["delete"]["summary"] == "Remove a widget"


def test_omitting_an_operation_leaves_that_route_undeclared() -> None:
    """The five parameters default to None, matching a hand-written route with no @operation."""
    router = build_crud_router(
        _WidgetService(),
        read_schema=_WidgetRead,
        create_schema=_WidgetCreate,
        update_schema=_WidgetUpdate,
    )
    for route in router.routes:
        assert declared_operation(route.endpoint) is None


def test_guarded_projection_and_revocation_rollback_nested_writes(terp_module_db, monkeypatch):
    from sqlalchemy import select
    from terp.capabilities.audit import AuditEvent, persist_audit
    from terp.capabilities.auth import build_get_principal, create_access_token
    from terp.capabilities.outbox import OutboxMessage, outbox_event_dispatcher

    from terp.core import ModuleAccess, Principal, Roles, write_transaction
    from terp.core.audit import set_audit_sink
    from terp.core.db import get_engine
    from terp.core.events import EventCatalog, EventDefinition, configure_events, emit

    terp_module_db(_Widget, AuditEvent, OutboxMessage)
    engine = get_engine()
    actor = Principal(id=uuid.uuid4(), role=Roles.VIEWER)
    rank = int(Roles.EDITOR)
    current = True
    changed = EventDefinition("widgets.changed", _WidgetCreate)

    class Nested(_WidgetService):
        def _after_write(self, session, entity, action):
            nonlocal rank, current
            emit(session, event=changed, payload=_WidgetCreate(name=entity.name))
            if entity.name != "child":
                with write_transaction(session):
                    self.create(session, _WidgetCreate(name="child"))
                if entity.name == "demoted":
                    rank = 0
                if entity.name == "revoked":
                    current = False

    router = build_crud_router(
        Nested(), read_schema=_WidgetRead, create_schema=_WidgetCreate, update_schema=_WidgetUpdate
    )
    module = ModuleSpec(name="widgets", router=router, policy=Policy.default(),
                        access=ModuleAccess(assignable=True, label="Widgets"))
    provider = build_get_principal(token_validator=lambda session, claims: current)
    app = create_app([module], principal_provider=provider,
                     module_rank_resolver=lambda session, user, module: rank)

    def snapshot():
        with engine.connect() as conn:
            return (sorted(conn.execute(select(_Widget.name, _Widget.version))),
                    len(conn.execute(select(AuditEvent.id)).all()),
                    len(conn.execute(select(OutboxMessage.id)).all()))

    with TestClient(app, raise_server_exceptions=False) as http:
        token = create_access_token(subject=actor.id, role=actor.role)
        http.headers["Authorization"] = f"Bearer {token}"
        set_audit_sink(persist_audit)
        configure_events(EventCatalog((changed,)), dispatcher=outbox_event_dispatcher)
        path = "/api/v1/widgets/"
        created = http.post(path, json={"name": "parent"})
        assert created.status_code == 201, created.text
        url = path + created.json()["id"]
        before = snapshot()
        assert before == ([("child", 1), ("parent", 1)], 2, 2)

        def broken(*args, **kwargs):
            raise ValueError("projection refused")

        with monkeypatch.context() as patch:
            patch.setattr(_WidgetRead, "model_validate", broken)
            assert http.post(path, json={"name": "bad"}).status_code == 500
            assert snapshot() == before
            assert http.patch(url, json={"name": "bad", "version": 1}).status_code == 500
            assert snapshot() == before
        assert http.patch(url, json={"name": "demoted", "version": 1}).status_code == 403
        assert snapshot() == before
        rank = int(Roles.EDITOR)
        assert http.patch(url, json={"name": "revoked", "version": 1}).status_code == 403
        assert snapshot() == before
        assert http.get(url).status_code == 401


def test_matrix_includes_hidden_actions_and_children():
    from fastapi import FastAPI
    from terp.core.testing import assert_permission_matrix

    app = FastAPI()
    router = APIRouter()

    @router.get("/{parent}/children/{child}")
    def detail(parent: str, child: str):
        return child

    @router.post("/{parent}/publish", include_in_schema=False, status_code=403)
    def publish(parent: str):
        return None

    app.include_router(router, prefix="/api/v1/widgets")
    with TestClient(app) as http:
        read = http.get("/api/v1/widgets/1/children/2")
        denied = http.post("/api/v1/widgets/1/publish")
    matrix = {("GET", "/{parent}/children/{child}"): {"peer": (200, read)}}
    with pytest.raises(AssertionError, match="publish"):
        assert_permission_matrix(app, "widgets", matrix)
    key = ("POST", "/{parent}/publish")
    matrix[key] = {}
    with pytest.raises(AssertionError, match="No probes"):
        assert_permission_matrix(app, "widgets", matrix)
    matrix[key] = {"peer": (200, read)}
    with pytest.raises(AssertionError, match="observed"):
        assert_permission_matrix(app, "widgets", matrix)
    matrix[key] = {"peer": (403, denied)}
    assert_permission_matrix(app, "widgets", matrix)
    matrix["GET", "/obsolete"] = matrix[key]
    with pytest.raises(AssertionError, match="obsolete"):
        assert_permission_matrix(app, "widgets", matrix)


def test_commit_check_cannot_write_or_miss_a_late_flush(terp_module_db):
    from sqlalchemy import event
    from terp.core import PermissionDeniedError, retain_write_check, write_transaction
    from terp.core._internal.session_guard import ReadOnlyRequestError, WriteGuardedSession
    from terp.core.db import get_engine

    terp_module_db(_Widget)
    engine = get_engine()
    service = _WidgetService()
    with WriteGuardedSession(engine) as session:
        def invalid(active):
            active.add(_Widget(name="unchecked"))
            return True

        retain_write_check(session, invalid)
        with pytest.raises(ReadOnlyRequestError):
            service.create(session, _WidgetCreate(name="rejected"))
    with Session(engine) as session:
        allowed = True
        retain_write_check(session, lambda active: allowed)

        @event.listens_for(session, "before_commit")
        def late_change(active):
            nonlocal allowed
            allowed = False
            active.add(_Widget(name="too late"))

        with pytest.raises(PermissionDeniedError), write_transaction(session):
            service.create(session, _WidgetCreate(name="before"))
    with Session(engine) as session:
        assert service.list(session, skip=0, limit=1)[1] == 0
