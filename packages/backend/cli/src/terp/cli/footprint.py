"""Read the declarations and source for 'terp inspect module' and 'terp inspect cut'."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from terp.cli._output import emit


def add_footprint_parsers(commands):
    for command, argument, description in (
        (
            "module",
            "NAME",
            "Files, authority, data and dependencies belonging to an app module",
        ),
        (
            "cut",
            "NAME[,NAME...]",
            "Dependencies crossing a proposed boundary between app modules",
        ),
    ):
        parser = commands.add_parser(command, help=description, description=description)
        parser.add_argument("names", metavar=argument)
        parser.add_argument("--app-root", default=".", help="Project root (default: .)")
        parser.add_argument(
            "--package", help="App package containing modules (auto-detected)"
        )
        parser.add_argument(
            "--object",
            default="control_plane:control_plane",
            help="Control plane, module:attribute",
        )
        output = parser.add_mutually_exclusive_group()
        output.add_argument("--format", choices=("text", "json"), default="text")
        output.add_argument(
            "--json",
            dest="format",
            action="store_const",
            const="json",
            help="Print JSON",
        )
        parser.set_defaults(inspect_handler=run_inspect_footprint)


def _report(args):
    from terp.cli import _load_control_plane, _load_module_spec
    from terp.cli._appref import push_app_root
    from terp.cli.capabilities import CAPABILITIES
    from terp.cli.footprint_files import inventory
    from terp.cli.footprint_graph import Graph
    from terp.cli.footprint_sources import Sources
    from terp.cli.schema import (
        build_schema_graph,
        import_declared_models,
        project_package,
    )

    root = Path(args.app_root).resolve()
    package = args.package or project_package(root)
    push_app_root(root)
    trees = import_declared_models(root / package, package=package)
    specs = {}
    histories = {}
    for tree in trees:
        if (
            tree.import_path.startswith(package + ".modules.")
            and (tree.path.parent / "module.py").is_file()
        ):
            spec = _load_module_spec(f"{tree.import_path}.module:module")
            if spec.name in specs:
                raise ValueError(f"Two app modules declare the name {spec.name!r}")
            specs[spec.name] = spec
            histories[spec.name] = tree

    cut = args.inspect_command == "cut"
    names = sorted({s.strip() for s in args.names.split(",")}) if cut else [args.names]
    for name in names:
        if name not in specs:
            problem = (
                f"{name!r} is a capability. Capabilities are out of scope."
                if name in {cap.name for cap in CAPABILITIES}
                else f"Unknown module {name!r}."
            )
            raise ValueError(
                f"{problem} Known modules: {', '.join(sorted(specs)) or '(none)'}"
            )

    plane = _load_control_plane(args.object)
    sources = Sources(
        root, package, {tree.label: name for name, tree in histories.items()}
    )
    graph = Graph(specs, plane, sources, build_schema_graph(trees)["tables"])
    crossing, inside = graph.partition(set(names))
    if cut:
        return {"modules": names, "crossing": crossing, "inside": inside}
    module = names[0]
    return {
        **inventory(root, package, module, histories[module], graph),
        "edges": crossing + inside,
    }


def _edges(title, edges):
    def describe(end):
        return f"{end['module'] or 'outside modules'} ({end['source'] or 'source unknown'})"

    yield f"{title} ({len(edges)})"
    for edge in edges:
        yield f"  {edge['kind']} {edge['name']}"
        yield f"    {describe(edge['from'])} -> {describe(edge['to'])}"


def _lines(view):
    if "crossing" in view:
        yield "Cut " + ", ".join(view["modules"])
        yield from _edges("Crossing", view["crossing"])
        yield from _edges("Inside", view["inside"])
        return
    yield f"Module {view['module']}"
    for key in (
        "backend",
        "frontend",
        "tests",
        "authority",
        "mounts",
        "tables",
        "translations",
        "authz",
        "regenerate",
    ):
        yield f"{key.capitalize()} ({len(view[key])})"
        yield from (f"  {item}" for item in view[key])
    for kind, entries in view["declarations"].items():
        yield f"{kind.capitalize()} ({len(entries)})"
        for name, source in entries.items():
            yield f"  {name}  {source or 'source unknown'}"
    yield f"Migration history  {view['migration']['label']}"
    for item in view["migration"]["history"]:
        yield f"  {item['revision']}  {item['file']}  after {', '.join(item['parents']) or '(base)'}"
    yield f"Budget markers ({len(view['budgets'])})"
    for item in view["budgets"]:
        yield f"  {item['budget']}  {item['marker']}  {item['source']}"
    yield from _edges("Dependencies", view["edges"])


def run_inspect_footprint(args):
    """Import declarations as inspect schema does, without writing app bytecode."""
    previous = sys.dont_write_bytecode
    try:
        sys.dont_write_bytecode = True
        view = _report(args)
    except (
        ValueError,
        OSError,
        SyntaxError,
        ImportError,
        AttributeError,
        RuntimeError,
        SystemExit,
    ) as exc:
        error = f"Cannot inspect {args.inspect_command}: {exc}"
        emit(json.dumps({"error": error}) if args.format == "json" else error)
        return 1
    finally:
        sys.dont_write_bytecode = previous
    emit(
        json.dumps(view, indent=2) if args.format == "json" else "\n".join(_lines(view))
    )
    return 0
