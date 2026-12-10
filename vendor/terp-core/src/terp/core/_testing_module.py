"""An isolated database for module tests exercising the real request session."""

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from sqlalchemy import inspect
from sqlmodel import SQLModel

from terp.core import db
from terp.core._internal.engine import _build


@pytest.fixture
def terp_module_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., None]]:
    """Create the supplied models' tables and bind request sessions to this test's SQLite file.

    Pass related models together when a module has foreign keys. Each request still
    goes through get_session, including its write guard and caller-scoped reads.
    """
    engine = _build(f"sqlite:///{tmp_path / 'module.sqlite3'}")
    monkeypatch.setattr(db, "get_engine", lambda: engine)

    def create_tables(*models: type[SQLModel]) -> None:
        SQLModel.metadata.create_all(engine, tables=[inspect(model).local_table for model in models])

    try:
        yield create_tables
    finally:
        engine.dispose()
