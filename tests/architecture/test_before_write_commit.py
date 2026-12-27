"""An effect outside the database that a write keeps until it is about to commit.

``terp.core.db.before_write_commit`` is for an effect that cannot be taken back, such as the bytes
of a file that go with its row. It runs as the last step before the commit, so a write that the
database refuses, that a check refuses or that is undone never had the effect.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import suppress
from contextvars import ContextVar
from typing import Literal, cast

import pytest
from sqlalchemy import Engine, ForeignKey, event
from sqlmodel import Field, Session, SQLModel, create_engine, select

from terp.core import (
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    ConflictError,
    PermissionDeniedError,
    write_transaction,
)
from terp.core._commit_validation import UnvalidatedWriteError, commit_validation
from terp.core._internal.session_guard import UnauditedWriteError, WriteGuardedSession
from terp.core.db import before_write_commit, on_write_rollback
from terp.core.request_authorization import _WRITE_CHECKS

_place: ContextVar[str] = ContextVar("effect_place", default="somewhere else")


class EffectRow(BaseTable, table=True):
    __tablename__ = "effect_row"

    label: str = Field(unique=True, max_length=40)
    #: A reference that the database checks at the commit, and not in the statement.
    beside_id: uuid.UUID | None = Field(
        default=None,
        sa_column_args=(
            ForeignKey("effect_row.id", name="effect_row_beside", deferrable=True, initially="DEFERRED"),
        ),
    )


class EffectCreate(BaseSchema):
    label: str
    beside_id: uuid.UUID | None = None


class EffectUpdate(BaseUpdateSchema):
    label: str | None = None


class EffectService(BaseService[EffectRow, EffectCreate, EffectUpdate]):
    """Every write of a row tells the outside world, at the end."""

    model = EffectRow

    def __init__(self, told: list[str]) -> None:
        self.told = told

    def _after_write(self, session, entity, action) -> None:
        super()._after_write(session, entity, action)
        label = entity.label
        before_write_commit(session, lambda: self.told.append(label))


@pytest.fixture
def engine(terp_db_url: str) -> Iterator[Engine]:
    engine = create_engine(terp_db_url)
    if engine.dialect.name == "sqlite":
        event.listen(engine, "connect", lambda driver, _record: driver.execute("PRAGMA foreign_keys=ON"))
    SQLModel.metadata.create_all(engine)
    yield engine
    engine.dispose()


def _labels(engine: Engine) -> list[str]:
    with Session(engine) as reader:
        return sorted(row.label for row in reader.exec(select(EffectRow)).all())


def test_an_effect_comes_after_the_statements_and_before_the_commit(engine: Engine) -> None:
    told: list[str] = []
    event.listen(
        engine,
        "after_cursor_execute",
        lambda conn, cursor, sql, *_: told.append(sql.split()[0]) if "effect_row" in sql else None,
    )
    event.listen(engine, "commit", lambda conn: told.append("COMMIT"))
    with WriteGuardedSession(engine) as session, write_transaction(session):
        EffectService(told).create(session, EffectCreate(label="one"))
        EffectService(told).create(session, EffectCreate(label="two"))
    assert [step for step in told if step != "SELECT"] == ["INSERT", "INSERT", "one", "two", "COMMIT"]


def test_an_effect_belongs_to_one_transaction(engine: Engine) -> None:
    told: list[str] = []
    service = EffectService(told)
    with WriteGuardedSession(engine) as session:
        service.create(session, EffectCreate(label="one"))
        service.create(session, EffectCreate(label="two"))
    assert told == ["one", "two"] == _labels(engine)


def test_a_write_that_is_undone_has_no_effect(engine: Engine) -> None:
    told: list[str] = []
    service = EffectService(told)
    with WriteGuardedSession(engine) as session:
        service.create(session, EffectCreate(label="taken"))
        told.clear()
        with pytest.raises(ConflictError):  # The database refuses it.
            service.create(session, EffectCreate(label="taken"))
        with pytest.raises(ValueError, match="undone"), write_transaction(session):
            with session.begin_nested():
                service.create(session, EffectCreate(label="one"))
            raise ValueError("undone")
        session.info[_WRITE_CHECKS] = [lambda _session: False]
        with pytest.raises(PermissionDeniedError):  # A right that was withdrawn meanwhile.
            service.create(session, EffectCreate(label="two"))
        session.info[_WRITE_CHECKS] = []
        with write_transaction(session):
            with pytest.raises(ValueError, match="undone"), session.begin_nested():
                service.create(session, EffectCreate(label="three"))
                raise ValueError("undone")
            with session.begin_nested():
                service.create(session, EffectCreate(label="four"))
    assert told == ["four"]
    assert _labels(engine) == ["four", "taken"]


def test_a_constraint_that_waits_for_the_commit_refuses_first(engine: Engine) -> None:
    told: list[str] = []
    with WriteGuardedSession(engine) as session, pytest.raises(ConflictError):
        EffectService(told).create(session, EffectCreate(label="one", beside_id=uuid.uuid4()))
    assert _labels(engine) == []
    # SQLite cannot be asked for that check before the commit.
    assert told == ([] if engine.dialect.name == "postgresql" else ["one"])


@pytest.mark.parametrize(
    ("mode", "label", "refusal"),
    [("refuse", "another", UnvalidatedWriteError), ("report", "taken", ConflictError)],
)
def test_a_row_that_a_flush_listener_adds_is_refused_first(
    engine: Engine, mode: Literal["refuse", "report"], label: str, refusal: type[Exception]
) -> None:
    told: list[str] = []
    late: list[EffectRow] = []

    def add_late(session: Session, _flush: object) -> None:
        if late:
            session.add(late.pop())

    with commit_validation.pytest_mode(mode), WriteGuardedSession(engine) as session:
        EffectService(told).create(session, EffectCreate(label="taken"))
        late.append(EffectRow(label=label))
        event.listen(session, "after_flush", add_late)
        with pytest.raises(refusal):
            EffectService(told).create(session, EffectCreate(label="one"))
    assert (told, _labels(engine)) == (["taken"], ["taken"])


@pytest.mark.parametrize("undone", [False, True])
def test_an_effect_runs_in_the_context_it_was_asked_for_in(engine: Engine, undone: bool) -> None:
    """Such as the tenant whose bucket holds the bytes, which is no longer current at the commit."""
    told: list[str] = []
    ask = on_write_rollback if undone else before_write_commit
    with WriteGuardedSession(engine) as session, suppress(ValueError), write_transaction(session):
        EffectService([]).create(session, EffectCreate(label="one"))
        before = _place.set("here")
        ask(session, lambda: told.append(_place.get()))
        _place.reset(before)
        if undone:
            raise ValueError("undone")
    assert told == ["here"]


def test_an_effect_cannot_write_past_the_service(engine: Engine) -> None:
    with WriteGuardedSession(engine) as session:
        with pytest.raises(UnauditedWriteError), write_transaction(session):
            EffectService([]).create(session, EffectCreate(label="one"))
            before_write_commit(session, lambda: session.add(EffectRow(label="raw")))
    assert _labels(engine) == []


def test_an_effect_that_fails_undoes_the_write(engine: Engine) -> None:
    def fails() -> None:
        raise OSError("not available")

    with WriteGuardedSession(engine) as session:
        with pytest.raises(OSError, match="not available"), write_transaction(session):
            EffectService([]).create(session, EffectCreate(label="one"))
            before_write_commit(session, fails)
    assert _labels(engine) == []


def test_an_effect_needs_a_write_to_wait_for(engine: Engine) -> None:
    told: list[str] = []
    with WriteGuardedSession(engine) as session:
        assert EffectService(told).create(session, EffectCreate(label="one")).label == "one"
        # That write is saved. Its row was read again, in a transaction that nobody will commit.
        with pytest.raises(RuntimeError, match="inside a write"):
            before_write_commit(session, lambda: told.append("too late"))
    with WriteGuardedSession(engine) as session, write_transaction(session):
        before_write_commit(session, lambda: told.append("before the first statement"))
    # A stand-in for a session in a test has no commit to wait for.
    before_write_commit(cast(Session, object()), lambda: told.append("at once"))
    assert told == ["one", "before the first statement", "at once"]
