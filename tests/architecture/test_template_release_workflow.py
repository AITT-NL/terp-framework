"""The generated app's release workflow: who holds what, and what runs with the key (ADR 0228).

``template/project/.github/workflows/release.yml`` cuts an app's signed release on a ``v*`` tag
in four jobs on GitHub-hosted runners: ``build``, ``gate``, ``sign`` and ``publish``. Decision 3
gives each job only its own credential, and decision 2 lets only a release tag reach the key.
It is no template: every app gets the same file, copied as it is, and an app without a frontend
skips the gate's frontend steps when it runs. Held here:
- the triggers, and that nothing but a release tag is admitted, run under bash;
- each job's credential: no ``id-token`` outside ``sign``, which runs in ``release``; no
  ``contents: write`` outside ``publish``; ``packages: write`` only in ``build``;
- no cache, hosted runners only, every action pinned by commit SHA, no credential left in a
  checkout, and the history where a secret scan reads it;
- that ``build`` and ``sign`` run the newest framework release's tools and never the app's
  environment (ADR 0187 decision 6), ``sign`` verifying the signer's attestation before it
  runs the image by the attested digest, the lookup run under bash against a fake ``gh``;
- that the OIDC request variables are passed into the signer's container by name, and nowhere
  else;
- that ``publish`` attaches only the files ``sign`` wrote, by their SHA-256.
"""

from __future__ import annotations

import os
import pathlib
import re
import shutil
import subprocess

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
_DIGEST = "ab" * 32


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


def _bash() -> str:
    """bash, as the runner has it: Git's own on Windows, never the one that starts WSL."""
    if os.name == "nt":
        git = shutil.which("git")
        found = [parent / "bin" / "bash.exe" for parent in pathlib.Path(git).resolve().parents] if git else []
        candidate = next((str(path) for path in found if path.is_file()), None)
    else:
        candidate = shutil.which("bash")
    if candidate is None:
        pytest.skip("no bash to run the workflow's shell with")
    return candidate


def _run_step(step: dict, tmp_path: pathlib.Path, env: dict[str, str], *, gh: str = "") -> subprocess.CompletedProcess[str]:
    """Run *step*'s shell as GitHub does (``bash -e -o pipefail``), with *env*, a ``GITHUB_OUTPUT``
    of its own, and a fake ``gh`` whose body is *gh*."""
    tools = tmp_path / "bin"
    tools.mkdir(exist_ok=True)
    (tools / "gh").write_text("#!/bin/sh\n" + gh, encoding="utf-8", newline="\n")
    (tools / "gh").chmod(0o755)
    script = tmp_path / "step.sh"
    script.write_text(step["run"], encoding="utf-8", newline="\n")
    output = tmp_path / "output"
    output.write_text("", encoding="utf-8")
    full = {**os.environ, **env, "GITHUB_OUTPUT": output.as_posix(), "PATH": os.pathsep.join([str(tools), os.environ["PATH"]])}
    return subprocess.run([_bash(), "--noprofile", "--norc", "-e", "-o", "pipefail", script.as_posix()],
                          env=full, capture_output=True, text=True, check=False)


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
    assert check["env"]["REF_TYPE"] == "${{ github.ref_type }}"


@pytest.mark.parametrize(("ref_type", "ref", "unset", "refusal"), [
    ("tag", "v1.4.0", set(), None),
    ("branch", "main", set(), "a release runs on a v* tag, and main is none"),
    ("tag", "nightly", set(), "a release runs on a v* tag, and nightly is none"),
    ("tag", "v1.4.0", {"TERP_SIGNER_KEY_URL", "TERP_SIGNER_PUBLIC_KEY"},
     "set the repository variables TERP_SIGNER_KEY_URL TERP_SIGNER_PUBLIC_KEY before cutting a release"),
])
def test_the_first_step_refuses_any_ref_but_a_release_tag_and_names_every_variable_unset(
    workflow: dict, tmp_path: pathlib.Path, ref_type: str, ref: str, unset: set[str], refusal: str | None
) -> None:
    check = workflow["jobs"]["build"]["steps"][0]
    assert {name for name in check["env"] if name.startswith("TERP_")} == _VARIABLES
    assert all(check["env"][name] == f"${{{{ vars.{name} }}}}" for name in _VARIABLES)
    env = {"REF_TYPE": ref_type, "GITHUB_REF_NAME": ref, **{name: "" if name in unset else "set" for name in _VARIABLES}}
    ran = _run_step(check, tmp_path, env)
    if refusal is None:
        assert ran.returncode == 0, ran.stdout + ran.stderr
    else:
        assert ran.returncode == 1 and refusal in ran.stdout, ran.stdout + ran.stderr


def test_each_job_holds_only_its_own_credential(workflow: dict) -> None:
    jobs = workflow["jobs"]
    assert set(jobs) == {"build", "gate", "sign", "publish"}
    assert jobs["build"]["permissions"] == {"contents": "read", "packages": "write"}
    assert jobs["gate"]["permissions"] == {"contents": "read", "packages": "read"}
    assert jobs["sign"]["permissions"] == {"contents": "read", "packages": "read", "id-token": "write"}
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


def test_no_cache_hosted_runners_only_every_action_pinned_and_no_credential_left_behind(workflow: dict) -> None:
    for name, job in workflow["jobs"].items():
        assert job["runs-on"] == "ubuntu-latest", f"{name}: a GitHub-hosted runner, never a self-hosted one"
        assert not _uses(job, "actions/cache"), f"{name}: no cache"
        for step in _uses(job, "astral-sh/setup-uv"):
            assert step["with"]["enable-cache"] is False, f"{name}: setup-uv caches nothing"
        for step in _uses(job, "actions/setup-node"):
            assert step["with"]["package-manager-cache"] is False, f"{name}: setup-node caches nothing"
            assert "cache" not in step["with"]
        for step in _uses(job, "actions/checkout"):
            assert step["with"]["persist-credentials"] is False, f"{name}: the checkout keeps no credential"
        for step in job["steps"]:
            if "uses" in step:
                assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", step["uses"]), f"{name}: {step['uses']}"
    for name in ("gate", "sign"):
        (checkout,) = _uses(workflow["jobs"][name], "actions/checkout")
        assert checkout["with"]["fetch-depth"] == 0, f"{name}: the secret scan reads the whole history"


def test_build_runs_the_newest_framework_release_s_toolchain_and_none_of_the_app_s_environment(workflow: dict) -> None:
    build = workflow["jobs"]["build"]
    building = _step(build, "Build and push the images")
    assert building["env"]["FRAMEWORK"] == "${{ steps.framework.outputs.version }}"
    assert building["run"].startswith('cd "$RUNNER_TEMP"\n'), "outside the checkout, so no project is found"
    assert 'uvx --no-config --python 3.15 --from "terp-cli[release]==$FRAMEWORK" terp release build' in building["run"]
    assert '--repo "$GITHUB_WORKSPACE"' in building["run"]
    for step in build["steps"]:
        run = step.get("run", "")
        for tool in ("uv sync", "uv run", "npm ", "npx ", "pip ", "docker compose"):
            assert tool not in run, f"build runs {tool.strip()!r}: the app's environment, beside the push credential"


@pytest.mark.parametrize(("job", "name"), [
    ("build", "The newest framework release"),
    ("sign", "The newest framework release's signer, its attestation verified"),
])
def test_the_newest_framework_release_is_the_highest_published_version(
    workflow: dict, tmp_path: pathlib.Path, job: str, name: str
) -> None:
    step = _step(workflow["jobs"][job], name)
    assert "--exclude-drafts --exclude-pre-releases" in step["run"]
    releases = "v0.9.0 v0.47.0 v0.100.0-rc1 v0.46.2 v0.47.0-rc2 nightly"
    log = tmp_path / "gh.log"
    gh = (f'echo "$*" >> "{log.as_posix()}"\n'
          f'case "$1 $2" in "release list") printf "%s\\n" {releases} ;; '
          f'"attestation verify") printf "%s" "$FAKE_DIGEST" ;; esac\n')
    ran = _run_step(step, tmp_path, {"GH_TOKEN": "t", "FAKE_DIGEST": _DIGEST}, gh=gh)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    written = (tmp_path / "output").read_text(encoding="utf-8").splitlines()
    if job == "build":
        assert written == ["version=0.47.0"], "the highest published release, never a pre-release"
        return
    assert written == [f"image=ghcr.io/aitt-nl/terp-signer@sha256:{_DIGEST}"], "run by the attested digest alone"
    verified = log.read_text(encoding="utf-8").splitlines()[-1]
    assert verified.startswith("attestation verify oci://ghcr.io/aitt-nl/terp-signer:v0.47.0 --repo AITT-NL/terp-framework")
    assert "--signer-workflow AITT-NL/terp-framework/.github/workflows/release.yml" in verified
    assert "--source-ref refs/tags/v0.47.0" in verified and "--deny-self-hosted-runners" in verified


@pytest.mark.parametrize(("releases", "digest", "refusal"), [
    ("", _DIGEST, "no framework release could be read"),
    ("v0.47.0", "", "has no attestation from the framework's release workflow"),
    ("v0.47.0", "not-a-digest", "has no attestation from the framework's release workflow"),
])
def test_without_a_release_or_an_attested_digest_nothing_is_signed(
    workflow: dict, tmp_path: pathlib.Path, releases: str, digest: str, refusal: str
) -> None:
    step = _step(workflow["jobs"]["sign"], "The newest framework release's signer, its attestation verified")
    gh = (f'case "$1 $2" in "release list") printf "%s\\n" {releases} ;; '
          '"attestation verify") [ -n "$FAKE_DIGEST" ] || exit 1; printf "%s" "$FAKE_DIGEST" ;; esac\n')
    ran = _run_step(step, tmp_path, {"GH_TOKEN": "t", "FAKE_DIGEST": digest}, gh=gh)
    assert ran.returncode == 1 and refusal in ran.stdout, ran.stdout + ran.stderr
    assert (tmp_path / "output").read_text(encoding="utf-8") == "", "no signer is named"


def test_sign_runs_the_verified_signer_and_none_of_the_app_s_code(workflow: dict) -> None:
    sign = workflow["jobs"]["sign"]
    chosen = _step(sign, "The newest framework release's signer, its attestation verified")
    signing = _step(sign, "Sign the release with the signer image")
    assert chosen["id"] == "signer" and signing["env"]["SIGNER"] == "${{ steps.signer.outputs.image }}"
    names = [step.get("name") for step in sign["steps"]]
    assert names.index(chosen["name"]) < names.index(signing["name"])
    assert '"$SIGNER" sign --repo /repo' in signing["run"] and "--hosts separated" in signing["run"]
    assert '"kms-sign", "azure-key-vault"' in signing["run"]
    assert {name for name in signing["env"] if name.startswith("TERP_")} == _VARIABLES
    uses = {step["uses"].split("@", maxsplit=1)[0] for step in sign["steps"] if "uses" in step}
    assert uses == {"actions/checkout", "actions/download-artifact", "actions/upload-artifact"}
    for step in sign["steps"]:
        run = step.get("run", "")
        for tool in ("uv ", "uvx ", "npm ", "npx ", "pip ", "docker compose", "terp release build", "terp release gate"):
            assert tool not in run, f"sign runs {tool.strip()!r}"


def test_the_oidc_request_variables_are_passed_by_name_into_the_signer_s_container_and_nowhere_else(workflow: dict) -> None:
    signing = _step(workflow["jobs"]["sign"], "Sign the release with the signer image")
    docker = signing["run"][signing["run"].index("docker run"):signing["run"].index("--out-dir /out")]
    assert re.findall(r"(?<=\s)-e \S+", docker) == [f"-e {name}" for name in _OIDC], "these two, by name, and nothing else"
    assert "--env-file" not in docker and "--env " not in docker
    text = _WORKFLOW.read_text(encoding="utf-8")
    for name in _OIDC:
        assert text.count(name) == 1, f"{name} appears once, on the signer's docker run"


def test_the_gate_pulls_with_a_credential_written_apart_from_the_app_s_run(workflow: dict) -> None:
    gate = workflow["jobs"]["gate"]
    credential = _step(gate, "The pull credential")
    gating = _step(gate, "Run the release profile against the pushed images")
    assert credential["env"] == {"TOKEN": "${{ github.token }}"}
    assert "TOKEN" not in gating["env"], "the token is in no environment the app's code runs in"
    assert '--pull-credentials "$RUNNER_TEMP/pull/config.json"' in gating["run"]
    assert gating["env"]["BUILD"] == "${{ needs.build.outputs.build }}"
    assert _uses(gate, "actions/upload-artifact")[0]["with"]["name"] == "terp-release-gate"
    assert _uses(workflow["jobs"]["sign"], "actions/download-artifact")[0]["with"]["name"] == "terp-release-gate"
    assert workflow["jobs"]["build"]["outputs"] == {"build": "${{ steps.build.outputs.document }}"}


def test_publish_attaches_only_the_files_sign_wrote(workflow: dict, tmp_path: pathlib.Path) -> None:
    sign, publish = workflow["jobs"]["sign"], workflow["jobs"]["publish"]
    assert sign["outputs"] == {"files": "${{ steps.sign.outputs.files }}"}
    signing = _step(sign, "Sign the release with the signer image")
    assert 'echo "files=$(cd "$out" && sha256sum -- * | base64 -w0)" >> "$GITHUB_OUTPUT"' in signing["run"]
    assert [step.get("uses", "").split("@")[0] or step.get("name") for step in publish["steps"]] == [
        "actions/download-artifact", "The files are the ones sign wrote, and no others",
        "Attach the signed release to the tag's GitHub release",
    ], "publish runs no checkout and nothing of the app"
    check = _step(publish, "The files are the ones sign wrote, and no others")
    assert check["env"] == {"FILES": "${{ needs.sign.outputs.files }}"}

    import base64
    import hashlib

    release = tmp_path / "work" / "release"
    release.mkdir(parents=True)
    (release / "release.dsse.json").write_bytes(b"{}")
    listed = f"{hashlib.sha256(b'{}').hexdigest()}  release.dsse.json\n".encode()
    files = base64.b64encode(listed).decode()
    env = {"FILES": files, "RUNNER_TEMP": tmp_path.as_posix()}
    script = check | {"run": f'cd "{(tmp_path / "work").as_posix()}"\n' + check["run"]}
    assert _run_step(script, tmp_path, env).returncode == 0
    (release / "planted.json").write_bytes(b"{}")
    assert _run_step(script, tmp_path, env).returncode != 0, "a file sign did not write is refused"
    (release / "planted.json").unlink()
    (release / "release.dsse.json").write_bytes(b"[]")
    assert _run_step(script, tmp_path, env).returncode != 0, "a file changed since sign is refused"

    attach = _step(publish, "Attach the signed release to the tag's GitHub release")["run"]
    assert 'gh release create "$GITHUB_REF_NAME" release/* --repo "$GITHUB_REPOSITORY" --verify-tag' in attach, (
        "created with its files in one call, so an immutable release is born complete")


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


def test_release_rule_comparison_resolves_a_published_tag_or_refuses_incomplete_history(
    workflow: dict, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    step = _step(workflow["jobs"]["gate"], "Resolve the previous published release for rule retirements")
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init"], check=True)
    subprocess.run(["git", "-c", "user.name=Example", "-c", "user.email=example@example.invalid",
                    "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-m", "Released"], check=True)
    subprocess.run(["git", "tag", "v1"], check=True)
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    output = tmp_path / "env"
    env = {"GITHUB_ENV": output.as_posix(), "GITHUB_REPOSITORY": "example/app", "GITHUB_REF_NAME": "v2"}
    gh = """test "$1 $2 $3" = "api --paginate --slurp" || exit 1
echo '[[{"tag_name":"v2","published_at":"2026-03-01","draft":false},{"tag_name":"v3","published_at":"2026-04-01","draft":true},
        {"tag_name":"tooling","published_at":"2026-03-15","draft":false}],
       [{"tag_name":"v1","published_at":"2026-02-01","draft":false}]]'"""
    ran = _run_step(step, tmp_path, env, gh=gh)
    assert ran.returncode == 0, ran.stderr
    assert output.read_text().strip() == f"TERP_RULES_RELEASE_REF={sha}"
    output.unlink()
    assert _run_step(step, tmp_path, env, gh="echo '[[]]'").returncode == 0
    assert output.read_text().strip() == "TERP_RULES_RELEASE_REF=none"
    output.unlink()
    for failed in ("exit 1", gh.replace('"v1"', '"v-missing-tag"')):
        assert _run_step(step, tmp_path, env, gh=failed).returncode != 0
        assert not output.exists()
