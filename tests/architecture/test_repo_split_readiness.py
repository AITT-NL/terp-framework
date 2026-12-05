"""Repo-split integrity: the units stay decoupled (ADR 0082, ADR 0234).

This repository is the framework (``packages/`` + ``tests/`` + ``apps/`` +
``template/``), its rule catalog and corpus (ADR 0203), and, since ADR 0234, the
contracts more than one program reads, at ``packages/spec/``. The contracts are
still a unit of their own: the ``terp-spec`` / ``@terpjs/spec`` packages, with
their own version and their own ``spec-v*`` release, read by Studio and the runner
without the framework. Terp Studio lives in its own private repository. This
guard fails the build the moment code re-couples them:

* nothing in the framework locates the contracts by repo-relative path — the only
  seam is the ``terp_spec`` accessor / ``@terpjs/spec`` package resolution;
* the contracts package imports nothing from the framework, depends on nothing,
  and reaches nothing outside its own directory;
* nothing in the framework references ``studio/`` at all, and Studio never
  returns as a directory or a workspace member;
* every pin of the contracts (``terp-spec`` in the dev group and in ``terp-cli``,
  ``@terpjs/spec`` in the eslint-boundaries package) names the **same** ``X.Y.Z``,
  the contracts' own ``VERSION``, and both lockfiles resolve it from the
  workspace — "bump the pins with the contracts" is a failing test, not a
  convention.
"""

from __future__ import annotations

import json
import pathlib
import re
import tomllib

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_THIS_FILE = pathlib.Path(__file__).resolve()

# The framework's source + test trees (the unit that stays in this repository).
_FRAMEWORK_TREES = ("packages", "tests", "apps", "template")
_SOURCE_SUFFIXES = {".py", ".js", ".ts", ".tsx", ".jinja"}

# A repo-relative escape to the spec: a pathlib join (`/ "spec"`) or a path-API
# join (`join(..., "spec"...)` / `resolve(..., "spec"...)`). Prose mentions of
# spec/ paths in comments and docstrings are fine — only path *construction* is.
_SPEC_PATH_ESCAPES = re.compile(r'/\s*"spec"|\b(?:join|resolve)\([^)\n]*"spec"')


def _framework_sources() -> list[pathlib.Path]:
    files = []
    for tree in _FRAMEWORK_TREES:
        for path in (_REPO_ROOT / tree).rglob("*"):
            if (
                path.suffix in _SOURCE_SUFFIXES
                and path.is_file()
                and "node_modules" not in path.parts
                and path != _THIS_FILE
            ):
                files.append(path)
    return files


def test_the_framework_never_reaches_into_spec_by_path() -> None:
    offenders = [
        path.relative_to(_REPO_ROOT)
        for path in _framework_sources()
        if _SPEC_PATH_ESCAPES.search(path.read_text(encoding="utf-8", errors="ignore"))
    ]
    assert offenders == [], (
        "the spec is a dependency (terp-spec / @terpjs/spec), never a repo-relative path "
        f"(ADR 0082) — construct it via terp_spec.spec_dir() or @terpjs/spec: {offenders}"
    )


def test_the_framework_never_references_studio() -> None:
    """No framework source may name the `studio/` PATH — an import, a relative reach, a URL.

    Lowercase on purpose, and the message says which form it means. Widening it to catch the
    product name in prose was tried and reverted: 28 sources mention "Studio" in a comment or a
    template today, so the rule this suite actually enforces is about coupling — a path or an
    import that would break when the two repositories separate — and not about a word. A
    capitalised mention in a docstring is not coupling and never was.
    """
    offenders = [
        path.relative_to(_REPO_ROOT)
        for path in _framework_sources()
        if "studio" in path.read_text(encoding="utf-8", errors="ignore")
    ]
    assert offenders == [], (
        "no framework source may name the studio/ path — it is a separately deployed unit "
        f"and a path into it breaks the moment the two repositories split: {offenders}"
    )


_SPEC_ROOT = _REPO_ROOT / "packages" / "spec"
_FRAMEWORK_IMPORT = re.compile(r"^\s*(?:from|import)\s+terp(?:\.|\s|$)", re.MULTILINE)
#: A reach out of the package's own directory: a parent two or more levels up, or a
#: relative step out of it.
_OUTWARD = re.compile(r"\.parents\[[2-9]\]|\.parent\.parent\.parent|[\"']\.\./")


def test_the_contracts_live_in_one_place() -> None:
    """The contracts are the workspace member at packages/spec (ADR 0234), and only that."""
    assert not (_REPO_ROOT / "spec").exists(), (
        "the contracts live at packages/spec (ADR 0234) — a second spec/ directory "
        "would be a copy nobody publishes"
    )
    import terp_spec

    assert pathlib.Path(terp_spec.__file__).resolve().parent.parent == _SPEC_ROOT, (
        "terp_spec must resolve to the workspace member at packages/spec, not to an "
        f"installed release: {terp_spec.__file__} — run `uv sync`"
    )
    assert terp_spec.spec_dir() == _SPEC_ROOT


def test_the_contracts_package_stays_layer_neutral() -> None:
    """No framework import, no dependency, nothing outside its own directory.

    Studio and the runner read these contracts without the framework (ADR 0203,
    ADR 0234). Living in this repository makes a ``from terp...`` one keystroke
    away, so the boundary that a separate repository used to give is held here.
    """
    sources = sorted(p for p in _SPEC_ROOT.rglob("*.py") if "__pycache__" not in p.parts)
    assert sources, "found no Python source under packages/spec — the scan would prove nothing"
    importing = [
        str(p.relative_to(_REPO_ROOT)) for p in sources
        if _FRAMEWORK_IMPORT.search(p.read_text(encoding="utf-8"))
    ]
    assert importing == [], f"the contracts package must not import the framework: {importing}"
    reaching = [
        str(p.relative_to(_REPO_ROOT)) for p in sources
        if _OUTWARD.search(p.read_text(encoding="utf-8"))
    ]
    assert reaching == [], (
        "the contracts package reads only its own directory, so it builds and its suite "
        f"runs from packages/spec alone: {reaching}"
    )
    project = tomllib.loads((_SPEC_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["dependencies"] == [], (
        "terp-spec is data and a dependency-free accessor — it declares no dependency"
    )
    manifest = json.loads((_SPEC_ROOT / "package.json").read_text(encoding="utf-8"))
    declared = [
        key for key in (
            "dependencies", "devDependencies", "peerDependencies", "optionalDependencies",
            "scripts",
        ) if manifest.get(key)
    ]
    assert declared == [], (
        "@terpjs/spec is data only: no dependencies, and no scripts that would run on "
        f"install or publish — {declared}"
    )


def test_studio_is_not_a_workspace_member() -> None:
    assert not (_REPO_ROOT / "studio").exists(), (
        "Terp Studio lives in its own (private) repository — it never returns here"
    )
    root_pyproject = (_REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    root_manifest = (_REPO_ROOT / "package.json").read_text(encoding="utf-8")
    assert "studio" not in root_pyproject and "studio" not in root_manifest, (
        "studio stays outside the uv/npm workspaces (its own repository)"
    )


# --------------------------------------------------------------------------- #
# The contracts' pins: one release, the contracts' own VERSION, in every manifest
# --------------------------------------------------------------------------- #

_RELEASE = re.compile(r"\d+\.\d+\.\d+")


def _contracts_version() -> str:
    import terp_spec

    return terp_spec.spec_version()


def _python_spec_pins() -> dict[str, str]:
    """The ``terp-spec`` release each Python manifest that depends on it names."""
    pins = {}
    for label, path, requirements in (
        ("the dev group", _REPO_ROOT / "pyproject.toml",
         lambda doc: doc["dependency-groups"]["dev"]),
        ("terp-cli", _REPO_ROOT / "packages" / "backend" / "cli" / "pyproject.toml",
         lambda doc: doc["project"]["dependencies"]),
    ):
        named = [
            requirement
            for requirement in requirements(tomllib.loads(path.read_text(encoding="utf-8")))
            if isinstance(requirement, str) and requirement.startswith("terp-spec")
        ]
        assert len(named) == 1, f"{label} must declare terp-spec exactly once, got {named}"
        match = re.fullmatch(r"terp-spec==(\d+\.\d+\.\d+)", named[0])
        assert match, (
            f"{label} must pin one exact release (terp-spec==X.Y.Z, ADR 0086), "
            f"got {named[0]!r}"
        )
        pins[label] = match.group(1)
    return pins


def _js_spec_pin() -> str:
    """The ``@terpjs/spec`` release from the eslint-boundaries manifest."""
    manifest = json.loads(
        (
            _REPO_ROOT
            / "packages"
            / "frontend"
            / "eslint-boundaries"
            / "package.json"
        ).read_text(encoding="utf-8")
    )
    declared = {
        section: manifest.get(section, {}).get("@terpjs/spec", "")
        for section in ("dependencies", "devDependencies", "peerDependencies")
    }
    values = {value for value in declared.values() if value}
    assert values, "eslint-boundaries declares no @terpjs/spec dependency"
    assert len(values) == 1, (
        f"@terpjs/spec is declared inconsistently across sections: {declared}"
    )
    (value,) = values
    assert _RELEASE.fullmatch(value), (
        "@terpjs/spec must pin one exact release (X.Y.Z, ADR 0086), "
        f"got {value!r} — a range would let the two ecosystems drift apart"
    )
    return value


def test_every_spec_pin_names_the_contracts_version() -> None:
    """Every manifest names the contracts' own VERSION (ADR 0234).

    A pin that names another release would resolve that release from a registry
    instead of the workspace, silently, and the framework would check against
    contracts nobody in this repository is reading. ``terp-cli`` matters most: an app
    installs it, and with it the release it names.
    """
    version = _contracts_version()
    pins = {**_python_spec_pins(), "@terpjs/spec in eslint-boundaries": _js_spec_pin()}
    skewed = {label: pin for label, pin in pins.items() if pin != version}
    assert skewed == {}, (
        f"these pins do not name packages/spec/VERSION ({version}): {skewed} — move every "
        "pin with the contracts, in the same change (ADR 0234)"
    )


def test_spec_lockfiles_resolve_the_workspace_member() -> None:
    """Both lockfiles resolve the contracts from packages/spec, never a registry copy."""
    version = _contracts_version()
    lock = tomllib.loads((_REPO_ROOT / "uv.lock").read_text(encoding="utf-8"))
    entries = [p for p in lock.get("package", []) if p.get("name") == "terp-spec"]
    assert entries, "uv.lock carries no terp-spec entry — run `uv lock`"
    assert entries[0].get("version") == version, (
        f"uv.lock resolved terp-spec {entries[0].get('version')!r}, not packages/spec's "
        f"{version} — run `uv lock`"
    )
    assert entries[0].get("source") == {"editable": "packages/spec"}, (
        "terp-spec must resolve from the workspace member at packages/spec (ADR 0234): "
        f"{entries[0].get('source')!r}"
    )
    npm_lock = json.loads(
        (_REPO_ROOT / "package-lock.json").read_text(encoding="utf-8")
    )
    node = npm_lock.get("packages", {}).get("node_modules/@terpjs/spec")
    assert node == {"resolved": "packages/spec", "link": True}, (
        "package-lock.json must link @terpjs/spec to the workspace member at "
        f"packages/spec (ADR 0234), got {node!r} — run `npm install`"
    )
    member = npm_lock.get("packages", {}).get("packages/spec", {})
    assert member.get("name") == "@terpjs/spec" and member.get("version") == version, (
        f"package-lock.json records packages/spec as {member!r}, not @terpjs/spec "
        f"{version} — run `npm install`"
    )
