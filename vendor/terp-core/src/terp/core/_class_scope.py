"""The row scope of a model, as a criterion for each table that holds its rows (ADR 0204 decision 6).

A row is filtered by the rules of its own class, by whatever class it is read. A table can hold the
rows of a model and of its subclasses, and a subclass can add a rule of its own. So the criterion
for a table says which rows each rule is for. What the rules are is :mod:`terp.core.scoping`'s, and
:mod:`terp.core._scope_compiler` writes the criteria into the SQL.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Sequence
from typing import Any

from sqlalchemy import and_, or_, tuple_
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.exc import InvalidRequestError
from sqlalchemy.orm import Mapper
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.sql.selectable import Join
from sqlmodel import SQLModel, select

from terp.core import scoping
from terp.core._statement_sql import _elements, _entities_in, _key_says_everything
from terp.core.scoping import apply_row_scope


def _scope_of(mapper: Mapper[Any]) -> Any:
    """The row scope of *mapper*'s model in the current context, or ``None`` where it has none."""
    model = mapper.class_
    return apply_row_scope(model, select(model)).whereclause if issubclass(model, SQLModel) else None


def _root(mapper: Mapper[Any]) -> Mapper[Any]:
    """The model at the top of *mapper*'s inheritance: the one whose table holds a row of each."""
    while mapper.inherits is not None and not mapper.concrete:
        mapper = mapper.inherits
    return mapper


def _kinds(root: Mapper[Any]) -> list[Mapper[Any]]:
    """The models whose rows stand in the table of *root*, itself first."""
    return [kind for kind in root.self_and_descendants if _root(kind) is root]


def _judged_tables(mappers: Iterable[Mapper[Any]]) -> set[Any]:
    """The tables that :func:`_row_scopes` looks at for *mappers*, also where it finds no scope."""
    return {kind.local_table for root in _by_root(mappers) for kind in _kinds(root)}


def _own_joins(mappers: Iterable[Mapper[Any]]) -> dict[Any, Any]:
    """The join that holds a whole row of each of *mappers*, with the table that has the scope of that row.

    Not one with a table that a model outside its inheritance reads too: that model can have a rule for it.
    """
    by_root = _by_root(mappers)
    readers: dict[Any, set[Mapper[Any]]] = {}
    for root in by_root:
        for table in _judged_tables([root]):
            readers.setdefault(table, set()).add(root)
    return {
        mapper.persist_selectable: root.local_table
        for root, read in by_root.items()
        for mapper in read
        if all(readers.get(table) == {root} for table in mapper.tables)
    }


def _by_root(mappers: Iterable[Mapper[Any]]) -> dict[Mapper[Any], set[Mapper[Any]]]:
    """*mappers*, by the model at the top of the inheritance of each."""
    by_root: dict[Mapper[Any], set[Mapper[Any]]] = {}
    for mapper in mappers:
        by_root.setdefault(_root(mapper), set()).add(mapper)
    return by_root


def _row_scopes(root: Mapper[Any], read: Collection[Mapper[Any]]) -> Iterator[tuple[Any, Any]]:
    """Each table that a read of *read*, models below *root*, can find rows in, with the criterion for its rows.

    Where the session cannot say which rows a rule is for, the table comes with the reason, a string.
    """
    kinds = _kinds(root)
    scope = _scope_of(root)
    if len(kinds) > 1:
        scope = _scope_by_kind(root, scope, kinds[1:], read)
    if scope is None:
        return
    table = root.local_table
    if isinstance(table, Join):
        scope = (
            f"{root.class_.__name__} has a row scope and is mapped to a join, so the request session "
            "cannot tell which table to scope. Map it to one table."
        )
    yield table, scope
    parts: dict[Any, Mapper[Any]] = {}
    for kind in kinds:
        parts.setdefault(kind.local_table, kind)
    for part, kind in parts.items():
        if part is not table:  # joined inheritance: the rest of a row that the root's table scopes
            yield part, tuple_(*part.primary_key).in_(_keys_of(kind, part))


def _models_named_by(criterion: Any) -> frozenset[Mapper[Any]]:
    """The mappers that *criterion* names.

    A criterion is made anew for every read, and says the same as long as its cache key is the same.
    So the answer is remembered by that key, under the conditions of the shapes (ADR 0266).
    """
    remembered = scoping._mapped.setdefault("criteria", {})
    key = criterion._generate_cache_key()
    try:
        answer = remembered.get(key and key.key)
    except TypeError:  # a type of the app's own can put a list into the key
        key = answer = None
    if answer is None:
        answer = frozenset(entity.mapper for entity in _entities_in(criterion))
        if key is not None and _key_says_everything(criterion, [element for element, _at in _elements(criterion)]):
            if len(remembered) >= scoping._MOST_SHAPES:
                remembered.clear()
            remembered[key.key] = answer
    return answer


def _keys_of(mapper: Mapper[Any], table: Any = None) -> Any:
    """The key of each row of *mapper*, whatever the SELECT around it reads.

    It is the key in the table of the root, or in *table*, one of its own, which can have another.
    """
    key = _root(mapper).primary_key if table is None else table.primary_key
    return select(*key).select_from(mapper.class_).correlate(None)


def _has_scoped_kind(model: type) -> bool:
    """Whether a row of *model* can be of a subclass, and those of one or more are scoped."""
    mapper = sa_inspect(model)
    return len(mapper.self_and_descendants) > 1 and any(_row_scopes(_root(mapper), [mapper]))


def _scope_by_kind(
    root: Mapper[Any], scope: Any, kinds: Iterable[Mapper[Any]], read: Collection[Mapper[Any]]
) -> Any:
    """The criterion for the table of *root*, whose own is *scope*: each row by the rules of its own class.

    *scope* holds for every row. What one of *kinds*, the subclasses, adds to it holds for the rows of
    that subclass and of the ones below it, so a subclass can narrow and never widen. The column of
    ``polymorphic_on`` says which rows those are, and without it the table of the subclass's own. With
    neither, only a read of that subclass takes them for its rows (*read* holds the models that are
    read), and the answer for any other read is the reason to refuse it.
    """
    rules = [] if scope is None else [scope]
    key, of_kind = tuple_(*root.primary_key), root.polymorphic_on
    for kind in kinds:
        own = _scope_of(kind)
        if own is None or any(own.compare(rule) for rule in (scope, _scope_of(kind.inherits)) if rule is not None):
            continue
        if kind.local_table is not root.local_table:
            # It can name a column of the subclass's own table, which a read of the root leaves out.
            own = key.in_(_keys_of(kind).where(own))
        if of_kind is not None:
            below = [mapper.polymorphic_identity for mapper in kind.self_and_descendants]
            named = [identity for identity in below if identity is not None]  # a class between has none
            rules.append(or_(of_kind.is_(None), of_kind.not_in(named), own))
        elif kind.local_table is not kind.inherits.local_table:
            rules.append(or_(key.not_in(_keys_of(kind)), own))
        elif all(mapper.isa(kind) for mapper in read):
            rules.append(own)
        else:
            return (
                f"A subclass of {root.class_.__name__} has a row scope of its own, and nothing in the table of "
                f"{root.class_.__name__} says which rows are of that subclass. Give {root.class_.__name__} that "
                "row scope, or a polymorphic_on."
            )
    return and_(*rules) if rules else None


def _has_key(model: type, ident: Any) -> ColumnElement[bool]:
    """The condition that a row of *model* has the key *ident*, in each form that ``Session.get`` takes.

    One value, a sequence of them in the order of the columns, or a dict by the names of the attributes.
    """
    mapper = sa_inspect(model)
    names = [mapper.get_property_by_column(column).key for column in mapper.primary_key]
    if not isinstance(ident, dict):
        several = isinstance(ident, Sequence) and not isinstance(ident, str | bytes)
        values = [*ident] if several else [ident]
        ident = dict(zip(names, values, strict=True)) if len(values) == len(names) else {}
    if {*ident} != {*names}:
        raise InvalidRequestError(
            f"{model.__name__} is looked up by its whole primary key: a value for {', '.join(names)}."
        )
    return and_(*(column == ident[name] for column, name in zip(mapper.primary_key, names, strict=True)))
