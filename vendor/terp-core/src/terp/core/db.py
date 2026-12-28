"""The database session seam — the only sanctioned source of a ``Session``.

Modules depend on :data:`SessionDep`; they never construct ``Session(engine)``
or touch the engine directly (engine construction lives in
:mod:`terp.core._internal.engine`, which modules must not import). This keeps
session lifecycle and transaction semantics uniform and overridable in tests.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Iterator
from typing import Annotated

from fastapi import Depends
from sqlmodel import Session
from starlette.concurrency import run_in_threadpool

from terp.core._commit_validation import commit_validation
from terp.core.idempotency import get_idempotency_response
from terp.core.request_authorization import _WRITE_CHECKS
from terp.core.row_access import _serve
from terp.core._internal.engine import (
    _isolated_test_database as _isolated_test_database,
    _isolated_test_engine as _isolated_test_engine,
    get_engine,
    maintenance_engine,
)
from terp.core._internal.session_guard import (
    WriteGuardedSession, _write_depth, _write_session,
    enter_write_unit as _enter_write_unit, forbid_session_writes as _forbid_session_writes,
)


def get_session() -> Iterator[Session]:
    """Yield a request-scoped, write-guarded :class:`~sqlmodel.Session`.

    The session is a
    :class:`~terp.core._internal.session_guard.WriteGuardedSession`: persistence is
    refused outside the audited ``BaseService`` chokepoint (``add`` / ``commit`` / a
    DML ``execute`` raise
    :class:`~terp.core._internal.session_guard.UnauditedWriteError`), so a module
    cannot write past the audit trail. It serves a caller, so a read through it in a
    thread or a fresh context, where no reader is bound, shows no owner row (ADR 0238).
    """
    with WriteGuardedSession(get_engine()) as session:
        _serve(session)
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


async def _guard_session(session: SessionDep) -> AsyncIterator[Session]:
    """Route and named permission checks live for this request, even with a session override."""
    if not isinstance(session, Session):
        yield session
        return
    previous = session.info.setdefault(_WRITE_CHECKS, [])
    session.info[_WRITE_CHECKS] = list(previous)
    try:
        yield session
    finally:
        session.info[_WRITE_CHECKS] = previous


async def _response_write(session: SessionDep) -> AsyncIterator[Session]:
    """Keep the unit open through FastAPI's actual validation and serialization.

    The async dependency owns the context variables. Offload synchronous database
    work using a copy of that context. Function scope exits before the first byte
    goes to the client and while the request's principal is still bound.
    """
    if get_idempotency_response() is not None:
        # FastAPI resolves dependencies again on replay. The handler is skipped
        # and the read-only request guard must stay closed, including at exit.
        with _forbid_session_writes():
            yield session
        return
    with _enter_write_unit(session) as outer:
        try:
            with _forbid_session_writes():
                yield session
            if outer:
                await run_in_threadpool(commit_validation.commit, session, strict=True)
        except BaseException:
            if outer:
                await run_in_threadpool(session.rollback)
            raise


WriteSessionDep = Annotated[Session, Depends(_response_write, scope="function")]


def on_write_rollback(session: Session, cleanup: Callable[[], None]) -> None:
    """Compensate an external effect if a staged service write is rolled back.

    Call after a successful service write. A standalone write already committed.
    A job and a lease recovery open their unit without naming a session. There the
    cleanup follows the transaction of *session*, if it holds a write not committed yet.
    The callback must be idempotent and handle its own cleanup errors.
    """
    owner = _write_session.get()
    if owner is session or (owner is None and commit_validation.holds_writes(session)):
        commit_validation.on_rollback(session, cleanup)


def before_write_commit(session: Session, effect: Callable[[], None]) -> None:
    """Have an effect outside the database wait until its write is about to commit.

    For an effect that cannot be taken back, such as deleting the bytes of a file with its row.
    Call it inside the write, for example in ``_after_write``. The effect runs in the context of
    this call, as the last step before the commit: the database has accepted the rows by then, and
    every check of the framework has passed. A write that is undone before that never has it, and
    neither has a savepoint that is rolled back.

    An effect that raises refuses the commit, so the whole unit is undone and can be tried again.
    The effect can then run twice and must be idempotent. It must not use the session, nor wait for
    a lock of the same database: the transaction still holds its own. Two things can still refuse
    after it: a ``before_commit`` listener of the app itself, and the commit, for example when the
    connection breaks or when SQLite checks a deferred foreign key.
    """
    if not isinstance(session, Session):
        effect()  # A test double has no commit to wait for.
        return
    if _write_depth.get() == 0:
        raise RuntimeError("before_write_commit belongs inside a write, for example in _after_write")
    commit_validation.before_commit(session, effect)


# `maintenance_engine` is re-exported rather than reached for: this module is the
# sanctioned seam onto the engine, and `terp.core._internal.engine` is the module its own
# docstring says nothing else may import. A maintenance engine is not a session and never
# serves a request -- `CREATE DATABASE` cannot run inside a transaction and is addressed
# at the server rather than at the application's database -- but it is still an engine,
# so it is handed out from the same place as the other one.
__all__ = [
    "SessionDep", "WriteSessionDep", "before_write_commit", "on_write_rollback", "get_session", "maintenance_engine",
]
