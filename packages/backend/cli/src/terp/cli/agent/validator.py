"""Render one proposed pre-validator without replacing the surrounding DTOs."""

from __future__ import annotations

import ast
import keyword
import re
from textwrap import indent

from .local import checked_text


def instruction(field: str) -> str:
    if not re.fullmatch(r"[a-z][a-z0-9_]*", field) or keyword.iskeyword(field):
        raise ValueError("Choose a public field name.")
    return (
        f"Return only one Python function def validate(value): for the {field} field. "
        "It runs before parsing on create and update. Return the validated value or raise "
        "ValueError. Use builtins only, no imports, decorators, annotations or markdown. "
        "The CLI supplies both decorators and inserts the method into both input schemas."
    )


def _body(answer: str) -> str:
    tree = ast.parse(checked_text(answer))
    match tree.body:
        case [ast.FunctionDef(name="validate", args=args, body=body, decorator_list=[], returns=None)] if (
            ast.unparse(args) == "value" and any(isinstance(n, ast.Return) for n in body)
        ):
            pass
        case _:
            raise ValueError("Expected one undecorated def validate(value) with a return.")
    # Only the body is used. Even an unexpected signature cannot add import-time code.
    forbidden = (
        ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal, ast.ClassDef, ast.FunctionDef,
        ast.AsyncFunctionDef, ast.Yield, ast.YieldFrom,
    )
    if any(isinstance(n, forbidden) for stmt in body for n in ast.walk(stmt)):
        raise ValueError("Use a self-contained validator without imports.")
    return indent(ast.unparse(body), "        ")


def render(source: str, field: str, answer: str) -> str:
    """Same method on both inputs. Refuse ambiguous shapes instead of guessing."""
    instruction(field)
    try:
        tree = ast.parse(source)
        body = _body(answer)
        result = _insert(tree, source, field, body)
        compile(result, "schemas.py", "exec", dont_inherit=True)
    except (SyntaxError, RecursionError):
        raise ValueError("Invalid validator or schemas.py syntax.") from None
    return result


def _insert(tree: ast.Module, source: str, field: str, body: str) -> str:
    lines = source.splitlines(keepends=True)
    name = f"validate_{field}"
    if re.search(rf"\b(?:{name}|_terp_field_validator)\b", source):
        raise ValueError("A validator or helper with this name already exists.")
    positions = []
    for suffix, base in (("Create", "BaseSchema"), ("Update", "BaseUpdateSchema")):
        candidates = [
            node for node in tree.body if isinstance(node, ast.ClassDef)
            and node.name.endswith(suffix) and len(node.bases) == 1
            and isinstance(node.bases[0], ast.Name) and node.bases[0].id == base
        ]
        if len(candidates) != 1 or sum(
            isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.target.id == field
            for n in candidates[0].body
        ) != 1:
            raise ValueError("Expected the field on exactly one scaffolded Create and Update pair.")
        positions.append((candidates[0].name.removesuffix(suffix), candidates[0].end_lineno))
    if positions[0][0] != positions[1][0]:
        raise ValueError("Create and Update must describe the same model.")
    method = (
        f'\n    @_terp_field_validator("{field}", mode="before")\n'
        f"    @classmethod\n    def {name}(cls, value: object) -> object:\n{body}\n"
    )
    for _, end in sorted(positions, reverse=True):
        lines.insert(end, method)
    imports = [n.end_lineno for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    if not imports or max(imports) >= min(end for _, end in positions):
        raise ValueError("Expected scaffolded schema imports before the input classes.")
    lines.insert(max(imports), "from pydantic import field_validator as _terp_field_validator\n")
    return "".join(lines)
