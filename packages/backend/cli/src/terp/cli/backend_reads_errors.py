"""What went wrong in an app, in one line of its own words, for ``backend-reads`` (ADR 0257).

:func:`own_line` finds the app's own code in a traceback, :func:`described` and :func:`said` put
an error and a refusal into one line, and :func:`beyond_sqlite` tells an app's mistake from
something only the database the app is deployed on can do.
"""

from __future__ import annotations

import json
import pathlib
import re
import traceback
from collections.abc import Iterator
from typing import Any

#: What SQLite says when a statement needs another database, or a second connection writes.
_SQLITE_CANNOT = re.compile(
    r"no such function|no such collation|syntax error|unrecognized token|wrong number of arguments"
    r"|database (table )?is locked|type '\w+' is not supported"
)


#: Where SQLAlchemy turns a value into what SQLite stores, and back.
_DRIVER = ("/sqlalchemy/engine/", "/sqlalchemy/dialects/sqlite/")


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


def beyond_sqlite(error: BaseException | None) -> str:
    """What the scratch database cannot do, or ``""`` where the app is what failed.

    The app runs on PostgreSQL. A missing table or column is a migration somebody forgot there
    too; a function, a lock or a type SQLite lacks says nothing about the app.
    """
    from sqlalchemy.exc import CompileError, DBAPIError

    for link in _chain(error):
        if isinstance(link, CompileError):
            return short(link)
        if isinstance(link, DBAPIError) and _SQLITE_CANNOT.search(str(link.orig)):
            return short(link.orig)
        if isinstance(link, NotImplementedError) and "SQLite" in str(link):
            return short(link)
        if isinstance(link, TypeError | ValueError) and _in_the_driver(link):
            return short(link)
    return ""


def _in_the_driver(error: BaseException) -> bool:
    """Whether a value failed on its way into or out of SQLite, which has no type for a date."""
    raised = traceback.extract_tb(error.__traceback__)[-1:]
    return any(place in frame.filename.replace("\\", "/") for frame in raised for place in _DRIVER)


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


__all__ = ["beyond_sqlite", "described", "own_file", "own_line", "said", "short"]
