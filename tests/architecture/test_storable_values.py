"""A value its column cannot hold is refused at its field, before the database sees the row (ADR 0265).

The row is judged as the ORM is about to write it, whichever way the value came: a request, a
multipart form, a job. Only what the database in use refuses is refused, so many of these tests
expect two different answers. A filter compares and stores nothing, so it answers what is true,
however large its number is.
"""

from __future__ import annotations

import decimal
import operator
import uuid
from collections.abc import Callable, Iterator
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from fastapi import APIRouter, Form, Query
from fastapi.testclient import TestClient
from sqlalchemy import (
    ARRAY,
    JSON,
    BigInteger,
    Column,
    Date,
    Float,
    FromClause,
    Integer,
    Numeric,
    SmallInteger,
    String,
    inspect,
    text,
)
from sqlalchemy.orm import configure_mappers, registry
from sqlalchemy.orm.attributes import set_attribute
from sqlalchemy.types import TypeDecorator
from sqlmodel import Field, Session, SQLModel, create_engine, select
from sqlmodel.sql.sqltypes import AutoString
from starlette.requests import HTTPConnection

from terp.capabilities.audit import AuditEvent, persist_audit
from terp.core import (
    EDITOR,
    AppError,
    AuditAction,
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    FilterField,
    ModuleSpec,
    OnDelete,
    Page,
    PaginationDep,
    Policy,
    Principal,
    Ref,
    SessionDep,
    ValidationFailedError,
    WriteSessionDep,
    create_app,
    settings,
)
from terp.core._commit_validation import commit_validation
from terp.core._internal.engine import get_engine, reset_engine

_SENTENCE = "This text holds a character that cannot be stored. Remove it, or type the text again."


class _Reversed(TypeDecorator[str]):
    """An app's own column type, which keeps the character away from the database itself."""

    impl = String
    cache_ok = True

    def process_bind_param(self, value: str | None, dialect: Any) -> str | None:
        return None if value is None else value.replace("\x00", "")


class _Sample(BaseTable, table=True):
    __tablename__ = "storable_sample"

    title: str = Field(default="a", max_length=80)
    note: str | None = Field(default=None, max_length=80)
    small: int = Field(default=0, sa_type=SmallInteger)
    count: int = 0
    big: int = Field(default=0, sa_type=BigInteger)
    #: A column that is wider on the server than its type says.
    either: int = Field(default=0, sa_type=Integer().with_variant(BigInteger(), "postgresql"))
    amount: Decimal = Field(default=Decimal(0), max_digits=10, decimal_places=2)
    whole: Decimal = Field(default=Decimal(0), sa_column=Column(Numeric(3), nullable=False))
    free: Decimal = Field(default=Decimal(0), sa_column=Column(Numeric(), nullable=False))
    measure: float = Field(default=0.0, sa_type=Float(precision=5))
    own: str | None = Field(default=None, sa_type=_Reversed)


class _Label(BaseTable, table=True):
    __tablename__ = "storable_label"

    sample_id: uuid.UUID = Ref("storable_sample.id", on_delete=OnDelete.NO_ACTION)
    words: str | None = Field(default=None, max_length=80, sa_column_kwargs={"name": "label_text"})
    copies: int = Field(default=1, sa_type=BigInteger)


def _list_of(item: Any, **options: Any) -> Any:
    """A column that holds a list. Only PostgreSQL has one, so SQLite keeps the list as JSON."""
    return ARRAY(item, **options).with_variant(JSON(), "sqlite")


class _Shelf(BaseTable, table=True):
    __tablename__ = "storable_shelf"

    words: list[str] = Field(default_factory=list, sa_type=_list_of(AutoString()))
    pages: list[list[int]] = Field(default_factory=list, sa_type=_list_of(Integer, dimensions=2))
    prices: list[Decimal] = Field(default_factory=list, sa_type=_list_of(Numeric(4, 2)))
    days: list[date] | None = Field(default=None, sa_type=_list_of(Date))


class _SampleCreate(BaseSchema):
    title: str = Field(default="a", max_length=80)
    count: int = 0
    amount: Decimal = Decimal(0)


class _SampleUpdate(BaseUpdateSchema):
    title: str = Field(default_factory=lambda: None, max_length=80)
    count: int = Field(default_factory=lambda: None)


_COMPARED: dict[str, Callable[[Any, Any], bool]] = {
    "eq": operator.eq,
    "ne": operator.ne,
    "lt": operator.lt,
    "lte": operator.le,
    "gt": operator.gt,
    "gte": operator.ge,
}


class _Samples(BaseService[_Sample, _SampleCreate, _SampleUpdate]):
    model = _Sample
    filterable = tuple(
        FilterField(f"{name}_{op}", getattr(_Sample, name), op=op)
        for name in ("small", "count", "big")
        for op in (*_COMPARED, "in")
    )


@pytest.fixture
def session(terp_db_url: str) -> Iterator[Session]:
    engine = create_engine(terp_db_url)
    SQLModel.metadata.create_all(engine, tables=[_Sample.__table__, _Label.__table__])
    try:
        with Session(engine) as active:
            yield active
    finally:
        engine.dispose()


def _on_a_server(session: Session) -> bool:
    return session.get_bind().dialect.name == "postgresql"


def _refusal(call: Callable[[], object]) -> BaseException | None:
    """What *call* raised, whatever it is, so that a wrong error fails an assertion."""
    try:
        call()
    except Exception as exc:
        return exc
    return None


def _reasons(refusal: BaseException | None) -> dict[str, str] | None:
    """The fields a refusal of this kind names, with the sentence at each; ``{}`` for no refusal."""
    if refusal is None:
        return {}
    if not isinstance(refusal, AppError) or (refusal.status_code, refusal.code) != (422, "value_not_storable"):
        return None
    assert {detail.code for detail in refusal.details} == {"value_not_storable"}
    return {detail.loc: detail.msg for detail in refusal.details}


def _saved(session: Session, **values: Any) -> _Sample:
    return _Samples()._save(session, _Sample(**values), AuditAction.CREATED)


# --------------------------------------------------------------------------- #
# whole numbers and amounts: exactly at the edge, and beside it
# --------------------------------------------------------------------------- #
_ENDS = {"small": 2**15, "count": 2**31, "big": 2**63}


@pytest.mark.parametrize("field", _ENDS)
def test_a_whole_number_is_kept_up_to_the_ends_of_its_column(session: Session, field: str) -> None:
    end = _ENDS[field]
    for value in (end - 1, -end):
        assert getattr(_saved(session, **{field: value}), field) == value
    for value in (end, -end - 1):
        refusal = _refusal(lambda value=value: _saved(session, **{field: value}))
        if _on_a_server(session) or field == "big":
            assert _reasons(refusal) == {field: f"{field} is a number outside {-end} to {end - 1}."}
        else:
            assert _reasons(refusal) == {}, "SQLite keeps every number of 64 bits"


def test_a_column_is_as_wide_as_it_is_on_the_database_in_use(session: Session) -> None:
    assert _saved(session, either=2**40).either == 2**40
    assert _reasons(_refusal(lambda: _saved(session, either=2**63))) == {
        "either": f"either is a number outside {-(2**63)} to {2**63 - 1}."
    }


@pytest.fixture
def deployed() -> Iterator[None]:
    """Commit as a deployment does: a value the check of a save cannot compare is not refused."""
    with commit_validation.pytest_mode("report"):
        yield


@pytest.mark.parametrize(
    ("field", "kept", "refused", "ends"),
    [
        ("amount", Decimal("99999999.994"), Decimal("99999999.995"), "99999999.99"),
        ("amount", Decimal("-99999999.994"), Decimal("-99999999.995"), "99999999.99"),
        ("amount", 99999999, 100000000, "99999999.99"),
        ("amount", Decimal("0E+20"), Decimal("1E+8"), "99999999.99"),
        ("amount", Decimal(1), Decimal("Infinity"), "99999999.99"),
        ("whole", Decimal("999.4"), Decimal("999.5"), "999"),
        ("amount", 99999999.994, 99999999.99499998, "99999999.99"),
        ("amount", -99999999.99, -1e8, "99999999.99"),
        ("amount", 0.5, float("inf"), "99999999.99"),
    ],
)
def test_an_amount_is_kept_as_long_as_it_rounds_to_its_digits(
    session: Session, field: str, kept: Any, refused: Any, ends: str, deployed: None
) -> None:
    """An app may calculate under a context that forbids rounding, so the check never rounds. The
    server reads a floating point number in 15 digits, and the check reads the same number."""
    with decimal.localcontext(decimal.Context(prec=3, traps=[decimal.Inexact, decimal.Rounded])):
        good = _refusal(lambda: _saved(session, **{field: kept}))
        refusal = _refusal(lambda: _saved(session, **{field: refused}))
    assert _reasons(good) == {}
    if _on_a_server(session):
        assert _reasons(refusal) == {field: f"{field} is a number outside -{ends} to {ends}."}
    else:
        assert _reasons(refusal) == {}


def test_a_number_without_a_limit_has_none(session: Session, deployed: None) -> None:
    """A column without digits, a floating point column and a calculation in the database."""
    row = _saved(session, free=Decimal("1E+15"), measure=1e30, count=1)
    assert row.free == Decimal("1E+15")
    # Its precision counts bits, and a whole number may be written to it as well.
    assert _saved(session, measure=10**6).measure == 10**6
    row.count = _Sample.count + 1
    row.amount = _Sample.amount + 1
    changed = _Samples()._save(session, row, AuditAction.UPDATED)
    assert (changed.count, changed.amount) == (2, 1)


def test_not_a_number_is_what_the_server_keeps(terp_pg_url: str, deployed: None) -> None:
    engine = create_engine(terp_pg_url)
    SQLModel.metadata.create_all(engine, tables=[_Sample.__table__])
    with Session(engine) as session:
        assert _saved(session, amount=Decimal("NaN")).amount.is_nan()
        assert _saved(session, amount=float("nan")).amount.is_nan()
    engine.dispose()


# --------------------------------------------------------------------------- #
# texts
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("field", ["title", "note"])
def test_a_text_no_database_keeps_is_refused(session: Session, field: str) -> None:
    for half in ("a\ud83d", "\ude00"):
        assert _reasons(_refusal(lambda half=half: _saved(session, **{field: half}))) == {field: _SENTENCE}
    refusal = _refusal(lambda: _saved(session, **{field: "a\x00b"}))
    assert _reasons(refusal) == ({field: _SENTENCE} if _on_a_server(session) else {})


def test_an_ordinary_text_is_kept(session: Session) -> None:
    title = "caf\u00e9 \N{GRINNING FACE} \x01 \ufffe"
    assert _saved(session, title=title, note=None).title == title


def test_a_column_type_of_the_apps_own_judges_for_itself(session: Session) -> None:
    assert _saved(session, own="a\x00b").own == "ab"


def test_each_item_of_a_list_is_judged_as_a_column_of_its_type(terp_pg_url: str) -> None:
    engine = create_engine(terp_pg_url)
    SQLModel.metadata.create_all(engine, tables=[_Shelf.__table__])

    def shelf(**values: Any) -> _Shelf:
        row = _Shelf(**values)
        session.add(row)
        session.flush()
        return row

    with Session(engine) as session:
        full = shelf(
            words=["a", "\N{GRINNING FACE}"], pages=[[1, 2**31 - 1]], prices=[Decimal("99.99")], days=[date(2026, 1, 1)]
        )
        session.refresh(full)
        assert (full.words[1], full.pages) == ("\N{GRINNING FACE}", [[1, 2**31 - 1]])
        assert _refusal(shelf) is None, "an empty list has nothing to judge"
        refusal = _refusal(lambda: shelf(words=["a", "b\x00"], pages=[[1], [2**31]], prices=[Decimal(1), 100]))
    engine.dispose()
    assert _reasons(refusal) == {
        "words": _SENTENCE,
        "pages": "pages is a number outside -2147483648 to 2147483647.",
        "prices": "prices is a number outside -99.99 to 99.99.",
    }


# --------------------------------------------------------------------------- #
# the refusal
# --------------------------------------------------------------------------- #
def test_every_field_is_named_in_the_order_of_the_model_and_no_value(session: Session) -> None:
    refusal = _refusal(lambda: _saved(session, big=2**70, title="of-the-caller\ud83d"))
    sentence = f"big is a number outside {-(2**63)} to {2**63 - 1}."
    assert list((_reasons(refusal) or {}).items()) == [("title", _SENTENCE), ("big", sentence)]
    assert isinstance(refusal, ValidationFailedError)
    assert str(refusal) == f"title: {_SENTENCE} {sentence}"
    assert refusal.log_context == {"table": "storable_sample", "columns": ["title", "big"]}
    assert _reasons(_refusal(lambda: session.exec(select(_Sample)).all())) == {}, "the session goes on"


def test_a_change_is_judged_on_what_it_changes(terp_pg_url: str) -> None:
    """A row can hold more than its model says, for example while a column is being widened."""
    engine = create_engine(terp_pg_url)
    SQLModel.metadata.create_all(engine, tables=[_Sample.__table__])
    with Session(engine) as session:
        key = _saved(session, count=1).id
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE storable_sample ALTER COLUMN count TYPE bigint"))
        connection.execute(text("UPDATE storable_sample SET count = 3000000000"))
    with Session(engine) as session:
        row = _Samples().update(session, key, _SampleUpdate(version=1, title="b"))
        assert (row.title, row.count) == ("b", 3_000_000_000)
        refusal = _refusal(
            lambda: _Samples().update(session, key, _SampleUpdate(version=2, count=3_000_000_001))
        )
        assert _reasons(refusal) == {"count": "count is a number outside -2147483648 to 2147483647."}
    engine.dispose()


# --------------------------------------------------------------------------- #
# a class that an app maps itself
# --------------------------------------------------------------------------- #
_SAMPLE, _LABEL = _Sample.__table__, _Label.__table__
_COUNTED = select(_SAMPLE).where(_SAMPLE.c.count >= 0)
#: The two columns that have no default of their own.
_REQUIRED = {"whole": Decimal(1), "free": Decimal(1)}
_NO_NUMBER = f"is a number outside {-(2**63)} to {2**63 - 1}."


@pytest.fixture
def mappings() -> Iterator[registry]:
    own = registry()
    yield own
    own.dispose()


def _row(model: type, **values: Any) -> Any:
    """A new row of a class that is not a SQLModel table, as the ORM makes one."""
    configure_mappers()
    row = inspect(model).class_manager.new_instance()
    for field, value in values.items():
        set_attribute(row, field, value)
    return row


def _logged(refusal: BaseException | None) -> object:
    return getattr(refusal, "log_context", None)


@pytest.mark.parametrize(
    "rows",
    [_COUNTED.subquery(), _COUNTED.cte(), _SAMPLE.alias()],
    ids=["query", "cte", "alias"],
)
def test_a_row_written_through_a_query_is_refused_at_its_field(
    session: Session, mappings: registry, rows: FromClause
) -> None:
    """The ORM writes it to the table that the query reads, and the log names that table."""

    class Counted(BaseTable):
        """A sample that was counted."""

    mappings.map_imperatively(Counted, rows)
    wrong = {"title": "a\ud83d", "big": 2**63}
    where = {"table": "storable_sample", "columns": ["title", "big"]}
    if _on_a_server(session):
        wrong |= {"note": "a\x00b", "amount": Decimal("99999999.995")}
        where["columns"] = ["title", "note", "big", "amount"]
    session.add(_row(Counted, **_REQUIRED, **wrong))
    refusal = _refusal(session.flush)
    assert list(_reasons(refusal) or {}) == where["columns"]
    assert _logged(refusal) == where
    session.rollback()

    session.add(_row(Counted, **_REQUIRED, title="kept"))
    assert _refusal(session.flush) is None
    kept = session.exec(select(Counted)).one()
    set_attribute(kept, "big", 2**63)
    refusal = _refusal(session.flush)
    assert _reasons(refusal) == {"big": f"big {_NO_NUMBER}"}
    assert _logged(refusal) == {"table": "storable_sample", "columns": ["big"]}


def test_a_row_of_a_join_is_refused_by_the_table_of_the_field(session: Session, mappings: registry) -> None:
    class Labelled(BaseTable):
        """A sample and its only label."""

    of_both = [name for name in _LABEL.c.keys() if name in _SAMPLE.c]
    mappings.map_imperatively(
        Labelled,
        _SAMPLE.join(_LABEL),
        properties={name: _SAMPLE.c[name] for name in of_both}
        | {f"label_{name}": _LABEL.c[name] for name in of_both}
        | {"id": [_SAMPLE.c.id, _LABEL.c.sample_id], "words": _LABEL.c.label_text},
    )
    session.add(_row(Labelled, **_REQUIRED, words="a\ud83d"))
    refusal = _refusal(session.flush)
    assert _reasons(refusal) == {"words": _SENTENCE}
    assert _logged(refusal) == {"table": "storable_label", "columns": ["label_text"]}
    session.rollback()
    session.add(_row(Labelled, **_REQUIRED, title="\ude00", copies=2**63))
    refusal = _refusal(session.flush)
    assert _reasons(refusal) == {"title": _SENTENCE, "copies": f"copies {_NO_NUMBER}"}
    assert _logged(refusal) == {
        "table": "storable_sample, storable_label",
        "columns": ["title", "copies"],
    }


def test_a_value_of_another_table_that_is_only_shown_is_not_judged(
    session: Session, mappings: registry
) -> None:
    """The ORM does not write it, so nothing is lost by what it holds."""

    class ShownLabel(BaseTable):
        """A label, and the title of its sample."""

    sample = _saved(session, title="of the sample")
    beside = _LABEL.outerjoin(_SAMPLE, _LABEL.c.sample_id == _SAMPLE.c.id)
    mappings.map_imperatively(ShownLabel, select(_LABEL, _SAMPLE.c.title).select_from(beside).subquery())
    session.add(_row(ShownLabel, sample_id=sample.id, label_text="kept", title="a\ud83d"))
    assert _refusal(session.flush) is None
    assert session.exec(select(_Label.words)).all() == ["kept"]
    assert session.exec(select(_Sample.title)).all() == ["of the sample"]
    session.add(_row(ShownLabel, sample_id=sample.id, label_text="a\ud83d"))
    refusal = _refusal(session.flush)
    assert _reasons(refusal) == {"label_text": _SENTENCE}
    assert _logged(refusal) == {"table": "storable_label", "columns": ["label_text"]}


def test_a_column_with_two_names_is_judged_at_the_field_that_fills_it(
    session: Session, mappings: registry
) -> None:
    class Named(BaseTable):
        """A sample whose title has another name as well."""

    mappings.map_imperatively(Named, select(_SAMPLE, _SAMPLE.c.title.label("heading")).subquery())
    session.add(_row(Named, **_REQUIRED, title="a\ud83d", heading="kept"))
    assert _refusal(session.flush) is None
    assert session.exec(select(_Sample.title)).all() == ["kept"]
    session.add(_row(Named, **_REQUIRED, title="kept", heading="a\ud83d"))
    refusal = _refusal(session.flush)
    assert _reasons(refusal) == {"heading": _SENTENCE}
    assert _logged(refusal) == {"table": "storable_sample", "columns": ["title"]}


# --------------------------------------------------------------------------- #
# filters
# --------------------------------------------------------------------------- #
_FAR = [40_000, 3_000_000_000, 2**63 - 1, 2**63, 10**40, int("9" * 400)]


@pytest.mark.parametrize("field", _ENDS)
def test_a_filter_answers_what_is_true_for_a_number_of_any_size(session: Session, field: str) -> None:
    end = _ENDS[field]
    stored = [-end, -1, 0, 7, end - 1]
    for value in stored:
        _saved(session, **{field: value})

    def total(op: str, value: object) -> object:
        try:
            return _Samples().list(session, skip=0, limit=1, filters={f"{field}_{op}": value})[1]
        except Exception as exc:
            session.rollback()
            return exc

    asked = [7, *_FAR, *(-value for value in _FAR), -(2**63)]
    answers = {(op, value): total(op, value) for op in _COMPARED for value in asked}
    wrong = {
        question: answer
        for question, answer in answers.items()
        if answer != sum(_COMPARED[question[0]](row, question[1]) for row in stored)
    }
    assert wrong == {}
    assert total("in", [7, -1, *_FAR]) == sum(row in (7, -1, *_FAR) for row in stored)


@pytest.mark.parametrize(("field", "end"), _ENDS.items())
def test_a_number_the_column_can_hold_keeps_its_statement(field: str, end: int) -> None:
    column = getattr(_Sample, field)
    for value in (5, end - 1, -end):
        assert FilterField("f", column).condition(value).compare(column == value)
        assert FilterField("f", column, op="in").condition([value]).compare(column.in_([value]))
    decimal_filter = FilterField("f", _Sample.amount, op="gt")
    assert decimal_filter.condition(10**12).compare(_Sample.amount > 10**12)


# --------------------------------------------------------------------------- #
# through HTTP
# --------------------------------------------------------------------------- #
_ACTOR = Principal(id=uuid.uuid4(), role=EDITOR)
_URL = "/api/v1/samples"


def _principal(connection: HTTPConnection) -> Principal:
    return _ACTOR


class _SampleRead(_SampleCreate):
    id: uuid.UUID
    version: int


@pytest.fixture
def client(terp_db_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(settings, "DATABASE_URL", terp_db_url)
    monkeypatch.setattr(settings, "ENVIRONMENT", "local")
    reset_engine()
    SQLModel.metadata.create_all(get_engine(), tables=[_Sample.__table__, AuditEvent.__table__])
    router = APIRouter()

    @router.post("/", response_model=_SampleRead, status_code=201)
    def create(payload: _SampleCreate, session: SessionDep) -> _SampleRead:
        return _SampleRead.model_validate(_Samples().create(session, payload))

    @router.post("/form", response_model=_SampleRead, status_code=201)
    def form(session: WriteSessionDep, title: str = Form(max_length=80)) -> _SampleRead:
        return _SampleRead.model_validate(_Samples().create(session, _SampleCreate(title=title)))

    @router.patch("/{key}", response_model=_SampleRead)
    def update(key: uuid.UUID, payload: _SampleUpdate, session: SessionDep) -> _SampleRead:
        return _SampleRead.model_validate(_Samples().update(session, key, payload))

    @router.get("/", response_model=Page[_SampleRead])
    def listed(
        session: SessionDep,
        page: PaginationDep,
        count: int | None = None,
        any_of: list[int] | None = Query(None),
    ) -> Page[_SampleRead]:
        rows, total = _Samples().list(
            session, skip=page.skip, limit=page.limit, filters={"count_eq": count, "count_in": any_of}
        )
        return Page[_SampleRead].of([_SampleRead.model_validate(row) for row in rows], total, page)

    app = create_app(
        [ModuleSpec(name="samples", router=router, policy=Policy.default())],
        principal_provider=_principal,
        audit_sink=persist_audit,
    )
    try:
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        reset_engine()


def _counted() -> tuple[int, int]:
    """How many samples and audit rows there are."""
    with Session(get_engine()) as own:
        return len(own.exec(select(_Sample)).all()), len(own.exec(select(AuditEvent)).all())


def test_a_number_too_large_is_a_422_at_the_field_and_saves_nothing(client: TestClient) -> None:
    refused = client.post(f"{_URL}/", json={"count": 10**30})
    assert refused.status_code == 422, refused.text
    body = refused.json()
    assert body["code"] == "value_not_storable"
    ((only),) = body["details"]
    assert (only["code"], only["loc"]) == ("value_not_storable", "count")
    assert body["detail"] == only["msg"]
    assert only["msg"].startswith("count is a number outside -")
    assert _counted() == (0, 0)

    made = client.post(f"{_URL}/", json={"count": 1}).json()
    changed = client.patch(f"{_URL}/{made['id']}", json={"count": 10**30, "version": 1})
    assert (changed.status_code, changed.json()["code"]) == (422, "value_not_storable")
    assert _counted() == (1, 1)


def test_a_multipart_form_is_judged_at_the_row(client: TestClient) -> None:
    """Its body is not read before the guard, so the row is where such a text is found."""
    refused = client.post(f"{_URL}/form", files={"title": (None, "a\x00b")})
    if get_engine().dialect.name == "postgresql":
        assert refused.status_code == 422, refused.text
        assert [reason["loc"] for reason in refused.json()["details"]] == ["title"]
    else:
        assert refused.status_code == 201, refused.text


@pytest.mark.parametrize("query", ["count=3000000000", "any_of=3000000000&any_of=" + "9" * 40])
def test_a_list_asked_for_a_number_that_no_row_has_is_empty(client: TestClient, query: str) -> None:
    client.post(f"{_URL}/", json={"count": 1})
    found = client.get(f"{_URL}/?{query}")
    assert found.status_code == 200, found.text
    assert found.json()["total"] == 0
