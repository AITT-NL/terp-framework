"""What the ``access`` routes ask of a caller. The app says who holds it (ADR 0283).

An app that says nothing gives it to its administrator role.
"""

from __future__ import annotations

from terp.core.platform_permissions import platform_permission

ACCESS_READ = platform_permission("terp.access.read", label="See who holds which permission and role")
ACCESS_MANAGE = platform_permission(
    "terp.access.manage", label="Give and take permissions and roles", includes=ACCESS_READ
)

__all__ = ["ACCESS_MANAGE", "ACCESS_READ"]
