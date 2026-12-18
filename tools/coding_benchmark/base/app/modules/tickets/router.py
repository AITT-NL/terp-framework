"""``tickets`` router — thin CRUD over :class:`TicketService` using kernel seams only.

Read tests/tickets/test_tickets_access.py before writing route tests. Reuse its
terp_module_db setup and pass a caller to create_app via principal_provider.

Register static GET routes before /{item_id}. For a count within the caller's
scope, use _, total = _service.list(session, skip=0, limit=1). Both pagination
arguments are required. The total counts all matching rows before pagination.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter

from terp.core import Page, PaginationDep, SessionDep

from app.modules.tickets.schemas import TicketCreate, TicketRead, TicketUpdate
from app.modules.tickets.service import TicketService

router = APIRouter(tags=["tickets"])
_service = TicketService()


@router.get("/", response_model=Page[TicketRead])
def list_tickets(session: SessionDep, pagination: PaginationDep) -> Page[TicketRead]:
    rows, total = _service.list(session, skip=pagination.skip, limit=pagination.limit)
    return Page[TicketRead].of(
        [TicketRead.model_validate(row) for row in rows], total, pagination
    )


@router.post("/", response_model=TicketRead, status_code=201)
def create_ticket(payload: TicketCreate, session: SessionDep) -> TicketRead:
    return TicketRead.model_validate(_service.create(session, payload))


@router.get("/{item_id}", response_model=TicketRead)
def get_ticket(item_id: uuid.UUID, session: SessionDep) -> TicketRead:
    return TicketRead.model_validate(_service.get(session, item_id))


@router.patch("/{item_id}", response_model=TicketRead)
def update_ticket(
    item_id: uuid.UUID, payload: TicketUpdate, session: SessionDep
) -> TicketRead:
    return TicketRead.model_validate(_service.update(session, item_id, payload))


@router.delete("/{item_id}", status_code=204)
def delete_ticket(item_id: uuid.UUID, session: SessionDep) -> None:
    _service.delete(session, item_id)
