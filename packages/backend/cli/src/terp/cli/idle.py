"""How ``terp jobs worker`` and ``terp jobs scheduler`` wait and stop (ADR 0191, ADR 0227).

An idle one started by the command line gives the app's memory back first: it replaces its
process by a small one that only beats (``_idle_process.py``, ADR 0262).
"""

from __future__ import annotations

import contextlib
import logging
import os
import pathlib
import signal
import sys
from collections.abc import Callable, Iterator
from threading import Event

from terp.cli.heartbeat import Heartbeat

_logger = logging.getLogger("terp.cli.idle")

#: What stops a worker or a scheduler.
_STOPS = (signal.SIGTERM, signal.SIGINT)


@contextlib.contextmanager
def on_stop(handler: Callable[[], None]) -> Iterator[None]:
    """Run *handler* on SIGTERM or SIGINT for the block; the previous handlers come back after."""
    previous = {
        number: signal.signal(number, lambda _signum, _frame: handler()) for number in _STOPS
    }
    try:
        yield
    finally:
        for number, restored in previous.items():
            signal.signal(number, restored)


def _become_the_small_process(
    heartbeat: Heartbeat, stopping: Event, *, every: float, farewell: str
) -> None:
    """Replace this process, under the same process id, by one that only beats (ADR 0262).

    Returns only where that cannot be done, or where *stopping* is set. Python has to know its own
    program, and the system has to be able to wait for a signal with a time limit: Linux can,
    Windows and macOS cannot.

    The heartbeat is written just before, so there is no moment without one. The stop signals are
    blocked from before that beat, and a blocked signal waits for the small process to take it.
    They are blocked for this thread only. Where the app started another, that one can take a
    stop, so *stopping* is read last.

    ``exec`` ends every thread and runs no ``atexit`` handler, so what logging and the two output
    streams still hold is written out first. An application's lifespan is not started in these
    commands, so nothing it would have started is lost. Database connections close with the
    process: Python and the PostgreSQL driver open their files so that a new program does not
    inherit them.
    """
    if not sys.executable or not hasattr(signal, "sigtimedwait"):
        return
    small = pathlib.Path(__file__).with_name("_idle_process.py")
    argv = [sys.executable, "-I", "-S", str(small), heartbeat.role, str(heartbeat.path)]
    argv += [str(heartbeat.stale_after), str(max(every, 0.0)), farewell]
    before = signal.pthread_sigmask(signal.SIG_BLOCK, _STOPS)
    try:
        heartbeat.beat()
        logging.shutdown()
        sys.stdout.flush()
        sys.stderr.flush()
        if not stopping.is_set():
            os.execv(sys.executable, argv)  # noqa: S606 - this interpreter and this package's own file, no shell
    except OSError as exc:
        _logger.warning(
            "terp jobs %s keeps the whole app in memory while it idles: the small process that "
            "would replace it could not be started (%s)",
            heartbeat.role,
            exc,
        )
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, before)


def idle(
    heartbeat: Heartbeat, stopping: Event, *, every: float, farewell: str, hand_over: bool
) -> str:
    """Beat every *every* seconds until SIGTERM or SIGINT sets *stopping*, then return *farewell*.

    The process has provably nothing to do (ADR 0227). Exiting instead would be a restart loop
    under ``restart: unless-stopped``, which ``docker compose up --wait`` reads as a failed deploy,
    so it waits as a healthy idle process waits: its heartbeat fresh, its healthcheck green.
    The heartbeat goes with the process.

    With *hand_over* a small process does the waiting in this one's place, and prints *farewell*
    itself: this call then never returns.
    """
    try:
        with on_stop(stopping.set):
            if hand_over:
                _become_the_small_process(heartbeat, stopping, every=every, farewell=farewell)
            while not stopping.is_set():
                heartbeat.beat()
                stopping.wait(every)
    finally:
        heartbeat.clear()
    return farewell


__all__ = ["idle", "on_stop"]
