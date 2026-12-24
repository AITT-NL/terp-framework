"""How many CPUs this process may use: a host's count is not a container's (ADR 0258)."""

from __future__ import annotations

import os
import pathlib


def usable_cpus(
    own: pathlib.Path = pathlib.Path("/proc/self/cgroup"), groups: pathlib.Path = pathlib.Path("/sys/fs/cgroup")
) -> int:
    """The least of the CPUs this process may run on and every CPU quota it runs under.

    Python counts the first and not the second: in a container that may use two of a host's
    sixteen CPUs it says sixteen. A quota of one and a half counts as one, half a CPU as one.
    Without a readable control group (another system, or cgroup version 1) only the first counts.
    """
    cpus = os.process_cpu_count() or 1
    try:
        name = own.read_text(encoding="utf-8").rpartition("::")[2].strip().lstrip("/")
    except OSError:
        return cpus
    group = groups / name
    for directory in (group, *group.parents):
        try:
            quota, period = (directory / "cpu.max").read_text(encoding="utf-8").split()
        except (OSError, ValueError):
            continue
        if quota != "max":
            cpus = min(cpus, int(quota) // int(period))
    return max(1, cpus)


__all__ = ["usable_cpus"]
