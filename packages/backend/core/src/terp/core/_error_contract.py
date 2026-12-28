"""What ``openapi.json`` says of an error answer (ADR 0278).

FastAPI writes the document and knows one error, its own 422. The errors of a Terp app have the
form :func:`~terp.core.errors.build_error_envelope` gives, so the document says that once for each
operation of a module, under ``default``. It names no status: any service may raise any of them,
and a list that is sometimes wrong is worse than none. So a route that answers with a redirect or a
second success status declares it in ``responses=``: the document cannot see it.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI

#: Where ``create_app`` mounts the modules. What is served outside it is left as it is.
_MODULES = "/api/v1/"
_REF = "#/components/schemas/"


def _json(description: str, schema: dict[str, Any]) -> dict[str, Any]:
    return {"description": description, "content": {"application/json": {"schema": schema}}}


def _text(title: str, description: str) -> dict[str, Any]:
    return {"type": "string", "title": title, "description": description}


def _error_schemas() -> dict[str, Any]:
    """The two forms of :mod:`terp.core.errors`, as the document describes them."""
    return {
        "TerpErrorAnswer": {
            "type": "object",
            "title": "TerpErrorAnswer",
            "description": "How the app answers a request that it refuses or that fails.",
            "required": ["code", "detail", "request_id"],
            "properties": {
                "code": _text("Code", "Which error this is. It is stable: let a program decide by it."),
                "detail": _text("Detail", "A sentence for a person. Its words can change."),
                "request_id": _text("Request Id", "Finds this request in the app's log."),
                "details": {
                    "type": "array",
                    "title": "Details",
                    "description": "Each reason, where the error has reasons of its own.",
                    "items": {"$ref": f"{_REF}TerpErrorReason"},
                },
            },
        },
        "TerpErrorReason": {
            "type": "object",
            "title": "TerpErrorReason",
            "description": "One reason for an error.",
            "required": ["code", "loc", "msg"],
            "properties": {
                "code": _text("Code", "Which reason this is. It is stable, as the error's code is."),
                "loc": _text("Loc", "The field it is about. Empty when it is about the whole request."),
                "msg": _text("Msg", "A sentence for a person. Its words can change."),
                "limit": {
                    "type": "integer",
                    "title": "Limit",
                    "description": "The number the reason is about, such as a least length, where it has one.",
                },
            },
        },
    }


def name_error_answers(document: dict[str, Any]) -> None:
    """Name the platform's error form in *document*, for each operation of a module.

    An answer the route declares itself stays as it wrote it. FastAPI's 422 is known by being
    exactly what FastAPI writes: it lists fields, and the platform's own 422 has the error form.
    """
    error = {"$ref": f"{_REF}TerpErrorAnswer"}
    field_list = {"$ref": f"{_REF}HTTPValidationError"}
    named = False
    for path, item in document["paths"].items():
        if not path.startswith(_MODULES):
            continue
        for operation in item.values():
            answers = operation["responses"]
            if answers.get("422") == _json("Validation Error", field_list):
                answers["422"] = _json("Validation Error", {"anyOf": [dict(field_list), dict(error)]})
                named = True
            if "default" not in answers:
                answers["default"] = _json("Any other answer is an error.", dict(error))
                named = True
    if named:
        schemas = document.setdefault("components", {}).setdefault("schemas", {})
        for name, schema in _error_schemas().items():
            schemas.setdefault(name, schema)


class _TerpApp(FastAPI):
    """The app ``create_app`` makes: FastAPI's, with a document that names the error answers."""

    def openapi(self) -> dict[str, Any]:
        """FastAPI's document, changed once each time FastAPI makes one."""
        kept = self.openapi_schema
        document = super().openapi()
        if document is not kept:
            name_error_answers(document)
        return document
