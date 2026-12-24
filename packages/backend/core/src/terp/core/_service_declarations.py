"""What a service class declares, refused where nothing reads it or where it cannot work."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterator, Mapping
from difflib import get_close_matches
from functools import cached_property

from sqlalchemy.orm import RelationshipProperty
from sqlalchemy.orm.attributes import InstrumentedAttribute
from sqlalchemy.sql.operators import ColumnOperators, is_ordering_modifier

from terp.core import aggregation
from terp.core.filtering import FilterField, SortField
from terp.core.rules import validate_service_inputs

# Every class-level declaration name any service base has claimed to consume (see
# ``BaseService.consumes_declarations``). A declaration is only meaningful because
# some base *reads* it; this set is what lets the kernel tell a live declaration
# from an inert one without knowing what any capability's declaration means.
_CONSUMED_DECLARATIONS: set[str] = set()

_SHOWN = 80
"""The most characters of a wrong value that a refusal repeats."""


class ServiceDeclarationError(TypeError):
    """A service class declares something that cannot work, found when the class is defined.

    The message names the class, every mistake and what to write. The framework wrote it, so a
    check that keeps the text of an unknown error back may show this one.
    """


def inert_declarations(service: type) -> list[str]:
    """Declaration names *service* sets that no base in its MRO reads.

    ``__init_subclass__`` refuses this at class definition, but only against the bases
    imported so far — and the failure it guards is precisely "never imported the base",
    so a module that skips the capability entirely can define its class before anything
    claims the name. ``create_app`` re-runs the same question once every capability is
    loaded, which is the first moment the answer is complete.
    """
    consumed = {
        name
        for klass in service.__mro__
        for name in getattr(klass, "consumes_declarations", ())
    }
    declared = {name for klass in service.__mro__ for name in vars(klass)}
    return sorted(declared & _CONSUMED_DECLARATIONS - consumed)


def refuse_wrong_declarations(service: type, base: type) -> None:
    """Refuse *service*, a subclass of *base*, when a declaration of it cannot work.

    Every mistake goes in one message, so that whoever wrote the class repairs them in one turn.
    """
    refusals: list[str] = []
    cause: TypeError | None = None
    try:
        validate_service_inputs(service, base)
    except TypeError as exc:
        cause = exc
        refusals.append(str(exc))
    _CONSUMED_DECLARATIONS.update(service.consumes_declarations)
    inert = sorted(
        name
        for name in service.__dict__.keys() & _CONSUMED_DECLARATIONS
        if name not in service.consumes_declarations
    )
    if inert:
        names = ", ".join(repr(name) for name in inert)
        refusals.append(
            f"{service.__name__} declares {names}, which no base it inherits reads; "
            "the declaration would be silently ignored — inherit the service "
            "base that consumes it (e.g. EventEmittingService for 'event_map')"
        )
    refusals += _read_refusals(service)
    statistics = aggregation.declaration_refusal(
        service.measures, service.dimensions, service.time_buckets, owner=service.__name__
    )
    if statistics:
        refusals.append(statistics)
    if refusals:
        raise ServiceDeclarationError(
            "\n- ".join(
                (
                    f"{service.__module__}.{service.__qualname__} cannot work as it is declared:",
                    *refusals,
                )
            )
        ) from cause


def _read_refusals(service: type) -> Iterator[str]:
    """Why a list of *service* would fail, or leave out what it declares, one sentence each.

    Such a list fails at its first request, in front of a user. Some mistakes do not even fail:
    of two filters with one name, only the last applies.
    """
    model = getattr(service, "model", None)
    yield from _field_refusals("filterable", service.filterable, FilterField, model)
    yield from _field_refusals("sortable", service.sortable, SortField, model)
    yield from _order_refusals(service.default_sort, service.sortable, model)


def _field_refusals(
    declaration: str, declared: object, kind: type, model: type | None
) -> Iterator[str]:
    if _needs_an_instance(declared):
        return
    names = _names(declared)
    if isinstance(declared, str | Mapping | kind) or not isinstance(declared, Collection):
        what = f", not a tuple of {kind.__name__}"
        if isinstance(declared, kind):
            what = " without the comma that makes it a tuple"
        yield _not_a_tuple(declaration, declared, what, _field(kind, _first(names), model))
        return
    for item in declared:
        if not isinstance(item, kind):
            words = _names(item.values() if isinstance(item, Mapping) else item)
            named = _first([word for word in words if _column(model, word)])
            yield (
                f"{declaration} holds {_shown(item)}, which is not a {kind.__name__}: "
                f"write {'' if named else 'one such as '}{_field(kind, named, model)}"
            )
            continue
        # A filter with a condition of its own may read no single column.
        reads_column = kind is SortField or type(item).condition is FilterField.condition
        # A service's own code may filter by the related row, but no list is ordered by one.
        ordered_by_row = kind is SortField and _is_relationship(item.column)
        if ordered_by_row or (reads_column and not isinstance(item.column, ColumnOperators)):
            column = _column(model, item.column) or _column(model, item.name)
            yield (
                f"{declaration} gives {_shown(item.name)} the column {_shown(item.column)}, which is no "
                f"column expression: write {column or f'one such as {_sample(model)}'} in its place"
            )
        if kind is SortField:
            if is_ordering_modifier(getattr(item.column, "modifier", None)):
                yield (
                    f"{declaration} gives {_shown(item.name)} a column with an order of its own: write "
                    "the column without .asc(), .desc(), .nulls_first() or .nulls_last(), because the "
                    "request or default_sort says the order"
                )
            yield from _unreachable(item.name, names)
    for name, times in Counter(_names([item for item in declared if isinstance(item, kind)])).items():
        if times > 1:
            yield (
                f"{declaration} declares {name!r} {times} times, and only the last one applies: "
                "give each a name of its own, or remove what you do not need"
            )


def _unreachable(name: object, declared: Collection[str]) -> Iterator[str]:
    """Why no request can ask for the sort field *name*, as ``resolve_sort`` reads a request."""
    if not isinstance(name, str):
        yield (
            f"sortable names a field {_shown(name)}, which is not a text: "
            "write the name a request asks for"
        )
    elif name.startswith("-"):
        plain = name.lstrip("-")
        repair = f'name it "{plain}", and write "-{plain}" in default_sort where that order is meant'
        if plain in declared:
            repair = f"remove it, because {plain!r} sorts both ways"
        yield (
            f"sortable names a field {name!r}, which no request can ask for, because the minus "
            f"sign asks for the descending order: {repair}"
        )


def _order_refusals(order: object, sortable: object, model: type | None) -> Iterator[str]:
    if order is None or _needs_an_instance(order):
        return
    if isinstance(order, str):
        order = (order,) if order else ()
    # A field that is named with a minus sign is refused above, and gets its plain name there.
    names = [name.lstrip("-") for name in _names(sortable)]
    example = f'"-{_first(names) or _sample(model).rpartition(".")[2]}"'
    if isinstance(order, Mapping) or not isinstance(order, Collection):
        yield _not_a_tuple("default_sort", order, ", not a tuple of names", example)
        return
    # Without a model, a class is a base: it may name an order for services that declare the columns.
    judged = model is not None and not _needs_an_instance(sortable) and not isinstance(sortable, Iterator)
    declared = ", ".join(repr(name) for name in sorted(names)) or "nothing"
    for key in order:
        if not isinstance(key, str):
            yield (
                f"default_sort holds {_shown(key)}, which is not a text: "
                f"write the name of a field in sortable, such as {example}"
            )
            continue
        name = key.removeprefix("-")
        if not judged or name in names:
            continue
        if _column(model, name):
            repair = f"add {_field(SortField, name, model)} to sortable"
        elif near := get_close_matches(name, names, n=1):
            repair = f'write "{key.replace(name, near[0])}"'
        else:
            repair = "name one that is declared" if names else "remove it, or declare it in sortable"
        yield (
            f"default_sort names {name!r}, which sortable does not declare "
            f"(it declares {declared}): {repair}"
        )


def _needs_an_instance(declared: object) -> bool:
    """Whether the class only says how to work the value out, so that nobody can judge it yet."""
    return isinstance(declared, property | cached_property)


def _not_a_tuple(declaration: str, declared: object, what: str, example: str) -> str:
    if isinstance(declared, Iterator):
        kind = type(declared).__name__
        return f"{declaration} is a {kind}, which is empty after its first use: write tuple(...) around it"
    return f"{declaration} is {_shown(declared)}{what}: write {declaration} = ({example},)"


def _names(declared: object) -> list[str]:
    """The names *declared* means to give: a text is one, and a field or a column has one."""
    single = isinstance(declared, str) or not isinstance(declared, Collection)
    named = (
        item if isinstance(item, str) else getattr(item, "name", None)
        for item in ((declared,) if single else declared)
    )
    return [name for name in named if isinstance(name, str)]


def _first(names: list[str]) -> str | None:
    return names[0] if names else None


def _column(model: type | None, name: object) -> str | None:
    """The column *name* of *model* as a service writes it, when the model has one."""
    if not isinstance(model, type) or not isinstance(name, str):
        return None
    found = getattr(model, name, None)
    if not isinstance(found, ColumnOperators) or _is_relationship(found):
        return None
    return f"{model.__name__}.{name}"


def _is_relationship(column: object) -> bool:
    """Whether *column* stands for a related row, which SQLAlchemy also calls column operators.

    ``column.property`` would say it too, but it needs every related model to be imported already.
    """
    return isinstance(column, InstrumentedAttribute) and isinstance(
        column.comparator, RelationshipProperty.Comparator
    )


def _sample(model: type | None) -> str:
    """A column to write in an example: one every table has, or that of a made-up one."""
    return f"{model.__name__}.created_at" if isinstance(model, type) else "Invoice.due_on"


def _field(kind: type, name: str | None, model: type | None) -> str:
    """The line that declares the field *name*, or an example of one."""
    column = _column(model, name) or _sample(model)
    return f'{kind.__name__}("{column.rpartition(".")[2]}", {column})'


def _shown(value: object) -> str:
    """*value* as a refusal repeats it: short, and a column by its name."""
    if isinstance(value, FilterField | SortField):
        return f"{type(value).__name__}({value.name!r}, ...)"
    shown = str(value) if isinstance(value, InstrumentedAttribute) else repr(value)
    return shown if len(shown) <= _SHOWN else f"{shown[: _SHOWN - 3]}..."
