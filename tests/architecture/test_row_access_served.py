"""The owner read filter holds where the binding does not reach (ADR 0238).

The reader is a context variable, bound per request, per job and per realtime message. These
are the places code reaches past that binding without naming a control: a thread or a fresh
context reading through the session the kernel opened for a caller, a job enqueued under an
audit actor code rebound, a flush that runs inside a vouched read, and a realtime recheck
made on the transport's public route. Each is refused, or reads as the caller it serves.
"""

from __future__ import annotations

import asyncio
import contextvars
import io
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar

import pytest
from sqlalchemy import Engine
from sqlmodel import Field, Session, select

from terp.capabilities.files import (
    FileRef,
    FileService,
    LocalFilesystemStorage,
    reset_file_scanner,
    reset_storage_backend,
    set_storage_backend,
)
from terp.capabilities.files.links import open_link, seal_link
from terp.capabilities.jobs_celery import CeleryJobQueue
from terp.capabilities.outbox import OutboxJobQueue
from terp.capabilities.realtime import ConnectionTicket, RealtimeChannel, register_channel
from terp.capabilities.realtime.router import _validate_live
from terp.core import (
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    Principal,
    Roles,
    RowAccess,
)
from terp.core._internal.job_runtime import run_job
from terp.core._internal.row_reader import bind_request_reader, serves_a_caller, vouched_owner_read
from terp.core._internal.session_guard import WriteGuardedSession
from terp.core.audit import bind_audit_actor
from terp.core.jobs import (
    InProcessJobQueue,
    JobCatalog,
    JobQueue,
    JobDefinition,
    JobEnvelope,
    active_job_queue,
    configure_jobs,
    enqueue,
)
from terp.core.permissions import Role
from terp.core.row_access import _serve

from . import test_realtime_revocation as realtime_tests
from . import test_row_access as row_access_tests
from .test_row_access import ALICE, BOB, _Create, _Private, _Privates, _seed

#: The fixtures this file shares: an engine with the owner tables, and a live realtime app.
engine = row_access_tests.engine
live = realtime_tests.live
VIEWER = Role("viewer", 10)


def _read(session: Session) -> set[str]:
    return {row.label for row in session.exec(select(_Private)).all()}


# --------------------------------------------------------------------------- #
# a session the kernel opened for a caller, read where the binding does not reach
# --------------------------------------------------------------------------- #
def test_a_served_session_read_off_the_bound_context_sees_no_owner_row(engine: Engine) -> None:
    _seed(engine, _Privates(), ALICE, BOB, None)
    with WriteGuardedSession(engine) as session, bind_request_reader(ALICE, VIEWER):
        _serve(session)
        assert _read(session) == {str(ALICE)}

        def elsewhere() -> set[str]:
            return _read(session)

        def as_bob() -> set[str]:
            with bind_audit_actor(BOB):  # the audit actor decides nothing in a served session
                return _read(session)

        async def on_the_loops_executor() -> set[str]:
            return await asyncio.get_running_loop().run_in_executor(None, elsewhere)

        with ThreadPoolExecutor(max_workers=1) as pool:
            assert pool.submit(elsewhere).result() == set()
        assert contextvars.Context().run(elsewhere) == set()
        assert contextvars.Context().run(as_bob) == set()
        assert asyncio.run(on_the_loops_executor()) == set()


def test_a_session_no_caller_is_served_by_is_not_narrowed_off_context(engine: Engine) -> None:
    """A script's own session: nothing to narrow to, as before, in any context."""
    _seed(engine, _Privates(), ALICE, BOB)
    with WriteGuardedSession(engine) as session:
        assert contextvars.Context().run(_read, session) == {str(ALICE), str(BOB)}


def test_the_request_session_and_a_jobs_session_serve_a_caller(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from terp.core import db

    monkeypatch.setattr(db, "get_engine", lambda: engine)
    sessions = db.get_session()
    assert serves_a_caller(next(sessions))
    sessions.close()

    served: list[bool] = []
    job = JobDefinition(
        name="ras.served",
        payload_schema=_Create,
        handler=lambda ctx, _payload: served.append(serves_a_caller(ctx.session)),
    )
    configure_jobs(JobCatalog([job]))
    run_job(
        JobEnvelope(name="ras.served", payload={"label": "x"}, actor_id=ALICE),
        session_factory=lambda: WriteGuardedSession(engine),
    )
    assert served == [True]


# --------------------------------------------------------------------------- #
# a job runs as the caller that enqueues it
# --------------------------------------------------------------------------- #
def _recording_job(seen: list[uuid.UUID | None]) -> JobDefinition:
    return JobDefinition(
        name="ras.recorded",
        payload_schema=_Create,
        handler=lambda ctx, _payload: seen.append(ctx.actor_id),
    )


def _inline(engine: Engine) -> InProcessJobQueue:
    return InProcessJobQueue(session_factory=lambda: WriteGuardedSession(engine))


def test_a_job_enqueued_under_a_rebound_actor_is_refused(engine: Engine) -> None:
    seen: list[uuid.UUID | None] = []
    job = _recording_job(seen)
    configure_jobs(JobCatalog([job]), queue=_inline(engine))
    with WriteGuardedSession(engine) as session, bind_request_reader(ALICE, VIEWER), bind_audit_actor(ALICE):
        with bind_audit_actor(BOB), pytest.raises(PermissionDeniedError) as refused:
            enqueue(session, job=job, payload={"label": "x"})
        assert refused.value.log_context["reason"] == "job_actor_is_not_the_reader"
        assert "enqueue outside bind_audit_actor" in refused.value.log_context["remedy"]
        assert seen == []
        enqueue(session, job=job, payload={"label": "x"})
    assert seen == [ALICE]


def test_where_nothing_is_bound_a_job_runs_as_the_actor_bound_there(engine: Engine) -> None:
    """A schedule or a command binds who the work runs as; no reader is bound to differ."""
    seen: list[uuid.UUID | None] = []
    job = _recording_job(seen)
    configure_jobs(JobCatalog([job]), queue=_inline(engine))
    with WriteGuardedSession(engine) as session, bind_audit_actor(BOB):
        enqueue(session, job=job, payload={"label": "x"})
    assert seen == [BOB]


def _fake_celery() -> Any:
    class _Sent:
        id = "sent"

    class _Celery:
        sent: list[str] = []

        def send_task(self, name: str, **_kwargs: object) -> _Sent:
            self.sent.append(name)
            return _Sent()

    return _Celery()


@pytest.mark.parametrize("queue", ["in-process", "outbox", "celery"])
def test_an_envelope_built_by_hand_runs_as_the_reader_or_not_at_all(engine: Engine, queue: str) -> None:
    seen: list[uuid.UUID | None] = []
    job = _recording_job(seen)
    celery = _fake_celery()
    adapter = {
        "in-process": _inline(engine),
        "outbox": OutboxJobQueue(),
        "celery": CeleryJobQueue(celery),
    }[queue]
    configure_jobs(JobCatalog([job]), queue=adapter)
    envelope = JobEnvelope(name="ras.recorded", payload={"label": "x"}, actor_id=BOB)
    with WriteGuardedSession(engine) as session, bind_request_reader(ALICE, VIEWER):
        with pytest.raises(PermissionDeniedError):
            active_job_queue().enqueue(session, envelope)
        assert not session.new
    assert seen == [] and celery.sent == []


class _UncheckingQueue(JobQueue):
    """An app's own queue, which knows nothing of readers."""

    def __init__(self) -> None:
        self.seen: list[JobEnvelope] = []

    def enqueue(self, session: Session, envelope: JobEnvelope) -> str:
        self.seen.append(envelope)
        return "queued"


def test_enqueue_refuses_before_any_queue_sees_the_envelope(engine: Engine) -> None:
    """The producer's own check, which holds whatever queue the app wired."""
    queue = _UncheckingQueue()
    job = _recording_job([])
    configure_jobs(JobCatalog([job]), queue=queue)
    with WriteGuardedSession(engine) as session, bind_request_reader(ALICE, VIEWER):
        with bind_audit_actor(BOB), pytest.raises(PermissionDeniedError):
            enqueue(session, job=job, payload={"label": "x"})
        assert queue.seen == []
        with bind_audit_actor(ALICE):
            enqueue(session, job=job, payload={"label": "x"})
    assert [envelope.actor_id for envelope in queue.seen] == [ALICE]


# --------------------------------------------------------------------------- #
# a vouched read authorizes one read, never a write flushed inside it
# --------------------------------------------------------------------------- #
class _Pointer(BaseTable, table=True):
    __tablename__ = "_ras_pointer"
    row_access: ClassVar[RowAccess] = RowAccess.shared(reason="a test's pointers, read by every caller")
    target_id: uuid.UUID | None = Field(default=None, foreign_key="_ra_private.id")


class _PointerCreate(BaseSchema):
    target_id: uuid.UUID | None = None


class _Pointers(BaseService[_Pointer, _PointerCreate, BaseUpdateSchema]):
    model = _Pointer


@pytest.mark.parametrize("session_type", [Session, WriteGuardedSession])
def test_a_reference_written_inside_a_vouched_read_is_checked_without_the_vouch(
    engine: Engine, session_type: type[Session]
) -> None:
    """The kernel's reference check (ADR 0178) looks its target up as a check inside a flush."""
    _seed(engine, _Privates(), BOB)
    with Session(engine) as session:
        bobs = session.exec(select(_Private.id)).one()
    with session_type(engine) as session, bind_request_reader(ALICE, VIEWER), bind_audit_actor(ALICE):
        with vouched_owner_read(_Private), pytest.raises(ConflictError) as refused:
            _Pointers().create(session, _PointerCreate(target_id=bobs))
    assert refused.value.log_context["reason"] == "reference_out_of_scope"


class _Receipt(BaseTable, table=True):
    __tablename__ = "_ras_receipt"
    row_access: ClassVar[RowAccess] = RowAccess.shared(reason="a test's receipts, read by every caller")
    label: str = Field(default="", max_length=50)
    attachment: uuid.UUID | None = FileRef()


class _ReceiptCreate(BaseSchema):
    label: str = Field(default="", max_length=50)
    attachment: uuid.UUID | None = None


class _ReceiptUpdate(BaseUpdateSchema):
    label: str | None = Field(default=None, max_length=50)


class _Receipts(BaseService[_Receipt, _ReceiptCreate, _ReceiptUpdate]):
    model = _Receipt


@pytest.fixture
def blobs(tmp_path: Path) -> Iterator[None]:
    reset_file_scanner()
    set_storage_backend(LocalFilesystemStorage(tmp_path / "blobs"))
    yield
    reset_storage_backend()
    reset_file_scanner()


def _files(engine: Engine) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID]:
    """Alice's file on a receipt of hers, a second receipt with none, and Bob's file."""
    with WriteGuardedSession(engine) as session, bind_audit_actor(ALICE):
        mine = FileService().store(
            session, filename="a.txt", content_type="text/plain", source=io.BytesIO(b"alice's")
        ).id
        own = _Receipts().create(session, _ReceiptCreate(label="own", attachment=mine)).id
        target = _Receipts().create(session, _ReceiptCreate(label="target")).id
    with WriteGuardedSession(engine) as session, bind_audit_actor(BOB):
        bobs = FileService().store(
            session, filename="b.txt", content_type="text/plain", source=io.BytesIO(b"bob's")
        ).id
    return mine, own, target, bobs


@pytest.mark.parametrize("serve", ["load_for", "link_for"])
def test_a_reference_flushed_inside_a_vouched_read_is_judged_without_the_vouch(
    engine: Engine, blobs: None, serve: str
) -> None:
    _mine, own, target, bobs = _files(engine)
    with WriteGuardedSession(engine) as session, bind_request_reader(ALICE, Roles.EDITOR), bind_audit_actor(ALICE):
        through = _Receipts().get(session, own)
        _Receipts().get(session, target).attachment = bobs  # pending: the read below flushes it
        # Bob as audit actor, so the write's own half passes: only the read can refuse.
        with bind_audit_actor(BOB), pytest.raises(PermissionDeniedError):
            getattr(FileService(), serve)(session, through, "attachment")
    with WriteGuardedSession(engine) as session:
        assert _Receipts().get(session, target).attachment is None


def test_a_link_is_sealed_only_for_a_file_its_reader_may_read(engine: Engine, blobs: None) -> None:
    mine, _own, _target, bobs = _files(engine)
    later = datetime.now(UTC) + timedelta(minutes=5)
    with WriteGuardedSession(engine) as session, bind_request_reader(ALICE, Roles.EDITOR):
        assert open_link(seal_link(session, mine, later, inline=False)) == (mine, False)
        for unreadable in (bobs, uuid.uuid4()):
            with pytest.raises(NotFoundError):
                seal_link(session, unreadable, later, inline=False)


# --------------------------------------------------------------------------- #
# a realtime recheck reads as the ticket's principal, not the public route's caller
# --------------------------------------------------------------------------- #
def test_an_owner_table_audience_survives_the_recheck(live: Any) -> None:
    engine, actor, _app, _sessions, _closed, _provider = live
    with Session(engine) as session, bind_audit_actor(actor.id):
        _Privates().create(session, _Create(label="alice-workspace"))
    with Session(engine) as session, bind_audit_actor(BOB):
        _Privates().create(session, _Create(label="bob-workspace"))

    def audience(session: Session, _principal: Principal) -> str:
        rows, _total = _Privates().list(session, skip=0, limit=5)
        return ",".join(sorted(row.label for row in rows))

    channel = register_channel(
        RealtimeChannel("records.mine", realtime_tests.Notice, requirement=realtime_tests.READ, audience=audience)
    )
    ticket = ConnectionTicket(actor, channel.name, "sse", audience="alice-workspace")
    # The transport's route is public: the request binder serves it as nobody.
    with bind_request_reader(None, None):
        assert _validate_live(ticket)


def test_a_message_session_an_apps_provider_opens_is_served(live: Any) -> None:
    """The fixture's provider opens its own sessions, as an app's may: each is served all the same."""
    _engine, actor, _app, sessions, _closed, _provider = live
    channel = register_channel(RealtimeChannel("records.served", realtime_tests.Notice, requirement=realtime_tests.READ))
    with bind_request_reader(None, None):
        assert _validate_live(ConnectionTicket(actor, channel.name, "sse", audience=str(actor.id)))
    assert sessions and all(serves_a_caller(session) for session in sessions)
