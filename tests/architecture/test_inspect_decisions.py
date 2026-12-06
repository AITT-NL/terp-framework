"""`terp inspect decisions` and the `decisions` check of `terp verify` show and hold each module's set (ADR 0233)."""

import importlib
import json
import re
import shutil
import subprocess
import sys
from dataclasses import replace
from argparse import Namespace
from pathlib import Path

import pytest

from terp.cli import main
from terp.cli.decisions import _relative, app_module_names, project_level, run_inspect_decisions, verify_decisions
from terp.cli.verify_checks import DECISIONS, RELEASE_RULE_CHECKS, RULE_CHECKS, run_named_check
from terp.core.decisions import DecisionLevel

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/decisions"
APP = "decision_fixture_app.main:build"
NOTE = "note: "


def _forget(package: str) -> None:
    for name in [name for name in sys.modules if name == package or name.startswith(f"{package}.")]:
        del sys.modules[name]


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A copy of the fixture project, imported from this copy, and sys.path restored.

    The app's own modules are found by the file each was loaded from, so a copy another
    test imported would not be this project's.
    """
    root = tmp_path / "project"
    shutil.copytree(FIXTURE, root)
    monkeypatch.setattr(sys, "path", [str(root), *sys.path])
    _forget("decision_fixture_app")
    yield root
    _forget("decision_fixture_app")


def _level(root: Path, value: str) -> None:
    (root / "pyproject.toml").write_text(f'[tool.terp]\ndecisions = "{value}"\n', encoding="utf-8")


def inspect(root: Path, capsys, fmt="json", app=APP):
    code = run_inspect_decisions(Namespace(app=app, app_root=str(root), format=fmt))
    out = capsys.readouterr().out
    return code, (json.loads(out) if fmt == "json" else out)


def test_each_module_shows_its_level_and_how_far_each_decision_is_trusted(project, capsys):
    code, view = inspect(project, capsys)
    assert code == 0 and view["default"] is None and view["problems"] == []
    # The mounted `status` module is not the app's own, and `price_list` is, from modules/pricing/.
    orders, pricing = view["modules"]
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
    assert "price_list: selective (no level declared, and none in [tool.terp] decisions)" in text
    assert "  no business decision" in text and "Problems:" not in text


def test_the_projects_level_reaches_a_module_that_declares_none(project, capsys):
    _level(project, "declaration-first")
    code, view = inspect(project, capsys)
    assert code == 1 and view["default"] == "declaration-first"
    assert view["modules"][1]["levelFrom"] == "project"
    (problem,) = view["problems"]
    assert "module 'price_list' is declaration-first by the project's default" in problem
    _level(project, "code-only")
    code, view = inspect(project, capsys)
    assert code == 0 and view["modules"][1]["level"] == "code-only"
    code, text = inspect(project, capsys, fmt="text")
    assert "price_list: code-only (the project's default, [tool.terp] decisions)" in text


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



def test_the_apps_own_modules_are_the_specs_its_loaded_manifests_define(tmp_path, monkeypatch):
    package = tmp_path / "decision_names_app"
    for folder, manifest in (("ledger", "module = ModuleSpec(name='books')\n"), ("unused", "")):
        (package / "modules" / folder).mkdir(parents=True)
        (package / "modules" / folder / "module.py").write_text(
            f"from terp.core import ModuleSpec\n\n{manifest}", encoding="utf-8"
        )
    (package / "modules" / "notes").mkdir()  # a folder with no manifest
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])
    try:
        assert app_module_names(tmp_path) == set()  # nothing loaded yet
        importlib.import_module("decision_names_app.modules.ledger.module")
        assert app_module_names(tmp_path) == {"books"}
    finally:
        _forget("decision_names_app")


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
    assert "module 'price_list' is declaration-first by the project's default" in output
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
        (None, None, "declaration-first", "module"),  # a project that records no level: the default
        ("selective", None, "selective", "module"),  # one the project's level reaches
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
    # The check's own command, not a copy of it: `--only decisions` under the default quick
    # profile is refused before anything runs.
    for taught in ("Decisions()", "Decisions.selective()", "Decisions.code_only()", "Custom(",
                   "uv run terp inspect decisions", f"uv run {DECISIONS.command}"):
        assert taught in " ".join(text.split())


def test_a_decision_made_outside_the_project_keeps_its_whole_path(tmp_path):
    inside = tmp_path / "app/modules/orders/freight.py"
    assert _relative(f"{inside}:12", tmp_path) == "app/modules/orders/freight.py:12"
    elsewhere = tmp_path.parent / "site-packages/carrier_rates/schedule.py"
    assert _relative(f"{elsewhere}:3", tmp_path) == f"{elsewhere}:3"


def test_a_project_the_template_writes_starts_its_modules_declaration_first(tmp_path):
    """ADR 0233 decision 9: the template records no level, and a new module is declaration-first.

    A level the template wrote would reach every project that exists at `copier update` too,
    whose modules that declare none would be held to it: copier tells a file no copy from an
    update. So the project records none, and the scaffold falls back to declaration-first, in a
    new project as in an older one. Template acceptance renders the project, scaffolds a module
    there and runs the check."""
    from terp.cli import new_module

    template = Path(__file__).resolve().parents[2] / "template"
    manifest = (template / "project/pyproject.toml.jinja").read_text(encoding="utf-8")
    assert not re.search(r"^\[tool\.terp\]\s*$|^decisions\s*=", manifest, re.MULTILINE)
    (tmp_path / "pyproject.toml").write_text("[tool.terp.arch]\napp_packages = []\n", encoding="utf-8")
    assert project_level(tmp_path) is None
    new_module("ledger", root=tmp_path, frontend=False)
    assert "decisions=Decisions()" in (tmp_path / "app/modules/ledger/module.py").read_text(encoding="utf-8")
    acceptance = (template.parent / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    grown = acceptance[acceptance.index("uv run terp new module switch"):]
    assert "grep -Fq 'decisions=Decisions()' app/modules/switch/module.py" in grown
    assert f"uv run {DECISIONS.command}\n" in grown
