"""Tenants, who belongs to them, and the role each of them has there (ADR 0284).

:class:`Memberships` is what an app with tenants gives to ``create_app(tenancy=...)``. It keeps the
two tables, answers the guard, and brings two modules: ``tenancy`` for the tenants of the app and
``tenancy_members`` for the people of one of them::

    memberships = Memberships(identity)          # identity finds an account by its e-mail address
    app = create_app([...], tenancy=memberships)

Importing :mod:`terp.capabilities.tenancy` does not import this package, so an app that only wants
``TenantScopedMixin`` and binds its tenant itself has no tables of it in its metadata.
"""

from __future__ import annotations

from terp.capabilities.tenancy.members.memberships import Accounts, Memberships
from terp.capabilities.tenancy.members.models import Tenant, TenantMember
from terp.capabilities.tenancy.members.operations import TENANCY_OPERATIONS
from terp.capabilities.tenancy.members.permissions import (
    MEMBERS_MANAGE,
    MEMBERS_READ,
    TENANTS_MANAGE,
    TENANTS_READ,
)
from terp.capabilities.tenancy.members.service import MembersService, TenantsService

__all__ = [
    "MEMBERS_MANAGE",
    "MEMBERS_READ",
    "TENANCY_OPERATIONS",
    "TENANTS_MANAGE",
    "TENANTS_READ",
    "Accounts",
    "MembersService",
    "Memberships",
    "Tenant",
    "TenantMember",
    "TenantsService",
]
