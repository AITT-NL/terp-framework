"""Source locations that the runtime catalogs and the schema graph don't retain.

Read the composition root as source. Importing it can start a migration check.
Resolve imports against the already loaded manifests and catalogs, including in
files outside the modules that the app imports only when it starts.
"""

from __future__ import annotations

import ast
import importlib.util
import inspect
import sys
from pathlib import Path
from types import ModuleType

from terp.arch._ast import base_name, iter_python_files, parse
from terp.core import EventDefinition, JobDefinition, ModuleSpec


def _bindings(tree, package):
    """Expand local aliases without importing a handler or evaluating its arguments."""
    names = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = importlib.util.resolve_name(
                "." * node.level + (node.module or ""), package
            )
            for alias in node.names:
                names[alias.asname or alias.name] = f"{module}.{alias.name}"
        elif isinstance(node, ast.Import):
            for alias in node.names:
                names[alias.asname or alias.name.split(".")[0]] = (
                    alias.name if alias.asname else alias.name.split(".")[0]
                )
    return names


def _resolve(expr, bindings, namespace):
    """A reference to a constant in a loaded module, never a call or property."""
    if isinstance(expr, ast.Attribute):
        parent = _resolve(expr.value, bindings, namespace)
        return vars(parent).get(expr.attr) if isinstance(parent, ModuleType) else None
    if isinstance(expr, ast.Name):
        if expr.id in namespace:
            return namespace[expr.id]
        path = bindings.get(expr.id, "")
        module, _, name = path.rpartition(".")
        return sys.modules.get(path) or getattr(
            sys.modules.get(module), "__dict__", {}
        ).get(name)
    return None


class Sources:
    def __init__(self, root: Path, package: str, owners: dict[str, str]):
        self.root = root
        self.package = package
        self.owners = owners  # migration directory -> ModuleSpec.name
        self.locations = {}
        self.literals = {}
        self.fields = {}
        self.mounts = {}
        self.subscriptions = set()
        self.enqueues = set()
        self.columns = {}
        for folder in (root / package, root / "control_plane"):
            for path in iter_python_files(folder):
                self._read(path)
        # A capability can be the other end of a dependency. Give a portable
        # package path even when installed into a machine-specific virtualenv.
        for dotted, module in list(sys.modules.items()):
            if dotted.startswith("terp.capabilities.") and isinstance(
                getattr(module, "module", None), ModuleSpec
            ):
                self._manifest(
                    parse(Path(module.__file__)), dotted.replace(".", "/") + ".py"
                )
        registry = sys.modules.get("terp.capabilities.eventbus")
        if registry:
            for name, handlers in registry.registered_handlers().items():
                for handler in handlers:
                    owner, source = self.handler(handler)
                    self.subscriptions.add((name, owner, source))

    def _manifest(self, tree, file):
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and base_name(node.func) == "ModuleSpec":
                fields = {kw.arg: kw for kw in node.keywords}
                name = fields.get("name")
                value = name.value if name else next(iter(node.args), None)
                if isinstance(value, ast.Constant):
                    self.fields[value.value] = {
                        "spec": f"{file}:{node.lineno}",
                        **{key: f"{file}:{kw.lineno}" for key, kw in fields.items()},
                    }

    def _read(self, path):
        relative = path.relative_to(self.root)
        file = relative.as_posix()
        dotted = ".".join(relative.with_suffix("").parts)
        loaded = sys.modules.get(dotted.removesuffix(".__init__"))
        namespace = vars(loaded) if loaded else {}
        tree = parse(path)
        bindings = _bindings(tree, dotted.rpartition(".")[0])
        owner = self.owner(relative)
        if path.name == "module.py":
            self._manifest(tree, file)
        for node in tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = (
                    node.targets if isinstance(node, ast.Assign) else [node.target]
                )
                for target in targets:
                    if isinstance(target, ast.Name) and target.id in namespace:
                        obj = namespace[target.id]
                        if isinstance(node.value, ast.Call):
                            self.locations[id(obj)] = f"{file}:{node.lineno}"
                        else:
                            self.locations.setdefault(id(obj), f"{file}:{node.lineno}")
            if isinstance(node, ast.ClassDef):
                for item in node.body:
                    if isinstance(item, ast.AnnAssign) and isinstance(
                        item.target, ast.Name
                    ):
                        self.columns[owner, node.name, item.target.id] = (
                            f"{file}:{item.lineno}"
                        )
                self.columns[owner, node.name, None] = f"{file}:{node.lineno}"

        for node in ast.walk(tree):
            if (
                relative == Path(self.package, "main.py")
                and isinstance(node, (ast.Name, ast.Attribute))
                and isinstance(node.ctx, ast.Load)
            ):
                ref = _resolve(node, bindings, namespace)
                if isinstance(ref, ModuleSpec):
                    self.mounts.setdefault(ref.name, set()).add(f"{file}:{node.lineno}")
            if not isinstance(node, ast.Call):
                continue
            func = base_name(node.func)
            if isinstance(node.func, ast.Name) and func in bindings:
                func = bindings[func].split(".")[-1]
            kwargs = {kw.arg: kw.value for kw in node.keywords}
            arg = next(iter(node.args), None)
            source = f"{file}:{node.lineno}"
            if func == "subscribe":
                event = _resolve(kwargs.get("event", arg), bindings, namespace)
                if isinstance(event, EventDefinition):
                    self.subscriptions.add((event.name, owner, source))
            elif func == "enqueue":
                job = _resolve(kwargs.get("job"), bindings, namespace)
                if isinstance(job, JobDefinition):
                    self.enqueues.add((job.name, owner, source))
            elif isinstance(
                key := kwargs.get("name", kwargs.get("id", arg)), ast.Constant
            ):
                # Declarations can also be constructed inline inside a catalog.
                self.literals[func, key.value] = source

    def owner(self, path: Path) -> str | None:
        if len(path.parts) >= 3 and path.parts[:2] == (self.package, "modules"):
            return self.owners.get(path.parts[2])
        return None

    def handler(self, fn):
        # A callable instance is also a valid job handler. Native callables
        # can lack source, in which case the catalog still locates the job.
        if not inspect.isroutine(fn):
            fn = type(fn).__call__
        if not hasattr(fn, "__code__"):
            return None, None
        path = Path(inspect.getfile(fn)).resolve()
        relative = (
            path.relative_to(self.root)
            if path.is_relative_to(self.root)
            else Path(*fn.__module__.split(".")).with_suffix(".py")
        )
        line = inspect.getsourcelines(fn)[1]
        return self.owner(relative), f"{relative.as_posix()}:{line}"

    def declaration(self, obj, name):
        return obj and (
            self.locations.get(id(obj)) or self.literals.get((type(obj).__name__, name))
        )

    def field(self, module, key="spec"):
        fields = self.fields.get(module, {})
        return fields.get(key) or fields.get("spec")
