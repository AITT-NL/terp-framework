"""An isolated database for module tests exercising the real request session."""

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from sqlalchemy import inspect
from sqlmodel import SQLModel

from terp.core.db import _isolated_test_database


@pytest.fixture
def terp_module_db(tmp_path: Path) -> Iterator[Callable[..., None]]:
    """Create tables and bind request sessions to this test's SQLite file.

    Pass the models a module's routes read and write, related ones together. Called with
    none, it creates every table the process has registered by then, so a test that
    composes the app first gets the capabilities' tables (grants, users, groups) without
    naming them. Each request still goes through get_session, including its write guard
    and caller-scoped reads.
    """
    with _isolated_test_database(tmp_path / "module.sqlite3") as engine:
        def create_tables(*models: type[SQLModel]) -> None:
            tables = [inspect(model).local_table for model in models] if models else None
            SQLModel.metadata.create_all(engine, tables=tables)

        yield create_tables
