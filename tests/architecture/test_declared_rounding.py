"""Declared formulas and custom service rounding agree at column boundaries."""

import json
from decimal import Decimal, Inexact, localcontext
from typing import ClassVar

import pytest
from jsonschema import Draft202012Validator
from sqlalchemy import Numeric, inspect
from sqlalchemy.orm import registry
from sqlmodel import Field, Session, create_engine
from terp_spec import spec_dir

from terp.cli.schema import build_schema_graph, render_schema_graph
from terp.core import (
    AuditAction,
    BaseService,
    BaseTable,
    Derived,
    Rules,
    ValidationFailedError,
    col,
    declared_rules,
    round_to_column,
)

from .test_declared_calculations import _map


class PrivateBase(BaseTable, registry=registry()):
    pass


class Amount(PrivateBase, table=True):
    __tablename__ = "rounded_amount"
    gross: Decimal = Field(max_digits=8, decimal_places=3)
    fee: Decimal = Field(max_digits=8, decimal_places=3)
    payable: Decimal = Field(max_digits=5, decimal_places=2)
    rules: ClassVar[Rules] = Rules(
        Derived(
            "amount.payable",
            "payable",
            (col("gross") - col("fee")).rounded(mode="half_even"),
            says="Round the net amount to cents, ties to even.",
        )
    )


class Amounts(BaseService):
    model = Amount


def test_service_rounds_before_commit_and_rolls_back_on_carry(
    terp_db_url, terp_validate_writes
):
    engine = create_engine(terp_db_url)
    try:
        Amount.__table__.create(engine)
        with Session(engine) as writer, localcontext() as ambient:
            ambient.prec = 2
            ambient.traps[Inexact] = True
            row = Amount(gross=Decimal("1.250"), fee=Decimal(".005"))
            service = Amounts()
            service._save(writer, row, AuditAction.CREATED)
            assert row.payable == Decimal("1.24")
            row.gross = Decimal("-1.250")
            service._save(writer, row, AuditAction.UPDATED)
            assert row.payable == Decimal("-1.26")
            identity, version = row.id, row.version
            row.gross = Decimal("1000.000")
            with pytest.raises(ValidationFailedError) as caught:
                service._save(writer, row, AuditAction.UPDATED)
            assert caught.value.details[0].code == ValidationFailedError.code  # a width, not the rule
            assert caught.value.details[0].loc == "payable"
        with Session(engine) as reader:
            stored = reader.get(Amount, identity)
            assert (stored.gross, stored.payable, stored.version) == (
                Decimal("-1.250"),
                Decimal("-1.26"),
                version,
            )
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("mode", "positive", "negative"),
    [
        ("half_even", "1.24", "-1.24"),
        ("half_up", "1.25", "-1.25"),
        ("half_down", "1.24", "-1.24"),
        ("up", "1.25", "-1.25"),
        ("down", "1.24", "-1.24"),
        ("ceiling", "1.25", "-1.24"),
        ("floor", "1.24", "-1.25"),
    ],
)
def test_custom_rounding_uses_explicit_mode_on_signed_ties(mode, positive, negative):
    with localcontext(prec=1) as ambient:
        ambient.traps[Inexact] = True
        for raw, expected in [("1.245", positive), ("-1.245", negative)]:
            assert round_to_column(Amount.payable, Decimal(raw), mode=mode) == Decimal(
                expected
            )
        assert round_to_column(Amount.payable, 5, mode=mode).as_tuple().exponent == -2


def test_custom_rounding_refuses_invalid_or_unrepresentable_amounts():
    for value in [True, 1.25, Decimal("NaN"), Decimal("Infinity"), Decimal("999.995")]:
        with pytest.raises(ValidationFailedError) as caught:
            round_to_column(Amount.payable, value, mode="half_up")
        assert caught.value.details[0].loc == "payable"
        assert caught.value.details[0].code == caught.value.code == "validation_failed"
    with pytest.raises(TypeError, match="mapped decimal column"):
        round_to_column("payable", 1, mode="down")
    with pytest.raises(ValueError, match="bounded decimal"):
        round_to_column(Amount.id, 1, mode="down")
    with pytest.raises(ValueError, match="rounding mode"):
        col("gross").rounded(mode="auto")


def test_inspect_pins_mode_and_places_and_preserves_intermediate_rounds():
    def model(mode):
        # The left term rounds before subtraction. An unrounded right term still
        # needs explicit rounding if its scale exceeds the destination's.
        formula = col("gross").rounded(mode=mode) - col("fee")
        return _map(
            [Derived("amount.net", "net", formula, "Compute the net amount.")],
            gross=Numeric(10, 3),
            fee=Numeric(6, 2),
            net=Numeric(6, 2),
        )

    graph = build_schema_graph([], mappers=[inspect(Amount)], metadata_tables=[])
    assert (
        "payable = round(gross - fee, places=2, mode=half_even)"
        in render_schema_graph(graph)
    )

    even = model("half_even")
    from terp.core.rules import validate_row_rules

    with Session() as session:
        row = even(gross=Decimal("1.245"), fee=Decimal(".01"))
        validate_row_rules(session, row)
        assert row.net == Decimal("1.23")
    (record,) = declared_rules(even)
    assert record["body"]["formula"]["left"] == {
        "op": "round",
        "arg": {"op": "col", "name": "gross"},
        "places": 2,
        "mode": "half_even",
    }
    assert record["contentHash"] != declared_rules(model("half_up"))[0]["contentHash"]
    schema = json.loads((spec_dir() / "rules-declaration.schema.json").read_text())
    Draft202012Validator(schema).validate({"schemaVersion": 1, "rules": [record]})
    graph = build_schema_graph([], mappers=[inspect(even)], metadata_tables=[])
    assert "net = round(gross, places=2, mode=half_even) - fee" in render_schema_graph(
        graph
    )
    with pytest.raises(ValueError, match="target scale"):
        _map(
            [
                Derived(
                    "amount.net",
                    "net",
                    col("fee").rounded(mode="down") - col("gross"),
                    "Net.",
                )
            ],
            gross=Numeric(10, 3),
            fee=Numeric(6, 2),
            net=Numeric(6, 2),
        )
