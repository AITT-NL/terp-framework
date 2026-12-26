"""What the ``sync`` routes ask of a caller. The app says who holds it (ADR 0283).

An app that says nothing gives it to its administrator role.
"""

from __future__ import annotations

from terp.core.platform_permissions import platform_permission

SYNC_READ = platform_permission("terp.sync.read", label="See the synchronization runs and what they changed")

__all__ = ["SYNC_READ"]
