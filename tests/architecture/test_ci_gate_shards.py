"""Both required Python checks must account for the whole suite, once per interpreter."""

import json
import os
import runpy
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tools import check_gate_shards, gate_shards

_ROOT = Path(__file__).resolve().parents[2]


def test_slow_tests_go_to_the_lighter_shard_and_new_tests_alternate() -> None:
    times = {"slow": 30, "middle": 20, "short": 10, "deleted": 90}
    ids = ["new", "short", "middle", "slow", "another", "last"]
    assert gate_shards.partition(ids, times) == {"slow", "new", "last"}
    assert gate_shards.partition(ids, {}) == set(ids[::2])


def test_two_real_xdist_runs_include_new_cases_and_skips_and_respect_markers(
    tmp_path: Path,
) -> None:
    (tmp_path / "test_sample.py").write_text(
        "import pytest\n"
        "@pytest.mark.parametrize('n', [1, 2, 3])\n"
        "def test_number(n): assert n > 0\n"
        "@pytest.mark.skip(reason='no service')\n"
        "def test_skip(): pass\n"
        "@pytest.mark.separate_suite\n"
        "def test_elsewhere(): assert False\n",
        encoding="utf-8",
    )
    for shard in ("1", "2"):
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-n",
                "2",
                "-p",
                "xdist.plugin",
                "-m",
                "not separate_suite",
                "-p",
                "tools.gate_shards",
                "--gate-shard",
                shard,
                "--gate-results",
                shard,
            ],
            env={
                **os.environ,
                "PYTHONPATH": str(_ROOT),
                "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            },
            cwd=tmp_path,
            check=True,
        )
    times = check_gate_shards.check(tmp_path / "1", tmp_path / "2")
    assert set(times) == {
        "test_sample.py::test_number[1]",
        "test_sample.py::test_number[2]",
        "test_sample.py::test_number[3]",
        "test_sample.py::test_skip",
    }


@pytest.mark.parametrize(
    ("collection", "other", "ran", "error"),
    [
        (["a", "b"], ["a", "c"], ["b"], "different tests"),
        (["a", "a"], ["a", "a"], ["a"], "duplicate test IDs"),
        (["a", "b"], ["a", "b"], [], "No tests finished"),
        (["a", "b"], ["a", "b"], ["a"], "Missing .*b.*repeated .*a"),
        (["a", "b"], ["a", "b"], ["b", "c"], "unexpected .*c"),
    ],
)
def test_a_partial_or_duplicate_run_cannot_pass(
    tmp_path: Path, collection, other, ran, error
) -> None:
    first, second = tmp_path / "1", tmp_path / "2"
    for directory, ids, tests in ((first, collection, ["a"]), (second, other, ran)):
        directory.mkdir()
        (directory / "collected.json").write_text(json.dumps(ids), encoding="utf-8")
        (directory / "finished.json").write_text(
            json.dumps([[t, 1] for t in tests]), encoding="utf-8"
        )
    with pytest.raises(SystemExit, match=error):
        check_gate_shards.check(first, second)


def test_refresh_writes_only_the_slowest_tests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for shard in (0, 1, 2, 3):
        ids = [str(n) for n in range(52)] + [f"only-{shard // 2}"]
        directory = tmp_path / str(shard)
        directory.mkdir()
        (directory / "collected.json").write_text(json.dumps(ids), encoding="utf-8")
        times = [[ids[n], n + 0.1] for n in range(shard % 2, len(ids), 2)]
        (directory / "finished.json").write_text(json.dumps(times), encoding="utf-8")
    output = tmp_path / "gate-durations.json"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        sys, "argv", ["check", "0", "1", "--timings", "2", "3", str(output)]
    )
    runpy.run_path(check_gate_shards.__file__, run_name="__main__")
    sample = json.loads(output.read_text(encoding="utf-8"))
    assert sample == {
        **{str(n): 2 * n for n in range(4, 52)},
        "only-0": 52,
        "only-1": 52,
    }


@pytest.mark.parametrize(
    ("name", "prefix"), [("gate", "gate"), ("lower-bound-interpreter", "lower-bound")]
)
def test_a_required_check_needs_both_shards_and_runs_even_on_failure(
    name: str, prefix: str
) -> None:
    jobs = yaml.safe_load(
        (_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    )["jobs"]
    shard = jobs[f"{prefix}-shard"]
    assert shard["strategy"]["matrix"] == {"shard": [1, 2]}
    (suite,) = [step for step in shard["steps"] if "pytest" in step.get("run", "")]
    assert suite["env"]["SHARD"] == "${{ matrix.shard }}"
    assert '-p tools.gate_shards --gate-shard "$SHARD"' in suite["run"]
    assert "-n auto" in suite["run"]
    required = jobs[name]
    assert required["needs"] == f"{prefix}-shard"
    assert required["if"] == "always()"
    guard = required["steps"][0]
    assert guard["env"]["RESULT"] == "${{ needs." + prefix + "-shard.result }}"
    for outcome in ("success", "failure", "cancelled", "skipped"):
        result = subprocess.run(
            ["bash", "-ec", guard["run"]], env={**os.environ, "RESULT": outcome}
        )
        assert (result.returncode == 0) == (outcome == "success")
    commands = "\n".join(step.get("run", "") for step in required["steps"])
    assert (
        f'check_gate_shards.py "$RUNNER_TEMP/shards/{prefix}-1" "$RUNNER_TEMP/shards/{prefix}-2"'
        in commands
    )
    if name == "gate":
        assert "coverage run -m pytest" in suite["run"]
        assert "TERP_TEST_POSTGRES_URL" in shard["env"]
        assert 'coverage combine "$RUNNER_TEMP/shards/gate-1/coverage"' in commands
        assert (
            'coverage combine --append "$RUNNER_TEMP/shards/gate-2/coverage"'
            in commands
        )
        assert commands.strip().endswith("uv run coverage report")
    else:
        assert "--python 3.13" in suite["run"]
