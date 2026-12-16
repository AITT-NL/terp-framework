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
    r"""(?P<comment>//[^\n]*|/\*.*?\*/)|(?P<quote>["'])(?:\\.|(?!(?P=quote))[^\\])*(?P=quote)""",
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
_LINE_TERMINATOR = re.compile(r"[\r\n\u2028\u2029]")
_STATEMENT_END = re.compile(r"""(?:[\w$]|[)\]}"'\x60]|\+\+|--)\Z""")
_OPERAND_PREFIXES = _REGEX_PREFIXES | {"await", "new", "in", "instanceof", "extends"}
_STRING_ID = re.compile(r"""(["'])(.+)\1""", re.S)
_TEMPLATE_CHUNK = re.compile(r"(?:\\[\s\S]|[^\\`$]|\$(?!\{))*(?:(?P<interpolation>\$\{)|`|\\?\Z)")
_DIVISION_OPERAND = re.compile(r"[^\S\r\n\u2028\u2029]*(?!(?:in|instanceof|as|satisfies)\b)[\w$]")


def _js_tokens(text, offset=0, *, interpolation=False):
    previous = "(" if interpolation else None
    before_previous = None
    previous_end = 0
    control_head = False
    function_head = None
    sync_head = False
    type_parameters = 0
    declaration_prefix = False
    function_body = None
    sync_body = False
    sync_arrow_head = False
    sync_arrow_body = False
    async_parameter = False
    annotated_bodies = set()
    predicate_separator = False
    parentheses = []
    braces = []
    await_operand = False
    await_identifier = False
    while match := _JS_TOKEN.search(text, offset):
        after_await = previous == "await" and before_previous != "." and not await_identifier
        if match[0] == "/" and (previous in _REGEX_PREFIXES or after_await):
            regex = _JS_REGEX.match(text, match.start())
            # After an await expression, a regex cannot be followed directly
            # by another operand on the same line. Here await is an identifier.
            if regex and not (after_await and _DIVISION_OPERAND.match(text, regex.end())):
                match = regex
        token = match[0]
        if interpolation and token == "}" and not braces:
            return match.end()
        offset = match.end()
        yield match
        if token == "`":
            while True:
                chunk = _TEMPLATE_CHUNK.match(text, offset)
                yield chunk
                offset = chunk.end()
                if chunk.lastgroup != "interpolation":
                    break
                offset = yield from _js_tokens(text, offset, interpolation=True)
        # Prefix negation still expects an operand. A postfix non-null assertion
        # still ends one. In either case, keep the preceding slash context.
        if match.lastgroup != "comment" and token != "!":
            statement_depth = braces[-1][0] if braces else 0
            in_statement_list = len(parentheses) == statement_depth
            statement_start = in_statement_list and (
                previous in {None, ";"} or (previous == "{" and braces)
            )
            if token in {"function", "export", "default", "async"} and not statement_start:
                statement_start = (
                    in_statement_list
                    and previous not in _OPERAND_PREFIXES
                    and _STATEMENT_END.search(previous) is not None
                    and _LINE_TERMINATOR.search(text, previous_end, match.start()) is not None
                )
            depth = (len(parentheses), len(braces))
            if token == ":" and (previous == ")" or (previous is None and function_body == depth)):
                annotated_bodies.add(depth)
            elif token in {";", ")", "}"} or (token == "=>" and previous != ")"):
                annotated_bodies.discard(depth)
            if token == "function" and (
                statement_start or declaration_prefix or previous in _OPERAND_PREFIXES
                or previous == "async"
            ):
                function_head = depth
                head_declaration = statement_start or declaration_prefix
                sync_head = previous != "async" or (
                    _LINE_TERMINATOR.search(text, previous_end, match.start()) is not None
                )
            elif depth == function_head:
                if token == ":" and not type_parameters:
                    function_head = None
                elif token == "<":
                    type_parameters += 1
                elif token == ">" and type_parameters:
                    type_parameters -= 1
            if token == "(":
                function = depth == function_head and not type_parameters
                kind = (head_declaration, sync_head) if function else None
                # An opening parenthesis in operand position has no async modifier.
                parentheses.append((control_head, kind, previous in _REGEX_PREFIXES))
                if function:
                    function_head = None
            elif token == ")" and parentheses:
                condition, kind, sync_arrow_head = parentheses.pop()
                if kind is not None:
                    function_body = (len(parentheses), len(braces))
                    body_declaration, sync_body = kind
                if condition or kind is not None and body_declaration:
                    token = None
            elif token == "{":
                # A return annotation can contain a type literal in a
                # conditional constraint or after a type predicate's `is`.
                after_type = not predicate_separator and previous not in {
                    ":", "=>", "|", "&", "<", ",", "[", "?", "extends", "keyof",
                }
                function = function_body == depth and after_type
                annotated = depth in annotated_bodies and after_type
                if function:
                    function_body = None
                if annotated:
                    annotated_bodies.remove(depth)
                closes_statement = (
                    function and body_declaration or previous is None
                    or control_head and previous == "catch" or previous in {"try", "finally", "do"}
                )
                has_statements = function or closes_statement or annotated or previous in {"=>", ")"}
                statement_depth = len(parentheses) if has_statements else None
                synchronous = (function and sync_body) or (previous == "=>" and sync_arrow_body)
                if not (function or annotated or previous in {"=>", ")"}):
                    synchronous = braces[-1][2] if braces else False
                braces.append((statement_depth, closes_statement, synchronous))
            elif token == ";" and function_body == depth:
                function_body = None
            elif token == "}" and braces and braces.pop()[1]:
                # The next statement can start with a regex after a block.
                token = None
            elif token == "else" and previous != ".":
                token = None
            sync_arrow_body = token == "=>" and (
                (previous == ")" and sync_arrow_head)
                or (not async_parameter and re.fullmatch(r"[\w$]+", previous or "") is not None)
            )
            async_parameter = (
                previous == "async"
                and _LINE_TERMINATOR.search(text, previous_end, match.start()) is None
            )
            control_head = token in _CONTROL_CONDITIONS and previous != "."
            declaration_prefix = token in {"export", "default", "async"} and (
                statement_start or declaration_prefix
            )
            # In `: asserts is`, `is` is the subject itself. Only a
            # subsequent `is` can introduce a type literal in that case.
            predicate_separator = (
                token == "is"
                and depth in annotated_bodies
                and before_previous in {":", "asserts"}
                and (before_previous, previous) != (":", "asserts")
                and re.fullmatch(r"[\w$]+", previous or "") is not None
            )
            # Grouping preserves the operand context of a simple declaration or return.
            await_identifier = token == "await" and braces and braces[-1][2] and await_operand
            await_operand = (
                token == "return"
                or (token == "=" and before_previous in {"const", "let", "var"})
                or (token == "(" and await_operand)
            )
            before_previous, previous = previous, token
            previous_end = offset
    return len(text)


def _translation_ids(text, catalog_keys):
    tokens = [match[0] for match in _js_tokens(text) if match.lastgroup != "comment"]
    groups = []
    trans_depths = []
    for index, token in enumerate(tokens):
        if token in {"{", "[", "("}:
            groups.append((token, set()))
        elif token in {"}", "]", ")"} and groups:
            opening, properties = groups.pop()
            if opening == "{" and token == "}" and ("message", None) in properties:
                yield from (value for key, value in properties if key == "id")
        elif token == "<Trans":
            trans_depths.append(len(groups))
        elif token == ">" and trans_depths and trans_depths[-1] == len(groups):
            trans_depths.pop()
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
            elif (
                separator == "=" and token == "id"
                and trans_depths and trans_depths[-1] == len(groups)
            ):
                expression = tokens[index + 2 : index + 5]
                if len(expression) == 3 and expression[0] == "{" and expression[2] == "}":
                    literal = _STRING_ID.fullmatch(expression[1])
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
