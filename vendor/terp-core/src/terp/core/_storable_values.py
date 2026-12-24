"""Refuse a value its column cannot hold, at the field, before the row is sent (ADR 0265).

A database refuses such a value as well, but its answer names no field and says that the
statement failed. What a column can hold is asked of the database in use: SQLite keeps a whole
number of 64 bits whatever the column is called, and a zero character in a text. PostgreSQL
keeps neither. A column type of the app's own changes the value on its way, so it is not judged.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Container, Mapping
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import (
    ARRAY,
    BigInteger,
    Column,
    Dialect,
    Float,
    Integer,
    Numeric,
    SmallInteger,
    String,
)
from sqlalchemy.types import TypeEngine
from sqlmodel.sql.sqltypes import AutoString

from terp.core._written_columns import places
from terp.core.errors import ErrorDetail, ValidationFailedError

#: What is wrong with a value, as the sentence for whoever sent it, or ``None``.
type Check = Callable[[object], str | None]

_TEXT: Final[str] = (
    "This text holds a character that cannot be stored. Remove it, or type the text again."
)
#: Half of the pair of code units that writes a character such as an emoji. It has no form in
#: UTF-8, in which every text is sent to a database.
_HALF_A_PAIR: Final[re.Pattern[str]] = re.compile("[\\ud800-\\udfff]")


class UnstorableValueError(ValidationFailedError):
    """422 — the database cannot hold a value; ``details`` names the place of each."""

    status_code = 422
    code = "value_not_storable"
    default_message = "A value cannot be stored."

    def __init__(self, wrong: Mapping[str, str], *, log_context: Mapping[str, Any] | None = None) -> None:
        super().__init__(
            " ".join(f"{place}: {why}" if place and why is _TEXT else why for place, why in wrong.items()),
            log_context=log_context,
            details=[ErrorDetail(code=self.code, loc=place, msg=why) for place, why in wrong.items()],
        )


def unstorable_text(place: str) -> UnstorableValueError:
    """The refusal of the text at *place*, which is empty when it has no name."""
    return UnstorableValueError({place: _TEXT})


def _is_encodable(text: str) -> bool:
    return text.isascii() or _HALF_A_PAIR.search(text) is None


def is_storable(text: str) -> bool:
    """Whether every database here keeps *text* as it is."""
    return "\x00" not in text and _is_encodable(text)


def bits_of(kind: Integer) -> int:
    """How many bits a server gives a whole number of this type."""
    return 16 if isinstance(kind, SmallInteger) else 64 if isinstance(kind, BigInteger) else 32


def _text(value: object) -> str | None:
    return _TEXT if isinstance(value, str) and not is_storable(value) else None


def _text_on_sqlite(value: object) -> str | None:
    return _TEXT if isinstance(value, str) and not _is_encodable(value) else None


def _outside(field: str, low: object, high: object) -> str:
    return f"{field} is a number outside {low} to {high}."


def _whole_number(field: str, bits: int) -> Check:
    end = 1 << (bits - 1)
    why = _outside(field, -end, end - 1)
    # An expression the database calculates is no number yet, and True is no amount.
    return lambda value: why if type(value) is int and not -end <= value < end else None


def _amount(field: str, precision: int, scale: int) -> Check:
    # The server rounds to the scale first. From this number on that gives a digit too many. It is
    # written out in digits, and the check only compares: an app may forbid Decimal to round.
    first_refused = Decimal((0, tuple(map(int, str(10 ** (precision + 1) - 5))), -(scale + 1)))
    largest = f"{Decimal((0, (9,) * precision, -scale)):f}"
    why = _outside(field, f"-{largest}", largest)

    def check(value: object) -> str | None:
        if type(value) is float:
            number = Decimal(f"{value:.15g}")  # the digits the server reads of it
        elif type(value) is int or type(value) is Decimal:
            number = Decimal(value)
        else:
            return None
        return why if not number.is_nan() and number.copy_abs() >= first_refused else None

    return check


def _each(of_item: Check) -> Check:
    def check(value: object) -> str | None:
        if not isinstance(value, list | tuple):
            return of_item(value)
        return next((why for item in value if (why := check(item)) is not None), None)

    return check


def _check_of(field: str, declared: TypeEngine[Any], dialect: Dialect) -> Check | None:
    kind = declared.dialect_impl(dialect)
    on_sqlite = dialect.name == "sqlite"
    if isinstance(kind, String | AutoString):
        return _text_on_sqlite if on_sqlite else _text
    if isinstance(kind, Integer):
        return _whole_number(field, 64 if on_sqlite else bits_of(kind))
    if isinstance(kind, Numeric) and kind.precision is not None and not on_sqlite:
        # The driver's type for a floating point number can be a kind of Numeric.
        if not isinstance(declared, Float):
            return _amount(field, kind.precision, kind.scale or 0)
    if isinstance(kind, ARRAY) and (of_item := _check_of(field, kind.item_type, dialect)) is not None:
        return _each(of_item)
    return None


def checks_of(columns: Mapping[str, Column], dialect: Dialect) -> dict[str, Check]:
    """The check of each field in *columns* whose column has a limit on *dialect*."""
    return {
        field: check
        for field, column in columns.items()
        if (check := _check_of(field, column.type, dialect)) is not None
    }


def refuse_unstorable(
    columns: Mapping[str, Column],
    checks: Mapping[str, Check],
    values: Mapping[str, object],
    written: Container[str],
) -> None:
    """Refuse the row when one of the fields in *written* holds what its column cannot."""
    wrong = {
        field: why
        for field, check in checks.items()
        if field in written and (why := check(values.get(field))) is not None
    }
    if wrong:
        raise UnstorableValueError(wrong, log_context=places(columns[field] for field in wrong))


__all__ = [
    "Check",
    "UnstorableValueError",
    "bits_of",
    "checks_of",
    "is_storable",
    "refuse_unstorable",
    "unstorable_text",
]
