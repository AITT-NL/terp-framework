"""Plan whole module writes before touching the app. Roll back ordinary I/O failures."""

from __future__ import annotations

import os
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile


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
    created, replaced, directories = [], [], []
    try:
        # Publish references to new files only after all of them exist.
        for path, data in files.items():
            if path in originals:
                continue
            parent = path.parent
            while not parent.exists():
                directories.append(parent)
                parent = parent.parent
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as out:
                created.append(path)
                out.write(data)
        for path, old in originals.items():
            if files[path] != old:
                _replace(path, files[path])
                replaced.append(path)
    except OSError:
        for path in reversed(replaced):
            _replace(path, originals[path])
        for path in created:
            path.unlink()
        for directory in sorted(directories, key=lambda p: -len(p.parts)):
            directory.rmdir()
        raise
