"""What the tenancy routes ask of a caller. The app says who holds it (ADR 0283, 0284).

An app that says nothing gives it to its administrator role. The two about members are asked in one
tenant, so there it is enough to be the administrator of that tenant.
"""

from __future__ import annotations

from terp.core.platform_permissions import platform_permission

TENANTS_READ = platform_permission("terp.tenants.read", label="See the tenants of the app")
TENANTS_MANAGE = platform_permission(
    "terp.tenants.manage",
    label="Open, rename and close tenants, and say who runs them",
    includes=TENANTS_READ,
)
MEMBERS_READ = platform_permission("terp.members.read", label="See who belongs to a tenant")
MEMBERS_MANAGE = platform_permission(
    "terp.members.manage", label="Choose who belongs to a tenant and what role they have in it", includes=MEMBERS_READ
)

__all__ = ["MEMBERS_MANAGE", "MEMBERS_READ", "TENANTS_MANAGE", "TENANTS_READ"]
