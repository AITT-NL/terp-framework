"""Walks of the graph of what modules require (``ModuleSpec.requires``).

One finds a cycle, which ``validate_requires`` in ``terp.core.app`` refuses. One says which
modules a background job can reach. Pure walks of a graph, with nothing of the composition in
them.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from terp.core.module_spec import ModuleSpec


def _job_reach(specs: Sequence[ModuleSpec]) -> Iterator[tuple[ModuleSpec, ModuleSpec]]:
    """Each module that declares jobs, with itself and every module it can reach (ADR 0109).

    An edge is a declared ``requires`` entry. One that names a capability is a presence
    declaration and not an edge, so only names of *specs* are followed.
    """
    by_name = {spec.name: spec for spec in specs}
    for spec in specs:
        if not spec.jobs:
            continue
        seen: set[str] = set()
        stack = [spec.name]
        while stack:
            name = stack.pop()
            # Two modules can require the same third, so a name can come up twice.
            if name not in seen:
                seen.add(name)
                stack.extend(dep for dep in by_name[name].requires if dep in by_name)
        for name in sorted(seen):
            yield spec, by_name[name]


def _find_requires_cycle(graph: Mapping[str, frozenset[str]]) -> list[str] | None:
    """One cycle in *graph* as a node path (first node repeated last), or ``None``."""
    WHITE, GREY, BLACK = 0, 1, 2
    colour = dict.fromkeys(graph, WHITE)
    stack: list[str] = []

    def visit(node: str) -> list[str] | None:
        colour[node] = GREY
        stack.append(node)
        for target in sorted(graph.get(node, frozenset())):
            if colour.get(target, BLACK) == GREY:
                return [*stack[stack.index(target):], target]
            if colour.get(target, BLACK) == WHITE:
                found = visit(target)
                if found is not None:
                    return found
        colour[node] = BLACK
        stack.pop()
        return None

    for name in sorted(graph):
        if colour[name] == WHITE:
            found = visit(name)
            if found is not None:
                return found
    return None
