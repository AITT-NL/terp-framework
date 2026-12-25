"""Small projects for the tests of ``backend-calls``, and what the check says of them (ADR 0256).

:data:`WORKS` and :data:`WORKS_TOO` are ordinary code that runs: every word the check says of them
would be a false alarm. The tests run both as well, so "it runs" is not a claim.
"""

from __future__ import annotations

import importlib
import importlib.util
import pathlib
import re
from typing import Any

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_TEMPLATE = _REPO_ROOT / "template" / "project"

#: A service that leaves the audit action out of a save, on its last line.
INVOICES = '''"""Invoices, and the button that approves one."""

import uuid

from sqlmodel import Field, Session

from terp.core import AuditAction, BaseSchema, BaseService, BaseTable, BaseUpdateSchema


class Invoice(BaseTable, table=True):
    number: str = Field(max_length=20)
    status: str = Field(max_length=20)


class InvoiceCreate(BaseSchema):
    number: str = Field(max_length=20)


class Invoices(BaseService[Invoice, InvoiceCreate, BaseUpdateSchema]):
    model = Invoice

    def reject(self, session: Session, invoice_id: uuid.UUID) -> Invoice:
        return self._save(session, self.get(session, invoice_id), AuditAction.UPDATED)

    def approve(self, session: Session, invoice_id: uuid.UUID) -> Invoice:
        invoice = self.get(session, invoice_id)
        invoice.status = "approved"
        return self._save(session, invoice)
'''

#: Models, schemas, settings and a service: constructors whose arguments something else fills in.
WORKS = '''
import functools
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import ConfigDict
from pydantic import Field as PydanticField
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import Column, String
from sqlmodel import Field, Relationship, Session, SQLModel

from terp.capabilities.tenancy import TenantScopedMixin
from terp.core import (
    ActorStampedMixin,
    AuditAction,
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    FilterField,
    OwnedMixin,
    SoftDeleteMixin,
    SortField,
)


class Own(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="X_")
    label: str
    url: str = PydanticField(alias="THE_URL")


OWN = Own()


class Supplier(BaseTable, table=True):
    name: str = Field(max_length=20)
    bills: list["Bill"] = Relationship(back_populates="supplier")


class Bill(BaseTable, TenantScopedMixin, OwnedMixin, ActorStampedMixin, SoftDeleteMixin, table=True):
    number: str
    amount: Decimal
    due: date | None = None
    code: str = Field(sa_column=Column("code", String, server_default="x"))
    paid_at: datetime | None = Field(default=None)
    supplier_id: uuid.UUID = Field(foreign_key="supplier.id")
    supplier: Supplier = Relationship(back_populates="bills")


class BillCreate(BaseSchema):
    model_config = ConfigDict(extra="forbid")
    number: str
    amount: Decimal
    due: date | None = None
    remark: str = Field(default="", alias="theRemark")


class Raw(SQLModel):
    number: str = Field(alias="theNumber")


class BillService(BaseService[Bill, BillCreate, BaseUpdateSchema]):
    model = Bill
    filterable = (FilterField("number", Bill.number), FilterField("due", Bill.due, op="gte"))
    sortable = [SortField("due", Bill.due)]
    default_sort = ("-due",)

    def make(self, session: Session, payload: BillCreate, supplier: Supplier) -> Bill:
        bill = Bill(number="1", amount=Decimal(1), supplier_id=supplier.id)
        other = Bill(**payload.model_dump(), supplier_id=supplier.id)
        third = Bill(number="1", amount=1, supplier=supplier)
        bill.paid_at = datetime.now(UTC)
        self._save(session, bill, AuditAction.CREATED)
        self._save(session, other, action=AuditAction.CREATED)
        return third

    def business_filters(self):
        return (Bill.due.is_(None),)


class Timed:
    """A mixin that hands its argument on to the class beside it."""

    def __new__(cls, name: str) -> "Timed":
        return super().__new__(cls, name)

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.started = datetime.now(UTC)


class Named:
    def __new__(cls, name: str) -> "Named":
        return super().__new__(cls)

    def __init__(self, name: str) -> None:
        self.name = name


class Job(Timed, Named):
    pass


Job("export")
Raw(theNumber="1")
BillCreate(number="1", amount=Decimal(1), theRemark="x")
router = APIRouter()


@router.get("/")
def read(service: Annotated[BillService, Depends(BillService)], q: str | None = None) -> dict[str, Any]:
    return {"names": [str(value) for value in (q or "").split()]}


half = functools.partial(read, q="x")
half(BillService())
'''

#: What a check of types would refuse and Python, pydantic and SQLAlchemy accept.
WORKS_TOO = '''
import enum
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlmodel import Field

from terp.core import BaseSchema, BaseTable, BaseUpdateSchema


class Status(enum.StrEnum):
    DRAFT = "draft"


class Line(BaseTable, table=True):
    amount: Decimal = 0
    when: datetime = None
    status: Status = "draft"
    ref: uuid.UUID = None


class LineCreate(BaseSchema):
    amount: Decimal = 0
    status: Status = "draft"
    when: date = None
    count: int = Field(default="3")


class LineUpdate(BaseUpdateSchema):
    amount: Decimal | None = None


def change(row: Line, payload: LineUpdate, data: dict[str, object], raw: dict[str, Any]) -> tuple[object, ...]:
    if "amount" in payload.model_fields_set:
        row.amount = payload.amount
    row.status = "draft"
    row.amount += 1
    total: Decimal = sum(line.amount for line in [row])
    number: int = data["number"]
    text: str = raw.get("text")
    names: tuple[str, ...] = ["a"]
    return total, number, text, names, LineCreate(amount="1", when="2026-01-01")


change(Line(amount=1), LineUpdate(version=1, amount=2), {"number": 1}, {})
'''


def project(root: pathlib.Path, files: dict[str, str], manifest: str = "") -> pathlib.Path:
    """A project of *files* at *root*, with *manifest* as the rest of its ``pyproject.toml``."""
    written = {"pyproject.toml": f'[project]\nname = "example-app"\nversion = "1"\n{manifest}'}
    for name, text in {**written, **files}.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def module() -> Any:
    """The check, or a failed assertion where there is none."""
    assert importlib.util.find_spec("terp.cli.backend_calls"), "no check looks whether a call can work"
    return importlib.import_module("terp.cli.backend_calls")


def calls(root: pathlib.Path) -> tuple[int, str]:
    """What the check says of the project at *root*."""
    code, text, _extra = module().run_backend_calls(root)
    return code, text


def found(root: pathlib.Path) -> list[str]:
    """Each place the check is red about, as ``path:line [rule]``, or without a rule."""
    code, text = calls(root)
    places = re.findall(r"^(\S+?:\d+): .*?(?: (\[[a-z-]+\]))?$", text, re.MULTILINE)
    assert code == (1 if places else 0), text
    return [" ".join(filter(None, place)) for place in places]


_BLOCK = re.compile(
    r"\{%-?\s*if (?P<negated>not )?\w+\s*-?%\}(?P<body>.*?)"
    r"(?:\{%-?\s*else\s*-?%\}(?P<other>.*?))?\{%-?\s*endif\s*-?%\}",
    re.DOTALL,
)


def template(root: pathlib.Path, *, chosen: bool) -> pathlib.Path:
    """The Python of a new app at *root*, with every option of the template chosen or none."""
    for source in sorted(path for top in ("app", "control_plane") for path in (_TEMPLATE / top).rglob("*.py*")):
        text = _BLOCK.sub(
            lambda block: block["body"] if chosen != bool(block["negated"]) else block["other"] or "",
            source.read_text(encoding="utf-8"),
        ).replace("{{ project_name }}", "Example")
        assert "{%" not in text and "{{" not in text, f"{source} has Jinja this reader does not know"
        target = root / source.relative_to(_TEMPLATE).with_name(source.name.removesuffix(".jinja"))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return project(root, {}, '[tool.terp.arch]\napp_packages = ["control_plane"]\n')
