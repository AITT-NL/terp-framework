"""Plan changes under the app-owned control plane before writing a module."""

from __future__ import annotations

import ast
import io
import tokenize
from pathlib import Path


def registration(text: str, name: str) -> str:
    """Add an explicit import and argument. Leave hand-written expressions alone."""
    tree = ast.parse(text)
    slots = [
        node
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "authority" for t in node.targets)
    ]
    key = "_" + name
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.alias)
            and (node.asname or node.name) == key
            or isinstance(node, ast.Name)
            and node.id == key
        ):
            raise SystemExit(f"control_plane/app_modules.py already uses {key}")
    call = slots[0].value if len(slots) == 1 else None
    if not (
        isinstance(call, ast.Call)
        and ast.unparse(call.func) == "ModuleAuthority.from_modules"
        and not call.keywords
        and all(isinstance(arg, ast.Name) for arg in call.args)
    ):
        raise SystemExit(
            "Cannot edit control_plane/app_modules.py safely. Register files with "
            "authority = ModuleAuthority.from_modules(...) using explicit module names."
        )
    lines = text.splitlines(keepends=True)
    # AST offsets of a Name exclude grouping parentheses. Insert after the
    # last argument's final token so ((_orders)) remains a module, never a tuple.
    segment = ast.get_source_segment(text, call)
    tokens = [
        t
        for t in tokenize.generate_tokens(io.StringIO(segment).readline)
        if t.type
        not in {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.ENDMARKER}
    ]
    token = tokens[-2]
    if token.string == ",":
        token = tokens[-3]
    row, offset = token.end
    index = call.lineno + row - 2
    line = lines[index]
    if row == 1:
        offset += len(line.encode()[: call.col_offset].decode())
    separator = ", " if call.args else ""
    lines[index] = line[:offset] + separator + key + line[offset:]
    lines.insert(
        slots[0].lineno - 1, f"from control_plane.modules import {name} as {key}\n"
    )
    result = "".join(lines)
    ast.parse(result)
    return result


def declarations(name: str) -> str:
    prefix = name.upper()
    actions = ("list", "create", "get", "update", "delete")
    constants = [
        f'{prefix}_{action.upper()} = OperationDefinition("{name}.{action}", "{action.title()} {name.replace("_", " ")}")'
        for action in actions
    ]
    operations = ", ".join(f"{prefix}_{action.upper()}" for action in actions)
    return "\n".join(
        [
            f'"""Authority the app registers for {name}."""',
            "",
            "from terp.core import OperationDefinition",
            "",
            *constants,
            "",
            f"{prefix}_OPERATIONS = ({operations})",
            *(
                f"{prefix}_{kind} = ()"
                for kind in ("PERMISSIONS", "EVENTS", "JOBS", "SCHEDULES")
            ),
            "",
        ]
    )


def plan_authority(root: Path, name: str) -> dict[Path, str]:
    """Legacy and standalone scaffolds still work before the project template upgrade."""
    app = root / "control_plane/app_modules.py"
    if any(p.is_symlink() for p in (app, app.parent, app.parent / "modules")):
        raise SystemExit(
            "refusing to write through a symbolic link under control_plane"
        )
    if not app.is_file():
        return {}
    file = app.parent / "modules" / (name + ".py")
    if file.exists() or file.is_symlink():
        raise SystemExit(f"refusing to overwrite existing control-plane file: {file}")
    return {
        file: declarations(name),
        app: registration(app.read_text(encoding="utf-8"), name),
    }
