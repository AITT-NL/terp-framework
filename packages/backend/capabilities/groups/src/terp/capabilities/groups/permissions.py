"""What the ``groups`` routes ask of a caller. The app says who holds it (ADR 0283).

An app that says nothing gives it to its administrator role.
"""

from __future__ import annotations

from terp.core.platform_permissions import platform_permission

GROUPS_READ = platform_permission("terp.groups.read", label="See the groups and who is in them")
GROUPS_MANAGE = platform_permission(
    "terp.groups.manage", label="Make groups and choose who is in them", includes=GROUPS_READ
)

__all__ = ["GROUPS_MANAGE", "GROUPS_READ"]
