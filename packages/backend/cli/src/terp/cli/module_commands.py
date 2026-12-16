"""Move one module's declarations out of the original app-owned operation catalog."""

from __future__ import annotations

import ast
import difflib
from pathlib import Path

from terp.cli._output import emit
from terp.cli.module_files import describe_failure
from terp.cli.scaffold import _validate_name
from terp.cli.scaffold_authority import registration


def add_module_parser(commands):
    from terp.cli.module_transfer import add_transfer_parsers
    from terp.cli.unit_commands import add_unit_parser

    add_unit_parser(commands)
    group = commands.add_parser("module", help="Manage app modules")
    actions = group.add_subparsers(dest="action", required=True)
    add_transfer_parsers(actions)
    verify = actions.add_parser(
        "verify", help="Preflight one source transfer against another trusted app"
    )
    verify.add_argument("name")
    verify.add_argument("--root", type=Path, default=Path("."))
    verify.add_argument(
        "--portable", metavar="RECEIVER", type=Path, required=True,
        help="Preview installation against this app without changing its source",
    )
    migrate = actions.add_parser(
        "migrate", help="Split out a module's app-owned operation declarations"
    )
    migrate.add_argument("name")
    migrate.add_argument("--root", type=Path, default=Path("."))
    migrate.add_argument(
        "--apply", action="store_true", help="Write the reviewed changes"
    )


def _assignments(tree):
    for node in tree.body:
        if isinstance(node, ast.AnnAssign):
            target = node.target
        elif isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
        else:
            continue
        if isinstance(target, ast.Name):
            yield target.id, node


def _split(source, name, *, allow_empty=False):
    """Only move top-level literal declarations. Never evaluate an existing app."""
    tree = ast.parse(source)
    assignments = list(_assignments(tree))
    catalogs = [item.value for key, item in assignments if key == "APP_OPERATIONS"]
    if (
        len(catalogs) != 1
        or not isinstance(catalogs[0], ast.Tuple)
        or not all(isinstance(node, ast.Name) for node in catalogs[0].elts)
    ):
        raise ValueError("Expected one APP_OPERATIONS tuple of named constants")
    catalog = catalogs[0]
    names = [node.id for node in catalog.elts]
    prefix = name.upper()
    groups = ("PERMISSIONS", "EVENTS", "JOBS", "SCHEDULES")
    reserved = {f"{prefix}_{kind}" for kind in ("OPERATIONS", *groups)}
    moves = {}
    for key, item in assignments:
        call = item.value
        if (
            key not in names
            or not isinstance(call, ast.Call)
            or ast.unparse(call.func) != "OperationDefinition"
        ):
            continue
        values = [*call.args, *(kw.value for kw in call.keywords)]
        args = dict(zip(("id", "label"), call.args))
        args.update((kw.arg, kw.value) for kw in call.keywords)
        identifier = args.get("id")
        if not (
            isinstance(identifier, ast.Constant)
            and str(identifier.value).startswith(name + ".")
        ):
            continue
        if (
            names.count(key) != 1
            or sum(k == key for k, _ in assignments) != 1
            or not all(isinstance(v, ast.Constant) for v in values)
        ):
            raise ValueError(f"{key} must have one registration and literal arguments")
        if (
            isinstance(item, ast.AnnAssign)
            and ast.unparse(item.annotation) != "OperationDefinition"
        ):
            raise ValueError(f"Review the custom annotation of {key} before moving it")
        if key in reserved:
            raise ValueError(
                f"Rename {key} before moving it. Its name is reserved for a registry group."
            )
        moves[key] = item
    if not moves and not (allow_empty and not names):
        raise ValueError(f"No registered literal {name}.* operations to move")
    lines = source.splitlines(keepends=True)
    moved = []
    for key, item in moves.items():
        first, end = item.lineno - 1, item.end_lineno
        if any(
            node.lineno <= end and node.end_lineno > first and node != item
            for node in tree.body
        ):
            raise ValueError(f"Put {key} on its own line")
        moved.append("".join(lines[first:end]).rstrip())
        # Keep the old public import path available for any existing consumers.
        lines[first:end] = [
            f"from control_plane.modules.{name} import {key} as {key}\n"
        ] + [""] * (end - first - 1)

    def group(selected):
        return (
            "("
            + "".join(k + ", " for k in names if (k in moves) == selected).rstrip()
            + ")"
        )

    original = ast.get_source_segment(source, catalog)
    result = "".join(lines)
    if moves and (result.count(original) != 1 or "#" in original):
        raise ValueError("Cannot identify the APP_OPERATIONS tuple unambiguously")
    updated = result.replace(original, group(False)) if moves else source
    unit = "\n".join(
        [
            f'"""Operations registered by the app for {name}."""',
            "",
            "from terp.core import OperationDefinition" if moves else "",
            "",
            *moved,
            "",
            f"{prefix}_OPERATIONS = " + group(True),
            *(f"{prefix}_{kind} = ()" for kind in groups),
            "",
        ]
    )
    return updated, unit


def _bind(root, name, unit, changes):
    """Upgrade the conventional manifest without changing unrelated code or existing tables."""
    from terp.arch.rules.migrations import _declared_tablenames
    from terp.arch.rules.module_names import existing_tables, owned_table
    from terp.cli.schema import project_package

    directory = root / project_package(root) / "modules" / name
    path = directory / "module.py"
    if any(
        part.is_symlink()
        for part in (path, directory, directory.parent, directory.parent.parent)
    ):
        raise ValueError(f"Refusing a symbolic link in the manifest path {path}")
    if not path.exists():
        return unit
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    specs = [node for key, node in _assignments(tree) if key == "module"]
    problem = f"Review {path} manually. Expected one module = ModuleSpec(name={name!r}, ...) without ownership."
    if len(specs) != 1:
        raise ValueError(problem)
    node = specs[0]
    call = node.value
    if (
        not isinstance(call, ast.Call)
        or ast.unparse(call.func) != "ModuleSpec"
        or call.args
    ):
        raise ValueError(problem)
    fields = {k.arg: k.value for k in call.keywords}
    label = fields.get("name")
    if (
        not isinstance(label, ast.Constant)
        or label.value != name
        or None in fields
        or "ownership" in fields
        or "ModuleOwnership" in source
        or "_module_registry" in source
        or "LEGACY_TABLES" in unit
    ):
        raise ValueError(problem)
    old = ast.get_source_segment(source, call)
    if not old.startswith("ModuleSpec(") or source.count(old) != 1:
        raise ValueError(problem)
    binding = f'ownership=ModuleOwnership(__package__, _module_registry, migration_label="{name}"), '
    lines = source.replace(
        old, "ModuleSpec(" + binding + old[len("ModuleSpec(") :]
    ).splitlines(True)
    lines.insert(
        node.lineno - 1,
        (
            "from terp.core.module_names import ModuleOwnership\n"
            f"from control_plane.modules import {name} as _module_registry\n\n"
        ),
    )
    changes[path] = "".join(lines).replace(
        binding + "\n", "\n    " + binding.rstrip() + "\n"
    )
    legacy = {
        key
        for key, _, _ in _declared_tablenames(directory)
        if not owned_table(name, key)
    }
    unknown = sorted(legacy - existing_tables(directory))
    if unknown:
        raise ValueError(
            f"Tables absent from {name}'s history: {unknown}. Use {name}__<table> for new tables."
        )
    if legacy:
        unit = unit.rstrip() + f"\n\nLEGACY_TABLES = {tuple(sorted(legacy))!r}\n"
    return unit


def _require_registered(path, name):
    """Existing declarations may be intentionally disabled. Never opt them in."""
    problem = ValueError(
        f"Explicitly register {name} in {path} before binding an existing declaration file."
    )
    if not path.is_file():
        raise problem
    tree = ast.parse(path.read_bytes())
    # Only accept a direct top-level import and one explicit registry call.
    # A reassignment or computed catalog requires human review.
    aliases = {}
    calls = []
    for stmt in tree.body:
        if isinstance(stmt, ast.ImportFrom) and stmt.level == 0:
            for alias in stmt.names:
                key = alias.asname or alias.name
                if key in aliases or key in {"*", "authority"}:
                    raise problem
                aliases[key] = (stmt.module, alias.name)
        elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
            continue
        elif (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and ast.unparse(stmt.targets[0]) == "authority"
            and isinstance(stmt.value, ast.Call)
            and ast.unparse(stmt.value.func) == "ModuleAuthority.from_modules"
            and aliases.get("ModuleAuthority") == ("terp.core", "ModuleAuthority")
            and all(
                isinstance(arg, ast.Name)
                and aliases.get(arg.id, (None,))[0] == "control_plane.modules"
                for arg in stmt.value.args
            )
            and not stmt.value.keywords
        ):
            calls.append([aliases.get(ast.unparse(arg)) for arg in stmt.value.args])
        else:
            raise problem
    if len(calls) != 1 or calls[0].count(("control_plane.modules", name)) != 1:
        raise problem


def plan(root, name):
    _validate_name(name)
    plane = root / "control_plane"
    legacy = plane / "app_operations.py"
    modules = plane / "app_modules.py"
    target = plane / "modules" / (name + ".py")
    if any(
        path.is_symlink() for path in (plane, target.parent, legacy, modules, target)
    ):
        raise ValueError("Refusing to edit a symbolic link under control_plane")
    if target.exists():
        changes = {}
        original = target.read_text(encoding="utf-8")
        unit = _bind(root, name, original, changes)
        if not changes:
            raise ValueError(f"Refusing to overwrite {target}")
        _require_registered(modules, name)
        if unit != original:
            changes[target] = unit
        return changes
    if not modules.is_file() or not (plane / "modules").is_dir():
        raise ValueError("Update the project template before migrating its operations")
    from terp.cli.schema import project_package

    manifest = root / project_package(root) / "modules" / name / "module.py"
    catalog, unit = _split(
        legacy.read_text(encoding="utf-8"), name, allow_empty=manifest.is_file()
    )
    registered = registration(modules.read_text(encoding="utf-8"), name)
    changes = {modules: registered, legacy: catalog}
    changes[target] = _bind(root, name, unit, changes)
    return changes


def run_module(args):
    if args.command == "unit":
        from terp.cli.unit_commands import run_unit

        return run_unit(args)
    if args.action == "verify":
        from terp.cli.module_portable import verify

        return verify(args)
    if args.action in {"export", "add"}:
        from terp.cli.module_transfer import transfer

        return transfer(args)
    try:
        changes = plan(args.root, args.name)
        for path, content in changes.items():
            ast.parse(content)
            old = path.read_text(encoding="utf-8") if path.exists() else ""
            file = path.relative_to(args.root).as_posix()
            emit(
                "".join(
                    difflib.unified_diff(
                        old.splitlines(True),
                        content.splitlines(True),
                        fromfile="a/" + file,
                        tofile="b/" + file,
                    )
                )
            )
        if args.apply:
            from terp.cli.module_files import apply_files

            apply_files(
                args.root,
                {path: text.encode() for path, text in changes.items()},
                shared={p for p in changes if p.exists()},
            )
    except (OSError, ValueError, SyntaxError) as error:
        raise SystemExit(
            f"Cannot migrate {args.name!r}: {describe_failure(error)}"
        ) from None
