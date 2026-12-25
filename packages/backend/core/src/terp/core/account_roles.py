"""An app that opens accounts by itself declares the role it opens them with (ADR 0265).

A route that opens an account for whoever asks gives it a rank before any administrator has
looked. When the app declares no role with that rank, every account opened that way is refused
at sign-in, so such an app does not start. Which rank it is, is known to the capability whose
route opens the account, so it says so on the endpoint and ``create_app`` reads it there.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from terp.core.module_spec import ModuleSpec
from terp.core.permissions import PermissionModel
from terp.core.routing import iter_declaring_routes

_ATTRIBUTE = "__terp_opens_accounts_at__"


def opens_accounts_at(endpoint: Callable[..., object], rank: int) -> None:
    """Declare that *endpoint* opens accounts that may sign in at once, at *rank*."""
    setattr(endpoint, _ATTRIBUTE, rank)


def account_role_refusal(specs: Sequence[ModuleSpec], permissions: PermissionModel) -> str | None:
    """Why the composition may not start: accounts opened at a rank no role of the app has."""
    for spec in specs:
        for route in iter_declaring_routes(spec.router.routes if spec.router is not None else ()):
            rank = getattr(route.endpoint, _ATTRIBUTE, None)
            if rank is not None and not permissions.has_rank(rank):
                ladder = sorted(permissions.roles, key=lambda role: role.rank)
                declared = ", ".join(f"{role.name!r} ({role.rank})" for role in ladder)
                return (
                    f"module {spec.name!r} opens accounts with rank {rank}, and this app declares no "
                    f"role with that rank, so nobody who opens one could sign in; it declares "
                    f"{declared}. Declare a role with rank {rank} in the PermissionModel, or let an "
                    "administrator admit each new account and give it a role: "
                    "SelfService(requires_approval=True)"
                )
    return None


__all__ = ["account_role_refusal", "opens_accounts_at"]
