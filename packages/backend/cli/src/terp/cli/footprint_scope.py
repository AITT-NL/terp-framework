"""Walk Python expression scopes in evaluation order without evaluating user code."""

from __future__ import annotations

import ast

_ASSIGNMENTS = (ast.Assign, ast.AnnAssign, ast.NamedExpr)
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_DEFINITION_SCOPES = (*_FUNCTIONS, ast.ClassDef)
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def _static_truth(node):
    """Infer truth from syntax without evaluating app code."""
    if isinstance(node, ast.NamedExpr):
        return _static_truth(node.value)
    if isinstance(node, ast.Constant):
        return bool(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        truth = _static_truth(node.operand)
        return None if truth is None else not truth
    if isinstance(node, ast.BoolOp):
        stop_on = isinstance(node.op, ast.Or)
        result = not stop_on
        for operand in node.values:
            truth = _static_truth(operand)
            if truth is stop_on:
                return stop_on
            if truth is None:
                result = None
        return result
    return None


def _scope_nodes(nodes, *, descend_comprehensions=False, replay=True):
    for node in nodes:
        if isinstance(node, ast.Call):
            # Capture each operand after visiting its own side effects.
            for operand in (node.func, *node.args, *(kw.value for kw in node.keywords)):
                yield from _scope_nodes(
                    (operand,),
                    descend_comprehensions=descend_comprehensions,
                    replay=replay,
                )
                yield node, operand
            yield node
            continue
        if replay and isinstance(node, ast.BoolOp):
            stop_on = isinstance(node.op, ast.Or)
            conditional_operands = 0
            for index, operand in enumerate(node.values):
                yield from _scope_nodes(
                    (operand,),
                    descend_comprehensions=descend_comprehensions,
                    replay=replay,
                )
                if index == len(node.values) - 1:
                    break
                truth = _static_truth(operand)
                if truth is stop_on:
                    break
                if truth is None:
                    # The rest of the expression runs only if this operand allows it.
                    yield node, "body"
                    conditional_operands += 1
            for _ in range(conditional_operands):
                yield node, "orelse"
                yield node, "end"
            continue
        if replay and isinstance(node, (ast.If, ast.IfExp)):
            body, other = (
                (node.body, node.orelse)
                if isinstance(node, ast.If)
                else ((node.body,), (node.orelse,))
            )
            yield from _scope_nodes((node.test,))
            truth = _static_truth(node.test)
            if truth is not None:
                yield from _scope_nodes(body if truth else other)
            else:
                yield node, "body"
                yield from _scope_nodes(body)
                yield node, "orelse"
                yield from _scope_nodes(other)
                yield node, "end"
            continue
        value = node.value if isinstance(node, _ASSIGNMENTS) else None
        if value is not None:
            # Python evaluates the right-hand side before binding the targets.
            yield from _scope_nodes(
                (value,), descend_comprehensions=descend_comprehensions, replay=replay
            )
        if not isinstance(node, _DEFINITION_SCOPES):
            yield node
        if isinstance(node, _COMPREHENSIONS) and not descend_comprehensions:
            continue
        children = ast.iter_child_nodes(node)
        if isinstance(node, _DEFINITION_SCOPES):
            children = (
                *node.decorator_list,
                *(
                    child
                    for child in children
                    if child not in node.body and child not in node.decorator_list
                ),
            )
        elif isinstance(node, ast.Lambda):
            # Defaults belong to this scope. The body has its own bindings.
            children = iter((node.args,))
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            # Python evaluates the iterable before binding the target.
            children = iter((node.iter, node.target, *node.body, *node.orelse))
        elif isinstance(node, ast.Dict):
            # A missing key marks a dictionary unpacking expression.
            children = (
                child
                for entry in zip(node.keys, node.values, strict=True)
                for child in entry
                if child is not None
            )
        yield from _scope_nodes(
            (child for child in children if child is not value),
            descend_comprehensions=descend_comprehensions,
            replay=replay,
        )
        if isinstance(node, _DEFINITION_SCOPES):
            # Headers, defaults and decorators see the binding before the definition.
            yield node
