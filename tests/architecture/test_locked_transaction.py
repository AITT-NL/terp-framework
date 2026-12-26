"""Transaction boundary of field locks, with no application policy."""

from decimal import Decimal

import pytest
from sqlalchemy import insert, union_all, update
from sqlmodel import Session, select

from terp.core import (
    AuditAction,
    ConflictError,
    PermissionDeniedError,
    write_transaction,
)
from terp.core._internal.session_guard import WriteGuardedSession, allow_session_writes
from terp.core.request_authorization import retain_write_check
from tests.architecture.test_locked_fields import (
    Create,
    Patch,
    Ticket,
    Tickets,
    engine as engine,
    save,
    ticket_app,
    writer,
)


def reload(session, row, token=None):
    key = row.id
    session.flush()
    session.expunge(row)
    other = session.get(Ticket, key, identity_token=token)
    assert other is not row
    return other


def check_refusal(exc):
    assert isinstance(exc.value, ConflictError)
    assert exc.value.details[0].code == "ticket.a-limit"
    assert set(exc.value.log_context["rules"]) == {"ticket.a-limit"}


@pytest.mark.parametrize("token", [None, "reload"])
def test_insert_is_an_edit_even_with_defaults(engine, token):
    with writer(engine) as session:
        with pytest.raises(ConflictError) as err, write_transaction(session):
            ticket = Tickets().create(session, Create())
            save(session, reload(session, ticket, token), phase="fixed")
        check_refusal(err)
    with Session(engine) as read:
        assert not read.exec(select(Ticket)).all()


@pytest.mark.parametrize("token", [None, "reload"])
def test_reopen_edit_approve_stops_at_edit_even_after_release(engine, token):
    with writer(engine) as session:
        ticket = Tickets().create(session, Create())
        save(session, ticket, phase="fixed")
        key = ticket.id
        edited = False
        with pytest.raises(ConflictError) as err, write_transaction(session):
            with session.begin_nested(), session.begin_nested():
                save(session, ticket, phase="open")
            ticket = reload(session, ticket, token)
            save(session, ticket, summary="Revised")
            edited = True
            save(session, reload(session, ticket, "approval"), phase="fixed")
        assert not edited, "An edit needs a committed editable state before reapproval"
        check_refusal(err)
    with Session(engine) as read:
        row = read.get(Ticket, key)
        assert (row.phase, row.summary) == ("fixed", "Initial")


@pytest.mark.parametrize("first", ["move", "edit"])
def test_a_round_trip_still_counts_across_savepoints(engine, first):
    with writer(engine) as session:
        ticket = Tickets().create(session, Create())
        with pytest.raises(ConflictError) as err, write_transaction(session):
            if first == "move":
                save(session, ticket, phase="fixed")
                save(session, ticket, phase="open")
                last = dict(hours=Decimal("4.00"))
            else:
                save(session, ticket, summary="Changed")
                save(session, ticket, summary="Initial")
                last = dict(phase="fixed")
            with session.begin_nested(), session.begin_nested():
                save(session, reload(session, ticket), **last)
        check_refusal(err)


def test_savepoint_rollback_restores_each_side_and_discards_refusals(engine):
    with writer(engine) as session:
        row = Tickets().create(session, Create())
        with write_transaction(session):
            with session.begin_nested() as outer:
                with session.begin_nested():
                    save(session, row, phase="fixed")
                outer.rollback()
            assert row.phase == "open"
            save(session, row, summary="Allowed")
        save(session, row, phase="fixed")
        with write_transaction(session):
            with session.begin_nested() as child:
                save(session, row, phase="open")
                child.rollback()
            assert row.phase == "fixed"
            with pytest.raises(ConflictError), session.begin_nested():
                save(session, row, summary="Refused")
            save(session, row, phase="closed")
        assert (row.phase, row.summary) == ("closed", "Allowed")


def test_rollback_of_edit_does_not_block_approval(engine):
    with writer(engine) as session:
        row = Tickets().create(session, Create())
        with write_transaction(session):
            with session.begin_nested() as child:
                save(session, row, summary="Discarded")
                child.rollback()
            save(session, row, phase="fixed")
        assert (row.summary, row.phase) == ("Initial", "fixed")


def test_independent_rows_multiple_edits_and_equal_values(engine):
    with writer(engine) as session:
        a = Tickets().create(session, Create())
        b = Tickets().create(session, Create())
        with write_transaction(session):
            save(session, a, summary="First")
            save(session, b, phase="fixed", hours=Decimal("3"))
            save(session, a, summary="Second")
            save(session, b, phase="closed")
        assert (a.summary, b.phase) == ("Second", "closed")


def test_revoking_the_request_grant_after_a_released_savepoint_aborts_all_rows(engine):
    with writer(engine) as session:
        a = Tickets().create(session, Create())
        b = Tickets().create(session, Create())
        grants = {"edit"}
        retain_write_check(session, lambda active: active is session and "edit" in grants)
        with pytest.raises(PermissionDeniedError), write_transaction(session):
            with session.begin_nested():
                save(session, a, summary="Edited")
            save(session, b, phase="fixed")
            grants.clear()
        assert (a.summary, b.phase) == ("Initial", "open")


@pytest.mark.parametrize(
    "verb",
    [
        "update",
        "insert",
        "table",
        "mapping",
        "create",
        "objects",
        "cte",
        "text",
        "connection",
        "ddl",
        "case",
        "alias",
    ],
)
def test_bulk_cannot_skip_a_lock_in_an_authorized_scope(engine, verb):
    from terp.core._internal.session_guard import UnauditedWriteError

    with writer(engine) as session:
        row = Tickets().create(session, Create())
        save(session, row, phase="fixed")
        key = row.id
        patch = update(Ticket).where(Ticket.id == key).values(summary="Bulk")
        with pytest.raises(UnauditedWriteError, match="field lock"), allow_session_writes():
            match verb:
                case "update":
                    session.execute(patch)
                case "insert":
                    session.exec(insert(Ticket).values(phase="fixed"))
                case "table":
                    session.execute(Ticket.__table__.update().values(summary="Bulk"))
                case "mapping":
                    session.bulk_update_mappings(
                        Ticket, [{"id": key, "summary": "Bulk", "version": row.version}]
                    )
                case "create":
                    session.bulk_insert_mappings(Ticket, [{"phase": "fixed"}])
                case "objects":
                    session.bulk_save_objects(iter([Ticket(phase="fixed")]))
                case "connection":
                    session.connection()
                case "ddl":
                    from sqlalchemy import DDL

                    session.execute(DDL("UPDATE test_lock_ticket SET summary='Bulk'"))
                case "alias":
                    session.execute(update(Ticket.__table__.alias("target")).values(summary="Bulk"))
                case "case":
                    from sqlalchemy import column, table
                    from sqlalchemy.sql import quoted_name

                    target = table(quoted_name("TEST_LOCK_TICKET", False), column("summary"))
                    session.execute(update(target).values(summary="Bulk"))
                case "text":
                    from sqlalchemy import text

                    session.execute(text("UPDATE test_lock_ticket SET summary='Bulk'"))
                case "cte":
                    session.execute(select(Ticket).add_cte(patch.cte()))
        session.rollback()
        row = session.exec(select(Ticket)).one()
        assert (row.phase, row.summary) == ("fixed", "Initial")


def test_forged_loaded_state_cannot_unlock_a_persisted_row(engine):
    from sqlalchemy.orm.attributes import set_committed_value

    with writer(engine) as session:
        row = Tickets().create(session, Create())
        save(session, row, phase="fixed")
        key = row.id
        set_committed_value(row, "phase", "open")
        with pytest.raises(ConflictError) as err:
            save(session, row, summary="Forged")
        check_refusal(err)
    with Session(engine) as read:
        assert read.get(Ticket, key).summary == "Initial"


@pytest.mark.parametrize("damage", ["missing", "inconsistent", "chain"])
def test_outer_commit_rejects_missing_or_inconsistent_history(engine, damage):
    from dataclasses import replace
    from terp.core._commit_validation import UnvalidatedWriteError, commit_validation

    with writer(engine) as session:
        row = Tickets().create(session, Create())
        key = row.id
        with pytest.raises((UnvalidatedWriteError, ConflictError)), write_transaction(session):
            save(session, row, summary="First")
            save(session, row, summary="Second")
            journal = commit_validation._journal(session)
            proof = [item.locks for item in journal.changes if item.locks][-1]
            name = "ticket.a-limit"
            if damage == "missing":
                proof.clear()
            elif damage == "inconsistent":
                proof[name] = replace(proof[name], edited=False)
            else:
                proof[name] = replace(proof[name], before=("open", "Wrong", Decimal("3")))
    with Session(engine) as read:
        assert read.get(Ticket, key).summary == "Initial"


def test_flush_without_a_save_refuses_the_commit_even_in_report_mode(engine):
    from terp.core._commit_validation import UnvalidatedWriteError, commit_validation

    with writer(engine, factory=Session) as session, commit_validation.pytest_mode("report"):
        row = Tickets().create(session, Create())
        save(session, row, phase="fixed")
        key = row.id
        row.summary = "Unapproved"
        session.flush()
        session.expunge(row)
        with pytest.raises(UnvalidatedWriteError, match="field lock"):
            session.commit()
        session.rollback()
        assert session.get(Ticket, key).summary == "Initial"


def test_commit_rechecks_the_named_move_grant_after_release(engine, monkeypatch):
    from uuid import uuid4

    from fastapi import FastAPI
    from sqlalchemy import inspect
    from terp.core import (
        ADMIN,
        EDITOR,
        ModuleSpec,
        Permission,
        PermissionModel,
        Policy,
        Principal,
        Rules,
        Transitions,
        bind_transition_principal,
    )
    from terp.core._transition_authority import TransitionAuthority
    from terp.core.rules import _bind_rules, _bound
    from tests.architecture.test_locked_fields import FLOW, lock

    grant = Permission("ticket.resolve", EDITOR)
    restricted = Transitions(
        FLOW.id,
        "phase",
        initial="open",
        moves={("open", "fixed"): grant},
        says="Requires the resolution grant.",
    )
    monkeypatch.setitem(_bound, Ticket, _bind_rules(inspect(Ticket), Rules(lock(), restricted)))
    live = {grant.name}
    app = FastAPI()
    app.state.terp_transition_authority = TransitionAuthority(
        {
            Ticket: ModuleSpec(
                name="ticket", services=(Tickets,), permissions=(grant,), policy=Policy.default()
            )
        },
        PermissionModel(permissions=(grant,)),
        lambda session, subject, name: name in live,
        None,
    )
    actor = Principal(uuid4(), ADMIN)
    with WriteGuardedSession(engine) as session, bind_transition_principal(app, session, actor):
        row = Tickets().create(session, Create())
        with pytest.raises(PermissionDeniedError), write_transaction(session):
            with session.begin_nested():
                save(session, row, phase="fixed")
            live.clear()
        assert row.phase == "open"
        live.add(grant.name)
        with write_transaction(session):
            with session.begin_nested() as child:
                save(session, row, phase="fixed")
                child.rollback()
            live.clear()
            save(session, row, summary="Still allowed")
        assert (row.phase, row.summary) == ("open", "Still allowed")


def test_first_save_checks_database_once_per_lock_per_transaction(engine):
    from terp.core.testing import count_queries

    with writer(engine, expire_on_commit=False) as session:
        row = Tickets().create(session, Create())
        with count_queries(session) as queries, write_transaction(session):
            save(session, row, summary="First edit")
            save(session, row, summary="Second edit")
        origins = [sql for sql in queries.selects if "test_lock_ticket.phase" in sql]
        assert len(origins) == 1, queries


def test_stale_origin_is_not_a_lock_refusal(engine):
    from terp.core import StaleDataError

    with writer(engine, expire_on_commit=False) as session:
        row = Tickets().create(session, Create())
        with writer(engine) as other:
            save(other, other.get(Ticket, row.id), phase="fixed")
        with pytest.raises(StaleDataError) as err:
            save(session, row, summary="Outdated")
        assert "rules" not in err.value.log_context
        assert row.summary == "Initial"


def test_an_insert_hook_cannot_approve_before_identity_assignment(engine):
    class Nested(Tickets):
        def _after_write(self, session, row, action):
            if action is AuditAction.CREATED:
                save(session, row, phase="fixed")

    with writer(engine) as session:
        with pytest.raises(ConflictError) as err:
            Nested().create(session, Create())
        check_refusal(err)
        assert not session.exec(select(Ticket)).all()


def test_caught_bulk_refusal_poisoning_stays_with_its_savepoint(engine):
    from terp.core._internal.session_guard import UnauditedWriteError

    with writer(engine) as session:
        row = Tickets().create(session, Create())
        with pytest.raises(UnauditedWriteError), write_transaction(session):
            save(session, row, summary="Undone")
            with allow_session_writes(), pytest.raises(UnauditedWriteError):
                session.execute(insert(Ticket).values(phase="fixed"))
        assert row.summary == "Initial"
        with write_transaction(session):
            with pytest.raises(UnauditedWriteError), session.begin_nested(), allow_session_writes():
                session.execute(update(Ticket).values(phase="fixed"))
            save(session, row, summary="Allowed")
        assert row.summary == "Allowed"


BULK_HELPERS = {
    "objects": lambda session: session.bulk_save_objects([Ticket(phase="fixed")]),
    "inserts": lambda session: session.bulk_insert_mappings(Ticket, [{"phase": "fixed"}]),
    "updates": lambda session: session.bulk_update_mappings(Ticket, []),
}


@pytest.mark.parametrize("helper", sorted(BULK_HELPERS))
def test_a_caught_refusal_of_a_bulk_helper_still_refuses_the_whole_write(engine, helper):
    from terp.core._internal.session_guard import UnauditedWriteError

    with writer(engine) as session:
        row = Tickets().create(session, Create())
        with pytest.raises(UnauditedWriteError), write_transaction(session):
            save(session, row, summary="Undone")
            with allow_session_writes(), pytest.raises(UnauditedWriteError):
                BULK_HELPERS[helper](session)
        assert row.summary == "Initial"


def test_audit_tracks_only_judged_and_committed_changes(engine, terp_audit):
    from terp.capabilities.audit import AuditEvent, persist_audit
    from terp.core import AuditPolicy
    from terp.core.rules import _revisions

    AuditEvent.__table__.create(engine)
    terp_audit(AuditPolicy.default(), sink=persist_audit)
    revisions = _revisions[Ticket]
    with writer(engine) as session:
        row = Tickets().create(session, Create())
        with write_transaction(session):
            save(session, row, summary="Committed")
            with session.begin_nested() as child:
                save(session, row, hours=Decimal("4"))
                child.rollback()
        save(session, row, phase="fixed")
        save(session, row, count=2)
        with pytest.raises(ConflictError) as err, write_transaction(session):
            save(session, row, phase="open")
            save(session, row, summary="Rolled back")
        assert err.value.log_context["rules"] == {"ticket.a-limit": revisions["ticket.a-limit"]}
    with Session(engine) as read:
        events = [event.rules for event in read.exec(select(AuditEvent))]
        assert len(events) == 4
        assert events.count(revisions) == 2  # Insert and move
        assert {"ticket.a-limit": revisions["ticket.a-limit"]} in events
        assert None in events


def test_rejects_an_identity_switch_after_a_save(engine):
    from uuid import uuid4
    from terp.core._commit_validation import UnvalidatedWriteError

    with writer(engine) as session:
        row = Tickets().create(session, Create())
        key = row.id
        with pytest.raises(UnvalidatedWriteError, match="identity"), write_transaction(session):
            save(session, row, summary="Changed")
            save(session, row, id=uuid4())
    with Session(engine) as read:
        assert read.get(Ticket, key).summary == "Initial"


def test_unloaded_origin_refuses_an_absent_row(engine):
    from terp.core import NotFoundError

    with writer(engine, expire_on_commit=False) as session:
        row = Tickets().create(session, Create())
        with writer(engine) as other:
            Tickets().delete(other, row.id)
        with pytest.raises(NotFoundError) as err:
            save(session, row, summary="Absent")
        assert "rules" not in err.value.log_context


def test_no_registered_locks_leave_unrelated_sessions_alone(monkeypatch):
    from terp.core import _lock_bulk, _lock_history

    monkeypatch.setattr(_lock_bulk, "locked_models", {})
    monkeypatch.setattr(_lock_history, "locked_models", {})
    rows = iter([Ticket()])
    assert _lock_bulk.check_objects(None, rows) is rows
    _lock_history.verify_locks([])


def test_scoped_origin_and_tenant_are_preserved_on_reload(engine):
    from typing import ClassVar
    from uuid import uuid4

    from sqlalchemy.orm import registry
    from terp.capabilities.tenancy import TenantScopedMixin, TenantScopedService, tenant_context
    from terp.core import BaseTable, NotFoundError, Rules
    from terp.core._commit_validation import UnvalidatedWriteError
    from tests.architecture.test_locked_fields import FLOW, lock

    class ScopedBase(BaseTable, registry=registry()):
        pass

    class ScopedTicket(ScopedBase, TenantScopedMixin, table=True):
        __tablename__ = "test_lock_scoped"
        phase: str = "open"
        summary: str = "Initial"
        hours: Decimal = Decimal("3")
        rules: ClassVar[Rules] = Rules(FLOW, lock(fields=("summary",)))

    class ScopedTickets(TenantScopedService[ScopedTicket, Create, Patch]):
        model = ScopedTicket

    ScopedTicket.__table__.create(engine)
    owner, other = uuid4(), uuid4()
    service = ScopedTickets()
    app = ticket_app(ScopedTickets)
    with tenant_context(owner), writer(engine, app=app, expire_on_commit=False) as session:
        row = service.create(session, Create())
        key = row.id
        session.expunge(row)
    with tenant_context(other), writer(engine, app=app) as session:
        ids = select(ScopedTicket.id)
        assert session.execute(union_all(ids, ids)).all() == []
        row.summary = "Invisible"
        with pytest.raises(NotFoundError):
            service._save(session, row, AuditAction.UPDATED)
    with tenant_context(owner), writer(engine, app=app) as session:
        with pytest.raises(UnvalidatedWriteError, match="identity"), write_transaction(session):
            row = service.get(session, key)
            row.summary = "Changed"
            service._save(session, row, AuditAction.UPDATED)
            session.expunge(row)
            row = service.get(session, key)
            row.tenant_id = other
            service._save(session, row, AuditAction.UPDATED)
        assert service.get(session, key).summary == "Initial"


def archiving(engine, *locks, tenant=False):
    """A service on a table that keeps its archived rows, with *locks* beside its flow."""
    from typing import ClassVar

    from sqlalchemy.orm import registry
    from terp.capabilities.tenancy import TenantScopedMixin, TenantScopedService
    from terp.core import BaseService, BaseTable, Rules, SoftDeleteMixin
    from tests.architecture.test_locked_fields import FLOW

    traits, base = ((TenantScopedMixin,), TenantScopedService) if tenant else ((), BaseService)

    class KeptBase(BaseTable, registry=registry()):
        pass

    class Kept(KeptBase, SoftDeleteMixin, *traits, table=True):
        __tablename__ = "test_lock_archived"
        phase: str = "open"
        summary: str = "Initial"
        remark: str = ""
        rules: ClassVar[Rules] = Rules(FLOW, *locks)

    class Archive(base[Kept, Create, Patch]):
        model = Kept

    Kept.__table__.create(engine)
    return Archive(), ticket_app(Archive)


def summary_lock():
    from tests.architecture.test_locked_fields import lock

    return lock(fields=("summary",))


def kept_value(engine, service, key, name):
    with Session(engine) as read:
        return getattr(read.get(service.model, key), name)


@pytest.mark.parametrize("locks", [0, 1], ids=["without a lock", "with a lock"])
def test_a_lock_changes_nothing_else_about_an_archived_row(engine, locks):
    """The table answers the same as before it had a lock: the archived row is there, and a row
    that somebody else archived in the meantime is out of date."""
    from terp.core import StaleDataError

    service, app = archiving(engine, *[summary_lock()] * locks)
    with writer(engine, app=app, expire_on_commit=False) as session:
        row = service.create(session, Create())
        key = row.id
        service.delete(session, key)
        row.remark = "Called back"
        service._save(session, row, AuditAction.UPDATED)
        late = service.create(session, Create())
        with writer(engine, app=app) as colleague:
            service.delete(colleague, late.id)
        late.remark = "Too late"
        with pytest.raises(StaleDataError):
            service._save(session, late, AuditAction.UPDATED)
    assert kept_value(engine, service, key, "remark") == "Called back"


@pytest.mark.parametrize("phase", ["open", "fixed"])
def test_a_lock_still_judges_an_archived_row(engine, phase):
    service, app = archiving(engine, summary_lock())
    with writer(engine, app=app, expire_on_commit=False) as session:
        row = service.create(session, Create())
        key = row.id
        row.phase = phase
        service._save(session, row, AuditAction.UPDATED)
        service.delete(session, key)
        row.summary = "Revised"
        if phase == "open":
            service._save(session, row, AuditAction.UPDATED)
        else:
            with pytest.raises(ConflictError) as err:
                service._save(session, row, AuditAction.UPDATED)
            check_refusal(err)
    assert kept_value(engine, service, key, "summary") == ("Revised" if phase == "open" else "Initial")


def test_an_archived_row_of_another_tenant_stays_hidden_from_a_lock(engine):
    from uuid import uuid4

    from terp.capabilities.tenancy import tenant_context
    from terp.core import NotFoundError

    service, app = archiving(engine, summary_lock(), tenant=True)
    with tenant_context(uuid4()), writer(engine, app=app, expire_on_commit=False) as session:
        row = service.create(session, Create())
        service.delete(session, row.id)
        session.expunge(row)
    with tenant_context(uuid4()), writer(engine, app=app) as session, pytest.raises(NotFoundError):
        row.remark = "Invisible"
        service._save(session, row, AuditAction.UPDATED)
