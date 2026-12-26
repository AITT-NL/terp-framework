"""Resolve a transition's permission against the app and the session making the write."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fastapi import Depends, FastAPI
from sqlmodel import Session
from starlette.requests import HTTPConnection

from terp.core.audit import bind_audit_actor, current_actor_id
from terp.core.db import SessionDep
from terp.core.errors import PermissionDeniedError
from terp.core.module_spec import ModuleSpec, decide, decide_requirement
from terp.core.permissions import AuthorizationRequirement, Permission, PermissionModel
from terp.core.request_authorization import declared_rank_only
from terp.core.routing import iter_declaring_routes
from terp.core.tenants import Tenancy, is_per_tenant

if TYPE_CHECKING:
    from terp.core.app import ModuleRankResolver, PermissionEnforcer, Principal


def _model_modules(specs: Sequence[ModuleSpec]) -> dict[type, dict[str, ModuleSpec]]:
    services: dict[type, dict[str, ModuleSpec]] = {}
    routers: dict[type, dict[str, ModuleSpec]] = {}
    for spec in specs:
        for service in spec.services:
            model = getattr(service, "model", None)
            if isinstance(model, type):
                services.setdefault(model, {})[spec.name] = spec
        if spec.router is not None:
            for route in iter_declaring_routes(spec.router.routes):
                model = getattr(route.endpoint, "__terp_crud_model__", None)
                if isinstance(model, type):
                    routers.setdefault(model, {})[spec.name] = spec
    # Another module may expose routes over the owner's service. A generated
    # router supplies ownership only where no service declaration identifies it.
    return routers | services


def transition_owners(
    specs: Sequence[ModuleSpec], enforcer: PermissionEnforcer | None
) -> tuple[dict[type, ModuleSpec], str | None]:
    from terp.core.rules import transition_permissions, transition_rules

    owners = {}
    errors = set()
    for model, modules in _model_modules(specs).items():
        if len(modules) == 1 and transition_rules(model):
            owners[model] = next(iter(modules.values()))
        for rule_id, permission in transition_permissions(model):
            if len(modules) != 1:
                errors.add(
                    f"{rule_id} needs one owning module; these modules expose its model: {', '.join(sorted(modules))}"
                )
                continue
            owner = next(iter(modules.values()))
            if permission not in owner.permissions:
                errors.add(
                    f"{rule_id} requires {permission.name!r}; module {owner.name!r} must declare the same Permission in ModuleSpec.permissions"
                )
            if enforcer is None:
                errors.add(
                    f"{rule_id} requires a permission_enforcer for its move-specific grants"
                )
    return owners, "\n".join(sorted(errors)) or None


@dataclass(frozen=True)
class TransitionAuthority:
    owners: dict[type, ModuleSpec]
    permissions: PermissionModel
    enforcer: PermissionEnforcer | None
    module_rank: ModuleRankResolver | None
    tenancy: Tenancy | None = None

    def allows(
        self,
        session: Session,
        model: type,
        principal: Principal,
        permission: Permission | None,
    ) -> bool:
        owner = self.owners.get(model)
        enforcer = self.enforcer
        if owner is None:
            return False
        resolver = self.module_rank

        def holds(name: str) -> bool:
            return enforcer is not None and enforcer(session, principal.id, name)

        assignable = resolver is not None and owner.access is not None and owner.access.assignable
        tenancy = self.tenancy if is_per_tenant(owner) else None

        def rank() -> int:
            ranks = [resolver(session, principal.id, owner.name)] if assignable else []
            if tenancy is not None and (tenant := tenancy.current()) is not None:
                ranks += [held.rank for held in tenancy.tenants_of(session, principal.id, only=tenant)]
            return max((declared_rank_only(held, self.permissions) for held in ranks), default=0)

        registered = self.permissions.has_role(principal.role)
        if permission is None:
            return decide(owner.policy, method="PATCH", role=principal.role,
                          role_is_registered=registered, holds_permission=holds, module_rank=rank).allowed
        return decide_requirement(
            AuthorizationRequirement.from_permission(permission),
            role=principal.role, role_is_registered=registered, holds_permission=holds, module_rank=rank,
        ).allowed


@dataclass
class _Binding:
    authority: TransitionAuthority
    principal: Principal | None
    session: Session | None


_binding: ContextVar[_Binding | None] = ContextVar(
    "terp_transition_principal", default=None
)


@contextmanager
def bind_transition_principal(
    app: FastAPI, session: Session, principal: Principal | None
) -> Iterator[None]:
    """Bind an already authenticated principal to a trusted service or worker unit.

    Supply the composed app and the session that will save the row. The same
    binding runs automatically on mounted requests. Each move looks up its grant
    at save time and the enclosing binding is restored on exit.
    """
    authority = app.state.terp_transition_authority
    previous = _binding.get()
    actor = current_actor_id()
    if actor is not None and (principal is None or principal.id != actor):
        raise PermissionDeniedError()
    if previous is not None and (
        previous.session is None
        or previous.authority is not authority
        or previous.principal != principal
    ):
        raise PermissionDeniedError()
    current = _Binding(authority, principal, session)
    token = _binding.set(current)
    try:
        with bind_audit_actor(None if principal is None else principal.id):
            yield
    finally:
        # A task may have copied the context. Expire this particular binding there too.
        current.session = None
        _binding.reset(token)


def allows_transition(session: Session, model: type, permission: Permission) -> bool:
    current = _binding.get()
    return (
        current is not None
        and current.session is session
        and current.principal is not None
        and current_actor_id() == current.principal.id
        and current.authority.allows(session, model, current.principal, permission)
    )


def may_edit(session: Session, row) -> bool:
    from terp.core.audit import AuditAction
    from terp.core.object_authz import apply_object_authz

    current = _binding.get()
    return (
        current is not None and current.session is session and current.principal is not None
        and current_actor_id() == current.principal.id
        and current.authority.allows(session, type(row), current.principal, None)
        and apply_object_authz(type(row), row, current.principal.id, AuditAction.UPDATED)
    )


def transition_binder(principal_provider):
    async def binder(
        connection: HTTPConnection,
        session: SessionDep,
        principal=Depends(principal_provider),
    ):
        with bind_transition_principal(connection.app, session, principal):
            yield

    return binder
