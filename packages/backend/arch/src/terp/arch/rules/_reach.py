"""What a module reaches of the kernel's internals other than by importing them (ADR 0238).

The spelled half of ``no_internal_imports``: a kernel-only control or the internal namespace
named as a string, imported by a relative name, or read as an attribute of the framework.
Kept apart from :mod:`terp.arch.rules.imports` so that module stays one rule family's.
"""

from __future__ import annotations

import ast
import importlib.util
import re
from collections.abc import Iterator

from terp.arch.rules.patching import _dotted, _File

#: Kernel-only controls of the row filters (ADR 0238, ADR 0248), refused by name wherever a
#: kernel or capability module that imported them would let an app module reach them: a
#: module's own imports are attributes of it, so ``from terp.capabilities.files.service import
#: vouched_owner_read`` would otherwise pass. Two are not under ``_internal``. The kernel's
#: request binder factory binds a reader all the same, from whatever principal it is handed,
#: and ``including_archived_rows`` would show archived rows. Held equal to
#: ``terp.core._internal.row_reader.KERNEL_ONLY_CONTROLS`` by the harness's tests.
KERNEL_ONLY_CONTROLS = frozenset(
    {
        "bind_job_reader",
        "bind_request_reader",
        "build_audit_actor_binder",
        "current_row_reader",
        "including_archived_rows",
        "owner_read_is_vouched",
        "vouched_owner_read",
    }
)

CONTROL_REMEDY = (
    "only the kernel binds a reader or vouches for a read. Load the row through its service, "
    "or serve a file through its declared FileRef (load_for, link_for)"
)
PUBLIC_REMEDY = "use the public terp.core surface instead"
#: The internal namespace's own name, as one component of a dotted or ``module:attr`` path.
INTERNAL = "_internal"
#: The calls that import a module named by a string.
_IMPORTERS = frozenset({"import_module", "importlib.import_module", "__import__"})


def is_internal(module: str) -> bool:
    return module == "terp.core._internal" or module.startswith("terp.core._internal.")


def _static_parts(nodes: list[ast.expr]) -> list[str] | None:
    parts: list[str] = []
    for node in nodes:
        text = _static_text(node)
        if text is None:
            return None
        parts.append(text)
    return parts


def _static_text(node: ast.AST | None) -> str | None:
    """A string the source spells out: a literal, or literals put together.

    Joined with ``+``, formatted with ``%`` or as an f-string of literals, or joined with a
    literal separator's ``join`` of a list or tuple of literals.
    """
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add | ast.Mod):
        left = _static_text(node.left)
        right = node.right
        values = _static_parts(list(right.elts)) if isinstance(right, ast.Tuple) else None
        operand = _static_text(right) if values is None else tuple(values)
        if left is None or operand is None:
            return None
        if isinstance(node.op, ast.Add):
            return left + operand if isinstance(operand, str) else None
        try:
            return left % operand
        except (TypeError, ValueError, KeyError):
            return None
    if isinstance(node, ast.FormattedValue) and node.format_spec is None:
        return _static_text(node.value)
    if isinstance(node, ast.JoinedStr):
        parts = _static_parts(list(node.values))
        return None if parts is None else "".join(parts)
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "join"
        and len(node.args) == 1
        and not node.keywords
        and isinstance(node.args[0], ast.List | ast.Tuple)
    ):
        separator, parts = _static_text(node.func.value), _static_parts(list(node.args[0].elts))
        return None if separator is None or parts is None else separator.join(parts)
    return None


def _strings(tree: ast.Module) -> Iterator[tuple[ast.AST, str]]:
    """Every string the source spells out, each literal and each literals' combination."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant | ast.BinOp | ast.JoinedStr | ast.Call):
            text = _static_text(node)
            if text is not None:
                yield node, text


def _imported_by_name(node: ast.AST) -> str | None:
    """The module a relative ``import_module(".x", "pkg")`` names, resolved; else ``None``."""
    if not (isinstance(node, ast.Call) and _dotted(node.func) in _IMPORTERS and node.args):
        return None
    name = _static_text(node.args[0])
    keywords = {keyword.arg: keyword.value for keyword in node.keywords}
    package = _static_text(node.args[1] if len(node.args) > 1 else keywords.get("package"))
    if name is None or not name.startswith(".") or package is None:
        return None
    try:
        return importlib.util.resolve_name(name, package)
    except (ImportError, ValueError):
        return None


def _internal_namespace(file: _File, node: ast.AST) -> bool:
    """Whether *node* reaches ``_internal`` on a reference into the framework."""
    if isinstance(node, ast.Attribute) and node.attr == INTERNAL:
        return file.refers(node.value)
    if isinstance(node, ast.Call) and _dotted(node.func) == "getattr" and len(node.args) > 1:
        return _static_text(node.args[1]) == INTERNAL and file.refers(node.args[0])
    if isinstance(node, ast.Subscript) and _static_text(node.slice) == INTERNAL:
        return file.namespace(node.value)
    return False


def _spelled(text: str) -> str | None:
    """Why a spelled *text* reaches the kernel's internals, or ``None`` when it does not.

    Read as a path: split on ``.`` and ``:``, the two separators ``pkgutil.resolve_name`` and
    ``operator.attrgetter`` take, so a control or ``_internal`` anywhere in one is the reach.
    A component must be the name exactly (``terp.core._internal_notes`` is no reach), and
    text with whitespace in it is prose, never a path: a docstring citing a kernel module.
    """
    if any(character.isspace() for character in text):
        return None
    components = re.split(r"[.:]", text)
    control = next((part for part in components if part in KERNEL_ONLY_CONTROLS), None)
    if control is not None:
        return (
            f"names {control!r}, a kernel-only control of the owner read filter (ADR 0238), "
            f"as a string; {CONTROL_REMEDY}"
        )
    if is_internal(text) or INTERNAL in components:
        return f"names the internal module {text!r} as a string; {PUBLIC_REMEDY}"
    return None


def reached_by_name(tree: ast.Module) -> Iterator[tuple[int, str]]:
    """What a module reaches of the internal namespace or a control other than by importing it.

    A name spelled as a string (``getattr(kernel, "bind_request_reader")``, ``vars(m)[...]``,
    ``import_module("terp.core._internal.row_reader")``, ``sys.modules[...]``,
    ``pkgutil.resolve_name("terp.core:_internal.row_reader")``), and the internal namespace
    reached as an attribute of the framework (``terp.core._internal``). One finding a line,
    the most specific first, so one marker answers one reach. A name computed at run time
    is beyond what the source shows; ``RESIDUALS.json`` says so.
    """
    found: dict[int, str] = {}
    file = _File(tree)
    for node in ast.walk(tree):
        resolved = _imported_by_name(node)
        if resolved is not None and is_internal(resolved):
            found.setdefault(node.lineno, f"imports {resolved!r} by a relative name; {PUBLIC_REMEDY}")
        elif _internal_namespace(file, node):
            found.setdefault(
                node.lineno,
                "reaches the framework's internal namespace (terp.core._internal) as an "
                f"attribute; {PUBLIC_REMEDY}",
            )
    for node, text in _strings(tree):
        reason = _spelled(text)
        if reason is not None:
            found.setdefault(node.lineno, reason)
    yield from sorted(found.items())


__all__ = [
    "CONTROL_REMEDY",
    "INTERNAL",
    "KERNEL_ONLY_CONTROLS",
    "PUBLIC_REMEDY",
    "is_internal",
    "reached_by_name",
]
