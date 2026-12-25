"""What is loaded for a row after its first read is filtered like the first read (ADR 0204 decision 6).

A session reads a row again when it is refreshed, and after it expired: by ``expire``, a commit or
a rollback. Each service write ends in a refresh. A refresh reads the row itself whatever its scope.
What is loaded for that row afterwards, from the same table too, is scoped as in every other read.
"""

# No `from __future__ import annotations`: SQLModel reads the relationship annotations below
# at class creation, and a string there is a generic it cannot resolve.
import datetime
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import Column, DateTime, ForeignKey, Table, Uuid, event, inspect
from sqlalchemy.orm import (
    foreign,
    immediateload,
    joinedload,
    lazyload,
    relationship,
    remote,
    selectinload,
    subqueryload,
)
from sqlmodel import Field, Relationship, Session, SQLModel, create_engine, select

from terp.core import BaseService, BaseTable, OwnedMixin, SoftDeleteMixin, scoping
from terp.core._internal.session_guard import WriteGuardedSession, allow_session_writes
from terp.core.audit import audit_actor_ctx
from terp.capabilities.tenancy import TenantScopedMixin, tenant_context

TENANT_A, TENANT_B = uuid.uuid4(), uuid.uuid4()
ME, OTHER = uuid.uuid4(), uuid.uuid4()


class LaterProject(BaseTable, table=True):
    """Without a row scope. It leads from one page, offer or draft to the others."""

    __tablename__ = "later_load_project"
    pages: list["LaterPage"] = Relationship(back_populates="project")
    offers: list["LaterOffer"] = Relationship(back_populates="project")
    drafts: list["LaterDraft"] = Relationship(back_populates="project")


class LaterPage(SoftDeleteMixin, BaseTable, table=True):
    __tablename__ = "later_load_page"
    label: str = Field(max_length=20)
    project_id: uuid.UUID = Field(foreign_key="later_load_project.id")
    above_id: uuid.UUID | None = Field(default=None, foreign_key="later_load_page.id")
    project: LaterProject = Relationship(back_populates="pages")
    below: list["LaterPage"] = Relationship(back_populates="above")
    above: "LaterPage" = Relationship(back_populates="below", sa_relationship_kwargs={"remote_side": "LaterPage.id"})


class LaterOffer(TenantScopedMixin, BaseTable, table=True):
    __tablename__ = "later_load_offer"
    label: str = Field(max_length=20)
    project_id: uuid.UUID = Field(foreign_key="later_load_project.id")
    above_id: uuid.UUID | None = Field(default=None, foreign_key="later_load_offer.id")
    project: LaterProject = Relationship(back_populates="offers")
    below: list["LaterOffer"] = Relationship()


class LaterDraft(OwnedMixin, BaseTable, table=True):
    __tablename__ = "later_load_draft"
    label: str = Field(max_length=20)
    project_id: uuid.UUID = Field(foreign_key="later_load_project.id")
    above_id: uuid.UUID | None = Field(default=None, foreign_key="later_load_draft.id")
    project: LaterProject = Relationship(back_populates="drafts")
    below: list["LaterDraft"] = Relationship()


class Part(BaseTable, table=True):
    """Without a row scope. Its subclass has one, and each part names the next."""

    __tablename__ = "later_load_part"
    kind: str = Field(default="part", max_length=20)
    next_id: uuid.UUID | None = None
    __mapper_args__ = {"polymorphic_on": "kind", "polymorphic_identity": "part"}


class Gear(SoftDeleteMixin, Part):
    """Its rows stand in the table of the parts and in one of its own."""


_gears = Table(
    "later_load_gear",
    SQLModel.metadata,
    Column("id", Uuid(), ForeignKey("later_load_part.id"), primary_key=True),
    Column("deleted_at", DateTime(timezone=True)),
)
scoping.default_registry.map_imperatively(Gear, _gears, inherits=inspect(Part), polymorphic_identity="gear")
_parts = Part.__table__
Part.next = relationship(Part, primaryjoin=foreign(_parts.c.next_id) == remote(_parts.c.id), viewonly=True)

SCOPED = {"pages": LaterPage, "offers": LaterOffer, "drafts": LaterDraft}


class PageUpdate(SQLModel):
    label: str
    version: int = 1


class Pages(BaseService[LaterPage, PageUpdate, PageUpdate]):
    model = LaterPage
    entity_name = "page"


@pytest.fixture
def engine(terp_db_url: str) -> Iterator[object]:
    """Of each scoped model one row, and below it one the reader may see and one it may not."""
    value = create_engine(terp_db_url)
    models = (LaterProject, LaterPage, LaterOffer, LaterDraft, Part)
    SQLModel.metadata.create_all(value, tables=[*(model.__table__ for model in models), _gears])
    now, project = datetime.datetime.now(datetime.UTC), uuid.uuid4()
    std = {"created_at": now, "updated_at": now, "version": 1}
    own = {
        LaterPage: ({"deleted_at": None}, {"deleted_at": now}),
        LaterOffer: ({"tenant_id": TENANT_A}, {"tenant_id": TENANT_B}),
        LaterDraft: ({"owner_id": ME}, {"owner_id": OTHER}),
    }
    with value.begin() as connection:
        connection.execute(LaterProject.__table__.insert().values(id=project, **std))
        for model, (seen, unseen) in own.items():
            top = uuid.uuid4()
            for key, label, above, scope in (
                (top, "top", None, seen), (uuid.uuid4(), "shown", top, seen), (uuid.uuid4(), "hidden", top, unseen),
            ):
                row = {"id": key, "label": label, "project_id": project, "above_id": above, **scope, **std}
                connection.execute(model.__table__.insert().values(row))
    try:
        yield value
    finally:
        value.dispose()


def _commit(session: Session, _row: object) -> None:
    with allow_session_writes():
        session.commit()


READ_AGAIN = {
    "nothing": lambda session, row: None,
    "a refresh": lambda session, row: session.refresh(row),
    "a refresh of one column": lambda session, row: session.refresh(row, ["label"]),
    "two refreshes": lambda session, row: (session.refresh(row), session.refresh(row)),
    "an expired row": lambda session, row: (session.expire(row), row.label),
    "an expired column": lambda session, row: (session.expire(row, ["label"]), row.label),
    "every row expired": lambda session, row: (session.expire_all(), row.label),
    "a commit": lambda session, row: (_commit(session, row), row.label),
    "a rollback": lambda session, row: (session.rollback(), row.label),
}
LOADERS = (lazyload, joinedload, selectinload, subqueryload, immediateload)


@pytest.mark.parametrize("name", sorted(SCOPED))
@pytest.mark.parametrize("again", sorted(READ_AGAIN))
def test_what_is_loaded_after_a_row_was_read_again_is_filtered(engine, again: str, name: str) -> None:
    model, found = SCOPED[name], {}
    actor = audit_actor_ctx.set(ME)
    try:
        for loader in LOADERS:
            with WriteGuardedSession(engine) as session, tenant_context(TENANT_A):
                below, project = loader(model.below), loader(model.project)
                read = select(model).where(model.label == "top").options(below, project)
                row = session.exec(read).unique().one()
                READ_AGAIN[again](session, row)
                through = sorted(other.label for other in getattr(row.project, name))
                found[loader.__name__] = sorted(other.label for other in row.below), through
    finally:
        audit_actor_ctx.reset(actor)
    assert found == {loader.__name__: (["shown"], ["shown", "top"]) for loader in LOADERS}


def test_what_is_loaded_after_a_service_wrote_a_row_is_filtered(engine) -> None:
    actor = audit_actor_ctx.set(ME)
    try:
        with WriteGuardedSession(engine) as session:
            key = session.exec(select(LaterPage.id).where(LaterPage.label == "top")).one()
            page = Pages().update(session, key, PageUpdate(label="renamed"))
            assert sorted(other.label for other in page.project.pages) == ["renamed", "shown"]
            assert [other.label for other in page.below] == ["shown"]
    finally:
        audit_actor_ctx.reset(actor)


def test_a_refresh_spares_the_row_and_not_another_one_of_its_table(engine) -> None:
    now = datetime.datetime.now(datetime.UTC)
    with engine.begin() as connection:
        connection.execute(LaterPage.__table__.update().where(LaterPage.label == "top").values(deleted_at=now))
    with WriteGuardedSession(engine) as session:
        read = select(LaterPage).where(LaterPage.label == "shown").options(joinedload(LaterPage.above))
        page = session.exec(read).one()
        assert page.above is None
        session.refresh(page)
        assert page.above is None


def _selects(sent: list[str]) -> int:
    return sent[-1].upper().count("SELECT")


def test_a_walk_from_row_to_row_writes_short_sql(engine) -> None:
    """Each load takes the scopes of the ones before along. They stand side by side, never in each other."""
    now, keys, steps = datetime.datetime.now(datetime.UTC), [uuid.uuid4() for _each in range(8)], 6
    with engine.begin() as connection:
        for key, after in zip(keys, [*keys[1:], None], strict=True):
            row = {"id": key, "kind": "gear", "next_id": after, "created_at": now, "updated_at": now, "version": 1}
            connection.execute(_parts.insert().values(row))
            connection.execute(_gears.insert().values(id=key, deleted_at=now if key == keys[-1] else None))
    sent: list[str] = []
    event.listen(engine, "before_cursor_execute", lambda _c, _cursor, statement, *_rest: sent.append(statement))
    with WriteGuardedSession(engine) as session:
        part = session.exec(select(Part).where(Part.id == keys[0])).one()
        for step in range(1, steps + 1):
            part = part.next
            assert (part.id, _selects(sent) <= 20 * (step + 1)) == (keys[step], True), f"step {step}: {_selects(sent)}"
        assert part.next is None  # the last one is archived

