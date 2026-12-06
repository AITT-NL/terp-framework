"""The contracts' release workflow keeps the fail-closed contract it had in its own repository.

The contracts moved here at ``packages/spec/`` (ADR 0235) with their own version and their
own tag. ``.github/workflows/spec-release.yml`` turns a ``spec-vX.Y.Z`` tag into ``terp-spec``
on PyPI, ``@terpjs/spec`` on npm and a GitHub Release. What the terp-spec repository's
``test_release_workflow`` and ``test_supply_chain`` held there is held here: the tag equals
the contracts' VERSION and points at merged history, every later job is bound to the
verified commit, PyPI publishes before npm, both legs are idempotent, the OIDC token never
meets repository code on the PyPI leg, and a Release only announces what both registries
carry. Added for the move: the Release never takes the platform's "latest", and its notes
are the contracts' own CHANGELOG section.
"""

from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
import sys

import pytest
import yaml

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "spec-release.yml"
_VERIFIED = "${{ needs.verify.outputs.verified_sha }}"


def _workflow() -> dict:
    assert _WORKFLOW.is_file(), f"{_WORKFLOW} is missing: the contracts have no release (ADR 0235)"
    return yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))


def _job(name: str) -> dict:
    jobs = _workflow()["jobs"]
    assert name in jobs, f"spec-release.yml declares no {name!r} job"
    return jobs[name]


def _needs(job: dict) -> set[str]:
    needs = job.get("needs", [])
    return {needs} if isinstance(needs, str) else set(needs)


def _step(job: dict, name: str) -> dict:
    for step in job["steps"]:
        if step.get("name") == name:
            return step
    raise AssertionError(f"step {name!r} not found")


def _runs(job: dict) -> str:
    return "\n".join(step.get("run", "") for step in job["steps"])


def test_only_a_spec_tag_releases_the_contracts() -> None:
    """The contracts' own tag, and nothing else: no dispatch, no ``v*``, which is the
    platform's lockstep release and must never move the contracts' version."""
    workflow = _workflow()
    triggers = workflow.get("on", workflow.get(True))
    assert triggers == {"push": {"tags": ["spec-v*"]}}
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["concurrency"]["group"] == "spec-release-${{ github.ref }}"
    assert workflow["concurrency"]["cancel-in-progress"] is False


def test_the_tag_must_equal_the_contracts_version_and_point_at_merged_history() -> None:
    verify = _job("verify")
    tag = _step(verify, "Tag matches the contracts' VERSION")["run"]
    assert 'version="${GITHUB_REF_NAME#spec-v}"' in tag and "packages/spec/VERSION" in tag
    assert verify["steps"][0]["with"]["fetch-depth"] == 0, (
        "the ancestry check needs full history; a shallow clone cannot prove reachability"
    )
    provenance = _step(verify, "Tagged commit is reachable from the default branch")
    assert provenance["id"] == "provenance"
    assert provenance["env"]["DEFAULT_BRANCH"] == "${{ github.event.repository.default_branch }}"
    assert re.search(r"rev-parse .*\^\{commit\}", provenance["run"])
    assert "merge-base --is-ancestor" in provenance["run"]
    assert '"sha=$tagged" >> "$GITHUB_OUTPUT"' in provenance["run"]
    assert verify["outputs"]["verified_sha"] == "${{ steps.provenance.outputs.sha }}"


def test_the_contracts_suite_runs_standalone_at_the_tagged_commit() -> None:
    """Pytest alone, from packages/spec: the suite proves the package, not the workspace."""
    suite = _step(_job("verify"), "The contracts are self-consistent at the tagged commit")
    assert suite["working-directory"] == "packages/spec"
    assert "--no-project" in suite["run"] and "--with pytest" in suite["run"]
    assert "python -m pytest" in suite["run"]


def test_a_published_version_with_other_bytes_is_refused_rather_than_skipped() -> None:
    """The publish legs skip a version a registry carries, so a re-run completes a failed
    release. Without this, the same skip would let a tag whose VERSION was published with
    other bytes release nothing and announce it: verify compares them before anything runs."""
    verify = _job("verify")
    check = _step(verify, "A version already published ships the bytes it published")
    assert check["run"].endswith("python tools/check_spec_shipped.py packages/spec")
    assert "if" not in check and "continue-on-error" not in check
    names = [step.get("name") for step in verify["steps"]]
    assert names.index("Tagged commit is reachable from the default branch") < names.index(
        "A version already published ships the bytes it published"
    ), "the comparison reads the verified commit's tree"
    for name in ("build-pypi", "publish-pypi", "publish-npm", "github-release"):
        assert "verify" in _needs(_job(name)), f"{name} must wait for the comparison"


def test_every_later_job_is_bound_to_the_verified_commit() -> None:
    for name in ("build-pypi", "publish-npm", "github-release"):
        job = _job(name)
        assert "verify" in _needs(job), f"{name} must start only after verification"
        checkout = job["steps"][0]
        assert checkout["uses"].startswith("actions/checkout@")
        assert checkout["with"]["ref"] == _VERIFIED, (
            f"{name} must check out the VERIFIED COMMIT, never the tag name: a tag "
            "force-moved mid-workflow must not change what is published"
        )
    release = _step(_job("github-release"), "The tag still points at the verified commit")
    assert 'git fetch --no-tags origin "refs/tags/${GITHUB_REF_NAME}"' in release["run"]
    assert release["env"]["VERIFIED_SHA"] == _VERIFIED


def test_the_pypi_token_never_meets_repository_code() -> None:
    """The build runs a backend resolved from the index, so it stays outside the job holding
    the token, as in release.yml: the publisher handles pre-built bytes only."""
    build = _job("build-pypi")
    assert "permissions" not in build or "id-token" not in build["permissions"]
    assert "uv build --out-dir dist packages/spec" in _runs(build)
    publish = _job("publish-pypi")
    assert _needs(publish) == {"verify", "build-pypi"}
    assert publish["permissions"] == {"contents": "read", "id-token": "write"}
    assert publish["environment"] == "release", (
        "part of the OIDC identity the trusted publisher names (ADR 0235, Consequences)"
    )
    uses = [step.get("uses", "") for step in publish["steps"]]
    assert all(step.get("run") is None for step in publish["steps"]), "no shell with the token"
    assert not any(u.startswith("actions/checkout@") for u in uses), "no checkout with the token"
    upload = _step(publish, "Publish terp-spec to PyPI (trusted publishing)")
    assert upload["uses"].startswith("pypa/gh-action-pypi-publish@")
    assert upload["with"] == {"packages-dir": "dist", "skip-existing": True}


def test_npm_publishes_after_pypi_and_is_idempotent() -> None:
    """Both registries are immutable: ordered, a PyPI failure leaves nothing published.
    Idempotent, so a partly failed release is re-runnable."""
    npm = _job("publish-npm")
    assert _needs(npm) == {"verify", "publish-pypi"}
    assert npm["environment"] == "release"
    assert npm["permissions"] == {"contents": "read", "id-token": "write"}
    publish = _step(npm, "Publish @terpjs/spec (public, via Trusted Publishing)")
    assert publish["working-directory"] == "packages/spec"
    assert 'version="${GITHUB_REF_NAME#spec-v}"' in publish["run"]
    assert 'npm view "@terpjs/spec@$version" version' in publish["run"]
    assert "npm publish --access public --provenance" in publish["run"]
    runs = _runs(npm)
    assert "npm ci" not in runs and "npm install -g npm@" in runs, (
        "data only: nothing is installed before publishing but the pinned npm"
    )


def test_a_release_announces_only_what_both_registries_carry() -> None:
    release = _job("github-release")
    assert _needs(release) == {"verify", "publish-pypi", "publish-npm"}
    assert release["permissions"] == {"contents": "write"}
    others = [
        name for name, job in _workflow()["jobs"].items()
        if name != "github-release" and "write" in str(job.get("permissions", {}).get("contents"))
    ]
    assert others == [], f"only the release job may hold contents: write, not {others}"


def test_publishing_stores_no_registry_token() -> None:
    text = _WORKFLOW.read_text(encoding="utf-8")
    for marker in ("NPM_TOKEN", "NODE_AUTH_TOKEN", "PYPI_API_TOKEN", "TWINE_PASSWORD", "secrets."):
        assert marker not in text, f"{marker}: both registries publish via Trusted Publishing"


def test_every_action_is_pinned_by_digest() -> None:
    """A tag is a pointer its owner can move; the publish jobs hold an OIDC token."""
    for name, job in _workflow()["jobs"].items():
        for step in job["steps"]:
            uses = step.get("uses")
            if uses:
                assert re.fullmatch(r"[^@\s]+@[0-9a-f]{40}", uses), f"{name}: {uses} is not pinned"


def test_no_job_checks_out_another_repository() -> None:
    for name, job in _workflow()["jobs"].items():
        for step in job["steps"]:
            assert "repository" not in step.get("with", {}), f"{name} checks out another repository"


# --------------------------------------------------------------------------- #
# The GitHub Release step, run as the runner runs it, against a stand-in `gh`
# --------------------------------------------------------------------------- #

#: Logs what it was asked; answers the lookup of a Release by tag as GitHub does (the id, or a
#: failure); refuses a create for a tag that has a Release, as GitHub does with a 422.
_FAKE_GH = """#!/usr/bin/env bash
echo "$*" >> "$GH_LOG"
case "$1 $2" in
  "api repos/example/framework/releases/tags/spec-v9.9.9")
    if [ "$RELEASE_EXISTS" = "1" ]; then echo 42; exit 0; fi
    echo '{"message":"Not Found","status":"404"}'; exit 1 ;;
  "release edit") exit 0 ;;
  "release create")
    if [ "$RELEASE_EXISTS" = "1" ]; then echo "HTTP 422" >&2; exit 1; fi
    exit "${CREATE_FAILS:-0}" ;;
esac
echo "the stand-in was asked something the step should not ask: $*" >&2; exit 64
"""

_CHANGELOG = "# Changelog\n\n## 9.9.9\n\nThe contracts gained a word.\n\n## 9.9.8\n\nOlder.\n"

_needs_bash = pytest.mark.skipif(
    sys.platform != "linux" or shutil.which("bash") is None,
    reason="the step is a bash script, run as the release runs it: on Linux",
)


def _run_release_step(
    tmp_path: pathlib.Path, *, changelog: str = _CHANGELOG, **answers: str
) -> tuple[int, str, list[str], str]:
    script = _step(_job("github-release"), "Create the GitHub Release")["run"]
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True)
    fake = bin_dir / "gh"
    fake.write_text(_FAKE_GH, encoding="utf-8")
    fake.chmod(0o755)
    # The CHANGELOG the step slices, at the path the step itself names.
    source = re.search(r"' (\S+/CHANGELOG\.md) > release-notes\.md", script)
    assert source, "the Release step must slice its notes from the contracts' CHANGELOG"
    (tmp_path / source.group(1)).parent.mkdir(parents=True)
    (tmp_path / source.group(1)).write_text(changelog, encoding="utf-8")
    log = tmp_path / "gh.log"
    log.write_text("", encoding="utf-8")
    done = subprocess.run(
        ["bash", "-e", "-c", script],
        cwd=tmp_path,
        env={
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "GH_LOG": str(log),
            "GITHUB_REF_NAME": "spec-v9.9.9",
            "GITHUB_REPOSITORY": "example/framework",
            **answers,
        },
        capture_output=True,
        text=True,
        check=False,
    )
    notes = tmp_path / "release-notes.md"
    return (
        done.returncode,
        done.stdout + done.stderr,
        log.read_text(encoding="utf-8").splitlines(),
        notes.read_text(encoding="utf-8") if notes.is_file() else "",
    )


@_needs_bash
def test_a_new_release_gets_its_changelog_section_and_never_the_latest(
    tmp_path: pathlib.Path,
) -> None:
    code, said, asked, notes = _run_release_step(tmp_path, RELEASE_EXISTS="0")
    assert code == 0, said
    assert asked[-1] == (
        "release create spec-v9.9.9 --verify-tag --latest=false "
        "--title terp-spec 9.9.9 --notes-file release-notes.md"
    )
    assert notes.strip() == "The contracts gained a word.", (
        "the notes are the tag's own section, and stop at the next one"
    )


@_needs_bash
def test_a_release_made_with_the_tag_is_given_the_authored_notes(tmp_path: pathlib.Path) -> None:
    code, said, asked, _notes = _run_release_step(tmp_path, RELEASE_EXISTS="1")
    assert code == 0, said
    assert asked[-1] == (
        "release edit spec-v9.9.9 --latest=false "
        "--title terp-spec 9.9.9 --notes-file release-notes.md"
    )
    assert "::notice::the Release for spec-v9.9.9 already existed" in said


@_needs_bash
def test_a_failed_create_or_an_unwritten_section_fails_the_run(tmp_path: pathlib.Path) -> None:
    code, _said, asked, _notes = _run_release_step(
        tmp_path / "failed", RELEASE_EXISTS="0", CREATE_FAILS="1"
    )
    assert code != 0 and asked[-1].startswith("release create spec-v9.9.9")
    code, said, asked, _notes = _run_release_step(
        tmp_path / "unwritten", changelog="# Changelog\n\n## 9.9.8\n\nOlder.\n", RELEASE_EXISTS="0"
    )
    assert code != 0 and asked == [], "no Release is made whose notes nobody wrote"
    assert "has no '## 9.9.9' section" in said
