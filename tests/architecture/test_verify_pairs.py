"""Opt-in pairing keeps the order of the report and the meaning of a red check."""

import json
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from terp.cli import cpus, verify, verify_pairs as pairs
from terp.cli.diff_mutation_frontend import _unfinished
from terp.cli.verify_order import run_in_lines

NAMES = ("backend-tests", "decision-examples", "frontend-tests", "frontend-screens",
         "diff-mutation", "frontend-diff-mutation", "other")
BOTH = ("tests", "mutations")


@pytest.fixture
def worker(monkeypatch):
    local = threading.local()
    monkeypatch.setattr(cpus, "usable_cpus", lambda: 4)
    monkeypatch.setattr(cpus, "processes_left", lambda: 1000)
    monkeypatch.setattr(pairs, "_headroom", lambda: True)
    monkeypatch.setattr(os, "sched_getaffinity", lambda _: getattr(local, "mask", {2, 4, 6, 8}), raising=False)
    monkeypatch.setattr(os, "sched_setaffinity", lambda _, mask: setattr(local, "mask", mask), raising=False)
    monkeypatch.setattr(os, "process_cpu_count", lambda: len(os.sched_getaffinity(0)))
    monkeypatch.setattr(sys, "platform", "linux")
    return local


def schedule(names, body, enabled=BOTH):
    return run_in_lines([SimpleNamespace(id=n) for n in names], body, paired=enabled)


def test_full_profile_and_scoped_release(worker, tmp_path, monkeypatch, capsys):
    meet = threading.Barrier(2)
    events = []
    (tmp_path / "pyproject.toml").write_text('[tool.terp.verify]\npaired_checks=["tests","mutations"]')
    def check(name):
        events.append(name)
        if name in ("backend-tests", "frontend-tests", "diff-mutation", "frontend-diff-mutation"):
            assert worker.mask == ({4, 8} if name.startswith("frontend-") else {2, 6})
            meet.wait(5)
        else:
            assert not hasattr(worker, "mask")
        return (1 if name == "frontend-tests" else 0), name

    monkeypatch.setattr(verify, "_run_subprocess", lambda spec, root: check(spec.id))
    monkeypatch.setattr(verify, "_run_frontend_tests", lambda root: check("frontend-tests"))
    monkeypatch.setattr(verify, "run_named_check", lambda spec, *_: (*check(spec.id), {}))
    for profile, selected in [("full", NAMES[:-1]), ("release", ("backend-tests", "frontend-tests"))]:
        events.clear()
        assert verify.run_verify_command(profile=profile, root=str(tmp_path), only=list(selected), fmt="json") == 1
        report = json.loads(capsys.readouterr().out)
        assert [c["id"] for c in report["checks"]] == list(selected)
        assert [c["id"] for c in report["checks"] if not c["ok"]] == ["frontend-tests"]
        assert set(events[:2]) == {"backend-tests", "frontend-tests"}
        if profile == "full":
            assert events[2:4] == ["decision-examples", "frontend-screens"]
            assert set(events[4:]) == set(NAMES[4:6])


def test_only_the_requested_phase_and_no_custom_command(worker):
    def body(check):
        paired = hasattr(worker, "mask")
        assert paired == (check.id in NAMES[4:6])
        return {"id": check.id}, check.id

    names = ("backend-tests", "other", "frontend-tests", *NAMES[4:6])
    assert [r["id"] for r in schedule(names, body, ("mutations",))] == list(names)


@pytest.mark.parametrize("value", [True, "tests", ["unknown"], [[]]])
def test_signed_and_local_declarations_reject_invalid_settings(value):
    with pytest.raises(SystemExit, match="paired_checks"):
        verify.declared_checks_from_manifest({"tool": {"terp": {"verify": {"paired_checks": value}}}})


@pytest.mark.parametrize("why", ["two", "three", "larger", "pids", "memory", "unreadable",
                                 "mask", "refused", "trimmed", "thread", "platform", "disabled"])
def test_fallback_is_once_in_original_order(worker, monkeypatch, why):
    if why in {"two", "three", "larger"}:
        monkeypatch.setattr(cpus, "usable_cpus", lambda: {"two": 2, "three": 3, "larger": 8}[why])
    if why == "pids":
        monkeypatch.setattr(cpus, "processes_left", lambda: 99)
    if why == "memory":
        monkeypatch.setattr(pairs, "_headroom", lambda: False)
    if why == "unreadable":
        def unreadable():
            raise OSError
        monkeypatch.setattr(pairs, "_headroom", unreadable)
    if why == "mask":
        monkeypatch.setattr(os, "sched_getaffinity", lambda _: {1, 2, 3})
    if why in {"refused", "trimmed"}:
        def limit(_, mask):
            if 4 in mask and why == "refused":
                raise PermissionError
            worker.mask = mask - {4}
        monkeypatch.setattr(os, "sched_setaffinity", limit)
    if why == "thread":
        submit = ThreadPoolExecutor.submit
        def second(self, fn, index):
            if index:
                raise RuntimeError("no second worker")
            return submit(self, fn, index)
        monkeypatch.setattr(ThreadPoolExecutor, "submit", second)
    if why == "platform":
        monkeypatch.setattr(sys, "platform", "darwin")
    ran = []
    def body(check):
        assert not hasattr(worker, "mask")
        ran.append(check.id)
        return {}, check.id
    schedule(NAMES, body, () if why == "disabled" else BOTH)
    assert ran == list(NAMES)


@pytest.mark.parametrize("first", ["frontend-tests", "backend-tests"])
def test_either_error_stops_sibling_and_prevents_later_work(worker, first, monkeypatch):
    meet = threading.Barrier(2)
    ended = threading.Event()
    started = []
    def body(check):
        started.append(check.id)
        meet.wait(5)
        if check.id == first:
            raise ValueError("broken")
        assert ended.wait(5)
        return {}, check.id

    monkeypatch.setattr("terp.cli.programs._signal", lambda *_: ended.set())
    monkeypatch.setattr("terp.cli.programs._processes", lambda: [(999, os.getpid())] if started else [])
    with pytest.raises(ValueError, match="broken"):
        schedule(NAMES, body)
    assert sorted(started) == ["backend-tests", "frontend-tests"]


def test_cgroup_ancestors_and_host(tmp_path):
    own, mem = tmp_path / "self", tmp_path / "mem"
    group = tmp_path / "parent" / "leaf"
    group.mkdir(parents=True)
    own.write_text("0::/parent/leaf\n")
    mem.write_text("MemAvailable: 3145728 kB\n")
    for folder in (group, group.parent):
        for name, value in [("cpu.max", "400000 100000"), ("pids.max", "max"), ("memory.max", "max")]:
            (folder / name).write_text(value)
    assert pairs._headroom(own, tmp_path, mem)
    for name, value in [("cpu.max", "200000 100000"), ("pids.max", "101"), ("memory.max", str(2**31))]:
        file = group.parent / name
        before = file.read_text()
        file.write_text(value)
        (group.parent / name.replace("max", "current")).write_text("2")
        assert not pairs._headroom(own, tmp_path, mem)
        file.write_text(before)
    for name in ("cpu.max", "memory.max", "pids.max"):
        (tmp_path / name).write_text((group / name).read_text())
    (tmp_path / "memory.max").write_text(str(3 * 1024**3))
    (tmp_path / "memory.current").write_text(str(3 * 1024**3 - 100 * 1024**2))
    assert not pairs._headroom(own, tmp_path, mem)
    (tmp_path / "memory.max").write_text("max")
    assert pairs._headroom(own, tmp_path, mem)
    own.write_text("0::/../other")
    assert not pairs._headroom(own, tmp_path, mem)
    mem.write_text("MemAvailable: 100 kB")
    own.write_text("0::/parent/leaf")
    assert not pairs._headroom(own, tmp_path, mem)
    own.write_text("0::/\n")
    assert not pairs._headroom(own, group, mem)


@pytest.mark.skipif(not hasattr(os, "sched_getaffinity"), reason="Linux CPU affinity")
def test_children_inherit_their_own_budget(monkeypatch):
    before = os.sched_getaffinity(0)
    if len(before) < 4:
        pytest.skip("needs four CPUs")
    monkeypatch.setattr(cpus, "usable_cpus", lambda: 4)
    monkeypatch.setattr(cpus, "processes_left", lambda: 1000)
    monkeypatch.setattr(pairs, "_headroom", lambda: True)
    def body(check):
        output = subprocess.check_output([sys.executable, "-c", "import os; print(*os.sched_getaffinity(0))"])
        return {"mask": set(map(int, output.split()))}, check.id
    a, b = schedule(("backend-tests", "frontend-tests"), body)
    assert len(a["mask"]) == len(b["mask"]) == 2
    assert a["mask"].isdisjoint(b["mask"])
    assert os.sched_getaffinity(0) == before


def test_pairing_settings_preserve_pinned_checks():
    with pytest.raises(SystemExit, match="pinned"):
        verify.declared_checks_from_manifest({"tool": {"terp": {"verify": {
            "paired_checks": ["tests"], "pinned": ["unknown"]
        }}}})


def test_vitest_clock_is_not_a_catch():
    for what in ("Test", "Hook"):
        assert _unfinished("Killed", f"{what} timed out in 5000ms.\nIf this is a long-running test...")
    assert not _unfinished("Killed", "expected 9 got 10")


def test_each_group_retires_its_workers_before_the_next_group(worker):
    """A pair must not inherit idle static workers or pass its CPU masks to later checks."""
    here = threading.current_thread()
    before = ("env-seams", "rule-bounds")
    suites = ("backend-tests", "frontend-tests")
    after = ("workbench", "locks")
    retired = []
    barrier = threading.Barrier(2)

    def body(check):
        if check.id in suites:
            assert len(retired) >= 1 and not retired[0].is_alive()
            assert hasattr(worker, "mask")
        elif check.id in after:
            assert len(retired) >= 3 and not any(thread.is_alive() for thread in retired[:3])
            assert not hasattr(worker, "mask")
        if threading.current_thread() is not here:
            retired.append(threading.current_thread())
        barrier.wait(5)
        return {"name": check.id}, check.id

    names = before + suites + after
    assert [row["name"] for row in schedule(names, body)] == list(names)
    assert len(retired) == 4 and not any(thread.is_alive() for thread in retired)


def test_an_unexpected_barrier_error_does_not_retry_the_pair(worker, monkeypatch):
    def broken_wait(self, timeout):
        raise RuntimeError("unexpected setup error")

    monkeypatch.setattr(pairs.Barrier, "wait", broken_wait)
    with pytest.raises(RuntimeError, match="unexpected setup error"):
        schedule(NAMES, lambda check: pytest.fail("a suite started"))
