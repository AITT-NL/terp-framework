"""Shared ``skip`` / ``limit`` pagination primitives with hard caps.

List endpoints are required to paginate (no unbounded queries): the architecture
gate rejects a bare ``response_model=list[...]`` / ``list`` and expects the capped
``Page[T]`` envelope with this dependency::

    @router.get("/items", response_model=ItemsPage)
    def list_items(pagination: PaginationDep, session: SessionDep) -> ItemsPage:
        ...

For large tables, the **keyset (cursor) alternative** avoids the two costs of
offset pagination — the mandatory exact ``COUNT(*)`` per page and the
``OFFSET N`` scan (ADR 0064): a route takes :data:`CursorPaginationDep` and
returns :class:`CursorPage[T]`; the total is computed **only** when the caller
asks (``include_total=true``), and the next page starts *after* an opaque
cursor over the stable ``(created_at, id)`` keyset instead of skipping rows::

    @router.get("/items/feed", response_model=ItemsCursorPage)
    def feed(pagination: CursorPaginationDep, session: SessionDep) -> ItemsCursorPage:
        rows, next_cursor, total = service.list_by_cursor(session, pagination=pagination)
        ...
"""

from __future__ import annotations

import base64
import binascii
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any, Generic, TypeVar

from fastapi import Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlmodel import Session
from sqlmodel.sql.expression import SelectOfScalar

from terp.core.config import settings
from terp.core.errors import ValidationFailedError

_T = TypeVar("_T")


#: The largest row offset a database takes: a signed 64-bit integer, on SQLite and PostgreSQL
#: alike. A larger ``skip`` is refused as a 400, where the driver would fail it as a 500.
MAX_SKIP = 2**63 - 1


def refuse_skip_past_any_table(skip: int) -> None:
    """Refuse a *skip* no database takes, before it reaches one."""
    if skip > MAX_SKIP:
        raise ValidationFailedError(f"A page starts at row {MAX_SKIP} at the latest.")


@dataclass(frozen=True)
class PaginationParams:
    """A validated ``skip`` + ``limit`` pair."""

    skip: int
    limit: int


async def _pagination_dep(
    skip: int = Query(0, ge=0, description="Rows to skip."),
    limit: int = Query(
        settings.PAGINATION_DEFAULT_LIMIT,
        ge=1,
        le=settings.PAGINATION_MAX_LIMIT,
        description="Maximum rows to return.",
    ),
) -> PaginationParams:
    refuse_skip_past_any_table(skip)
    return PaginationParams(skip=skip, limit=limit)


PaginationDep = Annotated[PaginationParams, Depends(_pagination_dep)]


class Page(BaseModel, Generic[_T]):
    """A generic paginated response envelope: ``{items, total, skip, limit}``.

    Use as a route ``response_model`` so list endpoints share one shape::

        @router.get("/", response_model=Page[NoteRead])
        def list_notes(...) -> Page[NoteRead]:
            rows, total = service.list(...)
            return Page[NoteRead].of(rows, total, pagination)
    """

    model_config = ConfigDict(from_attributes=True)

    items: list[_T]
    total: int
    skip: int
    limit: int

    @classmethod
    def of(
        cls, items: list[_T], total: int, pagination: PaginationParams
    ) -> Page[_T]:
        """Build a page from rows + total + the request's pagination params."""
        return cls(
            items=list(items),
            total=total,
            skip=pagination.skip,
            limit=pagination.limit,
        )


# --------------------------------------------------------------------------- #
# Keyset (cursor) pagination — ADR 0064
# --------------------------------------------------------------------------- #

_CURSOR_SEPARATOR = "|"


def encode_cursor(created_at: datetime, entity_id: uuid.UUID) -> str:
    """Encode a row's ``(created_at, id)`` keyset position as an opaque cursor.

    URL-safe base64 of ``"<created_at isoformat>|<id>"`` — opaque to the client
    (never parsed, only echoed back), stable across requests, and holding no
    secret (both values are already serialized on the row itself).
    """
    raw = f"{created_at.isoformat()}{_CURSOR_SEPARATOR}{entity_id}"
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii")


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    """Decode an opaque cursor back into its ``(created_at, id)`` keyset position.

    A garbled / tampered cursor raises the typed
    :class:`~terp.core.errors.ValidationFailedError` (a uniform 400 envelope),
    never a leaked 500. That includes a position whose offset puts it outside the
    years a timestamp can hold (``0001-01-01T00:00:00+14:00``): it is moved to UTC
    here, where the overflow can still be a 400, and not first at the bind, where
    it would be a 500.
    """
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
        created_at_text, _, id_text = raw.partition(_CURSOR_SEPARATOR)
        created_at = datetime.fromisoformat(created_at_text)
        if created_at.utcoffset() is not None:
            created_at = created_at.astimezone(UTC)
        return created_at, uuid.UUID(id_text)
    except (
        ValueError,
        OverflowError,
        binascii.Error,
        UnicodeDecodeError,
        UnicodeEncodeError,
    ) as exc:
        raise ValidationFailedError("The pagination cursor is invalid.") from exc


@dataclass(frozen=True)
class CursorPaginationParams:
    """A validated ``cursor`` + ``limit`` + ``include_total`` triple."""

    cursor: str | None
    limit: int
    include_total: bool


def _keyset_page(
    session: Session, query: SelectOfScalar[Any], model: Any, pagination: CursorPaginationParams
) -> tuple[list[Any], str | None]:
    """The rows of *query* after the cursor, one page of them, and the cursor of the next page."""
    if pagination.cursor is not None:
        after_at, after_id = decode_cursor(pagination.cursor)
        query = query.where(
            (model.created_at > after_at)
            | ((model.created_at == after_at) & (model.id > after_id))
        )
    ordered = query.order_by(model.created_at, model.id)
    rows = list(session.exec(ordered.limit(pagination.limit + 1)).all())
    if len(rows) <= pagination.limit:
        return rows, None
    rows = rows[: pagination.limit]
    return rows, encode_cursor(rows[-1].created_at, rows[-1].id)


async def _cursor_pagination_dep(
    cursor: str | None = Query(
        None, description="Opaque cursor: return rows after this position."
    ),
    limit: int = Query(
        settings.PAGINATION_DEFAULT_LIMIT,
        ge=1,
        le=settings.PAGINATION_MAX_LIMIT,
        description="Maximum rows to return.",
    ),
    include_total: bool = Query(
        False,
        description="Compute the exact total (a COUNT) — off by default at scale.",
    ),
) -> CursorPaginationParams:
    return CursorPaginationParams(cursor=cursor, limit=limit, include_total=include_total)


CursorPaginationDep = Annotated[CursorPaginationParams, Depends(_cursor_pagination_dep)]


class CursorPage(BaseModel, Generic[_T]):
    """A keyset-paginated response envelope: ``{items, next_cursor, limit, total}``.

    ``next_cursor`` is ``None`` on the last page; ``total`` is present only when
    the request asked for it (``include_total=true``) — the default omits the
    ``COUNT(*)`` entirely (review M5). Use as a route ``response_model``::

        @router.get("/feed", response_model=CursorPage[NoteRead])
        def feed(...) -> CursorPage[NoteRead]:
            rows, next_cursor, total = service.list_by_cursor(session, pagination=pagination)
            return CursorPage[NoteRead].of(rows, pagination, next_cursor=next_cursor, total=total)
    """

    model_config = ConfigDict(from_attributes=True)

    items: list[_T]
    next_cursor: str | None
    limit: int
    total: int | None = None

    @classmethod
    def of(
        cls,
        items: list[_T],
        pagination: CursorPaginationParams,
        *,
        next_cursor: str | None,
        total: int | None = None,
    ) -> CursorPage[_T]:
        """Build a cursor page from rows + the request's pagination params."""
        return cls(
            items=list(items),
            next_cursor=next_cursor,
            limit=pagination.limit,
            total=total,
        )


__all__ = [
    "CursorPage",
    "CursorPaginationDep",
    "CursorPaginationParams",
    "Page",
    "PaginationDep",
    "PaginationParams",
    "decode_cursor",
    "encode_cursor",
]
