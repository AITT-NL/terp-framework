"""``terp_module_db`` gives a module test its own database, with the tables it asks for.

A module's own tables are named, related ones together. A module that declares a
permission or requires a capability is composed with the capabilities, whose tables a
module author has no reason to know (grants, users, groups); called with no models after
the app is composed, the fixture creates every table the process registered.
"""

from __future__ import annotations

from typing import ClassVar

from sqlalchemy import inspect
from sqlmodel import Field

from terp.core import BaseTable, RowAccess
from terp.core.db import get_engine


class ModuleDbNamed(BaseTable, table=True):
    __tablename__ = "module_db_named"
    row_access: ClassVar[RowAccess] = RowAccess.shared(reason="a fixture table for this test")

    name: str = Field(max_length=50)


class ModuleDbOther(BaseTable, table=True):
    __tablename__ = "module_db_other"
    row_access: ClassVar[RowAccess] = RowAccess.shared(reason="a fixture table for this test")

    name: str = Field(max_length=50)


def test_named_models_create_only_their_tables(terp_module_db) -> None:
    terp_module_db(ModuleDbNamed)
    tables = set(inspect(get_engine()).get_table_names())
    assert "module_db_named" in tables
    assert "module_db_other" not in tables


def test_no_models_create_every_registered_table(terp_module_db) -> None:
    terp_module_db()
    tables = set(inspect(get_engine()).get_table_names())
    assert {"module_db_named", "module_db_other"} <= tables
