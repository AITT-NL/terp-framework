"""Repo-split integrity: the units stay decoupled (ADR 0082, ADR 0235).

This repository is the framework (``packages/`` + ``tests/`` + ``apps/`` +
``template/``), its rule catalog and corpus (ADR 0203), and, since ADR 0235, the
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

# A repo-relative path into the contracts. Prose that names their directory in a comment
# or a docstring is fine, and so is a string a test asserts about a workflow's text; only
# a path *construction* is refused. Two layouts have held them, and both are caught:
#
# * a join onto a segment named spec, the root ``spec/`` of before ADR 0235:
#   ``/ "spec"``, ``join(..., "spec")``, ``resolve(..., 'spec')``;
# * packages/spec in segments: ``root / "packages" / "spec"``, ``join(root, "packages", "spec")``;
# * a path string naming packages/spec, alone or within a longer path:
#   ``Path("packages/spec/VERSION")``, ``resolve(root, "packages/spec")``,
#   ``f"{root}/packages/spec"``;
# * a relative climb to a directory named spec: ``"../../spec/VERSION"``.
_SPEC_JOIN = re.compile(r"""/\s*["']spec["']|\b(?:join|resolve)\([^)\n]*["']spec["']""")
_SPEC_SEGMENTS = re.compile(r"""["']packages["']\s*[/,]\s*["']spec["']""")
_SPEC_PATH_STRING = re.compile(r"""(["'])(?:[^"'\s]*/)?packages/spec(?:/[^"'\s]*)?\1""")
_SPEC_CLIMB = re.compile(r"""(["'])(?:\.\./)+spec(?:/[^"'\s]*)?\1""")
#: What follows a path string a test compares with text rather than opens:
#: ``"packages/spec" not in run``, ``"packages/spec/VERSION" in step``, ``== "..."``.
_COMPARED_AFTER = re.compile(r"(?:[!=]=|(?:not\s+)?in\b)")


def _a_string_assertion(text: str, match: re.Match[str]) -> bool:
    """Whether a path string is the operand of a comparison or a membership test.

    Never after ``/``: ``root / "packages/spec" == other`` builds the path before it
    compares it.
    """
    before, after = text[: match.start()].rstrip(), text[match.end() :].lstrip()
    if before.endswith("/"):
        return False
    return before.endswith(("==", "!=")) or _COMPARED_AFTER.match(after) is not None


def _constructs_a_path_into_the_contracts(text: str) -> bool:
    if _SPEC_JOIN.search(text) or _SPEC_SEGMENTS.search(text):
        return True
    return any(
        not _a_string_assertion(text, match)
        for pattern in (_SPEC_PATH_STRING, _SPEC_CLIMB)
        for match in pattern.finditer(text)
    )


def _framework_sources(root: pathlib.Path = _REPO_ROOT) -> list[pathlib.Path]:
    files = []
    for tree in _FRAMEWORK_TREES:
        for path in (root / tree).rglob("*"):
            if (
                path.suffix in _SOURCE_SUFFIXES
                and path.is_file()
                and "node_modules" not in path.parts
                and path != _THIS_FILE
            ):
                files.append(path)
    return files


def _paths_into_the_contracts(root: pathlib.Path = _REPO_ROOT) -> list[str]:
    """The framework sources under *root* that construct a path into the contracts."""
    return sorted(
        path.relative_to(root).as_posix()
        for path in _framework_sources(root)
        if _constructs_a_path_into_the_contracts(path.read_text(encoding="utf-8", errors="ignore"))
    )


def test_the_framework_never_reaches_into_spec_by_path() -> None:
    offenders = _paths_into_the_contracts()
    assert offenders == [], (
        "the spec is a dependency (terp-spec / @terpjs/spec), never a repo-relative path "
        f"(ADR 0082) — construct it via terp_spec.spec_dir() or @terpjs/spec: {offenders}"
    )


#: Each spelling of a path into the contracts, planted where the scan looks. Every one is
#: refused; the ones below them are not paths, and the scan must leave them alone.
_PLANTED_PATHS = {
    "packages/a/one_string.py": 'VERSION = Path("packages/spec/VERSION").read_text()\n',
    "packages/a/one_string_join.py": 'os.path.join(root, "packages/spec/findings.schema.json")\n',
    "packages/a/one_string_slash.py": "schemas = root / 'packages/spec'\n",
    "packages/a/f_string.py": 'open(f"{root}/packages/spec/VERSION")\n',
    "packages/a/climbs_through_packages.py": 'here / "../../packages/spec/VERSION"\n',
    "tests/segmented.py": 'contracts = root / "packages" / "spec"\n',
    "tests/segmented_join.py": "os.path.join(root, 'packages', 'spec')\n",
    "tests/segmented_parts.py": 'Path(root, "packages", "spec", "VERSION")\n',
    "apps/x/segmented_array.js": 'const at = ["packages", "spec"].join(path.sep);\n',
    "apps/x/resolve.js": 'const spec = path.resolve(root, "packages/spec");\n',
    "apps/x/segmented_resolve.ts": 'path.resolve(root, "packages", "spec", "VERSION");\n',
    "template/climb.ts": 'new URL("../../spec/VERSION", import.meta.url);\n',
    "packages/a/compared_after_building.py": 'assert root / "packages/spec" == there\n',
    "packages/a/root_spec.py": 'here.parents[3] / "spec"\n',
    "packages/a/root_spec_join.py": "join(root, 'spec')\n",
}
_PLANTED_NOT_PATHS = {
    "tests/membership.py": 'assert "packages/spec" not in build["run"]\n'
    'assert "packages/spec/VERSION" in tag\n',
    "tests/equality.py": 'assert step["working-directory"] == "packages/spec"\n',
    "tests/prose.py": '"""The contracts live at packages/spec (ADR 0235)."""\n# see `packages/spec`\n',
    "tests/message.py": 'f"these pins do not name packages/spec/VERSION ({version})"\n',
    "packages/b/package_resolution.js": 'require.resolve("@terpjs/spec/package.json");\n',
    "packages/b/accessor.py": "terp_spec.spec_dir() / 'VERSION'\n",
    "packages/b/near_miss.py": 'root / "packages/specification"\n"packages/spec-x"\n',
}


def test_every_spelling_of_a_path_into_the_contracts_is_refused(tmp_path: pathlib.Path) -> None:
    for name, text in {**_PLANTED_PATHS, **_PLANTED_NOT_PATHS}.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    assert _paths_into_the_contracts(tmp_path) == sorted(_PLANTED_PATHS)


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

# A reach out of the package's own directory. This is the fast floor: the `contracts` job
# of ci.yml is the structural half, and builds, packs and tests a copy of packages/spec
# alone, outside the checkout, where a climb into the repository around the package finds
# none of its files (test_contracts_ci_job).
#
# In its Python: a parent three or more levels above a file, however the chain is spelled
# (``.parents[2]``, ``.parents[1].parent``, ``.parent.parent.parent``, or a walk up the
# ``.parents`` of ``.parent.parent``), a ``..`` segment
# that opens a path string (``".."``, ``"../x"``, ``f"{here}/../x"``), or three nested
# ``dirname`` calls. A ``..`` inside a longer string is data (a fixture's ``"var/../etc"``).
_PARENT_CHAIN = re.compile(r"(?:\.parents?\b(?!\[)|\.parents\[\s*\d+\s*\])+")
_PARENT_STEP = re.compile(r"\.parent(?:s\[\s*(\d+)\s*\])?")
_DOT_DOT = re.compile(r"""["']\.\.["'/\\]|\}[/\\]\.\.["'/\\]""")
_NESTED_DIRNAME = re.compile(r"dirname\(\s*(?:[\w.]+\.)?dirname\(\s*(?:[\w.]+\.)?dirname\(")
#: The manifests the package is built and packed from.
_MANIFESTS = {"pyproject.toml": tomllib.loads, "package.json": json.loads}


def _reaches_out(text: str) -> bool:
    """Whether Python source climbs out of the directory of the file that holds it."""
    if _DOT_DOT.search(text) or _NESTED_DIRNAME.search(text):
        return True
    return any(
        sum(int(index) + 1 if index else 1 for index in _PARENT_STEP.findall(chain.group())) >= 3
        for chain in _PARENT_CHAIN.finditer(text)
    )


def _strings(value: object) -> list[str]:
    """Every string a parsed manifest holds, keys included (hatch's force-include is keyed
    by the source path)."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [found for key, item in value.items() for found in (key, *_strings(item))]
    if isinstance(value, list):
        return [found for item in value for found in _strings(item)]
    return []


def _outside(path: str) -> bool:
    """A path that leaves the directory it is resolved from: a ``..`` segment, or absolute."""
    return ".." in re.split(r"[/\\]", path) or path.startswith(("/", "\\"))


def _reaches_outside_the_package(package: pathlib.Path) -> list[str]:
    """Each Python source of *package* that climbs out of it, and each manifest path that does."""
    found = [
        path.relative_to(package).as_posix()
        for path in sorted(package.rglob("*.py"))
        if "__pycache__" not in path.parts and _reaches_out(path.read_text(encoding="utf-8"))
    ]
    for name, parse in _MANIFESTS.items():
        document = parse((package / name).read_text(encoding="utf-8"))
        found += [f"{name}: {value}" for value in _strings(document) if _outside(value)]
    return found


def test_the_contracts_live_in_one_place() -> None:
    """The contracts are the workspace member at packages/spec (ADR 0235), and only that."""
    assert not (_REPO_ROOT / "spec").exists(), (
        "the contracts live at packages/spec (ADR 0235) — a second spec/ directory "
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
    ADR 0235). Living in this repository makes a ``from terp...`` one keystroke
    away, so the boundary that a separate repository used to give is held here.
    """
    sources = sorted(p for p in _SPEC_ROOT.rglob("*.py") if "__pycache__" not in p.parts)
    assert sources, "found no Python source under packages/spec — the scan would prove nothing"
    importing = [
        str(p.relative_to(_REPO_ROOT)) for p in sources
        if _FRAMEWORK_IMPORT.search(p.read_text(encoding="utf-8"))
    ]
    assert importing == [], f"the contracts package must not import the framework: {importing}"
    reaching = _reaches_outside_the_package(_SPEC_ROOT)
    assert reaching == [], (
        "the contracts package reads only its own directory, so it builds, packs and passes "
        "its suite from a copy of packages/spec alone, as the contracts job of ci.yml runs "
        f"it: {reaching}"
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


#: Each spelling of a reach out of the package, planted in a package of its own. The
#: sources after them stay inside it, or carry ``..`` as data, and are not refused.
_PLANTED_REACHES = {
    "join_dot_dot.py": 'os.path.join(here, "..", "..")\n',
    "parent_parent_dot_dot.py": 'Path(__file__).parent.parent / ".."\n',
    "parents_one_parent.py": "Path(__file__).parents[1].parent / 'README.md'\n",
    "parent_parents_one.py": "Path(__file__).parent.parents[1]\n",
    "parents_two.py": "Path(__file__).resolve().parents[2]\n",
    "parent_thrice.py": "Path(__file__).parent.parent.parent\n",
    "walks_up.py": "for up in Path(__file__).parent.parent.parents: pass\n",
    "dot_dot_slash.py": "open('../VERSION')\n",
    "f_string_dot_dot.py": 'open(f"{here}/../../VERSION")\n',
    "nested_dirname.py": "os.path.dirname(os.path.dirname(os.path.dirname(__file__)))\n",
}
_PLANTED_INSIDE = {
    "tests/conftest.py": "sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))\n",
    "accessor.py": "package = Path(__file__).resolve().parent\nfor c in (package, package.parent): pass\n",
    "fixtures.py": 'mounts = ["var/../etc", "/data/../srv/app"]\nlanded in boundary.parents\nsaid = "..."\n',
}
_PLANTED_PYPROJECT = """\
[project]
name = "terp-spec"
description = "Data only... read a/b."
dependencies = []

[tool.hatch.build.targets.wheel]
packages = ["terp_spec", "../shared"]

[tool.hatch.build.targets.wheel.force-include]
"VERSION" = "terp_spec/VERSION"
"../../X" = "terp_spec/X"
"/etc/hostname" = "terp_spec/hostname"
"""


def test_every_spelling_of_a_reach_out_of_the_package_is_refused(tmp_path: pathlib.Path) -> None:
    for name, text in {**_PLANTED_REACHES, **_PLANTED_INSIDE}.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text(_PLANTED_PYPROJECT, encoding="utf-8")
    (tmp_path / "package.json").write_text(
        json.dumps({"name": "@terpjs/spec", "description": "Data only...",
                    "files": ["VERSION", "../../LICENSE", "docs/../../NOTICE"]}),
        encoding="utf-8",
    )
    assert _reaches_outside_the_package(tmp_path) == [
        *sorted(_PLANTED_REACHES),
        "pyproject.toml: ../shared",
        "pyproject.toml: ../../X",
        "pyproject.toml: /etc/hostname",
        "package.json: ../../LICENSE",
        "package.json: docs/../../NOTICE",
    ]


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


def _js_spec_pin(package: str) -> str:
    """The ``@terpjs/spec`` release one frontend package's manifest names."""
    manifest = json.loads(
        (_REPO_ROOT / "packages" / "frontend" / package / "package.json").read_text(encoding="utf-8")
    )
    declared = {
        section: manifest.get(section, {}).get("@terpjs/spec", "")
        for section in ("dependencies", "devDependencies", "peerDependencies")
    }
    values = {value for value in declared.values() if value}
    assert values, f"{package} declares no @terpjs/spec dependency"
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
    """Every manifest names the contracts' own VERSION (ADR 0235).

    A pin that names another release would resolve that release from a registry
    instead of the workspace, silently, and the framework would check against
    contracts nobody in this repository is reading. ``terp-cli`` matters most: an app
    installs it, and with it the release it names.
    """
    version = _contracts_version()
    manifests = (_REPO_ROOT / "packages" / "frontend").glob("*/package.json")
    readers = sorted(m.parent.name for m in manifests if '"@terpjs/spec"' in m.read_text(encoding="utf-8"))
    assert readers == ["eslint-boundaries", "react-core"], readers
    pins = {**_python_spec_pins(), **{f"@terpjs/spec in {name}": _js_spec_pin(name) for name in readers}}
    skewed = {label: pin for label, pin in pins.items() if pin != version}
    assert skewed == {}, (
        f"these pins do not name packages/spec/VERSION ({version}): {skewed} — move every "
        "pin with the contracts, in the same change (ADR 0235)"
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
        "terp-spec must resolve from the workspace member at packages/spec (ADR 0235): "
        f"{entries[0].get('source')!r}"
    )
    npm_lock = json.loads(
        (_REPO_ROOT / "package-lock.json").read_text(encoding="utf-8")
    )
    node = npm_lock.get("packages", {}).get("node_modules/@terpjs/spec")
    assert node == {"resolved": "packages/spec", "link": True}, (
        "package-lock.json must link @terpjs/spec to the workspace member at "
        f"packages/spec (ADR 0235), got {node!r} — run `npm install`"
    )
    member = npm_lock.get("packages", {}).get("packages/spec", {})
    assert member.get("name") == "@terpjs/spec" and member.get("version") == version, (
        f"package-lock.json records packages/spec as {member!r}, not @terpjs/spec "
        f"{version} — run `npm install`"
    )
