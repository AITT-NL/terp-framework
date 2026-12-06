"""The ``contracts`` job of ci.yml asks the contracts' own questions, where they can be answered.

The contracts at ``packages/spec/`` are a package of their own (ADR 0235), released by their own
tag, and both registries keep a release as it was published. So a published version must still
ship the bytes it published: ``tools/check_spec_shipped.py``, run by this job on every change.
"""

from __future__ import annotations

import pathlib
import re

import yaml

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "ci.yml"
_SHIPPED = "A published contracts version ships the bytes it published"


def _job() -> dict:
    jobs = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    assert "contracts" in jobs, "ci.yml declares no contracts job (ADR 0235)"
    return jobs["contracts"]


def _step(name: str) -> dict:
    for step in _job()["steps"]:
        if step.get("name") == name:
            return step
    raise AssertionError(f"the contracts job has no step {name!r}")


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
