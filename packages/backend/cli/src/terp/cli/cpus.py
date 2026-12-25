"""How many CPUs and processes this process may use: a host's count is not a container's (ADR 0258)."""

from __future__ import annotations

import math
import os
import pathlib
from collections.abc import Iterator
from contextlib import suppress


_OWN = pathlib.Path("/proc/self/cgroup")
_GROUPS = pathlib.Path("/sys/fs/cgroup")


def _limits(own: pathlib.Path, groups: pathlib.Path, *names: str) -> Iterator[list[str]]:
    """The words in the files *names* of each control group this process runs under.

    There are none without a readable control group (another system, or cgroup version 1).
    """
    with suppress(OSError):
        group = groups / own.read_text(encoding="utf-8").rpartition("::")[2].strip().lstrip("/")
        for directory in (group, *group.parents):
            with suppress(OSError):
                yield " ".join((directory / name).read_text(encoding="utf-8") for name in names).split()


def usable_cpus(own: pathlib.Path = _OWN, groups: pathlib.Path = _GROUPS) -> int:
    """The least of the CPUs this process may run on and every CPU quota it runs under.

    Python counts the first and not the second: in a container that may use two of a host's
    sixteen CPUs it says sixteen. A quota of one and a half counts as one, half a CPU as one.
    """
    cpus = os.process_cpu_count() or 1
    for limit in _limits(own, groups, "cpu.max"):
        if len(limit) == 2 and limit[0] != "max":
            cpus = min(cpus, int(limit[0]) // int(limit[1]))
    return max(1, cpus)


def processes_left(own: pathlib.Path = _OWN, groups: pathlib.Path = _GROUPS) -> float:
    """How many processes and threads may still start under the tightest limit there is."""
    return min(
        (int(most) - int(now) for most, now in _limits(own, groups, "pids.max", "pids.current") if most.isdigit()),
        default=math.inf,
    )


__all__ = ["processes_left", "usable_cpus"]
