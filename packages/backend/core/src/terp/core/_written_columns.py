"""Which column of which table each field of a class is written to.

The checks on a row ask it before the ORM writes the row (ADR 0253, ADR 0265). For an ordinary
class that is its own table. An app can also map a class to a query, an alias or a join.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy import Column, ColumnElement, Table
from sqlalchemy.orm import ColumnProperty, Mapper


def _behind(mapped: ColumnElement) -> Column | None:
    """The column of a table that a mapped column shows; itself, for a class on a table.

    None where that is not one column of a table: an expression, plain SQL, or a union that
    takes the value from two places.
    """
    if len(mapped.base_columns) != 1:
        return None
    [column] = mapped.base_columns
    return column if isinstance(column, Column) and isinstance(column.table, Table) else None


def written_columns(mapper: Mapper) -> dict[str, Column]:
    """The column that the ORM writes each field of *mapper* to.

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
        if (column := _behind(prop.columns[0])) is not None and written(column, prop)
    }


def places(columns: Iterable[Column]) -> dict[str, Any]:
    """The tables and the names of *columns*, for the log."""
    named = list(columns)
    return {
        "table": ", ".join(dict.fromkeys(column.table.name for column in named)),
        "columns": [column.name for column in named],
    }


__all__ = ["places", "written_columns"]
