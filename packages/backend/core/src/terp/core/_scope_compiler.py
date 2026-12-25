"""The row scope, written where SQLAlchemy writes out each SELECT (ADR 0204 decision 6).

The request session gives each read one option, :class:`~terp.core._statement_sql.RowScope`: the
criterion of every row-scoped table that the read can reach. This module is the other half. It
gives the engine's dialect a compiler that, for each table in the FROM list of each SELECT, writes
that criterion into the same SELECT. The FROM list is the one that is sent: after correlation, with
what SQLAlchemy loads eagerly in it. So it does not matter where a statement names a model, and
there is nothing to know about the places where a version of SQLAlchemy looks for one. Only when
two models are mapped to one table is the SELECT asked which of them it names: each has its own rules.

A criterion stands in the WHERE, or in the ON of the outer join that can leave its table empty: in
the WHERE it would drop the rows that have no counterpart. A full join has no such place, so a read
with a row-scoped table in one is refused.

SQL that the session does not find in a statement, such as what a column type writes around its
column, is judged in ``construct_params``: that check rests on SQLAlchemy asking for the values of a
statement each time it sends it.

A statement without the option, such as every one of a plain ``Session`` on the same engine, comes
out as SQLAlchemy writes it.
"""

from __future__ import annotations

from functools import cache
from typing import Any

import sqlalchemy
from sqlalchemy import Boolean, Select, and_, column, exists, func, select, table
from sqlalchemy.engine import Dialect
from sqlalchemy.sql import operators
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.sql.expression import TableClause
from sqlalchemy.sql.selectable import AliasedReturnsRows, FromClause, FromGrouping, Join, SelectState
from sqlalchemy.sql.util import ClauseAdapter

from terp.core._class_scope import _judged_tables, _own_joins, _root
from terp.core._statement_sql import RowScope, _from_leaves
from terp.core.row_access import _reading_as
from terp.core.scoping import (
    UNSCOPED_READ_REMEDY,
    UnscopedReadError,
    _models_of,
    _named_in,
    _row_scoped,
)


class _Criterion(ColumnElement[bool]):
    """One criterion of a :class:`RowScope`, in the SELECT it is written into."""

    __visit_name__ = "row_scope_criterion"
    inherit_cache = False  # made while SQL is written, so never part of a key
    type = Boolean()

    def __init__(self, table: Any, written: ColumnElement[bool]) -> None:
        self.table = table
        self.written = written

    def self_group(self, against: Any = None) -> _Criterion:
        """Itself: what it writes is grouped there, and a dialect that knows no Boolean adds nothing."""
        return self


def _names(leaf: FromClause) -> list[Any]:
    """*leaf*, a FROM element, and what it is an alias or a sample of.

    Look one up by its hash, in a set or a dict: the ``==`` of a function in the FROM makes SQL.
    """
    names: list[Any] = [leaf]
    while isinstance(names[-1], AliasedReturnsRows):
        names.append(names[-1].element)
    return names


class _WritesRowScope:
    """Mixed into a dialect's own compiler: writes the row scope into each SELECT."""

    statement: Any
    stack: list[Any]
    process: Any
    _being_written: tuple[Any, ...] = ()
    _nobody_judged: tuple[type, ...] = ()

    def visit_row_scope_criterion(self, criterion: _Criterion, **kw: Any) -> str:
        """Write *criterion*. A SELECT inside it reads the same table without a criterion for it."""
        around = self._being_written
        self._being_written = (*around, criterion.table)
        try:
            return self.process(criterion.written.self_group(against=operators.and_), **kw)
        finally:
            self._being_written = around

    def _compose_select_body(
        self, text: str, select_: Select[Any], compile_state: Any, columns: Any, froms: Any, *rest: Any
    ) -> str:
        options = getattr(self.statement, "_with_options", ())
        scopes = [option for option in options if isinstance(option, RowScope)]
        if scopes:
            for from_ in froms:
                self._refuse_what_has_no_scope(from_, scopes)
            read = [self._scoped(from_, scopes) for from_ in froms]
            froms = [from_ for from_, _criteria in read]
            select_ = select_.where(*(criterion for _from, criteria in read for criterion in criteria))
        dialects_own: Any = super()
        return dialects_own._compose_select_body(text, select_, compile_state, columns, froms, *rest)

    def _scoped(self, from_: Any, scopes: list[RowScope]) -> tuple[Any, list[_Criterion]]:
        """*from_* with the criteria that belong in its outer joins, and the ones that belong above it."""
        if isinstance(from_, FromGrouping):
            inside, above = self._scoped(from_.element, scopes)
            return (from_ if inside is from_.element else inside), above
        if not isinstance(from_, Join):
            return from_, self._criteria(from_, scopes)
        whole = _own_joins(mapper for scope in scopes for mapper in scope.reached).get(from_)
        if whole is not None:  # the tables of one model: its criterion there says it for the others
            return from_, self._criteria(whole, scopes)
        left, above = self._scoped(from_.left, scopes)
        right, of_right = self._scoped(from_.right, scopes)
        if from_.full and (above or of_right):
            raise UnscopedReadError(
                "A read joins a row-scoped table with a full join, where the row scope has no place: "
                "either side can be empty. Read the two sides apart, or join subqueries of the models."
            )
        on = of_right if from_.isouter else []
        if on or left is not from_.left or right is not from_.right:
            from_ = Join(left, right, and_(from_.onclause, *on), isouter=from_.isouter, full=from_.full)
        return from_, above if from_.isouter else above + of_right

    def _is_spared(self, leaf: Any, scopes: list[RowScope]) -> bool:
        """Whether *leaf* is the row that a refresh reads, whatever its scope."""
        return len(self.stack) == 1 and any(leaf in {*scope.spared} for scope in scopes)

    def _refuse_what_has_no_scope(self, from_: Any, scopes: list[RowScope]) -> None:
        """Refuse *from_* when it reads a table, or the tables of a join, that has a refusal for a scope."""
        read = {_names(leaf)[-1] for leaf in _from_leaves(from_) if not self._is_spared(leaf, scopes)}
        for table_, refusal in (pair for scope in scopes for pair in scope.refusals):
            if read.issuperset(_from_leaves(table_)):
                raise UnscopedReadError(refusal)

    def _criteria(self, leaf: Any, scopes: list[RowScope]) -> list[_Criterion]:
        """The criteria for *leaf*, one FROM element that is no join."""
        if self._is_spared(leaf, scopes):
            return []
        names = _names(leaf)
        sources = [
            rule
            for scope in scopes
            for rule in zip(scope.tables, scope.criteria, scope.models, strict=True)
            if rule[0] in {*names}
        ]
        if not sources:
            self._note_a_table_nobody_judged(names[-1], scopes)
            return []
        reached = {mapper for scope in scopes for mapper in scope.reached if not {*names}.isdisjoint(mapper.tables)}
        models = {model for _of, _criterion, model in sources} | {_root(mapper) for mapper in reached}
        if len(models) > 1:
            models = self._read_through(leaf, models)
        return [
            _Criterion(of, criterion if len(names) == 1 else ClauseAdapter(leaf).traverse(criterion))
            for of, criterion, model in sources
            if model in models and of not in {*self._being_written}
        ]

    def _read_through(self, leaf: Any, models: set[Any]) -> set[Any]:
        """The ones of *models*, which are mapped to one table, that this SELECT names for *leaf*.

        SQLAlchemy says it on *leaf* for what it joins itself, and the SELECT says it as the app wrote
        it. With a limit and a joined eager load, SQLAlchemy puts a SELECT of its own inside the app's,
        and then the app's says it.
        """
        state = self.stack[-1]["compile_state"]
        around = self.stack[-2]["compile_state"] if len(self.stack) > 1 else None
        if isinstance(around, SelectState) and type(around) is not SelectState:  # one of the ORM
            inner = around.compound_eager_adapter
            if inner is not None and inner.selectable.element is state.statement:
                state = around
        # The ORM writes a SELECT anew, without the models in it, and keeps the one it was given.
        select_ = state.statement if type(state) is SelectState else state.select_statement
        named = _named_in((*select_.get_children(), *select_._from_obj))
        entities = [entity for table_, entity in named if table_ in {leaf}]
        entities.append(leaf._annotations.get("parententity"))
        through = models.intersection(_root(entity.mapper) for entity in entities if entity is not None)
        if not through:
            *others, last = sorted(model.class_.__name__ for model in models)
            raise UnscopedReadError(
                f"{', '.join(others)} and {last} are mapped to one table and have row scopes of their own, and "
                "a SELECT of this read does not say which of them it reads. Name the class in that SELECT: use its "
                "attributes and not the Core table, or add select_from() with the class."
            )
        return through

    def _note_a_table_nobody_judged(self, base: Any, scopes: list[RowScope]) -> None:
        """Note the models of *base*, a table, when the session did not see that the read reaches it.

        The session walks a statement before it runs, and refuses a Core read then. SQL that it cannot
        find there, such as what a column type writes around its column, turns up here.
        """
        judged = _judged_tables(mapper for scope in scopes for mapper in scope.reached)
        if isinstance(base, TableClause) and base not in judged:
            self._nobody_judged += tuple(_models_of(base))

    def construct_params(self, *args: Any, **kw: Any) -> Any:
        """The values the SQL is sent with. SQLAlchemy asks for them each time, also for SQL that it kept.

        So this is where a table that nobody judged is refused: whether it is row-scoped depends on
        who reads, and SQL that was compiled for one reader is sent for the next.
        """
        if self._nobody_judged:
            scopes = [option for option in self.statement._with_options if isinstance(option, RowScope)]
            with _reading_as(scopes[-1].read):
                unscoped = _row_scoped(self._nobody_judged)
            if unscoped:
                raise UnscopedReadError(
                    f"A read reaches what the request session cannot scope: {unscoped[0].__name__} through "
                    "Core, or in SQL that the statement does not show, such as what a column type writes. "
                    f"{UNSCOPED_READ_REMEDY}"
                )
        dialects_own: Any = super()
        return dialects_own.construct_params(*args, **kw)


@cache
def _scoping(compiler: type) -> type:
    """*compiler*, a dialect's own, with the row scope written into each SELECT."""
    return type(compiler.__name__, (_WritesRowScope, compiler), {})


#: The compilers that were seen to write a criterion.
_proven: set[type] = set()


def _prove(compiler: Any, dialect: Dialect) -> None:
    """Refuse to read with *compiler* unless it writes the criterion of a nested SELECT.

    The method that this module extends is not a public one. If a version of SQLAlchemy no longer
    calls it, or calls it with something else, a read must not go out without its scope.
    """
    probe = table("probe", column("id"))
    nested = exists().where(func.abs(probe.c.id) > 0)
    try:
        written = str(compiler(dialect, select(nested).options(RowScope([(probe, probe.c.id < 1, None)]))))
    except Exception as changed:
        written, cause = "", changed
    else:
        cause = None
    if written.count("<") != 1:
        raise UnscopedReadError(
            f"The request session cannot write its row scope with SQLAlchemy {sqlalchemy.__version__} "
            f"and the dialect {dialect.name!r}: it writes a SELECT in another way than Terp knows. "
            "Install a version of SQLAlchemy that this version of Terp was tested with."
        ) from cause
    _proven.add(compiler)


def write_row_scope(dialect: Dialect) -> None:
    """Let *dialect* write the row scope that a statement carries.

    The dialect is shared by all sessions of its engine, and by threads. Each of them would put the
    same class there, and it changes nothing for a statement without a :class:`RowScope`.
    """
    compiler: Any = dialect.statement_compiler
    if compiler in _proven:
        return
    if not issubclass(compiler, _WritesRowScope):
        compiler = _scoping(compiler)
    _prove(compiler, dialect)
    dialect.statement_compiler = compiler

