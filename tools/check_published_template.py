"""The published template, used the way its README says (ADR 0237).

The release workflow runs this once the template repository holds the release:

1. The first bash block under "## Use it" in ``template/README.md`` runs in an empty folder,
   verbatim except that its one ``copier copy`` takes ``--defaults``: a workflow answers no
   prompts. It must render this release from the published repository, so the app's
   ``.copier-answers.yml`` names that repository and this release's tag.
2. The app's own CI command, ``uv run terp verify --profile full``, passes in it.
3. The release before this one, rendered from the same repository, moves to this one with
   ``copier update`` and is left with no conflict.

The app installs this release from PyPI and npm, and npm serves a publish some minutes after it
accepts it. So the tool first waits, for a bounded time, until both registries serve the release.

Usage::

    python tools/check_published_template.py --repository AITT-NL/terp-template --tag v0.51.0

It needs bash, git, uv, uvx and npm, and nothing from this repository's environment: the
release workflow runs it on the runner's own Python.
"""

from __future__ import annotations

import argparse
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Sequence

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
README = REPO_ROOT / "template" / "README.md"
ANSWERS = ".copier-answers.yml"
RELEASE_TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
#: What copier writes around a change it could not merge (``--conflict inline``).
CONFLICT = re.compile(r"^(<<<<<<<|>>>>>>>)( |$)", re.MULTILINE)
#: The registries the rendered app installs from, asked for this release before anything runs.
REGISTRY_PROBES = (
    ("PyPI: terp-core", "https://pypi.org/pypi/terp-core/{version}/json"),
    ("PyPI: terp-cli", "https://pypi.org/pypi/terp-cli/{version}/json"),
    ("npm: @terpjs/contract", "https://registry.npmjs.org/@terpjs%2Fcontract/{version}"),
    ("npm: @terpjs/react-core", "https://registry.npmjs.org/@terpjs%2Freact-core/{version}"),
    ("npm: @terpjs/eslint-boundaries", "https://registry.npmjs.org/@terpjs%2Feslint-boundaries/{version}"),
    ("npm: @terpjs/conformance", "https://registry.npmjs.org/@terpjs%2Fconformance/{version}"),
)
#: A commit in the check needs an author, and never the runner's own configuration.
IDENTITY = {
    "GIT_AUTHOR_NAME": "Terp release check",
    "GIT_AUTHOR_EMAIL": "release-check@example.invalid",
    "GIT_COMMITTER_NAME": "Terp release check",
    "GIT_COMMITTER_EMAIL": "release-check@example.invalid",
}


class Refusal(Exception):
    """The published template does not do what its README says; the message says where."""


def quickstart(readme: str) -> list[str]:
    """The lines of the first bash block under "## Use it", as written."""
    _, found, section = readme.partition("## Use it")
    if not found:
        raise Refusal("template/README.md has no '## Use it' section")
    block = re.search(r"```bash\n(.*?)```", section, re.DOTALL)
    if block is None:
        raise Refusal("template/README.md has no bash block under '## Use it'")
    return block.group(1).splitlines()


def _code(line: str) -> str:
    return line.split("#", 1)[0]


def copier_line(lines: Sequence[str]) -> int:
    """The index of the quickstart's one ``copier copy`` line."""
    copies = [index for index, line in enumerate(lines) if "copier copy" in _code(line)]
    if len(copies) != 1:
        raise Refusal(
            f"the quickstart has {len(copies)} `copier copy` lines; this check runs it with "
            "--defaults added to exactly one"
        )
    return copies[0]


def with_defaults(lines: Sequence[str]) -> list[str]:
    """*lines* with ``--defaults`` given to its one ``copier copy``, the only change made."""
    changed = list(lines)
    index = copier_line(changed)
    code, hash_, comment = changed[index].partition("#")
    changed[index] = code.replace("copier copy", "copier copy --defaults", 1) + hash_ + comment
    return changed


def copier_command(lines: Sequence[str]) -> list[str]:
    """The copier the quickstart runs (``uvx copier``), for the update check to run too."""
    before = _code(lines[copier_line(lines)]).split("copier copy", 1)[0]
    return [*shlex.split(before), "copier"]


def release(tag: str) -> tuple[int, int, int]:
    match = RELEASE_TAG.fullmatch(tag)
    if match is None:
        raise Refusal(f"{tag!r} is not a release tag (vMAJOR.MINOR.PATCH)")
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


def previous_release(ls_remote: str, tag: str) -> str | None:
    """The newest release tag older than *tag* among ``git ls-remote --tags --refs`` output."""
    names = [line.split("refs/tags/", 1)[1] for line in ls_remote.splitlines() if "refs/tags/" in line]
    older = [name for name in names if RELEASE_TAG.fullmatch(name) and release(name) < release(tag)]
    return max(older, key=release) if older else None


def answers(app: pathlib.Path) -> dict[str, str]:
    """The top-level ``key: value`` lines of the app's answers file."""
    path = app / ANSWERS
    if not path.is_file():
        raise Refusal(f"{app.name} has no {ANSWERS}: copier did not render it")
    found: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, colon, value = line.partition(":")
        if colon and not line.startswith((" ", "#")):
            found[key.strip()] = value.strip().strip("'\"")
    return found


def conflicts(app: pathlib.Path, paths: Sequence[str]) -> list[str]:
    """Each of *paths* that holds a conflict copier could not merge, or is a ``.rej`` file."""
    found = []
    for name in paths:
        path = app / name
        if name.endswith(".rej"):
            found.append(name)
        elif path.is_file() and CONFLICT.search(path.read_text(encoding="utf-8", errors="replace")):
            found.append(name)
    return found


def _run(argv: Sequence[str], cwd: pathlib.Path, env: dict[str, str]) -> str:
    print(f"$ {shlex.join(argv)}  (in {cwd})", flush=True)
    result = subprocess.run(  # noqa: S603 - fixed argv, no shell; the bash block is the README's
        list(argv), cwd=cwd, env=env, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        tail = "\n".join((result.stdout + result.stderr).splitlines()[-40:])
        raise Refusal(f"`{shlex.join(argv)}` exited {result.returncode} in {cwd}:\n{tail}")
    return result.stdout


def wait_for_registries(tag: str, timeout: float, *, pause: float = 30.0) -> None:
    version = tag.removeprefix("v")
    deadline = time.monotonic() + timeout
    waiting = list(REGISTRY_PROBES)
    while waiting:
        still = []
        for name, url in waiting:
            try:
                with urllib.request.urlopen(url.format(version=version), timeout=30):  # noqa: S310 - fixed https URLs
                    print(f"{name} serves {version}", flush=True)
            except (urllib.error.URLError, TimeoutError):
                still.append((name, url))
        waiting = still
        if waiting and time.monotonic() > deadline:
            names = ", ".join(name for name, _ in waiting)
            raise Refusal(
                f"after {timeout:.0f}s these still do not serve {version}: {names}. Re-run this job "
                "once they do (docs/RELEASING.md, 'If a publish job fails partway')"
            )
        if waiting:
            time.sleep(pause)


def check_render(repository: str, tag: str, work: pathlib.Path, env: dict[str, str]) -> None:
    lines = with_defaults(quickstart(README.read_text(encoding="utf-8")))
    folder = work / "quickstart"
    folder.mkdir()
    # The bash PATH names, as a shell would find it. Windows would otherwise start the one in
    # System32 before searching PATH, and with WSL that is a Linux bash without this machine's tools.
    bash = shutil.which("bash", path=env.get("PATH"))
    if bash is None:
        raise Refusal("no bash on PATH: the quickstart is a bash block")
    _run([bash, "-c", "set -euo pipefail\n" + "\n".join(lines) + "\n"], folder, env)
    made = [path for path in folder.iterdir() if path.is_dir()]
    if len(made) != 1:
        raise Refusal(f"the quickstart made {len(made)} folders, not the one app: {sorted(p.name for p in made)}")
    (app,) = made
    recorded = answers(app)
    if recorded.get("_src_path") != f"gh:{repository}":
        raise Refusal(f"the app was rendered from {recorded.get('_src_path')!r}, not gh:{repository}")
    if recorded.get("_commit") != tag:
        raise Refusal(f"the app was rendered from {recorded.get('_commit')!r}, not this release, {tag}")
    _run(["uv", "run", "terp", "verify", "--profile", "full"], app, env)


def check_update(repository: str, tag: str, previous: str, work: pathlib.Path, env: dict[str, str]) -> None:
    copier = copier_command(quickstart(README.read_text(encoding="utf-8")))
    app = work / "previous-release"
    _run([*copier, "copy", "--defaults", "--vcs-ref", previous, f"gh:{repository}", str(app)], work, env)
    for argv in (["git", "init", "-q"], ["git", "add", "-A"], ["git", "commit", "-qm", f"Render {previous}"]):
        _run(argv, app, env)
    _run([*copier, "update", "--defaults", "--vcs-ref", tag], app, env)
    recorded = answers(app).get("_commit")
    if recorded != tag:
        raise Refusal(f"after `copier update` the app records {recorded!r}, not {tag}")
    changed = _run(["git", "status", "--porcelain", "--untracked-files=all"], app, env)
    paths = [line[3:].strip().strip('"') for line in changed.splitlines() if line.strip()]
    unmerged = conflicts(app, paths)
    if unmerged:
        raise Refusal(f"updating {previous} to {tag} left conflicts in: {', '.join(unmerged)}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repository", required=True, help="owner/name of the template repository")
    parser.add_argument("--tag", required=True, help="the release, vMAJOR.MINOR.PATCH")
    parser.add_argument("--work", type=pathlib.Path, help="an empty folder to work in")
    parser.add_argument("--wait", type=float, default=1200.0, help="seconds to wait for the registries")
    args = parser.parse_args(argv)
    env = {**os.environ, **IDENTITY}
    try:
        release(args.tag)
        wait_for_registries(args.tag, args.wait)
        work = args.work or pathlib.Path(tempfile.mkdtemp(prefix="terp-template-"))
        work.mkdir(parents=True, exist_ok=True)
        check_render(args.repository, args.tag, work, env)
        print(f"the quickstart renders {args.tag} from gh:{args.repository}, and its gate passes", flush=True)
        listing = _run(["git", "ls-remote", "--tags", "--refs", f"https://github.com/{args.repository}.git"], work, env)
        previous = previous_release(listing, args.tag)
        if previous is None:
            print(f"no release before {args.tag} in {args.repository}: nothing to update from", flush=True)
            return 0
        check_update(args.repository, args.tag, previous, work, env)
        print(f"an app rendered from {previous} updates to {args.tag} without a conflict", flush=True)
    except Refusal as refusal:
        print(f"check_published_template: {refusal}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
