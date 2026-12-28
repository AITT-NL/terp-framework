"""The lease store as a running recovery sees it (ADR 0095).

The reaper sets it for as long as it runs the recovery of one expired lease. The functions of
:mod:`terp.core.leases` then reach the reaper's stand-in for the active store, which remembers
whether the recovery ended that lease itself.

It is a context variable: a job that the recovery starts on the in-process queue runs in the same
context, and a worker elsewhere never does.
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from terp.core.leases import LeaseStore

recovering_store: ContextVar[LeaseStore | None] = ContextVar(
    "terp_recovering_lease_store", default=None
)
