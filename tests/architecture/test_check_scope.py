"""``terp check`` in a folder without an app is red, and says where it looked.

It scanned whatever it stood in and printed "app is clean". In ``frontend/`` that is no
Python at all, so somebody in the wrong folder believed the app was checked. The second half
holds what runs the check on purpose without an ``app`` folder: a package of its own.
"""

from __future__ import annotations

import json
import pathlib
import sys

import pytest

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "packages" / "backend" / "cli" / "src"))

from terp.cli import main  # import after sys.path setup

_MANIFEST = '[project]\nname = "example"\nversion = "1"\n'


def _tree(root: pathlib.Path, *files: str) -> None:
    for name in files:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_MANIFEST if path.name == "pyproject.toml" else "", encoding="utf-8")


def _red(*argv: str) -> str:
    with pytest.raises(SystemExit) as refused:
        main(["check", *argv])
    return str(refused.value.code)


@pytest.fixture
def project(tmp_path: pathlib.Path) -> pathlib.Path:
    """A project as the template lays it out, with a second package beside the app."""
    root = tmp_path / "project"
    _tree(
        root,
        "pyproject.toml",
        "app/__init__.py",
        "app/modules/orders/__init__.py",
        "tests/__init__.py",
        "engine/__init__.py",
        "frontend/src/main.tsx",
        "frontend/node_modules/gyp/build.py",
    )
    return root


@pytest.mark.parametrize("folder", ["frontend", "tests", "app/modules/orders", "engine"])
def test_a_wrong_folder_in_a_project_is_red_and_names_the_right_one(
    project: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    folder: str,
) -> None:
    monkeypatch.chdir(project / folder)
    message = _red()
    assert f"there is no app in {project / folder}" in message
    assert f"--root {project}" in message
    assert "clean" not in capsys.readouterr().out
    # The same folder, named from the project.
    monkeypatch.chdir(project)
    assert f"there is no app in {project / folder}" in _red("--root", folder)


def test_a_folder_outside_a_project_is_red(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _tree(tmp_path, "backend/app/main.py", "scripts/run.py", "admin/app/page.tsx")
    monkeypatch.chdir(tmp_path)
    # One folder too high: the app is named, and a folder `app` without Python is not one.
    message = _red()
    assert f"--root {tmp_path / 'backend'}" in message
    assert "admin" not in message
    for folder in ("admin", "scripts", "missing"):
        assert f"there is no app in {tmp_path / folder}" in _red("--root", folder)


@pytest.mark.parametrize(
    ("home", "folder"),
    [
        ("backend", "."),
        ("backend", "frontend"),
        ("backend", "frontend/scripts"),
        ("src", "."),
        ("services/shop", "services"),
    ],
)
def test_an_app_one_folder_down_in_the_project_is_named(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    home: str,
    folder: str,
) -> None:
    _tree(tmp_path, "pyproject.toml", f"{home}/app/modules/orders/router.py", "frontend/scripts/icons.py")
    if home == "backend":  # a project of its own, with an `__init__.py` it does not need
        _tree(tmp_path, "backend/pyproject.toml", "backend/__init__.py")
    assert f"There is an app in {tmp_path / home}" in _red("--root", str(tmp_path / home), "--package", "ap")
    monkeypatch.chdir(tmp_path / folder)
    message = _red()
    assert f"there is no app in {tmp_path / folder}" in message
    assert f"--root {tmp_path / home}" in message
    assert _red("--format", "check-report") == "1"
    report = json.loads(capsys.readouterr().out)
    assert (report["ok"], report["rules"]) == (False, [])
    with pytest.raises(SystemExit) as refused:
        main(["verify", "--only", "architecture"])
    assert refused.value.code == 1


def test_an_app_that_the_project_declares_is_checked_from_the_top(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _tree(tmp_path, "backend/app/main.py")
    (tmp_path / "pyproject.toml").write_text(
        '[tool.terp.arch]\napp_packages = ["backend/app"]\n', encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    main(["check"])
    assert ", app are clean" in capsys.readouterr().out
    # `terp verify` reads the same declaration, so it finds what is wrong in there.
    (tmp_path / "backend/app/modules/orders").mkdir(parents=True)
    (tmp_path / "backend/app/modules/orders/router.py").touch()
    with pytest.raises(SystemExit) as refused:
        main(["verify", "--only", "architecture"])
    assert refused.value.code == 1
    assert "module 'orders' is missing 'models.py'" in capsys.readouterr().err


@pytest.mark.parametrize("root", [".", "app", "tests"])
def test_a_named_package_that_is_not_there_is_red_beside_an_app(
    project: pathlib.Path, monkeypatch: pytest.MonkeyPatch, root: str
) -> None:
    monkeypatch.chdir(project)
    message = _red("--package", "ap", "--root", root)
    assert f"there is no package `ap` in {(project / root).resolve()}" in message
    assert f"There is an app in {project}" in message


def test_a_folder_that_the_rules_skip_is_red(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _tree(tmp_path, "pyproject.toml", "orders/__init__.py", "tests/conftest.py", "migrations/env.py")
    monkeypatch.chdir(tmp_path)
    for name in ("tests", "migrations"):
        for argv in (["--root", name], ["--package", name]):
            assert f"do not read a folder called `{name}`" in _red(*argv)


def test_a_folder_without_python_in_a_package_is_red(tmp_path: pathlib.Path) -> None:
    _tree(tmp_path, "pyproject.toml", "orders/__init__.py", "web/main.ts", "web/node_modules/gyp/build.py")
    assert f"there is no app in {tmp_path / 'web'}" in _red("--root", str(tmp_path / "web"))
    # A folder `app` for something else than Python does not make the package an app.
    _tree(tmp_path, "app/page.tsx")
    assert f"there is no app in {tmp_path}" in _red("--root", str(tmp_path))


@pytest.mark.parametrize("output", ["json", "check-report"])
def test_a_report_without_an_app_is_red_and_claims_no_rule(
    project: pathlib.Path, capsys: pytest.CaptureFixture[str], output: str
) -> None:
    assert _red("--root", str(project / "frontend"), "--format", output) == "1"
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is False
    assert f"there is no app in {project / 'frontend'}" in report["error"]
    assert report["rules"] == []


def test_verify_in_a_folder_without_an_app_is_red(
    project: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(project / "frontend")
    with pytest.raises(SystemExit) as refused:
        main(["verify", "--only", "architecture"])
    assert refused.value.code == 1
    assert "there is no app in" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("argv", "checked"),
    [
        ([], "app"),
        (["--root", "app"], "app"),
        (["--package", "engine"], "engine"),
        (["--root", "engine", "--package", "engine"], "engine"),
    ],
)
def test_the_app_and_a_package_that_is_named_are_checked(
    project: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    checked: str,
) -> None:
    monkeypatch.chdir(project)
    main(["check", *argv])
    assert capsys.readouterr().out == f"terp.arch: {checked} is clean\n"


@pytest.mark.parametrize(
    ("files", "root", "extra"),
    [
        (["pyproject.toml", "orders/__init__.py"], ".", []),
        (["pyproject.toml", "src/orders/__init__.py"], "src", []),
        (["pyproject.toml", "src/orders/__init__.py"], "src/orders", []),
        (["orders/__init__.py"], "orders", []),
        (["app/pyproject.toml", "app/orders/__init__.py"], "app", []),
        (["engine/run.py"], ".", ["--companion", "engine"]),
        # A folder `app` that is a part of the package or of its tests is not an app.
        (["pyproject.toml", "orders/__init__.py", "orders/app/__init__.py", "tests/app/main.py"], ".", []),
    ],
)
def test_a_package_without_an_app_is_checked_and_the_answer_says_so(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    files: list[str],
    root: str,
    extra: list[str],
) -> None:
    _tree(tmp_path, *files)
    monkeypatch.chdir(tmp_path)
    main(["check", "--root", root, *extra])
    said = capsys.readouterr().out
    assert "clean" in said
    assert f"no app in {(tmp_path / root).resolve()}" in said


def test_a_project_with_only_extra_roots_is_checked(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _tree(tmp_path, "engine/run.py")
    (tmp_path / "pyproject.toml").write_text('[tool.terp.arch]\ncompanions = ["engine"]\n', encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    main(["check"])
    assert "engine are clean" in capsys.readouterr().out
    with pytest.raises(SystemExit) as finished:
        main(["verify", "--only", "architecture"])
    assert finished.value.code == 0
