"""What the ``audit`` routes ask of a caller. The app says who holds it (ADR 0283).

An app that says nothing gives it to its administrator role.
"""

from __future__ import annotations

from terp.core.platform_permissions import platform_permission

AUDIT_READ = platform_permission("terp.audit.read", label="Read the audit trail")

__all__ = ["AUDIT_READ"]
