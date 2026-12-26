"""The caller, and the guard that decides about them.

``create_app`` (``terp.core.app``) puts one guard before every module's routes.
In an app with tenants the guard also finds out which tenant the request is about and what the
caller's role in it is (ADR 0284, :mod:`terp.core.tenants`).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Depends
from sqlmodel import Session
from starlette.requests import HTTPConnection

from terp.core._request_log import note_guard_decision
from terp.core.db import _guard_session
from terp.core.errors import AuthenticationError, PermissionDeniedError
from terp.core.module_spec import AccessDecision, Policy, decide
from terp.core.permissions import PermissionModel, Role, as_role
from terp.core.request_authorization import (
    _AUTHORIZATION_SCOPE_KEY,
    RequestAuthorization,
    admit,
    declared_rank_only,
    request_authorization,
    retain_authorization,
)
from terp.core.routing import MUTATING_METHODS, effective_policy, request_method
from terp.core.tenants import Tenancy, TenantAccess, chosen_tenant

# The seam the access capability fills so the guard can enforce a permission as a
# real per-subject grant: (session, subject_id, permission_name) -> holds it?
PermissionEnforcer = Callable[[Session, uuid.UUID, str], bool]

# The seam the access capability fills so a per-module role can raise a caller's authority
# inside one module (ADR 0121): (session, subject_id, module_name) -> the highest rank that
# subject holds in that module, over the expanded subject set, or 0 for none. Shaped like
# ``PermissionEnforcer`` and wired the same way, so the kernel never imports the capability.
ModuleRankResolver = Callable[[Session, uuid.UUID, str], int]


@dataclass(frozen=True)
class Principal:
    """The signed-in caller the guard checks.

    Identity + role only. ``role`` is a typed :class:`~terp.core.Role`; the legacy
    ``Roles`` enum is accepted and normalized, so a consumer can issue a principal
    bearing any role from its own permission model. *Authentication* (verifying
    credentials, issuing tokens) is the auth capability's job.

    ``kind`` records **what** the caller is — a person (``"user"``, the default) or a
    machine integration (``"service"``, ADR 0088). Authorization deliberately ignores
    it: a service account is checked against the same role rank and the same permission
    grants as anyone else, because a separate authorization path for machines is how
    machines end up with more authority than anyone intended. It is carried so audit
    and app code can *tell*, and so an app that genuinely must refuse one kind (a
    human-consent action, say) can say so explicitly instead of inferring it.
    """

    id: uuid.UUID
    role: Role
    kind: str = "user"

    def __post_init__(self) -> None:
        object.__setattr__(self, "role", as_role(self.role))


def get_principal(connection: HTTPConnection) -> Principal | None:
    """Auth seam: the caller the policy guard decided on, or ``None`` when nobody is signed in.

    The guard records what ``create_app``'s *principal_provider* answered, and this reads that
    record (ADR 0276). ``None`` where no guard ran. A test may override this dependency.
    """
    context = request_authorization(connection)
    return None if context is None else context.principal


# An attribute stamped on a principal provider that re-validates the token against the
# store every request (so a revoked / deactivated / re-issued token is rejected
# mid-session, ADR 0031). The marker mirrors the ``DurableAuditSink`` audit-sink marker
# (ADR 0007/0014): a capability stamps it, the kernel boot guard checks it, and neither
# imports the other.
_TOKEN_REVOCATION_ATTR = "__terp_enforces_token_revocation__"


def mark_token_revocation_provider(
    provider: Callable[..., Principal | None],
) -> Callable[..., Principal | None]:
    """Mark *provider* as enforcing token revocation, and return it.

    The auth capability stamps the provider that ``build_get_principal(token_validator=…)``
    returns. ``create_app(require_token_revocation=True)`` consults the marker and fails
    closed at boot when the configured provider lacks it — so an app that *declares* it
    needs prompt revocation can never silently ship the stateless, no-revocation provider.
    """
    setattr(provider, _TOKEN_REVOCATION_ATTR, True)
    return provider


def enforces_token_revocation(provider: Callable[..., Principal | None]) -> bool:
    """Return whether *provider* is a principal provider marked as revocation-enforcing."""
    return bool(getattr(provider, _TOKEN_REVOCATION_ATTR, False))


def build_guard(
    policy: Policy,
    principal_provider: Callable[..., Principal | None] = get_principal,
    permission_enforcer: PermissionEnforcer | None = None,
    permission_model: PermissionModel | None = None,
    module_name: str | None = None,
    module_rank_resolver: ModuleRankResolver | None = None,
    tenancy: Tenancy | None = None,
    per_tenant: bool = False,
) -> Callable[..., None]:
    """Build a FastAPI dependency enforcing *policy* (deny-by-default).

    *principal_provider* is the seam an auth capability fills (default: the
    kernel's unauthenticated ``get_principal``).

    A **role** requirement is enforced by rank. A **permission** requirement
    (``Policy(write=Permission(...))``) is enforced as a real per-subject grant:
    the caller must clear the permission's ``min_role`` rank floor **and** hold the
    named permission, checked through *permission_enforcer* (the seam the access
    capability fills — ``terp.capabilities.access.enforce_permission``). The
    permission name is therefore never silently degraded to "any role of that
    rank"; without an enforcer a permission requirement denies fail-closed (and
    ``create_app`` refuses to boot, so the misconfiguration is caught early).

    With *tenancy* the guard also finds the tenant the request is about (ADR 0284). In a
    *per_tenant* module that is a condition for getting in, and the caller's role in that tenant
    raises them there, as a role in the module does. In another module it only says which
    tenant's rows are read, and a caller without one is let through as before.
    """

    def role_inside(active: Session, subject: uuid.UUID, held: TenantAccess | None) -> int:
        """The highest rank *subject* has here beside their role in the app."""
        ranks = [0] if held is None or not per_tenant else [declared_rank_only(held.rank, permission_model)]
        if module_rank_resolver is not None and module_name is not None:
            ranks.append(declared_rank_only(module_rank_resolver(active, subject, module_name), permission_model))
        return max(ranks)

    def guard(
        connection: HTTPConnection,
        session: Session = Depends(_guard_session),
        principal: Principal | None = Depends(principal_provider),
    ) -> None:
        # Resolve the matched endpoint once. Both checks use this exact policy.
        scope = getattr(connection, "scope", None) or {}
        tenant, no_tenant = None, None
        if tenancy is not None and principal is not None:
            tenant, no_tenant = chosen_tenant(tenancy, session, principal.id, connection)

        def member(active: Session) -> TenantAccess | None:
            """What the store says now about the caller in this tenant."""
            if tenancy is None or tenant is None or principal is None or not per_tenant:
                return None
            return next(iter(tenancy.tenants_of(active, principal.id, only=tenant.id)), None)

        def in_this_module(active_session: Session, subject_id: uuid.UUID) -> int:
            """The same rank for a check of the route's own; the tenant is the caller's and no one else's."""
            own = principal is not None and subject_id == principal.id
            return role_inside(active_session, subject_id, member(active_session) if own else None)

        raised = (module_rank_resolver is not None and module_name is not None) or (
            tenancy is not None and per_tenant
        )
        context = RequestAuthorization(
            principal=principal,
            permission_model=permission_model,
            module_rank=in_this_module if raised else None,
            tenancy=tenancy,
            tenant=tenant,
            per_tenant=per_tenant,
        )
        scope[_AUTHORIZATION_SCOPE_KEY] = context
        declared = effective_policy(policy, getattr(scope.get("route"), "endpoint", None))
        applied = None if declared is None else declared.resolved(permission_model)
        method = request_method(connection)

        def evaluate(active: Session, held: TenantAccess | None) -> AccessDecision:
            return decide(
                applied,
                method=method,
                role=None if principal is None else principal.role,
                role_is_registered=(
                    permission_model is None
                    or principal is None
                    or permission_model.has_role(principal.role)
                ),
                # A callable, so the grant query is issued only if a permission requirement is
                # actually reached: a role-only route asks for no grants.
                holds_permission=(
                    None
                    if principal is None or permission_enforcer is None
                    else lambda name: permission_enforcer(active, principal.id, name)
                ),
                # Also a callable, and consulted only when the global rank falls short — a
                # per-module role adds authority and never removes it, so a caller who already
                # clears the floor cannot be changed by one and is not queried for.
                module_rank=(
                    None
                    if principal is None or not raised
                    else lambda: role_inside(active, principal.id, held)
                ),
            )

        def still_allowed(active: Session) -> bool:
            if tenant is None or not per_tenant:
                return evaluate(active, None).allowed
            held = member(active)
            return held is not None and evaluate(active, held).allowed

        # Before the role: without a tenant there is no role in one to judge, and "you may not"
        # would send somebody to an administrator who only has to be told which tenant.
        refused = (
            no_tenant if per_tenant and applied is not None and not applied.is_public else None
        )
        decision = (
            evaluate(session, tenant)
            if refused is None
            else AccessDecision(allowed=False, reason=refused.code)
        )
        # Every decision, allow and deny, is recorded with the rule that made it: on the
        # request's access line, or as its own record where there is none (a WebSocket).
        note_guard_decision(
            scope,
            decision,
            module=module_name,
            policy="module" if declared is policy else "route",
            tier="write" if request_method(connection) in MUTATING_METHODS else "read",
            actor_id=None if principal is None else principal.id,
            tenant_id=None if tenant is None else tenant.id,
        )
        if decision.allowed:
            admit(scope)
            if method in MUTATING_METHODS and not applied.is_public:
                retain_authorization(scope, session, still_allowed)
            return
        if refused is not None:
            raise refused
        if decision.reason == "unauthenticated":
            raise AuthenticationError()
        raise PermissionDeniedError()

    return guard


__all__ = [
    "ModuleRankResolver",
    "PermissionEnforcer",
    "Principal",
    "build_guard",
    "enforces_token_revocation",
    "get_principal",
    "mark_token_revocation_provider",
]
