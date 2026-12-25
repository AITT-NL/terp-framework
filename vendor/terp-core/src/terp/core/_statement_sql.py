"""Every piece of SQL a statement writes, wherever it stands (ADR 0204 decision 6).

The request session scopes a read by the entities it names and refuses one that reaches a
row-scoped table past them. Both need the whole statement, and SQLAlchemy's own walk leaves
parts of it out. This module is that walk, and what is asked of one element on it. Of row scope it
knows only the option that carries it: which tables have one is :mod:`terp.core.scoping`'s.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Iterator
from functools import cache
from typing import Any

from sqlalchemy import Column, literal_column
from sqlalchemy.orm import UserDefinedOption
from sqlalchemy.sql.cache_key import HasCacheKey
from sqlalchemy.sql.dml import UpdateBase
from sqlalchemy.sql.elements import ClauseElement, ColumnClause, TextClause
from sqlalchemy.sql.lambdas import LambdaElement
from sqlalchemy.sql.selectable import FromGrouping, Join, Select, Values
from sqlalchemy.sql.visitors import InternalTraversal

#: Literal SQL the session can read: a bare name, a dotted one, a number or ``*`` (what
#: ``func.count()`` and ``exists()`` write). Anything longer can hold a SELECT of its own.
_PLAIN_LITERAL = re.compile(r"[\w.]+|\*")

#: What a condition is made of when all it says is in its parts: ``deleted_at IS NULL``, two joined by AND.
_CONDITION = frozenset(
    {"binary", "unary", "clauselist", "expression_clauselist", "grouping", "bindparam", "null", "true", "false"}
)

#: The packages whose elements and options put into their cache key all that they write.
_KEYED_PACKAGES = frozenset({"sqlalchemy", "sqlmodel", "typing", "builtins"})


class RowScope(HasCacheKey, UserDefinedOption):
    """The row scope of one read: the criterion of each row-scoped table it can reach.

    The request session puts it on the statement, and :mod:`terp.core._scope_compiler` writes each
    criterion where that table stands in a SELECT. The criteria are part of the statement's cache
    key, and their values are among its parameters. So SQL that was compiled for one reader is sent
    with the values of the next, and never to a reader with other criteria. Each rule is a table, its
    criterion, and the mapper of the model whose rule it is: another model can stand on that table.

    A table that cannot be scoped comes with a refusal, a sentence, in place of a criterion: a read
    that reaches it and does not read it goes on. ``spared`` holds the tables of a row that is being
    refreshed: the outermost SELECT reads that row whatever its scope. ``read`` says for whom the
    session reads (:mod:`terp.core.row_access`). ``reached`` holds the mappers the session saw the
    read reach. It follows from the statement and is no part of the key.
    """

    _traverse_internals = [
        ("tables", InternalTraversal.dp_clauseelement_tuple),
        ("criteria", InternalTraversal.dp_clauseelement_tuple),
        ("models", InternalTraversal.dp_plain_obj),
        ("refusals", InternalTraversal.dp_plain_obj),
        ("spared", InternalTraversal.dp_clauseelement_tuple),
        ("read", InternalTraversal.dp_plain_obj),
    ]

    def __init__(
        self,
        rules: Iterable[tuple[Any, Any, Any]],
        *,
        spared: Iterable[Any] = (),
        reached: Collection[Any] = (),
        read: Any = None,
    ) -> None:
        super().__init__()
        rules = tuple(rules)
        written = [rule for rule in rules if not isinstance(rule[1], str)]
        self.tables = tuple(table for table, _criterion, _model in written)
        self.criteria = tuple(criterion for _table, criterion, _model in written)
        self.models = tuple(model for _table, _criterion, model in written)
        self.refusals = tuple((table, refusal) for table, refusal, _model in rules if isinstance(refusal, str))
        self.spared = tuple(spared)
        self.read = read
        self.reached = reached
        # A row takes the scope it was read with along to what is loaded for it later. What a refresh
        # spares is for that one read, so it stands on an option without a scope.
        self.propagate_to_loaders = bool(rules)


def _option_sql(option: Any) -> Iterator[Any]:
    """The SQL a loader option writes into a read: its criteria, and an expression it loads."""
    if isinstance(option, RowScope):
        yield from option.criteria
        return
    criteria = getattr(option, "where_criteria", None)  # with_loader_criteria
    if isinstance(criteria, ClauseElement):
        yield criteria
    for load in getattr(option, "context", ()):  # a relationship's .and_(), with_expression()
        yield from getattr(load, "_extra_criteria", ())


def _named_by_options(statement: Any) -> Iterator[Any]:
    """The mappers of the subclasses that *statement*'s options load with a relationship.

    ``joinedload(Trip.vehicle.of_type(Car))`` loads a car in the same SELECT, and with it the SQL
    of the car's column properties, though the relationship names the vehicle only.
    """
    for option in statement._with_options:
        for load in getattr(option, "context", ()):
            named = getattr(load, "_of_type", None)
            if named is not None:
                yield from (named.mapper, *named.with_polymorphic_mappers)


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

    The request session gives the read the row scope of each of them (the session guard's
    execution hook), so an entity named only in a loader option, a ``VALUES`` row or a
    column property is scoped as one in the statement's own clauses is.
    """
    for element, _place in _elements(statement):
        # SQLAlchemy's walk leaves out an entity in the FROM when the columns bring in its table.
        for part in (element, *(element._from_obj if isinstance(element, Select) else ())):
            entity = getattr(part, "_annotations", {}).get("parententity")
            if entity is not None:
                yield entity


def _is_about(table: Any, condition: Any) -> bool:
    """Whether *condition* is made of the columns of *table* and of values, so it names no other model.

    Most row scopes are, and this says so at every read without the walk of :func:`_entities_in`.
    Anything it does not know is a no.
    """
    pending = [condition]
    while pending:
        element = pending.pop()
        if isinstance(element, ColumnClause):
            if element.table is not table:
                return False
        elif element.__visit_name__ in _CONDITION:
            pending.extend(element.get_children())
        else:
            return False
    return True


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

    SQLAlchemy's and SQLModel's own do, and :class:`RowScope`, but for a lambda, which can leave out
    what it takes from around it. A class of any other package says itself what its key holds, and
    can be wrong.
    Its bases are asked too: the ORM puts a copy of such an element into a join, of a class that
    SQLAlchemy makes from the app's own.
    """
    if class_ is RowScope:
        return True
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
    return all(_keyed_in_full(type(part)) for part in (*elements, *getattr(statement, "_with_options", ())))
