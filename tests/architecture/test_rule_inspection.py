"""The rule checks of one ``terp verify`` run share one look at the app (ADR 0260).

A look is a fresh interpreter that loads the app. These tests count them, and compare what each
check says in a run with what it says when it is asked by itself: the same, whatever the app is.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import pathlib
import subprocess
import sys
from collections.abc import Callable

import pytest

from terp.cli.verify import run_verify_command

from .test_rules_surface_review import cli, write_model

QUICK = ("rule-bounds", "rule-examples")
FULL = ("rules-surface", "rules-approvals", *QUICK)

MAIN = """
from fastapi import APIRouter

import app.modules.quotes.models
from terp.core import ControlPlane, ModuleSpec, Policy, create_app


def build():
    return create_app(
        [ModuleSpec(name="quotes", router=APIRouter(), policy=Policy.default())], control_plane=ControlPlane()
    )
"""

SERVICE = """
from app.modules.quotes.models import Quote
from terp.core import BaseSchema, BaseService, BaseUpdateSchema


class Quotes(BaseService[Quote, BaseSchema, BaseUpdateSchema]):
    model = Quote
    sortable = ("discount_pct",)
"""


class App:
    """A small app with one declared rule, and the interpreters its checks start."""

    def __init__(self, root: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
        self.root, self._capsys = root, capsys
        self.looks: list[list[str]] = []
        run = subprocess.run

        def counted(argv, *args, **options):
            if argv[0] == sys.executable:
                self.looks.append(list(argv))
            return run(argv, *args, **options)

        write_model(root, "25")
        self.write("app/main.py", MAIN)
        monkeypatch.setattr(subprocess, "run", counted)

    def write(self, name: str, text: str) -> None:
        (self.root / name).write_text(text, encoding="utf-8")

    def add(self, name: str, text: str) -> None:
        self.write(name, (self.root / name).read_text(encoding="utf-8") + text)

    def asked(self, *only: str, profile: str = "full") -> list[dict]:
        """What each check of one run says, with the interpreters it took in ``looks``."""
        self.looks.clear()
        run_verify_command(profile=profile, root=str(self.root), only=list(only), fmt="json")
        return json.loads(self._capsys.readouterr().out)["checks"]

    def shared(self) -> list[list[str]]:
        """What was asked of each interpreter that a run shares."""
        return [argv[4:] for argv in self.looks if "rule_inspection" in " ".join(argv)]


@pytest.fixture
def app(tmp_path, monkeypatch, capsys) -> App:
    return App(tmp_path, monkeypatch, capsys)


def test_the_two_rule_checks_of_quick_load_the_app_once(app) -> None:
    app.write("app/modules/quotes/models.py",
              (app.root / "app/modules/quotes/models.py").read_text(encoding="utf-8").replace('Decimal("25")', 'Decimal("0")'))
    bounds, examples = app.asked(*QUICK, profile="quick")
    assert len(app.looks) == 1, app.looks
    assert app.shared() == [["coverage", "record"]]
    # Both judged the one rule of the app.
    assert bounds["checked_bounds"] == ["quote.discount-ceiling"]
    assert "quote.discount-ceiling" in examples["output_tail"], examples


def test_the_rule_checks_of_full_load_the_app_once(app) -> None:
    app.write("rules-surface.json", cli(app.root, "inspect", "schema", "--format", "surface"))
    alone = [app.asked(name)[0] for name in FULL]
    together = app.asked(*FULL)
    assert len(app.looks) == 1, app.looks
    assert together == alone
    assert alone[0]["exit_code"] == 0 and alone[2]["checked_bounds"] == ["quote.discount-ceiling"]


def test_only_what_the_run_asks_is_answered(app) -> None:
    app.asked("rules-approvals", "rule-bounds")
    assert app.shared() == [["record"]] and len(app.looks) == 1


def test_a_single_rule_check_asks_as_it_did(app) -> None:
    (bounds,) = app.asked("rule-bounds")
    assert bounds["checked_bounds"] == ["quote.discount-ceiling"]
    assert len(app.looks) == 1 and app.shared() == []


def test_the_decisions_check_keeps_an_interpreter_of_its_own(app) -> None:
    """It reads from the loaded modules which are the app's own, and a shared look loads more of them."""
    decisions, bounds = app.asked("decisions", "rule-bounds")
    assert decisions["exit_code"] == bounds["exit_code"] == 0, decisions
    assert len(app.looks) == 2 and app.shared() == []


def _wrong_syntax(app: App) -> None:
    app.write("app/modules/quotes/models.py", "class Quote(:\n")


def _import_that_fails(app: App) -> None:
    app.write("app/main.py", f"import qqzz_not_there\n{MAIN}")


def _prints(app: App) -> None:
    app.add("app/main.py", "\nprint('hello from the app')\n")


def _ends_the_process(app: App) -> None:
    app.add("app/main.py", "\nraise SystemExit(3)\n")


def _ends_the_process_at_once(app: App) -> None:
    app.add("app/main.py", "\nimport os\n\nos._exit(4)\n")


def _model_that_ends_the_process(app: App) -> None:
    app.write("app/modules/quotes/models.py", "raise SystemExit(0)\n")


def _fails_when_it_is_over(app: App) -> None:
    app.add("app/main.py", "\nimport atexit\nimport os\n\natexit.register(os._exit, 5)\n")


def _model_its_module_does_not_load(app: App) -> None:
    app.write("app/modules/quotes/more.py", "from terp.core import BaseTable\n\n\nclass Stray(BaseTable, table=True):\n    name: str = ''\n")


def _declaration_that_cannot_work(app: App) -> None:
    app.write("app/modules/quotes/service.py", SERVICE)
    app.write("app/main.py", MAIN.replace("quotes.models", "quotes.service"))


def _examples_nobody_can_read(app: App) -> None:
    app.write("rules-examples.json", "{")


@pytest.mark.parametrize(("breaks", "looks", "red", "says"), [
    # The shared look first; then each check it had no answer for asks for itself.
    (_wrong_syntax, 3, [1, 1], "SyntaxError"),
    (_import_that_fails, 2, [1, 0], "ModuleNotFoundError: No module named 'qqzz_not_there'"),
    (_prints, 3, [1, 0], "Could not inspect live rule bounds."),
    (_ends_the_process, 2, [1, 0], "SystemExit: 3"),
    (_ends_the_process_at_once, 3, [1, 0], "Could not inspect live rule bounds."),
    (_model_that_ends_the_process, 3, [1, 1], "Could not inspect live rule bounds."),
    (_fails_when_it_is_over, 3, [1, 0], "Rule inspection failed."),
    (_model_its_module_does_not_load, 3, [1, 1], "Stray"),
    (_declaration_that_cannot_work, 2, [1, 0],
     "- sortable holds 'discount_pct', which is not a SortField: write SortField(\"discount_pct\", Quote.discount_pct)"),
    (_examples_nobody_can_read, 3, [0, 1], "rules-examples.json"),
])
def test_an_app_that_does_not_load_gets_the_same_words(app, breaks: Callable[[App], None], looks, red, says) -> None:
    breaks(app)
    alone = [app.asked(name)[0] for name in QUICK]
    together = app.asked(*QUICK)
    assert len(app.looks) == looks and len(app.shared()) == 1, app.looks
    assert together == alone
    assert [check["exit_code"] for check in together] == red, together
    assert says in "".join(check["output_tail"] for check in together), together


def test_each_check_gets_an_answer_of_its_own(app) -> None:
    """What one check does to its copy never reaches the next one. Outside a run there is none."""
    name = "terp.cli.rule_inspection"
    assert importlib.util.find_spec(name) is not None, "the rule checks of a run share no look"
    look = importlib.import_module(name)
    checks = [check for check in importlib.import_module("terp.cli.verify").PROFILES["full"] if check.id in FULL]
    with look.one_inspection(app.root, checks):
        first = look.given("record", app.root)
        first["rules"].clear()
        assert [rule["id"] for rule in look.given("record", app.root)["rules"]] == ["quote.discount-ceiling"]
        assert look.given("record", app.root / "elsewhere") is None
        assert len(app.looks) == 1
    assert look.given("record", app.root) is None and len(app.looks) == 1
