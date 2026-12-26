"""What the ``users`` routes ask of a caller. The app says who holds it (ADR 0283).

An app that says nothing gives it to its administrator role.
"""

from __future__ import annotations

from terp.core.platform_permissions import platform_permission

USERS_READ = platform_permission("terp.users.read", label="See every account")
USERS_MANAGE = platform_permission(
    "terp.users.manage", label="Open, change and close accounts", includes=USERS_READ
)

__all__ = ["USERS_MANAGE", "USERS_READ"]
