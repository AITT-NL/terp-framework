"""terp.capabilities.tenancy — tenant scoping as a capability (kernel stays agnostic).

The kernel ships no tenant column, predicate, or scoping model. This capability
adds them: a model becomes tenant-scoped by mixing in :class:`TenantScopedMixin`;
the capability registers a **row-scope predicate** into the kernel's scope registry,
so every read of a tenant-scoped model is filtered to the current tenant centrally
(no ``base_query`` override, no ``super()``). Its service extends
:class:`TenantScopedService`, which stamps ``tenant_id`` on create — no kernel change.

The current tenant is held in a :class:`~contextvars.ContextVar` set via
:func:`tenant_context`. In an HTTP app, :class:`TenantMiddleware` binds it once
per request from the caller's verified token (the app supplies the resolver, e.g.
``terp.capabilities.auth.tenant_from_bearer``); tests set it directly. A missing
context fails closed: scoped reads return nothing and scoped writes raise
:class:`TenantContextError`.

An app where one person works in several tenants, with a role in each, uses :class:`Memberships`
(ADR 0284): ``create_app(tenancy=Memberships(identity))``. It keeps who belongs where in two tables
of its own and binds the tenant itself, so such an app has no :class:`TenantMiddleware`.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING

from terp.capabilities.tenancy.context import (
    TenantContextError,
    current_tenant_id,
    require_tenant,
    tenant_context,
)
from terp.capabilities.tenancy.middleware import TenantMiddleware, TenantResolver
from terp.capabilities.tenancy.models import TenantScopedMixin
from terp.capabilities.tenancy.service import TenantScopedService

if TYPE_CHECKING:  # pragma: no cover - typing only
    from terp.capabilities.tenancy.members import (
        MEMBERS_MANAGE,
        MEMBERS_READ,
        TENANCY_OPERATIONS,
        TENANTS_MANAGE,
        TENANTS_READ,
        Memberships,
    )

#: Loaded when somebody asks for one: they come with two tables, which an app that only wants the
#: mixin does not have.
_OF_MEMBERS = frozenset(
    {
        "MEMBERS_MANAGE",
        "MEMBERS_READ",
        "TENANCY_OPERATIONS",
        "TENANTS_MANAGE",
        "TENANTS_READ",
        "Memberships",
    }
)


def __getattr__(name: str) -> object:
    if name not in _OF_MEMBERS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(importlib.import_module(f"{__name__}.members"), name)


__all__ = [
    "MEMBERS_MANAGE",
    "MEMBERS_READ",
    "TENANCY_OPERATIONS",
    "TENANTS_MANAGE",
    "TENANTS_READ",
    "Memberships",
    "TenantContextError",
    "TenantMiddleware",
    "TenantResolver",
    "TenantScopedMixin",
    "TenantScopedService",
    "current_tenant_id",
    "require_tenant",
    "tenant_context",
]
