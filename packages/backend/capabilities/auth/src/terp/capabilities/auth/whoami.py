"""``GET /me``: who is calling, and what the app lets them do (ADR 0044, 0283).

The resolver an app wires says who somebody is and what they were granted. What their role holds
beside that, and which roles the app has, is in its permission model. The route adds it, so a
resolver of the app's own need not know about either.
"""

from __future__ import annotations

from collections.abc import Sequence

from fastapi import APIRouter, Depends, Request

from terp.core import (
    ADMIN,
    EDITOR,
    SIGNED_IN,
    VIEWER,
    AuthenticationError,
    AuthorizationRequirement,
    ModuleSpec,
    PermissionModel,
    Policy,
    Principal,
    SessionDep,
    get_principal,
    operation,
    request_authorization,
)
from terp.core.platform_permissions import PREFIX, SignedIn
from terp.core.request_authorization import declared_rank_only
from terp.core.routing import (
    MUTATING_METHODS,
    effective_policy,
    iter_declaring_routes,
    route_permission_names,
)

from terp.capabilities.auth.operations import AUTH_ME
from terp.capabilities.auth.schemas import CurrentUser
from terp.capabilities.auth.seams import CurrentUserResolver

#: A screen can ask for one of these by name in any app, so it has to know where they stand.
_BY_NAME = {VIEWER.name, EDITOR.name, ADMIN.name}


def _asked_for(spec: ModuleSpec) -> set[str]:
    """Every permission the routes of *spec* ask for, and those the module says are its own."""
    names = {permission.name for permission in spec.permissions}
    for route in iter_declaring_routes(() if spec.router is None else spec.router.routes):
        names.update(route_permission_names(route))
        policy = effective_policy(spec.policy, route.endpoint)
        # A live connection has no method, and the guard takes it for a write.
        methods = set(getattr(route, "methods", None) or MUTATING_METHODS)
        if methods - MUTATING_METHODS:
            names |= _named(policy and policy.read_requirement)
        if methods & MUTATING_METHODS:
            names |= _named(policy and policy.write_requirement)
    return names


def _named(requirement: AuthorizationRequirement | None) -> set[str]:
    return set() if requirement is None or requirement.kind == "role" else {requirement.name}


def with_the_apps_answer(
    user: CurrentUser, model: PermissionModel, specs: Sequence[ModuleSpec]
) -> CurrentUser:
    """*user*, with the permissions they can use and the roles of their app."""

    def usable_at(rank: int) -> set[str]:
        # Without a grant that the role is too low for: it would show a page that refuses them.
        return {*model.usable(user.permissions, rank), *model.held_by_role(rank)}

    declared = {permission.name for permission in model.catalog}
    permissions = usable_at(user.role_rank) | {
        name for name in user.permissions if name not in declared and not name.startswith(PREFIX)
    }
    highest = user.role_rank
    for spec in specs:
        # A role inside a module counts there and nowhere else, as in the guard.
        if spec.access is not None and spec.access.assignable and spec.name in user.module_ranks:
            inside = max(user.role_rank, declared_rank_only(user.module_ranks[spec.name], model))
            permissions |= usable_at(inside) & _asked_for(spec)
            highest = max(highest, inside)
    return user.model_copy(
        update={
            "permissions": tuple(sorted(permissions)),
            # Up to the caller's own: what is above them is the administrators' to see.
            "role_ranks": {
                role.name: role.rank
                for role in model.roles
                if role.rank <= highest or role.name in _BY_NAME
            },
            "administrator_rank": model.administrator_role.rank,
        }
    )


def build_me_router(resolve_current_user: CurrentUserResolver) -> APIRouter:
    """Build the ``GET /me`` (who-am-I) router via the *resolve_current_user* seam.

    The route is **self-scoped**: it reports only the authenticated caller's own identity
    (read from ``principal.id``), so it takes no id parameter and cannot be turned into a
    read of another subject. Mounted for every role of the app (any authenticated
    caller), it answers through the wired principal provider — the revocable one in the
    bundled stack — so a deactivated / demoted / re-tenanted token is already rejected and
    the response reflects the live record rather than stale token claims.
    """
    router = APIRouter(tags=["auth"])

    @router.get("/", response_model=CurrentUser)
    @operation(AUTH_ME)
    def me(
        request: Request,
        session: SessionDep,
        principal: Principal | None = Depends(get_principal),
    ) -> CurrentUser:
        # The module guard lets any role in (rejecting anonymous)
        # before this handler runs; the explicit check keeps the router correct — a clean
        # 401, never an AttributeError — even if it were ever mounted without that guard.
        if principal is None:
            raise AuthenticationError()
        user = resolve_current_user(session, principal)
        context = request_authorization(request)
        if context is None or context.permission_model is None:
            return user  # Mounted without create_app: there is no app here to ask.
        return with_the_apps_answer(
            user, context.permission_model, getattr(request.app.state, "terp_module_specs", ())
        )

    return router


def build_me_module(
    resolve_current_user: CurrentUserResolver, *, name: str = "me"
) -> ModuleSpec:
    """Build the who-am-I ``ModuleSpec`` (``GET /api/v1/me``, any authenticated caller)."""
    return ModuleSpec(
        name=name,
        router=build_me_router(resolve_current_user),
        # No route here writes. An app that declares ``editor`` has that role in its access
        # record for this tier, so there it stays.
        policy=Policy(read=SIGNED_IN, write=SignedIn(rather="editor")),
    )


__all__ = ["build_me_module", "build_me_router", "with_the_apps_answer"]
