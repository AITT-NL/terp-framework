"""``terp user create`` — provision (or confirm) a user straight against the app's store.

Closes the first-administrator bootstrap: the ``/users`` API cannot mint the
*first* administrator (no admin exists yet to authorize the call), so an operator needs an
out-of-band seam. This builds the app (so ``create_app`` has configured the engine and the
durable audit sink), opens a session on the live database, and provisions through the
audited :class:`~terp.capabilities.users.UsersService` chokepoint — so even the bootstrap
admin lands an audit row and is held to the app's ``PasswordPolicy``.

The password is read from an environment variable (default ``TERP_USER_PASSWORD``) or an
interactive prompt — never a command-line argument, so it cannot leak into shell history or
the process table. Re-running for an existing email is a no-op (idempotent).
"""

from __future__ import annotations

import contextlib
import getpass
import os
import pathlib
from collections.abc import Callable

from fastapi import FastAPI

from terp.cli._appref import load_app, push_app_root
from terp.core import Roles
from terp.core.db import get_session

_ROLE_ALIASES = {
    "viewer": int(Roles.VIEWER),
    "editor": int(Roles.EDITOR),
    "admin": int(Roles.ADMIN),
}


def resolve_role(value: str | None, app: FastAPI | None = None) -> int:
    """Resolve a ``--role`` value: the name of a role *app* declares, or an integer rank.

    ``None`` is the role that runs the app (ADR 0283). Without a composed app the names are
    the framework's own ladder's.
    """
    plane = None if app is None else getattr(app.state, "terp_control_plane", None)
    ranks = _ROLE_ALIASES if plane is None else {role.name: role.rank for role in plane.permissions.roles}
    if value is None:
        return ranks["admin"] if plane is None else plane.permissions.administrator_role.rank
    key = value.strip()
    if key in ranks:
        return ranks[key]
    # Written with other capitals it still names a role, unless the app has two such names.
    alike = {rank for name, rank in ranks.items() if name.lower() == key.lower()}
    # The framework's three names go on meaning their rank in an app that has a role there.
    alike = alike or {_ROLE_ALIASES.get(key.lower())}.intersection(ranks.values())
    if len(alike) == 1:
        return alike.pop()
    try:
        rank = int(value)
    except ValueError:
        raise SystemExit(
            f"--role must be {' / '.join(sorted(ranks, key=ranks.__getitem__))} or an integer rank, not {value!r}"
        ) from None
    if rank < 0:
        raise SystemExit("--role rank must be >= 0")
    return rank


def refuse_undeclared_role(app: FastAPI, rank: int) -> None:
    """Refuse *rank* unless *app* declares a role with it: that account could not sign in."""
    plane = getattr(app.state, "terp_control_plane", None)
    if plane is None or plane.permissions.has_rank(rank):
        return
    declared = ", ".join(
        f"{role.name!r} ({role.rank})" for role in sorted(plane.permissions.roles, key=lambda role: role.rank)
    )
    raise SystemExit(f"this app declares no role with rank {rank}; it declares {declared}")


def read_password(env_var: str) -> str:
    """Read the new password from *env_var*, falling back to an interactive prompt."""
    password = os.environ.get(env_var)
    if password:
        return password
    return getpass.getpass("New user password: ")


def create_user_command(
    email: str,
    *,
    role: str | None = None,
    app_ref: str = "app.main:app",
    app_root: str | pathlib.Path = ".",
    password_env: str = "TERP_USER_PASSWORD",  # noqa: S107 - the env var *name*, not a secret
    password_reader: Callable[[str], str] = read_password,
) -> str:
    """Build *app_ref*, then create (or confirm) user *email* with *role*, audited.

    Idempotent: an already-present email is reported and left unchanged. The password comes
    from *password_env* or an interactive prompt via *password_reader* (injected in tests),
    and its strength is enforced by the ``UsersService`` write chokepoint — a weak password
    fails closed as a clean CLI error.
    """
    push_app_root(app_root)
    app = load_app(app_ref)

    from terp.capabilities.users import UserProvision, UsersService
    from terp.core import AppError

    rank = resolve_role(role, app)
    refuse_undeclared_role(app, rank)
    service = UsersService()
    with contextlib.closing(get_session()) as gen:
        session = next(gen)
        existing = service.get_by_address(session, email)  # one mailbox, in any spelling
        if existing is not None:
            return f"user {existing.email!r} already exists (id {existing.id}); left unchanged"
        password = password_reader(password_env)
        try:
            user = service.create(
                session, UserProvision(email=email, password=password, role=rank)
            )
        except AppError as exc:
            raise SystemExit(f"could not create user {email!r}: {exc}") from exc
    return f"created user {email!r} (id {user.id}, role rank {rank})"
