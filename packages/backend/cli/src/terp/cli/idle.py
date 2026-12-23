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


def _handled_by_the_app() -> set[int]:
    """The signals to hold back from the small process, which has none of the app's handlers.

    ``exec`` keeps a running timer and takes every handler away, and a signal without a handler
    ends the process. Python's own list does not show what ``faulthandler.register`` handles, so
    the signals of the timers and the two that are free for a program's own use are always held.
    """
    handled = {number for number in signal.valid_signals() if callable(signal.getsignal(number))}
    timers = {signal.SIGALRM, signal.SIGVTALRM, signal.SIGPROF}
    return handled | timers | {signal.SIGUSR1, signal.SIGUSR2}


def _become_the_small_process(
    heartbeat: Heartbeat, stopping: Event, *, every: float, farewell: str
) -> None:
    """Replace this process, under the same process id, by one that only beats (ADR 0262).

    Returns only where that cannot be done, or where *stopping* is set. Python has to know its own
    program, and the system has to be able to wait for a signal with a time limit: Linux can,
    Windows and macOS cannot. The small process's file has to be there, which it is not in an image
    that ships only compiled files, and Python has to find its library without ``PYTHONHOME``,
    which ``-I`` ignores. Without either, the ``exec`` would succeed and the small process would
    end at once, each time the container starts it again.

    The heartbeat is written just before, so there is no moment without one. The stop signals are
    blocked from before that beat, and a blocked signal waits for the small process to take it.
    They are blocked for this thread only. Where the app started another, that one can take a
    stop, so *stopping* is read last. The signals the app handled are blocked as well, and the
    small process never takes those.

    ``exec`` ends every thread and runs no ``atexit`` handler, so what logging and the two output
    streams still hold is written out first. An application's lifespan is not started in these
    commands, so nothing it would have started is lost. Database connections close with the
    process: Python and the PostgreSQL driver open their files so that a new program does not
    inherit them.
    """
    if not sys.executable or not hasattr(signal, "sigtimedwait"):
        return
    small = pathlib.Path(__file__).with_name("_idle_process.py")
    if not os.access(small, os.R_OK) or os.environ.get("PYTHONHOME"):
        return
    argv = [sys.executable, "-I", "-S", str(small), heartbeat.role, str(heartbeat.path)]
    argv += [str(heartbeat.stale_after), str(max(every, 0.0)), farewell]
    before = signal.pthread_sigmask(signal.SIG_BLOCK, {*_STOPS, *_handled_by_the_app()})
    try:
        heartbeat.beat()
        logging.shutdown()
        for output in (sys.stdout, sys.stderr):
            if output is not None:  # it was closed when Python started
                output.flush()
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
