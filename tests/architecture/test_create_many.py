"""Grouped inserts retain the service's write contract on both database engines."""

import inspect
import uuid
from decimal import Decimal
from typing import ClassVar

import pytest
from sqlalchemy import CheckConstraint, event
from sqlmodel import Field, SQLModel, create_engine, select

from terp.capabilities.audit import AuditEvent, persist_audit
from terp.core import (
    ActorStampedMixin, AuditAction, BaseSchema, BaseService, BaseTable, BaseUpdateSchema,
    ConflictError, OnDelete, OwnedMixin, PermissionDeniedError, Ref, RowAccess, bind_audit_actor,
    write_transaction,
)
from terp.core._internal.session_guard import (
    ReadOnlyRequestError, WriteGuardedSession, read_only_request,
)
from terp.core.audit import set_audit_sink
from terp.core.errors import AppError
from terp.core.rules import Derived, Invariant, Rules, col


class _Receipt(BaseTable, OwnedMixin, ActorStampedMixin, table=True):
    __tablename__ = "test_grouped_receipt"
    row_access: ClassVar[RowAccess] = RowAccess.owner()
    number: int = Field(unique=True)


class _Input(BaseSchema):
    number: int


class _Receipts(BaseService[_Receipt, _Input, BaseUpdateSchema]):
    model = _Receipt
    append_only = True


class _Line(BaseTable, OwnedMixin, table=True):
    """A row that can be refused in each way the database and the rules know."""

    __tablename__ = "test_grouped_line"
    __table_args__ = (CheckConstraint("number <> 13", name="ck_test_grouped_line_number"),)
    row_access: ClassVar[RowAccess] = RowAccess.owner()
    number: int = Field(unique=True)
    title: str
    price: Decimal = Field(default=Decimal(0), max_digits=6, decimal_places=2)
    fee: Decimal = Field(default=Decimal(0), max_digits=6, decimal_places=2)
    receipt_id: uuid.UUID | None = Ref(
        "test_grouped_receipt.id", on_delete=OnDelete.RESTRICT, default=None, nullable=True
    )
    rules: ClassVar[Rules] = Rules(
        Invariant("line.price", col("price") >= 0, says="A price is not negative."),
        Derived("line.fee", "fee", col("price"), says="The fee is the price."),
    )


class _LineInput(BaseSchema):
    number: int
    title: str | None = "a line"
    price: Decimal = Decimal(3)
    receipt_id: uuid.UUID | None = None


class _Lines(BaseService[_Line, _LineInput, BaseUpdateSchema]):
    model = _Line


@pytest.fixture
def session(terp_db_url):
    engine = create_engine(terp_db_url)
    SQLModel.metadata.create_all(engine, tables=[_Receipt.__table__, _Line.__table__, AuditEvent.__table__])
    set_audit_sink(persist_audit)
    try:
        with WriteGuardedSession(engine) as active, bind_audit_actor(uuid.uuid4()):
            yield active
    finally:
        engine.dispose()


def _items(*numbers):
    return [_Input(number=number) for number in numbers]


def test_grouped_inserts_share_flushes_and_commit_once(session):
    groups, commits, hooks = [], [], []

    class Receipts(_Receipts):
        def _after_write(self, session, entity, action):
            hooks.append((entity.number, action))

    @event.listens_for(session, "before_flush")
    def count_rows(session, *_):
        groups.append(sum(isinstance(row, _Receipt) for row in session.new))

    event.listen(session, "after_commit", lambda _: commits.append(True))
    actor = uuid.uuid4()
    with bind_audit_actor(actor):
        rows = Receipts().create_many(session, iter(_items(4, 3, 5, 1, 2)), batch_size=2)
        assert groups == [2, 2, 1] and commits == [True]
        assert [row.number for row in rows] == [4, 3, 5, 1, 2]
        assert hooks == [(row.number, AuditAction.CREATED) for row in rows]
        assert all(row.owner_id == row.created_by_id == actor for row in rows)
        audit = session.exec(select(AuditEvent)).all()
        assert len(audit) == len(rows)
        assert {(item.actor_id, item.target_id) for item in audit} == {(actor, str(row.id)) for row in rows}


def test_late_conflict_rolls_back_earlier_groups_and_their_audit(session):
    with pytest.raises(ConflictError):
        _Receipts().create_many(session, _items(1, 2, 3, 3), batch_size=2)
    assert not session.exec(select(_Receipt)).all()
    assert not session.exec(select(AuditEvent)).all()
    assert _Receipts().create_many(session, _items(1))[0].number == 1


def test_create_override_is_authoritative_even_when_the_caller_catches_its_refusal(session):
    class Restricted(_Receipts):
        def create(self, session, data):
            if data.number == 2:
                raise PermissionDeniedError()
            return super().create(session, data)

    with pytest.raises(PermissionDeniedError), write_transaction(session):
        _Receipts().create_many(session, _items(5, 6))
        with pytest.raises(PermissionDeniedError):
            Restricted().create_many(session, _items(1, 2))
    assert not session.exec(select(_Receipt)).all()
    assert not session.exec(select(AuditEvent)).all()


def test_save_takes_what_an_override_of_it_takes():
    """An option that an app's own `_save` does not know makes each type checker refuse it."""
    assert list(inspect.signature(BaseService._save).parameters) == ["self", "session", "entity", "action"]


def test_existing_save_override_keeps_its_signature_and_per_row_flush(session):
    class Custom(_Receipts):
        def _save(self, session, entity, action):
            entity.number += 10
            result = super()._save(session, entity, action)
            assert not session.new
            return result

    rows = Custom().create_many(session, _items(1, 2))
    assert [row.number for row in rows] == [11, 12]


def test_no_empty_commit_and_no_writes_from_a_read_only_route(session):
    with pytest.raises(ValueError, match="batch_size"):
        _Receipts().create_many(session, _items(1), batch_size=0)
    assert _Receipts().create_many(session, []) == []
    assert not session.in_transaction()
    existing = session.begin()
    assert _Receipts().create_many(session, iter(())) == []
    assert existing.is_active
    existing.rollback()
    with read_only_request(True), pytest.raises(ReadOnlyRequestError):
        _Receipts().create_many(session, _items(1, 2))


class _Undone(Exception):
    """Ends a unit of work and hands on what it had written."""


def _outcome(session, write):
    """What *write* stores, without what differs for each new row, or how it is refused."""
    try:
        with write_transaction(session):
            write()
            rows = session.exec(select(_Line).order_by(_Line.number)).all()
            trail = {item.target_id: item for item in session.exec(select(AuditEvent)).all()}
            assert len(trail) == len(rows)
            raise _Undone([
                (row.number, row.title, row.fee, row.owner_id, row.version, item.action, item.actor_id, item.rules)
                for row in rows
                for item in [trail[str(row.id)]]
            ])
    except _Undone as undone:
        return None, undone.args[0]
    except AppError as error:
        return error.code, (type(error), error.status_code, str(error), error.details, error.log_context)


@pytest.mark.parametrize(("fault", "refused"), [
    ({}, {}),
    ({"number": 3}, {"sqlite": "conflict", "postgresql": "conflict"}),
    ({"number": 13}, {"sqlite": "conflict", "postgresql": "conflict"}),
    ({"receipt_id": uuid.UUID(int=1)}, {"sqlite": "conflict", "postgresql": "conflict"}),
    ({"title": None}, {"sqlite": "required_value", "postgresql": "required_value"}),
    ({"title": "a\x00b"}, {"postgresql": "value_not_storable"}),
    ({"price": Decimal(-1)}, {"sqlite": "validation_failed", "postgresql": "validation_failed"}),
], ids=["none", "a value twice", "a check", "a missing row", "no value", "a zero character", "a rule"])
def test_a_group_is_kept_and_refused_as_its_rows_are_one_by_one(session, fault, refused):
    """The flush that is left out changes neither what is stored nor what is said."""
    items = [_LineInput(**({"number": number} | (fault if number == 4 else {}))) for number in range(1, 7)]
    single = _outcome(session, lambda: [_Lines().create(session, item) for item in items])
    grouped = _outcome(session, lambda: _Lines().create_many(session, items))
    assert single[0] == refused.get(session.get_bind().dialect.name)
    assert grouped == single
    assert not session.exec(select(_Line)).all()
