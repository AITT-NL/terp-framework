"""Follow Python names at each call site without executing startup code."""

from __future__ import annotations

import ast
import importlib.util
import sys
from collections import Counter
from types import ModuleType

from terp.arch._ast import base_name
from terp.core import enqueue

_EVENTBUS = "terp.capabilities.eventbus"
_UNLOADED_EVENTBUS = object()
_UNLOADED_SUBSCRIBER = object()


def _bindings(tree, package):
    """Expand local aliases without importing a handler or evaluating its arguments."""
    names = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = importlib.util.resolve_name(
                "." * node.level + (node.module or ""), package
            )
            # Loading a submodule also binds it on its parent package.
            if module == _EVENTBUS or module.startswith(_EVENTBUS + "."):
                names[_EVENTBUS] = _EVENTBUS
            for alias in node.names:
                path = f"{module}.{alias.name}"
                names[alias.asname or alias.name] = path
                if path == _EVENTBUS:
                    names[_EVENTBUS] = _EVENTBUS
        elif isinstance(node, ast.Import):
            for alias in node.names:
                names[alias.asname or alias.name.split(".")[0]] = (
                    alias.name if alias.asname else alias.name.split(".")[0]
                )
                if alias.name == _EVENTBUS or alias.name.startswith(_EVENTBUS + "."):
                    # Either import spelling makes the child available on its parent.
                    names[_EVENTBUS] = _EVENTBUS
    return names


def _resolve(expr, bindings, namespace):
    """Resolve a string literal or a reference without evaluating app code."""
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value
    if isinstance(expr, ast.Attribute):
        parent = _resolve(expr.value, bindings, namespace)
        if parent is _UNLOADED_EVENTBUS and expr.attr == "subscribe":
            return _UNLOADED_SUBSCRIBER
        if isinstance(parent, ModuleType):
            if (
                expr.attr == "eventbus"
                and parent is sys.modules.get("terp.capabilities")
                and _EVENTBUS not in sys.modules
                and bindings.get(_EVENTBUS) == _EVENTBUS
            ):
                return _UNLOADED_EVENTBUS
            return vars(parent).get(expr.attr)
        return None
    if isinstance(expr, ast.Name):
        if expr.id in namespace:
            return namespace[expr.id]
        path = bindings.get(expr.id, "")
        # Startup source can import the subscriber or its module.
        if _EVENTBUS not in sys.modules:
            if path == _EVENTBUS:
                return _UNLOADED_EVENTBUS
            if path == f"{_EVENTBUS}.subscribe":
                return _UNLOADED_SUBSCRIBER
        module, _, name = path.rpartition(".")
        return sys.modules.get(path) or getattr(
            sys.modules.get(module), "__dict__", {}
        ).get(name)
    return None


def _call_name(call, bindings, namespace=None):
    value = _resolve(call.func, bindings, namespace or {})
    subscriber = getattr(sys.modules.get(_EVENTBUS), "subscribe", _UNLOADED_SUBSCRIBER)
    if value is not None and value is subscriber:
        return "subscribe"
    if value is enqueue:
        return "enqueue"

    name = base_name(call.func)
    if isinstance(call.func, ast.Name):
        if namespace is not None and name in namespace:
            if value is None or value is not _resolve(call.func, bindings, {}):
                return None
        if name in bindings:
            name = bindings[name].split(".")[-1]
    return None if name in {"subscribe", "enqueue"} else name


_ASSIGNMENTS = (ast.Assign, ast.AnnAssign, ast.NamedExpr)
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_DEFINITION_SCOPES = (*_FUNCTIONS, ast.ClassDef)
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def _scope_nodes(nodes, *, descend_comprehensions=False):
    for node in nodes:
        value = node.value if isinstance(node, _ASSIGNMENTS) else None
        if value is not None:
            # Python evaluates the right-hand side before binding the targets.
            yield from _scope_nodes(
                (value,), descend_comprehensions=descend_comprehensions
            )
        if not isinstance(node, _DEFINITION_SCOPES):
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
        if isinstance(node, _DEFINITION_SCOPES):
            # Headers, defaults and decorators see the binding before the definition.
            yield node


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
    body.extend(
        child for child in ast.iter_child_nodes(node) if child not in node.generators
    )
    yield from _source_calls(
        body,
        package,
        {name: value for name, value in namespace.items() if name not in targets},
        bindings | dict.fromkeys(targets, ""),
    )


def _source_calls(
    body, package, namespace, inherited, *, module_scope=False, class_parent=None
):
    nodes = list(_scope_nodes(body))
    imports = {
        node: _bindings(node, package)
        for node in nodes
        if isinstance(node, (ast.Import, ast.ImportFrom))
    }
    # Replay every assignment so an unresolved value shadows the earlier binding.
    assignments = {
        node: {
            name.id: node.value if name is target else None
            for target in targets
            for name in ast.walk(target)
            if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store)
        }
        for node in nodes
        if isinstance(node, _ASSIGNMENTS)
        and node.value is not None
        for targets in (
            node.targets if isinstance(node, ast.Assign) else [node.target],
        )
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
    assigned_names.update(
        name for names in comprehension_rebindings.values() for name in names
    )
    # A with item visits its context expression before its optional target.
    binding_targets = {
        node.optional_vars
        for node in nodes
        if isinstance(node, ast.withitem) and node.optional_vars is not None
    }
    binding_targets.update(
        node.target for node in nodes if isinstance(node, (ast.For, ast.AsyncFor))
    )
    outer_names = {
        name
        for node in nodes
        if isinstance(node, (ast.Global, ast.Nonlocal))
        for name in node.names
    }
    unknown_targets = {
        target: {
            name.id
            for name in ast.walk(target)
            if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store)
        }
        for target in binding_targets
    }
    assigned_names.update(
        name for targets in unknown_targets.values() for name in targets - outer_names
    )
    declared = {
        name: path for aliases in imports.values() for name, path in aliases.items()
    }
    definitions = Counter(node.name for node in nodes if isinstance(node, _DEFINITION_SCOPES))
    assigned_names.update(definitions.keys() - outer_names)
    writes = definitions + Counter(name for targets in assignments.values() for name in targets)
    for targets in (*imports.values(), *unknown_targets.values(), *comprehension_rebindings.values()):
        writes.update(iter(targets))
    bindings = inherited.copy()
    if class_parent is None:
        bindings.update(dict.fromkeys(declared, ""))
        if not module_scope:
            bindings.update(dict.fromkeys(assigned_names, ""))
            namespace = {
                name: value
                for name, value in namespace.items()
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
        if isinstance(node, _FUNCTIONS):
            # A later write can hide this function from the loaded namespace.
            assigned[node.name] = (
                namespace.get(node.name, node)
                if module_scope and writes[node.name] == 1 else node
            )
        if isinstance(node, (*_FUNCTIONS, ast.Lambda)):
            deferred.append((node, None))
            continue
        if node not in assignments and not isinstance(
            node, (ast.Call, ast.ClassDef, *_COMPREHENSIONS)
        ):
            continue
        visible = namespace
        if module_scope:
            # Replay aliases whose runtime values may reflect a later statement.
            visible = {
                name: value
                for name, value in namespace.items()
                if name not in assigned_names
                and (name not in declared or bindings[name] == declared[name])
            }
        visible = visible | assigned
        if isinstance(node, ast.Call):
            yield node, bindings, visible
        elif isinstance(node, _COMPREHENSIONS):
            rebound = comprehension_rebindings[node]
            yield from _comprehension_calls(
                node, package, visible, bindings, class_parent, rebound
            )
            assigned.update(dict.fromkeys(rebound))
        elif isinstance(node, ast.ClassDef):
            deferred.append((node, class_parent or (visible, bindings.copy())))
            assigned[node.name] = (
                namespace.get(node.name, node)
                if module_scope and writes[node.name] == 1 else node
            )
        else:
            # A single assignment can supply a constructed object from the loaded module.
            assigned.update(
                (
                    name,
                    namespace.get(name)
                    if module_scope and writes[name] == 1 and isinstance(value, ast.Call)
                    else _resolve(value, bindings, visible),
                )
                for name, value in assignments[node].items()
            )

    # Headers, defaults and decorators use statement-order bindings. Function
    # and lambda bodies skip the class namespace and use the enclosing lexical scope.
    final_values = namespace if module_scope and namespace else namespace | assigned
    parent = class_parent or (final_values, bindings)
    for node, class_body_scope in deferred:
        if class_body_scope is not None:
            visible, scope = class_body_scope
            yield from _source_calls(
                node.body, package, visible, scope, class_parent=parent
            )
        else:
            visible, scope = parent
            parameters = {
                arg.arg
                for arg in ast.iter_child_nodes(node.args)
                if isinstance(arg, ast.arg)
            }
            yield from _source_calls(
                (node.body,) if isinstance(node, ast.Lambda) else node.body,
                package,
                {
                    name: value
                    for name, value in visible.items()
                    if name not in parameters
                },
                scope | dict.fromkeys(parameters, ""),
            )
