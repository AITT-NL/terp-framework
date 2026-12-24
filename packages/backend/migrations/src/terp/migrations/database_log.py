"""The database server's log is as short as the app's (ADR 0275).

A refused write stands in the app's log as one line with the rule, and the fields the driver
reports beside it (ADR 0253). ``terp migrate upgrade`` gives the server's log the same form for
the app's database, with PostgreSQL's own setting: ``log_error_verbosity`` is ``terse``.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from terp.migrations.window import RECORD_TABLE

_logger = logging.getLogger("terp.migrations")

#: Where the value of this session comes from, whether the role may alter the database, the
#: statement that sets it, whether the role may leave a note, and the note a run before this one
#: left. PostgreSQL writes the statement, so it quotes the database's name.
_FOUND = text(
    "SELECT s.source, pg_has_role(d.datdba, 'USAGE'),"
    " format('ALTER DATABASE %I SET log_error_verbosity TO %L', d.datname, 'terse'),"
    " pg_has_role(r.relowner, 'USAGE'), obj_description(r.oid, 'pg_class')"
    " FROM pg_settings s JOIN pg_database d ON d.datname = current_database()"
    " JOIN pg_class r ON r.oid = to_regclass(:record)"
    " WHERE s.name = 'log_error_verbosity'"
)

#: Rights on one parameter came with PostgreSQL 15. Before it, only a superuser may set this one.
_MAY_SET = text("SELECT has_parameter_privilege('log_error_verbosity', 'SET')")
_MAY_SET_BEFORE_15 = text("SELECT current_setting('is_superuser') = 'on'")

#: The driver gets a finished statement as it is, so a percent sign in a name is only that.
_FINISHED = {"no_parameters": True}


def shorten_database_log(database_url: str) -> None:
    """Set ``log_error_verbosity`` of the app's database to ``terse``, if nobody chose a value.

    PostgreSQL says where the value of a session comes from. Only ``default`` means that nobody
    chose one: not for the database, not for this role, not for the server. Any other source is
    left alone, so the value this sets is not set again, and one an operator sets stays.

    A role that may not set it is told once what an administrator can run. The note is kept as
    the comment of the migration record's table, and is said again only when it changes. A role
    that does not own that table cannot keep the note, so it is told nothing, rather than the same
    at every migration. An error is logged and the migration goes on: nothing else depends on this
    setting.
    """
    if make_url(database_url).get_backend_name() != "postgresql":
        return
    engine = create_engine(
        database_url, hide_parameters=True, poolclass=NullPool, isolation_level="AUTOCOMMIT"
    )
    try:
        with engine.connect() as connection:
            _shorten(connection)
    except DBAPIError as exc:
        _logger.warning(
            "log_error_verbosity of the database could not be set (%s); the migration goes on, "
            "and the next one tries again (ADR 0275)",
            type(exc.orig).__name__,
        )
    finally:
        engine.dispose()


def _shorten(connection: Any) -> None:
    record = f"public.{RECORD_TABLE}"
    source, owns, statement, may_note, said = connection.execute(
        _FOUND, {"record": record}
    ).one()
    if source != "default":
        return
    asked = _MAY_SET if connection.dialect.server_version_info >= (15,) else _MAY_SET_BEFORE_15
    if owns and connection.execute(asked).scalar():
        connection.exec_driver_sql(statement, execution_options=_FINISHED)
        return
    note = (
        "The role that runs terp migrate may not set log_error_verbosity for this database, so "
        "the server's log keeps its long form. Nothing depends on it. For a log as short as the "
        f"app's, an administrator can run {statement}, or set the parameter for the whole "
        "server. This is said once (ADR 0275)."
    )
    if may_note and note != said:
        _logger.warning(note)
        quoted = note.replace("'", "''")
        connection.exec_driver_sql(
            f"COMMENT ON TABLE {record} IS '{quoted}'", execution_options=_FINISHED
        )


__all__ = ["shorten_database_log"]
