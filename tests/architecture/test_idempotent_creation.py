"""Replay a stored result through the real request session and its read guard."""

import json
import uuid
from contextlib import closing

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlmodel import Field

from terp.cli import guide
from terp.core import (
    BaseSchema, BaseService, BaseTable, BaseUpdateSchema, ConflictError, ModuleSpec,
    PermissionDeniedError, Policy, SessionDep, WriteSessionDep, create_app,
    StoredResponse, get_idempotency_response, get_session, idempotent_replay, route_policy,
)
from terp.core._internal.session_guard import ReadOnlyRequestError, WriteGuardedSession


class Parcel(BaseTable, table=True):
    __tablename__ = "test_replay_parcel"
    label: str = Field(max_length=40)


class ParcelCreate(BaseSchema):
    label: str


class Parcels(BaseService[Parcel, ParcelCreate, BaseUpdateSchema]):
    model = Parcel


def test_replay_checks_current_access_without_committing_again(terp_module_db):
    terp_module_db(Parcel)
    router = APIRouter()
    service = Parcels()
    policy = Policy.public_write(reason="Test grants are controlled by the fixture")
    commits, calls, checks = [], [], []
    may_read = True

    def authorize(session: SessionDep):
        stored = get_idempotency_response()
        if stored is None:
            return
        if not may_read:
            raise PermissionDeniedError()
        key = stored.require_json_uuid()
        checks.append(service.get(session, key).id)
        with pytest.raises(ReadOnlyRequestError):
            service.create(session, ParcelCreate(label="must fail"))

    @router.post("/", response_model=dict, status_code=201)
    @route_policy(policy)
    @idempotent_replay(authorize=authorize)
    def create(session: WriteSessionDep):
        row = service.create(session, ParcelCreate(label="original"))
        calls.append(row.id)
        return {"id": row.id, "label": row.label}

    app = create_app([ModuleSpec(name="parcels", router=router, policy=policy)],
                     discover_capabilities=False)

    def committed(session):
        commits.append(True)

    event.listen(WriteGuardedSession, "after_commit", committed)
    try:
        with TestClient(app) as client:
            url = "/api/v1/parcels/"
            headers = {"Idempotency-Key": "one-parcel"}
            first = client.post(url, headers=headers)
            assert first.status_code == 201
            may_read = False
            denied = client.post(url, headers=headers)
            assert denied.status_code == 403 and "original" not in denied.text
            may_read = True
            retry = client.post(url, headers=headers)
            assert retry.status_code == 201 and retry.content == first.content
            assert retry.headers["idempotency-replayed"] == "true"
            assert len(commits) == 1
            assert checks == calls == [uuid.UUID(first.json()["id"])]
            with closing(get_session()) as sessions:
                service.delete(next(sessions), calls[0])
            missing = client.post(url, headers=headers)
            assert missing.status_code == 404 and "original" not in missing.text
            assert len(calls) == 1
    finally:
        event.remove(WriteGuardedSession, "after_commit", committed)


def test_original_row_field_and_status_are_explicit():
    key = uuid.uuid4()
    stored = StoredResponse(200, (), json.dumps({"item": str(key)}).encode())
    with pytest.raises(ConflictError):
        stored.require_json_uuid("item")
    assert stored.require_json_uuid("item", status_code=200) == key


def test_guide_distinguishes_deduplication_from_authorized_replay():
    topic = guide("idempotency")
    assert "409 idempotency_replay_not_authorized" in topic
    assert "@idempotent_replay(authorize=check)" in topic
    assert "service.get(session, stored.require_json_uuid())" in topic
    assert "@no_idempotency" in topic


@pytest.mark.parametrize("body", [
    b"[]", b"{}", b'{"id":null}', b'{"id":17}', b'{"id":"private"}',
    b"\xff", b"{", b"[" * 10000,
    b'{"id":"private","id":"01bcc24f-83d9-4c69-a4d3-e50997a534e6"}',
    b'{"id":"01bcc24f-83d9-4c69-a4d3-e50997a534e6","amount":NaN}',
])
def test_missing_invalid_or_ambiguous_identity_refuses_without_disclosure(body):
    with pytest.raises(ConflictError) as error:
        StoredResponse(201, (), body).require_json_uuid()
    assert str(error.value) == "The stored response does not identify the expected row."
