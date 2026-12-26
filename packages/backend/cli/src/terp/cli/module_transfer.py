"""Plan a source copy between two reviewed applications, using their unit graph."""

from __future__ import annotations

import ast
import hashlib
import json
import re
from pathlib import Path

from terp.cli._output import emit
from terp.cli.module_compatibility import compatibility, requirements
from terp.cli.module_files import apply_files, describe_failure
from terp.cli.module_source import (
    _factory,
    check_owned_paths,
    check_test_owners,
    require_mounts,
    spec_wiring,
)
from terp.cli.routes import _run_npm
from terp.cli.scaffold_authority import registration
from terp.cli.unit_commands import imports, inspect_module, manifest
from terp.cli.units import read_document, resolve, validate


def add_transfer_parsers(actions):
    export = actions.add_parser(
        "export", help="Copy a module into a new source directory"
    )
    export.add_argument("name")
    export.add_argument("directory", type=Path)
    install = actions.add_parser(
        "add", help="Copy reviewed module source into this application"
    )
    install.add_argument("directory", type=Path)
    for parser in (export, install):
        parser.add_argument("--root", type=Path, default=Path("."))
        parser.add_argument(
            "--apply", action="store_true", help="Write the reviewed changes"
        )


def _json(data):
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()


def _path(root, key):
    """Reject alternate spellings and links in both the payload and destination."""
    parts = key.split("/")
    if any(not p or p.startswith(".") or "\\" in p or ":" in p for p in parts):
        raise ValueError(f"Unsafe path {key!r}")
    path = root
    for part in parts:
        path = path / part
        if path.is_symlink():
            raise ValueError(f"Cannot copy through symbolic link {path}")
    return path


def _allowed(key, package, name):
    return (
        key == f"control_plane/modules/{name}.py"
        or key.startswith(
            (
                f"{package}/modules/{name}/",
                f"frontend/src/modules/{name}/",
                f"tests/{name}/",
                f"{package}/tests/{name}/",
            )
        )
        or re.fullmatch(rf"(?:{package}/)?tests/test_{name}(?:_\w+)?\.py", key)
    )


def _payload(directory, package, name, keys):
    result = {}
    for key in keys:
        path = _path(directory, key)
        if not _allowed(key, package, name):
            raise ValueError(f"File outside {name!r}: {key}")
        result[key] = path.read_bytes()
    for required in (
        f"{package}/modules/{name}/module.py",
        f"control_plane/modules/{name}.py",
    ):
        if required not in result:
            raise ValueError(f"Missing source file {required}")
    return result


def _hashes(files):
    return {
        key: hashlib.sha256(data).hexdigest() for key, data in sorted(files.items())
    }


def _locales(root, name):
    path = _path(root, "frontend/i18n.json")
    if not path.is_file():
        raise ValueError("A frontend transfer needs frontend/i18n.json")
    catalog = read_document(path)
    locales = catalog["locales"]
    return {
        "sourceLocale": catalog["sourceLocale"],
        "locales": {
            lang: {
                "messages": {
                    k: v
                    for k, v in entry.get("messages", {}).items()
                    if k.startswith(name + ".")
                },
                "allowIdentical": [
                    k
                    for k in entry.get("allowIdentical", [])
                    if k.startswith(name + ".")
                ],
            }
            for lang, entry in locales.items()
        },
    }


def _shared_fixtures(root, package, report):
    """Report direct uses of shared pytest fixtures without copying app-wide setup."""
    fixtures = set()
    for prefix in ("", package + "/"):
        setup = _path(root, prefix + "tests/conftest.py")
        if setup.is_file():
            fixtures.update(
                node.name
                for node in ast.parse(setup.read_bytes()).body
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            )
    return sorted(
        fixtures.intersection(
            arg.arg
            for key in report["tests"]
            if key.endswith(".py")
            for test in ast.walk(ast.parse(_path(root, key).read_bytes()))
            if isinstance(test, (ast.FunctionDef, ast.AsyncFunctionDef))
            and test.name.startswith("test_")
            for arg in (*test.args.args, *test.args.kwonlyargs)
        )
    )


def export_plan(root, directory, name):
    from terp.cli.schema import project_package

    if directory.exists() or directory.is_symlink():
        raise ValueError(f"Choose a new directory for the export: {directory}")
    report = inspect_module(root, name)
    unit = manifest(root, report)
    package = project_package(root)
    keys = [
        path
        for field in ("backend", "authority", "frontend", "tests")
        for path in report[field]
    ]
    check_owned_paths(root, package, name, keys)
    data = _payload(root, package, name, keys)
    versions = compatibility(
        root, _path(root, "pyproject.toml"), bool(report["frontend"])
    )
    meta = {
        "package": package,
        "compatibility": versions,
        "files": _hashes(data),
        "manifest": hashlib.sha256(_json(dict(sorted(unit.items())))).hexdigest(),
        "locales": _locales(root, name) if report["frontend"] else {},
        "review": {
            "compatibility": versions,
            # A client hook can be optional. Flag its source for review without
            # forcing a backend-only installation to mount a channel.
            "realtimeClients": sorted(
                key
                for key in report["frontend"]
                if key.endswith((".ts", ".tsx")) and b"useRealtimeChannel" in data[key]
            ),
            "sharedFixtures": _shared_fixtures(root, package, report),
            "wiring": sorted(
                spec_wiring(package, name)
                | set(_wiring(data[f"{package}/modules/{name}/module.py"]))
            ),
            "edges": report["edges"],
            "budgets": report["budgets"],
            "regenerate": report["regenerate"],
            "access": report["authz"],
        },
    }
    _verify_source(root, package, unit, data)
    data["unit.json"] = _json(dict(sorted(unit.items())))
    data["transfer.json"] = _json(meta)
    return data, meta["review"]


def _wiring(source):
    """Report app decisions the installer must not make on the app's behalf."""
    keys = set()
    for node in ast.walk(ast.parse(source)):
        if (
            not isinstance(node, ast.Call)
            or ast.unparse(node.func).split(".")[-1] != "ModuleSpec"
        ):
            continue
        fields = {keyword.arg: keyword.value for keyword in node.keywords}
        if "permissions" in fields and ast.unparse(fields["permissions"]) not in (
            "()",
            "[]",
        ):
            keys.add("permission_enforcer")
        if "emits" in fields and ast.unparse(fields["emits"]) not in ("()", "[]"):
            keys.add("event_dispatcher")
        access = fields.get("access")
        if isinstance(access, ast.Call) and (
            len(access.args) > 1
            and ast.unparse(access.args[1]) != "False"
            or any(
                k.arg == "assignable" and ast.unparse(k.value) != "False"
                for k in access.keywords
            )
        ):
            keys.add("module_rank_resolver")
    return sorted(keys)


def _mount(text, package, name, wiring):
    """Only update the template's explicit modules list."""
    key = name + "_module"
    tree = ast.parse(text)
    slots = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and ast.unparse(node.targets[0]) == "modules"
    ]
    if (
        len(slots) != 1
        or not isinstance(slots[0].value, ast.List)
        or any(
            (isinstance(ref, ast.Name) and ref.id == key)
            or (isinstance(ref, ast.alias) and (ref.asname or ref.name) == key)
            or (isinstance(ref, ast.arg) and ref.arg == key)
            or (
                isinstance(ref, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                and ref.name == key
            )
            for ref in ast.walk(tree)
        )
    ):
        raise ValueError(
            f"Cannot mount {name!r} safely. Expected one explicit modules list."
        )
    node = slots[0]
    items = node.value
    if not all(isinstance(item, ast.Name) for item in items.elts):
        raise ValueError("Review computed modules list manually")
    call = _factory(tree, node)
    disabled = {"None", "False"}
    for assignment in ast.walk(tree):
        if (
            isinstance(assignment, (ast.Assign, ast.AnnAssign))
            and isinstance(assignment.value, ast.Constant)
            and assignment.value.value in (None, False)
        ):
            targets = (
                assignment.targets
                if isinstance(assignment, ast.Assign)
                else [assignment.target]
            )
            disabled.update(
                target.id for target in targets if isinstance(target, ast.Name)
            )
    supplied = {kw.arg for kw in call.keywords if ast.unparse(kw.value) not in disabled}
    missing = set(wiring) - supplied
    if missing:
        raise ValueError(
            f"Wire create_app for {name!r} before adding it: {', '.join(sorted(missing))}"
        )
    lines = text.splitlines(keepends=True)
    index = items.lineno - 1
    row = lines[index].encode()
    pos = items.col_offset + 1
    lines[index] = (row[:pos] + (key + ", ").encode() + row[pos:]).decode()
    lines.insert(
        node.lineno - 1,
        " " * node.col_offset
        + f"from {package}.modules.{name}.module import module as {key}\n",
    )
    result = "".join(lines)
    ast.parse(result)
    return result.encode()


def _merge_locales(root, name, incoming):
    obj = read_document(_path(root, "frontend/i18n.json"))
    if obj["sourceLocale"] != incoming["sourceLocale"]:
        raise ValueError(
            "Review different source locales before installing translations"
        )
    if set(obj["locales"]) != set(incoming["locales"]):
        raise ValueError("Review missing translations for different locale sets")
    for lang, values in incoming["locales"].items():
        locale = obj["locales"][lang]
        for key in [*values["messages"], *values["allowIdentical"]]:
            if not key.startswith(name + ".") or key in locale.get("messages", {}):
                raise ValueError(f"Cannot add translation {key!r} for {name!r}")
        if values["messages"]:
            locale.setdefault("messages", {}).update(values["messages"])
        if values["allowIdentical"]:
            locale.setdefault("allowIdentical", []).extend(values["allowIdentical"])
    return _json(obj)


def _installed(root, package):
    """Read the trusted destination only. Never load the incoming Python files."""
    path = _path(root, "pyproject.toml")
    for name, _ in requirements(path):
        if name.startswith("terp-cap-"):
            yield dict(
                schemaVersion=1,
                kind="capability",
                name=name.removeprefix("terp-cap-").replace("-", "_"),
            )
    for source in sorted((root / package / "modules").glob("*/module.py")):
        yield manifest(root, inspect_module(root, source.parent.name))


def _verify_source(directory, package, unit, data):
    """Cross-check the source inventory against its declared table ownership."""
    from terp.arch.rules.migrations import _declared_tablenames
    from terp.arch.rules.module_names import check_module_names_match
    from terp.cli.footprint_files import _files

    name = unit["name"]
    folder = directory / package / "modules" / name
    dependencies = set(imports(directory / key for key in data))
    missing = dependencies - set(unit.get("requires", ()))
    if missing:
        raise ValueError(f"Undeclared capability imports: {sorted(missing)}")
    if any(
        unit.get("requiredKinds", {}).get(cap) != "capability" for cap in dependencies
    ):
        raise ValueError("Missing capability kinds. Re-export this module.")
    if set(_files(directory, folder)) - data.keys():
        raise ValueError("Unlisted source in the exported module")
    errors = check_module_names_match(directory / package)
    if errors:
        raise ValueError(errors[0].message)
    tables = sorted(table for table, _, _ in _declared_tablenames(folder))
    if tables != sorted(unit.get("tables", ())):
        raise ValueError(f"Table inventory disagrees with {name!r}'s manifest")


def _check_routes(root, directory, name, data):
    """Use the receiving app's TypeScript parser. Only read incoming source."""
    manifests = [
        f"frontend/src/modules/{name}/module.{ext}"
        for ext in ("tsx", "ts")
        if f"frontend/src/modules/{name}/module.{ext}" in data
    ]
    if len(manifests) != 1:
        raise ValueError(f"Expected one frontend manifest for {name!r}")
    config = read_document(_path(root, "frontend/package.json"))
    if config.get("scripts", {}).get("routes") not in ("terp-routes", "terp-routes --require-params"):
        raise ValueError(
            "Review custom frontend routes manually. Expected terp-routes."
        )
    status, output = _run_npm(
        [
            "npm",
            "--prefix",
            "frontend",
            "--ignore-scripts",
            "run",
            "routes",
            "--",
            "--check-add",
            str(directory / manifests[0]),
        ],
        cwd=root,
    )
    if status:
        raise ValueError("Frontend route check failed. " + output.strip())


def add_plan(root, directory):
    from terp.cli.schema import project_package

    if directory.is_symlink():
        raise ValueError("Use a source directory without symbolic links")
    unit = validate(read_document(_path(directory, "unit.json")))
    name = unit["name"]
    meta = read_document(_path(directory, "transfer.json"))
    package = project_package(root)
    if unit["kind"] != "module" or meta["package"] != package:
        raise ValueError(f"Expected a module for package {package!r}")
    for folder in (
        f"{package}/modules/{name}",
        f"frontend/src/modules/{name}",
        f"tests/{name}",
    ):
        if _path(root, folder).exists():
            raise ValueError(f"Module path already exists: {folder}")
    if not isinstance(meta["files"], dict) or not isinstance(meta["locales"], dict):
        raise ValueError("Invalid transfer inventory")
    data = _payload(directory, package, name, meta["files"])
    if any(key.startswith("frontend/") for key in data) != bool(meta["locales"]):
        raise ValueError("Translation inventory disagrees with frontend sources")
    if (
        _hashes(data) != meta["files"]
        or hashlib.sha256(_json(dict(sorted(unit.items())))).hexdigest()
        != meta["manifest"]
    ):
        raise ValueError("Source changed since export. Review and export again.")
    for key in data:
        if _path(root, key).exists():
            raise ValueError(f"Refusing to overwrite {key}")
    _verify_source(directory, package, unit, data)
    if not isinstance(meta.get("compatibility"), dict):
        raise ValueError(
            "Missing transfer compatibility. Re-export with the current CLI."
        )
    versions = compatibility(
        root,
        _path(root, "pyproject.toml"),
        bool(meta["locales"]),
        expected=meta["compatibility"],
    )
    check_test_owners(root, package, name, data)
    installed = list(_installed(root, package))
    registry = "control_plane/app_modules.py"
    main = f"{package}/main.py"
    data[registry] = registration(
        _path(root, registry).read_text(encoding="utf-8"), name
    ).encode()
    wiring = set(meta["review"]["wiring"]) | set(
        _wiring(data[f"{package}/modules/{name}/module.py"])
    )
    source = _path(root, main).read_text(encoding="utf-8")
    data[main] = _mount(source, package, name, wiring)
    require_mounts(root, package, source, meta["review"], unit, installed)
    result = resolve([*installed, unit])
    if meta["locales"]:
        data["frontend/i18n.json"] = _merge_locales(root, name, meta["locales"])
        _check_routes(root, directory, name, data)
    return data, {**meta["review"], "compatibility": versions, "order": result["order"]}


def _write(root, data):
    paths = {_path(root, key): content for key, content in data.items()}
    shared = {
        root / key
        for key in data
        if key in ("control_plane/app_modules.py", "frontend/i18n.json")
        or re.fullmatch(r"\w+/main\.py", key)
    }
    apply_files(root, paths, shared=shared)


def transfer(args):
    try:
        root = args.root.resolve()
        directory = args.directory.absolute()
        if args.action == "export":
            data, review = export_plan(root, directory, args.name)
            target = directory
        else:
            data, review = add_plan(root, directory)
            target = root
        emit(
            json.dumps(
                {
                    "action": args.action,
                    "apply": args.apply,
                    "files": sorted(data),
                    "review": review,
                },
                indent=2,
            )
        )
        if args.apply:
            _write(target, data)
    except (OSError, ValueError, KeyError, TypeError, SyntaxError) as error:
        raise SystemExit(
            f"Cannot {args.action} module: {describe_failure(error)}"
        ) from None
