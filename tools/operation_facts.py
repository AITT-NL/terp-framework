"""Read-only inspection of service-backed HTTP operations in a trusted checkout.

Run from the repository root with `uv run python tools/operation_facts.py apps/example`.
App import runs normal composition. No lifespan, request, database query or output
file is needed. The JSON is a review report. It grants no permissions and provides
no assurance about arbitrary Python, the business policy or safe presentation.
"""

from __future__ import annotations

import argparse
import ast
import inspect
import json
import re
import textwrap
from collections import Counter
from types import CodeType
from typing import get_type_hints
from uuid import UUID

from sqlalchemy import inspect as mapper

from terp.capabilities.tenancy import TenantScopedService
from terp.cli._appref import load_app, push_app_root
from terp.cli.rule_kinds import unhandled_kind
from terp.cli.rule_locks import locks_of
from terp.cli.scaffold import _router_py
from terp.core import (
    BaseService,
    BaseUpdateSchema,
    Page,
    PaginationDep,
    SessionDep,
    SoftDeleteMixin,
    WriteSessionDep,
    available_transitions,
    build_crud_router,
    declared_rules,
)
from terp.core._service_writes import _MANAGED_INPUT_COLUMNS
from terp.core.pagination import MAX_SKIP
from terp.core.routing import iter_declaring_routes

_ROLES = {
    ("GET", False): "list",
    ("POST", False): "create",
    ("GET", True): "get",
    ("PATCH", True): "update",
    ("DELETE", True): "delete",
}
_FACTORY = {
    code.co_name: code
    for code in build_crud_router.__code__.co_consts
    if isinstance(code, CodeType)
}
#: A row condition adds no fact, and a calculation only takes its output out of the inputs.
_KINDS = ("derived", "invariant", "locked_fields", "transitions")
_LOOKUP = ("get", "find", "base_query")
_WRITE = ("_dump", "_without_managed_columns", "_save")
_METHODS = {
    "list": ("list", "base_query", "_paginate"),
    "get": _LOOKUP,
    "create": ("create", *_WRITE),
    "update": ("update", *_LOOKUP, *_WRITE),
    "delete": ("delete", *_LOOKUP, "_remove", "_save"),
}


class Unsupported(ValueError):
    """The implementation cannot establish the claimed correspondence."""


def require(condition, reason):
    if not condition:
        raise Unsupported(reason)


def _body(function):
    source = textwrap.dedent(inspect.getsource(function))
    return ast.dump(ast.Module(body=ast.parse(source).body[0].body, type_ignores=[]))


def _stock(endpoint, role, read, path_key):
    # Compare complete statements, including argument forwarding and the count.
    # A consistently renamed path parameter is harmless.
    source = _router_py("Row", "rows", "app", registered=False)
    template = next(
        node
        for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name.startswith(role + "_")
    )
    for name in ast.walk(template):
        if isinstance(name, ast.Name):
            if name.id == "RowRead":
                name.id = read.__name__
            if name.id == "item_id":
                name.id = path_key
    expected = ast.dump(ast.Module(body=template.body, type_ignores=[]))
    symbols = inspect.getclosurevars(endpoint).globals
    require(_body(endpoint) == expected, "Handler differs from the scaffold")
    require(
        role == "delete" or symbols.get(read.__name__) is read,
        "Different response projection",
    )
    require(role != "list" or symbols.get("Page") is Page, "Different page builder")
    return symbols.get("_service"), None


def _factory(endpoint, role, read):
    name = "list_items" if role == "list" else role + "_item"
    require(endpoint.__code__ is _FACTORY[name], "Unrecognized factory endpoint")
    closure = inspect.getclosurevars(endpoint).nonlocals
    service = closure["service"]
    require(service.model is endpoint.__terp_crud_model__, "Different factory model")
    if role == "delete":
        return service, None
    project_row = closure["read"]
    require(project_row.__code__ is _FACTORY["read"], "Different factory reader")
    values = inspect.getclosurevars(project_row).nonlocals
    require(values["read_schema"] is read, "Different factory response")
    return service, values["project"]


def _verify_service(service, spec, role):
    require(
        isinstance(service, BaseService)
        and (not spec.services or type(service) in spec.services),
        "Service does not match the module",
    )
    for name in _METHODS[role]:
        actual = getattr(service, name)
        expected = getattr(BaseService, name)
        if name == "create" and isinstance(service, TenantScopedService):
            expected = TenantScopedService.create
        require(
            getattr(actual, "__func__", actual) is expected
            and getattr(actual, "__self__", service) is service,
            f"Service overrides {name}",
        )
    require(
        [column.key for column in mapper(service.model).primary_key] == ["id"],
        "Expected one primary key named id",
    )


def _hints(project, read, flows):
    # Recognize just a direct copy plus the standard status hint. Preserve a
    # confirmation even here because a custom projector owns the response.
    expected = ast.parse(
        f"view = {read.__name__}.model_validate(row)\n"
        "view.available_transitions = available_transitions(session, row)\n"
        "return view"
    )
    symbols = inspect.getclosurevars(project).globals
    require(
        _body(project) == ast.dump(expected)
        and list(inspect.signature(project).parameters) == ["session", "row"]
        and symbols.get(read.__name__) is read
        and symbols.get("available_transitions") is available_transitions
        and "available_transitions" in read.model_fields
        and len(flows) == 1
        and flows[0]["body"]["column"] == "status",
        "Custom projection has no recognized transition mapping",
    )
    return "available_transitions"


def _plain_fields(schema):
    # A custom validator or serializer may change the meaning of an otherwise
    # identical field. Do not claim a mechanically verified wire correspondence.
    handlers = schema.__pydantic_decorators__
    require(
        not any(
            (
                handlers.validators,
                handlers.root_validators,
                handlers.field_validators,
                handlers.model_validators,
                handlers.field_serializers,
                handlers.model_serializers,
                handlers.computed_fields,
            )
        ),
        "Custom DTO processing",
    )


def _inputs(role, payload, read, model, records, flows, hints):
    _plain_fields(payload)
    fields = payload.model_fields
    require(
        payload.model_config.get("extra") != "allow",
        "Open write schema",
    )
    outputs = {key for record in records for key in record["writes"]}
    states = {flow["body"]["column"] for flow in flows}
    facts = {}
    if role == "update":
        require(
            issubclass(payload, BaseUpdateSchema)
            and "version" in read.model_fields
            and read.model_fields["version"].annotation is int
            and fields["version"].annotation is int
            and fields["version"].is_required(),
            "Missing required version correspondence",
        )
        facts["version"] = "version"
        if flows:
            require(
                len(flows) == 1
                and states <= fields.keys()
                and states <= read.model_fields.keys(),
                "Ambiguous transition input",
            )
            facts["transition"] = {
                "rule": flows[0]["id"],
                "column": next(iter(states)),
                "hints": hints,
                "revision": flows[0]["contentHash"],
            }
        # A change to these inputs is refused in another state, and beside a move of the column.
        if locks := locks_of(records):
            facts["locks"] = [
                {
                    "rule": lock["id"],
                    "column": lock["body"]["state"],
                    "editableIn": lock["body"]["editableIn"],
                    "inputs": sorted(fields.keys() & lock["body"]["fields"]),
                    "revision": lock["contentHash"],
                }
                for lock in locks
            ]
    ordinary = []
    for key, field in fields.items():
        require(
            field.validation_alias in (None, key)
            and field.serialization_alias in (None, key),
            f"Aliased input {key}",
        )
        if key == "version" and role == "update":
            continue
        require(
            key in mapper(model).columns
            and key not in _MANAGED_INPUT_COLUMNS | outputs,
            f"Unmapped, managed or derived input {key}",
        )
        if key not in states:
            ordinary.append(key)
    facts["wireInputs"] = sorted(fields)
    facts["inputs"] = sorted(ordinary)
    facts["required"] = sorted(key for key in ordinary if fields[key].is_required())
    facts["stateInputs"] = sorted(states & fields.keys())
    return facts


def _inspect(route, spec, operation):
    endpoint = route.endpoint
    (method,) = route.methods
    keys = re.findall(r"{([^}]+)}", route.path_format)
    role = _ROLES[method, bool(keys)]
    require(len(keys) <= 1, "Multiple path keys")
    key = keys[0] if keys else None
    annotations = get_type_hints(endpoint, include_extras=True)
    params = {
        "session": WriteSessionDep if role in ("create", "update") else SessionDep
    }
    if key:
        params[key] = UUID
    if role == "list":
        params["pagination"] = PaginationDep
    if role in ("create", "update"):
        require(
            route.body_field.field_info.annotation is annotations["payload"],
            "Embedded request body",
        )
        params["payload"] = annotations["payload"]
    require(
        set(inspect.signature(endpoint).parameters) == params.keys()
        and all(annotations.get(k) == v for k, v in params.items()),
        "Custom parameters or dependencies",
    )
    status = {"create": 201, "delete": 204}.get(role, 200)
    require(
        (route.status_code or 200) == status and str(status) in operation["responses"],
        "Unexpected response status",
    )
    read = route.response_model
    if role == "list":
        (read,) = read.__pydantic_generic_metadata__["args"]
        require(route.response_model is Page[read], "Different page type")
    if role != "delete":
        _plain_fields(read)
        require(
            annotations["return"] is route.response_model,
            "Response annotation mismatch",
        )
        require(
            read.model_fields["id"].annotation is UUID
            and route.response_model_exclude is None
            and route.response_model_include is None
            and all(
                field.serialization_alias in (None, name)
                for name, field in read.model_fields.items()
            ),
            "Ambiguous response key or fields",
        )
    factory = hasattr(endpoint, "__terp_crud_model__")
    if factory:
        require(not key or key == "item_id", "Unexpected factory path parameter")
        service, project = _factory(endpoint, role, read)
    else:
        service, project = _stock(endpoint, role, read, key)
    _verify_service(service, spec, role)
    model = service.model
    records = declared_rules(model)
    for record in records:
        if record["kind"] not in _KINDS:
            raise unhandled_kind(record, "The operation report")
    flows = [r for r in records if r["kind"] == "transitions"]
    facts = {"role": role, "source": "factory" if factory else "scaffold", "key": "id"}
    decisions = []
    hints = None
    if project is not None:
        hints = _hints(project, read, flows)
        decisions.append("Confirm the custom response and transition hints")
    if key:
        facts["pathKey"] = key
    if role == "list":
        query = {
            p["name"]: p["schema"]
            for p in operation["parameters"]
            if p["in"] == "query"
        }
        require(
            query.keys() == {"skip", "limit"}, "Additional paging or filter parameters"
        )
        facts.update(
            paging="offsetExact",
            sort=[],
            skipMax=MAX_SKIP,
            limit={k: query["limit"][k] for k in ("minimum", "maximum", "default")},
        )
    if role in ("create", "update"):
        facts.update(
            _inputs(role, params["payload"], read, model, records, flows, hints)
        )
        decisions.append(f"Select ordinary {role} inputs")
    if role == "delete":
        facts["delete"] = "soft" if issubclass(model, SoftDeleteMixin) else "hard"
    else:
        facts["responseFields"] = sorted(read.model_fields)
    return {
        "status": "needsConfirmation" if decisions else "fullyDerived",
        "facts": facts,
        "confirm": decisions,
    }


def report(app):
    """Join actual mounted methods to the service modules and wire operations."""
    owners = {}
    for spec in app.state.terp_module_specs:
        if spec.router is None:
            continue
        for route in iter_declaring_routes(spec.router.routes):
            if spec.services or hasattr(route.endpoint, "__terp_crud_model__"):
                owners.setdefault(route.endpoint, []).append(spec)
    paths = app.openapi()["paths"]
    wire_ids = Counter(
        item["operationId"]
        for path in paths.values()
        for item in path.values()
        if isinstance(item, dict) and "operationId" in item
    )
    routes = [
        r
        for outer in app.routes
        for r in (
            outer.effective_route_contexts()
            if hasattr(outer, "effective_route_contexts")
            else [outer]
        )
        if getattr(r, "endpoint", None) in owners and getattr(r, "methods", None)
    ]
    ids = Counter(r.unique_id for r in routes)
    rows = []
    for route in routes:
        specs = owners[route.endpoint]
        row = {
            "operation": route.unique_id,
            "module": specs[0].name,
            "path": route.path_format,
        }
        try:
            require(len(specs) == 1, "Ambiguous module ownership")
            require(
                ids[route.unique_id] == 1 and wire_ids[route.unique_id] <= 1,
                "Duplicate operation ID",
            )
            (method,) = route.methods
            operation = paths[route.path_format][method.lower()]
            require(
                operation["operationId"] == route.unique_id, "Ambiguous operation ID"
            )
            row["method"] = method
            row.update(_inspect(route, specs[0], operation))
        except (
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            OSError,
            SyntaxError,
            NameError,
            StopIteration,
        ) as error:
            row.update(status="unsupported", reason=str(error))
        rows.append(row)
    counts = Counter(row["status"] for row in rows)
    return {
        "scope": "Service modules and CRUD routers. Only the binding facts are classified.",
        "authorDecisions": [
            "Suitability of the public row key",
            "Display fields and formats",
            "Which actions to expose, including deletion",
        ],
        "counts": {
            key: counts[key]
            for key in ("fullyDerived", "needsConfirmation", "unsupported")
        },
        "operations": sorted(rows, key=lambda row: row["operation"]),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root")
    parser.add_argument("--app", default="app.main:app")
    args = parser.parse_args()
    push_app_root(args.root)
    print(json.dumps(report(load_app(args.app)), indent=2, sort_keys=True))
