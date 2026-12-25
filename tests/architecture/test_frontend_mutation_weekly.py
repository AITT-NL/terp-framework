"""The front-end half of the framework's weekly mutation run: ``tools/frontend_mutation.py`` (ADR 0274).

Stryker is a stand-in here: it reads the configuration it is handed and writes a report in Stryker's
own form. The real one asks the three packages in the weekly run itself.
"""

from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import re
import runpy
import shutil
import subprocess
import sys

import pytest

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_NODE = shutil.which("node")
sys.path.insert(0, str(_REPO_ROOT / "tools"))

import framework_mutation as weekly
import mutation_report

from terp.cli import diff_mutation_frontend as check

PACKAGES = ("contract", "eslint-boundaries", "react-core")
CONTRACT = "packages/frontend/contract"
LIMITS = f"{CONTRACT}/src/limits.ts"
SOURCE = """\
// The least of the two.
export function least(a: number, b: number) {
  return a < b ? a : b;
}

export const none = [
  0,
  // nothing else

  1,
];
"""


def _tool():
    assert importlib.util.find_spec("frontend_mutation") is not None, "tools/frontend_mutation.py is missing"
    import frontend_mutation

    return frontend_mutation


def _git(root: pathlib.Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *args],
        cwd=root, check=True, capture_output=True, text=True,
    ).stdout.strip()


def _commit(root: pathlib.Path, files: dict[str, str | None]) -> str:
    if not (root / ".git").exists():
        _git(root, "init", "-q", "-b", "main")
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        if text is None:
            (root / name).unlink()
        else:
            (root / name).write_text(text, encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "--allow-empty", "-m", "a change")
    return _git(root, "rev-parse", "HEAD")


def _mutant(line: int, status: str, reason: str | None = None, *, last: int | None = None, covered: bool = True, **more) -> dict:
    """A change of *line*, or of the lines up to *last*, as Stryker reports it."""
    location = {"start": {"line": line, "column": 1}, "end": {"line": last or line, "column": 3}}
    return {"id": f"{line}-{status}", "mutatorName": "EqualityOperator", "replacement": "XX", "location": location,
            "status": status, "statusReason": reason, "coveredBy": ["0"] if covered else [], **more}


class _Stryker:
    """A stand-in for ``timeout`` and ``node``: it makes the *mutants* that lie on the lines it was
    handed, as Stryker does, and writes them down. Without mutants it writes no report."""

    copy = "sandbox-AbC123"

    def __init__(self, root: pathlib.Path, mutants: dict[str, list[dict]] | None = None, *, code: int = 0, said: str = "",
                 aside: dict[str, str] | None = None, tested: tuple[str, ...] = (), healthy: int = 2) -> None:
        self.root, self.mutants, self.code, self.said = root, mutants, code, said
        self.aside, self.tested, self.healthy = aside or {}, tested, healthy
        self.argv: list[str] = []
        self.config: dict = {}
        self.asked: dict[str, list[tuple[int, int]]] = {}

    def __call__(self, argv, *, cwd, stdout, **_options):
        self.argv, self.cwd = argv, cwd
        self.config = json.loads(pathlib.Path(argv[-1]).read_text(encoding="utf-8"))
        for entry in self.config["mutate"]:
            path, _, lines = entry.rpartition(":")
            first, _, last = lines.partition("-")
            self.asked.setdefault(path.removeprefix(f"{os.path.realpath(cwd)}/"), []).append((int(first), int(last)))
        # The copy it leaves behind when it is stopped.
        copy = pathlib.Path(self.config["tempDirName"]) / self.copy
        copy.mkdir()
        (copy / "limits.ts").write_text("a copy", encoding="utf-8")
        stdout.write(self.said)
        report = pathlib.Path(self.config["jsonReporter"]["fileName"])
        report.with_name("set-aside.json").write_text(json.dumps({"aside": self.aside, "judges": []}), encoding="utf-8")
        if self.mutants is not None:
            files = {}
            for path, mutants in self.mutants.items():
                made = [
                    mutant for mutant in mutants
                    if any(first <= mutant["location"]["start"]["line"] and mutant["location"]["end"]["line"] <= last
                           for first, last in self.asked.get(path, []))
                ]
                if made:
                    files[path] = {"source": (pathlib.Path(cwd) / path).read_text(encoding="utf-8"), "mutants": made}
            tests = {"src/limits.test.ts": {"tests": [{"id": str(n)} for n in range(self.healthy)]}}
            tests |= {name: {"tests": [{"id": name}]} for name in self.tested}
            report.write_text(json.dumps({"files": files, "testFiles": tests}), encoding="utf-8")
        return subprocess.CompletedProcess(argv, self.code)


@pytest.fixture(autouse=True)
def _node(monkeypatch: pytest.MonkeyPatch) -> None:
    which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda name: "/bin/node" if name == "node" else which(name))


@pytest.fixture
def root(tmp_path: pathlib.Path) -> pathlib.Path:
    """A checkout with one front-end package that has no source yet, and the installed Stryker."""
    root = tmp_path / "checkout"
    root.mkdir()
    _commit(root, {".gitignore": "node_modules\n", f"{CONTRACT}/tsconfig.json": "{}\n"})
    _install(root)
    return root


def _install(root: pathlib.Path, version: str | None = None) -> None:
    if version is None and importlib.util.find_spec("frontend_mutation"):
        version = _tool().STRYKER
    for name in ("core", "vitest-runner"):
        manifest = root / "node_modules/@stryker-mutator" / name / "package.json"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(json.dumps({"version": version}), encoding="utf-8")


def _ask(root: pathlib.Path, stryker, *, since: str | None = "HEAD~1", places=(), minutes: int | None = None) -> dict:
    return weekly.ask(root, root.parent / "work", "contract", since=since, places=places, children=3, minutes=minutes, run=stryker)


def _place(line: int, last: int | None = None, **more) -> dict:
    return {"package": "contract", "path": LIMITS, "line": line, "last": last or line, "function": "",
            "change": "- a\n+ XX", "why": "survived every test that covers it", **more}


# --- what is asked ---------------------------------------------------------------------------


def test_a_package_s_own_code_is_asked_about_and_nothing_else(root: pathlib.Path) -> None:
    source = f"{CONTRACT}/src"
    before = _commit(root, {f"{source}/{name}": "export const a = 1;\n" for name in ("removed.ts", "old.ts")})
    text = "export const a = 1;\n"
    _commit(root, {
        f"{source}/removed.ts": None,
        **{f"{source}/{name}": text for name in (
            "a.ts", "b.tsx", "deep/c.js", "contrast.test.js", "d.test.ts", "e.test.tsx", "schema.d.ts", "routes.gen.ts", "tokens.css")},
        f"{CONTRACT}/scripts/build.mjs": text, "packages/frontend/react-core/src/other.ts": text,
    })
    assert _tool().package_files(root, "contract") == [f"{source}/{name}" for name in ("a.ts", "b.tsx", "deep/c.js", "old.ts")]
    stryker = _Stryker(root, {}, tested=("src/contrast.test.js", "src/d.test.ts", "src/e.test.tsx"))
    found = _ask(root, stryker, since=before)
    assert found["problem"] is None and found["lines"] == 3
    assert stryker.asked == {f"src/{name}": [(1, 1)] for name in ("a.ts", "b.tsx", "deep/c.js")}


def test_every_file_of_the_three_packages_that_holds_code_is_known() -> None:
    package_files = _tool().package_files
    assert getattr(weekly, "FRONTEND", None) == PACKAGES
    for package in PACKAGES:
        files = package_files(_REPO_ROOT, package)
        assert files and not [path for path in files if ".test." in path or path.endswith(".d.ts")]


def test_a_change_over_several_lines_can_be_made_although_one_holds_no_code(root: pathlib.Path) -> None:
    """Stryker makes a change only when it was asked about every line of it, a comment's too."""
    _tool()
    _commit(root, {LIMITS: SOURCE})
    stryker = _Stryker(root, {"src/limits.ts": [_mutant(6, "Survived", last=11)]})
    found = _ask(root, stryker)
    assert stryker.asked == {"src/limits.ts": [(2, 11)]}
    assert found["lines"] == 7, "the lines of code"
    assert [(place["line"], place["last"]) for place in found["open"]] == [(6, 11)]


def test_the_rest_of_an_edited_file_is_not_asked_about(root: pathlib.Path) -> None:
    _tool()
    before = _commit(root, {LIMITS: SOURCE})
    _commit(root, {LIMITS: SOURCE.replace("a < b", "a <= b").replace("  1,\n", "  2,\n")})
    stryker = _Stryker(root, {"src/limits.ts": [_mutant(3, "Killed"), _mutant(4, "Survived"), _mutant(6, "Survived", last=11)]})
    found = _ask(root, stryker, since=before)
    assert stryker.asked == {"src/limits.ts": [(3, 3), (10, 10)]}
    assert (found["lines"], found["asked"], found["caught"], found["open"]) == (2, 1, 1, [])


def test_nothing_new_starts_nothing(root: pathlib.Path) -> None:
    _tool()
    _commit(root, {LIMITS: "// only a comment\n"})
    found = _ask(root, None)
    assert found["problem"] is None and (found["lines"], found["asked"]) == (0, 0)


def test_a_place_left_open_is_asked_again_with_every_line_it_spans(root: pathlib.Path) -> None:
    _tool()
    first = _commit(root, {LIMITS: SOURCE})
    # Two lines above it, and one inside it: the change is now on the lines 8 to 14.
    second = _commit(root, {LIMITS: "// a\n// b\n" + SOURCE.replace("  0,\n", "  0,\n  0.5,\n")})
    stryker = _Stryker(root, {"src/limits.ts": [_mutant(8, "Survived", last=14)]})
    found = _ask(root, stryker, since=second, places=[_place(6, 11, commit=first)])
    assert stryker.asked == {"src/limits.ts": [(8, 14)]}
    assert found["open"] == [{**_place(8, 14), "change": found["open"][0]["change"]}]
    # Its last line was rewritten.
    third = _commit(root, {LIMITS: SOURCE.replace("  1,\n];\n", "  1,\n] as const;\n")})
    stryker = _Stryker(root, {"src/limits.ts": [_mutant(6, "Killed", last=11)]})
    found = _ask(root, stryker, since=third, places=[_place(6, 11, commit=first)])
    assert stryker.asked == {"src/limits.ts": [(6, 11)]} and (found["caught"], found["open"]) == (1, [])
    # Its last line was rewritten, and lines came into it: it ends where the new last line ends.
    longer = SOURCE.replace("  0,\n", "  0,\n  0.5,\n  0.6,\n  0.7,\n").replace("  1,\n];\n", "  1,\n] as\nconst;\n")
    fourth = _commit(root, {LIMITS: longer})
    stryker = _Stryker(root, {"src/limits.ts": [_mutant(6, "Survived", last=15)]})
    found = _ask(root, stryker, since=fourth, places=[_place(6, 11, commit=first)])
    assert stryker.asked == {"src/limits.ts": [(6, 15)]}
    assert [(place["line"], place["last"]) for place in found["open"]] == [(6, 15)]


def test_over_the_limit_pieces_are_drawn_and_the_rest_is_said(root: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tool = _tool()
    monkeypatch.setattr(tool, "CAP", 40, raising=False)
    monkeypatch.setattr(tool, "PIECE", 10, raising=False)
    code = "".join(f"export const x{n} = {n};\n" for n in range(100))
    before = _commit(root, {LIMITS: SOURCE, f"{CONTRACT}/src/old.ts": code})
    _commit(root, {f"{CONTRACT}/src/new.ts": code})
    places = [_place(line, path=f"{CONTRACT}/src/old.ts", commit=before) for line in range(1, 61)]
    stryker = _Stryker(root, {"src/new.ts": [_mutant(n, "Killed") for n in range(1, 101)]})
    found = _ask(root, stryker, since=before, places=places)
    asked = {path: sum(last - first + 1 for first, last in ranges) for path, ranges in stryker.asked.items()}
    assert asked == {"src/new.ts": 20, "src/old.ts": 20}, "half for the places, half for new lines"
    assert (found["lines"], found["linesNotAsked"], found["asked"]) == (100, 80, 20)
    # A place that was not drawn stays on the list.
    assert len(found["noVerdict"]) == 40 and {place["why"] for place in found["noVerdict"]} == {"not asked again this time"}
    again = _Stryker(root, {})
    _ask(root, again, since=before, places=places)
    assert again.asked == stryker.asked, "the same commit draws the same"
    # Every line of the package, by hand, has no limit.
    whole = _Stryker(root, {})
    assert _ask(root, whole, since=None)["linesNotAsked"] == 0
    assert whole.asked["src/new.ts"] == [(1, 100)]


def _number(stryker: _Stryker) -> int:
    return sum(last - first + 1 for ranges in stryker.asked.values() for first, last in ranges)


def test_another_commit_draws_other_pieces(root: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """With one draw for every week, the same open places would be left out each time."""
    tool = _tool()
    monkeypatch.setattr(tool, "CAP", 40)
    code = "".join(f"export const x{n} = {n};\n" for n in range(100))
    before = _commit(root, {f"{CONTRACT}/src/old.ts": code})
    places = [_place(line, path=f"{CONTRACT}/src/old.ts", commit=before) for line in range(1, 101)]
    drawn = []
    for _week in range(2):
        _commit(root, {})  # a commit that changes nothing
        stryker = _Stryker(root, {})
        _ask(root, stryker, since=before, places=places)
        assert _number(stryker) == 40
        drawn.append(stryker.asked)
    assert drawn[0] != drawn[1]


def test_places_of_several_lines_and_new_pieces_together_stay_within_the_limit(
    root: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool = _tool()
    monkeypatch.setattr(tool, "CAP", 40)
    monkeypatch.setattr(tool, "PIECE", 5)
    code = "".join(f"export const x{n} = {n};\n" for n in range(100))
    before = _commit(root, {f"{CONTRACT}/src/old.ts": code})
    _commit(root, {f"{CONTRACT}/src/new.ts": code})
    places = [_place(line, line + 9, path=f"{CONTRACT}/src/old.ts", commit=before) for line in range(1, 100, 10)]
    stryker = _Stryker(root, {})
    _ask(root, stryker, since=before, places=places)
    assert _number(stryker) == 40, "20 lines of two places, and 20 of four pieces"


def test_a_place_that_was_drawn_in_part_stays_on_the_list(root: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Stryker makes its change only when it is asked about every line, so it has no answer."""
    tool = _tool()
    monkeypatch.setattr(tool, "CAP", 10)
    before = _commit(root, {LIMITS: SOURCE})
    _commit(root, {})
    long, short = _place(1, 11, commit=before), _place(1, commit=before)
    stryker = _Stryker(root, {})
    found = _ask(root, stryker, since="HEAD", places=[long, short])
    assert stryker.asked == {"src/limits.ts": [(1, 1)]}, "the first line of both"
    assert found["noVerdict"] == [{**long, "why": "not asked again this time"}]


def test_a_piece_that_does_not_fit_makes_room_for_a_smaller_one() -> None:
    draw, sizes = weekly.draw, {"large": 9, "small": 2, "one": 1}
    assert "sizes" in draw.__annotations__, "every key counts for one"
    assert sorted(draw([], sizes, 4, "abc", sizes)) == ["one", "small"]
    assert sorted(draw(["large"], ["small", "one"], 12, "abc", sizes)) == ["large", "one", "small"]


# --- how Stryker is run ----------------------------------------------------------------------


@pytest.mark.parametrize("types", [True, False], ids=["with types", "without a tsconfig"])
def test_the_configuration_is_the_one_an_app_has_but_for_where_a_package_lies(tmp_path: pathlib.Path, types: bool) -> None:
    package = tmp_path / "packages/frontend/some"
    package.mkdir(parents=True)
    if types:
        (package / "tsconfig.json").write_text("{}", encoding="utf-8")
    app = json.loads(check._config(tmp_path, ["a:1-2"]).read_text(encoding="utf-8"))
    ours = json.loads(_tool().configuration(tmp_path, package, ["a:1-2"], 3).read_text(encoding="utf-8"))
    assert {name for name in ours if ours[name] != app.get(name)} == {
        "vitest", "tempDirName", "cleanTempDir", "concurrency", "allowConsoleColors", "testRunner", "plugins",
        "dryRunTimeoutMinutes",
        *([] if types else ["checkers"]),
    }
    assert ours["testRunner"] == "terp-set-aside"
    assert ours["plugins"] == [*app["plugins"], str(_REPO_ROOT / "tools/stryker_set_aside.mjs")]
    assert ours["dryRunTimeoutMinutes"] == 20, "Stryker's own five minutes are too few on a busy machine"
    assert ours["vitest"] == {"related": False}, "the whole suite, with the configuration vitest finds"
    assert ours["tempDirName"] == str(package.parent), "beside the package, where its modules and neighbours are"
    assert ours["checkers"] == (["terp"] if types else []) and ours["concurrency"] == 3


def test_only_eslint_boundaries_has_no_types_to_check() -> None:
    _tool()
    assert [name for name in PACKAGES if not (_REPO_ROOT / "packages/frontend" / name / "tsconfig.json").is_file()] == ["eslint-boundaries"]


def test_stryker_runs_in_the_package_is_stopped_in_time_and_leaves_nothing_behind(root: pathlib.Path) -> None:
    _tool()
    _commit(root, {LIMITS: SOURCE})
    theirs = root / "packages/frontend/sandbox-of-another-run"
    theirs.mkdir()
    stryker = _Stryker(root, code=124)
    found = _ask(root, stryker, minutes=7)
    assert stryker.cwd == root / CONTRACT
    assert stryker.argv[:4] == ["timeout", "--signal=INT", f"--kill-after={weekly.GRACE_MINUTES}m", "7m"]
    assert stryker.argv[4:-1] == ["/bin/node", str(root / "node_modules/@stryker-mutator/core/bin/stryker.js"), "run"]
    assert found["problem"] == "Stryker stopped after 7 minutes (exit code 124) before it was done. It said: it said nothing"
    assert sorted(path.name for path in (root / "packages/frontend").iterdir()) == ["contract", "sandbox-of-another-run"]
    theirs.rmdir()
    assert _git(root, "status", "--porcelain") == ""
    stryker = _Stryker(root, {})
    _ask(root, stryker)
    assert stryker.argv[0] == "/bin/node", "without a limit nothing stops it"


def test_a_second_run_in_the_same_checkout_is_refused_and_leaves_the_first_alone(root: pathlib.Path) -> None:
    """Else the one that ends first takes the copy of the other away: healthy tests of that one fail
    on files that are gone, and every change counts as caught."""
    _tool()
    _commit(root, {LIMITS: SOURCE})
    refused = []

    class Playing(_Stryker):
        def __call__(self, argv, **options):
            answer = super().__call__(argv, **options)
            second = _Stryker(root, {})
            second.copy = "sandbox-second"
            refused.append(weekly.ask(root, root.parent / "second", "contract", since="HEAD~1", run=second)["problem"])
            assert second.argv == [], "it starts no Stryker"
            assert (root / "packages/frontend" / self.copy / "limits.ts").is_file()
            return answer

    found = _ask(root, Playing(root, {"src/limits.ts": [_mutant(3, "Survived")]}))
    assert refused == [
        "another run is asking the front end of this checkout, and two at a time change each other's answers: "
        "start this one again when that one has ended"
    ]
    assert found["problem"] is None and len(found["open"]) == 1
    assert _ask(root, _Stryker(root, {}))["problem"] is None, "the next one may go when it has ended"


@pytest.mark.parametrize("code", [0, 1], ids=["done", "stopped"])
def test_a_copy_that_cannot_be_removed_is_said_and_is_no_crash(
    root: pathlib.Path, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    _tool()
    _commit(root, {LIMITS: SOURCE})
    remove = shutil.rmtree

    def busy(path, ignore_errors=False, **options):
        if "sandbox-" not in str(path):
            remove(path, ignore_errors=ignore_errors, **options)
        elif not ignore_errors:
            raise OSError(39, "Directory not empty")

    monkeypatch.setattr(shutil, "rmtree", busy)
    stryker = _Stryker(root, {"src/limits.ts": [_mutant(3, "Survived")]}, code=code, said="Error: no space left\n")
    try:
        found = _ask(root, stryker)
    except OSError as error:
        pytest.fail(f"the run ends without results: {error}")
    left = "the copy of the package is still there, remove it: packages/frontend/sandbox-AbC123"
    stopped = "Stryker stopped (exit code 1) before it was done. It said: Error: no space left; "
    assert found["problem"] == (stopped if code else "") + left
    assert len(found["open"]) == 1 - code, "what it did find is kept"


def test_the_stryker_of_this_run_is_one_an_app_may_have() -> None:
    version = _tool().STRYKER
    least = [int(part) for part in check.STRYKER_SUPPORTED.removeprefix("^").split(".")]
    exact = [int(part) for part in version.split(".") if part.isdigit()]
    assert len(exact) == 3 and exact >= least and exact[0] == check.STRYKER_MAJOR
    # No pull request installs it, and `npm audit` does not judge a pull request by it.
    for name in ("package.json", "package-lock.json"):
        assert "stryker" not in (_REPO_ROOT / name).read_text(encoding="utf-8")


def test_the_installation_names_the_exact_version_and_runs_no_script(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tool, calls = _tool(), []

    def npm(argv, *, cwd, **_options):
        calls.append((argv, cwd))
        return subprocess.CompletedProcess(argv, 3)

    assert tool.install(tmp_path, run=npm) == 3
    ((argv, cwd),) = calls
    assert argv[:2] == ["npm", "install"] and cwd == tmp_path
    assert {"--no-save", "--ignore-scripts"} <= set(argv)
    assert argv[-2:] == [f"@stryker-mutator/core@{tool.STRYKER}", f"@stryker-mutator/vitest-runner@{tool.STRYKER}"]
    monkeypatch.setattr(subprocess, "run", npm)
    with pytest.raises(SystemExit) as exited:
        runpy.run_path(tool.__file__, run_name="__main__")
    assert exited.value.code == 3 and len(calls) == 2


# --- what came of it -------------------------------------------------------------------------


def test_each_way_a_mutant_ends_is_caught_not_noticed_no_verdict_or_not_asked(root: pathlib.Path) -> None:
    _tool()
    code = "".join(f"a{n} < b{n}\n" for n in range(1, 13))
    _commit(root, {LIMITS: code})
    stryker = _Stryker(root, {"src/limits.ts": [
        _mutant(1, "Killed"), _mutant(2, "RuntimeError", "a crash"), _mutant(3, "Timeout", "used 30s of processor time without ending"),
        _mutant(4, "Survived"), _mutant(5, "NoCoverage", covered=False), _mutant(6, "CompileError", covered=False),
        _mutant(7, "Timeout"), _mutant(8, "CompileError"), _mutant(9, "Ignored", "Ignored because of excluded mutation \"StringLiteral\""),
        _mutant(10, "Ignored", "the two are the same"), _mutant(4, "Survived", id="again"),
    ]})
    found = _ask(root, stryker)
    assert found["problem"] is None
    assert (found["lines"], found["asked"], found["caught"], found["tests"], found["linesNotAsked"]) == (12, 8, 3, 2, 0)
    assert found["open"] == [
        _place(4, change="- a4 < b4\n+ XX < b4"), _place(4, change="- a4 < b4\n+ XX < b4"),
        _place(5, change="- a5 < b5\n+ XX < b5", why="no test covers it"),
        _place(6, change="- a6 < b6\n+ XX < b6", why="no test covers it"),
    ]
    assert found["noVerdict"] == [_place(7, change="- a7 < b7\n+ XX < b7", why="ran out of time or was ended from outside")]


def test_a_mutant_that_was_asked_and_has_no_result_is_no_answer(root: pathlib.Path) -> None:
    _tool()
    _commit(root, {LIMITS: SOURCE})
    stryker = _Stryker(root, {"src/limits.ts": [_mutant(2, "Pending"), _mutant(3, "Survived"), _mutant(6, "Killed")]})
    found = _ask(root, stryker)
    assert found["problem"] == "Stryker ended without an answer for 1 of 3 mutants"
    assert [place["line"] for place in found["open"]] == [3], "what it did find is kept"


def test_a_line_stryker_did_not_look_at_is_no_answer(root: pathlib.Path) -> None:
    """It says so in its log, goes on without the file and ends well."""
    _tool()
    _commit(root, {LIMITS: SOURCE})
    line = '17:00:00 (1) WARN ProjectReader Glob pattern "limits.ts:1-2" did not result in any files.'
    found = _ask(root, _Stryker(root, {}, said=f"{line}\nDone.\n"))
    assert found["problem"] == f"Stryker did not look at every file it was asked about. It said: {line}"


def test_a_suite_that_fails_on_the_unchanged_code_is_no_answer(root: pathlib.Path) -> None:
    _tool()
    _commit(root, {LIMITS: SOURCE})
    said = (
        "17:00:00 (1) INFO DryRunExecutor Starting initial test run.\n"
        "17:00:01 (1) ERROR DryRunExecutor One or more tests failed in the initial test run:\n"
        "\tlimits > takes the least\n\t\texpected 1 to be 2\n"
        "17:00:01 (1) ERROR Stryker There were failed tests in the initial test run.\nNode.js v22\n"
    )
    assert _ask(root, _Stryker(root, code=1, said=said))["problem"] == (
        "Stryker stopped (exit code 1) before it was done. It said: One or more tests failed in the initial test run: "
        "limits > takes the least expected 1 to be 2"
    )


def test_a_run_that_leaves_no_report_or_ends_with_an_error_is_no_answer(root: pathlib.Path) -> None:
    """Without a report whatever its exit code says, and with an error whatever its report says."""
    _tool()
    _commit(root, {LIMITS: SOURCE})
    found = _ask(root, _Stryker(root, said="Error: no space left\n"))
    assert found["problem"] == "Stryker stopped (exit code 0) before it was done. It said: Error: no space left"
    found = _ask(root, _Stryker(root, {"src/limits.ts": [_mutant(3, "Killed")]}, code=1, said="Error: no space left\n"))
    assert found["problem"] == "Stryker stopped (exit code 1) before it was done. It said: Error: no space left"


def test_the_report_of_an_earlier_run_is_not_the_answer_of_this_one(root: pathlib.Path) -> None:
    _tool()
    _commit(root, {LIMITS: SOURCE})
    assert _ask(root, _Stryker(root, {"src/limits.ts": [_mutant(3, "Killed")]}))["caught"] == 1
    found = _ask(root, _Stryker(root, said="Done.\n"))
    assert found["problem"] == "Stryker stopped (exit code 0) before it was done. It said: Done." and found["caught"] == 0


def test_a_test_that_cannot_judge_rewritten_code_is_set_aside_and_named(root: pathlib.Path) -> None:
    """It reads the source it is about, which Stryker has rewritten; the others go on without it."""
    _tool()
    _commit(root, {LIMITS: SOURCE, f"{CONTRACT}/src/text.test.ts": "", f"{CONTRACT}/src/limits.test.ts": ""})
    aside = {"src/text.test.ts#limits > is written so": "expected 'x' to contain 'y'\n  the rest " + "y" * 400}
    found = _ask(root, _Stryker(root, {"src/limits.ts": [_mutant(3, "Killed")]}, aside=aside, healthy=99))
    assert found["problem"] is None and found["caught"] == 1
    assert found["setAside"] == [
        {"test": f"{CONTRACT}/src/text.test.ts#limits > is written so", "message": "expected 'x' to contain 'y'"}
    ]
    assert found["tests"] == 100, "the ones that judge and the one that does not"
    assert "They fail on code that mutmut or Stryker has rewritten and not changed" in "\n".join(mutation_report.said([found]))


def test_too_many_tests_set_aside_is_no_answer(root: pathlib.Path) -> None:
    _tool()
    _commit(root, {LIMITS: SOURCE})
    aside = {f"src/limits.test.ts#{name}": "no" for name in "ab"}
    found = _ask(root, _Stryker(root, {"src/limits.ts": [_mutant(3, "Survived")]}, aside=aside, healthy=98))
    assert found["problem"] == (
        "2 of 100 tests fail on code that is rewritten and not changed, more than 1 in 100, so the rest is not the "
        "suite that judges a change"
    )
    assert len(found["setAside"]) == 2 and len(found["open"]) == 1, "what it did find is kept"


def test_a_test_file_of_which_no_test_ran_is_no_answer(root: pathlib.Path) -> None:
    """The runner says nothing about a file it could not load when a test of another file fails."""
    _tool()
    names = ["src/broken.test.ts", "src/deep/other.test.tsx", "src/limits.test.ts", "src/text.test.js", "beside.test.ts"]
    _commit(root, {LIMITS: SOURCE, **{f"{CONTRACT}/{name}": "" for name in names}})
    installed = root / CONTRACT / "node_modules/some/its.test.js"
    installed.parent.mkdir(parents=True)
    installed.write_text("", encoding="utf-8")
    stryker = _Stryker(root, {"src/limits.ts": [_mutant(3, "Killed")]}, aside={"src/text.test.js#a": "no"},
                       tested=("src/deep/other.test.tsx",), healthy=200)
    assert _ask(root, stryker)["problem"] == f"no test ran of {CONTRACT}/beside.test.ts, {CONTRACT}/src/broken.test.ts"


_FAKE_VITEST = """
let running = 0;
const strykerPlugins = [{ kind: "TestRunner", name: "vitest", factory: Object.assign((injector) => {
  const [options, dry] = [injector.resolve("options"), injector.resolve("dry")];
  return {
    capabilities: () => "capable",
    init: async () => { if (++running > 2) throw new Error("the one before it still runs"); },
    dispose: async () => { running -= 1; },
    // As vitest does: it stops at the first failure unless it is told to go on.
    dryRun: async () => {
      const first = dry.tests?.findIndex(({ status }) => status === 1) ?? -1;
      return options.disableBail || first < 0 ? dry : { ...dry, tests: dry.tests.slice(0, first + 1) };
    },
    mutantRun: async ({ testFilter }) => ({ status: "survived", testFilter, bail: !options.disableBail }),
  };
}, { inject: ["injector"] }) }];
module.exports = { strykerPlugins };
"""
_USE = """
import { strykerPlugins } from "%s";
const [{ kind, name, factory }] = strykerPlugins;
const [dry, ...asked] = JSON.parse(process.argv[2]);
const injector = (values) => ({
  resolve: (name) => values[name], provideValue: (name, value) => injector({ ...values, [name]: value }),
});
const options = { timeoutMS: 1, jsonReporter: { fileName: process.cwd() + "/mutation.json" } };
// Stryker makes each runner in a process of its own, and one of them plays the unchanged code.
const [first, second] = [0, 1].map(() => factory(injector({ dry, options })));
await first.init();
await second.init();
const answers = [kind, name, factory.inject, first.capabilities(), await first.dryRun({})];
for (const testFilter of asked) {
  for (const one of [first, second]) answers.push(await one.mutantRun({ timeout: 1, testFilter: testFilter ?? undefined }));
}
await first.dispose();
await second.dispose();
console.log(JSON.stringify(answers));
"""


def _play(tmp_path: pathlib.Path, dry: dict, *asked: list[str] | None) -> list:
    """What the runner of the weekly run makes of Stryker's own: the unchanged run, and then for
    each list of tests, or for all, the answer of the process that did that run and of another."""
    plugin = _REPO_ROOT / "tools/stryker_set_aside.mjs"
    assert plugin.is_file(), "tools/stryker_set_aside.mjs is missing"
    assert _NODE, "the runner is a Node module: run this suite where node is"
    module = tmp_path / "node_modules/@stryker-mutator/vitest-runner"
    module.mkdir(parents=True)
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    (module / "index.js").write_text(_FAKE_VITEST, encoding="utf-8")
    (tmp_path / "use.mjs").write_text(_USE % plugin.as_uri(), encoding="utf-8")
    done = subprocess.run([_NODE, "use.mjs", json.dumps([dry, *asked])], cwd=tmp_path, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def _ran(name: str, status: int, message: str | None = None) -> dict:
    said = {} if message is None else {"failureMessage": message}
    return {"id": f"src/a.test.ts#{name}", "name": name, "status": status, **said}


def test_the_runner_leaves_out_every_test_that_fails_on_the_unchanged_code(tmp_path: pathlib.Path) -> None:
    good, fine, twin = _ran("good", 0), _ran("fine", 0), _ran("bad", 0)
    bad, worse = _ran("a > bad", 1, "expected 1 to be 2"), _ran("worse", 1, "no")
    kind, name, inject, capabilities, dry, *mutants = _play(
        tmp_path, {"status": "complete", "tests": [good, bad, worse, twin, fine], "mutantCoverage": {"static": {}}}, [good["id"]], None,
    )
    assert (kind, name, inject, capabilities) == ("TestRunner", "terp-set-aside", ["injector"], "capable")
    assert dry == {"status": "complete", "tests": [good, fine], "mutantCoverage": {"static": {}}}
    assert json.loads((tmp_path / "set-aside.json").read_text(encoding="utf-8"))["aside"] == {
        bad["id"]: "expected 1 to be 2", worse["id"]: "no", twin["id"]: "a test that fails has the same name",
    }
    # A mutant is played with the tests it was given, or with every one that judges, up to the first failure.
    given, every = [good["id"]], [good["id"], fine["id"]]
    assert mutants == [{"status": "survived", "testFilter": tests, "bail": True} for tests in (given, given, every, every)]


def test_the_runner_changes_nothing_when_no_test_fails(tmp_path: pathlib.Path) -> None:
    dry = {"status": "complete", "tests": [_ran("good", 0), _ran("later", 2)]}
    *_, answer, first, second = _play(tmp_path, dry, None)
    assert answer == dry and first == second == {"status": "survived", "bail": True}, "every test, as Stryker asks it"


def test_the_runner_hands_on_a_suite_that_could_not_run(tmp_path: pathlib.Path) -> None:
    error = {"status": "error", "errorMessage": "An error occurred outside of a test run: no module"}
    assert _play(tmp_path, error)[-1] == error
    assert not (tmp_path / "set-aside.json").exists()


@pytest.mark.parametrize("version", [None, "9.0.0"], ids=["not installed", "another version"])
def test_without_this_stryker_the_run_says_how_to_install_it(root: pathlib.Path, version: str | None) -> None:
    _tool()
    _commit(root, {LIMITS: SOURCE})
    shutil.rmtree(root / "node_modules")
    if version:
        _install(root, version)
    found = _ask(root, None)
    assert "run `npm ci`, and then `uv run python tools/frontend_mutation.py`" in str(found["problem"])


def test_without_node_the_run_says_so(root: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _tool()
    _commit(root, {LIMITS: SOURCE})
    monkeypatch.setattr(shutil, "which", lambda name: None if name == "node" else "/usr/bin/git")
    assert _ask(root, None)["problem"] == "Stryker runs with Node: install Node"


def test_the_summary_and_the_issue_name_a_front_end_place_without_a_function() -> None:
    _tool()
    places = [_place(4), _place(9, 12), {**_place(3), "path": "packages/backend/core/src/a.py", "function": "f"}]
    part = {**mutation_report.nothing("contract"), "lines": 90, "asked": 5, "linesNotAsked": 40, "open": places}
    said = "\n".join(mutation_report.said([part, {**part, "linesNotAsked": 1, "open": []}, {**part, "linesNotAsked": 0, "notAsked": 7, "open": []}]))
    assert "| contract | 90 | 5 | 40 lines | 0 | 3 | 0 | 0 of 0 |" in said
    assert "| 90 | 5 | 1 line | 0 |" in said and "| 90 | 5 | 7 | 0 |" in said
    assert f"- {LIMITS}:4, survived every test that covers it: `- a` `+ XX`" in said
    body = mutation_report.issue_body({"open": places, "noVerdict": []}, "https://run")
    assert f"1. `{LIMITS}`: 2\n1. `f` in `packages/backend/core/src/a.py`: 1\n" in body
    assert "`// Stryker disable next-line <mutator>: <reason>`" in body and "`# pragma: no mutate`" in body


# --- the packages' own tests -----------------------------------------------------------------


def _fixed_folders(text: str) -> list[str]:
    """The folders with a fixed name that a test file names under ``node_modules/.cache`` or in the
    system's temporary folder: what stands there outside a call of ``mkdtempSync``."""
    own = re.compile(r"mkdtempSync(\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\))")
    return re.findall(r"node_modules/\.cache/[^\"'`\s]*|\btmpdir\(\)", own.sub("", text))


@pytest.mark.parametrize(("code", "found"), [
    ('const root = "node_modules/.cache/a-tests";', ["node_modules/.cache/a-tests"]),
    ('const root = path.resolve(\n  "node_modules/.cache/a-tests",\n);', ["node_modules/.cache/a-tests"]),
    ('const root = path.join(tmpdir(), "a-tests");', ["tmpdir()"]),
    ("const root = `${os.tmpdir()}/a-tests`;", ["tmpdir()"]),
    ('fs.mkdtempSync(a); const root = path.join(os.tmpdir(), "a");', ["tmpdir()"]),
    ('const root = fs.mkdtempSync(path.resolve("node_modules/.cache/a-tests-"));', []),
    ('const root = mkdtempSync(\n  join(tmpdir(), "a-tests-"),\n);', []),
    ('fs.mkdirSync("node_modules/.cache", { recursive: true });', []),
])
def test_a_folder_with_a_fixed_name_is_found_however_it_is_written(code: str, found: list[str]) -> None:
    assert _fixed_folders(code) == found


def test_no_test_shares_a_folder_with_a_second_run_of_itself() -> None:
    """Stryker plays several mutants side by side in one copy of the package. When a test writes in
    a folder with a fixed name, one run removes what another reads, and a healthy test fails: the
    mutant counts as caught although no test notices it."""
    fixed = {}
    for package in PACKAGES:
        home = _REPO_ROOT / "packages/frontend" / package
        for path in sorted(home.rglob("*.test.*")):
            if "node_modules" not in path.relative_to(home).parts:
                fixed[path.relative_to(home).as_posix()] = _fixed_folders(path.read_text(encoding="utf-8"))
    assert {"src/budget.test.js", "src/routes-codegen.test.js", "vitest.screens.test.ts"} <= fixed.keys()
    assert {name: folders for name, folders in fixed.items() if folders} == {}
