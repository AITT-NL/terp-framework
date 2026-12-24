"""How an error becomes an answer: the uniform envelope, and one record for each."""

from __future__ import annotations

import uuid
from typing import Final

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm.exc import StaleDataError as ORMStaleDataError

from terp.core._request_log import log_app_error, log_unhandled_error
from terp.core.errors import AppError, StaleDataError, build_error_envelope
from terp.core.logging import get_request_id

#: The key of a request's scope that names the unexpected error whose record is written.
_RECORDED: Final = "terp.error_recorded"


def _resolve_request_id(request: Request) -> str:
    """The request's correlation id: middleware-stamped, context var, or a fresh one."""
    return (
        getattr(request.state, "request_id", None)
        or get_request_id()
        or str(uuid.uuid4())
    )


def register_error_handlers(app: FastAPI) -> None:
    """Render errors as the uniform ``{code, detail, request_id}`` envelope.

    Typed :class:`AppError`s keep their status and ``code``; any *unexpected*
    exception is logged (with the request id) and rendered as a generic 500
    envelope, so a bug never leaks a stack trace nor escapes the uniform contract.

    Each is logged **once**, here and nowhere else: an ``AppError`` as one ``error.app`` record
    with its code, its status and its redacted ``log_context`` (the reason the envelope does not
    say), an unexpected exception as one ``error.unhandled`` record with its redacted traceback.
    The handler for that one runs twice for a request: in the layer inside CORS, whose answer goes
    out, and in Starlette's outermost one, which finds the answer begun.

    A row that somebody else changed is found when the open changes are sent. A save finds it
    itself. A read inside the request finds it as well, and the answer is the same conflict.
    """

    @app.exception_handler(AppError)
    async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        log_app_error(exc)
        return JSONResponse(
            status_code=exc.status_code,
            headers=None if exc.retry_after is None else {"Retry-After": str(exc.retry_after)},
            content=build_error_envelope(exc, request_id=_resolve_request_id(request)),
        )

    @app.exception_handler(ORMStaleDataError)
    async def _handle_stale_row(request: Request, exc: ORMStaleDataError) -> JSONResponse:
        # The ORM's text names the table and how many rows it expected, never a value.
        return await _handle_app_error(request, StaleDataError(log_context={"stale": str(exc)}))

    @app.exception_handler(Exception)
    async def _handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        request_id = _resolve_request_id(request)
        # Noted on the request and not on the error, which can be raised for another one too.
        if request.scope.get(_RECORDED) != id(exc):
            request.scope[_RECORDED] = id(exc)
            log_unhandled_error(exc, request_id)
        return JSONResponse(
            status_code=500,
            content={
                "code": "internal_error",
                "detail": "An unexpected error occurred.",
                "request_id": request_id,
            },
        )


__all__ = ["register_error_handlers"]
