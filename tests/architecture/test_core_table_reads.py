"""The request session scopes every aggregate it can, and refuses the reads it cannot (ADR 0204).

The session writes soft-delete and the registered row predicates into each SELECT that reads the
table of a mapped entity, so an aggregate over a scope-trait model is scoped even when it skipped
``base_query()``. These tests pin each aggregate shape, on SQLite and on PostgreSQL, for
soft-delete, tenant and owner scope.

What the session does not scope is a SELECT that reads a scoped table through Core: a column of
``Model.__table__``, ``select_from(Model.__table__)``, a Core join, subquery or scalar subquery
over it, a Core alias or sample, a copy of the table, ``table("name")`` in any case or schema,
or a many-to-many whose link table is row-scoped. Such a SELECT names no mapped entity, and one
elsewhere in the statement does not cover it. Literal SQL, wherever the
statement writes it, and a FROM element the session does not know cannot be read at all. Each
is refused before it runs, with :class:`UnscopedReadError`, rather than answered unscoped. An
entity named in a column property, a loader option or a VALUES row is found there and scoped.

The session judges each shape of a statement once and remembers which tables it reads past its
entities (ADR 0266). Whether such a table is scoped it asks at every read. The second half of
this file holds that a remembered answer is the one a fresh judgement gives.
"""

# No `from __future__ import annotations`: SQLModel reads the relationship annotations below
# at class creation, and a string there is a generic it cannot resolve.
import datetime
import re
import threading
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple

import pytest
from sqlalchemy import Integer, MetaData, Select, String, column, exists, func, inspect, lambda_stmt
from sqlalchemy import literal, literal_column, table, text, values
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import (
    Mapper,
    UserDefinedOption,
    aliased,
    column_property,
    foreign,
    joinedload,
    registry,
    relationship,
    selectinload,
    subqueryload,
    with_loader_criteria,
)
from sqlalchemy.sql.cache_key import HasCacheKey
from sqlalchemy.sql.functions import GenericFunction
from sqlalchemy.sql.selectable import FromClause
from sqlalchemy.types import TypeDecorator
from sqlmodel import Field, Relationship, Session, SQLModel, create_engine, select

from terp.core import BaseTable, OnDelete, OwnedMixin, Ref, SoftDeleteMixin, scoping
from terp.core.audit import audit_actor_ctx
from terp.core._internal.session_guard import UnscopedReadError, WriteGuardedSession
from terp.capabilities.tenancy import TenantScopedMixin, tenant_context

from .write_fixtures import seed_rows


class Ledger(BaseTable, table=True):
    __tablename__ = "core_reads_ledger"
    label: str = Field(max_length=50)
    entries: list["Entry"] = Relationship(back_populates="ledger")
    # A many-to-many through a soft-deletable link table: no mapped entity takes its scope.
    tags: list["Tag"] = Relationship(
        sa_relationship=relationship("Tag", secondary="core_reads_link", viewonly=True)
    )


class Entry(SoftDeleteMixin, BaseTable, table=True):
    __tablename__ = "core_reads_entry"
    ledger_id: uuid.UUID = Ref("core_reads_ledger.id", on_delete=OnDelete.RESTRICT)
    kind: str = Field(max_length=20)
    amount: int = 0
    ledger: Ledger | None = Relationship(back_populates="entries")


class Tag(BaseTable, table=True):
    __tablename__ = "core_reads_tag"
    label: str = Field(max_length=20)


class Link(SoftDeleteMixin, BaseTable, table=True):
    __tablename__ = "core_reads_link"
    ledger_id: uuid.UUID = Ref("core_reads_ledger.id", on_delete=OnDelete.CASCADE)
    tag_id: uuid.UUID = Ref("core_reads_tag.id", on_delete=OnDelete.CASCADE)


class Share(TenantScopedMixin, BaseTable, table=True):
    __tablename__ = "core_reads_share"
    amount: int = 0


class Draft(OwnedMixin, BaseTable, table=True):
    __tablename__ = "core_reads_draft"
    amount: int = 0


class Shout(SoftDeleteMixin, BaseTable, table=True):
    """A table named in capitals; never created, since every read of it here is refused."""

    __tablename__ = "CORE_READS_SHOUT"


E = Entry.__table__  # type: ignore[attr-defined]


class Tally(BaseTable, table=True):
    """A model whose column property sums its ledger's entries, naming Entry as an entity."""

    __tablename__ = "core_reads_tally"
    ledger_id: uuid.UUID = Ref("core_reads_ledger.id", on_delete=OnDelete.CASCADE)


Tally.entry_total = column_property(  # type: ignore[attr-defined]
    select(func.coalesce(func.sum(Entry.amount), 0))
    .where(Entry.ledger_id == Tally.ledger_id)
    .correlate_except(Entry)
    .scalar_subquery()
)


class RawTally(BaseTable, table=True):
    """The same sum, through the entries' Core table."""

    __tablename__ = "core_reads_raw_tally"
    ledger_id: uuid.UUID = Ref("core_reads_ledger.id", on_delete=OnDelete.CASCADE)


RawTally.raw_total = column_property(  # type: ignore[attr-defined]
    select(func.coalesce(func.sum(E.c.amount), 0)).where(E.c.ledger_id == RawTally.ledger_id).scalar_subquery()
)


_TABLES = [model.__table__ for model in (Ledger, Entry, Tag, Link, Share, Draft, Tally, RawTally)]  # type: ignore[attr-defined]
TENANT_A, TENANT_B = uuid.uuid4(), uuid.uuid4()
ME, OTHER = uuid.uuid4(), uuid.uuid4()


@pytest.fixture
def engine(terp_db_url: str) -> Iterator[object]:
    value = create_engine(terp_db_url)
    SQLModel.metadata.create_all(value, tables=_TABLES)
    ledger, tag = Ledger(label="main"), Tag(label="hidden")
    with Session(value) as session:
        seed_rows(session, [ledger, tag])
        session.flush()
        now = datetime.datetime.now(datetime.UTC)
        seed_rows(
            session,
            [
                Entry(ledger_id=ledger.id, kind="fee", amount=10),
                Entry(ledger_id=ledger.id, kind="fee", amount=20),
                Entry(ledger_id=ledger.id, kind="refund", amount=5),
                Entry(ledger_id=ledger.id, kind="fee", amount=1000, deleted_at=now),
                # The tag's only link is soft-deleted: the ledger has no live tag.
                Link(ledger_id=ledger.id, tag_id=tag.id, deleted_at=now),
                Share(tenant_id=TENANT_A, amount=7),
                Share(tenant_id=TENANT_B, amount=700),
                Draft(owner_id=ME, amount=1),
                Draft(owner_id=OTHER, amount=500),
                Tally(ledger_id=ledger.id),
                RawTally(ledger_id=ledger.id),
            ]
        )
        session.commit()
    try:
        yield value
    finally:
        value.dispose()


def _ledger_id(session) -> uuid.UUID:
    return session.exec(select(Ledger.id)).one()


SCOPED = {
    "sum": lambda s: s.exec(select(func.sum(Entry.amount))).one(),
    "count of a column": lambda s: s.exec(select(func.count(Entry.id))).one(),
    "count select_from the model": lambda s: s.exec(select(func.count()).select_from(Entry)).one(),
    "count over a subquery of the entity": lambda s: s.exec(
        select(func.count()).select_from(select(Entry).subquery())
    ).one(),
    "count over a CTE of the entity": lambda s: s.exec(select(func.count()).select_from(select(Entry).cte())).one(),
    "count of an aliased entity": lambda s: s.exec(select(func.count(aliased(Entry).id))).one(),
    "an ORM column over the Core table": lambda s: s.exec(select(func.sum(Entry.amount)).select_from(E)).one(),
    "a Core column narrowed by a mapped one": lambda s: s.exec(
        select(func.sum(E.c.amount)).where(Entry.amount > 0)
    ).one(),
    # A literal that is only a name reads what the FROM it names reads: the scoped entity.
    "a literal column that is a name": lambda s: s.exec(
        select(func.sum(literal_column("amount"))).select_from(Entry)
    ).one(),
}
EXPECTED = {
    "sum": 35,
    "count of a column": 3,
    "count select_from the model": 3,
    "count over a subquery of the entity": 3,
    "count over a CTE of the entity": 3,
    "count of an aliased entity": 3,
    "an ORM column over the Core table": 35,
    "a Core column narrowed by a mapped one": 35,
    "a literal column that is a name": 35,
}


@pytest.mark.parametrize("shape", sorted(SCOPED))
def test_an_aggregate_over_a_soft_delete_model_leaves_the_deleted_row_out(engine, shape: str) -> None:
    with WriteGuardedSession(engine) as session:
        assert SCOPED[shape](session) == EXPECTED[shape]


def test_a_grouped_aggregate_and_joins_through_a_scoped_child_are_scoped(engine) -> None:
    child = aliased(Entry)
    with WriteGuardedSession(engine) as session:
        grouped = select(Entry.kind, func.sum(Entry.amount)).group_by(Entry.kind).order_by(Entry.kind)
        assert session.exec(grouped).all() == [("fee", 30), ("refund", 5)]
        joined = select(Ledger.label, func.count(Entry.id)).join(Entry, Entry.ledger_id == Ledger.id).group_by(Ledger.label)
        assert session.exec(joined).all() == [("main", 3)]
        through_alias = select(func.sum(child.amount)).select_from(Ledger).join(child, child.ledger_id == Ledger.id)
        assert session.exec(through_alias).one() == 35
        has_entries = select(func.count()).select_from(Ledger).where(exists().where(Entry.ledger_id == Ledger.id))
        assert session.exec(has_entries).one() == 1
        by_name = select(Entry.kind).group_by(Entry.kind).order_by(text("kind"))
        assert session.exec(by_name).all() == ["fee", "refund"]


def test_relationship_loads_and_a_primary_key_get_are_scoped_and_allowed(engine) -> None:
    with WriteGuardedSession(engine) as session:
        ledger_id = _ledger_id(session)
        assert sorted(entry.amount for entry in session.get(Ledger, ledger_id).entries) == [5, 10, 20]
        assert session.exec(select(Entry)).first().ledger.label == "main"
    for loader in (selectinload, subqueryload, joinedload):
        with WriteGuardedSession(engine) as session:
            ledger = session.exec(select(Ledger).options(loader(Ledger.entries))).unique().one()
            assert len(ledger.entries) == 3, loader.__name__
    with WriteGuardedSession(engine) as session:
        entry_id = session.exec(select(Entry.id)).first()
        assert session.get(Entry, entry_id) is not None


def test_an_aggregate_over_a_tenant_scoped_model_counts_its_own_tenant(engine) -> None:
    with WriteGuardedSession(engine) as session, tenant_context(TENANT_A):
        assert session.exec(select(func.sum(Share.amount))).one() == 7
        assert session.exec(select(func.count()).select_from(Share)).one() == 1


CORE_ONLY = {
    "a Core column": lambda: select(func.sum(E.c.amount)),
    "select_from the Core table": lambda: select(func.count()).select_from(E),
    "a Core alias": lambda: select(func.count()).select_from(E.alias()),
    "a table() by name": lambda: select(func.sum(column("amount"))).select_from(table("core_reads_entry")),
    "a Core join from a mapped parent": lambda: (
        select(Ledger.label, func.sum(E.c.amount)).join(E, E.c.ledger_id == Ledger.id).group_by(Ledger.label)
    ),
    "a Core scalar subquery under a mapped parent": lambda: select(
        Ledger.label, select(func.sum(E.c.amount)).where(E.c.ledger_id == Ledger.id).scalar_subquery()
    ),
    "a tenant table through Core": lambda: select(func.sum(Share.__table__.c.amount)),  # type: ignore[attr-defined]
    "a table() in another case": lambda: select(func.sum(column("amount"))).select_from(table("CORE_READS_ENTRY")),
    "a capitals table() in lower case": lambda: select(func.count()).select_from(table("core_reads_shout")),
    "a table() under a schema": lambda: select(func.sum(column("amount"))).select_from(
        table("core_reads_entry", schema="public")
    ),
    "a copy of the table in another MetaData": lambda: select(func.count()).select_from(E.to_metadata(MetaData())),
    "a sample of the table": lambda: select(func.count()).select_from(E.tablesample(func.random())),
    "a subquery of the Core table": lambda: select(func.count()).select_from(select(E).subquery()),
    "the Core table in a parenthesised join": lambda: select(func.count()).select_from(
        Ledger.__table__.join(  # type: ignore[attr-defined]
            E.join(Link.__table__, Link.__table__.c.ledger_id == E.c.ledger_id),  # type: ignore[attr-defined]
            E.c.ledger_id == Ledger.__table__.c.id,  # type: ignore[attr-defined]
        )
    ),
}


@pytest.mark.parametrize("shape", sorted(CORE_ONLY))
def test_a_select_that_reads_a_scoped_table_through_core_is_refused(engine, shape: str) -> None:
    with WriteGuardedSession(engine) as session, tenant_context(TENANT_A):
        with pytest.raises(UnscopedReadError, match="through Core") as refused:
            session.exec(CORE_ONLY[shape]()).all()
    # The refusal names the model and the remedy, so the 500's log line is the fix.
    message = str(refused.value)
    assert re.search(r"\b(Entry|Share|Shout) through Core", message) and "base_query()" in message


LEAK = "(SELECT sum(amount) FROM core_reads_entry)"
UNION = "UNION ALL SELECT amount FROM core_reads_entry"
LITERAL_SQL = {
    "text() in a FROM": lambda: select(func.sum(literal_column("amount"))).select_from(text("core_reads_entry")),
    "a literal column": lambda: select(literal_column(LEAK)),
    "a text() subquery in a FROM": lambda: select(func.count()).select_from(
        text("SELECT amount FROM core_reads_entry").columns(column("amount")).subquery()
    ),
    "text() in a WHERE": lambda: select(func.count(Ledger.id)).where(text(f"EXISTS {LEAK}")),
    "a prefix": lambda: select(Entry.amount).prefix_with(f"{LEAK} AS leak,"),
    "a suffix": lambda: select(Entry.amount).suffix_with(UNION),
    "a statement hint": lambda: select(Entry.amount).with_statement_hint(UNION),
    "a FROM hint": lambda: select(Entry.amount).with_hint(Entry, UNION),
    "a VALUES row": lambda: select(column("x")).select_from(
        values(column("x"), name="v").data([(literal_column(LEAK),)])
    ),
}


@pytest.mark.parametrize("shape", sorted(LITERAL_SQL))
def test_literal_sql_is_refused_wherever_the_statement_writes_it(engine, shape: str) -> None:
    # SQLAlchemy's own walk skips a prefix, a suffix, a hint and a VALUES row, though each is
    # written into the SQL: every one of these read the deleted entry before it was refused.
    with WriteGuardedSession(engine) as session, pytest.raises(UnscopedReadError, match="literal SQL"):
        session.exec(LITERAL_SQL[shape]()).all()


def _sum_in_a_values_row(amount):
    total = select(func.sum(amount)).scalar_subquery()
    return select(column("x")).select_from(values(column("x", Integer), name="v").data([(total,)]).cte("rows"))


def _tags_with_a_link(tag_id):
    return select(Tag).options(with_loader_criteria(Tag, Tag.id.in_(select(tag_id))))


class Elsewhere(NamedTuple):
    """A read that names a scoped model only outside the statement's own clauses."""

    through_the_entity: Callable[[], object]
    answer: Callable[[list], object]
    scoped: object
    through_core: Callable[[], object]
    refusal: str


# Each names its model nowhere else, so only the session finding it there scopes it. The
# deleted entry is 1000 of the 1035 the entries add up to, and the tag's only link is deleted.
ELSEWHERE = {
    "a column property": Elsewhere(
        lambda: select(Tally), lambda rows: rows[0].entry_total, 35,
        lambda: select(RawTally), "Entry through Core, in the column property RawTally.raw_total",
    ),
    "a VALUES row": Elsewhere(
        lambda: _sum_in_a_values_row(Entry.amount), lambda rows: rows[0], 35,
        lambda: _sum_in_a_values_row(E.c.amount), "Entry through Core, in a VALUES list",
    ),
    "a loader option": Elsewhere(
        lambda: _tags_with_a_link(Link.tag_id), len, 0,
        lambda: _tags_with_a_link(Link.__table__.c.tag_id), "Link through Core, in a loader option",  # type: ignore[attr-defined]
    ),
}


@pytest.mark.parametrize("place", sorted(ELSEWHERE))
def test_a_scoped_model_named_only_outside_the_statement_s_clauses_is_scoped(engine, place: str) -> None:
    read = ELSEWHERE[place]
    with WriteGuardedSession(engine) as session:
        assert read.answer(session.exec(read.through_the_entity()).all()) == read.scoped


@pytest.mark.parametrize("place", sorted(ELSEWHERE))
def test_a_scoped_table_read_through_core_there_is_refused_saying_where(engine, place: str) -> None:
    read = ELSEWHERE[place]
    with WriteGuardedSession(engine) as session:
        with pytest.raises(UnscopedReadError, match=re.escape(read.refusal)):
            session.exec(read.through_core()).all()


@pytest.mark.parametrize("loader", [joinedload, selectinload])
def test_a_relationship_s_criteria_in_a_loader_option_is_refused(engine, loader) -> None:
    # A joined load writes the criteria into the parent's own SELECT, which only the option holds.
    statement = select(Ledger).options(loader(Ledger.entries.and_(Entry.id.in_(select(E.c.id)))))
    refused = "Entry through Core, in a loader option"
    with WriteGuardedSession(engine) as session, pytest.raises(UnscopedReadError, match=refused):
        session.exec(statement).unique().all()


def test_a_values_list_and_a_function_s_rows_read_no_table(engine, terp_db_url: str) -> None:
    rows = values(column("x", Integer), name="v").data([(1,), (2,)]).cte("rows")  # SQLite needs it named
    if terp_db_url.startswith("sqlite"):
        series = func.json_each("[1, 2]").table_valued("value")
    else:
        series = func.generate_series(1, 2).table_valued("value")
    with WriteGuardedSession(engine) as session:
        assert sorted(session.exec(select(column("x")).select_from(rows)).all()) == [1, 2]
        assert session.exec(select(func.count()).select_from(series)).one() == 2


class _Elsewhere(FromClause):
    """A FROM element of an app's own making: it reads whatever it compiles to."""

    __visit_name__ = "core_reads_elsewhere"
    inherit_cache = False
    named_with_column = False

    @property
    def _from_objects(self) -> list[FromClause]:
        return [self]


@compiles(_Elsewhere)
def _compile_elsewhere(element: _Elsewhere, compiler: object, **kw: object) -> str:
    return "core_reads_entry"


def test_a_from_element_the_session_does_not_know_is_refused(engine) -> None:
    statement = select(func.sum(literal_column("amount"))).select_from(_Elsewhere())
    with Session(engine) as session:
        assert session.exec(statement).one() == 1035  # every row, the deleted one too
    known = r"a FROM element it does not know \(_Elsewhere\)"
    with WriteGuardedSession(engine) as session, pytest.raises(UnscopedReadError, match=known):
        session.exec(statement).one()


def test_a_many_to_many_through_a_row_scoped_link_table_is_refused(engine) -> None:
    # Unrefused, the ledger would show a tag whose only link is deleted: the hook attaches
    # criteria to mapped entities, and a secondary table is none.
    with WriteGuardedSession(engine) as session:
        ledger = session.get(Ledger, _ledger_id(session))
        with pytest.raises(UnscopedReadError, match="association object"):
            _ = ledger.tags


def test_owner_scope_is_judged_in_the_context_of_the_read(engine) -> None:
    # The same Core read, first with no actor, where the owner scope is a no-op and the read
    # passes, then under an actor: a judgement kept from the first would let the second through.
    # Draft composes OwnedMixin and declares nothing, so it is read as RowAccess.owner().
    core_read = select(func.sum(Draft.__table__.c.amount))  # type: ignore[attr-defined]
    with WriteGuardedSession(engine) as session:
        assert session.exec(core_read).one() == 501
    token = audit_actor_ctx.set(ME)
    try:
        with WriteGuardedSession(engine) as session:
            assert session.exec(select(func.sum(Draft.amount))).one() == 1
            with pytest.raises(UnscopedReadError, match="Draft through Core"):
                session.exec(core_read).one()
    finally:
        audit_actor_ctx.reset(token)


def test_a_core_read_of_a_table_without_row_scope_is_not_refused(engine) -> None:
    with WriteGuardedSession(engine) as session:
        ledgers = Ledger.__table__  # type: ignore[attr-defined]
        assert session.exec(select(func.count()).select_from(ledgers)).one() == 1
        # Without an actor the owner scope is not installed: nothing to refuse.
        assert session.exec(select(func.sum(Draft.__table__.c.amount))).one() == 501  # type: ignore[attr-defined]


def test_a_bare_session_is_left_alone(engine) -> None:
    # Only the request session scopes and refuses; a deliberate privileged read (a test,
    # a migration, the CLI) uses a plain Session and reads what is there.
    with Session(engine) as session:
        assert session.exec(select(func.sum(E.c.amount))).one() == 1035


def test_the_table_lookup_is_rebuilt_when_a_mapper_is_constructed() -> None:
    before, _ = scoping._mapped_tables()
    assert scoping._mapped_tables()[0] is before  # kept while the schema stands still

    class Late(SoftDeleteMixin, BaseTable, table=True):
        __tablename__ = "core_reads_late"

    after, by_name = scoping._mapped_tables()
    assert after is not before
    assert by_name["core_reads_late"] == [Late]


# --------------------------------------------------------------------------- #
# Each shape of a statement is judged once (ADR 0266)
# --------------------------------------------------------------------------- #


def _remembered() -> dict:
    return scoping._mapped.get("shapes", {})


@pytest.fixture
def judged(monkeypatch) -> list[object]:
    """Every SELECT whose FROM list the session works out, from an empty memory on."""
    worked_out: list[object] = []
    final_froms = Select.get_final_froms

    def counted(select_: Select) -> object:
        worked_out.append(select_)
        return final_froms(select_)

    monkeypatch.setattr(Select, "get_final_froms", counted)
    scoping._mapped.clear()
    return worked_out


def _outcome(run: Callable[[], object]) -> object:
    """What a read answers, or the text it is refused with."""
    try:
        return run()
    except UnscopedReadError as refused:
        return str(refused)


ALIKE = {
    "the same statement": (lambda: select(Entry), lambda: select(Entry)),
    "another value": (
        lambda: select(Entry).where(Entry.amount == 10),
        lambda: select(Entry).where(Entry.amount == 20),
    ),
    "another list of values": (
        lambda: select(Entry).where(Entry.amount.in_([10])),
        lambda: select(Entry).where(Entry.amount.in_([10, 20, 5])),
    ),
    "another page": (
        lambda: select(Entry).order_by(Entry.id).limit(1).offset(0),
        lambda: select(Entry).order_by(Entry.id).limit(2).offset(1),
    ),
}


@pytest.mark.parametrize("case", sorted(ALIKE))
def test_a_read_of_the_same_shape_is_not_worked_out_again(engine, judged, case: str) -> None:
    first, second = ALIKE[case]
    with WriteGuardedSession(engine) as session:
        session.exec(first()).all()
        assert len(judged) == 1
        session.exec(second()).all()
    assert len(judged) == 1


# A VALUES list has no cache key, and a copy of a table is another table each time.
NEVER_THE_SAME = {"a VALUES row", "a copy of the table in another MetaData"}


def test_a_remembered_shape_gives_the_same_answer_or_the_same_refusal(engine, judged) -> None:
    reads = {("scoped", name): run for name, run in SCOPED.items()}
    for kind, statements in {
        "core": CORE_ONLY,
        "literal": LITERAL_SQL,
        "elsewhere, scoped": {name: read.through_the_entity for name, read in ELSEWHERE.items()},
        "elsewhere, through Core": {name: read.through_core for name, read in ELSEWHERE.items()},
    }.items():
        for name, build in statements.items():
            reads[kind, name] = lambda session, build=build: len(session.exec(build()).all())
    for (kind, name), run in reads.items():
        with WriteGuardedSession(engine) as session, tenant_context(TENANT_A):
            first = _outcome(lambda: run(session))
            worked_out = len(judged)
            assert worked_out, (kind, name)
            assert _outcome(lambda: run(session)) == first, (kind, name)
        assert (len(judged) > worked_out) == (name in NEVER_THE_SAME), (kind, name)
        assert isinstance(first, str) == (kind not in ("scoped", "elsewhere, scoped")), (kind, name)
        judged.clear()


@pytest.mark.parametrize("actors", [(None, ME, None), (ME, None, ME)], ids=["nobody first", "an actor first"])
def test_a_remembered_shape_asks_for_the_owner_scope_at_every_read(engine, judged, actors) -> None:
    for actor in actors:
        token = audit_actor_ctx.set(actor)
        try:
            with WriteGuardedSession(engine) as session:
                read = select(func.sum(Draft.__table__.c.amount))
                answer = _outcome(lambda: session.exec(read).one())
        finally:
            audit_actor_ctx.reset(token)
        assert answer == 501 if actor is None else "Draft through Core" in str(answer)
    assert len(judged) == 1


def test_a_remembered_shape_shows_each_tenant_its_own_rows(engine, judged) -> None:
    for tenant, total in ((TENANT_A, 7), (TENANT_B, 700), (TENANT_A, 7)):
        with WriteGuardedSession(engine) as session, tenant_context(tenant):
            assert session.exec(select(func.sum(Share.amount))).one() == total
    assert len(judged) == 1


# Each pair differs in one thing only. The first of a pair is scoped, the second is refused.
APART = {
    "a literal": (
        lambda: select(literal_column("amount")).select_from(Entry),
        lambda: select(literal_column(LEAK)).select_from(Entry),
    ),
    "a table's name": (
        lambda: select(func.count()).select_from(table("core_reads_ledger")),
        lambda: select(func.count()).select_from(table("core_reads_entry")),
    ),
    "an alias of the entity or of its table": (
        lambda: select(func.count()).select_from(aliased(Entry)),
        lambda: select(func.count()).select_from(E.alias()),
    ),
    "a column of the entity or of its table": (
        lambda: select(func.sum(Entry.amount)),
        lambda: select(func.sum(E.c.amount)),
    ),
    "a hint": (
        lambda: select(Entry.amount).with_statement_hint("fast"),
        lambda: select(Entry.amount).with_statement_hint(UNION),
    ),
    "a prefix": (
        lambda: select(Entry.amount).prefix_with("ALL"),
        lambda: select(Entry.amount).prefix_with(f"{LEAK} AS leak,"),
    ),
}


class _OwnFunction(GenericFunction):
    """A function of an app's own, that says its cache key is complete and is wrong."""

    name = "core_reads_own"
    type = Integer()
    inherit_cache = True

    def __init__(self, reads: object) -> None:
        super().__init__()
        self.reads = reads

    def get_children(self, **kw: object) -> list:
        return [*super().get_children(**kw), self.reads]


class _OwnOption(UserDefinedOption):
    """An option of an app's own. SQLAlchemy leaves it out of the cache key."""

    def __init__(self, criteria: object) -> None:
        super().__init__()
        self.where_criteria = criteria


class _OwnKeyedOption(HasCacheKey, _OwnOption):
    """An option of an app's own with a cache key, that does not say what it holds."""

    _cache_key_traversal = []


def _own_option() -> _OwnOption:
    return _OwnOption(Ledger.id.in_(select(E.c.ledger_id)))


def _ledgers_with_a_keyed_option(ids: object) -> object:
    return select(Ledger).options(_OwnKeyedOption(Ledger.id.in_(select(ids))))


def _counted_in_a_lambda(ids: object) -> object:
    # A lambda that is not tracked has one cache key, whatever it reads.
    return lambda_stmt(lambda: select(func.count(ids)), track_closure_variables=False, lambda_cache={})


def _sum_in_an_own_function(amount: object) -> object:
    return select(_OwnFunction(select(func.sum(amount)).scalar_subquery()))


def _own_function_in_a_join(amount: object) -> object:
    # The ORM writes a copy of the function here, of a class it makes itself.
    own = _OwnFunction(select(func.sum(amount)).scalar_subquery())
    return select(Ledger).join(Ledger.entries.and_(own > 1))


def _ledgers(*options: object) -> object:
    return select(Ledger).options(selectinload(Ledger.entries), *options)


def _count_of_ledgers(*options: object) -> object:
    return select(func.count()).select_from(_ledgers(*options).subquery())


# Each pair has ONE cache key though the second reads a scoped table through Core.
ONE_KEY = {
    "an untracked lambda": (lambda: _counted_in_a_lambda(Entry.id), lambda: _counted_in_a_lambda(E.c.id)),
    "a function of the app's own": (
        lambda: _sum_in_an_own_function(Entry.amount),
        lambda: _sum_in_an_own_function(E.c.amount),
    ),
    "a function of the app's own in a join": (
        lambda: _own_function_in_a_join(Entry.amount),
        lambda: _own_function_in_a_join(E.c.amount),
    ),
    "an option of the app's own": (_ledgers, lambda: _ledgers(_own_option())),
    "an option of the app's own, with a key": (
        lambda: _ledgers_with_a_keyed_option(Entry.ledger_id),
        lambda: _ledgers_with_a_keyed_option(E.c.ledger_id),
    ),
    "an option of the app's own in a subquery": (
        _count_of_ledgers,
        lambda: _count_of_ledgers(_own_option()),
    ),
    "an option of the app's own, before other columns": (
        lambda: _ledgers().with_only_columns(Ledger.id),
        lambda: _ledgers(_own_option()).with_only_columns(Ledger.id),
    ),
}


@pytest.mark.parametrize("scoped_first", [True, False], ids=["the scoped one first", "the refused one first"])
@pytest.mark.parametrize("difference", sorted(APART | ONE_KEY))
def test_statements_that_read_differently_never_share_an_answer(judged, difference: str, scoped_first) -> None:
    scoped, refused = (APART | ONE_KEY)[difference]
    same_key = scoped()._generate_cache_key().key == refused()._generate_cache_key().key
    assert same_key == (difference in ONE_KEY)  # what makes the second table worth a test
    for build in (scoped, refused) if scoped_first else (refused, scoped):
        assert bool(scoping._core_only_reads(build())) == (build is refused)
        assert bool(scoping._core_only_reads(build())) == (build is refused)


@pytest.mark.parametrize("case", ["a FROM element without a key", "a VALUES row", *sorted(ONE_KEY)])
def test_a_shape_whose_key_does_not_say_everything_is_judged_every_time(judged, case: str) -> None:
    build = {
        "a FROM element without a key": lambda: select(func.count()).select_from(_Elsewhere()),
        "a VALUES row": LITERAL_SQL["a VALUES row"],
        **{name: pair[1] for name, pair in ONE_KEY.items()},
    }[case]
    for round_ in (1, 2):
        judged.clear()
        assert scoping._core_only_reads(build()), round_
        assert judged, round_
    assert not _remembered()


def test_a_model_mapped_later_is_refused_in_a_shape_that_was_read_before(judged) -> None:
    def read() -> list[str]:
        return scoping._core_only_reads(select(func.count()).select_from(table("core_reads_newcomer")))

    assert (read(), read(), len(judged)) == ([], [], 1)

    class Newcomer(SoftDeleteMixin, BaseTable, table=True):
        __tablename__ = "core_reads_newcomer"

    assert read() == ["Newcomer through Core"]


def test_a_model_mapped_while_a_shape_is_judged_leaves_nothing_remembered(judged, monkeypatch) -> None:
    models_of = scoping._models_of
    kept: list[type] = []  # the registry holds a class weakly

    def mapped_meanwhile(from_: object) -> list[type]:
        found = models_of(from_)
        monkeypatch.setattr(scoping, "_models_of", models_of)

        class Meanwhile(SoftDeleteMixin, BaseTable, table=True):
            __tablename__ = "core_reads_meanwhile"

        kept.append(Meanwhile)
        return found

    monkeypatch.setattr(scoping, "_models_of", mapped_meanwhile)
    read = select(func.count()).select_from(table("core_reads_meanwhile"))
    assert scoping._core_only_reads(read) == []  # judged before the model was there
    assert not _remembered()
    assert scoping._core_only_reads(read) == ["Meanwhile through Core"]


def test_a_model_mapped_while_the_table_lookup_is_built_is_in_the_next_one(judged, monkeypatch) -> None:
    registry = scoping.default_registry
    kept: list[type] = []  # the registry holds a class weakly

    class Registry:
        @property
        def mappers(self) -> list:
            found = list(registry.mappers)
            monkeypatch.setattr(scoping, "default_registry", registry)

            class Overlooked(SoftDeleteMixin, BaseTable, table=True):
                __tablename__ = "core_reads_overlooked"

            kept.append(Overlooked)
            return found

    monkeypatch.setattr(scoping, "default_registry", Registry())
    scoping._mapped_tables()
    read = select(func.count()).select_from(table("core_reads_overlooked"))
    assert scoping._core_only_reads(read) == ["Overlooked through Core"]


def test_a_column_property_added_to_a_model_that_was_read_is_seen(judged) -> None:
    class Counted(BaseTable, table=True):
        __tablename__ = "core_reads_counted"

    def read() -> list[str]:
        return scoping._core_only_reads(select(Counted), {inspect(Counted)})

    assert (read(), read(), len(judged)) == ([], [], 1)
    Counted.total = column_property(select(func.sum(E.c.amount)).scalar_subquery())
    assert read() == ["Entry through Core, in the column property Counted.total"]


def test_a_column_property_whose_expression_is_replaced_is_seen(judged) -> None:
    class Replaced(BaseTable, table=True):
        __tablename__ = "core_reads_replaced"

    Replaced.total = column_property(select(func.sum(Entry.amount)).scalar_subquery())

    def read() -> list[str]:
        return scoping._core_only_reads(select(Replaced), {inspect(Replaced)})

    assert (read(), read()) == ([], [])
    inspect(Replaced).column_attrs["total"].columns[0] = select(func.sum(E.c.amount)).scalar_subquery()
    assert read() == ["Entry through Core, in the column property Replaced.total"]


def test_a_column_property_whose_sql_changes_is_judged_every_time(judged) -> None:
    own = _OwnFunction(select(func.sum(Entry.amount)).scalar_subquery())

    class Reported(BaseTable, table=True):
        __tablename__ = "core_reads_reported"

    Reported.total = column_property(select(own).scalar_subquery())

    def read() -> list[str]:
        return scoping._core_only_reads(select(Reported), {inspect(Reported)})

    assert read() == []
    own.reads = select(func.sum(E.c.amount)).scalar_subquery()
    assert read() == ["Entry through Core, in the column property Reported.total"]


def _joined_tags(model: type) -> object:
    """Tags through the soft-deletable link table, which a joined load writes into the model's own SELECT."""
    return relationship(
        Tag,
        secondary=Link.__table__,
        primaryjoin=model.id == foreign(Link.ledger_id),
        secondaryjoin=Tag.id == foreign(Link.tag_id),
        viewonly=True,
        lazy="joined",
    )


def test_a_relationship_added_to_a_model_that_was_read_is_seen(judged) -> None:
    # The statement's key names the model only: it is the same before and after.
    class Shelf(BaseTable, table=True):
        __tablename__ = "core_reads_shelf"

    def read() -> list[str]:
        return scoping._core_only_reads(select(Shelf), {inspect(Shelf)})

    assert (read(), read(), len(judged)) == ([], [], 1)
    Shelf.tags = _joined_tags(Shelf)
    assert read() == ["Link through Core"]


def test_a_relationship_added_to_a_kind_of_a_model_that_was_read_is_seen(judged) -> None:
    class Vehicle(BaseTable, table=True):
        __tablename__ = "core_reads_vehicle"
        __mapper_args__ = {"polymorphic_on": "kind", "polymorphic_identity": "any", "with_polymorphic": "*"}
        kind: str = Field(max_length=10)

    class Car(Vehicle):
        pass

    car = scoping.default_registry.map_imperatively(Car, inherits=inspect(Vehicle), polymorphic_identity="car")

    def read() -> list[str]:
        return scoping._core_only_reads(select(Vehicle), {inspect(Vehicle)})

    assert (read(), read(), len(judged)) == ([], [], 1)
    car.add_property("tags", _joined_tags(Vehicle))
    assert read() == ["Link through Core"]


def test_a_relationship_added_to_a_model_reached_through_another_is_seen(judged) -> None:
    class Room(BaseTable, table=True):
        __tablename__ = "core_reads_room"

    class Desk(BaseTable, table=True):
        __tablename__ = "core_reads_desk"
        room_id: uuid.UUID = Field(foreign_key="core_reads_room.id")

    Desk.room = relationship(Room, primaryjoin=foreign(Desk.room_id) == Room.id, viewonly=True, lazy="joined")

    def read() -> list[str]:
        return scoping._core_only_reads(select(Desk), {inspect(Desk), inspect(Room)})

    assert (read(), read(), len(judged)) == ([], [], 1)
    Room.tags = _joined_tags(Room)
    assert read() == ["Link through Core"]


def test_a_relationship_added_behind_a_kind_of_a_model_that_was_read_is_seen(judged) -> None:
    # The statement names Machine only: a crane brings in its depot, and the depot its tags.
    class Depot(BaseTable, table=True):
        __tablename__ = "core_reads_depot"

    class Machine(BaseTable, table=True):
        __tablename__ = "core_reads_machine"
        __mapper_args__ = {"polymorphic_on": "kind", "polymorphic_identity": "any", "with_polymorphic": "*"}
        kind: str = Field(max_length=10)
        depot_id: uuid.UUID | None = None

    class Crane(Machine):
        pass

    in_depot = foreign(Machine.__table__.c.depot_id) == Depot.__table__.c.id
    scoping.default_registry.map_imperatively(
        Crane,
        inherits=inspect(Machine),
        polymorphic_identity="crane",
        properties={"depot": relationship(Depot, primaryjoin=in_depot, viewonly=True, lazy="joined")},
    )
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine, tables=[Depot.__table__, Machine.__table__])

    def read() -> object:
        with WriteGuardedSession(engine) as session:
            return _outcome(lambda: session.exec(select(Machine)).unique().all())

    assert (read(), read(), len(judged)) == ([], [], 1)
    Depot.tags = _joined_tags(Depot)
    assert "Link through Core" in str(read())


def test_a_model_of_another_registry_is_judged_every_time(judged) -> None:
    class Apart(BaseTable, registry=registry()):
        pass

    class Guest(Apart, table=True):
        __tablename__ = "core_reads_guest"

    def read() -> list[str]:
        return scoping._core_only_reads(select(Guest), {inspect(Guest)})

    assert (read(), read(), len(judged)) == ([], [], 2)
    Guest.tags = _joined_tags(Guest)
    assert read() == ["Link through Core"]


def test_a_model_that_leads_to_another_registry_is_judged_every_time(judged) -> None:
    # A shape holds the relationships of the models in SQLModel's registry: not those of Berth.
    class Apart(BaseTable, registry=registry()):
        pass

    class Berth(Apart, table=True):
        __tablename__ = "core_reads_berth"

    class Boat(BaseTable, table=True):
        __tablename__ = "core_reads_boat"
        berth_id: uuid.UUID | None = None

    class Crew(BaseTable, table=True):
        __tablename__ = "core_reads_crew"
        boat_id: uuid.UUID | None = None

    Boat.berth = relationship(Berth, primaryjoin=foreign(Boat.berth_id) == Berth.id, viewonly=True, lazy="joined")
    Crew.boat = relationship(Boat, primaryjoin=foreign(Crew.boat_id) == Boat.id, viewonly=True, lazy="joined")

    def read(model: type) -> list[str]:
        return scoping._core_only_reads(select(model), {inspect(model)})

    for model, judgements in ((Boat, 3), (Crew, 3), (Tag, 1)):  # a tag leads to no other registry
        judged.clear()
        assert (read(model), read(model), read(model), len(judged)) == ([], [], [], judgements), model
    Berth.tags = _joined_tags(Berth)
    assert (read(Boat), read(Crew)) == (["Link through Core"], ["Link through Core"])


def test_a_model_with_a_kind_in_another_registry_is_judged_every_time(judged) -> None:
    class Ship(BaseTable, table=True):
        __tablename__ = "core_reads_ship"
        __mapper_args__ = {"polymorphic_on": "kind", "polymorphic_identity": "any", "with_polymorphic": "*"}
        kind: str = Field(max_length=10)

    class Ferry(Ship):
        pass

    registry().map_imperatively(Ferry, inherits=inspect(Ship), polymorphic_identity="ferry")

    def read() -> list[str]:
        return scoping._core_only_reads(select(Ship), {inspect(Ship)})

    assert (read(), read(), read(), len(judged)) == ([], [], [], 3)


def test_an_app_with_one_model_does_not_judge_its_read_again(judged, monkeypatch) -> None:
    """That model leads to all there are, itself, and to nothing outside them."""
    monkeypatch.setattr(scoping, "_mapped", {"mappers": (inspect(Tag),)})
    for _ in range(2):
        assert scoping._core_only_reads(select(Tag), {inspect(Tag)}) == []
    assert len(judged) == 1


def test_a_core_read_does_not_set_up_the_relationships(judged, monkeypatch) -> None:
    # Models may still be missing at that moment: a relationship that names one would fail.
    monkeypatch.setattr(Mapper, "relationships", property(lambda mapper: pytest.fail("asked for")))
    assert scoping._core_only_reads(select(E)) == ["Entry through Core"]


def test_shapes_share_one_copy_of_the_relationships(judged) -> None:
    for read in (select(Entry), select(Ledger), select(Tag)):
        scoping._core_only_reads(read, {inspect(Entry)})
    held = {id(part) for shape in _remembered() for part in shape if part and isinstance(part, frozenset)}
    assert (len(_remembered()), len(held)) == (3, 1)


class _Choice(TypeDecorator):
    """A type of an app's own whose cache key holds a list, so that it cannot be looked up."""

    impl = String
    cache_ok = True

    def __init__(self, choices: list[str]) -> None:
        super().__init__()
        self.choices = choices


def test_a_statement_whose_key_cannot_be_looked_up_is_judged_every_time(judged) -> None:
    # SQLAlchemy runs such a statement only with its own cache of SQL switched off.
    uncached = create_engine("sqlite://", query_cache_size=0)
    SQLModel.metadata.create_all(uncached, tables=[Tag.__table__])
    chosen = literal("a", _Choice(["a", "b"])) == "a"

    def read(ids: object) -> object:
        with WriteGuardedSession(uncached) as session:
            try:
                return _outcome(lambda: session.exec(select(ids).where(chosen)).all())
            except TypeError as failed:
                return repr(failed)

    assert (read(Tag.id), read(Tag.id), len(judged)) == ([], [], 2)
    assert "Entry through Core" in str(read(E.c.id))
    assert not _remembered()


def test_the_number_of_remembered_shapes_has_a_limit(judged, monkeypatch) -> None:
    monkeypatch.setattr(scoping, "_MOST_SHAPES", 2, raising=False)
    shapes = [
        (lambda: select(Entry), []),
        (lambda: select(E), ["Entry through Core"]),
        (lambda: select(Ledger.label), []),
        (lambda: select(literal_column(LEAK)), ["literal SQL"]),
    ]
    for build, refused in shapes * 2:
        assert scoping._core_only_reads(build()) == refused
        assert 0 < len(_remembered()) <= 2


def test_an_answer_is_remembered_only_when_it_is_complete(judged, monkeypatch) -> None:
    # Two threads stand in the middle of judging one shape: neither may find a part of it.
    models_of, both_inside = scoping._models_of, threading.Barrier(2, timeout=30)
    held: list[int] = []

    def together(from_: object) -> list[type]:
        both_inside.wait()
        held.append(len(_remembered()))
        both_inside.wait()
        return models_of(from_)

    monkeypatch.setattr(scoping, "_models_of", together)
    read = [select(E), select(E)]
    with ThreadPoolExecutor(2) as threads:
        assert list(threads.map(scoping._core_only_reads, read)) == [["Entry through Core"]] * 2
    assert held == [0, 0]
    assert len(_remembered()) == 1
    assert scoping._core_only_reads(select(E)) == ["Entry through Core"]
    assert len(judged) == 2
