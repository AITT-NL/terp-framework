"""Authority the app registers for journals."""

from __future__ import annotations

from terp.core import OperationDefinition

JOURNALS_LIST = OperationDefinition(
    id="journals.list_journals", label="List every journal entry you can see"
)
JOURNALS_CREATE = OperationDefinition(
    id="journals.create_journal", label="Write a new journal entry"
)
JOURNALS_GET = OperationDefinition(
    id="journals.get_journal", label="View a journal entry"
)
JOURNALS_UPDATE = OperationDefinition(
    id="journals.update_journal", label="Edit a journal entry"
)
JOURNALS_DELETE = OperationDefinition(
    id="journals.delete_journal", label="Delete a journal entry"
)

JOURNALS_OPERATIONS = (
    JOURNALS_LIST,
    JOURNALS_CREATE,
    JOURNALS_GET,
    JOURNALS_UPDATE,
    JOURNALS_DELETE,
)
JOURNALS_PERMISSIONS = ()
JOURNALS_EVENTS = ()
JOURNALS_JOBS = ()
JOURNALS_SCHEDULES = ()

# Existing migration history. Remove an entry when its table leaves.
LEGACY_TABLES = ('journal',)
