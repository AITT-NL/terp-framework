"""Rows past their time leave the audit log while the app writes to it (ADR 0268).

A write looks for old rows once a day. It removes at most 1,000 of them, in its own
transaction, and the audit log says how many went.
"""

from __future__ import annotations

import logging
import uuid
from contextvars import Context
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, event, func
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.pool import NullPool
from sqlmodel import Session, select

from terp.capabilities.audit import AuditEvent, persist_audit
from terp.capabilities.groups import GroupsService
from terp.capabilities.groups.schemas import GroupCreate
from terp.core import (
    AuditAction,
    AuditPolicy,
    AuditRecord,
    bind_audit_actor,
    emit_disclosure,
    write_transaction,
)
from terp.core._internal.session_guard import WriteGuardedSession, enter_write_unit, read_only_request
from terp.core.logging import request_id_ctx
from terp.core.runtime import runtime_seams
from terp.core.testing import InstallAudit
from tests.architecture.audit_retention_fixtures import (
    Clock,
    add_rows,
    left,
    migrated,
    record,
    removals,
    runtime_role,
    write,
)


def test_a_write_removes_the_rows_past_the_declared_days(terp_db_url: str) -> None:
    with migrated(terp_db_url) as engine:
        record(engine, 100)
        add_rows(engine, 1, 99, 101, 5_000)
        write(engine, 100)
        assert left(engine) == ["1", "99"]


def test_without_a_declared_value_nothing_is_read_or_removed(terp_db_url: str) -> None:
    with migrated(terp_db_url) as engine:
        record(engine, 1)
        add_rows(engine, 5_000)
        sent: list[str] = []
        event.listen(engine, "before_cursor_execute", lambda *args: sent.append(args[2]))
        write(engine, None)
        assert [statement.split()[0] for statement in sent] == ["INSERT"]
        assert left(engine) == ["5000"]


def test_a_declared_value_nobody_recorded_removes_nothing_and_says_so_once_a_day(
    terp_db_url: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with migrated(terp_db_url) as engine:
        clock = Clock(monkeypatch)
        add_rows(engine, 5_000)
        for hours in (0, 1, 24):
            clock.pass_hours(hours)
            write(engine, 100)
        assert left(engine) == ["5000"]
        warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
        assert len(warnings) == 2
        assert "terp migrate upgrade" in warnings[0].getMessage()
        assert "100 days" in warnings[0].getMessage()


@pytest.mark.parametrize(
    ("declared", "recorded", "warned"),
    [(100, 200, True), (200, 100, False), (200, 200, False)],
)
def test_a_row_goes_only_when_both_numbers_say_so(
    terp_db_url: str, caplog: pytest.LogCaptureFixture, declared: int, recorded: int, warned: bool
) -> None:
    with migrated(terp_db_url) as engine:
        record(engine, recorded)
        add_rows(engine, 99, 150, 201)
        write(engine, declared)
        assert left(engine) == ["99", "150"]
        told = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
        assert len(told) == warned
        assert all("terp migrate upgrade" in line and "200" in line for line in told)


def test_a_backlog_is_warned_about_once_a_day_too(
    terp_db_url: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with migrated(terp_db_url) as engine:
        Clock(monkeypatch)
        record(engine, 200)
        add_rows(engine, *range(300, 2_800))
        for _ in range(3):
            write(engine, 100)
        assert left(engine) == []
        assert len([r for r in caplog.records if r.levelno >= logging.WARNING]) == 1


def test_nothing_goes_before_the_removal_starts(
    terp_db_url: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with migrated(terp_db_url) as engine:
        clock = Clock(monkeypatch)
        record(engine, 100, started=-0.5)
        add_rows(engine, 101)
        write(engine, 100)
        assert left(engine) == ["101"]
        record(engine, 100, started=0.001)
        clock.pass_hours(23)
        write(engine, 100)
        assert left(engine) == ["101"]
        clock.pass_hours(1)
        write(engine, 100)
        assert left(engine) == []
        assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_a_row_goes_only_when_its_time_has_passed(terp_db_url: str) -> None:
    minute = 1 / 1_440
    with migrated(terp_db_url) as engine:
        record(engine, 100)
        add_rows(engine, 100 - minute, 100 + minute)
        write(engine, 100)
        assert left(engine) == [str(100 - minute)]


def test_one_write_removes_at_most_a_thousand_rows_and_the_next_takes_the_rest(
    terp_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with migrated(terp_db_url) as engine:
        clock = Clock(monkeypatch)
        record(engine, 100)
        add_rows(engine, *range(101, 2_151))
        write(engine, 100)
        # The oldest go first, and the row that says so does not start another round.
        assert left(engine) == [str(age) for age in range(101, 1_151)]
        write(engine, 100)
        assert left(engine) == [str(age) for age in range(101, 151)]
        write(engine, 100)
        assert left(engine) == []
        # Then a day of rest.
        add_rows(engine, 101)
        clock.pass_hours(23.9)
        write(engine, 100)
        assert left(engine) == ["101"]
        clock.pass_hours(0.1)
        write(engine, 100)
        assert left(engine) == []
        assert [row.payload["removed"] for row in removals(engine)] == [1_000, 1_000, 50, 1]


def test_each_batch_is_one_row_that_names_nobody(terp_db_url: str, terp_audit: InstallAudit) -> None:
    """Also when a person's change was what removed it."""
    terp_audit(AuditPolicy(retention_days=100), sink=persist_audit)
    person = uuid.uuid4()
    with migrated(terp_db_url) as engine:
        record(engine, 100)
        add_rows(engine, 101, 102)
        request = request_id_ctx.set("req-1")
        try:
            with bind_audit_actor(person), WriteGuardedSession(engine) as session:
                GroupsService().create(session, GroupCreate(name="one"))
        finally:
            request_id_ctx.reset(request)
        with Session(engine) as session:
            change = session.exec(select(AuditEvent).where(AuditEvent.action == "created")).one()
        assert (change.actor_id, change.request_id) == (person, "req-1")
        rows = removals(engine)
        assert len(rows) == 1
        row = rows[0]
        assert (row.action, row.target_type, row.target_id) == ("deleted", "AuditEvent", "retention")
        assert (row.actor_id, row.request_id, row.rules) == (None, None, None)
        assert set(row.payload) == {"removed", "older_than"}
        assert row.payload["removed"] == 2
        older_than = datetime.fromisoformat(row.payload["older_than"])
        assert older_than.utcoffset() == timedelta(0)
        assert abs(datetime.now(UTC) - timedelta(days=100) - older_than) < timedelta(minutes=2)


def test_a_look_that_finds_nothing_leaves_no_row(terp_db_url: str) -> None:
    with migrated(terp_db_url) as engine:
        record(engine, 100)
        add_rows(engine, 1)
        write(engine, 100)
        assert (left(engine), removals(engine)) == (["1"], [])
        add_rows(engine, 101)
        write(engine, 100)
        assert left(engine) == ["1", "101"], "a look that found nothing is followed by a day of rest"


def test_a_change_through_a_service_removes_and_a_change_undone_puts_back(
    terp_db_url: str, terp_audit: InstallAudit, monkeypatch: pytest.MonkeyPatch
) -> None:
    terp_audit(AuditPolicy(retention_days=100), sink=persist_audit)
    service = GroupsService()
    with migrated(terp_db_url) as engine:
        clock = Clock(monkeypatch)
        record(engine, 100)
        add_rows(engine, *range(101, 1_201))
        with WriteGuardedSession(engine) as session:
            with pytest.raises(RuntimeError, match="second thoughts"), write_transaction(session):
                service.create(session, GroupCreate(name="undone"))
                raise RuntimeError("second thoughts")
        assert len(left(engine)) == 1_100
        assert removals(engine) == []

        with WriteGuardedSession(engine) as session, write_transaction(session):
            service.create(session, GroupCreate(name="one"))
        assert len(left(engine)) == 100
        with WriteGuardedSession(engine) as session, write_transaction(session):
            service.create(session, GroupCreate(name="two"))
        assert left(engine) == []
        assert [row.payload["removed"] for row in removals(engine)] == [1_000, 100]

        add_rows(engine, 101)
        clock.pass_hours(24)
        with WriteGuardedSession(engine) as session:
            group = service.create(session, GroupCreate(name="three"))
            assert left(engine) == []
            add_rows(engine, 101)
            clock.pass_hours(24)
            service.delete(session, group.id)
        assert left(engine) == []


def test_one_transaction_removes_one_batch_however_many_changes_it_makes(
    terp_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An import of many rows does not wait for a batch with each of them."""
    with migrated(terp_db_url) as engine:
        Clock(monkeypatch)
        record(engine, 100)
        add_rows(engine, *range(101, 2_201))
        with WriteGuardedSession(engine) as session:
            for expected in (1_100, 100, 0):
                with enter_write_unit(session):
                    for _ in range(3):
                        _persist(session)
                    session.commit()
                assert len(left(engine)) == expected, "the next transaction goes on"
        assert [row.payload["removed"] for row in removals(engine)] == [1_000, 1_000, 100]


@pytest.mark.parametrize("other", [100, 200], ids=["all of them", "one of them"])
def test_the_log_says_how_many_rows_went_and_not_how_many_were_found(
    terp_db_url: str, other: int
) -> None:
    """Another write can remove the same rows between the look and the removal, on SQLite."""
    with migrated(terp_db_url) as engine:
        record(engine, 100)
        add_rows(engine, 101, 102, 201)
        seam = next(seam for seam in runtime_seams() if seam.name == "audit_retention")
        meanwhile: list[str] = []

        def another_write(*args: object) -> None:
            if str(args[2]).startswith("DELETE FROM audit_event") and not meanwhile:
                meanwhile.append("one")
                seam.reset()
                Context().run(write, engine, other)

        event.listen(engine, "before_cursor_execute", another_write)
        write(engine, 100)
        assert meanwhile == ["one"]
        assert left(engine) == []
        counts = [row.payload["removed"] for row in removals(engine)]
        assert sum(counts) == 3 and 0 not in counts


def test_the_removal_does_not_write_the_rows_of_the_change_early(terp_db_url: str) -> None:
    """The caller decides when its rows are written; a removal in between does not."""
    with migrated(terp_db_url) as engine:
        record(engine, 100)
        add_rows(engine, 101)
        with WriteGuardedSession(engine) as session, enter_write_unit(session):
            _persist(session)
            assert sorted(row.target_type for row in session.new) == ["AuditEvent", "Thing"]
            session.commit()
        assert left(engine) == []


def test_a_disclosure_removes_as_a_change_does(
    terp_db_url: str, terp_audit: InstallAudit, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also during a request that only reads: the record of a disclosure is a write of its own."""
    terp_audit(AuditPolicy(retention_days=100), sink=persist_audit)
    with migrated(terp_db_url) as engine:
        monkeypatch.setattr("terp.core.audit.get_engine", lambda: engine)
        record(engine, 100)
        add_rows(engine, 99, 101)
        with read_only_request(True):
            emit_disclosure(target_type="export", target_id="1")
        assert left(engine) == ["99"]


@pytest.mark.parametrize("layout", ["flat", "per-module"])
def test_the_apps_own_role_removes_in_both_layouts(terp_pg_url: str, layout: str) -> None:
    with migrated(terp_pg_url, layout) as owner, runtime_role(terp_pg_url, layout) as app:
        record(owner, 100)
        add_rows(owner, 99, 101)
        write(app, 100)
        assert left(owner) == ["99"]


def test_the_removal_and_the_database_count_the_days_alike(terp_pg_url: str) -> None:
    """In a session whose time zone moved its clock within those days."""
    today = datetime.now(UTC)
    forward, back = ((today + timedelta(days=n)).timetuple().tm_yday for n in (-50, 60))
    with migrated(terp_pg_url) as owner:
        record(owner, 100)
        add_rows(owner, 99.98, 100.02)
        app = create_engine(
            terp_pg_url,
            poolclass=NullPool,
            connect_args={"options": f"-c timezone=AAA0BBB,{forward}/0,{back}/0"},
        )
        try:
            write(app, 100)
        finally:
            app.dispose()
        assert left(owner) == ["99.98"]


def test_two_writes_at_the_same_time_take_different_rows(
    terp_pg_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with migrated(terp_pg_url) as engine:
        Clock(monkeypatch)
        record(engine, 100)
        add_rows(engine, *range(101, 1_301))
        # A write that waits for the first one is refused, so this fails and does not hang.
        second = create_engine(
            terp_pg_url, poolclass=NullPool, connect_args={"options": "-c lock_timeout=5s"}
        )
        try:
            with WriteGuardedSession(engine) as first, enter_write_unit(first):
                _persist(first)
                Context().run(write, second, 100)
                assert len(left(engine)) == 1_000, "the second write took the 200 that were free"
                first.commit()
        finally:
            second.dispose()
        assert left(engine) == []
        assert sorted(row.payload["removed"] for row in removals(engine)) == [200, 1_000]


def _persist(session: Session) -> None:
    persist_audit(
        session,
        AuditRecord(action=AuditAction.UPDATED, target_type="Thing", target_id="1"),
        AuditPolicy(retention_days=100),
    )


def test_the_recorded_number_holds_until_the_removal_is_saved(terp_pg_url: str) -> None:
    """Nobody can raise it between the look and the removal, which would refuse the change."""
    with migrated(terp_pg_url) as engine:
        record(engine, 100)
        add_rows(engine, 101)
        with WriteGuardedSession(engine) as session, enter_write_unit(session):
            _persist(session)
            with pytest.raises(OperationalError, match="lock timeout"), engine.begin() as owner:
                owner.exec_driver_sql("SET LOCAL lock_timeout = '200ms'")
                owner.exec_driver_sql("UPDATE audit_retention SET days = 900")
            session.commit()
        assert left(engine) == []


def test_a_batch_is_a_thousand_rows_however_the_database_plans_it(terp_pg_url: str) -> None:
    """Here it joins with nothing but loops, where a query inside a DELETE runs for every row."""
    with migrated(terp_pg_url) as engine:
        record(engine, 100)
        add_rows(engine, *range(101, 1_301))
        settings = ("hashagg", "hashjoin", "mergejoin", "material", "sort", "indexscan", "bitmapscan")
        app = create_engine(
            terp_pg_url,
            poolclass=NullPool,
            connect_args={"options": " ".join(f"-c enable_{name}=off" for name in settings)},
        )
        try:
            write(app, 100)
        finally:
            app.dispose()
        assert len(left(engine)) == 200


def test_a_value_no_calendar_holds_keeps_everything_and_refuses_no_change(terp_db_url: str) -> None:
    with migrated(terp_db_url) as engine:
        record(engine, 100)
        add_rows(engine, 5_000)
        write(engine, 10**12)
        assert left(engine) == ["5000"]
        with Session(engine) as session:
            assert session.exec(select(func.count()).select_from(AuditEvent)).one() == 2


def test_a_database_error_costs_one_write_and_not_every_write(
    terp_pg_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """For example a lock that is held for too long."""
    with migrated(terp_pg_url) as engine:
        clock = Clock(monkeypatch)
        record(engine, 100)
        add_rows(engine, 101)
        app = create_engine(
            terp_pg_url, poolclass=NullPool, connect_args={"options": "-c lock_timeout=200ms"}
        )
        try:
            with engine.begin() as owner:
                owner.exec_driver_sql("UPDATE audit_retention SET days = days")
                with pytest.raises(DBAPIError, match="lock timeout"):
                    write(app, 100)
                write(app, 100)
            clock.pass_hours(24)
            write(app, 100)
        finally:
            app.dispose()
        assert left(engine) == []


@pytest.mark.parametrize("rows", [999, 1_100])
@pytest.mark.parametrize(
    ("refuse", "allow"),
    [
        (
            "CREATE TABLE note AS SELECT id FROM audit_event ORDER BY created_at LIMIT 1;"
            "ALTER TABLE note ADD FOREIGN KEY (id) REFERENCES audit_event (id)",
            "DROP TABLE note",
        ),
        ('REVOKE DELETE ON audit_event FROM "{role}"', 'GRANT DELETE ON audit_event TO "{role}"'),
    ],
    ids=["a table of the app refers to a row", "the role has no right"],
)
def test_a_refused_removal_costs_one_write_a_day_however_many_rows_are_old(
    terp_pg_url: str, monkeypatch: pytest.MonkeyPatch, refuse: str, allow: str, rows: int
) -> None:
    with migrated(terp_pg_url) as owner, runtime_role(terp_pg_url, "flat") as app:
        clock = Clock(monkeypatch)
        record(owner, 100)
        add_rows(owner, *range(101, 101 + rows))

        def as_owner(statements: str) -> None:
            with owner.begin() as conn:
                conn.exec_driver_sql(statements.format(role=app.url.username))

        def saved() -> list[bool]:
            """Which of three writes, one after the other, the database accepted."""
            answers = []
            for _ in range(3):
                try:
                    write(app, 100)
                except DBAPIError:
                    answers.append(False)
                else:
                    answers.append(True)
            return answers

        as_owner(refuse)
        assert saved() == [False, True, True]
        clock.pass_hours(24)
        assert saved() == [False, True, True]
        assert len(left(owner)) == rows
        as_owner(allow)
        clock.pass_hours(24)
        assert saved() == [True, True, True]
        assert left(owner) == []


def test_a_test_starts_with_a_look_and_leaves_no_rest_behind(terp_db_url: str) -> None:
    """The rest of a day is state of the process, so the test plugin isolates it (terp.core.runtime)."""
    seam = next(seam for seam in runtime_seams() if seam.name == "audit_retention")
    before = seam.capture()
    with migrated(terp_db_url) as engine:
        record(engine, 100)
        add_rows(engine, 101)
        write(engine, 100)
        add_rows(engine, 102)
        resting = seam.capture()
        assert resting != before
        seam.reset()
        assert seam.capture() == before
        seam.restore(resting)
        write(engine, 100)
        assert left(engine) == ["102"]
