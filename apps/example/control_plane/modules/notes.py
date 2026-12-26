"""Authority the app registers for notes."""

from __future__ import annotations

import uuid

from sqlmodel import Field

from terp.core import (
    BaseSchema,
    EDITOR,
    EventDefinition,
    EventVisibility,
    OperationDefinition,
    Permission,
)

#: Deleting a note — the destructive half of ``notes``, separated from "may write".
NOTES_DELETE_PERMISSION = Permission(
    "notes.delete",
    min_role=EDITOR,
    label="Delete a note someone else wrote",
)


class NoteCreatedPayload(BaseSchema):
    """The hint payload carried by :data:`NOTE_CREATED` (id + title only).

    Its fields are **auto-extracted from the Note row** by
    ``EventEmittingService`` (validated ``from_attributes``), so declaring them here
    is the whole payload contract — the module writes no payload-building code.
    """

    id: uuid.UUID
    title: str = Field(max_length=200)


NOTE_CREATED = EventDefinition(
    name="notes.note.created",
    payload_schema=NoteCreatedPayload,
    # A webhook sends it to receivers outside the app, so the payload is public by decision.
    visibility=EventVisibility.PUBLIC,
)

NOTES_LIST = OperationDefinition(id="notes.list_notes", label="List every note")
NOTES_CREATE = OperationDefinition(id="notes.create_note", label="Write a new note")
NOTES_GET = OperationDefinition(id="notes.get_note", label="View a note")
NOTES_UPDATE = OperationDefinition(id="notes.update_note", label="Edit a note")
NOTES_DELETE = OperationDefinition(id="notes.delete_note", label="Delete a note")

NOTES_OPERATIONS = (
    NOTES_LIST,
    NOTES_CREATE,
    NOTES_GET,
    NOTES_UPDATE,
    NOTES_DELETE,
)
NOTES_PERMISSIONS = (NOTES_DELETE_PERMISSION,)
NOTES_EVENTS = (NOTE_CREATED,)
NOTES_JOBS = ()
NOTES_SCHEDULES = ()

# Existing migration history. Remove an entry when its table leaves.
LEGACY_TABLES = ('note',)
