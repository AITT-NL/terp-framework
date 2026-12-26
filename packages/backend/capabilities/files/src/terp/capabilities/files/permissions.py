"""What the ``files`` routes ask of a caller. The app says who holds it (ADR 0283).

An app that says nothing gives it to its administrator role.
"""

from __future__ import annotations

from terp.core.platform_permissions import platform_permission

FILES_READ = platform_permission("terp.files.read", label="See and download every stored file")
FILES_MANAGE = platform_permission(
    "terp.files.manage", label="Upload, rename and delete stored files", includes=FILES_READ
)

__all__ = ["FILES_MANAGE", "FILES_READ"]
