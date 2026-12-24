"""What a service's list offers, as ``terp inspect access`` shows it beside the service.

A service declares which columns a caller may filter and sort by, and which figures it may
ask for (:class:`~terp.core.BaseService`). This reads those declarations and nothing else.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from functools import cached_property
from typing import Any

from terp.core import BaseService, FilterField, SortField
from terp.core.aggregation import Dimension, Measure, TimeBucket

#: The order a list has when its service declares none (``BaseService.list``).
_ORDER_WITHOUT_ONE = ["created_at", "id"]

_IN_CODE = "worked out in code"


def _text(item: object, name: str) -> str | None:
    """The text *item* holds under *name*, or ``None`` when it holds none there."""
    value = getattr(item, name, None)
    return value if isinstance(value, str) else None


def _column(item: object) -> str | None:
    """The column *item* names; an expression that has no name is shown as its SQL text."""
    column = getattr(item, "column", None)
    if column is None:
        return None
    return _text(column, "key") or str(column)


def _named(item: object) -> dict[str, object]:
    return {"name": _text(item, "name"), "column": _column(item)}


def _compared(item: object) -> dict[str, object]:
    return {**_named(item), "op": _text(item, "op")}


def _filter(item: object) -> dict[str, object]:
    zone = getattr(item, "zone", None)
    return _compared(item) if zone is None else {**_compared(item), "zone": zone}


def _bucket(item: object) -> dict[str, object]:
    return {**_named(item), "steps": [str(step) for step in getattr(item, "steps", ())]}


def _in_code(value: object) -> bool:
    return isinstance(value, (property, cached_property))


def _declared(
    service: type, name: str, kind: type, shown: Callable[[Any], object]
) -> list[object] | None:
    """Each item *service* declares under *name*, or ``None`` when code works the value out.

    An item that is not a *kind* is a mistake in the app. It is shown with ``None`` for all it
    should say: a model column, for one, has a ``name`` and an ``op`` that mean something else.
    """
    value = getattr(service, name)
    if _in_code(value):
        return None
    if isinstance(value, str) or not isinstance(value, Iterable):
        value = (value,)
    return [shown(item if isinstance(item, kind) else None) for item in value]


def _order(service: type[BaseService]) -> list[object] | None:
    """The order when nobody asks for one; ``None`` declared is the same as nothing declared."""
    if service.default_sort is None:
        return list(_ORDER_WITHOUT_ONE)
    order = _declared(service, "default_sort", object, str)
    return list(_ORDER_WITHOUT_ONE) if order == [] else order


def append_only_json(service: type) -> bool | None:
    """Whether a row is never changed or deleted, or ``None`` when code works it out."""
    value = getattr(service, "append_only", False)
    return None if _in_code(value) else bool(value)


def list_json(service: type) -> dict[str, object] | None:
    """What *service*'s list offers, or ``None`` for a service without the framework's list."""
    if not issubclass(service, BaseService):
        return None
    return {
        "filters": _declared(service, "filterable", FilterField, _filter),
        "sort": _declared(service, "sortable", SortField, _named),
        "default_sort": _order(service),
        "measures": _declared(service, "measures", Measure, _compared),
        "dimensions": _declared(service, "dimensions", Dimension, _named),
        "time_buckets": _declared(service, "time_buckets", TimeBucket, _bucket),
    }


def _words(item: dict[str, Any]) -> str:
    """One item on one line: its name, its comparison, and the column where that differs."""
    words = [item["name"] or "<not readable>"]
    if item.get("op"):
        words.append(item["op"])
    if item["column"] not in (None, item["name"]):
        words.append(f"on {item['column']}")
    if item.get("zone"):
        words.append(f"(days in {item['zone']})")
    if item.get("steps"):
        words.append(f"({', '.join(item['steps'])})")
    return " ".join(words)


def list_lines(entry: dict[str, Any]) -> list[str]:
    """The lines of the text form for one service's *entry*; nothing declared, no line.

    An entry an earlier release wrote says nothing of its list, and gets no line either.
    """
    offers, append_only = entry.get("list"), entry.get("append_only", False)
    lines: list[str] = []
    if offers is not None:
        for label, key, between in (
            ("filters", "filters", "; "),
            ("sorts", "sort", "; "),
            ("order when none is asked", "default_sort", ", "),
            ("figures", "measures", "; "),
            ("figures per", "dimensions", "; "),
            ("figures over time", "time_buckets", "; "),
        ):
            items = offers[key]
            if items is None:
                lines.append(f"    {label}: {_IN_CODE}")
            elif items:
                shown = [item if isinstance(item, str) else _words(item) for item in items]
                lines.append(f"    {label}: {between.join(shown)}")
    if append_only is None:
        lines.append(f"    append-only: {_IN_CODE}")
    elif append_only:
        lines.append("    append-only: a row is never changed or deleted")
    return lines


__all__ = ["append_only_json", "list_json", "list_lines"]
