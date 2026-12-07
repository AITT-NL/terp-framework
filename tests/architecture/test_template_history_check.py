"""``verify`` refuses a release whose template history cannot extend the published one (ADR 0237).

``tools/check_template_history.py`` runs here against real git repositories. One is shaped like
the framework: ``v0.1.0`` on ``main``, ``v0.2.0`` released from a branch that changed
``template/``, and ``v0.3.0`` tagged on ``main`` after merging that branch, so its first-parent
line skips the branch. The other stands in for the published template repository.

The last test builds both histories with the real ``tools/build_template_repo.sh`` and pushes them
the way ``publish-template`` does. That holds the check to the push it predicts: it refuses where
the push is refused, and passes where the push lands, including after the release is tagged
again the way docs/RELEASING.md says.
"""

from __future__ import annotations

import os
import pathlib
import runpy
import subprocess
import sys

import pytest

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "tools"))

import check_template_history as history

_SCRIPT = _REPO_ROOT / "tools" / "build_template_repo.sh"
_REPOSITORY = "AITT-NL/terp-template"


@pytest.fixture(autouse=True)
def _isolated_git(monkeypatch) -> None:
    """Neither the person's git configuration nor the machine's decides what git does here."""
    for key, value in {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Terp",
        "GIT_AUTHOR_EMAIL": "terp@example.test",
        "GIT_COMMITTER_NAME": "Terp",
        "GIT_COMMITTER_EMAIL": "terp@example.test",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("GIT_CONFIG_COUNT", raising=False)


def _git(cwd: pathlib.Path, *argv: str) -> str:
    return subprocess.run(["git", *argv], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


class _Framework:
    """``v0.1.0`` on main; ``v0.2.0`` on a branch that changed ``template/``; that branch merged
    into main, which changed ``template/`` too, and ``v0.3.0`` tagged on the merge."""

    def __init__(self, root: pathlib.Path) -> None:
        self.root = root
        root.mkdir()
        _git(root, "init", "-q", "-b", "main")
        self._commit("Start the template", {"template/copier.yml": "_subdirectory: project\n"})
        _git(root, "tag", "v0.1.0")
        _git(root, "switch", "-q", "-c", "side")
        self._commit("Change the template on a branch", {"template/side.txt": "side\n"})
        _git(root, "tag", "v0.2.0")
        _git(root, "switch", "-q", "main")
        self._commit("Change the template on main", {"template/main.txt": "main\n"})
        _git(root, "merge", "-q", "--no-ff", "-m", "Merge the branch", "side")
        _git(root, "tag", "v0.3.0")

    def _commit(self, message: str, files: dict[str, str]) -> None:
        for name, text in files.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text, encoding="utf-8")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "-m", message)

    def sha(self, ref: str) -> str:
        return _git(self.root, "rev-parse", f"{ref}^{{commit}}")


def _published(tmp_path: pathlib.Path, source: str | None, tags=(), *, main: bool = True) -> str:
    """A template repository whose main is one commit built from framework commit *source* (no
    trailer when None), with *tags* on it; empty when there is neither."""
    bare = tmp_path / "terp-template.git"
    _git(tmp_path, "init", "-q", "--bare", str(bare))
    if source is not None or tags:
        work = tmp_path / "template-work"
        _git(tmp_path, "init", "-q", "-b", "main", str(work))
        (work / "copier.yml").write_text("_subdirectory: project\n", encoding="utf-8")
        _git(work, "add", "-A")
        trailer = f"\n\n{history.TRAILER}: {source}" if source else ""
        _git(work, "commit", "-q", "-m", f"Start the template{trailer}")
        for tag in tags:
            _git(work, "tag", tag)
        refspecs = [f"refs/tags/{tag}:refs/tags/{tag}" for tag in tags]
        _git(work, "push", "-q", str(bare), *(["refs/heads/main:refs/heads/main"] if main else []), *refspecs)
    return bare.as_uri()


def _work(tmp_path: pathlib.Path, name: str = "work") -> pathlib.Path:
    work = tmp_path / name
    work.mkdir()
    return work


@pytest.fixture
def framework(tmp_path) -> _Framework:
    return _Framework(tmp_path / "terp-framework")


def test_an_empty_template_repository_is_the_first_push(framework, tmp_path) -> None:
    url = _published(tmp_path, None)
    assert history.check(framework.root, url, "v0.3.0", _work(tmp_path)) == f"{url} is empty: v0.3.0 is its first push"


def test_a_repository_nobody_can_read_is_refused_and_named_as_the_setup_step(framework, tmp_path) -> None:
    with pytest.raises(history.Refusal, match="create it, public and empty") as refused:
        history.check(framework.root, (tmp_path / "missing.git").as_uri(), "v0.3.0", _work(tmp_path))
    assert "'The template repository'" in str(refused.value)


def test_a_release_whose_first_parents_pass_through_the_published_main_adds_to_it(framework, tmp_path) -> None:
    url = _published(tmp_path, framework.sha("v0.1.0"), ["v0.1.0"])
    said = history.check(framework.root, url, "v0.3.0", _work(tmp_path))
    assert said == f"v0.3.0's first-parent line passes through {framework.sha('v0.1.0')[:12]}, which {url}'s main was built from"


def test_a_release_run_again_after_its_template_was_published_passes(framework, tmp_path) -> None:
    """A release re-run after a later job failed pushes what is already there: "up to date"."""
    url = _published(tmp_path, framework.sha("v0.3.0"), ["v0.1.0", "v0.2.0", "v0.3.0"])
    assert "passes through" in history.check(framework.root, url, "v0.3.0", _work(tmp_path))


def test_a_release_off_the_published_main_s_line_is_refused_before_anything_publishes(framework, tmp_path) -> None:
    url = _published(tmp_path, framework.sha("v0.2.0"), ["v0.1.0", "v0.2.0"])

    with pytest.raises(history.Refusal) as refused:
        history.check(framework.root, url, "v0.3.0", _work(tmp_path))

    message = str(refused.value)
    assert f"built from framework commit {framework.sha('v0.2.0')[:12]}, the template as of v0.2.0," in message
    assert "not on v0.3.0's first-parent line" in message
    assert "tag v0.3.0 again" in message and "'If verify refuses the template history'" in message


def test_a_release_older_than_the_newest_published_one_by_version_is_refused(framework, tmp_path) -> None:
    # As text "v0.9.0" sorts after "v0.10.0"; as a version it is the older one.
    url = _published(tmp_path, framework.sha("v0.1.0"), ["v0.9.0", "v0.10.0"])
    with pytest.raises(history.Refusal, match="already holds v0.10.0, newer than v0.9.5"):
        history.check(framework.root, url, "v0.9.5", _work(tmp_path))


def test_a_repository_without_main_is_refused(framework, tmp_path) -> None:
    url = _published(tmp_path, framework.sha("v0.1.0"), ["v0.1.0"], main=False)
    with pytest.raises(history.Refusal, match="holds refs/tags/v0.1.0 and no main"):
        history.check(framework.root, url, "v0.3.0", _work(tmp_path))


def test_a_main_no_release_pushed_is_refused(framework, tmp_path) -> None:
    url = _published(tmp_path, None, ["v0.1.0"])
    with pytest.raises(history.Refusal, match="carries no `terp-framework-commit:` trailer"):
        history.check(framework.root, url, "v0.3.0", _work(tmp_path))


def test_a_main_built_from_a_commit_this_checkout_lacks_asks_for_the_whole_history(framework, tmp_path) -> None:
    url = _published(tmp_path, "0123456789abcdef0123456789abcdef01234567", ["v0.1.0"])
    with pytest.raises(history.Refusal, match=r"does not hold\. Check the release out with its whole history"):
        history.check(framework.root, url, "v0.3.0", _work(tmp_path))


def test_a_release_tag_this_checkout_lacks_is_refused_in_git_s_words(framework, tmp_path) -> None:
    url = _published(tmp_path, framework.sha("v0.1.0"), ["v0.1.0"])
    with pytest.raises(history.Refusal, match=r"`git rev-list --first-parent .v0\.4\.0\^\{commit\}.` exited 128"):
        history.check(framework.root, url, "v0.4.0", _work(tmp_path))


def test_a_tag_that_is_not_a_release_is_refused(framework, tmp_path) -> None:
    with pytest.raises(history.Refusal, match="'latest' is not a release tag"):
        history.check(framework.root, _published(tmp_path, None), "latest", _work(tmp_path))


def _as_github(monkeypatch, url: str) -> None:
    """Have git read *url* for the template repository's GitHub address, as the release reads it."""
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{url}.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", f"https://github.com/{_REPOSITORY}.git")


def test_main_reads_the_repository_on_github_and_says_what_the_push_will_do(framework, tmp_path, monkeypatch, capsys) -> None:
    _as_github(monkeypatch, _published(tmp_path, framework.sha("v0.1.0"), ["v0.1.0"]))

    assert history.main(["--repository", _REPOSITORY, "--tag", "v0.3.0", "--framework", str(framework.root)]) == 0

    assert capsys.readouterr().out.startswith("v0.3.0's first-parent line passes through")


def test_main_exits_nonzero_with_the_refusal(framework, tmp_path, monkeypatch, capsys) -> None:
    _as_github(monkeypatch, _published(tmp_path, framework.sha("v0.2.0"), ["v0.1.0", "v0.2.0"]))

    assert history.main(["--repository", _REPOSITORY, "--tag", "v0.3.0", "--framework", str(framework.root)]) == 1

    error = capsys.readouterr().err
    assert error.startswith(f"check_template_history: https://github.com/{_REPOSITORY}.git's main was built")


def test_run_as_a_script_it_exits_with_main_s_verdict(monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", ["check_template_history.py", "--repository", _REPOSITORY, "--tag", "latest"])
    with pytest.raises(SystemExit) as exited:
        runpy.run_path(str(_REPO_ROOT / "tools" / "check_template_history.py"), run_name="__main__")
    assert exited.value.code == 1


def _build(framework: _Framework, at: str, out: pathlib.Path) -> pathlib.Path:
    _git(framework.root, "switch", "-q", "--detach", at)
    subprocess.run(["sh", str(_SCRIPT), str(framework.root), str(out)], capture_output=True, text=True, check=True)
    return out


def _push(built: pathlib.Path, bare: pathlib.Path) -> subprocess.CompletedProcess[str]:
    """What publish-template pushes, the way it pushes it: atomic, never forced."""
    return subprocess.run(
        ["git", "-C", str(built), "push", "--atomic", str(bare),
         "refs/heads/template-history:refs/heads/main", "refs/tags/*:refs/tags/*"],
        capture_output=True, text=True, check=False,
    )


def test_the_check_refuses_the_push_publish_template_would_be_refused_and_passes_the_retag(framework, tmp_path) -> None:
    bare = tmp_path / "published.git"
    _git(tmp_path, "init", "-q", "--bare", str(bare))
    url = bare.as_uri()
    # v0.2.0 was released from its branch, and its template was published.
    assert _push(_build(framework, "v0.2.0", tmp_path / "at-v0.2.0"), bare).returncode == 0

    with pytest.raises(history.Refusal, match="not on v0.3.0's first-parent line"):
        history.check(framework.root, url, "v0.3.0", _work(tmp_path, "first"))
    refused = _push(_build(framework, "v0.3.0", tmp_path / "at-v0.3.0"), bare)
    assert refused.returncode != 0 and "rejected" in refused.stderr, "the push the check predicts is refused"

    # Tagged again as docs/RELEASING.md says: main merged onto the published release's line.
    _git(framework.root, "tag", "-d", "v0.3.0")
    _git(framework.root, "switch", "-q", "--detach", "v0.2.0")
    _git(framework.root, "merge", "-q", "--no-ff", "-m", "Carry v0.2.0 on the first-parent line", "main")
    _git(framework.root, "tag", "v0.3.0")

    assert "passes through" in history.check(framework.root, url, "v0.3.0", _work(tmp_path, "second"))
    landed = _push(_build(framework, "v0.3.0", tmp_path / "again-v0.3.0"), bare)
    assert landed.returncode == 0, landed.stderr
