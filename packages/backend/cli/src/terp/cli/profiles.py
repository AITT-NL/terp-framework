"""Permission profiles — named access models that compile to Terp primitives.

A profile is a **preset, never a new mechanism**: choosing one only decides which
existing, enforced primitives the scaffold composes — ``Policy`` for module /
endpoint access, model traits (``OwnedMixin`` / ``TenantScopedMixin``) and the
table's ``RowAccess`` declaration (ADR 0238) for the data layer, and the matching
service base. The result is ordinary Terp code the
architecture gate checks like any hand-written module, and the access graph
(``terp inspect access``) renders exactly what was generated — the profile is
the UX layer; the typed declarations remain the enforceable contract.

Profiles are deliberately few and composable-by-name (a Studio can present them
as answers to "who can see / edit these records?"):

- ``shared``          authenticated app-wide rows; read VIEWER, write EDITOR
- ``role-gated``      like ``shared`` but mutations require ADMIN
- ``owner-private``   the creator owns each row; only the owner sees or changes it
- ``owner-writes``    every admitted caller reads every row; only its creator changes it
- ``tenant-private``  rows are isolated per tenant (reads filtered, writes stamped)
- ``tenant-owner``    tenant isolation + per-row ownership of reads and writes
- ``tenant-owner-writes``  tenant isolation; within it, ``owner-writes``

Anything richer (a named ``Permission`` grant, a team/ACL predicate) starts from
one of these and layers the existing seams on top — see ``terp guide access``.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field


#: The ``RowAccess`` forms that need ``OwnedMixin`` (ADR 0238).
_OWNER_FORMS = ("owner", "owner_writes")


@dataclass(frozen=True)
class ModuleProfile:
    """One named permission profile the scaffold can compile to primitives."""

    name: str
    summary: str
    #: names imported from ``terp.core`` in the generated ``module.py``
    policy_imports: tuple[str, ...]
    #: the ``Policy`` expression placed on the generated ``ModuleSpec``
    policy_expr: str
    #: what the module's list asks before it offers a write: the action of the policy's write role
    write_action: str = "write"
    #: extra ``terp.core`` names mixed into the generated table model
    core_model_mixins: tuple[str, ...] = ()
    #: extra import lines for the generated ``models.py`` (capability mixins)
    model_import_lines: tuple[str, ...] = ()
    #: extra class names (from *model_import_lines*) mixed into the model
    capability_model_mixins: tuple[str, ...] = ()
    #: the service base class name for the generated ``service.py``
    service_base: str = "BaseService"
    #: the import line providing *service_base*
    service_import_line: str = "from terp.core import BaseService"
    #: extra scaffold follow-up notes (wiring the profile depends on)
    notes: tuple[str, ...] = field(default_factory=tuple)
    #: the form of the generated table's ``RowAccess`` declaration (ADR 0238): ``owner``,
    #: ``owner_writes`` or ``shared``
    row_access: str = "owner"
    #: why every caller the module's policy admits reads every row: the sentence the wider
    #: forms, ``owner_writes`` and ``shared``, give as ``reason=...``. ``None`` for ``owner``.
    reason: str | None = None

    def __post_init__(self) -> None:
        owned = "OwnedMixin" in self.core_model_mixins
        if owned != (self.row_access in _OWNER_FORMS):
            raise ValueError(
                f"profile {self.name!r}: row_access {self.row_access!r} -- the owner forms "
                f"({', '.join(_OWNER_FORMS)}) need OwnedMixin, and shared refuses it"
            )
        if (self.reason is None) != (self.row_access == "owner"):
            raise ValueError(
                f"profile {self.name!r}: row_access {self.row_access!r} -- give a reason "
                "exactly when the form is wider than owner"
            )

    @property
    def model_mixins(self) -> tuple[str, ...]:
        """Every mixin the generated model composes, in declaration order."""
        return self.core_model_mixins + self.capability_model_mixins

    @property
    def per_tenant(self) -> bool:
        """Whether the rows belong to a tenant, which the module then says as well (ADR 0284)."""
        return "TenantScopedMixin" in self.capability_model_mixins


#: What the scaffold says about the row access it wrote (ADR 0238).
_OWNER_NOTE = (
    "The table declares RowAccess.owner(): a caller reads and changes only their own rows."
    " To let a role read every row, declare RowAccess.owner(seen_by=Roles.ADMIN). For rows"
    " every admitted caller reads and only their author changes, declare"
    " RowAccess.owner_writes(reason=...) (terp guide ownership)."
)
_OWNER_WRITES_NOTE = (
    "The table declares RowAccess.owner_writes(reason=...): every admitted caller reads every"
    " row, and only its author changes or deletes it. Sharpen the reason to say why. If each"
    " row is one person's, declare RowAccess.owner() (terp guide ownership)."
)
_TENANCY_NOTE = (
    "Until the app knows which tenant a request is about, this module reads no rows and refuses "
    "every write. Switch tenants on where the app is composed: create_app(..., "
    "tenancy=Memberships(identity)), with *TENANCY_OPERATIONS in its OperationCatalog (terp guide "
    "tenancy). An app that binds the tenant with TenantMiddleware needs nothing more."
)
_SHARED_NOTE = (
    "The table declares RowAccess.shared(reason=...), so no row has an owner to keep it to."
    " If each row is one person's, compose OwnedMixin and declare RowAccess.owner(). If every"
    " admitted caller reads every row but only its author changes it, compose OwnedMixin and"
    " declare RowAccess.owner_writes(reason=...) (terp guide ownership)."
)

PROFILES: dict[str, ModuleProfile] = {
    "shared": ModuleProfile(
        name="shared",
        summary="Authenticated shared workspace: read VIEWER, write EDITOR (Policy.default()).",
        policy_imports=("ModuleSpec", "Policy"),
        policy_expr="Policy.default()",
        notes=(_SHARED_NOTE,),
        row_access="shared",
        reason=(
            "scaffolded with the shared profile: every caller the module's policy admits "
            "reads and changes every row"
        ),
    ),
    "role-gated": ModuleProfile(
        name="role-gated",
        summary="Reads for every authenticated VIEWER; mutations require ADMIN.",
        policy_imports=("ADMIN", "VIEWER", "ModuleSpec", "Policy"),
        policy_expr="Policy(read=VIEWER, write=ADMIN)",
        write_action="admin",
        notes=(_SHARED_NOTE,),
        row_access="shared",
        reason=(
            "scaffolded with the role-gated profile: the rows have no owner, so every caller "
            "the module's policy admits reads every row and every ADMIN changes any of them"
        ),
    ),
    "owner-private": ModuleProfile(
        name="owner-private",
        summary=(
            "The creator owns each row: BaseService stamps owner_id on create and "
            "refuses a non-owner update/delete (OwnedMixin, ADR 0029), and every read "
            "shows a caller only their own rows (RowAccess.owner(), ADR 0238). "
            "The same account can still see those rows after switching tenants."
        ),
        policy_imports=("ModuleSpec", "Policy"),
        policy_expr="Policy.default()",
        core_model_mixins=("OwnedMixin",),
        notes=(_OWNER_NOTE,),
    ),
    "owner-writes": ModuleProfile(
        name="owner-writes",
        summary=(
            "Every caller the module admits reads every row, and only the row's creator "
            "changes or deletes it (OwnedMixin + RowAccess.owner_writes, ADR 0238): "
            "bookings, comments, posts."
        ),
        policy_imports=("ModuleSpec", "Policy"),
        policy_expr="Policy.default()",
        core_model_mixins=("OwnedMixin",),
        notes=(_OWNER_WRITES_NOTE,),
        row_access="owner_writes",
        reason=(
            "scaffolded with the owner-writes profile: every caller the module's policy "
            "admits reads every row, and only its author changes it"
        ),
    ),
    "tenant-private": ModuleProfile(
        name="tenant-private",
        summary=(
            "Rows are isolated per tenant: every read is filtered to the current "
            "tenant and create stamps tenant_id (TenantScopedMixin + TenantScopedService). "
            "Readers in the same tenant can see each other's rows."
        ),
        policy_imports=("ModuleSpec", "Policy"),
        policy_expr="Policy.default()",
        model_import_lines=("from terp.capabilities.tenancy import TenantScopedMixin",),
        capability_model_mixins=("TenantScopedMixin",),
        service_base="TenantScopedService",
        service_import_line="from terp.capabilities.tenancy import TenantScopedService",
        notes=(
            _TENANCY_NOTE,
            _SHARED_NOTE,
        ),
        row_access="shared",
        reason=(
            "scaffolded with the tenant-private profile: tenancy keeps other tenants' rows "
            "out, and within a tenant every caller the module's policy admits reads and "
            "changes every row"
        ),
    ),
    "tenant-owner": ModuleProfile(
        name="tenant-owner",
        summary=(
            "Tenant isolation plus per-row ownership: reads are filtered to the tenant "
            "and to the caller's own rows, and only a row's owner may update/delete it."
        ),
        policy_imports=("ModuleSpec", "Policy"),
        policy_expr="Policy.default()",
        core_model_mixins=("OwnedMixin",),
        model_import_lines=("from terp.capabilities.tenancy import TenantScopedMixin",),
        capability_model_mixins=("TenantScopedMixin",),
        service_base="TenantScopedService",
        service_import_line="from terp.capabilities.tenancy import TenantScopedService",
        notes=(
            _TENANCY_NOTE,
            _OWNER_NOTE,
        ),
    ),
    "tenant-owner-writes": ModuleProfile(
        name="tenant-owner-writes",
        summary=(
            "Tenant isolation plus owner writes: reads are filtered to the tenant, every "
            "caller the module admits there reads every row, and only a row's creator "
            "changes or deletes it."
        ),
        policy_imports=("ModuleSpec", "Policy"),
        policy_expr="Policy.default()",
        core_model_mixins=("OwnedMixin",),
        model_import_lines=("from terp.capabilities.tenancy import TenantScopedMixin",),
        capability_model_mixins=("TenantScopedMixin",),
        service_base="TenantScopedService",
        service_import_line="from terp.capabilities.tenancy import TenantScopedService",
        notes=(
            _TENANCY_NOTE,
            _OWNER_WRITES_NOTE,
        ),
        row_access="owner_writes",
        reason=(
            "scaffolded with the tenant-owner-writes profile: tenancy keeps other tenants' "
            "rows out, and within a tenant every caller the module's policy admits reads "
            "every row and only its author changes it"
        ),
    ),
}

DEFAULT_PROFILE = "shared"


def profile_names() -> tuple[str, ...]:
    """Every profile name, sorted — the CLI ``choices`` source of truth."""
    return tuple(sorted(PROFILES))


_ROW_PROFILES = {
    ("shared", "application"): "shared",
    ("owner", "application"): "owner-private",
    ("shared", "tenant"): "tenant-private",
    ("owner", "tenant"): "tenant-owner",
    ("owner-writes", "application"): "owner-writes",
    ("owner-writes", "tenant"): "tenant-owner-writes",
}


def add_profile_arguments(parser: argparse.ArgumentParser) -> None:
    """Offer named presets and the two independent row-scope decisions."""
    parser.add_argument(
        "--profile", choices=profile_names(),
        help=f"Use a named permission profile (default: {DEFAULT_PROFILE}). See 'terp guide access'.",
    )
    parser.add_argument(
        "--row-access", choices=("shared", "owner", "owner-writes"),
        help=(
            "Whose rows may an admitted caller see and change? shared: every row; owner: their "
            "own; owner-writes: sees every row, changes their own. Pair with --tenant-scope."
        ),
    )
    parser.add_argument(
        "--tenant-scope", choices=("application", "tenant"),
        help="Does the same account see its rows across the application, or only in the active tenant?",
    )


def selected_profile(args: argparse.Namespace, parser: argparse.ArgumentParser) -> str:
    """Resolve the CLI selection before the scaffold writes any files."""
    if args.row_access is None and args.tenant_scope is None:
        return args.profile or DEFAULT_PROFILE
    if args.profile is not None:
        parser.error("choose either --profile or the pair --row-access and --tenant-scope")
    if args.row_access is None or args.tenant_scope is None:
        parser.error("supply both --row-access and --tenant-scope to specify whose rows and where")
    return _ROW_PROFILES[args.row_access, args.tenant_scope]


def get_profile(name: str) -> ModuleProfile:
    """Resolve *name* to a profile, failing closed with the valid choices."""
    try:
        return PROFILES[name]
    except KeyError:
        raise SystemExit(
            f"unknown profile {name!r}: choose one of {', '.join(profile_names())}"
        ) from None


__all__ = [
    "DEFAULT_PROFILE",
    "PROFILES",
    "ModuleProfile",
    "add_profile_arguments",
    "get_profile",
    "profile_names",
    "selected_profile",
]
