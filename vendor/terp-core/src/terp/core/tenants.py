"""One person, a role in each tenant: what a module says about it and what the guard asks (ADR 0284).

A tenant is a part of the app with people and rows of its own: a customer, a branch, a school.
Somebody can work in several, with another role in each. The kernel does not know how they are
stored. It asks a :class:`Tenancy`, which the app gives to ``create_app(tenancy=...)``; the
tenancy capability ships one.

A request names the tenant it is about in the :data:`TENANT_HEADER` header, and the guard looks up
on every request whether the caller belongs to it. So nobody has to sign in again to work in
another one, and taking somebody out of a tenant counts at once.

A module says which of the two it is::

    ModuleSpec(name="invoices", tenancy=PER_TENANT, ...)
    ModuleSpec(name="countries", tenancy=app_wide(reason="every tenant uses the same list"), ...)

In a module that is per tenant the caller's role in the tenant counts beside their role in the app.
In one that is app-wide it does not, so whoever runs one tenant runs nothing outside it.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from sqlmodel import Session, SQLModel
from starlette.requests import HTTPConnection

from terp.core.errors import PermissionDeniedError

if TYPE_CHECKING:
    from terp.core.module_spec import ModuleSpec

#: The header in which a request names the tenant it is about.
TENANT_HEADER = "Terp-Tenant"

_RECIPE = "(fix recipe: terp guide tenancy, ADR 0284)"
_SCOPED = "__terp_tenant_scoped__"


@dataclass(frozen=True)
class ModuleTenancy:
    """A module's, or a table's, answer to "is this per tenant?". Use the two spellings below."""

    #: Why it is one for the whole app, or ``None`` where it is per tenant.
    reason: str | None = None

    @property
    def per_tenant(self) -> bool:
        return self.reason is None


#: Each tenant has rows of its own here, and the caller's role in the tenant counts.
PER_TENANT = ModuleTenancy()


def app_wide(*, reason: str) -> ModuleTenancy:
    """One for the whole app: a role in a tenant gives nobody anything here. Says why."""
    if not reason or not reason.strip():
        raise ValueError(f"app_wide(reason=...) needs a sentence that says why {_RECIPE}")
    return ModuleTenancy(reason.strip())


@dataclass(frozen=True)
class TenantAccess:
    """A tenant that somebody belongs to, and the rank of their role in it."""

    id: uuid.UUID
    name: str
    rank: int


class Tenancy(Protocol):
    """What ``create_app(tenancy=...)`` asks about tenants. The tenancy capability has one."""

    @property
    def modules(self) -> Sequence[ModuleSpec]:
        """The modules that manage tenants and who belongs to them, for ``create_app`` to mount."""
        ...

    def tenants_of(
        self, session: Session, subject: uuid.UUID, *, only: uuid.UUID | None = None
    ) -> Sequence[TenantAccess]:
        """The open tenants *subject* belongs to: *only* that one, or else the first two.

        Two are enough to know that there is a choice. It is asked on every request and once more
        when a write commits, so it reads columns and never a row the session already has.
        """
        ...

    def ranks_of(self, session: Session, subject: uuid.UUID) -> Mapping[uuid.UUID, int]:
        """The rank *subject* has in every tenant, closed ones too: what they could come to hold."""
        ...

    def bind(self, tenant: uuid.UUID | None) -> AbstractContextManager[None]:
        """Read and write in *tenant* for the length of the block."""
        ...

    def current(self) -> uuid.UUID | None:
        """The tenant this work is about, or ``None``."""
        ...


class NotAMemberError(PermissionDeniedError):
    """403: the request names a tenant that the caller does not belong to, or that is closed."""

    code = "not_a_member"
    default_message = "You do not belong to this tenant, or it is closed. Choose another one."


class NoTenantError(PermissionDeniedError):
    """403: the module is per tenant and the caller belongs to none."""

    code = "no_tenant"
    default_message = "You do not belong to a tenant yet. Ask an administrator to add you."


class TenantRequiredError(PermissionDeniedError):
    """403: the caller belongs to several tenants and the request names none.

    Refused and not guessed: a guess would put somebody's work in the wrong tenant.
    """

    code = "tenant_required"
    default_message = f"You belong to several tenants. Name one in the {TENANT_HEADER} header."


def chosen_tenant(
    tenancy: Tenancy, session: Session, subject: uuid.UUID, connection: HTTPConnection
) -> tuple[TenantAccess | None, PermissionDeniedError | None]:
    """The tenant this request is about, or why there is none.

    Whoever belongs to one tenant need not name it. A name that is not an id is no tenant of theirs.
    """
    named = connection.headers.get(TENANT_HEADER)
    if named is None:
        found = tenancy.tenants_of(session, subject)
        if len(found) == 1:
            return found[0], None
        return None, TenantRequiredError() if found else NoTenantError()
    try:
        asked = uuid.UUID(named)
    except ValueError:
        return None, NotAMemberError()
    held = tenancy.tenants_of(session, subject, only=asked)
    return (held[0], None) if held else (None, NotAMemberError())


def module_tenancy(spec: ModuleSpec) -> ModuleTenancy | None:
    """What *spec* says, or ``None``. A module that administers the platform is app-wide for that reason."""
    if spec.tenancy is None and spec.access is not None and spec.access.platform_reason is not None:
        return ModuleTenancy(spec.access.platform_reason)
    return spec.tenancy


def is_per_tenant(spec: ModuleSpec) -> bool:
    """Whether the caller's role in the tenant counts in *spec*."""
    said = module_tenancy(spec)
    return said is not None and said.per_tenant


def is_tenant_scoped(model: type) -> bool:
    """Whether each row of *model* belongs to a tenant: the mark its mixin puts on it."""
    return bool(getattr(model, _SCOPED, False))


def _bound(spec: ModuleSpec) -> set[Any]:
    return {getattr(service, "model", None) for service in spec.services}


def _tables(spec: ModuleSpec, homes: Sequence[str], bound: set[Any]) -> Iterator[type]:
    """The tables a declared service of *spec* binds, and those of its package and its generated routes.

    *homes* are the packages of all modules: a table in a module inside another one is that module's.
    *bound* are the tables of every declared service: such a table is judged where that service is.
    """
    from terp.core.routing import iter_declaring_routes

    routes = () if spec.router is None else iter_declaring_routes(spec.router.routes)
    models = {getattr(route.endpoint, "__terp_crud_model__", None) for route in routes}
    if spec.ownership is not None:
        home = f"{spec.ownership.package}."
        inner = tuple(other for other in homes if other.startswith(home) and other != home)
        for mapper in SQLModel._sa_registry.mappers:  # type: ignore[attr-defined]
            place = f"{mapper.class_.__module__}."
            if place.startswith(home) and not place.startswith(inner):
                models.add(mapper.class_)
    models = _bound(spec) | (models - bound)
    tables = (model for model in models if isinstance(model, type) and hasattr(model, "__table__"))
    yield from sorted(tables, key=lambda model: model.__qualname__)


def _misplaced(spec: ModuleSpec, per_tenant: bool, homes: Sequence[str], bound: set[Any]) -> Iterator[str]:
    for model in _tables(spec, homes, bound):
        said: Any = getattr(model, "tenancy", None)
        exempt = isinstance(said, ModuleTenancy) and not said.per_tenant
        if is_tenant_scoped(model) and not per_tenant:
            yield (
                f"module {spec.name!r} is app-wide and the rows of its table {model.__name__!r} belong to a "
                "tenant, so somebody's role in the app would decide about them: say tenancy=PER_TENANT"
            )
        elif per_tenant and not is_tenant_scoped(model) and not exempt:
            yield (
                f"module {spec.name!r} is per tenant and every tenant would see the rows of its table "
                f"{model.__name__!r}: compose TenantScopedMixin, or say on the table that it is shared: "
                "tenancy: ClassVar = app_wide(reason=...)"
            )


def tenancy_refusal(specs: Sequence[ModuleSpec]) -> str | None:
    """Why an app with tenants may not start: a module that does not say, or a table that does not fit."""
    problems: list[str] = []
    homes = [f"{spec.ownership.package}." for spec in specs if spec.ownership is not None]
    bound = set().union(*map(_bound, specs))
    for spec in specs:
        said = module_tenancy(spec)
        if said is None:
            problems.append(
                f"module {spec.name!r} does not say whether it is per tenant: say tenancy=PER_TENANT, or "
                "tenancy=app_wide(reason=...) where every tenant has the same"
            )
        else:
            problems.extend(_misplaced(spec, said.per_tenant, homes, bound))
    return f"{'; '.join(problems)} {_RECIPE}" if problems else None


__all__ = [
    "PER_TENANT",
    "TENANT_HEADER",
    "ModuleTenancy",
    "NoTenantError",
    "NotAMemberError",
    "Tenancy",
    "TenantAccess",
    "TenantRequiredError",
    "app_wide",
    "chosen_tenant",
    "is_per_tenant",
    "is_tenant_scoped",
    "module_tenancy",
    "tenancy_refusal",
]
