"""Static half of the module naming and ownership check (ADR 0243)."""

from __future__ import annotations

import keyword
import ast
from pathlib import Path

from terp.arch._ast import base_name, parse
from terp.arch.rules._support import ArchViolation, _is_table_model_class, _rel
from terp.arch.rules.migrations import (
    _created_tables,
    _declared_tablenames,
    _migration_files,
)


def _names_its_table(node: ast.ClassDef) -> bool:
    """Whether the class body assigns ``__tablename__`` (plainly or with an annotation)."""
    return any(
        isinstance(target, ast.Name) and target.id == "__tablename__"
        for statement in node.body
        for target in (
            statement.targets if isinstance(statement, ast.Assign) else [getattr(statement, "target", None)]
        )
    )


def model_tables(directory: Path) -> list[tuple[str, Path, int]]:
    """Each table a module's models declare, with where.

    A ``__tablename__`` literal, and for a table model that sets none, SQLModel's own
    name for it: the class name lowercased. Boot reads the model's real name, so the
    static check and ``terp module migrate`` must read both, or an existing table named
    by its class is taken for a new one.
    """
    found = list(_declared_tablenames(directory))
    for path in sorted(directory.rglob("*.py")):
        if "migrations" in path.relative_to(directory).parts:
            continue
        try:
            tree = parse(path)
        except (OSError, SyntaxError):  # pragma: no cover - unreadable source
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and _is_table_model_class(node) and not _names_its_table(node):
                found.append((node.name.lower(), path, node.lineno))
    return found


def _text(expr):
    return (
        expr.value
        if isinstance(expr, ast.Constant) and isinstance(expr.value, str)
        else None
    )


def existing_tables(directory):
    """Only entries created in this module's recorded revisions can be grandfathered."""
    return {
        table for path in _migration_files(directory) for table in _created_tables(path)
    }


def owned_table(name, table):
    prefix, _, suffix = table.rpartition("__")
    return prefix == name and bool(suffix)


def _catalog_problems(directory, source, check):
    tree = parse(source)
    legacy = set()
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            if node.targets[0].id == "LEGACY_TABLES":
                if not isinstance(node.value, ast.Tuple) or not all(
                    _text(v) for v in node.value.elts
                ):
                    check(
                        source, node, "Use a tuple of existing names for LEGACY_TABLES."
                    )
                else:
                    legacy.update(_text(v) for v in node.value.elts)
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call):
            continue
        kind = base_name(call.func)
        if kind not in {
            "OperationDefinition",
            "Permission",
            "EventDefinition",
            "JobDefinition",
            "ScheduleDefinition",
        }:
            continue
        field = "id" if kind == "OperationDefinition" else "name"
        key = _text(
            call.args[0]
            if call.args
            else next((kw.value for kw in call.keywords if kw.arg == field), None)
        )
        if key is None or not key.startswith(directory.name + "."):
            check(source, call, f"{kind} {key!r} must start with {directory.name}.")
    for unknown in sorted(legacy - existing_tables(directory)):
        check(
            source,
            1,
            f"Table {unknown!r} is absent from this module's history. Remove it from LEGACY_TABLES.",
        )
    for name, file, line in model_tables(directory):
        if name in legacy:
            legacy.remove(name)
        elif not owned_table(directory.name, name):
            check(
                file, line, f"Table {name!r} needs the form {directory.name}__<table>."
            )
    for stale in sorted(legacy):
        check(
            source,
            1,
            f"Remove {stale!r} from LEGACY_TABLES. The module no longer owns it.",
        )


def check_module_names_match(app_root, *, package="app"):
    """Read each app module independently. Never execute an app to check its source."""
    root = Path(app_root)
    found = []
    for path in sorted(root.glob("modules/*/module.py")):
        directory = path.parent
        name = directory.name

        def issue(file, node, message):
            found.append(
                ArchViolation(
                    "module_names_match",
                    _rel(file, root),
                    getattr(node, "lineno", node),
                    f"Module {name!r}: {message}",
                )
            )

        if name.startswith("_"):
            issue(path, 1, "Use a module name without a leading underscore.")
        elif (
            not name.isidentifier()
            or not name.isascii()
            or not name.islower()
            or keyword.iskeyword(name)
        ):
            issue(path, 1, "Use a lowercase, importable ASCII module name.")
        tree = parse(path)
        imports = {
            alias.asname or alias.name: alias.name
            for node in tree.body
            if isinstance(node, ast.ImportFrom)
            and node.module == "control_plane.modules"
            for alias in node.names
        }
        source = root.parent / "control_plane/modules" / (name + ".py")
        seen_spec = False
        for spec in ast.walk(tree):
            if not isinstance(spec, ast.Call) or base_name(spec.func) != "ModuleSpec":
                continue
            seen_spec = True
            fields = {k.arg: k.value for k in spec.keywords}
            declared = _text(fields.get("name", next(iter(spec.args), None)))
            if declared is not None and declared != name:
                issue(path, spec, f"ModuleSpec.name is {declared!r}. Use {name!r}.")
            owner = fields.get("ownership")
            if (
                not isinstance(owner, ast.Call)
                or len(owner.args) != 2
                or base_name(owner.func) != "ModuleOwnership"
            ):
                if source.is_file():
                    issue(
                        path,
                        spec,
                        "Declare ownership with ModuleOwnership(__package__, registry, migration_label=...).",
                    )
                continue
            origin, file = owner.args
            if not isinstance(origin, ast.Name) or origin.id != "__package__":
                issue(path, owner, "Use __package__ to identify the module directory.")
            registry = imports.get(getattr(file, "id", None))
            if registry != name:
                issue(
                    path,
                    owner,
                    f"Control-plane filename is {registry!r}. Import {name} from control_plane.modules.",
                )
            label = next(
                (_text(k.value) for k in owner.keywords if k.arg == "migration_label"),
                None,
            )
            if label != name:
                issue(path, owner, f"Migration label is {label!r}. Use {name!r}.")
            if not source.is_file():
                issue(
                    path,
                    owner,
                    f"Declare this module's sets in control_plane/modules/{name}.py.",
                )
        if source.is_file():
            if not seen_spec:
                issue(
                    path,
                    1,
                    "Use a direct ModuleSpec with explicit ownership for a registered module.",
                )
            _catalog_problems(directory, source, issue)
    return found
