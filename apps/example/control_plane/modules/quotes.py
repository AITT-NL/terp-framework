"""Authority the app registers for quotes."""

from __future__ import annotations

from terp.core import EDITOR, OperationDefinition, Permission

QUOTES_APPROVE = Permission(
    "quotes.approve", min_role=EDITOR, label="Approve or reopen a quote"
)
QUOTES_PLACE = Permission(
    "quotes.place", min_role=EDITOR, label="Place an approved quote"
)

QUOTES_LIST = OperationDefinition(id="quotes.list_quotes", label="List quotes")
QUOTES_CREATE = OperationDefinition(id="quotes.create_quote", label="Create a quote")
QUOTES_GET = OperationDefinition(id="quotes.get_quote", label="View a quote")
QUOTES_UPDATE = OperationDefinition(id="quotes.update_quote", label="Edit a quote")
QUOTES_DELETE = OperationDefinition(
    id="quotes.delete_quote", label="Archive a draft quote"
)

QUOTES_OPERATIONS = (
    QUOTES_LIST,
    QUOTES_CREATE,
    QUOTES_GET,
    QUOTES_UPDATE,
    QUOTES_DELETE,
)
QUOTES_PERMISSIONS = (QUOTES_APPROVE, QUOTES_PLACE)
QUOTES_EVENTS = ()
QUOTES_JOBS = ()
QUOTES_SCHEDULES = ()

# Existing migration history. Remove an entry when its table leaves.
LEGACY_TABLES = ('sales_quote',)
