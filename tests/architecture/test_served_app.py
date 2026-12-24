"""The process that serves an app to ``frontend-screens`` (ADR 0257), for real: started by the
check, asked over its port, and gone when the check lets go of it."""

from __future__ import annotations

import asyncio
import contextlib
import http.client
import importlib.util
import json
import pathlib
import sys
import types
from collections.abc import Iterator
from typing import Any

import pytest

from tests.architecture.backend_reads_apps import FIGURE, TOOLS, part, project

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


@router.get("/refused", response_model=Figure)
def refused():
    raise NotFoundError("There is no such figure.")
'''


class App:
    """An app that is being served: what its process reported, and a request to it."""

    def __init__(self, found: dict[str, Any]) -> None:
        self.found = found

    def ask(self, method: str, path: str) -> tuple[int, str | None, Any]:
        """The status, the excuse and the answer of one request with the administrator's token."""
        connection = http.client.HTTPConnection("127.0.0.1", self.found["port"], timeout=30)
        with contextlib.closing(connection):
            connection.request(method, path, headers={"authorization": f"Bearer {self.found['token']}"})
            answer = connection.getresponse()
            return answer.status, answer.getheader("x-terp-excuse"), json.loads(answer.read())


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
    root = project(folder / "project", {"figures": ("figure", FIGURE.replace("{more}", MORE), ""), "tools": TOOLS})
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
    assert len(ids) == app.found["rows"] == 2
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


def test_an_app_that_does_without_the_other_host_has_answered(app):
    assert _asked(app, "/api/v1/figures/kept") == (200, None, {"value": 0})


def test_an_app_without_the_server_it_runs_with_is_told_how_to_add_it(monkeypatch):
    child = part("served_app")
    monkeypatch.setitem(sys.modules, "uvicorn", None)
    told: dict[str, Any] = {}
    asyncio.run(child._serve(types.SimpleNamespace(), types.SimpleNamespace(write=lambda **found: told.update(found))))
    assert told["stopped"]["error"].endswith('uv add "uvicorn[standard]"') and not told["stopped"]["excused"], told


def test_the_app_is_gone_when_the_check_lets_go_of_it(tmp_path):
    part("served_app")
    root = project(tmp_path / "project", {"figures": ("figure", FIGURE.replace("{more}", ""), "")})
    with served(root, tmp_path / "scratch") as running:
        assert running.ask("GET", "/api/v1/me/")[0] == 200
    with pytest.raises(ConnectionRefusedError):
        running.ask("GET", "/api/v1/me/")
