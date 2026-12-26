"""The framework's weekly mutation run: ``tools/framework_mutation.py`` (ADR 0274).

What is asked is held on a scratch checkout, and the verdicts with the real mutmut on a small
package. ``test_mutation_plugin.py`` holds the plugin alone, ``test_mutation_report.py`` the
question before the run and the table and the issue after it.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import runpy
import subprocess
import sys
import tomllib

import pytest
import terp_spec

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "tools"))

import framework_mutation as tool

from terp.cli.cpus import usable_cpus

ARCH = "packages/backend/arch/src/terp/arch"
CALC = f"{ARCH}/calc.py"

CALC_SOURCE = """\
def after(a):
    return a + 1


def product(a, b):
    return a * b


def unused(a):
    return a + 1
"""

#: Enough tests beside the ones a scratch project is about: one test that is set aside is then
#: less than one in a hundred.
MANY = "import pytest\n\n\n@pytest.mark.parametrize('n', range(120))\ndef test_nothing_of_the_package(n):\n    assert n >= 0\n"

CALC_TESTS = """\
from terp.arch.calc import after, product


def test_after():
    assert after(1) == 2


def test_product_runs():
    product(2, 3)
"""


def _part(name: str):
    """A function of the tool; a missing one is a failure of the test, not an error in it."""
    found = getattr(tool, name, None)
    assert found is not None, f"tools/framework_mutation.py has no `{name}`"
    return found


def _git(root: pathlib.Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *args],
        cwd=root, check=True, capture_output=True, text=True,
    ).stdout.strip()


def _write(root: pathlib.Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")


def _commit(root: pathlib.Path, files: dict[str, str]) -> str:
    if not (root / ".git").exists():
        root.mkdir(parents=True, exist_ok=True)
        _git(root, "init", "-q", "-b", "main")
    _write(root, files)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "--allow-empty", "-m", "a change")
    return _git(root, "rev-parse", "HEAD")


def _place(path: str, line: int) -> dict:
    """A place left open, before `mutation_report.py` says of which commit its line is."""
    return {"package": "arch", "path": path, "line": line, "function": "f", "change": "- a\n+ b", "why": "no test runs it"}


def _numbered(*lines: int, extra: str = "") -> str:
    return "".join(f"x{line} = {line}{extra}\n" for line in lines)


# --- what is asked ---------------------------------------------------------------------------


def test_every_file_of_a_package_but_a_schema_revision_is_asked_about() -> None:
    package_files = _part("package_files")
    everything: dict[str, str] = {}
    for package in tool.PACKAGES:  # the front end's are held in test_frontend_mutation_weekly.py
        files = package_files(_REPO_ROOT, package)
        assert isinstance(files, dict), "each file with its name in the copy"
        assert files and all(path.startswith("packages/backend/") and path.endswith(".py") for path in files)
        assert all(name.startswith("src/terp/") and path.endswith(name) for path, name in files.items())
        assert not files.keys() & everything.keys()
        everything |= files
    assert len(set(everything.values())) == len(everything), "two files would lie at one place in the copy"
    tracked = _git(_REPO_ROOT, "ls-files", "packages/backend/**/src/terp/**/*.py").split()
    left_out = set(tracked) - everything.keys()
    assert left_out and all("/migrations/versions/" in path for path in left_out)


def test_the_lines_main_gained_are_the_ones_asked(tmp_path: pathlib.Path) -> None:
    asked_lines = _part("asked_lines")
    old, renamed = f"{ARCH}/old_name.py", f"{ARCH}/new_name.py"
    before = _commit(tmp_path, {
        f"{ARCH}/edited.py": _numbered(*range(1, 6)), old: _numbered(*range(1, 20)), f"{ARCH}/gone.py": _numbered(1),
        "tests/test_x.py": "",
    })
    _git(tmp_path, "mv", old, renamed)
    (tmp_path / f"{ARCH}/gone.py").unlink()
    _commit(tmp_path, {
        f"{ARCH}/edited.py": "x1 = 1\nx2 = 20\n# only words\n\nx3 = 3\nx5 = 5\n",
        renamed: _numbered(*range(1, 20)) + "y = 1\n",
        f"{ARCH}/added.py": "a = 1\n\nb = 2\n",
        f"{ARCH}/migrations/versions/0001_first.py": "c = 1\n",
        "packages/backend/cli/src/terp/cli/other.py": "d = 1\n",
        "tests/test_x.py": "e = 1\n",
    })
    # A file that is written and not committed yet is part of a branch that is asked about.
    _write(tmp_path, {f"{ARCH}/not_added.py": "f = 1\n"})
    lines, places = asked_lines(tmp_path, tool.package_files(tmp_path, "arch"), before, [])
    assert lines == {f"{ARCH}/edited.py": {2}, renamed: {20}, f"{ARCH}/added.py": {1, 3}, f"{ARCH}/not_added.py": {1}}
    assert places == []
    # Without a commit to ask from, every line of code.
    whole, _places = asked_lines(tmp_path, tool.package_files(tmp_path, "arch"), None, [])
    assert whole[f"{ARCH}/edited.py"] == {1, 2, 5, 6} and whole[renamed] == set(range(1, 21))


def test_a_branch_is_asked_about_its_own_lines_and_not_about_what_main_gained_since(tmp_path: pathlib.Path) -> None:
    asked_lines = _part("asked_lines")
    _commit(tmp_path, {CALC: "a = 1\nb = 2\n"})
    _git(tmp_path, "checkout", "-q", "-b", "branch")
    _commit(tmp_path, {f"{ARCH}/mine.py": "c = 3\n"})
    _git(tmp_path, "checkout", "-q", "main")
    _commit(tmp_path, {CALC: "a = 1\n"})
    _git(tmp_path, "checkout", "-q", "branch")
    assert asked_lines(tmp_path, tool.package_files(tmp_path, "arch"), "main", [])[0] == {f"{ARCH}/mine.py": {1}}


def test_a_place_left_open_is_followed_to_where_it_is_now(tmp_path: pathlib.Path) -> None:
    carried = _part("carried")
    old, new, moved, gone = (f"{ARCH}/{name}.py" for name in ("old", "new", "moved", "gone"))
    before = _commit(tmp_path, {
        CALC: _numbered(*range(1, 21)), old: _numbered(*range(30, 60)), f"{ARCH}/same.py": _numbered(1, 2),
        moved: _numbered(*range(70, 90)), gone: _numbered(1),
    })
    _git(tmp_path, "mv", old, new)
    _git(tmp_path, "mv", moved, "packages/backend/arch/src/terp/arch/moved_unchanged.py")
    (tmp_path / gone).unlink()
    _commit(tmp_path, {
        # Two lines after line 3, line 8 rewritten as two, lines 12 and 13 removed.
        CALC: _numbered(1, 2, 3) + "n = 1\nn = 2\n" + _numbered(4, 5, 6, 7) + "e = 8\ne = 9\n"
              + _numbered(9, 10, 11, *range(14, 21)),
        new: "first = 0\n" + _numbered(*range(30, 60)),
    })
    here = [_place(CALC, line) for line in (1, 3, 4, 8, 9, 12, 13, 14, 20)]
    found = carried(tmp_path, before, [*here, _place(old, 5), _place(moved, 6), _place(gone, 1), _place(f"{ARCH}/same.py", 2)])
    assert [(place["path"], place["line"]) for place in found] == [
        (CALC, 1), (CALC, 3), (CALC, 6), (CALC, 12), (CALC, 15), (CALC, 21),
        (new, 6), (f"{ARCH}/moved_unchanged.py", 6), (f"{ARCH}/same.py", 2),
    ]
    now = (tmp_path / CALC).read_text().splitlines()
    assert [now[place["line"] - 1] for place in found if place["path"] == CALC] == ["x1 = 1", "x3 = 3", "x4 = 4", "x9 = 9", "x14 = 14", "x20 = 20"]
    assert found[0] == _place(CALC, 1), "what else was noted of a place stays with it"


def test_each_place_is_followed_from_the_commit_its_line_is_of(tmp_path: pathlib.Path) -> None:
    """After a red week the run asks from an older commit than the one it found a place on, and
    a package that did not answer has its places from the week before."""
    asked_lines = _part("asked_lines")
    first = _commit(tmp_path, {CALC: _numbered(1, 2, 3)})
    second = _commit(tmp_path, {CALC: "a = 1\n" + _numbered(1, 2, 3)})
    _commit(tmp_path, {CALC: "b = 1\na = 1\n" + _numbered(1, 2, 3)})
    # The same line of code, `x2`, as each of the two commits had it.
    places = [{**_place(CALC, 2), "commit": first}, {**_place(CALC, 3), "commit": second}]
    lines, found = asked_lines(tmp_path, tool.package_files(tmp_path, "arch"), first, places)
    assert lines == {CALC: {1, 2}}
    assert [place["line"] for place in found] == [4, 4]


def test_a_package_that_gained_nothing_starts_nothing_and_says_so(tmp_path: pathlib.Path) -> None:
    ask = _part("ask")
    root = tmp_path / "repo"
    before = _commit(root, {CALC: CALC_SOURCE})
    _commit(root, {CALC: "# only words\n" + CALC_SOURCE, "tests/test_x.py": ""})

    def run(argv, **options):
        raise AssertionError(f"nothing is asked, and it started {argv}")

    found = ask(root, tmp_path / "work", "arch", since=before, run=run)
    assert (found["problem"], found["lines"], found["asked"], found["open"]) == (None, 0, 0, [])
    assert not (tmp_path / "work").exists()


# --- the draw --------------------------------------------------------------------------------


def _keys(name: str, number: int) -> list[str]:
    return [f"{name}{n}" for n in range(number)]


def test_under_the_limit_every_mutant_is_asked() -> None:
    assert sorted(_part("draw")(_keys("old", 3), _keys("new", 4), 7, "abc")) == sorted(_keys("old", 3) + _keys("new", 4))


def test_over_the_limit_the_draw_is_the_same_each_time() -> None:
    draw = _part("draw")
    asked = draw(set(), set(_keys("new", 500)), 40, "abc")
    assert len(asked) == len(set(asked)) == 40 and set(asked) < set(_keys("new", 500))
    assert asked == draw([], reversed(_keys("new", 500)), 40, "abc"), "whatever the order they come in"
    # Another week draws others, so a place left open is asked again some week however many there are.
    assert set(asked) != set(draw([], _keys("new", 500), 40, "def"))


@pytest.mark.parametrize(
    ("old", "new", "asked_old"),
    [(10, 500, 10), (500, 500, 20), (500, 5, 35), (500, 0, 40)],
    ids=["few open", "many of both", "few new", "none new"],
)
def test_places_left_open_and_new_lines_each_get_their_share(old: int, new: int, asked_old: int) -> None:
    asked = _part("draw")(_keys("old", old), _keys("new", new), 40, "abc")
    assert len(asked) == 40 and sum(key.startswith("old") for key in asked) == asked_old


# --- the copy --------------------------------------------------------------------------------


def test_the_copy_lays_each_package_out_where_mutmut_imports_from(tmp_path: pathlib.Path) -> None:
    repo = tmp_path / "repo"
    _commit(repo, {
        "pyproject.toml": "[project]\nname = 'x'\n",
        ".gitignore": "uv.lock\nignored.py\n",
        "tests/test_x.py": "",
        "packages/backend/core/src/terp/core/a.py": "A = 1\n",
        "packages/backend/capabilities/mail/src/terp/capabilities/mail/b.py": "B = 1\n",
        "node_modules/left/out.js": "",
    })
    # The lock is ignored in the checkout, and read by the suite. A test nobody added yet counts.
    _write(repo, {"uv.lock": "version = 1\n", "ignored.py": "", "tests/test_new.py": ""})
    tree = tmp_path / "tree"
    (tree / "left-over").mkdir(parents=True)  # an earlier run's tree is replaced, not added to
    tool.lay_out(repo, tree, ["src/terp/core/a.py"])
    assert not (tree / "left-over").exists()
    assert (tree / "uv.lock").read_text() == "version = 1\n"
    tracked = _git(tree, "ls-files").split()
    assert "uv.lock" not in tracked and "pyproject.toml" in tracked
    assert (tree / "src/terp/core/a.py").read_text() == "A = 1\n"
    assert (tree / "src/terp/capabilities/mail/b.py").is_file()
    assert (tree / "packages/backend/core/src/terp/core/a.py").is_file(), "the tests read the original layout"
    assert not (tree / "node_modules").exists() and not (tree / "ignored.py").exists()
    assert (tree / "tests/test_new.py").is_file(), "a test that is written and not added yet is asked too"
    config = tomllib.loads((tree / "pyproject.toml").read_text())["tool"]["mutmut"]
    workers = ["-n", str(usable_cpus())]
    assert config == {
        "source_paths": ["src/terp/core/a.py"],
        "also_copy": [".git", ".gitignore", "packages", "src", "tests", "uv.lock"],
        "pytest_add_cli_args_test_selection": ["tests", "apps/example/tests"],
        # The clock catches a mutant that never ends. The plugin sets aside what cannot judge.
        "pytest_add_cli_args": ["-p", "no:cacheprovider", "-p", "tools.mutation_plugin", "-p", "terp.core._testing_clock"],
        "pytest_add_cli_args_stats_run": workers,
        "pytest_add_cli_args_clean_run": workers,
        "disable_mutation_types": ["string.wrap", "string.lower", "string.upper"],
        "do_not_mutate_patterns": [tool.UNMUTABLE],
        "timeout_constant": 10.0,
        "use_git_change_detection": False,
        "track_dependencies": False,
        # The stats, the clean run and each mutant run the suite in a process none of the others ran
        # it in: a test that declares a table in its body fails the second time in one.
        "process_isolation": "forkserver",
    }


def test_a_checkout_without_a_lock_is_laid_out_too(tmp_path: pathlib.Path) -> None:
    _commit(tmp_path / "repo", {"pyproject.toml": "", "packages/backend/core/src/terp/core/a.py": "A = 1\n"})
    tool.lay_out(tmp_path / "repo", tmp_path / "tree", ["src/terp/core/a.py"])
    assert not (tmp_path / "tree/uv.lock").exists() and (tmp_path / "tree/src/terp/core/a.py").is_file()


def test_the_line_pydantic_runs_while_a_class_is_being_made_is_left_out() -> None:
    """A mutant there would make the whole package impossible to import; it is one line, still there."""
    source = (_REPO_ROOT / "packages/backend/core/src/terp/core/base_models.py").read_text(encoding="utf-8")
    assert len(re.findall(_part("UNMUTABLE"), source)) == 1


def test_the_contracts_are_the_checkout_s_own(tmp_path: pathlib.Path) -> None:
    assert _REPO_ROOT / tool._contracts_in(_REPO_ROOT) == terp_spec.spec_dir()
    with pytest.raises(tool.MutationRunError, match="not from this checkout: run the tool with"):
        tool._contracts_in(tmp_path)


# --- the verdicts, with a stand-in for mutmut -------------------------------------------------


class _Mutmut:
    """A stand-in: it makes one mutant of each line of ``calc.py`` and ends each with a code."""

    def __init__(self, codes: dict[int, int | None], *, exit_code: int = 0, said: str = "0.7 mutations/second", tests: int = 200) -> None:
        self.codes, self.exit_code, self.said, self.tests = codes, exit_code, said, tests
        self.argv: list[str] = []
        self.env: dict[str, str] = {}
        self.record = True

    def __call__(self, argv, **options):
        if "mutmut" not in argv and argv[0] == "git":
            return subprocess.run(argv, **options)
        if "mutmut" in argv:
            self.argv, self.env = argv, options["env"]
            options["stdout"].write(f"{self.said}\n\n")
            assert all(pathlib.Path(entry).is_dir() for entry in self.env["PYTHONPATH"].split(os.pathsep)[:3])
            mutants = options["cwd"] / "mutants"
            meta = mutants / "src/terp/arch/calc.py.meta"
            meta.parent.mkdir(parents=True, exist_ok=True)
            if self.record:
                meta.write_text(json.dumps({"exit_code_by_key": {
                    self.key(line): code for line, code in self.codes.items() if self.key(line) in argv
                }}))
                (mutants / "mutmut-stats.json").write_text(json.dumps({"duration_by_test": dict.fromkeys(range(self.tests), 0)}))
            return subprocess.CompletedProcess(argv, self.exit_code)
        if "input" in options:
            changes = {key: f"- of {path}\n+ {key}" for key, path in json.loads(options["input"]).items()}
            return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(changes))
        made = {"src/terp/arch/calc.py": {self.key(line): [line, line] for line in self.codes}}
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(made), stderr="")

    @staticmethod
    def key(line: int) -> str:
        return f"terp.arch.calc.x_f__mutmut_{line}"


def _asked(tmp_path: pathlib.Path, mutmut: _Mutmut, lines: int, *, places=(), new: bool = True, **options) -> dict:
    """What the tool finds in a file of so many lines, new since the commit it asks from, or not."""
    ask = _part("ask")
    root = tmp_path / "repo"
    before = _commit(root, {"pyproject.toml": "", "tests/test_x.py": "", **({} if new else {CALC: _numbered(*range(1, lines + 1))})})
    _commit(root, {CALC: _numbered(*range(1, lines + 1))})
    places = [{**place, "commit": before} for place in places]
    return ask(root, tmp_path / "work", "arch", since=before, places=places, run=mutmut, **options)


@pytest.fixture
def _scratch_contracts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tool, "_contracts_in", lambda root: pathlib.Path("contracts"))


@pytest.mark.usefixtures("_scratch_contracts")
def test_each_way_a_mutant_ends_is_caught_not_noticed_or_no_verdict(tmp_path: pathlib.Path) -> None:
    caught, unnoticed, neither = [1, 3, -11, -27], [0, 33, 5], [24, 36, 152, 255, -24, -9, 35, 34]
    found = _asked(tmp_path, _Mutmut(dict(enumerate(caught + unnoticed + neither, 1))), 15)
    assert (found["problem"], found["lines"], found["asked"], found["notAsked"]) == (None, 15, 15, 0)
    assert found["caught"] == 4
    assert [(place["line"], place["why"]) for place in found["open"]] == [
        (5, "survived every test that runs it"), (6, "no test runs it"), (7, "no test runs it"),
    ]
    assert [place["line"] for place in found["noVerdict"]] == list(range(8, 16))
    assert {place["why"] for place in found["noVerdict"][:6]} == {"ran out of time or was ended from outside"}
    assert found["noVerdict"][6]["why"] == "ended with exit code 35"
    assert found["open"][0] == {
        "package": "arch", "path": CALC, "line": 5, "function": "f", "why": "survived every test that runs it",
        "change": "- of src/terp/arch/calc.py\n+ terp.arch.calc.x_f__mutmut_5",
    }


@pytest.mark.usefixtures("_scratch_contracts")
def test_a_process_may_keep_what_it_compiled(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Also where the shell says otherwise: each process would compile the rewritten files again."""
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    mutmut = _Mutmut({1: 1})
    assert _asked(tmp_path, mutmut, 1)["caught"] == 1
    assert not mutmut.env.get("PYTHONDONTWRITEBYTECODE"), "Python reads an empty value as none"


@pytest.mark.usefixtures("_scratch_contracts")
def test_mutmut_imports_from_the_copy_and_is_told_to_stop_in_time(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PYTHONPATH", "/elsewhere")
    monkeypatch.setenv("MALLOC_ARENA_MAX", "7")
    mutmut = _Mutmut({1: 1})
    assert _asked(tmp_path, mutmut, 1, minutes=5)["problem"] is None
    # SIGINT, so that mutmut ends its workers and the tool still writes what it found.
    assert mutmut.argv[:4] == ["timeout", "--signal=INT", f"--kill-after={tool.GRACE_MINUTES}m", "5m"]
    assert mutmut.argv[4:8] == [sys.executable, "-m", "mutmut", "run"]
    mutants = tmp_path / "work/arch/mutants"
    paths = [mutants / "contracts", mutants / "src", mutants]
    assert mutmut.env["PYTHONPATH"].split(os.pathsep) == [*map(str, paths), "/elsewhere"], "the copy's contracts first"
    assert mutmut.env["MALLOC_ARENA_MAX"] == "1"


@pytest.mark.usefixtures("_scratch_contracts")
def test_a_mutant_that_was_asked_and_has_no_result_is_no_answer(tmp_path: pathlib.Path) -> None:
    found = _asked(tmp_path, _Mutmut({1: 1, 2: None, 3: 0}, exit_code=124), 3, minutes=7)
    assert found["problem"] == (
        "mutmut stopped after 7 minutes (exit code 124) without an answer for 1 of 3 mutants. "
        "It said: 0.7 mutations/second"
    )
    assert (found["caught"], len(found["open"])) == (1, 1), "what it did find is kept"


@pytest.mark.usefixtures("_scratch_contracts")
def test_a_run_that_judged_nothing_says_what_stopped_it(tmp_path: pathlib.Path) -> None:
    mutmut = _Mutmut({1: 1, 2: 1}, exit_code=1, said="ImportError: no such name")
    mutmut.record = False
    found = _asked(tmp_path, mutmut, 2)
    assert "without an answer for 2 of 2 mutants. It said: ImportError: no such name" in str(found["problem"])


@pytest.mark.usefixtures("_scratch_contracts")
def test_a_change_no_test_runs_at_all_is_an_answer(tmp_path: pathlib.Path) -> None:
    """mutmut stops before the first mutant then, because there is nothing for it to run."""
    said = "Stopping early, because we could not find any test case for any mutant."
    found = _asked(tmp_path, _Mutmut({1: None, 2: None}, exit_code=1, said=said), 2)
    assert (found["problem"], [place["why"] for place in found["open"]]) == (None, ["no test runs it"] * 2)


@pytest.mark.usefixtures("_scratch_contracts")
def test_mutants_that_are_not_drawn_are_counted_and_are_no_finding(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tool, "CAP", 4, raising=False)
    mutmut = _Mutmut(dict.fromkeys(range(1, 11), 1))
    found = _asked(tmp_path, mutmut, 10, children=3)
    assert (found["problem"], found["asked"], found["notAsked"], found["caught"]) == (None, 4, 6, 4)
    assert (found["open"], found["noVerdict"]) == ([], [])
    assert mutmut.argv[1:6] == ["-m", "mutmut", "run", "--max-children", "3"] and len(mutmut.argv[6:]) == 4


@pytest.mark.usefixtures("_scratch_contracts")
def test_the_week_after_a_red_one_draws_others(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """It asks from the same commit, and an open place would be left out each time otherwise."""
    monkeypatch.setattr(tool, "CAP", 20)
    root = tmp_path / "repo"
    before = _commit(root, {"pyproject.toml": "", "tests/test_x.py": ""})
    _commit(root, {CALC: _numbered(*range(1, 201))})

    def drawn() -> list[str]:
        mutmut = _Mutmut(dict.fromkeys(range(1, 201), 1))
        assert tool.ask(root, tmp_path / "work", "arch", since=before, run=mutmut)["asked"] == 20
        return mutmut.argv[6:]

    first = drawn()
    assert first == drawn(), "the same commit draws the same"
    _commit(root, {"tests/test_x.py": "# another week\n"})
    assert set(first) != set(drawn())


@pytest.mark.usefixtures("_scratch_contracts")
def test_a_place_left_open_stays_until_a_test_notices_it(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    places = [_place(CALC, 2), _place(CALC, 3), _place("packages/backend/cli/src/terp/cli/x.py", 1)]
    found = _asked(tmp_path, _Mutmut({1: 0, 2: 0, 3: 1}), 3, places=places, new=False)
    assert (found["lines"], found["asked"], found["caught"]) == (0, 2, 1), "line 1 is neither new nor open"
    assert [place["line"] for place in found["open"]] == [2]
    # More of them than the run asks: the ones it leaves out stay on the list.
    monkeypatch.setattr(tool, "CAP", 1, raising=False)
    found = _asked(tmp_path / "again", _Mutmut({1: 0, 2: 1, 3: 1}), 3, places=places, new=False)
    assert (found["asked"], found["notAsked"], found["caught"], found["open"]) == (1, 1, 1, [])
    (kept,) = found["noVerdict"]
    assert kept["line"] in (2, 3) and kept["why"] == "not asked again this time"


@pytest.mark.usefixtures("_scratch_contracts")
def test_lines_no_mutant_touches_start_no_run(tmp_path: pathlib.Path) -> None:
    mutmut = _Mutmut({9: 0})
    found = _asked(tmp_path, mutmut, 2)
    assert (found["problem"], found["lines"], found["asked"], mutmut.argv) == (None, 2, 0, [])


@pytest.mark.usefixtures("_scratch_contracts")
def test_a_list_mutmut_cannot_give_is_no_answer(tmp_path: pathlib.Path) -> None:
    def run(argv, **options):
        if argv[0] == "git":
            return subprocess.run(argv, **options)
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr="Traceback\nValueError: no such thing\n")

    assert _asked(tmp_path, run, 1)["problem"] == "mutmut could not list the mutants: ValueError: no such thing"
    silent = _asked(tmp_path / "again", lambda argv, **options: subprocess.run(argv, **options) if argv[0] == "git"
                    else subprocess.CompletedProcess(argv, 1, stdout="", stderr=""), 1)
    assert silent["problem"] == "mutmut could not list the mutants: it said nothing"


@pytest.mark.usefixtures("_scratch_contracts")
def test_a_program_that_fails_on_the_way_is_no_answer(tmp_path: pathlib.Path) -> None:
    mutmut = _Mutmut({1: 0})

    def run(argv, **options):
        if "input" in options:
            raise subprocess.CalledProcessError(1, "what mutmut changed")
        return mutmut(argv, **options)

    found = _asked(tmp_path, run, 1)
    assert "'what mutmut changed' returned non-zero exit status 1" in str(found["problem"]) and found["asked"] == 1


def test_a_commit_git_does_not_know_is_no_answer(tmp_path: pathlib.Path) -> None:
    ask = _part("ask")
    _commit(tmp_path / "repo", {CALC: "a = 1\n"})
    assert "git merge-base failed" in ask(tmp_path / "repo", tmp_path / "work", "arch", since="no-such-commit")["problem"]


# --- the verdicts, with the real mutmut -------------------------------------------------------


def _project(root: pathlib.Path, files: dict[str, str]) -> None:
    """A checkout with one small package, and the plugin the run loads."""
    plugin = _REPO_ROOT / "tools" / "mutation_plugin.py"
    assert plugin.is_file(), "tools/mutation_plugin.py is missing"
    _commit(root, {
        "pyproject.toml": '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n',
        ".gitignore": "__pycache__/\n",
        "tools/mutation_plugin.py": plugin.read_text(encoding="utf-8"),
        f"{ARCH}/__init__.py": "",
        CALC: CALC_SOURCE,
        "tests/test_many.py": MANY,
        "tests/test_calc.py": CALC_TESTS,
        **files,
    })


def _really_asked(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, files: dict[str, str]) -> dict:
    ask = _part("ask")
    _project(tmp_path / "repo", files)
    monkeypatch.setattr(tool, "TESTS", ("tests",))
    monkeypatch.setattr(tool, "CAP", 1)  # a whole package has no limit
    monkeypatch.setattr(tool, "_contracts_in", lambda root: pathlib.Path("contracts"))
    return ask(tmp_path / "repo", tmp_path / "work", "arch", since=None, children=2)


def test_a_test_that_fails_on_rewritten_code_is_set_aside_and_the_run_goes_on(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found = _really_asked(tmp_path, monkeypatch, {
        "tests/test_source.py": (
            "import pathlib\n\nfrom terp.arch import calc\n\n\n"
            "def test_reads_its_source():\n    calc.product(1, 1)\n"
            "    assert '__mutmut_' not in pathlib.Path(calc.__file__).read_text(), 'not the source'\n"
        ),
    })
    assert found["problem"] is None
    (aside,) = found["setAside"]
    assert aside["test"] == "tests/test_source.py::test_reads_its_source"
    assert aside["message"].startswith("AssertionError: not the source")
    assert found["tests"] == 123
    # The other tests judge every mutant: one function is tested, one only runs, one nothing runs.
    assert found["asked"] == found["caught"] + len(found["open"]) and found["caught"] and not found["noVerdict"]
    assert {(place["function"], place["why"]) for place in found["open"]} == {
        ("product", "survived every test that runs it"), ("unused", "no test runs it"),
    }
    assert {place["change"] for place in found["open"] if place["line"] == 6} == {"- return a * b\n+ return a / b"}


def test_a_healthy_test_that_needs_long_does_not_catch_a_mutant(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its limit rests on what it used on the untouched code. The process that starts the mutants
    never ran a test, so without the notes of the ones that did it would have the least there is."""
    found = _really_asked(tmp_path, monkeypatch, {
        "conftest.py": "from terp.core import _testing_clock as clock\n\nclock.LEAST = 0.2\n",
        "tests/test_calc.py": (
            "import time\n\nfrom terp.arch.calc import product\n\n\ndef test_product_runs_long():\n"
            "    product(2, 3)\n    end = time.process_time() + 1.0\n"
            "    while time.process_time() < end:\n        pass\n"
        ),
    })
    assert found["problem"] is None
    of_product = [place["why"] for place in found["open"] if place["function"] == "product"]
    assert of_product and set(of_product) == {"survived every test that runs it"}
    assert (found["caught"], found["noVerdict"]) == (0, [])


def test_a_mutant_that_never_ends_is_caught(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """By the processor time it used. mutmut's own limit is on the clock, and that is no verdict."""
    found = _really_asked(tmp_path, monkeypatch, {
        "conftest.py": "from terp.core import _testing_clock as clock\n\nclock.LEAST = 1.0\n",
        CALC: "def down(n):\n    steps = 0\n    while n > 0:\n        n -= 1\n        steps += 1\n    return steps\n",
        "tests/test_calc.py": "from terp.arch.calc import down\n\n\ndef test_down():\n    assert down(3) == 3\n",
    })
    assert (found["problem"], found["open"], found["noVerdict"]) == (None, [], [])
    assert found["caught"] == found["asked"] > 0


def test_a_fault_of_the_plugin_ends_the_run_and_catches_nothing(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found = _really_asked(tmp_path, monkeypatch, {
        "tools/mutation_plugin.py": "def pytest_configure():\n    raise RuntimeError('a fault of its own')\n",
    })
    assert str(found["problem"]).endswith("It said: RuntimeError: a fault of its own") and found["caught"] == 0


def test_more_than_one_test_in_a_hundred_set_aside_is_no_answer(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fails = "import pathlib\n\nfrom terp.arch import calc\n\n\n" + "".join(
        f"def test_reads_its_source_{n}():\n    assert '__mutmut_' not in pathlib.Path(calc.__file__).read_text()\n\n\n"
        for n in range(2)
    )
    found = _really_asked(tmp_path, monkeypatch, {"tests/test_source.py": fails})
    assert found["problem"] == (
        "2 of 124 tests fail on code that is rewritten and not changed, more than 1 in 100, so the "
        "rest is not the suite that judges a change"
    )


# --- the command line ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("arguments", "asked"),
    [
        (["--since", "origin/main"], ("origin/main", [])),
        (["--whole"], (None, [])),
        (["--question", "question.json"], ("abc", [_place(CALC, 2)])),
    ],
    ids=["a branch", "the whole package", "the weekly question"],
)
def test_the_command_asks_writes_the_results_and_says_them(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], arguments, asked
) -> None:
    _part("ask")
    import mutation_report as report

    monkeypatch.chdir(tmp_path)
    _write(tmp_path, {"question.json": json.dumps({"since": "abc", "places": [_place(CALC, 2)]})})
    seen = []

    def ask(root, work, package, **options):
        seen.append((package, options["since"], options["places"], options["children"], options["minutes"]))
        return report.nothing(package)

    monkeypatch.setattr(tool, "ask", ask)
    where = ["--work", str(tmp_path / "work"), "--results", str(tmp_path / "found")]
    assert tool.main(["run", "--package", "arch", *arguments, *where, "--max-children", "2", "--minutes", "9"]) == 0
    assert seen == [("arch", *asked, 2, 9)]
    assert json.loads((tmp_path / "found/arch.json").read_text())["package"] == "arch"
    assert "arch: nothing to ask, in 0 new lines of code." in capsys.readouterr().out


def test_a_run_without_an_answer_says_why_in_its_first_line(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _part("ask")
    import mutation_report as report

    _write(tmp_path, {"work/core.log": "what mutmut said last\n"})
    monkeypatch.setattr(tool, "ask", lambda root, work, package, **options: report.nothing(package, "the reason"))
    where = ["--work", str(tmp_path / "work"), "--results", str(tmp_path / "found")]
    assert tool.main(["run", "--package", "core", "--whole", *where]) == 1
    said = capsys.readouterr().out
    assert said.splitlines()[0] == "red: core could not answer: the reason" and "what mutmut said last" in said
    assert json.loads((tmp_path / "found/core.json").read_text())["problem"] == "the reason"
    # As a script it asks one package, and refuses a call that does not say what to ask.
    monkeypatch.setattr(sys, "argv", ["framework_mutation.py", "run", "--package", "core"])
    with pytest.raises(SystemExit) as exited:
        runpy.run_path(str(_REPO_ROOT / "tools" / "framework_mutation.py"), run_name="__main__")
    assert exited.value.code == 2
