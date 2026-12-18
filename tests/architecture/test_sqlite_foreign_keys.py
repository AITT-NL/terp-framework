"""Terp's SQLite connections enforce references in requests and in module tests."""

from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError

from terp.core.db import get_engine


def test_references_survive_a_change_of_connection(terp_module_db) -> None:
    engine = get_engine()
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE parent (id INTEGER PRIMARY KEY)")
        conn.exec_driver_sql("CREATE TABLE child (parent_id INTEGER REFERENCES parent(id) ON DELETE RESTRICT)")
        conn.exec_driver_sql("INSERT INTO parent VALUES (1)")
        conn.exec_driver_sql("INSERT INTO child VALUES (1)")
        with pytest.raises(IntegrityError):
            conn.exec_driver_sql("INSERT INTO child VALUES (2)")

    # SQLite's switch belongs to a connection. A fresh one must enforce the same rule.
    engine.dispose()
    with engine.begin() as conn, pytest.raises(IntegrityError):
        conn.exec_driver_sql("DELETE FROM parent WHERE id = 1")
