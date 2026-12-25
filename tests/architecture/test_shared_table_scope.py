"""A second class that is mapped to the same table is read by its own rules (ADR 0204 decision 6).

An app maps a second class to a table to read rows that the first one leaves out: a list of what was
archived, say. Each SELECT is narrowed by the rules of the class or classes that it names, also when
one statement reads both, or loads both through relationships.
"""

# No `from __future__ import annotations`: SQLModel resolves annotations at class creation.
import datetime
import uuid
from collections.abc import Callable, Iterator

import pytest
from sqlalchemy import event, exists, func, or_, union_all
from sqlalchemy.orm import (
    aliased,
    column_property,
    foreign,
    joinedload,
    lazyload,
    outerjoin,
    relationship,
    selectinload,
    subqueryload,
)
from sqlmodel import Session, SQLModel, create_engine, select

from terp.core import BaseTable, SoftDeleteMixin, scoping
from terp.core._internal.session_guard import UnscopedReadError, WriteGuardedSession
from terp.capabilities.tenancy import TenantScopedMixin, tenant_context

TENANT_A, TENANT_B = uuid.uuid4(), uuid.uuid4()


class Team(BaseTable, table=True):
    __tablename__ = "shared_scope_team"
    name: str


class Job(TenantScopedMixin, SoftDeleteMixin, BaseTable, table=True):
    """Narrowed to the jobs of one tenant that are not archived."""

    __tablename__ = "shared_scope_job"
    title: str
    team_id: uuid.UUID
    parent_id: uuid.UUID | None = None


class EveryJob(SQLModel, table=True):
    """The same table, without a row scope."""

    __table__ = Job.__table__


class TenantJob(TenantScopedMixin, SQLModel):
    """The same table, narrowed to one tenant: archived jobs are in it."""


class Audit(BaseTable, table=True):
    """It counts jobs through the Core table, which names neither class."""

    __tablename__ = "shared_scope_audit"


scoping.default_registry.map_imperatively(TenantJob, Job.__table__)
Audit.jobs = column_property(select(func.count(Job.__table__.c.id)).scalar_subquery())
Team.jobs = column_property(
    select(func.count()).where(or_(Job.version > 0, Job.version < 0)).correlate(None).scalar_subquery()
)
for _name, _model in (("live", Job), ("every", EveryJob), ("of_tenant", TenantJob)):
    _of_team = Team.id == foreign(_model.team_id)
    setattr(Team, _name, relationship(_model, primaryjoin=_of_team, viewonly=True, uselist=True))
for _model in (EveryJob, TenantJob):
    _parts = _model.id == foreign(Job.parent_id)
    _model.live_parts = relationship(Job, primaryjoin=_parts, viewonly=True, uselist=True)
    _of_team = _model.team_id == foreign(Team.id)
    _model.teams = relationship(Team, primaryjoin=_of_team, viewonly=True, uselist=True)
_TABLES = [model.__table__ for model in (Team, Job, Audit)]

#: What a reader of tenant A sees of the five jobs, through each class.
LIVE = ["four", "one", "two"]
SEEN = {EveryJob: ["five", "four", "one", "three", "two"], TenantJob: ["four", "one", "three", "two"]}
OF_A_TEAM = {EveryJob: "every", TenantJob: "of_tenant"}
SECOND = pytest.mark.parametrize("second", SEEN, ids=["without a scope", "with a narrower one"])


@pytest.fixture
def engine(terp_db_url: str) -> Iterator[object]:
    """Of tenant A a job, a part of it, an archived part, and a part of that one. Of tenant B another part."""
    value = create_engine(terp_db_url)
    SQLModel.metadata.create_all(value, tables=_TABLES)
    now = datetime.datetime.now(datetime.UTC)
    row = {"created_at": now, "updated_at": now, "version": 1}
    team, ids = uuid.uuid4(), {title: uuid.uuid4() for title in ("one", "two", "three", "four", "five")}
    with value.begin() as connection:
        connection.execute(Team.__table__.insert().values(id=team, name="team", **row))
        for title, parent, gone, tenant in (
            ("one", None, None, TENANT_A),
            ("two", "one", None, TENANT_A),
            ("three", "one", now, TENANT_A),
            ("four", "three", None, TENANT_A),
            ("five", "one", None, TENANT_B),
        ):
            own = {"title": title, "parent_id": ids.get(parent), "deleted_at": gone, "tenant_id": tenant}
            connection.execute(Job.__table__.insert().values(id=ids[title], team_id=team, **own, **row))
    try:
        yield value
    finally:
        value.dispose()


def _as_a(engine: object, read: Callable[[Session], object], tenant: uuid.UUID = TENANT_A) -> object:
    """What *read* gives a reader of *tenant*, or why the session refuses it."""
    with WriteGuardedSession(engine) as session, tenant_context(tenant):
        try:
            return read(session)
        except UnscopedReadError as refused:
            return str(refused)


def _titles(rows: object) -> list[str]:
    return sorted(row.title for row in rows)


def _of_one(titles: list[str]) -> list[tuple]:
    """The parts of the first job among *titles*, each beside it."""
    return [("one", part) for part in ("five", "three", "two") if part in titles]


def _count(model: type) -> object:
    return select(func.count(model.id)).scalar_subquery()


def _count_in_a_filter(model: type) -> object:
    return select(func.count().filter(or_(model.version > 0, model.version < 0))).scalar_subquery()


def _joined(second: type) -> object:
    part = aliased(second)
    return select(Job.title, part.title).join(part, part.parent_id == Job.id)


def _joined_the_other_way(second: type) -> object:
    whole = aliased(second)
    return select(whole.title, Job.title).join(Job, Job.parent_id == whole.id)


def _outer_joined(second: type) -> object:
    part = aliased(second)
    return select(Job.title, part.title).select_from(
        outerjoin(Job, part, (part.parent_id == Job.id) & (part.title == "three"))
    )


def _joined_to(how: str) -> Callable[[type], object]:
    def build(second: type) -> object:
        parts = getattr(select(second.title, second.parent_id), how)()
        return select(Job.title, parts.c.title).join(parts, parts.c.parent_id == Job.id)

    return build


def _exists_of_the_second(second: type) -> object:
    whole = aliased(Job)
    return select(whole.title).where(exists().where(second.parent_id == whole.id, second.title == "three"))


def _exists_in_the_second(second: type) -> object:
    whole = aliased(second)
    return select(whole.title).where(exists().where(Job.parent_id == whole.id))


#: Each read of the second class, with what it gives when that class sees the jobs in *seen*.
READS = {
    "by itself": (lambda m: select(m.title), lambda seen: [(title,) for title in seen]),
    "an alias": (lambda m: select(aliased(m).title), lambda seen: [(title,) for title in seen]),
    "in a function": (
        lambda m: select(m.title).where(func.length(m.title) > 0),
        lambda seen: [(title,) for title in seen],
    ),
    "for update": (lambda m: select(m.title).with_for_update(), lambda seen: [(title,) for title in seen]),
    "in the FROM of a Core column": (
        lambda m: select(Job.__table__.c.title, _count(Job)).select_from(m),
        lambda seen: [(title, 3) for title in seen],
    ),
    "two counts": (lambda m: select(_count(Job), _count(m)), lambda seen: [(3, len(seen))]),
    "two counts with a FILTER": (
        lambda m: select(_count_in_a_filter(Job), _count_in_a_filter(m)),
        lambda seen: [(3, len(seen))],
    ),
    "a union": (
        lambda m: union_all(select(Job.title), select(m.title)),
        lambda seen: sorted((title,) for title in LIVE + seen),
    ),
    "a union, the other way round": (
        lambda m: union_all(select(m.title), select(Job.title)),
        lambda seen: sorted((title,) for title in LIVE + seen),
    ),
    "an EXISTS of the second": (_exists_of_the_second, lambda _seen: [("one",)]),
    "an EXISTS in the second": (_exists_in_the_second, lambda _seen: [("one",), ("three",)]),
    "a join": (_joined, _of_one),
    "a join, the other way round": (_joined_the_other_way, lambda _seen: [("one", "two"), ("three", "four")]),
    "an outer join": (_outer_joined, lambda _seen: [("four", ""), ("one", "three"), ("two", "")]),
    "a join to a subquery": (_joined_to("subquery"), _of_one),
    "a join to a CTE": (_joined_to("cte"), _of_one),
}


@SECOND
@pytest.mark.parametrize("read", sorted(READS))
def test_a_second_class_on_one_table_is_read_by_its_own_rules(engine, second: type, read: str) -> None:
    build, expected = READS[read]

    def rows(session: Session) -> list[tuple]:
        return sorted(tuple(value or "" for value in row) for row in session.execute(build(second)).all())

    assert _as_a(engine, rows) == expected(SEEN[second])


ON_ONE_FROM = {
    "both in the columns": lambda m: select(Job.title, m.version),
    "the second in the WHERE": lambda m: select(Job.title).where(m.version > 0),
    "the second in a function": lambda m: select(Job.title).where(func.abs(m.version) > 0),
    "the second in the FROM": lambda m: select(Job.title).select_from(m),
    "the first in the WHERE": lambda m: select(m.title).where(Job.version > 0),
    "the first in the FROM": lambda m: select(m.title).select_from(Job),
    "both in the FROM": lambda m: select(Job.__table__.c.title).select_from(m, Job),
    "both in the FROM, the other way round": lambda m: select(Job.__table__.c.title).select_from(Job, m),
    "beside a joined load with a limit": lambda m: (
        select(m).where(Job.version > 0).options(joinedload(m.live_parts)).limit(9)
    ),
    "the other way round, with a limit": lambda m: (
        select(Job, m.version).join(Team, Team.id == Job.team_id).add_columns(Team).options(joinedload(Team.live)).limit(9)
    ),
}


@SECOND
@pytest.mark.parametrize("read", sorted(ON_ONE_FROM))
def test_a_select_that_names_both_classes_is_narrowed_by_the_rules_of_both(engine, second: type, read: str) -> None:
    def titles(session: Session) -> list[str]:
        first = [row[0] for row in session.execute(ON_ONE_FROM[read](second)).unique()]
        return sorted(found if isinstance(found, str) else found.title for found in first)

    assert _as_a(engine, titles) == LIVE


LOADERS = {"lazily": lazyload, "with a join": joinedload, "in a second read": selectinload, "by subquery": subqueryload}


@SECOND
@pytest.mark.parametrize("limit", [None, 9], ids=["", "with a limit"])
@pytest.mark.parametrize("how", sorted(LOADERS))
def test_a_relationship_to_each_class_is_loaded_by_the_rules_of_that_class(engine, second: type, how: str, limit: object) -> None:
    load, name = LOADERS[how], OF_A_TEAM[second]
    of_team = select(Team).options(load(Team.live), load(getattr(Team, name))).limit(limit)
    of_second = select(second).options(load(second.live_parts)).limit(limit)

    def loaded(session: Session) -> object:
        team = session.exec(of_team).unique().one()
        parts = {row.title: _titles(row.live_parts) for row in session.exec(of_second).unique()}
        return _titles(team.live), _titles(getattr(team, name)), parts

    parts = {title: {"one": ["two"], "three": ["four"]}.get(title, []) for title in SEEN[second]}
    assert _as_a(engine, loaded) == (LIVE, SEEN[second], parts)


@SECOND
@pytest.mark.parametrize("limit", [None, 9], ids=["", "with a limit"])
def test_what_a_related_model_counts_is_narrowed_by_the_rules_of_the_class_it_counts(engine, second: type, limit: object) -> None:
    jobs = select(second).options(joinedload(second.teams)).limit(limit)
    assert _as_a(engine, lambda session: {job.teams[0].jobs for job in session.exec(jobs).unique()}) == {3}


@SECOND
def test_a_relationship_in_the_where_asks_for_the_rows_of_its_own_class(engine, second: type) -> None:
    def has_the_archived_one(name: str, model: type) -> object:
        archived = select(Team.name).where(getattr(Team, name).any(model.title == "three"))
        return _as_a(engine, lambda session: session.exec(archived).all())

    # Not every version of SQLAlchemy names the model there. Then the read is refused.
    answers = [has_the_archived_one("live", Job), has_the_archived_one(OF_A_TEAM[second], second)]
    for answer, expected in zip(answers, ([], ["team"]), strict=True):
        assert answer == expected or "Job through Core" in answer


@SECOND
@pytest.mark.parametrize("again", ["refresh", "expire"])
def test_a_row_of_either_class_is_read_again_by_its_own_rules(engine, second: type, again: str) -> None:
    def titles(session: Session) -> list[list[str]]:
        session.exec(select(Team).options(selectinload(Team.live), selectinload(getattr(Team, OF_A_TEAM[second])))).all()
        found = []
        for model in (Job, second):
            rows = session.exec(select(model)).all()
            for row in rows:
                getattr(session, again)(row)
            found.append(_titles(rows))
        return found

    assert _as_a(engine, titles) == [LIVE, SEEN[second]]


@SECOND
def test_get_finds_a_row_by_the_rules_of_the_class_it_is_asked_for(engine, second: type) -> None:
    with Session(engine) as session:
        archived = session.exec(select(Job.id).where(Job.title == "three")).one()

    def found(session: Session) -> list[bool]:
        return [session.get(model, archived) is not None for model in (Job, second)]

    assert _as_a(engine, found) == [False, True]


def test_sql_that_was_compiled_for_one_tenant_is_sent_with_the_rules_of_each_class_for_the_next(engine) -> None:
    sent: list[str] = []
    event.listen(engine, "before_cursor_execute", lambda _c, _cursor, statement, *_rest: sent.append(statement))
    counts = select(_count(Job), _count(TenantJob), _count(EveryJob))
    answers = [_as_a(engine, lambda session: session.exec(counts).one(), tenant) for tenant in (TENANT_A, TENANT_B) * 2]
    assert answers == [(3, 4, 5), (1, 1, 5)] * 2
    assert len({*sent}) == 1


def test_a_select_that_does_not_say_which_class_it_reads_through_is_refused(engine) -> None:
    def refresh(session: Session) -> int:
        audit = Audit()
        Session.add(session, audit)
        session.flush()
        session.refresh(audit)
        return audit.jobs

    refused = _as_a(engine, refresh)
    assert "EveryJob, Job and TenantJob are mapped to one table" in str(refused)
    assert "Name the class" in refused
