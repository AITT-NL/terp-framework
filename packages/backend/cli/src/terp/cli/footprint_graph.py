"""Join a module's typed declarations, their source locations and the schema graph."""

from __future__ import annotations

from collections import defaultdict
from pathlib import PurePosixPath

from terp.cli.capabilities import CAPABILITIES

from terp.core.routing import (
    declared_operation,
    iter_declaring_routes,
    route_permission_names,
)


def _end(module, source):
    return {"module": module, "source": source}


def _edge(kind, name, start, end):
    return {"kind": kind, "name": name, "from": start, "to": end}


def _claims(specs):
    """Use what the router and the manifest claim before considering a dotted prefix."""
    claims = defaultdict(set)
    for spec in specs.values():
        for route in iter_declaring_routes(spec.router.routes if spec.router else ()):
            if operation := declared_operation(route.endpoint):
                claims["operations", operation.id].add(spec.name)
        for permission in spec.permissions:
            claims["permissions", permission.name].add(spec.name)
        for event in spec.emits:
            claims["events", event.name].add(spec.name)
    return claims


class Graph:
    def __init__(self, specs, plane, sources, tables):
        self.specs = specs
        self.sources = sources
        self.claims = _claims(specs)
        self.catalogs = {
            "operations": {op.id: op for op in plane.operations.operations},
            "permissions": {p.name: p for p in plane.permissions.permissions},
            "events": {e.name: e for e in plane.events.events},
            "jobs": {j.name: j for j in plane.jobs.jobs},
            "schedules": {s.name: s for s in plane.schedules.schedules},
        }
        self.tables = {t["name"]: t for t in tables}
        self.handlers = {
            job.name: sources.handler(job.handler) for job in plane.jobs.jobs
        }
        for job in plane.jobs.jobs:
            owner, _ = self.handlers[job.name]
            if owner:
                self.claims["jobs", job.name].add(owner)

    def owners(self, kind, name):
        obj = self.catalogs[kind].get(name)
        location = self.sources.declaration(obj, name)
        if location:
            file = PurePosixPath(location.partition(":")[0])
            if file.parent == PurePosixPath("control_plane/modules"):
                return {file.stem}
        prefix = name.partition(".")[0]
        # An operation decorator identifies a consumer. Shared catalogs
        # can still identify an owner by the operation's dotted name.
        if kind == "operations" and prefix in self.specs:
            return {prefix}
        return self.claims.get((kind, name)) or (
            {prefix} if prefix in self.specs else set()
        )

    def declarations(self, module):
        result = {kind: {} for kind in self.catalogs}
        for kind, entries in self.catalogs.items():
            for name, obj in sorted(entries.items()):
                if module in self.owners(kind, name):
                    result[kind][name] = self.sources.declaration(obj, name)
        return result

    def _route_references(self):
        for module, spec in self.specs.items():
            for route in iter_declaring_routes(
                spec.router.routes if spec.router else ()
            ):
                refs = {("permissions", name) for name in route_permission_names(route)}
                if operation := declared_operation(route.endpoint):
                    refs.add(("operations", operation.id))
                for kind, name in sorted(refs):
                    for owner in sorted(self.owners(kind, name) - {module}):
                        target = self.sources.declaration(
                            self.catalogs[kind].get(name), name
                        )
                        yield _edge(
                            kind.removesuffix("s"),
                            name,
                            _end(module, self.sources.handler(route.endpoint)[1]),
                            _end(owner, target),
                        )

    def _subscriptions(self):
        # Prefer the actual registration. A manifest subscription without a
        # corresponding local handler remains visible at its declaration.
        subs = self.sources.subscriptions.copy()
        registered = {(event, owner) for event, owner, _ in subs}
        for module, spec in self.specs.items():
            for event in spec.subscribes:
                if (event.name, module) not in registered:
                    subs.add(
                        (event.name, module, self.sources.field(module, "subscribes"))
                    )
        for event, subscriber, source in subs:
            emitters = self.claims.get(("events", event))
            publishers = emitters or self.owners("events", event) or {None}
            for publisher in publishers:
                origin = (
                    self.sources.field(publisher, "emits")
                    if emitters
                    else self.sources.declaration(
                        self.catalogs["events"].get(event), event
                    )
                )
                yield _edge(
                    "subscription",
                    event,
                    _end(publisher, origin),
                    _end(subscriber, source),
                )

    def _jobs(self):
        producers = defaultdict(list)
        for name, module, source in self.sources.enqueues:
            producers[name].append(_end(module, source))
        for module, spec in self.specs.items():
            for job in spec.jobs:
                if not any(p["module"] == module for p in producers[job.name]):
                    producers[job.name].append(
                        _end(module, self.sources.field(module, "jobs"))
                    )

        def target(name):
            if name not in self.handlers:
                raise ValueError(f"Job {name!r} is missing from the control plane")
            owner, source = self.handlers[name]
            if source is not None:
                return _end(owner, source)
            return _end(
                next(iter(self.owners("jobs", name)), None),
                self.sources.declaration(self.catalogs["jobs"][name], name),
            )

        for name, references in producers.items():
            for producer in references:
                yield _edge("job", name, producer, target(name))
        for label, schedule in self.catalogs["schedules"].items():
            name = schedule.job.name
            scheduler = next(iter(self.owners("schedules", label)), None)
            start = _end(scheduler, self.sources.declaration(schedule, label))
            yield _edge("schedule", f"{label} -> {name}", start, target(name))

    def table_owner(self, table):
        label = table["module"]
        return self.sources.owners.get(label) if table["kind"] == "app" else label

    def _column(self, table, column):
        owner = self.table_owner(table)
        key = (owner, table["name"])
        source = self.sources.columns.get((*key, column)) or self.sources.columns.get(
            (*key, None)
        )
        if not source and table["kind"] == "capability":
            source = f"terp.capabilities.{owner}.models:{table['model']}"
        return _end(owner, source)

    def _edges(self):
        capabilities = {cap.name: cap.module for cap in CAPABILITIES}
        for module, spec in self.specs.items():
            for dependency in spec.requires:
                yield _edge(
                    "requires",
                    dependency,
                    _end(module, self.sources.field(module, "requires")),
                    _end(
                        dependency,
                        self.sources.field(dependency) or capabilities.get(dependency),
                    ),
                )
        yield from self._route_references()
        yield from self._subscriptions()
        yield from self._jobs()
        for table in self.tables.values():
            for fk in table["foreign_keys"]:
                other = self.tables.get(fk["references_table"])
                if other is None:
                    raise ValueError(
                        f"Cannot locate referenced table {fk['references_table']!r}"
                    )
                column, remote = fk["column"], fk["references_column"]
                yield _edge(
                    "foreign_key",
                    f"{table['name']}.{column} -> {other['name']}.{remote}",
                    self._column(table, column),
                    self._column(other, remote),
                )

    def partition(self, selected):
        crossing, inside = [], []
        for edge in self._edges():
            start = edge["from"]["module"] in selected
            end = edge["to"]["module"] in selected
            if start != end:
                crossing.append(edge)
            elif start:
                inside.append(edge)

        def location(source):
            path, _, line = (source or "").rpartition(":")
            return (path, int(line)) if line.isdecimal() else (source or "", 0)

        def order(edge):
            return (
                edge["kind"],
                edge["name"],
                location(edge["from"]["source"]),
                location(edge["to"]["source"]),
            )

        return sorted(crossing, key=order), sorted(inside, key=order)
