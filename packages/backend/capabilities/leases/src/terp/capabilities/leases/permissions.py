"""What the ``leases`` routes ask of a caller. The app says who holds it (ADR 0283).

An app that says nothing gives it to its administrator role.
"""

from __future__ import annotations

from terp.core.platform_permissions import platform_permission

LEASES_READ = platform_permission("terp.leases.read", label="See which background work holds what")
LEASES_MANAGE = platform_permission(
    "terp.leases.manage", label="Release work whose holder stopped", includes=LEASES_READ
)

__all__ = ["LEASES_MANAGE", "LEASES_READ"]
