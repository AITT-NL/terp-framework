"""The ``contracts`` job of ci.yml asks the contracts' own questions, where they can be answered.

The contracts at ``packages/spec/`` are a package of their own (ADR 0235): Studio and the runner
read a release of them without this repository. Two things only a job can show:

* **They stand alone.** ``test_repo_split_readiness`` scans their sources and manifests for a
  path that climbs out of their directory, and a scan only knows the spellings it was written
  for. The job copies the directory alone to a place outside the checkout and there runs the
  suite, the build and the pack. A path written to climb from the package into the repository
  around it, however it is spelled, resolves beside the copy, where the repository's files are
  not, and fails.
* **A published version ships the bytes it published.** ``tools/check_spec_shipped.py``.

The copy step is run here as the runner runs it, against stand-ins for ``uv`` and ``npm`` that
record where they ran and whether the repository was still within reach from there.
"""

from __future__ import annotations

import pathlib
import re
import shutil
import subprocess

import yaml

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "ci.yml"
_ALONE = "The contracts stand alone"
_SHIPPED = "A published contracts version ships the bytes it published"

#: Records the command, where it ran, and whether the repository root that two levels up
#: reaches from the package's place in the checkout is still there. Fails where told to.
_STAND_IN = """#!/usr/bin/env bash
reach=alone
[ -e ../../REPOSITORY_ROOT ] && reach=reaches
printf '%s\\t%s\\t%s\\t%s\\n' "$(basename "$0")" "$(pwd -P)" "$reach" "$*" >> "$STEP_LOG"
case "$*" in *"$FAIL_ON"*) [ -n "$FAIL_ON" ] && exit 3 ;; esac
exit 0
"""


def _job() -> dict:
    jobs = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    assert "contracts" in jobs, "ci.yml declares no contracts job (ADR 0235)"
    return jobs["contracts"]


def _step(name: str) -> dict:
    for step in _job()["steps"]:
        if step.get("name") == name:
            return step
    raise AssertionError(f"the contracts job has no step {name!r}")


def _run_alone(tmp_path: pathlib.Path, fail_on: str = "") -> tuple[int, str, list[list[str]], pathlib.Path]:
    step = _step(_ALONE)
    assert "working-directory" not in step, "the step runs in the copy, never in the checkout"
    script = step["run"]
    copied = re.search(r'cp -R (\S+) "\$alone"', script)
    assert copied, "the step copies the contracts' directory to $alone"
    assert copied.group(1) == "packages/spec"
    checkout, temp, bin_dir = tmp_path / "checkout", tmp_path / "runner-temp", tmp_path / "bin"
    package = checkout / copied.group(1)
    for name, text in {"VERSION": "1.2.3\n", "pyproject.toml": "[project]\n", "tests/test_a.py": ""}.items():
        (package / name).parent.mkdir(parents=True, exist_ok=True)
        (package / name).write_text(text, encoding="utf-8")
    # Where a `..` from the package lands in the checkout: the repository's own root.
    (checkout / "REPOSITORY_ROOT").write_text("", encoding="utf-8")
    for directory in (temp, bin_dir):
        directory.mkdir()
    for tool in ("uv", "npm"):
        (bin_dir / tool).write_text(_STAND_IN, encoding="utf-8")
        (bin_dir / tool).chmod(0o755)
    log = tmp_path / "step.log"
    log.write_text("", encoding="utf-8")
    done = subprocess.run(
        # Without -e: the step's own `set -eu` is what stops it at a failing command.
        [shutil.which("bash") or "bash", "-c", script],
        cwd=checkout,
        env={"PATH": f"{bin_dir}:/usr/bin:/bin", "RUNNER_TEMP": str(temp), "STEP_LOG": str(log),
             "FAIL_ON": fail_on},
        capture_output=True,
        text=True,
        check=False,
    )
    ran = [line.split("\t") for line in log.read_text(encoding="utf-8").splitlines()]
    return done.returncode, done.stdout + done.stderr, ran, package


def test_the_suite_the_build_and_the_pack_run_in_a_copy_outside_the_checkout(tmp_path: pathlib.Path) -> None:
    code, said, ran, package = _run_alone(tmp_path)
    assert code == 0, said
    assert [(tool, args) for tool, _where, _reach, args in ran] == [
        ("uv", "run --isolated --no-project --python 3.12 --with pytest python -m pytest"),
        ("uv", "build"),
        ("npm", "pack --dry-run"),
    ]
    places = {pathlib.Path(where) for _tool, where, _reach, _args in ran}
    assert len(places) == 1, f"all three run in the one copy: {places}"
    (copy,) = places
    assert (tmp_path / "runner-temp").resolve() in copy.parents
    assert (tmp_path / "checkout").resolve() not in copy.parents
    assert sorted(p.relative_to(copy).as_posix() for p in copy.rglob("*") if p.is_file()) == sorted(
        p.relative_to(package).as_posix() for p in package.rglob("*") if p.is_file()
    ), "the copy is the contracts' directory and nothing else"
    assert {reach for _tool, _where, reach, _args in ran} == {"alone"}, (
        "from the copy, the repository a `..` reaches in the checkout is not there"
    )


def test_a_failing_command_fails_the_step_and_stops_it(tmp_path: pathlib.Path) -> None:
    code, _said, ran, _package = _run_alone(tmp_path, fail_on="build")
    assert code != 0
    assert [args for _tool, _where, _reach, args in ran][-1] == "build", "nothing runs after it"


def test_the_job_compares_a_published_version_with_the_bytes_it_ships() -> None:
    step = _step(_SHIPPED)
    assert step["run"].endswith("python tools/check_spec_shipped.py packages/spec")
    assert "if" not in step and "continue-on-error" not in step


def test_the_job_needs_no_credential_and_pins_every_action() -> None:
    job = _job()
    assert "permissions" not in job, "the workflow's read-only default is all it needs"
    for step in job["steps"]:
        uses = step.get("uses")
        if uses:
            assert re.fullmatch(r"[^@\s]+@[0-9a-f]{40}", uses), f"{uses} is not pinned by digest"
            if uses.startswith("actions/checkout@"):
                assert step["with"]["persist-credentials"] is False
