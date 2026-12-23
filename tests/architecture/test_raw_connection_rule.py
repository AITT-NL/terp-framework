"""``no_raw_connection_access`` refuses each way a module can take the engine.

Calls of a session's ``get_bind`` and ``connection`` are in ``test_arch_harness.py``. Here are
the ways without such a call: the engine a session keeps, and the framework's own functions
that return it. With each, what is not such a reach, and a check that the refused names are
the names the framework has.
"""

from __future__ import annotations

import ast
import pathlib

import pytest
from sqlalchemy import create_engine
from sqlmodel import Session

from terp.arch import RootKind, ScanRoot, check_app, check_no_raw_connection_access
from terp.arch._ast import iter_python_files, parse
from terp.arch.rules.connections import ENGINE_FUNCTIONS
from terp.cli import _engine as cli_engine_module

_BACKEND = pathlib.Path(__file__).resolve().parents[2] / "packages" / "backend"
_ENGINE_MODULE = "terp.core._internal.engine"


def _module(tmp_path: pathlib.Path, source: str) -> pathlib.Path:
    app = tmp_path / "app"
    (app / "modules" / "notes").mkdir(parents=True)
    (app / "modules" / "notes" / "service.py").write_text(source, encoding="utf-8")
    return app


@pytest.mark.parametrize(
    ("source", "name"),
    [
        ("def purge(session):\n    session.bind.begin()\n", "bind"),
        ("def purge(ctx):\n    ctx.session.bind.begin()\n", "bind"),
        ("def purge(self):\n    run(self._session.bind)\n", "bind"),
        ("def purge(s: SessionDep):\n    s.bind.begin()\n", "bind"),
        ("async def purge(*, s: Session):\n    s.bind.begin()\n", "bind"),
        ("def purge(s: Annotated[Session, Depends(get_session)]):\n    s.bind.begin()\n", "bind"),
        ("def purge(s: Session | None = None):\n    s.bind.begin()\n", "bind"),
        ("def purge(s: AsyncSession):\n    s.bind.begin()\n", "bind"),
        ("def purge(session: 'Session'):\n    session.bind.begin()\n", "bind"),
        ("def purge(s: SessionDep):\n    def run(s=s.bind): s.begin()\n", "bind"),
        ("def purge(session):\n    getattr(session, 'bi' + 'nd').begin()\n", "bind"),
        ("def purge(session):\n    getattr(session, 'get_bind')().begin()\n", "get_bind"),
        ("def purge(source):\n    engine_of = source.get_bind\n", "get_bind"),
    ],
)
def test_the_engine_a_session_keeps_is_refused(
    tmp_path: pathlib.Path, source: str, name: str
) -> None:
    (finding,) = check_no_raw_connection_access(_module(tmp_path, source))
    assert finding.rule == "no_raw_connection_access"
    assert finding.line == 2
    assert f"reads {name!r} of a session" in finding.message
    assert "persist through BaseService instead" in finding.message


@pytest.mark.parametrize(
    "source",
    [
        "logger.bind(order=1).info('sent')\nserver.bind(address)\n",
        "log_of = logger.bind\ngetattr(logger, 'bind')(order=1)\n",
        "def sign_in(session):\n    session.bind('cn=reader', secret)\n",
        "def one(s: SessionDep): ...\ndef other(s):\n    s.bind.address\n",
        "def sign_in(session: LdapSession):\n    run(session.bind, 'cn=reader')\n",
        "def one(s: SessionDep, sockets):\n    return sorted(sockets, key=lambda s: s.bind)\n",
        "def one(s: SessionDep):\n    def address_of(s: Socket): return s.bind\n",
        "def read(session, name):\n    getattr(session, 'info')\n    getattr(session, name)\n",
    ],
)
def test_a_bind_that_is_no_session_s_engine_passes(tmp_path: pathlib.Path, source: str) -> None:
    assert check_no_raw_connection_access(_module(tmp_path, source)) == []


def test_a_session_s_bind_is_the_engine_the_rule_refuses() -> None:
    """The rule reads the names off the source, so it holds only while SQLAlchemy keeps them."""
    engine = create_engine("sqlite://")
    with Session(engine) as session:
        assert session.bind is session.get_bind() is engine
    assert not callable(engine)


@pytest.mark.parametrize(
    ("source", "name"),
    [
        ("from terp.core.db import get_engine\n", "get_engine"),
        ("from terp.core.db import SessionDep, get_engine as engine_of\n", "get_engine"),
        ("from terp.core.app import get_engine\n", "get_engine"),
        ("from terp.core.db import maintenance_engine\n", "maintenance_engine"),
        ("from terp.core.db import _isolated_test_database\n", "_isolated_test_database"),
        ("from terp.cli._engine import cli_session\n", "cli_session"),
        ("import terp.core.db\nterp.core.db.get_engine().begin()\n", "get_engine"),
        ("from terp.core import db as kernel\nkernel.get_engine().begin()\n", "get_engine"),
        ("from terp.core import db\nkernel = db\nrun(kernel.get_engine)\n", "get_engine"),
        ("from terp.core import db\ngetattr(db, 'get_' + 'engine')()\n", "get_engine"),
        ("from terp.core import db\nvars(db)['get_engine']()\n", "get_engine"),
        ("import sys\nsys.modules['terp.core.db'].get_engine()\n", "get_engine"),
        (
            "import importlib\nimportlib.import_module('terp.core.db').get_engine()\n",
            "get_engine",
        ),
        ("import pkgutil\npkgutil.resolve_name('terp.core.db:get_engine')\n", "get_engine"),
    ],
)
def test_an_engine_taken_from_the_framework_is_refused(
    tmp_path: pathlib.Path, source: str, name: str
) -> None:
    (finding,) = check_no_raw_connection_access(_module(tmp_path, source))
    assert finding.rule == "no_raw_connection_access"
    assert finding.line == len(source.splitlines())
    assert f"reaches {name!r}" in finding.message
    assert "persist through BaseService instead" in finding.message


@pytest.mark.parametrize(
    "source",
    [
        "from app.modules.pricing.engine import get_engine\nget_engine().price(1)\n",
        "from .engine import get_engine\nget_engine().price(1)\n",
        "from app.modules.pricing import engine\nengine.get_engine().price(1)\n",
        "def quote(db):\n    return db.get_engine()\n",
        "from terp.core import SessionDep, get_session\n",
        "LABEL = 'get_engine'\nHELP = 'call terp.core.db.get_engine to see the pool'\n",
        "from terp.core import settings\nsettings['get_engine']\n",
    ],
)
def test_what_is_no_reach_for_the_framework_s_engine_passes(
    tmp_path: pathlib.Path, source: str
) -> None:
    assert check_no_raw_connection_access(_module(tmp_path, source)) == []


@pytest.mark.parametrize(
    "source",
    [
        "from terp.core._internal.engine import get_engine\n",
        "import terp.core\nterp.core._internal.engine.get_engine()\n",
        "import pkgutil\npkgutil.resolve_name('terp.core._internal.engine:get_engine')\n",
    ],
)
def test_a_reach_through_the_internal_namespace_is_reported_once(
    tmp_path: pathlib.Path, source: str
) -> None:
    """``no_internal_imports`` refuses it already, and one marker should answer one reach."""
    app = _module(tmp_path, source)
    reported = [
        finding.rule
        for finding in check_app(app)
        if finding.rule in ("no_internal_imports", "no_raw_connection_access")
    ]
    assert reported == ["no_internal_imports"]


def test_a_marker_with_a_reason_answers_the_reach(tmp_path: pathlib.Path) -> None:
    app = _module(
        tmp_path,
        "from terp.core.db import maintenance_engine"
        "  # arch-allow-no-raw-connection-access: creates the reporting database\n",
    )
    assert "no_raw_connection_access" not in {finding.rule for finding in check_app(app)}


def test_only_the_owner_of_the_engine_is_let_through(tmp_path: pathlib.Path) -> None:
    """The framework's scan of its kernel and command line says so on the root, never by a
    package name, since an app names its own directories."""
    app = _module(tmp_path, "from terp.core.db import get_engine\nsession.get_bind()\n")

    def lines(root: ScanRoot) -> list[int]:
        return [
            finding.line for finding in check_app(root) if finding.rule == "no_raw_connection_access"
        ]

    assert lines(ScanRoot(app)) == [1, 2]
    assert lines(ScanRoot(app, package="terp.core")) == [1, 2]
    assert lines(ScanRoot(app, owns_engine=True)) == [2]
    assert lines(ScanRoot(app, kind=RootKind.COMPANION)) == []


def test_every_engine_function_the_framework_hands_out_is_refused() -> None:
    """A module's imports are attributes of it, so whatever a module outside ``_internal``
    imports from the engine module can be taken from there. A new one joins the rule."""
    handed_out = set(cli_engine_module.__all__)
    for path in iter_python_files(_BACKEND, skip_dirs=frozenset({".venv", "tests", "corpus"})):
        if "_internal" in path.parts:
            continue
        for node in ast.walk(parse(path)):
            if isinstance(node, ast.ImportFrom) and node.module == _ENGINE_MODULE:
                handed_out.update(alias.name for alias in node.names)
    assert "get_engine" in handed_out, "the scan no longer sees the kernel's own import"
    assert handed_out <= ENGINE_FUNCTIONS, sorted(handed_out - ENGINE_FUNCTIONS)
