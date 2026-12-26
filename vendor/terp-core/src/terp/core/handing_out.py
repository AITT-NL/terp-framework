"""Nobody hands out more than they hold (ADR 0283).

Whoever may manage accounts, grants or groups could otherwise give themselves the rest: make an
administrator, reset the password of one, or join a group that holds more. So every route that
gives, takes or replaces somebody's authority compares two things first: what the caller holds
and what the write is about.

It is asked just before the write, in the same transaction, and not again at the commit: by then the
write itself has changed what is compared. A route that compares a row writes that same row object,
so somebody else's change to it in between is a 409 of its version and never goes by unseen.

The administrator role hands out everything up to its own rank, as it always did. The commands
of ``terp`` run with the operator's own access to the database and are not asked.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Annotated

from fastapi import Depends
from sqlmodel import Session
from starlette.requests import HTTPConnection

from terp.core.authority_projection import project_module_ranks, project_permissions
from terp.core.db import SessionDep
from terp.core.errors import AuthenticationError, PermissionDeniedError
from terp.core.permissions import PermissionModel
from terp.core.request_authorization import declared_rank_only, request_authorization
from terp.core.runtime import register_runtime_seam
from terp.core.tenants import Tenancy, TenantAccess, TenantRequiredError

_active = PermissionModel.default()


def configure_permissions(model: PermissionModel) -> None:
    """Make *model* the app's own; ``create_app`` calls this."""
    global _active
    _active = model


def active_permission_model() -> PermissionModel:
    """The roles and permissions of the app that was composed, or the default ones."""
    return _active


def reset_permissions_runtime() -> None:
    """Forget the app that was composed: the default roles count again."""
    configure_permissions(PermissionModel.default())


register_runtime_seam(
    "permissions",
    capture=active_permission_model,
    restore=configure_permissions,
    reset=reset_permissions_runtime,
)


class ExceedsOwnAuthorityError(PermissionDeniedError):
    """403: the write is about more authority than the caller holds."""

    code = "exceeds_own_authority"
    default_message = (
        "You can only give, take or manage what you hold yourself. "
        "Ask an administrator to do this."
    )


@dataclass(frozen=True)
class Authority:
    """What somebody holds, or what a write is about: a rank, names, and a rank per module and tenant."""

    rank: int | None = None
    permissions: frozenset[str] = frozenset()
    module_ranks: Mapping[str, int] = field(default_factory=dict)
    tenant_ranks: Mapping[uuid.UUID, int] = field(default_factory=dict)


def _held(
    session: Session, subject: uuid.UUID, rank: int | None, model: PermissionModel, tenancy: Tenancy | None
) -> Authority:
    """All that *subject* has, counting a grant its role is too low to use: it may rise."""
    by_role = () if rank is None else model.held_by_role(rank)
    return Authority(
        rank=rank,
        permissions=frozenset((*project_permissions(session, subject), *by_role)),
        module_ranks=project_module_ranks(session, subject),
        tenant_ranks={} if tenancy is None else tenancy.ranks_of(session, subject),
    )


def _covers(model: PermissionModel, own: Authority, asked: Authority) -> bool:
    """Whether the caller, who holds *own*, may hand out *asked*."""
    rank = -1 if own.rank is None else own.rank
    if asked.rank is not None and asked.rank > rank:
        return False
    # A role in a module or a tenant that the app declares no more gives the caller nothing (as in
    # the guard). The one somebody else has still counts for what it was.
    for has, given in ((own.module_ranks, asked.module_ranks), (own.tenant_ranks, asked.tenant_ranks)):
        inside = {place: declared_rank_only(held, model) for place, held in has.items()}
        if any(asks > max(rank, inside.get(place, rank)) for place, asks in given.items()):
            return False
    reach = {p.name: max(p.min_role.rank, (p.held_from or p.min_role).rank) for p in model.catalog}
    # A grant the caller's own role is too low to use is not theirs to hand to somebody else.
    mine = model.usable(own.permissions, rank).union(model.held_by_role(rank))
    if rank >= model.administrator_role.rank:
        # An administrator decides about each right, except one that only a higher role has.
        return all(name in mine or reach.get(name, rank) <= rank for name in asked.permissions)
    return asked.permissions <= mine


@dataclass(frozen=True)
class HandingOut:
    """The caller of this request, asked before a route changes who may do what.

    Each question refuses with :class:`ExceedsOwnAuthorityError`.
    """

    session: Session
    model: PermissionModel
    caller: uuid.UUID
    rank: int
    tenancy: Tenancy | None = None
    tenant: TenantAccess | None = None

    @property
    def _tops(self) -> bool:
        """Whether nothing in this app is above the caller, so that there is nothing to look up."""
        return self.rank >= max(role.rank for role in self.model.roles)

    def _require(self, asked: Authority) -> None:
        if not self._tops and not _covers(
            self.model, _held(self.session, self.caller, self.rank, self.model, self.tenancy), asked
        ):
            raise ExceedsOwnAuthorityError()

    def role(self, rank: int) -> None:
        """Refuse to give somebody the role at *rank* when it is above the caller's own."""
        self._require(Authority(rank=rank))

    def permission(self, name: str) -> None:
        """Refuse to give or take the grant *name* when the caller does not hold it."""
        self._require(Authority(permissions=frozenset({name})))

    def module_role(self, module: str, *ranks: int) -> None:
        """Refuse a role in *module* above the caller's own there: the new one, or the one it replaces."""
        self._require(Authority(module_ranks={module: max(ranks)}))

    def tenant_role(self, *ranks: int) -> None:
        """Refuse a role in this request's tenant above the caller's own there: the new one, or the one it replaces."""
        if self.tenant is None:
            raise TenantRequiredError()
        self._require(Authority(tenant_ranks={self.tenant.id: max(ranks)}))

    def subject(self, subject: uuid.UUID, *, rank: int | None = None) -> None:
        """Refuse to manage an account or a group that holds more than the caller does.

        *rank* is the account's role; a group has none. The caller's own account passes.
        """
        if subject != self.caller and not self._tops:
            self._require(_held(self.session, subject, rank, self.model, self.tenancy))


async def handing_out(connection: HTTPConnection, session: SessionDep) -> HandingOut:
    """The caller the guard let through, for the routes that change authority."""
    context = request_authorization(connection)
    if context is None or context.principal is None:
        raise AuthenticationError()
    return HandingOut(
        session=session,
        model=context.permission_model or active_permission_model(),
        caller=context.principal.id,
        rank=context.principal.role.rank,
        tenancy=context.tenancy,
        tenant=context.tenant,
    )


#: Take ``handing_out: HandingOutDep`` on a route that gives, takes or manages authority.
HandingOutDep = Annotated[HandingOut, Depends(handing_out)]


__all__ = [
    "Authority",
    "ExceedsOwnAuthorityError",
    "HandingOut",
    "HandingOutDep",
    "active_permission_model",
    "configure_permissions",
    "handing_out",
]
