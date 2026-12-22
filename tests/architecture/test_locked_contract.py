"""The framework decides every published field-lock case as the contracts say, on both databases.

``locked-fields.fixtures.json`` fixes what version 1 of a lock's meaning accepts. Each surface
becomes a table whose declared records equal the published ones, and each transaction runs
through its service. An owner accepted that meaning, so enforcement that decides a case
differently needs a new semantics version, never another outcome in that file.
"""

import json
from datetime import date
from decimal import Decimal
from typing import ClassVar
from uuid import uuid4

import pytest
from pydantic import ConfigDict
from sqlalchemy import insert
from sqlalchemy.orm import registry
from sqlmodel import Field, Session, create_engine
from terp_spec import spec_dir

from terp.core import (
    AuditAction,
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    ConflictError,
    LockedFields,
    Rules,
    Transitions,
    ValidationFailedError,
    declared_rules,
    write_transaction,
)
from tests.architecture.test_locked_fields import ticket_app, writer

CASES = json.loads((spec_dir() / "locked-fields.fixtures.json").read_text(encoding="utf-8"))
SURFACES = sorted({tuple(case["rules"]) for case in CASES["decisions"]})


#: A case names the values that are saved. An input schema trims text before the save.
AS_SAVED = ConfigDict(str_strip_whitespace=False)


class Create(BaseSchema):
    model_config = AS_SAVED
    delivery: str
    note: str | None = None
    remark: str | None
    amount: Decimal
    seats: int
    confirmed: bool
    due: date | None = None


class Stored(Create):
    status: str


class Patch(BaseUpdateSchema):
    model_config = AS_SAVED
    status: str | None = None
    delivery: str | None = None
    note: str | None = None
    remark: str | None = None
    amount: Decimal | None = None
    seats: int | None = None
    confirmed: bool | None = None
    due: date | None = None


def declaration(record):
    """What an author writes to get this published record."""
    body, words = record["body"], {"says": record["says"], "source": record.get("source")}
    if record["kind"] == "locked_fields":
        return LockedFields(record["id"], body["state"], set(body["editableIn"]), tuple(body["fields"]), **words)
    moves = {(move["from"], move["to"]): None for move in body["moves"]}
    return Transitions(record["id"], body["column"], initial=body["initial"], moves=moves, **words)


def service(records):
    initial = {r["body"]["column"]: r["body"]["initial"] for r in records if r["kind"] == "transitions"}

    class LocalBase(BaseTable, registry=registry()):
        pass

    class Booking(LocalBase, table=True):
        __tablename__ = "booking"
        status: str = initial["status"]
        delivery: str
        note: str | None
        remark: str | None
        amount: Decimal = Field(max_digits=12, decimal_places=2)
        seats: int
        confirmed: bool
        due: date | None
        rules: ClassVar[Rules] = Rules(*map(declaration, records))

    class Bookings(BaseService[Booking, Create, Patch]):
        model = Booking

    return Bookings()


def run(session, bookings, key, steps, saved):
    for step in steps:
        if "refusedBy" in step:  # The program catches this refusal, and goes on.
            with pytest.raises(ConflictError) as refusal:
                if "savepoint" in step:
                    with session.begin_nested():
                        run(session, bookings, key, step["savepoint"], saved)
                else:
                    run(session, bookings, key, [{"update": step["update"]}], saved)
            assert refusal.value.details[0].code == step["refusedBy"]
            session.refresh(session.get(bookings.model, key))
            continue
        if "savepoint" in step:
            with session.begin_nested() as savepoint:
                run(session, bookings, key, step["savepoint"], saved)
                if not step["released"]:
                    savepoint.rollback()
            continue
        if "delete" in step:
            bookings.delete(session, key)
        elif "create" in step:
            row = bookings.model(id=key, **Create(**step["create"]).model_dump())
            bookings._save(session, row, AuditAction.CREATED)
        else:
            version = bookings.get(session, key).version
            bookings.update(session, key, Patch(version=version, **step["update"]))
        saved.append(step)


def decided(engine, bookings, case):
    """What refused the transaction, how many saves were accepted, and the row that is left."""
    model, key, saved, refused = bookings.model, uuid4(), [], None
    if case["stored"] is not None:
        with engine.begin() as connection:
            connection.execute(insert(model.__table__).values(id=key, **Stored(**case["stored"]).model_dump()))
    with writer(engine, app=ticket_app(type(bookings))) as session:
        try:
            with write_transaction(session):
                run(session, bookings, key, case["steps"], saved)
        except (ConflictError, ValidationFailedError) as refusal:
            refused = refusal.details[0].code
    with Session(engine) as read:
        row = read.get(model, key)
        return refused, len(saved), row and {name: getattr(row, name) for name in Stored.model_fields}


def published(case, initial):
    """The same three, from the case alone."""

    def left(steps, row):
        for step in steps:
            if "savepoint" in step:
                row = left(step["savepoint"], row) if step["released"] else row
            else:
                row = None if "delete" in step else {**(row or initial), **step.get("create", step.get("update"))}
        return row

    def count(steps):
        return sum(
            count(step["savepoint"]) - ("refusedBy" in step) if "savepoint" in step else "refusedBy" not in step
            for step in steps
        )

    def ignored(steps):
        return any(ignored(step["savepoint"]) if "savepoint" in step else "refusedBy" in step for step in steps)

    accepted, invalid = case["outcome"] == "accepted", case["outcome"] == "invalid"
    row = left(case["steps"], case["stored"]) if accepted else case["stored"]
    saved = count(case["steps"]) - (not accepted and not ignored(case["steps"]))
    refused = ValidationFailedError.code if invalid else case.get("refusedBy")
    return refused, saved, row and Stored(**row).model_dump()


@pytest.mark.parametrize("names", SURFACES, ids=" and ".join)
def test_the_service_decides_each_case_as_published(terp_db_url, terp_validate_writes, names):
    records = [CASES["rules"][name] for name in names]
    bookings = service(records)
    assert declared_rules(bookings.model) == sorted(records, key=lambda record: record["id"])
    cases = [case for case in CASES["decisions"] if tuple(case["rules"]) == names]
    engine = create_engine(terp_db_url)
    try:
        bookings.model.__table__.create(engine)
        found = {case["name"]: decided(engine, bookings, case) for case in cases}
    finally:
        engine.dispose()
    initial = {"status": bookings.model.model_fields["status"].default}
    assert found == {case["name"]: published(case, initial) for case in cases}
