"""What a field lock takes for the row's values before a save, and where its refusal points."""

from decimal import Decimal
from typing import ClassVar

import pytest
from sqlalchemy import BigInteger, Column, String, inspect, update
from sqlmodel import Field, Session, select

from terp.core import (
    AuditAction,
    BaseSchema,
    BaseService,
    BaseUpdateSchema,
    ConflictError,
    Invariant,
    Rules,
    ValidationFailedError,
    col,
    write_transaction,
)
from terp.core._commit_validation import UnvalidatedWriteError, commit_validation
from tests.architecture.test_locked_fields import (
    FLOW,
    Create,
    Ticket,
    TicketBase,
    Tickets,
    client as client,
    engine as engine,
    lock,
    save,
    ticket_app,
    writer,
)


def ticket(session, **fields):
    row = Tickets().create(session, Create())
    return save(session, row, **fields) if fields else row


def save_after_a_query(session, row, **fields):
    """The query writes the assigned values before the service judges them."""
    for name, value in fields.items():
        setattr(row, name, value)
    assert session.exec(select(Ticket.id)).all()
    return Tickets()._save(session, row, AuditAction.UPDATED)


@pytest.mark.parametrize("fields", [{"summary": "Revised"}, {"phase": "fixed"}])
def test_a_query_before_the_save_refuses_nothing_the_lock_allows(engine, fields):
    with writer(engine) as session:
        row = ticket(session)
        save_after_a_query(session, row, **fields)
        key = row.id
    with Session(engine) as read:
        stored = read.get(Ticket, key)
        assert {name: getattr(stored, name) for name in fields} == fields


def test_a_query_between_two_saves_refuses_nothing_the_lock_allows(engine):
    with writer(engine) as session:
        row = ticket(session)
        with write_transaction(session):
            save(session, row, summary="First")
            save_after_a_query(session, row, summary="Second", hours=Decimal("4"))
            save_after_a_query(session, row, summary="Third")
        assert (row.summary, row.hours) == ("Third", Decimal("4"))


@pytest.mark.parametrize(
    "fields,place",
    [
        ({"summary": "Revised"}, "summary"),
        ({"phase": "open", "summary": "Revised"}, "summary"),
        ({"summary": "Revised", "hours": Decimal("4")}, "hours"),
    ],
)
def test_a_query_before_the_save_opens_nothing(engine, fields, place):
    with writer(engine) as session:
        row = ticket(session, phase="fixed")
        key = row.id
        with pytest.raises(ConflictError) as refusal:
            save_after_a_query(session, row, **fields)
        assert [(d.code, d.loc) for d in refusal.value.details] == [("ticket.a-limit", place)]
    with Session(engine) as read:
        stored = read.get(Ticket, key)
        assert (stored.phase, stored.summary) == ("fixed", "Initial")


def test_a_forged_state_proves_nothing_after_a_query(engine):
    from sqlalchemy.orm.attributes import set_committed_value

    with writer(engine) as session:
        row = ticket(session, phase="fixed")
        set_committed_value(row, "phase", "open")
        with pytest.raises(ConflictError):
            save_after_a_query(session, row, summary="Forged")


def test_an_intermediate_flush_is_no_save(engine):
    with writer(engine) as session:
        row = ticket(session)
        row.phase = "fixed"
        assert session.exec(select(Ticket.id)).all()
        row.phase = "open"
        save_after_a_query(session, row, summary="Revised")
        assert (row.phase, row.summary) == ("open", "Revised")


def test_a_flushed_change_needs_a_save_that_stays(engine):
    with writer(engine) as session:
        row = ticket(session)
        key = row.id
        with pytest.raises(UnvalidatedWriteError, match="ticket.a-limit"), write_transaction(session):
            row.summary = "Flushed by the savepoint"
            with session.begin_nested() as child:
                save(session, row)
                child.rollback()
    with Session(engine) as read:
        assert read.get(Ticket, key).summary == "Initial"


def test_a_save_in_a_savepoint_covers_the_change_flushed_before_it(engine):
    with writer(engine) as session:
        row = ticket(session)
        with write_transaction(session):
            row.summary = "Flushed by the savepoint"
            with session.begin_nested():
                save(session, row)
        assert row.summary == "Flushed by the savepoint"


def test_a_change_flushed_in_a_released_savepoint_is_still_judged(engine):
    """The database already holds the new value, so only the kept old value shows the edit."""
    with writer(engine) as session:
        row = ticket(session, phase="fixed")
        key = row.id
        with pytest.raises(ConflictError), write_transaction(session):
            with session.begin_nested():
                row.summary = "Slipped in"
                assert session.exec(select(Ticket.id)).all()
            save(session, row)
    with Session(engine) as read:
        assert read.get(Ticket, key).summary == "Initial"


@pytest.mark.parametrize("last", ["a change after its save", "a row of its own"])
def test_report_mode_still_refuses_what_no_save_covers(engine, last):
    with writer(engine, factory=Session) as session, commit_validation.pytest_mode("report"):
        row = ticket(session)
        with pytest.raises(UnvalidatedWriteError, match="ticket.a-limit"), write_transaction(session):
            save(session, row, summary="Saved")
            if last == "a row of its own":
                session.add(Ticket())
            else:
                row.summary = "Not saved"
            session.flush()
    with Session(engine) as read:
        assert read.exec(select(Ticket.summary)).all() == ["Initial"]


class Parcel(TicketBase, table=True):
    """Its locked columns can be left to the table's own defaults."""

    __tablename__ = "test_lock_parcel"
    phase: str = Field(sa_column=Column(String(16), default="open", nullable=False))
    note: str | None = None
    rules: ClassVar[Rules] = Rules(
        lock(id="parcel.lock", fields=("note",)),
        type(FLOW)("parcel.flow", "phase", initial="open", moves=FLOW.moves, says="Resolve first."),
    )


def test_a_row_inserted_with_only_defaults_needs_its_service_too(engine):
    Parcel.__table__.create(engine)
    with Session(engine) as session, commit_validation.pytest_mode("report"):
        session.add(inspect(Parcel).class_manager.new_instance())
        with pytest.raises(UnvalidatedWriteError, match="parcel.lock"):
            session.commit()
    with Session(engine) as read:
        assert read.exec(select(Parcel.id)).all() == []


@pytest.mark.parametrize("change", [{"summary": "Edited"}, {"phase": "fixed"}])
def test_a_row_created_again_starts_its_own_history(engine, change):
    with writer(engine) as session:
        row = ticket(session)
        key = row.id
        with write_transaction(session):
            save(session, row, **change)
            Tickets().delete(session, key)
            Tickets()._save(session, Ticket(id=key, summary="Again"), AuditAction.CREATED)
        assert session.get(Ticket, key).summary == "Again"
        with pytest.raises(ConflictError), write_transaction(session):
            Tickets().delete(session, key)
            again = Tickets()._save(session, Ticket(id=key), AuditAction.CREATED)
            save(session, again, phase="fixed")


def test_a_move_after_an_edit_is_refused_at_the_state(engine):
    with writer(engine) as session:
        row = ticket(session)
        with pytest.raises(ConflictError) as refusal, write_transaction(session):
            save(session, row, summary="Revised")
            save(session, row, phase="fixed")
        assert [d.loc for d in refusal.value.details] == ["phase"]


def test_the_form_field_that_was_refused_gets_the_sentence(client):
    row = client.post("/", json={}).json()
    url = "/" + row["id"]
    row = client.patch(url, json={"version": row["version"], "phase": "fixed"}).json()
    body = {"version": row["version"], "summary": "New secret", "hours": "3.00"}
    refused = client.patch(url, json=body)
    assert refused.status_code == 409
    assert refused.json()["details"] == [
        {"code": "ticket.a-limit", "loc": "summary", "msg": "Change estimates only on an open ticket."}
    ]
    assert "secret" not in refused.text


def test_an_unloaded_old_value_is_read_from_the_database(engine):
    from sqlalchemy.orm.attributes import flag_modified

    with writer(engine) as session:
        row = ticket(session, phase="fixed")
        _ = row.summary
        flag_modified(row, "summary")
        save(session, row)
        flag_modified(row, "summary")
        with pytest.raises(ConflictError):
            save(session, row, summary="Changed")


class Shipment(TicketBase, table=True):
    __tablename__ = "test_lock_shipment"
    phase: str = Field(default="open", max_length=16)
    note: str = Field(default="Initial", max_length=10)
    weight: int = Field(default=1, sa_type=BigInteger())
    amount: Decimal = Field(default=Decimal("3.00"), max_digits=8, decimal_places=2)
    other: int = 0
    rules: ClassVar[Rules] = Rules(
        lock(id="shipment.lock", fields=("note", "weight", "amount")),
        Invariant("shipment.amount", col("amount") >= 0, says="An amount is not negative."),
        type(FLOW)("shipment.flow", "phase", initial="open", moves=FLOW.moves, says="Resolve first."),
    )


class Shipments(BaseService[Shipment, BaseSchema, BaseUpdateSchema]):
    model = Shipment


@pytest.fixture
def shipments(engine):
    Shipment.__table__.create(engine)
    with writer(engine, app=ticket_app(Shipments)) as session:
        yield session


def store(engine, key, **values):
    """A value from before the lock, written by a migration."""
    with engine.begin() as connection:
        connection.execute(update(Shipment.__table__).where(Shipment.__table__.c.id == key).values(**values))


def test_an_old_value_beyond_the_limits_blocks_no_other_save(engine, shipments):
    service = Shipments()
    row = service.create(shipments, BaseSchema())
    store(engine, row.id, weight=2**60)
    shipments.expire_all()
    for change in ({"other": 1}, {"note": "Edited"}, {"phase": "fixed"}, {"phase": "open"}):
        for name, value in change.items():
            setattr(row, name, value)
        service._save(shipments, row, AuditAction.UPDATED)
    row.weight = 2**60 + 1
    with pytest.raises(ValidationFailedError) as refusal:
        service._save(shipments, row, AuditAction.UPDATED)
    assert [(d.loc, d.msg) for d in refusal.value.details] == [
        ("weight", "weight requires a whole number from -9007199254740991 to 9007199254740991.")
    ]


@pytest.mark.parametrize(
    "change,message",
    [
        ({"note": "Much too long"}, "note requires a text value of at most 10 characters."),
        ({"note": None}, "note needs a value."),
        ({"weight": "many"}, "weight requires a whole number from -9007199254740991 to 9007199254740991."),
        ({"amount": Decimal("3.001")}, "amount requires an exact decimal of precision 8 and scale 2. "
         "Received scale 3. Use round_to_column with an explicit mode."),
    ],
)
def test_a_value_its_column_cannot_hold_says_what_the_column_needs(shipments, change, message):
    service = Shipments()
    row = service.create(shipments, BaseSchema())
    ((name, value),) = change.items()
    setattr(row, name, value)
    with pytest.raises(ValidationFailedError) as refusal:
        service._save(shipments, row, AuditAction.UPDATED)
    (detail,) = refusal.value.details
    assert (detail.code, detail.loc) == ("validation_failed", name)  # Said once, also with an invariant
    assert detail.msg == message
    assert value is None or str(value) not in detail.msg
