"""Request-local authorization inputs shared by the guard and dependencies."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator, Mapping, MutableMapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sqlmodel import Session
from starlette.requests import HTTPConnection

from terp.core.errors import PermissionDeniedError
from terp.core.permissions import PermissionModel

if TYPE_CHECKING:
    from terp.core.guarding import Principal
    from terp.core.tenants import Tenancy, TenantAccess

_AUTHORIZATION_SCOPE_KEY = "terp.authorization_context"


@dataclass(frozen=True)
class RequestAuthorization:
    """The caller the guard decided on, the module's model and its constrained rank resolver.

    The composition root binds this before route dependencies execute. ``module_rank`` is there
    for a module whose roles can be assigned and, in an app with tenants, for one that is per
    tenant. A permission's dotted name does not select a module or confer assignment authority.

    ``principal`` is what ``terp.core.get_principal`` gives a route: the answer the app's
    provider gave the guard, or ``None`` when nobody is signed in (ADR 0276).

    ``tenant`` is the one the request is about, in an app that has a ``tenancy`` (ADR 0284), and
    ``per_tenant`` says whether the caller's role in it counts in this module.
    """

    permission_model: PermissionModel | None
    module_rank: Callable[[Session, uuid.UUID], int] | None = None
    principal: Principal | None = None
    tenancy: Tenancy | None = None
    tenant: TenantAccess | None = None
    per_tenant: bool = False


def request_authorization(
    connection: HTTPConnection | None,
) -> RequestAuthorization | None:
    """Read the guard's inputs, or None outside a mounted guarded request."""
    context = (
        None if connection is None else connection.scope.get(_AUTHORIZATION_SCOPE_KEY)
    )
    return context if isinstance(context, RequestAuthorization) else None


def declared_rank_only(rank: int, model: PermissionModel | None) -> int:
    """The resolved module rank, or ``0`` when the app's ladder does not declare it.

    Symmetry with the global role, which the guard already refuses when the model does not
    register it. Without this the two disagreed in the dangerous direction: an unregistered
    global role was denied outright, while a stored module rank at any integer cleared every
    floor at or below it — so a row at rank 999 was full authority in that module though no
    ladder declared such a rung.

    ``validate_assignment`` refuses to *write* an undeclared rank, and that is not enough for
    the same reason it was not enough for a refusing module: the guard must not trust the
    table. A rank the app has since stopped declaring lands here too, and ``0`` is the answer
    for it: the same value an absent assignment produces, so it clears whatever a missing rung
    clears and nothing more, while the row stays visible to the views that report it stale.

    Not "below every declarable rung" — nothing stops an app declaring one at rank ``0``, since
    ``Role`` validates a name and not a number. It does not need to be: the floors a rank-``0``
    rung could clear are the floors an absent one clears too, so collapsing the two changes no
    decision. It does mean ``0`` carries no distinct authority anywhere in the system.
    """
    if model is None:
        return rank
    return rank if model.has_rank(rank) else 0


_WRITE_CHECKS = object()
_CREDENTIAL = "terp.write_credential"
_ON_ADMITTED = "terp.on_admitted"


@dataclass(frozen=True)
class _CredentialCheck:
    subject: uuid.UUID
    validate: Callable[[Session], bool]

    def __call__(self, session: Session) -> bool:
        return self.validate(session)


def bind_credential_check(
    connection: HTTPConnection, subject: uuid.UUID, check: Callable[[Session], bool],
) -> None:
    """Supply the live credential check for authenticated mutations on this request."""
    connection.scope[_CREDENTIAL] = _CredentialCheck(subject, check)


def on_admitted(scope: MutableMapping[str, Any], call: Callable[[], None]) -> None:
    """Have *call* run once the guard lets this request's caller through (ADR 0251).

    It runs before the route does, and what it raises ends the request there.
    """
    scope[_ON_ADMITTED] = call


def admit(scope: Mapping[str, Any]) -> None:
    """The guard let the caller through: run what waited for it."""
    if (call := scope.get(_ON_ADMITTED)) is not None:
        call()


def retain_authorization(scope: dict, session: Session, check: Callable[[Session], bool]) -> None:
    if credential := scope.get(_CREDENTIAL):
        retain_write_check(session, credential)
    retain_write_check(session, check)


def retain_write_check(session: Session, check: Callable[[Session], bool]) -> None:
    """Retain an already passed check for writes on this request session.

    Additional checks only narrow authority. Providers should read scalar values
    from their store instead of trusting a cached ORM identity.
    """
    if isinstance(session, Session):
        session.info.setdefault(_WRITE_CHECKS, []).append(check)


def write_checks(session: Session) -> tuple[Callable[[Session], bool], ...]:
    return tuple(session.info.get(_WRITE_CHECKS, ()))


@contextmanager
def consume_write_credential(
    session: Session, subject: uuid.UUID, lock_subject: Callable[[], None],
) -> Iterator[None]:
    """Revalidate a credential while locking the subject whose own write revokes it.

    Use only around the writer that consumes the credential. The row lock or
    the database's equivalent write conflict must hold through its commit.
    Module permissions, named grants and other checks still run at commit.
    """
    from terp.core.base_service import _checking_grants

    checks = write_checks(session)
    consumed = tuple(check for check in checks if isinstance(check, _CredentialCheck) and check.subject == subject)
    if not consumed:
        yield
        return
    with _checking_grants(), session.no_autoflush:
        lock_subject()
        if not all(check(session) for check in consumed):
            raise PermissionDeniedError()
    previous = session.info[_WRITE_CHECKS]
    session.info[_WRITE_CHECKS] = [check for check in checks if check not in consumed]
    try:
        yield
    finally:
        session.info[_WRITE_CHECKS] = previous
