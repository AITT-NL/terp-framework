"""How many CPUs a process may use, in a container as on a host (ADR 0258)."""

from __future__ import annotations

import importlib
import importlib.util
import os
import pathlib

import pytest


def _usable(tmp_path: pathlib.Path, quotas: dict[str, str], own: str | None = "0::/app/job\n") -> int:
    """``usable_cpus()`` over a made-up tree of control groups, each with its ``cpu.max``."""
    name = "terp.cli.cpus"
    assert importlib.util.find_spec(name) is not None, f"{name} is missing"
    groups = tmp_path / "cgroup"
    (groups / "app" / "job").mkdir(parents=True)
    for group, quota in quotas.items():
        (groups / group / "cpu.max").write_text(quota, encoding="utf-8")
    mine = tmp_path / "self"
    if own is not None:
        mine.write_text(own, encoding="utf-8")
    return importlib.import_module(name).usable_cpus(mine, groups)


@pytest.mark.parametrize(
    ("quotas", "cpus"),
    [
        ({}, 16),  # no quota anywhere
        ({"app/job": "max 100000\n"}, 16),
        ({"app/job": "200000 100000\n"}, 2),
        ({"app/job": "150000 100000\n"}, 1),  # rounded down: a second worker would only wait
        ({"app/job": "50000 100000\n"}, 1),  # never none
        ({"app/job": "400000 100000\n", "app": "300000 100000\n"}, 3),  # a tighter group above
        ({"app/job": "max 100000\n", ".": "500000 100000\n"}, 5),
        ({"app/job": "3200000 100000\n"}, 16),  # a quota above what the process may run on
        ({"app/job": "unreadable"}, 16),
    ],
)
def test_the_tightest_quota_counts(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, quotas: dict[str, str], cpus: int
) -> None:
    monkeypatch.setattr(os, "process_cpu_count", lambda: 16)
    assert _usable(tmp_path, quotas) == cpus


def test_without_control_groups_the_process_s_own_count_is_the_answer(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(os, "process_cpu_count", lambda: 3)
    assert _usable(tmp_path, {"app/job": "100000 100000\n"}, own=None) == 3


def test_a_container_that_sees_only_its_own_group_reads_the_top_one(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(os, "process_cpu_count", lambda: None)  # a count the system cannot give
    assert _usable(tmp_path, {".": "200000 100000\n"}, own="0::/\n") == 1
    monkeypatch.setattr(os, "process_cpu_count", lambda: 16)
    (tmp_path / "again").mkdir()
    assert _usable(tmp_path / "again", {".": "200000 100000\n"}, own="0::/\n") == 2
