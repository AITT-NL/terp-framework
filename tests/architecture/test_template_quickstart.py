"""The template's quickstart is commands that can work, written the way the app needs them.

`template/README.md` opened with `copier copy gh:AITT-NL/terp-framework/template ./my-app`.
Copier reads `gh:owner/repo` as a repository and the rest as part of its name, so the very
first command a developer without Studio ran failed with "repository not found", and the
public site copied it. The next two commands were wrong in quieter ways: `terp check` ran a
`terp` that `uv sync` installs into the app's own `.venv`, not onto `PATH`, and nothing wrote
`authz-surface.json`, which the template pins, so the app's first CI run was red. The
generated app's own README already ran `terp` through `uv run` and wrote the surface; the
README one level up, the one people copy from, did neither.

The release proves the commands against GitHub: `tools/check_published_template.py` runs this
block against the template repository it has just published (ADR 0237). This gate holds, before
any release, the mistakes that were made, each read from the template itself rather than
restated here, so a template that stops pinning the surface stops requiring the step. It also
holds the block to what that check needs: the repository the release publishes, one
`copier copy`, and nothing that runs until it is stopped.
"""

from __future__ import annotations

import pathlib
import re
import sys
import tomllib

import yaml

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_TEMPLATE = _REPO_ROOT / "template"
_RELEASE = _REPO_ROOT / ".github" / "workflows" / "release.yml"

sys.path.insert(0, str(_REPO_ROOT / "tools"))
import check_published_template as check_tool


def _quickstart() -> list[str]:
    """The command lines of the first bash block under "## Use it", comments dropped."""
    text = (_TEMPLATE / "README.md").read_text(encoding="utf-8")
    section = text.split("## Use it", 1)[1]
    block = re.search(r"```bash\n(.*?)```", section, re.DOTALL)
    assert block, "template/README.md has no bash block under '## Use it'"
    lines = [line.split("#", 1)[0].strip() for line in block.group(1).splitlines()]
    return [line for line in lines if line]


def _pinned() -> list[str]:
    raw = (_TEMPLATE / "project" / "pyproject.toml.jinja").read_text(encoding="utf-8")
    match = re.search(
        r"^\[tool\.terp\.verify\]\n(?:.*\n)*?pinned = (\[.*?\])", raw, re.MULTILINE
    )
    assert match, "the template's pyproject no longer has [tool.terp.verify] pinned"
    return tomllib.loads(f"pinned = {match.group(1)}")["pinned"]


def test_no_copier_source_names_a_folder_inside_a_github_repository() -> None:
    sources = [
        word
        for line in _quickstart()
        if "copier copy" in line
        for word in line.split()
        if word.startswith("gh:")
    ]
    for source in sources:
        assert source.count("/") == 1, (
            f"`{source}`: copier reads gh:owner/repo and takes the rest as the repository's "
            "name, so a folder inside a repository is 'repository not found'"
        )


def test_every_terp_command_runs_through_uv_run() -> None:
    bare = [
        line
        for line in _quickstart()
        for command in line.split("&&")
        if command.split()[:1] == ["terp"]
    ]
    assert not bare, (
        f"{bare}: `uv sync` installs terp into the app's .venv, not onto PATH; "
        "write `uv run terp ...`"
    )


def test_a_pinned_authz_surface_is_written_before_the_gate_runs() -> None:
    if "authz-surface" not in _pinned():
        return
    lines = _quickstart()
    writes = [
        i
        for i, line in enumerate(lines)
        if "--format surface" in line and "authz-surface.json" in line
    ]
    gate = [
        i
        for i, line in enumerate(lines)
        if "terp check" in line or "terp verify" in line
    ]
    assert writes, (
        "the template pins authz-surface, so the app's CI is red until authz-surface.json "
        "exists; the quickstart must write it (terp inspect access ... --format surface)"
    )
    assert not gate or writes[0] < gate[0], (
        "authz-surface.json is written after the gate runs"
    )


def test_the_copier_source_is_the_repository_the_release_publishes() -> None:
    """The release pushes the template to one repository and checks the quickstart against it;
    a quickstart naming any other source is one no release ever proves."""
    published = yaml.safe_load(_RELEASE.read_text(encoding="utf-8"))["env"]["TEMPLATE_REPOSITORY"]
    sources = [
        word
        for line in _quickstart()
        if "copier copy" in line
        for word in line.split()
        if word.startswith("gh:")
    ]
    assert sources == [f"gh:{published}"], (
        f"the quickstart renders from {sources}, and the release publishes gh:{published}"
    )


def test_the_release_check_runs_this_block_with_one_change() -> None:
    """The check adds ``--defaults`` to the one ``copier copy`` and changes nothing else, and it
    runs the update with the copier the block names."""
    block = check_tool.quickstart((_TEMPLATE / "README.md").read_text(encoding="utf-8"))
    run = check_tool.with_defaults(block)
    changed = [(before, after) for before, after in zip(block, run, strict=True) if before != after]
    assert len(changed) == 1 and "copier copy --defaults gh:" in changed[0][1]
    assert check_tool.copier_command(block) == ["uvx", "copier"]


def test_the_published_repository_carries_the_framework_licence() -> None:
    """``template/`` is the published repository's root (ADR 0237), and a public repository
    without a licence is one nobody may use. Copier renders ``project/`` alone, so an app does
    not receive them."""
    for name in ("LICENSE", "NOTICE"):
        published = (_TEMPLATE / name).read_bytes().replace(b"\r\n", b"\n")
        assert published == (_REPO_ROOT / name).read_bytes().replace(b"\r\n", b"\n"), (
            f"template/{name} is not the framework's {name}; copy it again"
        )


def test_the_block_starts_nothing_that_runs_until_it_is_stopped() -> None:
    """The release check runs the block to its end, so a server in it would hang the release:
    `terp dev` is in the prose after it."""
    assert not [line for line in _quickstart() if "terp dev" in line], (
        "move `uv run terp dev` out of the first bash block under '## Use it'"
    )
