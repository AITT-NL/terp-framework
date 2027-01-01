"""An exact name query starts from a supported scaffold and stays on the scoped service."""

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from terp.cli import exact_filter, main, scaffold
from terp.cli.profiles import PROFILES
from terp.cli.scaffold import new_module
from terp.cli.scaffold_frontend import frontend_files
from terp.core.decisions import DecisionLevel
from tests.architecture.module_shape_fixtures import (
    LIST,
    as_release_054,
    assert_list_of_release_054,
    assert_only_added,
    assert_registry_kept,
    control_plane,
    list_as_release_054,
    list_before_initials,
    other_shape,
    registered_app,
)


def run(*args, expected=0):
    result = subprocess.run(
        args, text=True, capture_output=True, timeout=90, check=False
    )
    assert result.returncode == expected, result.stdout + result.stderr
    return result.stdout


def project(profile="tenant-private", registered=False):
    run("git", "init", "-q", "-b", "main")
    Path("app/modules").mkdir(parents=True)
    Path("app/__init__.py").touch()
    Path("app/modules/__init__.py").touch()
    Path("frontend/src/modules").mkdir(parents=True)
    Path(".gitignore").write_text(
        "__pycache__/\n*.db\n.venv/\n.pytest_cache/\n.ruff_cache/\nnode_modules/\n"
        "openapi.json\nfrontend/src/api/\ndist/\nvar/\n"
    )
    if registered:
        control_plane()
    new_module("tickets", profile=profile)
    assert Path("control_plane/modules/tickets.py").exists() == registered


def commit():
    run("git", "add", ".")
    run(
        "git",
        "-c",
        "user.name=Test",
        "-c",
        "user.email=t@example.invalid",
        "commit",
        "-qm",
        "Synthetic list",
    )


def proposal(apply=None):
    return exact_filter.propose(
        SimpleNamespace(module="tickets", field="name", apply=apply)
    )


def assert_editor_test_kept():
    """A replaced list test still carries the scaffold's test of its editor hook."""
    stock = frontend_files("tickets", "Tickets", "Ticket")["TicketsList.test.tsx"]
    start = stock.index('it("keeps a dirty draft pinned during refresh"')
    block = stock[start : stock.index('describe("TicketsList"')].strip()
    applied = Path("frontend/src/modules/tickets/TicketsList.test.tsx").read_text()
    assert block in applied, "the editor hook lost its test"
    assert 'import { useTicketsEditor } from "./useTicketsEditor";' in applied


@pytest.mark.parametrize("registered", [False, True], ids=["plain", "registered"])
@pytest.mark.parametrize("profile", sorted(PROFILES))
def test_preserves_each_access_profile_and_only_changes_reviewed_files(
    tmp_path, monkeypatch, profile, registered
):
    monkeypatch.chdir(tmp_path)
    project(profile, registered)
    commit()
    preview = proposal()
    assert preview["status"] == "preview"
    assert preview["inputs"]["comparison"] == "exact"
    assert not run("git", "status", "--porcelain")
    assert set(preview["paths"]) == {
        "app/modules/tickets/router.py",
        "app/modules/tickets/service.py",
        "frontend/src/modules/tickets/TicketsList.tsx",
        "frontend/src/modules/tickets/TicketsList.test.tsx",
    }
    assert proposal(preview["revision"])["status"] == "applied"
    assert run("git", "diff", "--name-only").splitlines() == sorted(preview["paths"])
    assert_editor_test_kept()
    assert_registry_kept("tickets", registered)
    asked = ' action="admin"' if profile == "role-gated" else ""
    assert f'<ResourceList module="tickets"{asked} resource={{resource}} ' in LIST.read_text()
    assert proposal()["diff"] == ""
    with pytest.raises(ValueError, match="stale"):
        proposal(preview["revision"])


@pytest.mark.parametrize("level", ["declaration-first", "selective"])
def test_a_module_of_an_earlier_release_keeps_its_comments(tmp_path, monkeypatch, level):
    """0.54.0 wrote other comments about rules. Its modules take the filter, and no new comment with it."""
    monkeypatch.chdir(tmp_path)
    Path("pyproject.toml").write_text(f'[tool.terp]\ndecisions = "{level}"\n')
    project()
    as_release_054("tickets", "models.py", "service.py", "module.py", level=level)
    list_as_release_054()
    commit()
    service = Path("app/modules/tickets/service.py")
    before = service.read_text()
    assert proposal(proposal()["revision"])["status"] == "applied"
    assert proposal()["status"] == "unchanged"
    assert run("git", "diff", "--name-only", "app").splitlines() == [
        "app/modules/tickets/router.py",
        "app/modules/tickets/service.py",
    ]
    assert_only_added(
        before.replace("import TenantScopedService", "import TenantScopedService\nfrom terp.core import FilterField"),
        service.read_text(),
        '    filterable = (FilterField("name", Ticket.name),)',
    )
    assert_list_of_release_054("exact-filter")


def test_a_code_only_module_of_an_earlier_release_keeps_its_list(tmp_path, monkeypatch):
    """Its table says the same in both releases. Its manifest, its service and its list do not."""
    monkeypatch.chdir(tmp_path)
    Path("pyproject.toml").write_text('[tool.terp]\ndecisions = "code-only"\n')
    project()
    as_release_054("tickets", "module.py", "service.py", level="code-only")
    list_as_release_054()
    commit()
    assert proposal(proposal()["revision"])["status"] == "applied"
    assert_list_of_release_054("exact-filter")
    assert proposal()["status"] == "unchanged"


@pytest.mark.parametrize("backend", ["today", "0.54.0"])
def test_a_list_of_another_release_than_its_backend_is_refused(tmp_path, monkeypatch, backend):
    monkeypatch.chdir(tmp_path)
    project()
    if backend == "today":
        list_as_release_054()
    else:
        as_release_054("tickets", "models.py", "service.py", "module.py")
    commit()
    with pytest.raises(ValueError, match="custom"):
        proposal()
    assert not run("git", "status", "--porcelain")


@pytest.mark.parametrize(
    "level,file",
    [
        ("declaration-first", "models.py"),
        ("declaration-first", "service.py"),
        ("declaration-first", "module.py"),
        ("selective", "models.py"),
        ("selective", "service.py"),
    ],
)
def test_one_file_with_the_comments_of_another_release_is_refused(tmp_path, monkeypatch, level, file):
    monkeypatch.chdir(tmp_path)
    Path("pyproject.toml").write_text(f'[tool.terp]\ndecisions = "{level}"\n')
    project()
    as_release_054("tickets", file, level=level)
    commit()
    with pytest.raises(ValueError, match="custom"):
        proposal()
    assert not run("git", "status", "--porcelain")


@pytest.mark.parametrize("level", ["selective", "code-only"])
def test_a_module_of_another_decision_level_is_recognised(tmp_path, monkeypatch, level):
    monkeypatch.chdir(tmp_path)
    Path("pyproject.toml").write_text(f'[tool.terp]\ndecisions = "{level}"\n')
    project()
    commit()
    preview = proposal()
    assert proposal(preview["revision"])["status"] == "applied"
    assert proposal()["diff"] == ""
    # A table of one level with the manifest the scaffold writes for another is no scaffold's.
    # Code-only files with a selective manifest would be: that is what 0.54.0 wrote as selective.
    other = {"selective": DecisionLevel.CODE_ONLY, "code-only": DecisionLevel.DECLARATION_FIRST}[level]
    Path("app/modules/tickets/module.py").write_text(
        scaffold._module_py("tickets", "app", PROFILES["tenant-private"], other)
    )
    with pytest.raises(ValueError, match="custom"):
        proposal()


@pytest.mark.parametrize("registered", [False, True], ids=["plain", "registered"])
@pytest.mark.parametrize("file", ["router.py", "models.py", "module.py"])
def test_one_file_of_the_other_stock_shape_is_refused(
    tmp_path, monkeypatch, file, registered
):
    monkeypatch.chdir(tmp_path)
    project(registered=registered)
    commit()
    path = Path("app/modules/tickets", file)
    path.write_text(other_shape(file, registered, "tickets", "tenant-private"))
    with pytest.raises(ValueError, match="custom"):
        proposal()


@pytest.mark.parametrize(
    "file,old,new",
    [
        ("router.py", "@operation(registry.TICKETS_DELETE)\n", ""),
        (
            "router.py",
            "import tickets as registry",
            "import tickets as registry, other",
        ),
        ("models.py", '"tickets__ticket"', '"tickets__tickets"'),
        ("module.py", 'migration_label="tickets"', 'migration_label="ticket"'),
    ],
)
def test_a_registered_module_with_one_hand_edit_is_refused(
    tmp_path, monkeypatch, file, old, new
):
    monkeypatch.chdir(tmp_path)
    project(registered=True)
    commit()
    path = Path("app/modules/tickets", file)
    source = path.read_text()
    assert source.count(old) == 1
    path.write_text(source.replace(old, new))
    with pytest.raises(ValueError, match="custom"):
        proposal()


def test_a_name_too_long_for_a_registered_table_is_still_recognised(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    project()
    # Registered, its table would pass PostgreSQL's 63 bytes. The scaffold writes it plain.
    # Not the first profile, so recognition tries the registered shape before a match.
    name = "t" * 40
    new_module(name, profile="tenant-private")
    commit()
    args = SimpleNamespace(module=name, field="name", apply=None)
    assert exact_filter.propose(args)["status"] == "preview"


def test_cli_refuses_unreviewed_or_partial_changes(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    project()
    commit()
    args = ["rules", "exact-filter", "tickets", "--field", "name"]
    capsys.readouterr()
    main(args)
    preview = json.loads(capsys.readouterr().out)
    Path("README.md").write_text("Workspace changed\n")
    with pytest.raises(SystemExit) as exc:
        main([*args, "--apply", preview["revision"]])
    assert (
        exc.value.code == 2 and json.loads(capsys.readouterr().err)["error"] == "stale"
    )
    assert not run("git", "diff")
    for path in [
        *preview["paths"],
        "app/modules/tickets/models.py",
        "app/modules/tickets/module.py",
        "frontend/src/modules/tickets/module.tsx",
    ]:
        source = Path(path).read_text()
        Path(path).write_text(source + "\n")
        with pytest.raises(ValueError, match="custom"):
            proposal()
        Path(path).write_text(source)
    with pytest.raises(SystemExit):
        main([*args[:-1], "notes"])
    with pytest.raises(SystemExit):
        main([*args[:2], "../tickets", *args[3:]])
    assert not run("git", "diff")


@pytest.mark.parametrize("language,target", [("en", "nl"), ("nl", "en"), ("en", None)])
def test_exact_name_translations_and_unsupported_locale(
    tmp_path, monkeypatch, language, target
):
    monkeypatch.chdir(tmp_path)
    project()
    path = Path("frontend/i18n.json")
    locales = {language: {"label": language}}
    if target:
        locales[target] = {"messages": {"tickets.title": "Tickets"}}
    path.write_text(json.dumps({"sourceLocale": language, "locales": locales}) + "\n")
    commit()
    preview = proposal()
    assert ("Exact name" if language == "en" else "Exacte naam") in preview["diff"]
    proposal(preview["revision"])
    assert proposal()["status"] == "unchanged"
    if target:
        messages = json.loads(path.read_text())["locales"][target]["messages"]
        assert messages["tickets.title"] == "Tickets"
        assert messages["tickets.exactName.label"] == (
            "Exact name" if target == "en" else "Exacte naam"
        )
    path.write_text('{"sourceLocale":"de","locales":{"de":{}}}\n')
    with pytest.raises(ValueError, match="locale"):
        proposal()


def test_missing_title_and_duplicate_translations_fail_without_edits(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    project()
    path = Path("frontend/i18n.json")
    path.write_text('{"sourceLocale":"nl","locales":{"nl":{},"en":{"messages":{}}}}\n')
    commit()
    with pytest.raises(ValueError, match="title"):
        proposal()
    assert not run("git", "status", "--porcelain")
    path.write_text(
        '{"sourceLocale":"nl","locales":{"nl":{},"en":{"messages":{"tickets.title":"A","tickets.title":"B"}}}}\n'
    )
    with pytest.raises(ValueError, match="locale"):
        proposal()
    assert "FilterField" not in Path("app/modules/tickets/service.py").read_text()


def test_only_offer_a_registered_list_and_keep_its_local_title(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    project()
    commit()
    directory = Path("frontend/src/modules/tickets")
    routes = directory / "module.tsx"
    original = routes.read_text()
    routes.write_text(original.replace("views = { TicketsList }", "views = {}"))
    with pytest.raises(ValueError, match="custom"):
        proposal()
    routes.write_text(original)
    title = directory / "title.ts"
    source = title.read_text().replace('"Tickets"', '"Support"')
    title.write_text(source.replace("tickets.title", "other.title"))
    with pytest.raises(ValueError, match="title"):
        proposal()
    title.write_text(source)
    assert proposal(proposal()["revision"])["status"] == "applied"
    assert title.read_text() == source


def test_model_name_cannot_shadow_the_filter_constructor(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    project()
    new_module("filter_fields", profile="shared")
    commit()
    args = SimpleNamespace(module="filter_fields", field="name", apply=None)
    args.apply = exact_filter.propose(args)["revision"]
    assert exact_filter.propose(args)["status"] == "applied"
    run(
        sys.executable,
        "-c",
        "from app.modules.filter_fields.service import FilterFieldService; "
        "from terp.core import FilterField; "
        "assert isinstance(FilterFieldService.filterable[0], FilterField)",
    )


# Written independently of the renderer. The fixture starts red before preview.
HTTP_TEST = """import uuid
from fastapi.testclient import TestClient
from starlette.middleware import Middleware
from terp.capabilities.tenancy import TenantMiddleware
from terp.core import Principal, Roles, create_app
from app.modules.tickets.models import Ticket
from app.modules.tickets.module import module


def test_exact(terp_module_db):
    terp_module_db(Ticket)
    home = tenant = uuid.uuid4()
    author = caller = Principal(id=uuid.uuid4(), role=Roles.EDITOR)
    client = TestClient(create_app(
        [module], principal_provider=lambda: caller,
        middleware=[Middleware(TenantMiddleware, resolve_tenant=lambda request: tenant)],
    ))
    url = "/api/v1/tickets/"

    def add(name):
        response = client.post(url, json={"name": name})
        assert response.status_code == 201
        return response.json()["id"]

    def page(**params):
        response = client.get(url, params=params)
        assert response.status_code == 200
        return response.json()

    names = ["Kit", "kit", "Kitten", "Kit", "Kit", "K it", "a_b%", "azb9", "x", "x" * 200]
    ids = [add(name) for name in names]
    assert page()["total"] == len(names)
    matches = page(name="Kit", skip=1, limit=1)
    assert matches["total"] == 3, "must filter before counting"
    assert len(matches["items"]) == 1 and matches["items"][0]["name"] == "Kit"
    pages = [page(name="Kit", skip=n, limit=1)["items"][0]["id"] for n in range(3)]
    assert set(pages) == {ids[0], ids[3], ids[4]}
    assert page(name="Kit", skip=3, limit=1)["items"] == []
    for value in (" Kit", "Kit ", "missing", " "):
        assert page(name=value)["total"] == 0, "spaces are literal"
    for value in ("kit", "a_b%", "x", "x"*200):
        assert page(name=value)["total"] == 1
        assert page(name=value)["items"][0]["name"] == value
    for value in ("", "x"*201):
        assert client.get(url, params={"name":value}).status_code == 422
    params = client.get("/openapi.json").json()["paths"][url]["get"]["parameters"]
    field, = [p for p in params if p["name"] == "name"]
    assert field["in"] == "query" and not field["required"]
    spec = field["schema"]
    text, = [v for v in spec.get("anyOf", [spec]) if v["type"] == "string"]
    assert (text["minLength"], text["maxLength"]) == (1, 200)
    tenant = uuid.uuid4()
    assert page(name="Kit")["total"] == 0
    away = add("Kit")
    assert page(name="Kit")["total"] == 1
    tenant = home
    caller = Principal(id=uuid.uuid4(), role=Roles.VIEWER)
    visible = page(name="Kit")
    assert visible["total"] == (0 if hasattr(Ticket, "owner_id") else 3)
    assert away not in [row["id"] for row in visible["items"]]
    assert client.post(url, json={"name":"Kit"}).status_code == 403
    caller = author
    assert page(name="Kit")["total"] == 3
"""


@pytest.mark.parametrize(
    "profile,registered",
    [("tenant-private", False), ("tenant-owner", False), ("tenant-private", True)],
)
def test_scoped_http_contract_and_failing_controls(
    tmp_path, monkeypatch, profile, registered
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    project(profile, registered)
    test = registered_app(HTTP_TEST, "tickets") if registered else HTTP_TEST
    Path("test_exact.py").write_text(test)
    commit()
    check = (sys.executable, "-m", "pytest", "-q", "--tb=short", "test_exact.py")
    assert "must filter before counting" in run(*check, expected=1)
    proposal(proposal()["revision"])
    assert "1 passed" in run(*check)
    route = Path("app/modules/tickets/router.py")
    good = route.read_text()
    for before, after in [
        ('{"name": name}', '{"name": name.strip() if name else None}'),
        ("min_length=1", "min_length=2"),
    ]:
        route.write_text(good.replace(before, after))
        assert "1 failed" in run(*check, expected=1)


@pytest.mark.parametrize("profile", sorted(PROFILES))
def test_sorting_only_touches_the_service_after_an_exact_filter(
    tmp_path, monkeypatch, profile
):
    monkeypatch.chdir(tmp_path)
    project(profile)
    commit()
    proposal(proposal()["revision"])
    commit()
    args = SimpleNamespace(module="tickets", field="name", sort_name="desc", apply=None)
    preview = exact_filter.propose(args)
    assert preview["paths"] == ["app/modules/tickets/service.py"]
    assert preview["inputs"]["sort_name"] == "desc"
    assert not run("git", "status", "--porcelain")
    args.apply = preview["revision"]
    args.sort_name = "asc"
    with pytest.raises(ValueError, match="stale"):
        exact_filter.propose(args)
    assert not run("git", "status", "--porcelain")
    args.sort_name = "desc"
    exact_filter.propose(args)
    assert proposal()["status"] == "unchanged"
    args.sort_name = "default"
    args.apply = None
    args.apply = exact_filter.propose(args)["revision"]
    exact_filter.propose(args)
    assert not run("git", "status", "--porcelain")


SORT_HTTP = """import uuid
from fastapi.testclient import TestClient
from starlette.middleware import Middleware
from terp.capabilities.tenancy import TenantMiddleware
from terp.core import Principal, Roles, create_app
from app.modules.tickets.models import Ticket
from app.modules.tickets.module import module


def test_order(terp_module_db):
    terp_module_db(Ticket)
    home = tenant = uuid.uuid4()
    author = Principal(id=uuid.uuid4(), role=Roles.EDITOR)
    client = TestClient(create_app(
        [module], principal_provider=lambda: author,
        middleware=[Middleware(TenantMiddleware, resolve_tenant=lambda request: tenant)],
    ))
    url = "/api/v1/tickets/"
    names = ["B", "C", "A", "B"]
    ids = [client.post(url, json={"name": name}).json()["id"] for name in names]
    tenant = uuid.uuid4()
    assert client.post(url, json={"name": "A"}).status_code == 201
    tenant = home
    def page(offset, **params):
        reply = client.get(url, params={"skip": offset, "limit": 1, **params}).json()
        assert reply["total"] == (2 if params else 4)
        return reply["items"][0]["id"]
    assert [page(i) for i in range(4)] == [ids[i] for i in EXPECTED]
    assert [page(i, name="B") for i in range(2)] == [ids[0], ids[3]]
"""


def test_sort_direction_is_explicit_stable_and_scoped(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    project()
    commit()
    args = ["rules", "exact-filter", "tickets", "--field", "name", "--sort-name"]
    with pytest.raises(SystemExit):
        main([*args, "unknown"])
    for direction, expected in (
        ("asc", [2, 0, 3, 1]),
        ("desc", [1, 0, 3, 2]),
        ("default", [0, 1, 2, 3]),
    ):
        Path("test_sort.py").write_text(SORT_HTTP.replace("EXPECTED", repr(expected)))
        capsys.readouterr()
        main([*args, direction])
        preview = json.loads(capsys.readouterr().out)
        main([*args, direction, "--apply", preview["revision"]])
        assert json.loads(capsys.readouterr().out)["status"] == "applied"
        assert "1 passed" in run(
            sys.executable, "-m", "pytest", "-q", "--tb=short", "test_sort.py"
        )
    path = Path("app/modules/tickets/service.py")
    path.write_text(path.read_text() + "# custom\n")
    with pytest.raises(ValueError, match="custom"):
        proposal()


@pytest.mark.parametrize("labelled", [False, True])
def test_list_keeps_its_label_choice_across_edits(tmp_path, monkeypatch, labelled):
    monkeypatch.chdir(tmp_path)
    project()
    if not labelled:
        list_before_initials()
    commit()
    assert proposal(proposal()["revision"])["status"] == "applied"
    assert ("itemLabel=" in LIST.read_text()) is labelled
    assert proposal()["status"] == "unchanged"
    if labelled:
        LIST.write_text(LIST.read_text().replace("itemLabel={(item) => item.name}", "itemLabel={(item) => item.id}"))
        commit()
        with pytest.raises(ValueError, match="custom"):
            proposal()
