"""Who is reading, for the owner read filter: bound per request by the composition root.

The owner read filter (:func:`terp.core.row_access.owner_read_scope`, ADR 0237) needs two
facts the audit actor binding does not carry. One is whether a read happens inside a request
at all: an anonymous request of a public module sees no owner row, while a migration or a
command with no actor is not narrowed. The other is the caller's role, which decides whether
the caller clears a table's ``seen_by``.

It also holds the one way past that filter: a read another decision has already authorized
(:func:`vouched_owner_read`). The files capability is its consumer. A file served through a
declared reference on a row its caller was allowed to load (ADR 0057), and a file served
through a link the app signed where the download was allowed (ADR 0201), are both decided
before the file's row is read, and the reader is not the file's owner in either.

These live here, under ``terp.core._internal``, because each is a control whose misuse is
silent. A module that could bind a reader with a higher role, or vouch for its own read,
would see every row of every owner table, and every architecture rule would still pass. The
``no_internal_imports`` rule refuses a module the import, as it does
``allow_session_writes``; the kernel's request binder in :mod:`terp.core.app` and the files
capability are the callers outside the kernel's own tests.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from terp.core.permissions import Role


@dataclass(frozen=True)
class RequestReader:
    """The caller of the request being served: their role, or ``None`` when anonymous."""

    role: Role | None


_reader: ContextVar[RequestReader | None] = ContextVar("terp_request_reader", default=None)
_vouched: ContextVar[frozenset[type]] = ContextVar("terp_vouched_owner_reads", default=frozenset())


def current_request_reader() -> RequestReader | None:
    """The request's reader, or ``None`` outside a request (a job, a command, a migration)."""
    return _reader.get()


@contextmanager
def bind_request_reader(role: Role | None) -> Iterator[None]:
    """Mark the block as serving a request whose caller holds *role* (``None``: anonymous).

    A set/reset pair, as :func:`terp.core.audit.bind_audit_actor` is, so a binding cannot
    leak into the next request a worker serves; enter and exit in one context.
    """
    token = _reader.set(RequestReader(role))
    try:
        yield
    finally:
        _reader.reset(token)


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


__all__ = [
    "RequestReader",
    "bind_request_reader",
    "current_request_reader",
    "owner_read_is_vouched",
    "vouched_owner_read",
]
