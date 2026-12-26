"""A job keeps the tenant of whoever enqueued it, by installing the tenancy capability.

The kernel has a seam for it (ADR 0043) and the capability owns the context the seam asks
for. These tests wire nothing themselves, because an app does not either: what they need is
there once ``terp.capabilities.tenancy`` is imported.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine
from sqlmodel import Field, Session, SQLModel, create_engine, select

from terp.capabilities.outbox import OutboxJobQueue, OutboxWorker
from terp.capabilities.tenancy import (
    TenantScopedMixin,
    TenantScopedService,
    current_tenant_id,
    tenant_context,
)
from terp.core import (
    BaseSchema,
    BaseTable,
    BaseUpdateSchema,
    InProcessJobQueue,
    JobCatalog,
    JobContext,
    JobDefinition,
    enqueue,
)
from terp.core._internal.session_guard import WriteGuardedSession
from terp.core.jobs import configure_jobs


class _Report(BaseTable, TenantScopedMixin, table=True):
    __tablename__ = "tenancy_jobs_report"
    title: str = Field(max_length=50)


class _ReportCreate(BaseSchema):
    title: str = Field(max_length=50)


class _ReportUpdate(BaseUpdateSchema):
    title: str | None = Field(default=None, max_length=50)


class _ReportService(TenantScopedService[_Report, _ReportCreate, _ReportUpdate]):
    model = _Report


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    engine = create_engine(f"sqlite:///{tmp_path / 'tenancy-jobs.sqlite'}")
    SQLModel.metadata.create_all(engine)
    yield engine
    engine.dispose()


def _worker(engine: Engine) -> OutboxWorker:
    return OutboxWorker(
        lambda: Session(engine), job_session_factory=lambda: WriteGuardedSession(engine)
    )


def test_a_queued_job_reads_and_writes_in_the_tenant_that_enqueued_it(engine: Engine) -> None:
    """The worker has no request and no tenant of its own. Without the tenant of the job every
    read there is empty and every write is refused."""
    ours, theirs = uuid.uuid4(), uuid.uuid4()
    seen: list[tuple[uuid.UUID | None, list[str]]] = []

    def write_report(ctx: JobContext, payload: _ReportCreate) -> None:
        reports = _ReportService()
        reports.create(ctx.session, payload)
        rows = ctx.session.exec(reports.base_query()).all()
        seen.append((ctx.tenant_id, [row.title for row in rows]))

    job = JobDefinition("reports.write", payload_schema=_ReportCreate, handler=write_report)
    configure_jobs(JobCatalog([job]), queue=OutboxJobQueue())
    with WriteGuardedSession(engine) as session, tenant_context(theirs):
        _ReportService().create(session, _ReportCreate(title="theirs"))
    for tenant, title in ((ours, "ours"), (theirs, "theirs again")):
        with Session(engine) as session, tenant_context(tenant):
            enqueue(session, job=job, payload=_ReportCreate(title=title))
            session.commit()

    assert current_tenant_id() is None
    result = _worker(engine).run(max_cycles=3)

    assert (result.dispatched, result.retried, result.dead_lettered) == (2, 0, 0)
    assert {tenant: sorted(titles) for tenant, titles in seen} == {
        ours: ["ours"],
        theirs: ["theirs", "theirs again"],
    }
    assert current_tenant_id() is None
    with Session(engine) as session:
        stored = {(row.tenant_id, row.title) for row in session.exec(select(_Report)).all()}
    assert stored == {(ours, "ours"), (theirs, "theirs"), (theirs, "theirs again")}


def test_a_job_that_a_job_enqueues_keeps_the_tenant(engine: Engine) -> None:
    tenant = uuid.uuid4()
    seen: list[uuid.UUID | None] = []

    def last(ctx: JobContext, payload: _ReportCreate) -> None:
        seen.append(ctx.tenant_id)

    second = JobDefinition("reports.second", payload_schema=_ReportCreate, handler=last)

    def pass_on(ctx: JobContext, payload: _ReportCreate) -> None:
        enqueue(ctx.session, job=second, payload=payload)

    first = JobDefinition("reports.first", payload_schema=_ReportCreate, handler=pass_on)
    configure_jobs(JobCatalog([first, second]), queue=OutboxJobQueue())
    with Session(engine) as session, tenant_context(tenant):
        enqueue(session, job=first, payload=_ReportCreate(title="x"))
        session.commit()

    _worker(engine).run(max_cycles=5)

    assert seen == [tenant]


def test_a_job_without_a_tenant_has_none(engine: Engine) -> None:
    """A schedule or a command enqueues outside a tenant. Its job stays outside, also when the
    code that runs it is inside one."""
    seen: list[tuple[uuid.UUID | None, uuid.UUID | None]] = []

    def look(ctx: JobContext, payload: _ReportCreate) -> None:
        seen.append((ctx.tenant_id, current_tenant_id()))

    job = JobDefinition("reports.look", payload_schema=_ReportCreate, handler=look)
    configure_jobs(JobCatalog([job]), queue=OutboxJobQueue())
    with Session(engine) as session:
        enqueue(session, job=job, payload=_ReportCreate(title="x"))
        session.commit()
    with tenant_context(uuid.uuid4()):
        _worker(engine).run(max_cycles=3)

    assert seen == [(None, None)]


def test_the_in_process_queue_names_the_tenant_too(engine: Engine) -> None:
    tenant = uuid.uuid4()
    seen: list[tuple[uuid.UUID | None, uuid.UUID | None]] = []

    def look(ctx: JobContext, payload: _ReportCreate) -> None:
        seen.append((ctx.tenant_id, current_tenant_id()))

    job = JobDefinition("reports.inline", payload_schema=_ReportCreate, handler=look)
    configure_jobs(
        JobCatalog([job]),
        queue=InProcessJobQueue(session_factory=lambda: WriteGuardedSession(engine)),
    )
    with Session(engine) as session, tenant_context(tenant):
        enqueue(session, job=job, payload=_ReportCreate(title="x"))

    assert seen == [(tenant, tenant)]
