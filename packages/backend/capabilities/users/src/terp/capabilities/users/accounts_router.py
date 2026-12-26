"""The self-service account routes and the module that mounts them (ADR 0196).

``build_accounts_module(SelfService(...))`` mounts five routes under ``/api/v1/accounts``:
four public ones about an address and a token, each declaring its own posture (ADR 0148),
and one authenticated route that closes the caller's own account. Nothing is mounted unless
an app builds it, and building it is refused when the process cannot honour it.
"""

from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import field_validator
from sqlmodel import Field

from terp.core import (
    AuthenticationError,
    BaseSchema,
    InvalidTokenError,
    ModuleSpec,
    Personal,
    Policy,
    Principal,
    RateLimit,
    SIGNED_IN,
    SessionDep,
    client_ip,
    get_principal,
    is_shared_throttle_store,
    operation,
    route_policy,
    app_wide,
)
from terp.core.account_roles import opens_accounts_at

from terp.capabilities.auth import LoginThrottle
from terp.capabilities.auth.turns import MAX_BODY_BYTES, PasswordRoute, takes_a_turn
from terp.capabilities.identity import User
from terp.capabilities.mail import MAIL_SEND, mail_is_configured, parse_address
from terp.capabilities.users.accounts import AccountsService, PasswordNotConfirmedError, SecondFactorNotConfirmedError
from terp.capabilities.users.operations import (
    ACCOUNTS_CLOSE,
    ACCOUNTS_REQUEST_PASSWORD_RESET,
    ACCOUNTS_RESET_PASSWORD,
    ACCOUNTS_SIGN_UP,
    ACCOUNTS_VERIFY,
)
from terp.capabilities.users.self_service import AccountDeletion, SelfService
from terp.capabilities.users.service import SIGN_UP_RANK

_logger = logging.getLogger("terp.capabilities.users.accounts")

#: The prefix of the counter a request about an address spends. Sign-in counts under the bare
#: address, and a store is commonly shared, so these count apart: enough requests about someone's
#: address from enough callers back off those callers, never that person's sign-in (ADR 0147).
_REQUEST = "accounts:request"

#: The prefix of the counter a failed redemption spends. A failed redemption is a guess at a
#: token, which names no account, so the caller is the whole key (see _redemption_key).
_REDEEM = "accounts:redeem"


def _redemption_key(request: Request) -> str:
    """The caller's own redemption counter (ADR 0147: a backoff, never a lockout).

    The caller is part of the identifier, not only the source, so the throttle's
    identifier-wide backstop is per caller too. One identifier for every caller would be one
    counter everyone spends: enough bad tokens from anywhere would hold up everyone's good one.
    """
    return f"{_REDEEM}:{client_ip(request)}"


def _one_address(value: str) -> str:
    """*value*, when it is one mail address the relay will accept.

    Checked at the boundary, so a malformed address is a 422 that names the field and not a
    refusal deep in the mail capability. The parser's own message repeats the value, which is
    personal data, so the refusal here does not.
    """
    try:
        parse_address(value)
    except ValueError:
        raise ValueError("not one mail address of the form name@example.com") from None
    return value


class SignUpRequest(BaseSchema):
    """An address asking for an account. The password is chosen when the mailed token is
    redeemed, by whoever reads the mail, so the one who asks cannot choose it."""

    email: str = Personal(max_length=254)

    @field_validator("email")
    @classmethod
    def _email_is_one_address(cls, value: str) -> str:
        return _one_address(value)


class PasswordResetRequest(BaseSchema):
    email: str = Personal(max_length=254)

    @field_validator("email")
    @classmethod
    def _email_is_one_address(cls, value: str) -> str:
        return _one_address(value)


class SignUpConfirmation(BaseSchema):
    """A sign-up token from a mail, and the password the account opens with.

    Sealed tokens are a few hundred characters. The password is held to the policy here, at
    redemption, so the person who reads the mail is the one who chooses it.
    """

    token: str = Field(min_length=1, max_length=2048)
    password: str = Field(max_length=256)


class PasswordResetConfirmation(BaseSchema):
    token: str = Field(min_length=1, max_length=2048)
    password: str = Field(max_length=256)


class CloseAccountRequest(BaseSchema):
    password: str = Field(max_length=256)
    #: A code from the account's second factor, where one is enrolled and wired (as at login).
    mfa_code: str | None = Field(default=None, max_length=32)


class AccountRequestAccepted(BaseSchema):
    """The one answer a request about an address gets, whatever the address."""

    status: Literal["accepted"] = "accepted"


class AccountOpened(BaseSchema):
    """The account a redeemed sign-up opened; ``active`` is false while it awaits approval."""

    active: bool


def _counted(throttle: LoginThrottle, identifier: str, request: Request) -> None:
    """Back off a caller on *identifier*, every request counting (ADR 0147, never a lockout)."""
    source = client_ip(request)
    throttle.check(identifier, source=source)
    throttle.record_failure(identifier, source=source)


def build_accounts_router(declaration: SelfService) -> APIRouter:
    """The five self-service routes over *declaration*."""
    router = APIRouter(tags=["accounts"], route_class=PasswordRoute)
    throttle = LoginThrottle(store=declaration.throttle_store)
    accounts = AccountsService(declaration)

    @router.post("/sign-up", status_code=202, response_model=AccountRequestAccepted)
    @route_policy(Policy.public_write(reason="a person with no account asks for one"))
    @operation(ACCOUNTS_SIGN_UP)
    def sign_up(request: Request, body: SignUpRequest, session: SessionDep) -> AccountRequestAccepted:
        _counted(throttle, f"{_REQUEST}:{body.email}", request)
        accounts.request_sign_up(session, body.email)
        return AccountRequestAccepted()

    @router.post("/verify", status_code=201, response_model=AccountOpened)
    @route_policy(Policy.public_write(reason="the token mailed to the address is the credential"))
    @operation(ACCOUNTS_VERIFY)
    @takes_a_turn
    def verify(request: Request, body: SignUpConfirmation, session: SessionDep) -> AccountOpened:
        key = _redemption_key(request)
        throttle.check(key)
        try:
            user = accounts.verify_sign_up(session, body.token, body.password)
        except InvalidTokenError:
            throttle.record_failure(key)
            raise
        return AccountOpened(active=user.is_active)

    # An app's own service can give another role here, and only that service knows which.
    if declaration.role is not None:
        opens_accounts_at(verify, declaration.role)
    elif not declaration.gives_a_role_itself and not declaration.requires_approval:
        opens_accounts_at(verify, SIGN_UP_RANK)

    @router.post("/password-reset", status_code=202, response_model=AccountRequestAccepted)
    @route_policy(Policy.public_write(reason="a person who forgot their password has no session"))
    @operation(ACCOUNTS_REQUEST_PASSWORD_RESET)
    def request_password_reset(
        request: Request, body: PasswordResetRequest, session: SessionDep
    ) -> AccountRequestAccepted:
        _counted(throttle, f"{_REQUEST}:{body.email}", request)
        accounts.request_password_reset(session, body.email)
        return AccountRequestAccepted()

    @router.post("/password-reset/confirm", status_code=204)
    @route_policy(Policy.public_write(reason="the token mailed to the address is the credential"))
    @operation(ACCOUNTS_RESET_PASSWORD)
    @takes_a_turn
    def reset_password(request: Request, body: PasswordResetConfirmation, session: SessionDep) -> Response:
        key = _redemption_key(request)
        throttle.check(key)
        try:
            accounts.confirm_password_reset(session, body.token, body.password)
        except InvalidTokenError:
            throttle.record_failure(key)
            raise
        return Response(status_code=204)

    @router.post("/me/close", status_code=204)
    @route_policy(Policy.tiers(read=SIGNED_IN, write=SIGNED_IN))
    @operation(ACCOUNTS_CLOSE)
    @takes_a_turn
    def close(
        request: Request,
        body: CloseAccountRequest,
        session: SessionDep,
        principal: Principal | None = Depends(get_principal),
    ) -> Response:
        # Any signed-in rank may close its own account, and only its own: the subject is
        # the caller, and the password is asked again so a stolen access token cannot.
        if principal is None:
            raise AuthenticationError()
        identifier, source = f"accounts:close:{principal.id}", client_ip(request)
        throttle.check(identifier, source=source)
        try:
            accounts.close(session, principal, body.password, body.mfa_code)
        except (PasswordNotConfirmedError, SecondFactorNotConfirmedError):
            throttle.record_failure(identifier, source=source)
            raise
        return Response(status_code=204)

    return router


#: What a reference may declare on delete for the row it points at to be deleted.
_LETS_THE_ROW_GO = frozenset({"CASCADE", "SET NULL", "SET DEFAULT"})


def _references_refusing_removal() -> list[str]:
    """Every reference the metadata holds that would refuse deleting an account's row.

    A foreign key to the user table that declares ``RESTRICT``, ``NO ACTION`` or nothing,
    which is ``NO ACTION``, refuses the delete while a row points at the account (ADR 0133).
    Only what the metadata holds when the module is built is seen here; a table it does not
    map, or a model imported after the build, meets the runtime fallback instead.
    """
    users = User.__table__
    found: list[str] = []
    for table in users.metadata.tables.values():
        for key in table.foreign_keys:
            if key.target_fullname.rsplit(".", 1)[0] not in (users.name, users.fullname):
                continue
            action = (key.ondelete or "NO ACTION").upper()
            if action not in _LETS_THE_ROW_GO:
                found.append(f"{table.fullname}.{key.parent.name} ({action})")
    return sorted(found)


def build_accounts_module(declaration: SelfService, *, name: str = "accounts") -> ModuleSpec:
    """The self-service accounts ``ModuleSpec``, refused when the process cannot honour it.

    Refused before ``configure_mail`` was called, since every route but one sends mail, and
    refused for ``AccountDeletion.REMOVE`` while a reference the metadata already holds would
    refuse deleting an account's row: the app decides what that reference does when an
    account goes, here, rather than a person's close deciding it later. It declares the
    ``MAIL_SEND`` job, so a boot whose catalog lacks it is refused. A throttle store that is
    not shared is accepted and said out loud, as the platform does for its own (ADR 0036): it
    is correct for one instance, and wrong only once there are several.
    """
    if not mail_is_configured():
        raise ValueError(
            "self-service accounts send mail: call configure_mail(...) in the composition "
            "root before build_accounts_module (ADR 0196)."
        )
    if declaration.deletion is AccountDeletion.REMOVE:
        refusing = _references_refusing_removal()
        if refusing:
            raise ValueError(
                "SelfService(deletion=AccountDeletion.REMOVE) deletes a closed account's row, "
                f"and these references would refuse that delete: {', '.join(refusing)}. "
                "Declare OnDelete.CASCADE or OnDelete.SET_NULL on each to let the row go "
                "(ADR 0133), or declare AccountDeletion.SCRUB to keep it (ADR 0196)."
            )
    if not is_shared_throttle_store(declaration.throttle_store):
        _logger.warning(
            "self-service accounts back off PER WORKER in this deployment: the declared "
            "throttle_store is not a shared, multi-instance backend. This is correct for a "
            "single instance; run more than one and each worker keeps its own backoff, so "
            "the requests, and the mail, one address can draw are multiplied by the worker "
            "count. Declare a store marked via terp.core.mark_shared_throttle_store(...) to "
            "make the backoff global (ADR 0196)."
        )
    credentials = RateLimit.credentials()
    return ModuleSpec(
        name=name,
        tenancy=app_wide(reason="an account is one for the whole app, whatever tenants it belongs to"),
        router=build_accounts_router(declaration),
        policy=Policy.public_write(
            reason="self-service account routes must be reachable by someone with no account"
        ),
        jobs=(MAIL_SEND,),
        max_request_bytes=MAX_BODY_BYTES,
        # Every route hashes a password or sends mail, so all of them are the credential
        # cost class.
        rate_limit=tuple(
            (path, credentials)
            for path in ("/sign-up", "/verify", "/password-reset", "/password-reset/confirm", "/me/close")
        ),
    )


__all__ = [
    "AccountOpened",
    "AccountRequestAccepted",
    "CloseAccountRequest",
    "PasswordResetConfirmation",
    "PasswordResetRequest",
    "SignUpConfirmation",
    "SignUpRequest",
    "build_accounts_module",
    "build_accounts_router",
]
