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
import sqlite3
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Any

import psycopg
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
    monkeypatch.setattr(settings, "ENVIRONMENT", "local")
    reset_engine()
    built = get_engine()
    ddl = str(CreateTable(_Doc.__table__).compile(built))
    required = ddl.replace("owner_name VARCHAR(80)", "owner_name VARCHAR(80) NOT NULL")
    assert required != ddl
    with built.begin() as connection:
        connection.execute(text(required))
    SQLModel.metadata.create_all(built, tables=[OutboxMessage.__table__])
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
    """The conflict *call* ends in. Any other end fails an assertion, and is shown."""
    raised: Exception | None = None
    try:
        call()
    except Exception as exc:
        raised = exc
    assert isinstance(raised, ConflictError), repr(raised)
    return raised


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


def test_a_rule_over_two_columns_is_recorded_whole(engine: Any) -> None:
    with engine.begin() as connection:
        connection.execute(text("CREATE UNIQUE INDEX refused_doc_pair ON refused_doc (title, amount)"))
    with Session(engine) as session:
        _Docs()._save(session, _doc(), AuditAction.CREATED)
        refusal = _refused(
            lambda: _Docs()._save(session, _doc(f"{_MARK}-2"), AuditAction.CREATED)
        )
    record = {key: refusal.log_context.get(key) for key in ("constraint", "table", "column")}
    assert record == (
        {"constraint": "refused_doc_pair", "table": _DOC, "column": None}
        if _is_postgres(engine)
        else {"constraint": None, "table": _DOC, "column": "title, amount"}
    )


@pytest.mark.parametrize("change", ["INSERT", "DELETE"])
def test_a_refusal_without_a_message_is_a_conflict_and_the_session_goes_on(
    engine: Any, change: str
) -> None:
    with Session(engine) as session:
        kept = _Docs()._save(session, _doc(), AuditAction.CREATED).id
    with engine.begin() as connection:
        if _is_postgres(engine):
            connection.exec_driver_sql(
                "CREATE FUNCTION say_nothing() RETURNS trigger LANGUAGE plpgsql AS "
                "$$ BEGIN RAISE EXCEPTION '' USING ERRCODE = '23514'; END $$"
            )
            run = "FOR EACH ROW EXECUTE FUNCTION say_nothing()"
        else:
            run = "BEGIN SELECT RAISE(ABORT, ''); END"
        connection.exec_driver_sql(f"CREATE TRIGGER say_nothing BEFORE {change} ON refused_doc {run}")
    with Session(engine) as session:
        if change == "INSERT":
            refusal = _refused(
                lambda: _Docs()._save(session, _doc(f"{_MARK}-2"), AuditAction.CREATED)
            )
        else:
            refusal = _refused(lambda: _Docs().delete(session, kept))
        assert session.exec(select(_Doc.id)).all() == [kept]
    assert refusal.status_code == 409
    assert refusal.log_context == (
        {"integrity_error": "CheckViolation", "error_code": "23514"}
        if _is_postgres(engine)
        else {"integrity_error": "IntegrityError", "error_code": "SQLITE_CONSTRAINT_TRIGGER"}
    )


@pytest.mark.parametrize(
    ("error", "record"),
    [
        (LookupError(f"code {_MARK} is taken"), {"integrity_error": "LookupError"}),
        (psycopg.errors.UniqueViolation(_MARK), {"integrity_error": "UniqueViolation"}),
        (sqlite3.IntegrityError(), {"integrity_error": "IntegrityError"}),
        (
            sqlite3.IntegrityError("UNIQUE constraint failed: doc.code"),
            {"integrity_error": "UNIQUE constraint failed: doc.code", "table": "doc", "column": "code"},
        ),
    ],
    ids=["another-driver", "postgresql-no-fields", "sqlite-no-words", "sqlite-no-code"],
)
def test_an_error_that_lacks_what_a_database_reports_is_recorded_too(
    error: Exception, record: dict[str, str]
) -> None:
    made: object
    try:
        made = refusal_record(IntegrityError("INSERT", {"code": _MARK}, error), ())
    except Exception as exc:
        made = exc
    assert made == record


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
        _Doc, [_doc().model_dump() for _ in range(2)]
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


@pytest.fixture
def said(terp_pg_url: str) -> Callable[..., str]:
    """What the error of a statement says, on a PostgreSQL engine of the app's own."""

    def say(
        statement: str,
        values: dict[str, Any] | None = None,
        *,
        before: tuple[str, ...] = (),
        **options: Any,
    ) -> str:
        own = create_engine(terp_pg_url, hide_parameters=True, **options)
        try:
            with own.connect() as connection:
                for step in before:
                    connection.exec_driver_sql(step)
                with pytest.raises(DBAPIError) as refused:
                    connection.execute(text(statement), values or {})
        finally:
            own.dispose()
        words = str(refused.value.orig)
        assert words in str(refused.value)
        return words

    return say


@pytest.mark.parametrize(
    ("statement", "value", "words"),
    [
        (
            "SELECT CAST(CAST(:v AS text) AS integer)",
            f'{_MARK}" and "more',
            "invalid input syntax for type integer: [REDACTED]",
        ),
        (
            "SELECT CAST(CAST(:v AS text) AS tsvector)",
            f"a:{_MARK} b",
            "syntax error in tsvector: [REDACTED]",
        ),
        ("SELECT make_date(:v, 13, 45)", 2026, "date field value out of range: [REDACTED]"),
        (
            "SELECT convert_from(:v, 'UTF8')",
            b"\xff",
            "invalid byte sequence for encoding [REDACTED]",
        ),
        (
            "SELECT CAST(:v AS numeric(5, 2))",
            12345,
            "numeric field overflow\nDETAIL:  A field with precision 5, scale 2 must round to an "
            "absolute value less than 10^3.",
        ),
        ("INSERT INTO short VALUES (:v)", _MARK, "value too long for type character varying(5)"),
    ],
    ids=["number", "search-text", "date", "encoding", "precision", "length"],
)
def test_a_value_that_does_not_fit_its_type_is_not_repeated(
    said: Callable[..., str], statement: str, value: Any, words: str
) -> None:
    before = ("CREATE TABLE short (code varchar(5))",)
    assert said(statement, {"v": value}, before=before) == words


@pytest.mark.parametrize(
    ("sentence", "words"),
    [
        (
            "ungültige Eingabesyntax für Typ integer: »{}«",
            "ungültige Eingabesyntax für Typ integer: [REDACTED]",
        ),
        (
            "Wert »{}« ist außerhalb des gültigen Bereichs für Typ integer",
            "Wert [REDACTED] ist außerhalb des gültigen Bereichs für Typ integer",
        ),
        (
            "syntaxe en entrée invalide pour le type integer : « {} »",
            "syntaxe en entrée invalide pour le type integer [REDACTED]",
        ),
        (
            'неверное значение для перечисления sales.order_state: "{}"',
            "неверное значение для перечисления sales.order_state: [REDACTED]",
        ),
        (
            "valeur trop longue pour le type character varying(5)",
            "valeur trop longue pour le type character varying(5)",
        ),
    ],
    ids=["german", "german-middle", "french", "russian", "french-no-value"],
)
def test_the_language_of_the_server_makes_no_difference(
    said: Callable[..., str], sentence: str, words: str
) -> None:
    speak = (
        "CREATE FUNCTION speak(words text) RETURNS void LANGUAGE plpgsql AS "
        "$$ BEGIN RAISE EXCEPTION USING MESSAGE = words, ERRCODE = '22P02'; END $$"
    )
    value = {"words": sentence.format(f"{_MARK} and more")}
    assert said("SELECT speak(:words)", value, before=(speak,)) == words


#: What stays beside the message, by SQLSTATE. A detail or a hint stays where PostgreSQL never
#: takes it from a row; what an app's own code or an extension reports is not known, so there
#: only the message stays.
_BESIDE: dict[str, tuple[str, ...]] = {
    **dict.fromkeys(
        (
            "0A000", "20000", "27000", "2BP01", "40001", "42501",
            "53200", "54000", "55006", "57014", "58030",
        ),
        ("DETAIL", "HINT"),
    ),
    "21000": ("HINT",),
    "22003": ("DETAIL",),
    **dict.fromkeys(("22P02", "23505", "38000", "44000", "P0001", "XX000", "APP01"), ()),
}


def test_a_detail_and_a_hint_stay_where_they_are_never_a_rows(said: Callable[..., str]) -> None:
    report = (
        "DO $$ BEGIN RAISE EXCEPTION 'the words' USING ERRCODE = '{}', "
        "DETAIL = 'about it', HINT = 'about it'; END $$"
    )
    assert {state: said(report.format(state)) for state in _BESIDE} == {
        state: "\n".join(["the words", *(f"{part}:  about it" for part in kept)])
        for state, kept in _BESIDE.items()
    }


@pytest.mark.parametrize(
    ("statement", "words"),
    [
        ("DROP TABLE base", ("view reader depends on table base", "CASCADE")),
        ("ALTER TABLE base ALTER COLUMN id TYPE bigint", ('view reader depends on column "id"',)),
        ("SELECT id,\n  nothing\nFROM base", ('column "nothing" does not exist', "LINE 2:   nothing")),
        ("SELECT id FORM base", ('syntax error at or near "base"', "LINE 1: SELECT id FORM base")),
    ],
    ids=["a-table-in-use", "a-column-in-use", "an-unknown-name", "a-wrong-statement"],
)
def test_an_error_about_the_schema_says_all_it_has_to_say(
    said: Callable[..., str], statement: str, words: tuple[str, ...]
) -> None:
    before = ("CREATE TABLE base (id int PRIMARY KEY)", "CREATE VIEW reader AS SELECT id FROM base")
    report = said(statement, before=before)
    assert [part for part in words if part not in report] == []


@pytest.mark.parametrize(
    ("statement", "options", "before", "words"),
    [
        (
            "SELECT add_to_archive(code) FROM source",
            {},
            (
                "CREATE TABLE source AS SELECT 'desk' AS code",
                "CREATE FUNCTION add_to_archive(code text) RETURNS void LANGUAGE plpgsql AS "
                "$$ BEGIN EXECUTE format('INSERT INTO archive VALUES (%%L)', code); END $$",
            ),
            'relation "archive" does not exist',
        ),
        (
            "SELECT * FROM archive WHERE code = :v",
            {"connect_args": {"cursor_factory": psycopg.ClientCursor}},
            (),
            'relation "archive" does not exist',
        ),
        (
            "SELECT CAST(CAST('NaN' AS numeric) AS integer), CAST(:v AS text)",
            {},
            ("SET log_parameter_max_length_on_error = -1",),
            "cannot convert NaN to integer",
        ),
    ],
    ids=["built-in-a-function", "filled-in-by-the-driver", "reported-by-the-server"],
)
def test_the_values_of_a_statement_are_not_repeated(
    said: Callable[..., str],
    statement: str,
    options: dict[str, Any],
    before: tuple[str, ...],
    words: str,
) -> None:
    values = {"v": "desk"} if ":v" in statement else None
    assert said(statement, values, before=before, **options) == words


def test_a_connection_that_fails_keeps_its_text() -> None:
    nowhere = create_engine("postgresql+psycopg://nobody@127.0.0.1:1/none")
    with pytest.raises(OperationalError) as refused:
        nowhere.connect()
    nowhere.dispose()
    assert "127.0.0.1" in str(refused.value) and "port 1" in str(refused.value)
