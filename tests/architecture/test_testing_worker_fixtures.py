"""Worker-local composition, migrated templates and per-case request isolation."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi import FastAPI
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from terp.core import db


@pytest.fixture(scope="session")
def builds():
    return []


@pytest.fixture(scope="session")
def migrations():
    return {}


@pytest.fixture(scope="session")
def terp_app_factory(builds):
    def build():
        app = FastAPI()
        app.state.example = {"nested": []}
        builds.append(app)
        return app

    return build


@pytest.fixture(scope="session")
def terp_migrate(migrations):
    def migrate(url):
        engine = create_engine(url)
        try:
            assert engine.name not in migrations
            migrations[engine.name] = engine.url.database
            with engine.begin() as conn:
                conn.exec_driver_sql("CREATE TABLE example (value INTEGER)")
                conn.exec_driver_sql("INSERT INTO example VALUES (1)")
        finally:
            engine.dispose()

    return migrate


@pytest.fixture
def terp_test_db_url(terp_migrated_db_url):
    return terp_migrated_db_url


@pytest.mark.parametrize("iteration", range(6))
def test_requests_start_clean_on_each_worker(
    iteration, builds, migrations, terp_app, terp_db_engine, terp_test_db_url
):
    worker = os.environ.get("PYTEST_XDIST_WORKER", "main")
    engine = terp_db_engine
    assert builds == [terp_app]
    assert db.get_engine() is engine
    assert engine.url == make_url(terp_test_db_url)
    source = migrations[engine.name]
    assert Path(source).name.startswith(f"terp_template_{worker}_")
    assert engine.url.database != source
    if engine.name == "postgresql":
        assert engine.url.database.startswith(f"terp_test_{worker}_")

    with engine.begin() as conn:
        assert conn.exec_driver_sql("SELECT value FROM example").scalars().all() == [1]
        conn.exec_driver_sql("INSERT INTO example VALUES (2)")

    assert terp_app.state.example == {"nested": []}
    assert not hasattr(terp_app.state, "leftover")
    assert not terp_app.dependency_overrides
    assert terp_app.middleware_stack is None
    assert "leftover" not in terp_app.openapi()
    terp_app.state.example["nested"].append(iteration)
    terp_app.state.leftover = True
    terp_app.dependency_overrides[db.get_engine] = lambda: None
    terp_app.openapi()["leftover"] = True
    terp_app.middleware_stack = terp_app.build_middleware_stack()


def test_two_projects_on_the_same_worker_have_separate_caches(
    _terp_app_session, _terp_sqlite_template, terp_app_factory, terp_migrate
):
    first_app, _ = _terp_app_session(terp_app_factory)
    second_app, _ = _terp_app_session(FastAPI)
    assert first_app is not second_app
    assert _terp_app_session(terp_app_factory)[0] is first_app
    assert _terp_app_session(FastAPI)[0] is second_app

    def other_migration(url):
        Path(make_url(url).database).touch()

    original = _terp_sqlite_template(terp_migrate)
    other = _terp_sqlite_template(other_migration)
    assert other != original
    assert original.stat().st_size > 0 and other.stat().st_size == 0
    assert _terp_sqlite_template(terp_migrate) == original
