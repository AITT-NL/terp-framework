"""The exported contract says how an error looks (ADR 0278).

Every error of an app has one form, and ``openapi.json`` has to say so: a client built from
the document alone reads its errors from there. The first part holds what the document says
of each operation, and that the rest of it is what FastAPI writes. The second part sends real
requests and holds each answer against the schema the document names for it. The last part
holds that there is one document, and what ``terp verify --only api-contract`` says of the
change.
"""

from __future__ import annotations

import copy
import json
import pathlib
import sys
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import APIRouter, FastAPI, Header
from fastapi.openapi.utils import get_openapi
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from pydantic import Field
from starlette.requests import HTTPConnection

from terp.core import (
    BaseSchema,
    ConflictError,
    ControlPlane,
    ErrorDetail,
    ModuleSpec,
    NotFoundError,
    Policy,
    Principal,
    RateLimit,
    Roles,
    SecurityConfig,
    ValidationFailedError,
    create_app,
)
from terp.core.errors import build_error_envelope

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_EXAMPLE = _REPO_ROOT / "apps" / "example"
sys.path.insert(0, str(_REPO_ROOT / "packages" / "backend" / "cli" / "src"))

from terp.cli.api_contract import diff_contract
from terp.cli.openapi import export_openapi, openapi_document

_ERROR = {"$ref": "#/components/schemas/TerpErrorAnswer"}
_FIELD_LIST = {"$ref": "#/components/schemas/HTTPValidationError"}
_ADDED_SCHEMAS = {"TerpErrorAnswer", "TerpErrorReason"}


class Thing(BaseSchema):
    amount: float
    label: str = Field(default="", max_length=20)


class OwnError(BaseSchema):
    reason: str = Field(max_length=100)


class TerpErrorAnswer(BaseSchema):
    """A schema of an app that has the name of the platform's."""

    amount: float


class WeakThingError(ValidationFailedError):
    status_code = 422
    code = "weak_thing"
    default_message = "The thing is too weak."


def _router() -> APIRouter:
    router = APIRouter()

    @router.get("/plain")
    def plain() -> Thing:
        return Thing(amount=1)

    @router.post("/with-body")
    def with_body(body: Thing) -> Thing:
        if body.amount < 0:
            raise WeakThingError(details=[ErrorDetail(code="too_low", loc="amount", msg="Below 0.")])
        return body

    @router.get("/by-path/{number}")
    def by_path(number: int) -> Thing:
        raise NotFoundError()

    @router.get("/by-header")
    def by_header(x_number: int = Header()) -> Thing:
        return Thing(amount=x_number)

    @router.delete("/nothing", status_code=204)
    def nothing() -> None:
        raise ConflictError("It is in use.")

    @router.get("/broken")
    def broken() -> Thing:
        raise RuntimeError("a bug")

    @router.post("/own-409", responses={409: {"model": OwnError}})
    def own_409(body: Thing) -> Thing:
        return body

    @router.post("/own-default", responses={"default": {"model": OwnError}})
    def own_default(body: Thing) -> Thing:
        return body

    @router.post("/own-422", responses={422: {"model": OwnError}})
    def own_422(body: Thing) -> Thing:
        return body

    @router.post("/own-422-text", responses={422: {"description": "The thing is too weak."}})
    def own_422_text(body: Thing) -> Thing:
        return body

    @router.post(
        "/own-422-list",
        responses={
            422: {
                "description": "Fields only.",
                "content": {"application/json": {"schema": _FIELD_LIST}},
            }
        },
    )
    def own_422_list(body: Thing) -> Thing:
        return body

    @router.get("/hidden", include_in_schema=False)
    def hidden() -> Thing:
        return Thing(amount=1)

    return router


def _caller(connection: HTTPConnection) -> Principal | None:
    role = {"viewer": Roles.VIEWER, "admin": Roles.ADMIN}.get(connection.headers.get("x-caller", ""))
    return None if role is None else Principal(id=uuid.uuid4(), role=role)


def _app(*, requests: int = 1_000) -> FastAPI:
    policy = Policy(read=Roles.VIEWER, write=Roles.ADMIN)
    return create_app(
        [ModuleSpec(name="things", router=_router(), policy=policy)],
        principal_provider=_caller,
        control_plane=ControlPlane(
            security=SecurityConfig(
                rate_limit=RateLimit(requests=requests), max_request_bytes=1_000
            )
        ),
    )


def _operations(document: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    for path, item in document["paths"].items():
        for operation in item.values():
            yield path, operation


def _answers(path: str) -> dict[str, Any]:
    (operation,) = _app().openapi()["paths"][f"/api/v1/things{path}"].values()
    return operation["responses"]


def _schema(answer: dict[str, Any] | None) -> Any:
    return ((answer or {}).get("content") or {}).get("application/json", {}).get("schema")


def _as_fastapi_writes_it(app: FastAPI) -> dict[str, Any]:
    return get_openapi(
        title=app.title,
        version=app.version,
        openapi_version=app.openapi_version,
        routes=app.routes,
    )


def _without_the_error_answers(document: dict[str, Any]) -> dict[str, Any]:
    """*document* with exactly what this decision adds taken out again."""
    plain = copy.deepcopy(document)
    for _, operation in _operations(plain):
        answers = operation["responses"]
        if _schema(answers.get("default")) == _ERROR:
            del answers["default"]
        if _schema(answers.get("422")) == {"anyOf": [_FIELD_LIST, _ERROR]}:
            answers["422"]["content"]["application/json"]["schema"] = _FIELD_LIST
    for name in _ADDED_SCHEMAS:
        plain["components"]["schemas"].pop(name, None)
    return plain


# --------------------------------------------------------------------------- #
# What the document says
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "path",
    [
        "/plain",
        "/with-body",
        "/by-path/{number}",
        "/by-header",
        "/nothing",
        "/own-409",
        "/own-422",
        "/own-422-text",
        "/own-422-list",
    ],
)
def test_every_operation_of_a_module_names_the_error_form(path: str) -> None:
    default = _answers(path).get("default")
    assert _schema(default) == _ERROR
    assert default["description"] == "Any other answer is an error."


@pytest.mark.parametrize("path", ["/with-body", "/by-path/{number}", "/by-header", "/own-409"])
def test_fastapis_422_is_the_list_or_the_error_form(path: str) -> None:
    refused = _answers(path)["422"]
    assert _schema(refused) == {"anyOf": [_FIELD_LIST, _ERROR]}
    assert refused["description"] == "Validation Error"


@pytest.mark.parametrize("path", ["/plain", "/nothing"])
def test_an_operation_without_a_422_gets_none(path: str) -> None:
    assert "422" not in _answers(path)


def test_what_a_route_declares_itself_stays_as_it_wrote_it() -> None:
    own = {"$ref": "#/components/schemas/OwnError"}
    assert _schema(_answers("/own-409")["409"]) == own
    assert _schema(_answers("/own-422")["422"]) == own
    assert _answers("/own-422-text")["422"] == {"description": "The thing is too weak."}
    assert _answers("/own-422-list")["422"] == {
        "description": "Fields only.",
        "content": {"application/json": {"schema": _FIELD_LIST}},
    }
    # A route that says what every other answer is has said it of its 422 as well.
    assert _answers("/own-default").keys() == {"200", "default"}
    assert _schema(_answers("/own-default")["default"]) == own


def test_only_what_the_modules_serve_is_named() -> None:
    """The health answers, and a route outside ``/api/v1/``, are not always of this form."""
    document = _app().openapi()
    named = {
        path for path, operation in _operations(document) if "default" in operation["responses"]
    }
    assert named == {path for path in document["paths"] if path.startswith("/api/v1/")}
    assert {"/health/live", "/health/ready"} <= document["paths"].keys()
    assert "/api/v1/things/hidden" not in document["paths"]

    outside = type(_app())(title="A route of the app's own")

    @outside.get("/feed/{number}")
    def feed(number: int) -> Thing:
        return Thing(amount=number)

    assert outside.openapi() == _as_fastapi_writes_it(outside)


def test_an_app_without_modules_gets_no_schema_nobody_names() -> None:
    app = create_app([])
    assert app.openapi() == _as_fastapi_writes_it(app)


def test_a_422_that_is_made_right_brings_its_schemas() -> None:
    """``openapi_extra`` is merged after FastAPI wrote its 422, so here a ``default`` is beside it."""
    router = APIRouter()
    own = {"description": "Said by the route."}

    @router.get("/{number}", openapi_extra={"responses": {"default": own}})
    def one(number: int) -> Thing:
        return Thing(amount=number)

    document = create_app([ModuleSpec(name="extra", router=router, policy=Policy.default())]).openapi()
    answers = document["paths"]["/api/v1/extra/{number}"]["get"]["responses"]
    assert answers["default"] == own
    assert _schema(answers["422"]) == {"anyOf": [_FIELD_LIST, _ERROR]}
    assert _ADDED_SCHEMAS <= document["components"]["schemas"].keys()


def test_a_default_answer_alone_brings_its_schemas() -> None:
    """A module whose routes take nothing has no 422, and its document still has no loose end."""
    router = APIRouter()

    @router.get("/")
    def one() -> Thing:
        return Thing(amount=1)

    document = create_app([ModuleSpec(name="bare", router=router, policy=Policy.default())]).openapi()
    assert document["paths"]["/api/v1/bare/"]["get"]["responses"].keys() == {"200", "default"}
    assert _ADDED_SCHEMAS <= document["components"]["schemas"].keys()


def test_an_apps_own_schema_of_that_name_is_not_replaced() -> None:
    """Its success answers are described by it, and they have to stay right."""
    router = APIRouter()

    @router.get("/")
    def one() -> TerpErrorAnswer:
        return TerpErrorAnswer(amount=1)

    document = create_app([ModuleSpec(name="own", router=router, policy=Policy.default())]).openapi()
    assert document["components"]["schemas"]["TerpErrorAnswer"]["properties"].keys() == {"amount"}


def test_everything_else_in_the_document_is_what_fastapi_writes() -> None:
    app = _app()
    document = app.openapi()
    assert _ADDED_SCHEMAS <= document["components"]["schemas"].keys()
    assert json.dumps(_without_the_error_answers(document)) == json.dumps(_as_fastapi_writes_it(app))


# --------------------------------------------------------------------------- #
# What the app answers
# --------------------------------------------------------------------------- #
def _assert_named(document: dict[str, Any], operation: dict[str, Any], answer: Any) -> None:
    """*answer* is valid against the schema a reader of *document* finds for its status."""
    answers, status = operation["responses"], answer.status_code
    named = _schema(answers.get(str(status), answers.get("default")))
    assert named is not None, f"the document names no schema for a {status} of this operation"
    schema = {**named, "components": document["components"]}
    assert [wrong.message for wrong in Draft202012Validator(schema).iter_errors(answer.json())] == []


_JSON = {"content-type": "application/json", "x-caller": "admin"}


@pytest.mark.parametrize(
    ("status", "code", "method", "path", "headers", "body"),
    [
        (401, "authentication_required", "get", "/plain", {}, None),
        (403, "permission_denied", "post", "/with-body", {"x-caller": "viewer"}, b'{"amount": 1}'),
        (404, "not_found", "get", "/by-path/{number}", {"x-caller": "viewer"}, None),
        (409, "conflict", "delete", "/nothing", {"x-caller": "admin"}, None),
        (413, "request_too_large", "post", "/with-body", _JSON, b" " * 2_000),
        (422, None, "post", "/with-body", _JSON, b'{"amount": "much"}'),
        (422, None, "post", "/with-body", _JSON, b'{"amount": '),
        (422, None, "get", "/by-header", {"x-caller": "viewer", "x-number": "one"}, None),
        (422, "non_finite_number", "post", "/with-body", _JSON, b'{"amount": NaN}'),
        (422, "weak_thing", "post", "/with-body", _JSON, b'{"amount": -1}'),
        (500, "internal_error", "get", "/broken", {"x-caller": "viewer"}, None),
    ],
)
def test_a_real_error_answer_is_what_the_document_names(
    status: int, code: str | None, method: str, path: str, headers: dict[str, str], body: bytes | None
) -> None:
    app = _app()
    document = app.openapi()
    answer = TestClient(app, raise_server_exceptions=False).request(
        method, f"/api/v1/things{path.format(number=1)}", headers=headers, content=body
    )
    assert (answer.status_code, answer.json().get("code")) == (status, code)
    operation = document["paths"][f"/api/v1/things{path}"][method]
    _assert_named(document, operation, answer)


def test_a_refusal_for_too_many_requests_is_what_the_document_names() -> None:
    app = _app(requests=1)
    document = app.openapi()
    client = TestClient(app)
    client.get("/api/v1/things/plain")
    answer = client.get("/api/v1/things/plain")
    assert (answer.status_code, answer.json()["code"]) == (429, "rate_limited")
    operation = document["paths"]["/api/v1/things/plain"]["get"]
    _assert_named(document, operation, answer)


def test_the_schemas_have_the_keys_the_framework_writes() -> None:
    """One field more in an answer, or one less, and the document has to say so."""
    schemas = _app().openapi()["components"]["schemas"]
    assert _ADDED_SCHEMAS <= schemas.keys()
    plain = ErrorDetail(code="too_low", loc="amount", msg="Below 0.")
    reason = ErrorDetail(code="too_low", loc="amount", msg="Below 5.", limit=5)
    short = build_error_envelope(ConflictError(), request_id="1")
    long = build_error_envelope(ConflictError(details=[reason]), request_id="1")

    answer = schemas["TerpErrorAnswer"]
    assert answer["properties"].keys() == long.keys()
    assert set(answer["required"]) == short.keys()
    assert answer["properties"]["details"]["items"] == {"$ref": "#/components/schemas/TerpErrorReason"}
    assert schemas["TerpErrorReason"]["properties"].keys() == reason.as_dict().keys()
    assert set(schemas["TerpErrorReason"]["required"]) == plain.as_dict().keys()


# --------------------------------------------------------------------------- #
# One document
# --------------------------------------------------------------------------- #
def test_there_is_one_document_and_it_is_made_once() -> None:
    app = _app()
    document = app.openapi()
    assert app.openapi() is document
    served = TestClient(app).get("/openapi.json").json()
    assert served == document
    assert "default" in served["paths"]["/api/v1/things/plain"]["get"]["responses"]
    exported = openapi_document(app)
    for vocabulary in ("TerpPermission", "TerpRole"):
        exported["components"]["schemas"].pop(vocabulary, None)
    assert exported == served


def test_a_document_that_is_made_again_names_the_errors_again() -> None:
    """``terp_app`` drops the kept document for each test, and FastAPI drops one that is old."""
    app = _app()
    first = app.openapi()
    app.openapi_schema = None
    again = app.openapi()
    assert again is not first
    assert again == first
    assert _schema(again["paths"]["/api/v1/things/plain"]["get"]["responses"].get("default")) == _ERROR


def test_no_line_of_the_change_is_a_breaking_one(tmp_path: pathlib.Path) -> None:
    exported = export_openapi("app.main:app", out=tmp_path / "openapi.json", app_root=_EXAMPLE)
    after = json.loads(exported.read_text(encoding="utf-8"))
    lines = diff_contract(_without_the_error_answers(after), after)
    said = {change.render().split(": ", 1)[1] for change in lines}
    assert {"new error response default", "error response 422 changed"} <= said
    assert [change.render() for change in lines if change.breaking] == []
