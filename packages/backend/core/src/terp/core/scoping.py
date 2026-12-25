"""The row-scope predicate registry — capabilities plug row visibility into reads.

Soft-delete is the kernel's own built-in row scope; a capability (e.g. tenancy)
adds its predicate here so :class:`~terp.core.BaseService` composes it into **every**
read query, without the kernel importing the capability. Predicates are applied
centrally and **cannot be dropped by a service**: a module narrows its reads through
:meth:`~terp.core.BaseService.business_filters` (which only *adds* conditions), never
by overriding ``base_query`` (the ``terp.arch`` ``base_query_not_overridden`` rule
forbids it). This is the structural fix for the "a ``super()``-less ``base_query``
override silently drops soft-delete / tenant scoping" footgun (ADR 0017).
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from sqlalchemy import Select, Table, event
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.exc import DontWrapMixin
from sqlalchemy.orm import Mapper
from sqlalchemy.sql.elements import TextClause
from sqlalchemy.sql.expression import FunctionElement, TableClause
from sqlalchemy.sql.selectable import (
    CTE,
    AliasedReturnsRows,
    CompoundSelect,
    Exists,
    ScalarSelect,
    SelectBase,
    Subquery,
    TextualSelect,
    Values,
)
from sqlmodel import Session, SQLModel, select
from sqlmodel.main import default_registry
from sqlmodel.sql.expression import SelectOfScalar

from terp.core._statement_sql import _elements, _from_leaves, _key_says_everything, _literal_sql, _mapping_sql
from terp.core.base_models import SoftDeleteMixin
from terp.core.errors import ConflictError
from terp.core.row_access import _reading_through, owner_read_scope

# A predicate narrows a read query for the models it owns (row visibility). It
# receives the model and the query and returns the query with its WHERE clause
# added — or the query unchanged for a model it does not apply to (it must guard on
# the relevant mixin and be idempotent, since it runs on every read of every model).
ScopePredicate = Callable[[type[SQLModel], SelectOfScalar], SelectOfScalar]

_scope_predicates: list[ScopePredicate] = []


def register_scope_predicate(predicate: ScopePredicate) -> None:
    """Register a row-visibility predicate applied to every ``BaseService`` read.

    The seam a capability uses to plug a row predicate (e.g. the tenant filter) into
    the kernel without the kernel importing it. Registration is idempotent.
    ``BaseService.base_query`` composes every registered predicate on top of the
    built-in soft-delete scope, so a service cannot drop it.
    """
    if predicate not in _scope_predicates:
        _scope_predicates.append(predicate)


def registered_scope_predicates() -> tuple[ScopePredicate, ...]:
    """Every registered row-scope predicate, in registration order."""
    return tuple(_scope_predicates)


_archived: ContextVar[frozenset[type]] = ContextVar("terp_archived_reads", default=frozenset())


@contextmanager
def including_archived_rows(model: type) -> Iterator[None]:
    """Read *model*'s archived rows too, to judge a save and never to show a row (ADR 0248).

    A service can save a row that was archived earlier, so a field lock has to find its stored
    values. Only the soft-delete filter steps aside, and only for *model*: the owner filter,
    tenancy and every registered predicate still apply. Keep the block to that one read. An app
    module may not open it: ``no_internal_imports`` refuses the name (``KERNEL_ONLY_CONTROLS``).
    """
    token = _archived.set(_archived.get() | {model})
    try:
        yield
    finally:
        _archived.reset(token)


def apply_row_scope(model: type[SQLModel], query: SelectOfScalar) -> SelectOfScalar:
    """Compose the framework's non-droppable row scope onto *query* for *model*.

    The single definition of "row scope": the built-in soft-delete predicate (when
    *model* is a :class:`~terp.core.SoftDeleteMixin`) plus every capability-registered
    row predicate (e.g. the tenant filter). :meth:`~terp.core.BaseService.base_query`
    composes it, **and** the request session applies its criteria to ORM query
    entities, aliases and relationship loads — so reaching a scope-trait model
    through another model cannot silently drop soft-delete / tenant scope (the
    runtime backstop for ADR 0017; the ``reads_use_base_query`` rule is the
    build-time early warning). It is **idempotent** — composing it twice yields the
    same filtered set — so the double application (``base_query`` + session) is safe,
    and it is a no-op for a model with no scope trait. An owner table's rows are narrowed
    to the ones its reader may see (:func:`~terp.core.row_access.owner_read_scope`, ADR 0238).
    """
    if issubclass(model, SoftDeleteMixin) and model not in _archived.get():
        query = query.where(model.deleted_at.is_(None))  # type: ignore[attr-defined]
    query = owner_read_scope(model, query)
    for predicate in _scope_predicates:
        query = predicate(model, query)
    return query


class UnscopedReadError(DontWrapMixin, RuntimeError):
    """A read reaches what the request session cannot scope (ADR 0204 decision 6).

    The request session writes soft-delete and the registered row predicates into each SELECT that
    names a **mapped entity**. ``Model.__table__.c.amount``, ``select_from(Model.__table__)``, a
    Core alias or sample of that table, a ``table("name")`` in any case or schema, or a column
    property that reads it so, names none, and such a read is refused. Literal SQL, wherever the
    statement holds it, and a FROM element the session does not know are refused with them: it can
    neither read nor scope them. So is a row-scoped table in a full join, where its scope has no
    place. Refused before it runs. Like
    :class:`~terp.core._internal.session_guard.UnauditedWriteError` it is a *programming* error and
    surfaces as a generic 500: read through the model, on the service's ``base_query()`` or a
    declared aggregate.
    """


#: Why a read was refused and what to do instead, after the list of what it reaches.
UNSCOPED_READ_REMEDY = (
    "The session applies soft-delete, tenant and owner scope to every mapped entity a read "
    "names, wherever it names it, but it cannot reach a table read through Core, literal SQL, "
    "or a FROM element it does not know. Read it through the model: the service's "
    "base_query(), or a declared aggregate (terp guide aggregates), never Model.__table__ or "
    "literal SQL. A many-to-many whose link table is row-scoped maps the link as an "
    "association object instead of a secondary table."
)


#: Shared with the database's own refusal of a missing target, word for word: a reference
#: the writer may not see fails exactly as one that does not exist, so the answer says
#: nothing about rows outside the writer's scope.
_REFERENCE_REFUSAL = "This write conflicts with a unique or referential constraint."


def refuse_out_of_scope_references(session: Session, entity: object, *, created: bool) -> None:
    """Refuse a write whose reference points at a row its writer cannot read (ADR 0178).

    The row scope filters what a read returns, and until this nothing held a write to it.
    A reference is a pointer, and a write could aim one at a row its author could never
    have read: another tenant's, or one already soft-deleted. A foreign key checks that
    the row exists, never that it is in scope, so a link from one tenant's row to
    another tenant's row passed both.

    It runs for every row a flush writes, after the flush's SQL and before its commit (the
    session hook below), so it sees what the write actually carries: a reference filled in
    from a relationship, a target inserted earlier in the same unit, and every row the
    flush writes, however the flush was reached (a ``_save``, an autoflush, a sibling's
    commit). Each single-column foreign key is looked up under the target model's row scope:
    every reference on an insert, and on an update only the ones it changed, so an
    untouched pointer to a row that has since been soft-deleted does not block an unrelated
    edit. A target outside the scope fails exactly as a missing one does
    (:class:`~terp.core.ConflictError`, the 409 the foreign key itself raises), and the
    real reason travels in ``log_context`` only. A target model with no scope trait is
    left to the database: the scope would add nothing the foreign key does not check.
    """
    state = sa_inspect(entity, raiseerr=False)
    if state is None:
        return  # a non-mapped stand-in carries no reference
    table = state.mapper.local_table
    for constraint in getattr(table, "foreign_key_constraints", ()):
        if len(constraint.elements) != 1:
            continue
        element = constraint.elements[0]
        key = state.mapper.get_property_by_column(element.parent).key
        # History before value: an unchanged reference is never loaded, let alone looked up.
        if not (created or state.attrs[key].history.has_changes()):
            continue
        value = getattr(entity, key)
        if value is None:
            continue
        target = _mapped_class(state.mapper.registry.mappers, element.column.table)
        if target is None:
            continue
        target_column = getattr(target, target.__mapper__.get_property_by_column(element.column).key)
        query = select(target_column)
        scoped = apply_row_scope(target, query)
        if scoped is query:
            continue
        # Inside the flush, on its transaction: a target this unit inserted is there to be found,
        # and no autoflush can start while the flush is running.
        found = session.scalars(scoped.where(target_column == value).limit(1)).first()
        if found is None:
            raise ConflictError(
                _REFERENCE_REFUSAL,
                log_context={
                    "reason": "reference_out_of_scope",
                    "reference": f"{table.name}.{element.parent.name}",
                    "target": element.target_fullname,
                },
            )


def _check_flushed_references(session: Session, _flush_context: object) -> None:
    """Hold every row a flush wrote to the reference rule (ADR 0178).

    ``after_flush`` still shows the flush's new and dirty rows and their attribute history,
    and raising here fails the flush and its transaction, as the database's own refusal of a
    missing target would.
    """
    # Judged as a check inside a flush: a vouch authorized one read and never a write, and a
    # session that serves a caller with no reader bound shows the check no owner row.
    with _reading_through(session, flushing=True):
        for entity in tuple(session.new):
            refuse_out_of_scope_references(session, entity, created=True)
        for entity in tuple(session.dirty):
            refuse_out_of_scope_references(session, entity, created=False)


# On the session class every Terp session is, so its subclasses (the request session) are held
# too; a listener on a class reaches every instance of it and of its subclasses.
event.listen(Session, "after_flush", _check_flushed_references)

_mapped_classes: dict[Table, type[SQLModel]] = {}


def _mapped_class(mappers: object, table: Table) -> type[SQLModel] | None:
    """The model class mapped to *table*: the base of an inheritance tree that shares it."""
    cached = _mapped_classes.get(table)
    if cached is not None:
        return cached
    candidates = [mapper for mapper in mappers if mapper.local_table is table]  # type: ignore[attr-defined]
    if not candidates:
        return None
    base = next((mapper for mapper in candidates if mapper.inherits is None), candidates[0])
    _mapped_classes[table] = base.class_
    return base.class_


def _reset_scope_predicates() -> None:
    """Clear all registered predicates (a test seam; capabilities re-register on import).

    **Private, and reachable only through** :mod:`terp.core._internal.registry_resets`
    (ADR 0137). Emptying this list is not a neutral act: it removes the tenant filter
    and every other registered row predicate for the whole process, in one call, with
    no exception and nothing in the log — reads simply start returning rows they used
    to hide. That is the shape of thing the ``no_internal_imports`` rule exists to keep
    out of module code, which is why the public spelling now lives behind it, exactly
    as ``allow_session_writes`` does for the write guard.
    """
    _scope_predicates.clear()


# --------------------------------------------------------------------------- #
# Which SELECTs read a row-scoped table through Core (ADR 0204 decision 6)
# --------------------------------------------------------------------------- #
# The request session's ORM execution hook gives a read this module's row scope for each mapped
# entity the statement reaches. A SELECT that names a scoped table only through Core names no
# entity, so the hook asks for those SELECTs here and refuses the read before it runs.

# What follows from the mapped classes: every mapped table, by Table and by name ("tables"), the
# mappers and their relationships ("mappers", "relationships"), and what each shape of a
# statement reads past its entities ("shapes", ADR 0266). Beside it, which models a condition of a
# row scope names ("criteria", terp.core._class_scope). A new mapper starts another dict, so
# an answer that is being worked out at that moment ends up in the old one. Whether a table
# carries row scope is NOT kept here: a predicate can depend on the context (the owner scope
# needs an actor), so that is asked of the table at every read.
_mapped: dict[str, Any] = {}

#: How many shapes are remembered. At the limit all are forgotten, and each is judged again.
_MOST_SHAPES = 500


@event.listens_for(Mapper, "after_mapper_constructed")
def _forget_mapped_tables(mapper: Mapper[Any], class_: type) -> None:
    global _mapped
    _mapped = {}


def _mapped_tables() -> tuple[dict[Any, list[type]], dict[str, list[type]]]:
    """Each mapped table's models, by the Table itself and by its name, case folded."""
    mapped = _mapped
    if "tables" not in mapped:
        by_table: dict[Any, list[type]] = {}
        by_name: dict[str, list[type]] = {}
        for mapper in default_registry.mappers:
            for table in mapper.tables:
                by_table.setdefault(table, []).append(mapper.class_)
                by_name.setdefault(table.name.casefold(), []).append(mapper.class_)
        mapped["tables"] = by_table, by_name
    return mapped["tables"]


def _models_of(table: Any) -> list[type]:
    """The models mapped onto *table*, or onto any table of its name.

    Matched by name alone, case folded and in any schema: a ``table("NAME")``, a copy of the
    Table in another ``MetaData`` or under its schema's own name reaches the same rows, and a
    database folds an unquoted name. Matching a same-named table in another schema too errs
    toward a refusal, never toward an unscoped read.
    """
    by_table, by_name = _mapped_tables()
    if table in by_table:
        return by_table[table]
    return by_name.get(str(getattr(table, "name", "")).casefold(), [])


def _row_scoped(models: Iterable[type]) -> list[type]:
    """The ones of *models* that carry row scope in the current context."""
    return [model for model in models if apply_row_scope(model, select(model)).whereclause is not None]


def _orm_named_tables(select_: Any) -> set[Any]:
    """The tables *select_* names through a mapped entity, not looking into nested selects."""
    return {table for table, _entity in _named_in(select_.get_children())}


def _named_in(elements: Iterable[Any]) -> set[tuple[Any, Any]]:
    """The tables that *elements* of a SELECT name through a mapped entity, each with that entity."""
    named: set[tuple[Any, Any]] = set()
    pending = [*elements]
    while pending:
        element = pending.pop()
        if isinstance(element, (SelectBase, Subquery, ScalarSelect, Exists, CTE)):
            continue
        entity = getattr(element, "_annotations", {}).get("parententity")
        if entity is not None:
            # An ORM alias names its own selectable, and that of named subclasses is a join.
            if entity.is_aliased_class:
                named.update((table, entity) for table in _from_leaves(entity.selectable))
            else:
                mappers = (entity, *entity.with_polymorphic_mappers)
                named.update((table, entity) for mapper in mappers for table in mapper.tables)
        pending.extend(element.get_children())
    return named


def _at(item: str, place: str | None) -> str:
    return item if place is None else f"{item}, in {place}"


#: What a read reaches past its entities: a refusal's text, or a table's models and the place.
_Past = str | tuple[tuple[type, ...], str | None]


def _unscoped_from(leaf: Any, named: set[Any], place: str | None) -> list[_Past]:
    """What *leaf*, one FROM element of a SELECT, reads that no row scope reaches.

    *named* holds the tables a mapped entity of that SELECT names, and *place* where the
    SELECT stands outside the statement's own clauses, for the refusal to say.
    """
    if "parententity" in getattr(leaf, "_annotations", {}):
        return []  # an ORM entity's own FROM (a joined eager load's alias, say)
    base = leaf
    while isinstance(base, AliasedReturnsRows):
        base = base.element
    if isinstance(base, Select | CompoundSelect | Values | FunctionElement):
        # A nested SELECT is judged on its own, and the rows of a VALUES list and the
        # arguments of a function are walked with the rest of the statement.
        return []
    if isinstance(base, TextualSelect | TextClause):
        return [_at("literal SQL", place)]
    if not isinstance(base, TableClause):
        return [_at(f"a FROM element it does not know ({type(leaf).__name__})", place)]
    if leaf in named:
        return []
    return [(tuple(_models_of(base)), place)]


def _core_only_reads(statement: Any, mappers: Collection[Any] = ()) -> list[str]:
    """What *statement* reads that the row scope cannot reach, each by what it is.

    Only the shapes the session can scope pass; anything else is refused, so a shape nobody
    listed fails closed rather than open. Judged per SELECT, nested ones included: a
    row-scoped table in a SELECT's FROM list must be named by a mapped entity **in that same
    SELECT**, since who writes the table itself reads past the model. A mapped entity elsewhere
    in the statement does not count: a parent's relationship to a child reaches the child's
    mapper without covering a Core join to the child's table. A FROM element is:

    * an ORM entity's own FROM (a joined eager load's alias, say): scoped;
    * a subquery or CTE of a SELECT or a compound of them: judged as its own SELECTs;
    * a table, or any alias or sample of one, through every join and parenthesised group:
      scoped only when an ORM entity or alias of that same SELECT names it, and matched to its
      models by name alone, case folded and in any schema;
    * a ``VALUES`` list, or a function's rows: walked with the rest of the statement;
    * anything else, and literal SQL anywhere in the statement (``text()``, a ``text()``
      subquery, a literal column, a prefix, suffix or hint that is more than a name):
      refused, since the session can neither read nor scope it.

    The same holds wherever the read writes SQL: in a loader option, a ``VALUES`` row, and
    each column property of *mappers* (the mappers the read reaches), whose SQL every load of
    its model carries. An entity named in any of them is scoped there.

    Which tables those are follows from the statement's shape and is remembered by it. Whether
    one is row-scoped is asked here, at every read, in the read's own context.
    """
    found: set[str] = set()
    for past in _reads_past_entities(statement, mappers):
        if isinstance(past, str):
            found.add(past)
        else:
            models, place = past
            found.update(_at(f"{model.__name__} through Core", place) for model in _row_scoped(models))
    return sorted(found)


def _core_read_mappers(statement: Any, mappers: Collection[Any]) -> set[Any]:
    """The mappers of the tables that *statement* reads through Core."""
    past = _reads_past_entities(statement, mappers)
    return {sa_inspect(model) for found in past if isinstance(found, tuple) for model in found[0]}


def _relationships() -> tuple[frozenset[Any], Collection[Any]]:
    """The relationships that all mapped classes have now, and the mappers they are enough for.

    A joined relationship brings its tables into a read that names only another model. Which
    models a read reaches that way hangs on the relationships of other models too, so all of
    them count, as one object while they stay the same. SQLAlchemy makes a model's collection
    anew when the model or a subclass gets another property. Asking for it sets up every mapped
    class, as a read of a model does and a read through Core does not.

    They are those of the classes in SQLModel's registry. That is not enough for a model from
    which a relationship or a subclass leads, in one step or more, to a class of another one.
    """
    mapped = _mapped
    if "mappers" not in mapped:
        mapped["mappers"] = tuple(default_registry.mappers)
    now = frozenset(mapper.relationships for mapper in mapped["mappers"])
    kept, enough_for = mapped.get("relationships", (None, ()))
    if now != kept:
        leads_to = {
            mapper: {*mapper.self_and_descendants, *(relation.mapper for relation in mapper.relationships)}
            for mapper in mapped["mappers"]
        }
        kept, enough_for = now, set(leads_to)
        while outside := {mapper for mapper in enough_for if not leads_to[mapper] <= enough_for}:
            enough_for -= outside
        mapped["relationships"] = kept, enough_for
    return kept, enough_for


def _reads_past_entities(statement: Any, mappers: Collection[Any]) -> frozenset[_Past]:
    """What *statement* reads past its entities, judged once for each shape (ADR 0266).

    The shape is SQLAlchemy's cache key, by which it sends SQL it compiled for an earlier
    statement: same key, same tables. The key names a model and not what the model writes into
    a read, so the SQL of the reached models' column properties and the relationships of all
    models stand beside it.
    A statement whose key is missing, cannot be looked up or can leave something out, or that
    can reach a model of another registry, is judged at every read.
    """
    shapes = _mapped.setdefault("shapes", {})  # taken first: see _mapped
    mapped_sql = frozenset(sql for mapper in mappers for sql in _mapping_sql(mapper))
    key = statement._generate_cache_key()
    shape = None
    if key is not None and all(option._is_has_cache_key for option in statement._with_options):
        relationships, enough_for = _relationships() if mappers else (None, ())
        if all(mapper in enough_for for mapper in mappers):
            shape = key.key, mapped_sql, relationships
    try:
        past = shapes.get(shape)
    except TypeError:  # a type of the app's own can put a list into the key
        shape = past = None
    if past is None:
        sources = [(statement, None), *mapped_sql]
        elements = [found for source, place in sources for found in _elements(source, place)]
        past = _judge(elements)
        if shape is not None and _key_says_everything(statement, [element for element, _at in elements]):
            if len(shapes) >= _MOST_SHAPES:
                shapes.clear()
            shapes[shape] = past
    return past


def _judge(elements: Iterable[tuple[Any, str | None]]) -> frozenset[_Past]:
    """What *elements*, all that a read writes and where it stands, read past its entities."""
    found: set[_Past] = set()
    for element, at in elements:
        if _literal_sql(element):
            found.add(_at("literal SQL", at))
            continue
        if not isinstance(element, Select):
            continue
        named: set[Any] | None = None
        for from_ in element.get_final_froms():
            for leaf in _from_leaves(from_):
                named = _orm_named_tables(element) if named is None else named
                found.update(_unscoped_from(leaf, named, at))
    return frozenset(found)


__all__ = [
    "ScopePredicate",
    "apply_row_scope",
    "refuse_out_of_scope_references",
    "register_scope_predicate",
    "registered_scope_predicates",
]
