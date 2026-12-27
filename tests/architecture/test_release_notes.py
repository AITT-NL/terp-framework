"""Each change brings its release note as a file of its own (ADR 0286).

A note waits in ``changelog.d/`` until a release. ``tools/release_notes.py write <version>``
then puts the waiting notes into ``CHANGELOG.md`` and its two copies, and removes the files.
These tests hold the gate (a note that would spoil the changelog is refused in its own pull
request), the command, and the check that stops a release with a note still waiting.
"""

from __future__ import annotations

import importlib.util
import pathlib
import shutil
import subprocess
import sys
import types

import pytest

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_TOOL = _REPO_ROOT / "tools" / "release_notes.py"

_CHANGELOG = """\
# Changelog

What changed.

Where the reasons are.

<!-- towncrier release notes start -->

## 9.9.8 — 2026-11-10

### Fixed

- **Older.** It stays as it was.
"""


def _tool() -> types.ModuleType:
    assert _TOOL.is_file(), "nothing turns waiting notes into a release section"
    spec = importlib.util.spec_from_file_location("release_notes", _TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tree(tmp_path: pathlib.Path, notes: dict[str, str]) -> pathlib.Path:
    """A repository with this one's own settings and template, a short changelog and *notes*."""
    root = tmp_path / "tree"
    shutil.copytree(
        _REPO_ROOT / "changelog.d",
        root / "changelog.d",
        ignore=lambda _, names: {n for n in names if n not in {"README.md", "template.md"}},
    )
    shutil.copy(_REPO_ROOT / "pyproject.toml", root)
    for copy in ("packages/backend/core/src/terp/core", "vendor/terp-core/src/terp/core"):
        (root / copy).mkdir(parents=True)
    (root / "CHANGELOG.md").write_text(_CHANGELOG, encoding="utf-8")
    for name, text in notes.items():
        (root / "changelog.d" / name).write_text(text, encoding="utf-8")
    return root


def _contents(root: pathlib.Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_this_repositorys_waiting_notes_can_be_released() -> None:
    problems = _tool().problems(_REPO_ROOT)
    assert problems == [], "\n".join(problems)


@pytest.mark.parametrize(
    ("name", "text", "said"),
    [
        ("a-change.bugfix.md", "**A.** B.\n", "<short-name>.<type>.md"),
        ("a-change.md", "**A.** B.\n", "<short-name>.<type>.md"),
        ("A change.fixed.md", "**A.** B.\n", "<short-name>.<type>.md"),
        ("a-change.fixed.txt", "**A.** B.\n", "<short-name>.<type>.md"),
        ("a-change.fixed.md", " \n", "empty"),
        ("a-change.fixed.md", "- **A.** B.\n", 'without the leading "- "'),
        ("a-change.fixed.md", "**A.** B.\n\n### More\n\nC.\n", "heading"),
    ],
)
def test_a_note_that_would_spoil_the_changelog_is_refused(
    tmp_path: pathlib.Path, name: str, text: str, said: str
) -> None:
    tool = _tool()
    (problem,) = tool.problems(_tree(tmp_path, {name: text}))
    assert problem.startswith(f"changelog.d/{name}: ") and said in problem


def test_a_comment_in_a_code_block_is_not_a_heading(tmp_path: pathlib.Path) -> None:
    note = "**A.** Run this:\n\n```bash\n# once\nterp verify\n```\n"
    tool = _tool()
    assert tool.problems(_tree(tmp_path, {"a-change.upgrade.md": note})) == []


@pytest.mark.parametrize(
    ("before", "after", "said"),
    [
        ("## 9.9.8", "## Unreleased\n\n- **A.** B.\n\n## 9.9.8", "'## Unreleased'"),
        ("## 9.9.8", "## 9.9.9 — unreleased\n\n- **A.** B.\n\n## 9.9.8", "'## 9.9.9 — unreleased'"),
        ("## 9.9.8", "- **A.** B.\n\n## 9.9.8", "'- **A.** B.'"),
        ("<!-- towncrier", "## Unreleased\n\n- **A.** B.\n\n<!-- towncrier", "'## Unreleased'"),
        ("<!-- towncrier", "- **A.** B.\n\n<!-- towncrier", "'- **A.** B.'"),
        ("<!-- towncrier", "**A.** B.\nC.\n\n<!-- towncrier", "'**A.** B.'"),
        ("reasons are.\n", "reasons are.\n - **A.** B.\n", "' - **A.** B.'"),
        ("as it was.\n", "as it was.\n\n## Unreleased\n\n- **A.** B.\n", "'## Unreleased'"),
        # Without its line towncrier writes a release above the title of the file, and below a
        # misplaced one it writes it under an older release.
        ("<!-- towncrier release notes start -->\n\n", "", "it must hold the line"),
        ("<!-- towncrier", "## 9.9.9 — 2026-11-11\n\n- **A.** B.\n\n<!-- towncrier", "it must hold the line"),
    ],
)
def test_an_entry_written_into_the_changelog_itself_is_refused(
    tmp_path: pathlib.Path, before: str, after: str, said: str
) -> None:
    tool = _tool()
    root = _tree(tmp_path, {})
    (root / "CHANGELOG.md").write_text(_CHANGELOG.replace(before, after), encoding="utf-8")
    (problem,) = tool.problems(root)
    assert problem.startswith("CHANGELOG.md: ") and said in problem


def test_one_command_writes_the_release_and_removes_the_notes(tmp_path: pathlib.Path) -> None:
    """The section has the shape the changelog has: a heading for each type, in one order, and an
    entry with its list and its code block indented under its bullet."""
    tool = _tool()
    root = _tree(
        tmp_path,
        {
            "b-change.upgrade.md": "**Add a setting.** Like this:\n\n```toml\n# new\n\nkey = 1\n```\n",
            "b-change.changed.md": "**Second.** With a list:\n\n- one\n- two\n",
            "a-change.changed.md": "**First.** It takes\ntwo lines (ADR 0001).\n",
            "c-change.security.md": "**A hole is closed.** {{ version }} stays as written.\n",
        },
    )
    assert tool.main(["write", "9.9.9"], root) == 0

    text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    title, _, rest = text.partition("## 9.9.9 — ")
    assert title == _CHANGELOG.partition("## 9.9.8")[0]
    date, _, section = rest.partition("\n")
    assert len(date) == len("2026-11-10")
    assert section == (
        "\n### Security\n\n- **A hole is closed.** {{ version }} stays as written.\n"
        "\n### Changed\n\n- **First.** It takes\n  two lines (ADR 0001).\n"
        "\n- **Second.** With a list:\n\n  - one\n  - two\n"
        "\n### Upgrade notes\n\n- **Add a setting.** Like this:\n"
        "\n  ```toml\n  # new\n\n  key = 1\n  ```\n"
        "\n## 9.9.8 — 2026-11-10\n\n### Fixed\n\n- **Older.** It stays as it was.\n"
    )
    for copy in ("packages/backend/core", "vendor/terp-core"):
        assert (root / copy / "src/terp/core/CHANGELOG.md").read_text(encoding="utf-8") == text
    assert sorted(p.name for p in (root / "changelog.d").iterdir()) == ["README.md", "template.md"]
    assert tool.problems(root) == []


def test_a_plain_commit_holds_the_whole_release_wherever_the_command_ran(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A copy left out of the commit is equal on disk, so only CI would see it."""
    tool = _tool()
    root = _tree(tmp_path, {"a-change.fixed.md": "**A.** B.\n"})

    def git(*arguments: str) -> str:
        identity = ("-c", "user.name=A", "-c", "user.email=a@example.invalid")
        return subprocess.run(
            ["git", "-C", str(root), *identity, *arguments], capture_output=True, text=True, check=True
        ).stdout

    git("init", "-q")
    git("add", "-A")
    git("commit", "-qm", "before")
    monkeypatch.chdir(tmp_path)
    assert tool.main(["write", "9.9.9"], root) == 0
    git("commit", "-qm", "release")
    assert git("status", "--porcelain") == ""
    assert "## 9.9.9" in git("show", "HEAD:vendor/terp-core/src/terp/core/CHANGELOG.md")


@pytest.mark.parametrize(
    ("version", "notes", "said"),
    [
        ("9.9.8", {"a-change.fixed.md": "**A.** B.\n"}, "already in CHANGELOG.md"),
        ("v9.9.9", {"a-change.fixed.md": "**A.** B.\n"}, "X.Y.Z"),
        ("9.9.9", {}, "no note"),
        ("9.9.9", {"a-change.fixed.md": "- **A.** B.\n"}, "without the leading"),
    ],
)
def test_a_release_that_cannot_be_right_changes_nothing(
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
    version: str,
    notes: dict[str, str],
    said: str,
) -> None:
    tool = _tool()
    root = _tree(tmp_path, notes)
    before = _contents(root)
    assert tool.main(["write", version], root) == 1
    assert said in capsys.readouterr().err
    assert _contents(root) == before


def test_a_waiting_note_stops_a_release_and_is_named(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tool = _tool()
    root = _tree(tmp_path, {"a-change.fixed.md": "**A.** B.\n"})
    assert tool.main(["check-release"], root) == 1
    said = capsys.readouterr().err
    assert "changelog.d/a-change.fixed.md" in said and "docs/RELEASING.md" in said

    (root / "changelog.d" / "a-change.fixed.md").unlink()
    assert tool.main(["check-release"], root) == 0


def test_the_command_runs_as_the_release_runs_it() -> None:
    done = subprocess.run(
        [sys.executable, str(_TOOL), "--help"], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
    assert "check-release" in done.stdout
