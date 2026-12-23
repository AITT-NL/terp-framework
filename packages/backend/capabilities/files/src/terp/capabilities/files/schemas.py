"""File DTOs.

``FileCreate`` is **server-built only**: the upload route parses the multipart body,
derives ``size`` / ``sha256`` from the received bytes and generates ``storage_key`` /
selects ``storage_profile`` server-side, then constructs this schema itself — a client
never posts it as JSON, so neither the storage address nor the store it names is ever
client-influenceable. ``FileUpdate`` allows only the mutable metadata (``filename``);
the content-derived fields are append-only (see ``models``).

``FileRead`` deliberately **omits** ``storage_key`` and ``storage_profile``: the raw
storage address and the named backend holding it are server-side material and never
leave the API boundary (the ``schemas_exclude_sensitive_fields`` posture, plus a runtime
test asserting the omission). It **carries** ``scan_state``, which is the opposite kind
of field: a caller refused a download is owed the reason, and a UI that cannot read the
state can only discover it by attempting the transfer.
"""

from __future__ import annotations

import datetime
import uuid

from sqlmodel import Field

from terp.core import BaseSchema, BaseUpdateSchema

from terp.capabilities.files.scanning import SCAN_NOT_SCANNED, SCAN_STATE_MAX

# Mirror the model caps so an oversized value is rejected at the boundary (a DoS cap).
_FILENAME_MAX = 255
_CONTENT_TYPE_MAX = 255
_SHA256_MAX = 64
_STORAGE_KEY_MAX = 512
_STORAGE_PROFILE_MAX = 64
# A store's signed URL carries a path, a signature and a few response-header parameters;
# a sealed app token is a few hundred characters. Neither comes near this.
_LINK_URL_MAX = 4096


class FileCreate(BaseSchema):
    """The metadata row for one uploaded file — constructed by the service, never a client."""

    filename: str = Field(min_length=1, max_length=_FILENAME_MAX)
    content_type: str = Field(min_length=1, max_length=_CONTENT_TYPE_MAX)
    size: int = Field(ge=0)
    sha256: str = Field(max_length=_SHA256_MAX)
    storage_key: str = Field(max_length=_STORAGE_KEY_MAX)
    storage_profile: str = Field(min_length=1, max_length=_STORAGE_PROFILE_MAX)
    scan_state: str = Field(
        default=SCAN_NOT_SCANNED, min_length=1, max_length=SCAN_STATE_MAX
    )


class FileUpdate(BaseUpdateSchema):
    """Patch a file's mutable metadata (OCC via the inherited required ``version``).

    Only ``filename`` is patchable; the content-derived fields (``content_type`` /
    ``size`` / ``sha256`` / ``storage_key``) are append-only — replacing content is a new
    upload, never an edit.
    """

    # Left out, a field is ``None`` here and keeps its value; an explicit null is refused.
    filename: str = Field(default_factory=lambda: None, min_length=1, max_length=_FILENAME_MAX)
    # `version: int` is inherited from BaseUpdateSchema and required (optimistic concurrency).


class FileRead(BaseSchema):
    """The file metadata as returned by the API — **without** ``storage_key`` / ``storage_profile``."""

    id: uuid.UUID
    filename: str
    content_type: str
    size: int
    sha256: str
    # Why a client sees this: it is the difference between a download button that is
    # absent and one that fails. A quarantined file's bytes are refused on every path,
    # so a UI that cannot read the state can only find out by trying.
    scan_state: str
    owner_id: uuid.UUID | None
    version: int
    created_at: datetime.datetime
    updated_at: datetime.datetime


class FileLinkRead(BaseSchema):
    """A short-lived link to a file's bytes (ADR 0201): the URL, and when it stops working.

    ``url`` is absolute for a store's own signed URL and path-absolute for one the
    capability signed itself; a client uses either as it is. A store's URL is the store's
    own address of the blob, so its path carries ``storage_key``: on a private store the key
    opens nothing without the signature, which expires with the link. The capability's own
    link carries a sealed token and no key.
    """

    url: str = Field(max_length=_LINK_URL_MAX)
    expires_at: datetime.datetime


__all__ = ["FileCreate", "FileLinkRead", "FileRead", "FileUpdate"]
