"""A 405 names every method its path has (RFC 9110, 15.5.6).

Each decorated function is a route of its own, so a path with a GET and a DELETE is two routes. A
client that asks such a path with another method reads in ``Allow`` what it may use instead. The
tests ask the app itself which methods it answers, and compare that with the header.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi import APIRouter, Depends, FastAPI, HTTPException, WebSocket
from fastapi.testclient import TestClient
from starlette.responses import PlainTextResponse
from starlette.routing import Mount, Route, Router

from terp.core import (
    ControlPlane,
    CorsPolicy,
    ModuleSpec,
    Policy,
    Principal,
    Roles,
    SecurityConfig,
    create_app,
)
from terp.core import _error_handlers
from terp.core.app import register_error_handlers

_METHODS = ("DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT", "TRACE")
_CALLER = Principal(id=uuid.UUID(int=5), role=Roles.ADMIN)
_ORIGIN = "https://web.example.invalid"


def _answer() -> dict:
    return {"answered": True}


def _refuse_with_a_list() -> dict:
    raise HTTPException(status_code=405, headers={"Allow": "PURGE", "X-Reason": "closed"})


def _refuse_without_a_list() -> dict:
    raise HTTPException(status_code=405, detail="Closed today.")


def _notes() -> ModuleSpec:
    """One path per question: many routes, two templates, nested routers, a hidden route."""
    router = APIRouter()
    # The order is not the alphabet's, and the first route of a path has one method of many.
    router.add_api_route("/", _answer, methods=["POST"], response_model=dict)
    router.add_api_route("/", _answer, methods=["GET"], response_model=dict)
    router.add_api_route("/latest", _answer, methods=["GET"], response_model=dict)
    router.add_api_route("/{note_id}", _answer, methods=["PATCH"], response_model=dict)
    router.add_api_route("/{note_id}", _answer, methods=["GET"], response_model=dict)
    router.add_api_route("/{note_id}", _answer, methods=["DELETE"], response_model=dict)
    router.add_api_route("/{note_id}/text", _answer, methods=["PUT"], response_model=dict)
    router.add_api_route(
        "/{note_id}/text", _answer, methods=["GET"], response_model=dict, include_in_schema=False
    )
    reads, writes = APIRouter(), APIRouter()
    reads.add_api_route("/{part}", _answer, methods=["GET"], response_model=dict)
    writes.add_api_route("/{part}", _answer, methods=["PUT", "DELETE"], response_model=dict)
    router.include_router(reads, prefix="/{note_id}/parts")
    router.include_router(writes, prefix="/{note_id}/parts")
    return ModuleSpec(name="notes", router=router, policy=Policy.default())


def _labels() -> ModuleSpec:
    router = APIRouter()
    router.add_api_route("/{label_id}", _answer, methods=["GET"], response_model=dict)
    router.add_api_route("/{label_id}", _answer, methods=["PUT"], response_model=dict)
    router.add_api_route("/closed", _refuse_with_a_list, methods=["POST"], response_model=dict)
    router.add_api_route("/unnamed", _refuse_without_a_list, methods=["POST"], response_model=dict)
    router.add_api_route(
        "/dependent",
        _answer,
        methods=["POST"],
        response_model=dict,
        dependencies=[Depends(_refuse_with_a_list)],
    )
    return ModuleSpec(name="labels", router=router, policy=Policy.default())


def _composed(**security: object) -> FastAPI:
    return create_app(
        [_notes(), _labels()],
        discover_capabilities=False,
        principal_provider=lambda: _CALLER,
        control_plane=ControlPlane(security=SecurityConfig(**security)),
    )


def _bare(*routes: Route | Mount) -> FastAPI:
    """An app with the error handlers alone, for routes that ``create_app`` does not mount."""
    app = FastAPI(routes=list(routes))
    register_error_handlers(app)
    return app


_PATHS = {
    "/api/v1/notes/": "GET, POST",
    # Two templates fit this path: a PATCH and a DELETE reach the one with a parameter.
    "/api/v1/notes/latest": "DELETE, GET, PATCH",
    "/api/v1/notes/7": "DELETE, GET, PATCH",
    "/api/v1/notes/7/text": "GET, PUT",
    "/api/v1/notes/7/parts/2": "DELETE, GET, PUT",
    "/api/v1/labels/7": "GET, PUT",
    "/health/live": "GET",
    "/": "GET",
}


def _with_head(methods: str) -> str:
    """Ask a plain FastAPI GET route what this interpreter serves for HEAD."""
    app = FastAPI()
    app.add_api_route("/", _answer, methods=["GET"])
    response = TestClient(app).head("/")
    assert response.status_code in {200, 405}
    expected = set(methods.split(", "))
    if response.status_code == 200 and "GET" in expected:
        expected.add("HEAD")
    return ", ".join(sorted(expected))


@pytest.mark.parametrize("cors", [False, True], ids=["one-origin", "cors"])
@pytest.mark.parametrize("path", _PATHS)
def test_a_405_names_each_method_the_path_answers(path: str, cors: bool) -> None:
    app = _composed(cors=CorsPolicy(allow_origins=(_ORIGIN,))) if cors else _composed()
    client = TestClient(app, headers={"Origin": _ORIGIN} if cors else {})
    answers = {method: client.request(method, path) for method in _METHODS}
    refused = {method: answer for method, answer in answers.items() if answer.status_code == 405}
    # What the app answers when it is asked, and the same written down.
    expected = _with_head(_PATHS[path])
    assert ", ".join(method for method in _METHODS if method not in refused) == expected
    assert {method: answer.headers.get_list("allow") for method, answer in refused.items()} == {
        method: [expected] for method in refused
    }


def test_the_rest_of_the_answer_is_as_it_was() -> None:
    client = TestClient(_composed())
    refused, missing = client.put("/api/v1/notes/7"), client.put("/api/v1/nowhere")
    assert refused.status_code == 405
    assert refused.json() == {"detail": "Method Not Allowed"}
    assert refused.headers["content-length"] == str(len(refused.content))
    assert set(refused.headers) - set(missing.headers) == {"allow"}
    assert set(missing.headers) <= set(refused.headers)


@pytest.mark.parametrize("method", _METHODS)
def test_a_path_that_no_route_has_stays_a_404(method: str) -> None:
    answer = TestClient(_composed()).request(method, "/api/v1/notes/7/nowhere")
    assert (answer.status_code, answer.headers.get("allow")) == (404, None)


@pytest.mark.parametrize("path", ["closed", "dependent"])
def test_a_405_of_the_apps_own_code_keeps_its_list(path: str) -> None:
    answer = TestClient(_composed()).post(f"/api/v1/labels/{path}")
    assert (answer.status_code, answer.headers["allow"]) == (405, "PURGE")
    assert answer.headers["x-reason"] == "closed"


def test_a_405_of_the_apps_own_code_gets_no_list_it_did_not_give() -> None:
    answer = TestClient(_composed()).post("/api/v1/labels/unnamed")
    assert (answer.status_code, answer.json()) == (405, {"detail": "Closed today."})
    assert "allow" not in answer.headers


def test_a_question_of_the_browser_is_answered_as_before() -> None:
    client = TestClient(_composed(cors=CorsPolicy(allow_origins=(_ORIGIN,))))
    asked = {"Origin": _ORIGIN, "Access-Control-Request-Method": "GET"}
    answer = client.options("/api/v1/notes/7", headers=asked)
    assert (answer.status_code, answer.headers.get("allow")) == (200, None)
    assert answer.headers["access-control-allow-origin"] == _ORIGIN


def test_an_app_inside_another_one_names_its_own_methods() -> None:
    outer = FastAPI()
    outer.add_api_route("/inner/api/v1/notes/7", _answer, methods=["POST"], response_model=dict)
    outer.mount("/inner", _composed())
    answer = TestClient(outer).put("/inner/api/v1/notes/7")
    # The outer app's own route takes a POST, and nothing that is asked here reaches it.
    assert (answer.status_code, answer.headers["allow"]) == (405, _with_head("DELETE, GET, PATCH"))


def _plain(_request: object) -> PlainTextResponse:
    return PlainTextResponse("plain")


def _mounted(_request: object) -> PlainTextResponse:
    return PlainTextResponse("mounted")


def test_a_mounted_app_answers_for_itself() -> None:
    """What is mounted has its own routes, and its answer is handed on as it is."""
    inside = FastAPI()
    inside.add_api_route("/", _answer, methods=["DELETE"], response_model=dict)
    inside.add_api_route("/", _answer, methods=["GET"], response_model=dict)
    app = _bare(
        # Read from inside a mount, the path of a request to the mount is this one.
        Route("/", _plain, methods=["GET"]),
        Mount("/app", app=inside),
        Mount("/routes", app=Router([Route("/", _mounted, methods=["PATCH"])])),
    )
    client = TestClient(app)
    assert client.patch("/routes/").text == "mounted"
    assert client.put("/app/").headers["allow"] == "DELETE"
    assert client.put("/routes/").headers["allow"] == "PATCH"
    assert client.put("/").headers["allow"] == "GET, HEAD"


def test_routes_of_every_origin_count_and_a_websocket_does_not() -> None:
    first, second = APIRouter(), APIRouter()
    first.add_api_route("/shared", _answer, methods=["PUT"], response_model=dict)

    @second.websocket("/shared")
    async def talk(websocket: WebSocket) -> None:
        await websocket.accept()
        await websocket.close()

    second.add_route("/shared", _plain, methods=["GET"])
    app = _bare(Route("/shared", _plain, methods=["DELETE"]))
    app.include_router(first)
    app.include_router(second)
    app.add_api_route("/shared", _answer, methods=["GET", "POST"], response_model=dict)
    client = TestClient(app)
    with client.websocket_connect("/shared"):
        assert client.patch("/shared").headers["allow"] == "DELETE, GET, HEAD, POST, PUT"


def test_only_a_405_reads_the_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(_composed())
    real, read = _error_handlers.__dict__.get("iter_route_contexts"), []

    def counted(routes: object) -> object:
        read.append(1)
        return real(routes)

    monkeypatch.setattr(_error_handlers, "iter_route_contexts", counted, raising=False)
    statuses = [client.get(path).status_code for path in ("/api/v1/notes/7", "/api/v1/nowhere")]
    assert (statuses, read) == ([200, 404], [])
    assert (client.put("/api/v1/notes/7").status_code, read) == (405, [1])


def test_a_get_route_that_refuses_a_head_keeps_its_own_list() -> None:
    app = _bare()
    app.add_api_route("/", _refuse_with_a_list, methods=["GET"])
    answer = TestClient(app).head("/")
    assert answer.status_code == 405
    if _with_head("GET") == "GET, HEAD":
        assert (answer.headers["allow"], answer.headers["x-reason"]) == ("PURGE", "closed")
    else:
        assert answer.headers["allow"] == "GET"


def test_an_explicit_head_and_a_fallback_are_listed_only_once() -> None:
    app = _bare()
    app.add_api_route("/", _answer, methods=["GET"])
    app.add_api_route("/", _answer, methods=["HEAD"])
    client = TestClient(app)
    assert client.head("/").status_code == 200
    assert client.put("/").headers["allow"] == "GET, HEAD"


def test_a_post_alone_does_not_gain_head() -> None:
    app = _bare()
    app.add_api_route("/", _answer, methods=["POST"])
    answer = TestClient(app).head("/")
    assert (answer.status_code, answer.headers["allow"]) == (405, "POST")
