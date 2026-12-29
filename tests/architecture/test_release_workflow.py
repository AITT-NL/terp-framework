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

import os
import pathlib
import re
import subprocess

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
    preflight = _workflow()["jobs"]["preflight"]
    assert _step(preflight, "Tag matches the lockstep version")["if"] == _PUSH_ONLY


def test_a_release_note_left_in_its_file_stops_the_release_before_it_publishes() -> None:
    """ADR 0286: between releases a note waits in ``changelog.d``, so only a tag is refused over
    one. The manual dispatch backfills one package from ``main``, where notes may wait. The
    refusal comes before the gate and every publish job, while the version can be tagged again."""
    preflight = _workflow()["jobs"]["preflight"]
    name = "Every release note is in the changelog"
    step = _step(preflight, name)
    assert step["if"] == _PUSH_ONLY
    assert step["run"] == "uv run python tools/release_notes.py check-release"
    names = [s.get("name") for s in preflight["steps"]]
    assert names.index(name) == names.index("Tag matches the lockstep version") + 1


def test_the_pypi_project_preflight_runs_before_any_upload_and_only_on_a_tag() -> None:
    """A distribution with no PyPI project must be refused, not discovered mid-upload.

    Manual dispatch is how a release manager creates the project, so that path
    must remain available before the project exists.
    """
    preflight = _workflow()["jobs"]["preflight"]
    step = _step(preflight, "Every distribution has a PyPI project")
    assert step["if"] == _PUSH_ONLY
    assert "tools/check_pypi_projects.py" in step["run"]


def test_a_template_history_the_push_would_refuse_stops_the_release_before_it_publishes() -> None:
    """ADR 0237: ``publish-template`` pushes without force, once PyPI holds the version, and a
    version PyPI holds cannot be tagged again. So ``preflight``, which both suites wait for,
    asks the template repository first. It reads the release's whole history, because the check
    walks its first parents, and runs on a tag only, as ``publish-template`` does."""
    preflight = _workflow()["jobs"]["preflight"]
    name = "The template history extends what the template repository holds"
    step = _step(preflight, name)

    assert step["if"] == _PUSH_ONLY
    assert step["run"] == (
        'uv run python tools/check_template_history.py --repository "$TEMPLATE_REPOSITORY" --tag "$GITHUB_REF_NAME"'
    )
    checkout = next(s for s in preflight["steps"] if s.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"] == {"persist-credentials": False, "fetch-depth": 0}


def test_a_release_ships_only_against_a_published_contracts_release() -> None:
    """``terp-cli`` depends on ``terp-spec`` at run time and the contracts are released by
    their own tag (ADR 0235), so the platform release asks both registries for the pinned
    release before anything is uploaded, on a tag and on a dispatch alike."""
    preflight = _workflow()["jobs"]["preflight"]
    check = _step(preflight, "The pinned contracts release is published")
    assert "if" not in check, "a backfilled terp-cli needs the published contracts as much"
    assert "tools/check_spec_published.py" in check["run"]


def test_a_release_ships_the_contracts_bytes_its_gate_tested() -> None:
    """The gate tests the framework against the contracts in the tree, and an app installs
    the published release: ``check_spec_shipped`` holds them to the same bytes, beside the
    check that the release exists, on both events."""
    preflight = _workflow()["jobs"]["preflight"]
    check = _step(preflight, "The pinned contracts release ships the tree's bytes")
    assert "if" not in check
    assert check["run"].endswith("python tools/check_spec_shipped.py packages/spec")
    names = [step.get("name") for step in preflight["steps"]]
    assert (
        names.index("The pinned contracts release is published")
        < names.index("The pinned contracts release ships the tree's bytes")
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
    preflight = _workflow()["jobs"]["preflight"]
    guard = _step(preflight, "Manual publish uses the default branch")
    assert guard["if"] == _DISPATCH_ONLY
    assert "github.event.repository.default_branch" in guard["env"]["DEFAULT_BRANCH"]
    assert "GITHUB_REF_NAME" in guard["run"]
    assert "DEFAULT_BRANCH" in guard["run"]


def test_release_suites_run_in_parallel_only_after_preflight() -> None:
    jobs = _workflow()["jobs"]
    for name in ("verify-python", "verify-frontend"):
        assert jobs[name]["needs"] == "preflight"
        assert "if" not in jobs[name], "both suites must run on tags and manual dispatch"

    for name in ("verify-python", "verify-frontend", "verify"):
        assert all("if" not in step for step in jobs[name]["steps"]), "verification steps must run on both events"

    frontend = jobs["verify-frontend"]
    commands = [s["run"] for s in frontend["steps"] if "run" in s]
    assert commands[0] == "npm ci"
    checks = _step(frontend, "Frontend checks (typecheck + tests + boundary lint + build)")["run"]
    assert commands[1] == checks
    for target in (
        "@terpjs/contract typecheck", "@terpjs/react-core typecheck", "@terpjs/react-core test",
        "@terpjs/eslint-boundaries test", "@terpjs/conformance build",
        "@terpjs-example/frontend typecheck", "@terpjs-example/frontend lint", "@terpjs-example/frontend build",
    ):
        assert f"npm run -w {target}" in checks


def test_release_verification_has_no_publish_permissions_or_shared_caches() -> None:
    workflow = _workflow()
    assert workflow["permissions"] == {"contents": "read"}
    for name in ("preflight", "verify-python", "verify-frontend", "verify"):
        job = workflow["jobs"][name]
        assert "environment" not in job and "permissions" not in job
        assert "continue-on-error" not in job
        for step in job["steps"]:
            assert "continue-on-error" not in step
            action = step.get("uses", "").split("@")[0]
            assert action != "actions/cache"
            if action == "actions/checkout":
                assert step["with"]["persist-credentials"] is False
            if action == "astral-sh/setup-uv":
                assert step["with"]["enable-cache"] is False
            if action == "actions/setup-node":
                assert "cache" not in step["with"]
                assert step["with"]["package-manager-cache"] is False


def test_release_uses_the_same_shards_and_coverage_checks_as_ci() -> None:
    ci = yaml.safe_load(_WORKFLOW.with_name("ci.yml").read_text(encoding="utf-8"))["jobs"]
    jobs = _workflow()["jobs"]
    shard, gate = jobs["verify-python"], jobs["verify"]
    for field in ("strategy", "services", "env"):
        assert shard[field] == ci["gate-shard"][field]
    assert _step(shard, "Run a shard under coverage") == _step(ci["gate-shard"], "Run a shard under coverage")
    assert gate["env"] == ci["gate"]["env"]
    for name in ("Every test finished exactly once", "Require 100% coverage across both shards"):
        assert _step(gate, name) == _step(ci["gate"], name)
    # The release reads just this run's two artifacts. Never fetch PR results.
    (upload,) = [s for s in shard["steps"] if s.get("uses", "").startswith("actions/upload-artifact@")]
    assert upload["with"]["name"] == "gate-${{ matrix.shard }}"
    assert upload["with"]["path"] == "${{ runner.temp }}/results/"
    assert upload["with"]["if-no-files-found"] == "error"
    assert upload["with"]["overwrite"] is True
    (download,) = [s for s in gate["steps"] if s.get("uses", "").startswith("actions/download-artifact@")]
    assert download["with"] == {"pattern": "gate-*", "path": "${{ runner.temp }}/shards"}


def test_verify_rejects_any_unsuccessful_prerequisite_before_reading_artifacts() -> None:
    verify = _workflow()["jobs"]["verify"]
    assert set(verify["needs"]) == {"preflight", "verify-python", "verify-frontend"}
    assert verify["if"] == "always()"
    guard = verify["steps"][0]
    assert set(guard["env"].values()) == {"${{ needs." + name + ".result }}" for name in verify["needs"]}
    success = dict.fromkeys(guard["env"], "success")
    for key in success:
        for outcome in ("success", "failure", "cancelled", "skipped"):
            result = subprocess.run(
                ["bash", "-ec", guard["run"]], env={**os.environ, **success, key: outcome}
            )
            assert (result.returncode == 0) == (outcome == "success"), (key, outcome)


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
    for name in (
        "publish-npm", "publish-images", "build-signer", "attest-signer", "tag-signer",
        "build-template", "publish-template", "check-template", "github-release",
    ):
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
    assert jobs["build-template"]["needs"] == "verify"
    assert set(jobs["publish-template"]["needs"]) == {"build-template", "publish-pypi"}
    assert set(jobs["check-template"]["needs"]) == {"publish-template", "publish-npm"}
    assert set(jobs["github-release"]["needs"]) == {
        "publish-pypi",
        "publish-npm",
        "publish-images",
        "tag-signer",
        "check-template",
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
    # 0.54.0's job tagged the image and then failed here: a reader that stops early ends docker.
    assert "exit}" not in tagging["run"], "the check of the tag reads all of docker's answer"
    assert '[ "$tagged" != "$DIGEST" ]' in tagging["run"] and "exit 1" in tagging["run"], "the tag is checked"
    assert "tag-signer" in jobs["github-release"]["needs"], "no release is found before its signer is tagged"

    for job in (build, attest, tag):
        assert "continue-on-error" not in job
        assert all("continue-on-error" not in step for step in job["steps"]), "a refusal is never let through"


def test_the_template_is_built_without_a_credential_and_pushed_without_running_code() -> None:
    """ADR 0237: building runs this repository's script over its whole history, so that job
    holds no credential and enters no environment. The job that holds the deploy key checks
    nothing out and runs no repository code: it downloads the built history and pushes it."""
    jobs = _workflow()["jobs"]
    build, publish = jobs["build-template"], jobs["publish-template"]

    assert "environment" not in build and "permissions" not in build, "the workflow's read-only token"
    checkout = next(step for step in build["steps"] if step.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"] == {"persist-credentials": False, "fetch-depth": 0}, (
        "the whole history and every tag, holding no credential"
    )
    assert _step(build, "Build the template repository from this release's history")["run"] == (
        'sh tools/build_template_repo.sh "$GITHUB_WORKSPACE" "$RUNNER_TEMP/template"'
    )
    assert all("secrets." not in str(step) for step in build["steps"])
    upload = _step(build, "Upload the template repository for the isolated publisher")
    assert upload["with"]["name"] == "template-repository"
    assert upload["with"]["if-no-files-found"] == "error"

    assert publish["environment"] == "release", "the deploy key is the release environment's secret"
    assert publish["permissions"] == {"contents": "read"}
    uses = [step["uses"].split("@", maxsplit=1)[0] for step in publish["steps"] if "uses" in step]
    assert uses == ["actions/download-artifact"], "no checkout, no action but the download"
    download = _step(publish, "Download the built template repository")
    assert download["with"]["name"] == "template-repository"


def test_the_template_push_never_forces_and_lands_whole() -> None:
    """The synthesized history is deterministic, so a release's push is a fast-forward that
    leaves every tag already published where it was. A push that would be anything else is
    refused and named, never forced: an app records a tag and a commit, and a moved one is an
    app ``copier update`` can no longer follow."""
    push = _step(_workflow()["jobs"]["publish-template"], "Push it to the template repository, never forcing")
    run = push["run"]
    assert push["env"]["DEPLOY_KEY"] == "${{ secrets.TEMPLATE_DEPLOY_KEY }}", "the secret enters through env"
    assert "${{" not in run, "never interpolate a workflow expression into shell code"
    assert "set -euo pipefail" in run

    commands = run.replace("\\\n", " ").splitlines()  # one line per command, continuations joined
    (pushed,) = [line for line in commands if {"git", "push"} <= set(line.split())]
    words = pushed.split()
    assert "--atomic" in words
    assert not [w for w in words if w in ("-f", "--force", "--force-with-lease") or w.startswith(('"+', "+"))], (
        f"nothing is forced: {pushed}"
    )
    assert '"refs/heads/main:refs/heads/main" "refs/tags/*:refs/tags/*"' in pushed
    assert "git@github.com:$TEMPLATE_REPOSITORY.git" in pushed

    assert push["env"]["GITHUB_HOST_KEY"].startswith("github.com ssh-ed25519 AAAA")
    assert "StrictHostKeyChecking=yes" in run and "IdentitiesOnly=yes" in run
    assert "TEMPLATE_DEPLOY_KEY" in run and "docs/RELEASING.md" in run, "each refusal names its remedy"


def test_the_published_template_is_checked_before_the_release_is_announced() -> None:
    """The quickstart runs against what was published, with the workflow's one repository name,
    once both registries hold the release, and the GitHub Release waits for it."""
    workflow = _workflow()
    check = workflow["jobs"]["check-template"]
    assert workflow["env"]["TEMPLATE_REPOSITORY"] == "AITT-NL/terp-template"
    step = _step(check, "The published template renders a passing app, and the last release's app updates")
    assert step["run"] == (
        'python3 tools/check_published_template.py --repository "$TEMPLATE_REPOSITORY" --tag "$GITHUB_REF_NAME"'
    )
    assert "environment" not in check and "permissions" not in check
    assert all("secrets." not in str(s) for s in check["steps"])
    uv = next(s for s in check["steps"] if s.get("uses", "").startswith("astral-sh/setup-uv@"))
    assert uv["with"]["enable-cache"] is False
    for job in ("build-template", "publish-template", "check-template"):
        assert "continue-on-error" not in workflow["jobs"][job]
        assert all("continue-on-error" not in s for s in workflow["jobs"][job]["steps"])
