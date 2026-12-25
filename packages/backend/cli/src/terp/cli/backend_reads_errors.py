"""What went wrong in an app, in one line of its own words, for ``backend-reads`` (ADR 0257).

:func:`own_line` finds the app's own code in a traceback, :func:`described` and :func:`said` put
an error and a refusal into one line, and :func:`beyond_sqlite` tells an app's mistake from
something only the database the app is deployed on can do. :func:`type_functions` makes such
cases fewer. :func:`missing_here` tells a mistake from something this machine lacks, and
:func:`excuse` puts these together.
"""

from __future__ import annotations

import errno
import json
import pathlib
import re
import traceback
from collections.abc import Iterator, Sequence
from typing import Any

#: What SQLite says when a statement needs another database, or a second connection writes.
_SQLITE_CANNOT = re.compile(
    r"no such function|no such collation|syntax error|unrecognized token|wrong number of arguments"
    r"|aggregates must have exactly one argument|row value misused"
    r"|database (table )?is locked|type '[\w.]+' is not supported|no such table: \w+\.\w"
    r"|no such column: (current_user|session_user|localtime|localtimestamp|date|timestamp|interval|ctid|xmin)$"
)

#: What Python says of a moment without its zone, or a date or an id that is still text: SQLite
#: has no type for them, and a column or a statement of the app's own may read them as they are.
_SQLITE_VALUE = re.compile(
    r"offset-naive and offset-aware|'str' and 'datetime\.|'datetime\.\w+' and 'str'"
    r"|'str' object has no attribute "
    r"'(date|day|hex|hour|isoformat|month|strftime|time|timestamp|total_seconds|tzinfo|weekday|year)'"
)

#: The functions that give what they are given. SQLAlchemy knows it of max, min, sum and coalesce.
_SAME_TYPE = ("abs", "ceil", "first_value", "floor", "lag", "last_value", "lead", "nullif", "round")

#: Errors in the app's own code, whichever database their words name.
_CODE_ERRORS = (AttributeError, ImportError, NameError)

#: Where SQLAlchemy turns a value into what SQLite stores, and back. ``cyextension`` is of 2.0.
_DRIVER = ("/sqlalchemy/engine/", "/sqlalchemy/cyextension/", "/sqlalchemy/dialects/sqlite/")


def type_functions() -> None:
    """Give SQL functions the type PostgreSQL gives them, in the process that opens the app's reads.

    SQLite answers ``func.date`` with a text and ``func.avg`` with a float. Where the statement
    says what they are, SQLAlchemy reads a date and an exact number, as the app does when it is
    deployed. An average over a float stays a float, there as here.
    """
    from sqlalchemy import Date, Float, Numeric
    from sqlalchemy.sql.functions import GenericFunction, ReturnTypeFromArgs

    class avg(ReturnTypeFromArgs):
        inherit_cache = True

        def __init__(self, *args: Any, **options: Any) -> None:
            super().__init__(*args, **options)
            if "type_" not in options and not isinstance(getattr(self.type, "impl", self.type), Float):
                self.type = Numeric()

    type("date", (GenericFunction,), {"type": Date(), "inherit_cache": True})
    for name in _SAME_TYPE:
        type(name, (ReturnTypeFromArgs,), {"inherit_cache": True})


def _chain(error: BaseException | None) -> Iterator[BaseException]:
    seen: set[int] = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        yield error
        error = error.__cause__ or error.__context__


def own_file(file: str, root: pathlib.Path) -> str | None:
    """*file* from the project root, or ``None`` for one that is not the app's own."""
    try:
        path = pathlib.Path(file).resolve().relative_to(root)
    except (OSError, ValueError):
        return None
    # Not what is installed inside the project, nor code with no file: "<string>", "<frozen os>".
    installed = any(part.startswith((".", "<")) or part == "site-packages" for part in path.parts)
    return None if installed else path.as_posix()


def own_line(error: BaseException, root: pathlib.Path) -> str:
    """The line of the app's own code the error came through last, as ``file:line: source``."""
    for link in _chain(error):
        for frame in reversed(traceback.extract_tb(link.__traceback__)):
            if (path := own_file(frame.filename, root)) is not None:
                return f"{path}:{frame.lineno}: {frame.line}"
    return ""


def beyond_sqlite(error: BaseException | None, root: pathlib.Path) -> str:
    """What the scratch database cannot do for the app at *root*, or ``""`` where the app failed.

    The app runs on PostgreSQL. A missing table or column is a migration somebody forgot there
    too; a function, a lock or a type SQLite lacks says nothing about the app. What the database
    itself said decides, and not an error of the app's own that repeats its words.
    """
    from sqlalchemy.exc import CompileError, DBAPIError

    refused = any(isinstance(link, DBAPIError) for link in _chain(error))
    for link in _chain(error):
        if isinstance(link, DBAPIError):
            if _SQLITE_CANNOT.search(str(link.orig)) or _made_elsewhere(link, root):
                return short(link.orig)
        elif (
            (isinstance(link, CompileError) and not str(link).startswith("Unconsumed column names"))
            or (isinstance(link, TypeError | ValueError) and _raised_in(link, *_DRIVER))
            or (isinstance(link, TypeError | AttributeError) and _SQLITE_VALUE.search(str(link)))
            or (not refused and _names_a_database(link))
        ):
            return short(link)
        elif _lacks_only_a_zone(link):
            return described(link)
    return ""


def _names_a_database(error: BaseException) -> bool:
    return bool(re.search("sqlite|postgres", str(error), re.IGNORECASE)) and not isinstance(error, _CODE_ERRORS)


def _made_elsewhere(error: Any, root: pathlib.Path) -> bool:
    """Whether PostgreSQL has what SQLite misses: a function that gives rows, or something that a
    migration of the app's own makes after it asked which database it runs on."""
    found = re.search(r"(?:no such (?:table|column):|has no column named) ([\w.]+)", str(error.orig))
    if found is None:
        return False
    name = re.compile(rf"\b{found[1].rpartition('.')[2]}\b")
    # It stands where a table is read, never behind INSERT INTO.
    if re.search(rf"(\b(from|join|lateral)|,)\s+{name.pattern}\(", error.statement or "", re.IGNORECASE):
        return True
    migrations = map(_text, root.glob("app/**/migrations/**/*.py"))
    return any("dialect" in text and name.search(text) for text in migrations)


def _text(file: pathlib.Path) -> str:
    return file.read_text(encoding="utf-8", errors="replace")


def _lacks_only_a_zone(error: BaseException) -> bool:
    from fastapi.exceptions import ResponseValidationError
    from pydantic import ValidationError

    if not isinstance(error, ResponseValidationError | ValidationError):
        return False
    return all(problem["type"] == "timezone_aware" for problem in error.errors())


def no_room(error: BaseException | None) -> str:
    """What was said where the disk of this machine is full."""
    from sqlalchemy.exc import DBAPIError

    for link in _chain(error):
        said_so = isinstance(link, DBAPIError) and re.search("disk I/O error|disk is full", str(link.orig))
        if said_so or (isinstance(link, OSError) and link.errno == errno.ENOSPC):
            return f"this machine has no room left: {short(getattr(link, 'orig', link))}"
    return ""


def missing_here(error: BaseException | None) -> str:
    """What this machine lacks and the app's own may have: room, a variable, a program, a library."""
    if full := no_room(error):
        return full
    for link in _chain(error):
        if isinstance(link, KeyError) and _raised_in(link, "<frozen os>", "/os.py"):
            return f"the variable {link.args[0]} is not set"
        if type(link).__module__.startswith("pydantic_core") and _raised_in(link, "/pydantic_settings/", last=2):
            return short(link)
        if isinstance(link, FileNotFoundError) and _raised_in(link, "/subprocess.py"):
            return f"there is no program {link.filename}"
        if isinstance(link, OSError) and _raised_in(link, "/ctypes/", "/cffi/"):
            return short(link)
    return ""


def excuse(error: BaseException | None, hosts: Sequence[str], root: pathlib.Path) -> str:
    """Why an answer that failed says nothing about the app, or ``""`` where the app failed."""
    if hosts:
        return f"it calls {hosts[0]}, and this check opens no connection"
    if reason := beyond_sqlite(error, root):
        return f"SQLite, the database this check runs on, cannot do this: {reason}"
    if lacks := missing_here(error):
        return f"this machine lacks what it uses: {lacks}"
    return ""


def _raised_in(error: BaseException, *places: str, last: int = 1) -> bool:
    """Whether one of the *last* frames of *error* is in one of *places*."""
    raised = traceback.extract_tb(error.__traceback__)[-last:]
    return any(place in frame.filename.replace("\\", "/") for frame in raised for place in places)


def short(value: object, most: int = 300) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= most else f"{text[:most]}..."


def _fields(problems: Any) -> str:
    """Each problem as ``field: what is wrong``, from pydantic's list or the error envelope's."""
    lines = []
    for problem in problems[:5]:
        place = problem.get("loc") or ()
        parts = place if isinstance(place, list | tuple) else (place,)
        field = ".".join(str(part) for part in parts if part not in ("body", "response"))
        lines.append(f"{field}: {problem.get('msg')}" if field else str(problem.get("msg")))
    return short("; ".join(lines))


def described(error: BaseException, most: int = 300) -> str:
    """The error in one line. A value that does not fit its schema names each field."""
    from fastapi.exceptions import ResponseValidationError
    from pydantic import ValidationError

    if isinstance(error, ResponseValidationError):
        return f"the answer does not fit its response model: {_fields(error.errors())}"
    if isinstance(error, ValidationError):
        return f"ValidationError for {error.title}: {_fields(error.errors())}"
    return f"{type(error).__name__}: {short(error, most)}"


def said(status: int | None, body: bytes) -> str:
    """The refusal in the app's own words, each field named where the answer names it."""
    try:
        told = json.loads(body)
        words = told.get("details") or told["detail"]
        if isinstance(words, list):
            words = _fields(words)
    except (AttributeError, KeyError, TypeError, ValueError):  # not the envelope: its status is what it says
        return str(status)
    return f"{status} {short(words, 200)}"


__all__ = [
    "beyond_sqlite", "described", "missing_here", "no_room", "own_file", "own_line", "said", "short", "type_functions",
]
