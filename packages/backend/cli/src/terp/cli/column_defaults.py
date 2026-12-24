"""What a column gets when nobody gives a value, as ``terp inspect schema`` shows it."""

from __future__ import annotations

import enum
import json
from collections.abc import Iterable
from typing import Any


def _plain(value: object) -> object:
    """*value* as JSON holds it: an enum gives its value, any other type its text.

    An infinite number and a not-a-number become text too: JSON has no way to write them.
    """
    if isinstance(value, enum.Enum):
        value = value.value
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError):
        return str(value)
    return value


def _function_name(function: Any) -> str:
    """The name in the source, with its class: ``datetime.now``.

    An object that can be called and has no name of its own, such as a ``partial``, shows the
    name of its class. SQLAlchemy wraps most of them and gives the wrapper that name, only as
    ``__name__``; one that takes the context it keeps as it is.
    """
    name = getattr(function, "__name__", type(function).__name__)
    full = getattr(function, "__qualname__", name)
    return full if full.endswith(name) else name


def default_json(column: Any) -> dict[str, object] | None:
    """``{"value": ...}``, ``{"computed": <function>}``, ``{"database": <SQL>}`` or ``None``.

    The app's own default goes first: with one, an insert never leaves the value to the
    database. ``{"database": None}`` is a value the database fills in by a way the model
    does not name, such as a trigger.
    """
    default = column.default
    if default is not None:
        if default.is_sequence:
            return {"database": f"sequence {default.name}"}
        if default.is_scalar:
            return {"value": _plain(default.arg)}
        if default.is_callable:
            return {"computed": _function_name(default.arg)}
        return {"database": str(default.arg)}
    if column.identity is not None:
        return {"database": "identity"}
    if column.computed is not None:
        return {"database": str(column.computed.sqltext)}
    if column.server_default is not None:
        written = getattr(column.server_default, "arg", None)
        return {"database": None if written is None else str(written)}
    return None


def _words(default: dict[str, Any]) -> str:
    if "value" in default:
        return json.dumps(default["value"], ensure_ascii=False)
    if "computed" in default:
        return f"{default['computed']}()"
    return " ".join(["database", *filter(None, [default["database"]])])


def default_lines(columns: Iterable[dict[str, Any]]) -> list[str]:
    """The one line of the text form with every default of a table, or no line at all.

    A document an earlier release wrote says nothing of defaults, and gets no line either.
    """
    shown = [
        f"{column['name']} {_words(column['default'])}"
        for column in columns
        if column.get("default") is not None
    ]
    return [f"    defaults: {'; '.join(shown)}"] if shown else []


__all__ = ["default_json", "default_lines"]
