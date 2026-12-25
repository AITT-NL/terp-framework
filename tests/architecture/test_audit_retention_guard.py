"""What the database lets go of the audit log, below every line of the app's code (ADR 0268).

It refuses to delete a row, as before, unless the row is older than the number of days the
owner of the tables recorded. It never lets a row be changed.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from sqlalchemy import Engine, create_engine
from sqlalchemy.exc import DBAPIError

from terp.capabilities.audit import AuditRetention
from terp.core.migrations import resolve_migration_trees
from terp.migrations import downgrade, upgrade
from terp.migrations._config import alembic_config_for
from tests.architecture.audit_retention_fixtures import (
    REFUSED,
    add_rows,
    has_retention_table,
    left,
    migrated,
    record,
    runtime_role,
)

LAYOUTS = pytest.mark.parametrize("layout", ["flat", "per-module"])


def _refused(engine: Engine, statement: str, why: str = REFUSED) -> None:
    with pytest.raises(DBAPIError, match=why), engine.begin() as conn:
        conn.exec_driver_sql(statement)


def test_without_a_recorded_number_every_deletion_is_refused(terp_db_url: str) -> None:
    with migrated(terp_db_url) as engine:
        assert has_retention_table(engine)
        add_rows(engine, 1, 40_000)
        _refused(engine, "DELETE FROM audit_event")
        assert left(engine) == ["1", "40000"]


def test_only_a_row_older_than_the_recorded_days_may_go(terp_db_url: str) -> None:
    with migrated(terp_db_url) as engine:
        record(engine, 100)
        add_rows(engine, 1, 99, 101, 5_000)
        _refused(engine, "DELETE FROM audit_event WHERE target_id = '99'")
        # One row that must stay keeps every other row of the same statement.
        _refused(engine, "DELETE FROM audit_event")
        with engine.begin() as conn:
            conn.exec_driver_sql("DELETE FROM audit_event WHERE target_id IN ('101', '5000')")
        assert left(engine) == ["1", "99"]


def test_no_row_may_go_before_the_removal_starts(terp_db_url: str) -> None:
    with migrated(terp_db_url) as engine:
        record(engine, 100, started=-0.01)
        add_rows(engine, 101)
        _refused(engine, "DELETE FROM audit_event")
        assert left(engine) == ["101"]


def test_a_row_past_its_days_still_cannot_be_changed(terp_db_url: str) -> None:
    with migrated(terp_db_url) as engine:
        record(engine, 100)
        add_rows(engine, 101)
        _refused(engine, "UPDATE audit_event SET action = 'created'")


@LAYOUTS
def test_the_apps_own_role_cannot_touch_the_recorded_number(terp_pg_url: str, layout: str) -> None:
    with migrated(terp_pg_url, layout) as owner, runtime_role(terp_pg_url, layout) as app:
        assert has_retention_table(owner)
        why = "terp migrate upgrade"
        insert = (
            "INSERT INTO audit_retention (id, created_at, updated_at, version, days, starts_at)"
            " VALUES (gen_random_uuid(), now(), now(), 1, 1, now())"
        )
        _refused(app, insert, why)
        record(owner, 100)
        for statement in (
            insert,
            "UPDATE audit_retention SET days = 1",
            "UPDATE audit_retention SET starts_at = now()",
            "DELETE FROM audit_retention",
        ):
            _refused(app, statement, why)
        with app.connect() as conn:
            assert conn.exec_driver_sql("SELECT days FROM audit_retention").scalars().all() == [100]
        # The owner may: it is who runs `terp migrate upgrade`.
        with owner.begin() as conn:
            conn.exec_driver_sql("UPDATE audit_retention SET days = 200")


@LAYOUTS
def test_the_rule_holds_for_the_apps_own_role(terp_pg_url: str, layout: str) -> None:
    with migrated(terp_pg_url, layout) as owner, runtime_role(terp_pg_url, layout) as app:
        record(owner, 100)
        add_rows(owner, 99, 101)
        _refused(app, "DELETE FROM audit_event WHERE target_id = '99'")
        with app.begin() as conn:
            conn.exec_driver_sql("DELETE FROM audit_event WHERE target_id = '101'")
        assert left(owner) == ["99"]


@LAYOUTS
def test_the_trigger_reads_the_same_table_in_both_layouts(terp_pg_url: str, layout: str) -> None:
    """Another table of that name earlier on the search path changes nothing."""
    with migrated(terp_pg_url, layout) as owner, runtime_role(terp_pg_url, layout) as app:
        record(owner, 100)
        add_rows(owner, 99)
        with pytest.raises(DBAPIError, match=REFUSED), app.begin() as conn:
            conn.exec_driver_sql("CREATE TEMP TABLE audit_retention (days int, starts_at timestamptz)")
            conn.exec_driver_sql("INSERT INTO audit_retention VALUES (1, now() - interval '1 day')")
            conn.exec_driver_sql("DELETE FROM audit_event")
        assert left(owner) == ["99"]


@LAYOUTS
def test_the_trigger_asks_the_databases_own_clock_in_both_layouts(
    terp_pg_url: str, layout: str
) -> None:
    """Another function of that name earlier on the search path changes nothing."""
    with migrated(terp_pg_url, layout) as owner, runtime_role(terp_pg_url, layout) as app:
        record(owner, 100)
        add_rows(owner, 99)
        with owner.begin() as conn:
            conn.exec_driver_sql("CREATE SCHEMA early")
            conn.exec_driver_sql(
                "CREATE FUNCTION early.now() RETURNS timestamptz LANGUAGE sql"
                " AS $$ SELECT pg_catalog.now() + interval '50 days' $$"
            )
            conn.exec_driver_sql(f'GRANT USAGE ON SCHEMA early TO "{app.url.username}"')
            conn.exec_driver_sql(f'GRANT EXECUTE ON FUNCTION early.now() TO "{app.url.username}"')
        with pytest.raises(DBAPIError, match=REFUSED), app.begin() as conn:
            path = conn.exec_driver_sql("SHOW search_path").scalar_one()
            conn.exec_driver_sql(f"SET LOCAL search_path TO early, pg_catalog, {path}")
            assert conn.exec_driver_sql("SELECT now() > pg_catalog.now()").scalar_one() is True
            conn.exec_driver_sql("DELETE FROM audit_event")
        assert left(owner) == ["99"]


def test_a_day_is_24_hours_whatever_the_time_zone_of_the_session(terp_pg_url: str) -> None:
    """The clock of this zone went one hour forward 50 days ago, so 100 of its days ago is
    not 2,400 hours ago."""
    today = datetime.now(UTC)
    forward, back = ((today + timedelta(days=n)).timetuple().tm_yday for n in (-50, 60))
    zone = f"AAA0BBB,{forward}/0,{back}/0"
    with migrated(terp_pg_url) as engine:
        record(engine, 100)
        add_rows(engine, 99.98, 100.02)
        with pytest.raises(DBAPIError, match=REFUSED), engine.begin() as conn:
            conn.exec_driver_sql(f"SET LOCAL TIME ZONE '{zone}'")
            conn.exec_driver_sql("DELETE FROM audit_event WHERE target_id = '99.98'")
        with engine.begin() as conn:
            conn.exec_driver_sql(f"SET LOCAL TIME ZONE '{zone}'")
            conn.exec_driver_sql("DELETE FROM audit_event WHERE target_id = '100.02'")
        assert left(engine) == ["99.98"]


def test_the_number_of_days_must_be_one_the_database_can_count_back(terp_db_url: str) -> None:
    with migrated(terp_db_url) as engine:
        for days in (0, -1, 365_001):
            with pytest.raises(DBAPIError, match="(?i)check constraint"):
                record(engine, days)
        record(engine, 365_000)
        add_rows(engine, 1)
        _refused(engine, "DELETE FROM audit_event")


def test_a_table_made_from_the_model_has_the_same_limit() -> None:
    """As a test database can be: from the models, without the revisions."""
    engine = create_engine("sqlite://")
    AuditRetention.__table__.create(engine)
    for days in (0, 365_001):
        with pytest.raises(DBAPIError, match="(?i)check constraint"):
            record(engine, days)
    record(engine, 365_000)


def _triggers(engine: Engine) -> list[tuple[str, str]]:
    question = {
        "postgresql": (
            "SELECT tgname, pg_get_triggerdef(oid) FROM pg_trigger"
            " WHERE tgrelid = 'audit_event'::regclass AND NOT tgisinternal"
            " UNION ALL SELECT proname, prosrc FROM pg_proc WHERE proname LIKE 'terp_audit%%'"
            " ORDER BY 1"
        ),
        "sqlite": "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' ORDER BY name",
    }
    with engine.connect() as conn:
        return [tuple(row) for row in conn.exec_driver_sql(question[engine.dialect.name])]


def test_going_back_restores_the_triggers_of_before_word_for_word(terp_db_url: str) -> None:
    with migrated(terp_db_url) as engine:
        assert has_retention_table(engine)
        now = _triggers(engine)
        downgrade(terp_db_url, revision="9c51c46bbfed", label="audit")
        assert not has_retention_table(engine)
        before = _triggers(engine)
        assert before != now
        add_rows(engine, 40_000)
        _refused(engine, "DELETE FROM audit_event")
        _refused(engine, "UPDATE audit_event SET action = 'created'")
        # The same words a database has that never saw this revision.
        downgrade(terp_db_url, revision="586333320cdd", label="audit")
        tree = next(tree for tree in resolve_migration_trees() if tree.label == "audit")
        command.upgrade(alembic_config_for(tree, terp_db_url), "9c51c46bbfed")
        assert _triggers(engine) == before
        upgrade(terp_db_url)
        assert _triggers(engine) == now
