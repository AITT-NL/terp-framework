"""What an idle ``terp jobs worker`` or ``scheduler`` becomes: a heartbeat, nothing else (ADR 0262).

``terp.cli.idle`` runs this file by path, ``python -I -S _idle_process.py``, in place of the
process that built the app and found nothing to do. It keeps a small process small: nothing of
Terp, nothing installed, and no ``json``, which alone costs about a megabyte. The record is the
one ``terp.cli.heartbeat.Heartbeat`` writes.

The process before this one blocked SIGTERM and SIGINT, and a blocked signal waits. So a stop that
arrives before this program listens is not lost, and no stop interrupts a write: it is taken
between two beats.
"""

import os
import signal
import sys
import time


def main(role: str, path: str, stale_after: str, every: str, farewell: str) -> None:
    """Beat every *every* seconds until SIGTERM or SIGINT, then say *farewell*."""
    partial = f"{path}.{os.getpid()}.tmp"
    beats = 1  # the process before this one wrote the first
    failing = not os.path.exists(path)  # or could not write it, and said so
    while signal.sigtimedwait({signal.SIGTERM, signal.SIGINT}, float(every)) is None:
        beats += 1
        try:
            with open(partial, "w", encoding="utf-8") as file:
                file.write(
                    f'{{"role": "{role}", "pid": {os.getpid()}, "at": {time.time():.3f}, '
                    f'"stale_after": {float(stale_after)}, "beats": {beats}}}'
                )
            os.replace(partial, path)
        except OSError as exc:
            if not failing:
                sys.stderr.write(
                    f"the {role} heartbeat could not be written to {path} ({exc}); its "
                    "healthcheck will report it unhealthy until it can\n"
                )
            failing = True
            continue
        if failing:
            sys.stderr.write(f"the {role} heartbeat is written to {path} again\n")
        failing = False
    for left in (partial, path):
        try:
            os.unlink(left)
        except OSError:
            pass  # not there, or not ours to remove
    sys.stdout.write(f"{farewell}\n")


if __name__ == "__main__":
    main(*sys.argv[1:])
