"""Refuse bulk writes that cannot provide a field lock's accepted pre-image."""

from sqlalchemy import Select, event, inspect
from sqlalchemy.sql.dml import UpdateBase
from sqlalchemy.sql.selectable import CompoundSelect, SelectStatementGrouping
from sqlmodel import Session

from terp.core._commit_validation import commit_validation
from terp.core._lock_history import locked_models
from terp.core.scoping import _elements


class UnauditedWriteError(RuntimeError):
    """A write attempted to bypass the audited service, a programming error."""


def _deny(session: Session, reason="Bulk writes") -> None:
    refusal = UnauditedWriteError(
        f"{reason} cannot enforce a field lock. Save each row through its service."
    )
    commit_validation.refuse_unit(session, refusal)
    raise refusal


def check_table(session, table):
    # Core DML can address the same table without its mapper or through an alias.
    while hasattr(table, "original"):
        table = table.original
    # Normally SQLAlchemy quotes punctuation, including a literal dot. Only a
    # caller forcing an unquoted name can make it denote a qualified SQL target.
    ambiguous = (
        getattr(table.name, "quote", None) is False and not table.name.isidentifier()
    )
    if ambiguous or any(
        model.__table__.name.casefold() == table.name.casefold()
        for model in locked_models
    ):
        _deny(session)


@event.listens_for(Session, "do_orm_execute")
def check_statement(state):
    if locked_models:
        for part, _ in _elements(state.statement):
            if isinstance(part, UpdateBase):
                check_table(state.session, part.table)


def _connection(session, *args, **kwargs):
    return Session.connection(session, *args, **kwargs)


def same_physical_connection(left: Session, right: Session) -> bool:
    """Let lease coordination compare connections without handing either one out."""
    return (
        _connection(left).connection.driver_connection
        is _connection(right).connection.driver_connection
    )


def check_connection(session, *args, **kwargs):
    connection = _connection(session, *args, **kwargs)
    _check_database(session, connection, "Direct connection access")
    return connection


def _check_database(session, connection, reason):
    # Neither a raw connection nor opaque SQL reveals the target of a future write.
    # Inspect only this exceptional path, so other databases keep their normal access.
    for model in locked_models:
        table = model.__table__
        if inspect(connection).has_table(table.name, schema=table.schema):
            _deny(session, reason)


def _plain_select(statement):
    if isinstance(statement, SelectStatementGrouping):
        return _plain_select(statement.element)
    if isinstance(statement, CompoundSelect):
        return all(_plain_select(part) for part in statement.selects)
    return isinstance(statement, Select)


def check_opaque(state):
    statement = state.statement
    if (
        locked_models
        and not isinstance(statement, UpdateBase)
        and not _plain_select(statement)
    ):
        _check_database(
            state.session, _connection(state.session), "Raw SQL and opaque statements"
        )


def check_mapper(session, mapper):
    if locked_models:
        check_table(session, inspect(mapper).local_table)


def check_objects(session, objects):
    if not locked_models:
        return objects
    rows = list(objects)
    for row in rows:
        check_mapper(session, type(row))
    return rows
