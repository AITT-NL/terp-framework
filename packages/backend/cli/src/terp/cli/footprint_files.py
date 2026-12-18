"""The files a module owns and the entries it shares with the rest of the app."""

from __future__ import annotations

import json
import re
from bisect import bisect_left
from pathlib import Path

from terp.arch._ast import parse
from terp.arch.rules._support import _ALLOW_TOKEN_RE, _file_comments
from terp.arch.rules.migrations import (
    _is_revision_file,
    _module_constant,
    _parent_revisions,
)
from terp.arch.rules.structure import _tests_roots


def _files(root, directory):
    return sorted(
        path.relative_to(root).as_posix()
        for path in directory.rglob("*")
        if path.is_file()
        and not path.is_symlink()
        and path.suffix not in {".pyc", ".pyo"}
        and not {"__pycache__", "node_modules", ".pytest_cache"}
        & set(path.relative_to(root).parts)
    )


def _tests(root, package, label):
    paths = []
    for tests in _tests_roots(root / package):
        paths.extend(_files(root, tests / label))
        for pattern in (f"test_{label}.py", f"test_{label}_*.py"):
            paths.extend(
                p.relative_to(root).as_posix()
                for p in tests.glob(pattern)
                if p.is_file()
            )
    return sorted(paths)


def _migration(root, tree):
    history = []
    for path in sorted(tree.versions_path.glob("*.py")):
        if _is_revision_file(path):
            source = parse(path)
            revision = _module_constant(source, "revision")
            parent = _module_constant(source, "down_revision")
            history.append(
                {
                    "file": path.relative_to(root).as_posix(),
                    "revision": revision[0] if revision else None,
                    "parents": list(_parent_revisions(parent[0])) if parent else [],
                }
            )
    return {"label": tree.label, "history": history}


def _json(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _authz(root, module):
    entries = _json(root / "authz-surface.json").get("modules", [])
    return [
        f"authz-surface.json#/modules/{index}"
        for index, entry in enumerate(entries)
        if entry["name"] == module
    ]


def _marker(budget, token, path, line):
    return {"budget": budget, "marker": token, "source": f"{path}:{line}"}


def _backend_markers(root, files):
    for path in files:
        if path.endswith(".py"):
            for line, comment in _file_comments(
                (root / path).read_text(encoding="utf-8")
            ):
                for token in _ALLOW_TOKEN_RE.findall(comment):
                    yield _marker("escape-hatch-budget.json", token, path, line)


# The frontend budget counts markers inside comments, never examples in strings.
_MARKER = re.compile(r"(terp-allow-[a-z0-9-]+)(?::.*)?\s*(?:\*/)?\s*$")


def _nodes(root):
    pending = [root]
    while pending:
        node = pending.pop()
        pending.extend(reversed(node.named_children))
        yield node


def _script_identifiers(root):
    """In classic scripts await can be a binding in non-async functions.

    The TS grammar parses it as an operator, which can turn division into
    a regex literal. Only reclassify real tokens, preserving byte offsets.
    """
    for node in _nodes(root):
        if node.type != "await_expression":
            continue
        if re.match(rb"await\s*=>", node.text):
            yield node.start_byte
            continue
        scope = node.parent
        while scope:
            if scope.type in {
                "function_declaration",
                "function_expression",
                "arrow_function",
                "method_definition",
                "generator_function",
                "generator_function_declaration",
            }:
                if not any(child.type == "async" for child in scope.children):
                    yield node.start_byte
                break
            scope = scope.parent


def _syntax(text, suffix):
    """Parse source as data. Never load a project's JS or TypeScript configuration."""
    from tree_sitter import Language, Parser
    import tree_sitter_typescript as ts

    grammar = (
        ts.language_typescript if suffix in {".ts", ".mts", ".cts"} else ts.language_tsx
    )
    parser = Parser(Language(grammar()))
    source = text.encode()
    root = parser.parse(source).root_node
    if suffix in {".js", ".cjs", ".jsx"} and b"await" in source:
        # An unparenthesized arrow can hide the body until the parameter
        # itself has been reclassified. Bound the extra work to two passes.
        for _ in range(2):
            revised = bytearray(source)
            for offset in _script_identifiers(root):
                revised[offset] = ord("_")
            if revised == source:
                break
            source = bytes(revised)
            root = parser.parse(source).root_node
    return root


def _content(node):
    return (child for child in node.named_children if child.type != "comment")


def _literal(node):
    while node and node.type in {
        "jsx_expression",
        "parenthesized_expression",
        "as_expression",
        "satisfies_expression",
        "non_null_expression",
    }:
        node = next(_content(node), None)
    if node and (
        node.type == "string"
        or (
            node.type == "template_string"
            and not any(
                child.type == "template_substitution" for child in node.named_children
            )
        )
    ):
        return node.text[1:-1].decode()
    return None


def _translations(node, catalog):
    """Only runtime descriptors, references to known ids and Trans tags count."""
    if node.type == "object":
        fields = {}
        for pair in node.named_children:
            if pair.type == "pair":
                key = pair.child_by_field_name("key")
                fields[_literal(key) or key.text.decode()] = pair.child_by_field_name(
                    "value"
                )
        identifier = _literal(fields.get("id"))
        if identifier and ("message" in fields or identifier in catalog):
            yield identifier
    elif node.type in {"jsx_opening_element", "jsx_self_closing_element"}:
        name = node.child_by_field_name("name")
        if name and name.text == b"Trans":
            for attr in node.children_by_field_name("attribute"):
                if attr.type != "jsx_attribute":
                    continue
                children = _content(attr)
                key = next(children, None)
                if (
                    key
                    and key.text == b"id"
                    and (identifier := _literal(next(children, None)))
                ):
                    yield identifier


def _frontend(root, files, module, operations):
    messages = _json(root / "frontend/i18n.json").get("locales", {})
    keys = {key for locale in messages.values() for key in locale.get("messages", {})}
    translations = {
        key for key in keys if key.startswith(module + ".") or key in operations
    }
    markers = []
    for path in files:
        suffix = Path(path).suffix
        if suffix not in {".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs"}:
            continue
        text = (root / path).read_text(encoding="utf-8")
        # Tree-sitter rows count LF. JavaScript has two more line separators.
        separators = [
            m.start() for m in re.finditer(rb"\xe2\x80[\xa8\xa9]", text.encode())
        ]
        for node in _nodes(_syntax(text, suffix)):
            translations.update(_translations(node, keys))
            if node.type == "comment":
                for line, content in enumerate(
                    node.text.decode().splitlines(),
                    node.start_point.row + 1 + bisect_left(separators, node.start_byte),
                ):
                    if match := _MARKER.search(content):
                        markers.append(
                            _marker(
                                "frontend/escape-hatch-budget.json",
                                match[1],
                                path,
                                line,
                            )
                        )
    return sorted(translations), markers


def inventory(root, package, module, tree, graph):
    backend = _files(root, tree.path.parent)
    frontend_root = root / "frontend/src/modules"
    frontend_directory = next(
        (
            path
            for path in frontend_root.glob("*")
            if path.name == module and path.is_dir() and not path.is_symlink()
        ),
        frontend_root / tree.label,
    )
    frontend = _files(root, frontend_directory)
    declarations = graph.declarations(module)
    registry = root / "control_plane/modules" / f"{module}.py"
    authority = [registry.relative_to(root).as_posix()] if registry.is_file() else []
    translations, markers = _frontend(
        root, frontend, module, declarations["operations"]
    )
    regenerate = ["openapi.json"]
    if frontend:
        regenerate.append("frontend/src/routes.gen.d.ts")
    return {
        "module": module,
        "backend": backend,
        "frontend": frontend,
        "tests": _tests(root, package, tree.label),
        "authority": authority,
        "declarations": declarations,
        "translations": translations,
        "tables": sorted(
            t["name"] for t in graph.tables.values() if graph.table_owner(t) == module
        ),
        "migration": _migration(root, tree),
        "mounts": sorted(graph.sources.mounts.get(module, ())),
        "budgets": [*_backend_markers(root, backend), *markers],
        "authz": _authz(root, module),
        "regenerate": regenerate,
    }
