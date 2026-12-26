"""What both routers say about the people of a tenant."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import TYPE_CHECKING

from sqlmodel import Session

from terp.core import ErrorDetail, NotFoundError, PermissionModel, ValidationFailedError

from terp.capabilities.tenancy.members.models import TenantMember
from terp.capabilities.tenancy.members.schemas import MemberRead

if TYPE_CHECKING:
    from terp.capabilities.tenancy.members.memberships import Accounts


class NoSuchAccountError(NotFoundError):
    """404: nobody has an account with this address, and a tenant opens none."""

    code = "no_such_account"
    default_message = "Nobody has an account with this e-mail address. They need one before you can add them."


def account(accounts: Accounts, session: Session, email: str) -> uuid.UUID:
    """The account with this address, or a refusal that says there is none."""
    if (found := accounts.account_id(session, email)) is None:
        raise NoSuchAccountError()
    return found


def refuse_undeclared_role(model: PermissionModel, rank: int) -> None:
    """Refuse a rank that no role of the app has, and say which roles there are."""
    if model.has_rank(rank):
        return
    raise ValidationFailedError(
        f"This app declares no role with rank {rank}. The roles it declares are listed in the details.",
        details=(
            ErrorDetail(code="undeclared_role", loc="role", msg=f"no role has rank {rank}"),
            *(
                ErrorDetail(code="declared_role", loc=str(role.rank), msg=role.name)
                for role in sorted(model.roles, key=lambda role: role.rank)
            ),
        ),
    )


def members_read(accounts: Accounts, session: Session, members: Sequence[TenantMember]) -> list[MemberRead]:
    """*members* as a route answers them, each with what to call it."""
    names = accounts.account_names(session, [member.subject_id for member in members])
    return [
        MemberRead(
            id=member.id,
            subject_id=member.subject_id,
            name=names.get(member.subject_id),
            role=member.role,
            version=member.version,
            created_at=member.created_at,
            updated_at=member.updated_at,
        )
        for member in members
    ]


__all__ = ["NoSuchAccountError", "account", "members_read", "refuse_undeclared_role"]
