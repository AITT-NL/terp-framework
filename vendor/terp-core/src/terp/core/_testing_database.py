"""Worker-local migration templates and disposable databases for the pytest plugin."""

from __future__ import annotations

import os
import re
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import ExitStack, closing, contextmanager
from functools import cache
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy.engine import Engine, make_url


TERP_POSTGRES_URL_ENV = "TERP_TEST_POSTGRES_URL"
TERP_REQUIRE_POSTGRES_LANE_ENV = "TERP_REQUIRE_POSTGRES_LANE"


def _worker() -> str:
    worker = os.environ.get("PYTEST_XDIST_WORKER", "main")
    if not re.fullmatch(r"[a-zA-Z0-9_]{1,20}", worker):
        raise ValueError("Invalid PYTEST_XDIST_WORKER for a scratch database")
    return worker


def _server() -> str:
    url = os.environ.get(TERP_POSTGRES_URL_ENV)
    if not url:
        reason = (
            f"set {TERP_POSTGRES_URL_ENV} to run the PostgreSQL lane "
            "(it points at a server this test may create scratch databases on)"
        )
        if os.environ.get(TERP_REQUIRE_POSTGRES_LANE_ENV):
            pytest.fail(
                f"{reason}. {TERP_REQUIRE_POSTGRES_LANE_ENV} is set, so this is a failure rather than a skip."
            )
        pytest.skip(reason)
    return url


@contextmanager
def _scratch(
    server: str, *, migrate: bool = False, template: str | None = None
) -> Iterator[str]:
    """Unique per run as well as worker. Never drop a database we failed to create."""
    from terp.core.db import maintenance_engine

    worker = _worker()
    kind = "template" if migrate else "test"
    name = f"terp_{kind}_{worker}_{uuid4().hex[:20]}"
    source = ""
    if template is not None:
        if not re.fullmatch(rf"terp_template_{worker}_[a-f0-9]{{20}}", template):
            raise ValueError("Expected a PostgreSQL template belonging to this worker")
        source = f' TEMPLATE "{template}"'
    admin = maintenance_engine(server)
    try:
        with admin.connect() as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{name}"{source}')
        try:
            yield (
                make_url(server)
                .set(database=name)
                .render_as_string(hide_password=False)
            )
        finally:
            with admin.connect() as connection:
                connection.exec_driver_sql(
                    f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'
                )
    finally:
        admin.dispose()


def _postgres_scratch_database() -> Iterator[str]:
    with _scratch(_server()) as url:
        yield url


@pytest.fixture(scope="session")
def _terp_pg_template():
    # A worker may collect several projects with different conftests. Resolve
    # the callback at the test, then cache its own template until worker exit.
    with ExitStack() as stack:

        @cache
        def prepare(migrate: Callable[[str], object]) -> tuple[str, str]:
            server = _server()
            with ExitStack() as creating:
                url = creating.enter_context(_scratch(server, migrate=True))
                migrate(url)
                stack.enter_context(creating.pop_all())
                return server, str(make_url(url).database)

        yield prepare


@pytest.fixture(scope="session")
def _terp_sqlite_template(tmp_path_factory: pytest.TempPathFactory):
    @cache
    def prepare(migrate: Callable[[str], object]) -> Path:
        path = (
            tmp_path_factory.mktemp("terp-template")
            / f"terp_template_{_worker()}_{uuid4().hex}.db"
        )
        migrate(f"sqlite:///{path}")
        return path

    return prepare


def _sqlite_copy(template: Path, tmp_path: Path) -> str:
    # SQLite's backup API includes committed WAL pages. Never open the source for writing.
    target = tmp_path / "terp-migrated.db"
    with closing(sqlite3.connect(template.as_uri() + "?mode=ro", uri=True)) as src:
        with closing(sqlite3.connect(target)) as dst:
            dst.execute("PRAGMA synchronous=OFF")  # this test's copy: no need to wait for the disk
            src.backup(dst)
    return f"sqlite:///{target}"


@pytest.fixture
def terp_test_db_url(_terp_sqlite_template, terp_migrate, tmp_path: Path) -> str:
    """One migrated SQLite clone per test. Override with terp_migrated_db_url for both dialects."""
    return _sqlite_copy(_terp_sqlite_template(terp_migrate), tmp_path)


@pytest.fixture(params=["sqlite", "postgresql"])
def terp_migrated_db_url(
    request: pytest.FixtureRequest,
    tmp_path: Path,
    terp_migrate,
    _terp_sqlite_template,
    _terp_pg_template,
) -> Iterator[str]:
    """Clone a worker-local migrated template. Keep terp_db_url for testing migrations themselves."""
    if request.param == "sqlite":
        yield _sqlite_copy(_terp_sqlite_template(terp_migrate), tmp_path)
        return
    server, template = _terp_pg_template(terp_migrate)
    with _scratch(server, template=template) as url:
        yield url


@pytest.fixture
def terp_db_engine(terp_test_db_url: str) -> Iterator[Engine]:
    """Bind the normal request session to this test's clone, then dispose before cleanup."""
    from terp.core.db import _isolated_test_engine

    with _isolated_test_engine(terp_test_db_url) as engine:
        yield engine
