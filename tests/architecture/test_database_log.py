"""The database server's log is as short as the app's (ADR 0275).

``terp migrate`` sets ``log_error_verbosity`` of the app's database to ``terse``, once, where its
role may. It leaves a value somebody chose, and no migration fails because of it.
"""

from __future__ import annotations

import contextlib
import logging
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.dialects.postgresql.base import PGDialect
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from terp.migrations import (
    OrphanedRevisionsError,
    database_log,
    grant_runtime_role,
    migrate_main,
    orchestrate,
    upgrade,
)

SHORT = "SET log_error_verbosity TO 'terse'"


@contextlib.contextmanager
def _statements(replace: tuple[str, str] | None = None) -> Iterator[list[str]]:
    """Every statement any engine sends; one that starts with ``replace[0]`` goes as ``replace[1]``."""
    seen: list[str] = []

    def record(
        conn: object, cursor: object, statement: str, parameters: object, *rest: object
    ) -> tuple[str, object]:
        seen.append(statement)
        if replace is not None and statement.startswith(replace[0]):
            statement = replace[1]
        return statement, parameters

    event.listen(Engine, "before_cursor_execute", record, retval=True)
    try:
        yield seen
    finally:
        event.remove(Engine, "before_cursor_execute", record)


def _settings(statements: list[str]) -> list[str]:
    """The statements that write a database's setting or say something about a table."""
    return [entry for entry in statements if entry.startswith(("ALTER DATABASE", "COMMENT"))]


def _run(url: str, *statements: str) -> None:
    engine = create_engine(url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    with engine.connect() as connection:
        for statement in statements:
            connection.exec_driver_sql(statement, execution_options={"no_parameters": True})


def _verbosity(url: str) -> str:
    """What a new session on *url* starts with."""
    with create_engine(url, poolclass=NullPool).connect() as connection:
        return str(connection.execute(text("SHOW log_error_verbosity")).scalar())


@contextlib.contextmanager
def _owner(pg_url: str, *also: str) -> Iterator[str]:
    """The URL of a plain role that owns *pg_url*'s database, as on a managed server.

    *also* is run as the server's administrator, with ``{role}`` filled in.
    """
    parts = make_url(pg_url)
    role = f"terp_own_{uuid.uuid4().hex[:10]}"
    _run(
        pg_url,
        f"CREATE ROLE {role} LOGIN PASSWORD 'own-secret'",
        f'ALTER DATABASE "{parts.database}" OWNER TO {role}',
        *(statement.format(role=role) for statement in also),
    )
    try:
        yield parts.set(username=role, password="own-secret").render_as_string(hide_password=False)
    finally:
        _run(
            pg_url,
            f'ALTER DATABASE "{parts.database}" OWNER TO "{parts.username}"',
            f"DROP OWNED BY {role}",
            f"DROP ROLE {role}",
        )


def _notes(caplog: pytest.LogCaptureFixture) -> list[str]:
    said = [r.getMessage() for r in caplog.records if "log_error_verbosity" in r.getMessage()]
    caplog.clear()
    return said


def test_a_migration_makes_the_servers_log_short_before_its_first_revision_and_once(
    terp_pg_url: str, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    with _statements() as first:
        migrate_main(["upgrade", "--database-url", terp_pg_url])
    set_at = [at for at, statement in enumerate(first) if SHORT in statement]
    assert len(set_at) == 1
    assert set_at[0] < min(at for at, one in enumerate(first) if "CREATE TABLE audit_event" in one)
    assert _verbosity(terp_pg_url) == "terse"

    # A role that is no superuser, such as the app's own, starts with it as well.
    with _owner(terp_pg_url) as plain_url:
        assert _verbosity(plain_url) == "terse"

    capsys.readouterr()
    with _statements() as again:
        migrate_main(["upgrade", "--database-url", terp_pg_url])
        migrate_main(["check", "--database-url", terp_pg_url])
        migrate_main(["status", "--database-url", terp_pg_url])
    assert _settings(again) == []
    captured = capsys.readouterr()
    assert "log_error_verbosity" not in captured.out + captured.err
    assert _notes(caplog) == []


def test_a_role_that_may_not_set_it_migrates_all_the_same_and_says_so_once(
    terp_pg_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    database = make_url(terp_pg_url).database
    with _owner(terp_pg_url) as owner_url:
        with _statements() as first:
            applied = upgrade(owner_url)
        assert "audit" in applied
        notes = _notes(caplog)
        assert len(notes) == 1
        assert f"ALTER DATABASE {database} {SHORT}" in notes[0]
        assert not [one for one in first if one.startswith("ALTER DATABASE")]  # it asked first
        assert _verbosity(owner_url) == "default"

        with _statements() as again:
            assert upgrade(owner_url) == applied
        assert _notes(caplog) == []
        assert _settings(again) == []


def test_a_role_an_administrator_gave_the_right_sets_it(
    terp_pg_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    grant = "GRANT SET ON PARAMETER log_error_verbosity TO {role}"
    with _owner(terp_pg_url, grant) as owner_url:
        upgrade(owner_url)
        assert _verbosity(owner_url) == "terse"
        assert _notes(caplog) == []


def test_a_role_that_does_not_own_the_database_is_not_refused_by_the_server(
    terp_pg_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    grants = (
        "GRANT SET ON PARAMETER log_error_verbosity TO {role}",
        "GRANT CREATE ON SCHEMA public TO {role}",
        f'ALTER DATABASE "{make_url(terp_pg_url).database}" OWNER TO CURRENT_USER',
    )
    with _owner(terp_pg_url, *grants) as other_url:
        with _statements() as first:
            upgrade(other_url)
        assert len(_notes(caplog)) == 1
        assert not [one for one in first if one.startswith("ALTER DATABASE")]


def test_the_apps_own_role_is_told_nothing_when_nothing_is_pending(
    terp_pg_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    # A deployment without an owner's connection migrates as the app's role. It can only find
    # that there is nothing to do, and it cannot keep a note either.
    database = make_url(terp_pg_url).database
    back = f'ALTER DATABASE "{database}" OWNER TO CURRENT_USER'
    with _owner(terp_pg_url, back) as runtime_url:
        upgrade(terp_pg_url)
        grant_runtime_role(terp_pg_url, str(make_url(runtime_url).username))
        _run(terp_pg_url, f'ALTER DATABASE "{database}" RESET log_error_verbosity')
        with _statements() as seen:
            assert "audit" in upgrade(runtime_url)
        assert _notes(caplog) == []
        assert _settings(seen) == []


@pytest.mark.parametrize("version", [(14, 0), (17, 0)], ids=["before-15", "from-15"])
def test_a_server_of_any_version_is_asked_what_it_can_answer(
    terp_pg_url: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    version: tuple[int, int],
) -> None:
    # Rights on one parameter came with PostgreSQL 15. Before it only a superuser may set this one.
    monkeypatch.setattr(PGDialect, "_get_server_version_info", lambda self, connection: version)
    with _owner(terp_pg_url) as owner_url:
        with _statements() as seen:
            upgrade(owner_url)
        assert len(_notes(caplog)) == 1
        assert any("has_parameter_privilege" in one for one in seen) is (version >= (15,))
        assert not [one for one in seen if one.startswith("ALTER DATABASE")]  # it asked first
        upgrade(terp_pg_url)
        assert _verbosity(owner_url) == "terse"


def test_a_database_with_any_name_gets_the_setting_and_the_note_once(
    terp_pg_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    # The name needs its quotes, and a driver may read "%b" as the place of a parameter.
    name = f"Terp 50%b {uuid.uuid4().hex[:10]}"
    url = make_url(terp_pg_url).set(database=name).render_as_string(hide_password=False)
    _run(terp_pg_url, f'CREATE DATABASE "{name}"')
    try:
        with _owner(url) as owner_url:
            upgrade(owner_url)
            notes = _notes(caplog)
            assert len(notes) == 1
            assert f'ALTER DATABASE "{name}" {SHORT}' in notes[0]
            upgrade(owner_url)
            assert _notes(caplog) == []
        upgrade(url)
        assert _notes(caplog) == []
        assert _verbosity(url) == "terse"
    finally:
        _run(terp_pg_url, f'DROP DATABASE "{name}" WITH (FORCE)')


@pytest.mark.parametrize("source", ["configuration file", "command line"])
def test_a_value_somebody_chose_for_the_server_stays(
    terp_pg_url: str, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    # Tests that run side by side share the server, so only its answer is changed here.
    found = database_log._FOUND.text.replace("s.source", f"'{source}'")
    monkeypatch.setattr(database_log, "_FOUND", text(found))
    with _statements() as seen:
        upgrade(terp_pg_url)
    assert _settings(seen) == []
    assert _verbosity(terp_pg_url) == "default"


@pytest.mark.parametrize("whose", ["DATABASE", "ROLE"])
@pytest.mark.parametrize("value", ["default", "verbose"])
def test_a_value_somebody_chose_stays_until_it_is_taken_away(
    terp_pg_url: str, whose: str, value: str
) -> None:
    with _owner(terp_pg_url, "ALTER ROLE {role} SUPERUSER") as url:
        parts = make_url(url)
        name = parts.database if whose == "DATABASE" else parts.username
        _run(terp_pg_url, f"ALTER {whose} \"{name}\" SET log_error_verbosity TO '{value}'")
        with _statements() as seen:
            upgrade(url)
        assert _settings(seen) == []
        assert _verbosity(url) == value

        # Without a value, which is also how a database restored into a new one comes back.
        _run(terp_pg_url, f'ALTER {whose} "{name}" RESET log_error_verbosity')
        upgrade(url)
        assert _verbosity(url) == "terse"


def test_a_migration_goes_on_when_the_server_refuses_the_setting(
    terp_pg_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    with _statements(replace=("ALTER DATABASE", "SELECT 1/0")):
        assert "audit" in upgrade(terp_pg_url)
    notes = _notes(caplog)
    assert len(notes) == 1
    assert "DivisionByZero" in notes[0]
    upgrade(terp_pg_url)  # nothing pending, and it is set after all
    assert _verbosity(terp_pg_url) == "terse"


def test_a_database_this_release_refuses_is_left_as_it_is(
    terp_pg_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def outside(*args: object, **kwargs: object) -> None:
        raise OrphanedRevisionsError({"notes": ["x1"]})

    monkeypatch.setattr(orchestrate, "window_of", outside)
    with _statements() as seen, pytest.raises(OrphanedRevisionsError):
        upgrade(terp_pg_url)
    assert _settings(seen) == []


def test_a_sqlite_database_is_not_asked(tmp_path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    with _statements() as seen:
        upgrade(f"sqlite:///{(tmp_path / 'app.db').as_posix()}")
    assert not [statement for statement in seen if "log_error_verbosity" in statement]
    assert _notes(caplog) == []
