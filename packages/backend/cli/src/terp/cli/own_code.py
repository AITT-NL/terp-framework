"""The code a module of the app holds beside its declarations (ADR 0269).

``terp inspect decisions`` shows what a module says about itself. This module reads the source
of the module's folder and names each function, method and lambda there, so the view also shows
what is written in code. It does not judge any of it: a business rule and a small helper look
the same from here.

One kind of function is left out: a route whose body only hands its request to one standard method
of a service and gives back the result, which is what ``terp new module`` writes. The forms of such
a body are a list of what is allowed, so a form that nobody thought of is named and not missed. Only
the body is compared: another decorator of the route, the default of a parameter and a dependency do
not put it on the list, except for a lambda written there, which has an entry of its own.
"""

from __future__ import annotations

import ast
import pathlib
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from terp.arch._ast import iter_python_files, parse

_MOUNTS = frozenset({"get", "post", "put", "patch", "delete", "api_route", "websocket"})
#: What a plain route asks of its service, once, and how it writes the answer as a response.
_STANDARD = frozenset(
    {"list", "list_by_cursor", "get", "create", "create_many", "update", "delete", "aggregate_page"}
)
_RESPONSE = frozenset({"model_validate", "of"})
_KEYWORDS = frozenset({"skip", "limit", "sort", "pagination", "filters"})

_Function = ast.FunctionDef | ast.AsyncFunctionDef


def _handed_on(node: ast.expr, known: set[str], given: set[str]) -> bool:
    """Whether *node* passes on a value the route has, without choosing or changing one.

    *known* holds the route's parameters and the names its earlier steps gave, *given* the
    parameters alone.
    """
    match node:
        case ast.Name():
            return node.id in known
        case ast.Attribute():  # the page a caller asks for, never another field
            return node.attr in ("skip", "limit") and _handed_on(node.value, known, given)
        case ast.Tuple() | ast.List():
            return all(_handed_on(part, known, given) for part in node.elts)
        case ast.Dict():  # a filter on the caller's own words: {"status": status}
            return all(isinstance(key, ast.Constant) for key in node.keys) and all(
                isinstance(value, ast.Name) and value.id in given for value in node.values
            )
        case ast.ListComp(generators=[ast.comprehension(target=ast.Name() as row, ifs=[]) as each]):
            return _handed_on(each.iter, known, given) and _handed_on(node.elt, known | {row.id}, given)
        case ast.Call(func=ast.Attribute(value=ast.Name() | ast.Subscript(), attr=asked)):
            return (
                asked in _STANDARD | _RESPONSE
                and all(_handed_on(value, known, given) for value in node.args)
                and all(
                    keyword.arg in _KEYWORDS and _handed_on(keyword.value, known, given)
                    for keyword in node.keywords
                )
            )
    return False


def _is_plain_route(node: _Function) -> bool:
    """Whether *node* is a route whose body only hands its request to one standard method."""
    if not any(
        isinstance(mount, ast.Call) and isinstance(mount.func, ast.Attribute) and mount.func.attr in _MOUNTS
        for mount in node.decorator_list
    ):
        return False
    given = {part.arg for part in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)}
    known = set(given)
    steps = node.body[1:] if ast.get_docstring(node) is not None else node.body
    for step in steps:
        match step:
            case ast.Return(value=None | ast.Constant(value=None)):
                continue
            case ast.Return(value=value) | ast.Expr(value=value):
                names: list[ast.expr] = []
            case ast.Assign(targets=[ast.Tuple(elts=names)], value=value) | ast.Assign(targets=names, value=value):
                pass
            case _:
                return False
        if not _handed_on(value, known, given) or not all(isinstance(name, ast.Name) for name in names):
            return False
        known |= {name.id for name in names if isinstance(name, ast.Name)}
    calls = [part.func for step in steps for part in ast.walk(step) if isinstance(part, ast.Call)]
    return sum(isinstance(func, ast.Attribute) and func.attr in _STANDARD for func in calls) == 1


def _functions(tree: ast.Module) -> list[tuple[int, int, str]]:
    """Each function *tree* defines, as its line, its column and its dotted name.

    What a function defines inside itself is part of it, and has no entry of its own.
    """
    found: list[tuple[int, int, str]] = []
    waiting: list[tuple[ast.AST, str]] = [(tree, "")]
    while waiting:
        node, inside = waiting.pop()
        parts: Sequence[ast.AST] = tuple(ast.iter_child_nodes(node))
        if isinstance(node, ast.ClassDef):
            inside = f"{inside}{node.name}."
        elif isinstance(node, _Function):
            if not _is_plain_route(node):
                found.append((node.lineno, node.col_offset, f"{inside}{node.name}"))
                continue
            parts = (node.args, *node.decorator_list)
        elif isinstance(node, ast.Lambda) and not isinstance(node.body, ast.Constant):
            found.append((node.lineno, node.col_offset, f"{inside}<lambda>"))
            continue
        waiting.extend((part, inside) for part in parts)
    return sorted(found)


def _imported(tree: ast.Module, file: Sequence[str], root: pathlib.Path) -> Iterator[str]:
    """The dotted module each import in *tree* names; *file* is the path of its file in parts."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            start = file[: -node.level] if node.level else ()
            origin = (*start, *(node.module or "").split(".")) if node.module else tuple(start)
            for alias in node.names:
                # `from app.shared import pricing` names a module of the package or a name in it.
                part = root.joinpath(*origin, alias.name)
                is_module = part.is_dir() or part.with_suffix(".py").is_file()
                yield ".".join((*origin, alias.name) if is_module else origin)


def own_code(folder: pathlib.Path, root: pathlib.Path, described: Mapping[str, Sequence[str]]) -> dict[str, Any]:
    """What the files of *folder*, a module of the app at *root*, hold, as JSON-ready data.

    ``code`` has each function with its place and, from *described* (an implementation as
    ``module:qualname`` to the ids of its ``Custom`` entries), the entries that describe it.
    ``uses`` has the parts of the app's own package outside *folder* that its files import: a
    base class or a helper there can hold code as well. ``control_plane`` is another package and
    is not in it. ``unread`` has each file that is not Python this interpreter can read.
    Migrations and tests are not read.
    """
    package = folder.relative_to(root).parts[0]
    here = ".".join(folder.relative_to(root).parts)
    code: list[dict[str, Any]] = []
    uses: set[str] = set()
    unread: list[str] = []
    for path in iter_python_files(folder):
        file = path.relative_to(root)
        try:
            tree = parse(path)
        except (OSError, SyntaxError, ValueError):
            unread.append(file.as_posix())
            continue
        parts = file.with_suffix("").parts
        module = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        for line, _, name in _functions(tree):
            code.append({
                "name": name,
                "source": f"{file.as_posix()}:{line}",
                "describedBy": list(described.get(f"{module}:{name}", ())),
            })
        uses.update(
            name for name in _imported(tree, parts, root)
            if f"{name}.".startswith(f"{package}.") and not f"{name}.".startswith(f"{here}.")
        )
    return {"code": code, "uses": sorted(uses), "unread": unread}


__all__ = ["own_code"]
