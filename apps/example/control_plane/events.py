"""Example-app event catalog: the typed events — declared once.

The event bus is an *optional* product feature: declaring this catalog is what
turns it on for the example app. A single domain event, :data:`NOTE_CREATED`, is
emitted by the ``notes`` service next to its write and consumed by a ``tasks``
handler — demonstrating decoupled pub/sub through the central catalog. Every
``ModuleSpec.emits`` / ``subscribes`` reference is validated against this catalog at
boot, so an event name can never drift in as a bare string.
"""

from __future__ import annotations

from terp.core import EventCatalog

from control_plane.app_modules import authority

event_catalog = EventCatalog(authority.events)

__all__ = ["event_catalog"]
