"""Field locks preserve existing authority boundaries and compare typed values."""

from datetime import date, datetime
from dataclasses import replace
from decimal import Decimal
from typing import Annotated, ClassVar
from uuid import uuid4

import pytest
from sqlalchemy import inspect, text, union, union_all
from sqlmodel import Field, Session, select

from terp.core import (
    EDITOR,
    AuditAction,
    BaseSchema,
    BaseService,
    BaseUpdateSchema,
    ConflictError,
    JobCatalog,
    JobDefinition,
    JobEnvelope,
    ModuleSpec,
    Permission,
    PermissionModel,
    Policy,
    Rules,
    ValidationFailedError,
    bind_audit_actor,
    write_transaction,
)
from terp.core._internal.job_runtime import run_job
from terp.core._internal.session_guard import (
    UnauditedWriteError,
    WriteGuardedSession,
    allow_session_writes,
)
from terp.core._rule_locks import exact_decimal_input
from terp.core._transition_authority import TransitionAuthority
from terp.core.jobs import configure_jobs
from terp.core.rules import _bind_rules

from .test_locked_fields import (
    FLOW,
    Create,
    Ticket,
    TicketBase,
    Tickets,
    client,
    engine,
    lock,
    save,
    ticket_app,
    writer,
)

__all__ = ["client", "engine"]


def test_seed_can_create_and_edit_an_open_row(engine):
    with WriteGuardedSession(engine) as session, bind_audit_actor(uuid4()):
        row = Tickets().create(session, Create())
        save(session, row, summary="Seeded")
    with Session(engine) as reader:
        assert reader.exec(select(Ticket)).one().summary == "Seeded"


def test_job_can_edit_an_open_row(engine):
    with writer(engine) as session:
        key = Tickets().create(session, Create()).id

    def revise(ctx, payload):
        row = Tickets().get(ctx.session, key)
        save(ctx.session, row, summary=payload.summary)
        Tickets().create(ctx.session, Create(summary="Follow-up"))

    job = JobDefinition(name="ticket.revise", payload_schema=Create, handler=revise)
    configure_jobs(JobCatalog([job]))
    run_job(
        JobEnvelope(name=job.name, payload={"summary": "Revised"}, actor_id=uuid4()),
        session_factory=lambda: WriteGuardedSession(engine),
    )
    with Session(engine) as reader:
        assert set(reader.exec(select(Ticket.summary))) == {"Revised", "Follow-up"}


def test_cross_module_service_does_not_require_the_target_route_grant(engine):
    grant = Permission("ticket.edit", EDITOR)
    owner = ModuleSpec(
        name="ticket",
        services=(Tickets,),
        policy=Policy(write=grant),
        permissions=(grant,),
    )
    app = ticket_app()
    app.state.terp_transition_authority = TransitionAuthority(
        {Ticket: owner}, PermissionModel(permissions=(grant,)), lambda *_: False, None
    )
    with writer(engine, app=app) as session, write_transaction(session):
        row = Tickets().create(session, Create())
        save(session, row, summary="Raised by another service")
    with Session(engine) as reader:
        assert reader.exec(select(Ticket)).one().summary == "Raised by another service"


class Booking(TicketBase, table=True):
    __tablename__ = "test_lock_booking"
    phase: str = "open"
    promised: date | None = None
    seats: int = 1
    confirmed: bool = False
    rules: ClassVar[Rules] = Rules(
        replace(FLOW, id="booking.flow"),
        lock(id="booking.lock", fields=("promised", "seats", "confirmed")),
    )


class Bookings(BaseService[Booking, BaseSchema, BaseUpdateSchema]):
    model = Booking


@pytest.mark.parametrize(
    "name,value", [("promised", None), ("seats", 1), ("confirmed", False)]
)
def test_scalar_changes_need_a_separate_open_transaction(engine, name, value):
    Booking.__table__.create(engine)
    service = Bookings()
    with writer(engine) as session:
        row = service.create(session, BaseSchema())
        row.promised, row.seats, row.confirmed = date(2030, 4, 5), 2, True
        service._save(session, row, AuditAction.UPDATED)
        row.phase = "fixed"
        service._save(session, row, AuditAction.UPDATED)
        session.refresh(row)
        before = getattr(row, name)
        setattr(row, name, before)
        service._save(session, row, AuditAction.UPDATED)
        setattr(row, name, value)
        with pytest.raises(ConflictError):
            service._save(session, row, AuditAction.UPDATED)
        assert getattr(row, name) == before


@pytest.mark.parametrize(
    "name,value",
    [
        ("promised", datetime(2030, 1, 1)),
        ("seats", True),
        ("seats", 2**31),
        ("confirmed", 1),
    ],
)
def test_scalar_types_are_checked_before_database_coercion(engine, name, value):
    Booking.__table__.create(engine)
    with writer(engine) as session:
        row = Bookings().create(session, BaseSchema())
        setattr(row, name, value)
        with pytest.raises(ValidationFailedError):
            Bookings()._save(session, row, AuditAction.UPDATED)


def test_decimal_boundaries_and_schema(client):
    schemas = client.get("/openapi.json").json()["components"]["schemas"]
    choices = schemas["Create"]["properties"]["hours"]["anyOf"]
    assert {choice["type"] for choice in choices} == {"number", "string"}
    accepted = client.post("/", json={"hours": 9999999999999.99})
    assert accepted.status_code == 201
    assert Decimal(accepted.json()["hours"]) == Decimal("9999999999999.99")
    url = "/" + accepted.json()["id"]
    assert client.patch(url, json={"version": 1, "hours": 12.5}).status_code == 200
    assert Decimal(client.get(url).json()["hours"]) == Decimal("12.50")
    assert client.post("/", json={"hours": 10000000000000.01}).status_code == 422
    headers = {"content-type": "application/json"}
    assert (
        client.post("/", headers=headers, content='{"hours":1e-500}').status_code == 422
    )
    assert (
        client.post(
            "/", headers=headers, content='{"hours":3.0000000000000001}'
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/", headers=headers, content='{"hours":3.0000000000000000}'
        ).status_code
        == 201
    )
    assert client.post("/", json=[]).status_code == 422
    assert client.post("/").status_code == 422


def test_wide_decimal_input_is_explicit_and_the_storage_limit_still_applies():
    class Strict(BaseSchema):
        amount: Annotated[Decimal, exact_decimal_input]

    assert Strict.model_validate_json(
        '{"amount":"1234567890123456.01"}'
    ).amount == Decimal("1234567890123456.01")
    assert Strict.model_validate_json('{"amount":7}').amount == 7
    with pytest.raises(ValueError, match="text or an integer"):
        Strict.model_validate_json('{"amount":12.5}')
    choices = Strict.model_json_schema()["properties"]["amount"]["anyOf"]
    assert {choice["type"] for choice in choices} == {"integer", "string"}

    class Wide(TicketBase, table=True):
        __tablename__ = "test_lock_wide"
        phase: str = "open"
        amount: Decimal = Field(max_digits=18, decimal_places=2)

    with pytest.raises(ValueError, match="precision 1–15"):
        _bind_rules(inspect(Wide), Rules(FLOW, lock(fields=("amount",))))


def test_compound_reads_and_opaque_sql_in_a_write_scope(engine):
    with writer(engine) as session, allow_session_writes():
        key = Tickets().create(session, Create()).id
        ids = select(Ticket.id)
        assert session.execute(union(ids, ids)).scalars().all() == [key]
        assert session.execute(union_all(ids, ids)).scalars().all() == [key, key]
        if engine.dialect.name == "postgresql":
            limited = union_all(ids.limit(1), ids.limit(1))
            assert session.execute(limited).scalars().all() == [key, key]
        with pytest.raises(UnauditedWriteError, match="Raw SQL"):
            session.execute(text("SELECT 1"))


def test_compound_read_with_a_write_cte_is_refused(engine):
    with writer(engine) as session, allow_session_writes():
        ids = select(Ticket.id)
        change = Ticket.__table__.update().values(summary="Bulk").cte()
        with pytest.raises(UnauditedWriteError, match="Bulk writes"):
            session.execute(union_all(ids.add_cte(change), ids))
