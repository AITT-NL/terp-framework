"""One declaration drives service refusals and the schema an application author reads."""

import json
from decimal import Decimal
from typing import ClassVar
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from sqlalchemy import Column, Integer, Numeric, Table, inspect
from sqlalchemy.orm import registry
from sqlmodel import Session, create_engine, select
from terp_spec import spec_dir

from terp.cli import inspect_schema
from terp.core import (
    AuditAction,
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    Derived,
    Invariant,
    OwnedMixin,
    PermissionDeniedError,
    Personal,
    Rules,
    ValidationFailedError,
    bind_audit_actor,
    build_crud_router,
    col,
    declared_rules,
    get_session,
    round_to_column,
)
from terp.core.app import register_error_handlers
from terp.core._commit_validation import commit_validation
from terp.core._internal.session_guard import enter_write_unit


from .quote_rules.quote_app.modules.quotes.models import CEILING, SENTENCE, RuleQuote, ceiling


class Offer(OwnedMixin, BaseTable, table=True):
    __tablename__ = "test_invariant_offer"
    rebate: Decimal = Personal(max_digits=4, decimal_places=1)
    rules: ClassVar[Rules] = Rules(
        Invariant(
            "offer.ceiling",
            ceiling(col("rebate"), 8),
            says="At most eight.",
            source="Terms §2",
        ),
    )


class Terms(BaseSchema):
    discount_pct: Decimal
    note: str = ""


class Patch(BaseUpdateSchema):
    discount_pct: Decimal | None = None
    note: str | None = None


class Read(Terms):
    id: UUID
    version: int


class Quotes(BaseService[RuleQuote, Terms, Patch]):
    model = RuleQuote

    def change_discount(self, session, row, value):
        row.discount_pct = value
        return self._save(session, row, AuditAction.UPDATED)


@pytest.fixture
def engine(terp_db_url, terp_validate_writes):
    db = create_engine(terp_db_url)
    try:
        RuleQuote.__table__.create(db)
        yield db
    finally:
        db.dispose()


def test_api_accepts_boundary_refuses_next_cent_and_preserves_row(engine):
    service = Quotes()
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(
        build_crud_router(
            service, read_schema=Read, create_schema=Terms, update_schema=Patch
        )
    )

    def sessions():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = sessions
    with TestClient(app) as client:
        created = client.post("/", json={"discount_pct": "25.00"})
        assert created.status_code == 201, created.text
        before = created.json()
        refused = client.patch(
            "/" + before["id"],
            json={"discount_pct": "25.01", "version": before["version"]},
        )
        assert refused.status_code == 400, refused.text
        assert refused.json()["code"] == "validation_failed"
        assert refused.json()["details"] == [
            {"code": CEILING, "loc": "discount_pct", "msg": SENTENCE}
        ]
        stale = client.patch(
            "/" + before["id"],
            json={"discount_pct": "29", "version": before["version"] + 1},
        )
        assert stale.status_code == 409 and CEILING not in stale.text
        assert client.get("/" + before["id"]).json() == before
        assert (
            client.post("/", json={"discount_pct": "-0.01"}).json()["details"][0][
                "code"
            ]
            == "quote.floor"
        )
        assert client.post("/", json={"discount_pct": "24.999"}).status_code == 400
    with Session(engine) as session:
        assert session.exec(select(RuleQuote)).one().version == before["version"]


def test_historical_row_only_checks_a_changed_input_even_across_flush_and_expiry(
    engine,
):
    service = Quotes()
    with engine.begin() as connection:
        connection.execute(
            RuleQuote.__table__.insert().values(discount_pct=30, note="historical")
        )
    with Session(engine) as session:
        row = session.exec(select(RuleQuote)).one()
        row = service.update(session, row.id, Patch(version=row.version, note="edited"))
        assert row.discount_pct == 30
        session.expire(row, ["discount_pct"])
        service.change_discount(session, row, Decimal("30.00"))
        version = row.version
        row.discount_pct = Decimal("29")
        session.flush()
        session.expire(row)
        with pytest.raises(ValidationFailedError) as caught:
            service._save(session, row, AuditAction.UPDATED)
        assert caught.value.details[0].code == CEILING
    with Session(engine) as session:
        row = session.exec(select(RuleQuote)).one()
        assert (row.discount_pct, row.note, row.version) == (30, "edited", version)
        row.discount_pct = Decimal("30.000")
        service._save(session, row, AuditAction.UPDATED)
        assert (
            service.change_discount(session, row, Decimal("25.000")).discount_pct == 25
        )


def test_custom_write_checks_precision_before_driver_rounding(engine):
    service = Quotes()
    with Session(engine) as session:
        row = service.create(session, Terms(discount_pct=20))
        for value in (
            Decimal("20.001"),
            Decimal("1e3"),
            Decimal("NaN"),
            Decimal("sNaN"),
            True,
            20.0,
        ):
            with pytest.raises(ValidationFailedError, match="invalid") as caught:
                service.change_discount(session, row, value)
            assert "precision 5 and scale 2" in caught.value.details[0].msg
            assert caught.value.details[0].code == ValidationFailedError.code
        row.discount_pct = Decimal("20.001")
        session.flush()
        session.expire(row)
        with pytest.raises(ValidationFailedError) as caught:
            service._save(session, row, AuditAction.UPDATED)
        message = caught.value.details[0].msg
        assert "discount_pct" in message and "scale 2" in message
        assert "Received scale 3" in message and "round_to_column" in message
        assert "20.001" not in message
    with Session(engine) as session:
        row = session.exec(select(RuleQuote)).one()
        assert (row.discount_pct, row.version) == (20, 1)
        corrected = round_to_column(RuleQuote.discount_pct, Decimal("20.015"), mode="half_even")
        service.change_discount(session, row, corrected)
    with Session(engine) as reader:
        row = reader.exec(select(RuleQuote)).one()
        assert (row.discount_pct, row.version) == (Decimal("20.02"), 2)


def test_nested_save_uses_last_accepted_value_and_rolled_back_savepoints_disappear(
    engine,
):
    service = Quotes()
    with Session(engine) as session:
        row = service.create(session, Terms(discount_pct=12))
        with enter_write_unit():
            service.change_discount(session, row, 20)
            service.create(session, Terms(discount_pct=24))
            point = session.begin_nested()
            row.discount_pct = 27
            session.flush()
            with pytest.raises(ValidationFailedError):
                service._save(session, row, AuditAction.UPDATED)
            point.rollback()
            assert row.discount_pct == 20
            service._save(session, row, AuditAction.UPDATED)
        session.commit()
    with Session(engine) as session:
        rates = session.exec(
            select(RuleQuote.discount_pct).order_by(RuleQuote.discount_pct)
        ).all()
        assert rates == [20, 24]


def test_object_permission_precedes_personal_rule_details(engine):
    class Offers(BaseService):
        model = Offer

    Offer.__table__.create(engine)
    owner = uuid4()
    with Session(engine) as session:
        with bind_audit_actor(owner):
            offer = Offers()._save(
                session, Offer(rebate=Decimal(6)), AuditAction.CREATED
            )
            identity = offer.id
        with bind_audit_actor(uuid4()), pytest.raises(PermissionDeniedError) as denied:
            offer.rebate = Decimal(9)
            Offers()._save(session, offer, AuditAction.UPDATED)
        assert not denied.value.details
    with Session(engine) as reader:
        assert reader.get(Offer, identity).rebate == 6


def test_schema_inspection_is_bound_and_reproduces_contract_revision(tmp_path):
    tables = json.loads(inspect_schema(app_root=str(tmp_path), fmt="json"))["tables"]
    by_table = {table["name"]: table for table in tables}
    quote_rules = {rule["id"]: rule for rule in by_table["quote"]["rules"]}
    cap, floor = quote_rules[CEILING], quote_rules["quote.floor"]
    assert (cap["id"], floor["id"]) == (CEILING, "quote.floor")
    contracts = spec_dir()
    fixtures = json.loads(
        (contracts / "rules-declaration.fixtures.json").read_text(encoding="utf-8")
    )
    (quote_case,) = (
        case for case in fixtures if case["name"] == "three bound quote rules"
    )
    (expected,) = (
        rule for rule in quote_case["document"]["rules"] if rule["id"] == CEILING
    )
    assert cap == expected
    assert f"{CEILING} [discount_pct]  {SENTENCE}" in inspect_schema(
        app_root=str(tmp_path)
    )
    (offer,) = by_table["test_invariant_offer"]["rules"]
    assert (offer["reads"], offer["source"], offer["columns"]["rebate"]["scale"]) == (
        ["rebate"],
        "Terms §2",
        1,
    )
    assert offer["columns"]["rebate"]["personal"] is True
    schema = json.loads(
        (contracts / "rules-declaration.schema.json").read_text(encoding="utf-8")
    )
    Draft202012Validator(schema).validate(
        {"schemaVersion": 1, "rules": [offer, cap, floor]}
    )
    assert offer["contentHash"] != cap["contentHash"]
    assert declared_rules(RuleQuote)[0] == cap


def test_bad_declarations_fail_on_definition():
    condition = col("amount") <= 25
    with pytest.raises(TypeError, match="truth test"):
        bool(condition)
    with pytest.raises(TypeError, match="truth test"):
        bool(col("amount"))
    with pytest.raises(ValueError, match="ID"):
        Invariant("bad ID", condition, "Bound.")
    with pytest.raises(ValueError, match="owner sentence"):
        Invariant("cap", condition, " ")
    for source in ("\ufeff", "\x00", "\udfff"):
        with pytest.raises(ValueError, match="source"):
            Invariant("cap", condition, "Bound.", source=source)
    with pytest.raises(TypeError, match="column comparison"):
        Invariant("cap", True, "Bound.")
    invariant = Invariant("cap", condition, "Bound.")
    with pytest.raises(ValueError, match="Duplicate"):
        Rules(invariant, invariant)
    with pytest.raises(TypeError, match="expects Invariant"):
        Rules(condition)



@pytest.mark.parametrize(
    ("declare", "written"),
    [
        (lambda: col("status") >= "draft", "col('status') >= 'draft'"),
        (lambda: "draft" < col("status"), "col('status') > 'draft'"),
        (lambda: col("amount") <= True, "col('amount') <= True"),
        (lambda: col("amount") > None, "col('amount') > None"),
    ],
)
def test_a_form_the_rule_language_lacks_is_refused_with_its_vocabulary(declare, written):
    # A cheap model writes the comparison it would write in Python. Ordering text, a bool
    # and None are no constant a column is ordered against: the refusal quotes that line
    # and names both what a condition can say and where the rest goes (ADR 0241).
    with pytest.raises(TypeError) as refused:
        declare()
    message = str(refused.value)
    assert message.startswith(f"{written} is not a declared condition.")
    assert 'col("status").equals("draft")' in message
    assert "checked in the service" in message


def test_python_equality_on_a_column_names_equals_instead():
    for declare in (
        lambda: Invariant("cap", col("status") == "draft", "Bound."),
        lambda: (col("amount") <= 25) & (col("status") != "void"),
    ):
        with pytest.raises(TypeError, match="Python equality.*equals"):
            declare()
    with pytest.raises(TypeError, match="got int"):
        Invariant("cap", 25, "Bound.")


def test_a_calculation_on_an_integer_column_says_where_it_goes():
    # An integer bound is declarable (ADR 0241); arithmetic stays on decimal columns.
    reg = registry()
    table = Table(
        "integer_calculation",
        reg.metadata,
        Column("id", Integer, primary_key=True),
        Column("amount", Integer, nullable=False),
        Column("total", Numeric(5, 2), nullable=False),
    )
    model = type("integer_calculation", (), {"rules": Rules(Derived("total", "total", col("amount"), "Sum."))})
    with pytest.raises(ValueError, match="is typed Integer.*checked in the service"):
        reg.map_imperatively(model, table)

def _mapped(reg, name, amount, rule):
    table = Table(name, reg.metadata, Column("id", Integer, primary_key=True), amount)
    model = type(name, (), {"rules": Rules(rule)})
    reg.map_imperatively(model, table)
    return model


@pytest.mark.parametrize(
    ("field", "numeric", "nullable", "limit", "error"),
    [
        ("typo", Numeric(5, 2), False, 10, "unknown column"),
        ("amount", Numeric(), False, 10, "bounded decimal"),
        ("amount", Numeric(16, 2), False, 10, "bounded decimal"),
        ("amount", Numeric(5, 2), True, 10, "nullable column amount. Say what an empty amount means"),
        ("amount", Numeric(5, 2), False, 2.5, "exact decimal limit"),
    ],
)
def test_bad_binding_fails_as_soon_as_the_model_is_mapped(
    field, numeric, nullable, limit, error
):
    reg = registry()
    with pytest.raises(ValueError, match=error):
        _mapped(
            reg,
            "bad_binding",
            Column("amount", numeric, nullable=nullable),
            Invariant("cap", col(field) <= limit, "Bound."),
        )


def test_ids_are_unique_across_tables_and_inline_matches_helper():
    def model(reg, name, condition):
        return _mapped(
            reg,
            name,
            Column("amount", Numeric(5, 2), nullable=False),
            Invariant("cap", condition, "Bound."),
        )

    reg = registry()
    inline = model(reg, "terms", col("amount") <= 1)
    assert inspect(inline).local_table.name == "terms"
    with pytest.raises(ValueError, match="unique across tables"):
        model(reg, "other_terms", col("amount") >= 0)
    helper = model(registry(), "terms", ceiling(col("amount"), Decimal("1.000")))
    assert declared_rules(inline) == declared_rules(helper)


@pytest.mark.parametrize("ruled", [("First",), ("Second",), ("First", "Second")], ids="-".join)
def test_a_table_with_rules_is_mapped_by_one_class(ruled):
    """A save is held to the rules of the class it saves, so a second class would skip them."""
    reg = registry()
    table = Table(
        "terms",
        reg.metadata,
        Column("id", Integer, primary_key=True),
        Column("amount", Numeric(5, 2), nullable=False),
    )

    def model(name):
        rules = Rules(Invariant(f"{name.lower()}.cap", col("amount") <= 1, "Bound."))
        return type(name, (), {"rules": rules} if name in ruled else {})

    # Held here: a registry does not keep a class that nothing else holds.
    first = model("First")
    reg.map_imperatively(first, table)
    with pytest.raises(ValueError, match="Second and First both map the table terms.*Map the table once"):
        reg.map_imperatively(model("Second"), table)


def test_a_table_without_rules_can_have_two_classes():
    reg = registry()
    table = Table("notes", reg.metadata, Column("id", Integer, primary_key=True))
    # Held here: a registry does not keep a class that nothing else holds.
    classes = {type(name, (), {}) for name in ("First", "Second")}
    for class_ in classes:
        reg.map_imperatively(class_, table)
    assert {mapper.class_ for mapper in reg.mappers} == classes


class _QuotesWithSibling(Quotes):
    """Its create hook writes a sibling quote the ceiling refuses, and carries on."""

    def _after_write(self, session, entity, action):
        if action is AuditAction.CREATED and entity.note == "first":
            try:
                self.create(session, Terms(discount_pct=Decimal("99"), note="sibling"))
            except ValidationFailedError:
                pass


@pytest.mark.parametrize("mode", ["report", "refuse"])
def test_a_rule_refusal_a_hook_catches_commits_nothing(engine, mode):
    """``report`` commits as staging and production do: the commit check only logs."""
    with commit_validation.pytest_mode(mode), Session(engine) as session:
        with pytest.raises(ValidationFailedError) as refused:
            _QuotesWithSibling().create(session, Terms(discount_pct=Decimal("5"), note="first"))
        assert [detail.code for detail in refused.value.details] == [CEILING]
    with Session(engine) as session:
        assert session.exec(select(RuleQuote)).all() == []
