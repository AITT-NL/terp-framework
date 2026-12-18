"""The names a registered app module owns, checked at composition (ADR 0243)."""

from __future__ import annotations

import keyword
from dataclasses import dataclass
from types import ModuleType


@dataclass(frozen=True)
class ModuleOwnership:
    """Bind the manifest to its package, app-owned declaration file and history."""

    package: str
    registry: ModuleType
    migration_label: str

    def validation_errors(self, module: str, services) -> list[str]:
        directory = self.package.split(".")[-1]
        parent, _, registry = self.registry.__name__.rpartition(".")
        problems = []
        if (
            not directory.isidentifier()
            or directory.startswith("_")
            or not directory.isascii()
            or not directory.islower()
            or keyword.iskeyword(directory)
        ):
            problems.append(
                f"Module directory {directory!r} must use a public identifier."
            )
        for field, value in (
            ("ModuleSpec.name", module),
            ("control-plane filename", registry),
            ("migration label", self.migration_label),
        ):
            if value != directory:
                problems.append(
                    f"{field} is {value!r} for module {directory!r}. Use {directory!r}."
                )
        if parent != "control_plane.modules":
            problems.append(f"Import {directory!r} from control_plane.modules.")
        for kind in ("OPERATIONS", "PERMISSIONS", "EVENTS", "JOBS", "SCHEDULES"):
            for item in vars(self.registry).get(registry.upper() + "_" + kind, ()):
                key = item.id if kind == "OPERATIONS" else item.name
                if not key.startswith(directory + "."):
                    problems.append(
                        f"{kind} entry {key!r} belongs to {directory!r}. Start its name with {directory}."
                    )
        legacy = vars(self.registry).get("LEGACY_TABLES", ())
        if not isinstance(legacy, tuple) or not all(isinstance(t, str) for t in legacy):
            problems.append(
                f"Declare {directory}.LEGACY_TABLES as a tuple of existing table names."
            )
            legacy = ()
        for service in services:
            table = getattr(getattr(service, "model", None), "__tablename__", None)
            if (
                table
                and table not in legacy
                and (table.rpartition("__")[0] != directory or table.endswith("__"))
            ):
                problems.append(
                    f"Table {table!r} belongs to {directory!r}. If the table already exists, list it in "
                    f"LEGACY_TABLES (`terp module migrate {directory}` does); name a new table {directory}__<table>."
                )
        return problems
