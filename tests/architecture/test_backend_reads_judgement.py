"""What ``backend-reads`` calls red, and what it only names (ADR 0257).

One round opens every read of an app, so one app holds one operation for each way a read or a
create can fail or be left alone.
"""

from __future__ import annotations

import functools
import pathlib
import socket
import tempfile
import threading
from typing import Any

from tests.architecture.backend_reads_apps import entry, project, reads, split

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
def desk() -> tuple[int, str, list[Any]]:
    """One round over the desk, three seconds to answer each: its verdict, its text, and what arrived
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
            result, output = reads(root, answer=3)
            return result, output, arrived
        finally:
            over.set()
            thread.join()


#: Two tables, each held by one test: xdist would share out one test for each line over its
#: processes, and each process starts the app for itself.
RED = (
    ("GET /api/v1/desk/average", "with nothing saved yet", "ZeroDivisionError: ", "return Figure(value=sum("),
    ("GET /api/v1/desk/latest", "with example rows",
     "the answer does not fit its response model: ticket.handled_by: Field required", ": latest"),
    ("GET /api/v1/desk/newest", "with nothing saved yet",
     "answers 400 Unknown sort field 'created_at'. Sortable fields: title.", "rows, total = Tickets().list("),
    ("GET /api/v1/desk/broken", "with nothing saved yet", "answers 500 it broke", ": broken"),
    ("GET /api/v1/desk/stuck", "with nothing saved yet", "no answer within 3 seconds", ": stuck"),
    ("GET /api/v1/desk/forgotten", "with nothing saved yet", "no such table: never_migrated", "session.exec("),
    ("POST /api/v1/desk/invoices", 'for the example {"amount": 1}', "IndexError: list index out of range",
     "return Figure(value=[10][data.amount])"),
)

NAMED = (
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
)


def test_what_fails_whoever_asks_is_red_with_the_apps_own_line():
    code, output, _ = desk()
    red = split(output)[0]
    said = {operation: (f"{operation} {when}: ", error, "app/modules/desk/module.py:", line) for operation, when, error, line in RED}
    wrong = {operation: [part for part in parts if part not in entry(red, operation)] for operation, parts in said.items()}
    assert code == 1 and not any(wrong.values()), f"{wrong}\n{output}"
    assert red.startswith(f"{len(RED)} operation(s) "), output


def test_what_can_be_right_is_named_and_not_red():
    _, output, _ = desk()
    left = split(output)[1]
    wrong = {operation: reason for operation, reason in NAMED if reason not in entry(left, operation)}
    assert not wrong, f"{wrong}\n{output}"
    assert left.count("\n  - ") + 1 == len(NAMED), output


def test_what_opens_is_not_named():
    """The list, the detail of a saved row, also one whose create then calls out, an answer that
    has no end, a read that does without the host it could not reach, an average that is multiplied
    by an amount, a field that brings its own example, an operation that takes one of the two examples, and an action, which is never
    pressed."""
    code, output, _ = desk()
    assert code == 1, output
    for operation in ("GET :", "GET {ticket_id}:", "GET export", "GET letters/{letter_id}", "GET cached-rates",
                      "GET length",
                      "POST :", "POST seasons", "POST visits", "POST refresh"):
        assert operation.replace(" ", " /api/v1/desk/") not in output, output
    assert "with 6 example row(s)" in output, output


def test_no_connection_leaves_the_process():
    _, output, arrived = desk()
    assert "it calls 127.0.0.1:" in output, output
    assert arrived == []


def test_the_frameworks_own_reads_are_named_only_when_they_fail():
    _, output, _ = desk()
    assert "GET /api/v1/users" not in output and "GET /api/v1/access" not in output, output
