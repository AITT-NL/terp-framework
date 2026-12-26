"""The rules of one round of ``backend-reads``: what is asked, with what, and when (ADR 0257).

One round is one started app, so the tests of this file share three of them.
"""

from __future__ import annotations

import functools
import os
import pathlib
import tempfile

import pytest

from tests.architecture.backend_reads_apps import TOOLS, entry, figures, project, reads, split, write

# --------------------------------------------------------------------------- #
# what is asked, and what is sent
# --------------------------------------------------------------------------- #
HELD = '''
import functools
import http.client

from fastapi import Header

from terp.capabilities.identity.models import User  # a keeper is one of its rows
from terp.core import no_idempotency


class Taken(AppError):
    status_code = 409
    code = "taken"
    default_message = "That name is taken."


class Figure(BaseSchema):
    value: float


class Label(BaseSchema):
    label: str = Field(max_length=20)


class Place(BaseTable, table=True):
    __tablename__ = "place"
    row_access: ClassVar[RowAccess] = SHARED
    keeper_id: uuid.UUID = Ref("identity_user.id", on_delete=OnDelete.RESTRICT)


class PlaceCreate(BaseSchema):
    keeper_id: uuid.UUID


class PlaceRead(PlaceCreate):
    id: uuid.UUID


class Places(BaseService[Place, PlaceCreate, BaseUpdateSchema]):
    model = Place


def count(session) -> int:
    return Places().list(session, skip=0, limit=1)[1]


def timed(call):
    @functools.wraps(call)
    def inner(*args, **more):
        return call(*args, **more)

    return inner


@router.post("/", response_model=PlaceRead, status_code=201)
def open_place(session: WriteSessionDep, data: PlaceCreate):
    return Places().create(session, data)


@router.get("/wrong", response_model=Figure)
@timed
def wrong():
    return {}


_client = {"broken": False}


@router.get("/one-client", response_model=Figure)
def one_client():
    if _client["broken"]:
        raise RuntimeError("the client is closed")
    _client["broken"] = True
    http.client.HTTPConnection("rates.example.invalid", 443, timeout=5).request("GET", "/")


@router.get("/first-place", response_model=Figure)
def first_place(session: SessionDep):
    if not count(session):
        raise NotFoundError("There is no place yet.")
    return Figure(value={}["the first place"])


@router.get("/room", response_model=Figure)
def room(session: SessionDep):
    return Figure(value=1 / (0 if count(session) else 1))


@router.get("/weather", response_model=Figure)
def weather(session: SessionDep):
    if count(session):
        http.client.HTTPConnection("weather.example.invalid", 443, timeout=5).request("GET", "/")
    return Figure(value=1)


@router.get("/{place_id}", response_model=PlaceRead)
def one(session: SessionDep, place_id: str):
    return Places().get(session, uuid.UUID(place_id))


@router.post("/{place_id}/labels", response_model=Figure)
def name_it(place_id: uuid.UUID, data: Label):
    return Figure(value=1)


@router.post("/orders", response_model=Figure)
def order(data: Label, idempotency_key: str = Header(alias="Idempotency-Key", max_length=64)):
    return Figure(value={}[f"an order for {data.label}"])


@router.post("/links", response_model=Figure, status_code=201)
@no_idempotency
def make_link(data: Label):
    return Figure(value=1)


@router.post("/names", response_model=Figure)
def name(data: Label):
    raise Taken()


class Shelf(Label):
    group_id: uuid.UUID | None = None


@router.post("/shelves", response_model=Figure)
def shelf(data: Shelf):
    return Figure(value={"Example 1": 1}[data.label])


class Line(BaseSchema):
    group_id: uuid.UUID


class Invitation(BaseSchema):
    lines: list[Line]


@router.post("/invitations", response_model=Figure)
def invite(data: Invitation):
    return Figure(value=1)


@router.post("/parties", response_model=Figure)
def party(data: Invitation):
    return Figure(value=1 / len(data.lines))


class Rule(Label):
    then: "Rule | None"


@router.post("/rules", response_model=Figure)
def rule(data: Rule):
    return Figure(value=1)


class Knot(Label):
    inner: "Knot"


@router.post("/knots", response_model=Figure)
def knot(data: Knot):
    return Figure(value=1)


class Weight(BaseSchema):
    grams: float = Field(multiple_of=5e-324)


@router.post("/weights", response_model=Figure)
def weigh(data: Weight):
    return Figure(value=1)


class Parcel(Label):
    grams: float | None = Field(default=None, multiple_of=5e-324)


@router.post("/parcels", response_model=Figure)
def pack(data: Parcel):
    return Figure(value=1)


module = ModuleSpec(name="held", router=router, services=(Places,), policy=Policy.default())
'''

VAULT = '''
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

KEEPER = 'sa.Column("keeper_id", sa.Uuid(), sa.ForeignKey("identity_user.id", ondelete="RESTRICT"), nullable=False),'

#: How many reads of its own capabilities the framework shows this app's administrator, the one of
#: /users/{user_id} among them. A new read in one of them changes the number.
OTHERS = 10


@functools.cache
def held() -> tuple[str, str, str]:
    """One round over three modules: what failed, what was not opened, and the whole text."""
    table, code, columns = TOOLS
    code = code.replace("    price: decimal.Decimal | None\n\n\nclass Tools(", "    maker: str\n\n\nclass Tools(")
    modules = {"held": ("place", HELD, KEEPER), "tools": (table, code, columns), "vault": ("vault", VAULT, "")}
    with tempfile.TemporaryDirectory() as folder:
        code, output = reads(project(pathlib.Path(folder), modules), answer=5)
    assert code == 1, output
    return *split(output), output


def test_who_asks_is_an_administrator_the_app_knows():
    """``/me`` looks the caller up, and a guarded route asks the highest role and the grants."""
    red, _, output = held()
    assert "RuntimeError: somebody came in" in entry(red, "GET /api/v1/vault/"), output
    assert "GET /api/v1/me" not in output, output


def test_a_module_the_framework_writes_the_routes_of_is_the_apps_own():
    """The factory's functions live in the framework: the module that mounted them is what counts,
    and an answer that lacks a field is red though no line of the app is in the error."""
    red, _, output = held()
    assert "maker: Field required" in entry(red, "POST /api/v1/tools/"), output


def test_a_reference_to_a_person_is_the_administrator():
    _, left, output = held()
    assert "POST /api/v1/held/:" not in left and "with 2 example row(s)" in output, output


def test_a_path_value_that_is_an_id_by_name_is_opened():
    _, left, output = held()
    assert "GET /api/v1/held/{place_id}" not in left, output


def test_a_create_that_asks_for_an_idempotency_key_gets_one():
    red, _, output = held()
    assert "KeyError: 'an order for Example 1'" in entry(red, "POST /api/v1/held/orders"), output


def test_a_create_that_takes_no_idempotency_key_gets_none():
    """The framework refuses the header where ``@no_idempotency`` stands."""
    assert "POST /api/v1/held/links" not in held()[2], held()[2]


def test_a_create_that_failed_is_not_asked_again():
    said = entry(held()[0], "POST /api/v1/held/orders")
    assert "for the example" in said and "Example 2" not in said, held()[2]


def test_only_a_refused_value_asks_for_an_example():
    said = entry(held()[1], "POST /api/v1/held/names")
    assert "it answers 409 That name is taken." in said and "give the field an example" not in said, held()[2]


def test_an_optional_reference_nothing_can_fill_is_left_out():
    red, _, output = held()
    assert "KeyError: 'Example 2'" in entry(red, "POST /api/v1/held/shelves"), output


def test_what_tried_to_leave_is_not_asked_again():
    red, left, output = held()
    assert "it calls rates.example.invalid:443" in entry(left, "GET /api/v1/held/one-client"), output
    assert "one-client" not in red, output


@pytest.mark.parametrize("path", ["invitations", "parcels"], ids=["a missing row", "a field nobody can read"])
def test_a_create_that_took_one_example_is_not_named_over_the_other(path):
    assert f"POST /api/v1/held/{path}" not in held()[2], held()[2]


def test_a_create_below_a_row_is_left_alone():
    assert "POST /api/v1/held/{place_id}/labels" not in held()[2], held()[2]


def test_a_required_field_that_may_be_empty_and_holds_its_own_schema_is_sent():
    assert "POST /api/v1/held/rules" not in held()[2], held()[2]


@pytest.mark.parametrize(("path", "reason"), [
    ("knots", "inner holds itself without an end, so no example row was saved (give the field an example"),
    ("weights", "this check cannot read what it takes (OverflowError: "),
])
def test_what_no_example_can_be_made_for_is_named_and_the_round_goes_on(path, reason):
    _, left, output = held()
    assert reason in entry(left, f"POST /api/v1/held/{path}"), output


def test_the_line_of_a_decorated_function_is_its_own():
    red, _, output = held()
    assert entry(red, "GET /api/v1/held/wrong").endswith(": wrong"), output


def test_what_turns_red_is_no_longer_named_as_not_opened():
    red, left, output = held()
    assert entry(red, "GET /api/v1/held/first-place") and "first-place" not in left, output


def test_what_is_red_is_not_also_named_as_not_opened():
    """Its first example fails; its second waits for a row that no operation saves."""
    red, left, output = held()
    assert "ZeroDivisionError" in entry(red, "POST /api/v1/held/parties"), output
    assert "POST /api/v1/held/parties" not in left, output


def test_a_read_counts_as_opened_only_when_it_opened_both_times():
    """The detail opens. One fails and one calls out from the first row on, one has a row and then
    fails, one tried to leave, and one is always wrong. Of the two other modules only the empty list of tools opens."""
    assert "\n2 of the app's 9 reads and " in held()[2], held()[2]


def test_the_frameworks_read_of_one_person_is_asked_too():
    assert f" and {OTHERS} of the framework's opened" in held()[2], held()[2]


# --------------------------------------------------------------------------- #
# pages, in an app that silences its log
# --------------------------------------------------------------------------- #
PAGES = '''
class Row(BaseTable, table=True):
    __tablename__ = "figure"
    row_access: ClassVar[RowAccess] = SHARED


class RowCreate(BaseSchema):
    """A row has nothing of its own."""


class RowRead(BaseSchema):
    id: uuid.UUID


class Rows(BaseService[Row, RowCreate, BaseUpdateSchema]):
    model = Row


@router.post("/", response_model=RowRead, status_code=201)
def make(session: WriteSessionDep, data: RowCreate):
    return Rows().create(session, data)


@router.get("/newest", response_model=Page[RowRead])
def newest(session: SessionDep, pagination: PaginationDep):
    rows, total = Rows().list(session, skip=0, limit=5, sort=("-created_at",))
    return Page[RowRead].of(rows, total, pagination)


@router.get("/{row_id}/parts", response_model=Page[RowRead])
def parts(session: SessionDep, row_id: uuid.UUID, pagination: PaginationDep):
    rows, total = Rows().list(session, skip=0, limit=5, sort=("-created_at",))
    return Page[RowRead].of(rows, total, pagination)


@router.get("/size", response_model=Figure)
def size(session: SessionDep):
    return Figure(value=Rows().list(session, skip=0, limit=5, sort=("-created_at",))[1])


class Totals:
    def __call__(self):
        return {}


router.add_api_route("/totals", Totals(), response_model=Figure, methods=["GET"])
'''


@functools.cache
def pages() -> tuple[str, str, str]:
    """One round over an app that disables every logger there is, and shows only warnings."""
    with tempfile.TemporaryDirectory() as folder:
        root = figures(pathlib.Path(folder), PAGES, services="Rows,")
        main = (root / "app/main.py").read_text(encoding="utf-8")
        quiet = "{'version': 1, 'root': {'level': 'WARNING'}}"
        write(root, {"app/main.py": f"{main}\nimport logging.config\n\nlogging.config.dictConfig({quiet})\n"})
        code, output = reads(root)
    assert code == 1, output
    return *split(output), output


@pytest.mark.parametrize("path", ["newest", "{row_id}/parts"], ids=["a page", "a page below a row"])
def test_a_page_that_refuses_its_own_sort_is_red_also_where_the_app_silences_its_log(path):
    red, _, output = pages()
    said = entry(red, f"GET /api/v1/figures/{path}")
    assert "answers 400 Unknown sort field 'created_at'" in said and "Rows().list(session" in said, output


def test_only_a_page_is_judged_by_its_own_sort():
    _, left, output = pages()
    assert "it answers 400 Unknown sort field" in entry(left, "GET /api/v1/figures/size"), output


def test_a_read_that_is_an_object_is_red_for_its_answer():
    """There is no line of a function to name, and the reads after it are asked."""
    red, _, output = pages()
    assert "the answer does not fit its response model: value: Field required" in entry(
        red, "GET /api/v1/figures/totals"), output
    assert "app's process ended" not in output, output


# --------------------------------------------------------------------------- #
# an app that opens, wherever it is and whatever the caller has set
# --------------------------------------------------------------------------- #
BADGE = '''
class Badge(AppError):
    status_code = 401
    code = "badge"
    default_message = "Show your badge first."


@router.get("/badge", response_model=Figure)
def badge():
    raise Badge()
'''


def test_an_app_that_opens_does_so_whatever_surrounds_it(tmp_path, monkeypatch):
    """The settings of a deployment do not count, and the caller's other variables reach the app. A
    file of the app does not stand in for a library. What it prints need not be text. The scratch
    folder may have a percent sign in its path. ``app.main`` may hold an instance and no factory.
    The limit for each caller never answers, also behind a proxy. One read that refuses its caller
    does not make the check a stranger to the app."""
    numbers = "".join(f'''
@router.get("/number-{number}", response_model=Figure)
def number_{number}():
    return Figure(value={number})
''' for number in range(8))
    root = figures(tmp_path / "project", BADGE + numbers)
    plane = (root / "control_plane/__init__.py").read_text(encoding="utf-8")
    assert "RateLimit(requests=4, window_seconds=600)" in plane
    plane = plane.replace("security=SecurityConfig(", "security=SecurityConfig(trusted_proxy_hops=1, ")
    module = (root / "app/modules/figures/module.py").read_text(encoding="utf-8")
    before, _, build = (root / "app/main.py").read_text(encoding="utf-8").partition("def build():\n    return ")
    write(root, {
        "app/main.py": f"{before}app = {build}".replace("\n    )\n\n\napp = build()", "\n)"),
        "app/modules/figures/module.py": module.replace("value=1 / 0", "value=1"),
        "control_plane/__init__.py":
            f"import os\nimport sys\n\nLIMIT = os.environ['EXAMPLE_LIMIT']\nsys.stdout.buffer.write(b'\\xff')\n{plane}",
        "secrets.py": "raise RuntimeError('a file of the app')\n",
    })
    assert "build()" not in (root / "app/main.py").read_text(encoding="utf-8")
    scratch = tmp_path / "feature%2Fdates"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    for name, value in {"ENVIRONMENT": "production", "DB_SCHEMA_LAYOUT": "per-module", "EXAMPLE_LIMIT": "4"}.items():
        monkeypatch.setitem(os.environ, name, value)
    code, output = reads(root)
    assert code == 0 and output.startswith("note: 9 of the app's 10 reads"), output
    assert "it answers 401 Show your badge first." in output and output.count("\n") == 2, output
