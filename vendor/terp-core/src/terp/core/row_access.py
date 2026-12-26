"""Who sees and changes a table's rows: the declaration, and the read filter it drives (ADR 0238).

Endpoint authority answers "may this caller reach this route?". Row access answers the
question a route cannot: "may this caller see, or change, *this* row?". A table answers it
once, beside its columns, using a named form::

    class Claim(BaseTable, OwnedMixin, table=True):
        row_access: ClassVar[RowAccess] = RowAccess.owner(seen_by=Roles.ADMIN)

    class Notice(BaseTable, OwnedMixin, table=True):
        row_access: ClassVar[RowAccess] = RowAccess.owner_writes(
            reason="a notice is posted for everyone to read")

    class Category(BaseTable, table=True):
        row_access: ClassVar[RowAccess] = RowAccess.shared(
            reason="the catalogue every signed-in user works from")

The secure answer is the short one; each wider answer says why. ``OwnedMixin`` already gates
every write of an owned row to its owner (ADR 0029). What this module adds is the read half:
:func:`owner_read_scope`, which :func:`terp.core.scoping.apply_row_scope` composes beside soft
delete, so it holds wherever row scope already holds. And it adds the question nobody was
asked: a served table that has not answered it does not start (:func:`row_access_refusal`).
"""

from __future__ import annotations

import sys
import uuid
from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from enum import IntEnum
from types import ModuleType
from typing import TYPE_CHECKING, Any

from sqlalchemy import event, false
from sqlalchemy.orm import Mapper

from terp.core._internal.row_reader import current_row_reader, owner_read_is_vouched, serve_session, serves_a_caller  # arch-allow-no-internal-imports: the owner read filter reads the bound reader and a vouched read; binding either is kept from app modules
from terp.core.base_models import OwnedMixin
from terp.core.errors import PermissionDeniedError
from terp.core.permissions import Role, as_role
from terp.core.relations import Relation, Relations

if TYPE_CHECKING:
    from sqlmodel.sql.expression import SelectOfScalar

    from terp.core.module_spec import ModuleSpec
    from terp.core.permissions import PermissionModel

#: Only the owner sees or changes a row; a role named ``seen_by`` also sees every row.
OWNER = "owner"
#: Every caller the module's policy admits sees every row; only the owner changes one.
OWNER_WRITES = "owner_writes"
#: Every caller the module's policy admits sees and changes every row.
SHARED = "shared"

_FORMS = (
    "RowAccess.owner(), RowAccess.owner_writes(reason=...), RowAccess.shared(reason=...) or RowAccess.related(...)"
)
_RECIPE = "(fix recipe: terp guide ownership, ADR 0238)"


def _reason(reason: object, form: str) -> str:
    """The sentence a wider declaration owes, or a refusal naming what it is for."""
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError(
            f"RowAccess.{form}(reason=...) needs a sentence saying why every caller the "
            f"module's policy admits may see these rows {_RECIPE}"
        )
    return reason.strip()


@dataclass(frozen=True, init=False)
class RowAccess:
    """A table's answer to "who sees and changes its rows?" (ADR 0238).

    Built only through its named forms, so there is one spelling of each answer:
    :meth:`owner`, :meth:`owner_writes`, :meth:`shared` and :meth:`related`. Declared on the table model as
    ``row_access: ClassVar[RowAccess] = ...``, the place ``rules: ClassVar[Rules]`` lives.
    Tenancy and soft delete still apply underneath: row access is decided among the rows
    they admit.
    """

    #: :data:`OWNER`, :data:`OWNER_WRITES` or :data:`SHARED`.
    kind: str
    #: The role whose holders, and every higher rank, also see every row of an owner table.
    seen_by: Role | None
    #: Why every admitted caller may see the rows: the sentence a wider answer owes.
    reason: str | None
    relations: Relations | None

    def __init__(self, *_args: object, **_kwargs: object) -> None:
        raise TypeError(f"declare row access with {_FORMS} {_RECIPE}")

    @classmethod
    def _of(cls, kind: str, seen_by: Role | None, reason: str | None) -> RowAccess:
        access = object.__new__(cls)
        object.__setattr__(access, "kind", kind)
        object.__setattr__(access, "seen_by", seen_by)
        object.__setattr__(access, "reason", reason)
        object.__setattr__(access, "relations", None)
        return access

    @classmethod
    def related(cls, *, read: Sequence[Relation], write: Sequence[Relation] = (),
                delete: Sequence[Relation] = ()) -> RowAccess:
        """Any listed path qualifies. Create/update and delete each default to denied."""
        result = cls._of("related", None, None)
        object.__setattr__(result, "relations", Relations(tuple(read), tuple(write), tuple(delete)))
        return result

    @classmethod
    def owner(cls, *, seen_by: Role | IntEnum | None = None) -> RowAccess:
        """Only a row's owner sees or changes it; holders of *seen_by* also see every row.

        *seen_by* lets a role read every row without changing any: the write gate still
        admits only the owner. It takes a role, not a named permission, because the filter
        runs while a query is compiled, where the role is already on the caller and a grant
        would be a second query inside the first.
        """
        if seen_by is None:
            return cls._of(OWNER, None, None)
        try:
            role = as_role(seen_by)
        except (TypeError, ValueError):
            raise TypeError(
                f"RowAccess.owner(seen_by=...) takes a role, such as Roles.ADMIN, not "
                f"{seen_by!r} {_RECIPE}"
            ) from None
        return cls._of(OWNER, role, None)

    @classmethod
    def owner_writes(cls, *, reason: str) -> RowAccess:
        """Every caller the module's policy admits sees every row; only its owner changes it."""
        return cls._of(OWNER_WRITES, None, _reason(reason, "owner_writes"))

    @classmethod
    def shared(cls, *, reason: str) -> RowAccess:
        """Every caller the module's policy admits sees and changes every row."""
        return cls._of(SHARED, None, _reason(reason, "shared"))


#: What a table that composes ``OwnedMixin`` and declares nothing is read as: its trait says
#: its rows have owners, and the secure reading of that is the default.
_OWNED_DEFAULT = RowAccess._of(OWNER, None, None)


def declared_row_access(model: type) -> RowAccess | None:
    """The row access *model* declares, or ``None`` where it has not said."""
    declared = getattr(model, "row_access", None)
    return declared if isinstance(declared, RowAccess) else None


def effective_row_access(model: type) -> RowAccess | None:
    """The row access reads of *model* are held to: its declaration, else owner for an owned table."""
    declared = declared_row_access(model)
    if declared is not None:
        return declared
    return _OWNED_DEFAULT if issubclass(model, OwnedMixin) else None


@event.listens_for(Mapper, "after_mapper_constructed")
def _refuse_a_malformed_declaration(mapper: Mapper[Any], model: type) -> None:
    """Refuse, when the table is mapped, a declaration its traits contradict.

    An owner form on a table without owners would filter on a column it does not have; a
    shared one on a table with owners would claim every admitted caller changes rows the
    write gate keeps to their owner. Either is a declaration that does not say what holds.
    """
    declared = getattr(model, "row_access", None)
    if declared is None:
        return
    name = model.__qualname__
    if not isinstance(declared, RowAccess):
        raise TypeError(
            f"{name}.row_access is {declared!r}, which no read is held to; declare it as "
            f"row_access: ClassVar[RowAccess] = {_FORMS} {_RECIPE}"
        )
    owned = issubclass(model, OwnedMixin)
    if declared.relations is not None:
        if owned:
            raise TypeError("Use an owner form with OwnedMixin")
        for path in declared.relations.read:
            path.validate(model)
        return
    if declared.kind != SHARED and not owned:
        raise TypeError(
            f"{name} declares RowAccess.{declared.kind}() but its rows have no owner: compose "
            f"OwnedMixin, or declare RowAccess.shared(reason=...) {_RECIPE}"
        )
    if declared.kind == SHARED and owned:
        raise TypeError(
            f"{name} composes OwnedMixin, so only a row's owner changes it, but declares "
            f"RowAccess.shared(): declare RowAccess.owner() or "
            f"RowAccess.owner_writes(reason=...) {_RECIPE}"
        )


@dataclass(frozen=True)
class _SessionRead:
    """What the session guard knows about a read that the read itself does not show."""

    #: The kernel opened the session to serve a caller: a request, a job, a realtime message.
    serves_a_caller: bool
    #: The read is a check inside a flush, which judges a write: no vouch holds there.
    flushing: bool


_session_read: ContextVar[_SessionRead | None] = ContextVar("terp_owner_read_session", default=None)


def _serve[S](session: S) -> S:
    """Mark *session* as one the kernel serves a caller with, and return it.

    ``get_session``, the job runtime and the realtime router mark theirs, whatever opened
    it: a job's or a message's session may come from an app's own factory. Marking only
    narrows: a read through a marked session where no reader is bound sees no owner row.
    Nothing here unmarks one.
    """
    serve_session(session)
    return session


def _reading_through(session: object, *, flushing: bool) -> AbstractContextManager[None]:
    """Judge the owner reads of this block as reads through *session* (the guard's seam).

    The session guard enters it around every read it scopes, and the reference check around
    every lookup a flush makes. Entering it elsewhere changes nothing they judge, because
    each sets its own; and it can only narrow: a served session with no reader sees no owner
    row, and a flush honours no vouch.
    """
    return _reading_as(_SessionRead(serves_a_caller(session), flushing))


@contextmanager
def _reading_as(read: _SessionRead | None) -> Iterator[None]:
    """The same for a read that :data:`_session_read` named before, when its SQL is sent."""
    token = _session_read.set(read)
    try:
        yield
    finally:
        _session_read.reset(token)


def relation_actor(active_session=None) -> uuid.UUID | None:
    reader = current_row_reader()
    if reader is not None:
        return reader.id
    session = _session_read.get()
    if (session is not None and session.serves_a_caller) or (active_session is not None and serves_a_caller(active_session)):
        return None
    from terp.core.audit import audit_actor_ctx

    return audit_actor_ctx.get()


def owner_read_scope(model: type, query: SelectOfScalar) -> SelectOfScalar:
    """Narrow a read of an owner table to the rows its reader may see (ADR 0238 decision 2).

    The reader is the one the kernel bound, never the audit actor, which code may rebind:

    * A request's caller: the rows they own. A caller ranking at or above ``seen_by``: every
      row. A request with no caller (a public module): no row.
    * A job: the rows its actor owns, whether it runs in a worker or inline in a request.
      A job with no actor (nobody originated it and no system actor stands in) reads the
      rows nobody owns, which is what an absent actor owns.
    * A session the kernel opened to serve a caller, read where its reader is not bound (a
      thread or a fresh context the binding did not reach): no row, as tenancy does. The
      audit actor bound there decides nothing, because code may bind any.
    * Nothing bound and no such session (a migration, a command, a script): the rows of the
      actor it binds, or, with no actor either, not narrowed. There is no one to narrow to,
      and work that quietly sees an empty database is worse than work that sees what it was
      written for.

    A row with no owner matches no caller, so only ``seen_by``, an actor-less job and an
    unbound context see it. A table whose row access is not :data:`OWNER` is not narrowed,
    nor is a read the kernel was told an earlier decision authorized (``vouched_owner_read``,
    kept internal), except inside a flush, where a check judges a write the vouch never covered.
    """
    access = effective_row_access(model)
    if access is not None and access.relations is not None:
        actor = relation_actor()
        return query.where(false() if actor is None else access.relations.predicate(model, actor))
    if access is None or access.kind != OWNER:
        return query
    session = _session_read.get()
    if owner_read_is_vouched(model) and not (session is not None and session.flushing):
        return query
    owner = model.owner_id  # type: ignore[attr-defined]
    reader = current_row_reader()
    if reader is None and session is not None and session.serves_a_caller:
        return query.where(false())
    if reader is None:
        # Imported at call time: `terp.core.audit` reaches row scope through the session
        # guard, so a module-level import closes a cycle (as scoping.py has always noted).
        from terp.core.audit import audit_actor_ctx  # cycle, see above

        actor = audit_actor_ctx.get()
        return query if actor is None else query.where(owner == actor)
    if (
        reader.role is not None
        and access.seen_by is not None
        and reader.role.rank >= access.seen_by.rank
    ):
        return query
    if reader.id is not None:
        return query.where(owner == reader.id)
    return query.where(false()) if reader.request else query.where(owner.is_(None))


def _job_actor(actor_id: uuid.UUID | None) -> uuid.UUID | None:
    """The actor a job enqueued here may run as: *actor_id*, if it is who this context reads as.

    A job runs as its envelope's actor and reads that actor's owner rows (ADR 0238), and the
    envelope takes its actor from the audit actor, which code may rebind. So where the kernel
    bound a reader (a request, a job, a realtime message), a job naming any other actor is
    refused, as a read keyed on the audit actor would be. Where nothing is bound (a schedule,
    a command), the job runs as the actor that context binds, as it always did.
    """
    reader = current_row_reader()
    if reader is not None and actor_id != reader.id:
        raise PermissionDeniedError(
            log_context={
                "reason": "job_actor_is_not_the_reader",
                "remedy": "enqueue outside bind_audit_actor(...): a job runs as the caller "
                "that enqueues it, and work that must run as another actor is scheduled",
            }
        )
    return actor_id


def unlisted_tables(specs: Sequence[ModuleSpec]) -> list[str]:
    """Reconcile mounted app packages with the tables their manifests expose.

    Match the mounted registry or the conventional manifest by identity. A package
    name alone can belong to another application loaded in the same interpreter.
    Look only in loaded files. Importing app code here would run its side effects.
    """
    from terp.core.base_service import BaseService

    loaded = sys.modules.copy()
    # A second module can re-export the same object. Match its declaring
    # directory as well, so import order cannot redirect the inventory.
    packages = {
        (id(vars(file).get("module")), name.rsplit(".", 2)[1]): name.removesuffix(".module")
        for name, file in loaded.items()
        if name.endswith(".module") and ".modules." in name and isinstance(file, ModuleType)
    }
    missing = set()
    for spec in specs:
        owner = spec.ownership
        if owner and loaded.get(owner.registry.__name__) is owner.registry:
            package = owner.package
        else:
            package = packages.get((id(spec), spec.name))
        if not package:
            continue
        covered = {id(getattr(service, "model", None)) for service in spec.services}
        for name, file in loaded.items():
            if not (name == package or name.startswith(package + ".")) or not isinstance(file, ModuleType):
                continue
            for service in tuple(vars(file).values()):
                if not (
                    issubclass(type(service), type)
                    and service.__module__ == name
                    and issubclass(service, BaseService)
                ):
                    continue
                model = getattr(service, "model", None)
                if isinstance(model, type) and hasattr(model, "__table__") and id(model) not in covered:
                    missing.add(
                        f"module {spec.name!r} leaves table {model.__table__.fullname!r} out "
                        f"of its authorization surface. Declare {name}.{service.__qualname__} "
                        "in ModuleSpec.services"
                    )
    return sorted(missing)


def row_access_refusal(
    specs: Sequence[ModuleSpec], permissions: PermissionModel | None = None
) -> str | None:
    """Why the composition may not start: a served table that has not said who sees its rows.

    A table is served when a mounted module's declared service binds it, the edge every
    composition check about a module's data reads. One whose ``seen_by`` names a role the
    app's *permissions* do not register by that name and rank is refused too: the filter
    would open its rows at the rank the declaration carries while every view, the authority
    record included, shows the rank the app declared. ``None`` when every one holds.
    """
    undeclared: dict[str, str] = {}
    unregistered: dict[str, str] = {}
    for spec in specs:
        for service in spec.services:
            model = getattr(service, "model", None)
            if not (isinstance(model, type) and hasattr(model, "__table__")):
                continue
            declared = declared_row_access(model)
            if declared is None:
                undeclared.setdefault(model.__name__, spec.name)
            elif (
                declared.seen_by is not None
                and permissions is not None
                and not permissions.has_role(declared.seen_by)
            ):
                unregistered.setdefault(model.__name__, repr(declared.seen_by))
    problems = unlisted_tables(specs)
    if undeclared:
        named = ", ".join(f"{model!r} (module {module!r})" for model, module in sorted(undeclared.items()))
        problems.append(
            f"served table(s) {named} do not say who sees and changes their rows; declare "
            f"row_access: ClassVar[RowAccess] = {_FORMS} on each {_RECIPE}"
        )
    if unregistered:
        named = ", ".join(f"{model!r} (seen_by={role})" for model, role in sorted(unregistered.items()))
        problems.append(
            f"served table(s) {named} open every row to a role the app's permission model "
            f"does not register by that name and rank; pass seen_by the role the permission "
            f"model declares {_RECIPE}"
        )
    return "; ".join(problems) or None


__all__ = [
    "OWNER",
    "OWNER_WRITES",
    "SHARED",
    "RowAccess",
    "declared_row_access",
    "effective_row_access",
    "owner_read_scope",
    "row_access_refusal",
    "unlisted_tables",
]
