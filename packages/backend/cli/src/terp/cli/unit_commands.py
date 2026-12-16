"""Read manifests or derive one from an inspected, trusted application."""

import ast
import json
from argparse import Namespace
from pathlib import Path

from terp.cli._output import emit
from terp.cli.units import read_document, resolve, validate


def add_unit_parser(commands):
    group = commands.add_parser("unit", help="Inspect and resolve unit manifests")
    actions = group.add_subparsers(dest="action", required=True)
    listing = actions.add_parser(
        "catalog", help="List local source exports and resolved presets without importing code"
    )
    listing.add_argument("directory", type=Path)
    manifest = actions.add_parser(
        "manifest", help="Write an app module's manifest as JSON"
    )
    manifest.add_argument("name")
    manifest.add_argument("--app-root", type=Path, default=Path("."))
    graph = actions.add_parser(
        "resolve", help="Resolve JSON manifests without importing their code"
    )
    graph.add_argument("files", nargs="+", type=Path)
    graph.add_argument("--cut", help="Show edges crossing a comma-separated selection")


def inspect_module(root, name):
    from terp.cli.footprint import _report

    return _report(
        Namespace(
            app_root=root,
            package=None,
            names=name,
            inspect_command="module",
            object="control_plane:control_plane",
        )
    )


def imports(files):
    """Include capabilities referenced in source even without a requires edge."""
    for path in files:
        if path.suffix != ".py":
            continue
        tree = ast.parse(path.read_bytes())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module + "." + alias.name for alias in node.names]
            else:
                continue
            for module in modules:
                if module.startswith("terp.capabilities."):
                    yield module.split(".")[2]


def manifest(root, report):
    from terp.arch.rules.module_names import check_module_names_match
    from terp.cli.schema import project_package

    name = report["module"]
    errors = check_module_names_match(root / project_package(root))
    if errors:
        raise ValueError(errors[0].message)
    if not report["authority"] or name != report["migration"]["label"]:
        raise ValueError(
            f"Bind {name!r} to its control-plane file and migration label before export"
        )
    # Read the recorded exception list, never classify a new table as legacy just
    # because its name does not conform.
    source = ast.parse((root / report["authority"][0]).read_text(encoding="utf-8"))
    legacy = next(
        (
            ast.literal_eval(node.value)
            for node in source.body
            if isinstance(node, ast.Assign)
            and ast.unparse(node.targets[0]) == "LEGACY_TABLES"
        ),
        (),
    )
    capabilities = set(
        imports(
            root / file
            for key in ("backend", "authority", "tests")
            for file in report.get(key, ())
        )
    )
    requires = capabilities.copy()
    for edge in report["edges"]:
        start, end = edge["from"]["module"], edge["to"]["module"]
        if edge["kind"] == "subscription":
            start, end = end, start
        if start == name and end and end != name:
            requires.add(end)
    return validate(
        dict(
            schemaVersion=1,
            name=name,
            kind="module",
            requires=sorted(requires),
            **(
                {"requiredKinds": dict.fromkeys(sorted(capabilities), "capability")}
                if capabilities
                else {}
            ),
            tables=report["tables"],
            legacyTables=sorted(legacy),
        )
    )


def run_unit(args):
    try:
        if args.action == "catalog":
            from terp.cli.unit_catalog import catalog

            result = catalog(args.directory)
        elif args.action == "manifest":
            root = args.app_root.resolve()
            result = manifest(root, inspect_module(root, args.name))
        else:
            units = [read_document(path) for path in args.files]
            result = resolve(units, cut=args.cut.split(",") if args.cut else ())
        emit(json.dumps(result, indent=2, sort_keys=True))
    except (ValueError, OSError) as exc:
        raise SystemExit(f"Cannot {args.action}: {exc}") from None
