"""Source locations that the runtime catalogs and the schema graph don't retain.

Read the composition root as source. Importing it can start a migration check.
Resolve imports against the already loaded manifests and catalogs, including in
files outside the modules that the app imports only when it starts.
"""

from __future__ import annotations

import ast
import inspect
import sys
from collections import defaultdict
from functools import partial
from pathlib import Path

from terp.arch._ast import iter_python_files, parse
from terp.cli.footprint_bindings import (
    _Subscription,
    _source_calls,
    _subscription_event,
)
from terp.cli.footprint_mounts import _mount_entries
from terp.core import JobDefinition, ModuleSpec


class Sources:
    def __init__(self, root: Path, package: str, owners: dict[str, str]):
        self.root = root
        self.package = package
        self.owners = owners  # migration directory -> ModuleSpec.name
        self.locations = {}
        self.call_locations = {}
        self.alias_locations = {}
        self.literals = {}
        self.fields = {}
        self.mounts = {}
        self.subscriptions = set()
        self._subscription_sites = set()
        self._unresolved_subscriptions = {}
        self.enqueues = set()
        self.columns = {}
        paths = [
            path
            for folder in (root / package, root / "control_plane")
            for path in iter_python_files(folder)
        ]
        # A loaded catalog can export a bound decorator into startup code.
        # Index its identity first, independent of file order. Do not import
        # startup modules or assume anything about a decorator's closure.
        self._decorators = {}
        for path in paths:
            dotted = ".".join(path.relative_to(root).with_suffix("").parts)
            module = sys.modules.get(dotted.removesuffix(".__init__"))
            if module:
                for _ in _source_calls(
                    parse(path).body,
                    dotted.rpartition(".")[0],
                    vars(module),
                    {},
                    module_scope=True,
                    decorators=self._decorators,
                ):
                    pass
        for path in paths:
            self._read(path)
        # A capability can be the other end of a dependency. Give a portable
        # package path even when installed into a machine-specific virtualenv.
        for dotted, module in list(sys.modules.items()):
            if dotted.startswith("terp.capabilities.") and isinstance(
                getattr(module, "module", None), ModuleSpec
            ):
                self._manifest(
                    parse(Path(module.__file__)),
                    dotted.replace(".", "/") + ".py",
                    module.__spec__.parent,
                    vars(module),
                )
        registry = sys.modules.get("terp.capabilities.eventbus")
        if registry:
            unmatched = defaultdict(list)
            for name, handlers in registry.registered_handlers().items():
                for handler in handlers:
                    identity = id(handler)
                    if (name, identity) in self._subscription_sites:
                        continue
                    location = self.handler(handler)
                    if (name, location) not in self._subscription_sites:
                        unmatched[identity, location].append(name)
            for (identity, location), entries in unmatched.items():
                unresolved = self._unresolved_subscriptions
                candidates = unresolved.get(identity, set()) | unresolved.get(
                    location, set()
                )
                for name in entries:
                    owner, source = location
                    if len(entries) == len(candidates) == 1:
                        ((owner, source),) = candidates
                    self.subscriptions.add((name, owner, source))

    def _manifest(self, tree, file, package, namespace):
        for node, _, values, _, _ in _source_calls(
            tree.body, package, namespace, {}, module_scope=True
        ):
            if isinstance(node, ast.Call) and values[node.func] is ModuleSpec:
                fields = {kw.arg: kw for kw in node.keywords}
                name = fields.get("name")
                expr = name.value if name else next(iter(node.args), None)
                value = values.get(expr)
                if isinstance(value, str):
                    self.fields[value] = {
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
        package = dotted.rpartition(".")[0]
        owner = self.owner(relative)
        if path.name == "module.py":
            self._manifest(tree, file, package, namespace)
        assigned_calls = {}
        for node in tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = (
                    node.targets if isinstance(node, ast.Assign) else [node.target]
                )
                for target in targets:
                    if isinstance(target, ast.Name) and target.id in namespace:
                        obj = namespace[target.id]
                        source = f"{file}:{node.lineno}"
                        if isinstance(node.value, ast.Call):
                            assigned_calls.setdefault(node.value, []).append(
                                (obj, source)
                            )
                        else:
                            self.alias_locations.setdefault(id(obj), source)
            if isinstance(node, ast.ClassDef):
                model = namespace.get(node.name)
                table = (
                    vars(model).get("__table__") if isinstance(model, type) else None
                )
                if table is None:
                    continue
                for item in node.body:
                    if isinstance(item, ast.AnnAssign) and isinstance(
                        item.target, ast.Name
                    ):
                        self.columns[owner, table.name, item.target.id] = (
                            f"{file}:{item.lineno}"
                        )
                self.columns[owner, table.name, None] = f"{file}:{node.lineno}"

        if relative == Path(self.package, "main.py"):
            for line, ref in _mount_entries(tree, package):
                self.mounts.setdefault(ref.name, set()).add(f"{file}:{line}")

        decorator_starts = {
            decorator: f"{file}:{node.decorator_list[0].lineno}"
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            for decorator in node.decorator_list
        }
        for node, func, values, _, _ in _source_calls(
            tree.body,
            package,
            namespace,
            {},
            module_scope=True,
            decorators=self._decorators,
        ):
            source = f"{file}:{node.lineno}"
            if not isinstance(node, ast.Call):
                event = values[node].event
                self.subscriptions.add((event.name, owner, source))
                self._subscription_sites.add(
                    (event.name, (owner, decorator_starts[node]))
                )
                continue
            kwargs = {kw.arg: kw.value for kw in node.keywords}
            arg = next(iter(node.args), None)
            key = kwargs.get("name", kwargs.get("id", arg))
            key_value = values.get(key)
            for obj, assignment_source in assigned_calls.get(node, ()):
                if isinstance(key_value, str) and func in {
                    "Permission",
                    "OperationDefinition",
                    "EventDefinition",
                    "JobDefinition",
                    "ScheduleDefinition",
                }:
                    # The target can now refer to a different declaration.
                    if func != type(obj).__name__ or key_value != getattr(
                        obj, "id" if func == "OperationDefinition" else "name", None
                    ):
                        continue
                    self.locations[id(obj)] = assignment_source
                else:
                    self.call_locations[id(obj)] = assignment_source
            handler_expr = kwargs.get("handler", arg)
            bound = values[node.func] if handler_expr is not None else None
            if func == "subscribe" or isinstance(bound, _Subscription):
                if isinstance(bound, _Subscription):
                    event = bound.event
                elif node in decorator_starts:
                    event = _subscription_event(node, values)
                    handler_expr = None
                else:
                    # Merely creating a decorator does not register a handler.
                    continue
                if event is not None:
                    self.subscriptions.add((event.name, owner, source))
                    start = decorator_starts.get(node, source)
                    self._subscription_sites.add((event.name, (owner, start)))
                if loaded and handler_expr is not None:
                    handler = values[handler_expr]
                    if isinstance(handler_expr, ast.Lambda):
                        handler_key = (owner, f"{file}:{handler_expr.lineno}")
                    elif isinstance(handler, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        start = next(iter(handler.decorator_list), handler).lineno
                        handler_key = (owner, f"{file}:{start}")
                    elif callable(handler):
                        handler_key = id(handler)
                    else:
                        continue
                    if event is not None:
                        self._subscription_sites.add((event.name, handler_key))
                    else:
                        self._unresolved_subscriptions.setdefault(
                            handler_key, set()
                        ).add((owner, source))
            elif func == "enqueue":
                job = values.get(kwargs.get("job"))
                if isinstance(job, JobDefinition):
                    self.enqueues.add((job.name, owner, source))
            elif isinstance(key_value, str):
                # Declarations can also be constructed inline inside a catalog.
                self.literals[func, key_value] = source

    def owner(self, path: Path) -> str | None:
        if len(path.parts) >= 3 and path.parts[:2] == (self.package, "modules"):
            return self.owners.get(path.parts[2])
        return None

    def handler(self, fn):
        while isinstance(fn, partial):
            fn = fn.func
        # A callable instance is also a valid job handler. Native callables
        # can lack source, in which case the catalog still locates the job.
        if not inspect.isroutine(fn):
            fn = type(fn).__call__
        fn = inspect.unwrap(fn)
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
            self.locations.get(id(obj))
            or self.literals.get((type(obj).__name__, name))
            or self.call_locations.get(id(obj))
            or self.alias_locations.get(id(obj))
        )

    def field(self, module, key="spec"):
        fields = self.fields.get(module, {})
        return fields.get(key) or fields.get("spec")
