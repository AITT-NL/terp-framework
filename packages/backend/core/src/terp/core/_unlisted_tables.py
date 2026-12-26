"""The tables a mounted app package uses and no module lists (ADR 0238).

A module lists its services in ``ModuleSpec.services``, and what the start checks and what the
access report shows about rows is read from that list. A service that is left out is a table
nobody decided about. The start refuses it where listing the service is the answer, and only
there: a table the module may not list (:attr:`UnlistedTable.kept_out`) is named in the report.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from types import ModuleType
from typing import TYPE_CHECKING
from weakref import WeakKeyDictionary

from terp.core._requires_graph import _job_reach
from terp.core.base_models import OwnedMixin
from terp.core.base_service import BaseService

if TYPE_CHECKING:
    from terp.core.module_spec import ModuleSpec

#: The folders of a package that hold no code the app serves; `terp check` skips them too.
_NOT_SERVED = frozenset({"tests", "migrations"})

#: The files of a package that were loaded when its app first started, by the file that
#: declares its module. A process may start the app twice (`terp jobs worker` does) and load a
#: file in between that an API never loads. The start looks at the first set each time, so the
#: same app starts in both.
_at_first_start: WeakKeyDictionary[ModuleType, frozenset[str]] = WeakKeyDictionary()


@dataclass(frozen=True, order=True)
class UnlistedTable:
    """A table that a module uses, while no mounted module lists a service for it."""

    module: str
    table: str
    service: str
    #: Why the start would refuse the module if it listed the service; empty when it can.
    kept_out: str = ""

    def __str__(self) -> str:
        used = f"module {self.module!r} uses the table {self.table!r} through {self.service}"
        if self.kept_out:
            return f"{used}. Its ModuleSpec cannot list that service: {self.kept_out}"
        return (
            f"{used}, and no module lists a service for that table. Add "
            f"{self.service.rpartition('.')[2]} to services=(...) in the ModuleSpec of "
            f"{self.module!r} (terp guide access)"
        )


def _packages(
    specs: Sequence[ModuleSpec], loaded: Mapping[str, ModuleType]
) -> Iterator[tuple[ModuleSpec, str, ModuleType]]:
    """Each module with its package and the file that declares it, matched by identity.

    A package name alone can belong to another app in the same process. Where several files
    hold the same module, the one in the folder with the module's name declares it.
    """
    manifests: dict[int, dict[str, str]] = {}
    for name, file in loaded.items():
        if name.endswith(".module") and ".modules." in name:
            package = name.removesuffix(".module")
            manifests.setdefault(id(vars(file).get("module")), {})[package.rpartition(".")[2]] = package
    for spec in specs:
        owner = spec.ownership
        if owner and loaded.get(owner.registry.__name__) is owner.registry:
            yield spec, owner.package, owner.registry
            continue
        held = manifests.get(id(spec), {})
        package = held.get(spec.name) or ("" if len(held) != 1 else next(iter(held.values())))
        if package:
            yield spec, package, loaded[package + ".module"]


def _services(file: ModuleType) -> Iterator[tuple[type[BaseService], type]]:
    """The services a file defines itself, each with the table it binds."""
    for value in tuple(vars(file).values()):
        # `isinstance(value, type)` is also true for an object that pretends to be a class.
        if not (issubclass(type(value), type) and value.__module__ == file.__name__):
            continue
        model = getattr(value, "model", None)
        if issubclass(value, BaseService) and isinstance(model, type) and hasattr(model, "__table__"):
            yield value, model


def _kept_out(spec: ModuleSpec, service: type, model: type, reached_by_jobs: set[str]) -> str:
    """Why listing *service* is refused as well, by the check that would refuse it."""
    if spec.name in reached_by_jobs and not issubclass(model, OwnedMixin):
        return (
            "background jobs reach this module, and those may only reach services whose rows "
            "have an owner (terp guide jobs)"
        )
    if spec.ownership is None:
        return ""
    names = spec.ownership.validation_errors
    already = names(spec.name, spec.services)
    return " ".join(p for p in names(spec.name, (*spec.services, service)) if p not in already)


def unlisted_tables(
    specs: Sequence[ModuleSpec], *, at_first_start: bool = False
) -> list[UnlistedTable]:
    """The tables the packages of *specs* use and none of *specs* lists, one entry for each.

    Only files that are loaded already are looked at: importing app code here would run it.
    With *at_first_start* those are the files that were loaded when the app first started.
    """
    loaded = {name: file for name, file in sys.modules.copy().items() if isinstance(file, ModuleType)}
    listed = {id(getattr(service, "model", None)) for spec in specs for service in spec.services}
    reached_by_jobs = {reached.name for _, reached in _job_reach(specs)}
    found: dict[tuple[str, str], tuple[int, UnlistedTable]] = {}
    for spec, package, manifest in _packages(specs, loaded):
        files = frozenset(
            name
            for name in loaded
            if (name == package or name.startswith(package + "."))
            and not _NOT_SERVED & set(name.removeprefix(package).split("."))
        )
        if at_first_start:
            files = _at_first_start.setdefault(manifest, files)
        for name in files & loaded.keys():
            for service, model in _services(loaded[name]):
                if id(model) in listed:
                    continue
                entry = UnlistedTable(
                    spec.name,
                    model.__table__.fullname,
                    f"{name}.{service.__qualname__}",
                    _kept_out(spec, service, model, reached_by_jobs),
                )
                # Of several services on one table, name the one the others derive from.
                candidate = (len(service.__mro__), entry)
                key = (entry.module, entry.table)
                found[key] = min(found.get(key, candidate), candidate)
    return sorted(entry for _, entry in found.values())


def unlisted_tables_refusal(specs: Sequence[ModuleSpec]) -> str | None:
    """Why the composition may not start: tables a module uses, and can list, but does not."""
    problems = [entry for entry in unlisted_tables(specs, at_first_start=True) if not entry.kept_out]
    return "; ".join(map(str, problems)) or None
