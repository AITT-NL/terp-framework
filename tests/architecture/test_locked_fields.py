"""Private single-save tests on a synthetic model with its own mapper registry."""

from contextlib import contextmanager
from decimal import Decimal
from typing import Annotated, ClassVar
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlalchemy.orm import registry
from sqlmodel import Field, Session, create_engine, select

from terp.core import (
    ADMIN,
    AuditAction,
    ModuleSpec,
    PermissionModel,
    Policy,
    Principal,
    bind_transition_principal,
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    Rules,
    Transitions,
    build_crud_router,
    declared_rules,
    get_session,
)
from terp.core._internal.session_guard import WriteGuardedSession
from terp.core._rule_locks import exact_decimal_input
from terp.core._transition_authority import TransitionAuthority
from terp.core.app import register_error_handlers
from terp.core.rule_data import StoredRulePlan
from terp.core.rules import LockedFields, _bind_rules

FLOW = Transitions(
    "ticket.z-flow",
    "phase",
    initial="open",
    moves={("open", "fixed"): None, ("fixed", "open"): None, ("fixed", "closed"): None},
    says="Resolve a ticket before closing it.",
)


def lock(**changes):
    defaults = dict(
        id="ticket.a-limit",
        state="phase",
        editable_in={"open"},
        fields=("summary", "hours"),
        says="Change estimates only on an open ticket.",
    )
    return LockedFields(**{**defaults, **changes})


class TicketBase(BaseTable, registry=registry()):
    pass


class Ticket(TicketBase, table=True):
    __tablename__ = "test_lock_ticket"
    count: int = 0
    estimate: Decimal = Field(default=Decimal("3.00"), max_digits=8, decimal_places=2)
    phase: str = Field(default="open", max_length=16)
    summary: str = Field(default="Initial", max_length=80)
    hours: Decimal = Field(default=Decimal("3.00"), max_digits=8, decimal_places=2)
    rules: ClassVar[Rules] = Rules(lock(), FLOW)


class Create(BaseSchema):
    phase: str = "open"
    summary: str = "Initial"
    hours: Annotated[Decimal, exact_decimal_input] = Decimal("3.00")


class Patch(BaseUpdateSchema):
    phase: str | None = None
    summary: str | None = None
    hours: Annotated[Decimal | None, exact_decimal_input] = None


class Read(Create):
    id: UUID
    version: int


class Tickets(BaseService[Ticket, Create, Patch]):
    model = Ticket


def save(session, row, **fields):
    for name, value in fields.items():
        setattr(row, name, value)
    return Tickets()._save(session, row, AuditAction.UPDATED)


def ticket_app(service=Tickets):
    app = FastAPI()
    owner = ModuleSpec(name="ticket", services=(service,), policy=Policy.default())
    app.state.terp_transition_authority = TransitionAuthority(
        {service.model: owner}, PermissionModel(), None, None
    )
    return app


APP = ticket_app()
ACTOR = Principal(uuid4(), ADMIN)


@contextmanager
def writer(engine, *, app=APP, factory=WriteGuardedSession, **options):
    with factory(engine, **options) as session, bind_transition_principal(app, session, ACTOR):
        yield session


@pytest.fixture
def engine(terp_db_url, terp_validate_writes):
    database = create_engine(terp_db_url)
    try:
        Ticket.__table__.create(database)
        yield database
    finally:
        database.dispose()


@pytest.fixture
def client(engine):
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(
        build_crud_router(Tickets(), read_schema=Read, create_schema=Create, update_schema=Patch)
    )

    async def sessions():
        with writer(engine) as session:
            yield session

    app.dependency_overrides[get_session] = sessions
    with TestClient(app) as client:
        yield client


def test_single_save_locks_and_reopening(client, engine):
    initial = client.post("/", json={})
    assert initial.status_code == 201, initial.text
    ticket = initial.json()
    url = "/" + ticket["id"]

    def save(**fields):
        nonlocal ticket
        response = client.patch(url, json={"version": ticket["version"], **fields})
        assert response.status_code == 200, response.text
        ticket = response.json()

    def refused(**fields):
        response = client.patch(url, json={"version": ticket["version"], **fields})
        assert response.status_code == 409, response.text
        assert response.json()["details"][0]["code"] == "ticket.a-limit"
        assert client.get(url).json() == ticket
        with Session(engine) as session:
            row = session.exec(select(Ticket)).one()
            assert (row.phase, row.summary, row.hours, row.version) == (
                ticket["phase"],
                ticket["summary"],
                Decimal(ticket["hours"]),
                ticket["version"],
            )

    save(hours="2.50")
    refused(phase="fixed", summary="Combined")
    save(phase="fixed")
    save(hours="2.5")
    refused(hours="2.49")
    refused(summary="Changed")
    refused(phase="open", summary="Combined")
    save(phase="open")
    save(summary="Revised")
    save(phase="fixed")
    refused(phase="closed", hours="2.51")
    save(phase="closed")
    refused(hours="2.51")
    refused(summary="Attempt")


def test_transition_and_version_checks_win_over_lock(client):
    assert client.post("/", json={"phase": "fixed"}).status_code == 400
    ticket = client.post("/", json={}).json()
    url = "/" + ticket["id"]
    patch = {"phase": "closed", "summary": "New", "version": ticket["version"]}
    denied = client.patch(url, json=patch)
    assert denied.status_code == 409
    assert denied.json()["details"][0]["code"] == FLOW.id
    stale = client.patch(url, json={**patch, "version": ticket["version"] + 1})
    assert stale.status_code == 409 and stale.json()["code"] == "stale_data"
    assert client.get(url).json() == ticket


def test_no_publication_or_static_proof():
    with pytest.raises(ValueError, match="Unsupported rule kind for ticket.a-limit"):
        declared_rules(Ticket)
    with pytest.raises(ValueError, match="stored row alone"):
        StoredRulePlan(Ticket)


@pytest.mark.parametrize(
    "changes",
    [
        {"state": "absent"},
        {"editable_in": "open"},
        {"editable_in": set()},
        {"editable_in": {"unknown"}},
        {"fields": ()},
        {"fields": "summary"},
        {"fields": ("phase",)},
        {"fields": ("summary", "summary")},
        {"fields": ("absent",)},
        {"fields": ("version",)},
    ],
)
def test_bad_declarations_fail_binding(changes):
    with pytest.raises(ValueError):
        _bind_rules(inspect(Ticket), Rules(FLOW, lock(**changes)))


def test_reject_other_state_columns_computed_outputs_and_unsupported_types():
    from terp.core import Derived, col

    mapper = inspect(Ticket)
    extra = Transitions("ticket.other", "summary", initial="Initial", moves={}, says="Fixed.")
    with pytest.raises(ValueError, match="transition column"):
        _bind_rules(mapper, Rules(FLOW, extra, lock()))
    with pytest.raises(ValueError, match="computed"):
        _bind_rules(
            mapper,
            Rules(
                FLOW,
                Derived("ticket.result", "hours", col("estimate"), says="Hours."),
                lock(),
            ),
        )
    with pytest.raises(ValueError, match="text and exact decimal"):
        _bind_rules(mapper, Rules(FLOW, lock(fields=("count",))))


def test_reject_renamed_database_columns():
    from sqlalchemy import Column, String

    class Renamed(TicketBase, table=True):
        __tablename__ = "test_lock_renamed"
        phase: str = "open"
        label: str = Field(sa_column=Column("other", String(20), nullable=False))

    with pytest.raises(ValueError, match="unambiguous"):
        _bind_rules(inspect(Renamed), Rules(FLOW, lock(fields=("label",))))


def test_missing_old_value_is_not_a_create(engine):
    from sqlalchemy.orm.attributes import flag_modified
    from terp.core import ConflictError
    from terp.core.rules import validate_row_rules

    with writer(engine) as session:
        ticket = Tickets().create(session, Create())
        _ = ticket.summary
        flag_modified(ticket, "summary")
        with pytest.raises(ConflictError) as refusal:
            validate_row_rules(session, ticket)
        assert refusal.value.details[0].code == "ticket.a-limit"
        assert set(refusal.value.log_context["rules"]) == {"ticket.a-limit"}


@pytest.mark.parametrize("change", [{"hours": "2.505"}, {"summary": None}])
def test_bad_protected_values_do_not_reach_the_database(client, change):
    original = client.post("/", json={}).json()
    url = "/" + original["id"]
    response = client.patch(url, json={"version": original["version"], **change})
    assert response.status_code == 400
    assert client.get(url).json() == original


def test_move_permission_precedes_lock_even_when_lock_sorts_first(engine, monkeypatch):
    from terp.core import EDITOR, Permission, PermissionDeniedError
    from terp.core.rules import _bound, validate_row_rules

    restricted = Transitions(
        FLOW.id,
        "phase",
        initial="open",
        moves={("open", "fixed"): Permission("ticket.resolve", EDITOR)},
        says="Requires the resolution grant.",
    )
    bindings = _bind_rules(inspect(Ticket), Rules(lock(), restricted))
    with writer(engine) as session:
        ticket = Tickets().create(session, Create())
        _ = ticket.phase, ticket.summary
        monkeypatch.setitem(_bound, Ticket, bindings)
        ticket.summary = "Changed"
        ticket.phase = "fixed"
        with pytest.raises(PermissionDeniedError) as refusal:
            validate_row_rules(session, ticket)
        assert refusal.value.details[0].code == FLOW.id


def test_exact_input_precedes_any_float_conversion(client):
    ticket = client.post("/", json={}).json()
    url = "/" + ticket["id"]
    result = client.patch(
        url,
        content='{"version":1,"phase":"fixed","hours":3.0000000000000001}',
        headers={"content-type": "application/json"},
    )
    assert result.status_code == 422
    assert client.get(url).json() == ticket
    assert client.post("/", json={"hours": 3.25}).status_code == 422
    assert client.patch(url, json={"version": 1, "hours": 3}).status_code == 200


def test_decimal_dto_must_prevent_loss_before_binding():
    class Lossy(BaseSchema):
        hours: Decimal

    with pytest.raises(TypeError, match="exact_decimal_input"):

        class LossyService(BaseService[Ticket, Lossy, Patch]):
            model = Ticket


def test_module_edit_grant_is_live_for_services_and_workers(engine):
    from terp.core import EDITOR, Permission, PermissionDeniedError, write_transaction

    grant = Permission("ticket.edit", EDITOR)
    policy = Policy(write=grant)
    owner = ModuleSpec(name="ticket", services=(Tickets,), policy=policy, permissions=(grant,))
    live = {grant.name}
    app = FastAPI()
    app.state.terp_transition_authority = TransitionAuthority(
        {Ticket: owner},
        PermissionModel(permissions=(grant,)),
        lambda session, subject, name: name in live,
        None,
    )
    with writer(engine, app=app) as session:
        row = Tickets().create(session, Create())
        with pytest.raises(PermissionDeniedError), write_transaction(session):
            with session.begin_nested():
                save(session, row, summary="Pending")
            session.expunge(row)
            live.clear()
        row = session.exec(select(Ticket)).one()
        assert row.summary == "Initial"
        with pytest.raises(PermissionDeniedError):
            save(session, row, summary="Denied")
        with pytest.raises(PermissionDeniedError):
            Tickets().create(session, Create())
        # No term edit on an equal-value resubmission or a pure status move.
        save(session, row, hours=Decimal("3.0"), phase="fixed")
        with pytest.raises(PermissionDeniedError):
            save(session, row, summary="Denied while locked")
        assert (row.phase, row.summary) == ("fixed", "Initial")
    with WriteGuardedSession(engine) as unbound, pytest.raises(PermissionDeniedError):
        Tickets().create(unbound, Create())


@pytest.mark.parametrize("verb", ["update", "insert"])
def test_bulk_with_qualified_identifier(engine, verb):
    from sqlalchemy import column, insert, table, update
    from sqlalchemy.sql import quoted_name
    from terp.core._internal.session_guard import UnauditedWriteError, allow_session_writes

    schema = inspect(engine).default_schema_name
    target = table(quoted_name(f"{schema}.test_lock_ticket", False), column("phase"))
    stmt = update(target) if verb == "update" else insert(target)
    with writer(engine) as session:
        Tickets().create(session, Create())
        with allow_session_writes(), pytest.raises(UnauditedWriteError, match="field lock"):
            session.execute(stmt.values(phase="fixed"))
    with Session(engine) as reader:
        assert reader.exec(select(Ticket)).one().phase == "open"


def test_pending_hook_can_edit_before_the_first_flush(engine):
    class Nested(Tickets):
        def _after_write(self, session, row, action):
            if action is AuditAction.CREATED:
                assert not inspect(row).has_identity
                save(session, row, summary="Pending edit")

    with writer(engine) as session:
        key = Nested().create(session, Create()).id
    with Session(engine) as read:
        assert read.get(Ticket, key).summary == "Pending edit"


def test_even_an_equal_save_requires_recorded_history(engine):
    from terp.core import write_transaction
    from terp.core._commit_validation import UnvalidatedWriteError, commit_validation

    with writer(engine) as session:
        row = Tickets().create(session, Create())
        with (
            pytest.raises(UnvalidatedWriteError, match="Missing field lock history"),
            write_transaction(session),
        ):
            save(session, row, summary="Initial")
            journal = commit_validation._journal(session)
            next(change for change in journal.changes if change.operation == "save").locks.clear()


def test_quoted_unrelated_bulk_target_is_still_available(engine):
    from sqlalchemy import Column, Integer, MetaData, Table, insert
    from terp.core._internal.session_guard import allow_session_writes

    events = Table("event-log", MetaData(), Column("number", Integer))
    events.create(engine)
    with writer(engine) as session, allow_session_writes():
        session.execute(insert(events).values(number=1))
        session.commit()
    with Session(engine) as read:
        assert read.scalar(select(events.c.number)) == 1
