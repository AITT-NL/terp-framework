"""The release's check of the published template decides what it reads correctly (ADR 0237).

``tools/check_published_template.py`` runs against GitHub, PyPI and npm, so the release runs it
for real. These hold the decisions it makes on what it reads: which release an update starts
from, what counts as a conflict, what the answers file records, how it changes the README's
block, and that a registry which never serves the release is a refusal that names it.
"""

from __future__ import annotations

import pathlib
import sys
import urllib.error

import pytest

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "tools"))

import check_published_template as check

_LISTING = "\n".join(
    f"{index:040x}\trefs/tags/{tag}"
    for index, tag in enumerate(["v0.9.0", "v0.10.0", "v0.49.0", "v0.50.0", "v0.51.0", "v1.0.0", "experiment"])
)


def test_an_update_starts_from_the_newest_release_before_this_one_by_version_not_by_text() -> None:
    assert check.previous_release(_LISTING, "v0.51.0") == "v0.50.0"
    # "v0.10.0" sorts before "v0.9.0" as text; as a version it is the newer one.
    assert check.previous_release(_LISTING, "v0.11.0") == "v0.10.0"
    assert check.previous_release(_LISTING, "v0.9.0") is None, "the first release updates from nothing"


def test_a_tag_that_is_not_a_release_is_refused() -> None:
    with pytest.raises(check.Refusal, match="not a release tag"):
        check.release("v0.51")


def test_a_conflict_marker_or_a_rejected_hunk_is_a_conflict(tmp_path) -> None:
    (tmp_path / "merged.py").write_text("a = 1\n", encoding="utf-8")
    (tmp_path / "inline.py").write_text("<<<<<<< before updating\na = 1\n=======\na = 2\n>>>>>>> after updating\n", encoding="utf-8")
    (tmp_path / "quoted.md").write_text("A line that mentions <<<<<<< in passing.\n", encoding="utf-8")

    found = check.conflicts(tmp_path, ["merged.py", "inline.py", "quoted.md", "pyproject.toml.rej", "gone.py"])

    assert found == ["inline.py", "pyproject.toml.rej"]


def test_the_answers_file_is_read_for_its_top_level_keys(tmp_path) -> None:
    (tmp_path / ".copier-answers.yml").write_text(
        "# Changes here will be overwritten by Copier\n_commit: v0.51.0\n_src_path: gh:AITT-NL/terp-template\n"
        "project_name: My Terp App\nnested:\n  _commit: not-this\n",
        encoding="utf-8",
    )
    recorded = check.answers(tmp_path)
    assert recorded["_commit"] == "v0.51.0"
    assert recorded["_src_path"] == "gh:AITT-NL/terp-template"


def test_an_app_copier_did_not_render_is_refused(tmp_path) -> None:
    with pytest.raises(check.Refusal, match="copier did not render it"):
        check.answers(tmp_path)


@pytest.mark.parametrize(
    "block",
    [
        ["cd my-app", "uv sync"],
        ["uvx copier copy gh:a/b one", "uvx copier copy gh:a/b two"],
    ],
    ids=["none", "two"],
)
def test_a_block_without_exactly_one_copier_copy_is_refused(block) -> None:
    with pytest.raises(check.Refusal, match="`copier copy` lines"):
        check.with_defaults(block)


def test_defaults_go_to_the_copier_line_and_not_its_comment() -> None:
    block = ["uvx copier copy gh:a/b my-app   # copier copy asks questions", "cd my-app"]
    assert check.with_defaults(block) == [
        "uvx copier copy --defaults gh:a/b my-app   # copier copy asks questions",
        "cd my-app",
    ]


def test_a_registry_that_never_serves_the_release_is_named(monkeypatch) -> None:
    served = {"https://pypi.org/pypi/terp-core/0.51.0/json"}

    class _Answer:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    def urlopen(url, timeout):
        if url in served:
            return _Answer()
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)

    monkeypatch.setattr(check.urllib.request, "urlopen", urlopen)

    with pytest.raises(check.Refusal) as refused:
        check.wait_for_registries("v0.51.0", timeout=0, pause=0)

    message = str(refused.value)
    assert "npm: @terpjs/react-core" in message and "PyPI: terp-cli" in message
    assert "PyPI: terp-core" not in message, "only what is still missing is named"


def test_registries_that_serve_the_release_let_the_check_go_on(monkeypatch) -> None:
    asked: list[str] = []

    class _Answer:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    def urlopen(url, timeout):
        asked.append(url)
        return _Answer()

    monkeypatch.setattr(check.urllib.request, "urlopen", urlopen)

    check.wait_for_registries("v0.51.0", timeout=0, pause=0)

    assert len(asked) == len(check.REGISTRY_PROBES)
    assert all("0.51.0" in url for url in asked)
