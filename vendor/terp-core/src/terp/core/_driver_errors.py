"""What a database's refusal says, built from the fields its driver reports (ADR 0253).

The text of a database error is read by whoever prints it: a traceback, a failed job's reason,
a synchronisation's record, a command line. So it is settled once, where SQLAlchemy raises
every driver error, and each of those readers gets the same words: the database's primary
message, which names the rule, and its detail and hint where those are never a row's.
:func:`refusal_record` gives a refused write's log context the same facts as fields.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable, Mapping
from typing import Final

from sqlalchemy import Engine, event
from sqlalchemy.engine import ExceptionContext
from sqlalchemy.exc import IntegrityError

from terp.core._redaction import REDACTED
from terp.core.personal import withhold_values

#: The classes of SQLSTATE whose detail and hint PostgreSQL never takes from a row: they name
#: what depends on an object, who holds a lock or which setting to raise. In every other class
#: they can repeat the row, as in 23, or their words are an extension's.
_NEVER_A_ROW: Final[frozenset[str]] = frozenset(
    {"0A", "20", "27", "2B", "40", "42", "53", "54", "55", "57", "58"}
)
#: A value that does not fit its type. Its primary message repeats the value it was given.
_DATA_EXCEPTION: Final[str] = "22"
#: A value that breaks a check rule: PostgreSQL's SQLSTATE and SQLite's name for it.
_CHECK_RULE: Final[frozenset[str]] = frozenset({"23514", "SQLITE_CONSTRAINT_CHECK"})
#: A plain word of a message, in any language: letters, and after the name of a type its
#: length, ``varying(80)``. A value stands between marks, or is a number, so it is not one.
_WORD: Final[re.Pattern[str]] = re.compile(r"[^\W\d]+(?:\.[^\W\d]+)*(?:\(\d+\))?[:,]?")

_SQLITE_COLUMNS: Final[re.Pattern[str]] = re.compile(r"(?:UNIQUE|NOT NULL) constraint failed: (\w+\..+)")
_SQLITE_CONSTRAINT: Final[re.Pattern[str]] = re.compile(
    r"CHECK constraint failed: (.+)|UNIQUE constraint failed: index '(.+)'", re.DOTALL
)


def _without_value(message: str) -> str:
    """*message* with all from the first word that is not plain to the last such word replaced."""
    words = message.split()
    others = [place for place, word in enumerate(words) if not _WORD.fullmatch(word)]
    if others:
        words[others[0] : others[-1] + 1] = [REDACTED]
    return " ".join(words)


def _own_words(context: ExceptionContext) -> str | None:
    """What PostgreSQL's error says without a row's values, or ``None`` where its text can stay."""
    diagnostic = getattr(context.original_exception, "diag", None)
    state = getattr(diagnostic, "sqlstate", None)
    if state is None:
        return None  # another database's error, or a failed connection
    if state == "42601" and not diagnostic.statement_position:
        state = _DATA_EXCEPTION  # a search text its type cannot read, not a wrong statement
    kind = state[:2]
    if kind in _NEVER_A_ROW and not (context.parameters or diagnostic.context):
        return None  # beside the message it repeats a line of the statement as the app wrote it
    message = diagnostic.message_primary
    lines = [_without_value(message) if kind == _DATA_EXCEPTION else message]
    # 22003 is a number too large: the detail is the column's precision and scale.
    if diagnostic.message_detail and (kind in _NEVER_A_ROW or state == "22003"):
        lines.append(f"DETAIL:  {diagnostic.message_detail}")
    # 21 is a row met twice: the hint is advice, and the detail can be that row.
    if diagnostic.message_hint and (kind in _NEVER_A_ROW or kind == "21"):
        lines.append(f"HINT:  {diagnostic.message_hint}")
    return "\n".join(lines)


@event.listens_for(Engine, "handle_error")
def _keep_to_the_rule(context: ExceptionContext) -> None:
    """Give a driver's error, and SQLAlchemy's error around it, the database's own words as text."""
    words = _own_words(context)
    if words is None:
        return
    error = context.original_exception
    whole = str(error)
    error.args = (words,)
    if (wrapper := context.sqlalchemy_exception) is not None:
        wrapper.args = tuple(arg.replace(whole, words) for arg in wrapper.args)


def refusal_record(exc: IntegrityError, held: Iterable[str]) -> dict[str, str]:
    """What the 409 for a refused write logs: the rule, the table and the column.

    A field the database does not name is absent, and without a message the kind of the error
    stands for it. The message is the rule's own words, but a trigger's may be the app's, built
    from the row, so the declared personal values of the rows in flight, *held*, are withheld
    from it (ADR 0190).
    """
    error = exc.orig
    record: dict[str, str | None] = {}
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
    # Another driver's text has no form to rely on, so of that error only the kind is recorded.
    message = withhold_values(record.pop("integrity_error", None) or type(error).__name__, held)
    return {"integrity_error": message, **{key: value for key, value in record.items() if value}}


def refusal_sentence(record: Mapping[str, str]) -> str:
    """What the 409 for a refused write tells the caller, by its :func:`refusal_record`."""
    if record.get("error_code") in _CHECK_RULE:
        return "This write breaks a rule the database holds for its values."
    return "This write conflicts with a unique or referential constraint."


def _sqlite_record(error: sqlite3.Error) -> dict[str, str | None]:
    """SQLite reports no fields; its text is the rule, and names the columns or the constraint."""
    text = str(error)
    record: dict[str, str | None] = {
        "integrity_error": text,
        # Only an error that comes from a database has one.
        "error_code": getattr(error, "sqlite_errorname", None),
    }
    if columns := _SQLITE_COLUMNS.fullmatch(text):
        names = [name.split(".", 1) for name in columns[1].split(", ")]
        record |= {"table": names[0][0], "column": ", ".join(name for _, name in names)}
    elif constraint := _SQLITE_CONSTRAINT.fullmatch(text):
        record["constraint"] = constraint[1] or constraint[2]
    return record


__all__ = ["refusal_record", "refusal_sentence"]
