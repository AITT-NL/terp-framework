"""The role an account's stored rank names, or the refusal when the app declares none (ADR 0265)."""

from __future__ import annotations

import uuid

from terp.core import PermissionDeniedError, PermissionModel, Role


class UndeclaredRoleError(PermissionDeniedError):
    """403: the account has a rank that no role of this app has.

    A refusal of its own, because the person who reads it proved who they are and cannot
    repair it: an administrator gives the account a role the app does declare.
    """

    code = "undeclared_role"
    default_message = (
        "This account has a role that this app does not have. "
        "Ask an administrator to give it another role."
    )


def declared_role(model: PermissionModel, account_id: uuid.UUID, rank: int) -> Role:
    """The role *model* declares at *rank*, the one the account *account_id* holds.

    The ranks are for the log: the answer goes to the account's owner, who has no use for them.
    """
    if not model.has_rank(rank):
        raise UndeclaredRoleError(
            log_context={
                "account_id": str(account_id),
                "role_rank": rank,
                "declared_ranks": sorted(role.rank for role in model.roles),
            }
        )
    return model.role_for_rank(rank)


__all__ = ["UndeclaredRoleError", "declared_role"]
