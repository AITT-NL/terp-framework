"""``backend-calls``: a call that cannot work is found before its line runs (ADR 0256).

Each test writes a small project and runs the check on it with the real ty of this environment.
The projects that must stay green are code that runs, and the test runs them.
"""

from __future__ import annotations

import importlib.metadata
import json
import os
import pathlib
import re
import subprocess
import sys
import tomllib

import pytest

from terp.cli.scaffold import new_module
from terp.cli.verify import PROFILES, verify_manifest
from tests.architecture.backend_calls_apps import (
    INVOICES,
    WORKS,
    WORKS_TOO,
    calls,
    found,
    module,
    project,
    template,
)

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_BACKEND = _REPO_ROOT / "packages" / "backend"
_COMPANIONS = '[tool.terp.arch]\napp_packages = ["control_plane"]\ncompanions = ["engine"]\n'
_ONE = "def one(a: int, b: int = 1) -> int:\n    return a + b\n\n\n"
_WRONG = f"{_ONE}one()\n"
_ADD = 'uv add --dev "ty>=1.5.0,<1.6"'


# --------------------------------------------------------------------------- #
# what is red
# --------------------------------------------------------------------------- #
def test_a_service_that_leaves_out_an_argument_is_red(tmp_path):
    """The types, the rules and the tests of such an app are green until the button is pressed."""
    root = project(tmp_path, {"app/modules/invoices/service.py": INVOICES})
    code, text = calls(root)
    line = INVOICES.splitlines().index("        return self._save(session, invoice)") + 1
    place, sentence = text.splitlines()
    assert code == 1
    assert place.startswith(f"app/modules/invoices/service.py:{line}: No argument provided for required parameter `action`")
    assert place.endswith("`BaseService._save` [missing-argument]"), place
    assert "raises a TypeError when its line runs" in sentence
    assert "uv run terp guide api --only <Name>" in sentence


@pytest.mark.parametrize(
    ("call", "rule"),
    [
        ("one()", "missing-argument"),
        ("one(1, 2, 3)", "too-many-positional-arguments"),
        ("one(1, c=3)", "unknown-argument"),
        ("one(1, a=2)", "parameter-already-assigned"),
        ("first(a=1)", "positional-only-parameter-as-kwarg"),
        ("Plain()", "missing-argument"),
        ("Plain(1).method()", "missing-argument"),
        ("Plain.made()", "missing-argument"),
        ("len()", "missing-argument"),
    ],
)
def test_each_kind_of_wrong_call_is_red_at_its_line(tmp_path, call, rule):
    source = (
        f"{_ONE}def first(a: int, /) -> int:\n    return a\n\n\n"
        "class Plain:\n    def __init__(self, a: int) -> None:\n        self.a = a\n\n"
        "    def method(self, b: int) -> int:\n        return b\n\n"
        "    @classmethod\n    def made(cls, a: int) -> 'Plain':\n        return cls(a)\n\n\n"
        f"def late() -> None:\n    {call}\n"
    )
    root = project(tmp_path, {"app/calls.py": source})
    assert found(root) == [f"app/calls.py:{len(source.splitlines())} [{rule}]"]
    ran = _python(root, "-c", "from app.calls import late; late()")
    assert ran.returncode == 1 and "TypeError" in ran.stderr, ran.stderr


def test_a_call_that_fails_for_one_of_two_declared_types_is_red(tmp_path):
    source = (
        "class Mail:\n    def send(self, to: str) -> None: ...\n\n\n"
        "class Log:\n    def send(self) -> None: ...\n\n\n"
        "def tell(way: Mail | Log) -> None:\n    way.send()\n"
    )
    assert found(project(tmp_path, {"app/tell.py": source})) == ["app/tell.py:10 [missing-argument]"]


def test_a_file_that_is_no_python_is_red(tmp_path):
    root = project(tmp_path, {"app/broken.py": "def f(:\n    pass\n", "app/fine.py": _ONE})
    assert set(found(root)) == {"app/broken.py:1 [invalid-syntax]"}
    assert "TypeError" not in calls(root)[1]


def test_a_file_ty_cannot_read_is_red_and_named(tmp_path):
    root = project(tmp_path, {"app/fine.py": _ONE})
    (root / "app" / "old.py").write_bytes('NAME = "caf\xe9"\n'.encode("latin-1"))
    code, text = calls(root)
    assert code == 1
    assert "exit 2" in text and re.search(r"^app/old\.py:1: .*UTF-8 \[io\]$", text, re.MULTILINE), text


# --------------------------------------------------------------------------- #
# what is left alone
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("source", [WORKS, WORKS_TOO])
def test_ordinary_code_that_runs_is_green(tmp_path, source):
    root = project(tmp_path, {"app/__init__.py": "", "app/works.py": source})
    ran = _python(root, "-c", "import app.works", X_LABEL="a", THE_URL="b")
    assert ran.returncode == 0, ran.stderr
    assert found(root) == []


def test_a_generated_constructor_is_not_judged(tmp_path):
    """SQLModel, pydantic and a dataclass write these, and a default may come from elsewhere."""
    source = (
        "from dataclasses import dataclass\n\nfrom sqlmodel import SQLModel\n\n\n"
        "class Row(SQLModel):\n    number: str\n\n\n@dataclass\nclass Pair:\n    left: int\n\n\n"
        "def late() -> None:\n    Row()\n    Pair()\n"
    )
    assert found(project(tmp_path, {"app/rows.py": source})) == []


def test_the_template_and_a_scaffolded_module_are_green(tmp_path):
    for chosen in (True, False):
        root = template(tmp_path / str(chosen), chosen=chosen)
        new_module("parcels", root=root)
        assert found(root) == [], chosen


def test_the_example_app_is_green():
    assert found(_REPO_ROOT / "apps" / "example") == []


def test_a_project_without_an_app_is_not_judged(tmp_path):
    assert calls(project(tmp_path, {})) == (0, "no app/ - backend-calls not applicable")


# --------------------------------------------------------------------------- #
# which files
# --------------------------------------------------------------------------- #
def test_every_scanned_root_is_judged_and_a_test_is_not(tmp_path):
    names = (
        "app/a.py", "app/tests/test_a.py", "app/modules/x/tests/helpers.py", "app/modules/dist/a.py",
        "app/modules/venv/a.py", "app/modules/_build/a.py", "control_plane/a.py", "engine/a.py",
        "engine/tests/test_a.py", "tests/test_a.py", "scripts/a.py",
    )
    root = project(tmp_path, dict.fromkeys(names, _WRONG), _COMPANIONS)
    assert sorted(place.partition(":")[0] for place in found(root)) == [
        "app/a.py", "app/modules/_build/a.py", "app/modules/dist/a.py", "app/modules/venv/a.py",
        "control_plane/a.py", "engine/a.py",
    ]


def test_a_file_that_git_ignores_is_judged(tmp_path):
    root = project(tmp_path, {".gitignore": "made/\n", "app/made/a.py": _WRONG})
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    assert found(root) == ["app/made/a.py:5 [missing-argument]"]


def test_an_app_below_a_larger_project_is_judged_as_it_is(tmp_path):
    """Its own modules are found, and the larger project leaves no file out."""
    project(tmp_path, {}, '[tool.ty.src]\nexclude = ["sub"]\nroot = "elsewhere"\n')
    root = tmp_path / "sub" / "tests" / "copy"
    project(root, {"app/one.py": _ONE, "app/use.py": "from app.one import one\n\none()\none()  # ty: ignore\n"})
    assert found(root) == ["app/use.py:3 [missing-argument]", "app/use.py:4"]


def test_a_root_that_is_declared_and_missing_is_red(tmp_path):
    root = project(tmp_path, {"app/a.py": _ONE}, '[tool.terp.arch]\napp_packages = ["nowhere"]\n')
    code, text = calls(root)
    assert code == 1 and text.startswith("backend-calls cannot judge this project: ") and "nowhere" in text


# --------------------------------------------------------------------------- #
# nothing hides a call
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "manifest",
    [
        '[tool.ty.rules]\nall = "ignore"\nmissing-argument = "ignore"\n',
        '[[tool.ty.overrides]]\ninclude = ["app/**"]\n[tool.ty.overrides.rules]\nmissing-argument = "ignore"\n',
        '[tool.ty.src]\nexclude = ["app/"]\n',
    ],
)
def test_the_app_s_own_settings_of_ty_change_nothing(tmp_path, manifest):
    assert found(project(tmp_path, {"app/a.py": _WRONG}, manifest)) == ["app/a.py:5 [missing-argument]"]


def test_settings_of_ty_outside_the_manifest_change_nothing(tmp_path, monkeypatch):
    off = '[rules]\nmissing-argument = "ignore"\n'
    root = project(tmp_path / "app", {"app/a.py": _WRONG, "ty.toml": off})
    project(tmp_path / "home", {"ty/ty.toml": off, "other.toml": off})
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("TY_CONFIG_FILE", str(tmp_path / "home" / "other.toml"))
    monkeypatch.setenv("TY_OUTPUT_FORMAT", "concise")
    monkeypatch.setenv("CI_PROJECT_DIR", str(tmp_path))
    assert found(root) == ["app/a.py:5 [missing-argument]"]


def test_a_type_ignore_hides_nothing(tmp_path):
    source = f"{_ONE}one()  # type: ignore\none()  # type: ignore[ty:missing-argument]\n"
    assert found(project(tmp_path, {"app/a.py": source})) == [
        "app/a.py:5 [missing-argument]", "app/a.py:6 [missing-argument]",
    ]


@pytest.mark.parametrize(
    "comment",
    [
        "# ty: ignore", "#ty:ignore", "# ty : ignore", "# ty: ignore because it works",
        "# ty: ignore[missing-argument]", "# ty: ignore [missing-argument]",
        "# ty:ignore[invalid-assignment, missing-argument ]", "# noqa: E501 # ty: ignore",
        # ty reads each `ty: ignore` of a comment, and takes any space of Unicode for a space.
        "# ty: ignore[invalid-assignment]  # ty: ignore",
        "# ty: ignore[invalid-assignment]  # ty: ignore[missing-argument]",
        "# ty: ignore[invalid-assignment # ty: ignore[missing-argument]]",
        "# ty:\u00a0ignore", "# ty\u3000: ignore",
    ],
)
def test_a_comment_that_hides_a_call_is_red_itself(tmp_path, comment):
    root = project(tmp_path, {"app/a.py": f"{_ONE}one()  {comment}\n"})
    code, text = calls(root)
    assert found(root) == ["app/a.py:5"]
    assert code == 1 and f"`{comment}`" in text and "hides a call from this check" in text, text
    assert text.endswith("A comment that is there for another rule names that rule: `# ty: ignore[<rule>]`.")


def test_a_comment_on_the_first_line_of_a_file_is_red_too(tmp_path):
    root = project(tmp_path, {"app/a.py": f"# ty: ignore[missing-argument]\n{_WRONG}"})
    assert found(root) == ["app/a.py:1"]


@pytest.mark.parametrize(
    "line",
    [
        'NUMBER: int = "1"  # ty: ignore[invalid-assignment]',
        'NUMBER: int = "1"  # ty: ignore [invalid-assignment]',
        'NUMBER: int = "1"  # ty: ignore[invalid-assignment]  # ty: ignore[invalid-return-type]',
        'HELP = "write # ty: ignore[missing-argument]"',
        "NUMBER = 1  # ty: ignored for now",
        'HELP = "no_type_check hides a function"',
    ],
)
def test_a_comment_for_another_rule_and_a_text_are_left_alone(tmp_path, line):
    assert found(project(tmp_path, {"app/a.py": f"{line}\n", "app/tests/a.py": "X = 1  # ty: ignore\n"})) == []


@pytest.mark.parametrize(
    ("imported", "decorator"),
    [("import typing", "typing.no_type_check"), ("from typing import no_type_check as plain", "plain")],
)
def test_a_decorator_that_hides_a_function_is_red(tmp_path, imported, decorator):
    source = f"{imported}\n\n{_ONE}@{decorator}\ndef late() -> None:\n    one()\n"
    root = project(tmp_path, {"app/a.py": source})
    code, text = calls(root)
    assert found(root) == ["app/a.py:7" if "." in decorator else "app/a.py:1"]
    assert code == 1 and "`no_type_check` hides a function from this check" in text, text


def test_a_byte_order_mark_does_not_hide_a_comment(tmp_path):
    root = project(tmp_path, {"app/a.py": _ONE})
    (root / "app" / "a.py").write_bytes(b"\xef\xbb\xbf" + f"{_ONE}one()  # ty: ignore\n".encode())
    assert found(root) == ["app/a.py:5"]


def test_a_broken_file_with_a_comment_is_red_and_not_a_crash(tmp_path):
    root = project(tmp_path, {"app/a.py": "x = (1,  # ty: ignore\n"})
    assert found(root) == ["app/a.py:2 [invalid-syntax]"]


def test_cast_is_the_way_past_a_false_alarm_and_the_report_says_so(tmp_path):
    """ty takes a function out of a table for each function in it, so this call that works is red."""
    source = (
        "from typing import Any, cast\n\n\ndef page(a: int) -> int:\n    return a\n\n\n"
        "def mail(a: int, to: str) -> int:\n    return a\n\n\n"
        'chosen = {"page": page, "mail": mail}["mail"]\n'
    )
    root = project(tmp_path, {"app/__init__.py": "", "app/a.py": f'{source}chosen(1, "x")\n'})
    assert _python(root, "-c", "import app.a").returncode == 0
    code, text = calls(root)
    assert code == 1 and text.startswith("app/a.py:13: Too many positional arguments to function `page`"), text
    assert "If a call does work, write `cast(Any, function)(...)`" in text
    (root / "app" / "a.py").write_text(f'{source}cast(Any, chosen)(1, "x")\n', encoding="utf-8")
    assert found(root) == []


# --------------------------------------------------------------------------- #
# the tool
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("version", [None, "1.4.9", "1.6.0", "1.6.0a1", "2.0"])
def test_a_missing_ty_and_another_ty_are_red_with_the_command(tmp_path, monkeypatch, version):
    check, asked = module(), importlib.metadata.version

    def installed(name: str) -> str:
        if name != "ty":
            return asked(name)
        if version is None:
            raise importlib.metadata.PackageNotFoundError(name)
        return version

    monkeypatch.setattr(importlib.metadata, "version", installed)
    code, text, _extra = check.run_backend_calls(project(tmp_path, {"app/a.py": _ONE}))
    assert code == 1 and _ADD in text
    assert (f"ty {version} is installed" if version else "ty is not installed") in text


@pytest.mark.parametrize(
    ("code", "out", "err"),
    [
        (2, "", "error: no such option"),
        (101, "[]", "ty panicked"),
        (1, "", "No module named ty"),
        (0, "All checks passed!", "in words"),
        (1, '[{"check_name": "missing-argument"}]', "in another shape"),
        (0, '{"diagnostics": 1}', "in a table"),
    ],
)
def test_what_ty_did_not_say_is_red_with_its_own_words(tmp_path, monkeypatch, code, out, err):
    check = module()
    monkeypatch.setattr(subprocess, "run", lambda *args, **_: subprocess.CompletedProcess(args, code, out, err))
    red, text, _extra = check.run_backend_calls(project(tmp_path, {"app/a.py": _ONE}))
    assert red == 1 and f"exit {code}" in text and err in text, text


def test_an_answer_under_another_rule_is_red(tmp_path, monkeypatch):
    """What the check cannot place is not a pass."""
    check = module()
    said = [{"check_name": "new-rule", "description": "new-rule: a word", "location": {
        "path": "app/a.py", "positions": {"begin": {"line": 3}}}}]
    options = {}

    def run(argv, **given):
        options.update(given)
        return subprocess.CompletedProcess(argv, 1, json.dumps(said), "")

    monkeypatch.setattr(subprocess, "run", run)
    assert check.run_backend_calls(project(tmp_path, {"app/a.py": _ONE}))[:2] == (1, "app/a.py:3: a word [new-rule]")
    assert (options["encoding"], options["errors"]) == ("utf-8", "replace"), "ty writes UTF-8 on every system"


def test_an_environment_without_the_framework_is_red(tmp_path, monkeypatch):
    """Every type of the framework is unknown there, so ty would find no wrong call to it."""
    check = module()
    bare = tmp_path / "bare"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(bare)], check=True)
    monkeypatch.setattr(sys, "prefix", str(bare))
    source = "import nowhere\nfrom sqlmodel import Field\n\nfrom terp.core import BaseService\n"
    code, text, _extra = check.run_backend_calls(project(tmp_path / "x", {"app/a.py": source}))
    assert code == 1, text
    assert re.findall(r"^\S+:\d+: .*\[.*\]$", text, re.MULTILINE) == [
        "app/a.py:4: Cannot resolve imported module `terp.core` [import-not-found]"
    ]
    assert "uv sync" in text and str(bare) in text


def test_a_missing_module_of_the_app_is_not_taken_for_the_framework(tmp_path):
    """ty asks "did you mean `terp`?" there. Installing the project would not help."""
    root = project(tmp_path, {"app/a.py": "from .terp import name\nfrom app.terp import other\n"})
    assert calls(root)[0] == 0, calls(root)[1]


def test_the_settings_travel_in_the_package_and_name_the_same_rules():
    check = module()
    said = tomllib.loads(check.CONFIG.read_text(encoding="utf-8"))
    assert said["rules"] == {"all": "ignore", "import-not-found": "error", **dict.fromkeys(check.RULES, "error")}
    assert said["analysis"] == {"respect-type-ignore-comments": False}
    # The wheel takes everything below this folder.
    wheel = tomllib.loads((_BACKEND / "cli" / "pyproject.toml").read_text(encoding="utf-8"))
    assert wheel["tool"]["hatch"]["build"]["targets"]["wheel"]["only-include"] == ["src/terp/cli"]
    assert check.CONFIG.parent == pathlib.Path(check.__file__).parent


def test_the_template_and_this_repository_install_the_range_the_check_takes():
    wanted = f'"ty{module().SUPPORTED}"'
    template_manifest = _REPO_ROOT / "template" / "project" / "pyproject.toml.jinja"
    (group,) = [
        line for line in template_manifest.read_text(encoding="utf-8").splitlines() if line.startswith("dev = [")
    ]
    assert wanted in group
    assert wanted.strip('"') in tomllib.loads((_REPO_ROOT / "pyproject.toml").read_text("utf-8"))[
        "dependency-groups"
    ]["dev"]
    assert wanted in module().INSTALL


# --------------------------------------------------------------------------- #
# the command
# --------------------------------------------------------------------------- #
def test_every_profile_runs_it_after_the_package_boundaries():
    for name, checks in PROFILES.items():
        ids = [check.id for check in checks]
        assert "backend-calls" in ids, name
        place = ids.index("backend-calls")
        assert ids[place - 1] == "package-boundaries", name
        assert (checks[place].category, checks[place].command) == ("build", "terp verify --only backend-calls")
        assert checks[place].scope == ("**/*.py", "pyproject.toml", "uv.lock")


def test_the_command_line_reports_it(tmp_path, capsys):
    from terp.cli import main

    root = project(tmp_path, {"app/a.py": _WRONG})
    assert "backend-calls" in {check.id for check in PROFILES["quick"]}
    with pytest.raises(SystemExit) as stopped:
        main(["verify", "--only", "backend-calls", "--root", str(root), "--format", "json"])
    assert stopped.value.code == 1
    (record,) = json.loads(capsys.readouterr().out)["checks"]
    assert record["id"] == "backend-calls" and "app/a.py:5" in record["output_tail"], record


def test_the_manifest_says_that_types_are_not_checked():
    """A green must not be read as "the types are right"."""
    stated = {entry["id"]: entry for entry in verify_manifest("quick")["not_checked_here"]}
    assert "python-types" in stated
    assert "backend-calls" in stated["python-types"]["reason"]


def test_the_guide_says_what_it_finds_and_what_it_does_not():
    from terp.cli.guide_testing import TOPIC

    assert "terp verify --only backend-calls" in TOPIC
    words = " ".join(TOPIC.split())
    for limit in (
        "a wrong type of argument", "a schema made without a required field", "a function behind a decorator",
        "cast(Any, ",
    ):
        assert limit in words, limit


def _python(root: pathlib.Path, *arguments: str, **variables: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *arguments],
        cwd=root, env={**os.environ, "PYTHONPATH": str(root), **variables}, capture_output=True, text=True, check=False,
    )
