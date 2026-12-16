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
from dataclasses import dataclass
from functools import partial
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
    """Resolve a string literal or a reference without evaluating app code."""
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value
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


_DEFINITION_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def _scope_nodes(nodes, *, descend_comprehensions=False):
    for node in nodes:
        value = node.value if isinstance(node, (ast.Assign, ast.AnnAssign)) else None
        if value is not None:
            # Python evaluates the right-hand side before binding the targets.
            yield from _scope_nodes((value,), descend_comprehensions=descend_comprehensions)
        yield node
        if isinstance(node, _COMPREHENSIONS) and not descend_comprehensions:
            continue
        children = ast.iter_child_nodes(node)
        if isinstance(node, _DEFINITION_SCOPES):
            children = (child for child in children if child not in node.body)
        elif isinstance(node, ast.Lambda):
            # Defaults belong to this scope. The body has its own bindings.
            children = iter((node.args,))
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            # Python evaluates the iterable before binding the target.
            children = iter((node.iter, node.target, *node.body, *node.orelse))
        yield from _scope_nodes(
            (child for child in children if child is not value),
            descend_comprehensions=descend_comprehensions,
        )


def _comprehension_calls(node, package, namespace, bindings, class_parent, rebound):
    first, *rest = node.generators
    # The first iterable is evaluated in the enclosing scope.
    yield from _source_calls(
        (first.iter,), package, namespace, bindings, class_parent=class_parent
    )
    namespace, bindings = class_parent or (namespace, bindings)
    targets = rebound | {
        name.id
        for generator in node.generators
        for name in ast.walk(generator.target)
        if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store)
    }
    body = [first.target, *first.ifs]
    for generator in rest:
        body.extend((generator.iter, generator.target, *generator.ifs))
    body.extend(child for child in ast.iter_child_nodes(node) if child not in node.generators)
    yield from _source_calls(
        body,
        package,
        {name: value for name, value in namespace.items() if name not in targets},
        bindings | dict.fromkeys(targets, ""),
    )


def _source_calls(body, package, namespace, inherited, *, module_scope=False, class_parent=None):
    nodes = list(_scope_nodes(body))
    imports = {
        node: _bindings(node, package)
        for node in nodes
        if isinstance(node, (ast.Import, ast.ImportFrom))
    }
    assignments = {
        node: {
            name.id: node.value if name is target else None
            for target in targets
            for name in ast.walk(target)
            if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store)
        }
        for node in nodes
        if isinstance(node, (ast.Assign, ast.AnnAssign))
        and node.value is not None
        and (
            not module_scope
            or isinstance(node.value, (ast.Name, ast.Attribute))
            or (isinstance(node.value, ast.Constant) and isinstance(node.value.value, str))
        )
        for targets in (node.targets if isinstance(node, ast.Assign) else [node.target],)
    }
    # Assignment expressions bind in the enclosing scope. Iteration targets
    # stay local to the comprehension.
    comprehension_rebindings = {
        node: {
            child.target.id
            for child in _scope_nodes((node,), descend_comprehensions=True)
            if isinstance(child, ast.NamedExpr)
        }
        for node in nodes
        if isinstance(node, _COMPREHENSIONS)
    }
    assigned_names = {name for targets in assignments.values() for name in targets}
    assigned_names.update(name for names in comprehension_rebindings.values() for name in names)
    # A with item visits its context expression before its optional target.
    binding_targets = {
        node.optional_vars
        for node in nodes
        if isinstance(node, ast.withitem) and node.optional_vars is not None
    }
    outer_names = set()
    if not module_scope and class_parent is None:
        binding_targets.update(
            node.target for node in nodes if isinstance(node, (ast.For, ast.AsyncFor))
        )
        outer_names = {
            name for node in nodes if isinstance(node, (ast.Global, ast.Nonlocal))
            for name in node.names
        }
    unknown_targets = {
        target: {
            name.id for name in ast.walk(target)
            if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store)
        }
        for target in binding_targets
    }
    assigned_names.update(
        name for targets in unknown_targets.values() for name in targets - outer_names
    )
    declared = {name: path for aliases in imports.values() for name, path in aliases.items()}
    bindings = inherited.copy()
    if class_parent is None:
        bindings.update(dict.fromkeys(declared, ""))
        if not module_scope:
            bindings.update(dict.fromkeys(assigned_names, ""))
            namespace = {
                name: value for name, value in namespace.items()
                if name not in declared and name not in assigned_names
            }
    else:
        namespace = namespace.copy()
    assigned = {}
    deferred = []
    for node in nodes:
        if node in imports:
            bindings.update(imports[node])
            for name in imports[node]:
                assigned.pop(name, None)
                if class_parent is not None:
                    namespace.pop(name, None)
            continue
        if node in unknown_targets:
            assigned.update(dict.fromkeys(unknown_targets[node]))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            deferred.append((node, None))
            continue
        if node not in assignments and not isinstance(node, (ast.Call, ast.ClassDef, *_COMPREHENSIONS)):
            continue
        visible = namespace
        if module_scope:
            # Replay aliases whose runtime values may reflect a later statement.
            visible = {
                name: value for name, value in namespace.items()
                if name not in assigned_names
                and (name not in declared or bindings[name] == declared[name])
            }
        visible = visible | assigned
        if isinstance(node, ast.Call):
            yield node, bindings, visible
        elif isinstance(node, _COMPREHENSIONS):
            rebound = comprehension_rebindings[node]
            yield from _comprehension_calls(node, package, visible, bindings, class_parent, rebound)
            assigned.update(dict.fromkeys(rebound))
        elif isinstance(node, ast.ClassDef):
            deferred.append((node, class_parent or (visible, bindings.copy())))
        else:
            assigned.update(
                (name, _resolve(value, bindings, visible))
                for name, value in assignments[node].items()
            )

    # Headers, defaults and decorators use statement-order bindings. Function
    # and lambda bodies skip the class namespace and use the enclosing lexical scope.
    final_values = namespace if module_scope and namespace else namespace | assigned
    parent = class_parent or (final_values, bindings)
    for node, class_body_scope in deferred:
        if class_body_scope is not None:
            visible, scope = class_body_scope
            yield from _source_calls(node.body, package, visible, scope, class_parent=parent)
        else:
            visible, scope = parent
            parameters = {
                arg.arg for arg in ast.iter_child_nodes(node.args) if isinstance(arg, ast.arg)
            }
            yield from _source_calls(
                (node.body,) if isinstance(node, ast.Lambda) else node.body,
                package,
                {name: value for name, value in visible.items() if name not in parameters},
                scope | dict.fromkeys(parameters, ""),
            )


@dataclass(frozen=True)
class _Mount:
    line: int
    spec: ModuleSpec


_UNKNOWN_SPREAD = object()


def _mount_value(expr, assigned, resolve):
    if isinstance(expr, ast.Name) and expr.id in assigned:
        return assigned[expr.id]
    if isinstance(expr, (ast.List, ast.Tuple)):
        return tuple(_mount_arguments(expr.elts, lambda entry: _mount_value(entry, assigned, resolve)))
    if (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Name)
        and expr.func.id in {"list", "tuple"}
        and expr.func.id not in assigned
        and len(expr.args) == 1
        and not expr.keywords
    ):
        return _mount_value(expr.args[0], assigned, resolve)
    ref = resolve(expr)
    return ref if isinstance(ref, ModuleSpec) else None


def _mount_arguments(expressions, value_of):
    for expr in expressions:
        if isinstance(expr, ast.Starred):
            entries = value_of(expr.value)
            if isinstance(entries, tuple):
                yield from entries
            else:
                yield _UNKNOWN_SPREAD
        else:
            value = value_of(expr)
            yield _Mount(expr.lineno, value) if isinstance(value, ModuleSpec) else value


def _module_entries(expr, assigned, resolve):
    entries = _mount_value(expr, assigned, resolve)
    if isinstance(entries, tuple):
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

    def visit(node, assigned, imports, active=()):
        if isinstance(node, ast.ClassDef):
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
                param.arg: _mount_value(expr, assigned, resolve)
                for param, expr in defaults
                if expr is not None
            }
            factory_scopes[node] = (values, assigned, imports)
            assigned[node.name] = node
            return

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

    for statement in tree.body:
        yield from visit(statement, module_values, module_imports)
    # An external entry point can call an exposed factory after module loading.
    for factory, (_, enclosing_values, _) in tuple(factory_scopes.items()):
        if enclosing_values is module_values and factory not in called:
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
        for node, bindings, visible in _source_calls(tree.body, package, namespace, {}, module_scope=True):
            func = _call_name(node, bindings)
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
                    self._subscription_decorators[event.name, owner, start] = source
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
