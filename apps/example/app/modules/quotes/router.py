from __future__ import annotations

from terp.core import build_crud_router

from app.modules.quotes.schemas import QuoteCreate, QuoteRead, QuoteUpdate
from app.modules.quotes.service import QuoteService
from control_plane.modules.quotes import (
    QUOTES_CREATE,
    QUOTES_DELETE,
    QUOTES_GET,
    QUOTES_LIST,
    QUOTES_UPDATE,
)

router = build_crud_router(
    QuoteService(),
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
