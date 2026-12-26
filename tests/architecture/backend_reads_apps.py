"""Small projects for the tests of ``backend-reads``, and what the check says of them (ADR 0257).

:func:`project` writes an app with its own migrations, :func:`reads` runs the check on it as
``terp verify`` does, in a real child process, and :func:`entry` finds one operation in the text.
"""

from __future__ import annotations

import importlib
import importlib.util
import os
import pathlib
import time
from typing import Any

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


def figures(root: pathlib.Path, more: str = "", services: str = "") -> pathlib.Path:
    code = FIGURE.replace("{more}", more).replace("router=router", f"router=router, services=({services})")
    return project(root, {"figures": ("figure", code, "")})


#: A module whose routes the framework's CRUD factory writes: name of the table, code, columns.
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


def gone(process: int, within: float = 5) -> bool:
    """Whether the process of that number has ended, or does so in time."""
    until = time.monotonic() + within
    while time.monotonic() < until:
        try:
            os.kill(process, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False
