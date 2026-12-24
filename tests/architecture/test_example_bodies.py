"""Example bodies from an app's API description, the ones ``backend-reads`` saves (ADR 0257)."""

from __future__ import annotations

import datetime
import importlib
import importlib.util
import uuid
from typing import Any

import pytest
import sqlalchemy as sa

ME = str(uuid.UUID(int=7))


def _module() -> Any:
    assert importlib.util.find_spec("terp.cli.example_bodies"), "terp makes no example body for an operation"
    return importlib.import_module("terp.cli.example_bodies")


def _tables() -> dict[str, sa.Table]:
    metadata = sa.MetaData()
    sa.Table("tool", metadata, sa.Column("id", sa.Uuid, primary_key=True))
    sa.Table("crm_customer", metadata, sa.Column("id", sa.Uuid, primary_key=True))
    sa.Table("loan", metadata, sa.Column("tool_id", sa.Uuid, sa.ForeignKey("tool.id")))
    return dict(metadata.tables)


def example(properties: dict[str, Any], number: int = 2, *, required: tuple[str, ...] = (), **options: Any) -> Any:
    """Example *number* of an object with *properties*."""
    module = _module()
    bodies = module.ExampleBodies(
        {"components": {"schemas": options.get("schemas", {})}}, _tables(), options.get("rows", {}), ME
    )
    bodies.settled = options.get("settled", False)
    return bodies.body({"type": "object", "properties": properties, "required": list(required)}, number)


def test_the_first_example_fills_what_is_required_and_the_second_everything():
    properties = {"name": {"type": "string"}, "note": {"anyOf": [{"type": "string"}, {"type": "null"}]}}
    assert example(properties, 1, required=("name",)) == {"name": "Example 1"}
    assert example(properties, 2, required=("name",)) == {"name": "Example 2", "note": "Example 2"}


@pytest.mark.parametrize(("schema", "value"), [
    ({"type": "string", "examples": ["A-1", "A-2"], "default": "B"}, "A-2"),
    ({"anyOf": [{"type": "string"}, {"type": "null"}], "examples": ["A-1"]}, "A-1"),
    ({"const": "fixed"}, "fixed"),
    ({"type": "string", "default": "EUR", "maxLength": 3}, "EUR"),
    ({"type": "string", "enum": ["draft", "sent"]}, "draft"),
    ({"$ref": "#/components/schemas/Status"}, "open"),
    ({"oneOf": [{"$ref": "#/components/schemas/Status"}, {"type": "null"}]}, "open"),
    ({"allOf": [{"$ref": "#/components/schemas/Choice"}], "examples": ["closed"]}, "closed"),
    ({"allOf": [{"$ref": "#/components/schemas/Status"}]}, "open"),
    ({"type": "boolean"}, False),
    ({"type": "object", "additionalProperties": {"type": "integer"}}, {}),
    ({"type": "object", "additionalProperties": True, "examples": [{"colour": "red"}]}, {"colour": "red"}),
    ({"type": "string", "format": "email"}, "example2@example.com"),
    ({"type": "string", "format": "uri"}, "https://example.com/2"),
    ({"type": "string", "format": "duration"}, "PT1H"),
    ({"type": "string", "format": "ipv4"}, "192.0.2.1"),
    ({"type": "string", "format": "ipv6"}, "2001:db8::1"),
    ({"type": "string", "maxLength": 4}, "Exam"),
    ({"type": "string", "minLength": 12}, "Example 2xxx"),
    ({"type": "string", "pattern": r"^\d+\.\d{2}$"}, "2.00"),
    ({"type": "string", "pattern": "^[A-Z]{3}$"}, "EUR"),
    ({"type": "string", "pattern": "^[a-z-]+[0-9]$", "maxLength": 9}, "example-2"),
    ({"type": "string", "pattern": "^only this$"}, "Example 2"),
    ({"type": "string", "pattern": r"\p{L}+"}, "Example 2"),
])
def test_a_value_is_one_the_field_declares(schema, value):
    status = {"type": "string", "enum": ["open", "closed"]}
    schemas = {"Status": status, "Choice": {**status, "examples": ["open"]}}
    assert example({"field": schema}, schemas=schemas) == {"field": value}


@pytest.mark.parametrize(("limits", "value"), [
    ({}, 1),
    ({"minimum": 5}, 5),
    ({"exclusiveMinimum": 0}, 1),
    ({"exclusiveMinimum": 1}, 2),
    ({"maximum": 0}, 0),
    ({"minimum": 0, "exclusiveMaximum": 1}, 0),
    ({"minimum": 1, "multipleOf": 25}, 25),
])
def test_a_whole_number_is_inside_its_limits(limits, value):
    assert example({"field": {"type": "integer", **limits}}) == {"field": value}


@pytest.mark.parametrize(("limits", "value"), [
    ({"exclusiveMinimum": 0, "exclusiveMaximum": 1}, 0.5),
    ({"exclusiveMaximum": 1}, 0),
    ({"maximum": 0.21}, 0.21),
])
def test_a_fraction_is_inside_its_limits(limits, value):
    assert example({"field": {"type": "number", **limits}}) == {"field": value}


def test_each_next_moment_in_a_body_is_later():
    today = datetime.datetime.now(datetime.UTC).date()
    day, moment, hour = ({"type": "string", "format": form} for form in ("date", "date-time", "time"))
    body = example({"starts_on": day, "ends_on": day, "called_at": moment, "opens_at": hour, "closes_at": hour})
    assert body["starts_on"] > str(today) and body["starts_on"] < body["ends_on"] < body["called_at"]
    assert datetime.datetime.fromisoformat(body["called_at"]).utcoffset() == datetime.timedelta(0)
    assert body["opens_at"] < body["closes_at"]


def test_a_list_holds_one_and_a_schema_that_holds_itself_ends():
    node = {"type": "object", "properties": {"children": {"type": "array", "items": {"$ref": "#/components/schemas/Node"}}}}
    line = {"type": "object", "properties": {"count": {"type": "integer"}}, "required": ["count"]}
    lines = {"type": "array", "items": line, "default": []}
    assert example({"lines": lines}) == {"lines": [{"count": 1}]}
    assert example({"lines": {**lines, "minItems": 1}}, 1, required=("lines",)) == {"lines": [{"count": 1}]}
    assert len(example({"lines": {**lines, "minItems": 2}})["lines"]) == 2
    assert example({"lines": {**lines, "maxItems": 0}}) == {"lines": []}
    assert "children" in example({"tree": {"$ref": "#/components/schemas/Node"}}, schemas={"Node": node})["tree"]


PART = {"$ref": "#/components/schemas/Part"}
PART_OR_NOTHING = {"anyOf": [PART, {"type": "null"}]}


def _part(inner: dict[str, Any], *required: str) -> dict[str, Any]:
    """A schema whose field ``inner`` holds the schema itself."""
    return {"Part": {"type": "object", "properties": {"name": {"type": "string"}, "inner": inner}, "required": ["name", *required]}}


def _ending(*args: Any, **options: Any) -> Any:
    """The example, asserted to have an end."""
    try:
        return example(*args, **options)
    except RecursionError:
        raise AssertionError("the example has no end") from None


def test_a_field_that_holds_its_own_schema_ends_where_it_may_be_left_out_or_empty():
    may_be_left_out = [(2, _part(PART)), (2, _part(PART_OR_NOTHING))]
    may_be_empty = [(number, _part(PART_OR_NOTHING, "inner")) for number in (1, 2)]
    for number, schemas in may_be_left_out + may_be_empty:
        body = _ending({"part": PART}, number, required=("part",), schemas=schemas)
        depth, part = 0, body["part"]
        while part.get("inner"):
            depth, part = depth + 1, part["inner"]
        assert part["name"] == f"Example {number}" and depth < 10, body


@pytest.mark.parametrize("inner", [PART, {"type": "array", "items": PART, "minItems": 1}], ids=["one", "a list"])
def test_a_field_that_must_hold_its_own_schema_gets_no_example(inner):
    with pytest.raises(LookupError, match="inner holds itself without an end") as unknown:
        _ending({"part": PART}, required=("part",), schemas=_part(inner, "inner"))
    assert unknown.type is _module().NoExample
    # A field that may be left out is.
    assert example({"part": PART}, schemas=_part(inner, "inner")) == {}


def test_a_schema_that_is_deep_and_ends_is_filled():
    names = [f"Level{number}" for number in range(9)]
    schemas: dict[str, Any] = {"Level9": {"type": "string"}}
    for number, name in enumerate(names):
        inner = {"$ref": f"#/components/schemas/Level{number + 1}"}
        schemas[name] = {"type": "object", "properties": {"inner": inner}, "required": ["inner"]}
    body = example({"top": {"$ref": "#/components/schemas/Level0"}}, required=("top",), schemas=schemas)["top"]
    for _ in names:
        body = body["inner"]
    assert body == "Example 2"


@pytest.mark.parametrize("schema", [{}, {"type": "object"}, {"type": "object", "additionalProperties": True}])
def test_a_field_that_takes_anything_gets_no_made_up_value(schema):
    """Nothing says what the app reads from it, so an error over it would be the example's."""
    unknown = getattr(_module(), "NoExample", None)
    assert unknown, "a value is made up for a field that takes anything"
    rows = {"type": "array", "items": schema}
    assert example({"settings": schema, "rows": rows}, required=("rows",)) == {"rows": []}
    for field in (schema, {**rows, "minItems": 1}):
        with pytest.raises(unknown, match="settings"):
            example({"settings": field}, required=("settings",))


REFERENCE = {"type": "string", "format": "uuid"}


def test_a_reference_is_the_id_of_a_saved_row():
    first, second = str(uuid.uuid4()), str(uuid.uuid4())
    rows = {"tool": first, "crm_customer": second}
    many = {"type": "array", "items": REFERENCE}
    assert example({"tool_id": REFERENCE, "tool_ids": many}, rows=rows) == {"tool_id": first, "tool_ids": [first]}
    # No foreign key says it, as between two modules; the name does.
    assert example({"customer_id": REFERENCE}, rows=rows) == {"customer_id": second}


def test_a_name_that_fits_two_tables_takes_the_newest_row(monkeypatch):
    metadata = sa.MetaData()
    for name in ("crm_customer", "shop_customer"):
        sa.Table(name, metadata, sa.Column("id", sa.Uuid, primary_key=True))
    monkeypatch.setitem(globals(), "_tables", lambda: dict(metadata.tables))
    old, new = str(uuid.uuid4()), str(uuid.uuid4())
    for rows in ({"crm_customer": old, "shop_customer": new}, {"shop_customer": old, "crm_customer": new}):
        assert example({"customer_id": REFERENCE}, rows=rows) == {"customer_id": new}


def test_a_reference_waits_for_its_row_and_then_does_without():
    waiting = _module().NoRowYet
    for name in ("tool_id", "customer_id"):
        with pytest.raises(waiting, match=name):
            example({name: REFERENCE})
        # An id of no row would make a read fail over the example, and not over the app.
        assert example({name: REFERENCE}, settled=True) == {}
        with pytest.raises(waiting, match=name):
            example({name: REFERENCE}, settled=True, required=(name,))


def test_a_reference_nothing_explains_is_the_person_who_asks():
    body = example({"assignee_id": REFERENCE, "id": REFERENCE})
    assert body["assignee_id"] == ME != body["id"]
