"""The tables a mounted app package uses and no module lists (ADR 0238).

A module lists its services in ``ModuleSpec.services``, and what the start checks and what the
access report shows about rows is read from that list. A service that is left out is a table
nobody decided about. The start refuses it where listing the service is the answer, and only
there: a table the module may not list (:attr:`UnlistedTable.kept_out`) is named in the report.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from types import ModuleType
from typing import TYPE_CHECKING
from weakref import WeakKeyDictionary

from sqlalchemy import Table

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
    #: Why the start would refuse the service if it was listed; empty when it can be.
    kept_out: str = ""
    #: The mounted module whose package holds the model. It owns the table, so it lists it.
    home: str = ""
    #: The other modules that use the table and can list it, when none of them is its home.
    others: tuple[str, ...] = ()

    def __str__(self) -> str:
        used = f"module {self.module!r} uses the table {self.table!r} through {self.service}"
        if self.kept_out:
            return f"{used}. That service cannot be listed: {self.kept_out}"
        what, where = self.service.rpartition(".")[2], repr(self.module)
        if self.home not in ("", self.module):
            what, where = "a service for it", f"{self.home!r}, which holds its model"
        elif self.others:
            also = ", ".join(map(repr, self.others))
            what, where = "a service for it", f"one of the modules that use it: {self.module!r}, {also}"
        return (
            f"{used}, and no module lists a service for that table. Add {what} to "
            f"services=(...) in the ModuleSpec of {where} (terp guide access)"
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
        # An app that reads a policy in its own roles mounts a copy of the manifest (ADR 0283).
        held = manifests.get(id(getattr(spec, "_manifest", spec)), {})
        package = held.get(spec.name) or ("" if len(held) != 1 else next(iter(held.values())))
        if package:
            yield spec, package, loaded[package + ".module"]


def _services(file: ModuleType) -> Iterator[tuple[str, type[BaseService], type]]:
    """The services a file defines itself: the name in the file, the class and its model."""
    for name, value in tuple(vars(file).items()):
        # `isinstance(value, type)` is also true for an object that pretends to be a class.
        if not (issubclass(type(value), type) and value.__module__ == file.__name__):
            continue
        model = getattr(value, "model", None)
        # A model can also be mapped on a select, which is no table to list.
        table = getattr(model, "__table__", None)
        if issubclass(value, BaseService) and isinstance(model, type) and isinstance(table, Table):
            yield name, value, model


def _within(name: str, package: str) -> bool:
    return name == package or name.startswith(package + ".")


def _kept_out(spec: ModuleSpec, service: type, model: type, reached_by_jobs: set[str]) -> str:
    """Why listing *service* is refused as well, by the check that would refuse it."""
    if spec.name in reached_by_jobs and not issubclass(model, OwnedMixin):
        return (
            f"background jobs reach module {spec.name!r}, and those may only reach services "
            "whose rows have an owner (terp guide jobs)"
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
    models = (getattr(service, "model", None) for spec in specs for service in spec.services)
    listed = {id(getattr(model, "__table__", None)) for model in models}
    reached_by_jobs = {reached.name for _, reached in _job_reach(specs)}
    packages = list(_packages(specs, loaded))
    # For each table the entry of each module that uses it.
    found: dict[str, dict[str, tuple[int, bool, UnlistedTable]]] = {}
    for spec, package, manifest in packages:
        files = frozenset(
            name
            for name in loaded
            if _within(name, package) and not _NOT_SERVED & set(name.removeprefix(package).split("."))
        )
        if at_first_start:
            files = _at_first_start.setdefault(manifest, files)
        for name in files & loaded.keys():
            for own_name, service, model in _services(loaded[name]):
                if id(model.__table__) in listed:
                    continue
                homes = (other for other, held, _ in packages if _within(model.__module__, held))
                home = next(homes, None)
                kept_out = _kept_out(spec, service, model, reached_by_jobs) or (
                    _kept_out(home, service, model, reached_by_jobs) if home else ""
                )
                table = model.__table__.fullname
                entry = UnlistedTable(
                    spec.name, table, f"{name}.{own_name}", kept_out, home.name if home else ""
                )
                # Of several services on one table, name the one the others derive from, and a
                # class that the file has under two names by its own.
                candidate = (len(service.__mro__), own_name != service.__name__, entry)
                uses = found.setdefault(table, {})
                uses[spec.name] = min(uses.get(spec.name, candidate), candidate)
    return sorted(
        entry for uses in found.values() for entry in _to_list([use[-1] for use in uses.values()])
    )


def _to_list(uses: Sequence[UnlistedTable]) -> list[UnlistedTable]:
    """Of the modules that use one table, the one that lists it.

    A table that two modules list has no owner, and its status moves need one. So the message
    asks it of one module, and of the one that holds the model where that is mounted.
    """
    if own := [use for use in uses if use.home == use.module]:
        return own
    if not (able := sorted(use for use in uses if not use.kept_out)):
        return list(uses)
    return [replace(able[0], others=tuple(use.module for use in able[1:]))]


def unlisted_tables_refusal(specs: Sequence[ModuleSpec]) -> str | None:
    """Why the composition may not start: tables a module uses, and can list, but does not."""
    problems = [entry for entry in unlisted_tables(specs, at_first_start=True) if not entry.kept_out]
    if not problems:
        return None
    # What jobs reach is known for the mounted modules only, so a part of an app can be refused
    # for a table that the whole app may not list.
    return "; ".join(map(str, problems)) + (
        ". If the whole app starts and a test of one module does not, also mount the modules "
        "whose background jobs reach it in that test"
    )
