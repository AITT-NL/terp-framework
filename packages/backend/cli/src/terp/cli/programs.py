"""The programs a ``terp verify`` run started, and how they end when the run is stopped (ADR 0260).

A check waits for a program, and that one may have started others: ``npm`` does. Python ends a
program only when the thread that waits for it is the one Ctrl-C reaches, and then only that one.
"""

from __future__ import annotations

import os
import pathlib
import signal
import subprocess
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from threading import Event


def _processes(proc: pathlib.Path = pathlib.Path("/proc")) -> list[tuple[int, int]]:
    """Each process of this machine with its parent."""
    found = []
    for stat in proc.glob("[0-9]*/stat"):
        with suppress(OSError):  # it has ended
            told = stat.read_bytes()  # number (name) state parent ..., and a name may hold anything
            found.append((int(told.partition(b" ")[0]), int(told.rpartition(b")")[2].split()[1])))
    if not found:  # macOS. Windows has neither, and its Ctrl-C reaches every program by itself.
        with suppress(OSError):
            listed = subprocess.run(["/bin/ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True, check=False)
            numbers = [int(number) for number in listed.stdout.split()]
            found = list(zip(numbers[::2], numbers[1::2], strict=True))
    return found


def _signal(processes: list[int], name: str) -> None:
    for process in processes:
        with suppress(OSError):  # it has ended
            os.kill(process, getattr(signal, name))


@contextmanager
def ending_what_runs(stopping: Event, say: Callable[[str], None]) -> Iterator[Callable[[], None]]:
    """Give a function that ends every program started in here, with all that those started.

    Ctrl-C sets *stopping*, says so and ends them, before it raises as it always does. A second one
    ends this process too, at once. Who handles Ctrl-C in another way keeps that.
    """
    there = {process for process, parent in _processes() if parent == os.getpid()}
    asked = False

    def ours() -> list[int]:
        processes, found = _processes(), [os.getpid()]
        for one in found:  # it grows on the way: the programs of a program follow it
            found += [process for process, parent in processes if parent == one and process not in there]
        return found[1:]

    def end() -> None:
        # One that starts another after we looked would leave it behind, with no parent to find it
        # by. A halted program starts nothing, so halt them until no new one is there.
        halted: list[int] = []
        while new := [process for process in ours() if process not in halted]:
            _signal(new, "SIGSTOP")
            halted += new
        _signal(halted, "SIGKILL")

    def interrupted(*_: object) -> None:
        nonlocal asked
        again, asked = asked, True
        stopping.set()
        end()
        if again:
            os._exit(130)
        say("verify: stopping")
        raise KeyboardInterrupt

    _answer_ctrl_c(signal.default_int_handler, interrupted)
    try:
        yield end
    finally:
        _answer_ctrl_c(interrupted, signal.default_int_handler)


def _answer_ctrl_c(before: Callable[..., None], after: Callable[..., None]) -> None:
    """Let *after* answer Ctrl-C where *before* does now."""
    if signal.getsignal(signal.SIGINT) is before:
        with suppress(ValueError):  # only the main thread may say so, and Ctrl-C reaches no other
            signal.signal(signal.SIGINT, after)


__all__ = ["ending_what_runs"]
