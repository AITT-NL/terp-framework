"""What one reap cycle may change: abandoned work, and nothing else (ADR 0095).

A lease that was renewed, released or taken over since the scan is not abandoned, so its recovery
must not run, or must be undone. The reaper never waits for such a lease, because it can hold the
row that the worker saves next. A recovery that fails takes nothing from the others in its cycle,
in the ``leases.reap`` job as little as in the route and the command.
"""

from __future__ import annotations

import contextlib
import contextvars
import logging
import uuid
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine
from sqlmodel import Field, Session, SQLModel, create_engine, select

from terp.core import (
    AuditAction,
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    ConflictError,
    InMemoryLeaseStore,
    InProcessJobQueue,
    JobCatalog,
    JobContext,
    JobDefinition,
    JobEnvelope,
    Lease,
    LeaseResource,
    LeaseStore,
    acquire_lease,
    active_lease_store,
    enqueue,
    expired_leases,
    forfeit_lease,
    hold_lease,
    is_durable_lease_store,
    lease_for,
    purge_free_leases,
    register_lease_reaper,
    release_lease,
    renew_lease,
    write_transaction,
)
from terp.core._internal.job_runtime import run_job
from terp.core._internal.session_guard import WriteGuardedSession, fresh_write_scope
from terp.core.audit import set_audit_sink
from terp.core.jobs import configure_jobs
from terp.core.leases import configure_leases, registered_lease_reapers, reset_lease_reapers

from terp.capabilities.audit import AuditEvent, persist_audit
from terp.capabilities.leases import (
    LEASE_REAP,
    DatabaseLeaseStore,
    ReapResult,
    ResourceLease,
    reap_expired_leases,
)

_KIND = "_reaped_task"
_PRINTER = LeaseResource("_reaped_printer", "the only one")


class _Task(BaseTable, table=True):
    __tablename__ = _KIND
    status: str = Field(default="claimed", max_length=10)


class _TaskCreate(BaseSchema):
    status: str = Field(default="claimed", max_length=10)


class _TaskUpdate(BaseUpdateSchema):
    status: str | None = Field(default=None, max_length=10)


class _Tasks(BaseService[_Task, _TaskCreate, _TaskUpdate]):
    model = _Task

    def _after_write(self, session: Session, entity: _Task, action: AuditAction) -> None:
        if entity.status == "refused":
            raise ConflictError("Refused after the row and its audit record were staged.")

    def move(self, session: Session, task_id: uuid.UUID, status: str) -> None:
        row = self.get(session, task_id)
        self.update(session, row.id, _TaskUpdate(status=status, version=row.version))


class _Desk:
    """One database, one lease store and a clock that a test moves itself."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.now = datetime(2026, 1, 1, tzinfo=UTC)
        self.use(DatabaseLeaseStore(clock=lambda: self.now))

    def use(self, store: LeaseStore) -> None:
        self.store = store
        configure_leases(store)

    def session(self) -> Session:
        return WriteGuardedSession(self.engine)

    def elsewhere(self, work: Callable[[Session], object]) -> None:
        """Do *work* in one transaction of another process, also while the reaper is at work here."""

        def in_its_own_transaction() -> None:
            with self.session() as session, write_transaction(session):
                work(session)

        # An empty context: another process sees nothing of the scopes that are open here.
        contextvars.Context().run(in_its_own_transaction)

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)

    def claim(self, ttl_seconds: float = 60) -> tuple[uuid.UUID, Lease]:
        with self.session() as session:
            task = _Tasks().create(session, _TaskCreate())
            resource = LeaseResource.for_row(task)
            lease = self.store.acquire(session, resource, holder="worker", ttl_seconds=ttl_seconds)
            assert lease is not None
            return task.id, lease

    def reap(self, kind: str | None = None) -> ReapResult:
        """One cycle of the route or the command, beside whatever this test has open."""
        with self.session() as session, fresh_write_scope():
            return reap_expired_leases(session, self.store, kind=kind)

    def reap_in_the_job(self, **payload: object) -> None:
        run_job(
            JobEnvelope(name=LEASE_REAP.name, payload=payload, actor_id=uuid.uuid4()),
            session_factory=self.session,
        )

    def status(self, task_id: uuid.UUID) -> str:
        with self.session() as session:
            return _Tasks().get(session, task_id).status

    def expired(self) -> list[str]:
        with self.session() as session:
            return [lease.resource.key for lease in self.store.expired(session)]


def _requeue(session: Session, lease: Lease) -> None:
    _Tasks().move(session, uuid.UUID(lease.resource.key), "queued")


class _TasksThatGiveTheLeaseBack(_Tasks):
    """A service that keeps the row and its lease together: who leaves ``claimed`` is done with it."""

    def _after_write(self, session: Session, entity: _Task, action: AuditAction) -> None:
        super()._after_write(session, entity, action)
        held = lease_for(session, LeaseResource.for_row(entity), holder="worker")
        if entity.status != "claimed" and held is not None:
            release_lease(session, held)


def _requeue_and_give_back(session: Session, lease: Lease) -> None:
    _TasksThatGiveTheLeaseBack().move(session, uuid.UUID(lease.resource.key), "queued")


def _requeue_and_give_back_twice(session: Session, lease: Lease) -> None:
    """The service has done it already, and the recovery makes sure."""
    _requeue_and_give_back(session, lease)
    assert not release_lease(session, lease)


def _requeue_and_forfeit(session: Session, lease: Lease) -> None:
    _requeue(session, lease)
    assert forfeit_lease(session, lease)


def _finish_the_work_here(session: Session, lease: Lease) -> None:
    with hold_lease(session, lease.resource, holder="reaper", ttl_seconds=60):
        _requeue(session, lease)


def _hand_over(session: Session, lease: Lease) -> None:
    assert acquire_lease(session, lease.resource, holder="standby", ttl_seconds=60)
    _requeue(session, lease)


_ENDS_THE_LEASE = [
    _requeue_and_give_back,
    _requeue_and_give_back_twice,
    _requeue_and_forfeit,
    _finish_the_work_here,
    _hand_over,
]


def _problems(caplog: pytest.LogCaptureFixture) -> list[str]:
    """What the reaper logged as a problem. Other loggers may be on in a full run."""
    return [
        record.getMessage()
        for record in caplog.records
        if record.name.startswith("terp.capabilities.leases") and record.levelno >= logging.WARNING
    ]


class _Payload(BaseSchema):
    key: str = Field(max_length=36)


def _takes_the_lease_and_finishes(context: JobContext, payload: _Payload) -> None:
    resource = LeaseResource(_KIND, payload.key)
    with hold_lease(context.session, resource, holder="next", ttl_seconds=60):
        _Tasks().move(context.session, uuid.UUID(payload.key), "done")


def _writes_another_row(context: JobContext, payload: _Payload) -> None:
    _Tasks().create(context.session, _TaskCreate(status="done"))


def _takes_the_lease_and_fails(context: JobContext, payload: _Payload) -> None:
    with hold_lease(
        context.session, LeaseResource(_KIND, payload.key), holder="next", ttl_seconds=60
    ):
        raise RuntimeError("the job is broken")


_FINISH = JobDefinition(
    name="_reaped.finish", payload_schema=_Payload, handler=_takes_the_lease_and_finishes
)
_RECORD = JobDefinition(name="_reaped.record", payload_schema=_Payload, handler=_writes_another_row)
_FAIL = JobDefinition(
    name="_reaped.fail", payload_schema=_Payload, handler=_takes_the_lease_and_fails
)


def _desk(url: str) -> Iterator[_Desk]:
    before = dict(registered_lease_reapers())
    reset_lease_reapers()
    # A session that waits for a lock of its own thread would wait for ever: fail instead.
    options = {} if url.startswith("sqlite") else {"options": "-c lock_timeout=2000"}
    engine = create_engine(url, connect_args=options)
    tables = [model.__table__ for model in (_Task, ResourceLease, AuditEvent)]
    SQLModel.metadata.create_all(engine, tables=tables)
    in_process = InProcessJobQueue(session_factory=lambda: WriteGuardedSession(engine))
    configure_jobs(JobCatalog([LEASE_REAP, _FINISH, _RECORD, _FAIL]), queue=in_process)
    try:
        yield _Desk(engine)
    finally:
        engine.dispose()
        reset_lease_reapers()
        for kind, reaper in before.items():
            register_lease_reaper(kind, reaper)


@pytest.fixture
def desk(terp_db_url: str) -> Iterator[_Desk]:
    yield from _desk(terp_db_url)


@pytest.fixture
def postgres_desk(terp_pg_url: str) -> Iterator[_Desk]:
    yield from _desk(terp_pg_url)


@pytest.fixture(params=["database", "memory"])
def any_desk(request: pytest.FixtureRequest, desk: _Desk) -> _Desk:
    """An app tests its recovery with the in-memory store, so that one counts too."""
    if request.param == "memory":
        desk.use(InMemoryLeaseStore(clock=lambda: desk.now))
    return desk


# --------------------------------------------------------------------------- #
# Work that is not abandoned is left alone
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("saves", ["another row", "the leased row"])
@pytest.mark.parametrize("takes_it_over", [False, True])
def test_a_worker_that_renews_and_saves_is_not_disturbed_by_the_reaper(
    postgres_desk: _Desk, saves: str, takes_it_over: bool
) -> None:
    """The reaper still reads the old expiry, because the renewal is not committed yet.

    It holds the row that the worker saves next, so it must not wait for the worker. Nor may a
    recovery that wants the lease for itself: it hears at once that it cannot have it."""
    desk = postgres_desk
    answers: list[Lease | None] = []

    def recover(session: Session, lease: Lease) -> None:
        _requeue(session, lease)
        if takes_it_over:
            answers.append(acquire_lease(session, lease.resource, holder="standby", ttl_seconds=60))

    register_lease_reaper(_KIND, recover)
    task_id, lease = desk.claim(ttl_seconds=60)
    desk.advance(50)
    with desk.session() as worker, write_transaction(worker):
        assert desk.store.renew(worker, lease, ttl_seconds=60) is not None
        desk.advance(20)
        assert desk.expired() == [str(task_id)]
        assert desk.reap() == ReapResult(scanned=1, skipped=1)
        assert answers == ([None] if takes_it_over else [])
        if saves == "the leased row":
            _Tasks().move(worker, task_id, "done")
        else:
            _Tasks().create(worker, _TaskCreate(status="result"))

    assert desk.status(task_id) == ("done" if saves == "the leased row" else "claimed")
    assert desk.expired() == []


def _renewed(desk: _Desk, session: Session, lease: Lease) -> None:
    desk.now -= timedelta(seconds=2)  # Renewed just before it expired, by a clock that is behind.
    assert desk.store.renew(session, lease, ttl_seconds=60)
    desk.now += timedelta(seconds=2)


def _released(desk: _Desk, session: Session, lease: Lease) -> None:
    assert desk.store.release(session, lease)


def _taken_over(desk: _Desk, session: Session, lease: Lease) -> None:
    assert desk.store.acquire(session, lease.resource, holder="successor", ttl_seconds=60)


def _taken_again_and_expired(desk: _Desk, session: Session, lease: Lease) -> None:
    """By the same worker: a new grant, which the next cycle reads for itself."""
    assert desk.store.acquire(session, lease.resource, holder=lease.holder, ttl_seconds=1)
    desk.advance(2)


def _recovered_by_another_cycle(desk: _Desk, session: Session, lease: Lease) -> None:
    assert desk.store.forfeit(session, lease)


_CHANGES = [
    _renewed,
    _released,
    _taken_over,
    _taken_again_and_expired,
    _recovered_by_another_cycle,
]


@pytest.mark.parametrize("change", _CHANGES)
def test_a_lease_that_changed_after_the_scan_is_not_recovered(
    any_desk: _Desk,
    monkeypatch: pytest.MonkeyPatch,
    change: Callable[[_Desk, Session, Lease], None],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="terp.capabilities.leases")
    desk = any_desk
    ran: list[Lease] = []
    register_lease_reaper(_KIND, lambda session, lease: ran.append(lease))
    _, lease = desk.claim(ttl_seconds=60)
    desk.advance(61)
    scan = desk.store.expired

    def scan_then_change(session: Session, **bounds: object) -> tuple[Lease, ...]:
        found = scan(session, **bounds)
        desk.elsewhere(lambda other: change(desk, other, lease))
        return found

    monkeypatch.setattr(desk.store, "expired", scan_then_change)
    result = desk.reap()
    assert ran == []
    assert result == ReapResult(scanned=1, skipped=1)
    assert "not abandoned after all" in caplog.text


@pytest.mark.parametrize("requeue", [_requeue, *_ENDS_THE_LEASE])
@pytest.mark.parametrize("change", _CHANGES)
def test_a_recovery_is_undone_when_the_lease_changed_while_it_ran(
    any_desk: _Desk,
    change: Callable[[_Desk, Session, Lease], None],
    requeue: Callable[[Session, Lease], None],
) -> None:
    """Whatever the recovery does with the lease itself: the grant that it was called for is gone."""
    desk = any_desk
    task_id, _ = desk.claim(ttl_seconds=60)

    def recover(session: Session, lease: Lease) -> None:
        desk.elsewhere(lambda other: change(desk, other, lease))
        requeue(session, lease)

    register_lease_reaper(_KIND, recover)
    desk.advance(61)
    result = desk.reap()
    assert desk.status(task_id) == "claimed"
    assert result == ReapResult(scanned=1, skipped=1)
    if change in (_renewed, _taken_over):
        with desk.session() as session:
            assert lease_for(session, LeaseResource(_KIND, str(task_id))), "its user keeps it"


def test_a_recovery_that_meets_the_finished_work_is_no_failure(
    any_desk: _Desk, caplog: pytest.LogCaptureFixture
) -> None:
    """The worker was slow and not dead: it saves and releases while the recovery is under way."""
    desk = any_desk
    task_id, _ = desk.claim(ttl_seconds=60)

    def finish(worker: Session) -> None:
        _TasksThatGiveTheLeaseBack().move(worker, task_id, "done")

    def recover(session: Session, lease: Lease) -> None:
        row = _Tasks().get(session, task_id)
        desk.elsewhere(finish)
        _Tasks().update(session, row.id, _TaskUpdate(status="queued", version=row.version))

    register_lease_reaper(_KIND, recover)
    desk.advance(61)
    assert desk.reap() == ReapResult(scanned=1, skipped=1)
    assert desk.status(task_id) == "done"
    assert _problems(caplog) == []


def test_a_successor_is_seen_also_when_the_recovery_ended_the_lease_first(any_desk: _Desk) -> None:
    """A job of the recovery took the lease and failed, so that end was undone."""
    desk = any_desk
    task_id, _ = desk.claim(ttl_seconds=60)

    def recover(session: Session, lease: Lease) -> None:
        with contextlib.suppress(RuntimeError):
            enqueue(session, job=_FAIL, payload=_Payload(key=lease.resource.key))
        desk.elsewhere(lambda other: _taken_over(desk, other, lease))
        _requeue(session, lease)

    register_lease_reaper(_KIND, recover)
    desk.advance(61)
    assert desk.reap() == ReapResult(scanned=1, skipped=1)
    assert desk.status(task_id) == "claimed"


def _had_for_a_moment(desk: _Desk, session: Session, lease: Lease) -> None:
    """By a job that a queue sent at once: the recovery is not saved yet, so it finds nothing to do."""
    early = desk.store.acquire(session, lease.resource, holder="early", ttl_seconds=60)
    assert early and desk.store.release(session, early)


@pytest.mark.parametrize(
    ("change", "nobody_has_it"),
    [(_released, True), (_had_for_a_moment, True), (_taken_over, False)],
)
def test_the_log_tells_when_no_later_cycle_finds_the_work(
    any_desk: _Desk,
    change: Callable[[_Desk, Session, Lease], None],
    nobody_has_it: bool,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The lease ended, and the reaper cannot see whether the work was finished."""
    caplog.set_level(logging.INFO, logger="terp.capabilities.leases")
    desk = any_desk
    task_id, _ = desk.claim(ttl_seconds=60)

    def recover(session: Session, lease: Lease) -> None:
        desk.elsewhere(lambda other: change(desk, other, lease))
        _requeue(session, lease)

    register_lease_reaper(_KIND, recover)
    desk.advance(61)
    assert desk.reap() == ReapResult(scanned=1, skipped=1)
    assert desk.status(task_id) == "claimed" and desk.expired() == []
    told = [r.getMessage() for r in caplog.records if r.name.startswith("terp.capabilities.leases")]
    assert ["no later cycle finds this lease" in line for line in told] == [nobody_has_it]
    assert _problems(caplog) == []  # A neighbour that recovered it looks the same, so no alarm.


def test_the_end_of_another_lease_does_not_count(any_desk: _Desk) -> None:
    """A recovery may clear a second lease that expired. That says nothing about its own."""
    desk = any_desk
    task_id, _ = desk.claim(ttl_seconds=60)
    with desk.session() as session:
        printer = desk.store.acquire(session, _PRINTER, holder="worker", ttl_seconds=60)

    def recover(session: Session, lease: Lease) -> None:
        desk.elsewhere(lambda other: _released(desk, other, lease))
        assert forfeit_lease(session, printer)
        _requeue(session, lease)

    register_lease_reaper(_KIND, recover)
    desk.advance(61)
    assert desk.reap(_KIND) == ReapResult(scanned=1, skipped=1)
    assert desk.status(task_id) == "claimed"


# --------------------------------------------------------------------------- #
# A recovery may end the lease itself
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("recover", _ENDS_THE_LEASE)
def test_a_recovery_that_ends_the_lease_itself_is_kept(
    any_desk: _Desk,
    recover: Callable[[Session, Lease], None],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The lease is not there any more after it, and nobody else did that."""
    desk = any_desk
    register_lease_reaper(_KIND, recover)
    first, second = (desk.claim(ttl_seconds=ttl)[0] for ttl in (10, 20))
    desk.advance(11)
    assert desk.reap() == ReapResult(scanned=1, recovered=1)
    desk.advance(10)
    desk.reap_in_the_job()

    assert [desk.status(task) for task in (first, second)] == ["queued", "queued"]
    with desk.session() as session:
        left = lease_for(session, LeaseResource(_KIND, str(second)))
    assert (left.holder if left else None) == ("standby" if recover is _hand_over else None)
    assert desk.reap() == ReapResult()
    assert _problems(caplog) == []


@pytest.mark.parametrize("recover", _ENDS_THE_LEASE)
def test_a_recovery_that_ends_the_lease_and_then_fails_is_a_failure(
    any_desk: _Desk,
    recover: Callable[[Session, Lease], None],
    caplog: pytest.LogCaptureFixture,
) -> None:
    desk = any_desk
    task_id, _ = desk.claim(ttl_seconds=60)

    def recover_and_fail(session: Session, lease: Lease) -> None:
        recover(session, lease)
        raise RuntimeError("the recovery is broken")

    register_lease_reaper(_KIND, recover_and_fail)
    desk.advance(61)
    assert desk.reap() == ReapResult(scanned=1, failed=1)
    assert desk.status(task_id) == "claimed"
    assert len(_problems(caplog)) == 1


def test_a_recovery_reaches_the_store_of_the_app(any_desk: _Desk) -> None:
    """It may ask everything else as before, and take and give back a lease on something else.

    That leaves its own lease as it is."""
    desk = any_desk
    task_id, lease = desk.claim(ttl_seconds=60)
    answers: list[object] = []

    def recover(session: Session, lease: Lease) -> None:
        answers.append(renew_lease(session, lease, ttl_seconds=60))
        answers.append(expired_leases(session))
        answers.append(purge_free_leases(session, idle_seconds=3600))
        answers.append(is_durable_lease_store(active_lease_store()))
        with hold_lease(session, _PRINTER, holder="reaper", ttl_seconds=60):
            _requeue(session, lease)
        answers.append(lease_for(session, lease.resource))

    register_lease_reaper(_KIND, recover)
    desk.advance(61)
    assert desk.reap() == ReapResult(scanned=1, recovered=1)
    assert answers == [None, (lease,), 0, is_durable_lease_store(desk.store), lease]
    assert active_lease_store() is desk.store
    with desk.session() as session:
        assert lease_for(session, _PRINTER) is None


class _WithoutTheClock:
    """A store that an app puts around another one. It does not pass on the clock of that one."""

    clock = staticmethod(lambda: datetime(2020, 1, 1, tzinfo=UTC))

    def __init__(self, store: LeaseStore) -> None:
        self._store = store

    def __getattr__(self, name: str) -> object:
        return getattr(self._store, name)


class _WithoutARecord(InMemoryLeaseStore):
    """A store that forgets a lease when it ends, so the next one has the same epoch."""

    def forfeit(self, session: Session, lease: Lease) -> bool:
        return super().forfeit(session, lease) and self._entries.pop(lease.resource) is not None

    def release(self, session: Session, lease: Lease) -> bool:
        return super().release(session, lease) and self._entries.pop(lease.resource) is not None


@pytest.mark.parametrize("own", ["without the clock", "without a record"])
@pytest.mark.parametrize("recover", [_requeue, _finish_the_work_here])
def test_a_recovery_works_with_a_store_of_the_app(
    desk: _Desk, recover: Callable[[Session, Lease], None], own: str
) -> None:
    if own == "without the clock":
        desk.use(_WithoutTheClock(desk.store))
    else:
        desk.use(_WithoutARecord(clock=lambda: desk.now))
    register_lease_reaper(_KIND, recover)
    task_id, lease = desk.claim(ttl_seconds=60)
    desk.advance(61)
    assert desk.reap() == ReapResult(scanned=1, recovered=1)
    assert desk.status(task_id) == "queued"
    with desk.session() as session:
        assert lease_for(session, lease.resource) is None


@pytest.mark.parametrize("installed", ["another object", "none"])
@pytest.mark.parametrize("recover", _ENDS_THE_LEASE)
def test_a_script_may_reap_with_a_store_object_of_its_own(
    desk: _Desk, recover: Callable[[Session, Lease], None], installed: str
) -> None:
    """The leases are in the database, so the object that the app installed is not the only one."""
    register_lease_reaper(_KIND, recover)
    task_id, _ = desk.claim(ttl_seconds=60)
    desk.advance(61)
    other = DatabaseLeaseStore(clock=lambda: desk.now) if installed == "another object" else None
    configure_leases(other)
    assert desk.reap() == ReapResult(scanned=1, recovered=1)
    assert desk.status(task_id) == "queued"
    assert active_lease_store() is other


def test_a_recovery_may_work_as_long_as_the_worker_would(any_desk: _Desk) -> None:
    """It takes the lease over and reports with a heartbeat, which renews only when it is time."""
    desk = any_desk
    task_id, _ = desk.claim(ttl_seconds=60)

    def recover(session: Session, lease: Lease) -> None:
        with hold_lease(session, lease.resource, holder="reaper", ttl_seconds=60) as guard:
            taken = guard.lease
            desk.advance(10)
            assert guard.heartbeat() == taken
            desk.advance(30)
            assert guard.heartbeat().expires_at == desk.now + timedelta(seconds=60)
            _requeue(session, lease)

    register_lease_reaper(_KIND, recover)
    desk.advance(61)
    assert desk.reap() == ReapResult(scanned=1, recovered=1)
    assert desk.status(task_id) == "queued"


@pytest.mark.parametrize("ends", [_released, _taken_over])
def test_a_recovery_that_ends_the_lease_past_terp_core_is_a_failure(
    desk: _Desk,
    ends: Callable[[_Desk, Session, Lease], None],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The reaper cannot see who did that, so it undoes the recovery. The undo brings the lease
    back, so it was the recovery: the log says what to call instead, and nothing is lost."""
    task_id, _ = desk.claim(ttl_seconds=60)

    def recover(session: Session, lease: Lease) -> None:
        _requeue(session, lease)
        ends(desk, session, lease)  # With the store object, and in the transaction of the reaper.

    register_lease_reaper(_KIND, recover)
    desk.advance(61)
    assert desk.reap() == ReapResult(scanned=1, failed=1)
    assert desk.status(task_id) == "claimed" and desk.expired() == [str(task_id)]
    assert len(_problems(caplog)) == 1 and "release_lease" in caplog.text


def test_a_recovery_that_cannot_be_saved_is_a_failure(
    any_desk: _Desk, caplog: pytest.LogCaptureFixture
) -> None:
    """The lease is cleared by then, and the in-memory store does not take that back."""
    desk = any_desk
    task_id, _ = desk.claim(ttl_seconds=60)

    def recover_without_the_service(session: Session, lease: Lease) -> None:
        row = _Tasks().get(session, task_id)
        row.status = "queued"
        session.add(row)

    register_lease_reaper(_KIND, recover_without_the_service)
    desk.advance(61)
    assert desk.reap() == ReapResult(scanned=1, failed=1)
    assert desk.status(task_id) == "claimed"
    assert len(_problems(caplog)) == 1


# --------------------------------------------------------------------------- #
# A failing recovery undoes only its own work
# --------------------------------------------------------------------------- #
def _saves_and_fails(session: Session, task_id: uuid.UUID) -> None:
    _Tasks().move(session, task_id, "half")
    raise RuntimeError("the recovery is broken")


def _hides_a_refused_save(session: Session, task_id: uuid.UUID) -> None:
    try:
        _Tasks().move(session, task_id, "refused")
    except ConflictError:
        pass  # A refused save still refuses the transaction around it (ADR 0230).


_BROKEN = [_saves_and_fails, _hides_a_refused_save]


@pytest.mark.parametrize("broken", _BROKEN)
def test_in_the_job_a_failing_recovery_takes_nothing_from_the_others(
    any_desk: _Desk, broken: Callable[[Session, uuid.UUID], None]
) -> None:
    desk = any_desk
    set_audit_sink(persist_audit)
    first, failing, last = (desk.claim(ttl_seconds=ttl)[0] for ttl in (10, 20, 30))
    desk.advance(31)
    repaired = False

    def recover(session: Session, lease: Lease) -> None:
        if lease.resource.key == str(failing) and not repaired:
            broken(session, failing)
        else:
            _requeue(session, lease)

    register_lease_reaper(_KIND, recover)
    desk.reap_in_the_job()

    assert [desk.status(task) for task in (first, failing, last)] == ["queued", "claimed", "queued"]
    assert desk.expired() == [str(failing)]
    with desk.session() as session:
        updated = select(AuditEvent.target_id).where(AuditEvent.action == AuditAction.UPDATED.value)
        assert set(session.exec(updated).all()) == {str(first), str(last)}

    repaired = True
    desk.reap_in_the_job()
    assert desk.status(failing) == "queued" and desk.expired() == []


def test_a_lease_that_cannot_be_read_takes_nothing_from_the_others(
    any_desk: _Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = any_desk
    register_lease_reaper(_KIND, _requeue)
    first, second = (desk.claim(ttl_seconds=ttl)[0] for ttl in (10, 20))
    desk.advance(21)
    read = desk.store.lease_for

    def fail_once(session: Session, resource: LeaseResource, **more: object) -> Lease | None:
        monkeypatch.setattr(desk.store, "lease_for", read)
        raise RuntimeError("the connection is gone")

    monkeypatch.setattr(desk.store, "lease_for", fail_once)
    assert desk.reap() == ReapResult(scanned=2, recovered=1, failed=1)
    assert [desk.status(task) for task in (first, second)] == ["claimed", "queued"]


def test_the_job_reaps_one_kind_and_deletes_old_records_when_it_is_told_to(desk: _Desk) -> None:
    register_lease_reaper(_KIND, _requeue)
    with desk.session() as session:
        for key in ("given back", "kept"):
            lease = desk.store.acquire(
                session, LeaseResource(_PRINTER.kind, key), holder="worker", ttl_seconds=60
            )
            if key == "given back":
                desk.store.release(session, lease)
    task_id, _ = desk.claim(ttl_seconds=60)
    desk.advance(61)
    desk.reap_in_the_job(kind=_KIND, purge_idle_seconds=30)
    assert desk.status(task_id) == "queued"
    with desk.session() as session:
        left = set(session.exec(select(ResourceLease.resource_key, ResourceLease.holder)).all())
    assert left == {(str(task_id), None), ("kept", "worker")}


@pytest.mark.parametrize("broken", _BROKEN)
def test_a_cycle_inside_a_transaction_undoes_only_the_failing_recovery(
    any_desk: _Desk, broken: Callable[[Session, uuid.UUID], None]
) -> None:
    """An app may reap in a transaction of its own, which only the app may commit or undo."""
    desk = any_desk
    first, failing = (desk.claim(ttl_seconds=ttl)[0] for ttl in (10, 20))
    desk.advance(21)

    def recover(session: Session, lease: Lease) -> None:
        if lease.resource.key == str(failing):
            broken(session, failing)
        else:
            _requeue(session, lease)

    register_lease_reaper(_KIND, recover)
    with desk.session() as session, write_transaction(session):
        mine = _Tasks().create(session, _TaskCreate(status="mine")).id
        assert reap_expired_leases(session, desk.store) == ReapResult(
            scanned=2, recovered=1, failed=1
        )
    assert [desk.status(task) for task in (mine, first, failing)] == ["mine", "queued", "claimed"]
    assert desk.expired() == [str(failing)]


# --------------------------------------------------------------------------- #
# A recovery that enqueues, on the default queue
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("skip_locked", [False, True])
@pytest.mark.parametrize("job", [_FINISH, _RECORD], ids=["the same lease", "another row"])
def test_a_job_that_a_recovery_enqueues_does_not_wait_for_the_reaper(
    desk: _Desk, job: JobDefinition, skip_locked: bool
) -> None:
    """The in-process queue runs the job at once, in a session of its own beside the reaper's.

    So when a recovery starts, the reaper may hold neither a lease nor what it wrote for the lease
    before: on SQLite that is the whole database. A lease that this job took was ended by the
    recovery, which keeps what it wrote itself."""
    desk.use(DatabaseLeaseStore(clock=lambda: desk.now, skip_locked=skip_locked))

    def recover(session: Session, lease: Lease) -> None:
        enqueue(session, job=job, payload=_Payload(key=lease.resource.key))
        _Tasks().create(session, _TaskCreate(status="note"))

    register_lease_reaper(_KIND, recover)
    for ttl in (10, 20, 30, 40):
        desk.claim(ttl_seconds=ttl)
    desk.advance(21)
    assert desk.reap() == ReapResult(scanned=2, recovered=2)
    desk.advance(20)
    desk.reap_in_the_job()

    with desk.session() as session:
        statuses = Counter(session.exec(select(_Task.status)).all())
    assert statuses == (
        {"done": 4, "note": 4} if job is _FINISH else {"claimed": 4, "done": 4, "note": 4}
    )
    assert desk.expired() == []


@pytest.mark.parametrize("skip_locked", [False, True])
def test_the_scan_holds_no_lease(postgres_desk: _Desk, skip_locked: bool) -> None:
    """A worker that is late still gives its lease back while a reaper reads."""
    desk = postgres_desk
    desk.use(DatabaseLeaseStore(clock=lambda: desk.now, skip_locked=skip_locked))
    _, lease = desk.claim(ttl_seconds=10)
    desk.advance(11)
    with desk.session() as reaper:
        assert desk.store.expired(reaper) == (lease,)
        desk.elsewhere(lambda worker: release_lease(worker, lease))
        assert desk.store.expired(reaper) == ()
