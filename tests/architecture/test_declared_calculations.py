"""A declared quote margin agrees with the published record and the committed row."""

import json
from decimal import Decimal, Inexact, localcontext
from pathlib import Path
from typing import ClassVar, Generic, TypeVar
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from pydantic import Field as SchemaField
from sqlalchemy import Column, Integer, Numeric, Table, inspect
from sqlalchemy.orm import registry
from sqlmodel import Field, Session, create_engine, select
from terp_spec import spec_dir

from terp.cli import inspect_schema
from terp.cli.schema import build_schema_graph, render_schema_graph
from terp.core import (
    AuditAction,
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    Derived,
    Invariant,
    Personal,
    Rules,
    ValidationFailedError,
    build_crud_router,
    col,
    declared_rules,
    get_session,
)
from terp.core.app import register_error_handlers

from .quote_rules.quote_app.modules.quotes.models import RuleQuote, net_margin


class Terms(BaseSchema):
    revenue: Decimal
    material_cost: Decimal
    labour_cost: Decimal
    discount_pct: Decimal = Decimal(0)


class Change(BaseUpdateSchema):
    labour_cost: Decimal | None = None


class QuoteRead(Terms):
    id: UUID
    version: int
    margin: Decimal


class Service(BaseService[RuleQuote, Terms, Change]):
    model = RuleQuote


class Balance(BaseTable, table=True):
    __tablename__ = "test_calculated_balance"
    gross: Decimal = Personal(max_digits=15, decimal_places=0)
    fee: Decimal = Field(max_digits=15, decimal_places=15)
    credit: Decimal = Field(max_digits=15, decimal_places=0)
    remaining: Decimal = Personal(max_digits=15, decimal_places=15)
    copied: Decimal = Personal(max_digits=15, decimal_places=15)
    rules: ClassVar[Rules] = Rules(
        Derived(
            "balance.copy",
            "copied",
            col("remaining"),
            says="The copy carries the balance.",
        ),
        Derived(
            "balance.net",
            "remaining",
            net_margin(col("gross"), col("fee"), col("credit")),
            says="The remaining balance is gross less the fee and credit.",
        ),
    )


@pytest.fixture
def engine(terp_db_url, terp_validate_writes):
    db = create_engine(terp_db_url)
    try:
        for model in (RuleQuote, Balance):
            model.__table__.create(db)
        yield db
    finally:
        db.dispose()


def terms():
    return Terms(
        revenue=Decimal("100.00"),
        material_cost=Decimal("37.40"),
        labour_cost=Decimal("22.50"),
    )


def quote_client(engine, service):
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(
        build_crud_router(
            service, read_schema=QuoteRead, create_schema=Terms, update_schema=Change
        )
    )

    def sessions():
        with Session(engine) as writer:
            yield writer

    app.dependency_overrides[get_session] = sessions
    return TestClient(app)


def test_create_and_partial_http_update_recompute_margin_before_hooks_and_commit(
    engine,
):
    observed = []

    class Observed(Service):
        def _after_write(self, session, entity, action):
            observed.append(entity.margin)

    with quote_client(engine, Observed()) as client:
        created = client.post("/", json=terms().model_dump(mode="json"))
        assert created.status_code == 201, created.text
        row = created.json()
        assert Decimal(row["margin"]) == Decimal("40.10")
        url = "/" + row["id"]
        edited = client.patch(
            url, json={"version": row["version"], "labour_cost": "23.50"}
        )
        assert edited.status_code == 200, edited.text
        assert Decimal(edited.json()["margin"]) == Decimal("39.10")
        version = edited.json()["version"]
        refused = client.patch(url, json={"version": version, "labour_cost": "101.00"})
        assert refused.status_code == 400
        assert refused.json()["details"] == [
            {
                "code": "quote.nonnegative-margin",
                "loc": "margin",
                "msg": "The margin covers the costs.",
            }
        ]
        assert observed == [Decimal("40.10"), Decimal("39.10")]
    with Session(engine) as reader:
        stored = reader.get(RuleQuote, UUID(row["id"]))
        assert (
            stored.revenue,
            stored.material_cost,
            stored.labour_cost,
            stored.margin,
            stored.version,
        ) == (100, Decimal("37.40"), Decimal("23.50"), Decimal("39.10"), version)


def test_calculated_margin_boundary_examples_through_http(engine):
    source = Path(__file__).parent / "quote_rules/rules-examples.json"
    cases = {e["id"]: e for e in json.loads(source.read_text())["examples"]}
    create, edit = cases["quote.break-even"], cases["quote.one-cent-loss"]
    with quote_client(engine, Service()) as client:
        response = client.post("/", json=create["changes"])
        assert (
            create["expected"]["outcome"] == "accepted" and response.status_code == 201
        )
        created = response.json()
        assert Decimal(created["margin"]) == Decimal(
            create["expected"]["values"]["margin"]
        )
        assert {k: Decimal(created[k]) for k in edit["before"]} == {
            k: Decimal(v) for k, v in edit["before"].items()
        }
        version, key = created["version"], UUID(created["id"])
        response = client.patch(f"/{key}", json={**edit["changes"], "version": version})
        assert edit["expected"]["outcome"] == "refused" and response.status_code == 400
        assert response.json()["code"] == edit["expected"]["reason"]
        assert [d["code"] for d in response.json()["details"]] == [edit["ruleId"]]
    with Session(engine) as reader:
        saved = reader.get(RuleQuote, key)
        assert saved.version == version
        assert all(getattr(saved, k) == Decimal(v) for k, v in edit["before"].items())


def test_custom_writes_recompute_spoofed_output_and_refuse_rounded_inputs_or_overflow(
    engine,
):
    service = Service()
    with Session(engine) as writer:
        row = RuleQuote(**terms().model_dump(), margin=Decimal("999"))
        service._save(writer, row, AuditAction.CREATED)
        assert row.margin == Decimal("40.10")
        row.margin = Decimal("888")
        row.labour_cost = Decimal("23.50")
        service._save(writer, row, AuditAction.UPDATED)
        assert row.margin == Decimal("39.10")
        # Reading the target after a flush can hide an extra fractional place.
        row.margin = Decimal("39.101")
        writer.flush()
        writer.expire(row, ["margin"])
        service._save(writer, row, AuditAction.UPDATED)
        assert row.margin == Decimal("39.10")
        identity, version = row.id, row.version
        row.labour_cost = Decimal("23.501")
        writer.flush()
        writer.expire(row)
        with pytest.raises(ValidationFailedError) as invalid:
            service._save(writer, row, AuditAction.UPDATED)
        assert invalid.value.details[0].loc == "labour_cost"
        assert invalid.value.details[0].code == ValidationFailedError.code
        row.revenue = Decimal("9999999999.99")
        row.material_cost = Decimal("-100.00")
        with pytest.raises(ValidationFailedError) as invalid:
            service._save(writer, row, AuditAction.UPDATED)
        assert invalid.value.details[0].loc == "margin"
    with Session(engine) as reader:
        stored = reader.get(RuleQuote, identity)
        assert (stored.labour_cost, stored.margin, stored.version) == (
            Decimal("23.50"),
            Decimal("39.10"),
            version,
        )


def test_an_edit_that_leaves_every_input_alone_keeps_a_historical_output(engine):
    """A margin an earlier formula stored is neither recomputed nor judged by an unrelated
    edit: today's formula gives -10.00, which the nonnegative-margin rule would refuse."""
    with engine.begin() as connection:
        connection.execute(
            RuleQuote.__table__.insert().values(
                discount_pct=0, revenue=100, material_cost=60, labour_cost=50, margin=5
            )
        )
    service = Service()
    with Session(engine) as writer:
        row = writer.exec(select(RuleQuote)).one()
        row.note = "renamed"
        service._save(writer, row, AuditAction.UPDATED)
        assert row.margin == 5
        row.margin = Decimal("777")
        service._save(writer, row, AuditAction.UPDATED)
        assert row.margin == 5
        version = row.version
        row.labour_cost = Decimal("41.00")  # an input moved: -1.00 is computed and judged
        with pytest.raises(ValidationFailedError) as refused:
            service._save(writer, row, AuditAction.UPDATED)
        assert [detail.code for detail in refused.value.details] == ["quote.nonnegative-margin"]
    with Session(engine) as reader:
        stored = reader.exec(select(RuleQuote)).one()
        assert (stored.note, stored.margin, stored.labour_cost, stored.version) == (
            "renamed", 5, 50, version
        )


def test_nested_refusal_rolls_back_both_rows_and_versions(engine):
    service = Service()
    with Session(engine) as session:
        first_id = service.create(session, terms()).id
        second_id = service.create(session, terms()).id

    class RepriceBoth(Service):
        def _after_write(self, session, entity, action):
            second = session.get(RuleQuote, second_id)
            service.update(
                session,
                second_id,
                Change(version=second.version, labour_cost=Decimal("101")),
            )

    with Session(engine) as session, pytest.raises(ValidationFailedError) as caught:
        RepriceBoth().update(
            session, first_id, Change(version=1, labour_cost=Decimal("23.50"))
        )
    assert caught.value.details[0].code == "quote.nonnegative-margin"
    with Session(engine) as reader:
        rows = reader.exec(select(RuleQuote)).all()
        assert {row.id for row in rows} == {first_id, second_id}
        assert all(
            (row.margin, row.labour_cost, row.version)
            == (Decimal("40.10"), Decimal("22.50"), 1)
            for row in rows
        )


def test_chained_subtraction_preserves_lowest_place_under_small_ambient_context(engine):
    class Balances(BaseService):
        model = Balance

    with Session(engine) as writer, localcontext() as ambient:
        ambient.prec = 2
        ambient.traps[Inexact] = True
        row = Balance(
            gross=999999999999999, fee=Decimal("1e-15"), credit=999999999999999
        )
        Balances()._save(writer, row, AuditAction.CREATED)
        assert row.remaining == row.copied == Decimal("-1e-15")
    with Session(engine) as reader:
        stored = reader.exec(select(Balance)).one()
        assert stored.remaining == stored.copied == Decimal("-1e-15")
    copy, net = declared_rules(Balance)
    assert copy["dependencies"] == {"balance.net": net["contentHash"]}
    assert copy["columns"]["copied"]["personal"]


def test_inspected_formula_and_dependent_invariant_match_the_published_quote_revisions(
    tmp_path,
):
    graph = json.loads(inspect_schema(app_root=str(tmp_path), fmt="json"))
    (quote,) = (table for table in graph["tables"] if table["name"] == "quote")
    fixtures = json.loads((spec_dir() / "rules-declaration.fixtures.json").read_text())
    (case,) = (
        case
        for case in fixtures
        if case["name"] == "invariant depends on the bound margin revision"
    )
    actual = [
        r
        for r in quote["rules"]
        if r["id"] in {"quote.margin", "quote.nonnegative-margin"}
    ]
    assert actual == case["document"]["rules"]
    assert "margin = revenue - material_cost - labour_cost" in inspect_schema(
        app_root=str(tmp_path)
    )
    schema = json.loads((spec_dir() / "rules-declaration.schema.json").read_text())
    Draft202012Validator(schema).validate({"schemaVersion": 1, "rules": quote["rules"]})
    assert not Rules(Derived("copy", "out", col("a"), "Copy.")).invariants


def test_inputs_are_refused_at_service_definition_router_binding_and_generic_write(
    engine,
):
    class BadCreate(Terms):
        margin: Decimal

    class BadPatch(Change):
        field: Decimal = SchemaField(validation_alias="margin")

    with pytest.raises(TypeError, match="BadCreate exposes margin"):

        class BadService(BaseService[RuleQuote, BadCreate, Change]):
            model = RuleQuote

    create_type = TypeVar("create_type")

    class GenericQuotes(
        BaseService[RuleQuote, create_type, Change], Generic[create_type]
    ):
        model = RuleQuote

    with pytest.raises(TypeError, match="BadCreate exposes margin"):

        class Concrete(GenericQuotes[BadCreate]):
            pass

    with pytest.raises(TypeError, match="BadCreate exposes margin"):
        build_crud_router(
            Service(),
            read_schema=QuoteRead,
            create_schema=BadCreate,
            update_schema=Change,
        )

    with pytest.raises(TypeError, match="BadPatch exposes margin"):
        build_crud_router(
            Service(),
            read_schema=QuoteRead,
            create_schema=Terms,
            update_schema=BadPatch,
        )
    with (
        Session(engine) as writer,
        pytest.raises(TypeError, match="BadCreate exposes margin"),
    ):
        Service().create(writer, BadCreate(**terms().model_dump(), margin=22))


def _map(rules, **column_types):
    reg = registry()
    columns = [
        Column(name, numeric, nullable=False) for name, numeric in column_types.items()
    ]
    table = Table(
        "rule_binding", reg.metadata, Column("id", Integer, primary_key=True), *columns
    )
    model = type("BoundModel", (), {"rules": Rules(*rules)})
    reg.map_imperatively(model, table)
    return model


def test_binding_refuses_ambiguous_writes_cycles_managed_fields_and_loss_of_scale():
    def derived(rule_id, target, field):
        return Derived(rule_id, target, col(field), says="Compute it.")

    with pytest.raises(ValueError, match="both write"):
        _map([derived("one", "a", "b"), derived("two", "a", "b")])
    with pytest.raises(ValueError, match="Cycle"):
        _map([derived("one", "a", "b"), derived("two", "b", "a")])
    with pytest.raises(ValueError, match="framework-managed"):
        _map([derived("one", "version", "a")], a=Numeric(5, 2), version=Numeric(5, 2))
    with pytest.raises(ValueError, match="unknown column 'renamed'"):
        _map([derived("one", "output", "renamed")], output=Numeric(5, 2))
    with pytest.raises(ValueError, match="target scale"):
        _map([derived("one", "b", "a")], a=Numeric(5, 3), b=Numeric(5, 2))
    with pytest.raises(TypeError, match="column or subtraction"):
        Derived("one", "a", lambda: 5, "Compute it.")
    with pytest.raises(TypeError, match="two column expressions"):
        col("a") - object()
    with pytest.raises(ValueError, match="Personal target"):

        class PrivateBase(BaseTable, registry=registry()):
            pass

        class Private(PrivateBase, table=True):
            __tablename__ = "test_bad_personal_calculation"
            original: Decimal = Personal(max_digits=5, decimal_places=2)
            result: Decimal = Field(max_digits=5, decimal_places=2)
            rules: ClassVar[Rules] = Rules(
                derived("private.copy", "result", "original")
            )


def test_rules_held_in_any_shape_but_rules_refuse_to_bind_and_a_rules_column_is_the_models():
    floor = Invariant("held.floor", col("amount") >= 0, says="Require a nonnegative amount.")

    def mapped(held, *extra):
        reg = registry()
        columns = [Column(name, Numeric(5, 2)) for name in ("amount", *extra)]
        table = Table("held", reg.metadata, Column("id", Integer, primary_key=True), *columns)
        reg.map_imperatively(type("Held", (), {"rules": held}), table)

    for held in (floor, [floor], (floor,), {floor}, frozenset({floor}), Rules):
        with pytest.raises(TypeError, match=r"Held\.rules .* ClassVar\[Rules\] = Rules"):
            mapped(held)
    mapped(None, "rules")
    mapped(lambda self: [])


def test_a_helper_binds_like_its_inline_formula_and_to_each_table_s_own_columns():
    """A rule record cannot tell a helper from the expression it returns: the reads, the
    dependencies and the hash an owner accepts are the same. Bound to another table, the same
    helper reads that table's own columns, and inspection shows each binding as its own."""

    def mapped(expr):
        return _map(
            [
                Derived("net", "result", expr, "Net."),
                Invariant("covered", col("result") >= 0, "Covers costs."),
            ],
            a=Numeric(8, 2),
            b=Numeric(8, 2),
            c=Numeric(8, 2),
            result=Numeric(8, 2),
        )

    inline = declared_rules(mapped(col("a") - col("b") - col("c")))
    helper = declared_rules(mapped(net_margin(col("a"), col("b"), col("c"))))
    assert inline == helper
    covered, net = helper
    assert covered["dependencies"] == {"net": net["contentHash"]}

    margin = {rule["id"]: rule for rule in declared_rules(RuleQuote)}["quote.margin"]
    remaining = {rule["id"]: rule for rule in declared_rules(Balance)}["balance.net"]
    assert margin["reads"] == ["labour_cost", "material_cost", "revenue"]
    assert remaining["reads"] == ["credit", "fee", "gross"]
    assert margin["contentHash"] != remaining["contentHash"]
    shown = render_schema_graph(
        build_schema_graph(
            [], mappers=[inspect(RuleQuote), inspect(Balance)], metadata_tables=[]
        )
    )
    assert "margin = revenue - material_cost - labour_cost" in shown
    assert "remaining = gross - fee - credit" in shown


def test_one_missing_operand_changes_both_rule_revisions_and_grouping_is_visible():
    def mapped(expr):
        return _map(
            [
                Derived("one", "result", expr, "Net."),
                Invariant("two", col("result") >= 0, "Covers costs."),
            ],
            a=Numeric(8, 2),
            b=Numeric(8, 2),
            c=Numeric(8, 2),
            result=Numeric(8, 2),
        )

    correct, guard = declared_rules(mapped(net_margin(col("a"), col("b"), col("c"))))
    wrong, other_guard = declared_rules(mapped(col("a") - col("b")))
    assert correct["reads"] == ["a", "b", "c"] and wrong["reads"] == ["a", "b"]
    assert correct["contentHash"] != wrong["contentHash"]
    assert (
        guard["body"] == other_guard["body"]
        and guard["contentHash"] != other_guard["contentHash"]
    )

    right_grouped = mapped(col("a") - (col("b") - col("c")))
    graph = build_schema_graph([], mappers=[inspect(right_grouped)], metadata_tables=[])
    assert "result = a - (b - c)" in render_schema_graph(graph)
    formula = {"op": "decimal", "value": "3"}
    graph["tables"][0]["rules"][0]["body"]["formula"] = formula
    assert json.dumps(formula, sort_keys=True) in render_schema_graph(graph)
