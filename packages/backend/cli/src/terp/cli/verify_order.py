"""Which checks of a ``terp verify`` run stand beside each other, and which run alone (ADR 0260).

Nearly every check waits for a process it started, so the platform's own static checks run in
lines beside each other. What runs an app's own tests or commands has the machine to itself.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from itertools import groupby
from typing import Any

from terp.cli import cpus

#: The platform's own static checks, in lines: the checks of one line run one after another, the
#: lines run beside each other. A check that is not here runs alone, after what stands before it in
#: the profile and before what follows. That is where a new check starts. It may join a line, or
#: get a line of its own, when all of this is true:
#:
#: * it runs none of the app's own tests or commands: a test with a time limit could turn red;
#: * it writes nothing in the project and listens on no port;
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
    # Never two npm scripts at once: an app may have added a step that writes to one of them.
    "frontend": ("frontend-boundaries", "routes-drift", "frontend-typecheck", "frontend-build"),
    "python": ("locks", "package-boundaries", "dependency-hygiene", "appsec-baseline", "backend-calls"),
    "audits": ("dependency-audit-python", "dependency-audit-npm", "secret-scanning"),
}
_LINE_OF = {check: line for line, checks in LINES.items() for check in checks}


def say(text: str) -> None:
    """Write the whole message at once: the lines share this stream."""
    sys.stderr.write(f"{text}\n")
    sys.stderr.flush()


def run_in_lines(checks: Sequence[Any], run: Callable[[Any], dict[str, Any]]) -> list[dict[str, Any]]:
    """Run each of *checks* with *run*, and give the results in the order of *checks*.

    At most two lines run beside the main thread's own, and none on one processor. When a check
    ends in an error or the run is interrupted, a check that runs may finish and no other starts.
    """
    results: dict[str, dict[str, Any]] = {}
    lines: list[list[Any]] = []

    def stop() -> None:
        for line in lines:
            line.clear()

    def follow(line: list[Any]) -> None:
        for check in line:
            try:
                results[check.id] = run(check)
            except BaseException as error:
                error.add_note(f"terp verify was running the check {check.id}")
                stop()
                raise

    helpers = min(2, cpus.usable_cpus() - 1)
    if helpers < 1:
        follow(list(checks))
        return [results[check.id] for check in checks]
    with ThreadPoolExecutor(helpers) as pool:
        for static, stretch in groupby(checks, key=lambda check: check.id in _LINE_OF):
            found: dict[str, list[Any]] = {name: [] for name in LINES} if static else {}
            for check in stretch:
                found.setdefault(_LINE_OF.get(check.id, ""), []).append(check)
            lines[:] = [line for line in found.values() if line]
            try:
                waiting = [(pool.submit(follow, line), line) for line in lines[1:]]
                follow(lines[0])
                for future, line in waiting:
                    if future.cancel():  # no helper has started it, so the main thread takes it
                        follow(line)
                for future, _ in waiting:
                    if not future.cancelled():
                        future.result()
            except BaseException:
                stop()
                raise
    return [results[check.id] for check in checks]


__all__ = ["LINES", "run_in_lines", "say"]
