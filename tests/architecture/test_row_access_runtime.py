"""Runtime security case ``rows.owner-private``: a served app holds reads to row access (ADR 0238).

Over HTTP and real persistence, through the routes ``create_app`` composes: a reader sees and
changes only their own rows of an owner table through every read path (the list and its total,
the detail route, and a relationship loaded lazily, in a batch and joined); a caller who clears
``seen_by`` sees every row and changes only their own; an anonymous caller of a public module
sees none. The ``shared`` table is the control: every admitted caller sees and changes every
row, so a filter that refused everything could not pass.
"""

import io
import uuid
from collections.abc import Iterator
from typing import ClassVar

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from sqlalchemy.orm import joinedload, relationship, selectinload
from sqlalchemy.pool import StaticPool
from sqlmodel import Field, Relationship, Session, SQLModel, create_engine

from terp.core import (
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    ControlPlane,
    ModuleSpec,
    NotFoundError,
    OnDelete,
    OperationCatalog,
    OwnedMixin,
    Page,
    PaginationDep,
    Policy,
    Principal,
    Ref,
    Roles,
    RowAccess,
    SessionDep,
    build_crud_router,
    create_app,
    route_policy,
)
from terp.core._internal.row_reader import bind_request_reader
from terp.core._internal.session_guard import WriteGuardedSession
from terp.core.audit import bind_audit_actor
from terp.core.db import get_session
from terp.core.permissions import Role
from terp.capabilities.files import FILES_OPERATIONS, FileRef, FileService
from terp.capabilities.files.links import open_link
from terp.capabilities.files.router import module as files_module

from .test_files_links import _CONTENT
from .test_files_links import _no_scanner as _no_scanner  # noqa: F401 - an autouse fixture
from .test_files_links import storage_root as storage_root  # noqa: F401 - a fixture


class Receipt(BaseTable, table=True):
    """A record a file is attached to through its declared reference (ADR 0057)."""

    __tablename__ = "_rt_receipt"
    row_access: ClassVar[RowAccess] = RowAccess.shared(reason="a test's receipts, read by every caller")
    attachment: uuid.UUID | None = FileRef()


class Claim(BaseTable, OwnedMixin, table=True):
    """One person's record: only its owner sees it, and an administrator sees every one."""

    __tablename__ = "rows_case_claim"
    row_access: ClassVar[RowAccess] = RowAccess.owner(seen_by=Roles.ADMIN)
    folder_id: uuid.UUID = Ref("rows_case_folder.id", on_delete=OnDelete.RESTRICT)
    label: str = Field(max_length=50)


class Folder(BaseTable, table=True):
    __tablename__ = "rows_case_folder"
    row_access: ClassVar[RowAccess] = RowAccess.shared(reason="the folders everyone files into")
    label: str = Field(max_length=50)
    # Without postponed annotations, so SQLModel reads the list and maps a collection.
    claims: list[Claim] = Relationship(sa_relationship=relationship(Claim))


class Draft(BaseTable, OwnedMixin, table=True):
    """Owner-private with no seen_by: an administrator is just another reader."""

    __tablename__ = "rows_case_draft"
    row_access: ClassVar[RowAccess] = RowAccess.owner()
    label: str = Field(max_length=50)


class Create(BaseSchema):
    label: str = Field(max_length=50)


class ClaimCreate(Create):
    folder_id: uuid.UUID


class Update(BaseUpdateSchema):
    label: str | None = Field(default=None, max_length=50)


class RowRead(BaseSchema):
    id: uuid.UUID
    label: str = Field(max_length=50)
    version: int


class FolderView(BaseSchema):
    claims: list[str] = Field(max_length=20)


class Folders(BaseService[Folder, Create, Update]):
    model = Folder


class ReceiptCreate(BaseSchema):
    attachment: uuid.UUID


class Receipts(BaseService[Receipt, ReceiptCreate, Update]):
    model = Receipt


class Claims(BaseService[Claim, ClaimCreate, Update]):
    model = Claim


class Drafts(BaseService[Draft, Create, Update]):
    model = Draft


ALICE, BOB, ADMIN = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
CALLERS = {
    "alice": Principal(id=ALICE, role=Roles.EDITOR),
    "bob": Principal(id=BOB, role=Roles.EDITOR),
    "admin": Principal(id=ADMIN, role=Roles.ADMIN),
}


@pytest.fixture
def engine():
    value = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(value)
    yield value
    value.dispose()


@pytest.fixture
def seeded(engine) -> dict[str, uuid.UUID]:
    """A shared folder, a claim and a draft each for alice, bob and the administrator."""
    ids: dict[str, uuid.UUID] = {}
    with WriteGuardedSession(engine) as session:
        ids["folder"] = Folders().create(session, Create(label="shared")).id
    for name, actor in (("alice", ALICE), ("bob", BOB), ("admin", ADMIN)):
        with WriteGuardedSession(engine) as session, bind_audit_actor(actor):
            ids[f"claim:{name}"] = Claims().create(
                session, ClaimCreate(folder_id=ids["folder"], label=name)
            ).id
            ids[f"draft:{name}"] = Drafts().create(session, Create(label=name)).id
    return ids


def _relationship_router() -> APIRouter:
    router = APIRouter()

    @router.get("/{folder_id}/claims/{loading}", response_model=FolderView)
    def folder_claims(folder_id: uuid.UUID, loading: str, session: SessionDep) -> FolderView:
        if loading == "lazy":
            folder = Folders().get(session, folder_id)
        else:
            loader = selectinload if loading == "selectin" else joinedload
            query = Folders().base_query().where(Folder.id == folder_id).options(
                loader(Folder.claims)  # type: ignore[arg-type]
            )
            folder = session.exec(query).unique().one()
        return FolderView(claims=sorted(claim.label for claim in folder.claims))

    return router


def _public_router() -> APIRouter:
    router = APIRouter()

    @router.get("/claims", response_model=Page[RowRead])
    @route_policy(Policy.public(reason="a public board, to prove it shows no one's private rows"))
    def claims(session: SessionDep, pagination: PaginationDep) -> Page[RowRead]:
        rows, total = Claims().list(session, skip=pagination.skip, limit=pagination.limit)
        return Page[RowRead].of([RowRead.model_validate(row) for row in rows], total, pagination)

    return router


@pytest.fixture
def client_for(engine) -> Iterator:
    caller: dict[str, Principal | None] = {"now": None}
    crud = {
        "claims": build_crud_router(
            Claims(), read_schema=RowRead, create_schema=ClaimCreate, update_schema=Update
        ),
        "drafts": build_crud_router(
            Drafts(), read_schema=RowRead, create_schema=Create, update_schema=Update
        ),
        "folders": build_crud_router(
            Folders(), read_schema=RowRead, create_schema=Create, update_schema=Update
        ),
    }
    folders_router = crud["folders"]
    folders_router.include_router(_relationship_router())
    app = create_app(
        [
            ModuleSpec(name="claims", router=crud["claims"], policy=Policy.default(), services=(Claims,)),
            ModuleSpec(name="drafts", router=crud["drafts"], policy=Policy.default(), services=(Drafts,)),
            ModuleSpec(name="folders", router=folders_router, policy=Policy.default(), services=(Folders,)),
            ModuleSpec(
                name="board",
                router=_public_router(),
                policy=Policy.public(reason="a public board that lists nothing private"),
                requires=("claims",),
            ),
        ],
        principal_provider=lambda: caller["now"],
    )

    def sessions() -> Iterator[Session]:
        with WriteGuardedSession(engine) as session:
            yield session

    app.dependency_overrides[get_session] = sessions
    client = TestClient(app)

    def as_caller(name: str | None) -> TestClient:
        caller["now"] = None if name is None else CALLERS[name]
        return client

    yield as_caller


def _listed(client: TestClient, module: str) -> tuple[set[str], int]:
    response = client.get(f"/api/v1/{module}/")
    assert response.status_code == 200, response.text
    page = response.json()
    return {item["label"] for item in page["items"]}, page["total"]


@pytest.mark.parametrize(
    ("caller", "claims", "drafts"),
    [
        ("alice", {"alice"}, {"alice"}),
        ("bob", {"bob"}, {"bob"}),
        ("admin", {"alice", "bob", "admin"}, {"admin"}),
    ],
)
def test_case_rows_owner_private_list_and_total(client_for, seeded, caller, claims, drafts) -> None:
    client = client_for(caller)
    assert _listed(client, "claims") == (claims, len(claims))
    assert _listed(client, "drafts") == (drafts, len(drafts))
    # The control: a shared table shows every row to every admitted caller.
    assert _listed(client, "folders") == ({"shared"}, 1)


def test_case_rows_owner_private_detail_and_writes(client_for, seeded) -> None:
    alice = client_for("alice")
    assert alice.get(f"/api/v1/claims/{seeded['claim:alice']}").status_code == 200
    bobs = f"/api/v1/claims/{seeded['claim:bob']}"
    assert alice.get(bobs).status_code == 404
    assert alice.patch(bobs, json={"label": "taken", "version": 1}).status_code == 404
    assert alice.delete(bobs).status_code == 404
    own = f"/api/v1/claims/{seeded['claim:alice']}"
    assert alice.patch(own, json={"label": "alice, edited", "version": 1}).status_code == 200

    admin = client_for("admin")
    assert admin.get(bobs).json()["label"] == "bob"  # seen_by reads every row...
    assert admin.patch(bobs, json={"label": "taken", "version": 1}).status_code == 403
    assert admin.delete(bobs).status_code == 403  # ...and changes only its own
    assert client_for("bob").get(bobs).json()["label"] == "bob"

    # No seen_by on drafts: an administrator does not see another person's draft.
    assert admin.get(f"/api/v1/drafts/{seeded['draft:alice']}").status_code == 404
    # The control: a shared row is changed by whoever the policy admits.
    folder = f"/api/v1/folders/{seeded['folder']}"
    assert alice.patch(folder, json={"label": "renamed", "version": 1}).status_code == 200


@pytest.mark.parametrize("loading", ["lazy", "selectin", "joined"])
@pytest.mark.parametrize(
    ("caller", "claims"),
    [("alice", ["alice"]), ("bob", ["bob"]), ("admin", ["admin", "alice", "bob"])],
)
def test_case_rows_owner_private_relationships(client_for, seeded, loading, caller, claims) -> None:
    response = client_for(caller).get(f"/api/v1/folders/{seeded['folder']}/claims/{loading}")
    assert response.status_code == 200, response.text
    assert response.json() == {"claims": claims}


def test_case_rows_owner_private_anonymous(client_for, seeded) -> None:
    anonymous = client_for(None)
    response = anonymous.get("/api/v1/board/claims")
    assert response.status_code == 200, response.text
    assert (response.json()["items"], response.json()["total"]) == ([], 0)
    # The same route under a signed-in caller shows that caller's rows, so the empty answer
    # above is the filter and not a route that returns nothing.
    signed_in = client_for("alice").get("/api/v1/board/claims").json()
    assert [item["label"] for item in signed_in["items"]] == ["alice"]


def test_case_rows_owner_private_files(engine, storage_root) -> None:
    """The files capability, composed: an administrator sees only their own uploads, while a
    file read on another decision's authority, an app-signed link or a declared reference, is
    still served to a reader who does not own it."""
    uploader, other = uuid.uuid4(), uuid.uuid4()
    with WriteGuardedSession(engine) as session, bind_audit_actor(uploader):
        row = FileService().store(
            session, filename="a.txt", content_type="text/plain", source=io.BytesIO(_CONTENT)
        )
    caller: dict[str, Principal | None] = {"now": Principal(id=uploader, role=Roles.ADMIN)}
    app = create_app(
        [files_module],
        control_plane=ControlPlane(operations=OperationCatalog(operations=FILES_OPERATIONS)),
        principal_provider=lambda: caller["now"],
    )

    def sessions() -> Iterator[Session]:
        with WriteGuardedSession(engine) as session:
            yield session

    app.dependency_overrides[get_session] = sessions
    client = TestClient(app)
    minted = client.get(f"/api/v1/files/{row.id}/link")
    assert minted.status_code == 200, minted.text

    caller["now"] = Principal(id=other, role=Roles.ADMIN)
    assert client.get(f"/api/v1/files/{row.id}").status_code == 404
    assert client.get("/api/v1/files/").json()["total"] == 0
    assert client.get(f"/api/v1/files/{row.id}/content").status_code == 404
    assert client.get(f"/api/v1/files/{row.id}/link").status_code == 404

    caller["now"] = None
    served = client.get(minted.json()["url"])
    assert served.status_code == 200 and served.content == _CONTENT

    # A declared reference on a stored row the reader may load serves the file it names.
    third = uuid.uuid4()
    with WriteGuardedSession(engine) as session, bind_audit_actor(uploader):
        receipt_id = Receipts().create(session, ReceiptCreate(attachment=row.id)).id
    with WriteGuardedSession(engine) as session, bind_audit_actor(third):
        someone_elses = FileService().store(
            session, filename="b.txt", content_type="text/plain", source=io.BytesIO(_CONTENT)
        )
    with WriteGuardedSession(engine) as session, bind_request_reader(other, Role("admin", 30)):
        stored = session.get(Receipt, receipt_id)
        link = FileService().link_for(session, stored, "attachment")
        assert open_link(link.url.rsplit("/", 1)[1]) == (row.id, False)
        assert FileService().load_for(session, stored, "attachment")[1] == _CONTENT
        # The reference followed is the stored one. A row built in memory, and a stored row
        # whose reference was changed and not saved, each name a file nothing authorized.
        for forged in (Receipt(attachment=someone_elses.id), stored):
            forged.attachment = someone_elses.id
            with pytest.raises(NotFoundError):
                FileService().link_for(session, forged, "attachment")
            with pytest.raises(NotFoundError):
                FileService().load_for(session, forged, "attachment")
