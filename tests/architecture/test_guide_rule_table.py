"""The table `terp guide business-rules` opens with is true, line by line.

An author who has a rule in mind looks here for the form it takes. Each form is read from the
printed text, loaded on one table and held to what its line says, so a form the language refuses,
or one that means something else, fails here.
"""

import json
import re
import runpy
from datetime import date, timedelta
from decimal import Decimal

import pytest
from jsonschema import Draft202012Validator
from sqlmodel import Field, Session, create_engine
from terp_spec import spec_dir

from terp.cli import guide, guide_topics
from terp.core import BaseSchema, BaseService, BaseUpdateSchema, ValidationFailedError, declared_rules

MONDAY = date(2026, 3, 9)
#: The table of an app that follows the first screen, but for its rules.
MODELS = """from datetime import date, timedelta
from decimal import Decimal
from typing import ClassVar

from sqlalchemy.orm import registry
from sqlmodel import Field
from terp.core import EDITOR, BaseTable, Derived, Invariant, Permission, Rules, Transitions, col

APPROVE = Permission("stays.approve", min_role=EDITOR, label="Approve a stay")


class Base(BaseTable, registry=registry()):
    pass


class Stay(Base, table=True):
    __tablename__ = "guide_stay"
    hours: int
    starts_on: date
    ends_on: date
    status: str = Field(default="open", max_length=16)
    paid_on: date | None = None
    price: Decimal = Field(max_digits=12, decimal_places=2)
    discount: Decimal = Field(max_digits=12, decimal_places=2)
    to_pay: Decimal = Field(default=Decimal(0), max_digits=12, decimal_places=2)
    rules: ClassVar[Rules] = Rules(
        {rules}
    )
"""


def opening() -> str:
    """What a reader sees on the first screen: the first 40 lines."""
    return "\n".join(guide("business-rules").splitlines()[:40])


def printed() -> dict[str, str]:
    """Each line of code in the table, by the rule it is an answer to."""
    return dict(re.findall(r"^(\S.*)\n    ((?:Invariant|Transitions|Derived)\(.*\))$", opening(), re.MULTILINE))


def stay(folder, *kinds: str):
    """The table with the printed rules of these kinds, loaded from a models.py that holds them."""
    chosen = [code for code in printed().values() if code.startswith(kinds)]
    assert chosen, "the first screen prints no rule"
    (folder / "models.py").write_text(MODELS.format(rules=",\n        ".join(chosen)), encoding="utf-8")
    return runpy.run_path(str(folder / "models.py"))["Stay"]


def test_the_first_screen_has_a_line_of_code_for_each_kind_of_rule():
    assert list(printed()) == [
        "A number within limits",
        "Two dates in order, or days apart",
        "A field that is needed in some states",
        "Which status may follow which, and who may do it",
        "A calculated column",
    ]


def test_the_first_screen_says_where_the_rest_belongs():
    text = opening()
    elsewhere = dict(re.findall(r"^(\S.*)\n    ((?!Invariant|Transitions|Derived).*(?:\n    .*)*)$", text, re.MULTILINE))
    for rule, named, topic in (
        ("Fields nobody changes any more after approval", ("terp guide field-locks",), "field-locks"),
        ("Who may do it, or whose row it is", ("Policy", "Permission", "row_access", "terp guide access"), "access"),
        ("Other rows, other tables, today's date, a file",
         ("the service", "terp guide service", "Custom", "Decisions", "terp inspect decisions"), "service"),
    ):
        assert rule in elsewhere, f"the table has no line for: {rule}"
        assert all(name in elsewhere[rule] for name in named), elsewhere[rule]
        assert topic in guide_topics()


def test_the_printed_rules_load_on_one_table_and_their_record_is_valid(tmp_path):
    records = declared_rules(stay(tmp_path, "Invariant", "Transitions", "Derived"))
    assert len(records) == len(printed())
    schema = json.loads((spec_dir() / "rules-declaration.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate({"schemaVersion": 1, "rules": records})
    (flow,) = [record for record in records if record["kind"] == "transitions"]
    assert {(move["from"], move["to"]): move.get("permission") for move in flow["body"]["moves"]} == {
        ("open", "approved"): "stays.approve",
        ("approved", "paid"): None,
    }


@pytest.mark.parametrize(("values", "refused"), [
    ({"hours": 1}, None),
    ({"hours": 12}, None),
    ({"hours": 0}, "stays.hours"),
    ({"hours": 13}, "stays.hours"),
    ({"ends_on": MONDAY + timedelta(days=2)}, None),
    ({"ends_on": MONDAY + timedelta(days=1)}, "stays.length"),
    ({"status": "paid", "paid_on": MONDAY}, None),
    ({"status": "open", "paid_on": None}, None),
    ({"status": "paid", "paid_on": None}, "stays.paid-on"),
], ids=str)
def test_each_condition_means_what_its_line_says(tmp_path, values, refused):
    table = stay(tmp_path, "Invariant", "Derived")

    class Create(BaseSchema):
        hours: int = 8
        starts_on: date = MONDAY
        ends_on: date = MONDAY + timedelta(days=7)
        status: str = Field(default="open", max_length=16)
        paid_on: date | None = None
        price: Decimal = Decimal("80.50")
        discount: Decimal = Decimal("5.25")

    class Stays(BaseService[table, Create, BaseUpdateSchema]):
        model = table

    engine = create_engine("sqlite://")
    Stays.model.__table__.create(engine)
    with Session(engine) as session:
        if refused is None:
            assert Stays().create(session, Create(**values)).to_pay == Decimal("75.25")
        else:
            with pytest.raises(ValidationFailedError) as answer:
                Stays().create(session, Create(**values))
            assert [detail.code for detail in answer.value.details] == [refused]
    engine.dispose()


def test_the_examples_are_a_topic_of_their_own_that_both_guides_point_to():
    assert "rule-examples" in guide_topics()
    rules, examples = guide("business-rules"), guide("rule-examples")
    assert "terp guide rule-examples" in rules.strip().splitlines()[-1]
    assert "terp guide business-rules" in examples
    for heading in ("Verify a decision made in code", "Exercise the decision", "Measure the examples for a changed rule"):
        assert heading not in rules.splitlines()
        assert heading in examples.splitlines()
    # A step that sends its reader further down has to have something down there.
    for title in re.findall(r"\((\w[\w ]+), below\)", rules):
        assert title in rules.splitlines(), title

