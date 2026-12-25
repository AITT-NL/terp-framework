"""Example-app audit control plane: the audit policy — declared once.

The example app keeps the safe default: **every** mutation is audited, with the
central redaction of credential-bearing payload keys, and every record is kept. A real app
could say how long it keeps them, ``AuditPolicy(retention_days=730)``: older records are then
deleted, which cannot be undone (ADR 0268). Only as a conscious and justified act would it opt
out with ``AuditPolicy.disabled(reason=...)``.
"""

from __future__ import annotations

from terp.core import AuditPolicy

audit = AuditPolicy.default()

__all__ = ["audit"]
