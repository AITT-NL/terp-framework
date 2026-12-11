"""A declared condition orders two columns and bounds integers and dates (ADR 0241)."""

import json
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from typing import ClassVar
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Table,
)
from sqlalchemy.orm import registry
from sqlmodel import Field, Session, create_engine
from terp_spec import spec_dir

from terp.core import (
    AuditAction,
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    Invariant,
    Rules,
    UtcDateTime,
    ValidationFailedError,
    build_crud_router,
    col,
    declared_rules,
    get_session,
)
from terp.core._rule_invariants import _matches, instant_text
from terp.core.app import register_error_handlers
from terp.core.rule_data import StoredRulePlan

ORDER = "A booking ends after it starts."
WINDOW = "Sales close on or after they open."
SEATS = "A booking holds at least one seat."
DEPOSIT = "The deposit is less than the price."
SEASON = "Sales open in 2026 or later."
HORIZON = "A booking starts before the next century."
CENTURY = datetime(2100, 1, 1, 1, 0, 0, 500000, tzinfo=timezone(timedelta(hours=1)))


class PrivateBase(BaseTable, registry=registry()):
    pass


class Booking(PrivateBase, table=True):
    __tablename__ = "comparison_booking"
    starts_at: datetime = Field(sa_type=UtcDateTime(), nullable=False)
    ends_at: datetime = Field(sa_type=UtcDateTime(), nullable=False)
    opens_on: date
    closes_on: date | None = None
    capacity: int
    price: Decimal = Field(max_digits=7, decimal_places=2)
    deposit: Decimal = Field(max_digits=7, decimal_places=2)
    note: str = Field(default="", max_length=40)
    rules: ClassVar[Rules] = Rules(
        Invariant("comparison.order", col("ends_at") > col("starts_at"), ORDER),
        Invariant(
            "comparison.window",
            col("closes_on").is_null() | (col("closes_on") >= col("opens_on")),
            WINDOW,
        ),
        Invariant("comparison.seats", col("capacity") >= 1, SEATS),
        Invariant("comparison.deposit", col("deposit") < col("price"), DEPOSIT),
        Invariant("comparison.season", col("opens_on") >= date(2026, 1, 1), SEASON),
        Invariant("comparison.horizon", col("starts_at") < CENTURY, HORIZON),
    )


class Create(BaseSchema):
    starts_at: datetime
    ends_at: datetime
    opens_on: date
    closes_on: date | None = None
    capacity: int
    price: Decimal
    deposit: Decimal
    note: str = ""


class Patch(BaseUpdateSchema):
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    closes_on: date | None = None
    capacity: int | None = None
    deposit: Decimal | None = None
    note: str | None = None


class Read(BaseSchema):
    id: UUID
    version: int
    starts_at: datetime
    ends_at: datetime
    closes_on: date | None
    capacity: int
    deposit: Decimal
    note: str


class Bookings(BaseService[Booking, Create, Patch]):
    model = Booking


VALID = {
    "starts_at": "2026-05-01T10:00:00Z",
    "ends_at": "2026-05-01T12:00:00Z",
    "opens_on": "2026-03-01",
    "capacity": 1,
    "price": "100.00",
    "deposit": "99.99",
}


@pytest.fixture
def engine(terp_db_url, terp_validate_writes):
    db = create_engine(terp_db_url)
    try:
        Booking.__table__.create(db)
        yield db
    finally:
        db.dispose()


@pytest.fixture
def client(engine):
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(
        build_crud_router(Bookings(), read_schema=Read, create_schema=Create, update_schema=Patch)
    )

    def sessions():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = sessions
    with TestClient(app) as test_client:
        yield test_client


def refusal(response):
    assert response.status_code == 400, response.text
    assert response.json()["code"] == "validation_failed"
    return [(d["code"], d["loc"], d["msg"]) for d in response.json()["details"]]


def test_two_instants_are_compared_as_instants_and_a_strict_bound_refuses_equality(client):
    assert client.post("/", json=VALID).status_code == 201
    same = {**VALID, "ends_at": VALID["starts_at"]}
    assert refusal(client.post("/", json=same)) == [("comparison.order", "ends_at", ORDER)]
    later = {**VALID, "ends_at": "2026-05-01T10:00:00.000001Z"}
    assert client.post("/", json=later).status_code == 201
    # 11:00 at +02:00 is 09:00 UTC: the wall clock reads later, the instant is earlier.
    zoned = {**VALID, "ends_at": "2026-05-01T11:00:00+02:00"}
    assert refusal(client.post("/", json=zoned)) == [("comparison.order", "ends_at", ORDER)]
    shifted = {**VALID, "ends_at": "2026-05-01T13:00:00+02:00"}
    assert client.post("/", json=shifted).status_code == 201


def test_an_update_of_either_column_is_judged_and_a_refusal_changes_nothing(client):
    before = client.post("/", json=VALID).json()
    moved = client.patch(
        f"/{before['id']}",
        json={"starts_at": "2026-05-01T12:00:00Z", "version": before["version"]},
    )
    assert refusal(moved) == [("comparison.order", "starts_at", ORDER)]
    shortened = client.patch(
        f"/{before['id']}",
        json={"ends_at": "2026-05-01T09:59:59Z", "version": before["version"]},
    )
    assert refusal(shortened) == [("comparison.order", "ends_at", ORDER)]
    assert client.get(f"/{before['id']}").json() == before
    kept = client.patch(
        f"/{before['id']}",
        json={"ends_at": "2026-05-01T10:00:01Z", "version": before["version"]},
    )
    assert kept.status_code == 200, kept.text


def test_bounds_on_an_integer_a_decimal_pair_and_a_date(client):
    assert refusal(client.post("/", json={**VALID, "capacity": 0})) == [
        ("comparison.seats", "capacity", SEATS)
    ]
    assert refusal(client.post("/", json={**VALID, "deposit": "100.00"})) == [
        ("comparison.deposit", "deposit", DEPOSIT)
    ]
    assert refusal(client.post("/", json={**VALID, "opens_on": "2025-12-31"})) == [
        ("comparison.season", "opens_on", SEASON)
    ]
    assert client.post("/", json={**VALID, "opens_on": "2026-01-01"}).status_code == 201
    assert refusal(
        client.post(
            "/",
            json={
                **VALID,
                "starts_at": "2100-01-01T00:00:00.5Z",
                "ends_at": "2100-01-02T00:00:00Z",
            },
        )
    ) == [("comparison.horizon", "starts_at", HORIZON)]
    early = {**VALID, "starts_at": "2100-01-01T00:00:00.499999Z", "ends_at": "2100-01-02T00:00:00Z"}
    assert client.post("/", json=early).status_code == 201


def test_a_tested_nullable_column_passes_empty_and_is_ordered_when_set(client):
    assert client.post("/", json={**VALID, "closes_on": None}).status_code == 201
    assert client.post("/", json={**VALID, "closes_on": "2026-03-01"}).status_code == 201
    assert refusal(client.post("/", json={**VALID, "closes_on": "2026-02-28"})) == [
        ("comparison.window", "closes_on", WINDOW)
    ]


def stored(engine, **values):
    identity = uuid4()
    row = {
        "id": identity,
        "starts_at": datetime(2026, 5, 1, 12, tzinfo=UTC),
        "ends_at": datetime(2026, 5, 1, 10, tzinfo=UTC),
        "opens_on": date(2026, 3, 1),
        "capacity": 1,
        "price": Decimal("100.00"),
        "deposit": Decimal("10.00"),
        **values,
    }
    with engine.begin() as connection:
        connection.execute(Booking.__table__.insert().values(**row))
    return identity


def test_an_edit_that_leaves_both_columns_alone_is_not_judged_by_their_rule(client, engine):
    historical = stored(engine)
    before = client.get(f"/{historical}").json()
    noted = client.patch(f"/{historical}", json={"note": "kept", "version": before["version"]})
    assert noted.status_code == 200, noted.text
    touched = client.patch(
        f"/{historical}",
        json={"starts_at": "2026-05-01T11:00:00Z", "version": noted.json()["version"]},
    )
    assert refusal(touched) == [("comparison.order", "starts_at", ORDER)]


def test_a_naive_datetime_a_service_writes_is_taken_as_utc(engine):
    identity = stored(engine, ends_at=datetime(2026, 5, 1, 13, tzinfo=UTC))
    service = Bookings()
    with Session(engine) as session:
        row = service.get(session, identity)
        # Naive 13:30 is 13:30 UTC, after the stored aware end at 13:00 UTC.
        row.starts_at = datetime(2026, 5, 1, 13, 30)
        with pytest.raises(ValidationFailedError) as refused:
            service._save(session, row, AuditAction.UPDATED)
        assert refused.value.details[0].code == "comparison.order"
    with Session(engine) as session:
        row = service.get(session, identity)
        row.starts_at = datetime(2026, 5, 1, 12, 30)
        service._save(session, row, AuditAction.UPDATED)
    with Session(engine) as session:
        assert service.get(session, identity).starts_at == datetime(2026, 5, 1, 12, 30, tzinfo=UTC)


def test_check_data_reports_a_stored_row_that_breaks_a_two_column_rule(engine):
    good, bad = stored(engine, ends_at=datetime(2026, 5, 1, 13, tzinfo=UTC)), stored(engine)
    plan = StoredRulePlan(Booking)
    with engine.connect() as connection:
        rows = {
            row["id"]: dict(plan.check(row))
            for row in connection.execute(Booking.__table__.select()).mappings()
        }
    assert rows[good] == {}
    assert rows[bad] == {"comparison.order": [{"reason": "invariant_failed"}]}


def test_the_record_names_both_columns_and_typed_literals_and_fits_the_contract():
    records = {record["id"]: record for record in declared_rules(Booking)}
    ends, starts = ({"op": "col", "name": name} for name in ("ends_at", "starts_at"))
    order = records["comparison.order"]
    assert order["body"]["condition"] == {"op": ">", "left": ends, "right": starts}
    assert order["reads"] == ["ends_at", "starts_at"]
    assert order["columns"]["ends_at"] == {"type": "datetime", "nullable": False, "personal": False}
    window = records["comparison.window"]["body"]["condition"]
    assert window["right"]["right"] == {"op": "col", "name": "opens_on"}
    assert records["comparison.window"]["columns"]["closes_on"]["nullable"] is True
    assert records["comparison.seats"]["body"]["condition"]["right"] == {"op": "integer", "value": 1}
    assert records["comparison.seats"]["columns"]["capacity"]["type"] == "integer"
    assert records["comparison.deposit"]["body"]["condition"]["op"] == "<"
    assert records["comparison.season"]["body"]["condition"]["right"] == {
        "op": "date",
        "value": "2026-01-01",
    }
    assert records["comparison.horizon"]["body"]["condition"]["right"] == {
        "op": "datetime",
        "value": "2100-01-01T00:00:00.5Z",
    }
    schema = json.loads((spec_dir() / "rules-declaration.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate({"schemaVersion": 1, "rules": list(records.values())})


@pytest.mark.parametrize(
    ("instant", "text"),
    [
        (datetime(2026, 5, 1, 10, tzinfo=UTC), "2026-05-01T10:00:00Z"),
        (datetime(2026, 5, 1, 12, 0, 0, 120000, tzinfo=timezone(timedelta(hours=2))), "2026-05-01T10:00:00.12Z"),
        (datetime(999, 1, 1, tzinfo=UTC), "0999-01-01T00:00:00Z"),
        (datetime(2026, 1, 1, 0, 0, 0, 1, tzinfo=UTC), "2026-01-01T00:00:00.000001Z"),
    ],
)
def test_an_instant_is_written_as_utc_with_only_the_fraction_it_has(instant, text):
    assert instant_text(instant) == text


@pytest.mark.parametrize(
    ("condition", "values", "passes"),
    [
        # Kleene: an empty operand makes a comparison unknown, and only a true condition passes.
        (lambda: col("x") <= 5, {"x": None}, False),
        (lambda: ~(col("x") <= 5), {"x": None}, False),
        (lambda: ~(col("x") <= 5), {"x": 6}, True),
        (lambda: col("x").is_null() | (col("x") <= 5), {"x": None}, True),
        (lambda: (col("x") <= 5) | col("x").is_null(), {"x": None}, True),
        (lambda: (col("x") <= 5) & col("x").is_null(), {"x": None}, False),
        (lambda: ~((col("x") <= 5) & col("x").is_null()), {"x": None}, False),
        (lambda: ~((col("x") <= 5) & ~col("x").is_null()), {"x": None}, True),
        (lambda: (col("x") <= 5) | (col("y") >= 1), {"x": None, "y": 2}, True),
        (lambda: (col("x") <= 5) | (col("y") >= 1), {"x": None, "y": 0}, False),
        (lambda: ~((col("x") <= 5) | (col("y") >= 1)), {"x": None, "y": 0}, False),
        (lambda: ~((col("x") <= 5) | (col("y") >= 1)), {"x": 6, "y": 0}, True),
        (lambda: col("x") < col("y"), {"x": 1, "y": None}, False),
        (lambda: ~(col("x") < col("y")), {"x": 1, "y": None}, False),
        (lambda: col("x") < col("y"), {"x": 1, "y": 2}, True),
        (lambda: col("x") > col("y"), {"x": 2, "y": 2}, False),
        (lambda: col("x") >= col("y"), {"x": 2, "y": 2}, True),
        (lambda: col("x") <= col("y"), {"x": 3, "y": 2}, False),
        (
            lambda: col("x") < col("y"),
            {"x": datetime(2026, 5, 1, 12), "y": datetime(2026, 5, 1, 13, tzinfo=timezone(timedelta(hours=2)))},
            False,
        ),
        (
            lambda: col("x") < col("y"),
            {"x": datetime(2026, 5, 1, 10), "y": datetime(2026, 5, 1, 13, tzinfo=timezone(timedelta(hours=2)))},
            True,
        ),
        (lambda: col("s").equals("a") | (col("x") <= 5), {"s": "a", "x": None}, True),
        (lambda: col("s").not_equals("a") & (col("x") <= 5), {"s": "a", "x": None}, False),
    ],
)
def test_three_valued_logic_passes_only_a_true_condition(condition, values, passes):
    assert _matches(condition(), values) is passes


def mapped(*columns, rule, name="comparison_binding"):
    reg = registry()
    table = Table(name, reg.metadata, Column("id", Integer, primary_key=True), *columns)
    model = type(name, (), {"rules": Rules(rule)})
    reg.map_imperatively(model, table)
    return model


def nonnull(name, sql_type):
    return Column(name, sql_type, nullable=False)


AT = UtcDateTime()


@pytest.mark.parametrize(
    ("columns", "condition", "error"),
    [
        (
            (nonnull("opens_on", Date()), Column("closes_on", Date(), nullable=True)),
            lambda: col("closes_on") >= col("opens_on"),
            r"compares the nullable column closes_on\. Say what an empty closes_on means, "
            r"for example col\('closes_on'\)\.is_null\(\)",
        ),
        (
            (Column("capacity", Integer(), nullable=True),),
            lambda: ~col("capacity").is_null() & (col("capacity") >= 1) | (col("capacity") >= 2),
            None,
        ),
        (
            (nonnull("opens_on", Date()), nonnull("starts_at", AT)),
            lambda: col("opens_on") <= col("starts_at"),
            "compares the date column opens_on with the datetime column starts_at",
        ),
        (
            (nonnull("price", Numeric(7, 2)), nonnull("capacity", Integer())),
            lambda: col("price") <= col("capacity"),
            "compares the decimal column price with the integer column capacity",
        ),
        (
            (nonnull("note", String(10)), nonnull("status", String(10))),
            lambda: col("note") >= col("status"),
            "cannot order the text column note",
        ),
        ((nonnull("active", Boolean()),), lambda: col("active") >= 1, "cannot order the boolean column"),
        ((nonnull("capacity", Integer()),), lambda: col("capacity") >= 2**31, "needs an integer limit that fits capacity"),
        ((nonnull("capacity", Integer()),), lambda: col("capacity") >= -(2**31), "needs an integer limit"),
        ((nonnull("capacity", Integer()),), lambda: col("capacity") >= 2**31 - 1, None),
        ((nonnull("capacity", SmallInteger()),), lambda: col("capacity") <= 2**15, "needs an integer limit"),
        ((nonnull("capacity", SmallInteger()),), lambda: col("capacity") <= 2**15 - 1, None),
        ((nonnull("capacity", BigInteger()),), lambda: col("capacity") <= 2**53, "needs an integer limit"),
        ((nonnull("capacity", BigInteger()),), lambda: col("capacity") <= 2**53 - 1, None),
        ((nonnull("capacity", Integer()),), lambda: col("capacity") >= Decimal(1), "needs an integer limit"),
        ((nonnull("capacity", Integer()),), lambda: col("capacity") >= 1.0, "needs an integer limit"),
        ((nonnull("capacity", Integer()),), lambda: col("capacity") >= date(2026, 1, 1), "needs an integer limit"),
        ((nonnull("opens_on", Date()),), lambda: col("opens_on") >= datetime(2026, 1, 1, tzinfo=UTC), "needs a date limit"),
        ((nonnull("opens_on", Date()),), lambda: col("opens_on") >= 20260101, r"needs a date limit, such as date\(2026, 1, 1\), that fits opens_on"),
        ((nonnull("starts_at", AT),), lambda: col("starts_at") >= date(2026, 1, 1), "needs an aware datetime"),
        (
            (nonnull("starts_at", AT),),
            lambda: col("starts_at") >= datetime(2026, 1, 1),
            r"needs an aware datetime limit, such as datetime\(2026, 1, 1, tzinfo=UTC\), "
            r"that fits starts_at",
        ),
        (
            (nonnull("starts_at", AT),),
            lambda: col("starts_at") > datetime.min.replace(tzinfo=timezone(timedelta(hours=5))),
            "needs an aware datetime",
        ),
        ((nonnull("price", Numeric(7, 2)),), lambda: col("price") >= date(2026, 1, 1), "needs an exact decimal limit that fits price"),
        ((nonnull("price", Numeric(5, 2)),), lambda: col("price") < 10**6, "needs an exact decimal limit"),
        ((nonnull("price", Numeric(5, 2)),), lambda: col("price") > Decimal("0.001"), "needs an exact decimal limit"),
        ((nonnull("price", Numeric(5, 2)),), lambda: col("price") > -1, None),
        (
            (Column("price", Numeric(5, 2), nullable=False, onupdate=Decimal(0)),),
            lambda: col("price") > -1,
            "needs a non-nullable, row-owned decimal column price",
        ),
    ],
)
def test_binding_holds_each_operand_to_its_column(columns, condition, error):
    rule = Invariant("comparison.bound", condition(), "Bound.")
    if error is None:
        mapped(*columns, rule=rule)
        return
    with pytest.raises(ValueError, match=error):
        mapped(*columns, rule=rule)


def test_a_rule_reading_a_column_twice_records_it_once_and_binds_its_other_operand():
    model = mapped(
        nonnull("opens_on", Date()),
        Column("closes_on", Date(), nullable=True),
        rule=Invariant(
            "comparison.twice",
            col("closes_on").is_null() | (col("closes_on") > col("opens_on")) & (col("opens_on") >= date(2026, 1, 1)),
            "Twice.",
        ),
    )
    (record,) = declared_rules(model)
    assert record["reads"] == ["closes_on", "opens_on"]
    assert sorted(record["columns"]) == ["closes_on", "opens_on"]
