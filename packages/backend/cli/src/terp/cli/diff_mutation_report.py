"""The red report ``diff-mutation`` and ``frontend-diff-mutation`` share (ADR 0258).

``terp verify`` keeps the end of a long report, so what a reader needs last stands last: every
place, and what to do about it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence

#: How many findings are shown with their diff; every one is listed by its place.
SHOWN = 10

#: A finding's place: its file and line.
Place = tuple[str, int]


def _listed(places: Iterable[Place]) -> list[str]:
    """One line for each file: its lines, and how many findings a line has when more than one."""
    counts = Counter(places)
    lines: dict[str, list[str]] = {}
    for (path, line), count in sorted(counts.items()):
        lines.setdefault(path, []).append(f"{line} ({count})" if count > 1 else str(line))
    return [f"  {path}: {', '.join(found)}" for path, found in lines.items()]


def red_report(
    judged: int,
    missed: Sequence[Place],
    unfinished: Sequence[Place],
    *,
    lines: str,
    notes: str,
    shown: Sequence[str],
    aside: str = "",
    remedy: str,
    command: str,
) -> str:
    """What went unnoticed, what has no verdict, every place of both, and the next step.

    *shown* holds the first :data:`SHOWN` of *missed* with their diff, *notes* what the run adds
    in brackets, *aside* what was not asked about, and *remedy* what answers a mutant that went
    unnoticed.
    """
    said = f"{len(missed)} of {judged} mutant(s) on the {lines} this change writes went unnoticed by every test"
    if unfinished:
        said += f", and {len(unfinished)} ran out of time or memory"
    if not missed:
        said = (
            f"{len(unfinished)} of {judged} mutant(s) on the {lines} this change writes ran out of time or "
            "memory, so there is no verdict on them"
        )
    report = [f"{said} ({notes}):", *shown[:SHOWN]]
    if len(missed) > SHOWN:
        report.append(f"  ... and {len(missed) - SHOWN} more, in the list below")
    if aside:
        report.append(aside)
    if missed:
        report += ["All places no test notices (line, and how many when more than one):", *_listed(missed), remedy]
    if unfinished:
        report += [
            "Ran out of time or memory, so nobody knows whether a test notices them:",
            *_listed(unfinished),
            "Not finished is not noticed. If there are many, the machine was too busy or too small: run",
            f"`{command}` again when less is running. If the same",
            "line comes back, its test waits for something that no longer comes, never ends, or fills the",
            "memory: give that wait or that loop a limit, so that the test fails.",
        ]
    return "\n".join(report)


__all__ = ["SHOWN", "Place", "red_report"]
