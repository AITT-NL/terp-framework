"""Typed permission model primitives for the app control plane.

The first control-plane slice keeps the existing three-tier role ladder working
while adding the typed objects future modules should reference. Authority is an
object here, never a string in module code.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from enum import Enum, IntEnum

from terp.core.authority_projection import (
    ModuleRankProjector,
    PermissionProjector,
    project_module_ranks,
    project_permissions,
    register_module_rank_projector,
    register_permission_projector,
    registered_module_rank_projectors,
    registered_permission_projectors,
    reset_module_rank_projectors,
    reset_permission_projectors,
)
from terp.core.platform_permissions import (
    PREFIX,
    PlatformPermission,
    SignedIn,
    checked_platform,
    included,
    platform_permissions,
)


def _is_token(value: str) -> bool:
    """True for simple authority tokens (letters/digits/underscore/hyphen)."""
    return bool(value) and value.replace("_", "").replace("-", "").isalnum()


@dataclass(frozen=True, order=True)
class Role:
    """A named, ordered role tier in a consumer's permission model."""

    name: str
    rank: int

    def __post_init__(self) -> None:
        if not _is_token(self.name):
            raise ValueError(f"Role.name must be a simple token, got {self.name!r}")


class LabelCoverage(str, Enum):
    """How strictly an app requires its declarations to carry a human label.

    The same three-state shape as :class:`~terp.core.operations.OperationCoverage`, and for
    the same reason. A permission name is a dotted token addressed to a machine:
    ``notes.delete`` tells a person who already knows the codebase what holding it buys and
    tells everyone else nothing. ADR 0102 solved that for routes by giving each one a
    source-language sentence, and a permission has exactly the same reader — the
    administrator deciding whether to tick it — with no such field until now.

    ``STRICT`` is the state in which a permission editor can promise that every row it shows
    is explained. ``OFF`` is the default because turning the requirement on before
    declarations carry labels would refuse the boot of every app that has any — the same
    reason ADR 0102 gives about its own coverage flip. ``WARN`` is the staging step and
    afterwards the documented escape; ``OFF`` is honest about offering no guarantee at all.

    Whether ``STRICT`` should become the default is deliberately **not** claimed here.
    ADR 0102 only calls strict *its* destination default because that was settled and
    recorded as an amendment; the same question for labels is open, and is listed as such in
    ADR 0121. A docstring is the wrong place to decide it.
    """

    #: Labels are honored where present and never required (the default).
    OFF = "off"
    #: Unlabelled declarations are reported for a view to surface; the boot proceeds.
    WARN = "warn"
    #: A declared permission with no label fails the boot.
    STRICT = "strict"


@dataclass(frozen=True)
class Permission:
    """A named right, granted to people from ``min_role`` up.

    ``label`` is one sentence saying what *holding* this permission buys, in the source
    language — the text a permission editor puts beside the row it is asking an administrator
    to tick. It is optional in the constructor and gated by :class:`LabelCoverage` instead,
    which is deliberate on two counts: requiring it outright would break every existing call
    site for a field nothing renders yet, and the framework already has one proven way to
    stage exactly this kind of requirement (ADR 0102).

    It is a different question from an ``OperationDefinition`` label, which says what one
    *route* does. A permission is usually the authority behind several routes, and "Delete a
    note" is not an answer to "what does holding ``notes.delete`` mean".

    ``held_from`` is the role from which up the role itself holds the permission, so nobody
    has to grant it there (ADR 0283). Below it, down to ``min_role``, a grant is needed.
    Without it everybody needs the grant, administrators too.
    """

    name: str
    min_role: Role
    label: str = ""
    held_from: Role | None = None

    def __post_init__(self) -> None:
        if not self.name or any(not _is_token(part) for part in self.name.split(".")):
            raise ValueError(f"Permission.name must be a dotted token, got {self.name!r}")
        if self.label != self.label.strip():
            raise ValueError(
                f"Permission.label must not be padded with whitespace, got {self.label!r} "
                f"for {self.name!r}"
            )
        if self.held_from is not None and self.held_from.rank < self.min_role.rank:
            raise ValueError(
                f"permission {self.name!r} is held from role {self.held_from.name!r}, which ranks "
                f"below its min_role {self.min_role.name!r}: those people could not use it"
            )

    def same_authority(self, other: Permission) -> bool:
        """Whether both let the same people in. A label may differ; it admits nobody."""
        return (self.name, self.min_role, self.held_from) == (other.name, other.min_role, other.held_from)

    @property
    def grantable(self) -> bool:
        """Whether a grant changes anything: somebody clears the floor and does not hold it."""
        return self.held_from is None or self.held_from.rank > self.min_role.rank


@dataclass(frozen=True)
class AuthorizationRequirement:
    """The normalized form used by ``Policy`` and boot validation."""

    kind: str
    name: str
    min_rank: int
    #: The rank from which up a named permission needs no grant (``Permission.held_from``).
    held_rank: int | None = None
    #: Grants that give this one too, each with the rank that can use it: managing includes seeing.
    included_in: tuple[tuple[str, int], ...] = ()
    #: The right of the framework that this role answers, for ``/me``. It decides nothing.
    asked_as: str | None = field(default=None, compare=False, repr=False)

    @classmethod
    def from_role(cls, role: Role) -> AuthorizationRequirement:
        return cls(kind="role", name=role.name, min_rank=role.rank)

    @classmethod
    def unresolved(cls, kind: str, name: str) -> AuthorizationRequirement:
        """One only the app's own ladder can answer. Until it does, no rank clears it."""
        return cls(kind=kind, name=name, min_rank=sys.maxsize)

    @classmethod
    def from_permission(cls, permission: Permission) -> AuthorizationRequirement:
        return cls(
            kind="permission",
            name=permission.name,
            min_rank=permission.min_role.rank,
            held_rank=None if permission.held_from is None else permission.held_from.rank,
        )

    @property
    def label(self) -> str:
        return f"{self.kind}:{self.name}"


VIEWER = Role("viewer", rank=10)
EDITOR = Role("editor", rank=20)
ADMIN = Role("admin", rank=30)


def role_from_rank(rank: int) -> Role:
    """Return the default role object matching a legacy rank."""
    if rank == VIEWER.rank:
        return VIEWER
    if rank == EDITOR.rank:
        return EDITOR
    if rank == ADMIN.rank:
        return ADMIN
    raise ValueError(f"no default Role is registered for rank {rank}")


@dataclass(frozen=True)
class PermissionModel:
    """The central registry of authority objects for one application.

    ``administrator`` is the role that runs the app: it holds every authority a framework
    package asks for, unless ``platform`` gives one to another role (ADR 0283). Without it
    that is the role named ``admin``, or else the highest one.
    """

    roles: Sequence[Role] = field(default_factory=lambda: (VIEWER, EDITOR, ADMIN))
    permissions: Sequence[Permission] = field(default_factory=tuple)
    label_coverage: LabelCoverage = LabelCoverage.OFF
    administrator: Role | None = None
    #: Who holds an authority of a framework package: ``AUDIT_READ.assign(ADMIN, min_role=VIEWER)``.
    platform: Sequence[Permission] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        object.__setattr__(self, "label_coverage", LabelCoverage(self.label_coverage))
        roles = tuple(self.roles)
        permissions = tuple(self.permissions)
        platform = tuple(self.platform)
        role_names = _index_unique(roles, key=lambda role: role.name, label="role")
        role_ranks = _index_unique(roles, key=lambda role: role.rank, label="role rank")
        registered_roles = set(role_names.values())
        if self.administrator is not None and self.administrator not in registered_roles:
            raise ValueError(
                f"the administrator role {self.administrator.name!r} is not one of the declared roles"
            )
        for permission in (*permissions, *platform):
            for role in filter(None, (permission.min_role, permission.held_from)):
                if role not in registered_roles:
                    raise ValueError(
                        f"permission {permission.name!r} references unregistered role {role.name!r}"
                    )
        by_name = lambda permission: permission.name  # noqa: E731
        _index_unique((*permissions, *platform), key=by_name, label="permission")
        object.__setattr__(self, "roles", roles)
        object.__setattr__(self, "permissions", permissions)
        object.__setattr__(self, "_roles_by_name", role_names)
        object.__setattr__(self, "_roles_by_rank", role_ranks)
        if platform or any(permission.name.startswith(PREFIX) for permission in permissions):
            platform = checked_platform(permissions, platform, self.administrator_role)
        object.__setattr__(self, "platform", platform)
        permissions_by_name = _index_unique(self.catalog, key=by_name, label="permission")
        object.__setattr__(self, "_permissions_by_name", permissions_by_name)

    @classmethod
    def default(cls) -> PermissionModel:
        """The compatibility model: the existing viewer < editor < admin ladder."""
        return cls()

    @property
    def administrator_role(self) -> Role:
        """The role that runs the app: the declared one, else ``admin``, else the highest."""
        highest = max(self.roles, key=lambda role: role.rank)
        return self.administrator or self._roles_by_name.get(ADMIN.name, highest)

    @property
    def lowest_role(self) -> Role:
        """The role everybody with an account has at least."""
        return min(self.roles, key=lambda role: role.rank)

    @property
    def catalog(self) -> tuple[Permission, ...]:
        """Every permission a person can hold here: the app's own, and the framework's it assigns."""
        return (*self.permissions, *self.platform)

    def resolve(self, requirement: AuthorizationRequirement) -> AuthorizationRequirement:
        """*requirement* in this app's own roles. One that names a role or permission is itself."""
        if not self.roles:
            return requirement
        if requirement.kind == "signed_in":
            rather = self._roles_by_name.get(requirement.name, self.lowest_role)
            return AuthorizationRequirement.from_role(rather)
        if requirement.kind == "role" or not requirement.name.startswith(PREFIX):
            return requirement
        assigned = self._permissions_by_name.get(requirement.name)
        if assigned is None or (assigned.held_from is not None and not assigned.grantable):
            holder = self.administrator_role if assigned is None else assigned.held_from
            return replace(AuthorizationRequirement.from_role(holder), asked_as=requirement.name)
        wider = tuple((p.name, p.min_role.rank) for p in self.platform if included(p.name) == assigned.name)
        return replace(AuthorizationRequirement.from_permission(assigned), included_in=wider)

    def usable(self, granted: Iterable[str], rank: int) -> frozenset[str]:
        """What somebody at *rank* can use of what they were *granted*, with all that includes."""
        mine = {p.name for p in self.catalog if p.min_role.rank <= rank}.intersection(granted)
        return frozenset(mine.union(filter(None, map(included, mine))))

    def held_by_role(self, rank: int) -> tuple[str, ...]:
        """Every permission a role at *rank* holds with no grant, the framework's included."""
        held = {
            permission.name
            for permission in self.catalog
            if permission.held_from is not None and rank >= permission.held_from.rank
        }
        if self.roles and rank >= self.administrator_role.rank:
            assigned = {permission.name for permission in self.platform}
            held.update(p.name for p in platform_permissions() if p.name not in assigned)
        return tuple(sorted(held))

    def has_requirement(self, requirement: AuthorizationRequirement) -> bool:
        """Return whether *requirement* is declared by this model."""
        if requirement.kind == "role":
            return requirement.name in self._roles_by_name
        if requirement.kind == "permission":
            return requirement.name in self._permissions_by_name
        return False

    def has_role(self, role: Role) -> bool:
        """Return whether *role* is registered exactly by name and rank."""
        registered = self._roles_by_name.get(role.name)
        return registered == role

    def missing_requirements(
        self, requirements: Iterable[AuthorizationRequirement]
    ) -> tuple[AuthorizationRequirement, ...]:
        """Every requirement whose *name* this model does not register at all."""
        return tuple(req for req in requirements if not self.has_requirement(req))

    def shadowed_requirements(
        self, requirements: Iterable[AuthorizationRequirement]
    ) -> tuple[AuthorizationRequirement, ...]:
        """Every requirement whose name is registered but whose rank floor disagrees.

        A registered *name* is not the same as the registered *entry*, and the difference is
        a privilege discrepancy rather than a tidiness one. ``Policy`` keeps the rank floor
        of whichever object it was handed (``AuthorizationRequirement.from_role`` /
        ``from_permission`` read it straight off), while every view — the access graph, the
        grant catalog, the Studio matrix — reports the floor of the entry this model
        registers. So a policy citing ``Role("admin", rank=1)``, or a same-name
        ``Permission`` declared with a lower ``min_role``, is enforced at the floor it
        carries and displayed at the floor that was declared.

        Authority was the only control-plane registry matched by name alone. Events, jobs and
        operations are each matched **by value**, and all three docstrings name this exact
        hazard — accepting a same-id definition "would let a route present one wording while
        the catalog documents another". An authority shadow is that with a rank attached,
        which is why it is the one worth a boot error rather than a warning.

        The comparison is on the rank floor only, not the whole object: an
        :class:`AuthorizationRequirement` carries ``kind`` / ``name`` / ``min_rank`` and not
        the ``Permission`` it came from, so a shadow differing *only* in ``label`` passes
        here. That one is caught where the module claims its permissions on its spec and the
        boot cross-checks those by value; it is harmless in the meantime, because every view
        projects the registered entry's label rather than the policy's copy.
        """
        shadows: list[AuthorizationRequirement] = []
        for requirement in requirements:
            declared_rank = self.declared_rank(requirement)
            if declared_rank is None or declared_rank == requirement.min_rank:
                continue
            low, high = sorted((declared_rank, requirement.min_rank))
            # Only a rank some registered role actually occupies makes the two floors
            # behave differently. Without this window a module that says ``Roles.ADMIN``
            # (rank 30) is refused in an app whose own ``admin`` is at 40, even with no role
            # in 30..39 for the gap to admit (ADR 0022): one gate, two numbers for it.
            if any(low <= role.rank < high for role in self.roles):
                shadows.append(requirement)
        return tuple(shadows)

    def held_otherwise(
        self, requirements: Iterable[AuthorizationRequirement]
    ) -> tuple[AuthorizationRequirement, ...]:
        """Every named permission a policy cites with another ``held_from`` than is declared.

        The guard would let a role in without a grant that the declaration asks one of, or the
        other way round.
        """
        declared = {
            permission.name: AuthorizationRequirement.from_permission(permission).held_rank
            for permission in self.catalog
        }
        return tuple(
            requirement
            for requirement in requirements
            if requirement.kind == "permission"
            and declared.get(requirement.name, requirement.held_rank) != requirement.held_rank
        )

    def has_permission(self, permission: Permission) -> bool:
        """Whether *permission* is the canonical entry registered for its name.

        Matched by **value**, exactly as the event, job and operation catalogs match theirs,
        and for the reason all three docstrings give: a same-name declaration carrying a
        different floor or a different label is a *shadow*, and accepting it would let a
        module claim one thing while the control plane documents another.
        """
        return self._permissions_by_name.get(permission.name) == permission

    def missing_permissions(
        self, permissions: Iterable[Permission]
    ) -> tuple[Permission, ...]:
        """Every permission that is not this model's registered entry, by value."""
        return tuple(p for p in permissions if not self.has_permission(p))

    def declares(self, name: str) -> bool:
        """Whether a permission called *name* is declared at all.

        The name-only question, for the one caller that has only a name: a route-level
        ``require_permission`` marker records the permission's name, not the object.
        """
        return name in self._permissions_by_name

    def unlabelled_permissions(self) -> tuple[Permission, ...]:
        """Every declared permission carrying no label, in declaration order.

        The input to the boot-time coverage check. Roles are deliberately not included: a
        role name is already a word a person reads (``viewer``), and the packaged ladder is
        localized through the frontend catalog rather than declared here.
        """
        return tuple(
            permission for permission in self.permissions if not permission.label
        )

    def declared_rank(self, requirement: AuthorizationRequirement) -> int | None:
        """The rank floor this model declares for *requirement*, or ``None`` if unregistered."""
        if requirement.kind == "role":
            return getattr(self._roles_by_name.get(requirement.name), "rank", None)
        if requirement.kind == "permission":
            permission = self._permissions_by_name.get(requirement.name)
            return None if permission is None else permission.min_role.rank
        return None

    def has_rank(self, rank: int) -> bool:
        """Whether this model declares a role at *rank*.

        The guard's counterpart to :meth:`has_role` for a rank that arrives without a role
        object — a per-module rung, which is stored as an integer because rank is what the
        guard compares. Without it the two were asymmetric: an unregistered *global* role was
        refused while an unregistered *module* rank cleared any floor, so a row at rank 999
        was full authority in that module even though no ladder declared it.
        """
        return rank in self._roles_by_rank

    def role_for_rank(self, rank: int) -> Role:
        """Return the registered role with *rank*, or fail closed."""
        try:
            return self._roles_by_rank[rank]
        except KeyError as exc:
            raise ValueError(f"no Role with rank {rank} is registered") from exc


def _index_unique[T, K](items: Sequence[T], *, key: Callable[[T], K], label: str) -> dict[K, T]:
    """Index *items* by *key* while rejecting duplicate declarations."""
    indexed: dict[K, T] = {}
    for item in items:
        item_key = key(item)
        if item_key in indexed:
            raise ValueError(f"duplicate {label} declaration: {item_key!r}")
        indexed[item_key] = item
    return indexed


def requirement_from(
    value: Role | Permission | IntEnum | PlatformPermission | SignedIn,
) -> AuthorizationRequirement:
    """Normalize a public authz object to an authorization requirement.

    ``IntEnum`` support keeps the legacy ``Roles`` enum compatible while the new
    typed model lands.
    """
    if isinstance(value, Permission):
        return AuthorizationRequirement.from_permission(value)
    if isinstance(value, Role):
        return AuthorizationRequirement.from_role(value)
    if isinstance(value, IntEnum):
        return AuthorizationRequirement.from_role(role_from_rank(int(value)))
    if isinstance(value, PlatformPermission):
        return AuthorizationRequirement.unresolved("platform", value.name)
    if isinstance(value, SignedIn):
        return AuthorizationRequirement.unresolved("signed_in", value.rather)
    raise TypeError(
        "authorization requirements must be Role, Permission, or the legacy Roles enum"
    )


def as_role(value: Role | IntEnum) -> Role:
    """Normalize a role reference to a typed :class:`Role`.

    A ``Role`` passes through unchanged; the legacy ``Roles`` ``IntEnum`` maps to
    the matching default role by rank. This is the seam that lets a principal or
    token carry any consumer-defined role while the bundled ``Roles`` enum keeps
    working.
    """
    if isinstance(value, Role):
        return value
    if isinstance(value, IntEnum):
        return role_from_rank(int(value))
    raise TypeError("a role must be a Role or the legacy Roles enum")


__all__ = [
    "ADMIN",
    "AuthorizationRequirement",
    "EDITOR",
    "LabelCoverage",
    "ModuleRankProjector",
    "Permission",
    "PermissionModel",
    "PermissionProjector",
    "Role",
    "VIEWER",
    "as_role",
    "project_module_ranks",
    "project_permissions",
    "register_module_rank_projector",
    "registered_module_rank_projectors",
    "register_permission_projector",
    "registered_permission_projectors",
    "reset_module_rank_projectors",
    "reset_permission_projectors",
    "requirement_from",
    "role_from_rank",
]