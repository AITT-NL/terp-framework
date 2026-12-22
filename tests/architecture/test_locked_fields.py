"""Private single-save tests on a synthetic model with its own mapper registry."""

from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal
from typing import ClassVar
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
from terp.core._transition_authority import TransitionAuthority
from terp.core.app import register_error_handlers
from terp.core.base_models import UtcDateTime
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
    timestamp: datetime | None = Field(default=None, sa_type=UtcDateTime())
    count: int = 0
    estimate: Decimal = Field(default=Decimal("3.00"), max_digits=8, decimal_places=2)
    phase: str = Field(default="open", max_length=16)
    summary: str = Field(default="Initial", max_length=80)
    hours: Decimal = Field(default=Decimal("3.00"), max_digits=15, decimal_places=2)
    rules: ClassVar[Rules] = Rules(lock(), FLOW)


class Create(BaseSchema):
    phase: str = "open"
    summary: str = "Initial"
    hours: Decimal = Decimal("3.00")


class Patch(BaseUpdateSchema):
    phase: str | None = None
    summary: str | None = None
    hours: Decimal | None = None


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


def test_the_record_names_the_lock_and_its_graph():
    record, graph = declared_rules(Ticket)
    assert (graph["id"], graph["kind"]) == (FLOW.id, "transitions")
    assert {key: record[key] for key in ("kind", "semanticsVersion", "reads", "writes", "dependencies", "body")} == {
        "kind": "locked_fields",
        "semanticsVersion": 1,
        "reads": ["hours", "phase", "summary"],
        "writes": [],
        "dependencies": {FLOW.id: graph["contentHash"]},
        "body": {"state": "phase", "editableIn": ["open"], "fields": ["hours", "summary"]},
    }
    assert sorted(record["columns"]) == record["reads"]


def test_another_graph_gives_the_lock_another_revision():
    """A new way back to an editable state changes when the fields can change."""

    def revision(flow):
        lock_first = _bind_rules(inspect(Ticket), Rules(lock(id="ticket.a"), flow))
        (bound,) = [b for b in lock_first if isinstance(b.rule, LockedFields)]
        return bound.record()["contentHash"]

    reopened = Transitions(FLOW.id, FLOW.column, initial=FLOW.initial, moves={**FLOW.moves, ("closed", "open"): None}, says=FLOW.says)
    assert revision(FLOW) == revision(FLOW) != revision(reopened)


def test_a_stored_row_neither_proves_nor_breaks_a_lock():
    plan = StoredRulePlan(Ticket)
    record, graph = declared_rules(Ticket)
    assert plan.unproven == {record["id"]: record["contentHash"]}
    assert plan.revisions == {graph["id"]: graph["contentHash"]}
    assert list(plan.check({"phase": "closed"})) == []
    assert list(plan.check({"phase": "unknown"})) == [(FLOW.id, [{"reason": "unknown_state"}])]


@pytest.mark.parametrize(
    "changes, said",
    [
        ({"state": ""}, "needs the name of its state column in state"),
        ({"state": "absent"}, "needs one Transitions on absent in the same Rules"),
        ({"editable_in": "open"}, 'needs editable_in as a set of states, such as {"draft"}'),
        ({"editable_in": ["open"]}, 'needs editable_in as a set of states, such as {"draft"}'),
        ({"editable_in": set()}, 'needs editable_in as a set of states, such as {"draft"}'),
        ({"editable_in": {"open", "new"}}, "names new in editable_in, and ticket.z-flow has no such state"),
        (
            {"editable_in": {FLOW.initial}.union(*FLOW.moves)},
            "locks nothing: its fields can change in every state",
        ),
        ({"fields": ()}, 'needs fields as a tuple of column names, such as ("note",)'),
        ({"fields": ("summary")}, 'needs fields as a tuple of column names, such as ("note",)'),
        ({"fields": ["summary"]}, 'needs fields as a tuple of column names, such as ("note",)'),
        ({"fields": ("phase",)}, "names a field twice, or its own state column, in fields"),
        ({"fields": ("summary", "summary")}, "names a field twice, or its own state column, in fields"),
        ({"fields": ("absent",)}, "names unknown column 'absent' on test_lock_ticket"),
        ({"fields": ("version",)}, "cannot lock version: the framework writes it"),
        (
            {"fields": ("timestamp",)},
            "cannot lock timestamp: a lock holds text, integer, decimal, date and boolean columns "
            "that refer to no other row",
        ),
    ],
)
def test_a_declaration_that_cannot_hold_says_what_to_write(changes, said):
    with pytest.raises(ValueError) as refusal:
        _bind_rules(inspect(Ticket), Rules(FLOW, lock(**changes)))
    assert str(refusal.value) == f"ticket.a-limit {said}"


def test_a_lock_leaves_the_columns_of_other_rules_alone():
    from terp.core import Derived, col

    moved = Transitions("ticket.other", "summary", initial="Initial", moves={}, says="Fixed.")
    calculated = Derived("ticket.result", "hours", col("estimate"), says="Hours.")
    for field, other in {"summary": moved, "hours": calculated}.items():
        with pytest.raises(ValueError, match=f"cannot lock {field}: another rule calculates or moves it"):
            _bind_rules(inspect(Ticket), Rules(FLOW, other, lock(fields=(field,))))


def test_a_lock_holds_plain_columns_of_its_own_table():
    from sqlalchemy import Column, ForeignKey, String

    class Renamed(TicketBase, table=True):
        __tablename__ = "test_lock_renamed"
        phase: str = "open"
        label: str = Field(sa_column=Column("other", String(20), nullable=False))
        parent: int = Field(sa_column=Column(ForeignKey("test_lock_ticket.count"), nullable=False))

    for field, said in {
        "label": "its own table has no column of that name",
        "parent": "a lock holds text, integer, decimal, date and boolean columns that refer to no other row",
    }.items():
        with pytest.raises(ValueError, match=f"ticket.a-limit cannot lock {field}: {said}"):
            _bind_rules(inspect(Renamed), Rules(FLOW, lock(fields=(field,))))


@pytest.mark.parametrize("change", [{"hours": "2.505"}, {"summary": None}])
def test_bad_protected_values_do_not_reach_the_database(client, change):
    original = client.post("/", json={}).json()
    url = "/" + original["id"]
    response = client.patch(url, json={"version": original["version"], **change})
    assert response.status_code == 400
    assert response.json()["details"][0]["code"] == "validation_failed"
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
    assert result.json()["detail"][0]["loc"] == ["body", "hours"]
    assert client.get(url).json() == ticket
    accepted = client.post("/", json={"hours": 12.5})
    assert accepted.status_code == 201
    assert Decimal(accepted.json()["hours"]) == Decimal("12.50")
    assert Create.model_validate_json('{"hours": 12.5}').hours == Decimal("12.50")
    assert client.patch(url, json={"version": 1, "hours": 3}).status_code == 200


def test_decimal_dto_must_prevent_loss_before_binding():
    class Lossy(BaseSchema):
        hours: float

    with pytest.raises(TypeError, match="decimal input"):

        class LossyService(BaseService[Ticket, Lossy, Patch]):
            model = Ticket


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
