"""Refuse bulk DML that cannot provide an accepted pre-image for a field lock."""

from sqlalchemy import event, inspect
from sqlalchemy.sql.dml import UpdateBase
from sqlalchemy.sql.elements import TextClause
from sqlmodel import Session

from terp.core._lock_history import locked_models
from terp.core.scoping import _elements


def _deny(session):
    from terp.core._commit_validation import commit_validation
    from terp.core._internal.session_guard import UnauditedWriteError

    refusal = UnauditedWriteError("Bulk writes cannot enforce a field lock. Save each row through its service.")
    commit_validation.refuse_unit(session, refusal)
    raise refusal


def check_table(session, table):
    # Core DML can address the same table without its ORM mapper, including by alias.
    target = getattr(table, "original", table)
    if any(model.__table__.name == target.name for model in locked_models):
        _deny(session)


@event.listens_for(Session, "do_orm_execute")
def check_statement(state):
    if not locked_models:
        return
    if isinstance(state.statement, TextClause):
        from terp.core._internal.session_guard import WriteGuardedSession

        if isinstance(state.session, WriteGuardedSession):
            _deny(state.session)
        return
    for part, _ in _elements(state.statement):
        if isinstance(part, UpdateBase):
            check_table(state.session, part.table)


def check_mapper(session, mapper):
    check_table(session, inspect(mapper).local_table)


def check_objects(session, objects):
    rows = list(objects)
    for row in rows:
        check_mapper(session, type(row))
    return rows
