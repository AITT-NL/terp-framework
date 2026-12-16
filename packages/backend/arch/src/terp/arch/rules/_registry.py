"""Resolve direct catalog imports without executing any app code (ADR 0243)."""

from __future__ import annotations

import ast
import pathlib

from terp.arch._ast import parse


def _registry_declared_names(registry: pathlib.Path) -> frozenset[str]:
    """Names a control-plane file declares at top level.

    Simple assignments (``BILLING_READ = Permission(...)``), annotated assignments,
    and names imported into the registry (e.g. the kernel's ``VIEWER``) all count —
    the registry is the single place an app's authority vocabulary is spelled out.
    """
    tree = parse(registry)
    declared: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    declared.add(target.id)
                elif isinstance(target, ast.Tuple | ast.List):
                    declared.update(
                        element.id
                        for element in target.elts
                        if isinstance(element, ast.Name)
                    )
        elif (
            isinstance(node, ast.AnnAssign)
            and node.value is not None
            and isinstance(node.target, ast.Name)
        ):
            declared.add(node.target.id)
        elif isinstance(node, ast.ImportFrom):
            declared.update(alias.asname or alias.name for alias in node.names)
    return frozenset(declared)


class Registry:
    """Map a local name back to its original control-plane module and member."""

    def __init__(self, root: pathlib.Path, tree: ast.Module):
        self.base = root.parent
        self.imports_permissions = False
        self.names: dict[ast.Name, str] = {}
        self.declared: dict[pathlib.Path, frozenset[str]] = {}
        self._visit(tree, {})

    def _visit(self, node, names, enclosing=None):
        # A local import cannot change the meaning of a decorator in a sibling
        # function. Decorators and default arguments execute in the outer scope.
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            # A class body supplies names to decorators and defaults, but
            # methods close over the nearest non-class namespace.
            outer = names if enclosing is None else enclosing
            local = outer.copy()
            parent = outer if isinstance(node, ast.ClassDef) else None
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.stmt):
                    self._visit(child, local, parent)
                else:
                    self._visit(child, names, enclosing)
            return
        if isinstance(node, ast.Name):
            self.names[node] = names.get(node.id, "")
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.imports_permissions |= (
                        alias.name == "control_plane.permissions"
                    )
                    first = alias.name.split(".")[0]
                    names[alias.asname or first] = alias.name if alias.asname else first
            elif isinstance(node, ast.ImportFrom) and not node.level:
                for alias in node.names:
                    self.imports_permissions |= (
                        node.module == "control_plane.permissions"
                        or (
                            node.module == "control_plane"
                            and alias.name == "permissions"
                        )
                    )
                    names[alias.asname or alias.name] = f"{node.module}.{alias.name}"

        for child in ast.iter_child_nodes(node):
            self._visit(child, names, enclosing)

    def problem(self, reference: ast.expr) -> str | None:
        parts = []
        while isinstance(reference, ast.Attribute):
            parts.append(reference.attr)
            reference = reference.value
        if not isinstance(reference, ast.Name):
            return None
        # A later import can rebind the same alias after a decorator has run.
        full = ".".join([self.names[reference], *reversed(parts)])
        if not full.startswith("control_plane."):
            return None
        module, _, member = full.rpartition(".")
        path = self.base.joinpath(*module.split("."))
        registry = path.with_suffix(".py")
        if path.is_dir() and not registry.is_file():
            registry = path / "__init__.py"
        if registry not in self.declared:
            self.declared[registry] = (
                _registry_declared_names(registry)
                if registry.is_file()
                else frozenset()
            )
        if member not in self.declared[registry]:
            file = registry.relative_to(self.base).as_posix()
            return f"Reference {member!r} does not resolve in {file}. Import it from its declaring file."
        return None
