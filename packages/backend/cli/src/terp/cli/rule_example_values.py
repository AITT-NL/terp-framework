"""An example's values, typed as the columns of its table hold them."""

from datetime import UTC, date, datetime, time
from decimal import Decimal
from functools import cache
from uuid import UUID

from pydantic import ConfigDict, TypeAdapter
from sqlmodel.sql.sqltypes import AutoString

from terp.core import BaseSchema, Instant, UtcDateTime
from terp.core._rule_invariants import _portable_text
from terp.core._service_writes import _MANAGED_INPUT_COLUMNS
from terp.core.rules import DecimalColumn


def _scalar_kind(column):
    if isinstance(column.type, AutoString):
        return str
    try:
        kind = column.type.python_type
    except NotImplementedError:
        return None
    return (
        kind
        if kind in (str, bool, int, float, Decimal, date, datetime, time, UUID)
        else None
    )


@cache
def _adapter(kind, nullable, request):
    if request and kind is datetime:
        kind = Instant
    return TypeAdapter(
        kind | None if nullable else kind,
        config=ConfigDict(
            allow_inf_nan=False,
            str_strip_whitespace=request
            and BaseSchema.model_config["str_strip_whitespace"],
        ),
    )


def _scalar_value(column, kind, value, request):
    if kind is Decimal and value is not None and not isinstance(value, str):
        raise ValueError("Decimal example fields use strings")
    value = _adapter(kind, column.nullable, request).validate_python(value)
    if value is None:
        return None
    if isinstance(column.type, UtcDateTime) and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    if kind is str:
        length = getattr(column.type, "length", None)
        if not _portable_text(value) or (length is not None and len(value) > length):
            raise ValueError("Example text does not fit the column")
    if (
        kind is Decimal
        and getattr(column.type, "precision", None) is not None
        and column.type.scale is not None
    ):
        decimal = DecimalColumn(
            column.name, column.type.precision, column.type.scale, False
        )
        if decimal.decimal(value) is None:
            raise ValueError("Example decimal does not fit the column")
    return value


def _comparable_values(row, columns, *, request=False):
    values = {}
    for name, value in row.items():
        column = columns[name]
        if (kind := _scalar_kind(column)) is not None:
            values[name] = _scalar_value(column, kind, value, request)
    return values


def _checked_rows(example, editable, columns):
    patch = example["changes"]
    if not patch.keys() <= editable:
        return None
    try:
        return (
            _comparable_values(example.get("before", {}), columns),
            _comparable_values(patch, columns, request=True),
            _comparable_values(example["expected"].get("values", {}), columns),
        )
    except (KeyError, ValueError):
        return None


def _checked_examples(examples, editable, columns, soft_delete):
    return [
        (example, rows)
        for example in examples
        if not (soft_delete and example.get("before", {}).get("deleted_at") is not None)
        if (rows := _checked_rows(example, editable, columns)) is not None
    ]


def _example_columns(table, producers):
    columns = {column.name: column for column in table.columns}
    editable = {
        c.name
        for c in columns.values()
        if not (
            c.primary_key
            or c.computed is not None
            or c.identity is not None
            or c.name in _MANAGED_INPUT_COLUMNS
            or c.name in producers
        )
    }
    return columns, editable
