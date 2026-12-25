"""``terp inspect decisions``: each module's level and the decisions its owner reviews (ADR 0233).

The view reads the composed app, so a module with no tables is in it as much as one with
many. For each of the app's own modules it gives the level, where the level comes from
(the module, the project's default in ``[tool.terp] decisions``, or neither), and each
decision with how far it can be trusted: a declared rule is *enforced*, because the
framework evaluates the expression the owner reads; a custom entry is *described*, its
sentence its author's account of code the view does not read. It also names the functions the
module's files define (:mod:`terp.cli.own_code`, ADR 0269): a module that names no decision can
still make one in code.

``terp verify --profile full --only decisions`` asks the same question in a fresh interpreter, and is red
for every problem: the runtime's own (``create_app`` refuses a set that disagrees with its
module's rules) and the one only the project can answer, an app module that inherits
declaration-first and declares no set.
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import tomllib
from typing import Any

from terp.cli._output import emit
from terp.core.decisions import DecisionLevel, decision_problems, decision_surface

#: Where the project records the level its own modules take when they declare none.
LEVEL_KEY = "[tool.terp] decisions"


def project_level(root: pathlib.Path) -> DecisionLevel | None:
    """The project's default level, or ``None`` where it records none (an older project)."""
    manifest = root / "pyproject.toml"
    if not manifest.is_file():
        return None
    try:
        value = tomllib.loads(manifest.read_text(encoding="utf-8")).get("tool", {}).get("terp", {}).get("decisions")
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as exc:
        raise ValueError("pyproject.toml cannot be read as TOML") from exc
    if value is None:
        return None
    try:
        return DecisionLevel(value)
    except ValueError:
        choices = ", ".join(f'"{level.value}"' for level in DecisionLevel)
        raise ValueError(f"{LEVEL_KEY} is {value!r}; it takes one of {choices}") from None


def app_module_folders(root: pathlib.Path) -> dict[str, pathlib.Path]:
    """The app's own modules: each ``ModuleSpec`` a loaded ``<package>/modules/<name>/module.py`` holds.

    The folder of each, by the spec's name, which its directory need not share. A file the
    composed app never imported names no module it mounts.
    """
    from terp.core.module_spec import ModuleSpec

    manifests = {path.resolve(): path.parent for path in root.glob("*/modules/*/module.py")}
    folders: dict[str, pathlib.Path] = {}
    for loaded in list(sys.modules.values()):
        source = getattr(loaded, "__file__", None)
        folder = manifests.get(pathlib.Path(source).resolve()) if source else None
        for value in vars(loaded).values() if folder is not None else ():
            if isinstance(value, ModuleSpec):
                # `sys.modules` lists a manifest before one that imports its spec: the first is its own.
                folders.setdefault(value.name, folder)
    return folders


def _relative(source: str, root: pathlib.Path) -> str:
    path, _, line = source.rpartition(":")
    try:
        return f"{pathlib.Path(path).resolve().relative_to(root.resolve()).as_posix()}:{line}"
    except ValueError:
        return source


def decisions_view(specs: list[Any], root: pathlib.Path) -> dict[str, Any]:
    """The view of *specs*, the composed app's modules, as JSON-ready data."""
    from terp.cli.own_code import own_code  # lazy: it reads the source with terp-arch
    from terp.core._transition_authority import _model_modules
    from terp.core.rules import declared_rules

    default = project_level(root)
    own = app_module_folders(root)
    described: dict[str, list[str]] = {}
    for spec in specs:
        for custom in spec.decisions.custom if spec.decisions is not None else ():
            described.setdefault(custom.record()["implementation"], []).append(custom.id)
    tables: dict[str, list[dict[str, Any]]] = {}
    for model, modules in _model_modules(specs).items():
        for name in modules:
            tables.setdefault(name, []).extend(declared_rules(model))
    inherited = {s.name: default for s in specs if default and s.name in own and s.decisions is None}
    modules = []
    for spec in sorted(specs, key=lambda s: s.name):
        if spec.decisions is None and spec.name not in own:
            continue
        rules = {rule["id"]: rule for rule in tables.get(spec.name, [])}
        if spec.decisions is not None:
            level, source = spec.decisions.level, "module"
        else:
            level, source = (default, "project") if default else (DecisionLevel.SELECTIVE, "unrecorded")
        entries = []
        for entry in spec.decisions.entries if spec.decisions is not None else ():
            if isinstance(entry, str):
                rule = rules.get(entry, {})
                entries.append({"id": entry, "kind": "rule", "trust": "enforced",
                                "table": rule.get("table"), "says": rule.get("says")})
            else:
                record = entry.record()
                entries.append({**record, "trust": "described", "source": _relative(record["source"], root)})
        named = {entry["id"] for entry in entries}
        modules.append({
            "name": spec.name,
            "level": level.value,
            "levelFrom": source,
            "decisions": entries,
            "rules": [{"id": key, "table": rule["table"], "says": rule["says"], "named": key in named}
                      for key, rule in sorted(rules.items())],
            **(own_code(own[spec.name], root, described) if spec.name in own else {}),
        })
    return {"default": default.value if default else None, "modules": modules,
            "problems": decision_problems(specs, inherited)}


_FROM = {
    "module": "declared by the module",
    "project": f"the project's default, {LEVEL_KEY}",
    "unrecorded": f"no level declared, and none in {LEVEL_KEY}",
}


def render_decisions(view: dict[str, Any]) -> str:
    lines: list[str] = []
    for module in view["modules"]:
        code = module.get("code", ())
        level = f"{module['level']}, with code of its own" if code else module["level"]
        lines.append(f"{module['name']}: {level} ({_FROM[module['levelFrom']]})")
        for entry in module["decisions"]:
            if entry["kind"] == "rule":
                lines.append(f"  {entry['id']}  enforced, a rule on {entry['table']}: {entry['says']}")
            else:
                lines.append(f"  {entry['id']}  described, custom code: {entry['says']}")
                lines.append(f"      made by operation {entry['operation']}, in "
                             f"{entry['implementation']} ({entry['source']})")
        if module["level"] != DecisionLevel.DECLARATION_FIRST.value:
            for rule in module["rules"]:
                lines.append(f"  {rule['id']}  enforced, a rule on {rule['table']}: {rule['says']}")
            if module["rules"] and module["level"] == DecisionLevel.SELECTIVE.value:
                lines.append("  (selective: no claim that these rules are the module's whole logic)")
        if not module["decisions"] and not module["rules"]:
            lines.append("  names no business decision")
        if code:
            lines.append("  in code, which the declarations do not show:")
        for place in code:
            entries = f" (described by {', '.join(place['describedBy'])})" if place["describedBy"] else ""
            lines.append(f"    {place['name']}  {place['source']}{entries}")
        if module.get("uses"):
            lines.append(f"  imports from the rest of the app: {', '.join(module['uses'])}")
        for path in module.get("unread", ()):
            lines.append(f"  could not be read: {path}")
    if not view["modules"]:
        lines.append("No module declares a decision set, and the project records no level.")
    if view["problems"]:
        lines.append("Problems:")
        lines.extend(f"  - {problem}" for problem in view["problems"])
    return "\n".join(lines)


def composed_decisions(root: pathlib.Path, app_ref: str) -> dict[str, Any]:
    """The decision part of ``rules-surface.json``, from the composed app (ADR 0234).

    The record holds the sets of the modules the app composes, which is what ``create_app``
    compares it with when the app starts. A project whose factory module is not a file under
    *root* has no app to compose, and its record holds no set. An app that does not compose is
    a record that cannot be written, never one written without its sets.
    """
    from terp.cli._appref import load_app, push_app_root

    module = app_ref.partition(":")[0]
    source = root.joinpath(*module.split("."))
    if not (source.with_suffix(".py").is_file() or (source / "__init__.py").is_file()):
        return {}
    push_app_root(root)
    try:
        specs = load_app(app_ref).state.terp_module_specs
    except (SystemExit, Exception) as exc:
        raise ValueError(
            f"The decision sets cannot be recorded: {app_ref} could not be composed "
            f"({type(exc).__name__}: {exc})"
        ) from exc
    return decision_surface(specs)


def add_decisions_parser(inspect_subcommands) -> None:
    parser = inspect_subcommands.add_parser(
        "decisions",
        help="Each module's level, the business decisions its owner reviews, declared rules "
        "(enforced) and custom code (described), and the functions its files define",
    )
    parser.add_argument("--app", default="app.main:build",
                        help="The app or its factory, module:attribute (default: app.main:build)")
    parser.add_argument("--app-root", default=".", help="The project root (default: .)")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    parser.set_defaults(inspect_handler=run_inspect_decisions)


def add_level_argument(module_parser) -> None:
    """``terp new module --decisions``: the level the scaffolded manifest records."""
    module_parser.add_argument(
        "--decisions",
        choices=[level.value for level in DecisionLevel],
        help=f"The module's decision level (default: the project's {LEVEL_KEY}, else "
        "declaration-first; see 'terp guide business-rules')",
    )


def run_inspect_decisions(args) -> int:
    """Print the view; exit 1 when a module's decisions disagree with what it declares."""
    from terp.cli._appref import load_app, push_app_root
    from terp.core import BootError

    root = pathlib.Path(args.app_root)
    push_app_root(root)
    try:
        view = decisions_view(list(load_app(args.app).state.terp_module_specs), root)
    except BootError as exc:
        view = {"default": None, "modules": [], "problems": list(exc.refusals)}
    except ValueError as exc:
        view = {"default": None, "modules": [], "problems": [str(exc)]}
    emit(json.dumps(view, indent=2) if args.format == "json" else render_decisions(view))
    return 1 if view["problems"] else 0


def run_program(root: pathlib.Path, *argv: str, **options: Any) -> subprocess.CompletedProcess[str]:
    """*argv* run at *root* in a process of its own, its output captured.

    *options* are ``subprocess.run``'s: an environment, a limit, another place for the output.
    """
    return subprocess.run(  # noqa: S603 - no shell, and the callers name the program themselves; root sets only cwd
        argv, cwd=root, text=True, check=False, **{"capture_output": True} | options,
    )


def run_python(root: pathlib.Path, *args: str, **options: Any) -> subprocess.CompletedProcess[str]:
    """This interpreter run on *args* at *root* by :func:`run_program`.

    The app's imports and state never reach the process that asks; ``terp verify`` reads only
    what the child prints or writes.
    """
    return run_program(root, sys.executable, *args, **options)


def inspect_in_fresh_interpreter(root: pathlib.Path, app_ref: str) -> tuple[dict[str, Any] | None, str]:
    """The view of the app at *root*, composed in a process of its own, or what it printed."""
    done = run_python(root, "-P", "-c", "from terp.cli import main; main()",
                      "inspect", "decisions", "--app", app_ref, "--format", "json")
    try:
        return json.loads(done.stdout), ""
    except json.JSONDecodeError:
        return None, (done.stderr or done.stdout).strip()[-4000:]


def verify_decisions(root: pathlib.Path, note_prefix: str, app_ref: str = "app.main:build"):
    """``terp verify --profile full --only decisions``: the view, asked in a fresh interpreter."""
    view, tail = inspect_in_fresh_interpreter(root, app_ref)
    if view is None:
        return 1, f"The app's decision sets could not be inspected:\n{tail}", {}
    if view["problems"]:
        listed = "\n".join(f"  - {problem}" for problem in view["problems"])
        return 1, f"{len(view['problems'])} problem(s) with the app's decision sets:\n{listed}", {}
    unnamed = [m["name"] for m in view["modules"]
               if any(not place["describedBy"] for place in m.get("code", ()))]
    beside = (f". {len(unnamed)} module(s) have code of their own that no decision names "
              f"({', '.join(unnamed)}): terp inspect decisions lists the places" if unnamed else "")
    stated = [m for m in view["modules"] if m["levelFrom"] != "unrecorded"]
    if not stated:
        recorded = (f"pyproject.toml records {view['default']} in {LEVEL_KEY} and the app has no "
                    "module of its own yet" if view["default"] else
                    f"no module declares a decision set and pyproject.toml records no {LEVEL_KEY}")
        return 0, f"{note_prefix}{recorded}, so there is nothing to hold (terp guide business-rules){beside}", {}
    counts = ", ".join(f"{sum(m['level'] == level.value for m in stated)} {level.value}"
                       for level in DecisionLevel)
    named = sum(len(m["decisions"]) for m in stated)
    return 0, (f"{len(stated)} module(s) state their level ({counts}), and the {named} decision(s) "
               f"they name match the rules their tables declare{beside}"), {}


__all__ = [
    "add_decisions_parser",
    "add_level_argument",
    "app_module_folders",
    "composed_decisions",
    "decisions_view",
    "inspect_in_fresh_interpreter",
    "project_level",
    "render_decisions",
    "run_inspect_decisions",
    "run_program",
    "run_python",
    "verify_decisions",
]
