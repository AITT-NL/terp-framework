"""The framework's full mutation run and its record: ``tools/framework_mutation.py`` (ADR 0232)."""

from __future__ import annotations

import json
import os
import pathlib
import runpy
import subprocess
import sys

import pytest
import terp_spec
import yaml

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "tools"))

import framework_mutation as tool

_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "mutation.yml"
_TOOLS = {"mutmut": "3.10.0", "python": "3.15"}


def _write(results: pathlib.Path, package: str, shard: int, undetected=None, **fields) -> None:
    found = {"mutants": 10, "detected": 10, "notRun": 0, "undetected": undetected or {}, "exitCode": 0, "tools": _TOOLS}
    found.update(fields, package=package, shard=shard)
    found["mutants"] = max(found["mutants"], found["detected"] + sum(found["undetected"].values()))
    results.mkdir(parents=True, exist_ok=True)
    (results / f"results-{package}-{shard}.json").write_text(json.dumps(found), encoding="utf-8")


def _every_shard(results: pathlib.Path, tools=_TOOLS, **by_package) -> None:
    for package, (_, shards) in tool.PACKAGES.items():
        for shard in range(shards):
            _write(results, package, shard, by_package.get(package, {}) if shard == 0 else {}, tools=tools)


def _record(path: pathlib.Path, tools=_TOOLS, **counts) -> pathlib.Path:
    packages = {k: {"undetected": v} for k, v in counts.items()}
    path.write_text(json.dumps({"schemaVersion": 1, "tools": tools, "packages": packages}))
    return path


def test_each_file_of_a_package_is_in_exactly_one_shard_and_stays_there() -> None:
    for package, (_, shards) in tool.PACKAGES.items():
        files = tool.package_files(_REPO_ROOT, package)
        assert files and all(path.startswith("src/terp/") and path.endswith(".py") for path in files)
        split = [tool.shard_files(_REPO_ROOT, package, shard) for shard in range(shards)]
        assert sorted(path for part in split for path in part) == sorted(files)
        assert all(split), f"{package} has an empty shard"
    # By its own path alone: a file added elsewhere never moves it.
    assert tool.shard_of("src/terp/core/decisions.py", 2) == tool.shard_of("src/terp/core/decisions.py", 2)
    with pytest.raises(tool.MutationRunError, match="numbered 0 to 1"):
        tool.shard_files(_REPO_ROOT, "core", 2)


def test_the_copy_lays_each_package_out_where_mutmut_imports_from(tmp_path: pathlib.Path) -> None:
    repo = tmp_path / "repo"
    for name, text in {
        "pyproject.toml": "[project]\nname = 'x'\n",
        "tests/test_x.py": "",
        "packages/backend/core/src/terp/core/a.py": "A = 1\n",
        "packages/backend/capabilities/mail/src/terp/capabilities/mail/b.py": "B = 1\n",
        "node_modules/left/out.js": "",
    }.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", "-A", "-f"], cwd=repo, check=True)
    (repo / "untracked.py").write_text("")
    (repo / "uv.lock").write_text("version = 1\n")  # ignored in the checkout, and read by the suite
    tree = tmp_path / "tree"
    (tree / "left-over").mkdir(parents=True)  # an earlier run's tree is replaced, not added to
    tool.lay_out(repo, tree, ["src/terp/core/a.py"])
    assert not (tree / "left-over").exists()
    assert (tree / "uv.lock").read_text() == "version = 1\n"
    tracked = subprocess.run(["git", "ls-files"], cwd=tree, check=True, capture_output=True, text=True).stdout
    assert "uv.lock" not in tracked.split() and "pyproject.toml" in tracked.split()
    assert (tree / "src/terp/core/a.py").read_text() == "A = 1\n"
    assert (tree / "src/terp/capabilities/mail/b.py").is_file()
    assert (tree / "packages/backend/core/src/terp/core/a.py").is_file(), "the tests read the original layout"
    assert not (tree / "node_modules").exists() and not (tree / "untracked.py").exists()
    config = (tree / "pyproject.toml").read_text()
    assert 'source_paths = ["src/terp/core/a.py"]' in config
    assert 'pytest_add_cli_args_test_selection = ["tests", "apps/example/tests"]' in config
    assert '"uv.lock"' in config.partition("also_copy = ")[2].splitlines()[0]
    # The stats, the clean run and each mutant run the suite in a process none of the others ran
    # it in: a test that declares a table in its body fails the second time in one.
    assert 'process_isolation = "forkserver"' in config


def test_a_shard_runs_mutmut_in_the_copy_and_writes_what_it_recorded(tmp_path: pathlib.Path, monkeypatch) -> None:
    monkeypatch.setenv("PYTHONPATH", "/elsewhere")
    calls = []

    def run(argv, **options):
        calls.append((argv, options.get("cwd")))
        if argv[:2] == ["git", "ls-files"]:
            return subprocess.CompletedProcess(argv, 0, stdout=b"pyproject.toml\0", stderr=b"")
        if argv[1:3] == ["-m", "mutmut"]:
            # The contracts the suite imports are the copy's own, and an interpreter a test starts
            # imports the copy's code as mutmut's own does: each on a path that already exists.
            mutants = options["cwd"] / "mutants"
            paths = [mutants / terp_spec.spec_dir().relative_to(_REPO_ROOT), mutants / "src", mutants]
            assert options["env"]["PYTHONPATH"].split(os.pathsep) == [*map(str, paths), "/elsewhere"]
            assert all(path.is_dir() for path in paths)
            meta = options["cwd"] / "mutants/src/terp/migrations/a.py.meta"
            meta.parent.mkdir(parents=True)
            meta.write_text(json.dumps({"exit_code_by_key": {"terp.migrations.a.x_f__mutmut_1": 0}}))
            return subprocess.CompletedProcess(argv, 0)
        return subprocess.CompletedProcess(argv, 0, stdout=b"", stderr=b"")

    out = tool.run_shard(_REPO_ROOT, tmp_path, "migrations", 0, 3, run=run)
    assert json.loads(out.read_text()) == {
        "mutants": 1, "detected": 0, "notRun": 0, "undetected": {"terp.migrations.a.x_f": 1},
        "package": "migrations", "shard": 0, "exitCode": 0, "tools": tool.tools(),
    }
    assert tool.tools()["python"] == f"{sys.version_info.major}.{sys.version_info.minor}"
    (mutmut, cwd), = [call for call in calls if call[0][1:3] == ["-m", "mutmut"]]
    assert mutmut[3:] == ["run", "--max-children", "3"] and cwd == tmp_path / "migrations-0"
    assert [call[0][4:] for call in calls if call[0][0] == "git" and "-c" in call[0]] == [
        ["user.email=mutation-run@invalid", "init", "-q"],
        ["user.email=mutation-run@invalid", "add", "-A", "-f"],
        ["user.email=mutation-run@invalid", "commit", "-q", "--no-verify", "-m", "The tree under test"],
    ]


def test_a_shard_out_of_time_tells_mutmut_to_stop_and_still_writes_what_it_found(tmp_path: pathlib.Path) -> None:
    def run(argv, **options):
        if argv[:2] == ["git", "ls-files"]:
            return subprocess.CompletedProcess(argv, 0, stdout=b"pyproject.toml\0", stderr=b"")
        if "mutmut" in argv:
            # mutmut saves each verdict as it lands; SIGINT stops it with the rest not run.
            assert argv[:4] == ["timeout", "--signal=INT", f"--kill-after={tool.GRACE_MINUTES}m", "5m"]
            meta = options["cwd"] / "mutants/src/terp/migrations/a.py.meta"
            meta.parent.mkdir(parents=True)
            meta.write_text(json.dumps({"exit_code_by_key": {"terp.migrations.a.x_f__mutmut_1": 1, "terp.migrations.a.x_f__mutmut_2": None}}))
            return subprocess.CompletedProcess(argv, 124)
        return subprocess.CompletedProcess(argv, 0, stdout=b"", stderr=b"")

    out = tool.run_shard(_REPO_ROOT, tmp_path, "migrations", 0, 2, minutes=5, run=run)
    found = json.loads(out.read_text())
    assert (found["exitCode"], found["detected"], found["notRun"]) == (124, 1, 1)
    for package, (_, shards) in tool.PACKAGES.items():
        for shard in range(shards):
            if (package, shard) != ("migrations", 0):
                _write(tmp_path, package, shard)
    assert "red: migrations shard 0 did not finish: mutmut exited 124 with 1 of 2 mutants not run" in tool.check(tmp_path)[1]


def test_a_shard_with_no_file_or_no_such_shard_reaches_no_verdict(tmp_path: pathlib.Path, capsys) -> None:
    with pytest.raises(tool.MutationRunError, match="migrations shard 0 holds no Python file"):
        tool.run_shard(tmp_path, tmp_path / "work", "migrations", 0, 1)
    # The contracts the copy's suite imports are found where the package lies, never assumed.
    with pytest.raises(tool.MutationRunError, match="not from this checkout: run the tool with"):
        tool._contracts_in(tmp_path)
    assert tool.main(["run", "--package", "core", "--shard", "5", "--work", str(tmp_path / "work")]) == 1
    assert "red: core runs in 2 shard(s), numbered 0 to 1" in capsys.readouterr().err


def test_what_mutmut_recorded_is_detected_undetected_or_not_run(tmp_path: pathlib.Path) -> None:
    meta = tmp_path / "mutants/src/terp/core/a.py.meta"
    meta.parent.mkdir(parents=True)
    meta.write_text(json.dumps({"exit_code_by_key": {
        "terp.core.a.x_f__mutmut_1": 1,  # a test failed
        "terp.core.a.x_f__mutmut_2": 0,  # survived
        "terp.core.a.x_f__mutmut_3": 33,  # no test runs it
        "terp.core.a.x_g__mutmut_1": None,  # never run
        "terp.core.a.x_g__mutmut_2": -9,  # crashed the test process
    }}))
    assert tool.results(tmp_path) == {
        "mutants": 5, "detected": 2, "notRun": 1, "undetected": {"terp.core.a.x_f": 2},
    }


def test_more_undetected_mutants_than_the_record_is_red_and_names_where(tmp_path: pathlib.Path) -> None:
    results = tmp_path / "results"
    _every_shard(results, core={"terp.core.a.x_f": 3, "terp.core.b.x_g": 1})
    record = _record(tmp_path / "record.json", core=3, arch=0, cli=0, migrations=0, capabilities=0)
    code, text = tool.check(results, record)
    assert code == 1
    assert "red: core: 4 of 24 mutants no test detects, 1 more than the record's 3" in text
    assert "terp.core.a.x_f (3), terp.core.b.x_g (1)" in text
    assert "arch: 0 of 20 mutants no test detects, as the record holds" in text


def test_fewer_is_green_and_says_how_to_lower_the_record(tmp_path: pathlib.Path) -> None:
    results = tmp_path / "results"
    _every_shard(results, cli={"terp.cli.x_h": 1})
    record = _record(tmp_path / "record.json", core=2, arch=0, cli=1, migrations=0, capabilities=0)
    code, text = tool.check(results, record)
    assert code == 0 and "core: 0 of 20 mutants no test detects, 2 fewer than the record's 2: lower it" in text
    assert tool.record(results, record) == (0, "recorded: arch 0, capabilities 0, cli 1, core 0, migrations 0")
    assert tool.check(results, record)[0] == 0
    assert json.loads(record.read_text())["packages"]["core"] == {"undetected": 0}


def test_a_package_with_no_record_or_no_verdict_is_red(tmp_path: pathlib.Path) -> None:
    results = tmp_path / "results"
    _every_shard(results)
    (results / "results-cli-3.json").unlink()  # a shard that never wrote its results
    _write(results, "core", 1, notRun=4, exitCode=1)  # one that stopped part of the way
    code, text = tool.check(results, tmp_path / "absent.json")
    assert code == 1
    assert "red: cli shard 3 wrote no results: its run did not finish" in text
    assert "red: core shard 1 did not finish: mutmut exited 1 with 4 of 10 mutants not run" in text
    assert "red: migrations: 0 of 10 mutants no test detects, and the record holds none: record it" in text
    assert "cli:" not in text.replace("red: cli shard", "")
    # Only a finished package is recorded; the first record is a baseline like any other.
    record = tmp_path / "record.json"
    assert tool.record(results, record) == (
        0, "recorded a new baseline, measured with mutmut 3.10.0 on Python 3.15: arch 0, capabilities 0, migrations 0",
    )


def test_the_record_only_shrinks(tmp_path: pathlib.Path) -> None:
    results = tmp_path / "results"
    _every_shard(results, arch={"terp.arch.x_r": 2})
    record = _record(tmp_path / "record.json", arch=1)
    before = record.read_text()
    assert tool.record(results, record) == (
        1, "refused: the record only shrinks, and arch measured more than it holds",
    )
    assert record.read_text() == before


def test_counts_compare_only_between_runs_the_same_tools_measured(tmp_path: pathlib.Path) -> None:
    results = tmp_path / "results"
    newer = {"mutmut": "3.11.0", "python": "3.15"}
    _every_shard(results, tools=newer, core={"terp.core.a.x_f": 5})
    record = _record(tmp_path / "record.json", core=2, arch=0, cli=0, migrations=0, capabilities=0)
    code, text = tool.check(results, record)
    assert code == 1
    assert (
        "red: this run was measured with mutmut 3.11.0 on Python 3.15, the record with mutmut 3.10.0 "
        "on Python 3.15: their counts do not compare" in text
    )
    assert "core: 5 of 25 mutants no test detects\n" in text + "\n" and "more than" not in text
    # New tools take a new baseline, the one time a count grows; the same tools never do.
    assert tool.record(results, record) == (
        0, "recorded a new baseline, measured with mutmut 3.11.0 on Python 3.15: arch 0, capabilities 0, cli 0, core 5, migrations 0",
    )
    assert json.loads(record.read_text())["tools"] == newer and tool.check(results, record)[0] == 0
    _every_shard(results, tools=newer, core={"terp.core.a.x_f": 6})
    assert tool.record(results, record)[0] == 1


def test_a_new_baseline_holds_only_what_the_new_tools_measured(tmp_path: pathlib.Path) -> None:
    results = tmp_path / "results"
    _every_shard(results, tools={"mutmut": "3.11.0", "python": "3.15"})
    (results / "results-cli-0.json").unlink()
    record = _record(tmp_path / "record.json", core=2, cli=1)
    assert tool.record(results, record)[0] == 0
    assert "cli" not in json.loads(record.read_text())["packages"], "the old tools' count is not kept"
    assert "red: cli shard 0 wrote no results" in tool.check(results, record)[1]


_MIXED = "the shards ran with different tools (mutmut 3.10.0 on Python 3.15; mutmut 3.11.0 on Python 3.15): run them again together"


@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        (lambda results: _write(results, "core", 1, tools={"mutmut": "3.11.0", "python": "3.15"}), _MIXED),
        (lambda results: [path.unlink() for path in results.iterdir()], "no package finished, so there is nothing to record"),
        (lambda results: _every_shard(results, tools=None), "the results do not name the tools that measured them"),
    ],
    ids=["mixed tools", "nothing finished", "unnamed tools"],
)
def test_the_record_is_never_written_from_results_it_cannot_place(tmp_path: pathlib.Path, change, refusal: str) -> None:
    results = tmp_path / "results"
    _every_shard(results)
    change(results)
    record = _record(tmp_path / "record.json", core=1)
    before = record.read_text()
    assert tool.record(results, record) == (1, f"refused: {refusal}")
    assert record.read_text() == before


def test_shards_measured_with_different_tools_reach_no_verdict(tmp_path: pathlib.Path) -> None:
    results = tmp_path / "results"
    _every_shard(results)
    _write(results, "core", 1, tools={"mutmut": "3.11.0", "python": "3.15"})
    code, text = tool.check(results, _record(tmp_path / "record.json", core=0))
    assert (code, text) == (1, f"red: {_MIXED}")


def test_the_command_line_runs_checks_and_records(tmp_path: pathlib.Path, monkeypatch, capsys) -> None:
    ran = []
    monkeypatch.setattr(tool, "run_shard", lambda *args, **options: ran.append((args, options)) or tmp_path / "out.json")
    assert tool.main(["run", "--package", "cli", "--shard", "2", "--work", str(tmp_path / "w"), "--max-children", "4", "--minutes", "300"]) == 0
    assert ran == [((tool.ROOT, (tmp_path / "w").resolve(), "cli", 2, 4), {"minutes": 300})]
    assert capsys.readouterr().out.strip() == str(tmp_path / "out.json")
    results, record = tmp_path / "results", tmp_path / "record.json"
    _every_shard(results)
    assert tool.main(["check", "--results", str(results), "--record", str(record)]) == 1
    assert tool.main(["record", "--results", str(results), "--record", str(record)]) == 0
    assert tool.main(["check", "--results", str(results), "--record", str(record)]) == 0
    assert "core: 0 of 20 mutants no test detects, as the record holds" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["framework_mutation.py", "check", "--results", str(tmp_path / "none"), "--record", str(record)])
    with pytest.raises(SystemExit) as exited:
        runpy.run_path(str(_REPO_ROOT / "tools" / "framework_mutation.py"), run_name="__main__")
    assert exited.value.code == 1


def test_the_committed_record_names_only_packages_the_run_measures() -> None:
    document = json.loads(tool.RECORD.read_text(encoding="utf-8"))
    assert document["schemaVersion"] == 1 and set(document["packages"]) <= set(tool.PACKAGES)
    assert (document["tools"] is None) == (not document["packages"]), "a count names what measured it"


def test_the_workflow_runs_every_shard_weekly_and_holds_the_record() -> None:
    workflow = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
    assert workflow[True]["schedule"] and "workflow_dispatch" in workflow[True]
    assert workflow["permissions"] == {"contents": "read"}
    shard = workflow["jobs"]["shard"]
    matrix = {(row["package"], row["shard"]) for row in shard["strategy"]["matrix"]["include"]}
    assert matrix == {(package, n) for package, (_, shards) in tool.PACKAGES.items() for n in range(shards)}
    runs = "\n".join(step.get("run", "") for step in shard["steps"])
    assert 'tools/framework_mutation.py run --package "$PACKAGE" --shard "$SHARD"' in runs
    (run,) = [step for step in shard["steps"] if "framework_mutation.py run" in step.get("run", "")]
    minutes = int(run["run"].partition("--minutes ")[2].split()[0])
    assert minutes + tool.GRACE_MINUTES < run["timeout-minutes"] < shard["timeout-minutes"], (
        "the tool stops mutmut and writes its results before the step is stopped, and the job uploads them"
    )
    record = workflow["jobs"]["record"]
    assert record["needs"] == "shard" and record["if"] == "always()"
    assert "tools/framework_mutation.py check --results .mutation" in "\n".join(
        step.get("run", "") for step in record["steps"]
    )
