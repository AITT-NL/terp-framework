"""A required value left empty is refused at its field, before the database sees the row (ADR 0253).

The judgement is made on the row as it is about to be written, not on the request, so every
way a value can still arrive is held here beside the refusals: a service that fills it, a
model hook, a default of the ORM or the database, a column type that stores something for
``None``, and a relationship that hands over the key of its target.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import (
    Column,
    FromClause,
    Integer,
    MetaData,
    String,
    Table,
    Uuid,
    event,
    func,
    inspect,
    literal,
    null,
    text,
    union_all,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import (
    column_property,
    configure_mappers,
    polymorphic_union,
    registry,
    relationship,
)
from sqlalchemy.orm.attributes import set_attribute
from sqlalchemy.schema import CreateTable
from sqlalchemy.types import TypeDecorator
from sqlmodel import JSON, Field, Relationship, Session, SQLModel, create_engine, select
from starlette.requests import HTTPConnection

from terp.capabilities.audit import AuditEvent, persist_audit
from terp.capabilities.files import FileUpdate
from terp.capabilities.groups import GroupUpdate
from terp.capabilities.users import UserAdminUpdate
from terp.capabilities.webhooks import WebhookSubscriptionUpdate
from terp.core import (
    EDITOR,
    AppError,
    AuditAction,
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    ConflictError,
    ModuleSpec,
    OnDelete,
    Policy,
    Principal,
    Ref,
    SessionDep,
    ValidationFailedError,
    create_app,
    settings,
    write_transaction,
)
from terp.core._commit_validation import commit_validation
from terp.core._internal.engine import get_engine, reset_engine


class _BlankText(TypeDecorator[str]):
    """An app's own column type: nothing is stored as an empty text."""

    impl = String
    cache_ok = True

    def process_bind_param(self, value: str | None, dialect: Any) -> str:
        return value or ""


class _Line(BaseTable, table=True):
    __tablename__ = "required_line"
    order_id: uuid.UUID = Ref("required_order.id", on_delete=OnDelete.NO_ACTION)
    label: str = Field(max_length=40, sa_column_kwargs={"name": "label_text"})
    order: _Order | None = Relationship(
        sa_relationship=relationship(lambda: _Order, back_populates="lines")
    )


class _Order(BaseTable, table=True):
    __tablename__ = "required_order"
    number: str = Field(max_length=40)
    amount: int
    channel: str = Field(default="web", max_length=20)
    priority: str = Field(
        default=None, max_length=20, sa_column_kwargs={"default": "normal"}
    )
    region: str = Field(default=None, max_length=20, sa_column_kwargs={"server_default": "nl"})
    remark: str = Field(default=None, sa_type=_BlankText)
    options: dict[str, Any] | None = Field(default=None, sa_type=JSON, nullable=False)
    note: str | None = Field(default=None, max_length=40)
    lines: list[_Line] = Relationship(sa_relationship=relationship(_Line, back_populates="order"))


class _Hooked(BaseTable, table=True):
    __tablename__ = "required_hooked"
    label: str = Field(max_length=40)
    slug: str = Field(max_length=40)


@event.listens_for(_Hooked, "before_insert")
def _fill_the_slug(mapper: object, connection: object, row: _Hooked) -> None:
    row.slug = row.label.lower()


class _TenantRow(BaseTable, table=True):
    __tablename__ = "required_tenant_row"
    tenant_id: uuid.UUID = Field(nullable=False)


class _Counted(BaseTable, table=True):
    """A row whose second key PostgreSQL counts; SQLite has no such table, so it is kept apart."""

    metadata = MetaData()
    __tablename__ = "required_counted"
    nr: int = Field(default=None, sa_column=Column(Integer, primary_key=True, autoincrement=True))
    label: str = Field(max_length=40)


class _Plain(SQLModel, table=True):
    """A table that is not built on the framework's, as a library of the app's may bring."""

    __tablename__ = "required_plain"
    id: int | None = Field(default=None, primary_key=True)
    label: str = Field(max_length=40)


class _OrderCreate(BaseSchema):
    number: str | None = Field(default=None, max_length=40)
    amount: int | None = None
    channel: str | None = Field(default="web", max_length=20)
    priority: str | None = Field(default=None, max_length=20)
    region: str | None = Field(default=None, max_length=20)


class _OrderUpdate(BaseUpdateSchema):
    number: str | None = Field(default=None, max_length=40)
    amount: int | None = None
    channel: str | None = Field(default=None, max_length=20)
    priority: str | None = Field(default=None, max_length=20)
    region: str | None = Field(default=None, max_length=20)
    remark: str | None = Field(default=None, max_length=20)
    options: dict[str, Any] | None = None
    note: str | None = Field(default=None, max_length=40)


class _Orders(BaseService[_Order, _OrderCreate, _OrderUpdate]):
    model = _Order


class _Numbered(_Orders):
    """A service that gives a row its number itself, after the input was read."""

    def _save(self, session: Session, entity: _Order, action: AuditAction) -> _Order:
        entity.number = entity.number or "N-1"
        return super()._save(session, entity, action)


class _Checking(_Orders):
    """A service that asks the database something while the change is on the row."""

    def update(self, session: Session, entity_id: uuid.UUID, data: _OrderUpdate) -> _Order:
        row = self.get(session, entity_id)
        row.number = data.number
        session.exec(select(_Order.id)).all()
        return self._save(session, row, AuditAction.UPDATED)


class _Lines(BaseService[_Line, BaseSchema, BaseUpdateSchema]):
    model = _Line


class _HookedRows(BaseService[_Hooked, BaseSchema, BaseUpdateSchema]):
    model = _Hooked


class _TenantRows(BaseService[_TenantRow, BaseSchema, BaseUpdateSchema]):
    model = _TenantRow


class _CountedRows(BaseService[_Counted, BaseSchema, BaseUpdateSchema]):
    model = _Counted


_TABLES = [
    model.__table__
    for model in (_Order, _Line, _Hooked, _TenantRow, _Plain, AuditEvent)
]


@pytest.fixture
def session(terp_db_url: str) -> Iterator[Session]:
    engine = create_engine(terp_db_url)
    SQLModel.metadata.create_all(engine, tables=_TABLES)
    try:
        with Session(engine) as active:
            yield active
    finally:
        engine.dispose()


@pytest.fixture
def deployed() -> Iterator[None]:
    """Commit as a deployment does: a value filled after the save is reported, not refused."""
    with commit_validation.pytest_mode("report"):
        yield


def _refusal(call: Callable[[], object]) -> BaseException | None:
    """What *call* raised, whatever it is, so that a wrong error fails an assertion."""
    try:
        call()
    except Exception as exc:
        return exc
    return None


def _fields(refusal: BaseException | None) -> list[str]:
    """The fields a 422 names, in order; empty when *refusal* is anything else."""
    if not isinstance(refusal, AppError) or refusal.status_code != 422:
        return []
    return [detail.loc for detail in refusal.details]


def _order(session: Session, **values: Any) -> _Order:
    return _Orders().create(session, _OrderCreate(**{"number": "A-1", "amount": 1, **values}))


def _change(session: Session, row: _Order, **values: Any) -> _Order:
    return _Orders().update(session, row.id, _OrderUpdate(version=row.version, **values))


def _line(session: Session, order: _Order) -> _Line:
    return _Lines()._save(session, _Line(label="chair", order_id=order.id), AuditAction.CREATED)


# --------------------------------------------------------------------------- #
# through HTTP
# --------------------------------------------------------------------------- #
_ACTOR = Principal(id=uuid.uuid4(), role=EDITOR)


def _principal(connection: HTTPConnection) -> Principal:
    return _ACTOR


@pytest.fixture
def client(terp_db_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(settings, "DATABASE_URL", terp_db_url)
    monkeypatch.setattr(settings, "ENVIRONMENT", "local")
    reset_engine()
    SQLModel.metadata.create_all(get_engine(), tables=_TABLES)
    router = APIRouter()

    @router.post("/")
    def create(payload: _OrderCreate, session: SessionDep) -> dict[str, Any]:
        row = _Orders().create(session, payload)
        return {"id": str(row.id), "version": row.version}

    @router.patch("/{order_id}")
    def update(order_id: uuid.UUID, payload: _OrderUpdate, session: SessionDep) -> dict[str, Any]:
        row = _Orders().update(session, order_id, payload)
        return {"id": str(row.id), "version": row.version}

    app = create_app(
        [ModuleSpec(name="orders", router=router, policy=Policy.default())],
        principal_provider=_principal,
        audit_sink=persist_audit,
    )
    try:
        yield TestClient(app)
    finally:
        reset_engine()


def _stored() -> tuple[list[tuple[str, int, int]], int]:
    """Every order's number, amount and version, and how many audit rows there are."""
    with Session(get_engine()) as own:
        orders = [(row.number, row.amount, row.version) for row in own.exec(select(_Order))]
        return orders, len(own.exec(select(AuditEvent)).all())


def test_an_empty_required_field_is_a_422_at_the_field_and_saves_nothing(client: TestClient) -> None:
    saved = client.post("/api/v1/orders/", json={"number": "A-1", "amount": 3}).json()
    before = _stored()
    path = f"/api/v1/orders/{saved['id']}"

    refused = client.patch(path, json={"number": None, "note": "x", "version": saved["version"]})

    assert refused.status_code == 422, refused.text
    body = refused.json()
    assert body["code"] == "required_value"
    assert body["detail"] == "number needs a value."
    assert body["request_id"]
    assert body["details"] == [
        {"code": "required_value", "loc": "number", "msg": "number needs a value."}
    ]
    assert _stored() == before == ([("A-1", 3, 1)], 1)
    # Leaving the field out keeps it, and an optional field can still be emptied.
    kept = client.patch(path, json={"note": None, "version": saved["version"]})
    assert kept.status_code == 200


def test_a_create_without_required_values_names_each_of_them(client: TestClient) -> None:
    refused = client.post("/api/v1/orders/", json={})
    assert refused.status_code == 422, refused.text
    assert [detail["loc"] for detail in refused.json()["details"]] == ["number", "amount"]
    assert refused.json()["detail"] == "number needs a value. amount needs a value."
    assert _stored() == ([], 0)


# --------------------------------------------------------------------------- #
# what is refused
# --------------------------------------------------------------------------- #
def test_the_refusal_is_a_validation_failure_and_its_log_names_the_table(session: Session) -> None:
    row = _order(session)
    refusal = _refusal(lambda: _change(session, row, number=None))
    assert _fields(refusal) == ["number"]
    assert isinstance(refusal, ValidationFailedError)
    assert refusal.log_context == {"table": "required_order", "columns": ["number"]}


@pytest.mark.parametrize("field", ["channel", "priority", "region"])
def test_a_default_does_not_fill_a_value_an_update_empties(session: Session, field: str) -> None:
    row = _order(session)
    assert _fields(_refusal(lambda: _change(session, row, **{field: None}))) == [field]


def test_the_fields_are_named_in_the_order_of_the_model(session: Session) -> None:
    row = _order(session)
    named = ["number", "amount", "channel", "priority", "region"]
    emptied = dict.fromkeys(reversed(named))
    assert _fields(_refusal(lambda: _change(session, row, **emptied))) == named


def test_an_emptied_reference_is_refused_at_the_field(session: Session) -> None:
    line = _line(session, _order(session))
    line.order_id = None
    refusal = _refusal(lambda: _Lines()._save(session, line, AuditAction.UPDATED))
    assert _fields(refusal) == ["order_id"]


def test_beside_a_delete_only_a_reference_is_left_to_the_database(session: Session) -> None:
    gone, kept = _order(session), _order(session, number="A-2")
    line = _line(session, kept)
    session.refresh(gone)
    line.order_id = line.label = None
    session.delete(gone)
    refusal = _refusal(session.flush)
    assert _fields(refusal) == ["label"]
    # The answer names the field, and the log the column it is stored in.
    assert refusal.log_context == {"table": "required_line", "columns": ["label_text"]}


def test_a_change_the_session_flushes_early_is_refused_the_same_way(session: Session) -> None:
    row = _order(session)
    data = _OrderUpdate(number=None, version=row.version)
    assert _fields(_refusal(lambda: _Checking().update(session, row.id, data))) == ["number"]


def test_a_nested_write_refuses_its_whole_unit(session: Session) -> None:
    row = _order(session)

    def both() -> None:
        with write_transaction(session):
            _order(session, number="A-2")
            _change(session, row, number=None)

    assert _fields(_refusal(both)) == ["number"]
    assert [kept.number for kept in session.exec(select(_Order))] == ["A-1"]


# --------------------------------------------------------------------------- #
# what still arrives
# --------------------------------------------------------------------------- #
def test_a_service_can_fill_the_value_itself(session: Session) -> None:
    assert _Numbered().create(session, _OrderCreate(amount=1)).number == "N-1"
    row = _order(session)
    emptied = _OrderUpdate(number=None, version=row.version)
    assert _Numbered().update(session, row.id, emptied).number == "N-1"


@pytest.mark.usefixtures("deployed")
def test_a_model_hook_can_fill_the_value(session: Session) -> None:
    row = _HookedRows()._save(session, _Hooked(label="Desk"), AuditAction.CREATED)
    assert row.slug == "desk"
    row.slug = None
    refusal = _refusal(lambda: _HookedRows()._save(session, row, AuditAction.UPDATED))
    assert _fields(refusal) == ["slug"]


def _name_the_line(mapper: object, connection: object, row: _Line) -> None:
    row.label = "desk"


@pytest.mark.usefixtures("deployed")
@pytest.mark.parametrize("moment", ["before_insert", "before_update"])
@pytest.mark.parametrize(
    ("options", "fields"), [({}, ["label"]), ({"insert": True}, [])], ids=["last", "first"]
)
def test_a_hook_added_after_the_first_use_counts_when_it_goes_first(
    session: Session, moment: str, options: dict[str, bool], fields: list[str]
) -> None:
    order = _order(session)  # The first use of any model settles every model's hooks.
    if moment == "before_insert":
        line, action = _Line(order_id=order.id), AuditAction.CREATED
    else:
        line, action = _line(session, order), AuditAction.UPDATED
        line.label = None
    event.listen(_Line, moment, _name_the_line, **options)
    try:
        refusal = _refusal(lambda: _Lines()._save(session, line, action))
    finally:
        event.remove(_Line, moment, _name_the_line)
    assert _fields(refusal) == fields
    assert ("desk" in session.exec(select(_Line.label)).all()) == (not fields)


def test_a_default_fills_an_empty_value_on_create(session: Session) -> None:
    row = _order(session, priority=None, region=None)
    assert (row.priority, row.region) == ("normal", "nl")


def test_a_column_type_that_stores_something_for_none_is_left_alone(session: Session) -> None:
    row = _order(session)
    assert row.remark == ""
    row = _change(session, row, options={"a": 1}, remark="x")
    row = _change(session, row, options=None, remark=None)
    assert (row.options, row.remark) == (None, "")
    stored = session.connection().execute(text("SELECT options IS NULL FROM required_order")).scalar()
    assert not stored  # JSON null, which is a value


@pytest.mark.usefixtures("deployed")
def test_a_relationship_hands_over_the_key(session: Session) -> None:
    line = _Line(label="chair", order=_Order(number="A-9", amount=1))
    assert inspect(line).dict.get("order_id") is None
    saved = _Lines()._save(session, line, AuditAction.CREATED)
    assert saved.order_id == saved.order.id


def test_a_delete_that_would_empty_a_reference_stays_a_conflict(session: Session) -> None:
    row = _order(session)
    _line(session, row)
    session.refresh(row)
    assert len(row.lines) == 1  # loaded, so the ORM empties its key when the order goes
    refusal = _refusal(lambda: _Orders().delete(session, row.id))
    assert isinstance(refusal, ConflictError)


def test_a_number_the_database_counts_is_never_asked_of_the_caller(terp_pg_url: str) -> None:
    engine = create_engine(terp_pg_url)
    _Counted.metadata.create_all(engine)
    with Session(engine) as session:
        rows = [
            _CountedRows()._save(session, _Counted(label="desk"), AuditAction.CREATED)
            for _ in range(2)
        ]
        assert [row.nr for row in rows] == [1, 2]
    engine.dispose()


def test_a_table_outside_the_framework_keeps_the_databases_own_answer(session: Session) -> None:
    session.add(_Plain())
    assert isinstance(_refusal(session.flush), IntegrityError)


def test_a_column_the_framework_fills_is_never_asked_of_the_caller(session: Session) -> None:
    refusal = _refusal(lambda: _TenantRows()._save(session, _TenantRow(), AuditAction.CREATED))
    assert isinstance(refusal, ConflictError)


@pytest.mark.usefixtures("deployed")
def test_a_row_stored_empty_before_the_field_was_required_can_still_change(tmp_path: Any) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'older.db'}")
    ddl = str(CreateTable(_Hooked.__table__).compile(engine))
    with engine.begin() as connection:
        connection.execute(text(ddl.replace("slug VARCHAR(40) NOT NULL", "slug VARCHAR(40)")))
    with Session(engine) as session:
        row = _HookedRows()._save(session, _Hooked(label="Desk"), AuditAction.CREATED)
        row_id = row.id
    with engine.begin() as connection:
        connection.execute(text("UPDATE required_hooked SET slug = NULL"))
    with Session(engine) as session:
        row = _HookedRows().get(session, row_id)
        assert row.slug is None
        row.label, row.slug = "Chair", None
        saved = _HookedRows()._save(session, row, AuditAction.UPDATED)
        assert (saved.label, saved.slug) == ("Chair", None)
    engine.dispose()


# --------------------------------------------------------------------------- #
# a class that an app maps itself
# --------------------------------------------------------------------------- #
_LARGE = select(_Order.__table__).where(_Order.__table__.c.amount > 10)
_SHOWN = [_LARGE.subquery(), _LARGE.cte(), _Order.__table__.alias()]


def _orders_and_lines(text_of_a_line: Any) -> FromClause:
    return union_all(
        select(_Order.__table__.c.id, _Order.__table__.c.number),
        select(_Line.__table__.c.id, text_of_a_line),
    ).subquery()


_OF_TWO_TABLES = _orders_and_lines(_Line.__table__.c.label_text)


@pytest.fixture
def mappings() -> Iterator[registry]:
    own = registry()
    yield own
    own.dispose()


def _row(model: type, **values: Any) -> Any:
    """A new row of a class that is not a SQLModel table, as the ORM makes one."""
    row = inspect(model).class_manager.new_instance()
    for field, value in values.items():
        set_attribute(row, field, value)
    return row


@pytest.mark.parametrize(
    "rows",
    [
        *_SHOWN,
        _OF_TWO_TABLES,
        _orders_and_lines(literal("line")),
        _orders_and_lines(null()),
        _orders_and_lines(func.upper(_Line.__table__.c.label_text)),
        select(_Order.__table__.c.id, func.upper(_Order.__table__.c.number).label("number")).subquery(),
        text("SELECT id, number FROM required_order WHERE amount > 10")
        .columns(Column("id", Uuid, primary_key=True), Column("number", String, nullable=False))
        .subquery(),
    ],
    ids=["query", "cte", "alias", "union", "fixed-text", "nothing", "function", "computed", "sql"],
)
def test_a_class_can_be_mapped_to_a_query(
    session: Session, mappings: registry, rows: FromClause
) -> None:
    class Large(BaseTable):
        number: str

    _order(session, amount=20)
    mappings.map_imperatively(Large, rows)
    assert _refusal(configure_mappers) is None
    assert session.exec(select(Large.number)).all() == ["A-1"]


@pytest.mark.parametrize("rows", _SHOWN, ids=["query", "cte", "alias"])
def test_a_row_written_through_a_query_is_refused_at_its_field(
    session: Session, mappings: registry, rows: FromClause
) -> None:
    """The ORM writes it to the table that the query reads."""

    class Large(BaseTable):
        """A large order."""

    mappings.map_imperatively(Large, rows)
    assert _refusal(configure_mappers) is None
    session.add(_row(Large, amount=20))
    refusal = _refusal(session.flush)
    assert _fields(refusal) == ["number"]
    assert refusal.log_context == {"table": "required_order", "columns": ["number"]}


def test_a_value_for_two_tables_at_once_is_left_to_the_database(
    session: Session, mappings: registry
) -> None:
    class Text(BaseTable):
        """The number of an order or the label of a line."""

    mappings.map_imperatively(Text, _OF_TWO_TABLES)
    assert _refusal(configure_mappers) is None
    session.add(_row(Text))
    assert isinstance(_refusal(session.flush), IntegrityError)


def test_a_field_the_database_works_out_is_never_asked_of_the_caller(
    session: Session, mappings: registry
) -> None:
    class Loud(BaseTable):
        """An order with its number in capitals."""

    order = _Order.__table__
    in_capitals = column_property(func.upper(order.c.number))
    mappings.map_imperatively(Loud, order, properties={"in_capitals": in_capitals})
    assert _refusal(configure_mappers) is None
    row = _row(Loud, number="a-1", amount=1, options={})
    session.add(row)
    assert _refusal(session.flush) is None
    assert row.in_capitals == "A-1"


def test_a_row_of_a_join_is_refused_by_the_table_of_the_field(
    session: Session, mappings: registry
) -> None:
    class OrderedLine(BaseTable):
        """An order and its only line."""

    order, line = _Order.__table__, _Line.__table__
    of_both = [name for name in line.c.keys() if name in order.c]
    mappings.map_imperatively(
        OrderedLine,
        order.join(line),
        properties={name: order.c[name] for name in of_both}
        | {f"line_{name}": line.c[name] for name in of_both}
        | {"id": [order.c.id, line.c.order_id], "label": line.c.label_text},
    )
    configure_mappers()
    session.add(_row(OrderedLine, number="A-1", amount=1, options={}))
    refusal = _refusal(session.flush)
    assert _fields(refusal) == ["label"]
    assert refusal.log_context == {"table": "required_line", "columns": ["label_text"]}
    session.rollback()
    session.add(_row(OrderedLine, amount=1, options={}))
    refusal = _refusal(session.flush)
    assert _fields(refusal) == ["number", "label"]
    assert refusal.log_context == {
        "table": "required_order, required_line",
        "columns": ["number", "label_text"],
    }


def test_a_class_for_two_tables_at_once_can_be_read_and_its_kinds_written(
    session: Session, mappings: registry
) -> None:
    """Concrete inheritance: each kind has a table, and lacks columns that the other has."""

    class Entry(BaseTable):
        """An order or a line."""

    class OrderEntry(Entry):
        """An order."""

    order, line = _Order.__table__, _Line.__table__
    entries = polymorphic_union({"order": order, "line": line}, "kind")
    mappings.map_imperatively(
        Entry, entries, with_polymorphic=("*", entries), polymorphic_on=entries.c.kind
    )
    mappings.map_imperatively(
        OrderEntry, order, inherits=Entry, concrete=True, polymorphic_identity="order"
    )
    assert _refusal(configure_mappers) is None
    session.add(_row(OrderEntry, number="A-1", amount=1, options={}))
    assert _refusal(session.flush) is None
    assert [type(entry) for entry in session.exec(select(Entry))] == [OrderEntry]
    session.add(_row(OrderEntry, amount=1, options={}))
    assert _fields(_refusal(session.flush)) == ["number"]


_WORDS = Table(
    "required_word",
    MetaData(),
    Column("line_id", Uuid, nullable=False),
    Column("word", String, nullable=False),
)


def _lines_beside(other: Table, on: Any) -> tuple[FromClause, dict[str, Any]]:
    line = _Line.__table__
    more = [column for column in other.c if column.name not in line.c]
    return select(line, *more).select_from(line.outerjoin(other, on)).subquery(), {}


@pytest.mark.parametrize(
    ("rows", "options"),
    [
        _lines_beside(_Order.__table__, _Line.__table__.c.order_id == _Order.__table__.c.id),
        _lines_beside(_WORDS, _Line.__table__.c.id == _WORDS.c.line_id),
        (
            _Line.__table__.outerjoin(_Order.__table__),
            {
                "primary_key": [_Line.__table__.c.id],
                "exclude_properties": [
                    column for column in _Order.__table__.c if column.name in _Line.__table__.c
                ],
            },
        ),
    ],
    ids=["query", "table-without-a-key", "join"],
)
def test_a_value_of_another_table_that_is_only_shown_is_not_asked(
    session: Session, mappings: registry, rows: FromClause, options: dict[str, Any]
) -> None:
    """The ORM writes a table only when the class has its whole key."""

    class ShownLine(BaseTable):
        """A line, and what another table says of it."""

    order = _order(session)
    mappings.map_imperatively(ShownLine, rows, **options)
    assert _refusal(configure_mappers) is None
    session.add(_row(ShownLine, order_id=order.id, label_text="chair"))
    assert _refusal(session.flush) is None
    assert session.exec(select(_Line.label)).all() == ["chair"]
    session.add(_row(ShownLine, order_id=order.id))
    refusal = _refusal(session.flush)
    assert _fields(refusal) == ["label_text"]
    assert refusal.log_context == {"table": "required_line", "columns": ["label_text"]}


_REFERENCE = _Order.__table__.c.number.label("reference")


@pytest.mark.parametrize(
    ("rows", "properties"),
    [
        (select(_Order.__table__, _REFERENCE).subquery(), {}),
        (_Order.__table__, {"reference": column_property(_REFERENCE)}),
    ],
    ids=["query", "table"],
)
def test_a_column_with_two_names_is_asked_at_the_field_that_fills_it(
    session: Session, mappings: registry, rows: FromClause, properties: dict[str, Any]
) -> None:
    class Named(BaseTable):
        """An order whose number has another name as well."""

    mappings.map_imperatively(Named, rows, properties=properties)
    assert _refusal(configure_mappers) is None
    session.add(_row(Named, reference="A-1", amount=1, options={}))
    assert _refusal(session.flush) is None
    assert session.exec(select(_Order.number)).all() == ["A-1"]
    session.add(_row(Named, amount=1, options={}))
    assert _fields(_refusal(session.flush)) == ["reference"]


def test_a_row_of_a_table_without_a_key_is_refused_at_its_field(
    session: Session, mappings: registry
) -> None:
    class Word(BaseTable):
        """A row of an older table; the class says which column tells its rows apart."""

    mappings.map_imperatively(Word, _WORDS, primary_key=[_WORDS.c.line_id])
    assert _refusal(configure_mappers) is None
    session.add(_row(Word, line_id=uuid.uuid4()))
    refusal = _refusal(session.flush)
    assert _fields(refusal) == ["word"]
    assert refusal.log_context == {"table": "required_word", "columns": ["word"]}


# --------------------------------------------------------------------------- #
# the framework's own screens
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("schema", "fields"),
    [
        (UserAdminUpdate, ("email", "role")),
        (GroupUpdate, ("name", "description")),
        (WebhookSubscriptionUpdate, ("target_url", "secret", "event", "active")),
        (FileUpdate, ("filename",)),
    ],
)
def test_the_framework_update_schemas_refuse_null_and_keep_what_is_left_out(
    schema: type[BaseUpdateSchema], fields: tuple[str, ...]
) -> None:
    left_out = schema(version=1)
    assert left_out.model_dump(exclude_unset=True) == {"version": 1}
    published = schema.model_json_schema()
    for field in fields:
        assert getattr(left_out, field) is None
        refusal = _refusal(lambda name=field: schema(**{"version": 1, name: None}))
        assert isinstance(refusal, ValidationError), f"{schema.__name__}.{field} takes null"
        assert [error["loc"] for error in refusal.errors()] == [(field,)]
        # The API contract says the same: optional, never null, and no default to send.
        assert field not in published.get("required", [])
        assert "type" in published["properties"][field]
        assert "default" not in published["properties"][field]
