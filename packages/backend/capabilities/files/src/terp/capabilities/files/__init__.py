"""terp.capabilities.files — owner-scoped file objects on a pluggable storage backend.

The last of the planned foundation capabilities (design §3.1, §6): an app stores and
retrieves **file objects** through a maintained, secure-by-default surface, with all
*metadata* owned in the platform database and the *bytes* behind a tiny storage port.

* :class:`File` (``BaseTable`` + ``OwnedMixin``) is the metadata row — name, type, size,
  digest, the server-generated ``storage_key`` addressing the bytes, and the
  ``storage_profile`` naming the backend that holds them. Both are server-side-only
  material: no Read DTO ever serializes them.
* :class:`StorageBackend` is the pluggable byte-store seam (``put`` / ``open`` /
  ``delete``, streamed through readable binary objects — ADR 0066) behind a
  **named-profile registry** (ADR 0057): the ``"default"`` profile
  is the shipped :class:`LocalFilesystemStorage` reference adapter, and a deployment
  installs any provider — another root, S3, Azure Blob, a NAS mount — under one or many
  profiles (one per container / module use) with one :func:`register_storage_backend`
  line each; resolution (:func:`resolve_storage_backend`) is fail-closed
  (:class:`UnknownStorageProfileError`). A service or call selects a store by profile
  name; a client never does. Two object-store adapters ship behind extras (ADR 0201):
  :class:`S3Storage` (``terp-cap-files[s3]``) and :class:`AzureBlobStorage`
  (``terp-cap-files[azure]``), each handing bytes out by the provider's own signed URL.
* :meth:`FileService.link` mints a short-lived link to a file's bytes where a download is
  authorized: the row's own backend signs one, or the capability signs an app-signed token
  served by its one public, rate-limited route with ``Range`` support (ADR 0201).
* :func:`FileRef` declares a model column that references a stored file, and
  :meth:`FileService.load_for` is the serve-through delegation read: a module serves a
  file through its **own**, already-authorized row, fail-closed on any undeclared
  reference (:class:`UndeclaredFileReferenceError`; build-time twin: the
  ``no_raw_file_references`` rule).
* :func:`register_file_scanner` is the malware-scan seam: the deployment supplies the
  engine, the capability owns the ``scan_state`` on the row and refuses to serve bytes
  it rejected. Wiring nothing changes nothing — a file cannot be ``clean`` without
  something having looked at it, so there is no safe default to impose.
* The discovered router at ``/api/v1/files`` (``terp.files.read`` / ``terp.files.manage``,
  the administrator's unless the app says otherwise: ADR 0283) uploads, downloads, lists
  (``Page[T]``), renames, and deletes; ``OwnedMixin`` makes edit / delete owner-gated
  centrally in ``BaseService`` with zero module code.

It depends only on ``terp-core`` (plus the multipart parser FastAPI needs for uploads) —
never a sibling capability or a storage engine SDK.
"""

from __future__ import annotations

from terp.capabilities.files.azure_blob import AzureBlobStorage
from terp.capabilities.files.content_types import (
    ContentTypeMalformedError,
    ContentTypeMismatchError,
    UnsupportedContentTypeError,
    active_allowed_content_types,
    configure_allowed_content_types,
    reset_allowed_content_types,
)
from terp.capabilities.files.models import File
from terp.capabilities.files.links import (
    DEFAULT_LINK_TTL,
    LINK_TTL_MAX,
    SIGNED_LINK_PATH,
    FileLink,
)
from terp.capabilities.files.operations import (
    FILES_DELETE,
    FILES_DOWNLOAD,
    FILES_GET,
    FILES_LINK,
    FILES_LINK_CONTENT,
    FILES_LIST,
    FILES_OPERATIONS,
    FILES_UPDATE,
    FILES_UPLOAD,
)
from terp.capabilities.files.permissions import FILES_MANAGE, FILES_READ
from terp.capabilities.files.references import (
    FileRef,
    UndeclaredFileReferenceError,
    is_file_reference,
)
from terp.capabilities.files.router import (
    MAX_UPLOAD_BYTES,
    active_upload_limit,
    configure_upload_limit,
    module,
    reset_upload_limit,
    router,
)
from terp.capabilities.files.scanning import (
    SCAN_CLEAN,
    SCAN_NOT_SCANNED,
    SCAN_REJECTED,
    SCAN_STATES,
    FileQuarantinedError,
    FileScanner,
    ScanSubject,
    active_file_scanner,
    register_file_scanner,
    reset_file_scanner,
)
from terp.capabilities.files.s3 import S3Storage
from terp.capabilities.files.schemas import FileCreate, FileLinkRead, FileRead, FileUpdate
from terp.capabilities.files.service import FileService
from terp.capabilities.files.storage import (
    DEFAULT_STORAGE_PROFILE,
    FileStorageError,
    LocalFilesystemStorage,
    StorageBackend,
    StorageSdkMissingError,
    UnknownStorageProfileError,
    active_storage_backend,
    register_storage_backend,
    reset_storage_backend,
    resolve_storage_backend,
    set_storage_backend,
)

__all__ = [
    "AzureBlobStorage",
    "ContentTypeMalformedError",
    "ContentTypeMismatchError",
    "DEFAULT_LINK_TTL",
    "DEFAULT_STORAGE_PROFILE",
    "FILES_MANAGE",
    "FILES_READ",
    "LINK_TTL_MAX",
    "SIGNED_LINK_PATH",
    "SCAN_CLEAN",
    "SCAN_NOT_SCANNED",
    "SCAN_REJECTED",
    "SCAN_STATES",
    "FILES_DELETE",
    "FILES_DOWNLOAD",
    "FILES_GET",
    "FILES_LINK",
    "FILES_LINK_CONTENT",
    "FILES_LIST",
    "FILES_OPERATIONS",
    "FILES_UPDATE",
    "FILES_UPLOAD",
    "File",
    "FileCreate",
    "FileLink",
    "FileLinkRead",
    "FileQuarantinedError",
    "FileRead",
    "FileRef",
    "FileScanner",
    "FileService",
    "FileStorageError",
    "FileUpdate",
    "LocalFilesystemStorage",
    "MAX_UPLOAD_BYTES",
    "S3Storage",
    "ScanSubject",
    "StorageBackend",
    "StorageSdkMissingError",
    "UndeclaredFileReferenceError",
    "UnknownStorageProfileError",
    "UnsupportedContentTypeError",
    "active_allowed_content_types",
    "active_file_scanner",
    "active_storage_backend",
    "active_upload_limit",
    "configure_allowed_content_types",
    "configure_upload_limit",
    "is_file_reference",
    "module",
    "register_file_scanner",
    "register_storage_backend",
    "reset_allowed_content_types",
    "reset_file_scanner",
    "reset_storage_backend",
    "reset_upload_limit",
    "resolve_storage_backend",
    "router",
    "set_storage_backend",
]
