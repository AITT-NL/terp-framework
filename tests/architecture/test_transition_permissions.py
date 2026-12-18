"""Declared moves use the owner module's permission and the writing subject's live grant."""

import json
from contextvars import copy_context
from dataclasses import replace
from typing import ClassVar
from uuid import UUID, uuid4

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlalchemy.orm import registry
from sqlmodel import Field, Session, create_engine, select
from terp_spec import spec_dir

from terp.capabilities.access import AccessService, enforce_permission
from terp.capabilities.access.models import Grant
from terp.capabilities.groups import (
    Group,
    GroupCreate,
    GroupMember,
    GroupsService,
    register_group_expansion,
)
from terp.cli.schema import build_schema_graph, render_schema_graph
from terp.core import (
    ADMIN,
    EDITOR,
    RowAccess,
    VIEWER,
    AuditAction,
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    BootError,
    ControlPlane,
    ModuleAccess,
    ModuleSpec,
    Permission,
    PermissionDeniedError,
    PermissionModel,
    Policy,
    Principal,
    Role,
    Rules,
    SessionDep,
    Transitions,
    bind_audit_actor,
    bind_transition_principal,
    build_crud_router,
    create_app,
    declared_rules,
    get_session,
)

APPROVE = Permission("quotes.approve", EDITOR)
PLACE = Permission("quotes.place", EDITOR)
SENTENCE = "A quote is approved before it is ordered."


class QuoteBase(BaseTable, registry=registry()):
    pass


class Quote(QuoteBase, table=True):
    __tablename__ = "quote"
    row_access: ClassVar[RowAccess] = RowAccess.shared(
        reason="a test's quotes; the transition permissions decide who moves one"
    )
    status: str = Field(default="draft", max_length=16)
    note: str = Field(default="", max_length=80)
    rules: ClassVar[Rules] = Rules(
        Transitions(
            "quote.flow",
            "status",
            initial="draft",
            moves={
                ("draft", "approved"): APPROVE,
                ("approved", "draft"): APPROVE,
                ("approved", "ordered"): PLACE,
            },
            says=SENTENCE,
        )
    )


class Create(BaseSchema):
    status: str = "draft"


class Patch(BaseUpdateSchema):
    status: str | None = None
    note: str | None = None


class Read(BaseSchema):
    id: UUID
    version: int
    status: str
    note: str


class Quotes(BaseService[Quote, Create, Patch]):
    model = Quote

    def move(self, session, row, status):
        row.status = status
        return self._save(session, row, AuditAction.UPDATED)


def spec(**changes):
    return replace(
        ModuleSpec(
            name="quotes",
            services=(Quotes,),
            permissions=(APPROVE, PLACE),
            policy=Policy.default(),
        ),
        **changes,
    )


def app_for(*specs, enforcer=enforce_permission, **kwargs):
    return create_app(
        list(specs),
        control_plane=ControlPlane(
            permissions=PermissionModel(permissions=(APPROVE, PLACE))
        ),
        permission_enforcer=enforcer,
        **kwargs,
    )


@pytest.fixture
def engine(terp_db_url, terp_validate_writes):
    db = create_engine(terp_db_url)
    try:
        Quote.__table__.create(db)
        Grant.__table__.create(db)
        Group.__table__.create(db)
        GroupMember.__table__.create(db)
        register_group_expansion()
        yield db
    finally:
        db.dispose()


def sessions_for(db):
    def sessions():
        with Session(db) as session:
            yield session

    return sessions


def test_http_requires_the_actual_grant_for_each_move(engine):
    actor = Principal(uuid4(), ADMIN)
    inner = build_crud_router(
        Quotes(), read_schema=Read, create_schema=Create, update_schema=Patch
    )
    router = APIRouter()
    router.include_router(inner)
    app = app_for(spec(router=router, services=()), principal_provider=lambda: actor)
    app.dependency_overrides[get_session] = sessions_for(engine)
    with TestClient(app) as client:
        created = client.post("/api/v1/quotes/", json={})
        assert created.status_code == 201, created.text
        before = created.json()
        url = "/api/v1/quotes/" + before["id"]

        def move(to, row):
            return client.patch(url, json={"status": to, "version": row["version"]})

        assert move("ordered", before).status_code == 409
        denied = move("approved", before)
        assert denied.status_code == 403
        assert denied.json()["code"] == "permission_denied"
        assert denied.json()["details"] == [
            {"code": "quote.flow", "loc": "status", "msg": SENTENCE}
        ]
        assert client.get(url).json() == before
        with Session(engine) as session:
            AccessService().grant(session, actor.id, APPROVE.name)
        approved = move("approved", before)
        assert approved.status_code == 200 and approved.json()["status"] == "approved"
        assert move("ordered", approved.json()).status_code == 403
        assert client.get(url).json() == approved.json()
        with Session(engine) as session:
            AccessService().revoke(session, actor.id, APPROVE.name)
            groups = GroupsService()
            group = groups.create(session, GroupCreate(name="Fulfilment"))
            groups.add_member(session, group.id, actor.id)
            AccessService().grant(session, group.id, PLACE.name)
        assert move("draft", approved.json()).status_code == 403
        edited = client.patch(
            url, json={"note": "reviewed", "version": approved.json()["version"]}
        )
        assert edited.status_code == 200
        ordered = move("ordered", edited.json())
        assert ordered.status_code == 200
    with Session(engine) as session:
        row = session.exec(select(Quote)).one()
        assert (row.status, row.note, row.version) == (
            "ordered",
            "reviewed",
            ordered.json()["version"],
        )


def test_service_scopes_restore_the_actor_and_recheck_grants_on_nested_saves(engine):
    actor = Principal(uuid4(), EDITOR, kind="service")
    app = app_for(spec())

    class ApproveAndOrder(Quotes):
        def _after_write(self, session, row, action):
            if row.status == "approved":
                self.move(session, row, "ordered")

    with Session(engine) as session:
        row = Quotes().create(session, Create())
        version = row.version
        AccessService().grant(session, actor.id, APPROVE.name)
        with pytest.raises(PermissionDeniedError):
            Quotes().move(session, row, "approved")
        with bind_transition_principal(app, session, actor):
            with (
                pytest.raises(PermissionDeniedError),
                bind_transition_principal(app, session, None),
            ):
                pytest.fail("An active subject cannot be replaced")
            with (
                pytest.raises(PermissionDeniedError),
                bind_transition_principal(app, session, Principal(actor.id, ADMIN)),
            ):
                pytest.fail("The binding must preserve the authenticated role")
            with bind_transition_principal(app, session, actor):
                copied = copy_context()
            with pytest.raises(PermissionDeniedError):
                copied.run(Quotes().move, session, row, "approved")
            with bind_audit_actor(uuid4()), pytest.raises(PermissionDeniedError):
                Quotes().move(session, row, "approved")
            with Session(engine) as other, pytest.raises(PermissionDeniedError):
                Quotes().move(other, other.exec(select(Quote)).one(), "approved")
            with pytest.raises(PermissionDeniedError):
                ApproveAndOrder().move(session, row, "approved")
        with Session(engine) as other:
            stored = other.exec(select(Quote)).one()
            assert (stored.status, stored.version) == ("draft", version)
        with pytest.raises(PermissionDeniedError):
            Quotes().move(session, row, "approved")
        AccessService().grant(session, actor.id, PLACE.name)
        with bind_transition_principal(app, session, actor):
            ApproveAndOrder().move(session, row, "approved")
    with Session(engine) as session:
        assert session.exec(select(Quote)).one().status == "ordered"


def test_role_floor_follows_the_table_owner_across_modules(engine):
    actor = Principal(uuid4(), VIEWER)
    ranks = {"desk": ADMIN.rank, "quotes": 0}
    calls = []

    def rank(session, subject, module):
        calls.append((subject, module))
        return ranks[module]

    router = APIRouter()

    @router.post("/{row_id}")
    def approve(row_id: UUID, session: SessionDep) -> Read:
        service = Quotes()
        return Read.model_validate(
            service.move(session, service.get(session, row_id), "approved")
        )

    # This module also exposes generated CRUD for the table owned by quotes.
    router.include_router(
        build_crud_router(
            Quotes(), read_schema=Read, create_schema=Create, update_schema=Patch
        ),
        prefix="/records",
    )
    desk = ModuleSpec(
        name="desk",
        requires=("quotes",),
        policy=Policy.default(),
        router=router,
        access=ModuleAccess(assignable=True, label="Desk"),
    )
    owner = spec(access=ModuleAccess(assignable=True, label="Quotes"))
    app = app_for(
        owner, desk, principal_provider=lambda: actor, module_rank_resolver=rank
    )
    app.dependency_overrides[get_session] = sessions_for(engine)
    with Session(engine) as session:
        row = Quotes().create(session, Create())
        url = f"/api/v1/desk/{row.id}"
        AccessService().grant(session, actor.id, APPROVE.name)
    with TestClient(app) as client:
        assert client.post(url).status_code == 403
        assert calls[-1] == (actor.id, "quotes")
        ranks["quotes"] = 999
        assert client.post(url).status_code == 403
        ranks["quotes"] = EDITOR.rank
        assert client.post(url).status_code == 200
    with Session(engine) as session:
        row = session.exec(select(Quote)).one()
        for other_app, subject in (
            (app_for(spec(), module_rank_resolver=rank), actor),
            (app, Principal(actor.id, Role("unknown", 999))),
            (app_for(), Principal(actor.id, ADMIN)),
        ):
            with (
                bind_transition_principal(other_app, session, subject),
                pytest.raises(PermissionDeniedError),
            ):
                Quotes().move(session, row, "draft")
    with Session(engine) as session:
        assert session.exec(select(Quote)).one().status == "approved"


def test_a_grant_requires_a_change_of_state():
    with pytest.raises(ValueError, match="unchanged state"):
        Transitions(
            "quote.flow", "status", "draft", {("draft", "draft"): APPROVE}, SENTENCE
        )


def test_boot_binds_typed_permissions_to_one_module_and_the_app_catalog():
    with pytest.raises(BootError, match="permission_enforcer"):
        app_for(spec(), enforcer=None)
    with pytest.raises(BootError, match="quotes.approve.*ModuleSpec.permissions"):
        app_for(spec(permissions=(PLACE,)))
    with pytest.raises(BootError, match="same Permission"):
        app_for(spec(permissions=(Permission(APPROVE.name, VIEWER), PLACE)))
    with pytest.raises(BootError, match="one owning module"):
        app_for(spec(), spec(name="another"))


def test_inspect_names_each_grant_and_matches_the_published_flow_revision():
    fixtures = json.loads((spec_dir() / "rules-declaration.fixtures.json").read_text())
    case = next(case for case in fixtures if case["name"] == "three bound quote rules")
    expected = next(
        rule for rule in case["document"]["rules"] if rule["id"] == "quote.flow"
    )
    assert declared_rules(Quote) == [expected]
    graph = build_schema_graph([], mappers=[inspect(Quote)], metadata_tables=[])
    assert "'draft' → 'approved' requires quotes.approve" in render_schema_graph(graph)
    assert "'approved' → 'ordered' requires quotes.place" in render_schema_graph(graph)


def test_available_moves_and_commit_use_live_grants(engine):
    from terp.core import available_transitions, write_transaction

    actor = Principal(uuid4(), ADMIN)
    grants = {APPROVE.name}
    app = app_for(spec(), enforcer=lambda session, actor, name: name in grants)
    service = Quotes()
    with Session(engine) as session, bind_transition_principal(app, session, actor):
        row = service.create(session, Create())
        assert available_transitions(session, row) == ["approved"]
        assert available_transitions(session, row, column="unrelated") == []
        with pytest.raises(PermissionDeniedError), write_transaction(session):
            with session.begin_nested():
                service.move(session, row, "approved")
            grants.clear()
        assert row.status == "draft"
        assert available_transitions(session, row) == []
