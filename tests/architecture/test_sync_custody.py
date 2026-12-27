"""Source custody survives atomic jobs without committing their business writes."""

from __future__ import annotations

import threading
import time
import uuid
from queue import Queue

import pytest
from sqlalchemy import text
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from terp.core import (
    BaseSchema, JobCatalog, JobDefinition, JobEnvelope, LeaseHeldError, LeaseLostError,
    write_transaction,
)
from terp.core._internal.job_runtime import run_job
from terp.core._internal.session_guard import WriteGuardedSession, fresh_write_scope
from terp.core.jobs import configure_jobs
from terp.core.leases import configure_leases, reset_leases_runtime
from terp.capabilities.leases import DatabaseLeaseStore, ResourceLease, reap_expired_leases
from terp.capabilities.sync import (
    STATUS_FAILED, STATUS_RUNNING, STATUS_SUCCEEDED, SyncError, SyncMapping, SyncRecordLog, SyncRun,
)
from terp.capabilities.sync.leasing import (
    STALE_RUN_ERROR, SYNC_LEASE_TTL_SECONDS, hold_source, sync_source_resource,
)
from terp.capabilities.sync.schemas import SyncRunUpdate
from terp.capabilities.sync.service import SyncService, runs_service

from .test_sync import (
    _Customer, _CustomerCreate, _CustomerService, _FakeSource,
    _LeaseClock, _PushSource, _page, _record,
)


class _Payload(BaseSchema):
    pass


def _execute(engine, handler):
    job = JobDefinition(name="sync.custody-probe", payload_schema=_Payload, handler=handler)
    configure_jobs(JobCatalog([job]))
    run_job(
        JobEnvelope(name=job.name, payload={}, actor_id=uuid.uuid4()),
        session_factory=lambda: WriteGuardedSession(engine),
    )


def _tables(engine):
    SQLModel.metadata.create_all(engine, tables=[
        ResourceLease.__table__, SyncRun.__table__, SyncMapping.__table__,
        SyncRecordLog.__table__, _Customer.__table__,
    ])


@pytest.fixture
def custody(terp_validate_writes):
    clock = _LeaseClock()
    store = DatabaseLeaseStore(clock=clock)
    configure_leases(store)
    yield clock, store
    reset_leases_runtime()


@pytest.fixture
def postgres_engine(terp_pg_url):
    engine = create_engine(terp_pg_url, connect_args={
        "options": "-c lock_timeout=5000 -c statement_timeout=10000",
    })
    _tables(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def database(terp_db_url):
    engine = create_engine(terp_db_url)
    _tables(engine)
    yield engine
    engine.dispose()


def _resource():
    return sync_source_resource(tenant_scope="global", entity_type="customers")


def _create_local(session):
    return _CustomerService().create(
        session, _CustomerCreate(name="Synthetic", email="synthetic@example.test"),
    )


@pytest.mark.parametrize("shared_connection", [False, True], ids=["file", "static-pool"])
def test_sqlite_failure_releases_custody_without_committing_business_rows(
    tmp_path, custody, shared_connection,
):
    url = "sqlite://" if shared_connection else f"sqlite:///{tmp_path / 'custody.sqlite'}"
    options = {"poolclass": StaticPool} if shared_connection else {}
    engine = create_engine(url, **options)
    _tables(engine)
    _, store = custody

    class PartialPush(_PushSource):
        def push(self, session):
            super().push(session)
            raise SyncError("synthetic interrupted push")

    try:
        for _ in range(2):
            with pytest.raises(SyncError, match="interrupted push"):
                _execute(engine, lambda ctx, _: SyncService().push(ctx.session, PartialPush(1)))
            with Session(engine) as observer:
                assert store.lease_for(observer, _resource()) is None
                assert observer.exec(select(_Customer)).all() == []
                assert observer.exec(select(SyncMapping)).all() == []
                assert observer.exec(select(SyncRecordLog)).all() == []
        with Session(engine) as observer:
            assert [run.status for run in observer.exec(select(SyncRun)).all()] == [
                STATUS_FAILED, STATUS_FAILED,
            ]
    finally:
        engine.dispose()


def test_postgres_lease_and_heartbeat_are_visible_without_business_commit(postgres_engine, custody):
    engine = postgres_engine
    clock, store = custody

    def handler(ctx, _):
        guard = hold_source(ctx.session, tenant_scope="global", entity_type="customers", holder="worker")
        assert guard is not None
        try:
            with pytest.raises(LeaseHeldError):
                hold_source(ctx.session, tenant_scope="global", entity_type="customers", holder="contender")
            _create_local(ctx.session)
            with Session(engine) as observer:
                before = store.lease_for(observer, _resource())
                assert before is not None and before.holder == "worker"
                assert observer.exec(select(_Customer)).all() == []
            guard.heartbeat()  # The cheap path must not commit business data either.
            clock.advance(SYNC_LEASE_TTL_SECONDS / 2 + 1)
            guard.heartbeat()
            with Session(engine) as observer:
                after = store.lease_for(observer, _resource())
                assert after is not None and after.expires_at > before.expires_at
                assert observer.exec(select(_Customer)).all() == []
            guard.release()
            with Session(engine) as observer:
                assert store.lease_for(observer, _resource()) is not None
            raise SyncError("roll back the business unit")
        finally:
            guard.release()

    with pytest.raises(SyncError):
        _execute(engine, handler)
    with Session(engine) as observer:
        assert observer.exec(select(_Customer)).all() == []
        assert store.lease_for(observer, _resource()) is None


def test_direct_service_releases_source_custody_immediately(tmp_path, custody):
    engine = create_engine(f"sqlite:///{tmp_path / 'direct.sqlite'}")
    _tables(engine)
    _, store = custody
    try:
        with WriteGuardedSession(engine) as session:
            SyncService().pull(session, _FakeSource([_page(
                _record("direct", "v1", name="Direct", email="direct@example.test"),
            )]))
            assert store.lease_for(session, _resource()) is None
        with Session(engine) as observer:
            assert len(observer.exec(select(_Customer)).all()) == 1
            assert len(observer.exec(select(SyncMapping)).all()) == 1
            assert len(observer.exec(select(SyncRecordLog)).all()) == 1
    finally:
        engine.dispose()


@pytest.mark.parametrize("direction", ["pull", "push"])
def test_postgres_final_custody_check_refuses_a_successor_even_without_record_heartbeat(
    postgres_engine, custody, direction,
):
    engine = postgres_engine
    clock, store = custody

    def takeover():
        clock.advance(SYNC_LEASE_TTL_SECONDS + 1)
        with fresh_write_scope(), Session(engine) as other:
            assert store.acquire(other, _resource(), holder="successor", ttl_seconds=600) is not None

    class EmptyPull(_FakeSource):
        def pull(self, cursor):
            takeover()
            return _page()

    class FinishedPush(_PushSource):
        def push(self, session):
            result = super().push(session)
            takeover()
            return result

    source = EmptyPull([]) if direction == "pull" else FinishedPush(3)
    with pytest.raises(LeaseLostError):
        _execute(engine, lambda ctx, _: getattr(SyncService(), direction)(ctx.session, source))
    with Session(engine) as observer:
        assert observer.exec(select(_Customer)).all() == []
        assert store.lease_for(observer, _resource()).holder == "successor"
        run = observer.exec(select(SyncRun)).one()
        assert run.status == STATUS_FAILED
        assert run.updated_count == (3 if direction == "push" else 0)


def test_postgres_heartbeat_refuses_an_expired_holder_after_takeover(postgres_engine, custody):
    engine = postgres_engine
    clock, store = custody

    def handler(ctx, _):
        guard = hold_source(ctx.session, tenant_scope="global", entity_type="customers", holder="old")
        assert guard is not None
        _create_local(ctx.session)
        clock.advance(SYNC_LEASE_TTL_SECONDS + 1)
        with fresh_write_scope(), Session(engine) as other:
            assert store.acquire(other, _resource(), holder="new", ttl_seconds=600) is not None
        try:
            guard.heartbeat()
        finally:
            guard.release()

    with pytest.raises(LeaseLostError):
        _execute(engine, handler)
    with Session(engine) as observer:
        assert observer.exec(select(_Customer)).all() == []
        assert store.lease_for(observer, _resource()).holder == "new"


def test_postgres_final_fence_holds_until_business_commit(postgres_engine, custody):
    # A field lock in the same database must still permit custody to prove isolation.
    from .test_locked_fields import Ticket

    engine = postgres_engine
    Ticket.__table__.create(engine)
    clock, store = custody
    pid = Queue()
    result = Queue()
    errors = Queue()

    def contender():
        try:
            with Session(engine) as other:
                pid.put(other.scalar(text("SELECT pg_backend_pid()")))
                result.put(store.acquire(other, _resource(), holder="next", ttl_seconds=600))
        except BaseException as exc:
            errors.put(exc)

    worker = threading.Thread(target=contender, daemon=True)

    def handler(ctx, _):
        guard = hold_source(ctx.session, tenant_scope="global", entity_type="customers", holder="first")
        assert guard is not None
        _create_local(ctx.session)
        guard.check()
        clock.advance(SYNC_LEASE_TTL_SECONDS + 1)
        worker.start()
        backend_pid = pid.get(timeout=5)
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as observer:
            deadline = time.monotonic() + 5
            while observer.execute(text(
                "SELECT wait_event_type FROM pg_stat_activity WHERE pid=:pid"
            ), {"pid": backend_pid}).scalar_one() != "Lock":
                assert errors.empty()
                assert time.monotonic() < deadline, "successor did not wait on the commit fence"
                threading.Event().wait(0.01)
        assert result.empty()
        guard.release()  # Must not publish a free source while local data is uncommitted.

    try:
        _execute(engine, handler)
        worker.join(10)
        assert not worker.is_alive()
        if not errors.empty():
            raise errors.get_nowait()
        assert result.get_nowait() is not None
        with Session(engine) as observer:
            assert len(observer.exec(select(_Customer)).all()) == 1
            assert store.lease_for(observer, _resource()).holder == "next"
    finally:
        if worker.ident is not None:
            worker.join(10)


def test_postgres_shared_physical_connection_is_refused_before_business_commit(terp_pg_url, custody):
    engine = create_engine(terp_pg_url, poolclass=StaticPool)
    _tables(engine)

    def handler(ctx, _):
        _create_local(ctx.session)
        hold_source(ctx.session, tenant_scope="global", entity_type="customers", holder="unsafe-pool")

    try:
        with pytest.raises(RuntimeError, match="independent database connections"):
            _execute(engine, handler)
        with Session(engine) as observer:
            assert observer.exec(select(_Customer)).all() == []
            assert observer.exec(select(ResourceLease)).all() == []
    finally:
        engine.dispose()


def _open_run(engine, *, source="customers", tenant_scope="global"):
    with WriteGuardedSession(engine) as session:
        return runs_service().open(
            session, tenant_scope=tenant_scope, tenant_id=None, source=source,
        ).id


def _abandoned_run(engine, custody):
    """The run of a worker that died: still ``running``, and its lease has expired."""
    clock, store = custody
    with Session(engine) as session:
        store.acquire(session, _resource(), holder="dead", ttl_seconds=SYNC_LEASE_TTL_SECONDS)
    run_id = _open_run(engine)
    clock.advance(SYNC_LEASE_TTL_SECONDS + 1)
    return run_id


def _verdicts(engine):
    with Session(engine) as session:
        return {run.id: (run.status, run.error) for run in session.exec(select(SyncRun)).all()}


@pytest.mark.parametrize("direction", ["pull", "push"])
def test_the_next_sync_closes_the_run_a_dead_worker_left(database, custody, direction):
    dead = _abandoned_run(database, custody)
    other_source = _open_run(database, source="orders")
    other_tenant = _open_run(database, tenant_scope=str(uuid.uuid4()))
    source = _FakeSource([_page()]) if direction == "pull" else _PushSource(1)

    with WriteGuardedSession(database) as session:
        following = getattr(SyncService(), direction)(session, source).id

    assert _verdicts(database) == {
        dead: (STATUS_FAILED, STALE_RUN_ERROR),
        other_source: (STATUS_RUNNING, None),
        other_tenant: (STATUS_RUNNING, None),
        following: (STATUS_SUCCEEDED, None),
    }


def test_a_job_closes_the_abandoned_run_when_it_commits(database, custody):
    dead = _abandoned_run(database, custody)

    def failing(ctx, _):
        SyncService().pull(ctx.session, _FakeSource([_page()]))
        raise SyncError("the job failed after its sync")

    with pytest.raises(SyncError, match="after its sync"):
        _execute(database, failing)
    assert _verdicts(database) == {dead: (STATUS_RUNNING, None)}

    _execute(database, lambda ctx, _: SyncService().pull(ctx.session, _FakeSource([_page()])))
    verdicts = _verdicts(database)
    assert verdicts.pop(dead) == (STATUS_FAILED, STALE_RUN_ERROR)
    assert list(verdicts.values()) == [(STATUS_SUCCEEDED, None)]


@pytest.mark.parametrize("direction", ["pull", "push"])
def test_a_late_worker_keeps_the_verdict_of_its_successor(database, custody, direction):
    clock, _ = custody

    def successor():
        clock.advance(SYNC_LEASE_TTL_SECONDS + 1)
        with WriteGuardedSession(database) as session:
            SyncService().pull(session, _FakeSource([_page()]))

    class LatePull(_FakeSource):
        def pull(self, cursor):
            successor()
            return _page()

    class LatePush(_PushSource):
        def push(self, session):
            successor()
            return 1

    late = LatePull([]) if direction == "pull" else LatePush(1)
    with WriteGuardedSession(database) as session, pytest.raises(LeaseLostError):
        getattr(SyncService(), direction)(session, late)
    assert sorted(_verdicts(database).values()) == [
        (STATUS_FAILED, STALE_RUN_ERROR), (STATUS_SUCCEEDED, None),
    ]


def _following_sync(engine):
    with fresh_write_scope(), WriteGuardedSession(engine) as session:
        return SyncService().pull(session, _FakeSource([_page()])).status


def test_postgres_a_sync_does_not_wait_for_a_late_worker_that_closes_its_own_run(
    postgres_engine, custody,
):
    engine = postgres_engine
    late = _abandoned_run(engine, custody)
    with WriteGuardedSession(engine) as session, write_transaction(session):
        run = runs_service().get(session, late)
        runs_service().update(session, late, SyncRunUpdate(
            status=STATUS_FAILED, error="its own verdict", version=run.version,
        ))
        # The late worker has not committed yet. Waiting for it would end in a lock timeout.
        assert _following_sync(engine) == STATUS_SUCCEEDED
    verdicts = _verdicts(engine)
    assert verdicts.pop(late) == (STATUS_FAILED, "its own verdict")
    assert list(verdicts.values()) == [(STATUS_SUCCEEDED, None)]


@pytest.mark.parametrize("successor", ["reaper", "next-sync"])
def test_postgres_a_stalled_job_does_not_hold_up_who_takes_over(postgres_engine, custody, successor):
    engine = postgres_engine
    clock, store = custody
    dead = _abandoned_run(engine, custody)

    class Stalled(_FakeSource):
        def pull(self, cursor):
            # The job has closed the dead run, not committed yet, and its own lease expires.
            clock.advance(SYNC_LEASE_TTL_SECONDS + 1)
            if successor == "reaper":
                with fresh_write_scope(), WriteGuardedSession(engine) as session:
                    assert reap_expired_leases(session, store).recovered == 1
            else:
                assert _following_sync(engine) == STATUS_SUCCEEDED
            return _page()

    with pytest.raises(LeaseLostError):
        _execute(engine, lambda ctx, _: SyncService().pull(ctx.session, Stalled([])))
    # The stalled job is undone, so the sync after it closes the dead run.
    assert _following_sync(engine) == STATUS_SUCCEEDED
    assert _verdicts(engine)[dead] == (STATUS_FAILED, STALE_RUN_ERROR)


def test_a_caught_source_error_stays_when_the_next_sync_follows_at_once(
    database, custody, monkeypatch,
):
    _, store = custody
    release = store.release
    followed = []

    def release_then_sync(session, lease):
        released = release(session, lease)
        if not followed:
            followed.append(True)
            assert _following_sync(database) == STATUS_SUCCEEDED
        return released

    class Broken(_FakeSource):
        def pull(self, cursor):
            raise SyncError("the source is down")

    def handler(ctx, _):
        with pytest.raises(SyncError):
            SyncService().pull(ctx.session, Broken([]))

    monkeypatch.setattr(store, "release", release_then_sync)
    _execute(database, handler)
    assert followed
    assert sorted(_verdicts(database).values()) == [
        (STATUS_FAILED, "the source is down"), (STATUS_SUCCEEDED, None),
    ]
