"""Check actual HTTP probes against the composed application's route table."""

from collections.abc import Mapping
from typing import Any, Protocol

from fastapi import FastAPI
from fastapi.routing import iter_route_contexts
from starlette.routing import compile_path

from terp.core.authz_surface import API_PREFIX, served_routes


class _Response(Protocol):
    status_code: int
    request: Any


def assert_permission_matrix(
    app: FastAPI,
    module: str,
    expectations: Mapping[tuple[str, str], Mapping[str, tuple[int, _Response]]],
) -> None:
    """Require one or more named probes per operation under the module prefix.

    Keys are (method, relative path template). Keep expected status codes independent
    of the policy being tested. Supply actual TestClient responses, including denials.
    Hidden routes and child actions count. Opaque mounts and sockets fail closed.
    """
    prefix = API_PREFIX + module
    routes = {
        (method, path[len(prefix):])
        for path, methods in served_routes(app).items()
        if path == prefix or path.startswith(prefix + "/")
        for method in methods
    }
    # Keep method-specific dispatch order. Grouping by path loses it when,
    # for example, POST /publish precedes POST /{id} but follows GET /{id}.
    matchers = {}
    for context in iter_route_contexts(app.routes):
        path = context.path or ""
        for method in context.methods or ():
            key = method, path[len(prefix):]
            if path.startswith(prefix) and key in routes:
                if key in matchers:
                    raise AssertionError(f"Duplicate route {key}")
                matchers[key] = compile_path(path)[0]
    missing, stale = routes - expectations.keys(), expectations.keys() - routes
    if not routes or missing or stale:
        raise AssertionError(f"{module} routes: missing={sorted(missing)}, stale={sorted(stale)}")
    for operation, cases in expectations.items():
        if not cases:
            raise AssertionError(f"No probes for {operation}")
        for scenario, (expected, response) in cases.items():
            request = response.request
            matched = next(
                (route for route, pattern in matchers.items() if route[0] == request.method
                 and pattern.fullmatch(request.url.path)),
                None,
            )
            if matched != operation or response.status_code != expected:
                raise AssertionError(
                    f"{operation} {scenario}: expected {expected}, "
                    f"observed {matched} {response.status_code}"
                )
