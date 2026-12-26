"""Every row-scoped table a SELECT reads carries the scope of its model (ADR 0204 decision 6).

Wherever the SELECT names the model: in a function, in ORDER BY or HAVING, in the ON of a Core join.
The request session judges a read by the same rules on SQLAlchemy 2.0 and 2.1. Each read here has to
give what a plain session reads from a database without the rows its reader may not see.
"""

# No `from __future__ import annotations`: SQLModel resolves annotations at class creation.
import datetime
import pickle
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import (
    Column,
    Integer,
    MetaData,
    Select,
    Table,
    and_,
    case,
    column,
    event,
    except_,
    exists,
    false,
    func,
    inspect,
    intersect,
    lateral,
    literal,
    literal_column,
    not_,
    null,
    or_,
    table as core_table,
    text,
    true,
    union,
    union_all,
    values,
)
from sqlalchemy.ext.compiler import compiles, deregister
from sqlalchemy.orm import (
    aliased,
    column_property,
    foreign,
    joinedload,
    lazyload,
    outerjoin,
    registry,
    relationship,
    selectinload,
    subqueryload,
    with_loader_criteria,
)
from sqlalchemy.sql.functions import FunctionElement
from sqlalchemy.types import TypeDecorator
from sqlmodel import Field, Session, SQLModel, create_engine, select

from terp.core import BaseTable, SoftDeleteMixin, scoping
from terp.core._class_scope import _models_named_by
from terp.core._statement_sql import RowScope, _is_about
from terp.core._internal.row_reader import bind_request_reader, vouched_owner_read
from terp.core._internal.session_guard import UnscopedReadError, WriteGuardedSession
from terp.core.audit import audit_actor_ctx
from terp.core.row_access import _serve
from terp.core.scoping import including_archived_rows
from terp.capabilities.tenancy import tenant_context

from .test_core_table_reads import ME, OTHER, TENANT_A, TENANT_B, Draft, Entry, Ledger, Link, Share, Tag
from .write_fixtures import seed_rows

L = Ledger.__table__


class Binder(SoftDeleteMixin, BaseTable, table=True):
    """Row-scoped itself, and it counts models that its column properties name in the WHERE only."""

    __tablename__ = "place_scope_binder"
    ledger_id: uuid.UUID


class Shelf(BaseTable, table=True):
    """Its column property names a row-scoped model inside a function only."""

    __tablename__ = "place_scope_shelf"


class _Counted(TypeDecorator):
    """A column type that writes a query of its own around its column."""

    impl = Integer
    cache_ok = True

    def column_expression(self, column: object) -> object:
        return column + select(func.count(Entry.id)).scalar_subquery()


class _DraftsThroughCore(TypeDecorator):
    """The same, over the Core table of a model whose scope depends on who reads."""

    impl = Integer
    cache_ok = True

    def column_expression(self, column: object) -> object:
        return column + select(func.count(Draft.__table__.c.id)).scalar_subquery()


class _EntriesByName(TypeDecorator):
    """The same, over a table that it names in a string."""

    impl = Integer
    cache_ok = True

    def column_expression(self, _column: object) -> object:
        return select(func.count(core_table(Entry.__tablename__, column("id")).c.id)).scalar_subquery()


class _EntriesAndTags(TypeDecorator):
    """The same, over a row-scoped table and then over one that is not."""

    impl = Integer
    cache_ok = True

    def column_expression(self, _column: object) -> object:
        counts = [select(func.count(model.__table__.c.id)).scalar_subquery() for model in (Entry, Tag)]
        return counts[0] + counts[1]


class Scale(BaseTable, table=True):
    __tablename__ = "place_scope_scale"
    rows: int = Field(default=0, sa_type=_EntriesAndTags)


class Gauge(BaseTable, table=True):
    __tablename__ = "place_scope_gauge"
    drafts: int = Field(default=0, sa_type=_DraftsThroughCore)


class Dial(BaseTable, table=True):
    """Its column type reads a model that it is related to."""

    __tablename__ = "place_scope_dial"
    entries: int = Field(default=0, sa_type=_EntriesByName)


class Meter(BaseTable, table=True):
    __tablename__ = "place_scope_meter"
    entries: int = Field(default=0, sa_type=_Counted)


class Kept(SoftDeleteMixin, BaseTable, table=True):
    """Row-scoped, and only refreshed here: its column properties count rows of three kinds."""

    __tablename__ = "place_scope_kept"


class Desk(BaseTable, table=True):
    """Related to one model of each kind of scope."""

    __tablename__ = "place_scope_desk"


class Plain:
    """Mapped without SQLModel, so it cannot declare a row scope."""


registry().map_imperatively(Plain, Table("place_scope_plain", MetaData(), Column("id", Integer, primary_key=True)))
Binder.ledgers = column_property(
    select(func.count()).where(func.coalesce(Ledger.id, null()) == Binder.ledger_id).scalar_subquery()
)
Shelf.entries = column_property(
    select(func.count()).where(func.abs(Entry.amount) > 0).scalar_subquery()
)
Kept.entries = column_property(select(func.count(Entry.id)).scalar_subquery())
Kept.through_core = column_property(select(func.count(Entry.__table__.c.id)).scalar_subquery())
Kept.others = column_property(select(func.count(aliased(Kept).id)).scalar_subquery())
Kept.of_its_own = column_property(select(func.count(Kept.id)).correlate(None).scalar_subquery())
Kept.binders = column_property(select(func.count(Binder.__table__.c.id)).scalar_subquery())
for _name, _model in (("entries", Entry), ("shares", Share), ("drafts", Draft)):
    _seen = relationship(_model, primaryjoin=foreign(_model.version) == Desk.version, viewonly=True, uselist=True)
    setattr(Desk, _name, _seen)
Dial.rows = relationship(Entry, primaryjoin=foreign(Entry.version) == Dial.version, viewonly=True, uselist=True)
_MODELS = (Ledger, Entry, Share, Draft, Tag, Link, Binder, Shelf, Meter, Gauge, Dial, Scale, Kept, Desk)
_TABLES = [*(model.__table__ for model in _MODELS), inspect(Plain).local_table]
SCOPED = (Entry, Share, Draft)  # by soft-delete, by tenant, by owner


@pytest.fixture
def engine(terp_db_url: str) -> Iterator[object]:
    """Of each scoped model two rows the reader may see, and one with a large amount it may not."""
    value = create_engine(terp_db_url)
    SQLModel.metadata.create_all(value, tables=_TABLES)
    first, second = Ledger(label="first"), Ledger(label="second")
    now = datetime.datetime.now(datetime.UTC)
    with Session(value) as session:
        seed_rows(session, [first, second, Tag(label="tag"), Binder(ledger_id=first.id), Shelf(), Meter(), Gauge(), Dial(), Scale(), Desk()])
        session.flush()
        for amount in (10, 20):
            seed_rows(session, [Share(tenant_id=TENANT_A, amount=amount), Draft(owner_id=ME, amount=amount)])
            seed_rows(session, [Entry(ledger_id=first.id, kind="fee", amount=amount)])
        seed_rows(session, [Share(tenant_id=TENANT_B, amount=1000), Draft(owner_id=OTHER, amount=1000)])
        seed_rows(session, [Entry(ledger_id=second.id, kind="fee", amount=1000, deleted_at=now)])
        session.commit()
    try:
        yield value
    finally:
        value.dispose()


def _read(session: Session, statement: object, tenant: uuid.UUID = TENANT_A, reader: uuid.UUID | None = ME) -> list[tuple]:
    with session, tenant_context(tenant):
        actor = audit_actor_ctx.set(reader)
        try:
            return sorted(tuple(row) for row in session.execute(statement).unique().all())
        finally:
            audit_actor_ctx.reset(actor)


def _leave_only_the_scoped_rows(engine: object) -> None:
    with engine.begin() as connection:
        for table in (model.__table__ for model in SCOPED):
            connection.execute(table.delete().where(table.c.amount == 1000))


def _two_uses_of_one_cte(model: type) -> object:
    many = select(literal(1).label("one"), func.count().label("rows")).where(func.abs(model.amount) > 0).cte("many")
    again = many.alias("again")
    return select(many.c.rows, again.c.rows).join(again, many.c.one == again.c.one)


def _columns_of_a_subquery(model: type) -> object:
    inner = select(func.sum(model.__table__.c.amount).label("total")).where(func.abs(model.amount) > 0).subquery()
    return select(func.coalesce(inner.c.total, 0)).where(inner.c.total > 0).order_by(inner.c.total)


def _alias_in_the_where(model: type) -> object:
    other = aliased(model)
    return select(func.count()).where(other.amount > 0)


def _exists_over_an_alias(model: type) -> object:
    other = aliased(model)
    return select(Ledger.label).where(exists().where(other.amount > 100))


def _joined_load_beside_an_alias(model: type) -> object:
    other = aliased(model)
    loaded = select(Ledger).options(joinedload(Ledger.entries)).where(exists().where(func.abs(other.amount) > 100))
    return loaded.with_only_columns(Ledger.label)


def _in_a_loader_option(model: type) -> object:
    return select(Tag.label).options(with_loader_criteria(Tag, exists().where(func.abs(model.amount) > 100)))


def _in_a_values_list(model: type) -> object:
    count = select(func.count()).where(func.abs(model.amount) > 0).scalar_subquery()
    return select(column("x")).select_from(values(column("x", Integer), name="v").data([(count,)]).cte("rows"))


#: One read for each place, over a model: `model.amount` names it, `model.__table__` does not.
PLACES = {
    "the WHERE": lambda m: select(func.count()).where(m.amount > 0),
    "the WHERE, of a Core column": lambda m: select(func.sum(m.__table__.c.amount)).where(m.amount > 0),
    "the WHERE, as an alias": _alias_in_the_where,
    "a function in the WHERE": lambda m: select(func.count()).where(func.abs(m.amount) > 0),
    "an OR": lambda m: select(func.count()).where(or_(m.amount > 5, m.amount < 0)),
    "a CASE": lambda m: select(func.sum(case((m.amount > 0, m.amount), else_=0))),
    "a FILTER": lambda m: select(func.count().filter(m.amount > 0)),
    "a window": lambda m: select(func.row_number().over(order_by=m.amount)),
    "ORDER BY": lambda m: select(m.__table__.c.amount).order_by(m.amount),
    "GROUP BY": lambda m: select(func.sum(m.__table__.c.amount)).group_by(m.amount),
    "HAVING": lambda m: select(func.sum(m.__table__.c.amount)).having(func.count(m.id) > 0),
    "the FROM of a Core column": lambda m: select(func.sum(m.__table__.c.amount)).select_from(m),
    "ON, of a Core table": lambda m: select(Ledger.label, m.__table__.c.amount).join(m.__table__, m.amount > 0),
    "ON, of a join in the FROM": lambda m: select(func.count()).select_from(L.join(m.__table__, m.amount > 0)),
    "ON, of a join in parentheses": lambda m: select(func.count()).select_from(
        Tag.__table__.join(L.join(m.__table__, m.amount > 0).self_group(), true())
    ),
    "the start of a join": lambda m: select(func.count()).join_from(m.__table__, Ledger, m.amount > 0),
    "beside a join": lambda m: select(Ledger.label).join(Tag, true()).where(func.abs(m.amount) > 100),
    "beside replaced columns": lambda m: (
        select(Ledger).join(m, m.amount > 0).with_only_columns(func.sum(m.__table__.c.amount)).where(func.abs(m.amount) > 0)
    ),
    "an EXISTS": lambda m: select(Ledger.label).where(exists().where(m.amount > 100)),
    "a NOT EXISTS": lambda m: select(Ledger.label).where(~exists().where(func.abs(m.amount) > 100)),
    "an EXISTS over an alias": _exists_over_an_alias,
    "an EXISTS in its own SELECT": lambda m: select(m.amount).where(exists().where(func.abs(m.amount) > 100)),
    "an EXISTS in a FILTER": lambda m: select(func.count().filter(exists().where(func.abs(m.amount) > 100))).select_from(Ledger),
    "a scalar subquery": lambda m: select(Ledger.label, select(func.count()).where(m.amount > 0).scalar_subquery()),
    "a subquery in the FROM": lambda m: select(func.count()).select_from(
        select(Ledger.id).where(exists().where(func.abs(m.amount) > 100)).subquery()
    ),
    "a subquery whose columns are read": _columns_of_a_subquery,
    "a CTE that is read twice": _two_uses_of_one_cte,
    "a UNION": lambda m: union_all(select(func.count()).where(m.amount > 0), select(func.max(m.amount))),
    "beside a joined load": _joined_load_beside_an_alias,
    "ON, of an outer join of a Core table": lambda m: select(Ledger.label, m.__table__.c.amount).outerjoin(
        m.__table__, m.amount > 0
    ),
    "an outer join that looks for no row": lambda m: (
        select(Ledger.label).outerjoin(m.__table__, m.amount > 100).where(m.id.is_(None))
    ),
    "ON, of an outer join of the mapper": lambda m: select(Ledger.label, m.amount).select_from(
        outerjoin(Ledger, m, m.amount > 0)
    ),
    "a join inside an outer join": lambda m: select(L.c.label, m.__table__.c.amount).select_from(
        L.outerjoin(Tag.__table__.join(m.__table__, m.amount > 100), true())
    ),
    "before an outer join": lambda m: select(m.__table__.c.amount, Tag.label).outerjoin(Tag, m.amount < 0),
    "an outer join before a join": lambda m: (
        select(Ledger.label, m.amount).outerjoin(m, m.amount > 0).join(Tag, true())
    ),
    "an outer join before an outer join": lambda m: (
        select(Ledger.label, func.sum(m.amount)).outerjoin(m, m.amount > 0).outerjoin(Tag, true()).group_by(Ledger.label)
    ),
    "a loader option": _in_a_loader_option,
    "a VALUES list": _in_a_values_list,
}


@pytest.mark.parametrize("place", sorted(PLACES))
def test_a_model_is_scoped_wherever_its_select_names_it(engine, place: str) -> None:
    statements = [PLACES[place](model) for model in SCOPED]
    unscoped = [_read(Session(engine), statement) for statement in statements]
    scoped = [_read(WriteGuardedSession(engine), statement) for statement in statements]
    _leave_only_the_scoped_rows(engine)
    expected = [_read(Session(engine), statement) for statement in statements]
    assert scoped == expected
    assert all(rows != all_rows for rows, all_rows in zip(expected, unscoped, strict=True))


def _null_share_kept(**correlate: object) -> object:
    """The ledgers, each beside no share at all, that have a tag. The inner SELECT refers to the share."""
    inner = select(Tag.id).where(func.coalesce(Share.amount, 0) == 0)
    for method, model in correlate.items():
        inner = getattr(inner, method)(model)
    return select(Ledger.label).outerjoin(Share, Share.amount < 0).where(inner.exists())


OUTER = {
    "by itself": lambda: _null_share_kept(),
    "correlate()": lambda: _null_share_kept(correlate=Share),
    "correlate_except()": lambda: _null_share_kept(correlate_except=Tag),
}


@pytest.mark.parametrize("how", sorted(OUTER))
def test_a_model_of_the_select_around_is_scoped_there_and_not_again(engine, how: str) -> None:
    # The scope of the share stands in its own SELECT. Repeated inside, it would drop a ledger
    # without a share, whose tenant is empty.
    assert _read(WriteGuardedSession(engine), OUTER[how]()) == [("first",), ("second",)]


def test_a_subquery_beside_a_model_reads_rows_of_its_own_unless_it_is_lateral(engine) -> None:
    tags = select(func.count().label("n")).select_from(Tag).where(func.coalesce(Share.amount, 0) > 100)
    own = [tags.subquery(), tags.correlate(Share).subquery()]
    # A plain subquery reads the shares again, and finds none its reader may see above 100.
    reads = [select(Share.amount, subquery.c.n).order_by(Share.amount) for subquery in own]
    if engine.dialect.name == "postgresql":  # SQLite has no LATERAL
        reads += [select(Share.amount, subquery.c.n) for subquery in (lateral(tags), tags.lateral())]
    for statement in reads:
        assert _read(WriteGuardedSession(engine), statement) == [(10, 0), (20, 0)]


@pytest.mark.parametrize("model", SCOPED)
def test_the_rows_of_a_function_are_read_beside_a_scoped_model(engine, model: type) -> None:
    if engine.dialect.name == "postgresql":
        amounts = func.unnest(select(func.array_agg(model.amount)).scalar_subquery())
        amounts = amounts.table_valued("value").render_derived()
    else:
        amounts = func.json_each(select(func.json_group_array(model.amount)).scalar_subquery()).table_valued("value")
    assert _read(WriteGuardedSession(engine), select(amounts.c.value)) == [(10,), (20,)]
    beside = select(func.count(model.id)).join(amounts, amounts.c.value == model.amount)
    assert _read(WriteGuardedSession(engine), beside) == [(2,)]


def test_a_function_by_itself_in_the_from_is_read_beside_a_scoped_model(engine) -> None:
    one = func.generate_series(1, 1) if engine.dialect.name == "postgresql" else func.json_each("[1]")
    with WriteGuardedSession(engine) as session:
        assert session.exec(select(func.count(Entry.id)).select_from(one, Entry)).one() == 2


def test_a_column_property_that_names_a_model_inside_a_function_is_scoped(engine) -> None:
    with WriteGuardedSession(engine) as session:
        assert session.exec(select(Shelf)).one().entries == 2


@pytest.mark.parametrize("table", [Entry.__table__, Entry.__table__.alias()], ids=["the table", "an alias"])
def test_a_core_table_joined_over_a_relationship_is_scoped(engine, table) -> None:
    joined = select(Ledger.label, func.count(table.c.id)).join(table, Ledger.entries).group_by(Ledger.label)
    assert _read(WriteGuardedSession(engine), joined) == [("first", 2)]


FULL = {
    "of the Core table": lambda: select(func.count()).select_from(
        L.join(Entry.__table__, Entry.ledger_id == Ledger.id, full=True)
    ),
    "after the model": lambda: (
        select(func.count())
        .join_from(Entry.__table__, Ledger, Entry.ledger_id == Ledger.id)
        .join(Tag, Tag.id == Ledger.id, full=True)
    ),
    "of the mapper": lambda: select(Ledger.label).select_from(outerjoin(Ledger, Entry, Entry.ledger_id == Ledger.id, full=True)),
}


@pytest.mark.parametrize("full", sorted(FULL))
def test_a_row_scoped_model_in_a_full_join_is_refused(engine, full: str) -> None:
    with WriteGuardedSession(engine) as session, pytest.raises(UnscopedReadError, match="full join"):
        session.exec(FULL[full]()).all()


def test_a_full_join_without_row_scope_is_read(engine) -> None:
    both = select(Ledger.label, Tag.label).select_from(outerjoin(Ledger, Tag, Ledger.id == Tag.id, full=True))
    with WriteGuardedSession(engine) as session:
        assert len(session.exec(both).all()) == 3


def test_a_full_join_after_an_outer_join_keeps_the_rows_of_both_sides(engine) -> None:
    entries = outerjoin(Ledger, Entry, Entry.ledger_id == Ledger.id)
    both = select(Ledger.label, Entry.amount, Tag.label).select_from(outerjoin(entries, Tag, Ledger.id == Tag.id, full=True))
    with WriteGuardedSession(engine) as session:
        rows = {tuple(row) for row in session.exec(both).all()}
    assert rows == {("first", 10, None), ("first", 20, None), ("second", None, None), (None, None, "tag")}


def test_sql_that_a_column_type_writes_is_refused_when_it_reads_a_row_scoped_model(engine) -> None:
    with WriteGuardedSession(engine) as session:
        with pytest.raises(UnscopedReadError, match="Entry through Core, or in SQL that the statement does not show"):
            session.exec(select(Meter)).all()


def test_sql_that_a_column_type_writes_is_judged_for_each_reader(engine) -> None:
    # The SQL is compiled for the first reader and sent again for the next.
    def drafts(reader: uuid.UUID | None, serve: Callable = lambda session: session) -> object:
        try:
            return _read(serve(WriteGuardedSession(engine)), select(Gauge.drafts), reader=reader)
        except UnscopedReadError as refused:
            return str(refused).partition(" through Core")[0]

    refused = "A read reaches what the request session cannot scope: Draft"
    for _twice in range(2):
        assert drafts(None) == [(3,)]  # without an actor there is no one to narrow to (ADR 0238)
        assert drafts(ME) == refused
        assert drafts(None, _serve) == refused  # a session that serves a caller, and no reader is bound
    with WriteGuardedSession(engine) as session, bind_request_reader(None, None):
        with vouched_owner_read(Draft):
            assert session.exec(select(Gauge.drafts)).one() == 3
        with pytest.raises(UnscopedReadError, match="Draft through Core"):
            session.exec(select(Gauge.drafts)).one()
    assert _read(WriteGuardedSession(engine), select(func.count(Gauge.id))) == [(1,)]  # it is not in this one


def test_a_table_that_a_column_type_names_in_a_string_is_refused(engine) -> None:
    with WriteGuardedSession(engine) as session:
        assert session.exec(select(func.count(Dial.id))).one() == 1
        for read in (select(Dial), select(Dial).options(selectinload(Dial.rows)), select(Dial.entries)):
            with pytest.raises(UnscopedReadError, match="Entry through Core, or in SQL that the statement does not"):
                session.exec(read).all()


def test_each_table_that_a_column_type_reads_is_judged(engine) -> None:
    with WriteGuardedSession(engine) as session, pytest.raises(UnscopedReadError, match="Entry through Core, or in SQL"):
        session.exec(select(Scale.rows)).all()


def test_a_table_of_the_same_name_in_another_schema_is_no_scoped_model(engine) -> None:
    class Namesake:
        pass

    apart = MetaData(schema="elsewhere")
    registry().map_imperatively(Namesake, Table(Entry.__tablename__, apart, Column("id", Integer, primary_key=True)))
    postgres = engine.dialect.name == "postgresql"
    with engine.connect() as connection:
        connection.exec_driver_sql("CREATE SCHEMA elsewhere" if postgres else "ATTACH ':memory:' AS elsewhere")
        apart.create_all(connection)
        with WriteGuardedSession(connection) as session:
            try:
                rows = session.exec(select(func.count(Namesake.id))).one()
            except UnscopedReadError as refused:
                rows = str(refused)
    assert rows == 0


def _under(monkeypatch: pytest.MonkeyPatch, **rules: Callable[[], object]) -> None:
    """Register a row predicate for each model that *rules* names."""

    def predicate(model: type, query: object) -> object:
        rule = rules.get(model.__name__)
        return query if rule is None else query.where(rule())

    monkeypatch.setattr(scoping, "_scope_predicates", [*scoping._scope_predicates, predicate])


def _archive_a_binder_of(engine: object, label: str) -> None:
    with Session(engine) as session:
        key = session.exec(select(Ledger.id).where(Ledger.label == label)).one()
        seed_rows(session, [Binder(ledger_id=key, deleted_at=datetime.datetime.now(datetime.UTC))])
        session.commit()


def test_a_row_predicate_gets_a_model_and_the_select_of_it(engine, monkeypatch) -> None:
    """It may look at the fields of the model, and may name a column the short way of ``filter_by``."""

    def predicate(model: type, query: object) -> object:
        return query.filter_by(label="first") if "label" in model.model_fields else query

    monkeypatch.setattr(scoping, "_scope_predicates", [*scoping._scope_predicates, predicate])
    with WriteGuardedSession(engine) as session:
        assert session.exec(select(Ledger.label)).all() == ["first"]
        # A class that is mapped without SQLModel has no such fields, and no predicate is asked about it.
        assert session.exec(select(func.count(Plain.id))).one() == 0


NAMED_BY_A_PREDICATE = {
    "the model": lambda: exists().where(Binder.ledger_id == Ledger.id),
    "an alias": lambda: exists().where(aliased(Binder).ledger_id == Ledger.id),
    "a list of keys": lambda: Ledger.id.in_(select(Binder.ledger_id)),
}


@pytest.mark.parametrize("how", sorted(NAMED_BY_A_PREDICATE))
def test_a_model_that_a_row_predicate_names_is_scoped_there(engine, monkeypatch, how: str) -> None:
    _archive_a_binder_of(engine, "second")
    _under(monkeypatch, Ledger=NAMED_BY_A_PREDICATE[how])
    with WriteGuardedSession(engine) as session:
        assert session.exec(select(Ledger.label)).all() == ["first"]
        assert session.exec(select(func.count(Ledger.id))).one() == 1
        assert [ledger.label for ledger in session.exec(select(Ledger)).all()] == ["first"]


@pytest.mark.parametrize(("label", "tags"), [("first", ["tag"]), ("second", [])])
def test_a_row_predicate_that_leads_to_another_one_is_followed(engine, monkeypatch, label: str, tags: list) -> None:
    _archive_a_binder_of(engine, "second")
    _under(monkeypatch, Tag=lambda: exists().where(Ledger.label == label), Ledger=NAMED_BY_A_PREDICATE["the model"])
    with WriteGuardedSession(engine) as session:
        assert session.exec(select(Tag.label)).all() == tags


def test_what_a_row_predicate_names_is_worked_out_once(engine, monkeypatch) -> None:
    """A predicate makes its condition anew for every read, and it names the same models each time."""
    looked_into, children = [], Select.get_children

    def counted(select_: Select, **how: object) -> object:
        looked_into.append(select_)
        return children(select_, **how)

    _archive_a_binder_of(engine, "second")
    _under(monkeypatch, Ledger=lambda: Ledger.id.in_(select(Binder.ledger_id.label("asked"))))
    read = select(Ledger.label)
    with WriteGuardedSession(engine) as session:
        assert session.exec(read).all() == ["first"]
        monkeypatch.setattr(Select, "get_children", counted)
        assert session.exec(read).all() == ["first"]
    assert looked_into
    assert not [select_ for select_ in looked_into if "asked" in select_.selected_columns]


class _Names(FunctionElement):
    """An element of an app's own. It says that its cache key is complete, and that is wrong."""

    inherit_cache = True

    def __init__(self, model: type) -> None:
        super().__init__()
        self.names = model.id

    def get_children(self, **kw: object) -> list:
        return [*super().get_children(**kw), self.names]


class _Listed(TypeDecorator):
    """A type of an app's own whose cache key holds a list, so that it cannot be looked up."""

    impl = Integer
    cache_ok = True

    def __init__(self, values: list[int]) -> None:
        super().__init__()
        self.values = values


def _named(condition: object) -> list[str]:
    return sorted(mapper.class_.__name__ for mapper in _models_named_by(condition))


def test_what_a_condition_names_is_remembered_by_what_it_says(monkeypatch) -> None:
    monkeypatch.setattr(scoping, "_mapped", {})
    monkeypatch.setattr(scoping, "_MOST_SHAPES", 2)
    for number in (1, 2):
        assert _named(and_(Entry.ledger_id == Ledger.id, Entry.amount > number)) == ["Entry", "Ledger"]
    assert len(scoping._mapped["criteria"]) == 1
    assert _named(aliased(Binder).ledger_id == Ledger.id) == ["Binder", "Ledger"]
    assert len(scoping._mapped["criteria"]) == 2
    assert _named(Ledger.label == "first") == ["Ledger"]
    assert len(scoping._mapped["criteria"]) == 1, "at the limit all are forgotten"


def test_a_condition_whose_key_does_not_say_everything_is_looked_into_every_time(monkeypatch) -> None:
    monkeypatch.setattr(scoping, "_mapped", {})
    for model in (Entry, Ledger):
        assert _named(_Names(model) > 0) == [model.__name__]
        assert _named(and_(model.id.is_not(None), literal(1, _Listed([1, 2])) == 1)) == [model.__name__]
    assert scoping._mapped["criteria"] == {}


OF_ITS_OWN_COLUMNS = {
    "a comparison": (lambda: Entry.deleted_at.is_(None), True),
    "two choices": (lambda: or_(Entry.amount > 0, not_(and_(Entry.kind == "fee", Entry.amount.in_([1, 2])))), True),
    "nothing": (lambda: select(Entry).where(false()).whereclause, True),
    "a column of another model": (lambda: Entry.ledger_id == Ledger.id, False),
    "a column of an alias": (lambda: Entry.amount == aliased(Entry).amount, False),
    "a nested SELECT": (lambda: exists().where(Ledger.id == Entry.ledger_id), False),
    "a list of keys": (lambda: Entry.ledger_id.in_(select(Ledger.id)), False),
    "a function": (lambda: func.abs(Entry.amount) > 0, False),
    "text": (lambda: and_(Entry.amount > 0, text("1 = 1")), False),
    "a literal column": (lambda: literal_column("(SELECT 1)") == Entry.amount, False),
}


@pytest.mark.parametrize("condition", sorted(OF_ITS_OWN_COLUMNS))
def test_only_a_condition_on_its_own_columns_is_known_to_name_no_other_model(condition: str) -> None:
    build, known = OF_ITS_OWN_COLUMNS[condition]
    assert _is_about(Entry.__table__, build()) is known


THROUGH_CORE = {
    "Binder through Core": lambda: exists().where(Binder.__table__.c.ledger_id == Ledger.id),
    "literal SQL": lambda: text("1 = (SELECT 1)"),
}


@pytest.mark.parametrize("refusal", sorted(THROUGH_CORE))
def test_a_row_predicate_that_reads_through_core_is_refused(engine, monkeypatch, refusal: str) -> None:
    _under(monkeypatch, Ledger=THROUGH_CORE[refusal])
    with WriteGuardedSession(engine) as session, pytest.raises(UnscopedReadError, match=refusal):
        session.exec(select(Ledger.label)).all()


def test_a_row_predicate_of_two_choices_stays_one_condition(engine, monkeypatch) -> None:
    with Session(engine) as session:
        seed_rows(session, [Tag(label="mine"), Tag(label="other")])
        session.commit()
    _under(monkeypatch, Tag=lambda: or_(Tag.label == "tag", Tag.label == "mine"))
    with WriteGuardedSession(engine) as session:
        assert session.exec(select(Tag.label).where(Tag.label != "mine")).all() == ["tag"]


def test_the_scope_is_written_as_the_same_condition_in_the_statement_is(engine) -> None:
    # A database finds the index for a condition by how it is written.
    sent: list[str] = []
    event.listen(engine, "before_cursor_execute", lambda _c, _cursor, statement, *_rest: sent.append(statement))
    _read(WriteGuardedSession(engine), select(Share.amount))
    _read(Session(engine), select(Share.amount).where(Share.tenant_id == TENANT_A))
    assert sent[0].split() == sent[1].split()


def test_a_model_without_row_scope_is_read_wherever_it_stands(engine) -> None:
    with WriteGuardedSession(engine) as session:
        assert session.exec(select(func.count()).where(func.length(Ledger.label) > 0)).one() == 2
        assert session.exec(select(func.count()).where(func.abs(Plain.id) > 0)).one() == 0
        outer = select(Tag.label, L.c.label).outerjoin(L, Ledger.label == "none")
        assert session.exec(outer).all() == [("tag", None)]
        # A column property refers to its own row, which the SELECT around it has scoped.
        assert session.exec(select(Binder)).one().ledgers == 1
        # So does the condition of a loader option.
        linked = with_loader_criteria(Entry, exists().where(func.coalesce(Ledger.id, null()) == Entry.ledger_id))
        assert len(session.exec(select(Entry).options(linked)).all()) == 2


def test_an_alias_of_a_subquery_is_scoped_by_that_subquery(engine) -> None:
    amounts = aliased(Entry, select(Entry.id, Entry.amount).subquery())
    with WriteGuardedSession(engine) as session:
        assert session.exec(select(func.count()).where(func.abs(amounts.amount) > 0)).one() == 2


def test_the_statement_itself_stays_as_it_is(engine) -> None:
    named, inner = aliased(Ledger), select(func.count()).where(func.abs(Entry.amount) > 0)
    statement = select(named.label, inner.scalar_subquery()).where(named.label == "first")
    before = str(statement)
    with WriteGuardedSession(engine) as session:
        assert session.exec(statement).all() == [("first", 2)]
        assert session.exec(statement).all() == [("first", 2)]
    assert str(statement) == before and "deleted_at" not in before


def _by_alias(model: type) -> object:
    one, other = aliased(model), aliased(model)
    both = exists().where(func.abs(other.amount) >= func.abs(one.amount))
    return select(func.count(), func.max(one.amount)).where(func.abs(one.amount) > 0, both)


@pytest.mark.parametrize("build", [PLACES["a function in the WHERE"], PLACES["a FILTER"], _by_alias])
def test_sql_compiled_for_one_reader_is_sent_with_the_scope_of_the_next(engine, build: Callable) -> None:
    def rows(model: type, tenant: uuid.UUID, reader: uuid.UUID | None) -> int:
        return _read(WriteGuardedSession(engine), build(model), tenant, reader)[0][0]

    for _twice in range(2):
        assert [rows(Share, tenant, ME) for tenant in (TENANT_A, TENANT_B, uuid.uuid4())] == [2, 1, 0]
        # Without an actor there is no one to narrow to (ADR 0238).
        assert [rows(Draft, TENANT_A, reader) for reader in (ME, None, OTHER, uuid.uuid4())] == [2, 3, 1, 0]


COMPOUND = {
    "union": (union, [10, 20], [10, 20, 1000]),
    "union all": (union_all, [10, 20], [10, 20, 1000]),
    "except": (except_, [], [1000]),
    "intersect": (intersect, [10, 20], []),
}


@pytest.mark.parametrize("how", sorted(COMPOUND))
def test_each_tenant_reads_its_own_rows_from_a_union(engine, how: str) -> None:
    """Two models in one compound SELECT, read by two tenants by turns."""
    combine, *expected = COMPOUND[how]
    both = combine(select(Share.amount), select(Entry.amount))
    for _twice in range(2):
        answers = [_read(WriteGuardedSession(engine), both, tenant) for tenant in (TENANT_A, TENANT_B)]
        assert [[amount for (amount,) in rows] for rows in answers] == expected


LOADERS = [lazyload, selectinload, subqueryload, joinedload]


@pytest.mark.parametrize("loader", LOADERS)
def test_a_relationship_is_loaded_with_the_scope_of_its_read(engine, loader: Callable) -> None:
    with WriteGuardedSession(engine) as session, tenant_context(TENANT_A):
        actor = audit_actor_ctx.set(ME)
        try:
            relations = (loader(Desk.entries), loader(Desk.shares), loader(Desk.drafts))
            desk = session.exec(select(Desk).options(*relations).limit(1)).unique().one()
            assert [sorted(row.amount for row in rows) for rows in (desk.entries, desk.shares, desk.drafts)] == [[10, 20]] * 3
        finally:
            audit_actor_ctx.reset(actor)


def test_a_later_load_is_narrowed_by_both_scopes(engine) -> None:
    with WriteGuardedSession(engine) as session:
        actor = audit_actor_ctx.set(ME)
        try:
            with tenant_context(TENANT_A), including_archived_rows(Entry):
                desk = session.exec(select(Desk)).one()
            with tenant_context(TENANT_B):
                assert desk.shares == []  # of tenant A by the first read, and of tenant B by this one
                assert len(desk.entries) == 2  # the first read left the archived ones in, and this one does not
            audit_actor_ctx.set(None)
            assert sorted(draft.amount for draft in desk.drafts) == [10, 20]  # no reader now, but one before
        finally:
            audit_actor_ctx.reset(actor)


def test_a_limit_counts_only_rows_in_scope(engine) -> None:
    ledger = select(Binder).order_by(Binder.id).limit(1)
    entries = select(Entry).options(joinedload(Entry.ledger).joinedload(Ledger.entries)).order_by(Entry.amount.desc())
    with WriteGuardedSession(engine) as session:
        assert session.exec(ledger).one().ledgers == 1
        largest = session.exec(entries.limit(1)).unique().one()
        assert (largest.amount, len(largest.ledger.entries)) == (20, 2)


def test_a_core_table_beside_a_joined_load_with_a_limit_is_refused(engine) -> None:
    # SQLAlchemy reads it in a subquery, where no model is named (ADR 0204 decision 6).
    ledgers = select(Ledger).options(joinedload(Ledger.entries)).limit(1)
    with WriteGuardedSession(engine) as session, pytest.raises(UnscopedReadError, match="Share through Core"):
        session.exec(ledgers.where(Share.__table__.c.amount > 0)).unique().all()
    with WriteGuardedSession(engine) as session, tenant_context(TENANT_A):
        assert len(session.exec(ledgers.where(func.abs(Share.amount) > 0)).unique().all()) == 1


def test_a_refresh_reads_the_row_itself_and_scopes_what_it_counts(engine) -> None:
    with WriteGuardedSession(engine) as session:
        now = datetime.datetime.now(datetime.UTC)
        row = Kept(deleted_at=now)
        for added in (row, Binder(ledger_id=uuid.uuid4(), deleted_at=now)):
            Session.add(session, added)
        session.flush()
        for _twice in range(2):  # the second time with what the first load left on the row
            session.refresh(row)
            assert (row.entries, row.through_core, row.binders, row.others, row.of_its_own) == (2, 2, 1, 0, 0)


def test_the_sql_of_a_refresh_is_never_sent_for_another_read(engine) -> None:
    with WriteGuardedSession(engine) as session:
        row = Binder(ledger_id=uuid.uuid4(), deleted_at=datetime.datetime.now(datetime.UTC))
        Session.add(session, row)
        session.flush()
        session.refresh(row)
        assert session.exec(select(Binder).where(Binder.id == row.id)).all() == []
    rows, table = [(Binder.__table__, Binder.deleted_at.is_(None), inspect(Binder))], Binder.__table__
    of_another_model = [(*rows[0][:2], inspect(Entry))]
    keys = [RowScope(rows), RowScope(rows, spared=[table]), RowScope(of_another_model)]
    assert len({scope._generate_cache_key().key for scope in keys}) == 3


def test_a_row_that_no_scope_was_read_for_can_be_pickled(engine) -> None:
    with WriteGuardedSession(engine) as session:
        assert pickle.dumps(session.exec(select(Tag)).one())


def test_an_app_s_own_criteria_stand_beside_the_scope(engine) -> None:
    small = with_loader_criteria(Entry, Entry.amount < 15)
    with WriteGuardedSession(engine) as session:
        assert session.exec(select(Entry.amount).options(small)).all() == [10]
        assert session.exec(select(func.count(Entry.id)).options(small)).one() == 1


READ_AS = {
    "FOR UPDATE": lambda s, q: s.exec(q.with_for_update()).all(),
    "in parts": lambda s, q: [row for part in s.exec(q.execution_options(yield_per=1)).partitions() for row in part],
    "as a stream": lambda s, q: s.exec(q, execution_options={"stream_results": True}).all(),
    "by scalars()": lambda s, q: s.scalars(q).all(),
    "with other columns": lambda s, q: [row for row in s.exec(q.with_only_columns(Entry.amount)).all()],
}


@pytest.mark.parametrize("how", sorted(READ_AS))
def test_a_model_is_scoped_however_it_is_read(engine, how: str) -> None:
    with WriteGuardedSession(engine) as session:
        rows = READ_AS[how](session, select(Entry).where(func.abs(Entry.amount) > 0))
        assert sorted(getattr(row, "amount", row) for row in rows) == [10, 20]


def test_a_plain_session_on_the_same_engine_reads_as_before(engine) -> None:
    sent: list[str] = []
    event.listen(engine, "before_cursor_execute", lambda _c, _cursor, statement, *_rest: sent.append(statement))
    statements = [PLACES[place](Entry) for place in sorted(PLACES)]
    before = [_read(Session(engine), statement) for statement in statements]
    plain, sent[:] = list(sent), []
    scoped = [_read(WriteGuardedSession(engine), statement) for statement in statements]
    assert not set(plain) & set(sent)
    engine.clear_compiled_cache()
    sent.clear()
    assert [_read(Session(engine), statement) for statement in statements] == before != scoped
    assert sent == plain


def test_threads_that_share_an_engine_each_read_with_their_own_scope(terp_db_url: str, engine) -> None:
    def read(number: int) -> object:
        if number % 3 == 0:
            return _read(Session(engine), PLACES["a CASE"](Share))
        return _read(WriteGuardedSession(engine), PLACES["a CASE"](Share), (TENANT_A, TENANT_B)[number % 2])

    with ThreadPoolExecutor(1 if terp_db_url.startswith("sqlite") else 6) as threads:
        answers = list(threads.map(read, range(60)))
    assert answers == [[(1030,)] if n % 3 == 0 else [(30,)] if n % 2 == 0 else [(1000,)] for n in range(60)]


def test_two_first_reads_at_one_moment_are_both_scoped(terp_db_url: str, engine) -> None:
    for _round in range(5):
        engines = [create_engine(terp_db_url), create_engine(terp_db_url)]
        together = Barrier(4)

        def read(number: int) -> object:
            with WriteGuardedSession(engines[number % 2]) as session:
                together.wait(timeout=30)
                return session.exec(select(func.count()).where(func.abs(Entry.amount) > 0)).one()

        with ThreadPoolExecutor(4) as threads:
            assert list(threads.map(read, range(4))) == [2, 2, 2, 2]
        for value in engines:
            value.dispose()


def test_a_session_with_several_engines_scopes_the_read_on_the_one_it_uses(terp_db_url: str, engine) -> None:
    class Spread(WriteGuardedSession):
        """It takes the next of its engines each time it is asked for one."""

        def get_bind(self, *args: object, bind: object = None, **kwargs: object) -> object:
            return bind or replicas.pop()

    replicas = [create_engine(terp_db_url), engine] * 3
    try:
        for _each in range(2):
            with Spread() as session:
                assert session.exec(select(func.count(Entry.id))).one() == 2
    finally:
        for replica in {id(replica): replica for replica in [*replicas]}.values():
            replica.dispose()


def test_a_read_uses_the_transaction_that_its_session_has(engine) -> None:
    read = select(func.count(Entry.id))
    with engine.connect() as connection, WriteGuardedSession(connection) as session:
        assert session.exec(read).one() == 2
        with session.begin_nested():  # the first read of a savepoint, and one after it
            Session.add(session, Entry(ledger_id=session.exec(select(Ledger.id)).first(), kind="fee", amount=30))
            assert [session.exec(read).one() for _twice in range(2)] == [3, 3]
        session.rollback()
        assert session.exec(read).one() == 2


def _writes_a_select_its_own_way(compiler: type, nested_only: bool) -> type:
    class Changed(compiler):
        def visit_select(self, select_: object, **kw: object) -> str:
            self._compose_select_body = super()._compose_select_body
            if nested_only and not self.stack:
                del self._compose_select_body
            return super().visit_select(select_, **kw)

    return Changed


@pytest.mark.parametrize("nested_only", [False, True], ids=["every SELECT", "a nested SELECT"])
def test_a_compiler_that_leaves_the_scope_out_is_refused(engine, nested_only: bool) -> None:
    # A later SQLAlchemy can write a SELECT in another way. Then no read may go out unscoped.
    value = create_engine(engine.url)
    value.dialect.statement_compiler = _writes_a_select_its_own_way(value.dialect.statement_compiler, nested_only)
    with WriteGuardedSession(value) as session:
        for _twice in range(2):
            with pytest.raises(UnscopedReadError, match=r"cannot write its row scope with SQLAlchemy \d"):
                session.exec(select(func.count(Entry.id))).one()
    with Session(value) as session:
        assert session.exec(select(func.count(Entry.id))).one() == 3
    value.dispose()


def test_a_compiler_that_passes_something_else_is_refused(engine) -> None:
    value = create_engine(engine.url)

    class Changed(value.dialect.statement_compiler):
        def visit_select(self, select_: object, **kw: object) -> str:
            compose = super()._compose_select_body
            self._compose_select_body = lambda text, *_rest: compose(text)
            return super().visit_select(select_, **kw)

    value.dialect.statement_compiler = Changed
    with WriteGuardedSession(value) as session, pytest.raises(UnscopedReadError, match="cannot write its row") as refused:
        session.exec(select(func.count(Entry.id))).one()
    assert isinstance(refused.value.__cause__, TypeError)
    value.dispose()


def test_an_app_that_writes_a_select_itself_is_refused(engine) -> None:
    value = create_engine(engine.url)
    value.dialect.statement_compiler = type("Fresh", (value.dialect.statement_compiler,), {})

    def write(select_: Select, compiler: object, **kw: object) -> str:
        compiler.visit_select(select_, **kw)
        return "SELECT 1"

    compiles(Select)(write)
    try:
        with WriteGuardedSession(value) as session, pytest.raises(UnscopedReadError, match="cannot write its row scope"):
            session.exec(select(func.count(Entry.id))).one()
    finally:
        deregister(Select)
        value.dispose()
