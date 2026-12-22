"""Refuse bulk writes that cannot provide a field lock's accepted pre-image."""

from sqlalchemy import Select, event, inspect
from sqlalchemy.sql.dml import UpdateBase
from sqlmodel import Session

from terp.core._commit_validation import commit_validation
from terp.core._lock_history import locked_models
from terp.core.scoping import _elements


class UnauditedWriteError(RuntimeError):
    """A write attempted to bypass the audited service, a programming error."""


def _deny(session: Session) -> None:
    refusal = UnauditedWriteError(
        "Bulk writes cannot enforce a field lock. Save each row through its service."
    )
    commit_validation.refuse_unit(session, refusal)
    raise refusal


def check_table(session, table):
    # Core DML can address the same table without its mapper or through an alias.
    while hasattr(table, "original"):
        table = table.original
    if any(model.__table__.name.casefold() == table.name.casefold() for model in locked_models):
        _deny(session)


@event.listens_for(Session, "do_orm_execute")
def check_statement(state):
    if locked_models:
        for part, _ in _elements(state.statement):
            if isinstance(part, UpdateBase):
                check_table(state.session, part.table)


def check_connection(session, connection):
    # Neither a raw connection nor opaque SQL reveals the target of a future write.
    # Inspect only this exceptional path, so other databases keep their normal access.
    for model in locked_models:
        table = model.__table__
        if inspect(connection).has_table(table.name, schema=table.schema):
            _deny(session)
    return connection


def check_opaque(state):
    if locked_models and not isinstance(state.statement, (Select, UpdateBase)):
        # Route opaque SQL through the guarded connection check before execution.
        state.session._checked_connection()


def check_mapper(session, mapper):
    check_table(session, inspect(mapper).local_table)


def check_objects(session, objects):
    if not locked_models:
        return objects
    rows = list(objects)
    for row in rows:
        check_mapper(session, type(row))
    return rows
