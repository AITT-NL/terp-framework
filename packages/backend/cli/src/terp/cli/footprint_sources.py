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
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from terp.arch._ast import base_name, iter_python_files, parse
from terp.cli.footprint_bindings import _bindings, _call_name, _resolve, _source_calls
from terp.core import EventDefinition, JobDefinition, ModuleSpec, create_app


@dataclass(frozen=True)
class _Mount:
    line: int
    spec: ModuleSpec


_UNKNOWN_SPREAD = object()


def _mount_value(expr, assigned, resolve, values):
    if isinstance(expr, ast.NamedExpr):
        return values[expr.value]
    if isinstance(expr, ast.Name) and expr.id in assigned:
        return assigned[expr.id]
    if isinstance(expr, (ast.List, ast.Tuple)):
        sequence = list if isinstance(expr, ast.List) else tuple
        return sequence(_mount_arguments(expr.elts, values.get))
    if (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Name)
        and expr.func.id in {"list", "tuple"}
        and expr.func.id not in assigned
        and len(expr.args) == 1
        and not expr.keywords
    ):
        entries = next(_mount_arguments(expr.args, values.get), None)
        if isinstance(entries, (list, tuple)):
            return list(entries) if expr.func.id == "list" else tuple(entries)
        return None
    ref = resolve(expr)
    return ref if isinstance(ref, ModuleSpec) or ref is create_app else None


def _mount_arguments(expressions, value_of):
    for expr in expressions:
        if isinstance(expr, ast.Starred):
            entries = value_of(expr.value)
            if isinstance(entries, (list, tuple)):
                yield from entries
            else:
                yield _UNKNOWN_SPREAD
        else:
            value = value_of(expr)
            yield _Mount(expr.lineno, value) if isinstance(value, ModuleSpec) else value


def _module_entries(entries):
    if isinstance(entries, (list, tuple)):
        for entry in entries:
            if isinstance(entry, _Mount):
                yield entry.line, entry.spec


def _mount_entries(tree, package):
    """Follow literal module sequences and their local aliases into create_app."""
    function_nodes = (ast.FunctionDef, ast.AsyncFunctionDef)
    called = set()
    module_values = {}
    module_imports = {}
    factory_scopes = {}

    def visit_factory(factory, active, call=None, argument_value=None):
        params = factory.args
        positional = [*params.posonlyargs, *params.args]
        keyword_names = {param.arg for param in (*params.args, *params.kwonlyargs)}
        # Unresolved parameters still shadow names in the composition root.
        arguments = dict.fromkeys(
            param.arg
            for param in (*positional, *params.kwonlyargs, params.vararg, params.kwarg)
            if param is not None
        )
        defaults, enclosing_values, enclosing_imports = factory_scopes[factory]
        arguments.update(defaults)
        if call is not None:
            # Unpacked arguments can supply values that would otherwise use defaults.
            if any(keyword.arg is None for keyword in call.keywords):
                arguments.update(dict.fromkeys(keyword_names))
            index = 0
            rest = []
            for expr in call.args:
                if isinstance(expr, ast.Starred):
                    values = _mount_arguments((expr,), argument_value)
                else:
                    value = argument_value(expr)
                    if index < len(positional):
                        arguments[positional[index].arg] = value
                        index += 1
                        continue
                    values = (_Mount(expr.lineno, value) if isinstance(value, ModuleSpec) else value,)
                for value in values:
                    if index == len(positional):
                        rest.append(value)
                    elif value is _UNKNOWN_SPREAD:
                        break
                    else:
                        arguments[positional[index].arg] = value
                        index += 1
                else:
                    continue
                # An unknown spread may fill any remaining fixed parameter.
                arguments.update(dict.fromkeys(p.arg for p in positional[index:]))
                break
            if params.vararg is not None:
                arguments[params.vararg.arg] = tuple(rest)
            for keyword in call.keywords:
                if keyword.arg in keyword_names:
                    arguments[keyword.arg] = argument_value(keyword.value)
        assigned = enclosing_values | arguments
        imports = enclosing_imports.copy()
        for statement in factory.body:
            yield from visit(statement, assigned, imports, (*active, factory))

    # Preserve evaluation order. Re-reading siblings after traversing the
    # whole list would use a later rebinding for every reference in it.
    evaluated = {}

    def visit(node, assigned, imports, active=()):
        yield from scan(node, assigned, imports, active)
        if isinstance(node, ast.expr):
            evaluated[node] = _mount_value(
                node, assigned, lambda ref: _resolve(ref, imports, assigned), evaluated
            )

    def scan(node, assigned, imports, active):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            imported = _bindings(node, package)
            imports.update(imported)
            for name in imported:
                assigned.pop(name, None)
            return

        def resolve(expr):
            return _resolve(expr, imports, assigned)

        if isinstance(node, function_nodes):
            for child in ast.iter_child_nodes(node):
                if child not in node.body:
                    yield from visit(child, assigned, imports, active)
            params = node.args
            positional = [*params.posonlyargs, *params.args]
            first_default = len(positional) - len(params.defaults)
            defaults = [
                *zip(positional[first_default:], params.defaults, strict=True),
                *zip(params.kwonlyargs, params.kw_defaults, strict=True),
            ]
            # Defaults use definition-time bindings. Closures use bindings at the call.
            values = {
                param.arg: evaluated[expr]
                for param, expr in defaults
                if expr is not None
            }
            factory_scopes[node] = (values, assigned, imports)
            assigned[node.name] = node
            return

        if isinstance(node, ast.ClassDef):
            for child in ast.iter_child_nodes(node):
                if child not in node.body:
                    yield from visit(child, assigned, imports, active)
            class_values, class_imports = assigned.copy(), imports.copy()
            for statement in node.body:
                yield from visit(statement, class_values, class_imports, active)
            assigned[node.name] = None
            return

        if isinstance(node, ast.Call):
            yield from visit(node.func, assigned, imports, active)
            function = resolve(node.func)
            # Later arguments may rebind the callable or names used by earlier arguments.
            values = {}
            for argument in (*node.args, *(kw.value for kw in node.keywords)):
                expr = argument.value if isinstance(argument, ast.Starred) else argument
                yield from visit(expr, assigned, imports, active)
                values[expr] = evaluated[expr]
            if isinstance(function, function_nodes):
                called.add(function)
                if function not in active:
                    yield from visit_factory(function, active, node, values.get)
            elif function is create_app:
                keyword = next(
                    (kw.value for kw in node.keywords if kw.arg in {"modules", "specs"}),
                    None,
                )
                if keyword is None:
                    modules = next(_mount_arguments(node.args, values.get), None)
                else:
                    modules = values[keyword]
                yield from _module_entries(modules)
            return

        for child in ast.iter_child_nodes(node):
            yield from visit(child, assigned, imports, active)
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            value = evaluated.get(node.value)
            for target in targets:
                for name in ast.walk(target):
                    if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store):
                        assigned[name.id] = value if name is target else None
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            current = evaluated[node.target]
            added = evaluated.get(node.value)
            if isinstance(node.op, ast.Add) and isinstance(current, list):
                if isinstance(added, (list, tuple)):
                    current.extend(added)
            elif isinstance(node.op, ast.Add) and isinstance(current, tuple) and isinstance(added, tuple):
                assigned[node.target.id] = current + added
            else:
                assigned[node.target.id] = None

    for statement in tree.body:
        yield from visit(statement, module_values, module_imports)
    # An external entry point can call a factory still bound after module loading.
    for factory in module_values.values():
        if isinstance(factory, function_nodes) and factory not in called:
            called.add(factory)
            yield from visit_factory(factory, ())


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
                candidates = unresolved.get(identity, set()) | unresolved.get(location, set())
                for name in entries:
                    owner, source = location
                    if len(entries) == len(candidates) == 1:
                        ((owner, source),) = candidates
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
        package = dotted.rpartition(".")[0]
        owner = self.owner(relative)
        if path.name == "module.py":
            self._manifest(tree, file)
        assigned_calls = {}
        for node in tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if isinstance(target, ast.Name) and target.id in namespace:
                        obj = namespace[target.id]
                        source = f"{file}:{node.lineno}"
                        if isinstance(node.value, ast.Call):
                            assigned_calls.setdefault(node.value, []).append((obj, source))
                        else:
                            self.alias_locations.setdefault(id(obj), source)
            if isinstance(node, ast.ClassDef):
                model = namespace.get(node.name)
                table = vars(model).get("__table__") if isinstance(model, type) else None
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
        applied_calls = {
            node.func: node.args[0]
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Call) and node.args
        }
        for node, bindings, visible in _source_calls(tree.body, package, namespace, {}, module_scope=True):
            func = _call_name(node, bindings, visible)
            kwargs = {kw.arg: kw.value for kw in node.keywords}
            arg = next(iter(node.args), None)
            source = f"{file}:{node.lineno}"
            key = kwargs.get("name", kwargs.get("id", arg))
            key_value = key.value if isinstance(key, ast.Constant) else _resolve(key, bindings, visible)
            for obj, assignment_source in assigned_calls.get(node, ()):
                if isinstance(key_value, str) and func in {
                    "Permission", "OperationDefinition", "EventDefinition",
                    "JobDefinition", "ScheduleDefinition",
                }:
                    # The target can now refer to a different declaration.
                    if func != type(obj).__name__ or key_value != getattr(
                        obj, "id" if func == "OperationDefinition" else "name", None
                    ):
                        continue
                    self.locations[id(obj)] = assignment_source
                else:
                    self.call_locations[id(obj)] = assignment_source
            if func == "subscribe":
                event = _resolve(kwargs.get("event", arg), bindings, visible)
                if isinstance(event, EventDefinition):
                    self.subscriptions.add((event.name, owner, source))
                    start = decorator_starts.get(node, source)
                    self._subscription_sites.add((event.name, (owner, start)))
                if loaded and node in applied_calls:
                    handler = _resolve(applied_calls[node], bindings, visible)
                    if isinstance(handler, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        start = next(iter(handler.decorator_list), handler).lineno
                        handler_key = (owner, f"{file}:{start}")
                    elif callable(handler):
                        handler_key = id(handler)
                    else:
                        continue
                    if isinstance(event, EventDefinition):
                        self._subscription_sites.add((event.name, handler_key))
                    else:
                        self._unresolved_subscriptions.setdefault(handler_key, set()).add((owner, source))
            elif func == "enqueue":
                job = _resolve(kwargs.get("job"), bindings, visible)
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
