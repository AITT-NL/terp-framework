"""A release whose template history cannot extend the published one stops before it publishes.

``publish-template`` pushes this release's template history to the template repository without
force, so GitHub takes it only when ``main`` fast-forwards and no published tag moves (ADR 0237).
``tools/build_template_repo.sh`` builds that history along the release's first-parent line. If
the commit the published ``main`` was built from is not on that line, the push is certain to be
refused. That happens when an earlier release was tagged on a branch that changed ``template/``
and ``main`` went on without that branch's first-parent line. The refusal would come after PyPI
holds the version, and a version PyPI holds cannot be tagged again. So ``verify`` asks first,
before anything is published, as it asks PyPI. It refuses when:

- the template repository cannot be read: it does not exist yet, or it is private;
- it holds a release newer than this one, whose ``main`` this one cannot extend;
- the framework commit its ``main`` was built from (the ``terp-framework-commit:`` trailer) is not
  on this release's first-parent line.

An empty repository passes: this release is its first push. A changed synthesis is not this
check's to find: ``tests/architecture/test_template_repo_build.py`` holds it, and the push refuses
it.

Usage::

    python tools/check_template_history.py --repository AITT-NL/terp-template --tag v0.52.0
"""

from __future__ import annotations

import argparse
import os
import pathlib
import re
import shlex
import subprocess
import sys
import tempfile
from collections.abc import Sequence

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
RELEASE_TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
TRAILER = "terp-framework-commit"
SETUP = "docs/RELEASING.md, 'The template repository'"
REMEDY = "docs/RELEASING.md, 'If verify refuses the template history'"


class Refusal(Exception):
    """This release's template history cannot be published; the message says why and what to do."""


def _git(argv: Sequence[str], cwd: pathlib.Path) -> subprocess.CompletedProcess[str]:
    command = ["git", *argv]
    return subprocess.run(  # noqa: S603 - a fixed git argument list, no shell
        command,
        cwd=cwd,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        capture_output=True,
        text=True,
        check=False,
    )


def _must(argv: Sequence[str], cwd: pathlib.Path) -> str:
    result = _git(argv, cwd)
    if result.returncode != 0:
        raise Refusal(f"`git {shlex.join(argv)}` exited {result.returncode}: {result.stderr.strip()}")
    return result.stdout.strip()


def version(tag: str) -> tuple[int, int, int] | None:
    match = RELEASE_TAG.fullmatch(tag)
    return (int(match[1]), int(match[2]), int(match[3])) if match else None


def published(url: str, work: pathlib.Path) -> dict[str, str]:
    """``refname -> object`` for every ref *url* holds; a repository nobody can read is a refusal."""
    listing = _git(["ls-remote", url], work)
    if listing.returncode != 0:
        raise Refusal(
            f"cannot read {url}: create it, public and empty, before the first release that "
            f"publishes it ({SETUP}). git said: {listing.stderr.strip()}"
        )
    refs = {}
    for line in listing.stdout.splitlines():
        sha, _, name = line.partition("\t")
        if not name.endswith("^{}"):
            refs[name] = sha
    return refs


def newest_release(refs: dict[str, str]) -> str | None:
    tags = [name.removeprefix("refs/tags/") for name in refs if name.startswith("refs/tags/")]
    releases = [tag for tag in tags if version(tag) is not None]
    return max(releases, key=version) if releases else None


def built_from(url: str, work: pathlib.Path) -> str:
    """The framework commit the template repository's ``main`` was built from."""
    bare = work / "published.git"
    _must(["init", "-q", "--bare", str(bare)], work)
    _must(["-C", str(bare), "fetch", "-q", "--depth=1", url, "refs/heads/main"], work)
    source = _must(["-C", str(bare), "log", "-1", f"--format=%(trailers:key={TRAILER},valueonly)", "FETCH_HEAD"], work)
    if not re.fullmatch(r"[0-9a-f]{40}", source):
        raise Refusal(
            f"{url}'s main carries no `{TRAILER}:` trailer, so no release pushed it: the repository "
            f"takes no commits of its own ({SETUP})"
        )
    return source


def check(framework: pathlib.Path, url: str, tag: str, work: pathlib.Path) -> str:
    """What the push will do, in a sentence; a :class:`Refusal` when it would be refused."""
    if version(tag) is None:
        raise Refusal(f"{tag!r} is not a release tag (vMAJOR.MINOR.PATCH)")
    refs = published(url, work)
    if not refs:
        return f"{url} is empty: {tag} is its first push"
    newest = newest_release(refs)
    if newest is not None and version(newest) > version(tag):
        raise Refusal(
            f"{url} already holds {newest}, newer than {tag}. Publishing {tag} would move its main "
            f"back, and publish-template never forces: release a version newer than {newest} ({REMEDY})"
        )
    if "refs/heads/main" not in refs:
        raise Refusal(
            f"{url} holds {', '.join(sorted(refs))} and no main. Only a release pushes to it, and "
            f"every release pushes main ({SETUP})"
        )
    source = built_from(url, work)
    if _git(["cat-file", "-e", f"{source}^{{commit}}"], framework).returncode != 0:
        raise Refusal(
            f"{url}'s main was built from framework commit {source}, which this checkout does not "
            "hold. Check the release out with its whole history (fetch-depth: 0)"
        )
    line = _must(["rev-list", "--first-parent", f"{tag}^{{commit}}"], framework).split()
    if source not in line:
        as_of = f", the template as of {newest}," if newest else ""
        raise Refusal(
            f"{url}'s main was built from framework commit {source[:12]}{as_of} and that commit is "
            f"not on {tag}'s first-parent line. {tag}'s template history "
            "follows that line, so its push would move main, and publish-template never forces. "
            f"Nothing is published yet: tag {tag} again on a commit whose first parents pass "
            f"through {source[:12]} ({REMEDY})"
        )
    return f"{tag}'s first-parent line passes through {source[:12]}, which {url}'s main was built from"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repository", required=True, help="owner/name of the template repository")
    parser.add_argument("--tag", required=True, help="the release, vMAJOR.MINOR.PATCH")
    parser.add_argument("--framework", type=pathlib.Path, default=REPO_ROOT, help="the release's checkout")
    args = parser.parse_args(argv)
    url = f"https://github.com/{args.repository}.git"
    try:
        with tempfile.TemporaryDirectory(prefix="terp-template-history-", ignore_cleanup_errors=True) as work:
            print(check(args.framework, url, args.tag, pathlib.Path(work)), flush=True)
    except Refusal as refusal:
        print(f"check_template_history: {refusal}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
