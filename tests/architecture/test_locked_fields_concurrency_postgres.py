"""Two people save one locked row at the same time: the later save is refused as out of date.

A lock judges a save on the stored row. Under READ COMMITTED another transaction can commit
between that read and the UPDATE, so the row's version has the last word. Without it a change
could land on terms that somebody approved a moment earlier. Only PostgreSQL can hold both
transactions open: ``terp_pg_url`` creates a scratch database and uses the repository's
ordinary skip and required-lane contract.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from queue import Queue

import pytest
from sqlalchemy import text
from sqlmodel import Session, create_engine

from terp.core import StaleDataError, write_transaction
from tests.architecture.test_locked_fields import Create, Patch, Ticket, Tickets, save, writer

CHANGE, MOVE = {"summary": "Rewritten"}, {"phase": "fixed"}
either_order = pytest.mark.parametrize(
    ("first", "second"), [(MOVE, CHANGE), (CHANGE, MOVE)], ids=["move first", "change first"]
)


@pytest.fixture
def engine(terp_pg_url):
    database = create_engine(
        terp_pg_url,
        isolation_level="READ COMMITTED",
        connect_args={"options": "-c lock_timeout=10000 -c statement_timeout=15000"},
    )
    try:
        Ticket.__table__.create(database)
        yield database
    finally:
        database.dispose()


@pytest.fixture
def ticket(engine):
    with writer(engine) as session:
        row = Tickets().create(session, Create())
        return row.id, row.version


def stored(engine, key):
    with Session(engine) as session:
        row = session.get(Ticket, key)
        return {"phase": row.phase, "summary": row.summary}


@either_order
def test_a_save_of_a_row_read_before_another_commit_is_refused(engine, ticket, first, second):
    key, version = ticket
    with writer(engine) as late, writer(engine) as early:
        row = Tickets().get(late, key)
        Tickets().update(early, key, Patch(version=version, **first))
        with pytest.raises(StaleDataError):
            save(late, row, **second)
    assert stored(engine, key) == {"phase": "open", "summary": "Initial", **first}


def test_ignoring_that_refusal_refuses_the_transaction(engine, ticket):
    """Reading the row again and saving it does not bring the transaction back."""
    key, version = ticket

    def save_elsewhere():
        with writer(engine) as early:
            Tickets().update(early, key, Patch(version=version, summary="First"))

    with writer(engine) as late, ThreadPoolExecutor(1) as other:
        with pytest.raises(StaleDataError), write_transaction(late):
            row = Tickets().get(late, key)
            other.submit(save_elsewhere).result()
            with pytest.raises(StaleDataError):
                save(late, row, **CHANGE)
            late.refresh(row)
            save(late, row, **CHANGE)
    assert stored(engine, key) == {"phase": "open", "summary": "First"}


@either_order
def test_a_save_the_lock_accepted_before_another_commit_is_refused(engine, ticket, first, second):
    """The later save passes its lock on the old row, and then waits for the row itself."""
    key, version = ticket
    answers: Queue[BaseException | None] = Queue()

    def save_late():
        try:
            with writer(engine) as session:
                Tickets().update(session, key, Patch(version=version, **second))
            answers.put(None)
        except BaseException as error:
            answers.put(error)

    late = threading.Thread(target=save_late, daemon=True)
    waiting = text(
        "SELECT count(*) FROM pg_stat_activity"
        " WHERE datname = current_database() AND wait_event_type = 'Lock'"
    )
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as observer:
        with writer(engine) as early, write_transaction(early):
            Tickets().update(early, key, Patch(version=version, **first))
            late.start()
            deadline = time.monotonic() + 10
            while not observer.execute(waiting).scalar_one():
                assert answers.empty(), answers.get_nowait()
                assert time.monotonic() < deadline, "the later save never waited for the row"
                time.sleep(0.01)
    late.join(15)
    assert isinstance(answers.get_nowait(), StaleDataError)
    assert stored(engine, key) == {"phase": "open", "summary": "Initial", **first}
