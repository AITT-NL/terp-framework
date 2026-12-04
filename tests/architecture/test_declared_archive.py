"""Compound row conditions apply to the real soft-delete and transaction paths."""

import json
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import ClassVar
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import (
    Boolean,
    Column,
    Date,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Table,
    inspect,
)
from sqlalchemy.orm import registry
from sqlmodel import Field, Session, create_engine
from terp_spec import spec_dir

from terp.cli.schema import build_schema_graph, render_schema_graph
from terp.core import (
    AuditAction,
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    Invariant,
    NotFoundError,
    Personal,
    Rules,
    SoftDeleteMixin,
    UnvalidatedWriteError,
    ValidationFailedError,
    build_crud_router,
    col,
    declared_rules,
    get_session,
)
from terp.core.app import register_error_handlers

SAYS = "Only draft quotes can be archived."


def archive_condition(stamp, status):
    return stamp.is_null() | status.equals("draft")


class PrivateBase(BaseTable, registry=registry()):
    pass


class Quote(SoftDeleteMixin, PrivateBase, table=True):
    __tablename__ = "quote"
    status: str = Field(default="draft", max_length=16)
    reason: str | None = Personal(default=None, max_length=100)
    discount_pct: Decimal = Field(default=Decimal(0), max_digits=5, decimal_places=2)
    rules: ClassVar[Rules] = Rules(
        Invariant(
            "quote.archive", archive_condition(col("deleted_at"), col("status")), SAYS
        ),
        Invariant("quote.discount-ceiling", col("discount_pct") <= 25, "At most 25%."),
        Invariant(
            "quote.reason",
            col("status").not_equals("cancelled") | ~col("reason").is_null(),
            "A cancelled quote states its reason.",
        ),
    )


class Create(BaseSchema):
    status: str = "draft"


class Patch(BaseUpdateSchema):
    status: str | None = None


class Read(BaseSchema):
    id: UUID
    version: int
    status: str


class Quotes(BaseService[Quote, Create, Patch]):
    model = Quote


@pytest.fixture
def engine(terp_db_url, terp_validate_writes):
    db = create_engine(terp_db_url)
    try:
        Quote.__table__.create(db)
        yield db
    finally:
        db.dispose()


def historical(engine, status):
    identity = uuid4()
    with engine.begin() as conn:
        conn.execute(
            Quote.__table__.insert().values(id=identity, status=status, discount_pct=30)
        )
    return identity


def stored(engine, identity):
    # A new connection can see the persisted timestamp of an archived row.
    with engine.connect() as conn:
        table = Quote.__table__
        return (
            conn.execute(table.select().where(table.c.id == identity)).mappings().one()
        )


def test_archive_checks_the_changed_columns_and_preserves_a_refused_historical_row(
    engine,
):
    draft, approved = (historical(engine, status) for status in ("draft", "approved"))
    before = stored(engine, approved)
    service = Quotes()
    with Session(engine) as session:
        service.delete(session, draft)
    archived = stored(engine, draft)
    assert archived.deleted_at is not None and archived.discount_pct == Decimal("30.00")
    with Session(engine) as session:
        with pytest.raises(NotFoundError):
            service.get(session, draft)
        with pytest.raises(ValidationFailedError) as refused:
            service.delete(session, approved)
        assert [d.as_dict() for d in refused.value.details] == [
            {"code": "quote.archive", "loc": "deleted_at", "msg": SAYS}
        ]
    assert stored(engine, approved) == before
    with Session(engine) as session:
        row = service.get(session, approved)
        assert row.deleted_at is None and row.version == before.version


def test_http_delete_uses_the_same_refusal_and_visibility(engine):
    draft, approved = (historical(engine, status) for status in ("draft", "approved"))
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(
        build_crud_router(
            Quotes(), read_schema=Read, create_schema=Create, update_schema=Patch
        )
    )

    def sessions():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = sessions
    with TestClient(app) as client:
        before = client.get(f"/{approved}").json()
        denied = client.delete(f"/{approved}")
        assert denied.status_code == 400
        assert denied.json()["details"] == [
            {"code": "quote.archive", "loc": "deleted_at", "msg": SAYS}
        ]
        assert client.get(f"/{approved}").json() == before
        assert client.delete(f"/{draft}").status_code == 204
        assert client.get(f"/{draft}").status_code == 404


def test_explicit_flush_and_late_hook_writes_preserve_the_archive_contract(engine):
    class LateArchive(Quotes):
        def _after_write(self, session, row, action):
            row.deleted_at = datetime.now(UTC)

    identity = historical(engine, "approved")
    before = stored(engine, identity)
    with Session(engine) as session:
        row = Quotes().get(session, identity)
        row.deleted_at = datetime.now(UTC)
        session.flush()
        session.expire(row)
        with pytest.raises(ValidationFailedError) as refused:
            Quotes()._save(session, row, AuditAction.UPDATED)
        assert refused.value.details[0].loc == "deleted_at"
        with pytest.raises(UnvalidatedWriteError, match="deleted_at"):
            LateArchive()._save(session, row, AuditAction.UPDATED)
    assert stored(engine, identity) == before


def test_new_rows_and_either_changed_field_are_checked(engine):
    with Session(engine) as session:
        service = Quotes()
        with pytest.raises(ValidationFailedError) as refused:
            service.create(session, Create(status="cancelled"))
        assert refused.value.details[0].code == "quote.reason"
        row = service._save(
            session, Quote(status="cancelled", reason="withdrawn"), AuditAction.CREATED
        )
        row.reason = None
        with pytest.raises(ValidationFailedError) as refused:
            service._save(session, row, AuditAction.UPDATED)
        assert refused.value.details[0].loc == "reason"
        row.status = "x" * 17
        with pytest.raises(ValidationFailedError) as refused:
            service._save(session, row, AuditAction.UPDATED)
        assert refused.value.details[0].loc == "status"
        # A value the column cannot hold is not the rule's verdict, so it names no rule.
        assert refused.value.details[0].code == ValidationFailedError.code
        assert not any("withdrawn" in d.msg for d in refused.value.details)


def test_inspect_explains_the_condition_and_reproduces_the_published_personal_rule():
    fixtures = json.loads((spec_dir() / "rules-declaration.fixtures.json").read_text())
    (expected,) = [
        r
        for case in fixtures
        if case["valid"]
        for r in case["document"]["rules"]
        if r["id"] == "quote.reason"
    ]
    records = {r["id"]: r for r in declared_rules(Quote)}
    assert records["quote.reason"] == expected
    archive = records["quote.archive"]
    assert archive["reads"] == ["deleted_at", "status"] and archive["writes"] == []
    assert archive["columns"]["deleted_at"] == {
        "type": "datetime",
        "nullable": True,
        "personal": False,
    }
    graph = build_schema_graph([], mappers=[inspect(Quote)], metadata_tables=[])
    rendered = render_schema_graph(graph)
    assert "(deleted_at is null or status == 'draft')" in rendered
    assert "(status != 'cancelled' or not (reason is null))" in rendered
    archive["body"]["condition"] = {"op": "future"}
    graph["tables"][0]["rules"] = [archive]
    assert '{"op": "future"}' in render_schema_graph(graph)


def bind(columns, condition):
    reg = registry()
    table = Table(
        "sample", reg.metadata, Column("id", Integer, primary_key=True), *columns
    )
    model = type(
        "Sample",
        (),
        {"rules": Rules(Invariant("sample.check", condition, "Meets the condition."))},
    )
    reg.map_imperatively(model, table)
    return model


def test_scalar_null_tests_and_combined_decimal_bounds():
    cond = (
        (col("ok").is_null() & col("on_day").is_null())
        | (col("count").is_null() & col("price").is_null())
    ) & (col("amount") >= 0)
    model = bind(
        [
            Column("ok", Boolean),
            Column("on_day", Date),
            Column("count", Integer),
            Column("price", Numeric(4, 2)),
            Column("amount", Numeric(4, 2), nullable=False),
        ],
        cond,
    )
    (record,) = declared_rules(model)
    assert record["columns"]["price"]["nullable"]
    assert set(record["reads"]) == {"ok", "on_day", "count", "price", "amount"}
    from terp.core.rules import validate_row_rules

    with Session() as session:
        row = model(
            ok=None, on_day=None, count=2, price=Decimal("3.01"), amount=Decimal("2")
        )
        validate_row_rules(session, row)
        row.ok, row.on_day = True, date(2026, 1, 1)
        with pytest.raises(ValidationFailedError):
            validate_row_rules(session, row)
        row.price = None
        row.count = None
        validate_row_rules(session, row)


@pytest.mark.parametrize(
    ("column", "condition", "error"),
    [
        (
            Column("status", String, nullable=False),
            col("missing").is_null(),
            "unknown column",
        ),
        (Column("status", String), col("status").equals("draft"), "non-nullable text"),
        (Column("status", Integer), col("status").equals("draft"), "text column"),
        (
            Column("status", String, default="draft"),
            col("status").is_null(),
            "available at save time",
        ),
        (Column("status", LargeBinary), col("status").is_null(), "supported scalar"),
    ],
)
def test_bad_leaf_fails_when_the_table_is_mapped(column, condition, error):
    with pytest.raises(ValueError, match=error):
        bind([column], condition)


@pytest.mark.parametrize("comparison", [col("status").equals, col("status").not_equals])
def test_text_literals_fit_their_column_at_mapping_time(comparison):
    def model(literal):
        return bind([Column("status", String(4), nullable=False)], comparison(literal))

    assert declared_rules(model("sent"))[0]["body"]["condition"]["right"]["value"] == "sent"
    with pytest.raises(ValueError, match="text literal too long for status"):
        model("draft")


def test_python_truth_values_cannot_replace_conditions():
    with pytest.raises(TypeError, match="operands"):
        col("status").is_null() | True
    with pytest.raises(TypeError, match="truth test"):
        col("status").equals("draft") or col("at").is_null()

    null = col("status").is_null()
    with pytest.raises(ValueError, match="Unsupported declared comparison"):
        replace(col("status").equals("draft"), operator="like")
    with pytest.raises(ValueError, match="Unsupported declared connective"):
        replace(null & null, operator="xor")
