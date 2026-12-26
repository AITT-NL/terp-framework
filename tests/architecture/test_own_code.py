"""What the files of a module's folder hold beside its declarations (ADR 0269).

``terp inspect decisions`` names each function, method and lambda of the app's own modules.
These tests hold what is on that list and what is not. `test_inspect_decisions.py` holds the
view, its text and the check that shows it.
"""

import importlib
import importlib.util
from pathlib import Path

import pytest

from terp.cli import new_module
from terp.cli.profiles import PROFILES

FOLDER = "app/modules/bookings"


def read(root: Path, folder: str = FOLDER, described=None):
    """The three lists of the module in *folder*: `code`, `uses` and `unread`."""
    assert importlib.util.find_spec("terp.cli.own_code"), "nothing reads the code in a module's folder"
    module = importlib.import_module("terp.cli.own_code")
    return module.own_code(root / folder, root, described or {})


def write(root: Path, files: dict[str, str]) -> None:
    for name, source in files.items():
        path = root / FOLDER / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")


def names(root: Path) -> list[str]:
    return [place["name"] for place in read(root)["code"]]


def handler(body: str, given: str = "session, pagination, principal, item_id, payload, name=None") -> str:
    lines = "".join(f"    {line}\n" for line in body.splitlines())
    return f'@router.get("/")\ndef handle({given}):\n{lines}'


PLAIN = {
    "get": "return BookingRead.model_validate(_service.get(session, item_id))",
    "create": "return BookingRead.model_validate(_service.create(session, payload))",
    "create many": (
        "rows = _service.create_many(session, payload)\nreturn [BookingRead.model_validate(row) for row in rows]"
    ),
    "update": "return BookingRead.model_validate(_service.update(session, item_id, payload))",
    "delete": "_service.delete(session, item_id)",
    "delete, then nothing": "_service.delete(session, item_id)\nreturn None",
    "a bare return": "_service.delete(session, item_id)\nreturn",
    "a page": (
        "rows, total = _service.list(session, skip=pagination.skip, limit=pagination.limit)\n"
        "return Page[BookingRead].of([BookingRead.model_validate(row) for row in rows], total, pagination)"
    ),
    "a page filtered by its own parameter": (
        "rows, total = _service.list(session, skip=pagination.skip, limit=pagination.limit, "
        'filters={"name": name})\n'
        "return Page[BookingRead].of([BookingRead.model_validate(row) for row in rows], total, pagination)"
    ),
    "a page by cursor": "return _service.list_by_cursor(session, pagination)",
    "a grouped page": "return _service.aggregate_page(session, pagination=pagination)",
    "an order the caller gives": "return _service.list(session, sort=[name, item_id])",
    "a docstring": '"""One booking."""\nreturn _service.get(session, item_id)',
    "steps with names": "row = _service.get(session, item_id)\nreturn BookingRead.model_validate(row)",
}

OWN = {
    "a filter on the caller": 'return _service.list(session, filters={"owner": principal.id})',
    "a fixed filter": 'return _service.list(session, filters={"status": "open"})',
    "a filter from the module": "return _service.list(session, filters=ONLY_OPEN)",
    "a filter set by key": (
        'filters = {}\nfilters["status"] = "open"\nreturn _service.list(session, filters=filters)'
    ),
    "a filter that is unpacked": "return _service.list(session, filters={**name})",
    "a value in the filter from a step": (
        'state = name\nreturn _service.list(session, filters={"status": state})'
    ),
    "a fixed switch": "return _service.list(session, only_open=True)",
    "a switch": "return _service.list(session, only_open=name)",
    "unpacked keywords": "return _service.list(session, **name)",
    "a fixed order": 'return _service.list(session, sort=["total", name])',
    "a fixed limit": "return _service.list(session, limit=10)",
    "a fixed argument": 'return _service.get(session, "first")',
    "a filtered comprehension": "return [row for row in _service.list(session) if row]",
    "a changed comprehension": "return [row.total * 2 for row in _service.list(session)]",
    "a refusal": "if name:\n    raise BookingTooShort()\nreturn _service.get(session, item_id)",
    "another method": "return _service.approve(session, item_id)",
    "another method after a standard one": (
        "row = _service.get(session, item_id)\nreturn _service.approve(session, row)"
    ),
    "no service": "return BookingRead(total=1)",
    "a function": "return price_of(_service.get(session, item_id))",
    "a calculation": "return _service.get(session, item_id).amount * 2",
    "one field": "return _service.get(session, item_id).secret",
    "a fixed answer": '_service.delete(session, item_id)\nreturn "removed"',
    "the caller's id": "return _service.update(session, item_id, principal.id)",
    "two methods": "_service.get(session, item_id)\n_other.delete(session, item_id)",
    "one after the other": "return _service.get(session, item_id).delete(session, item_id)",
    "a service made here": "return BookingService(session).get(session, item_id)",
    "a nested function": "def inner():\n    return 1\nreturn _service.get(session, item_id)",
    "a lambda": "return _service.list(session, sort=lambda row: row.total)",
    "nothing": "pass",
    "only a docstring": '"""Nothing yet."""',
    "a change of the request": "payload.nights = name\nreturn _service.create(session, payload)",
    "a value that is typed": "row: Booking = _service.get(session, item_id)\nreturn row",
    "nothing handed on": "return BookingRead.model_validate(payload)",
}


@pytest.mark.parametrize("body", PLAIN.values(), ids=PLAIN)
def test_a_route_that_only_hands_on_its_request_is_not_on_the_list(tmp_path, body):
    write(tmp_path, {"router.py": handler(body)})
    assert names(tmp_path) == []


@pytest.mark.parametrize("body", OWN.values(), ids=OWN)
def test_a_route_that_does_anything_else_is_on_the_list(tmp_path, body):
    write(tmp_path, {"router.py": handler(body)})
    assert names(tmp_path) == ["handle"]


def test_a_route_is_known_by_the_call_that_mounts_it(tmp_path):
    body = "def {name}(session, /, *, item_id):\n    return _service.get(session, item_id)\n"
    mounted = ("get", "post", "put", "patch", "delete", "api_route", "websocket")
    routes = "".join(f'@router.{how}("/")\n@operation(READ)\n' + body.format(name=how) for how in mounted)
    write(tmp_path, {"router.py": routes + '@router.get("/a")\nasync ' + body.format(name="also_plain")})
    assert names(tmp_path) == []
    # The same body, not mounted by one of those: a caller of its own, a hook, a bare decorator.
    others = (
        body.format(name="no_decorator")
        + "@app.on_event('startup')\n" + body.format(name="a_hook")
        + "@router.get\n" + body.format(name="not_called")
        + "@get('/')\n" + body.format(name="not_a_method")
    )
    write(tmp_path, {"router.py": others})
    assert names(tmp_path) == ["no_decorator", "a_hook", "not_called", "not_a_method"]


def test_an_await_is_not_a_plain_hand_over(tmp_path):
    write(
        tmp_path,
        {"router.py": '@router.get("/")\nasync def handle(session):\n    return await _service.get(session)\n'},
    )
    assert names(tmp_path) == ["handle"]


SERVICE = '''\
"""Bookings."""
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    def for_the_checker(): ...
else:
    def for_the_app(): ...


class BookingService(BaseService):
    label = lambda self: self.name.upper()

    def create(self, session, data):
        def refuse():
            raise BookingTooShort()
        return super().create(session, data)

    @property
    def nights(self):
        return 2

    class Window:
        async def opens(self):
            return None


def _helper(value):
    return value


try:
    import fast
except ImportError:
    def slow(): ...
finally:
    def last(): ...


@on(BookingMade)
def when_made(event):
    print(event)


register(lambda event: event.booking.close())
'''


def test_each_kind_of_code_is_named_with_its_file_and_line(tmp_path):
    write(tmp_path, {"service.py": SERVICE})
    lines = SERVICE.splitlines()
    places = read(tmp_path)["code"]
    assert [place["name"] for place in places] == [
        "for_the_checker",
        "for_the_app",
        "BookingService.<lambda>",
        "BookingService.create",  # what it defines inside is part of it
        "BookingService.nights",
        "BookingService.Window.opens",
        "_helper",
        "slow",
        "last",
        "when_made",
        "<lambda>",
    ]
    for place in places:
        path, _, line = place["source"].partition(":")
        assert path == "app/modules/bookings/service.py"
        written = lines[int(line) - 1]
        kind = "lambda" if place["name"].endswith("<lambda>") else f"def {place['name'].rpartition('.')[2]}("
        assert kind in written, (place, written)
        assert place["describedBy"] == []


def test_the_places_stand_in_the_order_of_file_and_line(tmp_path):
    write(
        tmp_path,
        {
            "service.py": "def b(): ...\ndef a(): ...\n",
            "schemas.py": "class BookingCreate(BaseSchema):\n"
            "    @field_validator('nights')\n    def long_enough(cls, v): return v\n",
            "pricing/rates.py": "def rate(): ...\n",
        },
    )
    assert [(place["name"], place["source"]) for place in read(tmp_path)["code"]] == [
        ("rate", f"{FOLDER}/pricing/rates.py:1"),
        ("BookingCreate.long_enough", f"{FOLDER}/schemas.py:3"),
        ("b", f"{FOLDER}/service.py:1"),
        ("a", f"{FOLDER}/service.py:2"),
    ]


def test_a_migration_a_test_and_a_lambda_that_returns_a_constant_are_not_on_the_list(tmp_path):
    write(
        tmp_path,
        {
            "migrations/versions/0001_initial.py": "def upgrade(): ...\n",
            "tests/test_service.py": "def test_a_booking_is_made(): ...\n",
            "schemas.py": "class BookingUpdate(BaseUpdateSchema):\n"
            "    name: str = Field(default_factory=lambda: None)\n"
            "    nights: int = Field(default_factory=lambda: nights_of(TODAY))\n",
        },
    )
    assert [(place["name"], place["source"]) for place in read(tmp_path)["code"]] == [
        ("BookingUpdate.<lambda>", f"{FOLDER}/schemas.py:3")
    ]


def test_a_lambda_beside_a_plain_body_is_on_the_list(tmp_path):
    write(
        tmp_path,
        {
            "router.py": '@router.get("/", dependencies=[Depends(lambda: refuse())])\n'
            "def handle(session, item_id=Depends(lambda request: request.first)):\n"
            "    return _service.get(session, item_id)\n"
        },
    )
    assert [(place["name"], place["source"][-2:]) for place in read(tmp_path)["code"]] == [
        ("<lambda>", ":1"),
        ("<lambda>", ":2"),
    ]


def test_an_entry_describes_the_function_it_names_and_no_other(tmp_path):
    write(
        tmp_path,
        {
            "__init__.py": "def in_the_package(): ...\n",
            "service.py": "class BookingService:\n    def create(self): ...\n    def update(self): ...\n",
        },
    )
    described = {
        "app.modules.bookings.service:BookingService.create": ["bookings.minimum-two-days", "bookings.open-days"],
        "app.modules.bookings:in_the_package": ["bookings.whole"],
        "app.modules.loans.service:BookingService.update": ["loans.other"],
    }
    assert {place["name"]: place["describedBy"] for place in read(tmp_path, described=described)["code"]} == {
        "in_the_package": ["bookings.whole"],
        "BookingService.create": ["bookings.minimum-two-days", "bookings.open-days"],
        "BookingService.update": [],
    }


def test_the_parts_of_the_app_that_a_module_imports_are_named(tmp_path):
    (tmp_path / "app/shared").mkdir(parents=True)
    (tmp_path / "app/modules/customers").mkdir(parents=True)
    for name in ("pricing", "dates", "money", "calendar"):
        (tmp_path / f"app/shared/{name}.py").write_text("", encoding="utf-8")
    write(
        tmp_path,
        {
            "rules.py": "",
            "service.py": "import app.auth\n"
            "import app.modules.bookings.models\n"
            "import application.other\n"
            "from app.modules.bookings import rules\n"
            "from app.modules import customers\n"
            "from app.modules.loans.service import LoanService\n"
            "from app.shared import dates, money as cash\n"
            "from app.shared.pricing import Priced\n"
            "from app.shared.pricing import price_of\n"
            "from control_plane.modules.bookings import BOOK\n"
            "from terp.core import BaseService\n"
            "from . import rules as same\n"
            "from .rules import short\n"
            "from ...shared.calendar import open_days\n"
            "def later():\n    from app.shared import holidays_of\n",
        },
    )
    assert read(tmp_path)["uses"] == [
        "app.auth",
        "app.modules.customers",  # a package, not a file
        "app.modules.loans.service",
        "app.shared",  # a name the package itself holds
        "app.shared.calendar",
        "app.shared.dates",
        "app.shared.money",
        "app.shared.pricing",
    ]


def test_a_file_that_cannot_be_read_is_named_and_the_others_are_read(tmp_path):
    write(tmp_path, {"draft.py": "def broken(:\n", "service.py": "def helper(): ...\n"})
    (tmp_path / FOLDER / "old.py").write_bytes(b"name = '\xe9'\n")
    (tmp_path / FOLDER / "gone.py").symlink_to("nowhere.py")
    view = read(tmp_path)
    assert view["unread"] == [f"{FOLDER}/draft.py", f"{FOLDER}/gone.py", f"{FOLDER}/old.py"]
    assert [place["name"] for place in view["code"]] == ["helper"]


@pytest.mark.parametrize("profile", PROFILES)
def test_a_module_that_was_just_scaffolded_has_no_code_of_its_own(tmp_path, profile):
    new_module("bookings", root=tmp_path, profile=profile, frontend=False)
    assert read(tmp_path) == {"code": [], "uses": [], "unread": []}
