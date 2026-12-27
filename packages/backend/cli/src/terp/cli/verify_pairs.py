"""Opt-in pairs of independent test suites on four Linux CPUs.

Each side runs on a disposable thread. Its children inherit that thread's CPU mask,
including mutmut and Stryker. No scheduler thread or subsequent check inherits it.
"""

from __future__ import annotations

import os
import pathlib
import sys
from collections.abc import Callable, Iterator, Sequence
from concurrent import futures
from threading import Barrier, Event
from typing import Any

from terp.cli import cpus

_TESTS = ("backend-tests", "frontend-tests")
_MUTATIONS = ("diff-mutation", "frontend-diff-mutation")


def _headroom(own: pathlib.Path = pathlib.Path("/proc/self/cgroup"),
              groups: pathlib.Path = pathlib.Path("/sys/fs/cgroup"),
              meminfo: pathlib.Path = pathlib.Path("/proc/meminfo")) -> bool:
    """Require a readable cgroup v2 budget, including each limiting ancestor."""
    fields = meminfo.read_text().splitlines()
    room = next(int(line.split()[1]) * 1024 for line in fields if line.startswith("MemAvailable:"))
    group = next(line[3:] for line in own.read_text().splitlines() if line.startswith("0::/"))
    if ".." in pathlib.PurePosixPath(group).parts:
        return False
    current = groups / group.lstrip("/")
    for directory in (current, *current.parents):
        # The true cgroup root has no resource controls. A namespaced mount
        # can expose a constrained parent there, even when the leaf is unlimited.
        if directory == groups and current != groups and not any(
            (directory / name).exists() for name in ("cpu.max", "pids.max", "memory.max")
        ):
            break
        quota, period = (directory / "cpu.max").read_text().split()
        if quota != "max" and int(quota) < 4 * int(period):
            return False
        for kind, minimum in (("pids", 100), ("memory", 2 * 1024**3)):
            limit = (directory / f"{kind}.max").read_text().strip()
            if limit != "max" and int(limit) - int((directory / f"{kind}.current").read_text()) < minimum:
                return False
        if directory == groups:
            break
    return room >= 2 * 1024**3


def _budget() -> list[int]:
    """Only the measured four-CPU configuration. A quota can narrow a wider mask."""
    if sys.platform != "linux" or not hasattr(os, "sched_setaffinity"):
        return []
    try:
        if cpus.usable_cpus() != 4 or not _headroom():
            return []
        return sorted(os.sched_getaffinity(0))[:4]
    except (OSError, ValueError, StopIteration, IndexError):
        return []


def run_pair(pool: futures.Executor, pair: list[Any], follow: Callable[[list[Any]], None],
             stopping: Event, end: Callable[[], None]) -> bool:
    """Run on the scheduler's two disposable helpers, or decline before either check starts."""
    budget = _budget()
    if len(budget) != 4:
        return False

    # Refusal on either side is safe to retry serially only BEFORE a check starts.
    ready = Barrier(2)

    def side(index: int) -> bool:
        try:
            mask = set(budget[index::2])
            os.sched_setaffinity(0, mask)
            if os.sched_getaffinity(0) != mask or os.process_cpu_count() != 2:
                ready.abort()
                return False
        except OSError:
            ready.abort()
            return False
        try:
            ready.wait(timeout=5)
        except RuntimeError:  # BrokenBarrierError on a timeout or a sibling's refusal
            if not ready.broken:
                raise
            return False
        follow([pair[index]])
        return True

    jobs: list[futures.Future[bool]] = []
    try:
        try:
            for index in range(2):
                jobs.append(pool.submit(side, index))
        except RuntimeError:  # no second thread available, neither side can pass the barrier
            ready.abort()
            return False
        done, _ = futures.wait(jobs, return_when=futures.FIRST_EXCEPTION)
        outcomes = [job.result() for job in done]
        return all(outcomes)
    except BaseException:
        stopping.set()
        ready.abort()
        while futures.wait(jobs, 0.1).not_done:
            end()
        raise


def suite_groups(checks: Sequence[Any], enabled: Sequence[str]) -> Iterator[list[Any]]:
    """Only selected built-in sequences may share a group. Everything else runs alone."""
    names = tuple(check.id for check in checks)
    start = 0
    while start < len(checks):
        size = 1
        if "tests" in enabled and names[start:start + 3] == (_TESTS[0], "decision-examples", _TESTS[1]):
            size = 3
        elif (("tests" in enabled and names[start:start + 2] == _TESTS)
              or ("mutations" in enabled and names[start:start + 2] == _MUTATIONS)):
            size = 2
        yield list(checks[start:start + size])
        start += size
