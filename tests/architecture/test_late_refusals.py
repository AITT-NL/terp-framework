"""A refusal that comes late in a request is still a conflict, and names no value (ADR 0265).

Some refusals come after the service has returned: a constraint the database checks at the commit,
or a row somebody else changed, which the next read finds because it sends the open changes first.
Both are the ordinary answer to two people at work, a 409, whoever makes the commit.
"""

from __future__ import annotations

import json
import secrets
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from sqlalchemy import CheckConstraint, ForeignKey, UniqueConstraint, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Field, Session, SQLModel, select
from starlette.requests import HTTPConnection

from terp.core import (
    EDITOR,
    AuditAction,
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    ConflictError,
    ModuleSpec,
    Policy,
    Principal,
    WriteSessionDep,
    create_app,
    settings,
    write_transaction,
)
from terp.core._internal.engine import get_engine, reset_engine

from .test_structured_logs import captured

_MARK = f"mark-{secrets.token_hex(6)}"
_CONFLICT = "This write conflicts with a unique or referential constraint."
_RULE = "This write breaks a rule the database holds for its values."


class _Seat(BaseTable, table=True):
    __tablename__ = "late_seat"
    __table_args__ = (
        UniqueConstraint("number", name="late_seat_number_once"),
        CheckConstraint("row_nr > 0", name="row_positive"),
    )
    number: str = Field(max_length=80)
    guest: str = Field(default=_MARK, max_length=80)
    row_nr: int = 1
    beside_id: uuid.UUID | None = Field(
        default=None,
        sa_column_args=(
            ForeignKey("late_seat.id", name="late_seat_beside", deferrable=True, initially="DEFERRED"),
        ),
    )
    behind_id: uuid.UUID | None = Field(
        default=None, sa_column_args=(ForeignKey("late_seat.id", name="late_seat_behind"),)
    )


class _Seats(BaseService[_Seat, BaseSchema, BaseUpdateSchema]):
    model = _Seat


def _taken(session: Session, number: str = "1", **values: Any) -> _Seat:
    return _Seats()._save(session, _Seat(number=number, **values), AuditAction.CREATED)


def _numbers() -> list[str]:
    with Session(get_engine()) as own:
        return sorted(own.exec(select(_Seat.number)).all())


def _is_postgres() -> bool:
    return get_engine().dialect.name == "postgresql"


@pytest.fixture
def client(terp_db_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """An app whose routes end in each late refusal, on a scratch database per dialect."""
    monkeypatch.setattr(settings, "DATABASE_URL", terp_db_url)
    monkeypatch.setattr(settings, "ENVIRONMENT", "local")
    reset_engine()
    SQLModel.metadata.create_all(get_engine(), tables=[_Seat.__table__])
    router = APIRouter()

    @router.post("/beside-nobody", status_code=204)
    def beside_nobody(session: WriteSessionDep) -> None:
        _taken(session, beside_id=uuid.uuid4())

    @router.post("/{seat_id}/while-somebody-saves", status_code=204)
    def while_somebody_saves(seat_id: uuid.UUID, session: WriteSessionDep) -> None:
        seat = _Seats().get(session, seat_id)
        # What another request does in this moment.
        with get_engine().begin() as other:
            other.execute(text("UPDATE late_seat SET version = version + 1"))
        seat.number = "2"
        _Seats().find(session, uuid.uuid4())

    def principal(connection: HTTPConnection) -> Principal:
        return Principal(id=uuid.uuid4(), role=EDITOR)

    app = create_app(
        [ModuleSpec(name="seats", router=router, policy=Policy.default())],
        principal_provider=principal,
    )
    try:
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        reset_engine()


def _refused(call: Callable[[], object]) -> ConflictError:
    """The conflict *call* ends in. Any other end fails an assertion, and is shown."""
    raised: Exception | None = None
    try:
        call()
    except Exception as exc:
        raised = exc
    assert isinstance(raised, ConflictError), repr(raised)
    return raised


def _app_errors(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [line for line in lines if line.get("event") in ("error.app", "error.unhandled")]


# --------------------------------------------------------------------------- #
# a constraint that is checked at the commit
# --------------------------------------------------------------------------- #
def test_a_refusal_at_the_commit_of_a_request_is_a_conflict(client: TestClient) -> None:
    with captured() as lines:
        refused = client.post("/api/v1/seats/beside-nobody")
    assert refused.status_code == 409, refused.text
    body = refused.json()
    assert (body["code"], body["detail"]) == ("conflict", _CONFLICT)
    (error,) = _app_errors(lines)
    assert (error["event"], error["error"]["code"]) == ("error.app", "conflict")
    if _is_postgres():
        assert error["context"] == {
            "error_code": "23503", "constraint": "late_seat_beside", "table": "late_seat"
        }
    else:
        assert error["context"] == {"error_code": "SQLITE_CONSTRAINT_FOREIGNKEY"}
    assert _MARK not in json.dumps(lines) + refused.text
    assert _numbers() == []


def test_a_refusal_at_the_commit_of_a_batch_is_a_conflict(client: TestClient) -> None:
    def batch() -> None:
        with Session(get_engine()) as own, write_transaction(own):
            _taken(own, "1")
            _taken(own, "2", beside_id=uuid.uuid4())

    refusal = _refused(batch)
    assert str(refusal) == _CONFLICT
    assert isinstance(refusal.__cause__, IntegrityError)
    assert _numbers() == []


@pytest.mark.parametrize("terp_db_url", ["postgresql"], indirect=True)
def test_the_words_of_a_trigger_are_not_logged_at_the_commit(client: TestClient) -> None:
    """They can be made of the row, and at the commit nobody knows which values are personal.

    SQLite runs a trigger with its statement, never at the commit."""
    with get_engine().begin() as connection:
        connection.exec_driver_sql(
            "CREATE FUNCTION late_seat_guest() RETURNS trigger LANGUAGE plpgsql AS "
            "$$ BEGIN RAISE EXCEPTION 'no seat for %%', NEW.guest USING ERRCODE = '23514'; END $$"
        )
        connection.exec_driver_sql(
            "CREATE CONSTRAINT TRIGGER late_seat_guest AFTER INSERT ON late_seat "
            "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION late_seat_guest()"
        )

    def batch() -> None:
        with Session(get_engine()) as own, write_transaction(own):
            _taken(own)

    refusal = _refused(batch)
    assert str(refusal) == _RULE
    assert refusal.log_context == {"error_code": "23514"}


# --------------------------------------------------------------------------- #
# a row somebody else changed
# --------------------------------------------------------------------------- #
def test_a_changed_row_that_a_read_finds_is_a_conflict(client: TestClient) -> None:
    with Session(get_engine()) as own:
        seat_id = _taken(own).id
    with captured() as lines:
        refused = client.post(f"/api/v1/seats/{seat_id}/while-somebody-saves")
    assert refused.status_code == 409, refused.text
    body = refused.json()
    assert body["code"] == "stale_data"
    assert body["detail"] == "This item was changed by someone else. Refresh and try again."
    (error,) = _app_errors(lines)
    assert (error["event"], error["error"]["code"]) == ("error.app", "stale_data")
    assert "'late_seat'" in error["context"]["stale"]
    assert _MARK not in json.dumps(lines)
    assert _numbers() == ["1"]


# --------------------------------------------------------------------------- #
# the sentence says which kind of rule refused
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("in_a_batch", [False, True], ids=["alone", "in-a-batch"])
@pytest.mark.parametrize(
    ("change", "sentence"),
    [
        ({"number": "1"}, _CONFLICT),
        ({"behind_id": uuid.uuid4()}, _CONFLICT),
        ({"beside_id": uuid.uuid4()}, _CONFLICT),
        ({"row_nr": 0}, _RULE),
    ],
    ids=["unique", "reference", "reference-at-the-commit", "check"],
)
def test_a_refusal_says_whether_the_row_conflicts_or_breaks_a_rule(
    client: TestClient, change: dict[str, Any], sentence: str, in_a_batch: bool
) -> None:
    def save() -> None:
        with Session(get_engine()) as own:
            _taken(own, "1")
            if in_a_batch:
                with write_transaction(own):
                    _taken(own, **{"number": "2", **change})
            else:
                _taken(own, **{"number": "2", **change})

    refusal = _refused(save)
    assert (refusal.status_code, refusal.code, str(refusal)) == (409, "conflict", sentence)
    assert _numbers() == ["1"]
