"""Plan whole module writes before touching the app. Roll back ordinary I/O failures."""

from __future__ import annotations

import os
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile


def describe_failure(error: Exception) -> str:
    """Preserve rollback warnings when the CLI converts errors to SystemExit."""
    return "\n".join((str(error), *getattr(error, "__notes__", ())))


def _replace(path: Path, data: bytes) -> None:
    """Replace a shared file without truncating it or following a hard link."""
    with NamedTemporaryFile(dir=path.parent, delete=False) as staged:
        temp = Path(staged.name)
        try:
            staged.write(data)
            staged.close()
            temp.chmod(stat.S_IMODE(path.stat().st_mode))
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def apply_files(root: Path, files: dict[Path, bytes], *, shared=()) -> None:
    """Only explicitly shared paths can be replaced. All payload files are new."""
    originals = {}
    for path in files:
        current = root
        for part in path.relative_to(root).parts:
            current /= part
            if current.is_symlink() or part == "..":
                raise ValueError(f"Refusing an unsafe or symbolic link path: {current}")
            if current != path and current.exists() and not current.is_dir():
                raise NotADirectoryError(str(current))
        if path.exists():
            if path not in shared:
                raise FileExistsError(f"Refusing to overwrite {path}")
            originals[path] = path.read_bytes()
    undo = []
    try:
        # Publish references to new files only after all of them exist.
        for path, data in files.items():
            if path in originals:
                continue
            parent = path.parent
            missing = []
            while not parent.exists():
                missing.append(parent)
                parent = parent.parent
            for directory in reversed(missing):
                directory.mkdir()
                undo.append((Path.rmdir, directory))
            with path.open("xb") as out:
                undo.append((Path.unlink, path))
                out.write(data)
        for path, old in originals.items():
            if files[path] != old:
                _replace(path, files[path])
                undo.append((_replace, path, old))
    except OSError as failure:
        for action, path, *args in reversed(undo):
            try:
                action(path, *args)
            except OSError as cleanup:
                failure.add_note(f"Could not roll back {path}: {cleanup}")
        raise
