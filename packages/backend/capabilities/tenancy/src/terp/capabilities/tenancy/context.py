"""The current-tenant context (a ``ContextVar`` + helpers)."""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import Iterator
from contextvars import ContextVar

from terp.core import AppError, register_job_tenant_context, register_log_tenant_reader

_current_tenant: ContextVar[uuid.UUID | None] = ContextVar(
    "terp_current_tenant", default=None
)


class TenantContextError(AppError):
    """Raised when a tenant-scoped operation runs with no tenant in context."""

    status_code = 500
    code = "tenant_context_missing"
    default_message = "No tenant is set for the current operation."


def current_tenant_id() -> uuid.UUID | None:
    """Return the tenant for the active operation, or ``None``."""
    return _current_tenant.get()


def require_tenant() -> uuid.UUID:
    """Return the current tenant, or raise :class:`TenantContextError`."""
    tenant = _current_tenant.get()
    if tenant is None:
        raise TenantContextError()
    return tenant


# The access line names the tenant of an authenticated request; the kernel reads it
# through this seam because it cannot import the capability that owns the context.
register_log_tenant_reader(current_tenant_id)


@contextlib.contextmanager
def tenant_context(tenant_id: uuid.UUID | None) -> Iterator[None]:
    """Bind *tenant_id* as the current tenant for the duration of the block."""
    token = _current_tenant.set(tenant_id)
    try:
        yield
    finally:
        _current_tenant.reset(token)


# A job runs in the tenant that enqueued it. A worker has no request to take one from, so
# without this pair a job of a tenant reads nothing and may write nothing.
register_job_tenant_context(read=current_tenant_id, bind=tenant_context)


__all__ = [
    "TenantContextError",
    "current_tenant_id",
    "require_tenant",
    "tenant_context",
]
