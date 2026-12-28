"""Which folder ``terp check`` looks at, and whether there is an app in it.

The rules read whatever folder they are given and find nothing wrong in one without Python, so
a check in ``frontend/`` said "app is clean". :func:`missing_app` answers first.
"""

from __future__ import annotations

import os
import pathlib
from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from terp.arch import ScanRoot

#: Folders with Python in them that is not the project's own.
_NOT_ITS_CODE = frozenset({"__pycache__", ".venv", "node_modules"})
#: Folders most rules leave alone, also when one of them is the folder to check.
_NOT_READ = frozenset({"tests", "migrations"})
#: What makes a folder a Python project of its own.
_MANIFESTS = ("pyproject.toml", "setup.py", "setup.cfg")


def gate_root(root: str | pathlib.Path = ".", *, package: str = "app") -> pathlib.Path:
    """Resolve the directory the architecture gate scans, from a CLI ``--root``.

    The gate's unit of scope is the **app package** — the test harness calls
    ``assert_app_clean("app")``, so ``app/`` is what the rules walk. A CLI ``--root``,
    though, is naturally the *project* root (that is where every other ``terp``
    command runs, and the default is ``.``), which also contains code the gate does
    not govern: a standalone ``engine/``, ``conformance/``, tooling scripts. Scanning
    that made the two entry points to the same gate disagree about scope.

    So ``--root`` accepts either: if it contains the app package, the package dir is
    the scan root; otherwise *root* is already the package dir and is used as-is.
    Both spellings then hold the app to exactly the scope ``uv run pytest`` does.
    """
    path = pathlib.Path(root)
    candidate = path / package
    return candidate if candidate.is_dir() else path


def missing_app(
    root: str | pathlib.Path = ".",
    *,
    package: str = "app",
    companions: Sequence[str] = (),
    extra: Sequence[ScanRoot] = (),
) -> str | None:
    """Why there is nothing to check at *root*, or ``None`` when there is.

    The app package counts, from the project or from inside it, when it holds Python. So does a
    package without an app: a folder of a Python project that has no app close by, an importable
    package outside any project, and a folder that holds a named companion. An app that the run
    scans as one of its *extra* roots is not missing.
    """
    folder = _absolute(root)
    scan_root = gate_root(root, package=package)
    named = _is_app(folder, package)
    if not (named and _holds_python(scan_root)):
        problem = f"there is no {_called(package)} in {folder}, so nothing was checked."
        scanned = [_absolute(scan.path) for scan in extra]
        if near := _app_near(folder, package, scanned):
            return (
                f"{problem} There is one in {near}: run the command there, or add `--root {near}`. "
                "To check a package with another name, add `--package <name>`."
            )
        if package != "app" and (near := _app_near(folder, "app", scanned)):
            return f"{problem} There is an app in {near}: to check that, run the command there without `--package`."
        if named or not (_is_package(folder, companions) and _holds_python(folder)):
            return (
                f"{problem} Run the command in the folder that holds `{package}/`, or name that folder "
                "with `--root`. To check a package with another name, add `--package <name>`."
            )
    if scan_root.name in _NOT_READ:
        return (
            f"most rules do not read a folder called `{scan_root.name}`, so nothing was checked. "
            "Run the command in the folder of the package itself."
        )
    return None


def clean_message(root: str | pathlib.Path, *, package: str, extra: Sequence[str]) -> str:
    """The line a green check ends with: every root it scanned, by name."""
    folder = _absolute(root)
    is_app = _is_app(folder, package)
    scanned = ", ".join([package if is_app else folder.name, *extra])
    said = f"terp.arch: {scanned} {'are' if extra else 'is'} clean"
    if is_app:
        return said
    return f"{said}. There is no {_called(package)} in {folder}, so the folder itself was checked"


def _called(package: str) -> str:
    return "app" if package == "app" else f"package `{package}`"


def _absolute(root: str | pathlib.Path) -> pathlib.Path:
    # Not `resolve()`: a link named `app` is the app, whatever the folder behind it is called.
    return pathlib.Path(os.path.abspath(root))


def _is_app(folder: pathlib.Path, package: str) -> bool:
    # A project can stand in a folder called `app` itself: that is not the package.
    return (folder / package).is_dir() or (folder.name == package and not _is_project(folder))


def _is_project(folder: pathlib.Path) -> bool:
    return any((folder / name).is_file() for name in _MANIFESTS)


def _is_package(folder: pathlib.Path, companions: Sequence[str]) -> bool:
    return (
        any(_is_project(place) for place in (folder, *folder.parents))
        or (folder / "__init__.py").is_file()
        or any((folder / name).is_dir() for name in companions)
    )


def _app_near(
    folder: pathlib.Path, package: str, scanned: Sequence[pathlib.Path]
) -> pathlib.Path | None:
    """The folder with the app: *folder*, the project it is a part of, or one directly below those."""
    project = next((place for place in (folder, *folder.parents) if _is_project(place)), folder)
    below = [path for place in (folder, project) for path in sorted(place.glob(f"*/{package}"))]
    for path in (folder / package, project / package, *filter(_can_be_an_app, below)):
        if _holds_python(path) and not any(path.is_relative_to(root) for root in scanned):
            return path.parent
    return None


def _can_be_an_app(path: pathlib.Path) -> bool:
    """Not a part of a package, such as ``orders/app``, and not an app that tests use."""
    home = path.parent
    if home.name in _NOT_ITS_CODE | _NOT_READ:
        return False
    return _is_project(home) or not (home / "__init__.py").is_file()


def _holds_python(folder: pathlib.Path) -> bool:
    for _path, folders, files in folder.walk():
        if any(name.endswith(".py") for name in files):
            return True
        folders[:] = [name for name in folders if name not in _NOT_ITS_CODE]
    return False


__all__ = ["clean_message", "gate_root", "missing_app"]
