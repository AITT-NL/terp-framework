"""A row that is reached through a relationship of a subclass is filtered like every other row.

A read of a base model brings in rows of its subclasses, and with them what their relationships
and column properties load. The request session applies the row scope to those models too, for
soft-delete, tenant and owner scope, on SQLite and on PostgreSQL. A row is filtered by the rules of
its own class, by whatever class it is read (ADR 0204 decision 6).
"""

# No `from __future__ import annotations`: SQLModel reads the relationship annotations below
# at class creation, and a string there is a generic it cannot resolve.
import datetime
import uuid
from collections.abc import Callable, Iterator
from types import SimpleNamespace

import pytest
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Table, Uuid, event, exists, false, func, inspect, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import (
    aliased,
    column_property,
    foreign,
    joinedload,
    lazyload,
    registry,
    relationship,
    selectin_polymorphic,
    selectinload,
    subqueryload,
    with_polymorphic,
)
from sqlmodel import Field, Session, SQLModel, create_engine, select

from terp.core import BaseTable, OwnedMixin, SoftDeleteMixin, scoping
from terp.core._internal.session_guard import UnscopedReadError, WriteGuardedSession
from terp.core.audit import audit_actor_ctx
from terp.core.scoping import including_archived_rows
from terp.capabilities.tenancy import TenantScopedMixin, tenant_context

from .write_fixtures import seed_rows

TENANT_A, TENANT_B = uuid.uuid4(), uuid.uuid4()
ME, OTHER = uuid.uuid4(), uuid.uuid4()


class Garage(SoftDeleteMixin, BaseTable, table=True):
    __tablename__ = "related_scope_garage"


class Depot(TenantScopedMixin, BaseTable, table=True):
    __tablename__ = "related_scope_depot"


class Permit(OwnedMixin, BaseTable, table=True):
    __tablename__ = "related_scope_permit"


class _Vehicle(BaseTable):
    kind: str = Field(max_length=20)
    place_id: uuid.UUID | None = None


class Vehicle(_Vehicle, table=True):
    """Every read of it loads its subclasses as well, and their relationships with a join."""

    __tablename__ = "related_scope_vehicle"
    __mapper_args__ = {"polymorphic_on": "kind", "polymorphic_identity": "any", "with_polymorphic": "*"}


class Car(Vehicle):
    pass


class Cab(Car):
    pass


class Machine(_Vehicle, table=True):
    """A read of it loads a subclass, and what that is related to, only when the statement says so."""

    __tablename__ = "related_scope_machine"
    __mapper_args__ = {"polymorphic_on": "kind", "polymorphic_identity": "any"}


class Crane(Machine):
    pass


class TowerCrane(Crane):
    pass


class Yard(_Vehicle, table=True):
    """A read of it loads the column property of its subclass, which counts the garages."""

    __tablename__ = "related_scope_yard"
    __mapper_args__ = {"polymorphic_on": "kind", "polymorphic_identity": "any", "with_polymorphic": "*"}


class CountedYard(Yard):
    pass


class Lot(_Vehicle, table=True):
    """The same, and its subclass counts them through the Core table."""

    __tablename__ = "related_scope_lot"
    __mapper_args__ = {"polymorphic_on": "kind", "polymorphic_identity": "any", "with_polymorphic": "*"}


class CountedLot(Lot):
    pass


class Site(_Vehicle, table=True):
    """The same, but a read of it loads the subclass only when the statement says so."""

    __tablename__ = "related_scope_site"
    __mapper_args__ = {"polymorphic_on": "kind", "polymorphic_identity": "any"}


class CountedSite(Site):
    pass


class Trip(BaseTable, table=True):
    """It names a vehicle and none of its subclasses."""

    __tablename__ = "related_scope_trip"
    vehicle_id: uuid.UUID | None = None
    site_id: uuid.UUID | None = None


class Survey(BaseTable, table=True):
    """It names a lot, and a read of a lot always loads the subclass."""

    __tablename__ = "related_scope_survey"
    lot_id: uuid.UUID | None = None


class Boat(_Vehicle, table=True):
    """Without a row scope. Each of its subclasses has one."""

    __tablename__ = "related_scope_boat"
    kind: str | None = Field(default=None, max_length=20)
    __mapper_args__ = {"polymorphic_on": "kind", "polymorphic_identity": "any"}


class Ferry(SoftDeleteMixin, Boat):
    """Its rows stand in the table of the boats."""


class Barge(TenantScopedMixin, Boat):
    """Its rows stand in the table of the boats and in one of its own."""


class Lighter(Barge):
    """Its rows stand in the same two tables as the barges."""


class Yacht(OwnedMixin, Boat):
    """The same."""


class Hull(BaseTable, table=True):
    """Nothing in its table says which rows are of a subclass."""

    __tablename__ = "related_scope_hull"


class Raft(SoftDeleteMixin, Hull):
    pass


class Parcel(SoftDeleteMixin, _Vehicle, table=True):
    """Row-scoped, and so are the rows of its subclasses, by the same rule."""

    __tablename__ = "related_scope_parcel"
    __mapper_args__ = {"polymorphic_on": "kind", "polymorphic_identity": "any"}


class Letter(Parcel):
    """Its rows stand in the table of the parcels."""


class Crate(Parcel):
    """Its rows stand in the table of the parcels and in one of its own."""


class Pallet(Parcel):
    """Its table has a key of its own beside the one that leads to the parcel."""


class Label(SQLModel):
    """Mapped to the table that a crate has for itself."""

    id: uuid.UUID


class Wagon(SoftDeleteMixin, _Vehicle, table=True):
    """Row-scoped, and every read of it joins the table of its subclass."""

    __tablename__ = "related_scope_wagon"
    __mapper_args__ = {"polymorphic_on": "kind", "polymorphic_identity": "any", "with_polymorphic": "*"}


class Tanker(Wagon):
    """Its rows stand in the table of the wagons and in one of its own."""


class Canoe(SoftDeleteMixin, Hull):
    """A subclass with a whole table of its own: no row of it stands among the hulls."""


class Pair(SoftDeleteMixin, _Vehicle):
    """Mapped to a join."""


class Voyage(BaseTable):
    """Mapped to a join of two tables that have no row scope. A row predicate can give it one."""


class Listed(SoftDeleteMixin, _Vehicle):
    """Mapped to a query over a table that has no model."""


class ListedParcel(_Vehicle):
    """Mapped to a query over a row-scoped model."""


class ListedRow(_Vehicle):
    """Mapped to a query over the Core table of that model."""


class Deck(BaseTable, table=True):
    """Its subclass has no table of its own, and nothing says which rows are of it."""

    __tablename__ = "related_scope_deck"
    deleted_at: datetime.datetime | None = Field(default=None, sa_type=DateTime(timezone=True))


class Awning(SoftDeleteMixin, Deck):
    pass


class Cart(_Vehicle, table=True):
    __tablename__ = "related_scope_cart"
    deleted_at: datetime.datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    __mapper_args__ = {"polymorphic_on": "kind", "polymorphic_identity": "any"}


class Powered(SoftDeleteMixin, Cart):
    """No row is of this class itself. It gives its subclasses their row scope."""


class Truck(Powered):
    pass


class Seat(SQLModel, table=True):
    """Its key has two columns. A subclass has a row scope."""

    __tablename__ = "related_scope_seat"
    __mapper_args__ = {"polymorphic_on": "kind", "polymorphic_identity": "any"}
    line: int = Field(primary_key=True, sa_column_kwargs={"autoincrement": False})
    number: int = Field(primary_key=True, sa_column_kwargs={"autoincrement": False})
    kind: str = Field(default="any", max_length=20)
    deleted_at: datetime.datetime | None = Field(default=None, sa_type=DateTime(timezone=True))


class Booked(SoftDeleteMixin, Seat):
    pass


class Badge(SoftDeleteMixin, SQLModel, table=True):
    """Its key is a text, and has another name in the table."""

    __tablename__ = "related_scope_badge"
    name: str = Field(sa_column=Column("badge_name", String(20), primary_key=True))


class Berth(BaseTable, table=True):
    """It leads to models that not every read can be scoped for."""

    __tablename__ = "related_scope_berth"
    hull_id: uuid.UUID | None = None
    deck_id: uuid.UUID | None = None
    pair_id: uuid.UUID | None = None


class Quay(BaseTable, table=True):
    """It leads to a berth, and so to the same models."""

    __tablename__ = "related_scope_quay"
    berth_id: uuid.UUID | None = None


class Dock(BaseTable, table=True):
    """It names the boats and none of their subclasses."""

    __tablename__ = "related_scope_dock"


def _place(base: type, place: type, **options: object) -> object:
    condition = foreign(base.__table__.c.place_id) == place.__table__.c.id
    return relationship(place, primaryjoin=condition, viewonly=True, **options)


def _subclass(model: type, base: type, **properties: object) -> None:
    scoping.default_registry.map_imperatively(
        model, inherits=inspect(base), polymorphic_identity=model.__name__.lower(), properties=properties
    )


_subclass(Car, Vehicle, garage=_place(Vehicle, Garage, lazy="joined"), depot=_place(Vehicle, Depot, lazy="joined"))
_subclass(Cab, Car, permit=_place(Vehicle, Permit, lazy="joined"))
_subclass(Crane, Machine, garage=_place(Machine, Garage), depot=_place(Machine, Depot))
_subclass(TowerCrane, Crane, permit=_place(Machine, Permit))

_garages = Garage.__table__
_subclass(CountedYard, Yard, garages=column_property(select(func.count(Garage.id)).scalar_subquery()))
for _model, _base in ((CountedLot, Lot), (CountedSite, Site)):
    _subclass(_model, _base, garages=column_property(select(func.count(_garages.c.id)).scalar_subquery()))
Trip.vehicle = relationship(Vehicle, primaryjoin=foreign(Trip.vehicle_id) == Vehicle.id, viewonly=True)
Survey.lot = relationship(Lot, primaryjoin=foreign(Survey.lot_id) == Lot.id, viewonly=True)
Trip.site = relationship(Site, primaryjoin=foreign(Trip.site_id) == Site.id, viewonly=True)


def _own_table(model: type, base: type, *columns: Column) -> None:
    key = Column("id", Uuid(), ForeignKey(f"{base.__tablename__}.id"), primary_key=True)
    table = Table(f"related_scope_{model.__name__.lower()}", SQLModel.metadata, key, *columns)
    scoping.default_registry.map_imperatively(
        model, table, inherits=inspect(base), polymorphic_identity=model.__name__.lower()
    )


Boat.__table__.append_column(Column("deleted_at", DateTime(timezone=True)))
_subclass(Ferry, Boat, deleted_at=Boat.__table__.c.deleted_at)
_own_table(Barge, Boat, Column("tenant_id", Uuid()))
_subclass(Lighter, Barge)
_own_table(Yacht, Boat, Column("owner_id", Uuid()))
_own_table(Raft, Hull, Column("deleted_at", DateTime(timezone=True)))
_subclass(Letter, Parcel)
_own_table(Crate, Parcel)
registry().map_imperatively(Label, inspect(Crate).local_table)
_own_table(Tanker, Wagon)
_pallets = Table(
    "related_scope_pallet", SQLModel.metadata, Column("pallet_id", Uuid(), primary_key=True),
    Column("parcel_id", Uuid(), ForeignKey("related_scope_parcel.id")), Column("sheet", Integer),
)
scoping.default_registry.map_imperatively(Pallet, _pallets, inherits=inspect(Parcel), polymorphic_identity="pallet")
_canoes = Table(
    "related_scope_canoe", SQLModel.metadata, *(column._copy() for column in Hull.__table__.columns),
    Column("deleted_at", DateTime(timezone=True)),
)
scoping.default_registry.map_imperatively(Canoe, _canoes, inherits=inspect(Hull), concrete=True)
_parcels = Parcel.__table__


def _of_two_tables(model: type, table: Table, other: Table) -> None:
    keys = ("id", "created_at", "updated_at", "version")
    own = {key: table.c[key] for key in keys} | {f"{other.name}_{key}": other.c[key] for key in keys}
    joined = table.join(other, other.c.version == table.c.version)
    # In a registry of its own: a table by name is what the shared one promises.
    registry().map_imperatively(model, joined, properties=own)


_of_two_tables(Pair, _parcels, Dock.__table__)
_of_two_tables(Voyage, Trip.__table__, Survey.__table__)
_sheets = Table("related_scope_sheet", SQLModel.metadata, *(column._copy() for column in _parcels.columns))
_KEPT = ("id", "kind", "place_id", "created_at", "updated_at", "version")
for _model, _query in (
    (Listed, select(_sheets)),
    (ListedParcel, select(*(getattr(Parcel, name) for name in _KEPT))),
    (ListedRow, select(*(_parcels.c[name] for name in _KEPT))),
):
    registry().map_imperatively(_model, _query.subquery(_model.__name__.lower()))
_default = scoping.default_registry
_default.map_imperatively(Awning, inherits=inspect(Deck))
_default.map_imperatively(Powered, inherits=inspect(Cart), polymorphic_abstract=True)
_default.map_imperatively(Truck, inherits=inspect(Powered), polymorphic_identity="truck")
_default.map_imperatively(Booked, inherits=inspect(Seat), polymorphic_identity="booked")
Berth.hull = relationship(Hull, primaryjoin=foreign(Berth.hull_id) == Hull.id, viewonly=True)
Berth.deck = relationship(Deck, primaryjoin=foreign(Berth.deck_id) == Deck.id, viewonly=True)
Berth.pair = relationship(Pair, primaryjoin=foreign(Berth.pair_id) == Pair.id, viewonly=True)
Berth.voyage = relationship(Voyage, primaryjoin=foreign(Berth.pair_id) == Voyage.id, viewonly=True)
Quay.berth = relationship(Berth, primaryjoin=foreign(Quay.berth_id) == Berth.id, viewonly=True)
Dock.boats = relationship(Boat, primaryjoin=foreign(Boat.version) == Dock.version, viewonly=True, uselist=True)

_MODELS = (
    Garage, Depot, Permit, Vehicle, Machine, Yard, Lot, Site, Trip, Survey, Boat, Hull, Parcel, Wagon, Dock,
    Deck, Cart, Seat, Badge, Berth, Quay,
)
_TABLES = [*(model.__table__ for model in _MODELS), *(inspect(m).local_table for m in (Barge, Yacht, Raft, Canoe, Crate, Pallet, Tanker)), _sheets]


@pytest.fixture
def engine(terp_db_url: str) -> Iterator[object]:
    """One vehicle and one machine at places its reader may see, and one of each at places it may not."""
    value = create_engine(terp_db_url)
    SQLModel.metadata.create_all(value, tables=_TABLES)
    shown, hidden = uuid.uuid4(), uuid.uuid4()
    with Session(value) as session:
        seed_rows(
            session,
            [
                Garage(id=shown),
                Garage(id=hidden, deleted_at=datetime.datetime.now(datetime.UTC)),
                Depot(id=shown, tenant_id=TENANT_A),
                Depot(id=hidden, tenant_id=TENANT_B),
                Permit(id=shown, owner_id=ME),
                Permit(id=hidden, owner_id=OTHER),
            ],
        )
        for place in (shown, hidden):
            cab = Vehicle(kind="cab", place_id=place)
            seed_rows(session, [cab, Machine(kind="towercrane", place_id=place), Trip(vehicle_id=cab.id)])
        seed_rows(session, [Yard(kind="countedyard"), Site(kind="countedsite")])
        session.commit()
    try:
        yield SimpleNamespace(bind=value, shown=shown, hidden=hidden)
    finally:
        value.dispose()


def _with_places(load: Callable[..., object], model: type, last: type) -> list[object]:
    return [load(model.garage), load(model.depot), load(last.permit)]


def _polymorphic(load: Callable[..., object], **how: object) -> object:
    machine = with_polymorphic(Machine, [Crane, TowerCrane], **how)
    return select(machine).options(*_with_places(load, machine.Crane, machine.TowerCrane))


def _polymorphic_vehicle_of_a_trip() -> object:
    vehicle = with_polymorphic(Vehicle, [Car, Cab], aliased=True, flat=True)
    return select(Trip).options(joinedload(Trip.vehicle.of_type(vehicle)))


READS = {
    "the base": lambda: select(Vehicle),
    "an alias of the base": lambda: select(aliased(Vehicle)),
    "a subclass between": lambda: select(Car),
    "the last subclass": lambda: select(Cab),
    "a joined relationship to the base": lambda: select(Trip).options(joinedload(Trip.vehicle)),
    "a relationship to the base, in a second read": lambda: select(Trip).options(selectinload(Trip.vehicle)),
    "a relationship to the base, by subquery": lambda: select(Trip).options(subqueryload(Trip.vehicle)),
    "a relationship to named subclasses": _polymorphic_vehicle_of_a_trip,
    "named subclasses": lambda: _polymorphic(joinedload),
    "named subclasses, in a second read": lambda: _polymorphic(selectinload),
    "named subclasses, by subquery": lambda: _polymorphic(subqueryload),
    "an alias of named subclasses": lambda: _polymorphic(joinedload, aliased=True),
    "subclasses in a second read": lambda: select(Machine).options(
        selectin_polymorphic(Machine, [Crane, TowerCrane]), *_with_places(joinedload, Crane, TowerCrane)
    ),
}


def _places(row: object) -> list[object]:
    return [row.garage, row.depot, row.permit]


@pytest.mark.parametrize("read", sorted(READS))
def test_a_row_reached_through_a_relationship_of_a_subclass_is_filtered(engine, read: str) -> None:
    with WriteGuardedSession(engine.bind) as session, tenant_context(TENANT_A):
        actor = audit_actor_ctx.set(ME)
        try:
            found = [getattr(row, "vehicle", row) for row in session.exec(READS[read]()).unique().all()]
            places = {row.place_id: [getattr(place, "id", None) for place in _places(row)] for row in found}
        finally:
            audit_actor_ctx.reset(actor)
    assert places == {engine.shown: [engine.shown] * 3, engine.hidden: [None] * 3}


def test_a_model_that_a_column_property_of_a_subclass_names_is_filtered(engine) -> None:
    with WriteGuardedSession(engine.bind) as session:
        assert session.exec(select(Yard)).one().garages == 1


COUNTED_THROUGH_CORE = {
    "the base loads it": (lambda: select(Lot), "CountedLot"),
    "an alias of the base loads it": (lambda: select(aliased(Lot)), "CountedLot"),
    "a relationship to the base loads it": (lambda: select(Survey).options(joinedload(Survey.lot)), "CountedLot"),
    "the statement names the subclass": (lambda: select(with_polymorphic(Site, [CountedSite])), "CountedSite"),
    "a relationship names the subclass": (
        lambda: select(Trip).options(joinedload(Trip.site.of_type(CountedSite))),
        "CountedSite",
    ),
    "a relationship names the subclass in an alias": (
        lambda: select(Trip).options(joinedload(Trip.site.of_type(with_polymorphic(Site, [CountedSite], flat=True)))),
        "CountedSite",
    ),
    "the subclass comes in a second read": (
        lambda: select(Site).options(selectin_polymorphic(Site, [CountedSite])),
        "CountedSite",
    ),
}


@pytest.mark.parametrize("read", sorted(COUNTED_THROUGH_CORE))
def test_a_column_property_of_a_subclass_that_reads_through_core_is_refused(engine, read: str) -> None:
    statement, model = COUNTED_THROUGH_CORE[read]
    refusal = f"Garage through Core, in the column property {model}.garages"
    with WriteGuardedSession(engine.bind) as session, pytest.raises(UnscopedReadError, match=refusal):
        session.exec(statement()).all()


def test_a_read_that_does_not_load_such_a_subclass_is_not_refused(engine) -> None:
    with WriteGuardedSession(engine.bind) as session:
        assert [site.kind for site in session.exec(select(Site)).all()] == ["countedsite"]
        trips = session.exec(select(Trip).options(joinedload(Trip.site))).all()
        assert [trip.site for trip in trips] == [None, None]


def test_a_later_load_through_a_subclass_is_narrowed_by_the_scope_of_the_first_read(engine) -> None:
    with WriteGuardedSession(engine.bind) as session:
        machines = session.exec(select(Machine)).all()
        with including_archived_rows(Garage):
            garages = {machine.place_id: getattr(machine.garage, "id", None) for machine in machines}
            assert session.exec(select(func.count(Garage.id))).one() == 2
    assert garages == {engine.shown: engine.shown, engine.hidden: None}


@pytest.fixture
def boats(engine) -> object:
    """One boat of no subclass, and of each subclass one its reader may see and one it may not."""
    gone = datetime.datetime.now(datetime.UTC)
    place_ids = {True: uuid.uuid4(), False: uuid.uuid4()}  # of the boats to be seen, and of the others

    def add(connection: object, model: type, shown: bool, **own: object) -> None:
        mapper, kind = inspect(model), model.__name__.lower()
        now = {"created_at": gone, "updated_at": gone, "version": 1}
        row = {"id": uuid.uuid4(), "kind": "any" if mapper.inherits is None else kind, "place_id": place_ids[shown], **now}
        root = mapper.base_mapper.local_table
        connection.execute(root.insert().values({**row, **{key: own[key] for key in own if key in root.c}}))
        if mapper.local_table is not root:
            theirs = {key: own[key] for key in own if key in mapper.local_table.c}
            connection.execute(mapper.local_table.insert().values(id=row["id"], **theirs))

    with engine.bind.begin() as connection:
        connection.execute(Dock.__table__.insert().values(id=uuid.uuid4(), created_at=gone, updated_at=gone, version=1))
        add(connection, Boat, True)
        for shown in (True, False):
            add(connection, Ferry, shown, deleted_at=None if shown else gone)
            add(connection, Barge, shown, tenant_id=TENANT_A if shown else TENANT_B)
            add(connection, Yacht, shown, owner_id=ME if shown else OTHER)
            for model in (Parcel, Letter, Crate, Wagon, Tanker):
                add(connection, model, shown, deleted_at=None if shown else gone)
    return SimpleNamespace(bind=engine.bind, **{"shown": place_ids[True], "hidden": place_ids[False]})


def _every(**how: object) -> object:
    return with_polymorphic(Boat, [Ferry, Barge, Yacht], **how)


KINDS = ["any", "barge", "ferry", "yacht"]
BY_THE_BASE = {
    "the base": lambda: select(Boat.kind),
    "its rows": lambda: select(Boat),
    "an alias": lambda: select(aliased(Boat)),
    "in a function": lambda: select(Boat.kind).where(func.length(Boat.kind) > 0),
    "every subclass": lambda: select(_every()),
    "every subclass, as an alias": lambda: select(_every(aliased=True, flat=True)),
    "every subclass, in a second read": lambda: select(Boat).options(selectin_polymorphic(Boat, [Ferry, Barge, Yacht])),
}
RELATED = {"lazily": lazyload, "with a join": joinedload, "in a second read": selectinload, "by subquery": subqueryload}


def _as_me(engine: object, read: Callable[[Session], object]) -> object:
    """What *read* gives a reader of tenant A, or why the session refuses it."""
    with WriteGuardedSession(engine.bind) as session, tenant_context(TENANT_A):
        actor = audit_actor_ctx.set(ME)
        try:
            return read(session)
        except UnscopedReadError as refused:
            return str(refused)
        finally:
            audit_actor_ctx.reset(actor)


@pytest.mark.parametrize("read", sorted(BY_THE_BASE))
def test_a_row_is_filtered_by_the_rules_of_its_own_class_by_whatever_class_it_is_read(boats, read: str) -> None:
    def kinds(session: Session) -> list[str]:
        return sorted(getattr(row, "kind", row) for row in session.exec(BY_THE_BASE[read]()).all())

    assert _as_me(boats, kinds) == KINDS


def test_a_row_that_names_no_class_is_one_of_the_base(boats) -> None:
    with Session(boats.bind) as session:
        seed_rows(session, [Boat(place_id=boats.shown)])
        session.exec(update(Boat).where(Boat.kind == "any").values(kind=None))
        session.commit()
    kinds = _as_me(boats, lambda session: session.exec(select(Boat.kind)).all())
    assert (len(kinds), kinds.count(None)) == (5, 2)


@pytest.mark.parametrize("how", sorted(RELATED))
def test_a_relationship_to_the_base_leaves_out_the_same_rows(boats, how: str) -> None:
    def read(session: Session) -> list[str]:
        dock = session.exec(select(Dock).options(RELATED[how](Dock.boats))).unique().one()
        return sorted(boat.kind for boat in dock.boats)

    assert _as_me(boats, read) == KINDS


@pytest.mark.parametrize("model", [Ferry, Barge, Yacht])
def test_a_subclass_with_a_scope_of_its_own_is_read_by_it(boats, model: type) -> None:
    assert _as_me(boats, lambda session: session.exec(select(func.count(model.id))).one()) == 1
    nothing_hidden = exists().where(Boat.kind == model.__name__.lower(), Boat.place_id == boats.hidden)
    assert _as_me(boats, lambda session: session.exec(select(nothing_hidden)).one()) is False


@pytest.mark.parametrize("model", [Barge, Yacht])
def test_the_table_of_a_subclass_alone_is_filtered_by_the_same_rules(boats, model: type) -> None:
    of_the_table = select(func.count()).select_from(inspect(model).local_table).where(model.id.is_not(None))
    assert _as_me(boats, lambda session: session.exec(of_the_table).one()) == 1


def test_a_subquery_that_sqlalchemy_makes_of_every_subclass_is_refused(boats) -> None:
    # It holds the tables of the subclasses and names no model (ADR 0204 decision 6).
    assert "Barge through Core" in _as_me(boats, lambda session: session.exec(select(_every(aliased=True))).all())


@pytest.mark.parametrize("options", [{}, {"populate_existing": True}], ids=["by its key", "with an option"])
def test_get_finds_a_row_by_the_rules_of_its_own_class(boats, options: dict) -> None:
    with Session(boats.bind) as session:
        ids = {boat.id: boat.place_id == boats.shown for boat in session.exec(select(Boat)).all()}
    assert len(ids) == 7
    found = _as_me(boats, lambda session: {key: session.get(Boat, key, **options) is not None for key in ids})
    assert found == ids


def test_a_row_that_was_hidden_since_is_not_found_by_get(boats) -> None:
    def read(session: Session) -> list[bool]:
        ferry = session.exec(select(Ferry)).one()
        key, answers = ferry.id, [session.get(Boat, ferry.id) is ferry]
        with boats.bind.begin() if boats.bind.dialect.name == "postgresql" else session.get_bind().begin() as connection:
            connection.execute(Boat.__table__.update().values(deleted_at=datetime.datetime.now(datetime.UTC)))
        return [*answers, session.get(Boat, key) is None]

    assert _as_me(boats, read) == [True, True]


def test_a_row_of_an_only_subclass_that_was_hidden_since_is_not_found_by_get(engine) -> None:
    """The session still holds the row, so ``get`` of the base would hand it out without a query."""
    with engine.bind.begin() as connection:
        connection.execute(Seat.__table__.insert().values(line=7, number=1, kind="booked"))
    with WriteGuardedSession(engine.bind) as session:
        booked = session.get(Seat, (7, 1))
        assert booked is not None
        gone = Seat.__table__.update().values(deleted_at=datetime.datetime.now(datetime.UTC))
        Session.connection(session).execute(gone)
        assert session.get(Seat, (7, 1)) is None


@pytest.mark.parametrize("model", [Parcel, Letter, Crate])
def test_a_subclass_with_the_scope_of_its_base_is_filtered_once(boats, model: type) -> None:
    sent: list[str] = []
    event.listen(boats.bind, "before_cursor_execute", lambda _c, _cursor, statement, *_rest: sent.append(statement))
    rows = _as_me(boats, lambda session: session.exec(select(model)).all())
    assert {row.place_id for row in rows} == {boats.shown}
    assert len(rows) == (3 if model is Parcel else 1)
    assert sent[0].count("deleted_at IS NULL") == 1 and " IN (SELECT" not in sent[0]


def test_a_table_of_two_models_is_filtered_by_the_rules_of_the_ones_that_a_select_names(boats, monkeypatch) -> None:
    def predicate(model: type, query: object) -> object:
        return query.where(false()) if model is Label else query

    def count(condition: object) -> object:
        crates = select(func.count()).select_from(Crate).where(condition)
        return _as_me(boats, lambda session: session.exec(crates).one())

    label = Label.id.is_not(None)
    assert [count(label), count(exists().where(label)), count(~exists().where(label))] == [1, 1, 0]
    monkeypatch.setattr(scoping, "_scope_predicates", [*scoping._scope_predicates, predicate])
    assert [count(label), count(exists().where(label)), count(~exists().where(label))] == [0, 0, 1]


OF_A_PALLET = {
    "beside its base": lambda: _pallet_beside_its_base(with_polymorphic(Parcel, [Pallet])),
    "an alias": lambda: select(aliased(Pallet, flat=True).sheet),
    "a column of its own": lambda: select(Pallet.sheet),
    "in a function": lambda: select(func.max(func.abs(Pallet.sheet))),
    "in an EXISTS": lambda: select(Dock.version).where(exists().where(func.abs(Pallet.sheet) == 1)),
}


def _pallet_beside_its_base(parcel: object) -> object:
    return select(parcel.Pallet.sheet).where(parcel.kind == "pallet")


@pytest.mark.parametrize("read", sorted(OF_A_PALLET))
def test_a_subclass_whose_table_has_a_key_of_its_own_is_filtered_by_the_row_of_its_base(engine, read: str) -> None:
    now = datetime.datetime.now(datetime.UTC)
    std = {"created_at": now, "updated_at": now, "version": 1}
    shown, hidden, table = uuid.uuid4(), uuid.uuid4(), inspect(Pallet).local_table
    with engine.bind.begin() as connection:
        connection.execute(Dock.__table__.insert().values(id=shown, **std))
        for key, deleted_at in ((shown, None), (hidden, now)):
            connection.execute(_parcels.insert().values(id=key, kind="pallet", deleted_at=deleted_at, **std))
        # The key of each stands for the base of the other.
        connection.execute(table.insert().values(pallet_id=hidden, parcel_id=shown, sheet=1))
        connection.execute(table.insert().values(pallet_id=shown, parcel_id=hidden, sheet=2))
    assert _as_me(engine, lambda session: session.exec(OF_A_PALLET[read]()).all()) == [1]


def test_a_base_that_always_joins_the_table_of_its_subclass_is_filtered(boats) -> None:
    rows = _as_me(boats, lambda session: session.exec(select(Wagon)).all())
    assert sorted((row.kind, row.place_id) for row in rows) == [("any", boats.shown), ("tanker", boats.shown)]


@pytest.fixture
def berths(engine) -> object:
    """A hull, a raft and an archived raft, each with a berth, and one deck with an awning and an archived one."""
    now = datetime.datetime.now(datetime.UTC)
    ids = {name: uuid.uuid4() for name in ("hull", "raft", "gone raft", "deck", "gone deck", "pair")}
    std = {"created_at": now, "updated_at": now, "version": 1}
    with engine.bind.begin() as connection:
        for name in ("hull", "raft", "gone raft"):
            connection.execute(Hull.__table__.insert().values(id=ids[name], **std))
            connection.execute(Berth.__table__.insert().values(id=ids[name], hull_id=ids[name], **std))
        for name, deleted_at in (("raft", None), ("gone raft", now)):
            connection.execute(inspect(Raft).local_table.insert().values(id=ids[name], deleted_at=deleted_at))
        for name, deleted_at in (("deck", None), ("gone deck", now)):
            connection.execute(Deck.__table__.insert().values(id=ids[name], deleted_at=deleted_at, **std))
        of_both = {"deck_id": ids["deck"], "pair_id": ids["pair"]}
        connection.execute(Berth.__table__.insert().values(id=ids["pair"], **of_both, **std))
        connection.execute(Quay.__table__.insert().values(id=ids["pair"], berth_id=ids["pair"], **std))
        connection.execute(Dock.__table__.insert().values(id=ids["pair"], **std))
        connection.execute(Parcel.__table__.insert().values(id=ids["pair"], kind="any", **std))
    return SimpleNamespace(bind=engine.bind, ids=ids, names={key: name for name, key in ids.items()})


OF_A_HULL = {
    "the base": lambda: select(Hull.id),
    "its rows": lambda: select(Hull),
    "an alias": lambda: select(aliased(Hull)),
    "in a function": lambda: select(Hull.id).where(func.abs(Hull.version) > 0),
}


@pytest.mark.parametrize("read", sorted(OF_A_HULL))
def test_a_row_of_a_subclass_is_told_by_the_table_of_that_subclass(berths, read: str) -> None:
    def names(statement: object) -> object:
        return _as_me(berths, lambda s: sorted(berths.names[getattr(row, "id", row)] for row in s.exec(statement).all()))

    assert (names(OF_A_HULL[read]()), names(select(Raft))) == (["hull", "raft"], ["raft"])
    hulls = ("hull", "raft", "gone raft")
    found = _as_me(berths, lambda session: [session.get(Hull, berths.ids[name]) is not None for name in hulls])
    assert found == [True, True, False]


@pytest.mark.parametrize("how", sorted(RELATED))
def test_a_relationship_to_such_a_base_leaves_out_the_same_rows(berths, how: str) -> None:
    def hulls(session: Session) -> dict[str, bool]:
        read = select(Berth).where(Berth.hull_id.is_not(None)).options(RELATED[how](Berth.hull))
        return {berths.names[berth.id]: berth.hull is not None for berth in session.exec(read).all()}

    assert _as_me(berths, hulls) == {"hull": True, "raft": True, "gone raft": False}


UNRELATED = {
    "a model": (lambda: select(Berth), 4),
    "its key": (lambda: select(Berth.id), 4),
    "a model that leads to it": (lambda: select(Quay), 1),
    "with that model": (lambda: select(Quay).options(joinedload(Quay.berth)), 1),
    "a part of the join": (lambda: select(Dock), 1),
}


@pytest.mark.parametrize("read", sorted(UNRELATED))
def test_a_model_that_leads_to_what_cannot_be_scoped_is_read(berths, read: str) -> None:
    # The relationship is there, and nothing is loaded through it.
    statement, rows = UNRELATED[read]
    assert _as_me(berths, lambda session: len(session.exec(statement()).all())) == rows
    assert _as_me(berths, lambda session: session.exec(select(func.count(Quay.id))).one()) == 1


NOT_SCOPED = {"deck": "A subclass of Deck has a row scope of its own", "pair": "Pair .* mapped to a join|Parcel through Core"}


@pytest.mark.parametrize("name", sorted(NOT_SCOPED))
@pytest.mark.parametrize("how", sorted(RELATED))
def test_what_cannot_be_scoped_is_refused_when_it_is_loaded(berths, how: str, name: str) -> None:
    read = select(Berth).where(Berth.id == berths.ids["pair"]).options(RELATED[how](getattr(Berth, name)))
    with WriteGuardedSession(berths.bind) as session, pytest.raises(UnscopedReadError, match=NOT_SCOPED[name]):
        getattr(session.exec(read).unique().one(), name)


def _scope_the_voyages(monkeypatch: pytest.MonkeyPatch) -> None:
    def predicate(model: type, query: object) -> object:
        return query.where(Voyage.version == 1) if model is Voyage else query

    monkeypatch.setattr(scoping, "_scope_predicates", [*scoping._scope_predicates, predicate])


@pytest.mark.parametrize("how", sorted(RELATED))
def test_a_model_of_two_tables_with_a_row_predicate_is_refused_when_it_is_loaded(berths, monkeypatch, how: str) -> None:
    berth = select(Berth).where(Berth.id == berths.ids["pair"])
    loaded = berth.options(RELATED[how](Berth.voyage))
    with WriteGuardedSession(berths.bind) as session:
        assert session.exec(loaded).unique().one().voyage is None  # it has no rule yet, and its SQL is kept
    _scope_the_voyages(monkeypatch)
    with WriteGuardedSession(berths.bind) as session:
        assert len(session.exec(berth).all()) == 1
        # The berth leads to the voyages, and this reads one of their two tables by its own model.
        assert session.exec(select(func.count(Trip.id)).where(exists().where(Berth.version == 1))).one() == 2
        with pytest.raises(UnscopedReadError, match="Voyage .* mapped to a join"):
            assert session.exec(loaded).unique().one().voyage is None


NAMES_A_VOYAGE = {
    "its rows": lambda: select(Voyage),
    "in a function": lambda: select(func.count()).where(func.abs(Voyage.version) > 0),
    "in a nested SELECT": lambda: select(func.count(Trip.id)).where(exists().where(func.abs(Voyage.version) > 0)),
    "in the condition of a relationship": lambda: select(Berth.id).where(Berth.voyage.has()),
}


@pytest.mark.parametrize("read", sorted(NAMES_A_VOYAGE))
def test_a_model_of_two_tables_with_a_row_predicate_is_refused_wherever_it_is_named(berths, monkeypatch, read: str) -> None:
    _scope_the_voyages(monkeypatch)
    with WriteGuardedSession(berths.bind) as session, pytest.raises(UnscopedReadError, match="Voyage .* mapped to a join"):
        session.exec(NAMES_A_VOYAGE[read]()).all()


def test_a_row_predicate_that_names_a_model_of_two_tables_is_refused(berths, monkeypatch) -> None:
    def predicate(model: type, query: object) -> object:
        return query.where(exists().where(func.abs(Voyage.version) > 0)) if model is Dock else query

    _scope_the_voyages(monkeypatch)
    monkeypatch.setattr(scoping, "_scope_predicates", [*scoping._scope_predicates, predicate])
    with WriteGuardedSession(berths.bind) as session, pytest.raises(UnscopedReadError, match="Voyage .* mapped to a join"):
        session.exec(select(Dock.id)).all()


def test_a_row_of_a_model_of_two_tables_is_refreshed(berths, monkeypatch) -> None:
    now = datetime.datetime.now(datetime.UTC)
    std = {"id": uuid.uuid4(), "created_at": now, "updated_at": now, "version": 1}
    with berths.bind.begin() as connection:
        connection.execute(Survey.__table__.insert().values(**std))
    with WriteGuardedSession(berths.bind) as session:
        voyage = session.exec(select(Voyage)).first()
        _scope_the_voyages(monkeypatch)
        session.refresh(voyage)
        assert voyage.version == 1


def test_a_base_whose_table_does_not_tell_its_subclass_is_refused(berths) -> None:
    with WriteGuardedSession(berths.bind) as session:
        for read in (select(Deck), select(func.count(Deck.id)), select(aliased(Deck))):
            with pytest.raises(UnscopedReadError, match="A subclass of Deck has a row scope of its own"):
                session.exec(read).all()
        with pytest.raises(UnscopedReadError, match="A subclass of Deck has a row scope of its own"):
            session.get(Deck, berths.ids["deck"])
    # A read of the subclass takes every row as one of that subclass.
    awnings = _as_me(berths, lambda session: [berths.names[row.id] for row in session.exec(select(Awning)).all()])
    assert awnings == ["deck"]


def test_a_row_predicate_that_names_such_a_base_is_refused_beside_a_read_of_the_subclass(berths, monkeypatch) -> None:
    def predicate(model: type, query: object) -> object:
        return query.where(exists().where(Deck.version == 1)) if model is Dock else query

    awnings = select(func.count(Awning.id)).where(~exists().where(Dock.version == 0))
    assert _as_me(berths, lambda session: session.exec(awnings).one()) == 1
    monkeypatch.setattr(scoping, "_scope_predicates", [*scoping._scope_predicates, predicate])
    assert "A subclass of Deck has a row scope of its own" in str(_as_me(berths, lambda session: session.exec(awnings).one()))


def test_a_row_that_was_just_written_is_refreshed_whatever_its_base(berths) -> None:
    def written(session: Session) -> object:
        deck = Deck()
        Session.add(session, deck)
        session.flush()
        session.refresh(deck)
        return deck.deleted_at

    assert _as_me(berths, written) is None


def test_an_archived_row_of_two_tables_is_refreshed(boats) -> None:
    with WriteGuardedSession(boats.bind) as session:
        crate = session.exec(select(Crate)).one()
        now = datetime.datetime.now(datetime.UTC)
        Session.connection(session).execute(Parcel.__table__.update().values(deleted_at=now))
        session.refresh(crate)
        assert crate.deleted_at is not None


def test_a_class_between_that_no_row_names_gives_its_rule_to_its_subclasses_alone(engine) -> None:
    now = datetime.datetime.now(datetime.UTC)
    with engine.bind.begin() as connection:
        for kind in ("any", "truck"):
            for deleted_at in (None, now):
                row = {"id": uuid.uuid4(), "kind": kind, "created_at": now, "updated_at": now, "version": 1}
                connection.execute(Cart.__table__.insert().values(**row, deleted_at=deleted_at))
    with WriteGuardedSession(engine.bind) as session:
        assert sorted(session.exec(select(Cart.kind)).all()) == ["any", "any", "truck"]
        assert session.exec(select(func.count(Powered.id))).one() == 1


KEYS = {
    "a tuple": lambda **key: tuple(key.values()),
    "a list": lambda **key: list(key.values()),
    "a dict": lambda **key: key,
    "a dict in another order": lambda **key: dict(reversed(key.items())),
}


@pytest.mark.parametrize("options", [{}, {"populate_existing": True}], ids=["by its key", "with an option"])
@pytest.mark.parametrize("form", sorted(KEYS))
def test_get_takes_a_key_in_every_form(boats, form: str, options: dict) -> None:
    key, now = KEYS[form], datetime.datetime.now(datetime.UTC)
    with boats.bind.begin() as connection:
        for number, deleted_at in ((1, None), (2, now)):
            row = {"line": 7, "number": number, "kind": "booked", "deleted_at": deleted_at}
            connection.execute(Seat.__table__.insert().values(row))
        ids = {row.place_id: row.id for row in connection.execute(select(Boat.__table__).where(Boat.kind == "ferry"))}

    def found(model: type, **columns: object) -> object:
        with WriteGuardedSession(boats.bind) as session:
            try:
                return session.get(model, key(**columns), **options) is not None
            except SQLAlchemyError as error:
                return type(error).__name__

    for model in (Boat, Ferry):
        assert [found(model, id=ids[place]) for place in (boats.shown, boats.hidden)] == [True, False]
    for model in (Seat, Booked):
        assert [found(model, line=line, number=number) for line, number in ((7, 1), (7, 2), (1, 7))] == [True, False, False]


@pytest.mark.parametrize("options", [{}, {"populate_existing": True}], ids=["by its key", "with an option"])
def test_get_takes_a_text_for_one_key_and_a_dict_by_the_names_of_the_model(engine, options: dict) -> None:
    now = datetime.datetime.now(datetime.UTC)
    with engine.bind.begin() as connection:
        for name, deleted_at in (("gate", None), ("gone", now)):
            connection.execute(Badge.__table__.insert().values(badge_name=name, deleted_at=deleted_at))
    with WriteGuardedSession(engine.bind) as session:
        for key in ("gate", ("gate",), {"name": "gate"}):
            assert session.get(Badge, key, **options).name == "gate"
        for key in ("gone", {"name": "gone"}):
            assert session.get(Badge, key, **options) is None
        with pytest.raises(SQLAlchemyError, match="a value for name"):
            session.get(Badge, {"badge_name": "gate"}, **options)


@pytest.mark.parametrize("wrong", [7, (7, 1, 1), {"line": 7}, {"line": 7, "seat": 1}], ids=str)
def test_get_refuses_a_key_with_other_columns(boats, wrong: object) -> None:
    with WriteGuardedSession(boats.bind) as session:
        with pytest.raises(SQLAlchemyError) as refused:
            session.get(Seat, wrong)
    assert "primary key" in str(refused.value)


READ_UNDER_A_PREDICATE = {
    "the base": lambda: select(Vehicle),
    "a subclass": lambda: select(Car),
    "the last subclass": lambda: select(Cab),
    "a relationship": lambda: select(Trip).options(selectinload(Trip.vehicle)),
}


@pytest.mark.parametrize("read", sorted(READ_UNDER_A_PREDICATE))
@pytest.mark.parametrize("scoped", [Vehicle, Car, Cab])
def test_a_rule_for_one_class_holds_for_the_rows_of_its_subclasses(engine, monkeypatch, scoped: type, read: str) -> None:
    # A predicate can name one class. A subclass can add a rule, and never lift one.
    def near(model: type, query: object) -> object:
        return query.where(Vehicle.place_id == engine.shown) if model is scoped else query

    monkeypatch.setattr(scoping, "_scope_predicates", [*scoping._scope_predicates, near])
    with WriteGuardedSession(engine.bind) as session:
        rows = session.exec(READ_UNDER_A_PREDICATE[read]()).unique().all()
        found = [getattr(row, "vehicle", row) for row in rows]
        assert {row.place_id for row in found if row is not None} == {engine.shown}


def test_a_subclass_with_a_whole_table_of_its_own_is_filtered_there(engine) -> None:
    now = datetime.datetime.now(datetime.UTC)
    with engine.bind.begin() as connection:
        for deleted_at in (None, now):
            row = {"id": uuid.uuid4(), "created_at": now, "updated_at": now, "version": 1}
            connection.execute(_canoes.insert().values(**row, deleted_at=deleted_at))
        connection.execute(Hull.__table__.insert().values(row))  # with the key of the archived canoe
    sent: list[str] = []
    event.listen(engine.bind, "before_cursor_execute", lambda _c, _cursor, statement, *_rest: sent.append(statement))
    with WriteGuardedSession(engine.bind) as session:
        assert session.exec(select(func.count(Hull.id))).one() == 1
        assert "canoe" not in sent[-1]  # no row of the base is asked whether it is one
        assert session.exec(select(func.count()).where(func.abs(Canoe.version) > 0)).one() == 1
        assert len(session.exec(select(Canoe)).all()) == 1
    beside_the_base = select(func.count(Canoe.id)).where(~exists().where(Hull.version == -1))
    assert _as_me(engine, lambda session: session.exec(beside_the_base).one()) == 1


def test_a_row_scoped_model_that_is_mapped_to_a_join_is_refused(engine) -> None:
    with WriteGuardedSession(engine.bind) as session, pytest.raises(UnscopedReadError, match="Pair .* mapped to a join"):
        session.exec(select(Pair.id)).all()


LISTED = {
    "its rows": lambda model: select(model.kind),
    "an alias": lambda model: select(aliased(model).kind),
    "in a function": lambda model: select(func.max(model.kind)).where(func.length(model.kind) > 0).group_by(model.id),
}


@pytest.mark.parametrize("read", sorted(LISTED))
def test_a_model_that_is_mapped_to_a_query_is_filtered(boats, read: str) -> None:
    now = datetime.datetime.now(datetime.UTC)
    with boats.bind.begin() as connection:
        for kind, deleted_at in (("kept", None), ("gone", now)):
            row = {"id": uuid.uuid4(), "kind": kind, "created_at": now, "updated_at": now, "version": 1}
            connection.execute(_sheets.insert().values(**row, deleted_at=deleted_at))

    def kinds(model: type) -> object:
        return _as_me(boats, lambda session: sorted(session.exec(LISTED[read](model)).all()))

    assert kinds(Listed) == ["kept"]
    assert kinds(ListedParcel) == ["any", "crate", "letter"]
    assert "Parcel through Core" in kinds(ListedRow)
