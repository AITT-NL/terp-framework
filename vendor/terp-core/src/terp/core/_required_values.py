"""Refuse a row that leaves a required column empty, at the field, before it is sent (ADR 0253).

A value its column cannot hold is refused here as well (:mod:`terp.core._storable_values`).

The row is judged where the ORM is about to write it: after the service, the declared rules,
the model's own hooks and its relationships have filled what they fill, and also when a query
makes the session flush early. What a row may still leave open is asked of the model, once per
class: a default on insert, a column the framework fills, and a column type that stores
something for ``None``.
"""

from __future__ import annotations

from collections.abc import Container, Iterable

from sqlalchemy import Column, ColumnElement, Connection, Table, event
from sqlalchemy.orm import ColumnProperty, InstanceState, Mapper

from terp.core._service_writes import _MANAGED_INPUT_COLUMNS
from terp.core._storable_values import Check, checks_of, refuse_unstorable
from terp.core.base_models import BaseTable
from terp.core.errors import ErrorDetail, ValidationFailedError


class RequiredValueError(ValidationFailedError):
    """422 — the row would leave a required field empty; ``details`` names each such field."""

    status_code = 422
    code = "required_value"
    default_message = "A required field needs a value."

    def __init__(self, columns: dict[str, Column]) -> None:
        details = [
            ErrorDetail(code=self.code, loc=field, msg=f"{field} needs a value.") for field in columns
        ]
        named = list(columns.values())
        super().__init__(
            " ".join(detail.msg for detail in details),
            log_context={
                "table": ", ".join(dict.fromkeys(column.table.name for column in named)),
                "columns": [column.name for column in named],
            },
            details=details,
        )


def _behind(mapped: ColumnElement) -> Column | None:
    """The column of a table that a mapped column shows; itself, for a class on a table.

    None where that is not one column of a table: an expression, plain SQL, or a union that
    takes the value from two places.
    """
    if len(mapped.base_columns) != 1:
        return None
    [column] = mapped.base_columns
    return column if isinstance(column, Column) and isinstance(column.table, Table) else None


def _required_columns(mapper: Mapper) -> dict[str, Column]:
    """The columns that may not be empty and that the framework does not fill, by field.

    A class may show more than the ORM writes for it. Beside the class's own table, the ORM
    writes a table when the class has its whole key, and a column from one field only.
    """
    shown = {
        column
        for prop in mapper.column_attrs
        for mapped in prop.columns
        for column in mapped.base_columns
    }

    def written(column: Column, prop: ColumnProperty) -> bool:
        table = column.table
        return mapper.get_property_by_column(column) is prop and (
            table is mapper.local_table
            or (len(table.primary_key) > 0 and shown.issuperset(table.primary_key))
        )

    return {
        prop.key: column
        for prop in mapper.column_attrs
        if prop.key not in _MANAGED_INPUT_COLUMNS
        and (column := _behind(prop.columns[0])) is not None
        and not column.nullable
        and written(column, prop)
    }


def _has_default(column: Column) -> bool:
    return (
        column.default is not None
        or column.server_default is not None
        or column is column.table.autoincrement_column
    )


def _stores_nothing(column: Column, connection: Connection) -> bool:
    """Whether *column* sends ``None`` as NULL; a JSON column, for one, stores JSON's own null."""
    process = column.type.dialect_impl(connection.dialect).bind_processor(connection.dialect)
    return process is None or process(None) is None


@event.listens_for(Mapper, "mapper_configured")
def _judge_rows(mapper: Mapper, model: type) -> None:
    """Judge every row of *model*, after the hooks it has when the app first uses a model.

    Those are the hooks that the app's modules add as they are imported. One that is added later
    runs after this check, unless it is added with ``insert=True``.
    """
    if not issubclass(model, BaseTable):
        return
    required = _required_columns(mapper)
    without_default = [
        field for field, column in required.items() if not _has_default(column)
    ]
    # What a column can hold differs from one database to the other.
    checks_on: dict[str, dict[str, Check]] = {}

    def refuse_unfit(values: dict, written: Container[str], connection: Connection) -> None:
        dialect = connection.dialect
        if (checks := checks_on.get(dialect.name)) is None:
            checks = checks_on[dialect.name] = checks_of(mapper, dialect)
        refuse_unstorable(mapper, checks, values, written)

    def refuse_empty(fields: Iterable[str], connection: Connection) -> None:
        empty = {field: required[field] for field in fields if _stores_nothing(required[field], connection)}
        if empty:
            raise RequiredValueError(empty)

    def inserting(_mapper: Mapper, connection: Connection, state: InstanceState) -> None:
        values = state.dict
        if empty := [field for field in without_default if values.get(field) is None]:
            refuse_empty(empty, connection)
        refuse_unfit(values, values, connection)

    def updating(_mapper: Mapper, connection: Connection, state: InstanceState) -> None:
        values = state.dict
        # Only what this write changes: a row stored empty before the field was required
        # can still change its other fields.
        refuse_unfit(values, state.committed_state, connection)
        empty = {
            field
            for field, stored in state.committed_state.items()
            if stored is not None and field in required and values.get(field) is None
        }
        if not empty:
            return
        if state.session.deleted:
            # The ORM empties the keys that point at a row it deletes. That refusal is
            # about the delete, and the database's answer to it is a conflict.
            empty = {field for field in empty if not required[field].foreign_keys}
        refuse_empty([field for field in required if field in empty], connection)

    event.listen(mapper, "before_insert", inserting, raw=True)
    event.listen(mapper, "before_update", updating, raw=True)


__all__ = ["RequiredValueError"]
