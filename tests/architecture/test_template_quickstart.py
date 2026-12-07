"""The template's quickstart is commands that can work, written the way the app needs them.

`template/README.md` opened with `copier copy gh:AITT-NL/terp-framework/template ./my-app`.
Copier reads `gh:owner/repo` as a repository and the rest as part of its name, so the very
first command a developer without Studio ran failed with "repository not found", and the
public site copied it. The next two commands were wrong in quieter ways: `terp check` ran a
`terp` that `uv sync` installs into the app's own `.venv`, not onto `PATH`, and nothing wrote
`authz-surface.json`, which the template pins, so the app's first CI run was red. The
generated app's own README already ran `terp` through `uv run` and wrote the surface; the
README one level up, the one people copy from, did neither.

This gate cannot prove the commands work against GitHub: that needs a network and a
release. It holds the three mistakes that were made, each read from the template itself
rather than restated here, so a template that stops pinning the surface stops requiring the
step.
"""

from __future__ import annotations

import pathlib
import re
import tomllib

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_TEMPLATE = _REPO_ROOT / "template"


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
