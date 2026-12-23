"""How ``terp jobs worker`` and ``terp jobs scheduler`` wait and stop (ADR 0191, ADR 0227)."""

from __future__ import annotations

import contextlib
import signal
from collections.abc import Callable, Iterator
from threading import Event

from terp.cli.heartbeat import Heartbeat


@contextlib.contextmanager
def on_stop(handler: Callable[[], None]) -> Iterator[None]:
    """Run *handler* on SIGTERM or SIGINT for the block; the previous handlers come back after."""
    previous = {
        number: signal.signal(number, lambda _signum, _frame: handler())
        for number in (signal.SIGTERM, signal.SIGINT)
    }
    try:
        yield
    finally:
        for number, restored in previous.items():
            signal.signal(number, restored)


def idle(heartbeat: Heartbeat, stopping: Event, *, every: float) -> None:
    """Beat every *every* seconds until SIGTERM or SIGINT sets *stopping* (ADR 0227).

    The process has provably nothing to do. Exiting instead would be a restart loop under
    ``restart: unless-stopped``, which ``docker compose up --wait`` reads as a failed deploy,
    so it waits as a healthy idle process waits: its heartbeat fresh, its healthcheck green.
    The heartbeat goes with the process.
    """
    try:
        with on_stop(stopping.set):
            while not stopping.is_set():
                heartbeat.beat()
                stopping.wait(every)
    finally:
        heartbeat.clear()


__all__ = ["idle", "on_stop"]
