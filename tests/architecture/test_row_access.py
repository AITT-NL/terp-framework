"""A table says who sees and changes its rows, and the kernel holds reads to it (ADR 0238).

Three things are proven here, each against the kernel alone:

* the declaration: its three forms, and the refusals of every form that does not say what
  holds (an empty reason, an owner form on a table without owners, ``shared`` on one with
  them, a ``row_access`` that is not a ``RowAccess``);
* the read filter an owner table gets, in every context a read happens in: a request's
  caller who clears ``seen_by`` and one who does not, an anonymous request, a job with an
  actor and one without, inline in a request or not, and work nothing is bound for; that it
  reads the reader the kernel bound, never an audit actor code rebinds; and the one internal
  way past it;
* the composition refusal of a served table that has not declared.

The same behaviour over HTTP, through every read path of a running app, is the runtime
security case ``rows.owner-private`` (``tests/runtime_security``).
"""

from __future__ import annotations

import asyncio
import importlib
import subprocess
import sys
import textwrap
import uuid
from collections.abc import Iterator
from types import ModuleType
from typing import ClassVar

import pytest
from sqlalchemy import Engine
from sqlalchemy.pool import StaticPool
from starlette.requests import HTTPConnection
from sqlmodel import Field, Session, SQLModel, create_engine, select

from terp.core import (
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    ModuleSpec,
    NotFoundError,
    OwnedMixin,
    PermissionDeniedError,
    Policy,
    Roles,
    Relation,
    RowAccess,
    create_app,
)
from terp.core._boot_refusals import BootError
from terp.core._internal.job_runtime import run_job
from terp.core._internal.row_reader import (
    KERNEL_ONLY_CONTROLS,
    RowReader,
    bind_job_reader,
    bind_request_reader,
    current_row_reader,
    vouched_owner_read,
)
from terp.core._internal.session_guard import WriteGuardedSession
from terp.core.app import Principal, build_audit_actor_binder
from terp.core.control_plane import ControlPlane
from terp.core.audit import bind_audit_actor
from terp.core.jobs import JobCatalog, JobDefinition, JobEnvelope, configure_jobs
from terp.core.permissions import PermissionModel, Role
from terp.core.row_access import (
    OWNER,
    OWNER_WRITES,
    SHARED,
    _refuse_a_malformed_declaration,
    declared_row_access,
    effective_row_access,
    row_access_refusal,
)


class _Private(BaseTable, OwnedMixin, table=True):
    """Composes OwnedMixin and declares nothing: read as RowAccess.owner()."""

    __tablename__ = "_ra_private"
    label: str = Field(max_length=50)


class _AdminSeen(BaseTable, OwnedMixin, table=True):
    __tablename__ = "_ra_admin_seen"
    row_access: ClassVar[RowAccess] = RowAccess.owner(seen_by=Roles.ADMIN)
    label: str = Field(max_length=50)


class _OwnerWrites(BaseTable, OwnedMixin, table=True):
    __tablename__ = "_ra_owner_writes"
    row_access: ClassVar[RowAccess] = RowAccess.owner_writes(
        reason="posted for everyone the policy admits to read"
    )
    label: str = Field(max_length=50)


class _Shared(BaseTable, table=True):
    __tablename__ = "_ra_shared"
    row_access: ClassVar[RowAccess] = RowAccess.shared(reason="the team's common list")
    label: str = Field(max_length=50)


class _Create(BaseSchema):
    label: str = Field(max_length=50)


class _Update(BaseUpdateSchema):
    label: str | None = Field(default=None, max_length=50)


class _Privates(BaseService[_Private, _Create, _Update]):
    model = _Private


class _AdminSeens(BaseService[_AdminSeen, _Create, _Update]):
    model = _AdminSeen


class _OwnerWritesService(BaseService[_OwnerWrites, _Create, _Update]):
    model = _OwnerWrites


class _Shareds(BaseService[_Shared, _Create, _Update]):
    model = _Shared


ALICE, BOB = uuid.uuid4(), uuid.uuid4()
#: A rung above the built-in ladder, as an app's own permission model may define.
OWNER_ROLE = Role("owner", 40)


@pytest.fixture
def engine() -> Iterator[Engine]:
    eng = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(eng)
    try:
        yield eng
    finally:
        eng.dispose()


def _seed(engine: Engine, service: BaseService, *owners: uuid.UUID | None) -> None:
    """One row per owner, labelled by who owns it (``None``: written with no actor)."""
    for owner in owners:
        with Session(engine) as session, bind_audit_actor(owner):
            service.create(session, _Create(label="nobody" if owner is None else str(owner)))


def _labels(engine: Engine, service: BaseService) -> set[str]:
    with Session(engine) as session:
        rows, total = service.list(session, skip=0, limit=50)
    assert total == len(rows)  # the count is narrowed with the page, not after it
    return {row.label for row in rows}


# --------------------------------------------------------------------------- #
# the declaration
# --------------------------------------------------------------------------- #
def test_each_form_says_what_it_is() -> None:
    assert RowAccess.owner() == RowAccess._of(OWNER, None, None)
    seen = RowAccess.owner(seen_by=Roles.ADMIN)
    assert (seen.kind, seen.seen_by, seen.reason) == (OWNER, Role("admin", 30), None)
    assert RowAccess.owner(seen_by=OWNER_ROLE).seen_by == OWNER_ROLE
    writes = RowAccess.owner_writes(reason="  read by everyone  ")
    assert (writes.kind, writes.seen_by, writes.reason) == (OWNER_WRITES, None, "read by everyone")
    shared = RowAccess.shared(reason="the team's list")
    assert (shared.kind, shared.reason) == (SHARED, "the team's list")


def test_there_is_no_positional_spelling() -> None:
    with pytest.raises(TypeError, match=r"RowAccess.owner\(\), RowAccess.owner_writes"):
        RowAccess()
    with pytest.raises(TypeError, match="terp guide ownership"):
        RowAccess("owner", None, None)


@pytest.mark.parametrize("reason", ["", "   ", None, 7])
@pytest.mark.parametrize("form", [RowAccess.owner_writes, RowAccess.shared])
def test_a_wider_form_owes_its_sentence(form, reason) -> None:
    with pytest.raises(ValueError, match=r"needs a sentence saying why .*terp guide ownership"):
        form(reason=reason)


@pytest.mark.parametrize("seen_by", ["admin", 30, object()])
def test_seen_by_takes_a_role(seen_by) -> None:
    with pytest.raises(TypeError, match=r"takes a role, such as Roles.ADMIN"):
        RowAccess.owner(seen_by=seen_by)


class _Plain:
    pass


class _Owned(OwnedMixin):
    pass


def _declaring(base: type, attrs: dict[str, object]) -> type:
    """A stand-in model class; the annotation keeps pydantic from reading it as a field."""
    return type("Declared", (base,), {**attrs, "__annotations__": {"row_access": ClassVar[object]}})


@pytest.mark.parametrize(
    ("base", "declared", "message"),
    [
        (_Plain, RowAccess.owner(), r"declares RowAccess.owner\(\) but its rows have no owner"),
        (
            _Plain,
            RowAccess.owner_writes(reason="x"),
            r"declares RowAccess.owner_writes\(\) but its rows have no owner",
        ),
        (_Owned, RowAccess.related(read=[Relation("id")]), "Use an owner form"),
        (_Owned, RowAccess.shared(reason="x"), r"composes OwnedMixin, .* but declares RowAccess.shared"),
        (_Plain, "shared", r"row_access is 'shared', which no read is held to"),
        (_Owned, {"kind": "owner"}, r"which no read is held to"),
    ],
)
def test_a_declaration_its_traits_contradict_is_refused(base, declared, message) -> None:
    model = _declaring(base, {"row_access": declared})
    with pytest.raises(TypeError, match=message):
        _refuse_a_malformed_declaration(None, model)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("base", "declared"),
    [
        (_Plain, None),
        (_Owned, None),
        (_Plain, RowAccess.shared(reason="x")),
        (_Owned, RowAccess.owner()),
        (_Owned, RowAccess.owner(seen_by=Roles.ADMIN)),
        (_Owned, RowAccess.owner_writes(reason="x")),
    ],
)
def test_a_declaration_its_traits_admit_is_left_alone(base, declared) -> None:
    attrs = {} if declared is None else {"row_access": declared}
    _refuse_a_malformed_declaration(None, _declaring(base, attrs))  # type: ignore[arg-type]


def test_the_refusal_runs_when_a_table_is_mapped() -> None:
    """Wired to mapping, so a bad declaration fails at import. In a child process, because a
    refused class would otherwise stay in this process's shared mapper registry."""
    script = textwrap.dedent(
        """
        from typing import ClassVar
        from sqlmodel import Field
        from terp.core import BaseTable, RowAccess

        try:
            class Wrong(BaseTable, table=True):
                __tablename__ = "_ra_wrong"
                row_access: ClassVar[RowAccess] = RowAccess.owner()
                label: str = Field(max_length=5)
        except TypeError as refused:
            print("refused:", refused)
        else:
            print("mapped")
        """
    )
    result = subprocess.run(  # noqa: S603 - the interpreter running this suite, a fixed script
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=120, check=False
    )
    assert "refused: Wrong declares RowAccess.owner() but its rows have no owner" in result.stdout, (
        result.stdout + result.stderr
    )


def test_what_a_table_is_read_as() -> None:
    assert declared_row_access(_Private) is None
    assert effective_row_access(_Private) == RowAccess.owner()
    assert declared_row_access(_AdminSeen) == RowAccess.owner(seen_by=Roles.ADMIN)
    assert effective_row_access(_Shared).kind == SHARED
    assert effective_row_access(_Plain) is None


# --------------------------------------------------------------------------- #
# the owner read filter, in each context a read happens in
# --------------------------------------------------------------------------- #
def test_a_script_that_binds_an_actor_reads_only_their_own_rows(engine: Engine) -> None:
    """Nothing bound a reader (no request, no job): the actor a command binds is the reader."""
    _seed(engine, _Privates(), ALICE, BOB)
    with bind_audit_actor(ALICE):
        assert _labels(engine, _Privates()) == {str(ALICE)}
    with bind_audit_actor(BOB):  # the mirror image: a filter, not an ordering accident
        assert _labels(engine, _Privates()) == {str(BOB)}


def test_another_owners_row_is_not_found_rather_than_forbidden(engine: Engine) -> None:
    with Session(engine) as session, bind_audit_actor(ALICE):
        row = _Privates().create(session, _Create(label="alice's"))
        row_id, version = row.id, row.version
    with Session(engine) as session, bind_audit_actor(BOB):
        with pytest.raises(NotFoundError):
            _Privates().get(session, row_id)
        with pytest.raises(NotFoundError):
            _Privates().update(session, row_id, _Update(label="bob's now", version=version))
        with pytest.raises(NotFoundError):
            _Privates().delete(session, row_id)


def test_work_nothing_is_bound_for_is_not_narrowed(engine: Engine) -> None:
    _seed(engine, _Privates(), ALICE, BOB, None)
    assert _labels(engine, _Privates()) == {str(ALICE), str(BOB), "nobody"}


def test_a_request_reads_as_its_caller_whatever_actor_code_binds(engine: Engine) -> None:
    """`bind_audit_actor` is public: rebinding it changes who a write is stamped with, never
    whose rows a request reads."""
    _seed(engine, _Privates(), ALICE, BOB, None)
    with bind_request_reader(ALICE, Role("viewer", 10)):
        for actor in (BOB, None):
            with bind_audit_actor(actor):
                assert _labels(engine, _Privates()) == {str(ALICE)}


def test_a_job_reads_as_its_actor_whatever_actor_code_binds(engine: Engine) -> None:
    _seed(engine, _Privates(), ALICE, BOB, None)
    with bind_job_reader(ALICE):
        for actor in (BOB, None):
            with bind_audit_actor(actor):
                assert _labels(engine, _Privates()) == {str(ALICE)}


def test_a_job_with_no_actor_reads_the_rows_nobody_owns(engine: Engine) -> None:
    """Nobody originated it and no system actor stands in: it reads what that absent actor
    owns, the rows written with no actor, and nobody's own rows."""
    _seed(engine, _Privates(), ALICE, BOB, None)
    with bind_job_reader(None):
        assert _labels(engine, _Privates()) == {"nobody"}


def test_a_row_with_no_owner_is_shown_to_no_actor(engine: Engine) -> None:
    _seed(engine, _Privates(), None)
    with bind_audit_actor(ALICE):
        assert _labels(engine, _Privates()) == set()
    with bind_request_reader(ALICE, Role("admin", 30)):
        assert _labels(engine, _Privates()) == set()  # no seen_by: an admin is just a reader


def test_an_anonymous_request_reads_no_owner_row(engine: Engine) -> None:
    _seed(engine, _Privates(), ALICE, None)
    _seed(engine, _AdminSeens(), ALICE)
    with bind_request_reader(None, None):
        assert _labels(engine, _Privates()) == set()
        assert _labels(engine, _AdminSeens()) == set()


@pytest.mark.parametrize(
    ("role", "sees"),
    [
        (Role("viewer", 10), {"alice"}),
        (Role("editor", 20), {"alice"}),
        (Role("admin", 30), {"alice", "bob", "nobody"}),
        (OWNER_ROLE, {"alice", "bob", "nobody"}),
    ],
)
def test_seen_by_opens_every_row_to_that_rank_and_above(engine: Engine, role, sees) -> None:
    for owner, label in ((ALICE, "alice"), (BOB, "bob"), (None, "nobody")):
        with Session(engine) as session, bind_audit_actor(owner):
            _AdminSeens().create(session, _Create(label=label))
    with bind_request_reader(ALICE, role):
        assert _labels(engine, _AdminSeens()) == sees


def test_seen_by_reads_every_row_and_changes_only_its_own(engine: Engine) -> None:
    with Session(engine) as session, bind_audit_actor(BOB):
        row = _AdminSeens().create(session, _Create(label="bob's"))
        row_id, version = row.id, row.version
    with Session(engine) as session, bind_request_reader(ALICE, Role("admin", 30)), bind_audit_actor(ALICE):
        assert _AdminSeens().get(session, row_id).label == "bob's"
        with pytest.raises(PermissionDeniedError):
            _AdminSeens().update(session, row_id, _Update(label="alice's now", version=version))


def test_seen_by_needs_a_request(engine: Engine) -> None:
    """A role is a request's fact: a job sees its actor's rows, even run inline in a request
    whose caller clears `seen_by`."""
    _seed(engine, _AdminSeens(), ALICE, BOB)
    with bind_request_reader(BOB, Role("admin", 30)), bind_job_reader(ALICE):
        assert _labels(engine, _AdminSeens()) == {str(ALICE)}


class _Nothing(BaseSchema):
    pass


def test_run_job_binds_the_actor_it_runs_as_not_the_request_that_ran_it(engine: Engine) -> None:
    """An inline queue runs a job inside the request that enqueued it; a worker does not. The
    job reads the same rows either way."""
    seen: list[RowReader | None] = []
    job = JobDefinition(
        name="ra.reader",
        payload_schema=_Nothing,
        handler=lambda _ctx, _payload: seen.append(current_row_reader()),
    )
    configure_jobs(JobCatalog([job]))
    envelope = JobEnvelope(name="ra.reader", payload={}, actor_id=ALICE)
    with bind_request_reader(BOB, Role("admin", 30)):
        run_job(envelope, session_factory=lambda: Session(engine))
        assert current_row_reader() == RowReader(BOB, Role("admin", 30), request=True)
    assert seen == [RowReader(ALICE, None, request=False)]


def test_owner_writes_reads_every_row_and_changes_only_its_own(engine: Engine) -> None:
    with Session(engine) as session, bind_audit_actor(BOB):
        row = _OwnerWritesService().create(session, _Create(label="bob's"))
        row_id, version = row.id, row.version
    with Session(engine) as session, bind_request_reader(ALICE, Role("viewer", 10)), bind_audit_actor(ALICE):
        assert _OwnerWritesService().get(session, row_id).label == "bob's"
        with pytest.raises(PermissionDeniedError):
            _OwnerWritesService().update(session, row_id, _Update(label="x", version=version))
    with bind_request_reader(None, None):
        assert _labels(engine, _OwnerWritesService()) == {"bob's"}


def test_shared_reads_and_changes_every_row(engine: Engine) -> None:
    with Session(engine) as session, bind_audit_actor(BOB):
        row = _Shareds().create(session, _Create(label="bob's"))
        row_id, version = row.id, row.version
    with Session(engine) as session, bind_request_reader(ALICE, Role("viewer", 10)), bind_audit_actor(ALICE):
        assert _Shareds().update(session, row_id, _Update(label="ours", version=version)).label == "ours"


def test_the_request_session_narrows_a_plain_orm_read(engine: Engine) -> None:
    """Not only base_query: the session writes the row scope into a select that bypasses it."""
    _seed(engine, _Privates(), ALICE, BOB)
    with WriteGuardedSession(engine) as session, bind_request_reader(ALICE, Role("viewer", 10)):
        assert {row.label for row in session.exec(select(_Private)).all()} == {str(ALICE)}


# --------------------------------------------------------------------------- #
# the one way past it, kept internal
# --------------------------------------------------------------------------- #
def test_a_vouched_read_sees_past_the_owner_filter_for_that_model_only(engine: Engine) -> None:
    _seed(engine, _Privates(), BOB)
    _seed(engine, _AdminSeens(), BOB)
    with bind_request_reader(None, None):
        with vouched_owner_read(_Private):
            assert _labels(engine, _Privates()) == {str(BOB)}
            assert _labels(engine, _AdminSeens()) == set()  # vouching names one model
        assert _labels(engine, _Privates()) == set()  # and ends with its block


def test_a_vouched_read_changes_nothing(engine: Engine) -> None:
    with Session(engine) as session, bind_audit_actor(BOB):
        row = _Privates().create(session, _Create(label="bob's"))
        row_id, version = row.id, row.version
    with Session(engine) as session, bind_audit_actor(ALICE), vouched_owner_read(_Private):
        assert _Privates().get(session, row_id).label == "bob's"
        with pytest.raises(PermissionDeniedError):
            _Privates().update(session, row_id, _Update(label="alice's now", version=version))


# --------------------------------------------------------------------------- #
# the request binder: who is reading
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("principal", "role"),
    [(None, None), (Principal(id=ALICE, role=Roles.EDITOR), Role("editor", 20))],
)
def test_every_request_binds_its_reader_and_unbinds_it(principal, role) -> None:
    binder = build_audit_actor_binder()

    async def serve() -> tuple[object, object]:
        dependency = binder(HTTPConnection({"type": "http"}), principal)
        await dependency.__anext__()
        seen = current_row_reader()
        with pytest.raises(StopAsyncIteration):
            await dependency.__anext__()
        # Asked here, in the context the binder ran in: `asyncio.run` gives `serve` a copy,
        # so asking after it returns would hold even for a binder that never unbound.
        return seen, current_row_reader()

    seen, after = asyncio.run(serve())
    caller = principal.id if principal is not None else None
    assert seen == RowReader(caller, role, request=True)
    assert after is None


def test_a_realtime_message_is_served_as_its_tickets_principal() -> None:
    """A redeemed ticket is the transport's authenticated caller: its messages read as that
    caller, `seen_by` included, and write as them, as a request does."""
    from terp.capabilities.realtime import configure_realtime, reset_realtime_configuration
    from terp.capabilities.realtime.router import _message_session
    from terp.capabilities.realtime.tickets import ConnectionTicket
    from terp.core.audit import audit_actor_ctx

    ticket = ConnectionTicket(
        principal=Principal(id=ALICE, role=Roles.ADMIN), channel="board", transport="websocket"
    )
    configure_realtime(message_session_provider=lambda: iter([Session()]))
    try:
        with bind_request_reader(None, None), _message_session(ticket):
            assert current_row_reader() == RowReader(ALICE, Role("admin", 30), request=True)
            assert audit_actor_ctx.get() == ALICE
    finally:
        reset_realtime_configuration()
    assert current_row_reader() is None and audit_actor_ctx.get() is None


def test_the_import_rule_and_the_kernel_name_the_same_controls() -> None:
    from terp.arch.rules.imports import KERNEL_ONLY_CONTROLS as RULE_COPY

    assert RULE_COPY == KERNEL_ONLY_CONTROLS


# --------------------------------------------------------------------------- #
# composition: a served table must have decided
# --------------------------------------------------------------------------- #
class _Undeclared(BaseTable, table=True):
    __tablename__ = "_ra_undeclared"
    label: str = Field(max_length=50)


class _Undeclareds(BaseService[_Undeclared, _Create, _Update]):
    model = _Undeclared


class _NotATable:
    model = _Plain


def test_a_served_table_that_has_not_decided_is_named() -> None:
    specs = [
        ModuleSpec(name="b", policy=Policy.default(), services=(_Undeclareds, _Shareds)),
        ModuleSpec(name="a", policy=Policy.default(), services=(_Privates, _NotATable)),
    ]
    refusal = row_access_refusal(specs)
    assert refusal is not None
    assert "'_Private' (module 'a'), '_Undeclared' (module 'b')" in refusal
    assert "_Shared" not in refusal and "_Plain" not in refusal
    assert "terp guide ownership" in refusal


def test_every_served_table_declared_is_no_refusal() -> None:
    specs = [ModuleSpec(name="a", policy=Policy.default(), services=(_Shareds, _AdminSeens))]
    assert row_access_refusal(specs) is None
    assert row_access_refusal(specs, PermissionModel()) is None


@pytest.mark.parametrize(
    "ladder",
    [
        # `admin` is the top rung, but at 40: `Roles.ADMIN` carries 30, a rung members hold.
        (Role("viewer", 10), Role("member", 30), Role("admin", 40)),
        # No `admin` at all.
        (Role("viewer", 10), Role("editor", 20), Role("owner", 30)),
    ],
)
def test_seen_by_must_be_a_role_the_app_registers_by_name_and_rank(ladder) -> None:
    """The filter opens rows at the rank `seen_by` carries; every view shows the rank the
    app's ladder gives that name. A mismatch is a privilege discrepancy, refused at boot as
    a policy citing a shadowed role is."""
    specs = [ModuleSpec(name="a", policy=Policy.default(), services=(_AdminSeens, _Shareds))]
    refusal = row_access_refusal(specs, PermissionModel(roles=ladder))
    assert refusal is not None
    assert "'_AdminSeen' (seen_by=Role(name='admin', rank=30))" in refusal
    assert "does not register by that name and rank" in refusal
    assert "_Shared" not in refusal and refusal.endswith("(fix recipe: terp guide ownership, ADR 0238)")
    # An undeclared table and a mismatched one are both named, in one refusal.
    both = row_access_refusal(
        [*specs, ModuleSpec(name="b", policy=Policy.default(), services=(_Undeclareds,))],
        PermissionModel(roles=ladder),
    )
    assert both is not None and "'_Undeclared' (module 'b')" in both and "'_AdminSeen'" in both


_CAPABILITY_MODELS = (
    "access", "audit", "files", "groups", "identity", "leases", "mfa", "outbox", "sync",
    "webhooks",
)


def test_every_table_a_capability_ships_has_decided() -> None:
    """The runtime half for what ships: most capabilities serve their tables without declaring
    a service, so the composition refusal does not reach them. The framework's own scan of
    each capability runs the build-time rule over its source as well."""
    for name in _CAPABILITY_MODELS:
        importlib.import_module(f"terp.capabilities.{name}.models")
    shipped = [
        mapper.class_
        for mapper in SQLModel._sa_registry.mappers  # type: ignore[attr-defined]
        if mapper.class_.__module__.startswith("terp.capabilities.")
    ]
    assert len(shipped) >= 21, "the capability tables were not all imported"
    assert [model.__qualname__ for model in shipped if declared_row_access(model) is None] == []
    # And the one the files capability serves is the secure form, not a wider one.
    from terp.capabilities.files import File

    assert declared_row_access(File) == RowAccess.owner()


@pytest.mark.parametrize("owned", [True, False])
def test_composition_refuses_an_internal_service_missing_from_the_record(
    monkeypatch: pytest.MonkeyPatch, owned: bool,
) -> None:
    from terp.cli.access import build_access_graph
    from terp.core.module_names import ModuleOwnership

    package = "sample.modules.drafts"
    registry = ModuleType("control_plane.modules.drafts")
    registry.LEGACY_TABLES = ("_ra_shared", "_ra_admin_seen")
    ownership = ModuleOwnership(package, registry, "drafts") if owned else None
    if owned:
        monkeypatch.setitem(sys.modules, registry.__name__, registry)
    manifest = ModuleType(package + ".module")
    internal = ModuleType(package + ".nested.service")
    internal.Store = type("Store", (_Shareds,), {"__module__": internal.__name__})
    internal.alias = internal.Store
    internal.imported = _Privates
    internal.no_table = type("Empty", (BaseService,), {"__module__": internal.__name__})
    sibling = ModuleType(package + "_old.service")
    sibling.Other = type("Other", (_Privates,), {"__module__": sibling.__name__})
    alias = ModuleType(package + "_old.module")
    for file in (manifest, internal, sibling, alias):
        monkeypatch.setitem(sys.modules, file.__name__, file)

    def mount(*services):
        manifest.module = ModuleSpec(
            name="drafts", policy=Policy.default(), services=services, ownership=ownership,
        )
        alias.module = manifest.module
        return create_app([manifest.module])

    for services in ((), (_AdminSeens,)):
        with pytest.raises(BootError) as caught:
            mount(*services)
        message = str(caught.value)
        assert "'drafts' uses the table '_ra_shared'" in message
        assert message.count(internal.__name__ + ".Store") == 1
        assert "Add Store to services=(...) in the ModuleSpec of 'drafts'" in message
        with pytest.raises(ValueError, match="Add Store to services="):
            build_access_graph(ControlPlane.default(), [manifest.module])
    mount(internal.Store)
    graph = build_access_graph(ControlPlane.default(), [manifest.module])
    assert set(graph["modules"][0]["rows"]) == {"_ra_shared"}
    # A filtered subclass of an already represented service adds no table.
    mount(_Shareds)
    # A same-named spec in another app does not inherit this package's classes.
    create_app([ModuleSpec(name="drafts", policy=Policy.default())])
    elsewhere = ModuleType(registry.__name__)
    elsewhere.LEGACY_TABLES = registry.LEGACY_TABLES
    other = ModuleOwnership(package, elsewhere, "drafts")
    create_app([ModuleSpec(name="drafts", policy=Policy.default(), ownership=other)])


def test_create_app_refuses_a_served_table_that_has_not_decided() -> None:
    undecided = ModuleSpec(name="drafts", policy=Policy.default(), services=(_Privates,))
    with pytest.raises(BootError, match=r"'_Private' \(module 'drafts'\) do not say who sees"):
        create_app([undecided])
    create_app([ModuleSpec(name="drafts", policy=Policy.default(), services=(_AdminSeens,))])


def test_create_app_holds_seen_by_to_the_apps_own_ladder() -> None:
    """The boot refusal reads the control plane's permission model, not the built-in ladder:
    `Roles.ADMIN` boots against the default model and is refused where `admin` ranks 40."""
    ladder = PermissionModel(roles=(Role("viewer", 10), Role("member", 30), Role("admin", 40)))
    spec = ModuleSpec(name="drafts", policy=Policy.public(reason="probe"), services=(_AdminSeens,))
    with pytest.raises(BootError, match=r"'_AdminSeen' \(seen_by=Role\(name='admin', rank=30\)\)"):
        create_app([spec], control_plane=ControlPlane(permissions=ladder))
    create_app([spec])
