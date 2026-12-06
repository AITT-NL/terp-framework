"""The release workflow's per-package publish contract (ADR 0063).

Terp releases in lockstep from a tag: one ``v<version>`` publishes every backend
distribution, every frontend package, and the images together. But a multi-package
release pipeline also needs a manual, single-package publish to PyPI for two
recurring reasons a tag cannot serve:

* **First-time project creation** — PyPI trusted publishing cannot pre-register
  every not-yet-existing project at once (a pending publisher's identity of
  ``(owner, repo, workflow, environment)`` is unique), so brand-new projects are
  necessarily created one at a time.
* **Backfill** — re-publishing one distribution whose upload failed mid-release.

That path must publish through the SAME attested trusted-publishing step (same
workflow file + ``release`` environment) and must NEVER cut a platform release
(no npm publish, no image push, no GitHub Release). These assertions hold the
checked-in workflow to that contract.
"""

from __future__ import annotations

import pathlib
import re

import yaml

_WORKFLOW = (
    pathlib.Path(__file__).resolve().parents[2]
    / ".github"
    / "workflows"
    / "release.yml"
)
_REPO_ROOT = _WORKFLOW.parents[2]

_PUSH_ONLY = "github.event_name == 'push'"
_DISPATCH_ONLY = "github.event_name == 'workflow_dispatch'"


def _workflow() -> dict:
    assert _WORKFLOW.is_file(), f"{_WORKFLOW} is missing"
    return yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))


def _triggers(workflow: dict) -> dict:
    # PyYAML parses the bare ``on:`` key as the boolean ``True`` (YAML 1.1).
    for key in ("on", True):
        if key in workflow:
            return workflow[key]
    raise AssertionError("release workflow declares no triggers")


def _step(job: dict, name: str) -> dict:
    for step in job["steps"]:
        if step.get("name") == name:
            return step
    raise AssertionError(f"step {name!r} not found")


def _backend_package_paths() -> set[str]:
    backend_root = _REPO_ROOT / "packages" / "backend"
    return {
        path.parent.relative_to(_REPO_ROOT).as_posix()
        for path in backend_root.glob("*/pyproject.toml")
    } | {
        path.parent.relative_to(_REPO_ROOT).as_posix()
        for path in backend_root.glob("capabilities/*/pyproject.toml")
    }


def test_workflow_triggers_on_tag_and_manual_dispatch() -> None:
    triggers = _triggers(_workflow())
    assert triggers["push"]["tags"] == ["v*"], "lockstep tag trigger must stay v*"

    dispatch = triggers["workflow_dispatch"]
    package = dispatch["inputs"]["package"]
    assert package["required"] is True, "the package input must be required"
    assert package["type"] == "choice", "arbitrary publish paths must be impossible"
    assert set(package["options"]) == _backend_package_paths(), (
        "the dispatch choices must cover exactly the backend distribution inventory"
    )


def test_tag_version_check_is_push_only() -> None:
    """A manual dispatch has no tag, so the tag-vs-version guard must not run."""
    verify = _workflow()["jobs"]["verify"]
    assert _step(verify, "Tag matches the lockstep version")["if"] == _PUSH_ONLY


def test_the_pypi_project_preflight_runs_before_any_upload_and_only_on_a_tag() -> None:
    """A distribution with no PyPI project must be refused, not discovered mid-upload.

    Two halves, and both matter. The check has to sit in ``verify`` — which
    every publish job depends on — because the refusal is only worth anything
    before the first artifact goes up; 0.19.0 published five distributions and
    then stopped on a sixth that had no project. And it has to be push-only,
    because the manual per-package dispatch is the documented way to *create*
    that project: guarding the dispatch would refuse the fix it recommends.
    """
    verify = _workflow()["jobs"]["verify"]
    preflight = _step(verify, "Every distribution has a PyPI project")

    assert preflight["if"] == _PUSH_ONLY
    assert "tools/check_pypi_projects.py" in preflight["run"]

    # Before the gate, so a release that cannot publish fails in seconds rather
    # than after the full suite has run on both stacks.
    names = [step.get("name") for step in verify["steps"]]
    assert names.index("Every distribution has a PyPI project") < names.index("Run the gate")


def test_a_release_ships_only_against_a_published_contracts_release() -> None:
    """``terp-cli`` depends on ``terp-spec`` at run time and the contracts are released by
    their own tag (ADR 0235), so the platform release asks both registries for the pinned
    release before anything is uploaded, on a tag and on a dispatch alike."""
    verify = _workflow()["jobs"]["verify"]
    check = _step(verify, "The pinned contracts release is published")
    assert "if" not in check, "a backfilled terp-cli needs the published contracts as much"
    assert "tools/check_spec_published.py" in check["run"]
    names = [step.get("name") for step in verify["steps"]]
    assert names.index("The pinned contracts release is published") < names.index("Run the gate")


def test_a_release_ships_the_contracts_bytes_its_gate_tested() -> None:
    """The gate tests the framework against the contracts in the tree, and an app installs
    the published release: ``check_spec_shipped`` holds them to the same bytes, beside the
    check that the release exists, on both events."""
    verify = _workflow()["jobs"]["verify"]
    check = _step(verify, "The pinned contracts release ships the tree's bytes")
    assert "if" not in check
    assert check["run"].endswith("python tools/check_spec_shipped.py packages/spec")
    names = [step.get("name") for step in verify["steps"]]
    assert (
        names.index("The pinned contracts release is published")
        < names.index("The pinned contracts release ships the tree's bytes")
        < names.index("Run the gate")
    )


def test_the_lockstep_release_never_publishes_the_contracts() -> None:
    """The contracts keep their own version and their own ``spec-v*`` release (ADR 0235).

    Built or published from a ``v*`` tag, they would go out under a version nobody
    reviewed as a contracts release, from a workflow their trusted publisher does not
    name, and the registry would refuse it halfway through a platform release.
    """
    jobs = _workflow()["jobs"]
    build = _step(jobs["build-pypi"], "Build wheels + sdists for every backend distribution")
    assert "packages/spec" not in build["run"] and "--all-packages" not in build["run"]
    npm = _step(jobs["publish-npm"], "Publish the frontend packages (public, via Trusted Publishing)")
    assert "@terpjs/spec" not in npm["run"]
    assert "packages/spec" not in _backend_package_paths()


def test_manual_publish_is_default_branch_only() -> None:
    """The trusted-publishing identity does not pin the selected Git ref, so the
    workflow must refuse dispatches from anything except the repository default."""
    verify = _workflow()["jobs"]["verify"]
    guard = _step(verify, "Manual publish uses the default branch")
    assert guard["if"] == _DISPATCH_ONLY
    assert "github.event.repository.default_branch" in guard["env"]["DEFAULT_BRANCH"]
    assert "GITHUB_REF_NAME" in guard["run"]
    assert "DEFAULT_BRANCH" in guard["run"]


def test_pypi_job_runs_on_both_events_via_trusted_publishing() -> None:
    """publish-pypi is the shared attested path — it must run for a tag AND a
    dispatch (no push-only job guard) and keep OIDC trusted publishing."""
    job = _workflow()["jobs"]["publish-pypi"]
    assert "if" not in job, "publish-pypi must run on both tag and dispatch"
    assert job["needs"] == "build-pypi", "publish only the isolated build artifact"
    assert job["environment"] == "release", "trusted publisher is bound to env release"
    assert job["permissions"]["id-token"] == "write", (
        "OIDC token for trusted publishing"
    )

    publish = _step(job, "Publish to PyPI (trusted publishing)")
    assert publish["uses"].startswith("pypa/gh-action-pypi-publish")
    assert publish["with"]["packages-dir"] == "dist"


def test_oidc_publisher_never_executes_repository_or_build_code() -> None:
    """Package build backends and dependencies are untrusted execution. They run
    before the release environment in a job with no OIDC permission; the privileged
    publisher may only download the resulting bytes and invoke the pinned uploader."""
    jobs = _workflow()["jobs"]
    build = jobs["build-pypi"]
    publish = jobs["publish-pypi"]

    assert "environment" not in build
    assert build.get("permissions", {}).get("id-token") != "write"
    upload = _step(build, "Upload distributions for the isolated publisher")
    assert upload["with"]["name"] == "pypi-distributions"
    assert upload["with"]["if-no-files-found"] == "error"

    download = _step(publish, "Download the verified distribution artifact")
    assert download["with"]["name"] == "pypi-distributions"
    assert all("run" not in step for step in publish["steps"]), (
        "the OIDC publisher must never execute shell or repository-controlled code"
    )
    uses = {step.get("uses", "").split("@", maxsplit=1)[0] for step in publish["steps"]}
    assert uses == {"actions/download-artifact", "pypa/gh-action-pypi-publish"}


def test_lockstep_build_is_push_only_and_single_build_is_dispatch_only() -> None:
    """The two build steps feed the same dist/, gated by mutually exclusive
    events: all packages on a tag, exactly the named one on a dispatch."""
    job = _workflow()["jobs"]["build-pypi"]

    all_packages = _step(job, "Build wheels + sdists for every backend distribution")
    assert all_packages["if"] == _PUSH_ONLY

    single = _step(
        job, "Build a single backend distribution (manual bootstrap/backfill)"
    )
    assert single["if"] == _DISPATCH_ONLY
    assert single["env"]["PACKAGE_PATH"] == "${{ inputs.package }}", (
        "untrusted expressions must enter the shell through env, not script interpolation"
    )
    run = single["run"]
    assert "${{" not in run, "never interpolate a workflow expression into shell code"
    assert "realpath -e" in run, "the package path must be canonicalized before use"
    assert "GITHUB_WORKSPACE/packages/backend" in run, (
        "the canonical path must be contained by the backend distribution root"
    )
    assert "set -euo pipefail" in run, "the security-sensitive shell must fail closed"
    assert "uv build --out-dir dist" in run, "both build paths feed the same dist/"


def test_dispatch_never_cuts_a_platform_release() -> None:
    """A manual single-package publish must NOT publish npm, push images, or
    create a GitHub Release — those legs are tag-only."""
    jobs = _workflow()["jobs"]
    for name in ("publish-npm", "publish-images", "build-signer", "attest-signer", "tag-signer", "github-release"):
        assert jobs[name].get("if") == _PUSH_ONLY, f"{name} must stay tag-only"


def test_tag_release_dependency_graph_stays_fail_closed() -> None:
    """Every artifact starts after verification, and the discoverable GitHub
    Release exists only after all three registry/image publish legs succeed."""
    jobs = _workflow()["jobs"]
    assert jobs["build-pypi"]["needs"] == "verify"
    assert jobs["publish-pypi"]["needs"] == "build-pypi"
    assert jobs["publish-images"]["needs"] == "verify"
    assert jobs["build-signer"]["needs"] == "publish-pypi"
    assert jobs["attest-signer"]["needs"] == "build-signer"
    assert set(jobs["tag-signer"]["needs"]) == {"build-signer", "attest-signer"}
    assert set(jobs["github-release"]["needs"]) == {
        "publish-pypi",
        "publish-npm",
        "publish-images",
        "tag-signer",
    }


def test_the_two_registry_legs_cannot_half_publish_a_version() -> None:
    """PyPI and npm are both immutable, so a version only one of them accepted
    can never be completed or withdrawn — the number is burned while still
    being pinnable, and a lockstep release burns it for all 16 distributions
    at once. Run in parallel, any one-sided failure reaches that state; ordered,
    a failure leaves nothing published and the version free to re-cut. PyPI goes
    first because it is the leg that publishes a built artifact and can fail on
    one. terp-spec 0.21.0 is the worked example: npm accepted it, PyPI refused
    the wheel. Images are deliberately not in this chain — GHCR tags can be
    replaced, so an image ahead of a failed release is recoverable."""
    needs = _workflow()["jobs"]["publish-npm"]["needs"]
    assert "publish-pypi" in needs, (
        "publish-npm must require publish-pypi — published alongside it, a "
        "distribution PyPI refuses still leaves the release published on npm, "
        "where it can neither be completed nor withdrawn"
    )
    assert "verify" in needs, "publish-npm must still start after verification"


def test_release_actions_are_immutably_pinned() -> None:
    """Mutable action tags/branches are remote code execution in the release chain;
    every external action must be pinned to a full commit SHA."""
    for job_name, job in _workflow()["jobs"].items():
        for step in job["steps"]:
            uses = step.get("uses")
            if not uses or uses.startswith("./"):
                continue
            assert "@" in uses, f"{job_name}: action has no ref: {uses}"
            action, ref = uses.rsplit("@", maxsplit=1)
            assert re.fullmatch(r"[0-9a-f]{40}", ref), (
                f"{job_name}: {action} must use an immutable 40-character commit SHA"
            )


def _step_by_id(job: dict, step_id: str) -> dict:
    for step in job["steps"]:
        if step.get("id") == step_id:
            return step
    raise AssertionError(f"step id {step_id!r} not found")


def test_the_signer_image_is_built_from_what_the_release_published() -> None:
    """ADR 0228 decision 6: the signer an app runs is this release's, and nothing else's.

    It runs after PyPI holds the release, from the release's own distributions (never a second
    build), each checked against the index, at the tagged commit, with
    no development environment and no cache a pull request could have written. It is pushed by
    digest alone. The job that builds it holds the push credential and no OIDC token.
    """
    jobs = _workflow()["jobs"]
    job = jobs["build-signer"]
    assert job["needs"] == "publish-pypi"
    assert job["permissions"] == {"contents": "read", "packages": "write"}
    assert "environment" not in job

    checkout = next(step for step in job["steps"] if step.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"] == {"persist-credentials": False}, "the tagged commit, holding no credential"
    uv = next(step for step in job["steps"] if step.get("uses", "").startswith("astral-sh/setup-uv@"))
    assert uv["with"]["enable-cache"] is False

    download = _step(job, "Download the distributions this release published")
    assert download["uses"].startswith("actions/download-artifact@")
    assert download["with"]["name"] == "pypi-distributions"
    upload = _step(jobs["build-pypi"], "Upload distributions for the isolated publisher")
    assert upload["with"]["retention-days"] >= 7, "a failed signer build can be re-run on its own for a week"

    table = _step(job, "Check the wheels against the index and write the release table")["run"]
    assert "uv run --no-dev --package terp-cli --extra release" in table
    assert "tools/signer_release_table.py --dist dist --out signer-table.json" in table
    context = _step(job, "Write the build context from the published wheels")["run"]
    assert context.startswith("python3 tools/signer_context.py --wheels dist --table signer-table.json signer-context")

    buildx = next(step for step in job["steps"] if step.get("uses", "").startswith("docker/setup-buildx-action@"))
    assert re.fullmatch(r"image=moby/buildkit:v[0-9.]+@sha256:[0-9a-f]{64}", buildx["with"]["driver-opts"])

    assert "/terp-signer" in _step_by_id(job, "name")["run"]
    push = _step_by_id(job, "push")
    assert push["uses"].startswith("docker/build-push-action@")
    built = push["with"]
    assert built["context"] == "signer-context"
    assert built["provenance"] is True and built["no-cache"] is True and built["pull"] is True
    assert built["outputs"] == (
        "type=image,name=${{ steps.name.outputs.image }},push-by-digest=true,name-canonical=true,push=true"
    ), "pushed by its digest alone"
    assert "tags" not in built and "push" not in built, "no tag names the image before it is attested"
    assert "cache-from" not in built and "cache-to" not in built


def test_the_attested_digest_is_the_one_built_and_run_and_only_it_is_tagged() -> None:
    """The digest the attestation names is the build step's own output, the image the smoke run
    pulled, never one read back from a tag. The attesting job holds the OIDC token, so it runs the
    attestation action alone: no checkout, no shell. Only then is the release's tag set, and
    checked to name that digest; no step's failure is ever let through."""
    jobs = _workflow()["jobs"]
    build, attest, tag = jobs["build-signer"], jobs["attest-signer"], jobs["tag-signer"]
    assert build["outputs"] == {
        "image": "${{ steps.name.outputs.image }}",
        "digest": "${{ steps.push.outputs.digest }}",
    }
    names = [step.get("id") or step.get("name") for step in build["steps"]]
    smoke = _step(build, "The pushed image runs and carries this release in its table")
    assert names.index("push") < names.index(smoke["name"])
    assert smoke["env"]["IMAGE"] == "${{ steps.name.outputs.image }}@${{ steps.push.outputs.digest }}"
    assert '"$IMAGE" sign --help' in smoke["run"] and "/etc/terp/terp-arch-releases.json" in smoke["run"]
    assert "${GITHUB_REF_NAME#v}" in smoke["run"], "the table must carry this very release"

    assert attest["needs"] == "build-signer"
    assert attest["permissions"] == {"id-token": "write", "attestations": "write"}
    (step,) = attest["steps"]
    assert "run" not in step
    assert step["uses"].split("@", maxsplit=1)[0] == "actions/attest-build-provenance"
    assert step["with"] == {
        "subject-name": "${{ needs.build-signer.outputs.image }}",
        "subject-digest": "${{ needs.build-signer.outputs.digest }}",
    }

    assert set(tag["needs"]) == {"build-signer", "attest-signer"}
    assert tag["permissions"] == {"packages": "write"}
    tagging = _step(tag, "Tag the attested digest with the release's tag")
    assert tagging["env"] == {
        "IMAGE": "${{ needs.build-signer.outputs.image }}",
        "DIGEST": "${{ needs.build-signer.outputs.digest }}",
    }
    assert 'imagetools create --tag "$IMAGE:$GITHUB_REF_NAME" "$IMAGE@$DIGEST"' in tagging["run"]
    assert '[ "$tagged" != "$DIGEST" ]' in tagging["run"] and "exit 1" in tagging["run"], "the tag is checked"
    assert "tag-signer" in jobs["github-release"]["needs"], "no release is found before its signer is tagged"

    for job in (build, attest, tag):
        assert "continue-on-error" not in job
        assert all("continue-on-error" not in step for step in job["steps"]), "a refusal is never let through"
