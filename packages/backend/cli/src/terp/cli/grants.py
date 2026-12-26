"""``terp grant`` — assign, list, compare and revoke a subject's permission grants.

Terp has had per-subject permission grants since ADR 0013, and almost nobody uses
them. The reason is not that operators prefer broad roles; it is that granting was
the expensive option:

- it needed an **admin token**, so you had to already be the thing you were trying
  to avoid needing;
- it needed the subject's **UUID**, which nobody has — people have an email address
  or the name of an integration;
- it needed the **exact permission string**, and nothing anywhere would tell you
  which strings the app actually checks.

Faced with that, the rational move is to bump the account to a role that already
clears the check and move on. Least privilege loses to a ten-second workaround every
time. So this command removes all three costs: it resolves a subject from an email or
a service-account name, it validates the permission against the app's own catalog and
*prints the catalog* when you get it wrong, and it writes through the audited
``AccessService`` chokepoint without an HTTP round trip.

It deliberately does **not** grow a ``--force`` for an unknown permission. A grant of
a string the app never checks is not a lenient grant, it is a silent no-op — and the
person who wrote it will believe the integration is authorized until it is not.
"""

from __future__ import annotations

import contextlib
import pathlib
from collections.abc import Sequence

from fastapi import FastAPI
from sqlmodel import Session

from terp.cli._subjects import load_app_for_cli, resolve_subject
from terp.core.db import get_session
from terp.core.permissions import PermissionModel, Role
from terp.core.platform_permissions import PREFIX, platform_permissions


def _catalog(app: FastAPI, *, to_give: bool = False) -> dict[str, str]:
    """The app's declared permissions, name -> minimum role name; *to_give*, where a grant does something.

    Read off the composed app's control plane rather than a static list, so the
    command can only ever offer permissions this app really enforces.
    """
    plane = getattr(getattr(app, "state", None), "terp_control_plane", None)
    if plane is None:
        raise SystemExit(
            "the app exposes no control plane (create_app records it on app.state) — "
            "pass a terp app factory, e.g. --app app.main:build"
        )
    model = plane.permissions
    known = {} if to_give else {name: role.name for name, role in _left_unsaid(model).items()}
    return known | {
        permission.name: permission.min_role.name
        for permission in model.catalog
        if permission.grantable or not to_give
    }


def _left_unsaid(model: PermissionModel) -> dict[str, Role]:
    """Every right of the framework, with the role that holds it where the app says nothing."""
    if not model.roles:
        return {}
    return {asked.name: model.administrator_role for asked in platform_permissions()}


def _held_by_role(app: FastAPI, name: str) -> str | None:
    """Why nobody can be granted *name* although the app knows it: a role holds it (ADR 0283)."""
    model = app.state.terp_control_plane.permissions
    held = _left_unsaid(model)
    held |= {permission.name: permission.held_from for permission in model.catalog}
    if (role := held.get(name)) is None:
        return None
    where = "PermissionModel(platform=...)" if name.startswith(PREFIX) else "its declaration"
    return (
        f"{name!r} comes with the role {role.name!r} in this app, so nobody gets it by a grant. To "
        f"let it be granted as well, give it a lower min_role in {where} "
        "— see: terp guide permissions"
    )


def _resolve_permission(app: FastAPI, catalog: dict[str, str], permission: str) -> str:
    """Check *permission* against the app's catalog, or fail listing the choices.

    The error is the feature: "unknown permission" alone sends the reader back to
    grepping the source, which is the moment they give up and widen the role instead.
    """
    if permission in catalog:
        return permission
    if by_role := _held_by_role(app, permission):
        raise SystemExit(by_role)
    known = "\n".join(
        f"  {name}  (needs role {min_role} or higher)"
        for name, min_role in sorted(catalog.items())
    )
    raise SystemExit(
        f"unknown permission {permission!r}. This app declares:\n{known}\n\n"
        "A grant of a permission the app never checks is a silent no-op, so it is "
        "refused rather than stored."
    )


def _without_effect(
    app: FastAPI, session: Session, subject: str, permission: str
) -> str | None:
    """Why the subject's own role keeps a grant of *permission* from working, else None.

    Only answerable for subjects that carry a rank of their own — a bare UUID or a
    group has none, and for those the question belongs to whatever the id resolves to.
    """
    plane = app.state.terp_control_plane
    # The caller resolved *permission* against this same catalog, so the lookup cannot
    # miss — an undeclared permission never reaches this point.
    declared = next(p for p in plane.permissions.catalog if p.name == permission)

    rank: int | None = None
    if "@" in subject:
        from terp.capabilities.users import UsersService

        user = UsersService().get_by_email(session, subject)
        rank = None if user is None else user.role
    else:
        from terp.capabilities.identity import ServiceAccountService

        account = ServiceAccountService().get_by_name(session, subject)
        rank = None if account is None else account.role

    if rank is None:
        return None
    if not plane.permissions.has_rank(rank):
        return (
            f"this app declares no role with rank {rank}, the one this subject has. The grant "
            "is stored but will not take effect until the subject gets a role the app declares."
        )
    if declared.held_from is not None and rank >= declared.held_from.rank:
        return (
            f"this subject is {plane.permissions.role_for_rank(rank).name}, and that role holds "
            f"{permission!r} already. The grant is stored, and counts when the role changes."
        )
    if rank >= declared.min_role.rank:
        return None
    return (
        f"{permission!r} requires role {declared.min_role.name} or higher and this subject is "
        f"{plane.permissions.role_for_rank(rank).name} (rank {rank}). The grant is stored but "
        "will not take effect until the subject's role rank reaches that minimum."
    )


def grant_add_command(
    subject: str,
    permission: str,
    *,
    app_ref: str = "app.main:app",
    app_root: str | pathlib.Path = ".",
) -> str:
    """Grant *permission* to *subject*, audited and idempotent."""
    app = load_app_for_cli(app_ref, app_root)
    catalog = _catalog(app, to_give=True)
    name = _resolve_permission(app, catalog, permission)

    from terp.capabilities.access import AccessService
    from terp.core import AppError

    with contextlib.closing(get_session()) as gen:
        session = next(gen)
        subject_id, label = resolve_subject(session, subject)
        try:
            AccessService().grant(session, subject_id, name)
        except AppError as exc:
            raise SystemExit(f"could not grant {name!r} to {label}: {exc}") from exc
        reason = _without_effect(app, session, subject, name)
    granted = f"granted {name!r} to {label} ({subject_id})"
    if reason is None:
        return granted
    # The guard checks rank before it checks grants, so such a grant is stored but can
    # never fire. Saying so here is the whole point of the command: a grant that silently
    # does nothing is worse than no grant, because the operator walks away believing the
    # integration is authorized.
    return f"{granted}\n  WARNING: {reason}"


def grant_revoke_command(
    subject: str,
    permission: str,
    *,
    app_ref: str = "app.main:app",
    app_root: str | pathlib.Path = ".",
) -> str:
    """Revoke *permission* from *subject*.

    The permission is **not** validated against the catalog here: a permission the app
    has since stopped declaring is exactly the stale grant you most want to be able to
    clean up.
    """
    load_app_for_cli(app_ref, app_root)

    from terp.capabilities.access import AccessService

    with contextlib.closing(get_session()) as gen:
        session = next(gen)
        subject_id, label = resolve_subject(session, subject)
        removed = AccessService().revoke(session, subject_id, permission)
    if not removed:
        return f"{label} did not hold {permission!r}; nothing to revoke"
    return f"revoked {permission!r} from {label} ({subject_id})"


def _held(subject: str) -> tuple[str, set[str]]:
    """Use the same subject resolution and group expansion for both inventory commands."""
    from terp.capabilities.access import AccessService

    with contextlib.closing(get_session()) as gen:
        session = next(gen)
        subject_id, label = resolve_subject(session, subject)
        return f"{label} ({subject_id})", AccessService().permissions_for(session, subject_id)


def grant_check_command(
    subject: str,
    permissions: Sequence[str],
    *,
    exact: bool = False,
    app_ref: str = "app.main:app",
    app_root: str | pathlib.Path = ".",
) -> str:
    """Compare direct and inherited grants. This makes no authorization decision."""
    expected = {permissions} if isinstance(permissions, str) else set(permissions)
    if not expected and not exact:
        raise SystemExit("Name at least one expected permission, or use --exact to check for none.")
    app = load_app_for_cli(app_ref, app_root)
    catalog = _catalog(app)
    for name in sorted(expected):
        _resolve_permission(app, catalog, name)
    _, held = _held(subject)
    missing = expected - held
    extra = held - expected if exact else set()
    differences = []
    if missing:
        differences.append("missing " + ", ".join(map(repr, sorted(missing))))
    if extra:
        differences.append("unexpected " + ", ".join(map(repr, sorted(extra))))
    if differences:
        raise SystemExit("Grant mismatch\n" + "\n".join(differences))
    return "Grant inventory matches. Role, account status and route access were not checked."


def grant_list_command(
    subject: str,
    *,
    app_ref: str = "app.main:app",
    app_root: str | pathlib.Path = ".",
) -> str:
    """List everything *subject* holds — the answer to "why can it do that?".

    Grants inherited through group membership are included, because the question being
    asked is what this subject can do, not which rows happen to name it.
    """
    app = load_app_for_cli(app_ref, app_root)
    catalog, useful = _catalog(app), _catalog(app, to_give=True)
    no_effect = {
        True: "   [no effect: a role holds it in this app, and no grant gives it]",
        False: "   [stale: this app no longer declares it]",
    }

    label, held = _held(subject)
    if not held:
        return f"{label} holds no permission grants"
    lines = "\n".join(
        f"  {name}"
        + ("" if name in useful else no_effect[name in catalog])
        for name in sorted(held)
    )
    return f"{label} holds:\n{lines}"
