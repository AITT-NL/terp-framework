"""What the ``webhooks`` routes ask of a caller. The app says who holds it (ADR 0283).

An app that says nothing gives it to its administrator role.
"""

from __future__ import annotations

from terp.core.platform_permissions import platform_permission

WEBHOOKS_READ = platform_permission("terp.webhooks.read", label="See where events are sent and how that went")
WEBHOOKS_MANAGE = platform_permission(
    "terp.webhooks.manage", label="Choose which events are sent where", includes=WEBHOOKS_READ
)

__all__ = ["WEBHOOKS_MANAGE", "WEBHOOKS_READ"]
