"""Release versions stay in lockstep (ADR 0063).

Terp ships as one platform released at one version: every backend distribution
(``packages/backend/**/pyproject.toml``) and every publishable frontend package
(``packages/frontend/*/package.json``) must carry the same version, and the npm packages
must be publishable (not ``private``). The release workflow publishes them all from one
tag — a stray version here would ship a partial, inconsistent release, so the gate fails
it at build time instead.
"""

from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess
import sys
import tomllib

import pytest
import yaml

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

_BACKEND_PYPROJECTS = sorted(
    list(pathlib.Path(_REPO_ROOT / "packages" / "backend").glob("*/pyproject.toml"))
    + list(pathlib.Path(_REPO_ROOT / "packages" / "backend").glob("capabilities/*/pyproject.toml"))
)
_FRONTEND_MANIFESTS = sorted(
    pathlib.Path(_REPO_ROOT / "packages" / "frontend").glob("*/package.json")
)
_TEMPLATE_PYPROJECT = _REPO_ROOT / "template" / "project" / "pyproject.toml.jinja"
#: *Every* manifest a generated app ships, not just the frontend's. The conformance
#: suite pins @terpjs/conformance in a second manifest, and a test that named only the
#: frontend one left it outside the ratchet — where it sat four releases stale until an
#: app installed it. A lockstep guarantee is only as wide as the files it reads.
_TEMPLATE_FRONTEND_MANIFESTS = sorted(
    (_REPO_ROOT / "template" / "project").rglob("package.json.jinja")
)

_RELEASE_VERSION = "0.55.1"


def _pyproject_version(path: pathlib.Path) -> str:
    match = re.search(r'^version = "([^"]+)"', path.read_text(encoding="utf-8"), re.MULTILINE)
    assert match, f"{path} declares no version"
    return match.group(1)


def _pyproject_name(path: pathlib.Path) -> str:
    match = re.search(r'^name = "([^"]+)"', path.read_text(encoding="utf-8"), re.MULTILINE)
    assert match, f"{path} declares no name"
    return match.group(1)


def _pyproject_dependencies(path: pathlib.Path) -> list[str]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    project = data["project"]
    dependencies = list(project.get("dependencies", ()))
    for extra_dependencies in project.get("optional-dependencies", {}).values():
        dependencies.extend(extra_dependencies)
    return dependencies


def _template_dependencies(path: pathlib.Path) -> list[str]:
    """Read quoted requirements from the Jinja template, which is not valid TOML.

    Every quoted string, not only the first on a line: the development group is one line of
    several (`dev = ["pytest>=8.0", ..., "terp-arch==X", "terp-cap-egress==X", ...]`), and its
    pins are held to the release like the rest. The caller keeps only the internal names.
    """
    text = path.read_text(encoding="utf-8")
    return re.findall(r'"([^"\n]+)"', text)


_BACKEND_INTERNAL = {_pyproject_name(path) for path in _BACKEND_PYPROJECTS}
_FRONTEND_INTERNAL = {
    json.loads(path.read_text(encoding="utf-8"))["name"] for path in _FRONTEND_MANIFESTS
}


def test_release_scope_is_nonempty() -> None:
    assert len(_BACKEND_PYPROJECTS) >= 15
    assert len(_FRONTEND_MANIFESTS) == 4


@pytest.mark.parametrize("path", _BACKEND_PYPROJECTS, ids=lambda p: p.parent.name)
def test_backend_distributions_share_the_release_version(path: pathlib.Path) -> None:
    assert _pyproject_version(path) == _RELEASE_VERSION


@pytest.mark.parametrize("path", _BACKEND_PYPROJECTS, ids=lambda p: p.parent.name)
def test_backend_internal_dependencies_are_lockstep_pinned(path: pathlib.Path) -> None:
    for dependency in _pyproject_dependencies(path):
        name = re.split(r"[<>=!~;\\[]", dependency, maxsplit=1)[0]
        if name in _BACKEND_INTERNAL:
            assert dependency == f"{name}=={_RELEASE_VERSION}"


@pytest.mark.parametrize("path", _BACKEND_PYPROJECTS, ids=lambda p: p.parent.name)
def test_backend_distributions_say_where_they_come_from(path: pathlib.Path) -> None:
    """Every wheel names its repository and changelog in ``[project.urls]``.

    The release notes ship inside the terp-core wheel, so they end at the
    *installed* version — the notes for a release an app does not have yet are
    only reachable through the repository. Before these URLs existed, installed
    metadata was silent about where the packages come from, and "read what
    changed before upgrading" started with a search instead of ``pip show``.
    """
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    urls = data["project"].get("urls", {})
    assert urls.get("Repository") == "https://github.com/AITT-NL/terp-framework"
    assert (
        urls.get("Changelog")
        == "https://github.com/AITT-NL/terp-framework/blob/main/CHANGELOG.md"
    )


@pytest.mark.parametrize("path", _FRONTEND_MANIFESTS, ids=lambda p: p.parent.name)
def test_frontend_packages_say_where_they_come_from(path: pathlib.Path) -> None:
    """The npm packages carry the same provenance pointer as the wheels."""
    data = json.loads(path.read_text(encoding="utf-8"))
    repository = data.get("repository") or {}
    assert repository.get("url") == "git+https://github.com/AITT-NL/terp-framework.git"


def test_template_backend_dependencies_are_lockstep_pinned() -> None:
    for dependency in _template_dependencies(_TEMPLATE_PYPROJECT):
        name = re.split(r"[<>=!~;\\[]", dependency, maxsplit=1)[0]
        if name in _BACKEND_INTERNAL:
            assert dependency == f"{name}=={_RELEASE_VERSION}"


@pytest.mark.parametrize("path", _FRONTEND_MANIFESTS, ids=lambda p: p.parent.name)
def test_frontend_packages_share_the_release_version_and_are_publishable(
    path: pathlib.Path,
) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["version"] == _RELEASE_VERSION
    assert data.get("private") is not True, f"{data['name']} must be publishable"
    assert data.get("publishConfig", {}).get("access") == "public"


@pytest.mark.parametrize("path", _FRONTEND_MANIFESTS, ids=lambda p: p.parent.name)
def test_frontend_internal_dependencies_are_lockstep_ranged(path: pathlib.Path) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    for dependencies_key in ("dependencies", "devDependencies", "peerDependencies"):
        for name, range_ in data.get(dependencies_key, {}).items():
            if name in _FRONTEND_INTERNAL:
                assert range_ == f"^{_RELEASE_VERSION}"


@pytest.mark.parametrize(
    "path", _TEMPLATE_FRONTEND_MANIFESTS, ids=lambda p: p.parent.name
)
def test_template_frontend_dependencies_are_lockstep_pinned(path: pathlib.Path) -> None:
    """Exact, as the backend's are. The template's first ``npm install`` has no lock to hold
    it, so with ``^0.55.0`` an app created after 0.55.1 came out got that frontend on a
    0.55.0 backend, and its first ``platform-install`` was red."""
    text = path.read_text(encoding="utf-8")
    for name in _FRONTEND_INTERNAL:
        match = re.search(rf'"{re.escape(name)}": "([^"]+)"', text)
        if match:
            assert match.group(1) == _RELEASE_VERSION


def test_every_template_manifest_is_covered() -> None:
    """The parametrisation above must actually reach every manifest.

    Named paths are how the conformance manifest went stale unnoticed. Discovery closes
    that, but discovery that quietly finds nothing is the same hole with fewer symptoms,
    so the count is asserted: a new manifest joins the ratchet or this fails.
    """
    names = {path.parent.name for path in _TEMPLATE_FRONTEND_MANIFESTS}
    assert {"frontend", "conformance"} <= names, names


def test_the_conformance_package_publishes_runnable_javascript() -> None:
    """@terpjs/conformance ships compiled JS, unlike its source-publishing siblings.

    react-core and contract are imported by an app's Vite build, which compiles
    TypeScript, so exporting ``./src/index.ts`` costs them nothing. This package is
    imported by Playwright's runner from inside ``node_modules``, where Node refuses to
    strip types outright — a raw-TypeScript export is not merely unidiomatic there, it
    is unloadable, and the failure lands in a consuming app's CI ("No tests found")
    rather than in this repo, whose own suite imports ``../src`` and never notices.
    """
    path = _REPO_ROOT / "packages" / "frontend" / "conformance" / "package.json"
    data = json.loads(path.read_text(encoding="utf-8"))

    entry = data["exports"]["."]
    assert entry["default"].endswith(".js"), entry
    assert entry["types"].endswith(".d.ts"), entry
    assert data["main"].endswith(".js"), data["main"]
    assert data["types"].endswith(".d.ts"), data["types"]

    # The build is what makes those paths exist, and ``prepack`` is what makes a publish
    # run it — without the hook the manifest would promise a dist that a hand-rolled
    # ``npm publish`` never produced, which is a worse failure than the one being fixed.
    assert data["scripts"]["prepack"] == "npm run build"
    assert "dist" in data["files"]


def test_changelog_records_the_release_version() -> None:
    changelog = (_REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## {_RELEASE_VERSION}" in changelog


def test_each_version_appears_under_exactly_one_heading() -> None:
    """No version may open twice, and no subsection may open twice inside one.

    Presence was the only thing asserted here, and presence is not structure: while branches
    wrote in the changelog themselves (until ADR 0286), merging main into one of them
    routinely left a whole duplicate ``## <version>`` section — its entries intact
    and its heading repeated — or the same ``### Fixed`` opened twice inside one section. A
    reader then finds half the release notes under a second copy of the heading they already
    read, and the release ships notes that describe the version twice and completely once.

    The mirrors are held to this file by ``test_cli_guide`` and ``test_vendored_core``, so
    checking the root document covers all three.
    """
    changelog = (_REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")

    versions = re.findall(r"^## (\d+\.\d+\.\d+)", changelog, re.MULTILINE)
    duplicates = sorted({version for version in versions if versions.count(version) > 1})
    assert not duplicates, f"version headings that appear more than once: {duplicates}"

    for version in versions:
        body = changelog.split(f"## {version}", 1)[1].split("\n## ", 1)[0]
        subsections = re.findall(r"^### (.+)$", body, re.MULTILINE)
        repeated = sorted({name for name in subsections if subsections.count(name) > 1})
        assert not repeated, f"{version}: subsections opened more than once: {repeated}"


#: The subsection vocabulary a release section may use. Keep a Changelog's five, plus the
#: one this project added for a change that refuses a posture an existing app may hold.
#:
#: Two of these are LOAD-BEARING rather than decorative, and that is the whole reason this
#: is a closed set. A release that closes a defect a deployment may be carrying today, and
#: a release that will refuse a configuration an app already has, are the two kinds where
#: the cost of not reading the notes is unbounded — and they were the two the channel could
#: not mark. `terp guide changelog --since <version>` now leads every section with these
#: two by name, and the published GitHub release body is the tag's own section rather than
#: generated commit subjects. Both read the spelling, so a release that says "Security
#: fixes" or "Breaking changes" is a release whose most important half silently stops
#: being findable.
_CHANGELOG_SUBSECTIONS: frozenset[str] = frozenset(
    {
        "Added",
        "Changed",
        "Deprecated",
        "Fixed",
        "Removed",
        # A defect in the platform that a deployment may be carrying right now.
        "Security",
        # A change that refuses a posture an existing app may already hold — the thing a
        # green gate on the OLD version cannot warn anyone about.
        "Upgrade notes",
    }
)

#: Subsection headings that predate the vocabulary, by the release that carries them. A
#: ratchet, not an exemption: the list only shrinks, and an entry whose release no longer
#: carries that heading fails, so it cannot quietly become a second vocabulary.
_LEGACY_SUBSECTIONS: dict[str, frozenset[str]] = {
    "0.2.0": frozenset({"Upgrading from 0.1.0"}),
}


def _changelog_subsections() -> dict[str, list[str]]:
    """``{version: [subsection heading, ...]}`` for every release section."""
    changelog = (_REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    matches = list(re.finditer(r"^## (\d+\.\d+\.\d+)", changelog, re.MULTILINE))
    sections: dict[str, list[str]] = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(changelog)
        body = changelog[match.end() : end]
        sections[match.group(1)] = re.findall(r"^### (.+)$", body, re.MULTILINE)
    return sections


def test_the_release_notes_use_the_declared_subsection_vocabulary() -> None:
    """A classification nothing checks is a classification nothing can be built on.

    `Security` and `Upgrade notes` are read by name in two places now — the `--since`
    renderer leads with them, and the published release body is the authored section —
    so a release that spells either of them differently loses exactly the half a reader
    upgrading most needs. Everything else in the set is Keep a Changelog's.
    """
    offenders = {
        version: sorted(
            name
            for name in names
            if name not in _CHANGELOG_SUBSECTIONS
            and name not in _LEGACY_SUBSECTIONS.get(version, frozenset())
        )
        for version, names in _changelog_subsections().items()
    }
    unexpected = {version: names for version, names in offenders.items() if names}
    assert not unexpected, (
        "release-note subsections outside the declared vocabulary "
        f"({sorted(_CHANGELOG_SUBSECTIONS)}): {unexpected}. Two of those names are read "
        "by tooling, so the set is closed — use `### Security` for a defect a deployment "
        "may be carrying today and `### Upgrade notes` for a change that refuses a "
        "posture an existing app may already hold."
    )


def test_a_release_note_opens_a_declared_subsection() -> None:
    """The type in a note's file name becomes its heading, so the two lists are one (ADR 0286)."""
    settings = tomllib.loads((_REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    kinds = settings["tool"].get("towncrier", {}).get("type", [])
    assert {kind["name"] for kind in kinds} == _CHANGELOG_SUBSECTIONS


def test_the_legacy_subsection_allowlist_only_shrinks() -> None:
    """An allowlist entry that outlived its subject is how a ratchet rots."""
    sections = _changelog_subsections()
    stale = {
        version: sorted(names - set(sections.get(version, [])))
        for version, names in _LEGACY_SUBSECTIONS.items()
    }
    lingering = {version: names for version, names in stale.items() if names}
    assert not lingering, (
        f"these legacy subsection allowances no longer match the changelog: {lingering} "
        "— remove them"
    )


def test_the_release_workflow_publishes_the_authored_notes() -> None:
    """The one subscribable channel must carry what the release actually says.

    `--generate-notes` publishes commit subjects since the previous tag. That is a
    different document from the one this repository writes, and the difference is the
    whole classification: the `### Security` narrative explaining a defect a deployment
    may be carrying reaches nobody watching releases, while the commit titles do.
    """
    workflow = (_REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(
        encoding="utf-8"
    )
    # Comment lines are excluded on purpose: the step explains itself by naming the flag
    # it no longer passes, and a check that could not tell an explanation from an
    # invocation would make the reasoning unwritable next to the code it is about.
    commands = "\n".join(
        line for line in workflow.splitlines() if not line.lstrip().startswith("#")
    )
    assert "--notes-file" in commands, (
        "the GitHub release body must be the tag's own CHANGELOG section (--notes-file), "
        "not generated commit subjects"
    )
    assert "--generate-notes" not in commands, (
        "--generate-notes is back: the authored release notes stop reaching the only "
        "channel a consumer can subscribe to"
    )


#: A stand-in for ``gh``: it logs what it was asked and answers as GitHub does. The lookup of
#: a Release by tag gives its id, or a 404 body and a failure; creating a Release for a tag
#: that has one is refused with a 422.
_FAKE_GH = """#!/usr/bin/env bash
echo "$*" >> "$GH_LOG"
case "$1 $2" in
  "api repos/example/framework/releases/tags/v9.9.9")
    if [ "$RELEASE_EXISTS" = "1" ]; then echo 4242; exit 0; fi
    echo '{"message":"Not Found","status":"404"}'; exit 1 ;;
  "release create")
    if [ "$RELEASE_EXISTS" = "1" ]; then
      echo "HTTP 422: Release.tag_name already exists" >&2; exit 1
    fi
    cp release-notes.md "$NOTES_SEEN"; exit 0 ;;
  "release edit") cp release-notes.md "$NOTES_SEEN"; exit 0 ;;
esac
echo "the stand-in was asked something the step should not ask: $*" >&2; exit 64
"""

_BASH = shutil.which("bash")


def _publish_release(tmp_path: pathlib.Path, **answers: str) -> tuple[int, str, list[str], str]:
    """The workflow's own Release step under ``bash -e``, against the stand-in, in a tree
    whose CHANGELOG has a ``9.9.9`` section: exit code, output, what it asked ``gh``, and the
    notes it handed over."""
    workflow = yaml.safe_load(
        (_REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    )
    steps = workflow["jobs"]["github-release"]["steps"]
    (step,) = [s for s in steps if s.get("name") == "Create the GitHub Release"]
    work = tmp_path / "work"
    work.mkdir(parents=True)
    (work / "CHANGELOG.md").write_text(
        "# Changelog\n\n## 9.9.9 \u2014 2026-11-11\n\n### Security\n\n"
        "- A defect a deployment may carry.\n\n## 9.9.8 \u2014 2026-11-10\n\n- Older.\n",
        encoding="utf-8",
    )
    fake = tmp_path / "bin" / "gh"
    fake.parent.mkdir()
    fake.write_text(_FAKE_GH, encoding="utf-8")
    fake.chmod(0o755)
    log, seen = tmp_path / "gh.log", tmp_path / "notes-seen.md"
    log.write_text("", encoding="utf-8")
    seen.write_text("", encoding="utf-8")
    script = tmp_path / "step.sh"
    script.write_text(step["run"], encoding="utf-8")
    done = subprocess.run(  # noqa: S603 - the workflow's own step, against a stand-in
        [str(_BASH), "-e", str(script)],
        cwd=work,
        env={
            "PATH": f"{fake.parent}:/usr/bin:/bin",
            "GH_LOG": str(log),
            "NOTES_SEEN": str(seen),
            "GITHUB_REF_NAME": "v9.9.9",
            "GITHUB_REPOSITORY": "example/framework",
            **answers,
        },
        capture_output=True,
        text=True,
        check=False,
    )
    return (
        done.returncode,
        done.stdout + done.stderr,
        log.read_text(encoding="utf-8").splitlines(),
        seen.read_text(encoding="utf-8"),
    )


_needs_bash = pytest.mark.skipif(
    sys.platform != "linux" or _BASH is None,
    reason="the step is a bash script, run as the release runs it: on Linux",
)


@_needs_bash
def test_a_tag_with_no_release_gets_one_with_its_changelog_section(
    tmp_path: pathlib.Path,
) -> None:
    code, said, asked, notes = _publish_release(tmp_path, RELEASE_EXISTS="0")
    assert code == 0, said
    assert asked[-1] == (
        "release create v9.9.9 --title Terp v9.9.9 --notes-file release-notes.md --verify-tag"
    )
    assert "### Security" in notes and "Older." not in notes


@_needs_bash
def test_a_release_made_together_with_the_tag_is_given_the_changelog_section(
    tmp_path: pathlib.Path,
) -> None:
    """The Releases page makes the Release with the tag and fills it with generated commit
    subjects. The step skipped a Release that existed, so 0.41.0's carried those and not its
    section. It now gives that Release the tag's own section, the Security narrative with it."""
    code, said, asked, notes = _publish_release(tmp_path, RELEASE_EXISTS="1")
    assert code == 0, said
    assert asked[1:] == ["release edit v9.9.9 --title Terp v9.9.9 --notes-file release-notes.md"]
    assert not any(line.startswith("release create") for line in asked)
    assert "### Security" in notes and "A defect a deployment may carry." in notes
    assert "now the tag's CHANGELOG section" in said


#: Every in-repo consumer of a published Terp package — the apps, which are not published
#: themselves and so are invisible to the lockstep checks above.
_IN_REPO_CONSUMERS = sorted(
    path for path in (_REPO_ROOT / "apps").rglob("package.json") if "node_modules" not in path.parts
)


def test_in_repo_consumers_are_discovered() -> None:
    """Discovery that quietly finds nothing is a hole with no symptoms."""
    names = {path.parent.name for path in _IN_REPO_CONSUMERS}
    assert {"workbench", "frontend"} <= names, names


@pytest.mark.parametrize("path", _IN_REPO_CONSUMERS, ids=lambda p: p.parent.name)
def test_in_repo_consumers_track_the_workspace(path: pathlib.Path) -> None:
    """An app in this repo must resolve the workspace, never a published release.

    `^0.10.0` means `>=0.10.0 <0.11.0` for a 0.x version, so a range pinned to the
    version in hand STOPS matching the workspace the moment the platform bumps — and npm
    resolves it the only other way it can, by downloading the previous release from the
    registry. The workbench spent the 0.11.0 bump doing exactly that: `npm ci` wrote
    `apps/workbench/node_modules/@terpjs/react-core` at 0.10.0 from the registry, and the
    type-check failed on the two components added since. Nothing above caught it, because
    every check up there reads the manifests of the PUBLISHED packages and the workbench is
    not one.

    The failure mode that did not happen is the reason this is a test and not a fixed
    range: the visual baselines are recorded FROM the workbench. A silent fall back to the
    last release means re-recording captures the OLD component library, and the diff looks
    like an intended change rather than a stale dependency.

    `*` is the fix, and it is what the example app already does: these apps are private,
    never published, and exist to exercise the code in this tree. A caret range on a
    workspace sibling expresses a compatibility claim nobody consumes.
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    for section in ("dependencies", "devDependencies", "peerDependencies"):
        for name, declared in data.get(section, {}).items():
            if name in _FRONTEND_INTERNAL:
                assert declared in {"*", f"^{_RELEASE_VERSION}"}, (
                    f"{path.relative_to(_REPO_ROOT)}: {name} is {declared!r} — an in-repo app "
                    f"must track the workspace ('*') or the current release "
                    f"('^{_RELEASE_VERSION}'), or npm silently installs the previous release "
                    f"from the registry at the next bump"
                )

# --------------------------------------------------------------------------- #
# The manual-publish dropdown                                                   #
# --------------------------------------------------------------------------- #
#
# `release.yml`'s `workflow_dispatch` lists every backend distribution by path, so a
# maintainer can create a brand-new PyPI project or backfill one whose upload failed
# mid-release. The list is hand-maintained and, until this pair of assertions, held by
# nothing: the parametrisation above reads discovered manifests for *versions* and never
# for this list. The stated direction is more decomposition into capabilities, so the
# list grows — and the failure surfaces at the worst possible moment, when a release is
# already half-published and the missing distribution is the one that cannot be pushed.

_RELEASE_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "release.yml"


def _dispatch_package_options() -> list[str]:
    document = yaml.safe_load(_RELEASE_WORKFLOW.read_text(encoding="utf-8"))
    # YAML 1.1 reads a bare `on:` as the boolean True, which is what PyYAML hands back
    # for a workflow's trigger block. Accept either spelling rather than depending on
    # which one the loader chose.
    triggers = document.get("on", document.get(True))
    assert triggers, f"{_RELEASE_WORKFLOW.name} declares no triggers"
    return list(triggers["workflow_dispatch"]["inputs"]["package"]["options"])


def _discovered_package_paths() -> list[str]:
    return sorted(
        path.parent.relative_to(_REPO_ROOT).as_posix() for path in _BACKEND_PYPROJECTS
    )


def test_the_manual_publish_dropdown_offers_every_backend_distribution() -> None:
    """A distribution the dropdown cannot name cannot be created or backfilled.

    0.19.0 shipped partially published and uninstallable for exactly this shape of
    reason — a new distribution stopping the release with its siblings already live.
    Trusted publishing cannot pre-register a not-yet-existing project, so the *only*
    path for a brand-new package is this dropdown, and the moment it is missing an
    entry the recovery route is editing a workflow under release pressure.
    """
    missing = sorted(
        set(_discovered_package_paths()) - set(_dispatch_package_options())
    )
    assert missing == [], (
        "these backend distributions ship a pyproject.toml but release.yml's "
        f"workflow_dispatch cannot publish them: {missing} — add each to "
        "`on.workflow_dispatch.inputs.package.options`"
    )


def test_the_manual_publish_dropdown_offers_nothing_that_moved() -> None:
    """The other direction, for the same reason `test_codeowners` checks it: a stale
    option is indistinguishable from a live one until someone selects it, and the moment
    someone selects it is the moment a release is already going wrong."""
    stale = sorted(set(_dispatch_package_options()) - set(_discovered_package_paths()))
    assert stale == [], (
        "release.yml offers these paths for publication and no pyproject.toml lives "
        f"there: {stale} — the distribution moved or was withdrawn, so drop the option"
    )


def test_the_dropdown_lists_each_distribution_once() -> None:
    options = _dispatch_package_options()
    duplicates = sorted({option for option in options if options.count(option) > 1})
    assert duplicates == [], (
        f"release.yml lists these paths more than once: {duplicates}"
    )


def _releasing_table_names() -> set[str]:
    """Every distribution the publisher table in ``docs/RELEASING.md`` names."""
    text = (_REPO_ROOT / "docs" / "RELEASING.md").read_text(encoding="utf-8")
    start = text.index("| Kernel & tooling | Capabilities |")
    table = text[start : text.index("\n\n", start)]
    return set(re.findall(r"`(terp-[a-z0-9-]+)`", table))


def test_the_publisher_table_names_every_backend_distribution() -> None:
    """Each distribution needs a trusted publisher before its first tag, and the table in
    docs/RELEASING.md is the list a maintainer sets them up from. It still lacked
    `terp-cap-mfa` after that capability had been published: a list kept by hand drifts
    the moment nothing reads it back."""
    assert _releasing_table_names() == _BACKEND_INTERNAL, (
        "docs/RELEASING.md's publisher table and the backend pyproject.toml files disagree: "
        f"missing {sorted(_BACKEND_INTERNAL - _releasing_table_names())}, "
        f"extra {sorted(_releasing_table_names() - _BACKEND_INTERNAL)}"
    )
