"""The files router: upload, download, list, rename, delete, and a link to a file's bytes.

Self-registering (``module``): the kernel's entry-point discovery mounts it at
``/api/v1/files`` with no composition-root edit. File storage is a privileged,
disk/backend-consuming capability, so it asks for ``terp.files.read`` / ``terp.files.manage`` (ADR 0283); ``File`` also
composes ``OwnedMixin``, so the **per-row** write gate (an admin may rename / delete only
their *own* file) is enforced centrally by ``BaseService`` — the routes carry no ownership
logic. One route steps outside that policy on purpose and says so on its own line
(ADR 0148): ``GET /link/{token}`` serves the bytes an **app-signed link** names, to a
client that cannot send a bearer, for as long as the sealed token lives (ADR 0201). It is
rate-limited on its own, answers a token it cannot open with a 404 that says nothing about
why, and re-checks the scan verdict before it streams; ``GET /{id}/link`` mints such a link
under the module's policy, exactly as the download is.

**Reads and writes are both owner-scoped.** ``File`` declares ``RowAccess.owner()``
(ADR 0238), so the kernel's read filter narrows ``GET /``, ``GET /{id}`` and the download
to the caller's own files, and ``OwnedMixin``'s write gate keeps rename and delete to
them: an administrator sees and changes their own uploads, not each other's. Two reads
cross that line on purpose, each because another decision already authorized it: a file
served through a declared reference on a row its caller may read (``load_for`` and
``link_for``, ADR 0057), and the bytes an app-signed link names (ADR 0201).

``FileRead`` omits the raw ``storage_key``, and no route of the API shows it (a store's own
signed link carries it as its URL path, ADR 0201); the
download route **streams** the bytes back through a ``StreamingResponse`` (read from the
backend in chunks, so a large file never lands in memory whole) with a sanitized
``Content-Disposition`` (RFC 5987 encoding, so a hostile stored filename can never inject
response headers). The upload is **streamed** straight from the parsed part's spooled file
into the storage backend, hashing and size-capping the bytes in flight (ADR 0066): the
service refuses the instant the running total crosses ``MAX_UPLOAD_BYTES`` and compensates
the partial blob, so the write path never buffers the whole upload — and the kernel's
``RequestSizeLimitMiddleware`` still bounds the raw request body up front.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from datetime import timedelta
from functools import partial
from typing import Annotated, Any, BinaryIO, Final

from anyio import CapacityLimiter, to_thread
from anyio.lowlevel import RunVar
from fastapi import APIRouter, Path, Query, Request, Response
from fastapi.responses import StreamingResponse
from starlette.datastructures import UploadFile

from terp.core import (
    WriteSessionDep,
    ModuleSpec,
    Page,
    PaginationDep,
    Policy,
    RateLimit,
    SessionDep,
    ValidationFailedError,
    operation,
    route_policy,
    app_wide,
)

from terp.capabilities.files.content_types import served_media_type
from terp.capabilities.files.links import LINK_TTL_MAX, content_disposition
from terp.capabilities.files.models import CONTENT_TYPE_MAX, DEFAULT_FILENAME, FILENAME_MAX, File
from terp.capabilities.files.operations import (
    FILES_DELETE,
    FILES_DOWNLOAD,
    FILES_GET,
    FILES_LINK,
    FILES_LINK_CONTENT,
    FILES_LIST,
    FILES_UPDATE,
    FILES_UPLOAD,
)
from terp.capabilities.files.permissions import FILES_MANAGE, FILES_READ
from terp.capabilities.files.schemas import FileLinkRead, FileRead, FileUpdate
from terp.capabilities.files.service import FileService

# The default cap on one upload's stored byte size (a DoS guard enforced mid-stream by the
# service, which compensates the partial blob on overrun — the request path never buffers the
# whole upload). Deliberately conservative; a deployment retunes it with one composition-root
# line (configure_upload_limit) paired with create_app(request_size_overrides={"files": ...})
# when the new ceiling exceeds the module's declared request allowance (ADR 0067).
MAX_UPLOAD_BYTES: Final[int] = 25 * 1024 * 1024

# Headroom the module's declared request-body allowance adds over the stored-bytes cap:
# a multipart body carries boundary lines + part headers around the file bytes, so the
# request cap must sit slightly above the stored cap or a maximum-size file would be
# refused at the socket before the streamed cap ever measured it.
_MULTIPART_HEADROOM_BYTES: Final[int] = 64 * 1024

# The active stored-bytes cap (module-level, composition-root-configured — the same seam
# shape as the storage registry). Never client data.
_upload_limit: int = MAX_UPLOAD_BYTES


def configure_upload_limit(max_bytes: int) -> None:
    """Set the stored-bytes cap for uploads (a composition-root line, ADR 0067).

    Validated eagerly (positive) so a mis-wired root fails at boot, not at the first
    upload. A ceiling above the module's declared request allowance
    (``MAX_UPLOAD_BYTES + 64 KiB``) must be paired with
    ``create_app(request_size_overrides={"files": <ceiling + headroom>})`` — otherwise
    the kernel's request-size middleware still refuses the larger body first
    (fail-closed, never silently wider).
    """
    global _upload_limit
    if max_bytes <= 0:
        raise ValueError("the upload limit must be a positive byte count")
    _upload_limit = max_bytes


def active_upload_limit() -> int:
    """The stored-bytes cap uploads are currently held to."""
    return _upload_limit


def reset_upload_limit() -> None:
    """Restore the default cap (the test-isolation reset, like the storage registry's)."""
    global _upload_limit
    _upload_limit = MAX_UPLOAD_BYTES


# The chunk size the download route pulls from the backend stream (bounded memory per read).
_DOWNLOAD_CHUNK_BYTES: Final[int] = 64 * 1024

_DEFAULT_CONTENT_TYPE: Final[str] = "application/octet-stream"


def _iter_blob(stream: BinaryIO, remaining: int | None = None) -> Iterator[bytes]:
    """Yield a backend blob stream in fixed-size chunks, closing it when exhausted.

    Feeds ``StreamingResponse`` so a download never materializes the whole file in memory;
    the ``finally`` guarantees the backend handle is released even if the client disconnects
    mid-stream. With *remaining*, exactly that many bytes are yielded from the stream's
    current position: the body of a ``206``.
    """
    try:
        while True:
            size = _DOWNLOAD_CHUNK_BYTES if remaining is None else min(_DOWNLOAD_CHUNK_BYTES, remaining)
            if size <= 0:
                return
            chunk = stream.read(size)
            if not chunk:
                return
            if remaining is not None:
                remaining -= len(chunk)
            yield chunk
    finally:
        stream.close()


# One range, in bytes, as RFC 9110 writes it: ``bytes=first-last``, ``bytes=first-`` or the
# suffix form ``bytes=-count``. Several ranges, or any other unit, are answered whole, and so
# is a number longer than any size a file can have: the digits are bounded here, so a header
# built to exhaust the integer parser is not read at all rather than refused with a 500.
_ONE_RANGE: Final[re.Pattern[str]] = re.compile(r"^bytes=(\d{0,19})-(\d{0,19})$")


class _UnsatisfiableRange(Exception):
    """A single range that selects no byte of the file: a ``416``."""


def _byte_range(header: str | None, size: int) -> tuple[int, int] | None:
    """``(first, last)`` for one satisfiable range in *header*, or ``None`` for the whole file.

    A header the route does not read (absent, another unit, several ranges, malformed)
    means the whole file with ``200``, as RFC 9110 allows a server to answer. A single range
    that selects nothing raises :class:`_UnsatisfiableRange`.
    """
    if header is None:
        return None
    match = _ONE_RANGE.match(header.strip())
    if match is None:
        return None
    first_text, last_text = match.groups()
    if not first_text and not last_text:
        return None
    if not first_text:  # bytes=-count: the last `count` bytes
        count = int(last_text)
        if count == 0 or size == 0:
            raise _UnsatisfiableRange()
        return max(size - count, 0), size - 1
    first = int(first_text)
    if first >= size:
        raise _UnsatisfiableRange()
    last = size - 1 if not last_text else min(int(last_text), size - 1)
    if last < first:
        return None
    return first, last


def _serve(row: File, request: Request, *, inline: bool = False) -> Response:
    """The bytes of servable *row*, whole or the one range the request asks for (ADR 0201).

    Every answer says ``Accept-Ranges: bytes``; a satisfiable single range is a ``206`` with
    ``Content-Range``; a range the file cannot satisfy is a ``416`` naming the size; anything
    else is the whole file with ``200``. The stored size is append-only and derived from the
    streamed bytes at create time, so it is authoritative for both lengths, and a blob
    truncated out-of-band surfaces as a protocol error instead of a silently short body. The
    range is read before the bytes are opened, so the store is asked for that range alone.
    """
    headers = {
        "Content-Disposition": content_disposition(row.filename, inline=inline),
        "Accept-Ranges": "bytes",
    }
    try:
        part = _byte_range(request.headers.get("range"), row.size)
    except _UnsatisfiableRange:
        return Response(
            status_code=416,
            headers={"Content-Range": f"bytes */{row.size}", "Accept-Ranges": "bytes"},
        )
    stream = _service.open_content(row, part)
    if part is None:
        headers["Content-Length"] = str(row.size)
        return StreamingResponse(
            _iter_blob(stream), media_type=served_media_type(row.content_type), headers=headers
        )
    first, last = part
    headers["Content-Length"] = str(last - first + 1)
    headers["Content-Range"] = f"bytes {first}-{last}/{row.size}"
    return StreamingResponse(
        _iter_blob(stream, last - first + 1),
        status_code=206,
        media_type=served_media_type(row.content_type),
        headers=headers,
    )


# What ``_serve`` answers to a range, beside the whole file: neither is the platform's error
# form, which the document names for every status a route does not declare (ADR 0278).
_RANGE_ANSWERS: Final[dict[int | str, dict[str, Any]]] = {
    206: {"description": "The part of the file that was asked for."},
    416: {"description": "The file has no such part."},
}

router = APIRouter(tags=["files"])
_service = FileService()

# The one turn to store an upload. It belongs to the event loop, and an API process has one.
_store_turn: Final[RunVar[CapacityLimiter]] = RunVar("terp_files_store_turn")


def _one_at_a_time() -> CapacityLimiter:
    """The turn that uploads take to be stored (ADR 0251).

    A scanner is usually one client with one connection to its engine, and takes one file at a
    time (:mod:`~terp.capabilities.files.scanning`). An upload that waits for its turn waits on
    the event loop: it holds no thread and no database connection.
    """
    turn = _store_turn.get(None)
    if turn is None:
        turn = CapacityLimiter(1)
        _store_turn.set(turn)
    return turn


def _content_disposition(filename: str) -> str:
    """The attachment disposition a download carries; the one definition is in ``links``."""
    return content_disposition(filename)


@router.post("/", response_model=FileRead, status_code=201)
@operation(FILES_UPLOAD)
async def upload_file(request: Request, session: WriteSessionDep) -> FileRead:
    # The guard read who is calling through this session. Its connection goes back to the
    # pool before the body is read: the body comes at the client's pace, and a few slow
    # uploads would otherwise hold every connection the API has (ADR 0251). What the guard
    # decided is kept on the session, and is checked again when the upload is committed.
    # In a thread of its own, as FastAPI runs a dependency's cleanup, so that this never
    # queues for a shared one.
    await to_thread.run_sync(session.rollback, limiter=CapacityLimiter(1))
    form = await request.form(max_files=1, max_fields=0, max_part_size=1024)
    uploaded = form.get("file")
    if not isinstance(uploaded, UploadFile):
        raise ValidationFailedError("Upload a file part named 'file'.")
    file = uploaded
    filename = (file.filename or "").strip() or DEFAULT_FILENAME
    if len(filename) > FILENAME_MAX:
        raise ValidationFailedError(
            f"The filename exceeds the {FILENAME_MAX}-character limit."
        )
    content_type = (file.content_type or "").strip() or _DEFAULT_CONTENT_TYPE
    if len(content_type) > CONTENT_TYPE_MAX:
        raise ValidationFailedError(
            f"The content type exceeds the {CONTENT_TYPE_MAX}-character limit."
        )
    # Stream the parsed part's spooled file straight into the backend: the service hashes
    # and size-caps the bytes in flight (refusing + compensating past the active limit), so
    # the write path never holds the whole upload in memory. In a thread, because the copy, a
    # scanner and a remote store all block, and this handler is on the event loop.
    file.file.seek(0)
    store = partial(
        _service.store,
        session,
        filename=filename,
        content_type=content_type,
        source=file.file,
        max_bytes=active_upload_limit(),
    )
    row = await to_thread.run_sync(store, limiter=_one_at_a_time())
    return FileRead.model_validate(row)


@router.get("/", response_model=Page[FileRead])
@operation(FILES_LIST)
def list_files(session: SessionDep, pagination: PaginationDep) -> Page[FileRead]:
    rows, total = _service.list(session, skip=pagination.skip, limit=pagination.limit)
    return Page[FileRead].of(
        [FileRead.model_validate(row) for row in rows], total, pagination
    )


@router.get("/{file_id}", response_model=FileRead)
@operation(FILES_GET)
def get_file(file_id: uuid.UUID, session: SessionDep) -> FileRead:
    return FileRead.model_validate(_service.get(session, file_id))


@router.get("/link/{token}", responses=_RANGE_ANSWERS)  # arch-allow-routes-declare-response-model: binary download through an app-signed link — the bytes stream out through a StreamingResponse, never a serialized ORM object
@route_policy(
    Policy.public(
        reason="an app-signed link is read by a player or a viewer that cannot send a bearer; "
        "the sealed, expiring token is the credential, minted only where a download was authorized"
    )
)
@operation(FILES_LINK_CONTENT)
def read_link(
    token: Annotated[str, Path(min_length=1, max_length=2048)],
    session: SessionDep,
    request: Request,
) -> Response:
    row, inline = _service.linked(session, token)
    return _serve(row, request, inline=inline)


@router.get("/{file_id}/content", responses=_RANGE_ANSWERS)  # arch-allow-routes-declare-response-model: binary download — the bytes stream out through a StreamingResponse (stored media type + sanitized attachment disposition), never a serialized ORM object
@operation(FILES_DOWNLOAD)
def download_file(file_id: uuid.UUID, session: SessionDep, request: Request) -> Response:
    return _serve(_service.servable(session, file_id), request)


@router.get("/{file_id}/link", response_model=FileLinkRead)
@operation(FILES_LINK)
def link_file(
    file_id: uuid.UUID,
    session: SessionDep,
    ttl_seconds: Annotated[int | None, Query(ge=1, le=int(LINK_TTL_MAX.total_seconds()))] = None,
    inline: bool = False,
) -> FileLinkRead:
    link = _service.link(
        session,
        file_id,
        ttl=None if ttl_seconds is None else timedelta(seconds=ttl_seconds),
        inline=inline,
    )
    return FileLinkRead(url=link.url, expires_at=link.expires_at)


@router.patch("/{file_id}", response_model=FileRead)
@operation(FILES_UPDATE)
def update_file(
    file_id: uuid.UUID, payload: FileUpdate, session: WriteSessionDep
) -> FileRead:
    return FileRead.model_validate(_service.update(session, file_id, payload))


@router.delete("/{file_id}", status_code=204)
@operation(FILES_DELETE)
def delete_file(file_id: uuid.UUID, session: SessionDep) -> None:
    _service.remove(session, file_id)


module = ModuleSpec(
    name="files",
    router=router,
    tenancy=app_wide(reason="a stored file belongs to who uploaded it, and a row of a tenant that points to it lets others read it"),
    policy=Policy(read=FILES_READ, write=FILES_MANAGE),
    # The declared request-body allowance for /api/v1/files (ADR 0067): the default
    # stored-bytes cap plus multipart framing headroom, so a maximum-size upload fits
    # through the kernel's request-size middleware without widening the global cap.
    max_request_bytes=MAX_UPLOAD_BYTES + _MULTIPART_HEADROOM_BYTES,
    # The allowance is for an upload the guard let through, and that route reads its own
    # body. Anything else sent to this module keeps the app's general limit (ADR 0251).
    large_body_after_guard=True,
    # The one public route verifies a credential (the sealed link token), so it declares
    # its own rate limit (ADR 0138). Opening a sealed token is cheap, and a player makes
    # many range requests over one session, so the application's general limit is the
    # right cap, counted in a bucket of its own so a player's reads never spend the rest
    # of the API's allowance. RateLimit.general() follows the general limit wherever the
    # application sets it; a number here would stay at the framework's default.
    rate_limit={"/link": RateLimit.general()},
)


__all__ = [
    "MAX_UPLOAD_BYTES",
    "active_upload_limit",
    "configure_upload_limit",
    "module",
    "reset_upload_limit",
    "router",
]
