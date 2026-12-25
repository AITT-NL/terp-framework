"""`terp migrate upgrade` records how long the app says its audit log is kept (ADR 0268)."""

from __future__ import annotations

import pathlib
import sys
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine, MetaData, Table, create_engine, event, select
from sqlalchemy.pool import NullPool

from terp.capabilities.audit import persist_audit
from terp.cli import main
from terp.core import AuditAction, AuditPolicy, AuditRecord
from terp.core._internal.session_guard import WriteGuardedSession, enter_write_unit
from terp.migrations import MigrationError
from tests.architecture.audit_retention_fixtures import (
    add_rows,
    has_retention_table,
    left,
    migrated,
    record,
    runtime_role,
    write,
)

_PLANE = "from terp.core import AuditPolicy, ControlPlane\n\ncontrol_plane = ControlPlane(audit={audit})\n"

#: The line over the last statement of the script.
_END = "-- terp migrate: how long the audit log is kept"

Migrate = Callable[..., tuple[str, str]]


@pytest.fixture
def own_modules() -> Iterator[None]:
    """The process finds no `control_plane` but this test's own, and forgets it afterwards."""

    def ours() -> dict[str, object]:
        return {n: m for n, m in sys.modules.items() if n.split(".")[0] == "control_plane"}

    path, before = list(sys.path), ours()
    for name in before:
        del sys.modules[name]
    sys.path[:] = [entry for entry in path if not (pathlib.Path(entry) / "control_plane").exists()]
    yield
    for name in ours():
        del sys.modules[name]
    sys.modules.update(before)
    sys.path[:] = path


@pytest.fixture
def migrate(
    terp_db_url: str, tmp_path: pathlib.Path, own_modules: None, capsys: pytest.CaptureFixture[str]
) -> Migrate:
    """Run `terp migrate upgrade` for an app that declares *audit*; what it said, out and err."""
    (tmp_path / "app").mkdir()

    def run(audit: str | None, *options: str, plane: str | None = None) -> tuple[str, str]:
        written = tmp_path / "control_plane.py"
        written.unlink(missing_ok=True)
        if plane is not None or audit is not None:
            written.write_text(plane or _PLANE.format(audit=audit))
        for name in [n for n in sys.modules if n.split(".")[0] == "control_plane"]:
            del sys.modules[name]
        sys.dont_write_bytecode, kept = True, sys.dont_write_bytecode
        try:
            main(
                ["migrate", "upgrade", "--database-url", terp_db_url]
                + ["--app-root", str(tmp_path / "app"), *options]
            )
        finally:
            sys.dont_write_bytecode = kept
        said = capsys.readouterr()
        return "\n".join(said.out.splitlines()[1:]), said.err

    return run


@pytest.fixture
def engine(terp_db_url: str) -> Iterator[Engine]:
    made = create_engine(terp_db_url, poolclass=NullPool)
    yield made
    made.dispose()


def _keep(days: int) -> str:
    return f"AuditPolicy(retention_days={days})"


def _recorded(engine: Engine) -> tuple[int, datetime] | None:
    """The recorded number of days and when the removal starts."""
    assert has_retention_table(engine), "nothing records how long the audit log is kept"
    table = Table("audit_retention", MetaData(), autoload_with=engine)
    with engine.connect() as conn:
        rows = conn.execute(select(table.c.days, table.c.starts_at)).all()
    assert len(rows) <= 1
    if not rows:
        return None
    days, starts_at = rows[0]
    return days, starts_at if starts_at.tzinfo else starts_at.replace(tzinfo=UTC)


def _row(engine: Engine) -> list[tuple[object, ...]]:
    with engine.connect() as conn:
        return [tuple(row) for row in conn.exec_driver_sql("SELECT * FROM audit_retention")]


def _in_days(moment: datetime) -> float:
    return (moment - datetime.now(UTC)) / timedelta(days=1)


def test_the_first_value_starts_after_seven_days_and_says_what_goes(
    migrate: Migrate, engine: Engine
) -> None:
    out, err = migrate("AuditPolicy.default()")
    assert _recorded(engine) is None
    assert (out, err) == ("", "")
    add_rows(engine, 1, 731, 900, 1_100)
    oldest = (datetime.now(UTC) - timedelta(days=1_100)).date().isoformat()

    out, err = migrate(_keep(730))
    days, starts_at = _recorded(engine)
    assert days == 730
    assert _in_days(starts_at) == pytest.approx(7, abs=0.01)
    assert err == ""
    assert "730 days" in out and "3 rows" in out and oldest in out
    assert starts_at.date().isoformat() in out
    assert left(engine) == ["1", "731", "900", "1100"], "the command removes nothing itself"

    # The same value again changes nothing, and says it again for as long as nothing went.
    row = _row(engine)
    again, _ = migrate(_keep(730))
    assert _row(engine) == row
    assert again == out


def test_each_change_of_the_value(migrate: Migrate, engine: Engine) -> None:
    migrate(None)
    record(engine, 400, started=30)

    out, _ = migrate(_keep(400))
    assert out == "", "a value that holds is not worth a word"

    out, _ = migrate(_keep(500))
    days, starts_at = _recorded(engine)
    assert days == 500
    assert _in_days(starts_at) == pytest.approx(-30, abs=0.01), "a higher value holds at once"
    assert "500 days" in out and "400" in out

    out, _ = migrate(_keep(300))
    days, starts_at = _recorded(engine)
    assert days == 300
    assert _in_days(starts_at) == pytest.approx(7, abs=0.01), "a lower value waits again"
    with engine.connect() as conn:
        version = conn.exec_driver_sql("SELECT version FROM audit_retention").scalar_one()
    assert version == 3, "two changes after the first"
    assert "300 days" in out and "no row is that old" in out

    out, _ = migrate("AuditPolicy.default()")
    assert _recorded(engine) is None
    assert "300 days" in out and "every row" in out
    out, _ = migrate("AuditPolicy.default()")
    assert out == ""

    record(engine, 300, started=30)
    migrate("AuditPolicy.default()")
    migrate(_keep(300))
    days, starts_at = _recorded(engine)
    assert _in_days(starts_at) == pytest.approx(7, abs=0.01), "declared again is a first time"


def test_an_audit_log_that_is_switched_off_keeps_what_it_has(migrate: Migrate, engine: Engine) -> None:
    migrate(None)
    record(engine, 300)
    migrate("AuditPolicy(enabled=False, disabled_reason='a trial', retention_days=10)")
    assert _recorded(engine) is None


def test_what_the_command_recorded_is_what_a_write_removes_by(
    migrate: Migrate, engine: Engine
) -> None:
    """The promise as a whole: a declared value, a deploy, seven days, one change."""
    migrate(_keep(100))
    add_rows(engine, 99, 101)
    if has_retention_table(engine):
        with engine.begin() as conn:
            conn.exec_driver_sql("UPDATE audit_retention SET starts_at = created_at")
    write(engine, 100)
    assert left(engine) == ["99"]


def test_an_app_without_a_control_plane_hears_nothing(migrate: Migrate, engine: Engine) -> None:
    migrate(None)
    record(engine, 300)
    assert migrate(None) == ("", "")
    assert _recorded(engine)[0] == 300


@pytest.mark.parametrize(
    "plane",
    [
        "import a_package_nobody_has\n",
        "raise ValueError('a wrong value')\n",
        "raise SystemExit('not today')\n",
        "control_plane = 'something else'\n",
        "other = 1\n",
    ],
)
def test_a_control_plane_that_cannot_be_loaded_is_one_line_and_changes_nothing(
    migrate: Migrate, engine: Engine, plane: str
) -> None:
    migrate(None)
    record(engine, 300)
    out, err = migrate(None, plane=plane)
    assert out == ""
    assert len(err.splitlines()) == 1
    assert "control_plane" in err and "stays as it was" in err
    assert "a wrong value" not in err, "the text of an exception may repeat a value"
    assert _recorded(engine)[0] == 300


def test_a_value_beyond_the_calendar_is_recorded_as_a_thousand_years(
    migrate: Migrate, engine: Engine
) -> None:
    migrate(_keep(10**12))
    assert _recorded(engine)[0] == 365_000


def test_a_revision_other_than_head_records_nothing(migrate: Migrate, engine: Engine) -> None:
    migrate(None)
    record(engine, 300)
    out, _ = migrate(_keep(100), "--revision", "heads")
    assert out == ""
    assert _recorded(engine)[0] == 300


def test_without_an_app_folder_nothing_is_recorded(
    migrate: Migrate,
    engine: Engine,
    terp_db_url: str,
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    migrate(None)
    record(engine, 300)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    main(["migrate", "upgrade", "--database-url", terp_db_url])
    assert _recorded(engine)[0] == 300


def test_a_value_beside_no_app_folder_is_not_recorded_and_said(
    migrate: Migrate,
    engine: Engine,
    terp_db_url: str,
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The command was not told which app this is, so it changes nothing and names the option."""
    migrate(None)
    record(engine, 300)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "control_plane.py").write_text(_PLANE.format(audit=_keep(100)))
    monkeypatch.chdir(elsewhere)
    main(["migrate", "upgrade", "--database-url", terp_db_url])
    said = capsys.readouterr().err
    assert len(said.splitlines()) == 1
    assert "100 days" in said and "--app-root" in said and "stays as it was" in said
    assert _recorded(engine)[0] == 300


@pytest.mark.parametrize("path", [".", "../app", "sub/.."])
def test_the_app_folder_may_be_named_from_where_the_person_is(
    migrate: Migrate,
    engine: Engine,
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    path: str,
) -> None:
    (tmp_path / "app" / "sub").mkdir()
    monkeypatch.chdir(tmp_path / "app")
    out, _ = migrate(_keep(100), "--app-root", path)
    assert _recorded(engine) is not None, "a declared value was not recorded"
    assert _recorded(engine)[0] == 100
    assert "100 days" in out


def test_one_row_is_one_row(migrate: Migrate, engine: Engine) -> None:
    migrate(None)
    add_rows(engine, 101)
    out, _ = migrate(_keep(100))
    assert "Now 1 row is that old" in out


def test_an_app_without_the_audit_package_records_nothing_and_says_so(
    migrate: Migrate, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    migrate(None)
    record(engine, 300)
    # What Python says of a package that is not installed.
    monkeypatch.setitem(sys.modules, "terp.capabilities.audit.retention", None)
    monkeypatch.delattr("terp.capabilities.audit.retention", raising=False)
    out, err = migrate(_keep(100))
    assert out == ""
    assert len(err.splitlines()) == 1
    assert "100 days" in err and "terp.capabilities.audit is not installed" in err
    assert migrate("AuditPolicy.default()") == ("", ""), "no value, so nothing to say"
    assert _recorded(engine)[0] == 300


def test_a_database_without_the_triggers_gets_no_statement_and_a_message(
    tmp_path: pathlib.Path, own_modules: None
) -> None:
    from terp.cli.audit_retention import record_retention

    (tmp_path / "control_plane.py").write_text(_PLANE.format(audit=_keep(100)))
    with pytest.raises(MigrationError, match="100 days.*mysql"):
        record_retention(tmp_path / "app", "mysql", None)
    assert "INSERT INTO audit_retention" in record_retention(tmp_path / "app", "sqlite", None)


def test_a_role_that_does_not_own_the_table_is_told_and_changes_nothing(
    terp_pg_url: str,
    tmp_path: pathlib.Path,
    own_modules: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "app").mkdir()
    (tmp_path / "control_plane.py").write_text(_PLANE.format(audit=_keep(100)))
    options = ["--app-root", str(tmp_path / "app"), "--schema-layout", "flat"]
    owner = create_engine(terp_pg_url, poolclass=NullPool)
    try:
        main(["migrate", "upgrade", "--database-url", terp_pg_url, *options])
        record(owner, 900)
        capsys.readouterr()
        with runtime_role(terp_pg_url, "flat") as app:
            url = app.url.render_as_string(hide_password=False)
            main(["migrate", "upgrade", "--database-url", url, *options])
        said = capsys.readouterr()
        assert len(said.err.splitlines()) == 1
        assert "stays as it was" in said.err and "owner of the tables" in said.err
        assert _recorded(owner)[0] == 900
    finally:
        owner.dispose()


@pytest.mark.parametrize("layout", ["flat", "per-module"])
def test_both_layouts_record_the_same(
    terp_pg_url: str, tmp_path: pathlib.Path, own_modules: None, layout: str
) -> None:
    (tmp_path / "app").mkdir()
    (tmp_path / "control_plane.py").write_text(_PLANE.format(audit=_keep(100)))
    main(
        ["migrate", "upgrade", "--database-url", terp_pg_url]
        + ["--app-root", str(tmp_path / "app"), "--schema-layout", layout]
    )
    owner = create_engine(terp_pg_url, poolclass=NullPool)
    try:
        assert has_retention_table(owner)
        with owner.connect() as conn:
            days = conn.exec_driver_sql("SELECT days FROM audit_retention").scalars().all()
        assert days == [100]
    finally:
        owner.dispose()


@pytest.mark.parametrize("audit", [_keep(900), "AuditPolicy.default()"])
@pytest.mark.parametrize("layout", ["flat", "per-module"])
def test_who_changes_the_number_does_not_wait_for_the_backlog(
    terp_pg_url: str, tmp_path: pathlib.Path, own_modules: None, layout: str, audit: str
) -> None:
    """Writes that overlap go on removing. The next one waits for the owner, not he for all of them."""
    from terp.cli.audit_retention import record_retention
    from terp.capabilities.audit import retention

    (tmp_path / "control_plane.py").write_text(_PLANE.format(audit=audit))
    with (
        migrated(terp_pg_url, layout) as owner,
        runtime_role(terp_pg_url, layout) as app,
        ThreadPoolExecutor(2) as threads,
    ):
        record(owner, 100)
        add_rows(owner, *(101 + n / 10 for n in range(2_500)))

        def change() -> str:
            with owner.begin() as conn:
                return record_retention(tmp_path / "app", "postgresql", conn)

        def waiting() -> int:
            with owner.connect() as conn:
                return conn.exec_driver_sql(
                    "SELECT count(*) FROM pg_stat_activity"
                    " WHERE datname = current_database() AND wait_event_type = 'Lock'"
                ).scalar_one()

        def until(done: Callable[[], bool]) -> None:
            end = time.monotonic() + 20
            while not done():
                assert time.monotonic() < end, "neither done nor waiting"
                time.sleep(0.02)

        with WriteGuardedSession(app) as first, enter_write_unit(first):
            persist_audit(
                first,
                AuditRecord(action=AuditAction.UPDATED, target_type="Thing", target_id="1"),
                AuditPolicy(retention_days=100),
            )
            changed = threads.submit(change)
            until(lambda: waiting() == 1)
            retention.reset_audit_retention_runtime()
            second = threads.submit(write, app, 100)
            until(lambda: second.done() or waiting() == 2)
            first.commit()
        assert "100 days" in changed.result(20)
        second.result(20)
        assert len(left(owner)) == 1_500, "the write that came after the owner removed nothing"


def test_the_old_rows_are_counted_before_the_table_is_locked(
    terp_pg_url: str, tmp_path: pathlib.Path, own_modules: None
) -> None:
    """A count over a long log takes time, and the lock holds up the writes that look."""
    from terp.cli.audit_retention import record_retention

    (tmp_path / "control_plane.py").write_text(_PLANE.format(audit=_keep(100)))
    with migrated(terp_pg_url) as owner:
        sent: list[str] = []
        event.listen(owner, "before_cursor_execute", lambda *args: sent.append(args[2]))
        with owner.begin() as conn:
            record_retention(tmp_path / "app", "postgresql", conn)
    counted = [n for n, statement in enumerate(sent) if "count(*)" in statement]
    locked = [n for n, statement in enumerate(sent) if statement.startswith("LOCK TABLE")]
    assert len(counted) == len(locked) == 1
    assert counted < locked


def _script(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str], url: str, *more: str) -> str:
    main(
        ["migrate", "upgrade", "--sql", "--database-url", url]
        + ["--app-root", str(tmp_path / "app"), *more]
    )
    return capsys.readouterr().out


def test_the_sql_script_ends_with_the_same_statement(
    terp_pg_url: str, tmp_path: pathlib.Path, own_modules: None, capsys: pytest.CaptureFixture[str]
) -> None:
    """A person runs the script, and the database then holds what the command would record."""
    (tmp_path / "app").mkdir()
    plane = tmp_path / "control_plane.py"
    plane.write_text(_PLANE.format(audit=_keep(100)))
    script = _script(tmp_path, capsys, terp_pg_url)
    _, found, last = script.partition(_END)
    assert found, "the script does not record how long the audit log is kept"
    # A lock lasts as long as its transaction, so both are in one.
    words = [line.split(" ")[0] for line in last.splitlines() if line[:1].isupper()]
    assert [word for word in words if word in {"BEGIN;", "LOCK", "INSERT", "COMMIT;"}] == [
        "BEGIN;",
        "LOCK",
        "INSERT",
        "COMMIT;",
    ]

    owner = create_engine(terp_pg_url, poolclass=NullPool)
    try:
        with owner.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.connection.driver_connection.execute(script)
        days, starts_at = _recorded(owner)
        assert days == 100
        assert _in_days(starts_at) == pytest.approx(7, abs=0.01)
        row = _row(owner)
        with owner.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.connection.driver_connection.execute(last)
        assert _row(owner) == row, "the same number again writes nothing"

        del sys.modules["control_plane"]
        plane.write_text(_PLANE.format(audit="AuditPolicy.default()"))
        sys.path_importer_cache.clear()
        last = _script(tmp_path, capsys, terp_pg_url).rpartition("\n-- terp migrate")[2]
        assert "DELETE FROM audit_retention;" in last
        with owner.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.connection.driver_connection.execute(last.partition("\n")[2])
        assert _recorded(owner) is None
        assert _END not in _script(tmp_path, capsys, terp_pg_url, "--revision", "heads")
    finally:
        owner.dispose()


def test_a_script_for_an_app_without_a_control_plane_is_the_script_of_before(
    terp_pg_url: str, tmp_path: pathlib.Path, own_modules: None, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "app").mkdir()
    script = _script(tmp_path, capsys, terp_pg_url)
    assert "CREATE TABLE audit_retention" in script
    assert _END not in script


def test_the_control_plane_view_says_what_happens_to_older_rows(
    tmp_path: pathlib.Path, own_modules: None, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "control_plane.py").write_text(_PLANE.format(audit=_keep(730)))
    sys.path.insert(0, str(tmp_path))
    main(["inspect", "control-plane"])
    assert "retention=730 days, older rows are removed" in capsys.readouterr().out
