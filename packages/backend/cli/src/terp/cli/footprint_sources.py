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


def _call_name(call, bindings):
    name = base_name(call.func)
    if isinstance(call.func, ast.Name) and name in bindings:
        return bindings[name].split(".")[-1]
    return name


def _mount_value(expr, assigned, resolve):
    if isinstance(expr, ast.Name) and expr.id in assigned:
        return assigned[expr.id]
    if isinstance(expr, (ast.List, ast.Tuple)):
        return tuple(_module_entries(expr, assigned, resolve))
    ref = resolve(expr)
    return ref if isinstance(ref, ModuleSpec) else None


def _module_entries(expr, assigned, resolve):
    if isinstance(expr, ast.Name):
        entries = assigned.get(expr.id)
        if isinstance(entries, tuple):
            yield from entries
    elif (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Name)
        and expr.func.id in {"list", "tuple"}
        and expr.func.id not in assigned
        and len(expr.args) == 1
        and not expr.keywords
    ):
        yield from _module_entries(expr.args[0], assigned, resolve)
    elif isinstance(expr, (ast.List, ast.Tuple)):
        for entry in expr.elts:
            if isinstance(entry, ast.Starred):
                yield from _module_entries(entry.value, assigned, resolve)
            elif isinstance(ref := _mount_value(entry, assigned, resolve), ModuleSpec):
                yield entry.lineno, ref


def _mount_entries(tree, package):
    """Follow literal module sequences and their local aliases into create_app."""
    function_nodes = (ast.FunctionDef, ast.AsyncFunctionDef)
    called = set()
    module_values = {}
    module_imports = {}
    factory_defaults = {}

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
        arguments.update(factory_defaults[factory])
        if call is not None:
            # Unpacked arguments can supply values that would otherwise use defaults.
            if any(keyword.arg is None for keyword in call.keywords):
                arguments.update(dict.fromkeys(keyword_names))
            for index, (param, expr) in enumerate(zip(positional, call.args, strict=False)):
                if isinstance(expr, ast.Starred):
                    arguments.update(dict.fromkeys(p.arg for p in positional[index:]))
                    break
                arguments[param.arg] = argument_value(expr)
            else:
                if params.vararg is not None:
                    # Preserve each module's original source line through *modules.
                    rest = ast.Tuple(elts=call.args[len(positional):], ctx=ast.Load())
                    arguments[params.vararg.arg] = argument_value(rest)
            for keyword in call.keywords:
                if keyword.arg in keyword_names:
                    arguments[keyword.arg] = argument_value(keyword.value)
        yield from visit(
            factory, module_values | arguments, module_imports, (*active, factory)
        )

    def visit(node, assigned, imports, active=()):
        if isinstance(node, (*function_nodes, ast.ClassDef)):
            assigned = assigned.copy()
            imports = imports.copy()
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            imported = _bindings(node, package)
            imports.update(imported)
            for name in imported:
                assigned.pop(name, None)
            return

        def resolve(expr):
            return _resolve(expr, imports, {})

        for child in ast.iter_child_nodes(node):
            yield from visit(child, assigned, imports, active)
        if isinstance(node, ast.Call):
            factory = assigned.get(node.func.id) if isinstance(node.func, ast.Name) else None
            if isinstance(factory, function_nodes):
                called.add(factory)
                if factory not in active:
                    yield from visit_factory(
                        factory, active, node,
                        lambda expr: _mount_value(expr, assigned, resolve),
                    )
            elif _call_name(node, imports) == "create_app":
                modules = next(
                    (kw.value for kw in node.keywords if kw.arg in {"modules", "specs"}),
                    next(iter(node.args), None),
                )
                yield from _module_entries(modules, assigned, resolve)
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            value = _mount_value(node.value, assigned, resolve)
            for target in targets:
                if isinstance(target, ast.Name):
                    assigned[target.id] = value

    def resolve_default(expr):
        return _resolve(expr, module_imports, {})

    for statement in tree.body:
        if isinstance(statement, function_nodes):
            params = statement.args
            positional = [*params.posonlyargs, *params.args]
            first_default = len(positional) - len(params.defaults)
            defaults = [
                *zip(positional[first_default:], params.defaults, strict=True),
                *zip(params.kwonlyargs, params.kw_defaults, strict=True),
            ]
            # Capture defaults before the function name or later assignments rebind names.
            factory_defaults[statement] = {
                param.arg: _mount_value(expr, module_values, resolve_default)
                for param, expr in defaults
                if expr is not None
            }
            module_values[statement.name] = statement
        else:
            yield from visit(statement, module_values, module_imports)
    # An external entry point can call an exposed factory after module loading.
    for factory in factory_defaults:
        if factory not in called:
            yield from visit_factory(factory, ())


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
        self._subscription_decorators = {}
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
                    source = self._subscription_decorators.get(
                        (name, owner, source), source
                    )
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

        if relative == Path(self.package, "main.py"):
            for line, ref in _mount_entries(tree, dotted.rpartition(".")[0]):
                self.mounts.setdefault(ref.name, set()).add(f"{file}:{line}")

        decorator_starts = {
            decorator: f"{file}:{node.decorator_list[0].lineno}"
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            for decorator in node.decorator_list
        }
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = _call_name(node, bindings)
            kwargs = {kw.arg: kw.value for kw in node.keywords}
            arg = next(iter(node.args), None)
            source = f"{file}:{node.lineno}"
            if func == "subscribe":
                event = _resolve(kwargs.get("event", arg), bindings, namespace)
                if isinstance(event, EventDefinition):
                    self.subscriptions.add((event.name, owner, source))
                    start = decorator_starts.get(node, source)
                    self._subscription_decorators[event.name, owner, start] = source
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
            self.locations.get(id(obj)) or self.literals.get((type(obj).__name__, name))
        )

    def field(self, module, key="spec"):
        fields = self.fields.get(module, {})
        return fields.get(key) or fields.get("spec")
