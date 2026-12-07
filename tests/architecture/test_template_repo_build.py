"""The template repository carries every release tag, the ones a first-parent walk misses included.

``tools/build_template_repo.sh`` (ADR 0237) synthesizes one commit per framework commit
that changed ``template/``, walking FIRST parents only, and carries each
release tag (``vX.Y.Z``) onto the synthesized commit for its template state. A release
commit can sit where that walk never goes: a feature branch merges main in, main
then moves to the branch's tip, and the release commits main held before are
reachable only through that merge's second parent. The script used to skip
their tags without a word, so an app whose answers file recorded one
(``_commit: v0.2.0``) could never be updated: ``copier update`` has to render the
old version, and the template repo had no such version.

These tests build a miniature framework of exactly that shape with plain git
and run the real script on it -- no Docker, so they run in every lane. They hold
what the fix promises:

- the missed release tag is carried, onto a commit whose tree is the tag's own
  ``template/``, beside the chain rather than on it, with the tagged commit's own
  identity and dates whoever runs the build;
- the chain is untouched: every synthesized hash, recomputed here the way the
  script has always made them, is the one the script still makes -- apps record
  those hashes, and every later build must resolve them;
- a tag newer than the build stays out, even one whose release left
  ``template/`` alone;
- a tag that is not a release stays out, even one on a release's own commit;
- a release tag that still cannot be carried fails the build and names the tag,
  because a silently missing tag is the defect itself, and so does a template
  repo whose tags are not the ones the build placed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "tools" / "build_template_repo.sh"

#: Neither the person's own git configuration nor the machine's may decide what
#: the fixture or the script does (a signing key, a default branch, a tag sort).
_ISOLATED = {
    **os.environ,
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "Terp",
    "GIT_AUTHOR_EMAIL": "terp@example.test",
    "GIT_COMMITTER_NAME": "Terp",
    "GIT_COMMITTER_EMAIL": "terp@example.test",
}

#: Not a commit this repository holds: a submodule's entry names a commit in
#: another repository, which is exactly why there is no tree to carry.
_ELSEWHERE = "0123456789abcdef0123456789abcdef01234567"


def _git(repo: Path, *argv: str, env: dict[str, str] | None = None) -> str:
    result = subprocess.run(  # fixed argv, no shell
        ["git", "-C", str(repo), *argv],
        capture_output=True,
        text=True,
        check=True,
        env=env or _ISOLATED,
    )
    return result.stdout.strip()


class _Framework:
    """A throwaway framework-shaped repository, one dated commit at a time."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._clock = 1_700_000_000
        root.mkdir()
        _git(root, "init", "-q", "-b", "main")

    def _dated(self) -> dict[str, str]:
        # Fixed, increasing dates: the history is the same on every run.
        self._clock += 60
        stamp = f"{self._clock} +0000"
        return {**_ISOLATED, "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp}

    def commit(self, message: str, files: dict[str, str], *, author: tuple[str, str] | None = None) -> str:
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        _git(self.root, "add", "-A")
        env = self._dated()
        if author is not None:
            # An author who is not the committer, writing earlier than the commit
            # lands, so a field read from the wrong one of the two cannot pass.
            env |= {
                "GIT_AUTHOR_NAME": author[0],
                "GIT_AUTHOR_EMAIL": author[1],
                "GIT_AUTHOR_DATE": f"{self._clock - 3600} +0200",
            }
        _git(self.root, "commit", "-q", "-m", message, env=env)
        return _git(self.root, "rev-parse", "HEAD")

    def merge(self, other: str, message: str) -> str:
        _git(self.root, "merge", "-q", "--no-ff", "-m", message, other, env=self._dated())
        return _git(self.root, "rev-parse", "HEAD")

    def commit_tree(self, tree: str, *parents: str, message: str) -> str:
        argv = ["commit-tree", tree]
        for parent in parents:
            argv += ["-p", parent]
        return _git(self.root, *argv, "-m", message, env=self._dated())

    def __call__(self, *argv: str) -> str:
        return _git(self.root, *argv)


def _build(framework: Path, out: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # the real script, under the shell the release workflow runs it with
        ["sh", str(_SCRIPT), str(framework), str(out)],
        capture_output=True,
        text=True,
        check=False,
        env=env or _ISOLATED,
    )


def _git_shim(tmp_path: Path, body: str) -> dict[str, str]:
    """An environment whose ``git`` runs ``body`` (a shell fragment) in front of the real one.

    ``$REAL`` names the real git inside the fragment, which ends by running it.
    """
    real = shutil.which("git")
    assert real is not None
    shim = tmp_path / "bin"
    shim.mkdir()
    (shim / "git").write_text(f'#!/bin/sh\nREAL="{real}"\n{body}\nexec "$REAL" "$@"\n', encoding="utf-8")
    (shim / "git").chmod(0o755)
    return {**_ISOLATED, "PATH": f"{shim}{os.pathsep}{os.environ.get('PATH', '')}"}


def _field(repo: Path, spec: str, sha: str) -> str:
    return _git(repo, "log", "-1", f"--format={spec}", "--date=raw", sha)


def _chain_as_always_built(framework: Path) -> list[str]:
    """The synthesized chain, recomputed with the plumbing the script has always used.

    One commit per first-parent commit that changed template/, oldest first: its
    tree that commit's template/, its parent the previous synthesized commit, and
    the framework commit's identity, raw dates and subject plus the
    ``terp-framework-commit:`` trailer. Apps record these hashes, so any change in
    how the script makes them is a template repo their ``_commit`` no longer
    resolves in -- which is what this comparison is here to catch.
    """
    chain: list[str] = []
    walk = _git(framework, "rev-list", "--reverse", "--first-parent", "HEAD", "--", "template")
    for sha in walk.split():
        tree = _git(framework, "rev-parse", "--verify", f"{sha}:template")
        env = {
            **_ISOLATED,
            "GIT_AUTHOR_NAME": _field(framework, "%an", sha),
            "GIT_AUTHOR_EMAIL": _field(framework, "%ae", sha),
            "GIT_AUTHOR_DATE": _field(framework, "%ad", sha),
            "GIT_COMMITTER_NAME": _field(framework, "%cn", sha),
            "GIT_COMMITTER_EMAIL": _field(framework, "%ce", sha),
            "GIT_COMMITTER_DATE": _field(framework, "%cd", sha),
        }
        parents = ["-p", chain[-1]] if chain else []
        message = ["-m", _field(framework, "%s", sha), "-m", f"terp-framework-commit: {sha}"]
        chain.append(_git(framework, "commit-tree", tree, *parents, *message, env=env))
    return chain


def _tags(repo: Path) -> dict[str, str]:
    listing = _git(repo, "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/tags")
    return dict(line.split(" ", 1) for line in listing.splitlines())


@pytest.fixture()
def framework(tmp_path) -> dict[str, str]:
    """The shape that dropped the tags, with a tag of each other kind around it.

    ::

        v0.0.1  v0.1.0                                v0.3.0  v0.3.1  v0.4.0
        root -- A -- F1 ------- M -- F2 ------------- T ----- P ----- U     main, first parents
                  \\            /
                   R ----------'    (main before it moved to the branch's tip)
                 v0.2.0

    The build runs detached at v0.3.0, as the release workflow checks out its
    tag in a full clone: v0.3.1 and v0.4.0 are newer than the build and must stay
    out. v0.3.1 left template/ alone, so the newest template commit it holds is
    T, one the build walked. R is authored by someone other than its committer,
    at another time.
    """
    fw = _Framework(tmp_path / "framework")
    shas: dict[str, str] = {}
    shas["root"] = fw.commit("chore: start the framework", {"README.md": "framework\n"})
    fw("tag", "v0.0.1")  # before template/ existed: nothing to carry
    shas["A"] = fw.commit(
        "feat(template): the first template",
        {"template/copier.yml": "_subdirectory: project\n", "template/project/app.txt": "1\n"},
    )
    fw("tag", "v0.1.0")
    fw("switch", "-q", "-c", "feature")
    shas["F1"] = fw.commit("feat(template): a page on the branch", {"template/project/page.txt": "page\n"})
    fw("switch", "-q", "main")
    shas["R"] = fw.commit(
        "release: 0.2.0",
        {"template/project/release.txt": "0.2.0\n"},
        author=("Release Author", "release@example.test"),
    )
    fw("tag", "v0.2.0")
    fw("switch", "-q", "feature")
    shas["M"] = fw.merge("main", "Merge branch 'main' into feature")
    shas["F2"] = fw.commit("feat(template): the app moves on", {"template/project/app.txt": "2\n"})
    fw("switch", "-q", "main")
    fw("merge", "-q", "--ff-only", "feature")  # main moves to the branch's tip
    shas["T"] = fw.commit("release: 0.3.0", {"template/project/app.txt": "3\n"})
    fw("tag", "v0.3.0")
    shas["P"] = fw.commit("release: 0.3.1", {"README.md": "framework, patched\n"})
    fw("tag", "v0.3.1")
    shas["U"] = fw.commit("release: 0.4.0", {"template/project/app.txt": "4\n"})
    fw("tag", "v0.4.0")
    fw("switch", "-q", "--detach", "v0.3.0")
    # The shape itself, so the test cannot pass on a history that lost it: the
    # release commit is not a first parent of anything the build walks.
    first_parents = fw("rev-list", "--first-parent", "HEAD").split()
    assert shas["R"] not in first_parents
    assert shas["M"] in first_parents
    assert fw("rev-parse", f"{shas['M']}^2") == shas["R"]
    return shas


def test_a_release_reachable_only_through_a_second_parent_is_carried_beside_the_chain(framework, tmp_path):
    src = tmp_path / "framework"
    out = tmp_path / "template-repo"

    result = _build(src, out)

    assert result.returncode == 0, result.stderr
    tags = _tags(out)
    assert set(tags) == {"v0.1.0", "v0.2.0", "v0.3.0"}, (
        "v0.0.1 has no template/, v0.3.1 and v0.4.0 are newer than the build, and every other tag is carried"
    )
    assert "not carrying v0.4.0: it is newer than" in result.stderr
    # Newer though its template/ is T's: carried, it would be the version copier renders.
    assert "not carrying v0.3.1: it is newer than" in result.stderr
    carried = tags["v0.2.0"]
    # The tag's own template/, not the template of some neighbouring commit.
    assert _git(out, "rev-parse", f"{carried}^{{tree}}") == _git(src, "rev-parse", f"{framework['R']}:template")
    # Provenance the way the chain records it: the framework commit, by trailer.
    assert f"terp-framework-commit: {framework['R']}" in _git(out, "log", "-1", "--format=%B", carried)
    assert _git(out, "log", "-1", "--format=%s", carried) == "release: 0.2.0"
    # Beside the chain: off the newest chain commit it descends from (A's), and on no branch.
    chain = _chain_as_always_built(src)
    assert _git(out, "rev-parse", f"{carried}^") == chain[0]
    ancestor = subprocess.run(
        ["git", "-C", str(out), "merge-base", "--is-ancestor", carried, "HEAD"],
        capture_output=True, check=False, env=_ISOLATED,
    )
    assert ancestor.returncode == 1, "a side commit on template-history would change every later hash"
    # A tag the walk did visit still lands on its chain commit.
    assert tags["v0.1.0"] == chain[0]
    assert tags["v0.3.0"] == chain[-1]


def test_only_a_release_tag_is_carried_even_beside_one_on_the_same_commit(framework, tmp_path):
    """A tag that is not a release names no template version, so it stays out.

    The contracts' release tag (``spec-vX.Y.Z``, ADR 0235) can stand on the very
    commit a platform release is tagged on. Carried, it landed on that release's
    template commit, and copier records an app's version with
    ``git describe --tags``, which named it: the 0.51.0 quickstart app recorded
    ``_commit: spec-v0.53.0``, which names no release, and the release's own check
    refused it. ``copier update`` finds such an app's version only while that tag
    stands in the template repository.
    """
    src = tmp_path / "framework"
    _git(src, "tag", "spec-v0.9.0", "v0.3.0")  # on the build's own release commit
    _git(src, "tag", "experiment", "v0.1.0")
    _git(src, "tag", "vnext", "v0.1.0")  # starts like a release, and is not one
    # A release's version, and more after it: a pattern held at its start only takes these.
    _git(src, "tag", "v0.3.0-rc1", "v0.3.0")
    _git(src, "tag", "v0.2.0.1", "v0.2.0")
    out = tmp_path / "template-repo"

    result = _build(src, out)

    assert result.returncode == 0, result.stderr
    assert set(_tags(out)) == {"v0.1.0", "v0.2.0", "v0.3.0"}
    for tag in ("spec-v0.9.0", "experiment", "vnext", "v0.3.0-rc1", "v0.2.0.1"):
        assert f"not carrying {tag}: it is not a release tag" in result.stderr
    # What copier records for an app rendered from the template repo's HEAD.
    assert _git(out, "describe", "--tags", "--always") == "v0.3.0"


def test_the_chain_and_head_are_what_the_first_parent_walk_has_always_made(framework, tmp_path):
    src = tmp_path / "framework"
    out = tmp_path / "template-repo"

    result = _build(src, out)

    assert result.returncode == 0, result.stderr
    expected = _chain_as_always_built(src)
    # A, F1, M, F2, T: the merge counts because it changed template/ against its
    # first parent; R never does.
    assert len(expected) == 5
    assert _git(out, "rev-list", "--reverse", "HEAD").split() == expected
    assert _git(out, "symbolic-ref", "--short", "HEAD") == "template-history"
    assert _git(out, "rev-parse", "HEAD^{tree}") == _git(src, "rev-parse", "HEAD:template")
    # Nothing left behind: the template repo names no source to fetch from and
    # holds no ref but its branch and its tags, and the framework checkout keeps
    # none of the refs the tags travelled by.
    assert _git(out, "remote") == ""
    refs = _git(out, "for-each-ref", "--format=%(refname)").splitlines()
    assert [ref for ref in refs if not ref.startswith("refs/tags/")] == ["refs/heads/template-history"]
    assert _git(src, "for-each-ref", "refs/template-tags/") == ""


def test_every_commit_has_its_framework_commit_s_identity_whoever_runs_the_build(framework, tmp_path):
    """The build runs as whoever runs it; no commit may carry that.

    A field taken from the runner instead of the framework commit would make the
    hashes depend on who ran the build, and an app's recorded ``_commit`` would
    resolve in one build and not the next.
    """
    src = tmp_path / "framework"
    out = tmp_path / "template-repo"
    stranger = {
        **_ISOLATED,
        "GIT_AUTHOR_NAME": "Image Builder",
        "GIT_AUTHOR_EMAIL": "builder@example.test",
        "GIT_AUTHOR_DATE": "1800000000 -0500",
        "GIT_COMMITTER_NAME": "Image Builder",
        "GIT_COMMITTER_EMAIL": "builder@example.test",
        "GIT_COMMITTER_DATE": "1800000000 -0500",
    }

    result = _build(src, out, env=stranger)

    assert result.returncode == 0, result.stderr
    made = {_field(out, "%(trailers:key=terp-framework-commit,valueonly)", sha).strip(): sha
            for sha in [*_git(out, "rev-list", "HEAD").split(), _tags(out)["v0.2.0"]]}
    assert framework["R"] in made, "the side commit is among those checked"
    for framework_sha, sha in made.items():
        for spec in ("%an", "%ae", "%ad", "%cn", "%ce", "%cd"):
            assert _field(out, spec, sha) == _field(src, spec, framework_sha), (spec, framework_sha)
    assert _field(src, "%an", framework["R"]) != _field(src, "%cn", framework["R"])
    assert _field(src, "%ad", framework["R"]) != _field(src, "%cd", framework["R"])


@pytest.mark.parametrize(
    ("after_fetch", "refusal"),
    [
        ("tag -f v0.2.0 HEAD", "v0.2.0 in {out} is not template/ as of framework v0.2.0"),
        ("tag -d v0.2.0", "v0.2.0 in {out} is not template/ as of framework v0.2.0"),
        ("tag v9.9.9 HEAD", "{out} holds v9.9.9, which this build did not carry"),
    ],
    ids=["moved", "lost", "stray"],
)
def test_a_template_repo_whose_tags_are_not_the_ones_placed_fails_the_build(framework, tmp_path, after_fetch, refusal):
    """The read-back holds the result, not the steps: a git that fetched otherwise is caught.

    A shim does what a git that misbehaves would leave behind, right after the
    fetch that brings the carried tags in: one moved onto another tree, one
    missing, one the build never placed.
    """
    src = tmp_path / "framework"
    out = tmp_path / "template-repo"
    env = _git_shim(
        tmp_path,
        'if [ "$3" = fetch ]; then\n'
        f'    "$REAL" "$@" || exit $?\n'
        f'    exec "$REAL" -C "$2" {after_fetch} >/dev/null\n'
        "fi",
    )

    result = _build(src, out, env=env)

    assert result.returncode != 0
    assert refusal.format(out=out) in result.stderr
    assert "the template repo does not hold the tags this build placed:" in result.stderr
    assert "so the build stops" in result.stderr


def test_the_side_commits_are_as_deterministic_as_the_chain(framework, tmp_path):
    src = tmp_path / "framework"
    first, second = tmp_path / "first", tmp_path / "second"

    assert _build(src, first).returncode == 0
    assert _build(src, second).returncode == 0

    assert _tags(first) == _tags(second)


@pytest.mark.parametrize(
    ("tag", "refused"),
    [
        ("v0.1.1", True),  # a release: the build stops, naming it
        ("experiment", False),  # not a release: never carried, and reported
    ],
)
def test_a_tag_whose_template_cannot_be_carried_fails_the_build_when_it_is_a_release(tmp_path, tag, refused):
    """A template/ with no tree in this checkout -- here a submodule -- has nothing to commit.

    The tagged commit reaches main through a merge that kept main's own
    template/, so the walk never sees it and the build does not stumble on it
    elsewhere: only the tag step meets it, and for a release tag it must refuse.
    """
    fw = _Framework(tmp_path / "framework")
    a = fw.commit(
        "feat(template): the first template",
        {"template/copier.yml": "_subdirectory: project\n", "template/project/app.txt": "1\n"},
    )
    blob = fw("rev-parse", f"{a}:template/copier.yml")
    elsewhere = subprocess.run(
        ["git", "-C", str(fw.root), "mktree", "--missing"],
        input=f"160000 commit {_ELSEWHERE}\ttemplate\n100644 blob {blob}\tREADME.md\n",
        capture_output=True, text=True, check=True, env=_ISOLATED,
    ).stdout.strip()
    side = fw.commit_tree(elsewhere, a, message="chore: template/ as a submodule")
    fw("tag", tag, side)
    merged = fw.commit_tree(fw("rev-parse", f"{a}^{{tree}}"), a, side, message="Merge, keeping main's template/")
    fw("update-ref", "refs/heads/main", merged)
    fw("reset", "-q", "--hard", "main")
    out = tmp_path / "template-repo"

    result = _build(fw.root, out)

    if refused:
        assert result.returncode != 0
        assert f"cannot carry {tag}" in result.stderr
        assert f"release tag(s) this build cannot carry: {tag}" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert f"not carrying {tag}" in result.stderr
        assert tag not in _tags(out)


def test_tags_a_clone_brings_along_are_not_kept(framework, tmp_path):
    """A newer git leaves the framework's own tags in a local `clone --no-tags`.

    Seen on CI with git 2.56: the clone shares the source's object store, and the
    framework's tags arrived with it. Each then stood on a framework-root commit,
    whose tree is the whole monorepo, and the carried tags could not be fetched
    over them. A shim that drops `--no-tags` from the clone reproduces that on any
    git: the build still ends with exactly the tags it carried, each on its own
    template tree.
    """
    env = _git_shim(
        tmp_path,
        'if [ "$1" = clone ]; then\n'
        '    for a; do shift; [ "$a" = --no-tags ] || set -- "$@" "$a"; done\n'
        "fi",
    )
    src = tmp_path / "framework"
    out = tmp_path / "template-repo"

    result = _build(src, out, env=env)

    assert result.returncode == 0, result.stderr
    tags = _tags(out)
    assert set(tags) == {"v0.1.0", "v0.2.0", "v0.3.0"}, "v0.0.1, v0.3.1 and v0.4.0 stay out"
    for tag in tags:
        assert _git(out, "rev-parse", f"{tag}^{{tree}}") == _git(src, "rev-parse", f"{tag}:template")
