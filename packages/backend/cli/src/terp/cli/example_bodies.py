"""Example request bodies for an app's own operations, made from its API description.

``terp verify --only backend-reads`` saves example rows through the app's own POST operations
(ADR 0257). A value comes from what the field declares: its own examples first,
then its constant, its default, its choices, its format, pattern and limits. A field that points
at another table gets the id of an example row already saved there.
"""

from __future__ import annotations

import datetime
import math
import re
import uuid
from collections.abc import Mapping
from typing import Any

#: How deep a body nests before only its required fields are filled: a schema may hold itself.
_DEPTH = 4

#: How deep it nests before it is taken to have no end: a schema may have to hold itself.
_DEEPEST = 20

#: Texts to try against a field's pattern, after the ones that hold the example's number.
_FAMILIAR = ("EUR", "NL", "nl", "09:00", "#1a2b3c", "1234 AB", "+31201234567")


class NoRowYet(LookupError):
    """The field points at a table that holds no example row."""


class NoExample(LookupError):
    """Nothing says what the app reads from the field, or an example of it would have no end."""


def references(tables: Mapping[str, Any]) -> dict[str, set[str]]:
    """Each foreign key column's name, and the tables a column of that name points at."""
    found: dict[str, set[str]] = {}
    for table in tables.values():
        for column in table.columns:
            for key in column.foreign_keys:
                found.setdefault(column.name, set()).add(key.column.table.name)
    return found


def _number(schema: Mapping[str, Any], whole: bool) -> float:
    """The number nearest to 1 the declared limits allow."""
    low, above = schema.get("minimum"), schema.get("exclusiveMinimum")
    high, below = schema.get("maximum"), schema.get("exclusiveMaximum")
    value: float = 1
    if low is not None:
        value = max(value, low)
    if above is not None and value <= above:
        value = above + 1
    if high is not None:
        value = min(value, high)
    if below is not None and value >= below:
        floor = max((limit for limit in (low, above) if limit is not None), default=below - 2)
        value = below - 1 if whole else (floor + below) / 2
    if step := schema.get("multipleOf"):
        value = math.ceil(value / step) * step
    return value


class ExampleBodies:
    """The example bodies of one app; *rows* is the id of the newest example row per table."""

    def __init__(
        self, document: Mapping[str, Any], tables: Mapping[str, Any], rows: Mapping[str, str], person: str
    ) -> None:
        self._schemas = document.get("components", {}).get("schemas", {})
        self._tables = tables
        self._points = references(tables)
        self._rows = rows
        self._person = person
        self._moment = 0
        #: Set once waiting for another row stops helping: a reference nothing here can fill is
        #: then left out where the field allows it.
        self.settled = False

    def body(self, schema: Mapping[str, Any], number: int) -> Any:
        """Example *number* of *schema*: 1 fills the required fields only, 2 fills every field."""
        self._moment = 0
        return self._value("", schema, number, 0)

    def resolve(self, schema: Mapping[str, Any]) -> Mapping[str, Any]:
        """*schema* without its references and without the "or nothing" of an optional field."""
        while True:
            if "$ref" in schema:
                schema = self._schemas[schema["$ref"].rsplit("/", 1)[1]]
                continue
            choices = schema.get("anyOf") or schema.get("oneOf") or schema.get("allOf")
            if not choices:
                return schema
            schema = next((c for c in choices if c.get("type") != "null"), choices[0])

    def _value(self, name: str, schema: Mapping[str, Any], number: int, depth: int) -> Any:
        field, schema = schema, self.resolve(schema)
        for declared in (field, schema):  # the field's own words before its type's
            if declared.get("examples"):
                return declared["examples"][(number - 1) % len(declared["examples"])]
            if "const" in declared:
                return declared["const"]
            if declared.get("default"):
                return declared["default"]
        if "enum" in schema:
            return schema["enum"][0]
        if depth > _DEPTH and {"type": "null"} in field.get("anyOf", ()):
            return None
        kind = schema.get("type")
        if "properties" in schema or (kind == "object" and isinstance(schema.get("additionalProperties"), Mapping)):
            if depth > _DEEPEST:
                raise NoExample(f"{name} holds itself without an end")
            return self._object(schema, number, depth)
        if kind == "array":
            return self._list(name, schema, number, depth)
        if kind == "boolean":
            return False
        if kind in ("integer", "number"):
            return _number(schema, kind == "integer")
        if kind != "string":
            raise NoExample(f"{name or 'the body'} takes any value")
        return self._text(name, schema, number)

    def _list(self, name: str, schema: Mapping[str, Any], number: int, depth: int) -> list[Any]:
        fewest = schema.get("minItems", 0)
        count = max(fewest, int(number > 1 and depth < _DEPTH and schema.get("maxItems") != 0))
        try:
            return [self._value(name, schema.get("items", {}), number, depth + 1) for _ in range(count)]
        except NoExample:
            if fewest:
                raise
            return []

    def _object(self, schema: Mapping[str, Any], number: int, depth: int) -> dict[str, Any]:
        body = {}
        required = schema.get("required", ())
        for name, field in schema.get("properties", {}).items():
            if name not in required and (number == 1 or depth >= _DEPTH):
                continue
            try:
                body[name] = self._value(name, field, number, depth + 1)
            except NoRowYet:
                if name in required or not self.settled:
                    raise
            except NoExample:
                if name in required:
                    raise
        return body

    def _text(self, name: str, schema: Mapping[str, Any], number: int) -> str:
        form = schema.get("format")
        if form == "uuid":
            return self._reference(name)
        if form in ("date", "date-time", "time"):
            # Each next moment in one body is later, so an end comes after its start.
            self._moment += 1
            day = datetime.datetime.now(datetime.UTC).replace(hour=9, minute=0, second=0, microsecond=0)
            day += datetime.timedelta(days=number + self._moment - 1)
            if form == "time":
                return f"{min(8 + self._moment, 23):02}:00:00"
            return day.date().isoformat() if form == "date" else day.isoformat()
        known = {
            "email": f"example{number}@example.com",
            "uri": f"https://example.com/{number}",
            "duration": "PT1H",
            "ipv4": "192.0.2.1",
            "ipv6": "2001:db8::1",
        }
        if form in known:
            return known[form]
        shortest, longest = schema.get("minLength", 0), schema.get("maxLength", 200)
        if pattern := schema.get("pattern"):
            for text in (f"{number}.00", str(number), f"Example {number}", f"example-{number}", f"EX{number:04}", *_FAMILIAR):
                if shortest <= len(text) <= longest and _fits(pattern, text):
                    return text
        return f"Example {number}".ljust(shortest, "x")[:longest]

    def _reference(self, name: str) -> str:
        """The id of an example row for *name*, or the person's where nothing says what it is.

        Never the id of no row where a table is known: a read would fail over the example.
        """
        if name == "id":
            return str(uuid.uuid4())
        column = name.removesuffix("s") if name.endswith("_ids") else name
        targets = self._points.get(column)
        if targets is None:
            # No foreign key says it, as between two modules. The name may: customer_id.
            stem = column.removesuffix("_id")
            targets = {t for t in self._tables if t in (stem, f"{stem}s") or t.endswith((f"_{stem}", f"_{stem}s"))}
        for table in reversed(self._rows):
            if table in targets:
                return self._rows[table]
        if targets:
            raise NoRowYet(name)
        return self._person


def _fits(pattern: str, text: str) -> bool:
    try:
        return re.search(pattern, text) is not None
    except re.error:  # a pattern of another dialect
        return False


__all__ = ["ExampleBodies", "NoExample", "NoRowYet", "references"]
