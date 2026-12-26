"""Admin user-management router + the discoverable ``ModuleSpec``.

The app says who may read and who may manage accounts (ADR 0283; its administrator by
default), and nobody opens or manages an account that holds more than their own. Mounted at
``/api/v1/users`` purely via entry-point discovery — it owns the
user-administration surface over the identity store: list / get / provision /
edit / deactivate / reactivate / reset password. Deactivation is preferred over
deletion, so a user is never hard-removed here.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request

from terp.core import (
    ErrorDetail,
    HandingOutDep,
    WriteSessionDep,
    ModuleAccess,
    ModuleSpec,
    Page,
    PaginationDep,
    Policy,
    Principal,
    SessionDep,
    ValidationFailedError,
    get_principal,
    operation,
)

from terp.capabilities.identity import RefreshTokenService, User
from terp.capabilities.users.operations import (
    USERS_DEACTIVATE,
    USERS_GET,
    USERS_LIST,
    USERS_PROVISION,
    USERS_REACTIVATE,
    USERS_RESET_PASSWORD,
    USERS_UPDATE,
)
from terp.capabilities.users.permissions import USERS_MANAGE, USERS_READ
from terp.capabilities.users.schemas import (
    UserAdminUpdate,
    UserPasswordReset,
    UserProvision,
    UserRead,
)
from terp.capabilities.users.service import UsersService

router = APIRouter(tags=["users"])
# Admin security actions (deactivate / demote / reset-password) also revoke the target's
# refresh-token families (ADR 0054), so a reset after a compromise kills the refresh cookie
# too — not just the short-lived access token. For an app that issues no refresh tokens this
# is a harmless no-op (the family query returns nothing).
_service = UsersService(refresh_revoker=RefreshTokenService().revoke_all_for_user)


def _refuse_undeclared_role(request: Request, rank: int) -> None:
    """Refuse *rank* unless the app declares a role with it, and say which ones it declares.

    An account with another rank could not sign in (ADR 0265). The declared roles come back in
    ``details``, as the access API answers an undeclared permission, so a user editor can offer
    them. ``create_app`` records the control plane on ``app.state``; an app put together
    without it has declared no roles to ask.
    """
    plane = getattr(request.app.state, "terp_control_plane", None)
    if plane is None or plane.permissions.has_rank(rank):
        return
    raise ValidationFailedError(
        f"This app declares no role with rank {rank}. The roles it declares are listed in the details.",
        details=(
            ErrorDetail(code="undeclared_role", loc="role", msg=f"no role has rank {rank}"),
            *(
                ErrorDetail(code="declared_role", loc=str(role.rank), msg=role.name)
                for role in sorted(plane.permissions.roles, key=lambda role: role.rank)
            ),
        ),
    )


def _manageable(session: SessionDep, user_id: uuid.UUID, handing_out: HandingOutDep) -> User:
    """The account, unless it holds more than the caller, who could then use it.

    The route keeps it until its write: the service then writes this same row, so an account that
    somebody gave a higher role in between is a 409 and not changed.
    """
    account = _service.get(session, user_id)
    handing_out.subject(user_id, rank=account.role)
    return account


@router.get("/", response_model=Page[UserRead])
@operation(USERS_LIST)
def list_users(
    session: SessionDep,
    pagination: PaginationDep,
    email: str | None = Query(
        None,
        max_length=254,
        description="Filter to users whose email contains this text (case-insensitive).",
    ),
    is_active: bool | None = Query(
        None,
        description="Filter to active accounts (true) or deactivated ones (false).",
    ),
) -> Page[UserRead]:
    rows, total = _service.list(
        session,
        skip=pagination.skip,
        limit=pagination.limit,
        # An empty address narrows nothing, as it never has.
        filters={"email": email or None, "is_active": is_active},
    )
    return Page[UserRead].of(
        [UserRead.model_validate(row) for row in rows], total, pagination
    )


@router.post("/", response_model=UserRead, status_code=201)
@operation(USERS_PROVISION)
def provision_user(
    request: Request,
    payload: UserProvision,
    session: WriteSessionDep,
    handing_out: HandingOutDep,
) -> UserRead:
    _refuse_undeclared_role(request, payload.role)
    handing_out.role(payload.role)
    return UserRead.model_validate(_service.create(session, payload))


@router.get("/{user_id}", response_model=UserRead)
@operation(USERS_GET)
def get_user(user_id: uuid.UUID, session: SessionDep) -> UserRead:
    return UserRead.model_validate(_service.get(session, user_id))


@router.patch("/{user_id}", response_model=UserRead)
@operation(USERS_UPDATE)
def update_user(
    request: Request,
    user_id: uuid.UUID,
    payload: UserAdminUpdate,
    session: WriteSessionDep,
    handing_out: HandingOutDep,
    principal: Principal | None = Depends(get_principal),
) -> UserRead:
    if payload.role is not None:
        _refuse_undeclared_role(request, payload.role)
        handing_out.role(payload.role)
    account = _manageable(session, user_id, handing_out)
    return UserRead.model_validate(
        _service.update(
            session,
            account.id,
            payload,
            actor_id=principal.id if principal is not None else None,
        )
    )


@router.post("/{user_id}/deactivate", response_model=UserRead)
@operation(USERS_DEACTIVATE)
def deactivate_user(
    user_id: uuid.UUID,
    session: WriteSessionDep,
    handing_out: HandingOutDep,
    principal: Principal | None = Depends(get_principal),
) -> UserRead:
    account = _manageable(session, user_id, handing_out)
    return UserRead.model_validate(
        _service.set_active(
            session,
            account.id,
            active=False,
            actor_id=principal.id if principal is not None else None,
        )
    )


@router.post("/{user_id}/reactivate", response_model=UserRead)
@operation(USERS_REACTIVATE)
def reactivate_user(
    user_id: uuid.UUID, session: WriteSessionDep, handing_out: HandingOutDep
) -> UserRead:
    account = _manageable(session, user_id, handing_out)
    return UserRead.model_validate(_service.set_active(session, account.id, active=True))


@router.post("/{user_id}/reset-password", response_model=UserRead)
@operation(USERS_RESET_PASSWORD)
def reset_user_password(
    user_id: uuid.UUID,
    payload: UserPasswordReset,
    session: WriteSessionDep,
    handing_out: HandingOutDep,
) -> UserRead:
    account = _manageable(session, user_id, handing_out)
    return UserRead.model_validate(
        _service.reset_password(session, account.id, payload.password)
    )


module = ModuleSpec(
    name="users",
    router=router,
    access=ModuleAccess.platform_only(
        reason="provisioning and deactivating accounts is the platform's own authority, not a role anyone holds in one module",
    ),
    policy=Policy(read=USERS_READ, write=USERS_MANAGE),
)
