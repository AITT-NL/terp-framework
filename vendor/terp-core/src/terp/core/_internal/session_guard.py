"""Runtime write-guarded ``Session`` — the structural half of the audited chokepoint.

:data:`terp.core.db.SessionDep` hands out a :class:`WriteGuardedSession` whose
persistence methods (``add`` / ``add_all`` / ``delete`` / ``merge`` / ``commit`` /
the ``bulk_*`` helpers / a DML ``execute`` / ``exec``) **fail closed** unless they
run inside :func:`allow_session_writes` — the dynamic scope that
:meth:`terp.core.BaseService._save` / ``_remove`` open around every write. So a
module that tries to persist a mutation *outside* the audited ``BaseService``
chokepoint — ``session.add(row); session.commit()`` under **any** variable name, or
a smuggled ``session.execute(update(...))`` — raises :class:`UnauditedWriteError`
at runtime instead of silently skipping the audit trail, actor-stamp, event hook,
and 409 mapping. The chokepoint owns the commit and the scope is **re-entrant** (ADR
0038): only the outermost write commits, so a nested write joins it as one audited,
atomic unit with no double commit.

This is the runtime, structural counterpart to the build-time ``terp.arch``
``mutations_emit_audit`` rule (the two-layer discipline, ADR 0006): the rule
flags direct session writes statically, and this guard catches every direct
request-``Session`` method shape dynamically — regardless of how the session
variable is named or which package the write lives in. The separate raw
engine/connection surface is guarded by the build-time ``no_raw_connection_access``
rule (and ``connection()`` itself is guarded here). This module lives under ``_internal`` so a module cannot import
:func:`allow_session_writes` to wave itself past the guard (the ``no_internal_imports``
rule forbids importing ``terp.core._internal`` from a module — the second layer
protecting the guard itself).

Reads stay unguarded for *writes* but are **row-scoped**. The ORM execution hook finds every
mapped entity a read names, wherever it names it (an alias, a relationship loader, an aggregate, a
loader option, a ``VALUES`` row, a column property or a row predicate of a model it loads), and
hands the read their criteria. :mod:`terp.core._scope_compiler` writes each criterion into every SELECT that reads the
table. A subclass of a model counts with it: the rows of a base can be of a subclass, and bring in
what that one is related to. Only the row that a column refresh reads is exempt, so the write
chokepoint can refresh a just-soft-deleted row without granting the exemption to anything else
that read brings in. ``get`` also checks visibility before its identity-map fast path. A read that
reaches a row-scoped table only through its Core ``Table`` names no mapped entity, and literal SQL
cannot be read at all, so the hook refuses either with :class:`UnscopedReadError` instead of
running it unscoped (ADR 0204 decision 6). A ``SELECT`` that carries an ``INSERT``, ``UPDATE`` or
``DELETE`` in a CTE is a write, not a read. ``flush`` is intentionally **not**
write-guarded so SQLAlchemy autoflush keeps working — nothing a guarded session flushes is
durable without the guarded ``commit`` (the request session is rolled back on close), and
``add`` / ``delete`` are already refused outside the scope, so no new or deleted row can be
staged outside it.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from contextvars import ContextVar
from typing import Any, Literal

from sqlalchemy import event
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import ORMExecuteState
from sqlmodel import Session, SQLModel, select

from terp.core._class_scope import _by_root, _has_key, _has_scoped_kind, _models_named_by, _row_scopes
from terp.core._lock_bulk import (
    UnauditedWriteError, _connection, check_connection, check_mapper, check_objects, check_opaque, _plain_select,
    same_physical_connection as same_physical_connection,
)
from terp.core._commit_validation import commit_validation
from terp.core._scope_compiler import write_row_scope
from terp.core._statement_sql import RowScope, _entities_in, _is_about, _mapping_sql, _named_by_options, _writes
from terp.core.row_access import _reading_through, _session_read
from terp.core.scoping import (
    UNSCOPED_READ_REMEDY,
    UnscopedReadError,
    _core_only_reads,
    _core_read_mappers,
    apply_row_scope,
)


def record_write(
    session: Session, entity: object, operation: Literal["save", "remove", "append", "fields"],
    *fields: str, locks=None,
) -> None:
    """Capture the row and operation accepted by the writer in this transaction."""
    commit_validation.accept(session, entity, operation, fields, locks=locks)


# Dynamic-scope flag: True only while BaseService._save / _remove are persisting.
# A ContextVar (not a session attribute) so the scope follows the call stack — the
# audit sink's nested session.add and an _after_write side effect are inside it —
# and token-based reset keeps nested writes correct (a service whose _after_write
# calls another _save) and restores the previous state even if the body raises.
_write_allowed: ContextVar[bool] = ContextVar(
    "terp_session_write_allowed", default=False
)

# Request-method gate: True while serving a request authorized at the read tier —
# any method outside terp.core.routing.MUTATING_METHODS, which is every safe method
# and anything else a route may be registered under. A write attempted during such a
# request fails closed even inside the BaseService write scope, so such a handler
# cannot persist a change it was only authorized to *read* — the deny-by-default
# guard derives the role tier from the HTTP method, so a write during a GET runs at
# the read tier (a privilege-tier escape). The default is False, so a non-HTTP
# context (a test, the CLI, a migration) is unaffected.
_read_only_request: ContextVar[bool] = ContextVar(
    "terp_read_only_request", default=False
)

# Re-entrancy depth of the audited write chokepoint. Each BaseService._save /
# _remove opens one unit of work; the OUTERMOST (depth 0 -> 1) owns the single
# commit, and a nested write (an _after_write that calls self._save) joins the same
# transaction (stage + flush, no commit) — so every write, however nested, lands as
# one audited, atomic unit and there is no double-commit / half-committed footgun.
# Separate from the allow flag (which forbid_session_writes toggles) so the depth is
# never disturbed by re-arming the guard around a hook.
_write_session: ContextVar[Session | None] = ContextVar("terp_write_session", default=None)
_write_depth: ContextVar[int] = ContextVar("terp_session_write_depth", default=0)


class ReadOnlyRequestError(RuntimeError):
    """A write was attempted while serving a safe (read-only) HTTP method.

    The deny-by-default guard authorizes a request by HTTP method — a safe method
    (``GET`` / ``HEAD`` / ``OPTIONS``) is checked against the policy's *read*
    requirement — so a write during one is a privilege-tier escape: a caller cleared
    only the read tier yet mutated. Like :class:`UnauditedWriteError` it is a
    *programming* error (a mutating safe-method handler) and surfaces as a generic
    500. Move the write behind a ``POST`` / ``PUT`` / ``PATCH`` / ``DELETE`` route so
    it is authorized at the write tier (and audited). This is the runtime half of the
    build-time ``safe_methods_are_read_only`` rule.
    """


@contextlib.contextmanager
def allow_session_writes() -> Iterator[None]:
    """Open the dynamic scope in which a :class:`WriteGuardedSession` accepts writes."""
    token = _write_allowed.set(True)
    try:
        yield
    finally:
        _write_allowed.reset(token)


@contextlib.contextmanager
def enter_write_unit(session: Session | None = None) -> Iterator[bool]:
    """Open the audited write scope and join the current unit of work; yield outermost-ness.

    The outer unit alone commits. Nested refusals stay with their transaction
    until rollback, even when the caller catches them (ADRs 0038, 0230).
    """
    outermost = _write_depth.get() == 0
    owner = _write_session.get()
    if not outermost and owner is not None and session is not None and session is not owner:
        raise UnauditedWriteError("Nested writes must use the same session")
    session_token = _write_session.set(session if outermost else owner)
    depth_token = _write_depth.set(_write_depth.get() + 1)
    allow_token = _write_allowed.set(True)
    try:
        yield outermost
    except Exception as refusal:
        if session is not None and not outermost:
            commit_validation.refuse_unit(session, refusal)
        raise
    finally:
        _write_allowed.reset(allow_token)
        _write_depth.reset(depth_token)
        _write_session.reset(session_token)


@contextlib.contextmanager
def forbid_session_writes() -> Iterator[None]:
    """Re-close the write scope for the duration of the block (re-arm the guard).

    Service writes may still nest. Raw writes in hooks remain forbidden.
    """
    token = _write_allowed.set(False)
    try:
        yield
    finally:
        _write_allowed.reset(token)


@contextlib.contextmanager
def write_transaction(session: Session) -> Iterator[None]:
    """Group service writes and DTO construction. Never open raw writes to the caller.

    The outer unit alone commits. Nested failures poison it even if caught.
    Only transaction-backed audit and outbox sinks can roll back with the rows.
    """
    with enter_write_unit(session) as outer:
        try:
            with forbid_session_writes():
                yield
            if outer:
                commit_validation.commit(session, strict=True)
        except BaseException:
            if outer:
                session.rollback()
            raise


@contextlib.contextmanager
def read_only_request(read_only: bool) -> Iterator[None]:
    """Mark the current request read-only (or not) for the duration of the block.

    ``terp.core.create_app`` mounts a per-request dependency that opens this for a
    safe HTTP method (``GET`` / ``HEAD`` / ``OPTIONS``), so a write through the
    ``BaseService`` chokepoint then fails closed (:class:`ReadOnlyRequestError`) — the
    runtime half of the build-time ``safe_methods_are_read_only`` rule. It is set in
    an **async** dependency (like the audit-actor binder) so the flag propagates into
    the threadpooled sync route, and token-based reset restores the previous state
    even if the body raises, so it never leaks across requests sharing a worker thread.
    """
    token = _read_only_request.set(read_only)
    try:
        yield
    finally:
        _read_only_request.reset(token)


@contextlib.contextmanager
def fresh_write_scope() -> Iterator[None]:
    """Run a body as a brand-new, independent unit of work, clearing inherited write state.

    A background job's runner (``terp.core._internal.job_runtime.run_job``) opens this
    around the handler. The in-process job queue runs a handler **inline in the caller's
    context**, so without this the job would inherit the *enclosing request's* write state:
    a job enqueued from within an audited write would see ``_write_depth > 0`` and its own
    ``_save`` would treat itself as *nested*, deferring the single commit to an "outer" unit
    that lives on a **different** session and never commits it — a silently lost, unaudited
    write — and a job enqueued during a safe (read-only) request would be wrongly refused.
    Resetting the depth (to 0), the write-allow flag (to closed), and the read-only flag (to
    off) makes the job its **own** outermost unit at the envelope's authority, so its writes
    commit and are audited regardless of what scheduled it. Token-based reset restores the
    caller's state even if the body raises.
    """
    session_token = _write_session.set(None)
    depth_token = _write_depth.set(0)
    allow_token = _write_allowed.set(False)
    read_only_token = _read_only_request.set(False)
    try:
        yield
    finally:
        _write_session.reset(session_token)
        _read_only_request.reset(read_only_token)
        _write_allowed.reset(allow_token)
        _write_depth.reset(depth_token)


def _require_write_scope(operation: str) -> None:
    """Raise unless a write is permitted here.

    Fail closed in two cases: while serving a safe (read-only) HTTP method — a write
    there is a privilege-tier escape, refused even inside the chokepoint
    (:class:`ReadOnlyRequestError`) — and outside the audited
    :func:`allow_session_writes` scope (:class:`UnauditedWriteError`).
    """
    if _read_only_request.get():
        raise ReadOnlyRequestError(
            f"{operation!r} attempted while serving a read-only request — a method "
            "outside POST/PUT/PATCH/DELETE, or a route declared terp.core.read_only; "
            "a request authorized at the read tier must not mutate — move the write "
            "behind a POST/PUT/PATCH/DELETE route so it is authorized at the write "
            "tier and audited"
        )
    if not _write_allowed.get():
        raise UnauditedWriteError(
            f"{operation!r} on the request Session outside the audited write "
            "chokepoint; persist through terp.core.BaseService (create / update / "
            "delete, or self._save / self._remove in a bespoke mutation) so every "
            "write is audited, actor-stamped, and event-hooked"
        )


def _is_read_statement(statement: Any) -> bool:
    """True for a ``SELECT`` that writes nothing (a read); every other statement is a write.

    Only a structured SELECT or a compound of such reads qualifies. Check
    every part for writes, including the branches and the whole compound. A
    ``SELECT`` that carries an ``INSERT``, ``UPDATE`` or ``DELETE`` in a CTE runs it.
    Anything else handed to ``execute`` / ``exec`` — a Core ``insert`` / ``update`` /
    ``delete``, a raw ``text(...)`` — requires the write scope.
    """
    return _plain_select(statement) and not _writes(statement)


class WriteGuardedSession(Session):
    """A :class:`~sqlmodel.Session` that refuses to persist outside the audited chokepoint.

    Handed out by :data:`terp.core.db.SessionDep`. Every mutating method checks
    :func:`allow_session_writes` first and raises :class:`UnauditedWriteError` when
    called outside it; reads pass straight through. See the module docstring for
    the rationale and the deliberate non-guarding of ``flush``.
    """

    def add(self, instance: object, *args: Any, **kwargs: Any) -> None:
        _require_write_scope("add")
        super().add(instance, *args, **kwargs)

    def add_all(self, instances: Any) -> None:
        _require_write_scope("add_all")
        super().add_all(instances)

    def delete(self, instance: object, *args: Any, **kwargs: Any) -> None:
        _require_write_scope("delete")
        super().delete(instance, *args, **kwargs)

    def merge(self, instance: object, *args: Any, **kwargs: Any) -> Any:
        _require_write_scope("merge")
        return super().merge(instance, *args, **kwargs)

    def connection(self, *args: Any, **kwargs: Any) -> Any:
        # The bound Connection can issue DML directly, bypassing the method guards
        # above, so handing it out outside the write scope is itself a write-path
        # escape (the F3 follow-up to ADR 0015). The ORM's own execution uses the
        # private bind resolver, not this public accessor, so guarding it does not
        # affect reads. (A fresh connection from ``get_bind().connect()`` is a
        # separate transaction this cannot reach; the build-time
        # ``no_raw_connection_access`` rule is the layer that forbids *obtaining* the
        # engine/connection in a module.)
        _require_write_scope("connection")
        return check_connection(self, *args, **kwargs)

    def commit(self) -> None:
        _require_write_scope("commit")
        super().commit()

    def bulk_save_objects(self, objects, *args: Any, **kwargs: Any) -> None:
        _require_write_scope("bulk_save_objects")
        super().bulk_save_objects(check_objects(self, objects), *args, **kwargs)

    def bulk_insert_mappings(self, mapper, *args: Any, **kwargs: Any) -> None:
        _require_write_scope("bulk_insert_mappings")
        check_mapper(self, mapper)
        super().bulk_insert_mappings(mapper, *args, **kwargs)

    def bulk_update_mappings(self, mapper, *args: Any, **kwargs: Any) -> None:
        _require_write_scope("bulk_update_mappings")
        check_mapper(self, mapper)
        super().bulk_update_mappings(mapper, *args, **kwargs)

    def exec(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        if not _is_read_statement(statement):
            _require_write_scope("exec")
        return super().exec(statement, *args, **kwargs)

    def execute(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        # Entity visibility is enforced by the ORM hook below, including when the
        # ORM calls execute internally for a relationship load.
        if not _is_read_statement(statement):
            _require_write_scope("execute")
        return super().execute(statement, *args, **kwargs)

    def scalars(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        if not _is_read_statement(statement):
            _require_write_scope("scalars")
        return super().scalars(statement, *args, **kwargs)

    def scalar(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        if not _is_read_statement(statement):
            _require_write_scope("scalar")
        return super().scalar(statement, *args, **kwargs)

    def get(self, entity: Any, ident: Any, *args: Any, **kwargs: Any) -> Any:
        # A primary-key load bypasses ``base_query`` and the row predicates entirely,
        # so ``session.get(ScopedModel, id)`` would return a soft-deleted / cross-tenant
        # row by id — the one read shape the ``exec``-based backstop never saw, and the
        # one the build-time ``reads_use_base_query`` rule cannot reach via a
        # ``select(...)`` node (the F1 follow-up to ADR 0017). When row scope narrows
        # this model, gate the load on the scope:
        #   * with no ``get()`` options, re-issue it as one scoped primary-key query;
        #   * with options (``with_for_update`` / loader ``options`` /
        #     ``populate_existing`` / ...), confirm visibility with a primary-key-only
        #     probe — which loads no entity, so the identity map is untouched and a
        #     ``with_for_update`` still locks — then delegate to the parent ``get()`` so
        #     every option is honored exactly, never silently dropped.
        # An unscoped model keeps the parent's identity-map fast path unchanged.
        if isinstance(entity, type) and issubclass(entity, SQLModel):
            base = select(entity)
            scoped = apply_row_scope(entity, base)
            if scoped is not base or _has_scoped_kind(entity):
                asked = _has_key(entity, ident)
                if args or kwargs:
                    pk_column = sa_inspect(entity).primary_key[0]
                    visible = super().exec(
                        apply_row_scope(entity, select(pk_column).select_from(entity)).where(asked)
                    ).first()
                    if visible is None:
                        return None
                    return super().get(entity, ident, *args, **kwargs)
                return super().exec(scoped.where(asked)).first()
        return super().get(entity, ident, *args, **kwargs)


event.listen(WriteGuardedSession, "do_orm_execute", check_opaque)


@event.listens_for(WriteGuardedSession, "do_orm_execute")
def _scope_orm_read(state: ORMExecuteState) -> None:
    """Apply the current row scope to every entity a read names and every one related to it.

    Criteria are built at execution time and also go along to relationship
    loaders. A later load is narrowed by the current scope as well as the original
    one, never widened when a context changes. Sessions belong to one authority
    context; another tenant uses a fresh session. In an outer join a predicate stands
    in the JOIN, preserving the parents. The row that a column refresh reads is
    the narrow exception needed after a soft-delete write.
    """
    if not state.is_select:
        return
    with _reading_through(state.session, flushing=bool(getattr(state.session, "_flushing", False))):
        _scope_read(state)


def _reach(reached: set[Any], pending: list[Any], sources: list[Any]) -> set[Any]:
    """Add to *reached* the mappers whose rows a read can load or look at.

    It starts at the mappers in *pending* and at the SQL in *sources*. Include entities used only by
    a JOIN, predicate, nested SELECT, loader option or VALUES row, and those a column property of a
    reached model names: they can disclose scoped rows even when the result projects only an unscoped
    parent. The answer is the mappers that SQL names, without those a relationship leads to.
    """
    named: set[Any] = set()
    while sources or pending:
        if sources:
            for inspected in _entities_in(sources.pop()):
                pending.extend(inspected.with_polymorphic_mappers)
                pending.append(inspected.mapper)
                named.add(inspected.mapper)
            continue
        mapper = pending.pop()
        if mapper in reached:
            continue
        reached.add(mapper)
        # Its rows can be of a subclass, whose relationships and column properties come with them.
        # What this read loads of the subclass itself is judged as well, as its own model is.
        pending.extend(mapper.with_polymorphic_mappers)
        for kind in mapper.self_and_descendants:
            pending.extend(relation.mapper for relation in kind.relationships)
            sources.extend(sql for sql, _place in _mapping_sql(kind))
    return named


def _scope_read(state: ORMExecuteState) -> None:
    """The hook's work, judged as a read through its session (``_reading_through``)."""
    reached: set[Any] = set()
    named = _reach(reached, [*state.all_mappers, *_named_by_options(state.statement)], [state.statement])
    refreshed: list[Any] = []
    if state.is_column_load:
        # The writer that just hid this row still reads it, so its own scope stands aside. What a
        # column property counts keeps its scope, and through Core too: the row is here already, so
        # there is no read to refuse.
        refreshed = [table for mapper in state.all_mappers for table in mapper.tables]
        reached |= _core_read_mappers(state.statement, reached)
        named.difference_update(state.all_mappers)
    scopes: dict[Any, tuple[Any, list[tuple[Any, Any]]]] = {}
    known = None
    while known != len(reached):  # a criterion can name a model that the statement does not lead to
        known = len(reached)
        for root, read in _by_root(reached).items():
            if root in scopes and scopes[root][0] == read:
                continue
            scopes[root] = read, [*_row_scopes(root, read)]
            for table, rule in scopes[root][1]:
                if not isinstance(rule, str) and not _is_about(table, rule):
                    names = _models_named_by(rule)
                    named |= names | _reach(reached, [*names], [])
    rules = [(table, rule, root) for root, (_read, of_root) in scopes.items() for table, rule in of_root]
    scope = RowScope(rules, reached=reached, read=_session_read.get())
    for table, refusal in scope.refusals:
        # A SELECT that names a model in a function can hold one table of a join, so what is named is
        # refused here. What a relationship loads is refused where its SELECT is written.
        if any(mapper.local_table is table for mapper in named):
            raise UnscopedReadError(refusal)
    spared = [RowScope((), spared=refreshed, reached=reached, read=scope.read)] if refreshed else []
    state.statement = state.statement.options(*spared, scope)
    unscoped = [] if state.is_column_load else _core_only_reads(state.statement, reached)
    if unscoped:
        raise UnscopedReadError(
            f"A read reaches what the request session cannot scope: {'; '.join(unscoped)}. "
            f"{UNSCOPED_READ_REMEDY}"
        )
    # Looked up once, for the read as well: a session can have an engine for each model.
    connection = _connection(state.session, bind_arguments=state.bind_arguments)
    state.bind_arguments["bind"] = connection
    write_row_scope(connection.dialect)


__all__ = [
    "ReadOnlyRequestError",
    "UnauditedWriteError",
    "UnscopedReadError",
    "WriteGuardedSession",
    "allow_session_writes",
    "enter_write_unit",
    "forbid_session_writes",
    "read_only_request",
    "record_write",
]
