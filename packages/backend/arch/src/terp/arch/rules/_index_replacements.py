"""Prove a unique-index replacement from literal operations in an ordered Alembic history.

A duplicate under the new key would also violate the old key if it contains all the
old columns and its rows satisfy all the old predicate terms on each supported dialect.
Only use an old index while it is still enforced. Unreadable operations lose the evidence.
"""

from __future__ import annotations

import ast
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass

from terp.arch.revisions import revision_depends_on, revision_header
from terp.arch.rules._index_evidence import data_only, ordinary, snapshot_indexes

_IDENT = r"[a-z_][a-z_0-9]*"
# Deliberately small grammar. No SQL comments, expressions, casts or quoted identifiers.
_TERM = re.compile(rf"({_IDENT})\s*(=\s*'(?:[^'\\\x00]|'')*'| IS (?:NOT )?NULL)", re.ASCII)
_DIALECTS = ("postgresql_where", "sqlite_where")


@dataclass(frozen=True)
class _Index:
    table: str
    columns: frozenset[str]
    predicates: tuple[frozenset[tuple[str, str]], ...]

    def covers(self, new: _Index) -> bool:
        return (
            self.table == new.table
            and self.columns <= new.columns
            and all(a <= b for a, b in zip(self.predicates, new.predicates, strict=True))
        )


def _terms(sql: str) -> frozenset[tuple[str, str]] | None:
    terms = set()
    rest = sql.strip()
    while term := _TERM.match(rest):
        column, comparison = term.groups()
        terms.add((column, comparison.strip()))
        rest = rest[term.end() :].lstrip()
        if not rest:
            return frozenset(terms)
        if not rest.startswith("AND "):
            break
        rest = rest[4:].lstrip()
    return None


def _name(node: ast.AST | None, names: dict[str, str]) -> str | None:
    if isinstance(node, ast.Name):
        return names.get(node.id)
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _method(call: ast.Call) -> tuple[str, str]:
    f = call.func
    if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
        return f.value.id, f.attr
    return "", ""


def _text(node: ast.expr, names: dict[str, str], sa: str) -> str | None:
    if (
        isinstance(node, ast.Call)
        and _method(node) == (sa, "text")
        and len(node.args) == 1
        and not node.keywords
    ):
        return _name(node.args[0], names)
    return None


def _definition(
    table: str, cols: ast.expr | None, options: dict, texts: dict[str, str], sa: str
) -> _Index | None:
    if not isinstance(cols, (ast.List, ast.Tuple)) or not cols.elts:
        return None
    columns = [_name(col, {}) for col in cols.elts]
    if any(c is None or not re.fullmatch(_IDENT, c) for c in columns):
        return None
    unique = options.get("unique")
    if (
        not isinstance(unique, ast.Constant)
        or unique.value is not True
        or options.keys() - {"unique", *_DIALECTS}
    ):
        return None
    predicates = []
    for dialect in _DIALECTS:
        terms = frozenset()
        if dialect in options:
            node = options[dialect]
            sql = texts.get(node.id) if isinstance(node, ast.Name) else _text(node, {}, sa)
            terms = _terms(sql or "")
            if terms is None:
                return None
        predicates.append(terms)
    return _Index(table, frozenset(columns), tuple(predicates))


class _UpgradeIndexes:
    def __init__(self, tree: ast.Module, indexes: dict[tuple[str, str], _Index]) -> None:
        self.indexes = indexes
        self.inherited = set(indexes)
        self.binds: set[str] = set()
        self.data_names: set[str] = set()
        self.names: dict[str, str] = {}
        self.texts: dict[str, str] = {}
        self.op = self.sa = ""
        self.candidates: dict[tuple[str, str], set[tuple[int, int]]] = {}
        self.proved: set[tuple[int, int]] = set()
        self.functions: dict[str, ast.FunctionDef] = {}
        # Publish the functions only after the whole module has unambiguous bindings.
        functions = {}
        bound: set[str] = set()
        for stmt in tree.body:
            names = []
            if isinstance(stmt, ast.Import | ast.ImportFrom):
                if isinstance(stmt, ast.ImportFrom) and (stmt.level or not stmt.module):
                    return
                for alias in stmt.names:
                    module = stmt.module if isinstance(stmt, ast.ImportFrom) else alias.name
                    top = module.split(".")[0]
                    if (
                        top not in {"alembic", "sqlalchemy", "sqlmodel"}
                        and top not in sys.stdlib_module_names
                    ):
                        return
                    name = alias.asname or alias.name.split(".")[0]
                    names.append(name)
                    if isinstance(stmt, ast.ImportFrom) and module == "alembic" and alias.name == "op":
                        self.op = name
                    if isinstance(stmt, ast.Import) and module == "sqlalchemy":
                        self.sa = name
                    if name == "sqlmodel" and not (isinstance(stmt, ast.Import) and module == "sqlmodel"):
                        return
            elif isinstance(stmt, ast.FunctionDef):
                if stmt.decorator_list or stmt.args.defaults or stmt.args.kw_defaults:
                    return
                names = [stmt.name]
                functions[stmt.name] = stmt
            elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
                if not all(isinstance(t, ast.Name) for t in targets) or not isinstance(
                    stmt.value, ast.Constant
                ):
                    return
                names = [t.id for t in targets]
                value = _name(stmt.value, {})
                if value is not None:
                    self.names.update(dict.fromkeys(names, value))
            elif not (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant)):
                return
            if (bound | {"*", "next"}).intersection(names) or len(set(names)) != len(names):
                return
            bound.update(names)
        self.functions = functions

    def forget(self) -> None:
        self.indexes.clear()
        self.candidates.clear()

    def operation(self, call: ast.Call, method: str, batch: str | None) -> None:
        receiver, _ = _method(call)
        if any(
            not ordinary(n, self.sa, receiver)
            for n in ast.walk(call)
            if isinstance(n, ast.Call) and n is not call
        ):
            self.forget()
            return
        args = list(call.args)
        opts = {k.arg: k.value for k in call.keywords}

        def take(key: str) -> ast.expr | None:
            return args.pop(0) if args else opts.pop(key, None)

        named = take("index_name")
        if isinstance(named, ast.Call) and _method(named) == (receiver, "f") and len(named.args) == 1:
            named = named.args[0]
        name = _name(named, self.names)
        table = batch or _name(take("table_name"), self.names)
        if not table or not name:
            self.forget()
            return
        key = (table, name)
        # Index names are schema-wide on both dialects. A drop can take effect even if
        # its table_name argument names a different table.
        for other in list(self.indexes):
            if other[1] == name and other != key:
                del self.indexes[other]
                self.candidates.pop(other, None)
        self.inherited.discard(key)
        if method == "drop_index":
            if batch is None and not args and not opts:
                self.proved.update(self.candidates.get(key, ()))
            self.indexes.pop(key, None)
        else:
            columns = take("columns")
            index = _definition(table, columns, opts, self.texts, self.sa)
            if args or index is None:
                self.indexes.pop(key, None)
            else:
                for other, old in self.indexes.items():
                    if batch is None and other in self.inherited and old.covers(index):
                        self.candidates.setdefault(other, set()).add((call.lineno, call.col_offset))
                self.indexes[key] = index
        self.candidates.pop(key, None)

    def statements(self, body: list[ast.stmt], handle: str = "", batch: str | None = None) -> bool:
        for stmt in body:
            if any(isinstance(n, (ast.NamedExpr, ast.Lambda, ast.Yield, ast.Await)) for n in ast.walk(stmt)):
                self.forget()
                return False
            if isinstance(stmt, ast.Pass) or (
                isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant)
            ):
                continue
            if (
                isinstance(stmt, ast.Assign)
                and len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)
            ):
                name = stmt.targets[0].id
                if name in {self.op, self.sa, handle, *self.names, *self.texts, *self.binds}:
                    self.forget()
                    return False
                if (
                    isinstance(stmt.value, ast.Call)
                    and _method(stmt.value) == (self.op, "get_bind")
                    and not (stmt.value.args or stmt.value.keywords)
                ):
                    self.binds.add(name)
                    continue
                text = _text(stmt.value, self.names, self.sa)
                if text is not None:
                    self.texts[name] = text
                    continue
            if isinstance(stmt, ast.With) and len(stmt.items) == 1:
                item = stmt.items[0]
                call = item.context_expr
                if (
                    isinstance(call, ast.Call)
                    and _method(call) == (self.op, "batch_alter_table")
                    and len(call.args) == 1
                    and isinstance(item.optional_vars, ast.Name)
                    and item.optional_vars.id not in {self.op, self.sa, *self.names, *self.texts}
                    and all(
                        k.arg == "copy_from"
                        or k.arg == "schema"
                        and isinstance(k.value, ast.Constant)
                        and k.value.value is None
                        for k in call.keywords
                    )
                ):
                    table = _name(call.args[0], self.names)
                    if table:
                        for k in call.keywords:
                            if k.arg == "copy_from":
                                self.rebuild(table, k.value)
                        if not self.statements(stmt.body, item.optional_vars.id, table):
                            return False
                        continue
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                call = stmt.value
                receiver, method = _method(call)
                if receiver and receiver == (handle or self.op):
                    if method in {"create_index", "drop_index"}:
                        self.operation(call, method, batch)
                        continue
                    if method in {
                        "create_table",
                        "add_column",
                        "create_foreign_key",
                        "create_check_constraint",
                    } or (
                        method == "alter_column"
                        and all(k.arg in {"existing_type", "nullable"} for k in call.keywords)
                    ):
                        if all(
                            ordinary(c, self.sa, receiver)
                            for c in ast.walk(call)
                            if isinstance(c, ast.Call) and c is not call
                        ):
                            continue
            if self.binds and data_only(stmt, self.binds, self.sa):
                stores = {
                    n.id for n in ast.walk(stmt) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
                }
                loads = {
                    n.id for n in ast.walk(stmt) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
                }
                if (
                    not stores & {self.op, self.sa, *self.names, *self.texts, *self.binds}
                    and (loads <= {"next", self.sa, *self.binds, *self.data_names, *stores})
                    and not any(
                        isinstance(n, (ast.Subscript, ast.Attribute)) and isinstance(n.ctx, ast.Store)
                        for n in ast.walk(stmt)
                    )
                ):
                    self.data_names.update(stores)
                    continue
            self.forget()
            # A local rebind or arbitrary helper can also change the meaning of later calls.
            return False
        return True

    def rebuild(self, table: str, source: ast.expr) -> None:
        snapshot = None
        if (
            isinstance(source, ast.Call)
            and isinstance(source.func, ast.Name)
            and not source.args
            and not source.keywords
        ):
            fn = self.functions.get(source.func.id)
            if fn:
                snapshot = snapshot_indexes(fn, table, self.sa)
        if snapshot is None:
            self.forget()
            return
        declared = {
            (table, name): _definition(table, cols, opts, {}, self.sa) for name, cols, opts in snapshot
        }
        for key in list(self.indexes):
            if key[0] == table and self.indexes[key] != declared.get(key):
                del self.indexes[key]
                self.candidates.pop(key, None)


def proven_replacements(sources: Mapping[str, ast.Module]) -> dict[str, set[tuple[int, int]]]:
    """Locations proved safe in one linear history. A missing or ambiguous link gives no proof."""
    children = {}
    revisions = set()
    try:
        for path, source in sources.items():
            header = revision_header(source)
            parent = next(iter(header.parents), None)
            if (
                len(header.parents) > 1
                or revision_depends_on(source) is not None
                or parent in children
                or header.revision in revisions
            ):
                return {}
            revisions.add(header.revision)
            children[parent] = (header.revision, path)
    except ValueError:
        return {}
    order = []
    parent = None
    while parent in children:
        parent, path = children.pop(parent)
        order.append(path)
    if children:
        return {}
    indexes: dict[tuple[str, str], _Index] = {}
    result = {}
    for path in order:
        reader = _UpgradeIndexes(sources[path], indexes)
        upgrade = reader.functions.get("upgrade")
        if upgrade is None or upgrade.decorator_list:
            reader.forget()
        else:
            reader.statements(upgrade.body)
        result[path] = reader.proved
    return result
