"""What a caller holds, for a view to show: the named permissions and the rung per module.

Two seams the capability that owns the rows fills (ADR 0096, 0121). The kernel and the auth
capability never import it. Display only: the guard asks the store itself on every request.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Mapping

from sqlmodel import Session

# --------------------------------------------------------------------------- #
# The permission-projection seam (ADR 0096)
# --------------------------------------------------------------------------- #

# What a caller's *own* effective permission names are, for the UI to gate on. The
# capability that owns grants fills this; the kernel and the auth capability never import
# it, exactly like a scope predicate (ADR 0017).
PermissionProjector = Callable[[Session, uuid.UUID], Iterable[str]]

_permission_projectors: list[PermissionProjector] = []


def register_permission_projector(projector: PermissionProjector) -> None:
    """Register a source of a caller's effective permission names (idempotent).

    The access capability registers its grant lookup here at import, so ``GET /me`` reports
    what the caller may actually do without the auth capability importing access. More than
    one may register (grants plus, say, a licence-derived set); the projections are unioned,
    which is the only composition that cannot *remove* an authority the server would honour
    — a UI that under-reports hides a button the user is entitled to, and one that
    over-reports shows a button the server refuses, so the union is the honest side to err on
    only because every projector is itself authoritative for what it returns.
    """
    if projector not in _permission_projectors:
        _permission_projectors.append(projector)


def registered_permission_projectors() -> tuple[PermissionProjector, ...]:
    """Every registered projector, in registration order."""
    return tuple(_permission_projectors)


def project_permissions(session: Session, subject_id: uuid.UUID) -> tuple[str, ...]:
    """The caller's effective permission names, sorted and deduplicated.

    Empty when nothing is registered, which is the honest answer for an app that mounts no
    grant capability: it has no named permissions, so a UI has nothing to gate on beyond
    role rank. Sorted so the ``/me`` payload is stable — an unstable list would defeat any
    client-side caching and make the response diff noisily in tests.
    """
    projected: set[str] = set()
    for projector in _permission_projectors:
        projected.update(projector(session, subject_id))
    return tuple(sorted(projected))


def reset_permission_projectors() -> None:
    """Clear the registry (a test seam; capabilities re-register at import)."""
    _permission_projectors.clear()


# --------------------------------------------------------------------------- #
# The module-rank projection seam (ADR 0121)
# --------------------------------------------------------------------------- #

# Which rung a caller holds in each module, for the UI to gate on. Shaped like
# ``PermissionProjector`` and filled the same way, by the capability that owns the rows.
ModuleRankProjector = Callable[[Session, uuid.UUID], Mapping[str, int]]

_module_rank_projectors: list[ModuleRankProjector] = []


def register_module_rank_projector(projector: ModuleRankProjector) -> None:
    """Register a source of the caller's per-module rungs (idempotent).

    The frontend half of per-module authority, and without it the control is half-built: the
    guard honours a rung the packaged UI cannot see, so a module a caller may reach only
    through one stays hidden and the button they are entitled to is never rendered. The
    ideology calls a control that exists on one side of the wire only what it is.

    Composed by taking the **highest** rung per module across projectors, which is the same
    composition the guard performs and the only one that cannot report less authority than the
    server will honour. Under-reporting hides a button someone may use; over-reporting shows
    one the server refuses. Neither is good and the second is at least visible, but the real
    reason is that ``max`` is what the resolver does, so any other choice would make the two
    sides disagree by construction.
    """
    if projector not in _module_rank_projectors:
        _module_rank_projectors.append(projector)


def registered_module_rank_projectors() -> tuple[ModuleRankProjector, ...]:
    """The registry as it stands, so a test can put back what it found.

    The accessor the permission seam this is shaped like already had, and its absence was
    load-bearing rather than cosmetic: without a way to snapshot, the only cleanup available
    to a test was to clear the registry outright, which disarms the access capability's
    import-time registration for whatever runs next. So no test registered a projector, and
    the fold across projectors went unobserved.
    """
    return tuple(_module_rank_projectors)


def project_module_ranks(session: Session, subject_id: uuid.UUID) -> dict[str, int]:
    """The caller's rung in each module they hold one in, highest wins.

    Empty for an app that mounts no assignment capability, which is the honest answer: it has
    no per-module rungs, so a UI gates on the global rank exactly as it did before.
    """
    projected: dict[str, int] = {}
    for projector in _module_rank_projectors:
        for module, rank in projector(session, subject_id).items():
            # Sentinel-free for the reason the other two accumulators are: a `-1` default
            # silently drops a rank at or below it, and ranks are app-declared integers.
            current = projected.get(module)
            if current is None or rank > current:
                projected[module] = rank
    return dict(sorted(projected.items()))


def reset_module_rank_projectors() -> None:
    """Clear the registry (a test seam; capabilities re-register at import)."""
    _module_rank_projectors.clear()


__all__ = [
    "ModuleRankProjector",
    "PermissionProjector",
    "project_module_ranks",
    "project_permissions",
    "register_module_rank_projector",
    "register_permission_projector",
    "registered_module_rank_projectors",
    "registered_permission_projectors",
    "reset_module_rank_projectors",
    "reset_permission_projectors",
]
