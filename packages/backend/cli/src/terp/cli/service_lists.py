"""What a service's list offers, as ``terp inspect access`` shows it beside the service.

A service declares which columns a caller may filter and sort by, and which figures it may
ask for (:class:`~terp.core.BaseService`). This reads those declarations and nothing else.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from functools import cached_property
from typing import Any

from terp.core import BaseService

#: The order a list has when its service declares none (``BaseService.list``).
_ORDER_WITHOUT_ONE = ["created_at", "id"]

_IN_CODE = "worked out in code"


def _column(item: object) -> str | None:
    """The column *item* names; an expression that has no name is shown as its SQL text."""
    column = getattr(item, "column", None)
    if column is None:
        return None
    return getattr(column, "key", None) or str(column)


def _named(item: object) -> dict[str, object]:
    """An item's name and column. A declaration of another kind shows ``None`` for both."""
    return {"name": getattr(item, "name", None), "column": _column(item)}


def _compared(item: object) -> dict[str, object]:
    return {**_named(item), "op": getattr(item, "op", None)}


def _filter(item: object) -> dict[str, object]:
    zone = getattr(item, "zone", None)
    return _compared(item) if zone is None else {**_compared(item), "zone": zone}


def _bucket(item: Any) -> dict[str, object]:
    return {**_named(item), "steps": list(item.steps)}


def _declared(service: type, name: str, shown: Callable[[Any], object]) -> list[object] | None:
    """Each item *service* declares under *name*, or ``None`` when code works the value out."""
    value = getattr(service, name)
    if isinstance(value, (property, cached_property)):
        return None
    if isinstance(value, str) or not isinstance(value, Iterable):
        value = (value,)
    return [shown(item) for item in value]


def list_json(service: type) -> dict[str, object] | None:
    """What *service*'s list offers, or ``None`` for a service without the framework's list."""
    if not issubclass(service, BaseService):
        return None
    order = _declared(service, "default_sort", str)
    return {
        "filters": _declared(service, "filterable", _filter),
        "sort": _declared(service, "sortable", _named),
        "default_sort": list(_ORDER_WITHOUT_ONE) if order == [] else order,
        "measures": _declared(service, "measures", _compared),
        "dimensions": _declared(service, "dimensions", _named),
        "time_buckets": _declared(service, "time_buckets", _bucket),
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
    """The lines of the text form for one service's *entry*; nothing declared, no line."""
    offers = entry["list"]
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
    if entry["append_only"]:
        lines.append("    append-only: a row is never changed or deleted")
    return lines


__all__ = ["list_json", "list_lines"]
