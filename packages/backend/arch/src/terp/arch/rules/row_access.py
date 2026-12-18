"""Row-access rules: every table says who sees and changes its rows (ADR 0238).

The build-time half of the row-access declaration. ``terp.core.RowAccess`` is what the
kernel's read filter and the authority record read, and ``create_app`` refuses a served
table that has not declared one (``terp.core.row_access.row_access_refusal``). This rule
reads the *source*, so it holds every table model the app defines, served or not, and it
sees what the running app cannot: whether a wider answer's reason is a sentence someone
wrote where a reviewer reads it.

It has no opt-out marker. Its way out is its own subject: ``RowAccess.shared(reason=...)``
is the declaration that every caller a module's policy admits sees and changes every row,
and it is visible in the source and in the record, where a marker would be neither.
"""

from __future__ import annotations

import ast
import pathlib
from collections.abc import Iterator

from terp.arch._ast import base_name, iter_python_files, parse
from terp.arch.rules._support import (
    ArchViolation,
    _class_names_reaching,
    _is_table_model_class,
    _rel,
)
from terp.arch.rules.patching import _dotted

_RULE = "tables_declare_row_access"
_RECIPE = "(fix recipe: terp guide ownership)"
_DECLARATION = "row_access"
_TRAIT = "OwnedMixin"

#: The named forms. The two owner forms need the ownership trait; the two wider forms owe
#: a reason, because each says every caller the module's policy admits reads every row.
_FORMS = frozenset({"owner", "owner_writes", "shared", "related"})
#: Where ``RowAccess`` is the kernel's, which the read filter and the record read.
_SOURCES = frozenset({"terp.core", "terp.core.row_access"})
_DOTTED = frozenset(f"{source}.RowAccess" for source in _SOURCES)
_OWNER_FORMS = frozenset({"owner", "owner_writes"})
_REASONED_FORMS = frozenset({"owner_writes", "shared"})

_SPELLING = (
    "row_access: ClassVar[RowAccess] = RowAccess.owner() (only a row's owner sees or "
    "changes it; needs OwnedMixin), RowAccess.owner_writes(reason=...) (everyone the "
    "policy admits reads it, only its owner changes it; needs OwnedMixin) or "
    "RowAccess.shared(reason=...) (everyone the policy admits reads and changes it) or "
    "RowAccess.related(read=...) (declare each relationship path)"
)


def _declared(node: ast.ClassDef) -> tuple[int, ast.expr | None] | None:
    """The line and value of the class body's own ``row_access`` binding, or ``None``.

    Read from the class itself, never a base: the answer is the table's, and one inherited
    from a shared base is an answer nobody gave for this table. The last binding wins, as
    it does when the class body runs; an annotation with no value binds nothing and is
    returned with ``None`` so it is refused as the declaration it is not.
    """
    found: tuple[int, ast.expr | None] | None = None
    for statement in node.body:
        if isinstance(statement, ast.AnnAssign):
            targets: list[ast.expr] = [statement.target]
        elif isinstance(statement, ast.Assign):
            targets = statement.targets
        else:
            continue
        if any(isinstance(target, ast.Name) and target.id == _DECLARATION for target in targets):
            found = (statement.lineno, statement.value)
    return found


def _bindings(tree: ast.Module, name: str) -> Iterator[ast.AST]:
    """Every statement or target in *tree* that binds *name*, in any scope."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            bound = [alias.asname or alias.name.split(".")[0] for alias in node.names]
        elif isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            bound = [node.id]
        elif isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            bound = [node.name]
        elif isinstance(node, ast.arg):
            bound = [node.arg]
        elif isinstance(node, ast.ExceptHandler | ast.MatchAs | ast.MatchStar):
            bound = [node.name or ""]
        elif isinstance(node, ast.MatchMapping):
            bound = [node.rest or ""]
        else:
            continue
        if name in bound:
            yield node


def _kernels(tree: ast.Module) -> frozenset[str]:
    """The holders a ``RowAccess.<form>()`` in *tree* may be spelled through.

    ``RowAccess`` when the file imports it from ``terp.core`` under its own name, and the
    dotted ``terp.core.RowAccess`` when ``terp`` is bound only by importing it, each only
    when nothing else in the file binds the name. A class, an assignment or an import from
    elsewhere that is called ``RowAccess`` is another object, whose ``owner()`` may return
    any form, and the source would say owner-only where the table runs wider.
    """
    kernel: set[str] = set()
    bindings = list(_bindings(tree, "RowAccess"))
    if bindings and all(
        isinstance(node, ast.ImportFrom)
        and node.level == 0
        and node.module in _SOURCES
        and all(alias.name == "RowAccess" for alias in node.names if alias.asname == "RowAccess")
        for node in bindings
    ):
        kernel.add("RowAccess")
    roots = list(_bindings(tree, "terp"))
    if roots and all(
        isinstance(node, ast.Import)
        and all(
            alias.name.split(".")[0] == "terp"
            for alias in node.names
            if (alias.asname or alias.name.split(".")[0]) == "terp"
        )
        for node in roots
    ):
        kernel.update(_DOTTED)
    return frozenset(kernel)


def _form(value: ast.expr | None, kernels: frozenset[str]) -> tuple[str, ast.Call] | str | None:
    """``(form, call)`` when *value* is a ``RowAccess.<form>(...)`` call, else ``None``.

    Matched on the spelling every reader and the record recognise: ``RowAccess`` imported
    from ``terp.core``, or ``terp.core.RowAccess``. An alias is not that spelling. A call
    through a ``RowAccess`` that is not the kernel's returns ``"shadowed"``.
    """
    if not (isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute)):
        return None
    holder = value.func.value
    if not isinstance(holder, ast.Name | ast.Attribute) or base_name(holder) != "RowAccess":
        return None
    if _dotted(holder) not in kernels:
        return "shadowed"
    if value.func.attr not in _FORMS:
        return None
    return value.func.attr, value


def _written_reason(call: ast.Call) -> bool:
    """Whether *call* passes ``reason=`` as a non-empty string literal.

    Adjacent string literals are one constant in the tree, so a sentence split across
    lines is still one literal. A name, an f-string or a call is not a sentence a reviewer
    reads beside the record, so it does not count.
    """
    for keyword in call.keywords:
        if keyword.arg == "reason":
            value = keyword.value
            return (
                isinstance(value, ast.Constant)
                and isinstance(value.value, str)
                and bool(value.value.strip())
            )
    return False


def _refusal(
    node: ast.ClassDef, owned: frozenset[str], kernels: frozenset[str]
) -> tuple[int, str] | None:
    """The line and message refusing *node*'s row access, or ``None`` when it is declared."""
    name = node.name
    declared = _declared(node)
    if declared is None:
        return node.lineno, (
            f"table model {name!r} does not say who sees and changes its rows; declare "
            f"{_SPELLING}, on the class itself. The secure answer is the short one, and "
            f"each wider one says why {_RECIPE}"
        )
    line, value = declared
    form = _form(value, kernels)
    if form == "shadowed":
        return line, (
            f"table model {name!r} declares its row access through a RowAccess that is not "
            f"plainly terp.core's: one reached through another module, or a name this file "
            f"also binds to something else, whose forms may return any answer. Import it as "
            f"`from terp.core import RowAccess` and bind nothing else to that name in this "
            f"file; declare {_SPELLING} {_RECIPE}"
        )
    if not isinstance(form, tuple):
        return line, (
            f"table model {name!r} binds row_access to something other than a call to one "
            f"of its named forms, so the answer is not where the table is and a reviewer "
            f"reading the table cannot see it; declare {_SPELLING} {_RECIPE}"
        )
    kind, call = form
    if kind in _REASONED_FORMS and not _written_reason(call):
        return line, (
            f"table model {name!r} declares RowAccess.{kind}() without a reason written in "
            f"the source; pass reason=\"...\" as a non-empty string literal saying why "
            f"every caller the module's policy admits may read these rows. A name or an "
            f"f-string is not a sentence a reviewer reads beside the record {_RECIPE}"
        )
    reaches = any(base_name(base) in owned for base in node.bases)
    if kind in _OWNER_FORMS and not reaches:
        return line, (
            f"table model {name!r} declares RowAccess.{kind}() but its rows have no owner: "
            f"none of its bases reaches OwnedMixin. Compose OwnedMixin among its bases "
            f"(directly, or through a base class defined in this app), or declare "
            f"RowAccess.shared(reason=...) if every caller the policy admits may read and "
            f"change every row {_RECIPE}"
        )
    if kind == "related" and reaches:
        return line, f"table model {name!r} with OwnedMixin must declare RowAccess.owner or RowAccess.owner_writes {_RECIPE}"
    if kind == "shared" and reaches:
        return line, (
            f"table model {name!r} composes OwnedMixin, so only a row's owner changes it, "
            f"but declares RowAccess.shared(), which says every caller the policy admits "
            f"does; declare RowAccess.owner() (only the owner reads a row) or "
            f"RowAccess.owner_writes(reason=...) (everyone the policy admits reads it) "
            f"{_RECIPE}"
        )
    return None


def check_tables_declare_row_access(
    app_root: str | pathlib.Path, *, package: str = "app"
) -> list[ArchViolation]:
    """Every table model says who sees and changes its rows, in one of three forms.

    A table with owners used to return every row to every reader its module's policy
    admitted, and a table without owners was never decided about at all. So every table
    model declares ``row_access: ClassVar[RowAccess]`` (``terp.core``) on the class itself,
    as a call to one of its named forms:

    * ``RowAccess.owner()`` -- only a row's owner sees or changes it, and the kernel narrows
      every read to the caller's own rows (``seen_by=Roles.ADMIN`` lets a role read every
      row and change only its own). Needs ``OwnedMixin``.
    * ``RowAccess.owner_writes(reason="...")`` -- every caller the policy admits reads every
      row; only its owner changes one. Needs ``OwnedMixin``.
    * ``RowAccess.shared(reason="...")`` -- every caller the policy admits reads and changes
      every row. Refuses ``OwnedMixin``, which keeps a write to the owner.

    Refused: a table with no declaration; one bound to anything but those three calls; a
    wider form whose ``reason`` is not a non-empty string literal; an owner form on a class
    none of whose bases reaches ``OwnedMixin`` through the scanned tree; and ``shared`` on
    one that does. There is no opt-out marker: ``shared(reason=...)`` is the way to say
    "everyone", visible in the source and in the record. The ownership trait is resolved
    by name through the tree, like the sibling rules: a trait reached through a base
    defined outside it is not seen, so name ``OwnedMixin`` among the class's bases.
    ``RowAccess`` must be the kernel's: imported from ``terp.core`` under its own name,
    with nothing else in the file bound to it, or spelled ``terp.core.RowAccess``.
    """
    root = pathlib.Path(app_root)
    owned = _class_names_reaching(root, _TRAIT)
    violations: list[ArchViolation] = []
    for path in iter_python_files(root):
        rel = _rel(path, root)
        tree = parse(path)
        kernels = _kernels(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef) or not _is_table_model_class(node):
                continue
            refusal = _refusal(node, owned, kernels)
            if refusal is not None:
                line, message = refusal
                violations.append(ArchViolation(_RULE, rel, line, message))
    return sorted(violations, key=lambda violation: (violation.path, violation.line))


__all__ = ["check_tables_declare_row_access"]
