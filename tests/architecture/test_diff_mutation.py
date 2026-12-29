"""``diff-mutation``: a change adds no mutant its tests miss, on the lines it writes (ADR 0232).

The verdicts are held end to end: a scratch Git project, a change on top of its last commit,
and the real mutmut run by the check. The ways the check refuses to reach a verdict are held one
by one, because each is a pass it must not give.
"""

from __future__ import annotations

import json
import pathlib
import re
import subprocess
import sys
from typing import Any

import pytest

from terp.cli import diff_mutation
from terp.cli.diff_mutation import (
    INSTALL,
    MutationError,
    change_base,
    changed_lines,
    judge,
    run_diff_mutation,
    scanned_roots,
    touched_functions,
    workspace,
)
from terp.cli.diff_mutation_lines import altered_lines

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"

PYPROJECT = """\
[project]
name = "scratch"
version = "0"

[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["."]
"""

CALC = """\
def add(a, b):
    return a + b


def unchecked(a, b):
    return a * b
"""


def _git(root: pathlib.Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
         "-C", str(root), *args],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def _write(root: pathlib.Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _project(
    root: pathlib.Path, files: dict[str, str] | None = None, *, repo: pathlib.Path | None = None
) -> pathlib.Path:
    """A committed project: an app with one tested and one untested function."""
    _write(root, {
        "pyproject.toml": PYPROJECT,
        ".gitignore": "secrets.txt\n",
        "app/__init__.py": "",
        "app/calc.py": CALC,
        "tests/test_calc.py": "from app.calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        **(files or {}),
    })
    repo = repo or root
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    return root


@pytest.fixture(autouse=True)
def _no_ci_base(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TERP_RULES_BASE_REF", raising=False)


def test_a_change_whose_every_mutant_a_test_notices_is_green(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The untested function the base already had is not this change's debt."""
    # Behaviour-only suites can still run with third-party pytest plugins disabled.
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    root = _project(tmp_path)
    _write(root, {
        "app/calc.py": CALC + "\n\ndef over(value, limit):\n    return value > limit\n",
        "tests/test_over.py": (
            "from app.calc import over\n\n\ndef test_over():\n"
            "    assert over(6, 5) and not over(5, 5) and not over(4, 5)\n"
        ),
    })
    code, report, extra = run_diff_mutation(root)
    assert (code, extra) == (0, {}), report
    assert "mutant(s) on the lines this change writes in 1 file(s), each detected by a test" in report
    assert f"change base {_git(root, 'rev-parse', 'HEAD')[:12]}" in report
    assert "carry no mutant" in report  # the `def` line is written and carries none


def test_a_test_root_that_does_not_exist_yet_is_not_handed_to_pytest(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A new app declares `app/tests` before it has any: pytest skips it, and so does the check."""
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    root = _project(tmp_path, {
        "pyproject.toml": PYPROJECT.replace('testpaths = ["tests"]', 'testpaths = ["tests", "app/tests"]'),
    })
    _write(root, {
        "app/calc.py": CALC + "\n\ndef over(value, limit):\n    return value > limit\n",
        "tests/test_over.py": (
            "from app.calc import over\n\n\ndef test_over():\n"
            "    assert over(6, 5) and not over(5, 5) and not over(4, 5)\n"
        ),
    })
    code, report, extra = run_diff_mutation(root)
    assert (code, extra) == (0, {}), report
    assert "each detected by a test" in report


def test_a_mutant_on_a_changed_line_no_test_notices_is_red_and_shown(tmp_path: pathlib.Path) -> None:
    root = _project(tmp_path)
    _write(root, {
        # An equivalent mutant: at value == ceiling both return the same number.
        "app/calc.py": CALC + "\n\ndef capped(value, ceiling):\n    if value > ceiling:\n"
        "        return ceiling\n    return value\n",
        "tests/test_capped.py": "from app.calc import capped\n\n\ndef test_capped():\n    assert capped(10, 5) == 5\n",
        # A file Git does not track yet is written whole, and nothing tests it.
        "app/fresh.py": "def double(a):\n    return a + a\n",
    })
    code, report, extra = run_diff_mutation(root)
    assert (code, extra) == (1, {}), report
    assert report.startswith("2 of 2 mutant(s) on the lines this change writes went unnoticed")
    assert "app/calc.py:10: app.calc.x_capped__mutmut_1 survived every test that runs it" in report
    assert "-    if value > ceiling:\n      +    if value >= ceiling:" in report
    assert "app/fresh.py:2: app.fresh.x_double__mutmut_1 no test runs it" in report
    # Every place once more, at the end, where the JSON envelope keeps it.
    assert (
        "All places no test notices (line, and how many when more than one):\n"
        "  app/calc.py: 10\n  app/fresh.py: 2\nEach is a change to a line"
    ) in report
    assert "Ran out of time" not in report
    assert "`# arch-allow-no-mutation-pragmas: <why the two are equivalent>`" in report
    assert "never an agent's" in report


def test_a_project_below_its_repository_root_judges_its_own_change(tmp_path: pathlib.Path) -> None:
    """In a monorepo the paths are the project's: a change there is judged, one beside it is not."""
    _write(tmp_path, {"app/calc.py": "def beside(a):\n    return a\n"})
    root = _project(tmp_path / "backend", repo=tmp_path)
    _write(tmp_path, {"app/calc.py": "def beside(a):\n    return a + 1\n"})
    _write(root, {"app/calc.py": CALC + "\n\ndef capped(value, ceiling):\n    if value > ceiling:\n"
                  "        return ceiling\n    return value\n"})
    assert changed_lines(root, change_base(root), ["app"]) == {"app/calc.py": {9, 10, 11, 12}}
    code, report, _extra = run_diff_mutation(root)
    assert code == 1, report
    assert "app/calc.py:10: app.calc.x_capped__mutmut_1 no test runs it" in report


def test_a_suite_that_runs_the_architecture_gate_is_judged_on_its_behaviour(tmp_path: pathlib.Path) -> None:
    """The gate reads source, which the copy holds mutated: every budgeted marker in a changed
    function is copied once per mutant, and the gate there would fail on what mutmut wrote."""
    gate = (
        "from terp.arch import assert_app_clean\n\n\n"
        "def test_architecture():\n    assert_app_clean('app', budget_path='escape-hatch-budget.json')\n"
    )
    marked = "    print(value)  # arch-allow-no-print: a scratch example of one budgeted marker\n"
    root = _project(tmp_path, {
        "tests/test_architecture.py": gate,
        "escape-hatch-budget.json": '{"arch-allow-no-print": 1}\n',
        "app/calc.py": CALC + "\n\ndef over(value, limit):\n" + marked + "    return value >= limit\n",
    })
    _write(root, {
        "app/calc.py": CALC + "\n\ndef over(value, limit):\n" + marked + "    return value > limit\n",
        "tests/test_over.py": (
            "from app.calc import over\n\n\ndef test_over():\n"
            "    assert over(3, 2) and not over(2, 2) and not over(1, 2)\n"
        ),
    })
    assert subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=root, capture_output=True, check=False
    ).returncode == 0
    code, report, _extra = run_diff_mutation(root)
    assert code == 0, report
    assert report.startswith("1 mutant(s) on the lines this change writes in 1 file(s), each detected by a test")
    assert "1 test module(s) that run the architecture gate left out of the run" in report


def test_source_inspection_and_mutated_behaviour_run_together(
    tmp_path: pathlib.Path, terp_source_root: pathlib.Path, pytestconfig: pytest.Config
) -> None:
    assert terp_source_root == pytestconfig.rootpath
    root = _project(tmp_path)
    _write(root, {
        "secrets.txt": "ignored",
        "app/calc.py": CALC + "\n\ndef over(a):\n    return a > 3\n",
        "tests/test_both.py": (
            "import terp.arch\nfrom app.calc import over\n\n"
            "def test_both(terp_source_root):\n"
            "    assert '__mutmut' not in (terp_source_root / 'app/calc.py').read_text()\n"
            "    assert '[tool.mutmut]' not in (terp_source_root / 'pyproject.toml').read_text()\n"
            "    assert not (terp_source_root / 'secrets.txt').exists()\n"
            "    assert not over(3) and over(4)\n"
        ),
    })
    code, report, _ = run_diff_mutation(root)
    assert code == 0 and "each detected by a test" in report, report


def test_a_change_under_a_nested_declared_root_is_judged(tmp_path: pathlib.Path) -> None:
    root = _project(tmp_path, {
        "pyproject.toml": PYPROJECT + '\n[tool.terp.arch]\ncompanions = ["services/worker"]\n',
        "services/__init__.py": "",
        "services/worker/__init__.py": "",
        "services/worker/jobs.py": "def run():\n    return 1\n",
    })
    _write(root, {"services/worker/jobs.py": "def run():\n    return 1\n\n\ndef capped(a):\n    return a > 3\n"})
    assert changed_lines(root, change_base(root), scanned_roots(root)) == {"services/worker/jobs.py": {5, 6}}
    code, report, _extra = run_diff_mutation(root)
    assert code == 1, report
    assert "services/worker/jobs.py:6: services.worker.jobs.x_capped__mutmut_1 no test runs it" in report


def test_a_path_with_a_space_is_read(tmp_path: pathlib.Path) -> None:
    """Git ends such a name with a tab in the diff header; the tab is not part of the name."""
    root = _project(tmp_path, {"app/my mod.py": "def f(a):\n    return a\n"})
    _write(root, {"app/my mod.py": "def f(a):\n    return a + 1\n"})
    assert changed_lines(root, change_base(root), ["app"]) == {"app/my mod.py": {2}}


def test_a_change_with_nothing_to_mutate_gives_no_verdict(tmp_path: pathlib.Path) -> None:
    """Applicable false: an assurance lane composed of it reads not-run, never passed."""
    root = _project(tmp_path)
    code, report, extra = run_diff_mutation(root)
    assert (code, extra) == (0, {"applicable": False})
    assert report.startswith("note: not applicable: this change writes no Python line under the scanned roots")
    # A constant, a test and a migration are not part of the question.
    _write(root, {
        "app/calc.py": "LIMIT = 5\n# The ceiling.\n\n" + CALC,
        "tests/test_more.py": "def test_more():\n    assert True\n",
        "app/migrations/versions/a1.py": "def upgrade():\n    return 1\n",
        "app/notes.txt": "not python\n",
    })
    code, report, extra = run_diff_mutation(root)
    assert (code, extra) == (0, {"applicable": False})
    assert "this change writes 1 changed line(s), none in a function mutmut mutates" in report


def test_a_test_is_where_pytest_collects_one_not_a_name(tmp_path: pathlib.Path) -> None:
    """A module named like a test is code to judge unless pytest collects tests where it sits."""
    root = _project(tmp_path)
    helper = "def helper():\n    return 1\n"
    _write(root, {
        "pyproject.toml": PYPROJECT.replace('testpaths = ["tests"]', 'testpaths = ["tests", "app/checks/"]'),
        "app/test_inline.py": helper,
        "app/conftest.py": helper,
        "app/tests/helpers.py": helper,
        "app/checks/test_x.py": "def test_x():\n    assert True\n",
        "app/checks/conftest.py": helper,
    })
    assert sorted(changed_lines(root, change_base(root), ["app"])) == [
        "app/conftest.py", "app/test_inline.py", "app/tests/helpers.py",
    ]
    (root / "pyproject.toml").write_text("[tool.pytest\n", encoding="utf-8")
    with pytest.raises(MutationError, match="pyproject.toml cannot be read as TOML"):
        changed_lines(root, change_base(root), ["app"])


def test_code_no_test_runs_at_all_is_red(tmp_path: pathlib.Path) -> None:
    """mutmut stops early when no test runs any function it mutated: every mutant is a finding."""
    root = _project(tmp_path, {"app/shapes.py": "def area(a, b):\n    return a * b\n"})
    _write(root, {"app/shapes.py": "def area(a, b):\n    return a * b\n\n\ndef side(a):\n    return a + 1\n"})
    code, report, _extra = run_diff_mutation(root)
    assert code == 1, report
    assert "app/shapes.py:6: app.shapes.x_side__mutmut_1 no test runs it" in report


def test_functions_mutmut_makes_no_mutant_of_give_no_verdict_and_are_named(tmp_path: pathlib.Path) -> None:
    """What mutmut does not mutate is named with the reason, never passed over in silence."""
    root = _project(tmp_path, {
        "app/shapes.py": "def area(a, b):\n    c = a * b\n    return c\n",
        "tests/test_shapes.py": "from app.shapes import area\n\n\ndef test_area():\n    assert area(2, 3) == 6\n",
    })
    _write(root, {"app/calc.py": CALC + (
        "\n\n@cache\ndef cached(a):\n    return a + 1\n"
        "\n\nclass Box:\n    class Lid:\n        def lift(self, a):\n            return a + 1\n"
    )})
    code, report, extra = run_diff_mutation(root)
    assert (code, extra) == (0, {"applicable": False}), report
    assert "none in a function mutmut mutates" in report
    assert ("Not judged, because mutmut makes no mutant of them: app/calc.py:9 cached (decorated), "
            "app/calc.py:16 Box.Lid.lift (a method of a nested class)") in report
    # A function mutmut reaches and finds nothing in to change.
    _write(root, {"app/calc.py": CALC + "\n\ndef noop(a):\n    pass\n"})
    code, report, extra = run_diff_mutation(root)
    assert (code, extra) == (0, {"applicable": False}), report
    assert "the 1 function(s) this change writes carry no mutant mutmut makes" in report
    assert "app/calc.py:9 noop (mutmut made no mutant of it)" in report
    _git(root, "checkout", "--", "app/calc.py")
    # The function has a mutant (`a * b`), but not on the line the change wrote.
    _write(root, {"app/shapes.py": "def area(a, b):\n    c = a * b\n    return (c)\n"})
    code, report, extra = run_diff_mutation(root)
    assert (code, extra) == (0, {"applicable": False}), report
    assert "no mutant mutmut makes touches the 1 changed line(s)" in report


def test_a_suite_that_cannot_run_in_the_copy_is_red(tmp_path: pathlib.Path) -> None:
    root = _project(tmp_path)
    _write(root, {
        "secrets.txt": "ignored by Git, so not in the copy\n",
        "app/calc.py": CALC + "\n\ndef triple(a):\n    return a * 3\n",
        "tests/test_reads.py": (
            "import pathlib\n\n\ndef test_reads():\n"
            "    assert pathlib.Path('secrets.txt').read_text()\n"
        ),
    })
    code, report, _extra = run_diff_mutation(root)
    assert code == 1
    assert "mutmut could not run this project's suite in the copy it mutates" in report
    assert "uv run pytest -x -- tests/test_reads.py::test_reads" in report
    assert "uv run terp verify --profile full --only diff-mutation" in report


@pytest.mark.parametrize(
    ("spec", "version", "said"),
    [
        (None, None, "mutmut is not installed"),
        (object(), "3.9.4", "mutmut 3.9.4 is installed"),
        (object(), "4.0.0", "mutmut 4.0.0 is installed"),
        (object(), "unknown", "mutmut unknown is installed"),
    ],
)
def test_a_missing_or_unsupported_mutmut_is_red_and_names_the_install(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, spec, version, said
) -> None:
    monkeypatch.setattr(diff_mutation.importlib.util, "find_spec", lambda name: spec)
    monkeypatch.setattr(diff_mutation.importlib.metadata, "version", lambda name: version)
    code, report, _extra = run_diff_mutation(tmp_path)
    assert code == 1
    assert said in report and INSTALL in report


@pytest.mark.parametrize(
    ("setup", "said"),
    [
        ("plain directory", "this project is not a Git checkout"),
        ("own mutmut table", "pyproject.toml declares [tool.mutmut]"),
        ("unknown base", "Cannot resolve rule comparison ref"),
        ("missing root", "declares 'control_plane' but"),
        ("unparsable", "app/broken.py does not parse as Python, so no mutant can be made of it: `python -m py_compile app/broken.py`"),
        ("not utf-8", "app/latin.py cannot be read as UTF-8 text"),
        ("quoted path", "Git wrote a path this check cannot read"),
    ],
)
def test_a_change_the_check_cannot_read_is_red(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, setup: str, said: str
) -> None:
    if setup == "plain directory":
        root = tmp_path
    else:
        root = _project(tmp_path)
        edit = CALC + "\n\ndef triple(a):\n    return a * 3\n"
        if setup == "own mutmut table":
            _write(root, {"pyproject.toml": PYPROJECT + "\n[tool.mutmut]\ndo_not_mutate = ['app/*']\n", "app/calc.py": edit})
        elif setup == "unknown base":
            monkeypatch.setenv("TERP_RULES_BASE_REF", "no-such-ref")
        elif setup == "missing root":
            _write(root, {"pyproject.toml": PYPROJECT + '\n[tool.terp.arch]\napp_packages = ["control_plane"]\n'})
        elif setup == "unparsable":
            _write(root, {"app/broken.py": "def (:\n"})
        elif setup == "not utf-8":
            (root / "app" / "latin.py").write_bytes(b"def f():\n    return '\xe9'\n")
        else:
            _write(root, {'app/we"ird.py': "def f():\n    return 1\n"})
            _git(root, "add", "-A")
    code, report, _extra = run_diff_mutation(root)
    assert code == 1, report
    assert report.startswith("diff-mutation cannot judge this change: ")
    assert said in report


def test_the_change_base_is_the_rule_checks_and_the_empty_tree_without_one(tmp_path: pathlib.Path) -> None:
    unborn = tmp_path / "unborn"
    unborn.mkdir()
    _git(unborn, "init", "-q", "-b", "main")
    assert change_base(unborn) == EMPTY_TREE
    # One commit on a branch no default-branch name matches: the change is the uncommitted one.
    trunk = tmp_path / "trunk"
    trunk.mkdir()
    _git(trunk, "init", "-q", "-b", "trunk")
    _write(trunk, {"app/calc.py": CALC})
    _git(trunk, "add", "-A")
    _git(trunk, "commit", "-qm", "only")
    assert change_base(trunk) == _git(trunk, "rev-parse", "HEAD")
    # A second commit: the change is the last commit, measured from its parent.
    _write(trunk, {"app/calc.py": CALC + "\n\ndef more(a):\n    return a - 1\n"})
    _git(trunk, "commit", "-qam", "more")
    base = change_base(trunk)
    assert base == _git(trunk, "rev-parse", "HEAD~1")
    assert changed_lines(trunk, base, ["app"]) == {"app/calc.py": {9, 10}}
    with pytest.raises(MutationError, match="git diff failed: fatal: bad object"):
        changed_lines(trunk, "0" * 40, ["app"])


def test_without_git_the_check_says_to_install_it(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(diff_mutation.shutil, "which", lambda name: None)
    with pytest.raises(MutationError, match="reads the change from Git: install Git"):
        changed_lines(tmp_path, EMPTY_TREE, ["app"])


SHAPES = """\
import sys


def top(a):
    def helper():
        return a + 2
    return helper() + 1


@decorate
def handler(a):
    return a + 1


class Outer:
    def method(self, a):
        return a - 1

    @staticmethod
    def stat(a):
        return a * 2

    @property
    def prop(self):
        return 1 + 1

    def __new__(cls):
        return super().__new__(cls) or 1 + 1

    class Inner:
        def deep(self, a):
            return a + 2

    if sys.version_info > (3,):
        def maybe(self):
            return 3 + 1


if sys.version_info > (3,):
    def conditional(a):
        return a or 1

try:
    def tried(a):
        return a + 1
except ImportError:
    pass


async def later(a):
    return a + 1
"""


@pytest.mark.parametrize("path", ["app/jobs/__init__.py", "app/jobs/shapes.py", "src/lib/shapes.py"])
def test_the_functions_mutated_are_mutmut_s_own_by_its_own_names(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    """Held against mutmut itself, so a release that mutates more or less fails here."""
    from mutmut import configuration
    from mutmut.mutation.file_mutation import mutate_file_contents
    from mutmut.utils.format_utils import get_mutant_name

    _write(tmp_path, {"pyproject.toml": '[tool.mutmut]\nsource_paths = ["app"]\n', "app/__init__.py": ""})
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(configuration, "_config", None)
    made = mutate_file_contents(path, SHAPES).mutant_names
    every = set(range(1, SHAPES.count("\n") + 1))
    mutated, unmutated = touched_functions(SHAPES, path, every)
    assert set(mutated) == {
        get_mutant_name(pathlib.Path(path), name.partition("__mutmut_")[0]) for name in made
    }
    assert [(name, why) for _line, name, why in unmutated] == [
        ("handler", "decorated"),
        ("Outer.prop", "decorated"),
        ("Outer.__new__", "mutmut never mutates it"),
        ("Outer.Inner.deep", "a method of a nested class"),
        ("Outer.maybe", "defined under a statement mutmut does not enter"),
        ("conditional", "defined under a statement mutmut does not enter"),
        ("tried", "defined under a statement mutmut does not enter"),
    ]
    # Only the functions holding a changed line, the decorator's line included.
    mutated, unmutated = touched_functions(SHAPES, path, {6, 10})
    assert [name.rpartition(".")[2] for name in mutated] == ["x_top"]
    assert unmutated == [(10, "handler", "decorated")]


def _record(where: pathlib.Path, codes: dict[int, int | None], *, until: dict[int, int] | None = None) -> None:
    """mutmut's record of ``app/calc.py`` with one mutant on each line, ended with that code. The
    span of one in *until* goes on to that line."""
    until = until or {}
    meta = where / "mutants" / "app" / "calc.py.meta"
    meta.parent.mkdir(parents=True, exist_ok=True)
    meta.write_text(json.dumps({
        "exit_code_by_key": {f"app.calc.x_f__mutmut_{line}": code for line, code in codes.items()},
        "source_span_by_key": {f"app.calc.x_f__mutmut_{line}": [line, 4, until.get(line, line), 9] for line in codes},
    }), encoding="utf-8")


def test_judge_reads_every_mutant_on_a_changed_line(tmp_path: pathlib.Path) -> None:
    """A mutant the run never named is judged too: a missing verdict is not a pass. mutmut's own
    place stands for one whose altered lines nobody read (11), and only then (14)."""
    _record(tmp_path, {2: 1, 3: 0, 4: 5, 5: 33, 6: None, 7: 34, 8: 99, 11: 0, 14: 0}, until={11: 12, 14: 16})
    judged, unmutated, findings, _unfinished = judge(
        tmp_path, {"app/calc.py": {2, 3, 4, 5, 6, 7, 8, 9, 12, 16}}, {"app.calc.x_f__mutmut_14": (14, 14)}
    )
    assert (judged, unmutated) == (8, 2)
    assert [(line, status) for _path, line, _key, status in findings] == [
        (3, "survived every test that runs it"),
        (4, "no test runs it"),
        (5, "no test runs it"),
        (6, "was not run"),
        (7, "was skipped"),
        (8, "ended with exit code 99"),
        (12, "survived every test that runs it"),
    ]
    assert findings[0][:3] == ("app/calc.py", 3, "app.calc.x_f__mutmut_3")
    (tmp_path / "mutants" / "app" / "calc.py.meta").write_text("{}", encoding="utf-8")
    with pytest.raises(MutationError, match="mutmut left no readable record of app/calc.py's mutants"):
        judge(tmp_path, {"app/calc.py": {2}}, {})


def test_a_mutant_a_test_failed_on_crashed_or_never_ends_is_caught(tmp_path: pathlib.Path) -> None:
    """-27 is SIGPROF, which ends a test that used far more processor time than it ever took."""
    _record(tmp_path, {1: 1, 2: 3, 3: -11, 4: -27})
    judged, _unmutated, findings, unfinished = judge(tmp_path, {"app/calc.py": {1, 2, 3, 4}}, {})
    assert (judged, findings, list(unfinished)) == (4, [], [])


@pytest.mark.parametrize("code", [24, 36, 152, 255, -24, -9])
def test_a_mutant_the_machine_stopped_has_no_verdict(tmp_path: pathlib.Path, code: int) -> None:
    """The clock ran out, or the system ended the process for its memory: neither is a test's doing."""
    _record(tmp_path, {1: 1, 2: code, 3: 0})
    judged, _unmutated, findings, unfinished = judge(tmp_path, {"app/calc.py": {1, 2, 3}}, {})
    assert judged == 3
    assert [line for _path, line, _key, _status in findings] == [3]
    assert unfinished == [("app/calc.py", 2)]


class _Runs:
    """Every ``mutmut run`` the check started: what it was handed, and each mutant's exit code."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.args: list[tuple[str, ...]] = []
        self.codes: dict[str, int | None] = {}
        real = diff_mutation._mutmut

        def mutmut(where: pathlib.Path, *args: str, **more: object) -> subprocess.CompletedProcess[str]:
            done = real(where, *args, **more)
            if args[0] == "run":
                self.args.append(args)
                for meta in (where / "mutants").rglob("*.meta"):
                    self.codes.update(json.loads(meta.read_text(encoding="utf-8"))["exit_code_by_key"])
            return done

        monkeypatch.setattr(diff_mutation, "_mutmut", mutmut)

    def ended(self) -> list[int]:
        """The exit code of each mutant that ran, and nothing for one that was only made."""
        return sorted(code for code in self.codes.values() if code is not None)


@pytest.fixture
def runs(monkeypatch: pytest.MonkeyPatch) -> _Runs:
    return _Runs(monkeypatch)


#: A scratch project's own ``conftest.py``: the limits a mutant's test gets, short enough to wait
#: for. mutmut imports it before the first mutant's process, which inherits what it sets. The
#: memory limit here is a net for the machine these tests run on, whatever the check itself does.
SHORT_LIMITS = """\
import resource
import sys

resource.setrlimit(resource.RLIMIT_DATA, (1024 * 1024 * 1024, resource.getrlimit(resource.RLIMIT_DATA)[1]))
clock = sys.modules.get("terp.core._testing_clock")
if clock is not None:
    clock.LEAST = 0.5
    clock.ROOM = 64 * 1024 * 1024
"""

LOOPS = """\
def pages(total, size):
    count = 0
    at = 0
    while at < total:
        count += 1
        at += size
    return count


def filled(total, size):
    rows = []
    at = 0
    while at < total:
        rows.append(at)
        at += size
    return rows


def prepared(total, size):
    rows = []
    at = 0
    while at < total:
        rows.append({at: size})
        at += size
    return rows
"""


def test_a_loop_that_never_ends_is_caught_however_long_the_clock_allows(
    tmp_path: pathlib.Path, runs: _Runs
) -> None:
    """The mutants of ``at += size`` never leave the loop, and some of them fill a list as well: in
    a test, or in the fixture that prepares one."""
    root = _project(tmp_path, {
        "app/loops.py": LOOPS.replace("at += size", "at = at + size + 0"),
        "tests/conftest.py": SHORT_LIMITS,
        "tests/test_loops.py": (
            "import pytest\n\nfrom app.loops import filled, pages, prepared\n\n\n"
            "def test_pages():\n    assert pages(5, 2) == 3\n\n\n"
            "def test_filled():\n    assert filled(5, 2) == [0, 2, 4]\n\n\n"
            "@pytest.fixture\ndef rows():\n    return prepared(5, 2)\n\n\n"
            "def test_prepared(rows):\n    assert rows == [{0: 2}, {2: 2}, {4: 2}]\n"
        ),
    })
    _write(root, {"app/loops.py": LOOPS})
    code, report, _extra = run_diff_mutation(root)
    assert code == 0, report
    assert "each detected by a test" in report
    ended = {key: status for key, status in runs.codes.items() if status is not None}
    # The processor time ended the one, and a MemoryError failed the tests of the others.
    assert sorted(set(ended.values())) == [-27, 1], ended
    assert {key.rpartition(".")[2].partition("__")[0] for key, status in ended.items() if status == -27} == {"x_pages"}


def test_a_wait_that_never_ends_has_no_verdict_and_says_what_to_do(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, runs: _Runs
) -> None:
    """It uses no processor time, so only the clock stops it, as it stops a test on a busy machine."""
    assert hasattr(diff_mutation, "_CLOCK_S"), "mutmut's own limit is not set by the check"
    monkeypatch.setattr(diff_mutation, "_CLOCK_S", 0.2)
    root = _project(tmp_path, {"tests/conftest.py": SHORT_LIMITS})
    _write(root, {
        "app/calc.py": CALC + "\n\ndef wait_for(event):\n    return event.wait(timeout=0.01)\n",
        "tests/test_wait.py": (
            "import threading\n\nfrom app.calc import wait_for\n\n\ndef test_wait():\n"
            "    assert wait_for(threading.Event()) is False\n"
        ),
    })
    code, report, extra = run_diff_mutation(root)
    assert (code, extra) == (1, {}), report
    assert -24 in runs.codes.values(), runs.codes
    first, _, rest = report.partition("\n")
    assert "ran out of time or memory" in first
    assert "Ran out of time or memory, so nobody knows whether a test notices them:\n  app/calc.py: 10" in rest
    assert "`terp verify --profile full --only diff-mutation` again when less is running" in rest
    assert rest.endswith("fills the\nmemory: give that wait or that loop a limit, so that the test fails.")
    assert "waits for something that no longer comes, never ends, or fills the" in rest
    # Never called unnoticed: whatever else is on the line, this one is not in that list.
    unnoticed = sum(status == 0 for status in runs.codes.values())
    assert (f"{unnoticed} of" in first and "went unnoticed" in first) == bool(unnoticed)


def test_a_change_with_no_other_answer_than_a_time_out_is_red(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, runs: _Runs
) -> None:
    """The one mutant, ``event.wait(None)``, never comes back: no gap to name, and no pass either."""
    monkeypatch.setattr(diff_mutation, "_CLOCK_S", 0.2)
    root = _project(tmp_path, {"tests/conftest.py": SHORT_LIMITS})
    _write(root, {
        "app/calc.py": CALC + "\n\ndef wait_for(event, limit):\n    return event.wait(limit)\n",
        "tests/test_wait.py": (
            "import threading\n\nfrom app.calc import wait_for\n\n\ndef test_wait():\n"
            "    assert wait_for(threading.Event(), 0.01) is False\n"
        ),
    })
    code, report, extra = run_diff_mutation(root)
    assert runs.ended() == [-24], runs.codes
    assert (code, extra) == (1, {}), report
    assert report.startswith(
        "1 of 1 mutant(s) on the lines this change writes ran out of time or memory, so there is no verdict on them"
    )
    assert "unnoticed" not in report and "detected by a test" not in report


def test_a_mutant_that_starts_above_the_changed_line_is_asked_about(tmp_path: pathlib.Path, runs: _Runs) -> None:
    """The change writes the second line of an expression; its mutant starts on the first."""
    before = "\n\ndef over(value, limit):\n    return (\n        value\n        < limit\n    )\n"
    root = _project(tmp_path, {
        "app/calc.py": CALC + before,
        "tests/test_over.py": "from app.calc import over\n\n\ndef test_over():\n    over(6, 5)\n",
    })
    _write(root, {"app/calc.py": CALC + before.replace("< limit", "> limit")})
    assert changed_lines(root, change_base(root), ["app"]) == {"app/calc.py": {12}}
    code, report, _extra = run_diff_mutation(root)
    assert code == 1, report
    assert "app/calc.py:12: app.calc.x_over__mutmut_1 survived every test that runs it" in report
    assert runs.codes["app.calc.x_over__mutmut_1"] == 0


#: Three of the arguments have no test. A change that adds a fourth did not write them.
CALLED = """

def note(text, *, loud, deep, times=1):
    return dict(
        text=text,
        loud=loud,
        # How low the voice goes.
        deep=deep,
    )
"""


def test_an_argument_added_to_a_call_does_not_answer_for_the_ones_beside_it(
    tmp_path: pathlib.Path, runs: _Runs
) -> None:
    """mutmut gives the whole call as the place of every argument it leaves out or empties, and an
    app that adds one line to ``create_app(...)`` in ``app/main.py`` did not write the others."""
    root = _project(tmp_path, {
        "app/calc.py": CALC + CALLED,
        "tests/test_note.py": (
            "from app.calc import note\n\n\ndef test_note():\n"
            "    assert note('a', loud=True, deep=False, times=3).get('times', 3) == 3\n"
        ),
    })
    _write(root, {"app/calc.py": CALC + CALLED.replace("        deep=deep,\n", "        deep=deep,\n        times=times,\n")})
    assert changed_lines(root, change_base(root), ["app"]) == {"app/calc.py": {15}}
    code, report, _extra = run_diff_mutation(root)
    assert code == 1, report
    # Emptied, renamed or left out: the three ways to spoil the one line the change wrote.
    assert len(runs.ended()) == 3, runs.codes
    assert {place.split(":")[1] for place in re.findall(r"app/calc\.py:\d+(?=: app)", report)} == {"15"}
    assert "loud" not in "".join(line for line in report.splitlines() if line.strip().startswith("-"))


#: Every shape a mutant's place is read from: comments and a blank line above the function, a
#: method beside one of the same text, one line, type parameters, equal arguments, a removed case,
#: an operator after a line break.
PLACED = """\
# Above.

def plain(a, b):
    return dict(
        one=a,
        # Between.
        two=b,
    )


class First:
    @staticmethod
    def same(a):
        return max(
            a,
            0,
        )


class Second:
    @staticmethod
    # Not x_same.
    def same(a):
        return max(
            a,
            0,
        )

    def short(self, a): return a + 1


def generic[T](
    a: T,
    b: int = 3,
):
    return [
        a,
        b,
    ]


def twice(a):
    return max(
        a,
        a,
        0,
    )


def chosen(a):
    match a:
        case 1:
            return "one"
        case 2:
            return "two"


def held(a):
    return (
        a
        in (1, 2)
    )
"""


def _altered(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, source: str) -> tuple[Any, dict[str, tuple[int, int]]]:
    from mutmut import configuration
    from mutmut.mutation.file_mutation import mutate_file_contents

    _write(tmp_path, {"pyproject.toml": '[tool.mutmut]\nsource_paths = ["app"]\n', "app/__init__.py": ""})
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(configuration, "_config", None)
    made = mutate_file_contents("app/placed.py", source)
    return made, altered_lines(source, made)


@pytest.mark.parametrize("end", ["\n", ""])
def test_a_mutant_s_place_is_the_lines_it_alters(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, end: str
) -> None:
    source = PLACED.removesuffix("\n") + end
    made, altered = _altered(tmp_path, monkeypatch, source)
    assert set(altered) == set(made.source_span_by_mutant_name)
    places: dict[str, set[tuple[int, int]]] = {}
    for name, lines in altered.items():
        places.setdefault(name.partition("__mutmut_")[0], set()).add(lines)
        span = made.source_span_by_mutant_name[name]
        assert span.start_line <= lines[0] <= lines[1] <= span.end_line, name
    # An argument left out takes the comment below it along, and the last one moves the bracket.
    assert places["x_plain"] == {(5, 5), (7, 7), (5, 6), (7, 8)}
    assert places["xǁFirstǁsame"] == {(15, 15), (16, 16), (16, 17)}
    assert places["xǁSecondǁsame"] == {(25, 25), (26, 26), (26, 27)}
    assert places["xǁSecondǁshort"] == {(29, 29)}
    assert places["x_generic"] == {(34, 34)}
    # Which of two equal lines is gone cannot be told, so both are asked about.
    assert places["x_twice"] == {(44, 44), (45, 45), (44, 45), (46, 46), (46, 47)}
    assert places["x_chosen"] >= {(52, 53), (54, 55)}
    assert places["x_held"] == {(61, 61)}


def test_a_mutant_whose_place_cannot_be_read_keeps_mutmut_s_own(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It asks about more lines then, and never about fewer."""
    made, _altered_lines = _altered(tmp_path, monkeypatch, PLACED)
    moved = altered_lines(PLACED.replace("    ", "  "), made)
    assert moved["x_plain__mutmut_1"] == (4, 8)


@pytest.mark.parametrize("changed", [{7, 16, 29, 34, 45, 54, 61}, {44}, {55}])
def test_narrow_generation_preserves_the_mutations_of_each_edited_line(tmp_path, monkeypatch, changed):
    """Compare the actual replacements, since each function is numbered afresh."""
    from mutmut.mutation import file_mutation

    from terp.cli.diff_mutation_lines import candidates

    all_copies, _ = _altered(tmp_path, monkeypatch, PLACED)
    few, _, _ = candidates(file_mutation, "app/placed.py", PLACED, changed)

    def selected(copies):
        source = copies.code.splitlines()
        found = []
        for key, (first, last) in altered_lines(PLACED, copies).items():
            if changed.isdisjoint(range(first, last + 1)):
                continue
            span = copies.line_span_by_function_name[key]
            body = "\n".join(source[span.start - 1:span.end])
            found.append((first, last, body.replace(key, key.partition("__mutmut_")[0])))
        return sorted(found)

    assert len(few.mutant_names) < len(all_copies.mutant_names)
    assert selected(few) == selected(all_copies) != []


#: Of its two mutants, ``>=`` and the number moved by one, the test below notices neither.
HALF_TESTED = CALC + "\n\ndef many(value):\n    return value > 1\n"


def test_a_program_a_test_starts_is_not_what_fails_on_a_mutant(tmp_path: pathlib.Path, runs: _Runs) -> None:
    """The program inherits the memory limit of the test. It holds as much on the untouched code."""
    root = _project(tmp_path, {"tests/conftest.py": SHORT_LIMITS})
    _write(root, {
        "app/calc.py": HALF_TESTED,
        "tests/test_many.py": (
            "import subprocess\nimport sys\n\nfrom app.calc import many\n\n\ndef test_many():\n"
            "    program = 'print(len(bytearray(400 * 1024 * 1024)))'\n"
            "    assert subprocess.run([sys.executable, '-c', program], capture_output=True).returncode == 0\n"
            "    assert many(5)\n"
        ),
    })
    code, report, _extra = run_diff_mutation(root)
    assert runs.ended() == [0, 0], runs.codes
    assert code == 1, report


def test_a_process_with_a_memory_limit_of_its_own_still_gives_verdicts(tmp_path: pathlib.Path, runs: _Runs) -> None:
    """A service or a container can set one that no process may pass."""
    root = _project(tmp_path, {"tests/conftest.py": (
        "import resource\nimport sys\n\n"
        "resource.setrlimit(resource.RLIMIT_DATA, (700 * 1024 * 1024, 700 * 1024 * 1024))\n"
        "sys.modules['terp.core._testing_clock'].ROOM = 1024 * 1024 * 1024\n"
    )})
    _write(root, {
        "app/calc.py": HALF_TESTED,
        "tests/test_many.py": "from app.calc import many\n\n\ndef test_many():\n    assert many(5)\n",
    })
    code, report, _extra = run_diff_mutation(root)
    assert runs.ended() == [0, 0], runs.codes
    assert code == 1, report


def test_a_slow_test_on_the_untouched_code_turns_nothing_red(tmp_path: pathlib.Path) -> None:
    """mutmut runs the suite twice before the first mutant; the second run is slow here."""
    root = _project(tmp_path, {
        "tests/conftest.py": SHORT_LIMITS + (
            "\nimport os\nimport time\n\nimport pytest\n\n\n@pytest.fixture\ndef slow():\n"
            "    os.environ['RUNS'] = str(int(os.environ.get('RUNS', '0')) + 1)\n"
            "    until = time.process_time() + (1.5 if os.environ['RUNS'] == '2' else 0)\n"
            "    while time.process_time() < until:\n        pass\n"
        ),
    })
    _write(root, {
        "app/calc.py": CALC + "\n\ndef over(value, limit):\n    return value > limit\n",
        "tests/test_over.py": (
            "from app.calc import over\n\n\ndef test_over(slow):\n"
            "    assert over(6, 5) and not over(5, 5) and not over(4, 5)\n"
        ),
    })
    code, report, _extra = run_diff_mutation(root)
    assert code == 0, report


STEPS = """\
def steps(value, limit):
    first = value + 1
    return first > limit
"""
STEPS_TEST = (
    "from app.steps import steps\n\n\ndef test_steps():\n"
    "    assert steps(5, 5) and not steps(4, 5) and not steps(3, 5)\n"
)


def test_only_the_mutants_of_the_changed_lines_run_on_the_cpus_there_are(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, runs: _Runs
) -> None:
    monkeypatch.setattr(diff_mutation, "usable_cpus", lambda: 3, raising=False)
    root = _project(tmp_path, {
        "app/steps.py": STEPS.replace("first > limit", "limit < first"), "tests/test_steps.py": STEPS_TEST,
    })
    _write(root, {
        "app/steps.py": STEPS,
        # Every mutant of this one is asked about, so its function is named, not each mutant.
        "app/calc.py": CALC + "\n\ndef over(value, limit):\n    return value > limit\n",
        "tests/test_over.py": (
            "from app.calc import over\n\n\ndef test_over():\n"
            "    assert over(6, 5) and not over(5, 5) and not over(4, 5)\n"
        ),
    })
    code, report, _extra = run_diff_mutation(root)
    assert code == 0, report
    (args,) = runs.args
    ran = {key for key, status in runs.codes.items() if status is not None}
    assert {key.partition("__mutmut_")[0] for key in ran} == {"app.steps.x_steps", "app.calc.x_over"}
    # Neither the earlier addition nor the unchanged functions in calc.py need
    # generated copies. The comparison is the only mutant in each function.
    assert len(ran) == 2 and set(runs.codes) == ran, runs.codes
    assert args[:3] == ("run", "--max-children", "3")
    assert set(args[3:]) == {"app.calc.x_over__mutmut_*", "app.steps.x_steps__mutmut_*"}


def test_an_unchanged_function_is_not_expanded_even_when_nothing_tests_the_edit(
    tmp_path: pathlib.Path, runs: _Runs
) -> None:
    root = _project(tmp_path)
    _write(root, {"app/calc.py": CALC.replace("a * b", "a - b")})
    code, report, _ = run_diff_mutation(root)
    assert code == 1 and "no test runs it" in report, report
    assert set(runs.codes) == {"app.calc.x_unchecked__mutmut_1"}


def test_a_change_no_mutant_touches_starts_no_test(tmp_path: pathlib.Path, runs: _Runs) -> None:
    root = _project(tmp_path, {
        "app/steps.py": STEPS.replace("return first > limit", "ok = first > limit\n    return ok"),
        "tests/test_steps.py": STEPS_TEST,
    })
    _write(root, {"app/steps.py": STEPS.replace("return first > limit", "ok = first > limit\n    return (ok)")})
    code, report, extra = run_diff_mutation(root)
    assert (code, extra) == (0, {"applicable": False}), report
    assert "no mutant mutmut makes touches the 1 changed line(s)" in report
    assert runs.args == []


def test_the_wording_of_a_text_is_not_asked_about(tmp_path: pathlib.Path, runs: _Runs) -> None:
    root = _project(tmp_path, {"app/words.py": "def word():\n    return 'Not found'\n"})
    _write(root, {"app/words.py": "def word():\n    return 'Nothing found'\n"})
    code, report, extra = run_diff_mutation(root)
    assert (code, extra) == (0, {"applicable": False}), report
    assert "the wording of a text aside" in report
    assert runs.args == []


def test_a_text_in_a_condition_is_still_asked_about(tmp_path: pathlib.Path) -> None:
    """``==`` against ``!=`` is a question about behaviour, whatever the text says."""
    root = _project(tmp_path)
    _write(root, {
        "app/calc.py": CALC + "\n\ndef paid(status, total):\n    if status == 'paid':\n"
        "        return 0\n    return total\n",
        "tests/test_paid.py": (
            "from app.calc import paid\n\n\ndef test_paid():\n    paid('paid', 5)\n    assert paid('open', 0) == 0\n"
        ),
    })
    code, report, _extra = run_diff_mutation(root)
    assert code == 1, report
    assert "-    if status == 'paid':\n      +    if status != 'paid':" in report
    assert "'XXpaidXX'" not in report and "'PAID'" not in report


def test_every_place_is_listed_at_the_end_however_many_there_are(tmp_path: pathlib.Path) -> None:
    from terp.cli.verify import _OUTPUT_TAIL_CHARS

    root = _project(tmp_path)
    _write(root, {"app/many.py": "".join(f"def f{n}(a):\n    return a > {n}\n\n\n" for n in range(30))})
    code, report, _extra = run_diff_mutation(root)
    assert code == 1
    kept = report[-_OUTPUT_TAIL_CHARS:]
    places = kept.partition("All places no test notices")[2]
    listed = places.partition("app/many.py: ")[2].partition("\n")[0]
    # Two mutants on each line: `>` for `>=` and the number moved by one.
    assert listed == ", ".join(f"{2 + 4 * n} (2)" for n in range(30))
    assert report.count(" no test runs it\n") == 10
    assert "more, in the list below" in report
    assert "Write the test that tells the two apart" in places


def test_a_red_report_also_names_what_mutmut_makes_no_mutant_of(tmp_path: pathlib.Path) -> None:
    root = _project(tmp_path)
    _write(root, {
        "app/calc.py": CALC.replace("a * b", "a - b"),
        "app/routes.py": "import functools\n\n\n@functools.cache\ndef handler(a):\n    return a + 1\n",
    })
    code, report, _extra = run_diff_mutation(root)
    assert code == 1
    aside = "\nNot judged, because mutmut makes no mutant of them: app/routes.py:4 handler (decorated)\nAll places"
    assert aside in report


@pytest.mark.parametrize(
    ("program", "said"),
    [
        ("raise SystemExit('no such module')", "mutmut could not list the mutants of the changed files"),
        ("{list}\nmade['app/calc.py']['lines']['app.calc.x_over__mutmut_99'] = [10, 10]\nprint(json.dumps(made))",
         "so some have no verdict"),
        ("{list}\nmade['app/calc.py']['spans']['app.calc.x_over__mutmut_1'] = [1, 0, 1, 2]\nprint(json.dumps(made))",
         "mutmut generated different mutants"),
    ],
)
def test_a_list_mutmut_cannot_give_or_does_not_run_is_red(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, program: str, said: str
) -> None:
    listing = getattr(diff_mutation, "_LIST", None)
    assert listing is not None, "the check does not ask mutmut which mutants it makes"
    monkeypatch.setattr(diff_mutation, "_LIST", program.replace("{list}", listing.replace("print(json.dumps(made))", "")))
    root = _project(tmp_path)
    _write(root, {
        "app/calc.py": CALC + "\n\ndef over(value, limit):\n    return value > limit\n",
        "tests/test_over.py": (
            "from app.calc import over\n\n\ndef test_over():\n"
            "    assert over(6, 5) and not over(5, 5) and not over(4, 5)\n"
        ),
    })
    code, report, _extra = run_diff_mutation(root)
    assert code == 1, report
    assert report.startswith("diff-mutation cannot judge this change: ")
    assert said in report


def test_the_copy_holds_what_git_would_track_and_terp_s_configuration(tmp_path: pathlib.Path) -> None:
    root = _project(tmp_path / "project")
    (root / "pyproject.toml").unlink()
    (root / "app" / "calc.py").unlink()
    _write(root, {"mutants/app/stale.py": "x = 1\n", "app/new.py": "y = 2\n"})
    _write(root, {
        # The architecture gate reads the app's source, which the copy holds mutated.
        "tests/test_architecture.py": "from terp.arch import assert_app_clean\n",
        "tests/deep/test_rules.py": "import terp.arch.rules\n",
        # Neither of these is the gate.
        "tests/test_archive.py": "from terp.archive import shelve\n",
        "tests/test_broken.py": "def (:\n",
        "tests/helpers.py": "from terp.arch import assert_app_clean\n",
    })
    into = tmp_path / "copy"
    assert workspace(root, into, ["app/new.py"]) == ["tests/deep/test_rules.py", "tests/test_architecture.py"]
    assert not (into / "mutants").exists() and not (into / "app" / "calc.py").exists()
    assert (into / "app" / "new.py").read_text(encoding="utf-8") == "y = 2\n"
    written = (into / "pyproject.toml").read_text(encoding="utf-8")
    assert 'source_paths = ["app/new.py"]' in written
    assert 'also_copy = [".gitignore", "app", "tests"]' in written
    assert 'pytest_add_cli_args_test_selection = ["tests"]' in written
    assert ('pytest_add_cli_args = ["-p", "no:cacheprovider", "-p", "terp.core._testing_clock", "--ignore=tests/deep/test_rules.py", '
            '"--ignore=tests/test_architecture.py"]') in written
    # No mutant that only changes a text, and a limit on the clock far beyond a healthy test.
    assert 'disable_mutation_types = ["string.wrap", "string.lower", "string.upper"]' in written
    assert "timeout_constant = 10.0" in written


def test_terp_verify_runs_it_in_the_full_profile(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from terp.cli import main

    root = _project(tmp_path)
    with pytest.raises(SystemExit) as exited:
        main(["verify", "--profile", "full", "--only", "diff-mutation", "--root", str(root), "--format", "json"])
    assert exited.value.code == 0
    (record,) = json.loads(capsys.readouterr().out)["checks"]
    assert (record["id"], record["ok"], record["applicable"]) == ("diff-mutation", True, False)
