"""Owner examples through the shipped HTTP routes on a freshly migrated database."""

import json
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.pool import NullPool

from app.main import build
from app.modules.quotes.models import Quote
from terp.capabilities.access import AccessService
from terp.core import db
from terp.core.testing import assert_permission_matrix
from terp.migrations import upgrade

QUOTES = "/api/v1/quotes/"
RULE_CASES = {
    case["id"]: case for case in json.loads(
        (Path(__file__).resolve().parents[1] / "rules-examples.json").read_text(encoding="utf-8")
    )["examples"]
}
INPUTS = RULE_CASES["quotes.margin-on-create"]["changes"]


@pytest.fixture
def db_engine(terp_db_url):
    upgrade(terp_db_url, Path(__file__).resolve().parents[1] / "app", package="app")
    engine = create_engine(terp_db_url, poolclass=NullPool)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def app_db(db_engine, monkeypatch):
    # Keep the actual request dependency, including its commit and rollback.
    monkeypatch.setattr(db, "get_engine", lambda: db_engine)
    return build()


@contextmanager
def commits(engine, expected):
    observed = []

    def record(connection):
        observed.append(connection)

    event.listen(engine, "commit", record)
    try:
        yield
        assert len(observed) == expected
    finally:
        event.remove(engine, "commit", record)


def stored(engine):
    # A fresh checkout sees committed rows, including archived ones.
    with engine.connect() as connection:
        return connection.execute(select(Quote.__table__)).mappings().all()


def assert_values(expected, actual):
    for field, value in expected.items():
        if Quote.__table__.c[field].type.python_type is Decimal:
            assert Decimal(actual[field]) == Decimal(value), field
        else:
            assert actual[field] == value, field


@pytest.mark.parametrize("case", RULE_CASES.values(), ids=RULE_CASES)
def test_rule_example(case, token_client, db_session, db_engine):
    subject = uuid4()
    client = token_client(subject=subject, tenant=uuid4())
    changes = case["changes"]
    expected = case["expected"]
    accepted = expected["outcome"] == "accepted"
    for permission in case["grants"]:
        AccessService().grant(db_session, subject, permission)
    db_session.commit()
    if case["operation"] in ("update", "archive"):
        created = client.post(QUOTES, json={})
        assert created.status_code == 201
        quote = created.json()
        # Seed the declared historical values directly at the persistence boundary.
        table = Quote.__table__
        with db_engine.begin() as conn:
            conn.execute(table.update().where(table.c.id == UUID(quote["id"])).values(**case["before"]))
    before = stored(db_engine)
    if "before" in case:
        assert_values(case["before"], before[0])
    with commits(db_engine, int(accepted)):
        if case["operation"] == "create":
            response = client.post(QUOTES, json=changes)
        elif case["operation"] == "archive":
            assert changes == {}
            response = client.delete(QUOTES + quote["id"])
        else:
            assert case["operation"] == "update"
            response = client.patch(QUOTES + quote["id"], json={**changes, "version": quote["version"]})
        if accepted:
            expected_status = {"create": 201, "update": 200, "archive": 204}[case["operation"]]
        else:
            expected_status = {"validation_failed": 400, "permission_denied": 403, "conflict": 409}[expected["reason"]]
        assert response.status_code == expected_status, response.text
    if accepted:
        (row,) = stored(db_engine)
        prior = dict(case.get("before", {}))
        if case["operation"] == "archive":
            prior.pop("deleted_at", None)  # The service stamps the archive time.
        fields = prior | changes | expected.get("values", {})
        if case["operation"] == "archive":
            assert row["deleted_at"] is not None
            assert client.get(QUOTES + quote["id"]).status_code == 404
        else:
            actual = response.json()
            assert_values({k: v for k, v in fields.items() if k != "deleted_at"}, actual)
            assert row["version"] == actual["version"]
        assert_values(fields, row)
        if before:
            assert row["version"] == before[0]["version"] + 1
    else:
        assert response.json()["code"] == expected["reason"]
        assert response.json()["details"][0]["code"] == case["ruleId"]
        assert stored(db_engine) == before
        if case["operation"] == "archive":
            visible = client.get(QUOTES + quote["id"])
            assert visible.status_code == 200
            assert visible.json()["version"] == before[0]["version"]


def test_margin_and_atomic_partial_edits(token_client, db_engine):
    client = token_client(tenant=uuid4())
    with commits(db_engine, 0):
        wrong_start = client.post(QUOTES, json={**INPUTS, "status": "approved"})
    assert wrong_start.status_code == 400
    assert wrong_start.json()["details"][0]["code"] == "quotes.status-flow"
    assert stored(db_engine) == []

    with commits(db_engine, 1):
        created = client.post(QUOTES, json=INPUTS)
    assert created.status_code == 201, created.text
    quote = created.json()
    url = QUOTES + quote["id"]
    edit = RULE_CASES["quotes.margin-after-cost-edit"]
    assert quote["status"] == "draft"
    assert {k: quote[k] for k in edit["before"]} == edit["before"]
    (row,) = stored(db_engine)
    assert (row["id"], row["version"]) == (UUID(quote["id"]), quote["version"])
    assert_values(edit["before"], row)

    def patch(**fields):
        return client.patch(url, json={"version": quote["version"], **fields})

    with commits(db_engine, 1):
        adjusted = patch(**edit["changes"])
    assert adjusted.status_code == 200, adjusted.text
    quote = adjusted.json()
    saved = edit["before"] | edit["changes"] | edit["expected"]["values"]
    assert {k: quote[k] for k in saved} == saved
    before = stored(db_engine)
    assert before[0]["version"] == row["version"] + 1
    assert_values(saved, before[0])
    with commits(db_engine, 0):
        refused = patch(revenue="90.00", discount_pct="50.00")
    assert refused.status_code == 400
    assert stored(db_engine) == before

    assert patch(margin="99.00").status_code == 422
    assert stored(db_engine) == before


def test_transitions_grants_and_archive(token_client, db_session, db_engine):
    subject, tenant = uuid4(), uuid4()
    client = token_client(subject=subject, tenant=tenant)
    created = client.post(QUOTES, json=INPUTS)
    assert created.status_code == 201, created.text
    quote = created.json()
    url = QUOTES + quote["id"]

    def move(to, actor=client):
        return actor.patch(url, json={"status": to, "version": quote["version"]})

    def grant(user, name):
        AccessService().grant(db_session, user, name)
        db_session.commit()

    before = stored(db_engine)
    assert token_client(tenant=uuid4()).get(url).status_code == 404
    assert move("ordered").status_code == 409
    assert stored(db_engine) == before
    denied = move("approved")
    assert denied.status_code == 403
    assert stored(db_engine) == before
    assert quote["available_transitions"] == []
    grant(subject, "quotes.approve")
    assert client.get(url).json()["available_transitions"] == ["approved"]
    approved = move("approved")
    assert approved.status_code == 200, approved.text
    quote = approved.json()
    assert quote["available_transitions"] == ["draft"]
    before = stored(db_engine)
    assert before[0]["status"] == "approved"
    placer_id = uuid4()
    placer = token_client(subject=placer_id, tenant=tenant)
    grant(placer_id, "quotes.place")
    assert placer.get(url).json()["available_transitions"] == ["ordered"]
    assert move("draft", placer).status_code == 403
    assert stored(db_engine) == before
    assert move("ordered").status_code == 403
    assert stored(db_engine) == before
    archived = client.delete(url)
    assert archived.status_code == 400
    assert archived.json()["details"][0]["code"] == "quotes.draft-archive"
    assert stored(db_engine) == before
    reopened = move("draft")
    assert reopened.status_code == 200, reopened.text
    quote = reopened.json()
    detail = client.get(url)
    page = client.get(QUOTES)
    deleted = client.delete(url)
    assert_permission_matrix(client.app, "quotes", {
        ("POST", "/"): {"author": (201, created)},
        ("GET", "/"): {"author": (200, page)},
        ("GET", "/{item_id}"): {"author": (200, detail)},
        ("PATCH", "/{item_id}"): {"without grant": (403, denied), "approver": (200, approved)},
        ("DELETE", "/{item_id}"): {"draft author": (204, deleted), "approved": (400, archived)},
    })
    assert stored(db_engine)[0]["deleted_at"] is not None
    assert client.get(url).status_code == 404

    created = client.post(QUOTES, json=INPUTS)
    assert created.status_code == 201
    quote = created.json()
    url = QUOTES + quote["id"]
    approved = move("approved")
    assert approved.status_code == 200
    quote = approved.json()
    ordered = move("ordered", placer)
    assert ordered.status_code == 200, ordered.text
    assert client.get(url).json() == ordered.json()
    assert ordered.json()["status"] == "ordered"
