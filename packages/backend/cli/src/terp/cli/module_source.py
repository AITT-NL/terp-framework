"""Cross-check a trusted app's source boundaries before a module copy."""

from __future__ import annotations

import ast
import importlib
from pathlib import Path


def check_owned_paths(root, package, name, files):
    """Files omitted by inspection must never silently break an export."""
    for key in (
        f"{package}/modules/{name}",
        f"frontend/src/modules/{name}",
        f"tests/{name}",
        f"{package}/tests/{name}",
    ):
        folder = root / key
        for path in (folder, *folder.rglob("*")):
            if path.is_symlink() and not {
                "node_modules",
                "__pycache__",
                ".pytest_cache",
            }.intersection(path.relative_to(root).parts):
                raise ValueError(f"Cannot export a symbolic link inside {key}: {path}")
    check_test_owners(root, package, name, files)


def check_test_owners(root, package, name, files):
    """Check both directions. Adding a name can also claim an existing flat test."""
    names = {
        name,
        *(f.parent.name for f in (root / package / "modules").glob("*/module.py")),
    }
    tests = set(files)
    for folder in (root / "tests", root / package / "tests"):
        tests.update(
            path.relative_to(root).as_posix() for path in folder.glob("test_*.py")
        )
    for file in sorted(tests):
        path = Path(file)
        if path.parent.as_posix() not in ("tests", f"{package}/tests"):
            continue
        owners = sorted(
            n
            for n in names
            if path.stem == f"test_{n}" or path.stem.startswith(f"test_{n}_")
        )
        if name in owners and len(owners) > 1:
            raise ValueError(
                f"{file} has ambiguous test ownership {owners}. Move it under tests/<owner>/."
            )


def spec_wiring(package, name):
    """Use the spec already loaded during trusted inspection, including aliases."""
    from terp.cli import _load_module_spec

    spec = _load_module_spec(f"{package}.modules.{name}.module:module")
    return {
        label
        for label, enabled in (
            ("event_dispatcher", spec.emits),
            ("permission_enforcer", spec.permissions),
            ("module_rank_resolver", spec.access and spec.access.assignable),
        )
        if enabled
    }


def check_mounted(text, package, required, capabilities):
    """ModuleSpec.requires refers to mounted specs, not merely installed files."""
    from terp.cli.footprint_sources import _mount_entries
    from importlib.metadata import entry_points
    from terp.core import ModuleSpec

    tree = ast.parse(text)
    # The caller already checked that _mount can edit exactly this list.
    slot = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and ast.unparse(node.targets[0]) == "modules"
    )
    call = _factory(tree, slot)
    lines = {item.lineno for item in slot.value.elts}
    mounted = {ref.name for line, ref in _mount_entries(tree, package) if line in lines}
    fields = {kw.arg: kw.value for kw in call.keywords}
    discover = fields.get("discover_capabilities")
    if isinstance(discover, ast.Constant) and discover.value is True:
        if None in fields:
            raise ValueError(
                "Review expanded create_app options before relying on capability discovery"
            )
        enabled = fields.get("capability_names")
        if (
            enabled is None
            or isinstance(enabled, ast.Constant)
            and enabled.value is None
        ):
            selected = capabilities
        else:
            if not isinstance(enabled, (ast.List, ast.Tuple, ast.Set)) or not all(
                isinstance(item, ast.Constant) and isinstance(item.value, str)
                for item in enabled.elts
            ):
                raise ValueError(
                    "Review computed capability_names before adding a module"
                )
            selected = capabilities.intersection(item.value for item in enabled.elts)
        # Terp capability distributions register their same-named spec.
        # Read only the active entry points. Never load an unrelated plugin
        # merely to preview a source transfer.
        seen = set()
        for point in entry_points(group="terp.capabilities"):
            if point.name not in selected:
                continue
            distribution = "terp-cap-" + point.name.replace("_", "-")
            if (
                point.name in seen
                or point.dist is None
                or point.dist.name.lower().replace("_", "-") != distribution
            ):
                raise ValueError(
                    f"Review ambiguous capability entry point {point.name!r}"
                )
            seen.add(point.name)
            if point.name not in required:
                continue
            try:
                spec = point.load()
            except Exception as error:
                raise ValueError(
                    f"Cannot load the required capability {point.name!r}"
                ) from error
            if not isinstance(spec, ModuleSpec) or spec.name != point.name:
                raise ValueError(
                    f"Capability {point.name!r} must mount a matching module spec"
                )
        mounted.update(seen)
    if missing := required - mounted:
        raise ValueError(
            f"The receiving create_app must mount these required specs before adding: {sorted(missing)}"
        )
    return mounted


def require_mounts(root, package, source, review, unit, installed):
    required = {
        edge["to"]["module"]
        for edge in review["edges"]
        if edge["kind"] == "requires" and edge["from"]["module"] == unit["name"]
    }
    known = {item["name"]: item["kind"] for item in installed}
    # Explicit specs like me can be needed by a previous transfer, even
    # when the incoming module has no runtime dependencies of its own.
    required.update(
        dep
        for item in installed
        for dep in item.get("requires", ())
        if dep not in known
    )
    if not required:
        return
    from terp.cli._appref import push_app_root

    push_app_root(root)
    # Explicit login and profile specs in the trusted template live outside
    # app/modules. Do not execute main.py or any incoming export.
    if (root / package / "auth.py").is_file() and any(
        isinstance(node, ast.ImportFrom) and node.module == package + ".auth"
        for node in ast.parse(source).body
    ):
        importlib.import_module(package + ".auth")
    mounted = check_mounted(
        source,
        package,
        required,
        {n for n, kind in known.items() if kind == "capability"},
    )
    for name in sorted((required & mounted) - known.keys()):
        installed.append(dict(name=name, kind="module", schemaVersion=1))


def _factory(tree, slot):
    """Require one direct use of the list in the same scope as its definition."""
    for scope in ast.walk(tree):
        if (
            not isinstance(scope, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef))
            or slot not in scope.body
        ):
            continue
        rest = scope.body[scope.body.index(slot) + 1 :]
        uses = [
            node
            for statement in rest
            for node in ast.walk(statement)
            if isinstance(node, ast.Name) and node.id == "modules"
        ]
        if len(uses) != 1:
            break
        for statement in rest:
            if not isinstance(
                statement, (ast.Assign, ast.AnnAssign, ast.Return, ast.Expr)
            ):
                continue
            call = statement.value
            if not isinstance(call, ast.Call) or ast.unparse(call.func) != "create_app":
                continue
            specs = [kw.value for kw in call.keywords if kw.arg == "specs"]
            if call.args + specs == uses:
                return call
    raise ValueError(
        "Expected the modules list to be passed directly to one create_app call"
    )
