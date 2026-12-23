"""``backend-reads``: every read of the app is opened once before "verified" (ADR 0257).

Each test writes a small project and runs the check on it as ``terp verify`` does: a real child
process, the project's own migrations, a scratch database. Two projects hold most cases, because
one round opens every read of an app: ``workshop`` is an app that works, and ``desk`` has one
operation for each way a read can fail or be left alone.
"""

from __future__ import annotations

import contextlib
import datetime
import decimal
import functools
import importlib
import importlib.util
import inspect
import json
import pathlib
import runpy
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
from typing import Any

import pydantic
import pytest
import sqlalchemy as sa

from terp.cli.verify import PROFILES

GITIGNORE = "__pycache__/\nvar/\n"

MAIN = '''
"""The composition root."""

from control_plane import control_plane
from terp.capabilities.access import enforce_permission
from terp.capabilities.audit import persist_audit
from terp.capabilities.auth import build_me_module, tenant_from_bearer
from terp.capabilities.identity import IdentityService
from terp.capabilities.tenancy import TenantMiddleware
from terp.core import create_app
from starlette.middleware import Middleware
{imports}

_identity = IdentityService(control_plane.permissions)


def build():
    return create_app(
        [build_me_module(_identity.current_user), {modules}],
        principal_provider=_identity.principal_provider(),
        permission_enforcer=enforce_permission,
        discover_capabilities=True,
        capability_names=("access", "audit", "files", "groups", "users"),
        control_plane=control_plane,
        audit_sink=persist_audit,
        middleware=[Middleware(TenantMiddleware, resolve_tenant=tenant_from_bearer)],
        require_token_revocation=True,
    )


app = build()
'''

CONTROL_PLANE = """
from terp.capabilities.access import ACCESS_OPERATIONS
from terp.capabilities.audit import AUDIT_OPERATIONS
from terp.capabilities.auth import AUTH_OPERATIONS
from terp.capabilities.files import FILES_OPERATIONS
from terp.capabilities.groups import GROUPS_OPERATIONS
from terp.capabilities.users import USERS_OPERATIONS
from terp.core import ControlPlane, OperationCatalog, Permission, PermissionModel, RateLimit, SecurityConfig
from terp.core.permissions import ADMIN

control_plane = ControlPlane(
    operations=OperationCatalog(operations=(
        *ACCESS_OPERATIONS, *AUDIT_OPERATIONS, *AUTH_OPERATIONS, *FILES_OPERATIONS, *GROUPS_OPERATIONS,
        *USERS_OPERATIONS,
    )),
    permissions=PermissionModel(permissions=(Permission("vault.open", min_role=ADMIN),)),
    security=SecurityConfig(rate_limit=RateLimit(requests=4, window_seconds=600)),
)
"""

#: What every module file below starts with.
MODULE = """
import datetime
import decimal
import uuid
from typing import ClassVar

import sqlalchemy as sa
from fastapi import APIRouter
from sqlmodel import Field, Session, func, select

from terp.core import (
    AppError, BaseSchema, BaseService, BaseTable, BaseUpdateSchema, FilterField, ModuleSpec, NotFoundError, OnDelete,
    Page, PaginationDep, Policy, Ref, RowAccess, SessionDep, SortField, ValidationFailedError, WriteSessionDep,
    build_crud_router,
)

router = APIRouter()
SHARED = RowAccess.shared(reason="a test's rows, which every caller of the test reads and changes")
"""

MIGRATION = """
import sqlalchemy as sa
from alembic import op

revision = "{revision}"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "{table}",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        {columns}
    )


def downgrade():
    op.drop_table("{table}")
"""


def write(root: pathlib.Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def module_files(name: str, table: str, code: str, columns: str) -> dict[str, str]:
    """One module in one file, and the migration that makes its table."""
    migration = MIGRATION.format(revision=f"{name}0001", table=table, columns=columns)
    return {
        f"app/modules/{name}/__init__.py": "",
        f"app/modules/{name}/models.py": f"from app.modules.{name} import module\n",
        f"app/modules/{name}/module.py": MODULE + code,
        f"app/modules/{name}/migrations/versions/{name}0001_create.py": migration,
    }


def project(root: pathlib.Path, modules: dict[str, tuple[str, str, str]]) -> pathlib.Path:
    """A project under Git whose app mounts *modules*: name to (table, code, columns)."""
    imports = "\n".join(f"from app.modules.{name}.module import module as {name}" for name in modules)
    write(root, {
        ".gitignore": GITIGNORE,
        "app/__init__.py": "",
        "app/main.py": MAIN.format(imports=imports, modules=", ".join(modules)),
        "app/modules/__init__.py": "",
        "control_plane/__init__.py": CONTROL_PLANE,
    })
    for name, (table, code, columns) in modules.items():
        write(root, module_files(name, table, code, columns))
    return root


def reads(root: pathlib.Path, **limits: float) -> tuple[int, str]:
    """The verdict and the text of the check over the project at *root*."""
    assert importlib.util.find_spec("terp.cli.backend_reads"), "nothing in terp verify opens the reads of an app"
    from terp.cli.backend_reads import verify_backend_reads

    code, output, _ = verify_backend_reads(root, "note: ", **limits)
    return code, output


def part(name: str) -> Any:
    """One module of the check, asserted to exist so its absence is this test's failure."""
    assert importlib.util.find_spec(f"terp.cli.{name}"), f"terp.cli has no {name}"
    return importlib.import_module(f"terp.cli.{name}")


def entry(output: str, operation: str) -> str:
    """What the text says about *operation*, its line of code included."""
    lines = output.splitlines()
    for number, line in enumerate(lines):
        if line.startswith(f"  - {operation}"):
            return "\n".join([line, *(found for found in lines[number + 1 : number + 2] if found.startswith("      "))])
    return ""


def split(output: str) -> tuple[str, str]:
    """The part of a red text that names what failed, and the part that names what was not opened."""
    red, _, left = output.partition("\nNot opened:\n")
    return red, left


# --------------------------------------------------------------------------- #
# an app that works
# --------------------------------------------------------------------------- #
TOOLS = ("tool", '''
class Tool(BaseTable, table=True):
    __tablename__ = "tool"
    row_access: ClassVar[RowAccess] = SHARED
    name: str = Field(max_length=80)
    price: decimal.Decimal | None = Field(default=None, max_digits=8, decimal_places=2)
    code: str = Field(max_length=8)


class ToolCreate(BaseSchema):
    name: str = Field(max_length=80)
    price: decimal.Decimal | None = Field(default=None, ge=0, max_digits=8, decimal_places=2)
    code: str = Field(max_length=8, regex="^[A-Z]{2}[0-9]{4}$")


class ToolUpdate(BaseUpdateSchema):
    name: str | None = Field(default=None, max_length=80)


class ToolRead(BaseSchema):
    id: uuid.UUID
    name: str
    price: decimal.Decimal | None


class Tools(BaseService[Tool, ToolCreate, ToolUpdate]):
    model = Tool


router = build_crud_router(Tools(), read_schema=ToolRead, create_schema=ToolCreate, update_schema=ToolUpdate)
module = ModuleSpec(name="tools", router=router, services=(Tools,), policy=Policy.default())
''', '''sa.Column("name", sa.String(80), nullable=False),
        sa.Column("price", sa.Numeric(8, 2)),
        sa.Column("code", sa.String(8), nullable=False),''')

LOANS = ("loan", '''
from fastapi.responses import StreamingResponse


class Loan(BaseTable, table=True):
    __tablename__ = "loan"
    row_access: ClassVar[RowAccess] = SHARED
    tool_id: uuid.UUID = Ref("tool.id", on_delete=OnDelete.RESTRICT)
    borrower: str = Field(max_length=80)
    starts_on: datetime.date
    ends_on: datetime.date


class LoanCreate(BaseSchema):
    tool_id: uuid.UUID
    borrower: str = Field(max_length=80)
    starts_on: datetime.date
    ends_on: datetime.date


class LoanRead(LoanCreate):
    id: uuid.UUID


class Loans(BaseService[Loan, LoanCreate, BaseUpdateSchema]):
    model = Loan


@router.get("/", response_model=Page[LoanRead])
def list_loans(session: SessionDep, pagination: PaginationDep):
    rows, total = Loans().list(session, skip=pagination.skip, limit=pagination.limit)
    return Page[LoanRead].of([LoanRead.model_validate(row, from_attributes=True) for row in rows], total, pagination)


@router.get("/feed")
def feed() -> StreamingResponse:
    async def messages():
        import asyncio

        yield "data: hello\\n\\n"
        await asyncio.Event().wait()

    return StreamingResponse(messages(), media_type="text/event-stream")


@router.post("/", response_model=LoanRead, status_code=201)
def lend(session: WriteSessionDep, data: LoanCreate) -> LoanRead:
    if data.ends_on <= data.starts_on:
        raise ValidationFailedError("A loan ends after it starts.")
    return LoanRead.model_validate(Loans().create(session, data), from_attributes=True)


@router.get("/{loan_id}", response_model=LoanRead)
def one_loan(session: SessionDep, loan_id: uuid.UUID) -> LoanRead:
    return LoanRead.model_validate(Loans().get(session, loan_id), from_attributes=True)


module = ModuleSpec(name="loans", router=router, services=(Loans,), policy=Policy.default())
''', '''sa.Column("tool_id", sa.Uuid(), sa.ForeignKey("tool.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("borrower", sa.String(80), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=False),''')

REGIONS = ("region", '''
from terp.capabilities.tenancy import TenantScopedMixin, TenantScopedService


class Region(BaseTable, TenantScopedMixin, table=True):
    __tablename__ = "region"
    row_access: ClassVar[RowAccess] = SHARED
    name: str = Field(max_length=80)


class RegionCreate(BaseSchema):
    name: str = Field(max_length=80)


class RegionUpdate(BaseUpdateSchema):
    name: str | None = Field(default=None, max_length=80)


class RegionRead(BaseSchema):
    id: uuid.UUID
    name: str
    tenant_id: uuid.UUID


class Regions(TenantScopedService[Region, RegionCreate, RegionUpdate]):
    model = Region


router = build_crud_router(Regions(), read_schema=RegionRead, create_schema=RegionCreate, update_schema=RegionUpdate)
module = ModuleSpec(name="regions", router=router, services=(Regions,), policy=Policy.default())
''', '''sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),''')


PAPERS = ("paper", '''
import io

from terp.capabilities.files import File, FileService, LocalFilesystemStorage, register_storage_backend

register_storage_backend("papers", LocalFilesystemStorage("var/papers"))


class Paper(BaseTable, table=True):
    __tablename__ = "paper"
    row_access: ClassVar[RowAccess] = SHARED
    file_id: uuid.UUID = Ref("file_object.id", on_delete=OnDelete.RESTRICT)


class PaperCreate(BaseSchema):
    text: str = Field(max_length=80)


class PaperRow(BaseSchema):
    file_id: uuid.UUID


class PaperRead(PaperRow):
    id: uuid.UUID


class Papers(BaseService[Paper, PaperRow, BaseUpdateSchema]):
    model = Paper


@router.post("/", response_model=PaperRead, status_code=201)
def write_down(session: WriteSessionDep, data: PaperCreate):
    for profile in ("default", "papers"):
        stored = FileService().store(
            session, filename="paper.txt", content_type="text/plain", source=io.BytesIO(data.text.encode()),
            profile=profile,
        )
    return Papers().create(session, PaperRow(file_id=stored.id))


@router.get("/{paper_id}/text", response_model=PaperCreate)
def text(session: SessionDep, paper_id: uuid.UUID):
    return PaperCreate(text=FileService().load(session, Papers().get(session, paper_id).file_id)[1].decode())


module = ModuleSpec(name="papers", router=router, services=(Papers,), policy=Policy.default())
''', 'sa.Column("file_id", sa.Uuid(), sa.ForeignKey("file_object.id", ondelete="RESTRICT"), nullable=False),')


def _git(root: pathlib.Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-C", str(root), *args],
        check=True, capture_output=True, text=True,
    ).stdout


def test_an_app_whose_reads_all_open_is_green_and_silent(tmp_path, monkeypatch):
    """Two modules, one row pointing at the other, a tenant's rows, a stored document, a stream,
    more reads than the app lets one address make in ten minutes; and nothing of it left behind."""
    # The loans come first, so the row a loan needs is not there in the first round.
    root = project(tmp_path / "workshop", {"loans": LOANS, "papers": PAPERS, "regions": REGIONS, "tools": TOOLS})
    _git(root, "init", "-q")
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "start")
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'mine.db'}")
    code, output = reads(root)
    assert code == 0, output
    assert output.startswith("8 of the app's 8 reads and "), output
    assert output.endswith(" of the framework's opened, with nothing saved and with 8 example row(s)"), output
    assert "\n" not in output and not output.startswith("note: "), output
    assert not (tmp_path / "mine.db").exists()
    assert _git(root, "status", "--porcelain") == ""
    assert [path for path in (root / "var").rglob("*") if path.is_file()] == []
    assert list(scratch.iterdir()) == []


def test_every_profile_runs_it():
    for name, checks in PROFILES.items():
        found = [check for check in checks if check.id == "backend-reads"]
        assert [(check.category, check.command) for check in found] == [
            ("backend-tests", "terp verify --only backend-reads")
        ], name


def test_who_asks_is_an_administrator_the_app_knows(tmp_path):
    """``/me`` looks the caller up, and a guarded route asks the highest role and the grants."""
    code = '''
from fastapi import Depends

from terp.capabilities.access import require_permission
from terp.core import Roles


class Seen(BaseSchema):
    ok: bool


@router.get("/", response_model=Seen, dependencies=[Depends(require_permission("vault.open"))])
def inside() -> Seen:
    raise RuntimeError("somebody came in")


module = ModuleSpec(name="vault", router=router, policy=Policy(read=Roles.ADMIN, write=Roles.ADMIN))
'''
    root = project(tmp_path, {"vault": ("vault", code, "")})
    result, output = reads(root)
    assert result == 1 and "RuntimeError: somebody came in" in entry(output, "GET /api/v1/vault/"), output
    assert "GET /api/v1/me" not in output, output


# --------------------------------------------------------------------------- #
# one operation for each way to fail, or to be left alone
# --------------------------------------------------------------------------- #
DESK = '''
import http.client
import time
import types

from fastapi import BackgroundTasks, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse


class Unreachable(AppError):
    status_code = 503
    code = "ledger_unreachable"
    default_message = "The ledger does not answer."


class Ticket(BaseTable, table=True):
    __tablename__ = "ticket"
    row_access: ClassVar[RowAccess] = SHARED
    title: str = Field(max_length=80)
    due_on: datetime.date | None = None


class TicketCreate(BaseSchema):
    title: str = Field(max_length=80)
    due_on: datetime.date | None = None


class TicketRead(BaseSchema):
    id: uuid.UUID
    title: str


class TicketDetail(TicketRead):
    handled_by: str


class Latest(BaseSchema):
    ticket: TicketDetail | None


class Figure(BaseSchema):
    value: float


class Tickets(BaseService[Ticket, TicketCreate, BaseUpdateSchema]):
    model = Ticket
    sortable = (SortField("title", Ticket.title),)


@router.post("/", response_model=TicketRead, status_code=201)
def create(session: WriteSessionDep, data: TicketCreate):
    return Tickets().create(session, data)


@router.get("/", response_model=Page[TicketRead])
def tickets(session: SessionDep, pagination: PaginationDep):
    rows, total = Tickets().list(session, skip=pagination.skip, limit=pagination.limit)
    return Page[TicketRead].of([TicketRead.model_validate(row, from_attributes=True) for row in rows], total, pagination)


@router.get("/latest", response_model=Latest)
def latest(session: SessionDep):
    return {"ticket": next(iter(Tickets().list(session, skip=0, limit=1)[0]), None)}


@router.get("/average", response_model=Figure)
def average(session: SessionDep):
    titles = [ticket.title for ticket in Tickets().list(session, skip=0, limit=5)[0]]
    return Figure(value=sum(map(len, titles)) / len(titles))


@router.get("/newest", response_model=Page[TicketRead])
def newest(session: SessionDep, pagination: PaginationDep):
    rows, total = Tickets().list(session, skip=0, limit=5, sort=("-created_at",))
    return Page[TicketRead].of(rows, total, pagination)


@router.get("/of-a-colleague", response_model=Page[TicketRead])
def of_a_colleague(session: SessionDep, pagination: PaginationDep, name: str | None = None):
    if name is None:
        raise ValidationFailedError("Choose a colleague first.")
    return Page[TicketRead].of([], 0, pagination)


@router.get("/broken")
def broken() -> JSONResponse:
    return JSONResponse({"detail": "it broke"}, status_code=500)


@router.get("/stuck", response_model=Figure)
async def stuck():
    import asyncio

    await asyncio.Event().wait()


@router.get("/ledger", response_model=Figure)
def ledger():
    raise Unreachable()


@router.get("/by-day", response_model=Figure)
def by_day(day: datetime.date):
    return Figure(value=1)


@router.get("/rates", response_model=Figure)
def rates():
    http.client.HTTPConnection("127.0.0.1", @PORT@, timeout=5).request("GET", "/")
    return Figure(value=1)


@router.get("/async-rates", response_model=Figure)
async def async_rates():
    import asyncio

    await asyncio.open_connection("rates.example.invalid", 443)


@router.get("/cached-rates", response_model=Figure)
def cached_rates():
    try:
        http.client.HTTPConnection("127.0.0.1", @PORT@, timeout=5).request("GET", "/")
    except OSError:
        return Figure(value=2)


@router.get("/other-database", response_model=Figure)
def other_database():
    sa.create_engine("postgresql+psycopg://reader@127.0.0.1:@PORT@/old").connect()


@router.get("/buckets", response_model=Figure)
def buckets(session: SessionDep):
    return Figure(value=session.exec(select(func.date_trunc("day", Ticket.created_at))).first() and 1)


@router.get("/days", response_model=Figure)
def days(session: SessionDep):
    return Figure(value=len(session.exec(select(sa.cast(Ticket.created_at, sa.Date))).all()))


@router.get("/words", response_model=Figure)
def words(session: SessionDep):
    vector = sa.dialects.postgresql.TSVECTOR
    return Figure(value=len(session.exec(select(sa.cast(Ticket.title, vector))).all()))


@router.get("/series", response_model=Figure)
def series(session: SessionDep):
    return Figure(value=len(session.exec(select(func.generate_series(1, 3).table_valued("day"))).all()))


@router.get("/search", response_model=Figure)
def search(session: SessionDep):
    return Figure(value=session.exec(select(func.count()).select_from(sa.table("ticket_search"))).one())


@router.get("/length", response_model=Figure)
def length(session: SessionDep):
    mean = session.exec(select(func.coalesce(func.avg(func.length(Ticket.title)), 0))).one()
    return Figure(value=mean * decimal.Decimal("1.5"))


@router.get("/age", response_model=Figure)
def age(session: SessionDep):
    latest = session.exec(select(func.max(sa.type_coerce(Ticket.created_at, sa.DateTime(timezone=True))))).one()
    return Figure(value=(datetime.datetime.now(datetime.UTC) - latest).days if latest else 0)


@router.get("/licence", response_model=Figure)
def licence():
    import os

    return Figure(value=len(os.environ["EXAMPLE_LICENCE"]))


@router.get("/months/{month}", response_model=Figure)
def in_month(month: str):
    return Figure(value=datetime.datetime.strptime(month, "%Y-%m").month)


@router.get("/forgotten", response_model=Figure)
def forgotten(session: SessionDep):
    return Figure(value=session.exec(select(func.count()).select_from(sa.table("never_migrated"))).one())


@router.get("/export")
def export() -> StreamingResponse:
    def rows():
        while True:
            yield b"row\\n"

    return StreamingResponse(rows(), media_type="text/csv")


@router.get("/{ticket_id}", response_model=TicketRead)
def one(session: SessionDep, ticket_id: uuid.UUID):
    return Tickets().get(session, ticket_id)


@router.get("/{ticket_id}/attachment", response_model=Figure)
def attachment(session: SessionDep, ticket_id: uuid.UUID):
    raise NotFoundError(f"Ticket {Tickets().get(session, ticket_id).title} has no attachment.")


@router.get("/{ticket_id}/notes/{note_id}", response_model=Figure)
def note(ticket_id: uuid.UUID, note_id: uuid.UUID):
    return Figure(value=1)


class Coupon(BaseSchema):
    code: str = Field(max_length=20)


@router.post("/coupons", response_model=Figure)
def coupon(data: Coupon):
    if not data.code.startswith("SPRING-"):
        raise ValidationFailedError("No such coupon.")
    return Figure(value=1)


class Season(BaseSchema):
    code: str = Field(max_length=20, schema_extra={"examples": ["SPRING-1"]})


@router.post("/seasons", response_model=Figure)
def season(data: Season):
    return Figure(value={"SPRING-1": 1}[data.code])


class Visit(BaseSchema):
    guest: str = Field(max_length=20)
    remark: str | None = Field(default=None, max_length=20)


@router.post("/visits", response_model=Figure)
def visit(data: Visit):
    if data.remark:
        raise ValidationFailedError("A remark is added later.")
    return Figure(value=1)


class Month(BaseSchema):
    name: str = Field(max_length=20)


class Saved(Month):
    id: uuid.UUID


@router.post("/months", response_model=Saved)
def month(data: Month):
    return Saved(id=uuid.uuid4(), name=data.name)


class Membership(BaseSchema):
    group_id: uuid.UUID


@router.post("/memberships", response_model=Figure)
def membership(data: Membership):
    return Figure(value=1)


class Import(BaseSchema):
    rows: list[dict] = Field(min_length=1)


@router.post("/imports", response_model=Figure)
def bring_in(data: Import):
    return Figure(value=len([row["name"] for row in data.rows]))


@router.post("/letters", response_model=TicketRead, status_code=201)
def write_to(session: WriteSessionDep, data: Season, after: BackgroundTasks):
    after.add_task(http.client.HTTPConnection("127.0.0.1", @PORT@, timeout=5).request, "GET", "/")
    return Tickets().create(session, TicketCreate(title=data.code))


@router.get("/letters/{letter_id}", response_model=TicketRead)
def letter(session: SessionDep, letter_id: uuid.UUID):
    return Tickets().get(session, letter_id)


@router.post("/hooks", response_model=Figure)
def hook(data: dict):
    return Figure(value=data["event"])


@router.post("/scans", response_model=Figure)
def scan(paper: UploadFile):
    return Figure(value=1)


@router.post("/exports", response_model=Figure)
def start_export(data: Coupon, kind: str):
    return Figure(value=1)


@router.post("/refresh", response_model=Figure)
def refresh():
    raise RuntimeError("an action is not pressed")


class Invoice(BaseSchema):
    amount: int


@router.post("/invoices", response_model=Figure)
def invoice(data: Invoice):
    return Figure(value=[10][data.amount])


module = ModuleSpec(name="desk", router=router, services=(Tickets,), policy=Policy.default())
'''


@functools.cache
def desk() -> tuple[int, str, list[Any], float]:
    """One round over the desk, a second to answer each: its verdict, its text, and what arrived
    at the address the app tries to reach."""
    arrived: list[Any] = []
    with tempfile.TemporaryDirectory() as folder, socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(0.2)
        over = threading.Event()

        def listen() -> None:
            while not over.is_set():
                try:
                    arrived.append(listener.accept()[1])
                except TimeoutError:
                    continue

        thread = threading.Thread(target=listen)
        thread.start()
        try:
            code = DESK.replace("@PORT@", str(listener.getsockname()[1]))
            columns = 'sa.Column("title", sa.String(80), nullable=False),\n        sa.Column("due_on", sa.Date()),'
            root = project(pathlib.Path(folder), {"desk": ("ticket", code, columns)})
            made = root / "app/modules/desk/migrations/versions/desk0001_create.py"
            made.write_text(made.read_text(encoding="utf-8").replace("def downgrade", """
    if op.get_bind().dialect.name == "postgresql":
        op.execute("CREATE MATERIALIZED VIEW ticket_search AS SELECT id, title FROM ticket")


def downgrade"""), encoding="utf-8")
            started = time.monotonic()
            result, output = reads(root, answer=3)
            return result, output, arrived, time.monotonic() - started
        finally:
            over.set()
            thread.join()


@pytest.mark.parametrize(("operation", "when", "error", "line"), [
    ("GET /api/v1/desk/average", "with nothing saved yet", "ZeroDivisionError: ", "return Figure(value=sum("),
    ("GET /api/v1/desk/latest", "with example rows",
     "the answer does not fit its response model: ticket.handled_by: Field required", ": latest"),
    ("GET /api/v1/desk/newest", "with nothing saved yet",
     "answers 400 Unknown sort field 'created_at'. Sortable fields: title.", "rows, total = Tickets().list("),
    ("GET /api/v1/desk/broken", "with nothing saved yet", "answers 500 it broke", ""),
    ("GET /api/v1/desk/stuck", "with nothing saved yet", "no answer within 3 seconds", ""),
    ("GET /api/v1/desk/forgotten", "with nothing saved yet", "no such table: never_migrated", "session.exec("),
    ("POST /api/v1/desk/invoices", 'for the example {"amount": 1}', "IndexError: list index out of range",
     "return Figure(value=[10][data.amount])"),
])
def test_what_fails_whoever_asks_is_red_with_the_apps_own_line(operation, when, error, line):
    code, output, _, _ = desk()
    said = entry(split(output)[0], operation)
    assert code == 1 and f"{operation} {when}: " in said and error in said, output
    assert not line or ("app/modules/desk/module.py:" in said and line in said), output


@pytest.mark.parametrize(("operation", "reason"), [
    ("GET /api/v1/desk/of-a-colleague", "it answers 400 Choose a colleague first."),
    ("GET /api/v1/desk/ledger", "it answers 503 The ledger does not answer."),
    ("GET /api/v1/desk/by-day", "it needs day"),
    ("GET /api/v1/desk/rates", "it calls 127.0.0.1:"),
    ("GET /api/v1/desk/async-rates", "it calls rates.example.invalid:443, and this check opens no connection"),
    ("GET /api/v1/desk/other-database", "it calls 127.0.0.1, and this check opens no connection"),
    ("GET /api/v1/desk/buckets", "no such function: date_trunc"),
    ("GET /api/v1/desk/days", "SQLite, the database this check runs on, cannot do this: "),
    ("GET /api/v1/desk/words", "SQLite, the database this check runs on, cannot do this: "),
    ("GET /api/v1/desk/series", "cannot do this: no such table: generate_series"),
    ("GET /api/v1/desk/search", "cannot do this: no such table: ticket_search"),
    ("GET /api/v1/desk/length", "cannot do this: unsupported operand type(s) for *: 'float' and 'decimal.Decimal'"),
    ("GET /api/v1/desk/age", "cannot do this: can't subtract offset-naive and offset-aware datetimes"),
    ("GET /api/v1/desk/licence", "this machine lacks what it uses: the variable EXAMPLE_LICENCE is not set"),
    ("GET /api/v1/desk/months/{month}", "it needs month"),
    ("GET /api/v1/desk/{ticket_id}/attachment", "it answers 404 Ticket Example "),
    ("GET /api/v1/desk/{ticket_id}/notes/{note_id}", "no example row to open it with"),
    ("POST /api/v1/desk/coupons", "it answers 400 No such coupon. (give the field an example it accepts: "
     'Field(schema_extra={"examples": [...]}))'),
    ("POST /api/v1/desk/memberships", "group_id needs a row that no operation here saves"),
    ("POST /api/v1/desk/imports", "rows takes any value, so no example row was saved (give the field an example"),
    ("POST /api/v1/desk/letters", "it calls 127.0.0.1:"),
    ("POST /api/v1/desk/hooks", "the body takes any value, so no example row was saved"),
    ("POST /api/v1/desk/scans", "it takes a file or a form, so no example row was saved"),
    ("POST /api/v1/desk/exports", "it needs kind"),
])
def test_what_can_be_right_is_named_and_not_red(operation, reason):
    _, output, _, _ = desk()
    red, left = split(output)
    assert reason in entry(left, operation), output
    assert not entry(red, operation), output


def test_what_opens_is_not_named():
    """The list, the detail of a saved row, also one whose create then calls out, an answer that has no end, a read that does without
    the host it could not reach, a field that brings its own example, an operation that takes one
    of the two examples, and an action, which is never pressed."""
    code, output, _, _ = desk()
    assert code == 1, output
    for path in ("GET /api/v1/desk/:", "GET /api/v1/desk/{ticket_id}:", "GET /api/v1/desk/export", "GET /api/v1/desk/letters/{letter_id}",
                 "GET /api/v1/desk/cached-rates", "POST /api/v1/desk/:", "POST /api/v1/desk/seasons", "POST /api/v1/desk/visits", "POST /api/v1/desk/refresh"):
        assert path not in output, output
    assert "with 6 example row(s)" in output, output


def test_no_connection_leaves_the_process():
    _, output, arrived, _ = desk()
    assert "it calls 127.0.0.1:" in output, output
    assert arrived == []


def test_the_frameworks_own_reads_are_named_only_when_they_fail():
    _, output, _, _ = desk()
    assert "GET /api/v1/users" not in output and "GET /api/v1/access" not in output, output


# --------------------------------------------------------------------------- #
# an app that cannot be asked, and a process that does not end
# --------------------------------------------------------------------------- #
FIGURE = '''
import os
import time
import types


class Figure(BaseSchema):
    value: float


@router.get("/fails", response_model=Figure)
def fails():
    return Figure(value=1 / 0)


{more}


module = ModuleSpec(name="figures", router=router, policy=Policy.default())
'''


def figures(root: pathlib.Path, more: str = "") -> pathlib.Path:
    return project(root, {"figures": ("figure", FIGURE.replace("{more}", more), "")})


def test_a_project_without_an_app_is_not_applicable(tmp_path):
    assert reads(tmp_path) == (0, "no app/main.py - backend-reads not applicable")


def test_an_app_that_cannot_be_composed_is_red_with_its_own_words(tmp_path):
    root = figures(tmp_path)
    write(root, {"control_plane/__init__.py": "import os\n\nLIMIT = os.environ['EXAMPLE_LIMIT']\n"})
    code, output = reads(root)
    assert code == 1, output
    assert "the app could not be composed: KeyError: 'EXAMPLE_LIMIT'" in output, output
    assert "control_plane/__init__.py:3: LIMIT = os.environ['EXAMPLE_LIMIT']" in output, output


def test_a_migration_that_fails_is_red_and_one_only_postgresql_runs_is_not(tmp_path):
    versions = "app/modules/figures/migrations/versions/figures0001_create.py"
    root = figures(tmp_path)
    text = (root / versions).read_text(encoding="utf-8")
    write(root, {versions: text.replace("def upgrade():", "def upgrade():\n    op.drop_table('never_made')")})
    code, output = reads(root)
    assert code == 1 and "the app's migrations failed on an empty SQLite database" in output, output
    assert "no such table: never_made" in output, output
    write(root, {versions: text.replace("def upgrade():", "def upgrade():\n    op.execute('CREATE EXTENSION pg_trgm')")})
    code, output = reads(root)
    assert code == 0 and output.startswith("note: no read was opened: "), output
    assert "syntax error" in output, output


def test_an_app_that_calls_out_before_it_serves_is_not_red(tmp_path):
    root = figures(tmp_path)
    write(root, {"control_plane/__init__.py": "import socket\n\nsocket.create_connection(('settings.example.invalid', 443))\n"})
    code, output = reads(root)
    assert code == 0 and output.startswith("note: no read was opened: the app calls settings.example.invalid:443"), output


BARE = """
from app.modules.figures.module import module
from terp.core import create_app


def build():
    return create_app([module]{more})
"""


def test_an_app_that_names_its_one_caller_is_asked_too(tmp_path):
    """No user table, no grants, no token, and no ready-made instance beside its factory."""
    root = figures(tmp_path)
    write(root, {"app/main.py": "import uuid\n\nfrom terp.core import Principal, Roles\n" + BARE.replace(
        "{more}", ", principal_provider=lambda: Principal(id=uuid.UUID(int=1), role=Roles.ADMIN)")})
    code, output = reads(root)
    assert code == 1 and "ZeroDivisionError" in entry(output, "GET /api/v1/figures/fails"), output
    assert "0 of the app's 1 reads and 2 of the framework's opened, with nothing saved" in output, output


def test_an_app_that_knows_no_administrator_of_this_check_is_not_red(tmp_path):
    """Its accounts are its own, so every read answers 401 and none of them says anything."""
    root = figures(tmp_path)
    write(root, {"app/main.py": BARE.replace("{more}", "")})
    code, output = reads(root)
    assert code == 0 and output.startswith("note: no read was opened: the app reads its callers"), output
    assert "every read of the app answers 401" in output and "GET /" not in output, output


def test_an_app_that_ends_the_process_is_red_and_leaves_nothing(tmp_path, monkeypatch):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    root = figures(tmp_path / "project", '''
@router.get("/kills", response_model=Figure)
def kills():
    print("the last words", flush=True)
    os._exit(7)
''')
    code, output = reads(root)
    assert code == 1, output
    assert "GET /api/v1/figures/kills: the app's process ended by itself (exit 7)" in output, output
    assert "the last words" in output and "ZeroDivisionError" in output, output
    assert list(scratch.iterdir()) == []


@pytest.mark.parametrize("held", ["def", "async def"], ids=["its own thread", "the only loop"])
def test_a_read_that_holds_its_thread_is_red_and_the_others_are_still_reported(tmp_path, held):
    root = figures(tmp_path, f'''
@router.get("/holds", response_model=Figure)
{held} holds():
    while True:
        time.sleep(0.01)
''')
    started = time.monotonic()
    code, output = reads(root, answer=1)
    assert code == 1 and "GET /api/v1/figures/holds" in output, output
    assert "no answer within 1 seconds" in output and "ZeroDivisionError" in output, output
    assert held == "def" or "app/modules/figures/module.py:" in entry(output, "GET /api/v1/figures/holds"), output
    assert time.monotonic() - started < 60


def test_a_round_that_takes_too_long_says_where_it_stopped(tmp_path):
    root = figures(tmp_path, '''
@router.get("/slow", response_model=Figure)
async def slow():
    import asyncio

    await asyncio.sleep(600)
''')
    write(root, {"app/modules/figures/module.py": (root / "app/modules/figures/module.py").read_text(encoding="utf-8")
                 .replace("value=1 / 0", "value=1")})
    code, output = reads(root, answer=300, limit=12)
    assert code == 0 and output.startswith("note: "), output
    assert "every operation after GET /api/v1/figures/slow: 12 seconds were over" in output, output


def test_an_app_that_never_finishes_composing_is_red(tmp_path):
    root = figures(tmp_path)
    write(root, {"control_plane/__init__.py": "import time\n\ntime.sleep(600)\n"})
    code, output = reads(root, limit=3)
    assert code == 1 and "the app could not be composed and migrated within 3 seconds" in output, output


def test_a_process_that_finished_is_ended_though_the_app_keeps_it_alive(tmp_path):
    """A thread the app leaves behind does not take the whole round's time, nor its result."""
    root = figures(tmp_path)
    control_plane = (root / "control_plane/__init__.py").read_text(encoding="utf-8")
    write(root, {"control_plane/__init__.py": "import threading\nimport time\n\n"
                 f"threading.Thread(target=time.sleep, args=(600,)).start()\n{control_plane}"})
    started = time.monotonic()
    code, output = reads(root)
    assert code == 1 and output.startswith("1 operation(s) of the app fail"), output
    assert time.monotonic() - started < 60


def test_a_module_the_framework_writes_the_routes_of_is_the_apps_own(tmp_path):
    """The factory's functions live in the framework: the module that mounted them is what counts,
    and an answer that lacks a field is red though no line of the app is in the error."""
    table, code, columns = TOOLS
    code = code.replace("    price: decimal.Decimal | None\n\n\nclass Tools(", "    maker: str\n\n\nclass Tools(")
    code, output = reads(project(tmp_path, {"tools": (table, code, columns)}))
    assert code == 1, output
    assert "maker: Field required" in entry(output, "POST /api/v1/tools/"), output


def test_the_command_line_reports_it(tmp_path, capsys):
    """Through ``terp verify --only backend-reads``, in the default profile and as JSON."""
    from terp.cli import main

    root = figures(tmp_path)
    known = {check.id for check in PROFILES["quick"]}
    assert "backend-reads" in known
    with pytest.raises(SystemExit) as stopped:
        main(["verify", "--only", "backend-reads", "--root", str(root), "--format", "json"])
    assert stopped.value.code == 1
    (record,) = json.loads(capsys.readouterr().out)["checks"]
    assert record["id"] == "backend-reads" and "ZeroDivisionError" in record["output_tail"], record


# --------------------------------------------------------------------------- #
# the parts a whole round does not reach
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(("event", "args", "host"), [
    ("socket.connect", (None, ("192.0.2.1", 5432)), "192.0.2.1:5432"),
    ("socket.connect", (None, b"/run/broker.sock"), "/run/broker.sock"),
    ("socket.connect", (None, ("2001:db8::1", 443, 0, 0)), "2001:db8::1:443"),
    ("socket.sendto", (None, ("192.0.2.1", 53)), "192.0.2.1:53"),
    ("socket.getaddrinfo", ("mail.example.invalid", None, 0, 0, 0), "mail.example.invalid"),
    ("socket.getaddrinfo", ("mail.example.invalid", 25, 0, 0, 0), "mail.example.invalid:25"),
    ("socket.gethostbyname", ("mail.example.invalid",), "mail.example.invalid"),
])
def test_each_way_out_is_refused_and_named(event, args, host):
    request = part("backend_reads_request")
    with request.outside_requests() as outside, pytest.raises(ConnectionRefusedError, match="opens no connection"):
        request.refuse_connections(event, args)
    assert outside.hosts == [host]


def test_what_stays_inside_the_process_is_let_through():
    request = part("backend_reads_request")
    with request.outside_requests() as outside:
        request.refuse_connections("open", ("a.txt", "r", 0))
        request.refuse_connections("socket.getaddrinfo", (None, 80, 0, 0, 0))
        request.refuse_connections("socket.sendmsg", (None, None))
    assert outside.hosts == []


def test_a_refusal_is_told_in_the_apps_own_words():
    said = part("backend_reads_errors").said
    assert said(422, b'{"detail": [{"loc": ["body", "amount"], "msg": "Input should be positive"}]}') == (
        "422 amount: Input should be positive")
    assert said(422, b'{"detail": "x", "details": [{"loc": "number", "msg": "number needs a value."}]}') == (
        "422 number: number needs a value.")
    assert said(400, b'{"detail": "No such coupon."}') == "400 No such coupon."
    for body in (b"", b"<html>", b"[]", b"{}"):
        assert said(502, body) == "502"


def beyond_sqlite(error: BaseException | None, root: pathlib.Path) -> str:
    """What the check says SQLite cannot do, for the app at *root*."""
    check = part("backend_reads_errors").beyond_sqlite
    assert "root" in inspect.signature(check).parameters, "the app's own migrations are not read"
    return check(error, root)


@pytest.mark.parametrize("excused", [
    NotImplementedError("No support for ALTER of constraints in SQLite dialect."),
    RuntimeError("This app runs on PostgreSQL only."),
    TypeError("Invalid argument(s) 'pool_timeout' sent to create_engine(), using configuration SQLiteDialect"),
    AttributeError("'str' object has no attribute 'isoformat'"),
    AttributeError("'float' object has no attribute 'quantize'"),
    TypeError("'<' not supported between instances of 'str' and 'datetime.date'"),
])
def test_what_only_sqlite_cannot_do_is_no_fault_of_the_app(tmp_path, excused):
    assert beyond_sqlite(excused, tmp_path) == str(excused)


@pytest.mark.parametrize("fault", [
    None,
    NotImplementedError("not built yet"),
    ValueError("a wrong date"),
    ImportError("cannot import name 'JSONC' from 'sqlalchemy.dialects.postgresql'"),
    AttributeError("'str' object has no attribute 'name'"),
    TypeError("unsupported operand type(s) for *: 'decimal.Decimal' and 'float'"),
])
def test_a_fault_of_the_app_is_not_put_down_to_sqlite(tmp_path, fault):
    assert beyond_sqlite(fault, tmp_path) == ""


def _refused(statement: str, *values: Any) -> Exception:
    """What SQLAlchemy raises when SQLite refuses *statement*."""
    engine = sa.create_engine("sqlite://", poolclass=sa.StaticPool)
    with engine.connect() as connection, pytest.raises(sa.exc.DBAPIError) as refused:
        connection.exec_driver_sql("CREATE TABLE ticket (id INTEGER, title TEXT)")
        connection.exec_driver_sql(statement, values)
    engine.dispose()
    return refused.value


@pytest.mark.parametrize(("statement", "values"), [
    ("SELECT ?", (decimal.Decimal(1),)),
    ("SELECT string_agg(DISTINCT title, ',') FROM ticket", ()),
    ("SELECT count(DISTINCT (id, title)) FROM ticket", ()),
    ("SELECT * FROM information_schema.tables", ()),
    ("SELECT day FROM generate_series(1, 3) AS day", ()),
    ("SELECT current_user", ()),
    ("SELECT id::text FROM ticket", ()),
])
def test_a_statement_only_postgresql_runs_is_no_fault_of_the_app(tmp_path, statement, values):
    assert beyond_sqlite(_refused(statement, *values), tmp_path)


@pytest.mark.parametrize("statement", [
    "SELECT * FROM never_migrated",
    "INSERT INTO never_migrated (id) VALUES (1)",
    "SELECT ticket.never_added FROM ticket",
    "INSERT INTO ticket (never_added) VALUES (1)",
])
def test_a_forgotten_migration_stays_a_fault_of_the_app(tmp_path, statement):
    """Also where another migration names it, unless that one asks which database it runs on."""
    write(tmp_path, {"app/modules/a/migrations/versions/1.py": "# never_migrated and never_added are made later"})
    assert beyond_sqlite(_refused(statement), tmp_path) == ""
    write(tmp_path, {"app/modules/a/migrations/versions/1.py": "op.get_bind().dialect; never_migrated, never_added"})
    assert beyond_sqlite(_refused(statement), tmp_path)


def test_a_wrong_statement_is_a_fault_of_the_app(tmp_path):
    assert beyond_sqlite(_refused("INSERT INTO ticket (id) VALUES (1, 2)"), tmp_path) == ""


def test_a_moment_without_its_zone_is_no_fault_of_the_app(tmp_path):
    class Seen(pydantic.BaseModel):
        at: pydantic.AwareDatetime
        by: str = ""

    naive = datetime.datetime(2026, 1, 1)
    with pytest.raises(pydantic.ValidationError) as zone:
        Seen(at=naive)
    with pytest.raises(pydantic.ValidationError) as more:
        Seen(at=naive, by=1)
    assert "at: Input should have timezone info" in beyond_sqlite(zone.value, tmp_path)
    assert beyond_sqlite(more.value, tmp_path) == ""


def _raised(folder: pathlib.Path, code: str) -> BaseException:
    write(folder, {"raises.py": code})
    try:
        runpy.run_path(str(folder / "raises.py"))
    except Exception as error:
        return error
    raise AssertionError(f"nothing was raised by {code}")


def test_what_this_machine_lacks_is_no_fault_of_the_app(tmp_path):
    missing_here = getattr(part("backend_reads_errors"), "missing_here", None)
    assert missing_here, "what this machine lacks is held against the app"
    assert missing_here(_raised(tmp_path, "import os; os.environ['EXAMPLE_KEY']")) == "the variable EXAMPLE_KEY is not set"
    assert missing_here(_raised(tmp_path, "import subprocess; subprocess.run(['example-tool'])")) == (
        "there is no program example-tool")
    assert "example-library" in missing_here(_raised(tmp_path, "import ctypes; ctypes.CDLL('example-library')"))
    settings = "import pydantic_settings as p\nclass S(p.BaseSettings):\n    example_key: str\nS()"
    assert "example_key" in missing_here(_raised(tmp_path, settings))
    for code in ("{}['EXAMPLE_KEY']", "open('example.txt')", "import pydantic\nclass S(pydantic.BaseModel):\n    a: str\nS()"):
        assert missing_here(_raised(tmp_path, code)) == "", code


def test_an_app_without_the_accounts_capabilities_gets_no_token(monkeypatch):
    """Nothing is saved for a person there, and no import of a package that is not installed."""
    child = part("backend_reads_child")
    from terp.core import PermissionModel

    monkeypatch.setattr(child, "cli_session", contextlib.nullcontext)
    for name in ("users", "access", "auth"):
        monkeypatch.delitem(sys.modules, f"terp.capabilities.{name}", raising=False)
    composed = types.SimpleNamespace(permissions=PermissionModel())
    app = types.SimpleNamespace(state=types.SimpleNamespace(terp_control_plane=composed))
    assert child.sign_in(app).token is None
