"""`terp inspect decisions` and `terp verify --only decisions` show and hold each module's set (ADR 0233)."""

import json
import shutil
import subprocess
import sys
from dataclasses import replace
from argparse import Namespace
from pathlib import Path

import pytest

from terp.cli import main
from terp.cli.decisions import app_module_names, project_level, run_inspect_decisions, verify_decisions
from terp.cli.verify_checks import DECISIONS, RELEASE_RULE_CHECKS, RULE_CHECKS, run_named_check
from terp.core.decisions import DecisionLevel

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/decisions"
APP = "decision_fixture_app.main:build"
NOTE = "note: "


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A copy of the fixture project, its package importable here, and sys.path restored."""
    root = tmp_path / "project"
    shutil.copytree(FIXTURE, root)
    monkeypatch.setattr(sys, "path", [str(root), *sys.path])
    return root


def _level(root: Path, value: str) -> None:
    (root / "pyproject.toml").write_text(f'[tool.terp]\ndecisions = "{value}"\n', encoding="utf-8")


def inspect(root: Path, capsys, fmt="json", app=APP):
    code = run_inspect_decisions(Namespace(app=app, app_root=str(root), format=fmt))
    out = capsys.readouterr().out
    return code, (json.loads(out) if fmt == "json" else out)


def test_each_module_shows_its_level_and_how_far_each_decision_is_trusted(project, capsys):
    code, view = inspect(project, capsys)
    assert code == 0 and view["default"] is None and view["problems"] == []
    orders, pricing = view["modules"]  # the mounted `status` module is not the app's own
    assert (orders["name"], orders["level"], orders["levelFrom"]) == ("orders", "declaration-first", "module")
    assert [(e["id"], e["trust"]) for e in orders["decisions"]] == [
        ("orders.discount-ceiling", "enforced"),
        ("orders.margin", "enforced"),
        ("orders.freight-estimate", "described"),
    ]
    custom = orders["decisions"][2]
    assert custom["operation"] == "orders.estimate"
    assert custom["implementation"] == "decision_fixture_app.modules.orders.module:freight_for"
    assert custom["source"].startswith("decision_fixture_app/modules/orders/module.py:")
    assert all(rule["named"] for rule in orders["rules"])
    assert (pricing["level"], pricing["levelFrom"], pricing["decisions"], pricing["rules"]) == (
        "selective", "unrecorded", [], []
    )
    code, text = inspect(project, capsys, fmt="text")
    assert "orders: declaration-first (declared by the module)" in text
    assert "orders.margin  enforced, a rule on fixture_order: Margin is revenue less cost." in text
    assert "orders.freight-estimate  described, custom code: Freight is twice the weight." in text
    assert "made by operation orders.estimate, in decision_fixture_app.modules.orders.module:freight_for" in text
    assert "pricing: selective (no level declared, and none in [tool.terp] decisions)" in text
    assert "  no business decision" in text and "Problems:" not in text


def test_the_projects_level_reaches_a_module_that_declares_none(project, capsys):
    _level(project, "declaration-first")
    code, view = inspect(project, capsys)
    assert code == 1 and view["default"] == "declaration-first"
    assert view["modules"][1]["levelFrom"] == "project"
    (problem,) = view["problems"]
    assert "module 'pricing' is declaration-first by the project's default" in problem
    _level(project, "code-only")
    code, view = inspect(project, capsys)
    assert code == 0 and view["modules"][1]["level"] == "code-only"
    code, text = inspect(project, capsys, fmt="text")
    assert "pricing: code-only (the project's default, [tool.terp] decisions)" in text


def test_a_selective_module_lists_its_rules_without_claiming_them_whole(project, capsys, monkeypatch):
    from decision_fixture_app import main as fixture_main
    from terp.core import Decisions

    monkeypatch.setattr(fixture_main, "orders", replace(fixture_main.orders, decisions=Decisions.selective()))
    code, text = inspect(project, capsys, fmt="text")
    assert code == 0
    assert "orders.discount-ceiling  enforced, a rule on fixture_order" in text
    assert "(selective: no claim that these rules are the module's whole logic)" in text


def test_a_refused_composition_and_an_unreadable_level_are_problems(project, capsys):
    code, view = inspect(project, capsys, app="decision_fixture_app.main:build_refused")
    assert code == 1 and view["modules"] == []
    assert "does not name rule orders.discount-ceiling" in view["problems"][0]
    code, text = inspect(project, capsys, fmt="text", app="decision_fixture_app.main:build_refused")
    assert "No module declares a decision set" in text and "Problems:" in text
    _level(project, "everything")
    code, view = inspect(project, capsys)
    assert code == 1
    assert view["problems"] == [
        "[tool.terp] decisions is 'everything'; it takes one of "
        '"declaration-first", "selective", "code-only"'
    ]


def test_the_level_and_the_modules_are_read_from_the_project(tmp_path):
    assert project_level(tmp_path) is None
    (tmp_path / "pyproject.toml").write_text("[tool.terp.arch]\n", encoding="utf-8")
    assert project_level(tmp_path) is None
    _level(tmp_path, "selective")
    assert project_level(tmp_path) is DecisionLevel.SELECTIVE
    (tmp_path / "pyproject.toml").write_text("[tool.terp\n", encoding="utf-8")
    with pytest.raises(ValueError, match="cannot be read as TOML"):
        project_level(tmp_path)
    for name, holds in (("a", True), ("b", False)):
        folder = tmp_path / "app/modules" / name
        folder.mkdir(parents=True)
        if holds:
            (folder / "module.py").write_text("", encoding="utf-8")
    assert app_module_names(tmp_path) == {"a"}


def test_the_cli_dispatches_the_inspection(project, capsys, monkeypatch):
    monkeypatch.chdir(project)
    with pytest.raises(SystemExit) as done:
        main(["inspect", "decisions", "--app", APP, "--format", "json"])
    assert done.value.code == 0
    assert json.loads(capsys.readouterr().out)["modules"][0]["name"] == "orders"


def test_verify_holds_the_sets_in_a_fresh_interpreter(project):
    code, output, _ = verify_decisions(project, NOTE, app_ref=APP)
    assert code == 0
    assert output == (
        "1 module(s) state their level (1 declaration-first, 0 selective, 0 code-only), and the 3 "
        "decision(s) they name match the rules their tables declare"
    )
    _level(project, "declaration-first")
    code, output, _ = verify_decisions(project, NOTE, app_ref=APP)
    assert code == 1 and output.startswith("1 problem(s) with the app's decision sets:")
    assert "module 'pricing' is declaration-first by the project's default" in output
    code, output, _ = verify_decisions(project, NOTE, app_ref="decision_fixture_app.main:missing")
    assert code == 1 and output.startswith("The app's decision sets could not be inspected:")


def test_verify_has_nothing_to_hold_where_no_module_states_a_level(tmp_path):
    (tmp_path / "decision_empty_app").mkdir()
    (tmp_path / "decision_empty_app/__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "decision_empty_app/main.py").write_text(
        "from terp.core import ModuleSpec, Policy, create_app\n\n"
        "def build():\n    return create_app([ModuleSpec(name='notes', policy=Policy.default())])\n",
        encoding="utf-8",
    )
    code, output, _ = verify_decisions(tmp_path, NOTE, app_ref="decision_empty_app.main:build")
    assert code == 0 and output.startswith(f"{NOTE}no module declares a decision set")
    _level(tmp_path, "declaration-first")
    code, output, _ = verify_decisions(tmp_path, NOTE, app_ref="decision_empty_app.main:build")
    assert code == 0 and output.startswith(
        f"{NOTE}pyproject.toml records declaration-first in [tool.terp] decisions and the app has "
        "no module of its own yet"
    )


@pytest.mark.parametrize(
    ("recorded", "chosen", "level", "source"),
    [
        (None, None, "selective", "module"),  # a module added to a project that records no level
        ("declaration-first", None, "declaration-first", "module"),  # one the project's level reaches
        ("declaration-first", "code-only", "code-only", "module"),  # an explicit choice wins
    ],
)
def test_a_scaffolded_module_records_its_level_and_the_gate_holds_it(tmp_path, recorded, chosen, level, source):
    # In a fresh interpreter each: three packages here map a `ledger` table apiece.
    from terp.cli import new_module

    if recorded:
        _level(tmp_path, recorded)
    package = f"decision_scaffold_{level.replace('-', '_')}"
    new_module("ledger", root=tmp_path, package=package, frontend=False, decisions=chosen)
    (tmp_path / package / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / package / "main.py").write_text(
        "from terp.core import create_app\n"
        f"from {package}.modules.ledger.module import module\n\n"
        "def build():\n    return create_app([module])\n",
        encoding="utf-8",
    )
    code, output, _ = verify_decisions(tmp_path, NOTE, app_ref=f"{package}.main:build")
    assert code == 0, output
    assert output.startswith("1 module(s) state their level")
    view = json.loads(_inspect_json(tmp_path, f"{package}.main:build"))
    (ledger,) = view["modules"]
    assert (ledger["level"], ledger["levelFrom"], ledger["decisions"]) == (level, source, [])


def _inspect_json(root, app):
    done = subprocess.run(
        [sys.executable, "-P", "-c", "from terp.cli import main; main()", "inspect", "decisions",
         "--app", app, "--format", "json"],
        cwd=root, text=True, capture_output=True, check=True,
    )
    return done.stdout


def test_the_check_runs_in_full_and_release(monkeypatch, tmp_path):
    assert DECISIONS in RULE_CHECKS and DECISIONS in RELEASE_RULE_CHECKS
    seen = []
    monkeypatch.setattr(
        "terp.cli.decisions.verify_decisions", lambda root, note: seen.append((root, note)) or (0, "ok", {})
    )
    assert run_named_check(DECISIONS, tmp_path, "full", NOTE) == (0, "ok", {})
    assert seen == [(tmp_path, NOTE)]


def test_the_guide_teaches_the_levels_and_the_inspection():
    from terp.cli import guide

    text = guide("business-rules")
    for taught in ("Decisions()", "Decisions.selective()", "Decisions.code_only()", "Custom(",
                   "uv run terp inspect decisions", "uv run terp verify --only decisions"):
        assert taught in text
