"""What a database's refusal says, built from the fields its driver reports (ADR 0253).

The text of a database error is read by whoever prints it: a traceback, a failed job's reason,
a synchronisation's record, a command line. So it is settled once, where SQLAlchemy raises
every driver error, and each of those readers gets the same words: the database's primary
message, which names the rule. :func:`refusal_record` gives a refused write's log context the
same facts as fields.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable
from typing import Final

from sqlalchemy import Engine, event
from sqlalchemy.engine import ExceptionContext
from sqlalchemy.exc import IntegrityError

from terp.core._redaction import REDACTED
from terp.core.personal import withhold_values

#: The classes of SQLSTATE whose detail and hint are about the schema, the statement or the
#: other transactions, never about a row: dependent objects, a deadlock, a wrong statement.
_WHOLE_TEXT_CLASSES: Final[frozenset[str]] = frozenset({"2B", "40", "42"})
#: A value that does not fit its type. Its primary message quotes the value it was given.
_DATA_EXCEPTION: Final[str] = "22"
_QUOTED: Final[re.Pattern[str]] = re.compile(r'".*"', re.DOTALL)

_SQLITE_COLUMNS: Final[re.Pattern[str]] = re.compile(r"(?:UNIQUE|NOT NULL) constraint failed: (\w+\..+)")
_SQLITE_CONSTRAINT: Final[re.Pattern[str]] = re.compile(
    r"CHECK constraint failed: (.+)|UNIQUE constraint failed: index '(.+)'", re.DOTALL
)


def _own_words(error: BaseException) -> str | None:
    """PostgreSQL's primary message for *error*, or ``None`` where the whole text stays."""
    diagnostic = getattr(error, "diag", None)
    state = getattr(diagnostic, "sqlstate", None)
    if state is None or state[:2] in _WHOLE_TEXT_CLASSES:
        return None  # another database's error, a failed connection, or a schema error
    if state.startswith(_DATA_EXCEPTION):
        return _QUOTED.sub(f'"{REDACTED}"', diagnostic.message_primary)
    return diagnostic.message_primary


@event.listens_for(Engine, "handle_error")
def _keep_to_the_rule(context: ExceptionContext) -> None:
    """Give a driver's error, and SQLAlchemy's error around it, the primary message as text."""
    error = context.original_exception
    words = _own_words(error)
    if words is None:
        return
    whole = str(error)
    error.args = (words,)
    if (wrapper := context.sqlalchemy_exception) is not None:
        wrapper.args = tuple(arg.replace(whole, words) for arg in wrapper.args)


def refusal_record(exc: IntegrityError, held: Iterable[str]) -> dict[str, str]:
    """What the 409 for a refused write logs: the rule, the table and the column.

    A field the database does not name is absent. The message is the rule's own words, but a
    trigger's may be the app's, built from the row, so the declared personal values of the rows
    in flight, *held*, are withheld from it (ADR 0190).
    """
    error = exc.orig
    record: dict[str, str | None]
    if (diagnostic := getattr(error, "diag", None)) is not None:
        record = {
            "integrity_error": diagnostic.message_primary,
            "error_code": diagnostic.sqlstate,
            "constraint": diagnostic.constraint_name,
            "table": diagnostic.table_name,
            "column": diagnostic.column_name,
        }
    elif isinstance(error, sqlite3.Error):
        record = _sqlite_record(error)
    else:
        # A driver this framework does not run on: its text has no form to rely on.
        record = {"integrity_error": type(error).__name__}
    found = {key: value for key, value in record.items() if value}
    return {**found, "integrity_error": withhold_values(found["integrity_error"], held)}


def _sqlite_record(error: sqlite3.Error) -> dict[str, str | None]:
    """SQLite reports no fields; its text is the rule, and names the columns or the constraint."""
    text = str(error)
    record: dict[str, str | None] = {"integrity_error": text, "error_code": error.sqlite_errorname}
    if columns := _SQLITE_COLUMNS.fullmatch(text):
        names = [name.split(".", 1) for name in columns[1].split(", ")]
        record |= {"table": names[0][0], "column": ", ".join(name for _, name in names)}
    elif constraint := _SQLITE_CONSTRAINT.fullmatch(text):
        record["constraint"] = constraint[1] or constraint[2]
    return record


__all__ = ["refusal_record"]
