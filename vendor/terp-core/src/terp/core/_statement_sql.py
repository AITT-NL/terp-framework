"""Every piece of SQL a statement writes, wherever it stands (ADR 0204 decision 6).

The request session scopes a read by the entities it names and refuses one that reaches a
row-scoped table past them. Both need the whole statement, and SQLAlchemy's own walk leaves
parts of it out. This module is that walk, and what is asked of one element on it. It knows
nothing of row scope: which tables carry it is :mod:`terp.core.scoping`'s.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterator
from functools import cache
from typing import Any

from sqlalchemy import Column, literal_column
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.sql.dml import UpdateBase
from sqlalchemy.sql.elements import ClauseElement, ColumnClause, TextClause
from sqlalchemy.sql.lambdas import LambdaElement
from sqlalchemy.sql.selectable import FromGrouping, Join, Values

#: Literal SQL the session can read: a bare name, a dotted one, a number or ``*`` (what
#: ``func.count()`` and ``exists()`` write). Anything longer can hold a SELECT of its own.
_PLAIN_LITERAL = re.compile(r"[\w.]+|\*")

#: The packages whose elements and options put into their cache key all that they write.
_KEYED_PACKAGES = frozenset({"sqlalchemy", "sqlmodel", "typing", "builtins"})


def _option_sql(option: Any) -> Iterator[Any]:
    """The SQL a loader option writes into a read: its criteria, and an expression it loads."""
    criteria = getattr(option, "where_criteria", None)  # with_loader_criteria
    if isinstance(criteria, ClauseElement):
        yield criteria
    for load in getattr(option, "context", ()):  # a relationship's .and_(), with_expression()
        yield from getattr(load, "_extra_criteria", ())


def _elements(statement: Any, place: str | None = None) -> Iterator[tuple[Any, str | None]]:
    """Every element *statement* writes into its SQL, with where it stands.

    SQLAlchemy's own walk (``get_children``) leaves out a statement's prefixes, suffixes and
    hints, the rows of a ``VALUES`` list and the SQL its loader options carry, though each is
    written into the SQL; they are walked here too, a hint (plain text) as a literal column.
    An element reached through a ``VALUES`` row or a loader option comes with that place, and
    every other one with *place*, so that a refusal can say where it stands.
    """
    pending = [(statement, place)]
    while pending:
        element, at = pending.pop()
        yield element, at
        pending.extend((child, at) for child in element.get_children())
        texts = [*getattr(element, "_prefixes", ()), *getattr(element, "_suffixes", ())]
        pending.extend((part, at) for part, _dialect in texts)
        hints = [*getattr(element, "_hints", {}).values()]
        hints.extend(hint for _dialect, hint in getattr(element, "_statement_hints", ()))
        pending.extend((literal_column(hint), at) for hint in hints)
        if isinstance(element, Values):
            rows = (value for data in element._data for row in data for value in row)
            pending.extend((value, at or "a VALUES list") for value in rows if isinstance(value, ClauseElement))
        for option in getattr(element, "_with_options", ()):
            pending.extend((sql, at or "a loader option") for sql in _option_sql(option))


def _mapping_sql(mapper: Any) -> list[tuple[Any, str]]:
    """The SQL *mapper* writes into every load of its model beyond its columns, and where.

    A column property that is more than a column, a count of a model's children say, is a
    query of its own in every SELECT that loads the model, though the statement never shows it.
    """
    return [
        (prop.expression, f"the column property {mapper.class_.__name__}.{prop.key}")
        for prop in mapper.column_attrs
        if not all(isinstance(column, Column) for column in prop.columns)
    ]


def _entities_in(statement: Any) -> Iterator[Any]:
    """Each mapper or ORM alias *statement* names, wherever it writes SQL.

    The request session attaches the row scope to each of them (the session guard's
    execution hook), so an entity named only in a loader option, a ``VALUES`` row or a
    column property is scoped as one in the statement's own clauses is.
    """
    for element, _place in _elements(statement):
        inspected = sa_inspect(getattr(element, "entity_namespace", None), raiseerr=False)
        if getattr(inspected, "is_aliased_class", False) or getattr(inspected, "is_mapper", False):
            yield inspected


def _writes(statement: Any) -> bool:
    """Whether *statement* holds an ``INSERT``, ``UPDATE`` or ``DELETE`` anywhere (a CTE's)."""
    return any(isinstance(element, UpdateBase) for element, _place in _elements(statement))


def _from_leaves(from_: Any) -> Iterator[Any]:
    """The FROM elements *from_* reads, through every join and parenthesised group of joins."""
    pending = [from_]
    while pending:
        element = pending.pop()
        if isinstance(element, Join):
            pending.extend((element.left, element.right))
        elif isinstance(element, FromGrouping):
            pending.append(element.element)
        else:
            yield element


def _literal_sql(element: Any) -> bool:
    """Whether *element* is SQL written as text that is more than a name.

    A ``text().columns()`` select is judged by its text, which the walk reaches beneath it.
    """
    if isinstance(element, TextClause):
        return not _PLAIN_LITERAL.fullmatch(element.text)
    return isinstance(element, ColumnClause) and element.is_literal and not _PLAIN_LITERAL.fullmatch(element.name)


@cache
def _keyed_in_full(class_: type) -> bool:
    """Whether an element or option of *class_* puts all it writes into its cache key.

    SQLAlchemy's and SQLModel's own do, but for a lambda, which can leave out what it takes from
    around it. A class of any other package says itself what its key holds, and can be wrong.
    Its bases are asked too: the ORM puts a copy of such an element into a join, of a class that
    SQLAlchemy makes from the app's own.
    """
    packages = {base.__module__.partition(".")[0] for base in class_.__mro__}
    return packages <= _KEYED_PACKAGES and not issubclass(class_, LambdaElement)


def _key_says_everything(statement: Any, elements: Collection[Any]) -> bool:
    """Whether SQLAlchemy's cache key of *statement* holds all that is found in *elements*.

    They are what this walk finds in the statement and in the SQL its models write. Each has to
    put all it writes into its own key, and an option has to stand on the statement itself: one
    elsewhere may have no key, and would not be noticed. The key names the class of each, and
    says where options stand, so a statement that passes never shares its key with one that
    does not (ADR 0266).
    """
    for element in elements:
        if element is not statement and getattr(element, "_with_options", ()):
            return False
    return all(_keyed_in_full(type(part)) for part in (*elements, *statement._with_options))
