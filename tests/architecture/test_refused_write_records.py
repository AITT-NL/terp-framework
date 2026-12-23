"""A refused write is recorded by its rule, its table and its column (ADR 0253).

Every row written here holds one marker text in its text columns, and a refusal's record is
the rule's own words, so the marker is in none of them, whichever way the refusal surfaces: a
service's conflict, a commit that checks a deferred constraint, an error nobody handles and a
job that failed. What a developer needs is held beside it: the constraint, the table, the
column, the request id and the traceback.
"""

from __future__ import annotations

import contextlib
import io
import json
import logging
import secrets
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from sqlalchemy import CheckConstraint, ForeignKey, UniqueConstraint, insert, text
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError
from sqlalchemy.schema import CreateTable
from sqlmodel import Field, Session, SQLModel, create_engine, select
from starlette.requests import HTTPConnection

from terp.capabilities.outbox import KIND_JOB, OutboxJobQueue, OutboxMessage, OutboxWorker
from terp.capabilities.outbox._serde import job_envelope_to_payload
from terp.core import (
    EDITOR,
    AuditAction,
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    ConflictError,
    JobCatalog,
    JobDefinition,
    JobEnvelope,
    ModuleSpec,
    Policy,
    Principal,
    create_app,
    settings,
)
from terp.core._driver_errors import refusal_record
from terp.core._internal.engine import get_engine, reset_engine
from terp.core._internal.session_guard import WriteGuardedSession
from terp.core.jobs import configure_jobs
from terp.core.logging import _protect_handler

from .write_fixtures import seed_row

_MARK = f"mark-{secrets.token_hex(6)}"


class _Doc(BaseTable, table=True):
    __tablename__ = "refused_doc"
    __table_args__ = (
        UniqueConstraint("code", name="refused_doc_code_once"),
        CheckConstraint("amount > 0", name="amount_positive"),
    )
    code: str = Field(max_length=80)
    title: str = Field(default=_MARK, max_length=80)
    amount: int = 1
    #: The database requires it and the model does not say so: the one empty value a save
    #: cannot see, so the database is what refuses it.
    owner_name: str | None = Field(default=None, max_length=80)
    parent_id: uuid.UUID | None = Field(
        default=None,
        sa_column_args=(ForeignKey("refused_doc.id", name="refused_doc_parent"),),
    )
    later_id: uuid.UUID | None = Field(
        default=None,
        sa_column_args=(
            ForeignKey(
                "refused_doc.id", name="refused_doc_later", deferrable=True, initially="DEFERRED"
            ),
        ),
    )


def _doc(code: str = _MARK, **values: Any) -> _Doc:
    return _Doc(**{"code": code, "owner_name": _MARK, **values})


class _Docs(BaseService[_Doc, BaseSchema, BaseUpdateSchema]):
    model = _Doc


class _JobInput(BaseSchema):
    code: str = Field(max_length=80)


@pytest.fixture
def engine(terp_db_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """The engine the framework builds for an app, on a scratch database per dialect."""
    monkeypatch.setattr(settings, "DATABASE_URL", terp_db_url)
    reset_engine()
    built = get_engine()
    ddl = str(CreateTable(_Doc.__table__).compile(built))  # type: ignore[attr-defined]
    required = ddl.replace("owner_name VARCHAR(80)", "owner_name VARCHAR(80) NOT NULL")
    assert required != ddl
    with built.begin() as connection:
        connection.execute(text(required))
    SQLModel.metadata.create_all(built, tables=[OutboxMessage.__table__])  # type: ignore[attr-defined]
    try:
        yield built
    finally:
        reset_engine()


@contextlib.contextmanager
def _captured() -> Iterator[list[dict[str, Any]]]:
    """Every record the root logger sees, as parsed lines."""
    stream = io.StringIO()
    handler = _protect_handler(logging.StreamHandler(stream))
    handler.setLevel(logging.DEBUG)
    root = logging.getLogger()
    root.addHandler(handler)
    lines: list[dict[str, Any]] = []
    try:
        yield lines
    finally:
        root.removeHandler(handler)
        lines.extend(json.loads(line) for line in stream.getvalue().splitlines())


def _refused(call: Callable[[], object]) -> ConflictError:
    with pytest.raises(ConflictError) as refused:
        call()
    return refused.value


def _is_postgres(engine: Any) -> bool:
    return engine.dialect.name == "postgresql"


_DOC = "refused_doc"
#: What each refusal's record holds: (the change, PostgreSQL's record, SQLite's record).
_REFUSALS: dict[str, tuple[dict[str, Any], dict[str, str], dict[str, str]]] = {
    "unique": (
        {"code": _MARK},
        {"error_code": "23505", "constraint": "refused_doc_code_once", "table": _DOC},
        {"error_code": "SQLITE_CONSTRAINT_UNIQUE", "table": _DOC, "column": "code"},
    ),
    "check": (
        {"amount": -1},
        {"error_code": "23514", "constraint": "ck_refused_doc_amount_positive", "table": _DOC},
        {"error_code": "SQLITE_CONSTRAINT_CHECK", "constraint": "ck_refused_doc_amount_positive"},
    ),
    "not-null": (
        {"owner_name": None},
        {"error_code": "23502", "table": _DOC, "column": "owner_name"},
        {"error_code": "SQLITE_CONSTRAINT_NOTNULL", "table": _DOC, "column": "owner_name"},
    ),
    "reference": (
        {"parent_id": uuid.uuid4()},
        {"error_code": "23503", "constraint": "refused_doc_parent", "table": _DOC},
        {"error_code": "SQLITE_CONSTRAINT_FOREIGNKEY"},
    ),
    "reference at the commit": (
        {"later_id": uuid.uuid4()},
        {"error_code": "23503", "constraint": "refused_doc_later", "table": _DOC},
        {"error_code": "SQLITE_CONSTRAINT_FOREIGNKEY"},
    ),
}


@pytest.mark.parametrize("kind", _REFUSALS)
@pytest.mark.parametrize("nested", [False, True], ids=["alone", "existing-row"])
def test_a_refused_save_is_recorded_by_its_rule(engine: Any, kind: str, nested: bool) -> None:
    change, postgres, sqlite = _REFUSALS[kind]
    with Session(engine) as session:
        _Docs()._save(session, _doc(), AuditAction.CREATED)
        if nested:
            row = _Docs()._save(session, _doc(f"{_MARK}-2"), AuditAction.CREATED)
            for name, value in change.items():
                setattr(row, name, value)
            refusal = _refused(lambda: _Docs()._save(session, row, AuditAction.UPDATED))
        else:
            row = _doc(**{"code": f"{_MARK}-3", **change})
            refusal = _refused(lambda: _Docs()._save(session, row, AuditAction.CREATED))
    record = dict(refusal.log_context)
    message = record.pop("integrity_error")
    assert record == (postgres if _is_postgres(engine) else sqlite)
    assert "constraint" in message
    for value in (_MARK, *(str(v) for v in change.values() if isinstance(v, uuid.UUID))):
        assert value not in json.dumps(refusal.log_context)
        # The error it came from is what a traceback would print, so it holds none either.
        assert value not in str(refusal.__cause__)


def test_a_refused_delete_is_recorded_by_its_rule(engine: Any) -> None:
    with Session(engine) as session:
        parent = _Docs()._save(session, _doc(), AuditAction.CREATED)
        parent_id = parent.id
        _Docs()._save(session, _doc(f"{_MARK}-2", parent_id=parent_id), AuditAction.CREATED)
        refusal = _refused(lambda: _Docs().delete(session, parent_id))
    if _is_postgres(engine):
        assert refusal.log_context.get("constraint") == "refused_doc_parent"
    assert refusal.log_context.get("error_code") in ("23503", "SQLITE_CONSTRAINT_FOREIGNKEY")
    for value in (_MARK, str(parent_id)):
        assert value not in json.dumps(refusal.log_context) + str(refusal.__cause__)


def test_an_index_on_an_expression_is_named(engine: Any) -> None:
    with engine.begin() as connection:
        connection.execute(text("CREATE UNIQUE INDEX refused_doc_title ON refused_doc (lower(title))"))
    with Session(engine) as session:
        _Docs()._save(session, _doc(), AuditAction.CREATED)
        refusal = _refused(
            lambda: _Docs()._save(session, _doc(f"{_MARK}-2"), AuditAction.CREATED)
        )
    assert refusal.log_context["constraint"] == "refused_doc_title"
    assert _MARK not in json.dumps(refusal.log_context)


def test_a_driver_with_no_known_form_is_recorded_by_its_kind() -> None:
    error = IntegrityError("INSERT", {"code": _MARK}, LookupError(f"code {_MARK} is taken"))
    assert refusal_record(error, ()) == {"integrity_error": "LookupError"}


# --------------------------------------------------------------------------- #
# an error nobody handles
# --------------------------------------------------------------------------- #
def _principal(connection: HTTPConnection) -> Principal:
    return Principal(id=uuid.uuid4(), role=EDITOR)


def _add_rows(session: Session) -> None:
    session.add_all([_doc(), _doc()])
    session.commit()


def _bulk_rows(session: Session) -> None:
    session.bulk_insert_mappings(
        _Doc, [_doc().model_dump() for _ in range(2)]  # type: ignore[arg-type]
    )
    session.commit()


def _core_rows(session: Session) -> None:
    session.execute(insert(_Doc), [_doc().model_dump() for _ in range(2)])
    session.commit()


@pytest.mark.parametrize("write", [_add_rows, _bulk_rows, _core_rows])
def test_an_unexpected_refusal_keeps_its_traceback_and_names_the_rule(
    engine: Any, write: Callable[[Session], None]
) -> None:
    router = APIRouter()

    @router.post("/import")
    def run() -> dict[str, str]:
        with Session(get_engine()) as own:
            write(own)
        return {}

    app = create_app(
        [ModuleSpec(name="docs", router=router, policy=Policy.default())],
        principal_provider=_principal,
    )
    with _captured() as lines:
        answer = TestClient(app, raise_server_exceptions=False).post("/api/v1/docs/import")
    assert answer.status_code == 500
    (error,) = [line for line in lines if line.get("event") == "error.unhandled"]
    assert error["request_id"] == answer.json()["request_id"]
    assert "Traceback" in error["exc_info"] and write.__name__ in error["exc_info"]
    assert "IntegrityError" in error["exc_info"]
    assert ("refused_doc_code_once" if _is_postgres(engine) else "refused_doc.code") in error["exc_info"]
    assert _MARK not in json.dumps(lines) + answer.text


def test_a_failed_job_keeps_its_reason_and_names_the_rule(engine: Any) -> None:
    def handler(context: Any, payload: _JobInput) -> None:
        connection = context.session.get_bind().connect()
        with connection:
            rows = [_doc(payload.code).model_dump() for _ in range(2)]
            connection.execute(insert(_Doc), rows)

    job = JobDefinition(name="docs.import", payload_schema=_JobInput, handler=handler)
    configure_jobs(JobCatalog([job]), queue=OutboxJobQueue())
    envelope = JobEnvelope(name=job.name, payload={"code": _MARK})
    message = OutboxMessage(
        kind=KIND_JOB,
        name=job.name,
        payload=job_envelope_to_payload(envelope),
        available_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    with Session(engine) as session:
        seed_row(session, message)
        session.commit()
    worker = OutboxWorker(
        lambda: Session(engine), job_session_factory=lambda: WriteGuardedSession(engine)
    )
    with _captured() as lines:
        worker.drain_once()
    with Session(engine) as session:
        stored = session.exec(select(OutboxMessage)).one().last_error or ""
    assert stored.startswith("IntegrityError")
    assert ("refused_doc_code_once" if _is_postgres(engine) else "refused_doc.code") in stored
    assert _MARK not in stored + json.dumps(lines)


# --------------------------------------------------------------------------- #
# the driver's text itself
# --------------------------------------------------------------------------- #
def test_an_engine_of_the_apps_own_is_held_the_same_way(terp_pg_url: str) -> None:
    own = create_engine(terp_pg_url, hide_parameters=True)
    try:
        with own.connect() as connection:
            connection.execute(text("CREATE TABLE own_keys (code text CONSTRAINT own_once UNIQUE)"))
            with pytest.raises(DBAPIError) as refused:
                connection.execute(
                    text("INSERT INTO own_keys VALUES (:a), (:b)"), {"a": _MARK, "b": _MARK}
                )
    finally:
        own.dispose()
    for error in (refused.value, refused.value.orig):
        assert "own_once" in str(error)
        assert _MARK not in str(error)


def test_a_value_that_does_not_parse_is_not_repeated(terp_pg_url: str) -> None:
    own = create_engine(terp_pg_url, hide_parameters=True)
    quoted = f'{_MARK}" and "more'
    try:
        with own.connect() as connection, pytest.raises(DBAPIError) as refused:
            connection.execute(text("SELECT CAST(CAST(:v AS text) AS integer)"), {"v": quoted})
    finally:
        own.dispose()
    assert "invalid input syntax for type integer" in str(refused.value)
    assert _MARK not in str(refused.value) and "more" not in str(refused.value)


def test_an_error_about_the_schema_keeps_its_detail_and_its_hint(terp_pg_url: str) -> None:
    own = create_engine(terp_pg_url, hide_parameters=True)
    try:
        with own.connect() as connection:
            connection.execute(text("CREATE TABLE base (id int PRIMARY KEY)"))
            connection.execute(text("CREATE VIEW reader AS SELECT id FROM base"))
            with pytest.raises(DBAPIError) as refused:
                connection.execute(text("DROP TABLE base"))
    finally:
        own.dispose()
    assert "view reader depends on table base" in str(refused.value)
    assert "CASCADE" in str(refused.value)


def test_a_connection_that_fails_keeps_its_text() -> None:
    nowhere = create_engine("postgresql+psycopg://nobody@127.0.0.1:1/none")
    with pytest.raises(OperationalError) as refused:
        nowhere.connect()
    nowhere.dispose()
    assert "127.0.0.1" in str(refused.value) and "port 1" in str(refused.value)
