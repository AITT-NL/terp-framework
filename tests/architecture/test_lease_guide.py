"""The safe last save ``terp guide leases`` prints, run as printed with a worker that stalls.

The epoch fence refuses a superseded worker's renewal, never its writes to the app's own
tables. So the guide prints a save that renews the lease in its own transaction, and says when a
job needs no such step. Both are held here on SQLite and PostgreSQL.
"""

from __future__ import annotations

import pathlib
import re
import runpy
import uuid
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine
from sqlalchemy.exc import OperationalError
from sqlmodel import Field, Session, SQLModel, create_engine, select

from terp.cli import guide
from terp.core import (
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    JobCatalog,
    JobContext,
    JobDefinition,
    JobEnvelope,
    LeaseLostError,
    LeaseResource,
    acquire_lease,
    hold_lease,
)
from terp.core._internal.job_runtime import run_job
from terp.core._internal.session_guard import WriteGuardedSession, fresh_write_scope
from terp.core.jobs import configure_jobs
from terp.core.testing import InstallLeases

from terp.capabilities.leases import DatabaseLeaseStore, ResourceLease

_NIGHTLY = LeaseResource("pipeline", "nightly")


class _Result(BaseTable, table=True):
    __tablename__ = "_lease_guide_result"
    saved_by: str = Field(max_length=16)


class _ResultCreate(BaseSchema):
    saved_by: str = Field(max_length=16)


class _ResultUpdate(BaseUpdateSchema):
    saved_by: str | None = Field(default=None, max_length=16)


def _nothing() -> None:
    """The worker does not stall here."""


class _Results(BaseService[_Result, _ResultCreate, _ResultUpdate]):
    """The service the printed run is given, with the two moments at which a worker can stall."""

    model = _Result

    def __init__(
        self,
        worker: str,
        *,
        at_work: Callable[[], None] = _nothing,
        at_save: Callable[[], None] = _nothing,
    ) -> None:
        self._worker, self._at_work, self._at_save = worker, at_work, at_save

    def calculate(self, record: str) -> _ResultCreate:
        if record == "last":  # after the last heartbeat of the loop
            self._at_work()
        return _ResultCreate(saved_by=self._worker)

    def create_many(
        self, session: Session, items: Iterable[_ResultCreate], *, batch_size: int = 16
    ) -> list[_Result]:
        self._at_save()
        return super().create_many(session, items, batch_size=batch_size)


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 1, 1, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def pass_the_expiry(self) -> None:
        self.now += timedelta(seconds=90)


@pytest.fixture
def clock(terp_leases: InstallLeases) -> _Clock:
    clock = _Clock()
    terp_leases(DatabaseLeaseStore(clock=clock))
    return clock


@pytest.fixture
def engine(terp_db_url: str) -> Iterator[Engine]:
    # A second worker that has to wait for a lock says so soon, instead of blocking the test.
    waits = {"timeout": 0.1} if terp_db_url.startswith("sqlite") else {"options": "-c lock_timeout=100"}
    engine = create_engine(terp_db_url, connect_args=waits)
    SQLModel.metadata.create_all(engine, tables=[_Result.__table__, ResourceLease.__table__])
    yield engine
    engine.dispose()


def _printed(name: str, tmp_path: pathlib.Path) -> Callable[..., None]:
    """The function *name* the guide prints, run from the guide's own text."""
    blocks = re.findall(r"^```python\n(.*?)^```$", guide("leases"), re.MULTILINE | re.DOTALL)
    printed = [block for block in blocks if f"def {name}(" in block]
    assert len(printed) == 1, f"`terp guide leases` prints no {name}, an example of a save that is safe"
    example = tmp_path / f"{name}.py"
    example.write_text(printed[0], encoding="utf-8")
    return runpy.run_path(str(example))[name]


def _saved(engine: Engine) -> list[str]:
    with Session(engine) as session:
        return [row.saved_by for row in session.exec(select(_Result))]


def _another_worker_has_to_wait(engine: Engine) -> None:
    with (
        fresh_write_scope(),
        WriteGuardedSession(engine) as session,
        pytest.raises(OperationalError, match="database is locked|lock timeout"),
    ):
        acquire_lease(session, _NIGHTLY, holder="second", ttl_seconds=60)


def test_the_printed_run_refuses_the_save_of_a_worker_that_was_replaced(
    engine: Engine, clock: _Clock, tmp_path: pathlib.Path
) -> None:
    run = _printed("run_nightly", tmp_path)

    def replaced() -> None:
        clock.pass_the_expiry()
        with WriteGuardedSession(engine) as session:
            run(session, _Results("second"), ["first", "last"], worker_id="second")

    with WriteGuardedSession(engine) as session, pytest.raises(LeaseLostError):
        run(session, _Results("first", at_work=replaced), ["first", "last"], worker_id="first")

    assert _saved(engine) == ["second", "second"]


def test_the_printed_save_keeps_the_work_until_it_is_committed(
    engine: Engine, clock: _Clock, tmp_path: pathlib.Path
) -> None:
    """A worker that stalls between the renewal and the commit is not overtaken either."""
    run = _printed("run_nightly", tmp_path)

    def stalled() -> None:
        clock.pass_the_expiry()
        _another_worker_has_to_wait(engine)

    with WriteGuardedSession(engine) as session:
        run(session, _Results("first", at_save=stalled), ["last"], worker_id="first")

    assert _saved(engine) == ["first"]


def test_the_printed_save_by_epoch_refuses_a_worker_that_was_replaced(
    engine: Engine, clock: _Clock, tmp_path: pathlib.Path
) -> None:
    """The lease was taken in an earlier transaction, so the save knows it by holder and epoch."""
    save = _printed("save_result", tmp_path)

    def saves(worker: str, epoch: int) -> None:
        with WriteGuardedSession(engine) as session:
            result = _ResultCreate(saved_by=worker)
            save(session, _Results(worker), result, resource=_NIGHTLY, worker_id=worker, epoch=epoch)

    def takes(worker: str) -> int:
        with WriteGuardedSession(engine) as session:
            lease = acquire_lease(session, _NIGHTLY, holder=worker, ttl_seconds=60)
            assert lease is not None
            return lease.epoch

    replaced = takes("first")
    clock.pass_the_expiry()
    successor = takes("second")

    with pytest.raises(LeaseLostError):
        saves("first", replaced)
    saves("second", successor)

    assert _saved(engine) == ["second"]


def test_a_job_that_takes_the_lease_itself_keeps_the_work_until_it_is_committed(
    engine: Engine, clock: _Clock
) -> None:
    def nightly(context: JobContext, _: BaseSchema) -> None:
        hold_lease(context.session, _NIGHTLY, holder="first", ttl_seconds=60)
        clock.pass_the_expiry()
        _another_worker_has_to_wait(engine)
        _Results("first").create(context.session, _ResultCreate(saved_by="first"))

    job = JobDefinition(name="pipeline.nightly", payload_schema=BaseSchema, handler=nightly)
    configure_jobs(JobCatalog([job]))
    run_job(
        JobEnvelope(name=job.name, payload={}, actor_id=uuid.uuid4()),
        session_factory=lambda: WriteGuardedSession(engine),
    )

    assert _saved(engine) == ["first"]
