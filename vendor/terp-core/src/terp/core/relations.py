"""Declarative, additive row restrictions for UUID relationships."""

from __future__ import annotations

from dataclasses import dataclass

import sqlalchemy as sa
from sqlmodel import Session, SQLModel, select

from terp.core._commit_validation import commit_validation
from terp.core.base_models import SoftDeleteMixin
from terp.core.errors import PermissionDeniedError


@dataclass(frozen=True, slots=True)
class Relation:
    """A direct principal, a link carrying that principal, or a scoped parent.

    Relation("assignee_id") matches one column on this row.
    Relation("project_id", Membership, "project_id", "member_id") matches a
    membership. Relation("project_id", Project) inherits project visibility.
    """

    local: str
    via: type[SQLModel] | None = None
    remote: str = "id"
    subject: str | None = None

    def validate(self, model: type) -> None:
        _column(model, self.local)
        if self.via is None:
            if self.subject is not None or self.remote != "id":
                raise ValueError("A direct relation takes only the subject column")
            return
        from terp.core.row_access import declared_row_access

        if declared_row_access(self.via) is None:
            raise ValueError("The related table must declare row_access")
        _column(self.via, self.remote)
        if self.subject is not None:
            _column(self.via, self.subject)
        elif self.remote != "id":
            raise ValueError("An inherited relation must point to the parent's id")

    def record(self) -> dict:
        return dict(local=self.local, via=self.via.__table__.fullname if self.via else None,
                    remote=self.remote, subject=self.subject)

    def matches(self, value, actor):
        if self.via is None:
            return value == actor
        from terp.core.scoping import apply_row_scope

        # No implicit correlation, even when the caller joins the membership table.
        query = apply_row_scope(self.via, select(getattr(self.via, self.remote)))
        if self.subject is not None:
            query = query.where(getattr(self.via, self.subject) == actor)
        return value.in_(query.correlate(None))


def _column(model, key):
    column = model.__table__.c.get(key)
    if column is None or not isinstance(column.type, sa.Uuid):
        raise ValueError(f"{model.__name__}.{key} must name a UUID column")


@dataclass(frozen=True, slots=True)
class Relations:
    read: tuple[Relation, ...]
    write: tuple[Relation, ...]
    delete: tuple[Relation, ...]

    def __post_init__(self):
        if not self.read or not all(type(path) is Relation for path in self.read):
            raise ValueError("Declare at least one read relation")
        if not set(self.write + self.delete) <= set(self.read):
            raise ValueError("Each write or delete path must also permit reads")

    def record(self):
        return {key: [path.record() for path in getattr(self, key)]
                for key in ("read", "write", "delete")}

    def predicate(self, model, actor):
        return sa.or_(*(path.matches(getattr(model, path.local), actor) for path in self.read))


def require_relation(session, entity, *, deleting=False, creating=False, retain=True):
    """Check persisted and proposed keys, also retaining both across lock waits."""
    from terp.core.row_access import declared_row_access, relation_actor

    model = type(entity)
    access = declared_row_access(model)
    if access is None or access.relations is None:
        return
    actor = relation_actor(session)
    paths = access.relations.delete if deleting else access.relations.write
    if not paths or actor is None:
        raise PermissionDeniedError()
    with session.no_autoflush:
        before = None
        if not creating:
            from terp.core.scoping import apply_row_scope

            state = sa.inspect(entity)
            if state.identity is None or state.session is not session:
                raise PermissionDeniedError()
            query = select(*(getattr(model, path.local) for path in paths))
            before = session.execute(apply_row_scope(model, query).where(
                model.id == state.identity[0]
            )).first()
            if before is None:
                raise PermissionDeniedError()
        proposed = tuple(getattr(entity, path.local) for path in paths)
        for values in {proposed, tuple(before) if before is not None else proposed}:
            check = _grant(paths, values, actor)
            if not check(session):
                raise PermissionDeniedError()
            if retain:
                commit_validation.require_at_commit(session, check)
    return paths, proposed


def _grant(paths, values, actor):
    def allowed(session: Session) -> bool:
        from terp.core.row_access import relation_actor

        if relation_actor(session) != actor:
            return False
        clause = sa.or_(*(path.matches(sa.literal(value, type_=sa.Uuid()), actor)
                          for path, value in zip(paths, values, strict=True)))
        return bool(session.scalar(sa.select(clause)))

    return allowed


_CHECKED_KEYS = object()


@sa.event.listens_for(Session, "before_flush")
def _enforce_relations(session, flush, instances):
    # Cover hooks, savepoints and automatic flushes too. Check the original
    # row directly in the database before its relationship keys can change.
    checked = flush.attributes[_CHECKED_KEYS] = {}
    for rows, creating, deleting in (
        (session.new, True, False), (session.dirty, False, False), (session.deleted, False, True)
    ):
        for row in rows:
            archived = isinstance(row, SoftDeleteMixin) and sa.inspect(row).attrs["deleted_at"].history.has_changes()
            snapshot = require_relation(session, row, creating=creating, deleting=deleting or archived and not creating)
            if snapshot is not None:
                checked[sa.inspect(row)] = (snapshot, deleting)


@sa.event.listens_for(Session, "after_flush")
def _verify_flushed_keys(session, flush):
    """ORM relationship synchronization can change a key after before_flush."""
    from terp.core.row_access import declared_row_access

    checked = flush.attributes[_CHECKED_KEYS]
    for state, (deleted, list_only) in flush.states.items():
        access = declared_row_access(state.class_)
        if list_only or access is None or access.relations is None:
            continue
        if state not in checked:
            raise PermissionDeniedError()
        (paths, proposed), deleting = checked[state]
        if deleting != deleted or proposed != tuple(state.dict.get(path.local) for path in paths):
            raise PermissionDeniedError()
