"""The files a module owns and the entries it shares with the rest of the app."""

from __future__ import annotations

import json
import re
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
_JS = re.compile(
    r"""(?P<comment>//[^\n]*|/\*.*?\*/)|(?P<quote>["'\x60])(?:\\.|(?!(?P=quote))[^\\])*(?P=quote)""",
    re.S,
)
_MARKER = re.compile(r"(terp-allow-[a-z0-9-]+)(?::.*)?\s*(?:\*/)?\s*$")
_JS_TOKEN = re.compile(_JS.pattern + r"|<Trans\b|=>|\+\+|--|#?[\w$]+|[^\s]", re.S)
_JS_REGEX = re.compile(r"/(?:\\[^\r\n]|\[(?:\\[^\r\n]|[^\]\\\r\n])*\]|[^/\[\\\r\n])+/[a-zA-Z]*")
_REGEX_PREFIXES = {
    None, "(", "[", "{", "=", ":", ",", ";", "?", "~", "+", "-",
    "*", "/", "%", "&", "|", "^", "=>", "return", "throw", "yield", "case",
    "typeof", "void", "delete",
}
_CONTROL_CONDITIONS = {"if", "while", "for", "with", "switch", "catch"}
_STRING_ID = re.compile(r"""(["'])(.+)\1""", re.S)


def _js_tokens(text):
    previous = None
    control_head = False
    parentheses = []
    offset = 0
    while match := _JS_TOKEN.search(text, offset):
        if match[0] == "/" and previous in _REGEX_PREFIXES:
            match = _JS_REGEX.match(text, match.start()) or match
        token = match[0]
        # Prefix negation still expects an operand. A postfix non-null assertion
        # still ends one. In either case, keep the preceding slash context.
        if match.lastgroup != "comment" and token != "!":
            if token == "(":
                parentheses.append(control_head)
            elif token == ")" and parentheses and parentheses.pop():
                # A statement can start with a regex after a control condition.
                token = None
            elif token == "else" and previous != ".":
                token = None
            control_head = token in _CONTROL_CONDITIONS and previous != "."
            previous = token
        yield match
        offset = match.end()


def _translation_ids(text, catalog_keys):
    tokens = [match[0] for match in _js_tokens(text) if match.lastgroup != "comment"]
    groups = []
    trans_depth = None
    for index, token in enumerate(tokens):
        if token in {"{", "[", "("}:
            groups.append((token, set()))
        elif token in {"}", "]", ")"} and groups:
            opening, properties = groups.pop()
            if opening == "{" and token == "}" and ("message", None) in properties:
                yield from (value for key, value in properties if key == "id")
        elif token == "<Trans":
            trans_depth = len(groups)
        elif token == ">" and trans_depth == len(groups):
            trans_depth = None
        elif token in {"id", "'id'", '"id"', "message", "'message'", '"message"'}:
            key = token.strip("\"'")
            separator, *value = tokens[index + 1 : index + 3] or [None]
            literal = _STRING_ID.fullmatch(value[0]) if value and key == "id" else None
            if separator == ":":
                if literal and literal[2] in catalog_keys:
                    yield literal[2]
                if groups and groups[-1][0] == "{" and tokens[index - 1] in {"{", ","}:
                    if key == "message" or literal:
                        groups[-1][1].add((key, literal[2] if literal else None))
            elif separator == "=" and token == "id" and trans_depth == len(groups):
                if literal:
                    yield literal[2]


def _frontend(root, files, module, operations):
    messages = _json(root / "frontend/i18n.json").get("locales", {})
    keys = {key for locale in messages.values() for key in locale.get("messages", {})}
    translations = {
        key for key in keys if key.startswith(module + ".") or key in operations
    }
    markers = []
    for path in files:
        if Path(path).suffix not in {
            ".ts",
            ".tsx",
            ".mts",
            ".cts",
            ".js",
            ".jsx",
            ".mjs",
            ".cjs",
        }:
            continue
        text = (root / path).read_text(encoding="utf-8")
        # A new source-locale descriptor need not have a target catalog entry yet.
        translations.update(_translation_ids(text, keys))
        if "terp-allow-" in text:
            for comment in _js_tokens(text):
                if comment.lastgroup == "comment":
                    start = text.count("\n", 0, comment.start()) + 1
                    for line, content in enumerate(comment[0].splitlines(), start):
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
    frontend = _files(root, root / "frontend/src/modules" / tree.label)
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
