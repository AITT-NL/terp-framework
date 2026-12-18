"""The object-level authorization registry — "may *this* principal act on *this* row?".

The kernel guard authorizes per **endpoint** (role rank by HTTP method, and a named
:class:`~terp.core.Permission` as a per-subject grant, ADR 0016), and the scope
registry (:mod:`terp.core.scoping`, ADR 0017) filters which rows a caller may
**see**. Neither answers the per-row *write* question — "may this caller edit
*this specific* record?" (ownership, team membership, a record-level ACL). That is
the classic object-level / BOLA gap, and consumers hand-rolled it in services, which
is easy to get wrong (and risks dropping the row scope). This module closes it with a
first-class seam.

Two deliberately separate mechanisms, split by *enforcement shape* (design §5):

* **Read visibility** is a *query filter* — :func:`~terp.core.register_scope_predicate`
  composes a ``WHERE`` clause into :meth:`~terp.core.BaseService.base_query`, so a
  non-visible row is simply never returned (it scales to ``list`` / pagination).
* **Write authorization** is a *post-load boolean* on the **already-loaded** row —
  this module. A boolean cannot paginate a list, so it is the wrong tool for read
  scoping; but it is exactly right for the per-row write gate, where the framework
  has the one target row in hand at the :class:`~terp.core.BaseService` write
  chokepoint.

Layering (ADR 0017's pattern): ``terp.core`` (layer 0) must not import a capability,
so richer policies (team membership, a shared-with ACL) plug in through
:func:`register_object_authz_predicate` — the kernel composes them without importing
them. The built-in owner check (a :class:`~terp.core.OwnedMixin` row may be written
only by its ``owner_id``) is the kernel's own, inlined here just as soft-delete is the
kernel's built-in row scope in :func:`~terp.core.scoping.apply_row_scope`.

The "no policy declared" path is safe and obvious: a model that composes neither
:class:`~terp.core.OwnedMixin` nor a registered predicate's trait is **allowed**
(:func:`apply_object_authz` returns ``True``) — object-authz is purely additive
per-model, so it never silently denies a model that never opted in. *Within* the
opt-in it is fail-closed: an owned row with a real owner denies a non-owner (or an
unauthenticated, actor-less) write.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

from sqlalchemy import inspect
from sqlmodel import SQLModel, Session

from terp.core._commit_validation import commit_validation
from terp.core.audit import AuditAction, current_actor_id
from terp.core.base_models import OwnedMixin

# A predicate decides whether *actor* may perform *action* on the already-loaded
# *entity* (an instance of *model*). It returns ``True`` to allow and ``False`` to
# deny; it must **allow** (return ``True``) for a model it does not govern — it guards
# on the relevant mixin (``issubclass(model, ...)``), exactly like a
# :data:`~terp.core.scoping.ScopePredicate` no-ops for a model it does not own. The
# ``action`` (``UPDATED`` / ``DELETED``) lets a richer policy distinguish, e.g.,
# "the owner may edit but only an admin may delete" — the built-in owner check
# ignores it (the owner may perform any write).
ObjectAuthzPredicate = Callable[
    [type[SQLModel], SQLModel, uuid.UUID | None, AuditAction], bool
]

_object_authz_predicates: list[ObjectAuthzPredicate] = []


def register_object_authz_predicate(predicate: ObjectAuthzPredicate) -> None:
    """Register a per-row write-authorization predicate consulted on every guarded write.

    The seam a capability uses to plug an object-level policy (team membership, a
    record ACL) into the kernel **without the kernel importing it** — the write-side
    mirror of :func:`~terp.core.register_scope_predicate`. Registration is idempotent.
    :class:`~terp.core.BaseService` composes every registered predicate **on top of**
    the built-in owner check, fail-closed (``AND`` semantics): a write is allowed only
    if the built-in *and* every registered predicate allow it, so adding a predicate
    can only ever *narrow* who may write.
    """
    if predicate not in _object_authz_predicates:
        _object_authz_predicates.append(predicate)


def registered_object_authz_predicates() -> tuple[ObjectAuthzPredicate, ...]:
    """Every registered object-authz predicate, in registration order."""
    return tuple(_object_authz_predicates)


def _owner(entity: SQLModel) -> uuid.UUID | None:
    return entity.owner_id if isinstance(entity, OwnedMixin) else None


def apply_object_authz(
    model: type[SQLModel],
    entity: SQLModel,
    actor: uuid.UUID | None,
    action: AuditAction,
) -> bool:
    """Decide whether *actor* may perform *action* on the loaded *entity*.

    The single definition of "object-level write authorization", evaluated by
    :class:`~terp.core.BaseService` at the write chokepoint for an **existing** row
    (an ``UPDATED`` or ``DELETED`` action; a ``CREATED`` row has no prior owner to
    check — its owner is stamped instead). It composes, fail-closed:

    * the **built-in owner check** — a :class:`~terp.core.OwnedMixin` row whose
      ``owner_id`` is set may be written only by that owner; a different actor, or an
      actor-less (out-of-request / unauthenticated) write, is denied. An *unowned*
      row (``owner_id is None`` — e.g. created by a system job with no bound actor,
      the same best-effort boundary as the nullable actor stamp, ADR 0012) has no
      owner to protect, so the built-in does not restrict it;
    * then **every registered predicate** (``AND``) — any one returning ``False``
      denies.

    Returns ``True`` (allow) for a model that composes no ownership trait and matches
    no registered predicate — the safe, additive default. It is keyed off the
    *entity* (``isinstance``) rather than ``model`` so it is robust to a non-mapped
    stand-in (a hook spy), exactly as actor-stamping is (ADR 0012).
    """
    # Custom services can edit a mapped row before calling the shared writer.
    # An edited owner cannot establish authority, even when the new value is null.
    if isinstance(entity, OwnedMixin):
        state = inspect(entity, raiseerr=False)
        if state is not None and state.has_identity and state.attrs["owner_id"].history.has_changes():
            return False
    owner = _owner(entity)
    if owner is not None and actor != owner:
        return False
    return all(
        predicate(model, entity, actor, action)
        for predicate in _object_authz_predicates
    )


def retain_object_check(session: Session, entity: SQLModel, action: AuditAction) -> None:
    """Retain the original actor, owner and operation across hooks and nested writes."""
    if not isinstance(session, Session):
        return
    owned = isinstance(entity, OwnedMixin)
    if not owned and (action is AuditAction.CREATED or not _object_authz_predicates):
        return
    actor = current_actor_id()
    owner = _owner(entity)

    def allowed(active: Session) -> bool:
        if _owner(entity) != owner:
            return False
        return action is AuditAction.CREATED or apply_object_authz(type(entity), entity, actor, action)

    commit_validation.require_at_commit(session, allowed)


def _reset_object_authz_predicates() -> None:
    """Clear all registered predicates (a test seam; capabilities re-register on import).

    **Private, and reachable only through** :mod:`terp.core._internal.registry_resets`
    (ADR 0137), for the reason :func:`terp.core.scoping._reset_scope_predicates` gives:
    one call drops every registered per-row write policy for the process and the only
    observable effect is that writes which used to be refused start succeeding. The
    built-in owner check survives — it is inlined in ``apply_object_authz`` rather than
    registered — so what a reset removes is precisely the app's own additions, which is
    the half nothing else would notice.
    """
    _object_authz_predicates.clear()


__all__ = [
    "ObjectAuthzPredicate",
    "apply_object_authz",
    "register_object_authz_predicate",
    "registered_object_authz_predicates",
]
