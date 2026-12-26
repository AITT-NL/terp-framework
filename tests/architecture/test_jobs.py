"""Kernel gate for the jobs seam (ADR 0043): catalog no-drift, fail-closed enqueue, and
the design's §7 context propagation — a job's writes are audited + actor / tenant stamped.

Drives the typed :func:`terp.core.enqueue` chokepoint and the internal runner against
synthetic models over a real in-memory engine (mirroring ``test_actor_stamping``), so the
highest-risk integration detail — that a *background* worker re-binds the originating
actor / tenant / request id and therefore produces an **audited, tenant-isolated** write
with no special-casing — is proven, with the system-actor fallback, the fail-closed paths,
and the boot guards the end-to-end example app does not reach (keeping 100% line coverage).
"""

from __future__ import annotations

import contextlib
import logging
import uuid
from collections.abc import Iterator
from contextvars import ContextVar
from typing import ClassVar

import pytest
from pydantic import ValidationError
from sqlalchemy.pool import StaticPool
from sqlmodel import Field, Session, SQLModel, create_engine

from terp.core import (
    ActorStampedMixin,
    AuditPolicy,
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    BootError,
    ControlPlane,
    CorsPolicy,
    InProcessJobQueue,
    JobCatalog,
    JobContext,
    JobDefinition,
    JobEnvelope,
    JobError,
    JobQueue,
    JobVisibility,
    Misfire,
    ModuleSpec,
    OwnedMixin,
    Policy,
    RetryPolicy,
    RowAccess,
    ScheduleCatalog,
    ScheduleDefinition,
    SecurityConfig,
    create_app,
    enqueue,
    is_durable_job_queue,
    mark_durable_job_queue,
    register_job_tenant_context,
)
from terp.core import jobs as core_jobs
from terp.core.audit import AuditAction, AuditRecord, bind_audit_actor, set_audit_sink
from terp.core.jobs import (
    active_job_catalog,
    active_job_queue,
    active_job_system_actor,
    configure_jobs,
    reset_job_tenant_context,
)
from terp.core.config import settings
from terp.core.scoping import (
    register_scope_predicate,
    registered_scope_predicates,
)
from terp.core._internal.registry_resets import reset_scope_predicates
from terp.core._internal.job_runtime import run_job
from terp.core._internal.session_guard import (
    WriteGuardedSession,
    enter_write_unit,
    read_only_request,
)

# --------------------------------------------------------------------------- #
# Synthetic models + a synthetic tenant scope, mirroring how tenancy really works
# (a model default_factory stamps tenant_id; a registered predicate filters reads).
# --------------------------------------------------------------------------- #
_job_tenant: ContextVar[uuid.UUID | None] = ContextVar("_job_test_tenant", default=None)


class _JobTenantMixin(SQLModel):
    tenant_id: uuid.UUID | None = Field(
        default_factory=_job_tenant.get, nullable=True, index=True
    )


class _JobDoc(BaseTable, ActorStampedMixin, table=True):
    __tablename__ = "_job_doc"
    row_access: ClassVar[RowAccess] = RowAccess.shared(
        reason="a test's documents, read and changed by every caller the policy admits"
    )
    label: str = Field(max_length=50)


class _JobTenantDoc(BaseTable, ActorStampedMixin, _JobTenantMixin, table=True):
    __tablename__ = "_job_tenant_doc"
    row_access: ClassVar[RowAccess] = RowAccess.shared(
        reason="a test tenant's documents, shared within the tenant"
    )
    label: str = Field(max_length=50)


class _OwnedJobDoc(BaseTable, OwnedMixin, table=True):
    __tablename__ = "_owned_job_doc"
    row_access: ClassVar[RowAccess] = RowAccess.owner()
    label: str = Field(max_length=50)


class _DocCreate(BaseSchema):
    label: str = Field(max_length=50)


class _DocUpdate(BaseUpdateSchema):
    label: str | None = Field(default=None, max_length=50)


class _EmptyPayload(BaseSchema):
    note: str | None = Field(default=None, max_length=50)


class _DocService(BaseService[_JobDoc, _DocCreate, _DocUpdate]):
    model = _JobDoc


class _TenantDocService(BaseService[_JobTenantDoc, _DocCreate, _DocUpdate]):
    model = _JobTenantDoc


class _OwnedDocService(BaseService[_OwnedJobDoc, _DocCreate, _DocUpdate]):
    model = _OwnedJobDoc


def _tenant_predicate(model: type[SQLModel], query):  # type: ignore[no-untyped-def]
    if issubclass(model, _JobTenantMixin):
        return query.where(model.tenant_id == _job_tenant.get())
    return query


@contextlib.contextmanager
def _bind_job_tenant(tenant_id: uuid.UUID | None) -> Iterator[None]:
    token = _job_tenant.set(tenant_id)
    try:
        yield
    finally:
        _job_tenant.reset(token)


@pytest.fixture
def engine() -> Iterator[object]:
    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(eng)
    try:
        yield eng
    finally:
        eng.dispose()


@pytest.fixture
def captured_audit() -> Iterator[list[AuditRecord]]:
    """Capture every audit record a job emits (the default sink only logs)."""
    records: list[AuditRecord] = []
    set_audit_sink(lambda _session, record, _policy: records.append(record))
    yield records  # the autouse conftest fixture restores the default sink


@pytest.fixture
def tenant_scope(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Register the synthetic tenant predicate + job tenant seam, restoring the prior set.

    Saves and restores the global scope-predicate registry (mirroring
    ``test_scope_predicate_registry``) so this test never leaks its predicate, and the job
    tenant seam likewise.
    """
    # Put back what an installed capability registered at import, after the reset below.
    monkeypatch.setattr(core_jobs, "_tenant_reader", core_jobs._tenant_reader)
    monkeypatch.setattr(core_jobs, "_tenant_binder", core_jobs._tenant_binder)
    saved = registered_scope_predicates()
    reset_scope_predicates()
    register_scope_predicate(_tenant_predicate)
    register_job_tenant_context(read=_job_tenant.get, bind=_bind_job_tenant)
    try:
        yield
    finally:
        reset_scope_predicates()
        reset_job_tenant_context()
        for predicate in saved:
            register_scope_predicate(predicate)


def _doc_job() -> JobDefinition:
    def handler(ctx: JobContext, payload: _DocCreate) -> None:
        _DocService().create(ctx.session, payload)

    return JobDefinition(name="docs.create", payload_schema=_DocCreate, handler=handler)


def _tenant_job() -> JobDefinition:
    def handler(ctx: JobContext, payload: _DocCreate) -> None:
        _TenantDocService().create(ctx.session, payload)

    return JobDefinition(
        name="docs.tenant.create", payload_schema=_DocCreate, handler=handler
    )


# --------------------------------------------------------------------------- #
# (1) JobCatalog mirrors EventCatalog — index by name, reject dupes
# --------------------------------------------------------------------------- #
def test_job_catalog_indexes_and_rejects_duplicates() -> None:
    job = _doc_job()
    catalog = JobCatalog([job])
    assert catalog.has_name("docs.create")
    assert not catalog.has_name("nope")
    assert catalog.get("docs.create") is job
    assert catalog.get("nope") is None
    assert catalog.has_job(job)
    assert catalog.names() == ("docs.create",)
    assert JobCatalog.default().jobs == ()

    with pytest.raises(ValueError, match="duplicate job declaration"):
        JobCatalog([job, _doc_job()])


def test_catalog_missing_jobs_reports_unregistered() -> None:
    registered = _doc_job()
    catalog = JobCatalog([registered])
    other = _tenant_job()
    assert catalog.missing_jobs([registered]) == ()
    assert catalog.missing_jobs([registered, other]) == (other,)
    # A same-name shadow (different handler) is not the registered one.
    shadow = JobDefinition(
        name="docs.create", payload_schema=_DocCreate, handler=lambda ctx, p: None
    )
    assert not catalog.has_job(shadow)


# --------------------------------------------------------------------------- #
# (2) typed definitions validate their own shape
# --------------------------------------------------------------------------- #
def test_job_definition_validates_name_schema_and_handler() -> None:
    handler = lambda ctx, payload: None
    JobDefinition(name="sync.customers.pull", payload_schema=_DocCreate, handler=handler)

    with pytest.raises(ValueError, match="dotted token"):
        JobDefinition(name="not a token", payload_schema=_DocCreate, handler=handler)
    with pytest.raises(ValueError, match="dotted token"):
        JobDefinition(name="", payload_schema=_DocCreate, handler=handler)
    with pytest.raises(TypeError, match="model_validate"):
        JobDefinition(name="x.y", payload_schema=object, handler=handler)
    with pytest.raises(TypeError, match="must be callable"):
        JobDefinition(name="x.y", payload_schema=_DocCreate, handler="not callable")  # type: ignore[arg-type]


def test_retry_policy_validates_bounds() -> None:
    policy = RetryPolicy()
    assert policy.max_attempts == 5 and policy.retry_on == (Exception,)
    with pytest.raises(ValueError, match="max_attempts"):
        RetryPolicy(max_attempts=0)
    with pytest.raises(ValueError, match="non-negative"):
        RetryPolicy(backoff_seconds=-1)
    with pytest.raises(ValueError, match="non-negative"):
        RetryPolicy(max_backoff_seconds=-1)


@pytest.mark.parametrize(
    "retry_on",
    [ValueError, [ValueError], (ValueError, "TimeoutError"), (ValueError("x"),), (str,)],
    ids=["a-class", "a-list", "a-name", "an-instance", "no-exception"],
)
def test_retry_policy_refuses_what_names_no_exceptions(retry_on: object) -> None:
    """A worker asks ``isinstance`` with it, after the handler failed. A wrong one would break
    there, in place of the error somebody has to read."""
    with pytest.raises(ValueError, match="RetryPolicy.retry_on must be a tuple of exception"):
        RetryPolicy(retry_on=retry_on)  # type: ignore[arg-type]


def test_retry_policy_that_names_nothing_retries_nothing() -> None:
    assert RetryPolicy(retry_on=()).retry_on == ()


def test_job_visibility_default_is_internal() -> None:
    job = JobDefinition(
        name="x.y",
        payload_schema=_DocCreate,
        handler=lambda c, p: None,
        visibility=JobVisibility.PUBLIC,
    )
    assert job.visibility is JobVisibility.PUBLIC
    assert _doc_job().visibility is JobVisibility.INTERNAL


# --------------------------------------------------------------------------- #
# (3) enqueue is the fail-closed chokepoint (mirrors emit)
# --------------------------------------------------------------------------- #
class _CapturingQueue(JobQueue):
    """A test queue that records the envelope instead of running it."""

    def __init__(self) -> None:
        self.envelopes: list[JobEnvelope] = []

    def enqueue(self, session: Session, envelope: JobEnvelope) -> str:
        self.envelopes.append(envelope)
        return "captured"


def test_enqueue_rejects_unregistered_and_shadowed_jobs(engine: object) -> None:
    job = _doc_job()
    configure_jobs(JobCatalog([job]), queue=_CapturingQueue())
    with Session(engine) as session:  # type: ignore[arg-type]
        # A job not in the catalog is refused.
        with pytest.raises(JobError, match="not registered"):
            enqueue(session, job=_tenant_job(), payload=_DocCreate(label="x"))
        # A same-name shadow (different handler) is refused too.
        shadow = JobDefinition(
            name="docs.create", payload_schema=_DocCreate, handler=lambda c, p: None
        )
        with pytest.raises(JobError, match="does not match"):
            enqueue(session, job=shadow, payload=_DocCreate(label="x"))


def test_enqueue_captures_context_and_validates_payload(
    engine: object, tenant_scope: None
) -> None:
    job = _tenant_job()
    queue = _CapturingQueue()
    configure_jobs(JobCatalog([job]), queue=queue)
    actor, tenant = uuid.uuid4(), uuid.uuid4()
    with Session(engine) as session, bind_audit_actor(actor), _bind_job_tenant(tenant):
        job_id = enqueue(
            session, job=job, payload=_DocCreate(label="x"), idempotency_key="k1"
        )
    assert job_id == "captured"
    envelope = queue.envelopes[0]
    # The originating actor + tenant are captured for the worker to re-bind (§7).
    assert envelope.actor_id == actor
    assert envelope.tenant_id == tenant
    assert envelope.idempotency_key == "k1"
    assert envelope.payload == {"label": "x"}  # JSON-serialized, not the ORM/DTO object


def test_enqueue_validates_payload_against_the_schema(engine: object) -> None:
    job = _doc_job()
    configure_jobs(JobCatalog([job]), queue=_CapturingQueue())
    with Session(engine) as session:  # type: ignore[arg-type]
        with pytest.raises(ValidationError):
            enqueue(session, job=job, payload={"wrong": "field"})


def test_enqueue_accepts_a_mapping_or_none_payload(engine: object) -> None:
    job = JobDefinition(
        name="probe.empty", payload_schema=_EmptyPayload, handler=lambda c, p: None
    )
    queue = _CapturingQueue()
    configure_jobs(JobCatalog([job]), queue=queue)
    with Session(engine) as session:  # type: ignore[arg-type]
        enqueue(session, job=job, payload={"note": "hi"})  # mapping -> model_validate
        enqueue(session, job=job, payload=None)  # None -> schema()
    assert queue.envelopes[0].payload == {"note": "hi"}
    assert queue.envelopes[1].payload == {"note": None}


# --------------------------------------------------------------------------- #
# (4) §7 — the worker re-binds the envelope's context; writes stay audited + stamped
# --------------------------------------------------------------------------- #
def test_run_job_rebinds_actor_so_writes_are_audited_and_stamped(
    engine: object, captured_audit: list[AuditRecord]
) -> None:
    job = _doc_job()
    configure_jobs(JobCatalog([job]))
    actor = uuid.uuid4()
    # An envelope built with no ambient context — the runner must bind from the envelope.
    envelope = JobEnvelope(name="docs.create", payload={"label": "x"}, actor_id=actor)
    run_job(envelope, session_factory=lambda: Session(engine))  # type: ignore[arg-type]

    with Session(engine) as session:  # type: ignore[arg-type]
        rows = session.exec(_DocService().base_query()).all()
    assert len(rows) == 1
    assert rows[0].created_by_id == actor  # actor-stamped from the envelope
    # The write is audited, with the envelope's actor on the record.
    assert [r.action for r in captured_audit] == [AuditAction.CREATED]
    assert captured_audit[0].actor_id == actor
    assert captured_audit[0].target_type == "_JobDoc"


def test_run_job_falls_back_to_the_configured_system_actor(
    engine: object, captured_audit: list[AuditRecord]
) -> None:
    system = uuid.uuid4()
    configure_jobs(JobCatalog([_doc_job()]), system_actor_id=system)
    # No originating user (actor_id=None) -> the control-plane system actor stands in.
    envelope = JobEnvelope(name="docs.create", payload={"label": "x"}, actor_id=None)
    run_job(envelope, session_factory=lambda: Session(engine))  # type: ignore[arg-type]

    with Session(engine) as session:  # type: ignore[arg-type]
        rows = session.exec(_DocService().base_query()).all()
    assert rows[0].created_by_id == system
    assert captured_audit[0].actor_id == system


def test_run_job_rebinds_tenant_so_writes_are_isolated(
    engine: object, tenant_scope: None
) -> None:
    configure_jobs(JobCatalog([_tenant_job()]))
    tenant_a, tenant_b = uuid.uuid4(), uuid.uuid4()
    factory = lambda: Session(engine)

    # Two jobs, each under a different tenant carried only by the envelope.
    run_job(JobEnvelope(name="docs.tenant.create", payload={"label": "a"}, tenant_id=tenant_a), session_factory=factory)
    run_job(JobEnvelope(name="docs.tenant.create", payload={"label": "b"}, tenant_id=tenant_b), session_factory=factory)

    # Each row is tenant-stamped from its envelope...
    with Session(engine) as session, _bind_job_tenant(tenant_a):
        rows_a = _TenantDocService().base_query()
        visible_a = session.exec(rows_a).all()
    assert [r.label for r in visible_a] == ["a"]  # ...and a read is tenant-isolated
    assert visible_a[0].tenant_id == tenant_a


def test_in_process_queue_runs_the_handler_through_enqueue(
    engine: object, captured_audit: list[AuditRecord]
) -> None:
    job = _doc_job()
    configure_jobs(JobCatalog([job]), queue=InProcessJobQueue(session_factory=lambda: Session(engine)))
    actor = uuid.uuid4()
    with Session(engine) as caller, bind_audit_actor(actor):
        job_id = enqueue(caller, job=job, payload=_DocCreate(label="x"), idempotency_key="k")
    assert job_id == "k"  # the in-process queue returns the idempotency key
    with Session(engine) as session:  # type: ignore[arg-type]
        rows = session.exec(_DocService().base_query()).all()
    assert len(rows) == 1 and rows[0].created_by_id == actor


def test_in_process_queue_uses_the_default_session_factory_and_job_id() -> None:
    seen: list[tuple[str, uuid.UUID | None, int]] = []

    def handler(ctx: JobContext, payload: _EmptyPayload) -> None:
        seen.append((type(ctx.session).__name__, ctx.actor_id, ctx.attempt))

    job = JobDefinition(name="probe.noop", payload_schema=_EmptyPayload, handler=handler)
    configure_jobs(JobCatalog([job]))  # default queue -> default (write-guarded) session
    queue = active_job_queue()
    job_id = queue.enqueue(
        Session(create_engine("sqlite://")),
        JobEnvelope(name="probe.noop", payload={}, attempt=3),
    )
    assert seen == [("WriteGuardedSession", None, 3)]
    assert job_id.startswith("probe.noop:")  # no idempotency key -> name:timestamp id


def test_run_job_context_exposes_request_id_and_attempt(engine: object) -> None:
    seen: list[JobContext] = []
    job = JobDefinition(
        name="probe.ctx",
        payload_schema=_EmptyPayload,
        handler=lambda ctx, payload: seen.append(ctx),
    )
    configure_jobs(JobCatalog([job]))
    run_job(
        JobEnvelope(name="probe.ctx", payload={}, request_id="req-7", attempt=2),
        session_factory=lambda: Session(engine),  # type: ignore[arg-type]
    )
    assert seen[0].request_id == "req-7"
    assert seen[0].attempt == 2


# --------------------------------------------------------------------------- #
# (5) fail-closed paths
# --------------------------------------------------------------------------- #
def test_run_job_fails_closed_on_an_unknown_envelope(engine: object) -> None:
    configure_jobs(JobCatalog([]))  # empty catalog
    with pytest.raises(JobError, match="cannot resolve a handler"):
        run_job(
            JobEnvelope(name="docs.create", payload={"label": "x"}),
            session_factory=lambda: Session(engine),  # type: ignore[arg-type]
        )


def test_run_job_propagates_a_raising_handler(engine: object) -> None:
    class _Boom(RuntimeError):
        pass

    def handler(ctx: JobContext, payload: _EmptyPayload) -> None:
        raise _Boom()

    job = JobDefinition(name="probe.boom", payload_schema=_EmptyPayload, handler=handler)
    configure_jobs(JobCatalog([job]))
    with pytest.raises(_Boom):
        run_job(
            JobEnvelope(name="probe.boom", payload={}),
            session_factory=lambda: Session(engine),  # type: ignore[arg-type]
        )


def test_run_job_commits_independently_of_an_enclosing_write_depth(
    engine: object, captured_audit: list[AuditRecord]
) -> None:
    # A job enqueued from *inside* an audited write (e.g. an _after_write hook) runs the
    # in-process queue inline, in the caller's context — so the runner must NOT inherit the
    # enclosing write depth, or the job's own _save would defer its commit to an "outer"
    # unit on a different session that never commits it (a silently lost, unaudited write).
    configure_jobs(JobCatalog([_doc_job()]))
    actor = uuid.uuid4()
    with enter_write_unit():  # simulate enqueuing from within a BaseService write (depth>0)
        run_job(
            JobEnvelope(name="docs.create", payload={"label": "x"}, actor_id=actor),
            session_factory=lambda: Session(engine),  # type: ignore[arg-type]
        )
    with Session(engine) as session:  # type: ignore[arg-type]
        rows = session.exec(_DocService().base_query()).all()
    assert len(rows) == 1  # the job committed as its own independent, audited unit
    assert rows[0].created_by_id == actor
    assert [r.action for r in captured_audit] == [AuditAction.CREATED]


def test_run_job_writes_despite_a_read_only_request(engine: object) -> None:
    # A job enqueued during a safe (GET/HEAD/OPTIONS) request runs inline in that
    # read-only context; the worker is its own unit of work at the envelope's authority,
    # so its writes must NOT be blocked by the request's read-only flag. Uses the real
    # write-guarded session (the in-process default), where the flag would otherwise bite.
    configure_jobs(JobCatalog([_doc_job()]))
    with read_only_request(True):
        run_job(
            JobEnvelope(name="docs.create", payload={"label": "x"}),
            session_factory=lambda: WriteGuardedSession(engine),  # type: ignore[arg-type]
        )
    with Session(engine) as session:  # type: ignore[arg-type]
        rows = session.exec(_DocService().base_query()).all()
    assert len(rows) == 1


# --------------------------------------------------------------------------- #
# (6) durable marker + accessors
# --------------------------------------------------------------------------- #
def test_durable_job_queue_marker() -> None:
    assert not is_durable_job_queue(None)
    assert not is_durable_job_queue(InProcessJobQueue())
    durable = mark_durable_job_queue(InProcessJobQueue())
    assert is_durable_job_queue(durable)


def test_configure_jobs_defaults_to_an_in_process_queue() -> None:
    configure_jobs(JobCatalog([_doc_job()]))
    assert isinstance(active_job_queue(), InProcessJobQueue)
    assert active_job_catalog().names() == ("docs.create",)
    assert active_job_system_actor() is None


# --------------------------------------------------------------------------- #
# (7) control-plane boot validation + boot guards (via create_app)
# --------------------------------------------------------------------------- #
def test_control_plane_validates_declared_jobs() -> None:
    job = _doc_job()
    spec = ModuleSpec(name="docs", policy=Policy.default(), jobs=(job,))
    assert ControlPlane(jobs=JobCatalog([job])).validation_errors([spec]) == ()
    errors = ControlPlane().validation_errors([spec])  # empty catalog
    assert any("not registered in the jobs catalog" in e for e in errors)
    assert any("docs.create" in e for e in errors)


def test_create_app_boot_fails_on_an_undeclared_job() -> None:
    spec = ModuleSpec(name="docs", policy=Policy.default(), jobs=(_doc_job(),))
    with pytest.raises(BootError, match="not registered in the jobs catalog"):
        create_app([spec], control_plane=ControlPlane())


def test_create_app_wires_the_catalog_and_system_actor() -> None:
    job = _doc_job()
    system = uuid.uuid4()
    spec = ModuleSpec(name="docs", policy=Policy.default(), jobs=(job,))
    queue = InProcessJobQueue()
    create_app(
        [spec],
        control_plane=ControlPlane(jobs=JobCatalog([job]), job_system_actor_id=system),
        job_queue=queue,
    )
    assert active_job_catalog().names() == ("docs.create",)
    assert active_job_queue() is queue
    assert active_job_system_actor() == system


def test_create_app_refuses_background_job_that_drops_row_ownership() -> None:
    job = _doc_job()
    schedule = ScheduleDefinition(name="docs.nightly", job=job, cron="0 3 * * *", misfire=Misfire.SKIP)
    plane = ControlPlane(
        jobs=JobCatalog([job]), schedules=ScheduleCatalog([schedule])
    )
    unsafe = ModuleSpec(
        name="docs",
        policy=Policy.default(),
        jobs=(job,),
        services=(_DocService,),
    )

    with pytest.raises(BootError, match="maintenance-authority"):
        create_app([unsafe], control_plane=plane)

    safe = ModuleSpec(
        name="docs",
        policy=Policy.default(),
        jobs=(job,),
        services=(_OwnedDocService,),
    )
    create_app([safe], control_plane=plane)


def test_create_app_follows_a_requires_edge_to_an_unowned_service() -> None:
    """The gate is about reach, not packaging (ADR 0109).

    Modules are independent by default, so splitting the job away from the unowned service
    really does sever the reach — and that is what both refusal messages tell an app to do.
    But the split holds only while no edge is declared: ``requires=("docs",)`` restores the
    call in one line. The check used to look no further than its own ``spec.services``, so
    the platform's own remedy was also the way through the gate, and following the advice to
    the letter and then discovering you need the service after all produced a green boot with
    the authority the gate exists to withhold.

    The control is the same two modules with the edge removed: that must still boot, or this
    would be refusing the legitimate split rather than the dodge.
    """
    job = _doc_job()
    plane = ControlPlane(jobs=JobCatalog([job]))
    unowned = ModuleSpec(name="docs", policy=Policy.default(), services=(_DocService,))
    scheduler = ModuleSpec(
        name="maintenance",
        policy=Policy.default(),
        jobs=(job,),
        requires=("docs",),
    )

    with pytest.raises(BootError) as refusal:
        create_app([unowned, scheduler], control_plane=plane)
    message = str(refusal.value)
    assert "requires" in message, "the refusal must name the edge it followed"
    assert "docs" in message and "maintenance" in message, (
        "the refusal must name BOTH modules, or an app cannot tell which edge to cut"
    )

    # The same pair without the edge is the legitimate split, and it boots.
    detached = ModuleSpec(name="maintenance", policy=Policy.default(), jobs=(job,))
    create_app([unowned, detached], control_plane=plane)


def test_reach_walks_a_diamond_once() -> None:
    """A shape the straight-line cases never produce, and it is silent when wrong.

    A DIAMOND — two modules requiring the same third — makes the walk arrive at a node it
    has already visited. Without the guard it revisits, which on a wide graph is
    exponential rather than incorrect: nothing fails, it just gets slow. So the guard has
    no failing test unless a diamond is built on purpose.
    """
    job = _doc_job()
    plane = ControlPlane(jobs=JobCatalog([job]))
    owned = ModuleSpec(name="docs", policy=Policy.default(), services=(_OwnedDocService,))
    left = ModuleSpec(name="left", policy=Policy.default(), requires=("docs",))
    right = ModuleSpec(name="right", policy=Policy.default(), requires=("docs",))
    scheduler = ModuleSpec(
        name="maintenance",
        policy=Policy.default(),
        jobs=(job,),
        requires=("left", "right"),
    )

    create_app([owned, left, right, scheduler], control_plane=plane)

    # The same diamond over an UNOWNED model still refuses, so the guard skips revisits
    # without skipping the finding.
    unowned = ModuleSpec(name="docs", policy=Policy.default(), services=(_DocService,))
    with pytest.raises(BootError, match="maintenance-authority"):
        create_app([unowned, left, right, scheduler], control_plane=plane)


def test_create_app_follows_the_edge_transitively() -> None:
    """One hop is not the property; reach is. An intermediate module must not launder it."""
    job = _doc_job()
    plane = ControlPlane(jobs=JobCatalog([job]))
    unowned = ModuleSpec(name="docs", policy=Policy.default(), services=(_DocService,))
    middle = ModuleSpec(name="middle", policy=Policy.default(), requires=("docs",))
    scheduler = ModuleSpec(
        name="maintenance",
        policy=Policy.default(),
        jobs=(job,),
        requires=("middle",),
    )

    with pytest.raises(BootError, match="maintenance-authority"):
        create_app([unowned, middle, scheduler], control_plane=plane)


class _MarkedDocService(BaseService[_JobDoc, _DocCreate, _DocUpdate]):  # arch-allow-no-manual-ownership-checks: pins that the marker does NOT reach the composition half
    model = _JobDoc


def test_the_ownership_marker_does_not_reach_the_composition_half() -> None:
    """The build half honours ``# arch-allow-no-manual-ownership-checks``; this one cannot.

    A comment does not survive into a class object, so the composition check has no way
    to see the marker even in principle. That asymmetry is only safe while every message
    says so: an app told to "take the budgeted opt-out" would add the marker, watch
    ``terp check`` go green, and then fail to boot — the build gate and the boot gate
    disagreeing about the same rule, with nothing naming the disagreement.

    So this pins both halves of the contract: the marker really does not silence the
    refusal, AND no refusal text offers it as the way out.
    """
    job = _doc_job()
    plane = ControlPlane(jobs=JobCatalog([job]))
    marked = ModuleSpec(
        name="docs",
        policy=Policy.default(),
        jobs=(job,),
        services=(_MarkedDocService,),
    )

    with pytest.raises(BootError) as refusal:
        create_app([marked], control_plane=plane)

    message = str(refusal.value)
    assert "arch-allow-no-manual-ownership-checks" in message, (
        "the refusal should still NAME the marker — silence would leave an app that "
        "took it with no idea why the gate and the boot disagree"
    )
    assert "BUILD gate only" in message, (
        "naming the marker without saying it does not apply here is the failure this "
        "test exists for"
    )


def test_separating_the_job_from_the_unowned_service_satisfies_composition() -> None:
    """The structural route both halves agree on, since both key on the declaring spec.

    The refusal points here, so it has to work. Each half asks the same question of ONE
    module: does *this* spec declare jobs and also bind an unowned service? Declaring
    them on separate modules answers no for both, without an opt-out anywhere.
    """
    job = _doc_job()
    plane = ControlPlane(jobs=JobCatalog([job]))
    worker = ModuleSpec(name="docs_worker", policy=Policy.default(), jobs=(job,))
    unowned = ModuleSpec(
        name="docs_store", policy=Policy.default(), services=(_DocService,)
    )

    create_app([worker, unowned], control_plane=plane)


def test_create_app_requires_a_durable_queue_when_asked() -> None:
    spec = ModuleSpec(name="thing", policy=Policy.default())
    with pytest.raises(BootError, match="not a durable"):
        create_app([spec], require_durable_jobs=True)

    durable = mark_durable_job_queue(InProcessJobQueue())
    create_app([spec], job_queue=durable, require_durable_jobs=True)
    assert active_job_queue() is durable


# --------------------------------------------------------------------------- #
# (8) a declared job or schedule must name the actor its writes are stamped with
# --------------------------------------------------------------------------- #
def _production_safe(**overrides: object) -> ControlPlane:
    """A control plane clearing every *other* production boot check.

    So a refusal in these tests can only be the one under test. CORS and the durable
    audit sink are the two production gates that fire earlier in ``create_app``, and
    neither has anything to do with the actor stamp.
    """
    return ControlPlane(
        security=SecurityConfig(cors=CorsPolicy.disabled(reason="not under test")),
        audit=AuditPolicy.disabled(reason="not under test"),
        **overrides,  # type: ignore[arg-type]
    )


def test_production_problems_is_silent_without_unstamped_work() -> None:
    """Two clean states: nothing declared, and work that names its own actor."""
    assert ControlPlane().production_problems() == []

    job = _doc_job()
    named = ControlPlane(jobs=JobCatalog([job]), job_system_actor_id=uuid.uuid4())
    assert named.production_problems() == []


def test_production_problems_names_the_missing_system_actor() -> None:
    """One problem per plane, and the count reads as the author declared it.

    The singular / plural split is asserted on the exact word because that is the only
    thing separating a message that counted from one that guessed. The schedule-only
    case is asserted on its own for the same reason: a check that summed the job catalog
    alone would satisfy every other assertion here, and a schedule with no originating
    user is the exact shape that produced this control.
    """
    job = _doc_job()
    schedule = ScheduleDefinition(name="docs.nightly", job=job, cron="0 3 * * *", misfire=Misfire.SKIP)

    only_job = ControlPlane(jobs=JobCatalog([job])).production_problems()
    assert len(only_job) == 1
    assert "1 background declaration " in only_job[0]
    assert "job_system_actor_id" in only_job[0]

    only_schedule = ControlPlane(
        schedules=ScheduleCatalog([schedule])
    ).production_problems()
    assert len(only_schedule) == 1
    assert "1 background declaration " in only_schedule[0]

    both = ControlPlane(
        jobs=JobCatalog([job]), schedules=ScheduleCatalog([schedule])
    ).production_problems()
    assert len(both) == 1
    assert "2 background declarations " in both[0]


def test_create_app_refuses_a_production_boot_with_unstamped_jobs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The state the promise was made for: production, declared work, nobody stamped."""
    monkeypatch.setattr(type(settings), "is_production", property(lambda self: True))
    job = _doc_job()
    spec = ModuleSpec(name="docs", policy=Policy.default(), jobs=(job,))

    with pytest.raises(BootError, match="unattributable background writes"):
        create_app([spec], control_plane=_production_safe(jobs=JobCatalog([job])))


def test_create_app_accepts_a_production_boot_that_names_its_actor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The same plane, one field set: the refusal is about the actor and nothing else."""
    monkeypatch.setattr(type(settings), "is_production", property(lambda self: True))
    job = _doc_job()
    system = uuid.uuid4()
    spec = ModuleSpec(name="docs", policy=Policy.default(), jobs=(job,))

    create_app(
        [spec],
        control_plane=_production_safe(
            jobs=JobCatalog([job]), job_system_actor_id=system
        ),
    )
    assert active_job_system_actor() == system


def test_the_job_actor_may_arrive_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A service principal's id is a deployment fact, so it can be supplied as one.

    ADR 0125 refused a platform-wide *sentinel* and left *delivery* to every app, so
    each one that declared a job hand-rolled the same env read, UUID parse and error
    path. ADR 0129 gives that a conventional address. The plane below is the exact
    plane the refusal test above uses — same job, same empty field — so a boot here
    can only come from the environment being read.
    """
    monkeypatch.setattr(type(settings), "is_production", property(lambda self: True))
    supplied = uuid.uuid4()
    monkeypatch.setattr(settings, "JOB_SYSTEM_ACTOR_ID", supplied)
    job = _doc_job()
    spec = ModuleSpec(name="docs", policy=Policy.default(), jobs=(job,))

    create_app([spec], control_plane=_production_safe(jobs=JobCatalog([job])))
    assert active_job_system_actor() == supplied


def test_an_explicit_job_actor_wins_over_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An app that resolves its principal some other way must keep saying so.

    Both sources carry a value here, and they differ — a resolution that preferred the
    environment, or one that merely checked "is anything set", would satisfy a test
    whose two ids happened to agree.
    """
    monkeypatch.setattr(type(settings), "is_production", property(lambda self: True))
    declared, from_environment = uuid.uuid4(), uuid.uuid4()
    monkeypatch.setattr(settings, "JOB_SYSTEM_ACTOR_ID", from_environment)
    job = _doc_job()
    spec = ModuleSpec(name="docs", policy=Policy.default(), jobs=(job,))

    create_app(
        [spec],
        control_plane=_production_safe(
            jobs=JobCatalog([job]), job_system_actor_id=declared
        ),
    )
    assert active_job_system_actor() == declared


def test_an_unset_environment_leaves_the_production_refusal_in_place(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The refusal is unchanged when neither source names anybody.

    Asserted with the variable explicitly cleared rather than relying on the ambient
    environment: a machine that happened to export JOB_SYSTEM_ACTOR_ID would otherwise
    turn the refusal test green for a reason that has nothing to do with the code.
    """
    monkeypatch.setattr(type(settings), "is_production", property(lambda self: True))
    monkeypatch.setattr(settings, "JOB_SYSTEM_ACTOR_ID", None)
    job = _doc_job()
    spec = ModuleSpec(name="docs", policy=Policy.default(), jobs=(job,))

    with pytest.raises(BootError, match="unattributable background writes"):
        create_app([spec], control_plane=_production_safe(jobs=JobCatalog([job])))


def test_the_settings_field_parses_the_variable_into_a_uuid() -> None:
    """Typed, so the parse and its error live in one place instead of every app.

    A malformed id is refused where it is read — the app never sees a string it has to
    validate, which is the boilerplate this replaced.
    """
    from pydantic import ValidationError

    from terp.core.config import Settings

    parsed = Settings(JOB_SYSTEM_ACTOR_ID="3f2504e0-4f89-11d3-9a0c-0305e82c3301")
    assert parsed.JOB_SYSTEM_ACTOR_ID == uuid.UUID("3f2504e0-4f89-11d3-9a0c-0305e82c3301")
    assert Settings().JOB_SYSTEM_ACTOR_ID is None

    with pytest.raises(ValidationError):
        Settings(JOB_SYSTEM_ACTOR_ID="the-system-user")


def test_create_app_warns_outside_production_about_unstamped_jobs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The inner loop keeps booting, and is told what production does with this state.

    Both directions, because a warning that cannot go quiet is noise: an app that names
    its actor must not be warned, or the message stops carrying information.
    """
    job = _doc_job()
    spec = ModuleSpec(name="docs", policy=Policy.default(), jobs=(job,))

    with caplog.at_level(logging.WARNING, logger="terp.core"):
        create_app([spec], control_plane=ControlPlane(jobs=JobCatalog([job])))
    warned = [r for r in caplog.records if "UNSTAMPED" in r.getMessage()]
    assert len(warned) == 1
    assert "job_system_actor_id" in warned[0].getMessage()

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="terp.core"):
        create_app(
            [spec],
            control_plane=ControlPlane(
                jobs=JobCatalog([job]), job_system_actor_id=uuid.uuid4()
            ),
        )
    assert not [r for r in caplog.records if "UNSTAMPED" in r.getMessage()]
