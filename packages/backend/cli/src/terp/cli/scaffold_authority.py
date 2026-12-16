"""Plan changes under the app-owned control plane before writing a module."""

from __future__ import annotations

import ast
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
    # Append at the closing parenthesis without replacing the existing arguments or comments.
    index = call.end_lineno - 1
    line = lines[index]
    end = len(line.encode()[: call.end_col_offset - 1].decode())
    prefix = line[:end]
    if call.args:
        arg = call.args[-1]
        if arg.end_lineno == call.end_lineno:
            before = len(line.encode()[: arg.end_col_offset].decode())
            prefix = prefix[:before] + ", " + key + prefix[before:]
        else:
            row = lines[arg.end_lineno - 1]
            pos = len(row.encode()[: arg.end_col_offset].decode())
            if not row[pos:].lstrip().startswith(","):
                lines[arg.end_lineno - 1] = row[:pos] + "," + row[pos:]
            prefix = f"    {key},\n" + prefix
    elif call.lineno == call.end_lineno:
        prefix += key
    else:
        prefix = f"    {key},\n" + prefix
    lines[index] = prefix + line[end:]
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
        raise SystemExit("refusing to write through a symbolic link under control_plane")
    if not app.is_file():
        return {}
    file = app.parent / "modules" / (name + ".py")
    if file.exists() or file.is_symlink():
        raise SystemExit(f"refusing to overwrite existing control-plane file: {file}")
    return {
        file: declarations(name),
        app: registration(app.read_text(encoding="utf-8"), name),
    }
