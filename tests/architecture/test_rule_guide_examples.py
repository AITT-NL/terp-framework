"""The installed guide's date examples cover the checker and pass through real writes."""

import json
import re
from datetime import date
from typing import ClassVar

import pytest
from sqlalchemy.orm import registry
from sqlmodel import Session, create_engine, select

from terp.cli import guide, guide_topics
from terp.cli.rule_examples import _example_rows, _parse_examples, _table_coverage
from terp.core import (
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    Invariant,
    Rules,
    ValidationFailedError,
    col,
    declared_rules,
)
from terp.core.rules import example_content_hash


class RecipeBase(BaseTable, registry=registry()):
    pass


class Period(RecipeBase, table=True):
    __tablename__ = "guide_period"
    opens_on: date
    closes_on: date | None = None
    rules: ClassVar[Rules] = Rules(
        Invariant(
            "periods.order",
            col("closes_on").is_null() | (col("closes_on") >= col("opens_on")),
            says="A period may stay open; otherwise it closes on or after it opens.",
        )
    )


class Create(BaseSchema):
    opens_on: date
    closes_on: date | None = None


class Patch(BaseUpdateSchema):
    opens_on: date | None = None
    closes_on: date | None = None


class Periods(BaseService[Period, Create, Patch]):
    model = Period


def printed_examples():
    assert "rule-examples" in guide_topics(), "the examples have no topic of their own"
    blocks = re.findall(r"```json\n(.*?)\n```", guide("rule-examples"), re.DOTALL)
    examples = [json.loads(block) for block in blocks]
    matching = [rows for rows in examples if isinstance(rows, list) and rows
                and rows[0].get("ruleId") == "periods.order"]
    assert len(matching) == 1, "the guide must print the nullable date-comparison recipe"
    return matching[0]


def test_the_printed_records_cover_every_null_and_column_criterion():
    examples = printed_examples()
    document = {"schemaVersion": 1, "examples": [
        dict(example, contentHash=example_content_hash(example)) for example in examples
    ]}
    rows = _example_rows(_parse_examples(json.dumps(document)), {"periods.order"}, {})
    assert len(rows) == 5
    assert all(row["status"] == "proposed" for row in rows)
    report = _table_coverage([(Period.__table__, declared_rules(Period))], rows, {})
    assert len(report["column_comparisons"]) == 4
    assert len(report["null_tests"]) == 2
    for criterion in report["column_comparisons"] + report["null_tests"]:
        assert criterion["proposed"], criterion["description"]
        assert criterion["confirmed"] == []
    assert report.get("invariant_disagreements", []) == []


@pytest.mark.parametrize("index", range(5))
def test_the_printed_outcome_matches_the_service_write(index, terp_db_url, terp_validate_writes):
    example = printed_examples()[index]
    engine = create_engine(terp_db_url)
    service = Periods()
    try:
        Period.__table__.create(engine)
        identity = None
        before = None
        if example["operation"] == "update":
            with Session(engine) as session:
                row = service.create(session, Create.model_validate(example["before"]))
                identity, before = row.id, row.model_dump()

        def write(session):
            if identity is None:
                return service.create(session, Create.model_validate(example["changes"]))
            return service.update(session, identity, Patch.model_validate(
                dict(example["changes"], version=before["version"])
            ))

        with Session(engine) as session:
            if example["expected"]["outcome"] == "accepted":
                row = write(session)
                assert row.opens_on == date.fromisoformat(example["changes"]["opens_on"])
                assert row.closes_on == (
                    date.fromisoformat(example["changes"]["closes_on"])
                    if example["changes"]["closes_on"] is not None else None
                )
            else:
                with pytest.raises(ValidationFailedError) as refused:
                    write(session)
                assert refused.value.details[0].code == "periods.order"
        if example["expected"]["outcome"] == "refused":
            with Session(engine) as session:
                if identity is None:
                    assert session.exec(select(Period)).all() == []
                else:
                    assert service.get(session, identity).model_dump() == before
    finally:
        engine.dispose()
