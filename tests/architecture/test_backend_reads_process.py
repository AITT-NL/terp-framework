"""An app that ``backend-reads`` cannot ask, and a process that does not end (ADR 0257)."""

from __future__ import annotations

import contextlib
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


def test_an_app_that_calls_out_before_it_serves_is_not_red(tmp_path):
    root = figures(tmp_path)
    write(root, {"control_plane/__init__.py": "import socket\n\nsocket.create_connection(('settings.example.invalid', 443))\n"})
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
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    root = figures(tmp_path / "project", '''
@router.get("/kills", response_model=Figure)
def kills():
    print("the last words", flush=True)
    os._exit(7)
''')
    code, output = reads(root)
    assert code == 1, output
    assert "GET /api/v1/figures/kills: the app's process ended by itself (exit 7)" in output, output
    assert "the last words" in output and "ZeroDivisionError" in output, output
    assert list(scratch.iterdir()) == []


@pytest.mark.parametrize("held", ["def", "async def"], ids=["its own thread", "the only loop"])
def test_a_read_that_holds_its_thread_is_red_and_the_others_are_still_reported(tmp_path, held):
    root = figures(tmp_path, f'''
@router.get("/holds", response_model=Figure)
{held} holds():
    while True:
        time.sleep(0.01)
''')
    started = time.monotonic()
    code, output = reads(root, answer=1)
    assert code == 1 and "GET /api/v1/figures/holds" in output, output
    assert "no answer within 1 seconds" in output and "ZeroDivisionError" in output, output
    assert held == "def" or "app/modules/figures/module.py:" in entry(output, "GET /api/v1/figures/holds"), output
    assert time.monotonic() - started < 60


def test_a_round_that_takes_too_long_says_where_it_stopped(tmp_path):
    root = figures(tmp_path, '''
@router.get("/slow", response_model=Figure)
async def slow():
    import asyncio

    await asyncio.sleep(600)
''')
    write(root, {"app/modules/figures/module.py": (root / "app/modules/figures/module.py").read_text(encoding="utf-8")
                 .replace("value=1 / 0", "value=1")})
    code, output = reads(root, answer=300, limit=12)
    assert code == 0 and output.startswith("note: "), output
    assert "every operation after GET /api/v1/figures/slow: 12 seconds were over" in output, output


def test_an_app_that_never_finishes_composing_is_red(tmp_path):
    root = figures(tmp_path)
    write(root, {"control_plane/__init__.py": "import time\n\ntime.sleep(600)\n"})
    code, output = reads(root, limit=3)
    assert code == 1 and "the app could not be composed and migrated within 3 seconds" in output, output


def test_a_process_that_finished_is_ended_though_the_app_keeps_it_alive(tmp_path):
    """A thread the app leaves behind does not take the whole round's time, nor its result."""
    root = figures(tmp_path)
    control_plane = (root / "control_plane/__init__.py").read_text(encoding="utf-8")
    write(root, {"control_plane/__init__.py": "import threading\nimport time\n\n"
                 f"threading.Thread(target=time.sleep, args=(600,)).start()\n{control_plane}"})
    started = time.monotonic()
    code, output = reads(root, answer=100)
    assert code == 1 and output.startswith("1 operation(s) of the app fail"), output
    assert time.monotonic() - started < 60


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
