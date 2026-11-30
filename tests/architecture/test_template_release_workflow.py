"""The generated app's release workflow: who holds what, and what runs with the key (ADR 0228).

``template/project/.github/workflows/release.yml`` cuts an app's signed release on a ``v*`` tag
in four jobs on GitHub-hosted runners: ``build``, ``gate``, ``sign`` and ``publish``. Decision 3
gives each job only its own credential, and decision 2 lets only a release tag reach the key.
It is no template: every app gets the same file, copied as it is, and an app without a frontend
skips the gate's frontend steps when it runs. Held here:
- the triggers, and that nothing but a release tag is admitted;
- each job's credential: no ``id-token`` outside ``sign``, which runs in ``release``; no
  ``contents: write`` outside ``publish``; ``packages: write`` only in ``build``;
- no cache, hosted runners only, every action pinned by commit SHA;
- that ``sign`` runs none of the app's code, verifies the signer's attestation before it runs
  it by the attested digest, and hands the OIDC request variables to that container alone;
- that an unconfigured release is refused at its first step, naming what to set.
"""

from __future__ import annotations

import pathlib
import re
import subprocess
import sys

import pytest
import yaml

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_WORKFLOW = _REPO_ROOT / "template" / "project" / ".github" / "workflows" / "release.yml"
_FRONTEND = "hashFiles('frontend/package.json') != ''"
_VARIABLES = {
    "TERP_SIGNER_SERVICE", "TERP_SIGNER_KEY_URL", "TERP_SIGNER_TENANT_ID", "TERP_SIGNER_CLIENT_ID",
    "TERP_SIGNER_PUBLIC_KEY",
}
_OIDC = ("ACTIONS_ID_TOKEN_REQUEST_URL", "ACTIONS_ID_TOKEN_REQUEST_TOKEN")


def _workflow() -> dict:
    return yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))


def _step(job: dict, name: str) -> dict:
    for step in job["steps"]:
        if step.get("name") == name:
            return step
    raise AssertionError(f"step {name!r} not found")


def _uses(job: dict, action: str) -> list[dict]:
    return [step for step in job["steps"] if step.get("uses", "").split("@", maxsplit=1)[0] == action]


@pytest.fixture
def workflow() -> dict:
    return _workflow()


def test_it_is_copied_as_it_is_into_every_app() -> None:
    """A GitHub expression is Jinja's syntax too, so a rendered workflow would need every one
    escaped. This one has no template in it, and copier copies it untouched."""
    assert not _WORKFLOW.with_name("release.yml.jinja").exists()
    assert "{%" not in _WORKFLOW.read_text(encoding="utf-8")


def test_only_a_release_tag_starts_it_and_no_pull_request_can(workflow: dict) -> None:
    triggers = workflow.get("on", workflow.get(True))
    assert triggers == {"push": {"tags": ["v*"]}, "workflow_dispatch": None}
    assert workflow["permissions"] == {}, "no job inherits a credential"
    check = workflow["jobs"]["build"]["steps"][0]
    assert check["name"] == "A release tag, and the release configured"
    assert 'case "$REF_TYPE:$GITHUB_REF_NAME" in' in check["run"] and "tag:v*) ;;" in check["run"]
    assert check["env"]["REF_TYPE"] == "${{ github.ref_type }}"


def test_each_job_holds_only_its_own_credential(workflow: dict) -> None:
    jobs = workflow["jobs"]
    assert set(jobs) == {"build", "gate", "sign", "publish"}
    assert jobs["build"]["permissions"] == {"contents": "read", "packages": "write"}
    assert jobs["gate"]["permissions"] == {"contents": "read", "packages": "read"}
    assert jobs["sign"]["permissions"] == {
        "contents": "read", "packages": "read", "attestations": "read", "id-token": "write",
    }
    assert jobs["publish"]["permissions"] == {"contents": "write"}
    for name, job in jobs.items():
        permissions = job["permissions"]
        assert (permissions.get("id-token") == "write") == (name == "sign"), f"{name}: id-token"
        assert (permissions.get("contents") == "write") == (name == "publish"), f"{name}: contents: write"
        assert (permissions.get("packages") == "write") == (name == "build"), f"{name}: packages: write"
        assert ("environment" in job) == (name == "sign"), f"{name}: the release environment"
    assert jobs["sign"]["environment"] == "release"
    assert jobs["gate"]["needs"] == "build"
    assert set(jobs["sign"]["needs"]) == {"build", "gate"}
    assert jobs["publish"]["needs"] == "sign"


def test_no_cache_hosted_runners_only_and_every_action_pinned(workflow: dict) -> None:
    for name, job in workflow["jobs"].items():
        assert job["runs-on"] == "ubuntu-latest", f"{name}: a GitHub-hosted runner, never a self-hosted one"
        assert not _uses(job, "actions/cache"), f"{name}: no cache"
        for step in _uses(job, "astral-sh/setup-uv"):
            assert step["with"]["enable-cache"] is False, f"{name}: setup-uv caches nothing"
        for step in _uses(job, "actions/setup-node"):
            assert step["with"]["package-manager-cache"] is False, f"{name}: setup-node caches nothing"
            assert "cache" not in step["with"]
        for step in job["steps"]:
            if "uses" in step:
                assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", step["uses"]), f"{name}: {step['uses']}"


def test_an_unconfigured_release_is_refused_at_its_first_step_naming_what_to_set(workflow: dict) -> None:
    check = workflow["jobs"]["build"]["steps"][0]
    assert {name for name in check["env"] if name.startswith("TERP_")} == _VARIABLES
    assert all(check["env"][name] == f"${{{{ vars.{name} }}}}" for name in _VARIABLES)
    assert all(name in check["run"] for name in _VARIABLES)
    assert "set the repository variables$missing before cutting a release" in check["run"]
    signing = _step(workflow["jobs"]["sign"], "Sign the release with the signer image")
    assert {name for name in signing["env"] if name.startswith("TERP_")} == _VARIABLES, "the variables sign reads"


def test_sign_verifies_the_signer_s_attestation_and_runs_it_by_the_attested_digest(workflow: dict) -> None:
    sign = workflow["jobs"]["sign"]
    chosen = _step(sign, "The signer this app pins, its attestation verified")
    run = chosen["run"]
    assert 'gh attestation verify "oci://$image:v$version" --repo AITT-NL/terp-framework' in run
    assert "--signer-workflow AITT-NL/terp-framework/.github/workflows/release.yml" in run
    assert '--source-ref "refs/tags/v$version"' in run and "--deny-self-hosted-runners" in run
    assert ".verificationResult.statement.subject[0].digest.sha256" in run
    assert 'echo "image=$image@sha256:$digest" >> "$GITHUB_OUTPUT"' in run, "run by the attested digest"
    signing = _step(sign, "Sign the release with the signer image")
    assert signing["env"]["SIGNER"] == "${{ steps.signer.outputs.image }}"
    assert chosen.get("id") == "signer"
    names = [step.get("name") for step in sign["steps"]]
    assert names.index(chosen["name"]) < names.index(signing["name"])
    assert '"$SIGNER" sign --repo /repo' in signing["run"] and "--hosts separated" in signing["run"]
    assert '"kms-sign", "azure-key-vault"' in signing["run"]


def test_sign_runs_none_of_the_app_s_code(workflow: dict) -> None:
    sign = workflow["jobs"]["sign"]
    uses = {step["uses"].split("@", maxsplit=1)[0] for step in sign["steps"] if "uses" in step}
    assert uses == {"actions/checkout", "actions/download-artifact", "actions/upload-artifact"}
    for step in sign["steps"]:
        run = step.get("run", "")
        for tool in ("uv ", "npm ", "npx ", "pip ", "docker compose", "terp release build", "terp release gate"):
            assert tool not in run, f"sign runs {tool.strip()!r}"
    checkout = _uses(sign, "actions/checkout")[0]
    assert checkout["with"]["persist-credentials"] is False


def test_the_oidc_request_variables_reach_the_signer_container_alone(workflow: dict) -> None:
    text = yaml.safe_dump(workflow)
    for name in _OIDC:
        assert text.count(name) == 1, f"{name} appears once, on the signer's docker run"
    signing = _step(workflow["jobs"]["sign"], "Sign the release with the signer image")
    assert "-e ACTIONS_ID_TOKEN_REQUEST_URL -e ACTIONS_ID_TOKEN_REQUEST_TOKEN" in signing["run"]


def test_the_build_document_crosses_as_build_s_output_and_the_gate_s_as_its_artifact(workflow: dict) -> None:
    jobs = workflow["jobs"]
    assert jobs["build"]["outputs"] == {"build": "${{ steps.build.outputs.document }}"}
    gating = _step(jobs["gate"], "Run the release profile against the pushed images")
    signing = _step(jobs["sign"], "Sign the release with the signer image")
    assert gating["env"]["BUILD"] == signing["env"]["BUILD"] == "${{ needs.build.outputs.build }}"
    assert "--pull-credentials" in gating["run"], "the gate pulls with a configuration of its own"
    assert _uses(jobs["gate"], "actions/upload-artifact")[0]["with"]["name"] == "terp-release-gate"
    assert _uses(jobs["sign"], "actions/download-artifact")[0]["with"]["name"] == "terp-release-gate"
    publish = jobs["publish"]
    assert [step.get("uses", "").split("@")[0] or "run" for step in publish["steps"]] == [
        "actions/download-artifact", "run"], "publish runs no checkout and nothing of the app"
    assert "gh release upload" in publish["steps"][1]["run"]


def test_an_app_without_a_frontend_skips_every_frontend_step(workflow: dict) -> None:
    gate = workflow["jobs"]["gate"]
    frontend = [
        step for step in gate["steps"]
        if step.get("uses", "").startswith("actions/setup-node@")
        or any(tool in step.get("run", "") for tool in ("npm ", "npx ", "docker compose"))
    ]
    assert len(frontend) == 5, "node, the installs, the workbench up, its logs, and down"
    assert all(_FRONTEND in step["if"] for step in frontend), "each skipped without a frontend"
    assert _step(gate, "Why the workbench or the profile failed")["if"] == f"failure() && {_FRONTEND}"
    assert _step(gate, "Stop the workbench")["if"] == f"always() && {_FRONTEND}"


@pytest.mark.parametrize(("dependencies", "printed"), [
    (['"terp-core==0.47.0"', '"terp-cli==0.47.0"'], "0.47.0"),
    (['"terp-cli >= 0.40"'], ""),
    (['"terp-cli==0.47.0"', '"terp-cli==0.46.0"'], ""),
    ([], ""),
])
def test_the_signer_s_version_is_the_terp_cli_pin_and_only_one(
    tmp_path: pathlib.Path, dependencies: list[str], printed: str
) -> None:
    run = _step(_workflow()["jobs"]["sign"], "The signer this app pins, its attestation verified")["run"]
    script = run.split("<<'PIN'\n", maxsplit=1)[1].split("\nPIN\n", maxsplit=1)[0]
    (tmp_path / "pyproject.toml").write_text(
        "[project]\nname = 'app'\ndependencies = [" + ", ".join(dependencies) + "]\n", encoding="utf-8"
    )
    found = subprocess.run([sys.executable, "-c", script], cwd=tmp_path, capture_output=True, text=True, check=True)
    assert found.stdout.strip() == printed
