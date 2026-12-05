"""A write's audit record names the revision of each declared rule that judged it, and a
refusal's log line the revision of each rule whose verdict it is (ADR 0230).

The revision is the content hash of the rule that ran, the hash ``rules-surface.json``
records and ``rules-approvals.json`` accepts or retires, so a stored row can be traced to the
limit that held it on the day it was written, after the limit has moved. The audit record
attests what ran; whether its owner accepted it is the release check's to hold.
"""

from __future__ import annotations

import contextlib
import io
import json
import logging
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from sqlmodel import Session, create_engine, select

import terp.core._request_log as request_log
from terp.core import (
    AuditAction,
    AuditPolicy,
    BaseSchema,
    BaseService,
    BaseUpdateSchema,
    ConflictError,
    ValidationFailedError,
    declared_rules,
)
from terp.core.audit import emit_audit
from terp.core.logging import _protect_handler
from terp.capabilities.audit import AuditEvent, persist_audit
from terp.capabilities.audit.schemas import AuditEventRead

from .quote_rules.quote_app.modules.quotes.models import CEILING, RuleQuote

FLOOR = "quote.floor"
MARGIN = "quote.margin"
COVERED = "quote.nonnegative-margin"
FLOW = "quote.simple-flow"
REVISION = {rule["id"]: rule["contentHash"] for rule in declared_rules(RuleQuote)}


def revisions(*ids: str) -> dict[str, str]:
    return {rule_id: REVISION[rule_id] for rule_id in ids}


class Terms(BaseSchema):
    discount_pct: Decimal
    note: str = ""


class Patch(BaseUpdateSchema):
    note: str | None = None


class Quotes(BaseService[RuleQuote, Terms, Patch]):
    model = RuleQuote


@pytest.fixture
def engine(terp_db_url, terp_validate_writes, terp_audit):
    terp_audit(AuditPolicy.default(), sink=persist_audit)
    db = create_engine(terp_db_url)
    try:
        for table in (RuleQuote.__table__, AuditEvent.__table__):
            table.create(db)
        yield db
    finally:
        db.dispose()


@pytest.fixture
def trail(engine):
    """The rules each audit record names that the previous call had not read yet."""
    seen: set = set()

    def read() -> list[dict[str, str] | None]:
        with Session(engine) as reader:
            events = [e for e in reader.exec(select(AuditEvent)).all() if e.id not in seen]
        seen.update(event.id for event in events)
        return [event.rules for event in events]

    return read


def _edit(engine, quote_id, **changes) -> None:
    with Session(engine) as session:
        row = session.get(RuleQuote, quote_id)
        for name, value in changes.items():
            setattr(row, name, value)
        Quotes()._save(session, row, AuditAction.UPDATED)


def _created(engine) -> object:
    with Session(engine) as session:
        return Quotes().create(session, Terms(discount_pct=Decimal("5"))).id


def test_each_audit_record_names_the_rules_that_judged_its_write_at_their_revision(
    engine, trail
):
    quote_id = _created(engine)
    # A new row is judged by every rule its table declares.
    assert trail() == [REVISION]
    _edit(engine, quote_id, note="unrelated")
    assert trail() == [None]
    _edit(engine, quote_id, discount_pct=Decimal("20"))
    assert trail() == [revisions(FLOOR, CEILING)]
    # A calculated output that moves brings the invariant that reads it ...
    _edit(engine, quote_id, revenue=Decimal("10"))
    assert trail() == [revisions(MARGIN, COVERED)]
    # ... and inputs that move without moving the output are judged by the calculation alone.
    _edit(engine, quote_id, revenue=Decimal("12"), labour_cost=Decimal("2"))
    assert trail() == [revisions(MARGIN)]
    _edit(engine, quote_id, status="closed")
    assert trail() == [revisions(FLOW)]
    # The audit API serves them as stored.
    with Session(engine) as reader:
        served = [
            AuditEventRead.model_validate(event).model_dump(mode="json")["rules"]
            for event in reader.exec(select(AuditEvent)).all()
        ]
    assert revisions(FLOW) in served and None in served and len(served) == 6


@pytest.mark.parametrize(
    ("error", "changes", "refused"),
    [
        (ValidationFailedError, {"discount_pct": Decimal("26")}, (CEILING,)),
        # Two invariants refusing one write are both named.
        (ValidationFailedError, {"discount_pct": Decimal("-1"), "material_cost": Decimal("5")},
         (COVERED, FLOOR)),
        (ConflictError, {"status": "ordered"}, (FLOW,)),
        # A value its column cannot hold is no rule's verdict (ADR 0230 decision 3), for an
        # input a calculation reads and for one an invariant reads alike.
        (ValidationFailedError, {"revenue": Decimal("1.005")}, ()),
        (ValidationFailedError, {"discount_pct": Decimal("1.001")}, ()),
    ],
)
def test_a_refusal_carries_the_revision_that_refused_it_to_its_log_line_and_writes_no_record(
    engine, trail, error, changes, refused
):
    quote_id = _created(engine)
    trail()
    with pytest.raises(error) as caught:
        _edit(engine, quote_id, **changes)
    named = {"rules": revisions(*refused)} if refused else {}
    assert caught.value.log_context == named
    # The response's details say whose verdict each refusal is, as the log does.
    expected = set(refused) or {ValidationFailedError.code}
    assert {detail.code for detail in caught.value.details} == expected
    assert trail() == []
    with _captured() as lines:
        request_log.log_app_error(caught.value)
    (line,) = [line for line in lines if line.get("event") == "error.app"]
    assert line.get("context", {}) == named
    # The revision is the log's, never the response's.
    assert not any(REVISION[rule_id] in str(caught.value.details) for rule_id in refused)


def test_the_log_only_sink_writes_the_rules_beside_the_record(terp_audit) -> None:
    """With no durable sink the trail is the log, and the log carries the rules too."""
    terp_audit(AuditPolicy.default())
    with _captured() as lines, Session() as session:
        emit_audit(session, action=AuditAction.UPDATED, target_type="Quote", target_id="q1",
                   rules=revisions(CEILING))
        emit_audit(session, action=AuditAction.UPDATED, target_type="Quote", target_id="q2",
                   rules={})
    first, second = [line for line in lines if line["message"] == "audit_event"]
    assert first["extra"]["audit_rules"] == revisions(CEILING)
    assert second["extra"]["audit_rules"] is None


@contextlib.contextmanager
def _captured() -> Iterator[list[dict[str, Any]]]:
    """Every record the root logger sees, as parsed ``terp-log/1`` lines."""
    stream = io.StringIO()
    handler = _protect_handler(logging.StreamHandler(stream))
    handler.setLevel(logging.DEBUG)
    root = logging.getLogger()
    previous = root.level
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    lines: list[dict[str, Any]] = []
    try:
        yield lines
    finally:
        root.removeHandler(handler)
        root.setLevel(previous)
        lines.extend(json.loads(text) for text in stream.getvalue().splitlines())
