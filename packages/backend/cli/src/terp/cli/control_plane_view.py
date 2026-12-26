"""``terp inspect control-plane``: the authority map, as text, JSON or a Mermaid diagram.

A view of the control plane an app declares, never a second source of truth (ADR 0011).
With ``--app`` it reads the composed app: every module it mounts, and the limits of each path
from the layers ``create_app`` installed, so the document says what a request meets.
"""

from __future__ import annotations

import importlib
import json
import re
import sys
from collections.abc import Sequence
from typing import Any

from fastapi import FastAPI

from terp.cli._appref import load_app, push_app_root
from terp.cli._cors_view import cors_json, cors_label
from terp.core import BootError, ControlPlane, ModuleSpec, get_settings
from terp.core._request_rate import RateLimitMiddleware
from terp.core._request_size import RequestSizeLimitMiddleware

#: The plane a scaffolded app declares, read when neither ``--object`` nor ``--app`` is given.
_DECLARED = "control_plane:control_plane"


def add_control_plane_parser(inspect_subcommands: Any) -> None:
    parser = inspect_subcommands.add_parser(
        "control-plane",
        help="Roles, permissions and which module each one has authority over; with --app "
        "every module of the composed app and the limits of each path",
    )
    parser.add_argument(
        "--object",
        default=None,
        help="Dotted object to inspect (default: control_plane:control_plane)",
    )
    parser.add_argument(
        "--module",
        action="append",
        default=[],
        help="Dotted ModuleSpec to include (may be repeated)",
    )
    parser.add_argument(
        "--app",
        default=None,
        help="Composed FastAPI app or factory (e.g. app.main:build): read its control plane, "
        "every module it mounts and the limits of each path (without --object and --module)",
    )
    parser.add_argument(
        "--app-root",
        default=".",
        help="Directory placed first on sys.path so --app imports (default: .)",
    )
    parser.add_argument(
        "--format",
        choices=("text", "mermaid", "json"),
        default="text",
        help="Output format (default: text)",
    )


def _mermaid_id(prefix: str, name: str) -> str:
    """A Mermaid-safe node id (``prefix_`` + non-alphanumerics collapsed to ``_``)."""
    return f"{prefix}_{re.sub(r'[^0-9A-Za-z_]', '_', name)}"


def _load_control_plane(dotted: str) -> ControlPlane:
    module_name, _, attr = dotted.partition(":")
    module = importlib.import_module(module_name)
    candidate = getattr(module, attr or "control_plane")
    if not isinstance(candidate, ControlPlane):
        raise SystemExit(
            f"{dotted!r} did not resolve to a terp.core.ControlPlane instance"
        )
    return candidate


def _load_module_spec(dotted: str) -> ModuleSpec:
    module_name, _, attr = dotted.partition(":")
    module = importlib.import_module(module_name)
    candidate = getattr(module, attr or "module")
    if not isinstance(candidate, ModuleSpec):
        raise SystemExit(f"{dotted!r} did not resolve to a terp.core.ModuleSpec instance")
    return candidate


def _load_composed_app(dotted: str, app_root: str) -> FastAPI:
    """The app *dotted* names, or a sentence that says why there is none to read."""
    push_app_root(app_root)
    try:
        app = load_app(dotted)
    except BootError as exc:
        raise SystemExit(f"the app does not start: {exc}") from exc
    if getattr(app.state, "terp_module_specs", None) is None:
        raise SystemExit(
            f"{dotted!r} was not composed by terp.core.create_app; "
            "name the app's own factory, for example --app app.main:build"
        )
    return app


def inspect_control_plane(
    dotted: str | None = None,
    *,
    modules: Sequence[str] = (),
    app: str | None = None,
    app_root: str = ".",
    fmt: str = "text",
) -> str:
    """Return the authority map of a declared control plane, or of the composed *app*."""
    composed: FastAPI | None = None
    if app is None:
        plane = _load_control_plane(dotted or _DECLARED)
        specs = [_load_module_spec(module) for module in modules]
    elif dotted is not None or modules:
        raise SystemExit(
            "--app reads the control plane and every module from the composed app; "
            "leave out --module and --object"
        )
    else:
        composed = _load_composed_app(app, app_root)
        plane = composed.state.terp_control_plane
        specs = list(composed.state.terp_module_specs)
    specs = plane.resolved(specs)
    if fmt == "mermaid":
        return _render_mermaid(plane, specs)
    if fmt == "json":
        return _render_json(plane, specs, composed)
    return _render_text(plane, specs, composed)


def _installed_by_path(app: FastAPI, layer: type) -> dict[str, Any] | None:
    """The limits by path *layer* was installed with, or ``None`` when *app* has no such layer."""
    for installed in app.user_middleware:
        if installed.cls is layer:
            return dict(sorted((installed.kwargs.get("overrides") or {}).items()))
    return None


def _rate_limit_json(requests: int, window_seconds: int) -> dict[str, Any]:
    return {"enabled": requests > 0, "requests": requests, "window_seconds": window_seconds}


def _security_json(plane: ControlPlane, app: FastAPI | None) -> dict[str, Any]:
    """The security policy; with *app*, also the limits by path its layers were given."""
    security = plane.security
    general = security.rate_limit
    shown: dict[str, Any] = {
        "cors": cors_json(security.cors),
        "rate_limit": _rate_limit_json(general.requests, general.window_seconds),
        "max_request_bytes": security.max_request_bytes,
        "trusted_proxy_hops": security.trusted_proxy_hops,
        "request_id_header": security.request_id_header,
        # As sent outside `local`, where the line that asks for HTTPS is added.
        "headers": security.headers.as_headers(include_hsts=True),
        "expose_api_docs": security.expose_api_docs,
    }
    if app is not None:
        rates = _installed_by_path(app, RateLimitMiddleware)
        shown["rate_limit"]["by_path"] = (
            None
            if rates is None
            else {path: _rate_limit_json(*limit) for path, limit in rates.items()}
        )
        shown["max_request_bytes_by_path"] = _installed_by_path(app, RequestSizeLimitMiddleware)
    return shown


def _settings_json(app: FastAPI | None) -> dict[str, Any]:
    """What a caller meets of this process's settings, each picked by name, never dumped.

    A name is added here only after a look at whether every reader of the document may see
    its value: settings also hold keys and the address of the database.
    """
    current = get_settings()
    shown: dict[str, Any] = {
        "environment": current.ENVIRONMENT,
        "sessions": {
            "cookie": {
                "name": current.REFRESH_COOKIE_NAME,
                "path": current.REFRESH_COOKIE_PATH,
                "same_site": current.REFRESH_COOKIE_SAMESITE,
                "secure": current.refresh_cookie_secure,
            },
            "idle_seconds": current.REFRESH_TOKEN_TTL_SECONDS,
            "absolute_seconds": current.REFRESH_FAMILY_TTL_SECONDS,
            "reuse_grace_seconds": current.REFRESH_ROTATION_GRACE_SECONDS,
        },
        "pages": {
            "default": current.PAGINATION_DEFAULT_LIMIT,
            "max": current.PAGINATION_MAX_LIMIT,
        },
    }
    # Read only when the app loaded it: this command does not need the capability.
    files = sys.modules.get("terp.capabilities.files")
    if app is not None and files is not None:
        allowed = files.active_allowed_content_types()
        shown["files"] = {"allowed_content_types": None if allowed is None else list(allowed)}
    return shown


def _render_json(
    plane: ControlPlane, specs: Sequence[ModuleSpec], app: FastAPI | None = None
) -> str:
    """Render the authority map as JSON — the structured introspection seam for
    external tooling (e.g. Terp Studio) that must not import ``terp.*``."""
    payload = {
        "roles": [
            {"name": role.name, "rank": role.rank}
            for role in sorted(plane.permissions.roles, key=lambda item: item.rank)
        ],
        "permissions": [
            {
                "name": permission.name,
                "min_role": permission.min_role.name,
                "held_from": None if permission.held_from is None else permission.held_from.name,
            }
            for permission in sorted(plane.permissions.catalog, key=lambda item: item.name)
        ],
        "modules": [_module_json(spec) for spec in sorted(specs, key=lambda item: item.name)],
        "events": [
            {
                "name": event.name,
                "visibility": event.visibility.value,
                "payload_schema": event.payload_schema.__name__,
            }
            for event in sorted(plane.events.events, key=lambda item: item.name)
        ],
        "jobs": [
            {
                "name": job.name,
                "queue": job.queue,
                "visibility": job.visibility.value,
                "max_attempts": job.retry.max_attempts,
            }
            for job in sorted(plane.jobs.jobs, key=lambda item: item.name)
        ],
        # Platform policies: the rest of the ControlPlane aggregate. The redact
        # keys are substring markers (never secret values) and the denylist is
        # summarised as a count (its entries are noise, not policy shape).
        "audit": {
            "enabled": plane.audit.enabled,
            "disabled_reason": plane.audit.disabled_reason,
            "retention_days": plane.audit.retention_days,
            "redact_keys": list(plane.audit.redact_keys),
        },
        "passwords": {
            "min_length": plane.passwords.min_length,
            "min_character_classes": plane.passwords.min_character_classes,
            "denylist_size": len(plane.passwords.denylist),
            "relaxed_reason": plane.passwords.relaxed_reason,
        },
        "security": _security_json(plane, app),
        "schedules": [
            {
                "name": schedule.name,
                "cron": schedule.cron,
                "timezone": schedule.timezone,
                "job": schedule.job.name,
                "misfire": schedule.misfire.value,
            }
            for schedule in sorted(
                plane.schedules.schedules, key=lambda item: item.name
            )
        ],
        "job_system_actor": plane.job_system_actor_id is not None,
        **_settings_json(app),
    }
    return json.dumps(payload, indent=2)


def _module_json(spec: ModuleSpec) -> dict[str, object]:
    policy: dict[str, object] | None = None
    if spec.policy is not None:
        if spec.policy.is_public:
            policy = {"public": True, "public_reason": spec.policy.public_reason}
        else:
            policy = {
                "public": False,
                "read": spec.policy.read_requirement.label,
                "write": spec.policy.write_requirement.label,
            }
    return {
        "name": spec.name,
        "policy": policy,
        "requires": list(spec.requires),
        "emits": [event.name for event in spec.emits],
        "subscribes": [event.name for event in spec.subscribes],
        "jobs": [job.name for job in spec.jobs],
    }


def _render_text(
    plane: ControlPlane, specs: Sequence[ModuleSpec], app: FastAPI | None = None
) -> str:
    lines = ["Roles"]
    for role in sorted(plane.permissions.roles, key=lambda item: item.rank):
        lines.append(f"  {role.name} ({role.rank})")
    lines.append("")
    lines.append("Permissions")
    if not plane.permissions.catalog:
        lines.append("  <none declared>")
    for permission in sorted(plane.permissions.catalog, key=lambda item: item.name):
        held = f", {permission.held_from.name}+ without a grant" if permission.held_from else ""
        lines.append(f"  {permission.name}  {permission.min_role.name}+{held}")
    lines.append("")
    lines.append("Modules")
    if not specs:
        lines.append("  <none provided>")
    for spec in sorted(specs, key=lambda item: item.name):
        lines.append(f"  {spec.name}  {_policy_label(spec)}")
        if spec.requires:
            lines.append(f"    requires: {', '.join(sorted(spec.requires))}")
    lines.append("")
    lines.append("Audit")
    if plane.audit.enabled:
        retention = (
            f"{plane.audit.retention_days} days, older rows are removed"
            if plane.audit.retention_days is not None
            else "unlimited"
        )
        lines.append(
            f"  enabled  retention={retention}  "
            f"redact_keys={len(plane.audit.redact_keys)}"
        )
    else:
        lines.append(f"  DISABLED ({plane.audit.disabled_reason})")
    lines.append("")
    lines.append("Passwords")
    password_line = (
        f"  min_length={plane.passwords.min_length}  "
        f"min_character_classes={plane.passwords.min_character_classes}  "
        f"denylist={len(plane.passwords.denylist)} entries"
    )
    if plane.passwords.relaxed_reason is not None:
        password_line += f"  RELAXED ({plane.passwords.relaxed_reason})"
    lines.append(password_line)
    lines.append("")
    lines.append("Security")
    lines.append(f"  cors {cors_label(plane.security.cors)}")
    lines.extend(_security_lines(_security_json(plane, app)))
    lines.append("")
    lines.append("Schedules")
    if not plane.schedules.schedules:
        lines.append("  <none declared>")
    for schedule in sorted(plane.schedules.schedules, key=lambda item: item.name):
        lines.append(
            f"  {schedule.name}  {schedule.cron} {schedule.timezone}  -> {schedule.job.name}  "
            f"misfire={schedule.misfire.value}"
        )
    lines.append("")
    lines.extend(_settings_lines(_settings_json(app)))
    return "\n".join(lines)


def _rate_label(limit: dict[str, Any]) -> str:
    return f"{limit['requests']}/{limit['window_seconds']}s" if limit["enabled"] else "DISABLED"


def _security_lines(security: dict[str, Any]) -> list[str]:
    rate_limit = security["rate_limit"]
    lines = [f"  rate_limit {_rate_label(rate_limit)}"]
    for path, limit in (rate_limit.get("by_path") or {}).items():
        lines.append(f"    {path} {_rate_label(limit)}")
    lines.append(
        f"  max_request_bytes={security['max_request_bytes']}  "
        f"trusted_proxy_hops={security['trusted_proxy_hops']}"
    )
    for path, size in (security.get("max_request_bytes_by_path") or {}).items():
        lines.append(f"    {path} {size} bytes")
    if "max_request_bytes_by_path" not in security:
        lines.append("  a module may have limits of its own: --app app.main:build shows them")
    lines.append("  headers, outside local")
    lines.extend(f"    {name}: {value}" for name, value in security["headers"].items())
    docs = "served" if security["expose_api_docs"] else "not served"
    lines.append(f"  API docs in production: {docs}")
    return lines


def _settings_lines(settings: dict[str, Any]) -> list[str]:
    sessions, pages = settings["sessions"], settings["pages"]
    cookie = sessions["cookie"]
    lines = [
        f"Settings, as this process runs, in environment {settings['environment']}",
        f"  refresh cookie {cookie['name']}  path={cookie['path']}  "
        f"same_site={cookie['same_site']}  secure={cookie['secure']}",
        f"  a session ends after {sessions['idle_seconds']}s without use and "
        f"{sessions['absolute_seconds']}s in any case; "
        f"a refresh token just replaced is accepted {sessions['reuse_grace_seconds']}s longer",
        f"  a page holds {pages['default']} rows, at most {pages['max']}",
    ]
    if "files" in settings:
        allowed = settings["files"]["allowed_content_types"]
        lines.append(f"  an upload may be: {'every type' if allowed is None else ', '.join(allowed)}")
    return lines


def _policy_label(spec: ModuleSpec) -> str:
    if spec.policy is None:
        return "policy=<missing>"
    if spec.policy.is_public:
        return f"public ({spec.policy.public_reason})"
    return (
        f"read={spec.policy.read_requirement.label}  "
        f"write={spec.policy.write_requirement.label}"
    )


def _render_mermaid(plane: ControlPlane, specs: Sequence[ModuleSpec]) -> str:
    """Render the authority map as a Mermaid ``flowchart`` for visualization.

    Node ids are sanitized to ``[0-9A-Za-z_]`` and every label is quoted, so
    permission names containing ``.`` / ``:`` (e.g. ``billing.read``) stay valid
    Mermaid rather than breaking the diagram.
    """
    lines = ["flowchart LR"]
    ladder = sorted(plane.permissions.roles, key=lambda item: item.rank)
    lines.append("  subgraph Roles")
    for lower, higher in zip(ladder, ladder[1:]):
        lines.append(
            f'    {_mermaid_id("role", lower.name)}["{lower.name}"]'
            f' --> {_mermaid_id("role", higher.name)}["{higher.name}"]'
        )
    if len(ladder) == 1:
        only = ladder[0]
        lines.append(f'    {_mermaid_id("role", only.name)}["{only.name}"]')
    lines.append("  end")
    for spec in sorted(specs, key=lambda item: item.name):
        module_id = _mermaid_id("module", spec.name)
        lines.append(f'  {module_id}(["{spec.name}"])')
        if spec.policy is not None and not spec.policy.is_public:
            for verb, requirement in (
                ("read", spec.policy.read_requirement),
                ("write", spec.policy.write_requirement),
            ):
                authz_id = _mermaid_id("authz", requirement.label)
                lines.append(
                    f'  {module_id} -- "{verb}:{requirement.name}" '
                    f'--> {authz_id}["{requirement.label}"]'
                )
    return "\n".join(lines)
