"""Calibrate the static criterion against a planted operand omission in Section 4.4."""

from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import Column, Numeric

from terp.cli.rule_formula_examples import distinct_nonzero
from terp.cli.rule_mutation import _grade
from terp.cli.rule_mutation_evidence import result


@pytest.mark.parametrize(
    ("quantity", "expected", "state"), [("1", "3", "survived"), ("2", "6", "detected")]
)
def test_distinct_inputs_versus_dropping_quantity(quantity, expected, state):
    # The versioned runtime grammar ships subtraction and rounding. Multiplication
    # here is the design's synthetic measurement control, with independent outcomes.
    reads = ["quantity", "unit_price"]
    formula = {
        "op": "*",
        "left": {"op": "col", "name": "quantity"},
        "right": {"op": "col", "name": "unit_price"},
    }
    fields = [*reads, "total"]
    rule = {
        "kind": "derived",
        "reads": reads,
        "columns": {
            k: dict(
                type="decimal", precision=4, scale=0, nullable=False, personal=False
            )
            for k in fields
        },
        "body": {"target": "total", "formula": formula},
    }
    row = dict(quantity=Decimal(quantity), unit_price=Decimal(3))
    assert distinct_nonzero(row, reads)
    assert result(rule, rule["body"], row) == Decimal(expected)

    def calculate(values):
        return {**values, "total": result(rule, rule["body"], values)}, None

    plan = SimpleNamespace(inputs=set(reads), calculate=calculate)
    columns = {k: Column(k, Numeric(4, 0), nullable=False) for k in fields}
    example = dict(id="example." + quantity, status="proposed")
    edits = _grade(
        rule, [(example, row, Decimal(expected))], plan, [], columns, set(reads)
    )
    omission = next(edit for edit in edits if edit["edit"] == "formula.drop-left")
    assert omission["state"] == state
    if state == "detected":
        assert omission["proposed"] == [example["id"]]
    else:
        witness = omission["review"]["inputs"]
        assert Decimal(witness["quantity"]) * Decimal(witness["unit_price"]) != Decimal(
            witness["unit_price"]
        )
