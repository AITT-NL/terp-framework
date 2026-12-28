"""How an error becomes an answer: the uniform envelope, and one record for each."""

from __future__ import annotations

import uuid
from typing import Final

import fastapi
from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute, iter_route_contexts
from sqlalchemy.orm.exc import StaleDataError as ORMStaleDataError
from starlette.exceptions import HTTPException
from starlette.routing import Match

from terp.core._request_log import log_app_error, log_unhandled_error
from terp.core.errors import AppError, StaleDataError, build_error_envelope
from terp.core.logging import get_request_id

#: The key of a request's scope that names the unexpected error whose record is written.
_RECORDED: Final = "terp.error_recorded"

# From FastAPI 0.170 a GET handler also handles HEAD when no explicit HEAD wins.
# The fallback happens during dispatch. RouteContext.methods still lists only GET
# and matches() still returns PARTIAL for HEAD on that route.
_GET_ANSWERS_HEAD: Final = tuple(map(int, fastapi.__version__.split(".")[:2])) >= (0, 170)


def _resolve_request_id(request: Request) -> str:
    """The request's correlation id: middleware-stamped, context var, or a fresh one."""
    return (
        getattr(request.state, "request_id", None)
        or get_request_id()
        or str(uuid.uuid4())
    )


def _methods_of_the_path(request: Request) -> list[str]:
    """The methods the app's routes answer on this path, when the router refused the request.

    Empty for a 405 that is not the router's: of the app's own code, which runs only when a route
    takes the method, or of an app mounted inside this one, whose routes are not among these.
    """
    methods: set[str] = set()
    chosen = False
    for route in iter_route_contexts(request.app.routes):
        match, found = route.matches(request.scope)
        if match is Match.FULL:
            return []
        if match is Match.PARTIAL:
            declared = route.methods or ()
            methods.update(declared)
            if _GET_ANSWERS_HEAD and "GET" in declared and isinstance(route.original_route, APIRoute):
                if request.method == "HEAD":
                    # The handler itself refused the fallback. Preserve its answer.
                    return []
                methods.add("HEAD")
            chosen = chosen or found.get("endpoint") is request.scope.get("endpoint")
    return sorted(methods) if chosen else []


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

    A 405 of the router keeps its answer, and its ``Allow`` names every method the path has. Each
    decorated function is a route of its own, and the router names those of the first one only.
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

    @app.exception_handler(405)
    async def _handle_method_not_allowed(request: Request, exc: HTTPException) -> Response:
        response = await http_exception_handler(request, exc)
        if methods := _methods_of_the_path(request):
            response.headers["Allow"] = ", ".join(methods)
        return response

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
