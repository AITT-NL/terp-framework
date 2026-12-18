from __future__ import annotations

from terp.core import available_transitions, build_crud_router

from app.modules.quotes.schemas import QuoteCreate, QuoteRead, QuoteUpdate
from app.modules.quotes.service import QuoteService
from control_plane.modules.quotes import (
    QUOTES_CREATE,
    QUOTES_DELETE,
    QUOTES_GET,
    QUOTES_LIST,
    QUOTES_UPDATE,
)


def project_quote(session, row):
    view = QuoteRead.model_validate(row)
    view.available_transitions = available_transitions(session, row)
    return view


router = build_crud_router(
    QuoteService(),
    project=project_quote,
    read_schema=QuoteRead,
    create_schema=QuoteCreate,
    update_schema=QuoteUpdate,
    tags=["quotes"],
    list_operation=QUOTES_LIST,
    create_operation=QUOTES_CREATE,
    get_operation=QUOTES_GET,
    update_operation=QUOTES_UPDATE,
    delete_operation=QUOTES_DELETE,
)
