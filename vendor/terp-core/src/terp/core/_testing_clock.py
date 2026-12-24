"""Tells a test that never ends from one the machine was too busy to finish (ADR 0258).

The ``diff-mutation`` check loads this pytest plugin (``-p terp.core._testing_clock``) into the
runs mutmut makes; no other test run has it. mutmut first runs the suite on the untouched code,
where the plugin only notes the processor time each test takes. Every mutant then runs in a fork
of that process, which inherits the notes, and there each test gets two limits:

- processor time: :data:`TIMES` times what the same test took, and at least :data:`LEAST`
  seconds. A test past it does not end, however busy the machine is, and the system ends its
  process with ``SIGPROF``. mutmut's own limit is on the clock and ends a process with
  ``SIGXCPU``, so the exit code says which of the two it was;
- private memory: :data:`ROOM` bytes more than the untouched run needed at its peak, or than the
  largest program its tests started, which inherits the limit. A loop that fills a list then gets
  a ``MemoryError``, which fails its test, before it takes the memory every other program on the
  machine needs.

Windows has neither limit, and a system without ``/proc`` has only the first. A limit that cannot
be set is left out: an error here would end the run as if a test had failed on the mutant.
"""

import os
import re
import signal
import time
from collections.abc import Callable, Generator
from contextlib import suppress
from functools import partial
from pathlib import Path

import pytest

#: How many times the processor time it took on the untouched code a test may use on a mutant.
TIMES = 20
#: The least a test may use, in seconds.
LEAST = 10.0
#: The least as a multiple of the heaviest test: whichever test a mutant's process runs first
#: also pays for the fixtures the whole session shares.
SHARED = 5
#: The private memory a mutant may add, in bytes.
ROOM = 512 * 1024 * 1024

#: The process that runs the untouched code, which has no limit.
_untouched = os.getpid()
_used: dict[str, float] = {}
_began = 0.0
#: The most memory a program the tests started has held on the untouched code, in bytes.
_programs = 0
_lift_memory_limit: Callable[[], None] | None = None


def _memory(pid: int) -> dict[str, int]:
    """The process's address space, its peak and its private part, in bytes, from ``/proc``."""
    try:
        status = Path(f"/proc/{pid}/status").read_text(encoding="utf-8")
    except OSError:
        return {}
    return {name: int(size) * 1024 for name, size in re.findall(r"^Vm(\w+):\s+(\d+) kB$", status, re.MULTILINE)}


def _limit_memory() -> None:
    global _lift_memory_limit
    import resource  # not on Windows

    own, untouched = _memory(os.getpid()), _memory(_untouched)
    if not {"Data", "Size"} <= own.keys() or "Peak" not in untouched:
        return
    limit = ROOM + max(_programs, own["Data"] + max(0, untouched["Peak"] - own["Size"]))
    hard = resource.getrlimit(resource.RLIMIT_DATA)[1]
    if hard != resource.RLIM_INFINITY:
        limit = min(limit, hard)
    with suppress(OSError, ValueError):  # Python raises either where the system refuses it.
        resource.setrlimit(resource.RLIMIT_DATA, (limit, hard))
        _lift_memory_limit = partial(resource.setrlimit, resource.RLIMIT_DATA, (hard, hard))


def pytest_runtest_logstart(nodeid: str) -> None:
    """Note when the test starts; on a mutant, limit what it may use."""
    global _began
    _began = time.process_time()
    setitimer = getattr(signal, "setitimer", None)
    if setitimer and os.getpid() != _untouched:
        least = max(LEAST, SHARED * max(_used.values(), default=0.0))
        setitimer(signal.ITIMER_PROF, max(least, TIMES * _used.get(nodeid, 0.0)))
        _limit_memory()


@pytest.hookimpl(wrapper=True, trylast=True)
def _failing_lifts_the_memory_limit() -> Generator[None, object, object]:
    """Lift the memory limit where a test or its fixture fails: pytest needs memory to report it."""
    try:
        return (yield)
    except Exception:
        if _lift_memory_limit is not None:
            _lift_memory_limit()
        raise


pytest_runtest_setup = pytest_runtest_call = pytest_runtest_teardown = _failing_lifts_the_memory_limit


def pytest_runtest_logfinish(nodeid: str) -> None:
    """Note what the test used on the untouched code; on a mutant, stop its limit."""
    global _programs
    setitimer = getattr(signal, "setitimer", None)
    if os.getpid() == _untouched:
        _used[nodeid] = max(_used.get(nodeid, 0.0), time.process_time() - _began)
        if setitimer:
            import resource  # not on Windows

            _programs = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss * 1024
    elif setitimer:
        setitimer(signal.ITIMER_PROF, 0)
