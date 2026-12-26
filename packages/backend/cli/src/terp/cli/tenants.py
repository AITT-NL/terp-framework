"""``terp tenant``: open and close the tenants of an app, and say who belongs to them (ADR 0284).

The first tenant of an app has to come from somewhere: until somebody belongs to one, nobody can
work in a module that is per tenant. These commands need no sign-in, only the database, and take
what an operator has: the name of a tenant, an e-mail address, the name of a role. They write
through the same audited services as the routes.
"""

from __future__ import annotations

import argparse
import contextlib
import pathlib
import uuid
from collections.abc import Callable, Iterator, Sequence
from typing import TYPE_CHECKING

from fastapi import FastAPI
from pydantic import ValidationError
from sqlmodel import Session

from terp.cli._subjects import load_app_for_cli, resolve_subject
from terp.cli.module_roles import _resolve_rank
from terp.core import AppError, NotFoundError
from terp.core.db import get_session

if TYPE_CHECKING:
    from terp.capabilities.tenancy.members import Tenant

_PAGE = 200


@contextlib.contextmanager
def _opened(app_ref: str, app_root: str | pathlib.Path) -> Iterator[tuple[FastAPI, Session]]:
    """The composed app and a session on its database, or why this app has no tenants to manage."""
    from terp.capabilities.tenancy.members import Memberships

    app = load_app_for_cli(app_ref, app_root)
    if not isinstance(getattr(app.state, "terp_tenancy", None), Memberships):
        raise SystemExit(
            "this app keeps no tenants of its own: it says no create_app(tenancy=Memberships(...)). "
            "See: terp guide tenancy"
        )
    with contextlib.closing(get_session()) as gen:
        try:
            yield app, next(gen)
        except AppError as refused:
            raise SystemExit(str(refused)) from refused


def _named(name: str) -> str:
    """*name* as the routes would keep it, or why they would refuse it."""
    from terp.capabilities.tenancy.members.schemas import TenantCreate

    try:
        return TenantCreate(name=name).name
    except ValidationError as refused:
        raise SystemExit(f"{name!r} is no name for a tenant: {refused.errors()[0]['msg']}") from None


def _found(session: Session, tenant: str) -> Tenant:
    """The tenant with this name or id, or a refusal that lists the ones there are."""
    from terp.capabilities.tenancy.members import TenantsService

    service, tenant = TenantsService(), tenant.strip()
    found = service.named(session, tenant)
    with contextlib.suppress(ValueError, NotFoundError):
        by_id = service.get(session, uuid.UUID(tenant))
        if found is not None and found.id != by_id.id:
            raise SystemExit(f"{tenant!r} is the id of tenant {by_id.name!r} and the name of another one ({found.id})")
        found = by_id
    if found is not None:
        return found
    rows, total = service.list(session, skip=0, limit=20)
    known = "\n".join(f"  {row.name}" for row in rows) or "  (none yet)"
    more = f"\n  and {total - len(rows)} more" if total > len(rows) else ""
    raise SystemExit(f"there is no tenant named {tenant!r}. This app has:\n{known}{more}")


def _who(app: FastAPI, session: Session, subject: str, *, may_be_gone: bool = False) -> tuple[uuid.UUID, str]:
    """The account *subject* names, looked up where the routes look it up. An id is always an id."""
    from terp.capabilities.identity import ServiceAccountService

    accounts, subject = app.state.terp_tenancy.accounts, subject.strip()
    if "@" in subject:
        if (person := accounts.account_id(session, subject)) is None:
            raise SystemExit(f"no user with email {subject!r}")
        if ServiceAccountService().ids_named(session, subject):
            raise SystemExit(f"{subject!r} is an e-mail address and the name of a service account: pass the id")
        return person, f"user {subject!r}"
    found, label = resolve_subject(session, subject)
    if not may_be_gone and found not in accounts.account_names(session, [found]):
        raise SystemExit(f"there is no account with the id {found}")
    return found, label


def tenant_create_command(
    name: str,
    *,
    admin: str | None = None,
    id: uuid.UUID | None = None,
    app_ref: str = "app.main:app",
    app_root: str | pathlib.Path = ".",
) -> str:
    """Open the tenant *name*, with *admin* as its administrator; *id* where its rows exist already."""
    from terp.capabilities.tenancy.members import TenantsService

    with _opened(app_ref, app_root) as (app, session):
        first = label = None
        role = app.state.terp_control_plane.permissions.administrator_role
        if admin is not None:
            subject, label = _who(app, session, admin)
            first = subject, role.rank
        tenant = TenantsService().open(session, _named(name), first=first, id=id)
        said = f"opened tenant {tenant.name!r} ({tenant.id})"
        if label is None:
            return f"{said}\n  Nobody belongs to it yet: terp tenant member add {tenant.name!r} <e-mail> {role.name}"
        return f"{said} with {label} as its {role.name}"


def tenant_list_command(*, app_ref: str = "app.main:app", app_root: str | pathlib.Path = ".") -> str:
    """Every tenant of the app, whether it is open, and how many belong to it."""
    from terp.capabilities.tenancy.members import TenantsService

    service, lines, skip = TenantsService(), [], 0
    with _opened(app_ref, app_root) as (_, session):
        while rows := service.list(session, skip=skip, limit=_PAGE)[0]:
            counts = service.member_counts(session, [row.id for row in rows])
            lines += [
                f"  {row.name}  ({row.id})  {'open' if row.is_active else 'closed'}, "
                f"{counts.get(row.id, 0)} member(s)"
                for row in rows
            ]
            skip += len(rows)
    return "tenants:\n" + "\n".join(lines) if lines else "this app has no tenants yet: terp tenant create <name>"


def tenant_state_command(
    tenant: str, *, open: bool, app_ref: str = "app.main:app", app_root: str | pathlib.Path = "."
) -> str:
    """Close *tenant*, so nobody works in it any more, or open it again. Its rows stay either way."""
    from terp.capabilities.tenancy.members import TenantsService
    from terp.capabilities.tenancy.members.schemas import TenantUpdate

    word = "open" if open else "closed"
    with _opened(app_ref, app_root) as (_, session):
        found = _found(session, tenant)
        if found.is_active == open:
            return f"tenant {found.name!r} is {word} already"
        TenantsService().update(session, found.id, TenantUpdate(version=found.version, is_active=open))
        return f"tenant {found.name!r} is {word} now; it kept its people and its rows"


def tenant_rename_command(
    tenant: str, name: str, *, app_ref: str = "app.main:app", app_root: str | pathlib.Path = "."
) -> str:
    """Give *tenant* another name. Its id, its people and its rows stay."""
    from terp.capabilities.tenancy.members import TenantsService
    from terp.capabilities.tenancy.members.schemas import TenantUpdate

    with _opened(app_ref, app_root) as (_, session):
        found = _found(session, tenant)
        before = found.name
        renamed = TenantsService().update(session, found.id, TenantUpdate(version=found.version, name=_named(name)))
        return f"tenant {before!r} is called {renamed.name!r} now"


def tenant_member_add_command(
    tenant: str, subject: str, role: str, *, app_ref: str = "app.main:app", app_root: str | pathlib.Path = "."
) -> str:
    """Let *subject* belong to *tenant* with *role*, or give them that role when they already do."""
    from terp.capabilities.tenancy import tenant_context
    from terp.capabilities.tenancy.members import MembersService

    with _opened(app_ref, app_root) as (app, session):
        rank = _resolve_rank(app.state.terp_control_plane, role)
        found = _found(session, tenant)
        subject_id, label = _who(app, session, subject)
        with tenant_context(found.id):
            MembersService().give(session, subject_id, rank)
        return f"{label} ({subject_id}) is {role} in tenant {found.name!r}"


def tenant_member_remove_command(
    tenant: str, subject: str, *, app_ref: str = "app.main:app", app_root: str | pathlib.Path = "."
) -> str:
    """Take *subject* out of *tenant*. It counts from their next request on."""
    from terp.capabilities.tenancy import tenant_context
    from terp.capabilities.tenancy.members import MembersService

    service = MembersService()
    with _opened(app_ref, app_root) as (app, session):
        found = _found(session, tenant)
        subject_id, label = _who(app, session, subject, may_be_gone=True)
        with tenant_context(found.id):
            if (member := service.of(session, subject_id)) is None:
                return f"{label} did not belong to tenant {found.name!r}; nothing to remove"
            service.delete(session, member.id)
        return f"{label} ({subject_id}) no longer belongs to tenant {found.name!r}"


def tenant_member_list_command(
    tenant: str, *, app_ref: str = "app.main:app", app_root: str | pathlib.Path = "."
) -> str:
    """Who belongs to *tenant*, and with which role."""
    from terp.capabilities.tenancy import tenant_context
    from terp.capabilities.tenancy.members import MembersService

    service, lines, skip = MembersService(), [], 0
    with _opened(app_ref, app_root) as (app, session):
        roles = {role.rank: role.name for role in app.state.terp_control_plane.permissions.roles}
        found = _found(session, tenant)
        with tenant_context(found.id):
            while rows := service.list(session, skip=skip, limit=_PAGE)[0]:
                names = app.state.terp_tenancy.accounts.account_names(session, [row.subject_id for row in rows])
                lines += [
                    f"  {names.get(row.subject_id, row.subject_id)}  "
                    + roles.get(row.role, f"rank {row.role}  [stale: this app declares no such role]")
                    for row in rows
                ]
                skip += len(rows)
        if not lines:
            return f"nobody belongs to tenant {found.name!r} yet"
        return f"members of tenant {found.name!r}:\n" + "\n".join(lines)


def add_parser(subcommands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add ``terp tenant`` to the command line."""

    def command(parent: argparse._SubParsersAction, name: str, about: str, *asks: Sequence[str]) -> argparse.ArgumentParser:
        parser = parent.add_parser(name, help=about)
        for argument, explained in asks:
            parser.add_argument(argument, help=explained)
        parser.add_argument(
            "--app", default="app.main:app", help="Dotted module:attribute of the FastAPI app (default: app.main:app)"
        )
        parser.add_argument("--app-root", default=".", help="App root placed first on sys.path (default: .)")
        return parser

    named = ("tenant", "The name of the tenant, or its id")
    who = ("subject", "A user email, a service-account name, or a subject UUID")
    tenant = subcommands.add_parser("tenant", help="Open and close the tenants of the app, and say who belongs to them")
    commands = tenant.add_subparsers(dest="tenant_command", required=True)
    create = command(commands, "create", "Open a new tenant (audited)", ("name", "What to call it"))
    create.add_argument("--admin", help="Who runs it from the start: a user email or a service-account name")
    create.add_argument(
        "--id", type=uuid.UUID, help="Its id, for a tenant whose rows exist already. Left out, it gets a new one"
    )
    command(commands, "list", "List every tenant, whether it is open and how many belong to it")
    command(commands, "rename", "Give a tenant another name (audited)", named, ("name", "What to call it from now on"))
    command(commands, "close", "Close a tenant: nobody works in it any more, and its rows stay", named)
    command(commands, "open", "Open a closed tenant again", named)
    member = commands.add_parser("member", help="Say who belongs to a tenant, and with which role")
    members = member.add_subparsers(dest="tenant_member_command", required=True)
    command(
        members, "add", "Add somebody to a tenant, or change their role in it (audited)",
        named, who, ("role", "A role name the app declares"),
    )
    command(members, "remove", "Take somebody out of a tenant (audited)", named, who)
    command(members, "list", "List who belongs to a tenant", named)


def run(args: argparse.Namespace) -> str:
    """Do what ``terp tenant ...`` asked."""
    where = {"app_ref": args.app, "app_root": args.app_root}
    if args.tenant_command == "member":
        members: dict[str, Callable[[], str]] = {
            "add": lambda: tenant_member_add_command(args.tenant, args.subject, args.role, **where),
            "remove": lambda: tenant_member_remove_command(args.tenant, args.subject, **where),
            "list": lambda: tenant_member_list_command(args.tenant, **where),
        }
        return members[args.tenant_member_command]()
    commands: dict[str, Callable[[], str]] = {
        "create": lambda: tenant_create_command(args.name, admin=args.admin, id=args.id, **where),
        "list": lambda: tenant_list_command(**where),
        "rename": lambda: tenant_rename_command(args.tenant, args.name, **where),
        "close": lambda: tenant_state_command(args.tenant, open=False, **where),
        "open": lambda: tenant_state_command(args.tenant, open=True, **where),
    }
    return commands[args.tenant_command]()


__all__ = [
    "add_parser",
    "run",
    "tenant_create_command",
    "tenant_list_command",
    "tenant_member_add_command",
    "tenant_member_list_command",
    "tenant_member_remove_command",
    "tenant_rename_command",
    "tenant_state_command",
]
