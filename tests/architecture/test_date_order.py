"""Date proposals are scoped, reviewable and exercise the real module write paths."""

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from terp.cli import date_order, main
from terp.core.rules import example_content_hash
from tests.architecture.module_shape_fixtures import (
    as_release_054,
    assert_registry_kept,
    control_plane,
    other_shape,
    registered_app,
)


def command(*args, expected=0):
    result = subprocess.run(
        args, capture_output=True, text=True, timeout=90, check=False
    )
    assert result.returncode == expected, result.stdout + result.stderr
    return result.stdout


def cli(*args, expected=0):
    return command(
        sys.executable,
        "-c",
        "from terp.cli import main; main()",
        *args,
        expected=expected,
    )


def git(*args):
    return command("git", *args)


def inputs(**overrides):
    args = dict(
        module="bookings",
        start="starts_on",
        end="ends_on",
        same_day="allow",
        empty_end="allow",
        apply=None,
    )
    return SimpleNamespace(**(args | overrides))


def propose(**overrides):
    return date_order.propose(inputs(**overrides))


def install():
    return propose(apply=propose()["revision"])


@pytest.fixture()
def fixture(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    return scaffold()


def scaffold(registered=False):
    git("init", "-q", "-b", "main")
    module = Path("app/modules/bookings")
    module.parent.mkdir(parents=True)
    Path("app/__init__.py").touch()
    Path("app/modules/__init__.py").touch()
    Path("app/main.py").write_text(
        "from terp.core import create_app\nfrom app.modules.bookings.module import module\n"
        "def build():\n    return create_app([module])\n"
    )
    Path("pyproject.toml").write_text(
        '[project]\nname="app"\nversion="0.1.0"\ndependencies=["terp-core==0.52.0"]\n'
    )
    Path(".gitignore").write_text("*.db\n__pycache__/\n.pytest_cache/\n")
    if registered:
        control_plane()
    cli("new", "module", "bookings", "--profile", "shared")
    assert Path("control_plane/modules/bookings.py").exists() == registered
    models = module / "models.py"
    models.write_text(
        models.read_text().replace(
            "from typing import ClassVar",
            "from datetime import date\nfrom typing import ClassVar",
        )
        + "    starts_on: date\n    ends_on: date | None = None\n"
    )
    schemas = module / "schemas.py"
    schemas.write_text(
        schemas.read_text()
        .replace(
            "class BookingCreate(BaseSchema):",
            "class BookingCreate(BaseSchema):\n    starts_on: datetime.date\n    ends_on: datetime.date | None = None",
        )
        .replace(
            "class BookingUpdate(BaseUpdateSchema):",
            "class BookingUpdate(BaseUpdateSchema):\n    starts_on: datetime.date = Field(default_factory=datetime.date.today)\n    ends_on: datetime.date | None = None",
        )
        .replace(
            "class BookingRead(BaseSchema):",
            "class BookingRead(BaseSchema):\n    starts_on: datetime.date\n    ends_on: datetime.date | None",
        )
    )
    git("add", ".")
    git(
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-qm",
        "fixture",
    )
    return models


def test_preview_is_read_only_bound_to_tree_and_exact_parameters(fixture):
    preview = propose()
    assert preview["status"] == "preview"
    assert set(preview["paths"]) == {str(fixture), str(fixture.with_name("module.py"))}
    assert "bookings.date-order" in preview["diff"] and not git("status", "--porcelain")
    with pytest.raises(ValueError, match="stale"):
        propose(apply=preview["revision"], same_day="reject")
    Path("external.txt").touch()
    with pytest.raises(ValueError, match="stale"):
        propose(apply=preview["revision"])
    assert not git("diff")
    assert install()["status"] == "applied"
    assert git("diff", "--name-only").splitlines() == sorted(preview["paths"])
    assert propose()["status"] == "unchanged" and not propose()["diff"]
    with pytest.raises(ValueError, match="conflict"):
        propose(empty_end="reject")


def test_a_module_of_an_earlier_release_still_takes_the_rule(fixture):
    """0.54.0 wrote no comment in service.py and another one in module.py. The command reads neither."""
    as_release_054("bookings", "service.py", "module.py")
    service = fixture.with_name("service.py").read_text()
    assert set(propose()["paths"]) == {str(fixture), str(fixture.with_name("module.py"))}
    assert install()["status"] == "applied"
    assert fixture.with_name("service.py").read_text() == service
    assert 'Decisions("bookings.date-order")' in fixture.with_name("module.py").read_text()


def test_cli_checks_deletions_and_requires_both_policy_choices(fixture, capsys):
    args = [
        "rules",
        "date-order",
        "bookings",
        "--start",
        "starts_on",
        "--end",
        "ends_on",
        "--same-day",
        "allow",
        "--empty-end",
        "allow",
    ]
    capsys.readouterr()
    with pytest.raises(SystemExit) as missing:
        main(args[:-2])
    assert missing.value.code == 2
    capsys.readouterr()
    main(args)
    original = json.loads(capsys.readouterr().out)
    Path("app/main.py").unlink()
    main(args)
    assert json.loads(capsys.readouterr().out)["tree"] != original["tree"]
    with pytest.raises(SystemExit) as stale:
        main([*args, "--apply", original["revision"]])
    assert stale.value.code == 2
    assert json.loads(capsys.readouterr().err) == {"error": "stale"}
    assert "date-order" not in fixture.read_text()


def test_refuse_custom_code_or_ambiguous_types_without_writing(fixture):
    for changes in (
        dict(module="../bad"),
        dict(start="class"),
        dict(start="ends_on"),
        dict(end="missing"),
        dict(start="name"),
        dict(start="ends_on", end="starts_on"),
    ):
        with pytest.raises(ValueError):
            propose(**changes)
    before = fixture.read_text()
    for changed in (
        before.replace("from datetime import date", "from .datetime import date"),
        before.replace("Booking(BaseTable,", "Booking(BaseTable, Other,"),
    ):
        assert changed != before
        fixture.write_text(changed)
        with pytest.raises(ValueError):
            propose()
    for extra in (
        "    def custom(self): pass\n",
        "    ends_on: date\n",
        "class Other(BaseTable, table=True): pass\n",
        "raise RuntimeError('never run')\n",
    ):
        fixture.write_text(before + extra)
        with pytest.raises(ValueError):
            propose()
    fixture.write_text(before.replace("date | None = None", "date"))
    with pytest.raises(ValueError, match="required"):
        propose()
    schema = fixture.with_name("schemas.py")
    old_schema = schema.read_text()
    with pytest.raises(ValueError, match="schema"):
        propose(empty_end="reject")
    schema.write_text(
        old_schema.replace("datetime.date | None = None", "datetime.date")
        .replace("datetime.date | None", "datetime.date")
        .replace(
            "today)\n    ends_on: datetime.date",
            "today)\n    ends_on: datetime.date = Field(default_factory=datetime.date.today)",
        )
    )
    assert (
        'col("ends_on") > col("starts_on")'
        in propose(empty_end="reject", same_day="reject")["diff"]
    )
    fixture.write_text(before)
    schema.write_text(old_schema)
    assert '~col("ends_on").is_null()' in propose(empty_end="reject")["diff"]
    module = fixture.with_name("module.py")
    module.write_text(
        module.read_text().replace(
            "decisions=Decisions()", 'decisions=Decisions("bookings.other")'
        )
    )
    with pytest.raises(ValueError, match="conflict"):
        propose()
    assert fixture.read_text() == before


@pytest.mark.parametrize(
    "filename,old,new,reason",
    [
        ("schemas.py", "ends_on: datetime.date", "ends_on: str", "schema"),
        (
            "schemas.py",
            "starts_on: datetime.date = Field(default_factory=datetime.date.today)",
            "starts_on: datetime.date",
            "schema",
        ),
        (
            "schemas.py",
            "ends_on: datetime.date | None\n",
            "ends_at: datetime.date | None\n",
            "schema",
        ),
        (
            "schemas.py",
            "class BookingRead(BaseSchema):",
            "class BookingRead(BaseSchema):\n    ends_on: datetime.date",
            "schema",
        ),
        (
            "schemas.py",
            "class BookingRead(BaseSchema):",
            'class BookingRead(BaseSchema):\n    """Read model."""\n    other = 1',
            "schema",
        ),
        ("service.py", "model = Booking", "model = Other", "binding"),
        (
            "router.py",
            "_service = BookingService()",
            "_service = OtherService()",
            "binding",
        ),
        ("module.py", "services=(BookingService,)", "services=()", "binding"),
    ],
)
def test_refuses_a_mismatched_http_contract(fixture, filename, old, new, reason):
    preview = propose()
    path = fixture.with_name(filename)
    source = path.read_text()
    assert old in source
    path.write_text(source.replace(old, new))
    with pytest.raises(ValueError, match=reason):
        propose(apply=preview["revision"])
    assert "date-order" not in fixture.read_text()


def test_cli_refuses_wrong_revision_and_links(fixture, capsys):
    assert date_order.run_date_order(inputs(apply="stale")) == 2
    assert json.loads(capsys.readouterr().err) == {"error": "stale"}
    original = fixture.with_suffix(".original")
    fixture.rename(original)
    fixture.symlink_to(original.name)
    with pytest.raises(ValueError, match="link"):
        propose()


# Independent of the proposal generator. Changing >= to > must break the same-day example.
HTTP_TEST = """import uuid
from fastapi.testclient import TestClient
from terp.core import Principal, Roles, create_app
from app.modules.bookings.models import Booking
from app.modules.bookings.module import module


def test_dates(terp_module_db):
    terp_module_db(Booking)
    caller = Principal(id=uuid.uuid4(), role=Roles.EDITOR)
    client = TestClient(create_app([module], principal_provider=lambda: caller))
    url = "/api/v1/bookings/"
    start, earlier, later = "2026-03-04", "2026-03-03", "2026-03-05"
    row = dict(name="Test", starts_on=start)
    assert client.post(url, json=dict(row, ends_on=start)).status_code == 201, "same day accepted"
    assert client.post(url, json=row).status_code == 201
    assert client.post(url, json=dict(row, ends_on="bad")).status_code == 422
    invalid = client.post(url, json=dict(row, ends_on=earlier))
    assert invalid.status_code == 400, "earlier end refused"
    assert invalid.json()["details"][0]["code"] == "bookings.date-order"
    saved = client.post(url, json=dict(row, ends_on=later)).json()
    path = url + saved["id"]
    for change in (dict(starts_on="2026-03-06"), dict(ends_on=earlier)):
        refusal = client.patch(path, json=dict(change, version=saved["version"]))
        assert refusal.status_code == 400
        assert client.get(path).json() == saved
    moved = client.patch(path, json=dict(starts_on=earlier, ends_on=start, version=saved["version"])).json()
    assert moved["starts_on"] == earlier and moved["ends_on"] == start
    renamed = client.patch(path, json=dict(name="Other", version=moved["version"])).json()
    assert renamed["ends_on"] == start
    cleared = client.patch(path, json=dict(ends_on=None, version=renamed["version"])).json()
    assert cleared["ends_on"] is None
"""


def test_strict_order_and_required_end_have_runtime_effect(fixture):
    settings = {"same_day": "reject", "empty_end": "reject"}
    preview = propose(**settings)
    propose(**settings, apply=preview["revision"])
    setup = HTTP_TEST.split("    assert client.post", 1)[0]
    Path("test_strict.py").write_text(
        setup
        + """
    for data in (row, dict(row, ends_on=None), dict(row, ends_on=start)):
        refused = client.post(url, json=data)
        assert refused.status_code == 400
        assert refused.json()["details"][0]["code"] == "bookings.date-order"
    accepted = client.post(url, json=dict(row, ends_on=later))
    assert accepted.status_code == 201
    before = accepted.json()
    path = url + before["id"]
    cleared = client.patch(path, json={"version": before["version"], "ends_on": None})
    assert cleared.status_code == 400
    assert client.get(path).json() == before
"""
    )
    assert "1 passed" in command(
        sys.executable, "-m", "pytest", "-q", "--tb=short", "test_strict.py"
    )


def examples():
    cases = []
    for key, end, accept in [
        ("before", "2026-03-03", False),
        ("same", "2026-03-04", True),
        ("after", "2026-03-05", True),
        ("empty", None, True),
    ]:
        row = dict(
            id="bookings." + key,
            ruleId="bookings.date-order",
            operation="create",
            changes=dict(starts_on="2026-03-04", ends_on=end),
            grants=[],
            expected={"outcome": "accepted"}
            if accept
            else {"outcome": "refused", "reason": "validation_failed"},
        )
        row["contentHash"] = example_content_hash(row)
        cases.append(row)
    Path("rules-examples.json").write_text(
        json.dumps(dict(schemaVersion=1, examples=cases))
    )


def test_application_accepts_equal_dates_and_refuses_earlier_ones(fixture):
    Path("test_dates.py").write_text(HTTP_TEST)
    run = (sys.executable, "-m", "pytest", "-q", "--tb=short", "test_dates.py")
    assert "earlier end refused" in command(*run, expected=1)
    examples()
    args = (
        "rules",
        "date-order",
        "bookings",
        "--start",
        "starts_on",
        "--end",
        "ends_on",
        "--same-day",
        "allow",
        "--empty-end",
        "allow",
    )
    proposal = json.loads(cli(*args))
    assert (
        json.loads(cli(*args, "--apply", proposal["revision"]))["status"] == "applied"
    )
    surface = json.loads(cli("inspect", "schema", "--format", "surface"))
    assert surface["decisions"] == [
        {"module": "bookings", "kind": "rule", "id": "bookings.date-order"}
    ]
    assert "1 passed" in command(*run)
    result = json.loads(
        cli("rules", "mutate", "--rule", "bookings.date-order", "--format", "json")
    )
    mutations = result["rules"][0]["mutations"]
    assert any("bookings.same" in m["proposed"] for m in mutations), mutations
    assert (
        not Path("rules-approvals.json").exists()
        and not Path("rules-surface.json").exists()
    )
    fixture.write_text(
        fixture.read_text().replace(' >= col("starts_on")', ' > col("starts_on")')
    )
    assert "same day accepted" in command(*run, expected=1)


@pytest.fixture()
def registered(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    return scaffold(registered=True)


def test_a_registered_module_keeps_its_operations_and_ownership(registered):
    manifest = registered.with_name("module.py")
    before = manifest.read_text()
    assert "ownership=ModuleOwnership(__package__, registry" in before
    Path("test_dates.py").write_text(registered_app(HTTP_TEST, "bookings"))
    run = (sys.executable, "-m", "pytest", "-q", "--tb=short", "test_dates.py")
    assert "earlier end refused" in command(*run, expected=1)
    preview = propose()
    assert set(preview["paths"]) == {str(registered), str(manifest)}
    assert install()["status"] == "applied" and propose()["status"] == "unchanged"
    rule = 'Decisions("bookings.date-order")'
    assert manifest.read_text() == before.replace("Decisions()", rule)
    assert_registry_kept("bookings", True)
    assert "1 passed" in command(*run)


@pytest.mark.parametrize(
    "file,old,new",
    [
        ("router.py", "@operation(registry.BOOKINGS_DELETE)\n", ""),
        ("module.py", "import bookings as registry", "import bookings as registry, x"),
        ("module.py", 'migration_label="bookings"', 'migration_label="booking"'),
        ("module.py", "    ownership=ModuleOwnership(", "    owner=ModuleOwnership("),
    ],
)
def test_a_registered_module_with_one_hand_edit_is_refused(registered, file, old, new):
    path = registered.with_name(file)
    source = path.read_text()
    assert source.count(old) == 1
    path.write_text(source.replace(old, new))
    with pytest.raises(ValueError, match="binding"):
        propose()
    assert "date-order" not in registered.read_text()


@pytest.mark.parametrize("shape", [False, True], ids=["plain", "registered"])
@pytest.mark.parametrize("file", ["router.py", "module.py"])
def test_one_file_of_the_other_stock_shape_is_refused(
    tmp_path, monkeypatch, file, shape
):
    monkeypatch.chdir(tmp_path)
    models = scaffold(registered=shape)
    models.with_name(file).write_text(other_shape(file, shape, "bookings", "shared"))
    with pytest.raises(ValueError, match="binding"):
        propose()
