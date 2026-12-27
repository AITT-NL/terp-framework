"""Which checks of a ``terp verify`` run stand beside each other, and which run alone (ADR 0260).

Nearly every check waits for a process it started, so the platform's own static checks run in
lines beside each other. App commands run alone unless an independent pair of built-in suites was explicitly enabled.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Sequence
from concurrent import futures
from concurrent.futures import Future, ThreadPoolExecutor
from itertools import groupby
from threading import Event
from typing import Any

from terp.cli import cpus
from terp.cli.programs import ending_what_runs
from terp.cli.verify_pairs import run_pair, suite_groups

#: The platform's own static checks, in lines: the checks of one line run one after another, the
#: lines run beside each other. A check that is not here runs alone, after what stands before it in
#: the profile and before what follows. That is where a new check starts. It may join a line, or
#: get a line of its own, when all of this is true:
#:
#: * it runs none of the app's own tests or commands: a test with a time limit could turn red;
#: * it writes nothing in the project that a check of another line reads, and listens on no port;
#: * what it needs from another check stands earlier in its line, or before the static checks;
#: * it works in a process of its own, started with ``cwd=``, or it stands in ``here``.
LINES = {
    # In this process, on its main thread: these change the import path, the working directory or
    # standard output, which belong to the whole process. It is the first line for that reason.
    "here": ("env-seams", "workbench", "deployment", "generated", "deploy-safety", "production-readiness",
             "architecture", "authz-surface", "api-contract"),
    # The longest first: they start in this order.
    "rules": ("rules-surface", "rules-approvals", "decisions", "rule-bounds", "rule-examples"),
    "reads": ("backend-reads",),
    # The npm scripts behind the platform's checks stand in the app's own package.json, and three of
    # them write: a cache, a build information file, dist. No other line reads those. Never two of
    # these at once: an app may have added a step to one of them that writes what another one reads.
    "frontend": ("frontend-boundaries", "routes-drift", "frontend-typecheck", "frontend-build"),
    "python": ("locks", "package-boundaries", "dependency-hygiene", "appsec-baseline", "backend-calls"),
    "audits": ("dependency-audit-python", "dependency-audit-npm", "secret-scanning"),
}
_LINE_OF = {check: line for line, checks in LINES.items() for check in checks}

#: Lines run beside each other only where this many processes and threads may still start. A tool
#: that cannot start a thread ends without a verdict. With 25 that happened to the tools of three
#: lines at once and not to one after another; with 40 or more it did not happen.
ROOM = 100


def say(text: str) -> None:
    """Write the whole message at once: the lines share this stream."""
    sys.stderr.write(f"{text}\n")
    sys.stderr.flush()


def run_in_lines(
    checks: Sequence[Any], run: Callable[[Any], tuple[dict[str, Any], str]], *, paired: Sequence[str] = (),
) -> list[dict[str, Any]]:
    """Run each of *checks* with *run*, say what it says at its end, and give the results in the order of *checks*.

    At most two lines run beside the main thread's own, and none on one processor. When a check
    ends in an error or the run is interrupted, no other one starts, and what still runs is ended.
    """
    results: dict[str, dict[str, Any]] = {}
    stopping = Event()

    def follow(line: list[Any]) -> None:
        for check in line:
            if stopping.is_set():
                return
            try:
                results[check.id], said = run(check)
            except BaseException as error:
                error.add_note(f"terp verify was running the check {check.id}")
                stopping.set()
                raise
            if not stopping.is_set():  # else its program was ended, and that is no verdict
                say(said)

    helpers = min(2, cpus.usable_cpus() - 1) if cpus.processes_left() >= ROOM else 0

    def run_group(group: list[Any], *, pair: bool = False) -> None:
        # Keep one pool live at a time. Retire the helpers at the end of the group
        # so the CPU masks of a pair never reach the next static check or suite.
        waiting: list[tuple[Future[None], list[Any]]] = []
        with ThreadPoolExecutor(helpers) as pool:
            if pair:
                if run_pair(pool, [group[0], group[-1]], follow, stopping, end):
                    follow(group[1:-1])  # Decision examples run alone after both suites.
                else:
                    follow(group)
                return
            found: dict[str, list[Any]] = {name: [] for name in LINES}
            for check in group:
                found[_LINE_OF[check.id]].append(check)
            lines = [line for line in found.values() if line]
            try:
                for line in lines[1:]:
                    waiting.append((pool.submit(follow, line), line))
                follow(lines[0])
                for future, line in waiting:
                    if future.cancel():  # no helper has started it, so the main thread takes it
                        follow(line)
                for future, _ in waiting:
                    if not future.cancelled():
                        future.result()
            except BaseException:
                stopping.set()
                while futures.wait([future for future, _ in waiting], 0.1).not_done:
                    end()  # a check that lost its program may start another one
                raise

    with ending_what_runs(stopping, say) as end:
        for static, stretch in groupby(checks, key=lambda check: helpers > 0 and check.id in _LINE_OF):
            if static:
                run_group(list(stretch))
            elif paired and helpers == 2:
                for group in suite_groups(list(stretch), paired):
                    if len(group) > 1:
                        run_group(group, pair=True)
                    else:
                        follow(group)
            else:
                follow(list(stretch))
    return [results[check.id] for check in checks]


__all__ = ["LINES", "run_in_lines", "say"]
