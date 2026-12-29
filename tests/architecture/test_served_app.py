"""The process that serves an app to ``frontend-screens`` (ADR 0257), for real: started by the
check, asked over its port, and gone when the check lets go of it."""

from __future__ import annotations

import asyncio
import base64
import concurrent.futures
import contextlib
import http.client
import importlib.util
import json
import logging
import math
import pathlib
import subprocess
import sys
import time
import types
from collections.abc import Iterator
from typing import Any

import httpx
import pytest

from terp.core import PermissionModel
from terp.core.permissions import VIEWER
from tests.architecture.backend_reads_apps import FIGURE, TOOLS, gone, part, project

MORE = '''
@router.get("/rates", response_model=Figure)
async def rates():
    import asyncio

    await asyncio.open_connection("rates.example.invalid", 443)


@router.get("/kept", response_model=Figure)
def kept():
    import socket

    try:
        socket.create_connection(("rates.example.invalid", 443))
    except OSError:
        return Figure(value=0)


@router.get("/shown", response_model=Figure)
def shown(session: SessionDep):
    return Figure(value=session.exec(select(func.to_char(1, "FM9"))).one())


@router.get("/hidden", response_model=Figure)
def hidden(session: SessionDep):
    from sqlalchemy.exc import DBAPIError

    try:
        return Figure(value=session.exec(select(func.to_char(1, "FM9"))).one())
    except DBAPIError as error:
        raise NotFoundError("There is no such figure.") from error


together = {"fails": False, "called": False}


async def _until(happened):
    import asyncio

    for _ in range(3_000):
        if together[happened]:
            return
        await asyncio.sleep(0.01)


@router.get("/calls-beside", response_model=Figure)
async def calls_beside():
    import asyncio

    await _until("fails")
    try:
        await asyncio.open_connection("rates.example.invalid", 443)
    finally:
        together["called"] = True


@router.get("/fails-beside", response_model=Figure)
async def fails_beside():
    together["fails"] = True
    await _until("called")
    return 1 / 0


@router.get("/refused", response_model=Figure)
def refused():
    raise NotFoundError("There is no such figure.")


@router.get("/elsewhere", response_model=Figure)
def elsewhere():
    from starlette.responses import RedirectResponse

    return RedirectResponse("http://localhost.example.invalid/")


@router.post("/saved", response_model=Figure)
def saved():
    return Figure(value=1)
'''

#: Notes that everybody may write, and that only their owner changes.
NOTES = ("note", '''
from terp.core import OwnedMixin, PermissionDeniedError
from terp.core.permissions import VIEWER


class Note(OwnedMixin, BaseTable, table=True):
    __tablename__ = "note"
    row_access: ClassVar[RowAccess] = RowAccess.owner_writes(reason="a test's notes, which every caller of the test reads")
    title: str = Field(max_length=80)


class NoteCreate(BaseSchema):
    title: str = Field(max_length=80)


class NoteUpdate(BaseUpdateSchema):
    title: str | None = Field(default=None, max_length=80)


class NoteRead(BaseSchema):
    id: uuid.UUID
    title: str


class Notes(BaseService[Note, NoteCreate, NoteUpdate]):
    model = Note


router = build_crud_router(Notes(), read_schema=NoteRead, create_schema=NoteCreate, update_schema=NoteUpdate)


@router.post("/moved", response_model=NoteRead)
def moved():
    raise PermissionDeniedError("Only the one who wrote it may hand it on.")


module = ModuleSpec(name="notes", router=router, services=(Notes,), policy=Policy(read=VIEWER, write=VIEWER))
''', '''sa.Column("title", sa.String(80), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),''')


class App:
    """An app that is being served: what its process reported, and a request to it."""

    def __init__(self, found: dict[str, Any]) -> None:
        self.found = found

    def ask(
        self, method: str, path: str, header: str = "x-terp-excuse", token: str = "", body: Any = None
    ) -> tuple[int, str | None, Any]:
        """The status, one header and the answer of one request, with the administrator's token or another."""
        connection = http.client.HTTPConnection("127.0.0.1", self.found["port"], timeout=30)
        with contextlib.closing(connection):
            connection.request(method, path, None if body is None else json.dumps(body), headers={
                "authorization": f"Bearer {token or self.found['token']}", "content-type": "application/json",
            })
            answer = connection.getresponse()
            return answer.status, answer.getheader(header), json.loads(answer.read() or "null")


@contextlib.contextmanager
def served(root: pathlib.Path, scratch: pathlib.Path) -> Iterator[App]:
    scratch.mkdir()
    with part("frontend_screens")._served(root, scratch, 110) as found:
        yield App(found)


@pytest.fixture(scope="module")
def app(tmp_path_factory: pytest.TempPathFactory) -> Iterator[App | None]:
    """One served app for the tests that only ask it. ``None`` where nothing serves an app."""
    if importlib.util.find_spec("terp.cli.served_app") is None:
        yield None
        return
    folder = tmp_path_factory.mktemp("served")
    root = project(folder / "project", {"figures": ("figure", FIGURE.replace("{more}", MORE), ""), "tools": TOOLS, "notes": NOTES})
    with served(root, folder / "scratch") as running:
        yield running


def _asked(app: App | None, path: str) -> tuple[int, str | None, Any]:
    assert app is not None, "nothing serves an app to its screens"
    assert "port" in app.found, app.found
    return app.ask("GET", path)


def test_the_app_is_served_to_its_administrator_with_its_example_rows(app):
    status, excuse, page = _asked(app, "/api/v1/tools/")
    assert (status, excuse) == (200, None), page
    ids = [item["id"] for item in page["items"]]
    assert len(ids) == 2 and app.found["rows"] == 4
    # Each path and the newest row it saved, which the screens try where no link leads to a route.
    saved = dict(app.found["saved"])
    assert saved["/api/v1/tools/"] in ids and saved["/api/v1/users/"] == _asked(app, "/api/v1/me/")[2]["id"]


def test_the_apps_limit_per_caller_does_not_answer(app):
    """The app allows four requests in ten minutes; a screen's own requests are more than that."""
    assert {_asked(app, "/api/v1/tools/")[0] for _ in range(6)} == {200}


def test_a_failure_of_the_app_has_no_excuse(app):
    status, excuse, _ = _asked(app, "/api/v1/figures/fails")
    assert (status, excuse) == (500, None)
    status, excuse, body = _asked(app, "/api/v1/figures/refused")
    assert (status, excuse, body["detail"]) == (404, None, "There is no such figure.")


@pytest.mark.parametrize(("path", "said"), [
    ("rates", "it%20calls%20rates.example.invalid%3A443%2C%20and%20this%20check%20opens%20no%20connection"),
    ("shown", "SQLite%2C%20the%20database%20this%20check%20runs%20on%2C%20cannot%20do%20this"),
], ids=["another host", "another database"])
def test_a_failure_that_says_nothing_about_the_app_carries_its_reason(app, path, said):
    status, excuse, _ = _asked(app, f"/api/v1/figures/{path}")
    assert status == 500 and excuse is not None and excuse.startswith(said), excuse


def test_a_refusal_that_the_app_made_of_such_a_failure_carries_it_too(app):
    status, excuse, _ = _asked(app, "/api/v1/figures/hidden")
    assert status == 404 and excuse is not None and excuse.startswith("SQLite%2C"), excuse


def test_an_address_that_no_operation_has_is_told_from_a_refusal(app):
    """A screen may show a refusal, and never ask for what the app does not have."""
    assert app is not None and "port" in app.found, "nothing serves an app to its screens"
    asked = [("GET", "figures/refused"), ("GET", "figure"), ("PUT", "figures/refused"), ("GET", "tools/")]
    told = [app.ask(method, f"/api/v1/{path}", "x-terp-no-operation")[:2] for method, path in asked]
    assert told == [(404, None), (404, "1"), (405, "1"), (200, None)]


def test_an_address_without_its_last_slash_is_sent_on_to_where_the_app_is_served(app):
    """The app answers with an address on the host it was asked by, and a browser finds it there."""
    assert app is not None and "port" in app.found, "nothing serves an app to its screens"
    assert app.ask("GET", "/api/v1/tools?limit=1000", "location")[:2] == (307, "/api/v1/tools/?limit=1000")
    assert app.ask("GET", "/api/v1/figures/elsewhere", "location")[:2] == (307, "http://localhost.example.invalid/")


def test_the_reason_goes_to_the_request_that_has_it_and_not_to_one_beside_it(app):
    """A screen asks several things at once: one calls another host while the other fails by itself."""
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        calls, fails = pool.map(lambda name: _asked(app, f"/api/v1/figures/{name}"), ("calls-beside", "fails-beside"))
    assert calls[0] == 500 and calls[1] is not None and calls[1].startswith("it%20calls%20rates"), calls
    assert (fails[0], fails[1]) == (500, None), fails


def test_a_screen_keeps_a_refusal_when_a_later_request_finishes_first(tmp_path, monkeypatch):
    """Two empty request records look alike until the first request logs its refusal."""
    request = part("backend_reads_request")
    active = []
    monkeypatch.setattr(request, "_open_answers", active)
    logger = logging.Logger("example")
    logger.addHandler(request.RefusalWitness())

    async def check():
        pending, finish = asyncio.Event(), asyncio.Event()

        async def answer(scope, receive, send):
            status = 200
            if scope["path"] == "/restricted":
                pending.set()
                await finish.wait()
                try:
                    raise PermissionError("Access denied")
                except PermissionError:
                    logger.error("Request refused")
                    status = 403
            await send({"type": "http.response.start", "status": status, "headers": []})
            await send({"type": "http.response.body", "body": b""})

        app = part("served_app").Witnessed(answer, tmp_path)
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
            first = asyncio.create_task(client.get("/restricted"))
            await asyncio.wait_for(pending.wait(), timeout=5)
            second = await client.get("/public")
            finish.set()
            assert second.status_code == 200
            assert (await first).status_code == 403
            assert not active

    asyncio.run(check())


def _lowest(app: App | None) -> dict[str, str]:
    assert app is not None and "port" in app.found, "nothing serves an app to its screens"
    assert "token" in app.found.get("lowest", {}), "nobody with the lowest role is there"
    return app.found["lowest"]


def _tenant(token: str) -> str:
    """The tenant that *token* carries, which the app reads there."""
    claims = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(claims + "=" * (-len(claims) % 4)))["tenant"]


def test_somebody_with_the_lowest_role_is_told_from_the_administrator(app):
    """Of the same tenant, so they see the same example rows; and with no permission."""
    lowest = _lowest(app)
    people = [app.ask("GET", "/api/v1/me/", token=token)[2] for token in (app.found["token"], lowest["token"])]
    assert [(one["role_name"], one["role_rank"]) for one in people] == [("admin", 30), ("viewer", 10)]
    # One the app declares and grants, and one that the role holds; the app runs in a process of its own.
    assert {"vault.open", "terp.users.manage"} <= set(people[0]["permissions"]) and people[1]["permissions"] == []
    assert lowest["role"] == "viewer" and _tenant(lowest["token"]) == _tenant(app.found["token"])
    pages = [app.ask("GET", "/api/v1/tools/", token=token)[2]["items"] for token in ("", lowest["token"])]
    assert pages[0] == pages[1] and len(pages[0]) == 2


def test_a_refusal_by_the_guard_says_what_it_asked_for(app):
    """And no other one does: of one row, by the app's own code, of what is not there, or of a wrong value."""
    token, note = _lowest(app)["token"], dict(app.found["saved"])["/api/v1/notes/"]
    asked = [
        ("POST", "/api/v1/figures/saved", None), ("PATCH", f"/api/v1/notes/{note}", {"title": "Mine", "version": 1}),
        ("POST", "/api/v1/notes/moved", None), ("GET", "/api/v1/figures/refused", None), ("POST", "/api/v1/notes/", {}),
        ("POST", "/api/v1/notes/", {"title": "My own"}),
    ]
    told = [app.ask(method, path, "x-terp-guard", token, body)[:2] for method, path, body in asked]
    assert told == [(403, "role%3Aeditor%20figures"), (403, None), (403, None), (404, None), (422, None), (201, None)]
    assert app.ask("POST", "/api/v1/figures/saved", "x-terp-guard")[:2] == (200, None)


def _opening(**changed: Any) -> Any:
    model = changed.get("model", PermissionModel())
    state = types.SimpleNamespace(terp_control_plane=types.SimpleNamespace(permissions=model))
    return types.SimpleNamespace(
        app=types.SimpleNamespace(state=state), admin=types.SimpleNamespace(token=changed.get("token", "t"), tenant=None),
    )


def test_an_app_without_somebody_lower_says_why_or_nothing(monkeypatch):
    child = part("served_app")
    lowest = getattr(child, "lowest", None)
    assert lowest is not None, "nobody with the lowest role is made"
    assert lowest(_opening(model=PermissionModel(roles=(VIEWER,)))) == {}
    assert lowest(_opening(token=None)) == {
        "without": "the app does not use terp.capabilities.auth, so its people are not told apart here",
    }

    def refuses(*_: Any, **__: Any) -> None:
        raise ValueError("no such account")

    monkeypatch.setattr(child, "sign_in", refuses)
    assert lowest(_opening()) == {
        "without": "the check could not sign in somebody with the lowest role: ValueError: no such account",
    }


def test_an_executor_of_the_apps_own_gets_the_call_as_it_is():
    """It may run the call in another process, which takes no context."""
    loop, own = types.SimpleNamespace(run_in_executor=lambda *handed: handed), object()
    part("served_app")._keep_context(loop)
    assert loop.run_in_executor(own, abs, -1) == (own, abs, -1)
    assert loop.run_in_executor(None, abs, -1)[2:] == (abs, -1)


def test_an_app_that_does_without_the_other_host_has_answered(app):
    assert _asked(app, "/api/v1/figures/kept") == (200, None, {"value": 0})


def test_an_app_without_the_server_it_runs_with_is_told_how_to_add_it(monkeypatch):
    child = part("served_app")
    monkeypatch.setitem(sys.modules, "uvicorn", None)
    told: dict[str, Any] = {}
    asyncio.run(child._serve(types.SimpleNamespace(), types.SimpleNamespace(write=lambda **found: told.update(found))))
    assert told["stopped"]["error"].endswith('uv add "uvicorn[standard]"') and not told["stopped"]["excused"], told


def test_the_app_is_served_for_as_long_as_the_check_needs(tmp_path, monkeypatch):
    """What it took to get ready had a clock of its own, which would end the process in the middle."""
    import uvicorn

    child = part("served_app")
    done: list[Any] = []

    async def serve(self):
        done.append("served")

    monkeypatch.setattr(uvicorn.Server, "serve", serve)
    opening = types.SimpleNamespace(app=None, root=tmp_path, admin=types.SimpleNamespace(token="t"), saved={})
    report = types.SimpleNamespace(write=lambda **found: done.append(sorted(found)), end_after=done.append)
    asyncio.run(child._serve(opening, report))
    assert done == [math.inf, "served"]


def test_a_machine_on_which_nothing_may_listen_says_nothing_about_the_app(tmp_path):
    """As in a sandbox without a network. The process ends at once, and says what held it back."""
    part("served_app")
    refuses = '''
import asyncio


async def _refuse(self, *given, **named):
    raise PermissionError(1, "nothing may listen here")


asyncio.BaseEventLoop.create_server = _refuse
'''
    root = project(tmp_path / "project", {"figures": ("figure", FIGURE.replace("{more}", refuses), "")})
    with served(root, tmp_path / "scratch") as running:
        told = running.found.get("stopped", running.found)
    assert told.get("error") == "[Errno 1] nothing may listen here", told
    assert told["excused"] == "nothing may listen on 127.0.0.1 here, where the screens ask the app", told


def test_the_app_is_gone_when_the_check_lets_go_of_it(tmp_path):
    """And so is a program that the app started."""
    part("served_app")
    number = tmp_path / "program.pid"
    starts = f'''
import pathlib
import subprocess

pathlib.Path({str(number)!r}).write_text(str(subprocess.Popen(["sleep", "600"]).pid))
'''
    root = project(tmp_path / "project", {"figures": ("figure", FIGURE.replace("{more}", starts), "")})
    with served(root, tmp_path / "scratch") as running:
        assert running.ask("GET", "/api/v1/me/")[0] == 200
    with pytest.raises(ConnectionRefusedError):
        running.ask("GET", "/api/v1/me/")
    assert gone(int(number.read_text(encoding="utf-8"))), "the program the app started outlives the check"


@pytest.mark.parametrize("does", [
    "os.close(0)", "os.dup2(os.open(os.devnull, os.O_RDONLY), 0)", "sys.stdin.close()",
], ids=["closed", "replaced", "closed by its name"])
def test_an_app_that_lets_go_of_its_own_input_is_served_all_the_same(tmp_path, does):
    """A web app has nothing to read there. The process still ends with the check."""
    part("served_app")
    root = project(tmp_path / "project", {
        "figures": ("figure", FIGURE.replace("{more}", f"\nimport os\nimport sys\n\n{does}\n"), ""),
    })
    with served(root, tmp_path / "scratch") as running:
        time.sleep(0.5)
        try:
            status = running.ask("GET", "/api/v1/me/")[0]
        except (ConnectionError, KeyError):
            status = None
    assert status == 200, "the app was gone before the check let go of it"
    with pytest.raises(ConnectionRefusedError):
        running.ask("GET", "/api/v1/me/")


def test_the_app_ends_by_itself_when_the_check_is_killed(tmp_path):
    """Then nobody ends it, but its standard input closes. Its own clock has minutes left."""
    part("served_app")
    screens = part("frontend_screens")
    root = project(tmp_path / "project", {"figures": ("figure", FIGURE.replace("{more}", ""), "")})
    report = tmp_path / "report.json"
    process = subprocess.Popen(
        [sys.executable, "-P", "-c", screens._SERVE, str(report), "20", "300"], cwd=root,
        env=screens.environment(tmp_path), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, start_new_session=True,
    )
    try:
        until = time.monotonic() + 110
        while not (report.is_file() and "port" in json.loads(report.read_text(encoding="utf-8"))):
            assert process.poll() is None and time.monotonic() < until, "the app was not served"
            time.sleep(0.05)
        process.stdin.close()
        try:
            process.wait(20)
        except subprocess.TimeoutExpired:
            pytest.fail("the app outlives the check")
    finally:
        process.kill()
