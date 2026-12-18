"""``diff-mutation``: a change adds no mutant its tests miss, on the lines it writes (ADR 0232).

The verdicts are held end to end: a scratch Git project, a change on top of its last commit,
and the real mutmut run by the check. The ways the check refuses to reach a verdict are held one
by one, because each is a pass it must not give.
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys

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


def test_a_mutant_on_a_changed_line_no_test_notices_is_red_and_shown(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    _write(root, {
        # An equivalent mutant: at value == ceiling both return the same number.
        "app/calc.py": CALC + "\n\ndef capped(value, ceiling):\n    if value > ceiling:\n"
        "        return ceiling\n    return value\n",
        "tests/test_capped.py": "from app.calc import capped\n\n\ndef test_capped():\n    assert capped(10, 5) == 5\n",
        # A file Git does not track yet is written whole, and nothing tests it.
        "app/fresh.py": "def double(a):\n    return a + a\n",
    })
    monkeypatch.setattr(diff_mutation, "_SHOWN", 1)
    code, report, extra = run_diff_mutation(root)
    assert (code, extra) == (1, {}), report
    assert report.startswith("2 of 2 mutant(s) on the lines this change writes went unnoticed")
    assert "app/calc.py:10: app.calc.x_capped__mutmut_1 survived every test that runs it" in report
    assert "-    if value > ceiling:\n      +    if value >= ceiling:" in report
    assert "... and 1 more" in report
    assert "`# arch-allow-no-mutation-pragmas: <why the two are equivalent>`" in report
    assert "never an agent's" in report
    # Run one at a time, the untested file names its own finding.
    monkeypatch.setattr(diff_mutation, "_SHOWN", 10)
    code, report, _extra = run_diff_mutation(root)
    assert "app/fresh.py:2: app.fresh.x_double__mutmut_1 no test runs it" in report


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


def test_judge_reads_every_mutant_on_a_changed_line(tmp_path: pathlib.Path) -> None:
    """A mutant the run never named is judged too: a missing verdict is not a pass."""
    meta = tmp_path / "mutants" / "app" / "calc.py.meta"
    meta.parent.mkdir(parents=True)
    keys = {
        "app.calc.x_f__mutmut_1": (1, [2, 4, 2, 9]),
        "app.calc.x_f__mutmut_2": (0, [3, 4, 3, 9]),
        "app.calc.x_f__mutmut_3": (36, [3, 10, 4, 2]),
        "app.calc.x_g__mutmut_1": (None, [6, 4, 6, 9]),
        "app.calc.x_g__mutmut_2": (99, [6, 10, 6, 12]),
        "app.calc.x_h__mutmut_1": (0, [12, 4, 12, 9]),
    }
    meta.write_text(json.dumps({
        "exit_code_by_key": {key: code for key, (code, _span) in keys.items()},
        "source_span_by_key": {key: span for key, (_code, span) in keys.items()},
    }), encoding="utf-8")
    judged, unmutated, findings, made = judge(tmp_path, {"app/calc.py": {2, 3, 4, 6, 7}})
    assert (judged, unmutated) == (5, 1)
    assert made == {"app.calc.x_f", "app.calc.x_g", "app.calc.x_h"}
    assert findings == [
        ("app/calc.py", 3, "app.calc.x_f__mutmut_2", "survived every test that runs it"),
        ("app/calc.py", 6, "app.calc.x_g__mutmut_1", "was not run"),
        ("app/calc.py", 6, "app.calc.x_g__mutmut_2", "ended with exit code 99"),
    ]
    meta.write_text("{}", encoding="utf-8")
    with pytest.raises(MutationError, match="mutmut left no readable record of app/calc.py's mutants"):
        judge(tmp_path, {"app/calc.py": {2}})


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
    assert ('pytest_add_cli_args = ["-p", "no:cacheprovider", "--ignore=tests/deep/test_rules.py", '
            '"--ignore=tests/test_architecture.py"]') in written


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
