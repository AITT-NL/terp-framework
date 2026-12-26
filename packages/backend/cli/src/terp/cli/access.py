"""``terp inspect access`` — the Access Graph: one view of who can reach what.

The effective permission story has three layers, and each already has a typed,
enforced source of truth:

1. **Module access** — ``ModuleSpec.policy`` (deny-by-default; ``Policy.public``
   is the justified exception).
2. **Endpoint access** — the policy's read/write requirement applied per HTTP
   method by the kernel guard, plus any route-level
   ``require_permission(...)`` dependency the access capability contributes.
3. **Data visibility / object authority** — each table's declared ``RowAccess``
   and its model traits (``SoftDeleteMixin``, ``OwnedMixin``,
   ``TenantScopedMixin``, ``ActorStampedMixin``) honored centrally by the kernel
   and ``BaseService``, plus the registered scope / object-authz predicates
   (ADR 0017 / 0029 / 0238).

This module *projects* those sources into one structured report — JSON-first so
external tooling can visualize the full access graph without
importing ``terp.*`` — plus a human-readable text rendering. It is a **view,
never a second source of truth** (ADR 0011): nothing here configures anything.

Data-layer visibility requires the module to declare its services on the spec
(``ModuleSpec(services=(JournalService,))``). A module with a router but no
declared services is reported with an explicit warning ("data access not
visualizable"), fail-visible rather than silently incomplete.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from fastapi import FastAPI
from fastapi.routing import APIRoute
from starlette.routing import Mount, Route

from terp.cli.service_lists import append_only_json, list_json, list_lines
from terp.core import (
    ActorStampedMixin,
    ControlPlane,
    ModuleSpec,
    OwnedMixin,
    SoftDeleteMixin,
)
from terp.core._unlisted_tables import UnlistedTable, unlisted_tables
from terp.core.authz import build_access_model
from terp.core.authz_surface import (
    API_PREFIX,
    render_authz_surface,
    served_routes,
    unplaced_routes,
)
from terp.core.object_authz import registered_object_authz_predicates
from terp.core.row_access import (
    OWNER,
    OWNER_WRITES,
    declared_row_access,
    effective_row_access,
)
from terp.core.scoping import registered_scope_predicates


def _mro_names(model: type) -> set[str]:
    return {klass.__name__ for klass in model.__mro__}


def _model_json(service: type) -> dict[str, object] | None:
    """The data layer: one declared service's model, its enforced traits and its list.

    Core traits are detected by ``issubclass``; the tenancy trait by MRO class
    name so this stays capability-agnostic (the CLI never imports
    ``terp.capabilities.tenancy``).
    """
    model = getattr(service, "model", None)
    if not isinstance(model, type):
        return None
    tenant_scoped = "TenantScopedMixin" in _mro_names(model)
    soft_delete = issubclass(model, SoftDeleteMixin)
    owned = issubclass(model, OwnedMixin)
    access = effective_row_access(model)
    read_scope: list[str] = []
    if soft_delete:
        read_scope.append("soft-delete")
    if tenant_scoped:
        read_scope.append("tenant")
    if access is not None and access.kind == OWNER:
        # The kernel's own read filter (ADR 0238): a caller reads only the rows it owns,
        # unless its role ranks at or above the declared `seen_by`.
        read_scope.append(
            "owner" if access.seen_by is None else f"owner (all rows from {access.seen_by.name})"
        )
    write_authority: list[str] = []
    if owned:
        write_authority.append("owner")
    if tenant_scoped:
        write_authority.append("tenant-context")
    return {
        "model": model.__name__,
        "table": getattr(model, "__tablename__", None),
        "service": service.__name__,
        "traits": {
            "soft_delete": soft_delete,
            "owned": owned,
            "tenant_scoped": tenant_scoped,
            "actor_stamped": issubclass(model, ActorStampedMixin),
        },
        "read_scope": read_scope,
        "write_authority": write_authority,
        "list": list_json(service),
        "append_only": append_only_json(service),
    }


def _module_warnings(spec: ModuleSpec, unlisted: Sequence[UnlistedTable]) -> list[str]:
    """Honest gaps the Studio must not paper over (fail-visible, never silent)."""
    warnings: list[str] = []
    if spec.policy is None:
        warnings.append(
            "no Policy declared — create_app refuses to mount this module (deny-by-default)"
        )
    if spec.router is not None and not spec.services:
        warnings.append(
            "data access not visualizable: ModuleSpec declares no services — "
            "declare services=(YourService, ...) so the data layer appears here"
        )
    for service in spec.services:
        model = getattr(service, "model", None)
        if not (isinstance(model, type) and hasattr(model, "__table__")):
            continue
        declared = declared_row_access(model)
        if declared is None:
            warnings.append(
                f"{model.__name__}: declares no row access — create_app refuses to mount this "
                "module until the table says who sees and changes its rows (terp guide ownership)"
            )
        elif declared.kind == OWNER_WRITES:
            warnings.append(
                f"{model.__name__}: RowAccess.owner_writes — OwnedMixin gates writes only; every "
                "caller the policy admits reads every row unless a registered scope predicate "
                "narrows them"
            )
    warnings.extend(f"{table}. Its rows are not in this report" for table in unlisted)
    return warnings


def build_access_graph(
    plane: ControlPlane,
    specs: Sequence[ModuleSpec],
    *,
    kernel_routes: Sequence[dict[str, object]] = (),
    omitted_routes: Sequence[dict[str, object]] = (),
    undeclared_subscribers: Sequence[dict[str, object]] = (),
    tenants: bool = False,
) -> dict[str, object]:
    """The Access Graph as plain data: roles -> modules -> endpoints -> data traits.

    The stable contract ``terp inspect access --format json`` emits for any consumer
    and other external tooling. App-wide registered predicates are reported by
    (qualified) name so a custom row-visibility or object-authz policy is
    *visible* in the graph even though its logic lives in code.

    ``kernel_routes`` (unauthenticated framework routes, e.g. health) and
    ``omitted_routes`` (mounted routes the graph does not cover — a leak alarm)
    are supplied by :func:`build_access_graph_for_app`, which reconciles the graph
    against the composed app; both are empty for a hand-passed module list.
    """
    # Hand-passed modules do not go through create_app. A composed app can
    # also have imported more services since startup.
    unlisted = unlisted_tables(specs)
    if missing := [str(table) for table in unlisted if not table.kept_out]:
        raise ValueError("\n".join(missing))
    model = build_access_model(plane, specs, tenants=tenants)
    by_name = {spec.name: spec for spec in specs}
    for module in model["modules"]:
        # The two fields only an audit wants, merged onto the shared projection rather than
        # computed by a second one: a module's declared services and the honest gaps that
        # follow from them. `build_access_model` deliberately does not know about either.
        spec = by_name[module["name"]]
        models = [
            entry
            for entry in (_model_json(service) for service in spec.services)
            if entry is not None
        ]
        module["models"] = models
        module["warnings"] = _module_warnings(
            spec, [table for table in unlisted if table.module == spec.name]
        )
    return {
        **model,
        "scope_predicates": [
            f"{predicate.__module__}.{predicate.__qualname__}"
            for predicate in registered_scope_predicates()
        ],
        "object_authz_predicates": [
            f"{predicate.__module__}.{predicate.__qualname__}"
            for predicate in registered_object_authz_predicates()
        ],
        "kernel_routes": list(kernel_routes),
        "omitted_routes": list(omitted_routes),
        "undeclared_subscribers": list(undeclared_subscribers),
    }


def _undeclared_subscriber_alarms(specs: Sequence[ModuleSpec]) -> list[dict[str, object]]:
    """Registered event handlers no module declares subscribing to (drift alarm).

    The eventbus registry holds the ACTUAL handlers; ``ModuleSpec.subscribes`` is the
    declared contract the control-plane view shows. A handler for an event nobody
    declares is executable code reacting to events invisibly — alarmed, never dropped.
    Lazy: an app without the eventbus capability has no registry (empty alarms).
    """
    try:
        from terp.capabilities.eventbus.registry import registered_handlers
    except ImportError:  # pragma: no cover - eventbus not installed
        return []
    declared = {
        event.name for spec in specs for event in spec.subscribes
    }
    return [
        {
            "event": name,
            "handlers": [
                f"{handler.__module__}.{handler.__qualname__}" for handler in handlers
            ],
            "detail": "registered handler(s) for an event NO module declares "
            "subscribing to (ModuleSpec.subscribes) -- invisible drift",
        }
        for name, handlers in sorted(registered_handlers().items())
        if name not in declared
    ]


def _schema_hidden_routes(app: FastAPI) -> list[dict[str, object]]:
    """Reachable top-level routes that are no API route — still reported.

    FastAPI's own docs/schema endpoints (``/openapi.json`` / ``/docs`` / ``/redoc``,
    plain starlette ``Route``s with ``include_in_schema=False``) and any ``app.mount()``
    sub-application are reachable surface: a complete permission audit must show them,
    so they join ``kernel_routes`` instead of hiding outside the OpenAPI ground truth.
    """
    hidden: list[dict[str, object]] = []
    for route in app.routes:
        if isinstance(route, APIRoute):
            continue  # an API route: listed by served_routes, in the schema or not
        if isinstance(route, Mount):
            hidden.append(
                {
                    "path": f"{route.path}/*",
                    "methods": ["*"],
                    "note": "mounted sub-application — its own routes are not "
                    "policy-guarded by any ModuleSpec",
                }
            )
        elif isinstance(route, Route) and not route.include_in_schema:
            hidden.append(
                {
                    "path": route.path,
                    "methods": sorted(route.methods or ()),
                    "note": "framework route outside the OpenAPI schema (docs/schema)",
                }
            )
    return hidden


def build_access_graph_for_app(app: FastAPI) -> dict[str, object]:
    """The access graph for a fully composed app — the WHOLE guarded surface.

    ``create_app`` records the specs it mounted (client modules AND every discovered
    capability router) and its control plane on ``app.state``; this reads them back so
    the graph covers routes a hand-passed ``--module`` list would miss. It then
    reconciles the graph against the composed route table (the ground truth, which holds
    a route the OpenAPI document was told to leave out): every served
    ``/api/v1`` method must map to a module endpoint — any that does not is reported
    under ``omitted_routes`` (fail-visible, so a mounted route can never hide) — and the
    served routes outside ``/api/v1`` (the unauthenticated kernel health routes), the
    schema-hidden framework routes (``/docs`` / ``/openapi.json`` / ``/redoc``), and any
    ``app.mount()`` sub-application are listed under ``kernel_routes``.
    """
    specs = getattr(app.state, "terp_module_specs", None)
    plane = getattr(app.state, "terp_control_plane", None)
    if specs is None or plane is None:
        raise ValueError(
            "app was not composed by terp.core.create_app (no access-graph state on "
            "app.state) — pass a terp app factory, e.g. --app app.main:build"
        )
    served = served_routes(app)
    kernel_routes: list[dict[str, object]] = [
        {
            "path": path,
            "methods": sorted(methods),
            # ADR 0102 §5.4: kernel routes (health and friends) declare no operation
            # either, for the same reason they carry no module policy — they are
            # kernel-owned, identical in every app, and read by infrastructure
            # (a load balancer's liveness probe), not by a person navigating the
            # Studio's permission viewer. This is the explicit exemption the
            # decision calls for, not a silent gap: it is this same note, and it
            # already keeps kernel routes in their own reported category rather
            # than folding them into "undeclared".
            "note": "unauthenticated kernel route (no module policy, no operation)",
        }
        for path, methods in sorted(served.items())
        if not path.startswith(API_PREFIX)
    ]
    kernel_routes.extend(_schema_hidden_routes(app))
    graph = build_access_graph(
        plane,
        specs,
        kernel_routes=kernel_routes,
        undeclared_subscribers=_undeclared_subscriber_alarms(specs),
        tenants=getattr(app.state, "terp_tenancy", None) is not None,
    )
    # Every served ``/api/v1`` method must map to a module endpoint; one that does not is
    # a route the record cannot hold, which the surface check and the app's own startup
    # check both refuse (:func:`terp.core.authz_surface.unplaced_routes`).
    modules: list = graph["modules"]  # type: ignore[assignment]
    graph["omitted_routes"] = unplaced_routes(served, modules)
    return graph


def _who_holds(permission: dict) -> str:
    """In a few words who gets in: by role, by a grant, or both (ADR 0283)."""
    held, floor = permission.get("held_from"), permission.get("min_role")
    if held is None:
        return f"{floor}+ with a grant"
    return f"{held}+" if floor in (None, held) else f"{held}+, or {floor}+ with a grant"


def _render_access_text(graph: dict[str, object]) -> str:
    lines = ["Access graph", "", "Roles"]
    for role in graph["roles"]:  # type: ignore[index, union-attr]
        lines.append(f"  {role['name']} ({role['rank']})")
    lines.append("")
    lines.append("Permissions")
    permissions = graph["permissions"]  # type: ignore[index]
    if not permissions:
        lines.append("  <none declared>")
    for permission in permissions:  # type: ignore[union-attr]
        label = f"  {permission['label']}" if permission.get("label") else ""
        lines.append(f"  {permission['name']}  {_who_holds(permission)}{label}")
    lines += ["", "What the framework's own screens and routes ask for"]
    lines += [
        f"  {asked['name']}  {_who_holds(asked)}  {asked['label']}"
        f"{'' if asked['assigned'] else '  (by default)'}"
        for asked in graph.get("platform", ())  # type: ignore[union-attr]
    ]
    for module in graph["modules"]:  # type: ignore[index, union-attr]
        lines.append("")
        prefix = module["prefix"] or "<no router>"
        lines.append(f"Module {module['name']}  ({prefix})")
        policy = module["policy"]
        if policy is None:
            lines.append("  policy <missing> (boot refuses this module)")
        elif policy["public"]:
            lines.append(f"  policy public ({policy['public_reason']})")
        else:
            lines.append(f"  policy read={policy['read']}  write={policy['write']}")
        for endpoint in module["endpoints"]:
            extra = (
                f"  +permissions: {', '.join(endpoint['extra_permissions'])}"
                if endpoint["extra_permissions"]
                else ""
            )
            # What the route DOES, where it says so, in the column the method-derived
            # read/write field used to occupy — a field that only ever repeated the
            # methods printed beside it.
            operation = endpoint["operation"]
            does = f"  {operation['label']}" if operation else ""
            lines.append(
                f"  {','.join(endpoint['methods']):8} {endpoint['path']:40} "
                f"{endpoint['requirement']}{extra}{does}"
            )
        access = module.get("access")
        if access is not None:
            if access["platform_reason"]:
                lines.append(f"  access platform-only ({access['platform_reason']})")
            elif access["assignable"]:
                lines.append(f"  access assignable as {access['label']!r}")
        if (tenancy := module.get("tenancy")) is not None:
            lines.append(
                "  tenants each has its own: a role in the tenant counts here"
                if tenancy["per_tenant"]
                else f"  tenants all share it: a role in a tenant does not count here ({tenancy['reason']})"
            )
        claimed = module.get("permissions") or []
        if claimed:
            lines.append(f"  permissions {', '.join(claimed)}")
        for model in module["models"]:
            read_scope = ", ".join(model["read_scope"]) or "none"
            write_authority = ", ".join(model["write_authority"]) or "role tier only"
            lines.append(
                f"  data {model['model']} ({model['table']})  "
                f"read-scope: {read_scope}  write-authority: {write_authority}"
            )
            lines.extend(list_lines(model))
        for warning in module["warnings"]:
            lines.append(f"  ! {warning}")
    lines.append("")
    lines.append("Row-scope predicates (app-wide)")
    scope_predicates = graph["scope_predicates"]  # type: ignore[index]
    if not scope_predicates:
        lines.append("  <none registered>")
    for name in scope_predicates:  # type: ignore[union-attr]
        lines.append(f"  {name}")
    lines.append("Object-authz predicates (app-wide)")
    authz_predicates = graph["object_authz_predicates"]  # type: ignore[index]
    if not authz_predicates:
        lines.append("  <none registered>")
    for name in authz_predicates:  # type: ignore[union-attr]
        lines.append(f"  {name}")
    kernel_routes: list = graph.get("kernel_routes", [])  # type: ignore[assignment]
    if kernel_routes:
        lines.append("")
        lines.append("Kernel / unauthenticated routes")
        for route in kernel_routes:
            lines.append(f"  {','.join(route['methods']):8} {route['path']}")
    omitted: list = graph.get("omitted_routes", [])  # type: ignore[assignment]
    if omitted:
        lines.append("")
        lines.append("! OMITTED served routes — mounted but absent from the graph:")
        for route in omitted:
            lines.append(f"  {','.join(route['methods']):8} {route['path']}")
    undeclared: list = graph.get("undeclared_subscribers", [])  # type: ignore[assignment]
    if undeclared:
        lines.append("")
        lines.append("! UNDECLARED event subscribers — handlers no module declares:")
        for entry in undeclared:
            lines.append(f"  {entry['event']}: {', '.join(entry['handlers'])}")
    return "\n".join(lines)


def render_access_graph(graph: dict[str, object], fmt: str = "text") -> str:
    """Render a prebuilt access *graph* as ``text``, ``json`` or ``surface``.

    ``surface`` is the authority baseline the ``authz-surface`` verify check pins
    (:mod:`terp.core.authz_surface`): the same projection reduced to what is an
    authority claim, sorted at every level so the committed file is diffable.
    """
    if fmt == "surface":
        return render_authz_surface(graph)
    if fmt == "json":
        return json.dumps(graph, indent=2)
    return _render_access_text(graph)


def render_access(
    plane: ControlPlane, specs: Sequence[ModuleSpec], fmt: str = "text"
) -> str:
    """Render the access graph for *plane* + *specs* as ``text`` or ``json``."""
    return render_access_graph(build_access_graph(plane, specs), fmt)


__all__ = [
    "build_access_graph",
    "build_access_graph_for_app",
    "render_access",
    "render_access_graph",
]
