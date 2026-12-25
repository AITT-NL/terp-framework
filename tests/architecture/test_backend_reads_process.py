"""An app that ``backend-reads`` cannot ask, and a process that does not end (ADR 0257)."""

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
import types

import pytest

from tests.architecture.backend_reads_apps import entry, figures, part, reads, write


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


def test_a_disk_without_room_is_no_fault_of_the_apps_migrations(tmp_path):
    """The database itself refuses to grow, as it does on a full disk."""
    versions = "app/modules/figures/migrations/versions/figures0001_create.py"
    root = figures(tmp_path)
    text = (root / versions).read_text(encoding="utf-8")
    write(root, {versions: text.replace("def upgrade():", "def upgrade():\n    op.execute('PRAGMA max_page_count = 1')")})
    code, output = reads(root)
    assert code == 0 and output.startswith("note: no read was opened: this machine has no room left: "), output
    assert "the app's migrations failed" in output and "database or disk is full" in output, output


def test_an_app_that_refuses_the_administrator_is_not_red(tmp_path):
    root = figures(tmp_path)
    main = (root / "app/main.py").read_text(encoding="utf-8")
    write(root, {"app/main.py": main + '''
from sqlalchemy import event

from terp.capabilities.identity.models import User


@event.listens_for(User, "before_insert")
def only_our_own(_mapper, _connection, user):
    raise ValueError("An account has an address of ourselves.example.")
'''})
    code, output = reads(root)
    assert code == 0 and output.startswith("note: no read was opened: ValueError: An account has"), output


@pytest.mark.parametrize("instead", ["raise", "raise SystemExit('The settings could not be read.')"],
                         ids=["with the error", "by itself"])
def test_an_app_that_ends_because_it_reached_no_host_before_it_serves_is_not_red(tmp_path, instead):
    root = figures(tmp_path)
    write(root, {"control_plane/__init__.py": f'''
import socket

try:
    socket.create_connection(("settings.example.invalid", 443))
except OSError:
    {instead}
'''})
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
    """Its last words are what it printed, and not its log."""
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    root = figures(tmp_path / "project", '''
@router.get("/kills", response_model=Figure)
def kills():
    import logging

    logging.getLogger("app").error("a line of the log")
    print("the last words", flush=True)
    os._exit(7)
''')
    main = (root / "app/main.py").read_text(encoding="utf-8")
    write(root, {"app/main.py": f"{main}\nimport logging\n\nlogging.basicConfig(level='INFO', force=True)\n"})
    code, output = reads(root)
    assert code == 1, output
    assert "GET /api/v1/figures/kills: the app's process ended by itself (exit 7)" in output, output
    assert "the last words" in output and "ZeroDivisionError" in output, output
    assert "a line of the log" not in output, output
    assert list(scratch.iterdir()) == []


def test_a_read_that_holds_the_only_loop_is_red_and_the_others_are_still_reported(tmp_path):
    root = figures(tmp_path, HOLDING.format(how="async def"))
    started = time.monotonic()
    code, output = reads(root, answer=1)
    assert code == 1 and "ZeroDivisionError" in output, output
    said = entry(output, "GET /api/v1/figures/holds")
    assert "no answer within 1 seconds" in said and "app/modules/figures/module.py:" in said, output
    assert time.monotonic() - started < 60
    # Where only a library was at work, there is no line to name.
    assert part("backend_reads")._held_line('File "/usr/lib/python3/threading.py", line 7 in wait', root) == ""


def test_a_round_that_takes_too_long_says_where_it_stopped(tmp_path):
    root = figures(tmp_path, '''
@router.get("/slow", response_model=Figure)
async def slow():
    import asyncio

    await asyncio.sleep(600)
''')
    write(root, {"app/modules/figures/module.py": (root / "app/modules/figures/module.py").read_text(encoding="utf-8")
                 .replace("value=1 / 0", "value=1")})
    for limit in (12, 40, 110):  # a busy machine needs longer before the app is there to be asked
        code, output = reads(root, answer=300, limit=limit)
        if "could not be composed and migrated" not in output:
            break
    assert code == 0 and output.startswith("note: "), output
    assert f"every operation after GET /api/v1/figures/slow: {limit} seconds were over" in output, output


def test_an_app_that_never_finishes_composing_is_red(tmp_path):
    root = figures(tmp_path)
    write(root, {"control_plane/__init__.py": "import time\n\ntime.sleep(600)\n"})
    code, output = reads(root, limit=3)
    assert "the app could not be composed and migrated within 3 seconds" in output, output
    # Nothing was judged, so nothing of the app is called wrong: the code of a run out of time.
    assert code == 124 and "fail whoever asks" not in output, output


def test_terp_verify_is_red_for_an_app_that_never_finishes_composing(tmp_path, monkeypatch, capsys):
    from terp.cli import backend_reads
    from terp.cli.verify import run_verify_command

    root = figures(tmp_path)
    write(root, {"control_plane/__init__.py": "import time\n\ntime.sleep(600)\n"})
    monkeypatch.setitem(backend_reads.verify_backend_reads.__kwdefaults__, "limit", 3)
    assert run_verify_command(profile="quick", root=str(root), only=["backend-reads"], fmt="json") == 1
    said = capsys.readouterr()
    (record,) = json.loads(said.out)["checks"]
    assert (record["ok"], record["applicable"], record["exit_code"]) == (False, True, 124), record
    assert "verify: backend-reads FAILED (exit 124)\n" in said.err


@pytest.mark.parametrize(("found", "ended"), [
    ({"asking": "GET /api/v1/figures/slow"}, "the app's process ended by itself (exit 7)"),
    ({"red": [{"operation": "GET /api/v1/figures/fails", "when": "with nothing saved", "error": "500", "line": ""}]}, ""),
    ({"stopped": {"step": "composing the app", "error": "KeyError", "line": "", "excused": ""}}, ""),
    ({}, "the app's process ended by itself (exit 7)"),
])
def test_what_the_check_did_judge_keeps_its_red(found, ended):
    assert part("backend_reads").judge(found, ended, 3)[0] == 1


def _gone(process: int, within: float) -> bool:
    """Whether *process* ends within so many seconds."""
    until = time.monotonic() + within
    while time.monotonic() < until:
        try:
            os.kill(process, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


def _process(file: pathlib.Path) -> int:
    """The process number that a program of the test wrote to *file*, once it is there."""
    until = time.monotonic() + 60
    while time.monotonic() < until:
        if file.is_file() and (number := file.read_text(encoding="utf-8")):
            return int(number)
        time.sleep(0.05)
    raise AssertionError(f"nothing wrote {file.name}")


HOLDING = '''
@router.get("/holds", response_model=Figure)
{how} holds():
    while True:
        time.sleep(0.01)
'''


def test_what_the_app_leaves_running_ends_with_the_check(tmp_path):
    """A read that holds its thread, a thread of the app's own, and a program it started. None of
    them takes the whole round's time, nor its result."""
    left = tmp_path / "left.pid"
    root = figures(tmp_path / "project", HOLDING.format(how="def"))
    control_plane = (root / "control_plane/__init__.py").read_text(encoding="utf-8")
    write(root, {"control_plane/__init__.py": f'''
import pathlib
import subprocess
import threading
import time

threading.Thread(target=time.sleep, args=(600,)).start()
pathlib.Path({str(left)!r}).write_text(str(subprocess.Popen(["sleep", "600"]).pid))
{control_plane}'''})
    started = time.monotonic()
    code, output = reads(root, answer=1)
    assert code == 1 and output.startswith("2 operation(s) of the app fail"), output
    assert "no answer within 1 seconds" in entry(output, "GET /api/v1/figures/holds"), output
    assert "ZeroDivisionError" in entry(output, "GET /api/v1/figures/fails"), output
    assert time.monotonic() - started < 60
    program = _process(left)
    if not (ended := _gone(program, 5)):
        os.kill(program, signal.SIGKILL)
    assert ended, "the program the app started outlives the check"


def test_an_interrupt_of_terp_verify_ends_the_apps_process(tmp_path):
    """Ctrl+C reaches ``terp verify`` alone: the app's process has a session of its own."""
    file, scratch = tmp_path / "app.pid", tmp_path / "scratch"
    root = figures(tmp_path / "project")
    write(root, {"control_plane/__init__.py": f"""
import os
import pathlib
import time

pathlib.Path({str(file)!r}).write_text(str(os.getpid()))
time.sleep(600)
"""})
    scratch.mkdir()
    verify = subprocess.Popen(
        [sys.executable, "-P", "-c", "from terp.cli import main; main()", "verify", "--only", "backend-reads"],
        cwd=root, env={**os.environ, "TMPDIR": str(scratch)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    app = _process(file)
    own_session = os.getsid(app) == app
    verify.send_signal(signal.SIGINT)
    verify.wait(20)
    assert _gone(app, 5), "the app's process goes on after an interrupt"
    assert list(scratch.iterdir()) == []
    assert own_session, "an interrupt at the keyboard ends the app before the check can say so"


def test_the_apps_process_ends_by_itself_when_nobody_waits_for_it(tmp_path):
    """As when ``terp verify`` was killed: while the app is composed, and while it answers a read
    that has much longer than the round has left."""
    child = part("backend_reads")._CHILD
    running = {}
    for name in ("composing", "answering"):
        root = figures(tmp_path / name, "" if name == "composing" else HOLDING.format(how="async def"))
        if name == "composing":
            write(root, {"control_plane/__init__.py": "import time\n\ntime.sleep(600)\n"})
        scratch = tmp_path / f"{name}-scratch"
        scratch.mkdir()
        environment = {**os.environ, "ENVIRONMENT": "local", "DB_SCHEMA_LAYOUT": "flat", "DATABASE_URL": f"sqlite:///{scratch}/reads.db"}
        running[name] = subprocess.Popen(
            [sys.executable, "-P", "-c", child, str(scratch / "report.json"), "300", "8"], cwd=root, env=environment,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
        )
    outlived = []
    until = time.monotonic() + 60
    for name, process in running.items():
        try:
            process.wait(until - time.monotonic())
        except subprocess.TimeoutExpired:
            outlived.append(name)
            process.kill()
    assert outlived == []


def test_a_process_that_is_ready_ends_though_a_thread_of_the_app_goes_on(tmp_path):
    """Soon, and not only when a read's time or the round's is over."""
    ready = """
import pathlib, sys, threading, time
from terp.cli.backend_reads_child import Report
report = Report(pathlib.Path(sys.argv[1]), 300, 300)
report.ask("GET /last")
threading.Thread(target=time.sleep, args=(600,)).start()
report.finish()
"""
    process = subprocess.Popen([sys.executable, "-P", "-c", ready, str(tmp_path / "report.json")], stderr=subprocess.DEVNULL)
    try:
        process.wait(60)
    finally:
        process.kill()
    assert '"done": true' in (tmp_path / "report.json").read_text(encoding="utf-8")


def test_a_read_has_twenty_seconds_and_the_round_two_minutes():
    limits = part("backend_reads").verify_backend_reads.__kwdefaults__
    assert limits == {"answer": 20, "limit": 120}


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
