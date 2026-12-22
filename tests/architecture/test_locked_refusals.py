"""Which refusal answers a save that several things refuse, and what an ignored refusal does.

The contracts say both of a field lock (``docs/business-rules.md``, points 1, 5 and 6). Their
published cases cannot show a missing permission or a calculation, so this table has both.
"""

from decimal import Decimal
from typing import ClassVar

import pytest
from sqlalchemy.orm import registry
from sqlmodel import Field, Session, create_engine

from terp.core import (
    EDITOR,
    AppError,
    AuditAction,
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    Derived,
    LockedFields,
    Permission,
    Rules,
    Transitions,
    col,
    write_transaction,
)
from tests.architecture.test_locked_fields import ticket_app, writer

MOVES = {
    ("draft", "agreed"): None,
    ("agreed", "draft"): None,
    ("agreed", "ordered"): Permission("jobs.order", EDITOR),
}


class JobBase(BaseTable, registry=registry()):
    pass


class Job(JobBase, table=True):
    __tablename__ = "test_lock_refusal_job"
    status: str = Field(default="draft", max_length=16)
    price: Decimal = Field(default=Decimal("5.00"), max_digits=6, decimal_places=2)
    note: str = Field(default="first", max_length=16)
    cost: Decimal = Field(default=Decimal("3.00"), max_digits=8, decimal_places=2)
    fee: Decimal = Field(default=Decimal("1.00"), max_digits=8, decimal_places=2)
    margin: Decimal = Field(default=Decimal("2.00"), max_digits=6, decimal_places=2)
    place: str = Field(default="here", max_length=16)
    rules: ClassVar[Rules] = Rules(
        LockedFields("job.a-price", "status", {"draft"}, ("price",), says="Change the price on a draft."),
        LockedFields("job.b-note", "status", {"draft"}, ("note",), says="Change the note on a draft."),
        Derived("job.margin", "margin", col("cost") - col("fee"), says="The margin is the cost less the fee."),
        Transitions("job.flow", "status", initial="draft", moves=MOVES, says="Agree on a job before ordering it."),
    )


class Create(BaseSchema):
    note: str = "first"


class Patch(BaseUpdateSchema):
    note: str | None = None


class Jobs(BaseService[Job, Create, Patch]):
    model = Job


APP = ticket_app(Jobs)
TOO_FINE, TOO_LARGE = {"price": Decimal("5.001")}, {"cost": Decimal("20000.00")}
NOTE, UNDECLARED, UNGRANTED = {"note": "second"}, {"status": "closed"}, {"status": "ordered"}


def save(session, key, fields):
    row = session.get(Job, key)
    for name, value in fields.items():
        setattr(row, name, value)
    return Jobs()._save(session, row, AuditAction.UPDATED)


def answer(refusal):
    (detail,) = refusal.value.details
    return detail.code, detail.loc


@pytest.fixture
def engine(terp_db_url, terp_validate_writes):
    database = create_engine(terp_db_url)
    try:
        Job.__table__.create(database)
        yield database
    finally:
        database.dispose()


@pytest.fixture
def agreed(engine):
    """A row whose price and note are locked."""
    with writer(engine, app=APP) as session:
        key = Jobs().create(session, Create()).id
        save(session, key, {"status": "agreed"})
        return key


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        (TOO_FINE, ("validation_failed", "price")),
        (TOO_FINE | NOTE, ("job.b-note", "note")),
        (TOO_LARGE | NOTE, ("validation_failed", "margin")),
        (UNDECLARED | NOTE, ("job.flow", "status")),
        (UNGRANTED | NOTE, ("job.flow", "status")),
    ],
    ids=[
        "a lock does not judge a value that its column cannot hold",
        "another lock still refuses that save",
        "a calculated value that does not fit answers before a lock",
        "an undeclared move answers before a lock",
        "a missing permission answers before a lock",
    ],
)
def test_the_refusal_that_answers(engine, agreed, fields, expected):
    with writer(engine, app=APP) as session, pytest.raises(AppError) as refusal:
        save(session, agreed, fields)
    assert answer(refusal) == expected


@pytest.mark.parametrize("ends", ["nothing around it", "a released savepoint", "a savepoint that is rolled back"])
@pytest.mark.parametrize(
    "fields",
    [NOTE, TOO_FINE, TOO_LARGE, UNDECLARED, UNGRANTED],
    ids=["a lock", "a value that does not fit", "a calculated value that does not fit", "an undeclared move", "a missing permission"],
)
def test_an_ignored_refusal_refuses_the_transaction(engine, agreed, fields, ends):
    """Also work on another row goes, unless the savepoint around the refused save is rolled back."""
    with writer(engine, app=APP) as session:
        other = Jobs().create(session, Create()).id
    ended = None
    with writer(engine, app=APP) as session:
        try:
            with write_transaction(session):
                save(session, other, {"place": "before"})
                savepoint = None if ends == "nothing around it" else session.begin_nested()
                with pytest.raises(AppError) as refusal:
                    save(session, agreed, fields)
                if ends == "a savepoint that is rolled back":
                    savepoint.rollback()
                else:
                    session.refresh(session.get(Job, agreed))
                    if savepoint is not None:
                        savepoint.commit()
                save(session, other, {"place": "after"})
        except AppError as error:
            ended = error
    with Session(engine) as session:
        place = session.get(Job, other).place
    if ends == "a savepoint that is rolled back":
        assert (ended, place) == (None, "after")
    else:
        assert ended is refusal.value and place == "here"
