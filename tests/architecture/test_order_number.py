"""Only additive changes on a complete tenant-private scaffold can be proposed."""

import hashlib
import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from terp.cli import main, order_number
from terp.cli.proposal import stock_schemas
from tests.architecture.test_exact_filter import (
    assert_editor_test_kept,
    commit,
    project,
    run,
)
from tests.architecture.test_exact_filter import proposal as exact_filter
from tests.architecture.module_shape_fixtures import (
    LIST,
    as_release_054,
    assert_list_of_release_054,
    assert_only_added,
    assert_registry_kept,
    list_as_release_054,
    list_before_initials,
    other_shape,
)

VERSIONS = Path("app/modules/tickets/migrations/versions")


def proposal(apply=None):
    return order_number.propose(SimpleNamespace(module="tickets", apply=apply))


def migrate(*args):
    return run(
        sys.executable,
        "-c",
        "from terp.cli import main; main()",
        "migrate",
        *args,
        "--database-url",
        "sqlite:///demo.db",
    )


# A registered module's table carries its directory name.
ROW = "VALUES (?,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP,?,1,'Existing')"
SQL = {
    "ticket": ("INSERT INTO ticket " + ROW, "SELECT * FROM ticket"),
    "tickets__ticket": (
        "INSERT INTO tickets__ticket " + ROW,
        "SELECT * FROM tickets__ticket",
    ),
}


def registered():
    return Path("control_plane/modules/tickets.py").exists()


def table():
    return "tickets__ticket" if registered() else "ticket"


@pytest.fixture(params=[False, True], ids=["plain", "registered"])
def initial(request, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    project(registered=request.param)
    migrate("make", "tickets")
    commit()
    return next(VERSIONS.glob("*.py"))


def test_rehearsal_preserves_earlier_values_and_rejects_replayed_approval(
    initial, capsys
):
    capsys.readouterr()
    main(["rules", "order-number", "tickets"])
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "preview" and "--- /dev/null" in result["diff"]
    assert result == proposal()
    assert not run("git", "status", "--porcelain")
    assert len(result["paths"]) == 7
    assert f'op.add_column("{table()}", ' in result["diff"]
    migrate("upgrade")
    insert, rows = SQL[table()]
    with sqlite3.connect("demo.db") as db:
        db.execute(insert, ("a" * 32, "b" * 32))
        original = db.execute(rows).fetchall()
    old = Path("demo.db").read_bytes()
    Path("change.txt").write_text("workspace edit")
    with pytest.raises(ValueError, match="stale"):
        proposal(result["revision"])
    assert not Path(result["paths"][-1]).exists()
    applied = proposal(proposal()["revision"])
    assert applied["status"] == "applied"
    assert_editor_test_kept()
    assert_registry_kept("tickets", registered())
    assert '<ResourceList module="tickets" resource={resource} ' in LIST.read_text()
    models = Path("app/modules/tickets/models.py").read_text()
    assert f'__tablename__ = "{table()}"' in models and "order_number" in models
    assert Path("demo.db").read_bytes() == old
    assert proposal()["diff"] == ""
    with pytest.raises(ValueError, match="stale"):
        proposal(applied["revision"])
    migrate("upgrade")
    with sqlite3.connect("demo.db") as db:
        assert db.execute(rows).fetchall() == [(*original[0], None)]
    migrate("downgrade", "--label", "tickets", "--revision", result["inputs"]["parent"])
    with sqlite3.connect("demo.db") as db:
        assert db.execute(rows).fetchall() == original


def test_refuse_drift_or_ambiguous_migration_history(initial, tmp_path):
    pending = proposal()
    path = Path(pending["paths"][-1])
    other = VERSIONS / "separate.py"
    other.write_text("raise RuntimeError('never execute a migration during review')\n")
    with pytest.raises(ValueError, match="history"):
        proposal()
    other.unlink()
    original = initial.read_text()
    initial.write_text(original.replace("length=200", "length=3"))
    with pytest.raises(ValueError, match="history"):
        proposal()
    # A history for the other shape's table does not fit this module.
    swapped = "ticket" if registered() else "tickets__ticket"
    initial.write_text(original.replace(table(), swapped))
    with pytest.raises(ValueError, match="history"):
        proposal()
    initial.write_text(original)
    path.symlink_to(tmp_path / "absent")
    with pytest.raises(ValueError):
        proposal()
    path.unlink()
    ignore = Path(".gitignore")
    old = ignore.read_text()
    ignore.write_text(old + "*_add_order_number.py\n")
    with pytest.raises(ValueError, match="path"):
        proposal()
    ignore.write_text(old)
    for file in (
        "frontend/src/modules/tickets/TicketsList.tsx",
        "app/modules/tickets/models.py",
        "app/modules/tickets/router.py",
        "app/modules/tickets/schemas.py",
    ):
        target = Path(file)
        text = target.read_text()
        target.write_text(text + "\n")
        with pytest.raises(ValueError, match="custom"):
            proposal()
        target.write_text(text)
    assert not path.exists()
    assert not run("git", "status", "--porcelain")
    proposal(pending["revision"])
    path.write_text(path.read_text().replace("length=64", "length=8"))
    with pytest.raises(ValueError, match="history"):
        proposal()


@pytest.mark.parametrize("level", ["declaration-first", "selective"])
def test_a_module_of_an_earlier_release_keeps_its_comments(tmp_path, monkeypatch, level):
    """0.54.0 wrote other comments about rules. Its modules take the field, and no new comment with it."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    Path("pyproject.toml").write_text(f'[tool.terp]\ndecisions = "{level}"\n')
    project()
    migrate("make", "tickets")
    as_release_054("tickets", "models.py", "service.py", "module.py", level=level)
    list_as_release_054()
    commit()
    models = Path("app/modules/tickets/models.py")
    before = models.read_text()
    assert proposal(proposal()["revision"])["status"] == "applied"
    assert proposal()["status"] == "unchanged"
    assert run("git", "diff", "--name-only", "app").splitlines() == [
        "app/modules/tickets/models.py",
        "app/modules/tickets/schemas.py",
    ]
    assert_only_added(
        before, models.read_text(), "    order_number: str | None = Field(default=None, max_length=64)"
    )
    assert_list_of_release_054("order-number")


def test_a_code_only_module_of_an_earlier_release_keeps_its_list(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    Path("pyproject.toml").write_text('[tool.terp]\ndecisions = "code-only"\n')
    project()
    migrate("make", "tickets")
    as_release_054("tickets", "module.py", "service.py", level="code-only")
    list_as_release_054()
    commit()
    assert proposal(proposal()["revision"])["status"] == "applied"
    assert_list_of_release_054("order-number")
    assert proposal()["status"] == "unchanged"


@pytest.mark.parametrize("backend", ["today", "0.54.0"])
def test_a_list_of_another_release_than_its_backend_is_refused(tmp_path, monkeypatch, backend):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    project()
    migrate("make", "tickets")
    if backend == "today":
        list_as_release_054()
    else:
        as_release_054("tickets", "models.py", "service.py", "module.py")
    commit()
    with pytest.raises(ValueError, match="custom"):
        proposal()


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
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    Path("pyproject.toml").write_text(f'[tool.terp]\ndecisions = "{level}"\n')
    project()
    migrate("make", "tickets")
    as_release_054("tickets", file, level=level)
    commit()
    with pytest.raises(ValueError, match="custom"):
        proposal()


@pytest.mark.parametrize("level", ["selective", "code-only"])
def test_a_module_of_another_decision_level_is_recognised(tmp_path, monkeypatch, level):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    Path("pyproject.toml").write_text(f'[tool.terp]\ndecisions = "{level}"\n')
    project()
    migrate("make", "tickets")
    commit()
    assert proposal(proposal()["revision"])["status"] == "applied"
    assert proposal()["status"] == "unchanged"


def test_localized_labels_and_invalid_requests(initial):
    path = Path("frontend/i18n.json")
    path.write_text(
        '{"sourceLocale":"nl","locales":{"nl":{},"en":{"messages":{"tickets.title":"Tickets"}}}}\n'
    )
    preview = proposal()
    assert "Ordernummer" in preview["diff"] and "Order number" in preview["diff"]
    assert proposal(preview["revision"])["status"] == "applied"
    assert proposal()["status"] == "unchanged"
    assert (
        json.loads(path.read_text())["locales"]["en"]["messages"]["tickets.order.save"]
        == "Save"
    )
    with pytest.raises(SystemExit):
        main(["rules", "order-number", "../tickets"])


@pytest.mark.parametrize("legacy", [False, True])
def test_keep_the_original_patch_contract_on_both_scaffolds(initial, legacy):
    schema = Path("app/modules/tickets/schemas.py")
    current, previous = stock_schemas("Ticket")
    assert schema.read_text() == current
    # Pin the complete earlier output independently of the recognition code.
    assert hashlib.sha256(previous.encode()).hexdigest() == (
        "71f571dc675f0438d3ca428d2c6961c117281af18751a4075c4271e085f8534b"
    )
    if legacy:
        schema.write_text(previous)
        commit()
    before = schema.read_text()
    assert exact_filter()["status"] == "preview"
    assert schema.read_text() == before
    result = proposal()
    assert proposal(result["revision"])["status"] == "applied"
    assert proposal()["status"] == "unchanged"
    lines = schema.read_text().splitlines(keepends=True)
    added = [line for line in lines if line.startswith("    order_number: ")]
    assert added == [
        "    order_number: str | None = Field(default=None, max_length=64)\n",
        "    order_number: str | None = Field(default=None, max_length=64)\n",
        "    order_number: str | None\n",
    ]
    assert "".join(line for line in lines if line not in added) == before


def test_neither_command_accepts_a_hybrid_schema(initial):
    schema = Path("app/modules/tickets/schemas.py")
    custom = schema.read_text().replace(
        "name: str = Field(default_factory=str, max_length=200)",
        "name: str | None = Field(default=None, max_length=200)",
    )
    schema.write_text(custom)
    for action in (proposal, exact_filter):
        with pytest.raises(ValueError, match="custom"):
            action()
    assert schema.read_text() == custom


@pytest.mark.parametrize("file", ["router.py", "models.py", "module.py"])
def test_one_file_of_the_other_stock_shape_is_refused(initial, file):
    path = Path("app/modules/tickets", file)
    path.write_text(other_shape(file, registered(), "tickets", "tenant-private"))
    with pytest.raises(ValueError, match="custom"):
        proposal()


@pytest.mark.parametrize("labelled", [False, True])
def test_list_keeps_its_label_choice_across_edits(initial, labelled):
    if not labelled:
        list_before_initials()
        commit()
    assert proposal(proposal()["revision"])["status"] == "applied"
    assert ("itemLabel=" in LIST.read_text()) is labelled
    assert ('icon="tag"' in LIST.with_name("TicketsCreateForm.tsx").read_text()) is labelled
    assert proposal()["status"] == "unchanged"
    if labelled:
        LIST.write_text(LIST.read_text().replace("itemLabel={(item) => item.name}", "itemLabel={(item) => item.id}"))
        commit()
        with pytest.raises(ValueError, match="custom"):
            proposal()


def test_changed_create_form_icon_is_not_rewritten(initial):
    form = LIST.with_name("TicketsCreateForm.tsx")
    form.write_text(form.read_text().replace('icon="tag"', 'icon="document"'))
    commit()
    with pytest.raises(ValueError, match="custom"):
        proposal()
