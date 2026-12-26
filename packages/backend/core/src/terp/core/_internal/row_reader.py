"""Who is reading, for the owner read filter: bound per request and per job by the kernel.

The owner read filter (:func:`terp.core.row_access.owner_read_scope`, ADR 0238) reads whose
rows to show from here, not from the audit actor. The audit actor says who a write is stamped
with, and :func:`terp.core.audit.bind_audit_actor` is public, so code may rebind it; a read
filter keyed on it would show whoever's rows a module named. A reader is bound only by the
kernel: the request binder in :mod:`terp.core.app` binds the caller and their role, the job
runtime binds the actor a job runs as, and the realtime capability binds the principal its
ticket names. Each also says whether a request is being served: an anonymous request of a
public module sees no owner row, a job with no actor sees the rows nobody owns, and a
migration or command, where nothing is bound, is not narrowed.

It also holds the one way past that filter: a read another decision has already authorized
(:func:`vouched_owner_read`). The files capability is its consumer. A file served through a
declared reference on a stored row its caller was allowed to load (ADR 0057), and a file
served through a link the app signed where the download was allowed (ADR 0201), are both
decided before the file's row is read, and the reader is not the file's owner in either.

These live here, under ``terp.core._internal``, because each is a control whose misuse is
silent. A module that could bind a reader with a higher role, or vouch for its own read,
would see every row of every owner table, and every architecture rule would still pass. The
``no_internal_imports`` rule refuses a module this namespace however its source reaches it,
and the names themselves wherever a module that imported them would hand them on: imported,
read as an attribute, or named as a string. It is a build-time control: nothing at runtime
tells the kernel's call from an app module's, and a name computed at run time is past it.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from weakref import WeakSet

from terp.core.permissions import Role


@dataclass(frozen=True)
class RowReader:
    """Who reads owner rows in this context: a request's caller, or the actor a job runs as."""

    #: The caller's or the actor's id; the rows they own are the rows they read. ``None``:
    #: an anonymous request, or a job nobody originated and no system actor stands in for.
    id: uuid.UUID | None
    #: A request caller's role, which ``seen_by`` is held against. A job has none.
    role: Role | None
    #: Whether a request is being served. With no id, a request reads no owner row and a
    #: job reads the rows nobody owns: what an absent actor owns.
    request: bool
    #: The rank of the caller's role in the tenant this request is about (ADR 0284). It counts for
    #: rows that belong to a tenant, which are that tenant's already, and for no other row.
    tenant_rank: int | None = None


_reader: ContextVar[RowReader | None] = ContextVar("terp_row_reader", default=None)
_vouched: ContextVar[frozenset[type]] = ContextVar("terp_vouched_owner_reads", default=frozenset())
#: The sessions the kernel opened to serve a caller. A reader is bound per context, and a
#: thread or a fresh context does not inherit it, so a read through one of these where no
#: reader is bound sees no owner row rather than every row. Here, so no module unmarks one.
_served: WeakSet[object] = WeakSet()


def current_row_reader() -> RowReader | None:
    """The bound reader, or ``None`` where nothing is (a migration, a command, a script)."""
    return _reader.get()


def serve_session(session: object) -> None:
    """Mark *session* as opened by the kernel to serve a caller: a request, a job, a message.

    It only ever narrows, so it is no control: a marked session read where no reader is
    bound sees no owner row, as tenancy shows no tenant's row where no tenant is bound.
    """
    _served.add(session)


def serves_a_caller(session: object) -> bool:
    """Whether the kernel opened *session* to serve a caller (:func:`serve_session`)."""
    return session in _served


@contextmanager
def _bound(reader: RowReader) -> Iterator[None]:
    # A set/reset pair, as `bind_audit_actor` is, so a binding cannot leak into the next
    # request or job a worker serves; enter and exit in one context.
    token = _reader.set(reader)
    try:
        yield
    finally:
        _reader.reset(token)


def bind_request_reader(
    caller_id: uuid.UUID | None, role: Role | None, tenant_rank: int | None = None
) -> AbstractContextManager[None]:
    """Serve the block as a request whose caller is *caller_id* holding *role* (``None``: anonymous)."""
    return _bound(RowReader(caller_id, role, request=True, tenant_rank=tenant_rank))


def bind_job_reader(actor_id: uuid.UUID | None) -> AbstractContextManager[None]:
    """Run the block as a job acting as *actor_id*, whatever request enqueued it inline."""
    return _bound(RowReader(actor_id, None, request=False))


def owner_read_is_vouched(model: type) -> bool:
    """Whether reads of exactly *model* are, in this block, authorized by an earlier decision."""
    return model in _vouched.get()


@contextmanager
def vouched_owner_read(model: type) -> Iterator[None]:
    """Read *model*'s rows past the owner filter, because another decision authorized the read.

    Only the owner filter steps aside, and only for *model*: tenancy, soft delete and every
    registered scope predicate still apply, and the write gate is not touched, so the block
    can show a row and never change one. Keep the block to the one read the earlier
    decision covers; a set/reset pair, so it cannot outlive that read.
    """
    token = _vouched.set(_vouched.get() | {model})
    try:
        yield
    finally:
        _vouched.reset(token)


#: The controls an app module must never reach, by name, wherever a kernel module imported
#: them: the import rule reads this list (``terp.arch`` keeps its own copy, held equal). Two
#: are not here. The kernel's request binder factory binds a reader all the same, from
#: whatever principal it is handed, and ``including_archived_rows`` lives with the row scope.
KERNEL_ONLY_CONTROLS = frozenset(
    {
        "bind_job_reader",
        "bind_request_reader",
        "build_audit_actor_binder",
        "current_row_reader",
        "including_archived_rows",
        "owner_read_is_vouched",
        "vouched_owner_read",
    }
)

__all__ = [
    "KERNEL_ONLY_CONTROLS",
    "RowReader",
    "bind_job_reader",
    "bind_request_reader",
    "current_row_reader",
    "owner_read_is_vouched",
    "serve_session",
    "serves_a_caller",
    "vouched_owner_read",
]
