"""``backend-reads``: every read of the app is opened once before "verified" (ADR 0257).

Each test writes a small project and runs the check on it as ``terp verify`` does: a real child
process, the project's own migrations, a scratch database. This file holds the app that works.
``test_backend_reads_judgement.py`` has one operation for each way a read can fail or be left
alone, ``test_backend_reads_process.py`` the app that cannot be asked and the process that does
not end, and ``test_backend_reads_errors.py`` what an error says.
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import tempfile

import pytest

from terp.cli.verify import PROFILES
from tests.architecture.backend_reads_apps import TOOLS, figures, project, reads

# --------------------------------------------------------------------------- #
# an app that works
# --------------------------------------------------------------------------- #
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
    # With so long for one answer, the stream that never ends would take the whole round.
    code, output = reads(root, answer=100)
    assert code == 0, output
    assert output.startswith("8 of the app's 8 reads and "), output
    assert output.endswith(" of the framework's opened, with nothing saved and with 8 example row(s)"), output
    assert "\n" not in output and not output.startswith("note: "), output
    assert not (tmp_path / "mine.db").exists()
    assert _git(root, "status", "--porcelain") == ""
    assert [path for path in (root / "var").rglob("*") if path.is_file()] == []
    assert list(scratch.iterdir()) == []


def test_the_reads_of_an_app_with_tenants_open_too(tmp_path):
    """Whoever asks belongs to one, or a module that is per tenant would refuse each request (ADR 0284)."""
    def says(module: tuple[str, str, str], tenancy: str) -> tuple[str, str, str]:
        table, code, columns = module
        return table, f"from terp.core import PER_TENANT, app_wide\n{code.replace('policy=Policy', f'tenancy={tenancy}, policy=Policy')}", columns

    root = project(tmp_path, {
        "regions": says(REGIONS, "PER_TENANT"), "tools": says(TOOLS, 'app_wide(reason="everybody shares them")'),
    })
    for name, was, now in (
        ("app/main.py", "import TenantMiddleware", "import Memberships"),
        ("app/main.py", "middleware=[Middleware(TenantMiddleware, resolve_tenant=tenant_from_bearer)]", "tenancy=Memberships(_identity)"),
        ("control_plane/__init__.py", "from terp.core import ControlPlane", "from terp.capabilities.tenancy import TENANCY_OPERATIONS\nfrom terp.core import ControlPlane"),
        ("control_plane/__init__.py", "*USERS_OPERATIONS,", "*USERS_OPERATIONS, *TENANCY_OPERATIONS,"),
    ):
        text = (root / name).read_text(encoding="utf-8")
        assert was in text, (name, was)
        (root / name).write_text(text.replace(was, now), encoding="utf-8")
    code, output = reads(root, answer=100)
    assert code == 0 and output.startswith("4 of the app's 4 reads and "), output
    assert "\n" not in output, output


def test_every_profile_runs_it():
    for name, checks in PROFILES.items():
        found = [check for check in checks if check.id == "backend-reads"]
        assert [(check.category, check.command) for check in found] == [
            ("backend-tests", "terp verify --only backend-reads")
        ], name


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
