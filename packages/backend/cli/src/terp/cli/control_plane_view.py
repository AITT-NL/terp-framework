"""``terp inspect control-plane``: the authority map, as text, JSON or a Mermaid diagram.

A view of the control plane an app declares, never a second source of truth (ADR 0011).
"""

from __future__ import annotations

import importlib
import json
import re
from collections.abc import Sequence

from terp.cli._cors_view import cors_json, cors_label
from terp.core import ControlPlane, ModuleSpec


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


def inspect_control_plane(
    dotted: str = "control_plane:control_plane",
    *,
    modules: Sequence[str] = (),
    fmt: str = "text",
) -> str:
    """Return an authority map for *dotted* control plane (text or mermaid)."""
    plane = _load_control_plane(dotted)
    specs = [_load_module_spec(module) for module in modules]
    if fmt == "mermaid":
        return _render_mermaid(plane, specs)
    if fmt == "json":
        return _render_json(plane, specs)
    return _render_text(plane, specs)


def _render_json(plane: ControlPlane, specs: Sequence[ModuleSpec]) -> str:
    """Render the authority map as JSON — the structured introspection seam for
    external tooling (e.g. Terp Studio) that must not import ``terp.*``."""
    payload = {
        "roles": [
            {"name": role.name, "rank": role.rank}
            for role in sorted(plane.permissions.roles, key=lambda item: item.rank)
        ],
        "permissions": [
            {"name": permission.name, "min_role": permission.min_role.name}
            for permission in sorted(
                plane.permissions.permissions, key=lambda item: item.name
            )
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
        "security": {
            "cors": cors_json(plane.security.cors),
            "rate_limit": {
                "enabled": plane.security.rate_limit.enabled,
                "requests": plane.security.rate_limit.requests,
                "window_seconds": plane.security.rate_limit.window_seconds,
            },
            "max_request_bytes": plane.security.max_request_bytes,
            "trusted_proxy_hops": plane.security.trusted_proxy_hops,
            "request_id_header": plane.security.request_id_header,
        },
        "schedules": [
            {
                "name": schedule.name,
                "cron": schedule.cron,
                "job": schedule.job.name,
                "misfire": schedule.misfire.value,
            }
            for schedule in sorted(
                plane.schedules.schedules, key=lambda item: item.name
            )
        ],
        "job_system_actor": plane.job_system_actor_id is not None,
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


def _render_text(plane: ControlPlane, specs: Sequence[ModuleSpec]) -> str:
    lines = ["Roles"]
    for role in sorted(plane.permissions.roles, key=lambda item: item.rank):
        lines.append(f"  {role.name} ({role.rank})")
    lines.append("")
    lines.append("Permissions")
    if not plane.permissions.permissions:
        lines.append("  <none declared>")
    for permission in sorted(plane.permissions.permissions, key=lambda item: item.name):
        lines.append(f"  {permission.name}  {permission.min_role.name}+")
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
            f"{plane.audit.retention_days} days"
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
    rate_limit = plane.security.rate_limit
    lines.append(
        "  rate_limit "
        + (
            f"{rate_limit.requests}/{rate_limit.window_seconds}s"
            if rate_limit.enabled
            else "DISABLED"
        )
    )
    lines.append(
        f"  max_request_bytes={plane.security.max_request_bytes}  "
        f"trusted_proxy_hops={plane.security.trusted_proxy_hops}"
    )
    lines.append("")
    lines.append("Schedules")
    if not plane.schedules.schedules:
        lines.append("  <none declared>")
    for schedule in sorted(plane.schedules.schedules, key=lambda item: item.name):
        lines.append(
            f"  {schedule.name}  {schedule.cron}  -> {schedule.job.name}  "
            f"misfire={schedule.misfire.value}"
        )
    return "\n".join(lines)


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
