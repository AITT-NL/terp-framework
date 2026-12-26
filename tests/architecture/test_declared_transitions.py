"""One declared flow drives the HTTP contract, custom saves and schema inspection."""

import json
import uuid
from inspect import getsource
from typing import ClassVar
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import CHAR, Column, Enum, Integer, String, Table, event, inspect, text
from sqlalchemy.orm import registry
from sqlalchemy.orm.attributes import flag_modified
from sqlmodel import Field, Session, create_engine, select
from terp_spec import spec_dir

from terp.cli import guide, inspect_schema
from terp.core import (
    AuditAction,
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    ConflictError,
    Rules,
    Transitions,
    ValidationFailedError,
    build_crud_router,
    declared_rules,
    get_session,
    write_transaction,
)
from terp.core._commit_validation import commit_validation
from terp.core._write_journal import _Change
from terp.core._internal.session_guard import enter_write_unit
from terp.core.app import register_error_handlers

from .quote_rules.quote_app.modules.quotes.models import RuleQuote


class Create(BaseSchema):
    status: str = "draft"
    discount_pct: int = 0


class Patch(BaseUpdateSchema):
    status: str | None = None
    note: str | None = None


class Read(BaseSchema):
    id: UUID
    version: int
    status: str
    note: str


class Quotes(BaseService[RuleQuote, Create, Patch]):
    model = RuleQuote


class Ticket(BaseTable, table=True):
    __tablename__ = "test_declared_transition_ticket"
    status: str = Field(default="draft", max_length=16)
    rules: ClassVar[Rules] = Rules(
        Transitions(
            "ticket.flow",
            "status",
            initial="draft",
            moves={("ready", "done"): None, ("draft", "ready"): None},
            says="A ticket must be ready before it can finish.",
        )
    )


class Tickets(BaseService[Ticket, BaseSchema, BaseUpdateSchema]):
    model = Ticket

    def move(self, session, row, state):
        row.status = state
        return self._save(session, row, AuditAction.UPDATED)


@pytest.fixture
def engine(terp_db_url, terp_validate_writes):
    db = create_engine(terp_db_url)
    try:
        RuleQuote.__table__.create(db)
        Ticket.__table__.create(db)
        yield db
    finally:
        db.dispose()


def test_http_initial_state_moves_and_fresh_reads_after_refusals(engine):
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(
        build_crud_router(
            Quotes(), read_schema=Read, create_schema=Create, update_schema=Patch
        )
    )

    def sessions():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = sessions
    detail = [
        {"code": "quote.simple-flow", "loc": "status", "msg": "Drafts can be closed."}
    ]
    with TestClient(app) as client:
        wrong = client.post("/", json={"status": "closed"})
        assert wrong.status_code == 400
        assert (wrong.json()["code"], wrong.json()["details"]) == (
            "validation_failed",
            detail,
        )
        created = client.post("/", json={})
        assert created.status_code == 201, created.text
        before = created.json()
        url = "/" + before["id"]
        skipped = client.patch(
            url,
            json={"status": "ordered", "note": "change", "version": before["version"]},
        )
        assert skipped.status_code == 409
        assert (skipped.json()["code"], skipped.json()["details"]) == (
            "conflict",
            detail,
        )
        assert client.get(url).json() == before
        # The published declaration has exactly one edge.
        closed = client.patch(
            url, json={"status": "closed", "version": before["version"]}
        )
        assert closed.status_code == 200 and closed.json()["status"] == "closed"
        after = closed.json()
        assert (
            client.patch(
                url, json={"status": "draft", "version": after["version"]}
            ).status_code
            == 409
        )
        assert client.get(url).json() == after
    with Session(engine) as session:
        quote = session.exec(select(RuleQuote)).one()
        assert (quote.status, quote.version) == ("closed", after["version"])


def test_custom_saves_use_last_accepted_step_and_discard_rolled_back_savepoints(engine):
    service = Tickets()
    with Session(engine) as session:
        ticket = service.create(session, BaseSchema())
        with enter_write_unit():
            service.move(session, ticket, "ready")
            with session.begin_nested() as point:
                service.move(session, ticket, "done")
                point.rollback()
            assert ticket.status == "ready"
            service.move(session, ticket, "done")
        session.commit()
    with Session(engine) as session:
        ticket = session.exec(select(Ticket)).one()
        version = ticket.version
        assert ticket.status == "done"
        ticket.status = "draft"
        session.flush()
        session.expire(ticket)
        with pytest.raises(ConflictError):
            service._save(session, ticket, AuditAction.UPDATED)
        # A caller that discards ORM history cannot turn an existing row into a create.
        ticket.status = "draft"
        flag_modified(ticket, "status")
        with pytest.raises(ConflictError):
            service._save(session, ticket, AuditAction.UPDATED)
    with Session(engine) as session:
        ticket = session.exec(select(Ticket)).one()
        assert (ticket.status, ticket.version) == ("done", version)


def test_only_a_service_save_can_advance_the_origin_of_the_next_move(engine):
    service = Tickets()
    with Session(engine) as session:
        ticket = service.create(session, BaseSchema())
        version = ticket.version
        ticket.status = "ready"
        session.flush()
        session.refresh(ticket)
        with pytest.raises(ConflictError):
            service.move(session, ticket, "done")
    with Session(engine) as session:
        ticket = session.exec(select(Ticket)).one()
        assert (ticket.status, ticket.version) == ("draft", version)


def test_historical_state_allows_an_unrelated_edit_and_rejects_an_undeclared_exit(
    engine,
):
    with engine.begin() as connection:
        connection.execute(
            RuleQuote.__table__.insert().values(discount_pct=0, status="archived")
        )
    with Session(engine) as session:
        row = session.exec(select(RuleQuote)).one()
        session.expire(row, ["status"])
        result = Quotes().update(
            session,
            row.id,
            Patch(version=row.version, note="editable", status="archived"),
        )
        version = result.version
        assert result.status == "archived"
        result.status = "closed"
        with pytest.raises(ConflictError):
            Quotes()._save(session, result, AuditAction.UPDATED)
    with Session(engine) as session:
        row = session.exec(select(RuleQuote)).one()
        assert (row.note, row.status, row.version) == ("editable", "archived", version)


def test_create_hook_can_advance_its_own_pending_row_only(engine):
    class FinishingTickets(Tickets):
        def _after_write(self, session, entity, action):
            if action is AuditAction.CREATED:
                self.move(session, entity, "ready")

    class CreatesAnother(Tickets):
        def _after_write(self, session, entity, action):
            if action is AuditAction.CREATED:
                Tickets()._save(session, Ticket(status="ready"), AuditAction.CREATED)

    with Session(engine) as session:
        with pytest.raises(ValidationFailedError):
            CreatesAnother().create(session, BaseSchema())
        ticket = FinishingTickets().create(session, BaseSchema())
        assert ticket.status == "ready"
    with Session(engine) as session:
        assert session.exec(select(Ticket)).one().status == "ready"


def create_batch(service, session, items):
    with write_transaction(session):
        return [row.id for row in service.create_many(session, items)]


def test_service_guide_batches_once_and_rolls_back_a_late_refusal(engine):
    assert getsource(create_batch) in guide("service")
    commits = []
    with Session(engine) as session:
        event.listen(session, "after_commit", lambda _: commits.append(None))
        ids = create_batch(Quotes(), session, [Create(), Create()])
        assert len(commits) == 1
        with pytest.raises(ValidationFailedError):
            create_batch(Quotes(), session, [Create(), Create(status="done")])
        assert len(commits) == 1
    with Session(engine) as reader:
        assert len(ids) == 2 and set(reader.exec(select(RuleQuote.id))) == set(ids)


def test_rule_lookup_cost_for_independent_rows_is_linear(engine, monkeypatch):
    # Count journal work, independent of server speed or the SQL dialect.
    reads = 0
    original = _Change.__getattribute__

    def counted(change, name):
        nonlocal reads
        if name == "state":
            reads += 1
        return original(change, name)

    monkeypatch.setattr(_Change, "__getattribute__", counted)
    count = 80
    service = Tickets()
    with Session(engine) as session, write_transaction(session):
        rows = [service.create(session, BaseSchema()) for _ in range(count)]
        for row in reversed(rows):
            service.move(session, row, "ready")
        # A global backwards search touches at least N*(N-1) states on creates alone.
        assert reads < 32 * count
    with Session(engine) as reader:
        assert list(reader.exec(select(Ticket.status))) == ["ready"] * count


def test_history_survives_reload_savepoint_release_and_rollback(engine):
    service = Tickets()
    with Session(engine) as session, write_transaction(session):
        row = service.create(session, BaseSchema())
        key = row.id
        with session.begin_nested():
            service.move(session, row, "ready")
        point = session.begin_nested()
        service.move(session, row, "done")
        point.rollback()
        session.expunge(row)
        again = service.get(session, key)
        assert again.status == "ready"
        service.move(session, again, "done")
    with Session(engine) as reader:
        assert service.get(reader, key).status == "done"


def test_a_flushed_edit_cannot_rebase_a_rule_through_reload(engine):
    service = Tickets()
    with Session(engine) as session:
        row = service.create(session, BaseSchema())
        key = row.id
        with pytest.raises(ConflictError), write_transaction(session):
            row.status = "ready"
            session.flush()
            session.expunge(row)
            service.move(session, service.get(session, key), "done")
        assert service.get(session, key).status == "draft"


def test_index_follows_pending_and_changed_keys_without_losing_history(engine):
    with Session(engine) as session:
        row = Ticket()
        session.add(row)
        state = inspect(row)
        commit_validation.accept(session, row, "save")
        assert commit_validation.rule_input(session, state, "status") == ("draft", "draft")
        session.flush()
        original = row.id
        with session.begin_nested() as point:
            row.id = uuid.uuid4()
            row.status = "ready"
            session.flush()
            assert commit_validation.rule_input(session, state, "status") == ("draft", "ready")
            point.rollback()
        assert row.id == original
        assert commit_validation.rule_input(session, state, "status") == ("draft", "draft")


def test_inspect_matches_the_published_flow_revision(tmp_path):
    fixtures = json.loads((spec_dir() / "rules-declaration.fixtures.json").read_text())
    (expected,) = (
        r
        for case in fixtures
        if case["valid"]
        for r in case["document"]["rules"]
        if r["id"] == "quote.simple-flow"
    )
    tables = json.loads(inspect_schema(app_root=str(tmp_path), fmt="json"))["tables"]
    (quote,) = (table for table in tables if table["name"] == "quote")
    (actual,) = (r for r in quote["rules"] if r["id"] == "quote.simple-flow")
    assert actual == expected
    rendered = inspect_schema(app_root=str(tmp_path))
    assert "status starts as 'draft'\n      'draft' → 'closed'" in rendered
    assert "'draft' → 'ready'\n      'ready' → 'done'" in rendered


def mapped(rule, column):
    reg = registry()
    table = Table(
        "ticket", reg.metadata, Column("id", Integer, primary_key=True), column
    )
    model = type("MappedTicket", (), {"rules": Rules(rule)})
    reg.map_imperatively(model, table)
    return model


def test_a_removed_move_changes_the_revision_and_a_mutated_input_map_cannot_add_it_back():
    def bind(moves):
        rule = Transitions(
            "ticket.flow", "status", "draft", moves, "Ready before done."
        )
        model = mapped(rule, Column("status", String(16), nullable=False))
        return model

    moves = {("ready", "done"): None, ("draft", "ready"): None}
    full = bind(moves)
    unchanged = declared_rules(full)
    assert declared_rules(bind(dict(reversed(moves.items())))) == unchanged
    del moves[("ready", "done")]
    (shorter,) = declared_rules(bind(moves))
    assert declared_rules(full) == unchanged
    assert shorter["contentHash"] != unchanged[0]["contentHash"]
    assert shorter["body"]["moves"] == [{"from": "draft", "to": "ready"}]


@pytest.mark.parametrize(
    ("initial", "moves", "error"),
    [
        (" ", {}, "initial"),
        ("draft", [], "mapping"),
        ("draft", {"ab": None}, "pair"),
        ("draft", {("a", "x\x00"): None}, "pair"),
        ("draft", {("a", "b"): "tickets.close"}, "permission"),
        ("draft", {("a", "b"): ""}, "permission"),
    ],
)
def test_bad_declarations_fail_at_definition(initial, moves, error):
    with pytest.raises((TypeError, ValueError), match=error):
        Transitions("ticket.flow", "status", initial, moves, "Starts in draft.")


@pytest.mark.parametrize(
    ("column", "name", "error"),
    [
        (Column("status", String, nullable=False), "typo", "unknown column"),
        (Column("status", String, nullable=True), "status", "row-owned text"),
        (Column("status", Integer, nullable=False), "status", "row-owned text"),
        (
            Column("status", Enum("draft", "ready"), nullable=False),
            "status",
            "row-owned text",
        ),
        (Column("status", CHAR(12), nullable=False), "status", "row-owned text"),
        (
            Column("status", String, nullable=False, server_onupdate=text("'draft'")),
            "status",
            "row-owned text",
        ),
        (Column("status", String(5), nullable=False), "status", "too long"),
    ],
)
def test_boot_refuses_incompatible_columns(column, name, error):
    rule = Transitions(
        "ticket.flow", name, "draft", {("draft", "queued"): None}, "Can queue."
    )
    with pytest.raises(ValueError, match=error):
        mapped(rule, column)
