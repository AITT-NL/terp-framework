"""Locate literal module mounts and local app factories in the composition root."""

from __future__ import annotations

import ast
from dataclasses import dataclass

from terp.cli.footprint_bindings import _bindings, _resolve
from terp.core import ModuleSpec, create_app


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
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        left, right = values[expr.left], values[expr.right]
        if isinstance(left, (list, tuple)) and type(left) is type(right):
            return left + right
        return None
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
                    values = (
                        _Mount(expr.lineno, value)
                        if isinstance(value, ModuleSpec)
                        else value,
                    )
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
            elif (
                isinstance(node.func, ast.Attribute)
                and isinstance(sequence := evaluated[node.func.value], list)
                and len(node.args) == 1
                and not node.keywords
            ):
                # A list and its aliases share mutations. Never call app methods.
                item = next(_mount_arguments(node.args, values.get), None)
                if node.func.attr == "append":
                    sequence.append(item)
                elif node.func.attr == "extend" and isinstance(item, (list, tuple)):
                    sequence.extend(item)
            elif function is create_app:
                keyword = next(
                    (
                        kw.value
                        for kw in node.keywords
                        if kw.arg in {"modules", "specs"}
                    ),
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
            elif (
                isinstance(node.op, ast.Add)
                and isinstance(current, tuple)
                and isinstance(added, tuple)
            ):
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
