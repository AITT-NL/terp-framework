"""Executable relationship policy on a project, its assignments and their children."""

from typing import ClassVar
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from sqlmodel import Session, create_engine, select

from terp.core import (
    BaseSchema, BaseService, BaseTable, BaseUpdateSchema, Relation, Roles,
    RowAccess, Rules, Transitions, bind_audit_actor, write_transaction,
)
from terp.core._internal.row_reader import bind_request_reader
from terp.core._internal.session_guard import WriteGuardedSession
from terp.core.errors import PermissionDeniedError
from terp.core.scoping import apply_row_scope


class RelationalMembership(BaseTable, table=True):
    __tablename__ = "relation_membership"
    project_id: UUID
    member_id: UUID
    row_access: ClassVar[RowAccess] = RowAccess.shared(reason="Project rosters are public.")


assigned = Relation("assignee_id")
participant = Relation("id", RelationalMembership, "project_id", "member_id")
member = Relation("project_id", RelationalMembership, "project_id", "member_id")


class RelationalAssignment(BaseTable, table=True):
    __tablename__ = "relation_assignment"
    status: str = "open"
    rules: ClassVar[Rules] = Rules(
        Transitions("relation.flow", "status", initial="open", moves={("open", "done"): None},
                    says="An open assignment may be completed.")
    )
    assignee_id: UUID
    project_id: UUID
    row_access: ClassVar[RowAccess] = RowAccess.related(
        read=[assigned, member, participant], write=[assigned, member], delete=[assigned]
    )


class RelationalEntry(BaseTable, table=True):
    __tablename__ = "relation_entry"
    parent_id: UUID
    row_access: ClassVar[RowAccess] = RowAccess.related(read=[Relation("parent_id", RelationalAssignment)])


class Create(BaseSchema):
    assignee_id: UUID
    project_id: UUID


class Edit(BaseUpdateSchema):
    assignee_id: UUID


class RelationalAssignments(BaseService[RelationalAssignment, Create, Edit]):
    model = RelationalAssignment


@pytest.fixture
def engine(terp_db_url):
    db = create_engine(terp_db_url)
    try:
        for model in RelationalMembership, RelationalAssignment, RelationalEntry:
            model.__table__.create(db)
        yield db
    finally:
        db.dispose()


def test_visibility_and_mutation_paths(engine):
    alice, bob, carol, project = uuid4(), uuid4(), uuid4(), uuid4()
    service = RelationalAssignments()
    with WriteGuardedSession(engine) as session, bind_request_reader(alice, Roles.EDITOR):
        row = service.create(session, Create(assignee_id=alice, project_id=project))
        key = row.id
        assert service.list(session, skip=0, limit=10)[1] == 1
        with pytest.raises(PermissionDeniedError):
            service.update(session, key, Edit(version=1, assignee_id=bob))
        session.rollback()
        assert service.get(session, key).assignee_id == alice
    with engine.begin() as conn:
        conn.execute(sa.insert(RelationalEntry).values(parent_id=key, id=uuid4()))
        conn.execute(sa.insert(RelationalMembership), [
            dict(id=uuid4(), project_id=project, member_id=bob),
            dict(id=uuid4(), project_id=key, member_id=carol),
        ])
    for actor in [alice, bob, carol, uuid4(), None]:
        with WriteGuardedSession(engine) as session, bind_request_reader(actor, Roles.EDITOR):
            with bind_audit_actor(alice):
                expected = int(actor in (alice, bob, carol))
                assert service.list(session, skip=0, limit=10)[1] == expected
                assert len(session.exec(select(RelationalEntry)).all()) == expected
            if actor in (bob, carol):
                with pytest.raises(PermissionDeniedError):
                    service.delete(session, key)
            if actor == carol:
                with pytest.raises(PermissionDeniedError):
                    service.update(session, key, Edit(version=999, assignee_id=carol))
    with Session(engine) as session, bind_audit_actor(bob):
        with pytest.raises(PermissionDeniedError), write_transaction(session):
            service.update(session, key, Edit(version=1, assignee_id=bob))
            session.execute(sa.delete(RelationalMembership).where(RelationalMembership.member_id == bob))
        assert service.get(session, key).assignee_id == alice
    with Session(engine) as session:
        assert not session.exec(apply_row_scope(RelationalAssignment, select(RelationalAssignment))).all()
        with bind_audit_actor(alice):
            service.delete(session, key)
            assert not session.exec(apply_row_scope(RelationalEntry, select(RelationalEntry))).all()


def test_a_missing_relation_is_named_before_a_later_save(engine):
    """Bob may see the row and not remove it, whatever version he saw (ADR 0029, ADR 0254)."""
    alice, bob, project = uuid4(), uuid4(), uuid4()
    service = RelationalAssignments()
    with Session(engine) as session, bind_audit_actor(alice):
        key = service.create(session, Create(assignee_id=alice, project_id=project)).id
    with engine.begin() as conn:
        conn.execute(sa.insert(RelationalMembership).values(id=uuid4(), project_id=project, member_id=bob))
    with WriteGuardedSession(engine) as session, bind_request_reader(bob, Roles.EDITOR):
        assert service.get(session, key).status == "open"
        with engine.begin() as conn:
            conn.execute(sa.update(RelationalAssignment.__table__).values(version=2))
        with pytest.raises(PermissionDeniedError):
            service.delete(session, key)


def test_incomplete_or_invalid_paths_refuse():
    with pytest.raises(ValueError, match="read relation"):
        RowAccess.related(read=[])
    with pytest.raises(ValueError, match="permit reads"):
        RowAccess.related(read=[member], write=[assigned])
    for path in (Relation("version"), Relation("id", subject="id"),
                 Relation("id", RelationalAssignment, "project_id"), Relation("id", BaseTable)):
        with pytest.raises(ValueError):
            path.validate(RelationalAssignment)
    assert RelationalAssignment.row_access.relations.record()["read"][1]["via"] == "relation_membership"


def test_detached_hidden_and_unbound_writes_fail_closed(engine):
    from terp.core import available_transitions
    from terp.core.relations import require_relation

    alice, bob = uuid4(), uuid4()
    with Session(engine, expire_on_commit=False) as session, bind_audit_actor(alice):
        service = RelationalAssignments()
        row = service.create(session, Create(assignee_id=alice, project_id=uuid4()))
        assert available_transitions(session, row) == []
        with bind_request_reader(bob, Roles.EDITOR), pytest.raises(PermissionDeniedError):
            require_relation(session, row)
        with pytest.raises(PermissionDeniedError), write_transaction(session):
            with bind_request_reader(bob, Roles.EDITOR):
                service.create(session, Create(assignee_id=bob, project_id=uuid4()))
        session.expunge(row)
        with pytest.raises(PermissionDeniedError):
            require_relation(session, row)
        with pytest.raises(PermissionDeniedError):
            require_relation(session, RelationalEntry(parent_id=uuid4()), creating=True)


def test_same_session_required_in_an_explicit_unit(engine):
    from terp.core._internal.session_guard import UnauditedWriteError

    with Session(engine) as first, Session(engine) as second, write_transaction(first):
        with pytest.raises(UnauditedWriteError, match="same session"), write_transaction(second):
            pytest.fail("A nested unit used another session")


def test_action_hints_respect_module_and_relationship_rights(engine):
    from terp.core import ModuleSpec, Policy, Principal, available_transitions
    from terp.core import bind_transition_principal, create_app
    from terp.core.authz import rows_json

    spec = ModuleSpec(name="assignments", services=(RelationalAssignments,), policy=Policy.default())
    assert rows_json(spec)["relation_assignment"]["relations"]["delete"] == [assigned.record()]
    app = create_app([spec])
    alice = Principal(id=uuid4(), role=Roles.EDITOR)
    bob = Principal(id=uuid4(), role=Roles.EDITOR)
    viewer = Principal(id=alice.id, role=Roles.VIEWER)
    with Session(engine) as session:
        with bind_transition_principal(app, session, alice):
            row = RelationalAssignments().create(session, Create(assignee_id=alice.id, project_id=uuid4()))
            assert available_transitions(session, row) == ["done"]
        with bind_transition_principal(app, session, bob):
            assert available_transitions(session, row) == []
        with bind_transition_principal(app, session, viewer):
            assert available_transitions(session, row) == []


def test_served_session_never_uses_a_rebound_audit_identity(engine):
    from terp.core.row_access import _serve

    caller = uuid4()
    service = RelationalAssignments()
    with WriteGuardedSession(engine) as session, bind_audit_actor(caller):
        service.create(session, Create(assignee_id=caller, project_id=uuid4()))
        _serve(session)
        assert not session.exec(select(RelationalAssignment)).all()
        with pytest.raises(PermissionDeniedError):
            service.create(session, Create(assignee_id=caller, project_id=uuid4()))


def test_final_relationship_keys_are_checked_even_in_report_mode(engine):
    from terp.core._commit_validation import commit_validation

    actor = uuid4()

    def redirect(mapper, connection, row):
        row.assignee_id = uuid4()

    sa.event.listen(RelationalAssignment, "before_insert", redirect)
    try:
        with commit_validation.pytest_mode("report"), Session(engine) as session, bind_audit_actor(actor):
            with pytest.raises(PermissionDeniedError):
                RelationalAssignments().create(session, Create(assignee_id=actor, project_id=uuid4()))
            assert session.exec(select(RelationalAssignment)).all() == []
    finally:
        sa.event.remove(RelationalAssignment, "before_insert", redirect)


def test_unchecked_rows_added_late_in_a_flush_are_refused(engine):
    actor = uuid4()
    with Session(engine) as session, bind_audit_actor(actor):
        @sa.event.listens_for(session, "before_flush")
        def late_insert(active, flush, instances):
            active.add(RelationalAssignment(project_id=uuid4(), assignee_id=actor))

        with pytest.raises(PermissionDeniedError):
            RelationalAssignments().create(session, Create(assignee_id=actor, project_id=uuid4()))
        assert not session.exec(select(RelationalAssignment)).all()
