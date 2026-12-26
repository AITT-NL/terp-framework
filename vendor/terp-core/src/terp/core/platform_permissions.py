"""The authorities the framework's own packages ask for, and who holds them in an app (ADR 0283).

A package cannot know an app's roles. So its policy names an authority, such as
``terp.audit.read``, and the app's :class:`~terp.core.PermissionModel` says who holds it. An app that says nothing
gives each one to its administrator role, and :data:`SIGNED_IN` is every role the app declares.

Both are resolved against the app's own ladder. An unresolved one refuses everybody.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # permissions imports this file
    from terp.core.permissions import Permission, Role


@dataclass(frozen=True)
class PlatformPermission:
    """An authority a framework package asks for by name, without naming a role.

    Declared once, with :func:`platform_permission`, by the package whose routes ask for it.
    """

    name: str
    label: str
    #: The authority somebody who has this one also has: who manages accounts sees them.
    includes: str | None = None

    def assign(self, held_from: Role, *, min_role: Role | None = None) -> Permission:
        """Say who holds this authority in the app, for ``PermissionModel(platform=...)``.

        Every role from *held_from* up holds it. With a lower *min_role*, somebody from that
        role up can also get it as a grant, as with any permission of the app::

            PermissionModel(platform=(AUDIT_READ.assign(ADMIN, min_role=VIEWER),))
        """
        from terp.core.permissions import Permission

        return Permission(
            self.name, min_role=min_role or held_from, label=self.label, held_from=held_from
        )


@dataclass(frozen=True)
class SignedIn:
    """The requirement every role the app declares meets. Use :data:`SIGNED_IN`.

    With *rather*, it is the role of that name in an app that declares one.
    """

    #: No role can have this name: it has a space in it.
    rather: str = "signed in"


#: What every name here starts with. An app cannot declare one, so a permission an app already
#: has never opens a route of the framework.
PREFIX = "terp."

#: For a route everybody with an account may use, whatever the app calls its lowest role.
SIGNED_IN = SignedIn()

_declared: dict[str, PlatformPermission] = {}


def platform_permission(
    name: str, *, label: str, includes: PlatformPermission | None = None
) -> PlatformPermission:
    """Declare the authority *name* for a framework package's routes.

    Declaring the same one again gives the same answer. Another label for a declared name is
    refused, because a view could then explain one authority and the guard ask for another.
    """
    if not name.startswith(PREFIX) or not label.strip():
        raise ValueError(
            f"platform permission {name!r} needs a name that starts with {PREFIX!r}, and a label "
            "that an administrator can read"
        )
    asked = PlatformPermission(name, label, None if includes is None else includes.name)
    if _declared.setdefault(name, asked) != asked:
        raise ValueError(f"platform permission {name!r} is declared twice, in two ways")
    return asked


def platform_permissions() -> tuple[PlatformPermission, ...]:
    """Every authority a loaded package declared, by name."""
    return tuple(_declared[name] for name in sorted(_declared))


def included(name: str) -> str | None:
    """The authority that comes with *name*, if one does."""
    return None if (declared := _declared.get(name)) is None else declared.includes


def checked_platform(
    permissions: Sequence[Permission], platform: Sequence[Permission], administrator: Role
) -> tuple[Permission, ...]:
    """What the app assigns of the framework's authorities, with what each one includes.

    An app that lets a role manage accounts and says nothing about seeing them means both. So
    the included one is held, and can be granted, wherever the one that includes it is. That
    goes for managing which the app leaves to its administrator as well.
    """
    if reserved := [p.name for p in permissions if p.name.startswith(PREFIX)]:
        raise ValueError(
            f"names that start with {PREFIX!r} are the framework's: {reserved}. Say who holds "
            "one with PermissionModel(platform=(<PERMISSION>.assign(<role>),))"
        )
    assigned = {}
    for permission in platform:
        if permission.held_from is None or permission.name not in _declared:
            raise ValueError(
                f"platform={permission.name!r} is no authority of a loaded framework package; "
                "write it as <PERMISSION>.assign(<role>), with the constant of that package"
            )
        assigned[permission.name] = permission
    for name, declared in _declared.items():
        inner = declared.includes
        if inner is not None and (name in assigned or inner in assigned):
            outer = assigned.get(name) or declared.assign(administrator)
            own = assigned.get(inner) or _declared[inner].assign(administrator)
            assigned[inner] = replace(
                own,
                min_role=min(own.min_role, outer.min_role, key=_rank),
                held_from=min(own.held_from, outer.held_from, key=_rank),
            )
    return tuple(assigned.values())


def _rank(role: Role) -> int:
    return role.rank


__all__ = [
    "PREFIX",
    "PlatformPermission",
    "SIGNED_IN",
    "SignedIn",
    "checked_platform",
    "included",
    "platform_permission",
    "platform_permissions",
]
