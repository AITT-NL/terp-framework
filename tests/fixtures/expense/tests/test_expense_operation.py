"""Exercise each independent expense observation through save and reload."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlmodel import Session, create_engine

from terp.core import BaseSchema, BaseService, BaseUpdateSchema, ValidationFailedError

FIXTURE = Path(__file__).resolve().parents[1]
CASES = json.loads((FIXTURE / "rules-examples.json").read_text(encoding="utf-8"))[
    "examples"
]


@pytest.mark.parametrize("e", CASES, ids=[e["id"] for e in CASES])
def test_expense_examples_through_the_service(
    e, terp_db_url, terp_validate_writes, monkeypatch
):
    monkeypatch.syspath_prepend(str(FIXTURE))
    from expense_app.modules.expenses.models import Expense

    class CreateExpense(BaseSchema):
        amount: Decimal
        receipt_date: date | None

    class ChangeExpense(BaseUpdateSchema):
        amount: Decimal

    class Expenses(BaseService[Expense, CreateExpense, ChangeExpense]):
        model = Expense

    service = Expenses()
    engine = create_engine(terp_db_url)
    try:
        Expense.__table__.create(engine)
        if e["operation"] == "create":
            assert e["expected"]["outcome"] == "accepted"
            expected = CreateExpense(**e["expected"]["values"])
            with Session(engine) as writer:
                key = service.create(writer, CreateExpense(**e["changes"])).id
            with Session(engine) as reader:
                stored = service.get(reader, key)
                assert (stored.amount, stored.receipt_date) == (
                    expected.amount,
                    expected.receipt_date,
                )
        else:
            assert e["operation"] == "update"
            expected = e["expected"]
            assert expected["outcome"] == "refused"
            with Session(engine) as writer:
                prior = service.create(writer, CreateExpense(**e["before"]))
                key, version = prior.id, prior.version
                with pytest.raises(ValidationFailedError) as refused:
                    service.update(
                        writer, key, ChangeExpense(version=version, **e["changes"])
                    )
                assert refused.value.code == expected["reason"]
                assert [d.code for d in refused.value.details] == [e["ruleId"]]
            with Session(engine) as reader:
                stored = service.get(reader, key)
                assert (stored.amount, stored.receipt_date, stored.version) == (
                    Decimal(e["before"]["amount"]),
                    e["before"]["receipt_date"],
                    version,
                )
    finally:
        engine.dispose()
