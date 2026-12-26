"""``frontend-screens``: what the check starts, what it reads back and what it says (ADR 0257).

Vitest is a stand-in here: a ``node`` on the PATH that records what it was handed and writes the
report it was told to. The screens themselves are opened by the suite of ``@terpjs/react-core``
(``src/screens/*.test.*``), and by the template-acceptance job on a rendered app.
"""

from __future__ import annotations

import contextlib
import json
import os
import pathlib
import signal
import subprocess
import sys
import tempfile
import time

import pytest

from terp.cli import verify_checks
from tests.architecture.backend_reads_apps import FIGURE, figures, gone, part, project, write

REPO = pathlib.Path(__file__).resolve().parents[2]

FAKE_NODE = """\
import http.client, json, os, pathlib, select, signal, urllib.request

handed = pathlib.Path(os.environ["TERP_SCREENS"])
given = json.loads(handed.read_text(encoding="utf-8"))
screens = given["screens"]
asked = urllib.request.Request(f"http://127.0.0.1:{screens['port']}/api/v1/me/")
asked.add_header("authorization", f"Bearer {screens['token']}")
with urllib.request.urlopen(asked, timeout=30) as answer:
    status, told = answer.status, answer.read()
lowest = "person" in screens
pathlib.Path(os.environ["FAKE_SEEN"] + (".lowest" if lowest else "")).write_text(json.dumps({
    "argv": __import__("sys").argv[1:], "cwd": os.getcwd(), "given": given, "status": status, "pid": os.getpid(),
    "scratch": str(handed.parent), "colour": os.environ.get("NO_COLOR"), "role": json.loads(told)["role_name"],
}), encoding="utf-8")
if text := os.environ.get("FAKE_PRESSED" if lowest else "FAKE_REPORT"):
    pathlib.Path(given["report"]).write_text(text, encoding="utf-8")
print("vitest stand-in ran", flush=True)
if path := os.environ.get("FAKE_ASK_LOWEST" if lowest else "FAKE_ASK"):
    dying = urllib.request.Request(f"http://127.0.0.1:{screens['port']}{path}", headers=dict(asked.header_items()))
    try:
        urllib.request.urlopen(dying, timeout=30)
    except (OSError, http.client.HTTPException):
        pass  # nobody answers any more
if os.environ.get("FAKE_KILLED"):
    os.kill(os.getpid(), signal.SIGKILL)
# As `vitest.screens.config.ts` has it: the end of its input is the end of the check.
if seconds := float(os.environ.get("FAKE_SLEEP", "0")):
    select.select([0], [], [], seconds)
"""

FOUND = {
    "done": True, "red": [], "notes": [], "own": 3, "ownOpened": 3, "others": 9, "threw": False,
}
PRESSED = {"done": True, "red": [], "notes": [], "pressed": 12}


def _report(found: dict | None, *, message: str = "", failures: tuple[str, ...] = ()) -> str:
    """Vitest's own JSON report, as far as the check reads it."""
    ran = [] if found is None else [{"meta": {"terpScreens": found}, "failureMessages": list(failures)}]
    return json.dumps({"testResults": [{"message": message, "assertionResults": ran}]})


def _frontend(root: pathlib.Path, **changed: str | None) -> pathlib.Path:
    """A frontend with an install as npm leaves it, as far as the check looks at it."""
    modules = "frontend/node_modules"
    files: dict[str, str | None] = {
        "frontend/package.json": json.dumps({
            "scripts": {"test": "vitest run"}, "dependencies": {"@terpjs/react-core": "^1.0.0"},
        }),
        "frontend/index.html": '<div id="root"></div><script type="module" src="/src/main.tsx"></script>',
        f"{modules}/vitest/package.json": json.dumps({"bin": {"vitest": "./vitest.mjs"}}),
        f"{modules}/jsdom/package.json": "{}",
        f"{modules}/@terpjs/react-core/package.json": "{}",
        f"{modules}/@terpjs/react-core/vitest.screens.config.ts": "",
        f"{modules}/@terpjs/react-core/src/screens/buttons.ts": "",
    }
    names = {name.rpartition("/")[2] if "node_modules" not in name else name: name for name in files}
    for name, text in changed.items():
        files[names[name]] = text
    write(root, {name: text for name, text in files.items() if text is not None})
    return root


def _app(root: pathlib.Path) -> pathlib.Path:
    write(root, {"app/main.py": ""})
    return root


def _verify(root: pathlib.Path, **limits: float) -> tuple[int, str]:
    """The verdict and the text of the check, by the way ``terp verify`` takes to it."""
    if not limits:
        assert hasattr(verify_checks, "FRONTEND_SCREENS"), "nothing in terp verify opens the screens of an app"
        code, text, _ = verify_checks.run_named_check(verify_checks.FRONTEND_SCREENS, root, "full", "note: ")
    else:
        code, text, _ = part("frontend_screens").verify_frontend_screens(root, "note: ", **limits)
    return code, text


@pytest.fixture
def node(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> pathlib.Path:
    """The stand-in ``node``, first on the PATH; the file it writes what it was handed to."""
    program = tmp_path / "bin" / "node"
    program.parent.mkdir()
    program.write_text(f"#!{sys.executable}\n{FAKE_NODE}", encoding="utf-8")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{program.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_SEEN", str(tmp_path / "seen.json"))
    monkeypatch.setenv("FAKE_PRESSED", _report(PRESSED))
    return tmp_path / "seen.json"


def _files(root: pathlib.Path) -> set[pathlib.Path]:
    return {path for path in root.rglob("*") if path.is_file() and "__pycache__" not in path.parts}


def test_vitest_is_handed_the_served_app_and_its_report_is_the_verdict(tmp_path, node, monkeypatch):
    root = _frontend(figures(tmp_path / "project"))
    monkeypatch.setenv("FAKE_REPORT", _report(FOUND))
    before = _files(root)
    code, text = _verify(root)
    assert (code, text) == (0, "3 of the app's 3 routes and 9 of the framework's opened, as an administrator and with "
                               "0 example row(s); then 12 button(s) pressed as somebody with the lowest role, viewer")
    seen = json.loads(node.read_text(encoding="utf-8"))
    # The app's own Vitest, from the frontend, on the test that ships in react-core.
    assert seen["argv"] == [
        str(root / "frontend/node_modules/vitest/vitest.mjs"), "run", "--config",
        "node_modules/@terpjs/react-core/vitest.screens.config.ts",
    ]
    assert seen["cwd"] == str(root / "frontend") and seen["colour"] == "1"
    assert seen["status"] == 200, "the app was not served to its administrator"
    given = seen["given"]
    assert given["screens"]["page"] == (root / "frontend/index.html").read_text(encoding="utf-8")
    assert [path for path, _ in given["screens"]["rows"]] == ["/api/v1/users/"]
    assert 300_000 < given["screens"]["limit"] <= 480_000
    # The report and Vite's cache are outside the project, and go when the check ends.
    for place in (given["report"], given["cache"], seen["scratch"]):
        assert not place.startswith(str(root)) and not pathlib.Path(place).exists()
    assert _files(root) == before


def _lowest(node: pathlib.Path) -> dict:
    """What Vitest was handed for the round of the lowest role."""
    seen = node.with_name(f"{node.name}.lowest")
    assert seen.exists(), "nobody pressed a button"
    return json.loads(seen.read_text(encoding="utf-8"))


def test_the_buttons_are_pressed_in_a_vitest_of_their_own_as_the_lowest_role(tmp_path, node, monkeypatch):
    """After the screens, and with the routes that nobody may open and those that did not: they are told already."""
    root = _frontend(figures(tmp_path / "project"))
    monkeypatch.setenv("FAKE_REPORT", _report(FOUND | {"closed": ["/old"], "unopened": ["/old", "/broken"]}))
    code, text = _verify(root)
    assert code == 0, text
    seen, first = _lowest(node), json.loads(node.read_text(encoding="utf-8"))
    assert (first["role"], seen["role"], seen["status"]) == ("admin", "viewer", 200)
    assert seen["argv"] == first["argv"] and seen["cwd"] == first["cwd"]
    changed = {name for name, value in seen["given"]["screens"].items() if value != first["given"]["screens"].get(name)}
    assert changed == {"token", "person", "closed", "unopened", "limit"}
    assert (seen["given"]["screens"]["person"], seen["given"]["screens"]["closed"]) == ("viewer", ["/old"])
    assert seen["given"]["screens"]["unopened"] == ["/old", "/broken"]
    assert seen["given"]["screens"]["limit"] == 180_000
    assert seen["given"]["report"] != first["given"]["report"]


OFFERED = {
    "what": 'the button "Save" sends POST /api/v1/orders/, which needs the role editor', "on": ["/orders/new (OrderForm)"],
    "lines": ["frontend/src/OrderForm.tsx:34"],
    "repair": ['put <Authorized action="write" module="orders"> around it', "or, if /orders/new is only for that, more"],
}


def test_what_the_lowest_role_may_not_do_is_red_with_what_repairs_it(tmp_path, node, monkeypatch):
    monkeypatch.setenv("FAKE_REPORT", _report(FOUND | {"notes": ["/f (F): not opened"]}))
    monkeypatch.setenv("FAKE_PRESSED", _report(PRESSED | {"red": [OFFERED], "notes": ["/g (G): 40 of its buttons were pressed"]}))
    code, text = _verify(_frontend(figures(tmp_path / "project")))
    assert (code, text) == (1, """\
1 thing(s) on the screens are offered to somebody with the lowest role, viewer, who may not do them:
  - the button "Save" sends POST /api/v1/orders/, which needs the role editor
      on /orders/new (OrderForm)
      frontend/src/OrderForm.tsx:34
      put <Authorized action="write" module="orders"> around it
      or, if /orders/new is only for that, more
Show them only to who may do it: `terp guide frontend`, "What a person may not do is not offered". A disabled button, \
or a sentence in its place, is fine too.
3 of the app's 3 routes and 9 of the framework's opened, as an administrator and with 0 example row(s); then 12 button(s) \
pressed as somebody with the lowest role, viewer
Not opened or not judged:
  - /f (F): not opened
  - /g (G): 40 of its buttons were pressed""")


def test_both_rounds_are_told_in_one_text(tmp_path, node, monkeypatch):
    thrown = {"what": "it throws Error: no", "on": ["/e (E)"], "lines": []}
    monkeypatch.setenv("FAKE_REPORT", _report(FOUND | {"red": [thrown]}))
    monkeypatch.setenv("FAKE_PRESSED", _report(PRESSED | {"red": [OFFERED]}))
    code, text = _verify(_frontend(figures(tmp_path / "project")))
    assert code == 1 and text.startswith("1 thing(s) are wrong with the screens, whoever opens them:\n  - it throws"), text
    assert "\n1 thing(s) on the screens are offered to somebody" in text, text


@pytest.mark.parametrize("found", [
    FOUND | {"ownOpened": 0, "red": [{"what": "it throws Error: no", "on": ["the start of the app"], "lines": []}]},
    FOUND | {"done": False},
], ids=["does not start", "was cut off"])
def test_an_app_whose_screens_did_not_open_has_no_second_round(tmp_path, node, monkeypatch, found):
    part("frontend_screens")
    monkeypatch.setenv("FAKE_REPORT", _report(found))
    code, text = _verify(_frontend(figures(tmp_path / "project")))
    assert code == 1 and "button" not in text and node.exists(), text
    assert not node.with_name(f"{node.name}.lowest").exists()


def test_a_round_of_buttons_that_does_not_finish_is_named_and_not_red(tmp_path, node, monkeypatch):
    """What it found before that is still told."""
    monkeypatch.setenv("FAKE_REPORT", _report(FOUND))
    monkeypatch.setenv("FAKE_PRESSED", "")
    root = _frontend(figures(tmp_path / "project"))
    code, text = _verify(root)
    assert code == 0 and "  - not every button was pressed: Vitest ended without a report (exit 0)" in text, text
    monkeypatch.setenv("FAKE_PRESSED", _report(PRESSED | {"done": False, "red": [OFFERED]}, failures=("Test timed out",)))
    code, text = _verify(root)
    assert code == 1 and 'the button "Save" sends' in text and "not every button was pressed: Vitest could not finish" in text, text


def test_an_app_that_ends_while_its_buttons_are_pressed_is_named(tmp_path, node, monkeypatch):
    dies = """
@router.get("/dies", response_model=Figure)
def dies():
    import os

    print("the last words", flush=True)
    os._exit(3)
"""
    monkeypatch.setenv("FAKE_REPORT", _report(FOUND))
    monkeypatch.setenv("FAKE_ASK_LOWEST", "/api/v1/figures/dies")
    root = _frontend(project(tmp_path / "project", {"figures": ("figure", FIGURE.replace("{more}", dies), "")}))
    code, text = _verify(root)
    assert code == 0, text
    assert "  - not every button was pressed: the app's process ended by itself (exit 3)\nthe last words" in text, text


def test_where_no_button_can_be_pressed_it_is_said_or_there_is_nothing_to_say(tmp_path, node, monkeypatch):
    press = getattr(part("frontend_screens"), "_press", None)
    assert press is not None, "nobody presses a button"
    root = _frontend(_app(tmp_path / "project"))
    assert press(root, tmp_path, {"lowest": {}}, FOUND, 9) == {}
    assert press(root, tmp_path, {"lowest": {"without": "it has no accounts"}}, FOUND, 9) == {
        "notes": ["no button was pressed: it has no accounts"],
    }
    (root / "frontend/node_modules/@terpjs/react-core/src/screens/buttons.ts").unlink()
    assert "of an older release" in press(root, tmp_path, {"lowest": {"role": "viewer"}}, FOUND, 9)["notes"][0]
    assert not node.exists()


def _without(name: str) -> dict[str, str | None]:
    return {f"frontend/node_modules/{name}/package.json": None}


INSTALL = "npm --prefix frontend install --save-dev"


@pytest.mark.parametrize(("changed", "code", "said"), [
    ({"package.json": "{}"}, 0, "note: the `test` script in frontend/package.json does not run vitest"),
    ({"package.json": '{"scripts": {"test": "jest"}}'}, 0, "note: the `test` script in frontend/package.json does not"),
    ({"package.json": "{"}, 1, "frontend/package.json is unreadable ("),
    ({"package.json": None}, 1, "frontend/package.json is unreadable ("),
    ({"index.html": None}, 0, "note: no frontend/index.html, which says what starts the app"),
    (_without("vitest"), 1, f'{INSTALL} "vitest@^5.0.0"'),
    (_without("vitest") | _without("jsdom"), 1, f'{INSTALL} "vitest@^5.0.0" "jsdom@^30.0.1"'),
    (_without("@terpjs/react-core"), 0, "note: the frontend does not use @terpjs/react-core"),
    ({"frontend/node_modules/@terpjs/react-core/vitest.screens.config.ts": None}, 1, "is of an older release"),
], ids=["no test script", "another runner", "a broken manifest", "no manifest", "no page", "no vitest",
        "neither installed", "no react-core", "an older react-core"])
def test_a_frontend_that_cannot_be_opened_says_why(tmp_path, changed, code, said):
    found, text = _verify(_frontend(_app(tmp_path), **changed))
    assert found == code and said in text, text
    # A frontend these screens are not made for has no verdict: the first line says so.
    assert ("not applicable" in text.splitlines()[0]) is (code == 0), text


def test_a_project_without_a_frontend_an_app_an_install_or_node(tmp_path, monkeypatch):
    assert _verify(_app(tmp_path / "api")) == (0, "no frontend/ - frontend-screens not applicable")
    assert _verify(_frontend(tmp_path / "site")) == (0, "no app/main.py - frontend-screens not applicable")
    bare = _app(tmp_path / "bare")
    write(bare, {"frontend/package.json": '{"scripts": {"test": "vitest run"}}', "frontend/index.html": ""})
    code, text = _verify(bare)
    assert code == 1 and "npm" in text and "frontend" in text, text
    monkeypatch.setenv("PATH", str(tmp_path))
    code, text = _verify(_frontend(_app(tmp_path / "no-node")))
    assert code == 1 and "install Node" in text, text


def test_the_install_command_has_the_versions_of_the_template():
    template = (REPO / "template/project/frontend/package.json.jinja").read_text(encoding="utf-8")
    needed = getattr(part("frontend_screens"), "NEEDED", {})
    assert set(needed) == {"vitest", "jsdom"}
    for name, version in needed.items():
        assert f'"{name}": "{version}"' in template


def test_a_finding_is_said_once_with_its_screens_and_its_lines():
    found = FOUND | {
        "red": [
            {"what": "GET /api/v1/orders/?limit=1000 answers 422 {}", "on": ["/ (Home)", "/a (A)", "/b (B)", "/c (C)", "/d (D)"],
             "lines": ["frontend/src/Home.tsx:12"]},
            {"what": "it throws Error: no", "on": ["/e (E)"], "lines": []},
        ],
        "notes": ["/f (F): not opened, no example row fits it"], "ownOpened": 1, "threw": True,
    }
    code, text = part("frontend_screens").judge(found, "", 4)
    assert code == 1
    assert text == """\
2 thing(s) are wrong with the screens, whoever opens them:
  - GET /api/v1/orders/?limit=1000 answers 422 {}
      on / (Home); /a (A); /b (B); /c (C); and 1 more
      frontend/src/Home.tsx:12
  - it throws Error: no
      on /e (E)
1 of the app's 3 routes and 9 of the framework's opened, as an administrator and with 4 example row(s)
Not opened or not judged:
  - /f (F): not opened, no example row fits it
If a browser has what is missing here, give it a stand-in in frontend/vitest.setup.ts."""
    code, text = part("frontend_screens").judge(found | {"red": []}, "", 4)
    assert code == 0 and text.endswith("no example row fits it"), text


def test_a_green_check_with_a_note_shows_it(tmp_path, node, monkeypatch):
    monkeypatch.setenv("FAKE_REPORT", _report(FOUND | {"notes": ["/f (F): not opened"]}))
    code, text = _verify(_frontend(figures(tmp_path / "project")))
    assert code == 0 and text.startswith("note: 3 of the app's 3 routes") and text.endswith("  - /f (F): not opened"), text


@pytest.mark.parametrize(("report", "said"), [
    ("", "Vitest ended without a report (exit 0):\nvitest stand-in ran"),
    ("{", "Vitest ended without a report (exit 0):\nvitest stand-in ran"),
    (_report(None, message="Error: the setup file is broken"), "could not finish the round:\nError: the setup file is broken"),
    (_report(FOUND | {"done": False, "red": [{"what": "it throws", "on": ["/ (Home)"], "lines": []}]}, failures=("Test timed out",)),
     "could not finish the round:\nTest timed out"),
], ids=["none", "a broken one", "one of a file that did not load", "one that was cut off"])
def test_a_round_that_did_not_finish_is_red_with_vitests_words(tmp_path, node, monkeypatch, report, said):
    monkeypatch.setenv("FAKE_REPORT", report)
    code, text = _verify(_frontend(figures(tmp_path / "project")))
    assert code == 1 and said in text, text
    # What was found before that is still told.
    assert ("it throws\n      on / (Home)" in text) == ("timed out" in said), text


def test_vitest_that_is_ended_from_outside_says_by_what(tmp_path, node, monkeypatch):
    monkeypatch.setenv("FAKE_KILLED", "1")
    code, text = _verify(_frontend(figures(tmp_path / "project")))
    assert code == 1, text
    assert "Vitest ended without a report (SIGKILL, as when a machine has no memory left):\nvitest stand-in ran" in text, text


@pytest.mark.parametrize(("ends", "said"), [
    ("print('the last words', flush=True); os._exit(3)", "(exit 3)\nthe last words"),
    ("os.kill(os.getpid(), signal.SIGKILL)", "(SIGKILL, as when a machine has no memory left)"),
], ids=["by itself", "from outside"])
def test_an_app_that_ends_while_its_screens_are_open_is_what_is_said(tmp_path, node, monkeypatch, ends, said):
    """And not each screen that then got no answer."""
    dies = f"""
@router.get("/dies", response_model=Figure)
def dies():
    import os, signal

    {ends}
"""
    root = _frontend(project(tmp_path / "project", {"figures": ("figure", FIGURE.replace("{more}", dies), "")}))
    monkeypatch.setenv("FAKE_ASK", "/api/v1/figures/dies")
    monkeypatch.setenv("FAKE_REPORT", _report(FOUND | {"red": [
        {"what": "it shows an error: Sorry (GET /api/v1/a gets no answer: TypeError: fetch failed)", "on": ["/a (A)"], "lines": []},
        {"what": "it throws Error: no", "on": ["/b (B)"], "lines": []},
    ], "notes": ["/c (C): GET /api/v1/c gets no answer: TypeError: fetch failed; not judged", "/d (D): not opened"]}))
    code, text = _verify(root)
    assert code == 1 and text.startswith("2 thing(s) are wrong with the screens"), text
    assert f"while the screens were open, the app's process ended by itself {said}" in text, text
    assert "/b (B)" in text and "/d (D): not opened" in text and "gets no answer" not in text, text


def test_a_request_without_an_answer_is_known_by_the_words_of_react_core():
    words = getattr(part("frontend_screens"), "NO_ANSWER", None)
    source = (REPO / "packages/frontend/react-core/src/screens/servedApi.ts").read_text(encoding="utf-8")
    assert words is not None and f'export const NO_ANSWER = "{words}";' in source


@pytest.mark.parametrize(("control_plane", "code", "said"), [
    ("import os\n\nLIMIT = os.environ['EXAMPLE_LIMIT']\n", 1,
     "No screen was opened, because the app could not be composed: KeyError: 'EXAMPLE_LIMIT'\n      control_plane/"),
    ("import socket\n\nsocket.create_connection(('settings.example.invalid', 443))\n", 0,
     "note: no screen was opened: the app calls settings.example.invalid:443 before it serves"),
    ("import os\n\nprint('the last words', flush=True)\nos._exit(7)\n", 1,
     "No screen was opened, because the app's process ended by itself (exit 7)\nthe last words"),
], ids=["an error", "another host", "its end"])
def test_an_app_that_cannot_be_served_says_why(tmp_path, node, control_plane, code, said):
    root = _frontend(figures(tmp_path / "project"))
    write(root, {"control_plane/__init__.py": control_plane})
    found, text = _verify(root)
    assert found == code and text.startswith(said), text
    assert not node.exists(), "Vitest was started for an app that is not there"


def test_nothing_goes_on_after_the_time_is_over(tmp_path, node, monkeypatch):
    """While the app is made ready, and while a screen holds Vitest."""
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    never = _frontend(figures(tmp_path / "never"))
    write(never, {"control_plane/__init__.py": f"""
import os, pathlib, time

pathlib.Path({str(tmp_path / "app.pid")!r}).write_text(str(os.getpid()))
time.sleep(600)
"""})
    code, text = _verify(never, limit=8)
    assert code == 124 and "the app could not be composed and migrated within 8 seconds" in text, text
    assert gone(int((tmp_path / "app.pid").read_text(encoding="utf-8")))

    monkeypatch.setenv("FAKE_SLEEP", "600")
    root = _frontend(figures(tmp_path / "held"))
    for limit in (12, 40, 110):  # a busy machine needs longer before the app is served
        code, text = _verify(root, limit=limit)
        if node.exists():
            break
    assert code == 1 and "a screen never let go, and nothing was reported within" in text, text
    assert gone(json.loads(node.read_text(encoding="utf-8"))["pid"])
    assert list(scratch.iterdir()) == []


@pytest.mark.parametrize("sent", [signal.SIGINT, signal.SIGTERM])
def test_the_end_of_terp_verify_ends_the_app_and_vitest(tmp_path, node, sent):
    part("frontend_screens")
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    root = _frontend(figures(tmp_path / "project"))
    verify = subprocess.Popen(
        [sys.executable, "-P", "-c", "from terp.cli import main; main()", "verify", "--profile", "full", "--only",
         "frontend-screens"],
        cwd=root, env={**os.environ, "TMPDIR": str(scratch), "FAKE_SLEEP": "600"}, stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    until = time.monotonic() + 90
    while not (node.exists() and node.read_text(encoding="utf-8")) and time.monotonic() < until:
        time.sleep(0.05)
    seen = json.loads(node.read_text(encoding="utf-8"))
    app = next(iter(scratch.glob("*/report.json.pid"))).read_text(encoding="utf-8")
    verify.send_signal(sent)
    try:
        verify.wait(30)
    finally:
        with contextlib.suppress(ProcessLookupError):
            verify.kill()
    try:
        assert gone(seen["pid"]), "vitest goes on without the check"
        assert gone(int(app))
    finally:
        for left in (seen["pid"], int(app)):
            with contextlib.suppress(ProcessLookupError):
                os.kill(left, signal.SIGKILL)
    # Nobody is left to remove the folder after the second.
    assert sent == signal.SIGTERM or list(scratch.iterdir()) == []
