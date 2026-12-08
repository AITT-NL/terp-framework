"""Recognise data-only work and literal SQLAlchemy table snapshots in an index history."""

import ast
import re


def dotted(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return dotted(node.value) + "." + node.attr
    return ""


# Constructors emitted for table declarations and ordinary Alembic column operations.
_TYPES = {
    "Column",
    "String",
    "Integer",
    "Boolean",
    "Enum",
    "JSON",
    "Uuid",
    "DateTime",
    "Text",
    "ForeignKeyConstraint",
    "PrimaryKeyConstraint",
    "ForeignKey",
    "text",
    "MetaData",
    "Table",
    "Index",
}


def ordinary(call: ast.Call, sa: str, receiver: str) -> bool:
    name = dotted(call.func)
    return (
        bool(sa)
        and name in {sa + "." + kind for kind in _TYPES}
        or bool(receiver)
        and name == receiver + ".f"
        or name == "sqlmodel.sql.sqltypes.AutoString"
    )


def snapshot_columns(node: ast.expr, table_var: str) -> ast.Constant | None:
    prefix = table_var + ".c."
    name = dotted(node)
    if name.startswith(prefix) and "." not in name[len(prefix) :]:
        return ast.Constant(name[len(prefix) :])
    return None


def snapshot_indexes(fn: ast.FunctionDef, table: str, sa: str) -> list[tuple[str, ast.List, dict]] | None:
    """Only unconditional Index declarations on the Table actually returned can preserve evidence."""
    table_var = ""
    found = []
    if fn.decorator_list or not fn.body or not isinstance(fn.body[-1], ast.Return):
        return None
    for stmt in fn.body[:-1]:
        calls = [node for node in ast.walk(stmt) if isinstance(node, ast.Call)]
        if any(not ordinary(call, sa, "") for call in calls):
            return None
        if isinstance(stmt, ast.Expr):
            call = stmt.value
            if isinstance(call, ast.Constant):
                continue
            if not isinstance(call, ast.Call) or dotted(call.func) != sa + ".Index":
                return None
            name, *cols = call.args or [None]
            columns = [snapshot_columns(col, table_var) for col in cols]
            if isinstance(name, ast.Constant) and all(col is not None for col in columns):
                found.append((name.value, ast.List(elts=columns), {k.arg: k.value for k in call.keywords}))
        elif (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
            and isinstance(stmt.value, ast.Call)
        ):
            call = stmt.value
            if dotted(call.func) == sa + ".MetaData" and not table_var:
                continue
            if (
                not table_var
                and dotted(call.func) == sa + ".Table"
                and call.args
                and isinstance(call.args[0], ast.Constant)
                and call.args[0].value == table
                and not call.keywords
            ):
                table_var = stmt.targets[0].id
                continue
            return None
        elif (
            isinstance(stmt, ast.For)
            and isinstance(stmt.iter, (ast.List, ast.Tuple))
            and isinstance(stmt.target, ast.Name)
            and stmt.target.id != table_var
            and not stmt.orelse
            and len(stmt.body) == 1
            and isinstance(stmt.body[0], ast.Expr)
            and isinstance(stmt.body[0].value, ast.Call)
            and dotted(stmt.body[0].value.func) == sa + ".Index"
        ):
            continue  # These declarations cannot remove the unconditional one.
        else:
            return None
    return (
        found
        if table_var and isinstance(fn.body[-1].value, ast.Name) and fn.body[-1].value.id == table_var
        else None
    )


# Data statements may move rows around while the old unique index continues to enforce
# its key. Reject calls to SQL functions, compound statements and unrecognised grammar.
_SELECT = r"SELECT [a-z_. ,]+ FROM [a-z_]+(?: [a-z_]+)?(?: JOIN [a-z_]+ [a-z_]+ ON [a-z_.]+ = [a-z_.]+(?: AND [a-z_.]+ = [a-z_.]+)*)?"
_UPDATE = r"UPDATE [a-z_]+ SET [a-z_]+ = :[a-z_]+"
_FILTER = r"[a-z_.]+ (?:= (?::[a-z_]+|[a-z_.]+)|IS (?:NOT )?NULL|IN \('[a-z_]+'(?:, '[a-z_]+')*\))"
_DML = re.compile(rf"(?:{_SELECT}|{_UPDATE})(?: WHERE {_FILTER}(?: AND {_FILTER})*)?")


def data_only(stmt: ast.stmt, binds: set[str], sa: str) -> bool:
    """A read or update through a known bind, including a loop over query results."""
    if not isinstance(stmt, (ast.Assign, ast.Expr, ast.For, ast.If)):
        return False
    nodes = list(ast.walk(stmt))
    if any(
        isinstance(n, (ast.stmt, ast.NamedExpr))
        and not isinstance(n, (ast.Assign, ast.Expr, ast.For, ast.If))
        for n in nodes
    ):
        return False
    # The bind and imported module may only be used as the receivers we check below.
    # Otherwise an assignment could give a database object an innocent local alias.
    protected = {sa, "next", *binds}
    allowed_uses = set()
    for call in (n for n in nodes if isinstance(n, ast.Call)):
        if isinstance(call.func, ast.Name) and call.func.id == "next":
            allowed_uses.add(call.func)
        if isinstance(call.func, ast.Attribute) and (
            dotted(call.func) in {sa + ".text", sa + ".JSON", *(bind + ".execute" for bind in binds)}
        ):
            allowed_uses.add(call.func.value)
    for node in nodes:
        if isinstance(node, ast.Name) and node.id in protected and node not in allowed_uses:
            return False
        if not isinstance(node, ast.Call):
            continue
        name = dotted(node.func)
        if name in {"next", sa + ".JSON", sa + ".text"}:
            continue
        if isinstance(node.func, ast.Attribute):
            if node.func.attr == "columns" and isinstance(node.func.value, ast.Call):
                continue
            if node.func.attr == "get" and isinstance(node.func.value, ast.Name):
                continue
        if name not in {bind + ".execute" for bind in binds} or not node.args:
            return False
        sql = node.args[0]
        if isinstance(sql, ast.Call) and isinstance(sql.func, ast.Attribute) and sql.func.attr == "columns":
            sql = sql.func.value
        if not (
            isinstance(sql, ast.Call)
            and dotted(sql.func) == sa + ".text"
            and len(sql.args) == 1
            and isinstance(sql.args[0], ast.Constant)
            and isinstance(sql.args[0].value, str)
            and _DML.fullmatch(sql.args[0].value)
        ):
            return False
    return True
