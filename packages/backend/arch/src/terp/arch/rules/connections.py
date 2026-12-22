"""The raw connection rule: a module never holds the engine behind the session.

The runtime write guard (ADR 0015) covers the request ``Session``'s own persistence methods,
and two ways lead past it. The session hands out what it is bound to
(``session.get_bind()``, ``session.connection()``), and functions of the framework return an
engine (``terp.core.db.get_engine``). A statement on either is written with no audit row, no
write guard and no row filter.

Those functions are refused by name in every module of the framework, because a module's
imports are attributes of it: ``from terp.core.app import get_engine`` works as well. Only a
reference into the framework counts, so an app's own ``get_engine`` is not this rule's subject.
"""

from __future__ import annotations

import ast
import pathlib
import re
from collections.abc import Iterator

from terp.arch._ast import iter_python_files, parse
from terp.arch.rules._reach import INTERNAL, _static_text, _strings, is_internal
from terp.arch.rules._support import ArchViolation, _rel
from terp.arch.rules.patching import _dotted, _File

_RULE = "no_raw_connection_access"
_ACCESSORS: frozenset[str] = frozenset({"get_bind", "connection"})
#: The framework's functions that return an engine or a session on it, or replace the engine.
#: A test holds this to what the kernel and the command line package really hand out.
ENGINE_FUNCTIONS: frozenset[str] = frozenset(
    {
        "_isolated_test_database",
        "_isolated_test_engine",
        "cli_engine",
        "cli_session",
        "cli_session_factory",
        "get_engine",
        "maintenance_engine",
        "reset_engine",
    }
)
_REMEDY = (
    "which can issue a write outside the audited BaseService chokepoint (the write guard "
    "only covers the request Session); persist through BaseService instead"
)


def _taken(file: _File, node: ast.AST) -> str | None:
    """The name *node* takes from the framework, or ``None`` when it takes none."""
    if isinstance(node, ast.Attribute):
        return node.attr if file.refers(node.value) else None
    if isinstance(node, ast.Call) and _dotted(node.func) == "getattr" and len(node.args) > 1:
        return _static_text(node.args[1]) if file.refers(node.args[0]) else None
    if isinstance(node, ast.Subscript):
        return _static_text(node.slice) if file.namespace(node.value) else None
    return None


def _engine_functions(tree: ast.Module) -> Iterator[tuple[int, str]]:
    """Each line of *tree* that reaches an engine function of the framework, and its name.

    Imported from any framework module, read as an attribute of one, or spelled as a string.
    A reach through ``terp.core._internal`` is ``no_internal_imports``' finding, so one reach
    is reported once.
    """
    found: dict[int, str] = {}
    file = _File(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level == 0 and module.split(".", 1)[0] == "terp" and not is_internal(module):
                for alias in node.names:
                    if alias.name in ENGINE_FUNCTIONS:
                        found.setdefault(node.lineno, alias.name)
        elif (name := _taken(file, node)) in ENGINE_FUNCTIONS:
            if INTERNAL not in _dotted(node).split("."):
                found.setdefault(node.lineno, name)
    for node, text in _strings(tree):
        # A path such as `terp.core.db:get_engine`; text with whitespace in it is prose.
        parts = re.split(r"[.:]", text)
        if parts[0] == "terp" and INTERNAL not in parts and not re.search(r"\s", text):
            for name in ENGINE_FUNCTIONS.intersection(parts):
                found.setdefault(node.lineno, name)
    yield from sorted(found.items())


def check_no_raw_connection_access(
    app_root: str | pathlib.Path, *, package: str = "app", owns_engine: bool = False
) -> list[ArchViolation]:
    """Modules never reach the raw DB connection / engine behind the session.

    The runtime write guard (ADR 0015) covers the request ``Session``'s own
    persistence methods, but the bound ``Engine`` / ``Connection`` it exposes can
    issue DML directly -- ``session.get_bind().connect().execute(insert(...))`` or
    ``session.connection().execute(...)`` -- bypassing the audited chokepoint (the F3
    follow-up), and so can the engine a function of the framework returns
    (``get_engine().begin()``). A module must never call ``get_bind`` / ``connection``
    or reach such a function; persist through ``BaseService`` so every write is audited.
    A ``get_bind().connect()`` escape is already caught here at the ``get_bind`` call, and
    raw ``Session`` / engine *construction* (``create_engine`` / ``sessionmaker``) is
    separately banned by ``no_raw_session_construction`` -- so an unrelated ``.connect()``
    on a domain object (a websocket / cache / search client) is deliberately *not* flagged.

    The functions are not asked of a root that *owns_engine*: the framework's own scan of the
    kernel and the command line package, which define them. *package* never decides it,
    since an app names its own directories (``ScanRoot.owns_engine``).
    """
    root = pathlib.Path(app_root)
    violations: list[ArchViolation] = []
    for path in iter_python_files(root):
        tree = parse(path)
        rel = _rel(path, root)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in _ACCESSORS
            ):
                violations.append(
                    ArchViolation(
                        _RULE,
                        rel,
                        node.lineno,
                        f"module calls {node.func.attr!r}() to reach the raw DB "
                        f"connection/engine, {_REMEDY}",
                    )
                )
        if not owns_engine:
            violations.extend(
                ArchViolation(
                    _RULE,
                    rel,
                    line,
                    f"module reaches {name!r}, the framework's own way to the raw DB "
                    f"connection/engine, {_REMEDY}",
                )
                for line, name in _engine_functions(tree)
            )
    return violations


__all__ = ["ENGINE_FUNCTIONS", "check_no_raw_connection_access"]
