"""A removal removes the row that was checked, or it is refused as out of date (ADR 0254).

A service reads a row, raises if the row may not go, and then calls ``super().delete``. The
session does not keep a row that nobody holds, so the removal reads it again. Another person
can save the row between those two reads. Here that save lands exactly there, from a session
of its own: the services below call ``between`` after their check, and no test waits or sleeps.
"""

from __future__ import annotations

import tracemalloc
import uuid
import weakref
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from itertools import cycle, islice

import pytest
from sqlalchemy import Engine, insert, update
from sqlmodel import Field, Session, create_engine, select

from terp.core import (
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    ConflictError,
    OnDelete,
    Ref,
    SoftDeleteMixin,
    StaleDataError,
    write_transaction,
)
from terp.core._checked_versions import _Versions
from terp.core.audit import AuditAction


class _Bill(BaseTable, table=True):
    __tablename__ = "_checked_bill"
    status: str = Field(default="open", max_length=10)


class _Tool(BaseTable, SoftDeleteMixin, table=True):
    __tablename__ = "_checked_tool"
    status: str = Field(default="open", max_length=10)


class _Payment(BaseTable, table=True):
    __tablename__ = "_checked_payment"
    bill_id: uuid.UUID = Ref("_checked_bill.id", on_delete=OnDelete.RESTRICT)


class _Create(BaseSchema):
    status: str = Field(default="open", max_length=10)


class _Update(BaseUpdateSchema):
    status: str | None = Field(default=None, max_length=10)


class _PaymentCreate(BaseSchema):
    bill_id: uuid.UUID


def _nothing() -> None:
    """Nobody else saves the row between the check and the write."""


class _Checking(BaseService):
    """Refuses to remove or change a paid row, and keeps no reference to the row it checked."""

    def __init__(self, between: Callable[[], object] = _nothing, read: str = "get") -> None:
        self.between = between
        self.read = read

    def check(self, session: Session, key: uuid.UUID) -> None:
        if getattr(self, self.read)(session, key).status == "paid":
            raise ConflictError("A paid row stays.")

    def delete(self, session: Session, entity_id: uuid.UUID) -> None:
        self.check(session, entity_id)
        self.between()
        super().delete(session, entity_id)

    def change(self, session: Session, key: uuid.UUID, status: str) -> None:
        self.check(session, key)
        self.between()
        self.update(session, key, _Update(version=self.get(session, key).version, status=status))


class _Bills(_Checking):
    model = _Bill


class _Tools(_Checking):
    model = _Tool


class _Payments(BaseService):
    model = _Payment


removed_or_stamped = pytest.mark.parametrize("service", [_Bills, _Tools], ids=["removed", "stamped"])


def _open(url: str) -> Iterator[Engine]:
    engine = create_engine(url)
    try:
        for model in (_Bill, _Tool, _Payment):
            model.__table__.create(engine)
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def engine(terp_db_url: str) -> Iterator[Engine]:
    yield from _open(terp_db_url)


@pytest.fixture
def postgres(terp_pg_url: str) -> Iterator[Engine]:
    yield from _open(terp_pg_url)


def _new(engine: Engine, service: type[_Checking] = _Bills) -> uuid.UUID:
    with Session(engine) as session:
        return service().create(session, _Create()).id


def _save(engine: Engine, key: uuid.UUID, status: str, service: type[_Checking] = _Bills) -> None:
    """Somebody else saves the row: a session and a transaction of their own, in a thread."""

    def save() -> None:
        with Session(engine) as session:
            row = service().get(session, key)
            row.status = status
            service()._save(session, row, AuditAction.UPDATED)

    with ThreadPoolExecutor(1) as other:
        other.submit(save).result()


def _stored(engine: Engine, key: uuid.UUID, service: type[_Checking] = _Bills) -> str | None:
    with Session(engine) as session:
        row = service().find(session, key)
        return row and row.status


def _refusal(write: Callable[..., object], *args: object) -> StaleDataError | None:
    """The refusal of a write that nobody else came in between of, which must be None."""
    try:
        write(*args)
    except StaleDataError as refusal:
        return refusal
    return None


# -- somebody else saves the row between the check and the write ----------------------------


@removed_or_stamped
@pytest.mark.parametrize("read", ["get", "find"])
def test_a_row_saved_after_the_check_is_not_removed(engine, service, read) -> None:
    key = _new(engine, service)
    late = service(between=lambda: _save(engine, key, "paid", service), read=read)
    with Session(engine) as session, pytest.raises(StaleDataError) as refusal:
        late.delete(session, key)
    assert (refusal.value.status_code, refusal.value.code) == (409, "stale_data")
    assert _stored(engine, key, service) == "paid"


def test_a_change_with_a_version_read_after_the_check_is_refused(engine) -> None:
    key = _new(engine)
    late = _Bills(between=lambda: _save(engine, key, "paid"))
    with Session(engine) as session, pytest.raises(StaleDataError):
        late.change(session, key, "void")
    assert _stored(engine, key) == "paid"


def test_the_first_check_counts_when_the_row_is_read_again_before_the_removal(engine) -> None:
    key, bills = _new(engine), _Bills()
    with Session(engine) as session:
        bills.check(session, key)
        _save(engine, key, "paid")
        assert bills.get(session, key).status == "paid"  # read again, and not for the check
        with pytest.raises(StaleDataError):
            BaseService.delete(bills, session, key)
    assert _stored(engine, key) == "paid"


def test_the_check_counts_after_thousands_of_other_reads(engine) -> None:
    key, bills = _new(engine), _Bills()
    others = [uuid.uuid4() for _ in range(2_500)]
    with Session(engine) as session:
        session.execute(insert(_Bill), [{"id": other} for other in others])
        session.commit()
        bills.check(session, key)
        for other in others:
            bills.check(session, other)
        _save(engine, key, "paid")
        _save(engine, others[1_000], "paid")
        for late in (key, others[1_000]):
            with pytest.raises(StaleDataError):
                BaseService.delete(bills, session, late)
        BaseService.delete(bills, session, others[1_001])
    assert _stored(engine, key) == "paid"


def test_a_refusal_lets_the_same_unit_check_the_new_row_and_go_on(engine) -> None:
    key, saves = _new(engine), iter(["sent"])
    late = _Bills(between=lambda: [_save(engine, key, status) for status in saves])
    with Session(engine) as session:
        with pytest.raises(StaleDataError):
            late.delete(session, key)
        late.delete(session, key)
    assert _stored(engine, key) is None


def test_a_refused_change_lets_the_same_unit_read_the_new_version_and_go_on(engine) -> None:
    key, bills = _new(engine), _Bills()
    with Session(engine) as session:
        seen = bills.get(session, key).version
        _save(engine, key, "sent")
        with pytest.raises(StaleDataError):
            bills.update(session, key, _Update(version=seen, status="void"))
        assert _refusal(bills.change, session, key, "void") is None
    assert _stored(engine, key) == "void"


def test_a_save_by_the_unit_itself_does_not_hide_the_one_that_came_before_it(engine) -> None:
    key, bills = _new(engine), _Bills()
    with Session(engine) as session, pytest.raises(StaleDataError), write_transaction(session):
        bills.check(session, key)
        _save(engine, key, "paid")
        row = bills.get(session, key)
        row.status = "sent"
        bills._save(session, row, AuditAction.UPDATED)
        BaseService.delete(bills, session, key)
    assert _stored(engine, key) == "paid"


# -- what the unit of work did itself is no reason to refuse ---------------------------------


@removed_or_stamped
def test_a_unit_removes_the_row_it_changed_itself(engine, service) -> None:
    key, rows = _new(engine, service), service()
    with Session(engine) as session, write_transaction(session):
        rows.check(session, key)
        rows.change(session, key, "sent")
        rows.change(session, key, "late")
        rows.delete(session, key)
    assert _stored(engine, key, service) is None


@removed_or_stamped
def test_a_change_that_the_removal_writes_first_is_the_units_own(engine, service) -> None:
    """The change waits on the row until the removal reads that row, which saves it first."""
    key, rows = _new(engine, service), service()
    with Session(engine) as session:
        row = rows.get(session, key)
        row.status = "void"
        assert _refusal(BaseService.delete, rows, session, key) is None
    assert _stored(engine, key, service) is None


@pytest.mark.parametrize("in_one_flush", [False, True], ids=["removed first", "in one flush"])
def test_a_row_that_the_unit_removes_and_creates_again_is_its_own(engine, in_one_flush) -> None:
    key, bills = _new(engine), _Bills()
    with Session(engine) as session, write_transaction(session):
        bills.change(session, key, "sent")
        if in_one_flush:
            session.delete(bills.get(session, key))
        else:
            bills.delete(session, key)
        bills._save(session, _Bill(id=key), AuditAction.CREATED)
        assert _refusal(bills.change, session, key, "late") is None
        bills.delete(session, key)
    assert _stored(engine, key) is None


def test_a_row_created_again_in_a_rolled_back_savepoint_is_the_old_one_again(engine) -> None:
    key, bills = _new(engine), _Bills()
    with Session(engine) as session, write_transaction(session):
        bills.change(session, key, "sent")
        with pytest.raises(LookupError), session.begin_nested():
            bills.delete(session, key)
            bills._save(session, _Bill(id=key), AuditAction.CREATED)
            raise LookupError
        assert _refusal(bills.delete, session, key) is None
    assert _stored(engine, key) is None


@pytest.mark.parametrize("read_first", [True, False], ids=["checked first", "first read inside"])
def test_a_rolled_back_savepoint_takes_its_own_change_back(engine, read_first) -> None:
    key, bills = _new(engine), _Bills()
    with Session(engine) as session, write_transaction(session):
        if read_first:
            bills.check(session, key)
        with pytest.raises(LookupError), session.begin_nested():
            row = session.exec(bills.base_query()).one()
            row.status = "sent"
            bills._save(session, row, AuditAction.UPDATED)
            del row
            bills.check(session, key)
            raise LookupError
        bills.delete(session, key)
    assert _stored(engine, key) is None


def test_a_save_by_somebody_else_after_a_rolled_back_savepoint_is_seen(postgres) -> None:
    """The rolled-back change had the same version number as the one that then arrives."""
    key, bills = _new(postgres), _Bills()
    with Session(postgres) as session, pytest.raises(StaleDataError), write_transaction(session):
        with pytest.raises(LookupError), session.begin_nested():
            bills.change(session, key, "sent")
            raise LookupError
        _save(postgres, key, "paid")
        BaseService.delete(bills, session, key)
    assert _stored(postgres, key) == "paid"


@pytest.mark.parametrize("change", [False, True], ids=["removal", "change"])
def test_a_held_row_that_the_write_itself_loads_again_was_not_checked(engine, change) -> None:
    key, bills = _new(engine), _Bills()
    with Session(engine) as session:
        row = bills.get(session, key)
        newer = _Update(version=row.version + 1, status="void")  # from a client that saw the later save
        session.expire(row)
        _save(engine, key, "paid")
        with pytest.raises(StaleDataError):
            if change:
                bills.update(session, key, newer)
            else:
                BaseService.delete(bills, session, key)
    assert _stored(engine, key) == "paid"


@pytest.mark.parametrize("again", ["refresh", "expire", "expire and get", "populate_existing"])
def test_a_row_the_app_holds_and_asks_for_again_counts_as_read_again(engine, again) -> None:
    key, other, bills = _new(engine), _new(engine), _Bills()
    with Session(engine) as session:
        row = bills.get(session, key)
        with pytest.raises(StaleDataError):
            bills.update(session, other, _Update(version=0))  # what a write loads itself ends with that write
        _save(engine, key, "sent")
        if again == "refresh":
            session.refresh(row)
        elif again.startswith("expire"):
            session.expire(row)
            assert again == "expire" or bills.get(session, key) is row
        else:
            session.exec(select(_Bill).execution_options(populate_existing=True)).all()
        assert row.status == "sent"
        BaseService.delete(bills, session, key)
    assert _stored(engine, key) is None


def test_reloading_one_other_column_does_not_count_as_reading_the_row_again(engine) -> None:
    key, bills = _new(engine), _Bills()
    with Session(engine) as session:
        bills.check(session, key)
        _save(engine, key, "paid")
        row = session.exec(select(_Bill)).one()
        session.refresh(row, ["created_at"])
        with pytest.raises(StaleDataError):
            BaseService.delete(bills, session, key)
    assert _stored(engine, key) == "paid"


@pytest.mark.parametrize("end", ["commit", "rollback"])
def test_the_end_of_the_transaction_ends_what_was_read(engine, end) -> None:
    key, bills = _new(engine), _Bills()
    with Session(engine) as session:
        bills.check(session, key)
        getattr(session, end)()
        _save(engine, key, "sent")
        BaseService.delete(bills, session, key)
    assert _stored(engine, key) is None


def test_a_bulk_statement_of_the_unit_itself_is_no_reason_to_refuse(engine) -> None:
    key, bills = _new(engine), _Bills()
    with Session(engine) as session:
        bills.check(session, key)
        session.execute(update(_Bill).values(status="sent"))
        BaseService.delete(bills, session, key)
    assert _stored(engine, key) is None


# -- the reads that do not count, and what is kept of the ones that do ------------------------


@pytest.mark.parametrize("again", [False, True], ids=["read once", "loaded again"])
def test_a_row_read_in_a_list_does_not_count(engine, again) -> None:
    key, other, bills = _new(engine), _new(engine), _Bills()
    with Session(engine) as session:
        bills.check(session, other)
        rows, total = bills.list(session, skip=0, limit=10)
        assert total == 2
        for row in rows if again else ():
            session.refresh(row)
            del row
        del rows
        _save(engine, key, "sent")
        BaseService.delete(bills, session, key)
    assert _stored(engine, key) is None


def test_a_row_from_a_list_counts_while_the_app_holds_it(engine) -> None:
    key, bills = _new(engine), _Bills()
    with Session(engine) as session:
        held, _total = bills.list(session, skip=0, limit=10)
        _save(engine, key, "paid")
        with pytest.raises(StaleDataError):
            BaseService.delete(bills, session, held[0].id)
    assert _stored(engine, key) == "paid"


def test_a_row_read_by_id_is_not_kept_in_memory(engine) -> None:
    key = _new(engine)
    with Session(engine) as session:
        row = weakref.ref(_Bills().get(session, key))
        assert session.in_transaction() and row() is None


def test_the_first_version_counts_wherever_the_reads_are_kept() -> None:
    """Every row is read once in 6,000 reads, each time with a newer version."""
    versions = _Versions()
    for read in range(30_000):
        key = read * 7919 % 6_000
        versions.read(key, read)
        assert versions.get(key) == read % 6_000


@pytest.mark.parametrize("rows", [100_000, 2_000], ids=["another row each time", "the same rows over and over"])
def test_a_hundred_thousand_reads_take_sixteen_bytes_for_each_row(rows) -> None:
    keys = [hash((_Bill, uuid.uuid4())) for _ in range(rows)]
    tracemalloc.start()
    try:
        versions = _Versions()
        for key in islice(cycle(keys), 100_000):
            versions.read(key, 1)
        taken, _peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert versions.get(keys[0]) == versions.get(keys[-1]) == 1
    assert taken < 2 * 16 * rows + 200_000  # a dict takes about a hundred bytes for a row


# -- a check that counts other rows ("a paid bill may not go") --------------------------------


def test_the_database_refuses_a_removal_when_a_row_that_points_at_it_arrives(postgres) -> None:
    key = _new(postgres)

    def pay() -> None:
        with Session(postgres) as session:
            _Payments().create(session, _PaymentCreate(bill_id=key))

    with Session(postgres) as session, pytest.raises(ConflictError) as refusal:
        _Bills(between=pay).delete(session, key)
    assert refusal.value.code == "conflict"
    assert _stored(postgres, key) == "open"


def test_a_stamped_row_is_kept_when_what_was_counted_is_also_saved_on_it(engine) -> None:
    """No foreign key refuses a stamp, so the change that matters saves the row itself."""
    key = _new(engine, _Tools)
    late = _Tools(between=lambda: _save(engine, key, "lent", _Tools))
    with Session(engine) as session, pytest.raises(StaleDataError):
        late.delete(session, key)
    assert _stored(engine, key, _Tools) == "lent"
