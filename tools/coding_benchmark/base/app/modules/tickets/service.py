"""``tickets`` service — CRUD is inherited from ``TenantScopedService`` (audited, OCC, scoped)."""

from __future__ import annotations

from terp.capabilities.tenancy import TenantScopedService

from app.modules.tickets.models import Ticket
from app.modules.tickets.schemas import TicketCreate, TicketUpdate


class TicketService(TenantScopedService[Ticket, TicketCreate, TicketUpdate]):
    model = Ticket
