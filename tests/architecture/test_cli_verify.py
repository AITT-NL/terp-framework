"""``terp verify`` — the one-command gate over declared profiles.

The profile table is the single source of truth for "what does green mean":
these assertions hold its shape (profiles ratchet up, categories stay in the
known set, every check declares a scope), the manifest surface a driving tool
configures its gate from, and the runner's verdict/envelope semantics — using
the in-process architecture check so the suite spawns no npm/uv toolchains.
"""

from __future__ import annotations

import functools
import inspect
import itertools
import json
import pathlib
import re
import shlex
import subprocess
import sys
from collections.abc import Callable, Iterator

import pytest

# terp-cli is not pip-installed in the dev venv; inject its src (as the other CLI tests do).
_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_CLI_SRC = _REPO_ROOT / "packages" / "backend" / "cli" / "src"
sys.path.insert(0, str(_CLI_SRC))

from terp.cli import main, profile_ids, verify_checks, verify_manifest
from terp.cli.verify import (
    PROFILES,
    VerifyCheck,
    _json_documents,
    _run_api_docs_drift,
    _run_platform_install,
    _run_production_readiness,
    _run_subprocess,
)

from .deployment_fixtures import seed

_EXAMPLE_ROOT = _REPO_ROOT / "apps" / "example"

#: The gate categories a driving tool understands (the Studio's issue tabs).
_KNOWN_CATEGORIES = {
    "architecture",
    "backend-tests",
    # Its own category rather than "build": a driving tool groups a failing unit test
    # with the other test results, not with a compile error, and the two failures ask
    # very different things of whoever reads them.
    "frontend-tests",
    "frontend-boundaries",
    "build",
    "conformance",
}


# --------------------------------------------------------------------------- #
# the profile table — the declared meaning of green
# --------------------------------------------------------------------------- #
def test_profiles_ratchet_up() -> None:
    # Each profile is a superset of the previous: a stricter tier can never
    # silently drop a check the cheaper tier ran.
    quick, full, release = (
        {check.id for check in PROFILES[name]} for name in ("quick", "full", "release")
    )
    assert profile_ids() == ("quick", "full", "release")
    assert quick < full < release


def test_every_check_is_well_formed() -> None:
    seen_ids: set[str] = set()
    for profile, checks in PROFILES.items():
        for check in checks:
            assert check.category in _KNOWN_CATEGORIES, f"{profile}/{check.id}"
            assert check.command.strip(), f"{profile}/{check.id}: empty command"
            assert check.scope, f"{profile}/{check.id}: a check must declare its input scope"
            seen_ids.add(check.id)
    assert "architecture" in seen_ids


def test_every_in_process_runner_is_dispatched() -> None:
    """A check declaring an in-process runner must have a branch that calls it.

    Found by mutation, not by reasoning: removing the dispatch branch for a new check
    left every test green. `runner` is a plain string, and the dispatch chain ends in
    an `else` that shells the check's `command` — so an unhandled runner does not
    raise, it runs `terp verify --only <id>` in a child process, whose code is the
    same code and also does not handle it. The check recurses until something runs
    out, and what a reader sees is a gate that hangs rather than one that is wired
    wrong.

    Reads the dispatch chain from the source because the branches are statements and
    there is nothing to introspect. The declared side comes from the live PROFILES
    table, so a runner added to a check is covered here the day it is added.
    """
    declared = {
        check.runner for checks in PROFILES.values() for check in checks
    } - {"subprocess"}
    assert declared, "no in-process runners found — this test would check nothing"
    branch = re.compile(r'check\.runner == "([a-z0-9-]+)"')
    source = (_CLI_SRC / "terp" / "cli" / "verify.py").read_text(encoding="utf-8")
    dispatched = set(branch.findall(source))
    # The runners that live beside their checks are handed over as one set, each with a branch
    # there; "rules" is the function's last line, which reads the check's id.
    named = getattr(verify_checks, "NAMED_RUNNERS", frozenset())
    if "check.runner in NAMED_RUNNERS" in source:
        dispatched |= named & ({"rules"} | set(branch.findall(inspect.getsource(verify_checks.run_named_check))))
    missing = sorted(declared - dispatched)
    assert not missing, (
        f"{missing} declare an in-process runner that nothing dispatches. The chain's "
        "else branch shells the check's own command, so each of these re-invokes "
        "`terp verify --only <id>` in a child process that does the same thing again."
    )


def test_every_manifest_command_runs_as_written(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A driving tool runs each check's command verbatim, as a fixed argv (Studio offers it as
    "Re-validate with:"). Three ran `terp verify --only <id>` for a check the default profile,
    quick, does not hold, so each exited 1 with "names no check of profile 'quick'". So every
    command parses as an argument list of a tool the gate knows, and every `terp verify` one is
    dry-run here with --list, which resolves its --only against its profile and runs nothing."""
    tools = {"gitleaks", "lint-imports", "npm", "terp", "uv"}
    for profile in PROFILES:
        for entry in verify_manifest(profile, tmp_path)["checks"]:
            argv = shlex.split(entry["command"])
            assert argv and argv[0] in tools, entry
            if argv[:2] != ["terp", "verify"]:
                continue
            with pytest.raises(SystemExit) as excinfo:
                main([*argv[1:], "--root", str(tmp_path), "--list"])
            assert excinfo.value.code == 0, (profile, entry["command"], excinfo.value.code)
            capsys.readouterr()


def test_the_full_profile_is_the_template_ci_surface() -> None:
    # The merge bar: architecture gate, backend tests, the delegated AppSec
    # baseline (ADR 0085), and the frontend chain — the exact blocking checks
    # the generated project's CI runs. Dropping one here would make "verify is
    # the source of truth" a lie.
    ids = {check.id for check in PROFILES["full"]}
    assert ids == {
        "platform-install",
        "env-seams",
        # Can a tool still navigate this app? The compose file is edited
        # constantly, increasingly by an agent, and a small part of it is
        # load-bearing (which service serves what, and through which port
        # variables). On the merge bar rather than beside it because the
        # failure it catches is silent: the app builds, runs and passes
        # everything else while no workbench can find its way around it.
        "workbench",
        # ...and does the deploy declaration tell the truth about the deployment? The
        # same rule pointed at the production profile (ADR 0184): a tool that deploys
        # the app acts on what deployment.json says, so a lie there is a deploy that
        # goes wrong on the first day an app grows a worker. Truth only, never shape.
        "deployment",
        # ...and can its images be built from what is committed? They install exactly the
        # committed locks, so a dependency added without re-locking is an image that
        # cannot be built, found by whoever runs the deploy. Red for a managed app only.
        "locks",
        # ...and, where deployment.json says "build": "generated", are the build files the
        # generator's render? A copy that is not the render is a build nobody declared, and
        # the gate never writes: `terp deployment render` does (ADR 0187).
        "generated",
        # Would this deployment ship something that cannot be taken back? A
        # dev stack that is wrong does not come up; a deployment that is wrong
        # comes up perfectly, so this one belongs on the merge bar rather than
        # beside it. It checks safety only, never shape.
        "deploy-safety",
        # ...and would it come up at all? Three of the platform's boot refusals are
        # decided by what the control plane declares, and outside production the same
        # states only log. So an app could declare a job, name no actor for its
        # writes, and take a green full profile to a deployment that refuses to
        # start — every surface agreeing, because none of them asked.
        "production-readiness",
        "architecture",
        "backend-tests",
        # ...and does every read of the app open, with nothing saved and with example rows? A
        # test asks what somebody thought of; a list that answers 500 for everybody passes the
        # type check, the rules and every test that does not ask for it (ADR 0257).
        "backend-reads",
        # ...and could those tests have failed on the lines this change writes? A change
        # may not add a mutant no test notices (ADR 0232): coverage says a line ran, this
        # says a test would see it change. Its TypeScript half asks the same of the
        # frontend's lines, with Stryker.
        "diff-mutation",
        "frontend-diff-mutation",
        "appsec-baseline",
        # The app's own declared import contracts. In the profile rather than in a
        # second command, because `terp guide package-boundaries` prescribes them and
        # this profile claims to be what CI enforces — an app that followed the guide
        # had a boundary the claim did not cover. No workflow change propagates it:
        # the template's CI runs `terp verify --profile full` and delegates the list.
        "package-boundaries",
        # Does a call leave out an argument its function needs? The TypeScript half has its
        # type check; a Python call that cannot work was found by whoever pressed the button
        # (ADR 0256). Only calls that fail whenever they run, never the types in general.
        "backend-calls",
        # Is every distribution the app imports one it declares? No Terp rule can
        # answer it — the import-name to distribution-name mapping needs installed
        # metadata — so it is delegated to deptry, and it is BLOCKING here rather
        # than advisory: the failure is a green gate over an undeclared import on a
        # path no test reaches, which is a control or it is nothing.
        "dependency-hygiene",
        # Did who-can-reach-what change without a committed baseline accepting it? The
        # access graph could always answer it; nothing asked. On the merge bar because a
        # widening is a one-line edit and reviewing it is the whole control.
        "authz-surface",
        "rules-surface",
        "rules-approvals",
        "rule-bounds",
        "rule-examples",
        # Does each module's decision set agree with the rules its tables declare, and
        # does a module the project makes declaration-first declare one? The start holds
        # the first (ADR 0233); only the project's pyproject.toml can answer the second.
        "decisions",
        # ...and is each decision made in code verified by its owner's confirmed examples,
        # run through its operation at this revision (ADR 0236)? Only a run can say: the
        # record's revision of a custom entry excludes the code that makes it.
        "decision-examples",
        # Is anything the app depends on known to be vulnerable? Release-only until
        # the audit that found it noticed what that meant in practice: a consumer's CI
        # runs THIS profile, so the answer reached nobody until a release someone
        # remembered to cut. The original argument — advisory databases move
        # independently of the code, so a red here is "do not ship" rather than "this
        # change broke something" — is about the merge bar, and it is a reason to read
        # the result carefully rather than a reason not to produce it.
        "dependency-audit-python",
        "dependency-audit-npm",
        "frontend-boundaries",
        "routes-drift",
        # Does the committed API contract still describe the API the app serves? A
        # native client already installed, or a site built elsewhere, runs against
        # whatever ships next, and a removed field is a one-line edit every other check
        # passes (ADR 0194). Before api-client, which generates from that same file.
        "api-contract",
        # The generated API client is an INPUT to the typecheck below and is
        # gitignored, so a fresh checkout has none: producing it belongs to the
        # profile, not to whatever steps a scaffolded workflow happens to list.
        "api-client",
        "frontend-typecheck",
        # The layer between a type check and a browser. Conditional on the app
        # declaring a `test` script, so an app rendered before the seam existed
        # skips with a note rather than turning red on upgrade -- but an app that
        # declares the script and cannot run it is a failure, not a skip.
        "frontend-tests",
        "frontend-screens",
        "frontend-build",
    }


def test_the_routes_drift_check_runs_before_the_typecheck() -> None:
    """A stale route table (ADR 0092) fails the *typecheck*, on the app's own screens,
    when the real fault is one unregenerated artifact. Ordering the drift check first
    means the author reads "regenerate the route table" instead of a pile of type
    errors in code they just wrote."""
    for profile, checks in PROFILES.items():
        ids = [check.id for check in checks]
        if "routes-drift" in ids and "frontend-typecheck" in ids:
            assert ids.index("routes-drift") < ids.index("frontend-typecheck"), profile


def test_the_api_client_is_generated_before_the_typecheck() -> None:
    """The typed client is generated from the backend contract and gitignored, so a
    fresh checkout has none and `tsc` is the only thing that reads it (Vite erases
    type-only imports, so `build` passes without it). Generating it after the
    typecheck would report a pile of implicit-any errors across the app's own screens
    whose single cause is one artifact that was never written."""
    for profile, checks in PROFILES.items():
        ids = [check.id for check in checks]
        if "api-client" in ids and "frontend-typecheck" in ids:
            assert ids.index("api-client") < ids.index("frontend-typecheck"), profile


def test_every_profile_that_typechecks_the_frontend_generates_its_client() -> None:
    """The pair is the invariant, in both directions: a profile that type-checks
    without generating is measuring a stale artifact (or none at all), which is the
    exact shape of a green gate over a red build."""
    for profile, checks in PROFILES.items():
        ids = {check.id for check in checks}
        assert ("frontend-typecheck" in ids) == ("api-client" in ids), profile


def test_frontend_typecheck_tracks_every_input_to_its_generated_client() -> None:
    """A contract-only edit can break or repair TypeScript without touching the UI."""
    for profile, checks in PROFILES.items():
        by_id = {check.id: check for check in checks}
        if "frontend-typecheck" in by_id:
            scope = set(by_id["frontend-typecheck"].scope)
            assert "frontend/**" in scope, profile
            assert {"openapi.json", "control_plane/**", "app/**"} <= scope, profile
            assert set(by_id["api-client"].scope) <= scope, profile


def test_no_manifest_command_needs_a_shell() -> None:
    """A driving tool runs manifest commands as a fixed argv with no shell — the
    Studio does, deliberately, because these execute project-controlled code. A
    composite command therefore cannot run there: `&&` reaches the first program as
    an argument, and its complaint is reported as the app's own red. Checks that
    compose steps publish a self-referential `terp verify --only <id>` instead and
    do the composing inside an in-process runner."""
    for profile, checks in PROFILES.items():
        for check in checks:
            for operator in ("&&", "||", "|", ";"):
                assert operator not in check.command, (
                    f"{profile}/{check.id}: {check.command!r} composes with "
                    f"{operator!r}, which a shell-less driver cannot execute"
                )


def _template_ci() -> str:
    return (
        _REPO_ROOT / "template" / "project" / ".github" / "workflows" / "ci.yml.jinja"
    ).read_text(encoding="utf-8")


def test_the_template_ci_delegates_its_check_list_to_the_profile() -> None:
    """CI installs the toolchain; the profile decides what green means.

    The equivalence between the two used to be maintained by hand — CI restated each
    check's command, and a test here asserted the string was present. That is a mirror,
    not an equivalence, and it holds only for a freshly rendered app: the workflow is
    SCAFFOLDED, so a fielded app's copy freezes at the version it was rendered from
    while its packages keep moving. A check added to a profile then reaches the
    template and this test, and never reaches the app — whose CI goes on reporting
    green over a list years out of date. That is the failure this guard exists for now,
    and the reason it derives the forbidden set from PROFILES rather than naming
    commands: restating any check is the defect, whichever one it is.
    """
    workflow = _template_ci()
    assert "terp verify --profile full" in workflow, (
        "the generated CI must invoke the profile rather than enumerate its checks"
    )
    for profile, checks in PROFILES.items():
        for check in checks:
            if check.command.startswith("terp verify"):
                continue  # the self-referential form IS how CI invokes one check
            assert check.command not in workflow, (
                f"{profile}/{check.id}: the template CI restates this check's command "
                f"({check.command!r}). A restated list freezes at the version an app "
                "was rendered from while its packages move on, so the gate silently "
                "stops verifying whatever was added since. Invoke the profile instead."
            )


def test_the_template_ci_reaches_every_blocking_check() -> None:
    """Delegation is only worth as much as its coverage.

    The profiles CI invokes must between them reach every check meant to block a
    merge. What CI deliberately leaves out is asserted exactly, so a check dropped by
    accident cannot hide behind "it must have been advisory".
    """
    workflow = _template_ci()
    reached = {check.id for check in PROFILES["full"]}
    reached |= {
        check.id for check in PROFILES["release"] if f"--only {check.id}" in workflow
    }
    unreached = {check.id for check in PROFILES["release"]} - reached
    assert unreached == set(), (
        "every release check must be reached by the generated CI, through the full "
        "profile or through an explicit --only step. The dependency audits were the "
        "standing exception, on the argument that advisory databases move with the "
        "world rather than with the change — which is a reason to read a red one "
        f"carefully, not to withhold it from CI. It now leaves out {sorted(unreached)}"
    )


def test_platform_install_runs_first_in_every_profile() -> None:
    """It decides whether the rest of the run means anything, so nothing may precede
    it. A gate run against a Terp set at two versions proves nothing about the app in
    either direction (ADR 0063): the green is not evidence, and a red may belong to the
    mismatch rather than to the code. This used to be asserted as a `--only
    platform-install` step in the scaffolded workflow, which a fielded app could lose
    by never re-rendering; ordering it here binds every driver of the profile."""
    for profile, checks in PROFILES.items():
        assert checks[0].id == "platform-install", profile


def test_an_adoption_hint_is_readable_in_text_mode(tmp_path: pathlib.Path) -> None:
    """A check that passes by SKIPPING has to say so where people look.

    `routes-drift` passes on an app that has not adopted route types (ADR 0092) and
    carried the "add the routes script" hint only in `--format json`'s output_tail — an
    opt-in announced in machine mode does not get adopted. The `note:` prefix marks
    output worth reading on a PASS; everything else stays quiet, because a passing
    check's output is otherwise a whole test log.
    """
    from terp.cli.verify import NOTE_PREFIX, _run_routes_drift

    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend" / "package.json").write_text('{"scripts": {}}', encoding="utf-8")
    exit_code, output = _run_routes_drift(tmp_path)
    assert exit_code == 0, "an unadopted generator must not fail the gate"
    assert output.startswith(NOTE_PREFIX)
    assert "terp-routes" in output


def test_every_adoptable_skip_is_readable_in_text_mode(tmp_path: pathlib.Path) -> None:
    """The rule above, held for EVERY check that passes by skipping — not one of them.

    `routes-drift` got the `note:` treatment when it was reported and `api-docs-drift`
    did not, so `docs/ not committed - drift check skipped (commit docs/ to enable)`
    stayed invisible in the only mode a human reads. One check fixed is not the rule
    kept: the hint IS the adoption mechanism, so a check that skips silently has no
    way of ever being turned on.

    Asserted per check rather than as a single case, because the failure mode is a new
    skipping check added without the prefix — which no test of one existing check can
    see. The distinction being held is *adoptable* versus *inapplicable*: `no frontend/
    - routes-drift not applicable` stays plain on purpose, because a backend-only app
    has nothing to turn on and a hint there would be noise.
    """
    from terp.cli.verify import (
        NOTE_PREFIX,
        _run_api_client,
        _run_api_docs_drift,
        _run_package_boundaries,
        _run_routes_drift,
    )

    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "package.json").write_text('{"scripts": {}}', encoding="utf-8")

    (tmp_path / "pyproject.toml").write_text('[project]\nname = "x"\n', encoding="utf-8")
    _git(tmp_path, "init", "-q")
    adoptable = {
        "routes-drift": _run_routes_drift,
        "api-client": _run_api_client,
        "api-docs-drift": _run_api_docs_drift,
        "package-boundaries": _run_package_boundaries,
    }
    for check_id, run in sorted(adoptable.items()):
        exit_code, output = run(tmp_path)
        assert exit_code == 0, f"{check_id}: an unadopted feature must not fail the gate"
        assert output.startswith(NOTE_PREFIX), (
            f"{check_id} passes by skipping but its hint is invisible in text mode — "
            f"the runner only prints a passing check's output when it carries "
            f"{NOTE_PREFIX!r}, so this adoption hint reaches nobody. Got: {output!r}"
        )


def test_a_declared_package_boundary_is_in_the_profile(tmp_path: pathlib.Path) -> None:
    """An app that declares import contracts gets them checked by `terp verify`.

    `terp guide package-boundaries` prescribes import-linter contracts, and this profile
    is documented as exactly what CI enforces. While the linter lived outside the profile
    those two statements contradicted each other, and the app paid: it wrote a pytest
    wrapper shelling out to the console script, or forgot the command and shipped a
    boundary nothing verified.

    Three states, and the middle one is the point:

    * no contracts declared → skip with a note, because an upgrade must not fail a gate
      for a seam the app never wired;
    * contracts declared, linter missing → RED. A declared boundary that cannot be
      checked is not a boundary, and answering "ok" there is the exact failure this
      check removes;
    * contracts declared and runnable → the linter's own verdict.

    The table is read as TOML, not matched as text: `[[tool.importlinter.contracts]]`
    alone creates the table, so an app that declares only contracts is still covered —
    and the word appearing in a comment is not.
    """
    from terp.cli.verify import PROFILES, _run_package_boundaries

    for profile, checks in PROFILES.items():
        ids = [check.id for check in checks]
        assert "package-boundaries" in ids, (
            f"{profile} does not run the app's declared package graph, so an app that "
            "followed `terp guide package-boundaries` has a boundary this profile "
            "claims to enforce and does not"
        )
        assert ids.index("package-boundaries") > ids.index("architecture"), (
            f"{profile}: the app's own graph is checked after Terp's own rules"
        )

    (tmp_path / "pyproject.toml").write_text('[project]\nname = "x"\n', encoding="utf-8")
    exit_code, output = _run_package_boundaries(tmp_path)
    assert exit_code == 0, "an app with no contracts must not fail the gate"
    assert "importlinter" in output

    # Declared through the contracts array alone — the table is implicit, and a text
    # match for the section header would miss it.
    (tmp_path / "pyproject.toml").write_text(
        '[[tool.importlinter.contracts]]\nname = "c"\n', encoding="utf-8"
    )
    exit_code, output = _run_package_boundaries(tmp_path)
    assert exit_code != 0, (
        "contracts are declared, so the check must reach the linter and report its "
        f"verdict rather than skipping; got exit 0 with {output!r}"
    )


def test_a_mixed_install_fails_the_gate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """Lockstep (ADR 0063) makes a disagreeing set a forgotten pin, not a supported
    combination — so it is refused, not reported. `terp --version` already warned
    about this, but a warning in a command nobody runs before shipping is not a
    control."""
    import terp.cli.version as version_module

    monkeypatch.setattr(
        version_module,
        "installed_terp_versions",
        lambda: {"terp-core": "0.5.4", "terp-cli": "0.5.4", "terp-cap-oidc": "0.5.3"},
    )
    exit_code, output = _run_platform_install(tmp_path)
    assert exit_code == 1
    assert "terp-cap-oidc" in output, "the failure must name the package that disagrees"
    assert "0.5.4" in output, "and the version the rest of the set is on"

    monkeypatch.setattr(
        version_module,
        "installed_terp_versions",
        lambda: {"terp-core": "0.5.4", "terp-cli": "0.5.4"},
    )
    assert _run_platform_install(tmp_path)[0] == 0


def test_an_undescribable_environment_fails_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """The CLI running the check is itself a ``terp-*`` distribution, so an empty set
    means the environment cannot describe itself. Passing would make the check
    weakest exactly where the install is most broken."""
    import terp.cli.version as version_module

    monkeypatch.setattr(version_module, "installed_terp_versions", dict)
    assert _run_platform_install(tmp_path)[0] == 1


def _backend_consistent_at(monkeypatch: pytest.MonkeyPatch, version: str) -> None:
    import terp.cli.version as version_module

    monkeypatch.setattr(
        version_module,
        "installed_terp_versions",
        lambda: {"terp-core": version, "terp-cli": version},
    )


def _write_manifest(path: pathlib.Path, dependencies: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"name": "x", "dependencies": dependencies}), encoding="utf-8")


def test_a_frontend_package_left_behind_fails_the_gate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """The mixed install by the other route, which used to pass green.

    The check read only ``metadata.distributions()`` — backend wheels — so an app
    with ``@terpjs/react-core`` pinned a release behind ``terp-core`` sailed
    through this gate AND the full profile: a fresh CI install would build the
    frontend against a platform combination that was never released, with a
    green gate as evidence. The changelog's lockstep claim was, for an app,
    unenforced.
    """
    _backend_consistent_at(monkeypatch, "0.6.0")
    _write_manifest(
        tmp_path / "frontend" / "package.json", {"@terpjs/react-core": "^0.5.7"}
    )
    exit_code, output = _run_platform_install(tmp_path)
    assert exit_code == 1
    assert "frontend/package.json" in output
    assert "@terpjs/react-core" in output
    assert "pin 0.6.0" in output, "the failure must state the fix"

    _write_manifest(
        tmp_path / "frontend" / "package.json", {"@terpjs/react-core": "^0.6.0"}
    )
    exit_code, output = _run_platform_install(tmp_path)
    assert exit_code == 0
    assert "1 frontend manifest" in output


def test_every_manifest_declaring_terpjs_is_covered(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """The template ships @terpjs/* pins in TWO manifests; a check that named
    only frontend/package.json would leave conformance/package.json to go stale
    — the recipe's step 3 made exactly that mistake, so the gate discovers."""
    _backend_consistent_at(monkeypatch, "0.6.0")
    _write_manifest(
        tmp_path / "frontend" / "package.json", {"@terpjs/react-core": "^0.6.0"}
    )
    _write_manifest(
        tmp_path / "conformance" / "package.json", {"@terpjs/conformance": "^0.5.7"}
    )
    exit_code, output = _run_platform_install(tmp_path)
    assert exit_code == 1
    assert "conformance/package.json" in output


def test_the_pre_rename_npm_scope_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """`@terp/*` predates the rename and nothing was ever published under it, so a
    surviving declaration does not resolve to an older release — it 404s, and the job
    that installs it dies before verifying anything. The lockstep scan cannot see it:
    that scan collects manifests BY their `@terpjs/*` declarations, so a manifest
    holding only legacy names is never even opened, and this check reported green on a
    tree no registry could satisfy."""
    _backend_consistent_at(monkeypatch, "0.7.0")
    _write_manifest(
        tmp_path / "frontend" / "package.json", {"@terpjs/react-core": "^0.7.0"}
    )
    _write_manifest(
        tmp_path / "conformance" / "package.json", {"@terp/conformance": "^0.1.0"}
    )
    exit_code, output = _run_platform_install(tmp_path)
    assert exit_code == 1
    assert "conformance/package.json" in output
    assert "@terpjs/conformance" in output, "the fix must name the renamed package"


def test_the_current_scope_is_not_mistaken_for_the_legacy_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """`@terpjs/` shares a prefix with `@terp/`; the trailing slash is what separates
    them, so a correctly-pinned app must not trip the legacy refusal."""
    _backend_consistent_at(monkeypatch, "0.7.0")
    _write_manifest(
        tmp_path / "frontend" / "package.json", {"@terpjs/react-core": "^0.7.0"}
    )
    assert _run_platform_install(tmp_path)[0] == 0


def test_a_stale_installed_copy_fails_even_when_the_range_is_right(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """Repinning without reinstalling leaves node_modules on the old release —
    the declared range then reads correct while the build still uses the mix."""
    _backend_consistent_at(monkeypatch, "0.6.0")
    _write_manifest(
        tmp_path / "frontend" / "package.json", {"@terpjs/react-core": "^0.6.0"}
    )
    installed = (
        tmp_path / "frontend" / "node_modules" / "@terpjs" / "react-core" / "package.json"
    )
    installed.parent.mkdir(parents=True)
    installed.write_text(
        json.dumps({"name": "@terpjs/react-core", "version": "0.5.7"}), encoding="utf-8"
    )
    exit_code, output = _run_platform_install(tmp_path)
    assert exit_code == 1
    assert "installed at 0.5.7" in output


@pytest.mark.parametrize(
    ("declared", "advice"),
    [
        ("^0.6.0", "installed at 0.6.1 — pin 0.6.0, without the ^"),
        ("0.6.0", "installed at 0.6.1 — refresh node_modules"),
    ],
)
def test_a_later_patch_taken_through_a_caret_is_told_to_pin_exactly(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, declared: str, advice: str
) -> None:
    """`npm install` alone takes 0.6.1 again through ``^0.6.0``, so advising only that
    sends the reader round in a circle. An exact pin needs nothing but the install."""
    _backend_consistent_at(monkeypatch, "0.6.0")
    _write_manifest(
        tmp_path / "frontend" / "package.json", {"@terpjs/react-core": declared}
    )
    installed = (
        tmp_path / "frontend" / "node_modules" / "@terpjs" / "react-core" / "package.json"
    )
    installed.parent.mkdir(parents=True)
    installed.write_text(
        json.dumps({"name": "@terpjs/react-core", "version": "0.6.1"}), encoding="utf-8"
    )
    exit_code, output = _run_platform_install(tmp_path)
    assert exit_code == 1
    assert advice in output
    assert "to ^0.6.0" not in output


def test_an_unreadable_manifest_is_not_a_lockstep_verdict(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """A package.json this gate cannot parse says nothing about the lockstep.

    ``rglob`` walks the whole app, so it meets manifests the gate does not own —
    a fixture's deliberately broken JSON, a half-written file. Failing on them
    would report someone else's problem as a platform-mix failure; the walk
    skips them and keeps judging the manifests it could read.
    """
    _backend_consistent_at(monkeypatch, "0.6.0")
    _write_manifest(
        tmp_path / "frontend" / "package.json", {"@terpjs/react-core": "^0.6.0"}
    )
    broken = tmp_path / "fixtures" / "package.json"
    broken.parent.mkdir(parents=True)
    broken.write_text("{not json", encoding="utf-8")
    exit_code, output = _run_platform_install(tmp_path)
    assert exit_code == 0
    assert "1 frontend manifest" in output


def test_the_independently_released_spec_mirror_is_not_a_missed_pin(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """@terpjs/spec is the npm mirror of terp-spec: its own cadence, its own
    version — the same exclusion the backend half already makes."""
    _backend_consistent_at(monkeypatch, "0.6.0")
    _write_manifest(tmp_path / "frontend" / "package.json", {"@terpjs/spec": "^0.24.0"})
    assert _run_platform_install(tmp_path)[0] == 0


@pytest.fixture
def fresh_control_plane_import(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Let each case import its own ``control_plane`` package.

    One process imports a module name once, so without this the second fixture in
    this file would silently read the first one's declarations — and every case
    after it would assert against a plane it did not write. A real run has exactly
    one app, which is why the runner itself does not do this.
    """
    # Earlier imports of the example app keep references to its declarations.
    # Restore those exact objects after removing the temporary package below.
    for name in [name for name in sys.modules if name.split(".")[0] == "control_plane"]:
        monkeypatch.delitem(sys.modules, name)
    try:
        yield
    finally:
        for name in [
            name for name in sys.modules if name.split(".")[0] == "control_plane"
        ]:
            del sys.modules[name]


def _write_control_plane(root: pathlib.Path, body: str) -> None:
    """Write ``control_plane/__init__.py`` with *body* declaring ``control_plane``."""
    package = root / "control_plane"
    package.mkdir(parents=True, exist_ok=True)
    (package / "__init__.py").write_text(body, encoding="utf-8")


#: A plane that boots in production: CORS declared (disabled WITH a reason is the
#: explicit form, the shape the template ships), default password policy, and a
#: declared job whose writes name an actor. Every case below starts from this and
#: removes exactly one thing, so a passing assertion can only come from the removal.
_READY_PLANE = '''
import uuid

from pydantic import BaseModel

from terp.core import (
    ControlPlane,
    CorsPolicy,
    JobCatalog,
    JobDefinition,
    SecurityConfig,
)


class Tick(BaseModel):
    pass


WORK = JobDefinition(
    name="nightly.tick", payload_schema=Tick, handler=lambda context, payload: None
)

control_plane = ControlPlane(
    security=SecurityConfig(cors=CorsPolicy.disabled(reason="server-to-server")),
    jobs=JobCatalog([WORK]),
    job_system_actor_id=uuid.UUID("00000000-0000-0000-0000-00000000d0e5"),
)
'''


def test_a_production_ready_control_plane_passes(
    tmp_path: pathlib.Path, fresh_control_plane_import: None
) -> None:
    """The baseline every case below mutates, so a red elsewhere is the mutation."""
    _write_control_plane(tmp_path, _READY_PLANE)
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 0, output
    assert "boots in production" in output


def test_a_declared_job_with_no_actor_fails_the_gate(
    tmp_path: pathlib.Path, fresh_control_plane_import: None
) -> None:
    """The state that took a green full profile to a deployment that will not start.

    `create_app` raises BootError on it under ENVIRONMENT=production and only logs
    outside production (ADR 0125), and until now nothing between those two moments
    asked — not the gate, not the machine-readable envelope.
    """
    _write_control_plane(
        tmp_path, _READY_PLANE.replace('    job_system_actor_id=uuid.UUID("00000000-0000-0000-0000-00000000d0e5"),\n', "")
    )
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 1, output
    assert "jobs: " in output, f"the failure must say which half declared it: {output!r}"
    assert "job_system_actor_id" in output, "and name the field that fixes it"


def test_a_declared_job_actor_variable_satisfies_the_jobs_half(
    tmp_path: pathlib.Path, fresh_control_plane_import: None
) -> None:
    """A principal that is a deployment fact is declared, not hard-coded.

    `create_app` fills an unset `job_system_actor_id` from `JOB_SYSTEM_ACTOR_ID`
    (ADR 0129), so an app whose actor lives in a particular database leaves the field
    empty on purpose — and the gate's own environment is the last place a production
    principal's id would be. The declaration is the evidence: `env-seams` refuses a
    declared variable the deployment does not deliver, so this is a promise with a
    gate behind it. The plane here is the one that fails the case above, unchanged.
    """
    _write_control_plane(
        tmp_path,
        _READY_PLANE.replace(
            '    job_system_actor_id=uuid.UUID("00000000-0000-0000-0000-00000000d0e5"),\n',
            "",
        ),
    )
    (tmp_path / "environment.schema.json").write_text(
        json.dumps(
            {
                "type": "object",
                "properties": {
                    "JOB_SYSTEM_ACTOR_ID": {
                        "type": "string",
                        "title": "The principal background writes are stamped with",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 0, output


def test_declaring_some_other_variable_does_not_satisfy_the_jobs_half(
    tmp_path: pathlib.Path, fresh_control_plane_import: None
) -> None:
    """Only the variable the resolution actually reads counts.

    A manifest with declarations in it must not read as a manifest that declared this
    one — that would let any app with an environment schema past the check.
    """
    _write_control_plane(
        tmp_path,
        _READY_PLANE.replace(
            '    job_system_actor_id=uuid.UUID("00000000-0000-0000-0000-00000000d0e5"),\n',
            "",
        ),
    )
    (tmp_path / "environment.schema.json").write_text(
        json.dumps(
            {"type": "object", "properties": {"SOME_API_BASE_URL": {"type": "string"}}}
        ),
        encoding="utf-8",
    )
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 1, output
    assert "jobs: " in output
    assert "JOB_SYSTEM_ACTOR_ID" in output, "the failure must name the way out"


def test_an_unsafe_security_declaration_fails_the_gate(
    tmp_path: pathlib.Path, fresh_control_plane_import: None
) -> None:
    """CORS left unset is a production boot refusal too, and it was equally unasked.

    Fixing only the job-actor case would leave the same class of defect in two more
    places — the trap the platform's own upgrade recipe warns about, one level up.
    """
    _write_control_plane(
        tmp_path,
        _READY_PLANE.replace(
            '    security=SecurityConfig(cors=CorsPolicy.disabled(reason="server-to-server")),\n',
            "",
        ),
    )
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 1, output
    assert "security: " in output and "CORS" in output, output


def test_a_relaxed_password_policy_fails_the_gate(
    tmp_path: pathlib.Path, fresh_control_plane_import: None
) -> None:
    """The third declared refusal: a policy with the strength floor taken out."""
    _write_control_plane(
        tmp_path,
        _READY_PLANE.replace(
            "from terp.core import (",
            "from terp.core import (\n    PasswordPolicy,",
        ).replace(
            "    jobs=JobCatalog([WORK]),",
            '    passwords=PasswordPolicy.relaxed(reason="local fixtures"),\n'
            "    jobs=JobCatalog([WORK]),",
        ),
    )
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 1, output
    assert "passwords: " in output, output


def test_a_tree_with_no_control_plane_is_a_note_not_a_red(
    tmp_path: pathlib.Path, fresh_control_plane_import: None
) -> None:
    """The platform's own checkout, and an app predating the module: nothing to read.

    A note rather than silence, because the reader is the only one who can turn it
    on — the shape `routes-drift` already uses for an unadopted seam.
    """
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 0
    assert output.startswith("note: "), output


def test_a_control_plane_that_yields_no_plane_is_a_red(
    tmp_path: pathlib.Path, fresh_control_plane_import: None
) -> None:
    """Adopted the pattern, then stopped answering — not a layout choice.

    `terp jobs list`, `terp inspect control-plane` and the app's own composition root
    all read this one reference, so all of them are broken in this state.
    """
    _write_control_plane(tmp_path, "control_plane = {'permissions': 'whatever'}\n")
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 1
    assert "did not resolve to a terp.core.ControlPlane" in output


def test_an_uninmportable_control_plane_is_a_red(
    tmp_path: pathlib.Path, fresh_control_plane_import: None
) -> None:
    """A plane that raises on import is an app that cannot boot at all, so the
    verdict is red and carries the exception — this is a CLI diagnosing a tree, not
    a response to a client."""
    _write_control_plane(tmp_path, "raise RuntimeError('the capability is not installed')\n")
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 1
    assert "could not be imported" in output
    assert "the capability is not installed" in output


# --------------------------------------------------------------------------- #
# production-readiness: a process for the declared work (ADR 0227)
# --------------------------------------------------------------------------- #
#: The baseline plus one declared schedule, on the baseline's job.
_SCHEDULED_PLANE = _READY_PLANE.replace(
    "    JobDefinition,\n",
    "    JobDefinition,\n    Misfire,\n    ScheduleCatalog,\n    ScheduleDefinition,\n",
).replace(
    "    jobs=JobCatalog([WORK]),\n",
    "    jobs=JobCatalog([WORK]),\n"
    "    schedules=ScheduleCatalog([ScheduleDefinition(\n"
    '        name="nightly.run", job=WORK, cron="0 2 * * *", misfire=Misfire.SKIP\n'
    "    )]),\n",
)

#: The baseline with nothing for a worker or a scheduler to do.
_IDLE_PLANE = _READY_PLANE.replace("    jobs=JobCatalog([WORK]),\n", "")

#: A profile with the services every app has and none that runs declared work.
_PROFILE_WITHOUT_WORK = """\
services:
  db:
    image: postgres:17
  api:
    image: app-backend
"""

_WORKER = """\
  worker:
    image: app-backend
    command: ["terp", "jobs", "worker", "--forever"]
"""

_SCHEDULER = """\
  scheduler:
    image: app-backend
    command: ["terp", "jobs", "scheduler"]
"""

_OUTBOX = "terp.capabilities.outbox"
_CELERY_JOBS = "terp.capabilities.jobs_celery"
_APSCHEDULER = "terp.capabilities.scheduler_apscheduler"


def _write_prod_profile(root: pathlib.Path, text: str) -> None:
    (root / "docker-compose.prod.yml").write_text(text, encoding="utf-8")


@pytest.fixture
def engines(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Which engines the gate's environment installs: the suite's own installs them all.

    Starts as the durable-queue app: terp-cap-outbox and the APScheduler engine.
    """

    def install(*modules: str) -> None:
        monkeypatch.setattr(
            "terp.cli.background_services.installed", lambda module: module in modules
        )

    install(_OUTBOX, _APSCHEDULER)
    return install


def test_the_engines_are_asked_of_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    from terp.cli.background_services import installed

    assert installed(_OUTBOX)
    assert not installed("terp_no_such_distribution.module"), "a missing parent is absence"
    monkeypatch.setitem(sys.modules, _OUTBOX, None)
    assert not installed(_OUTBOX)


@pytest.mark.parametrize(
    "profile",
    [_PROFILE_WITHOUT_WORK, "services: {}\n"],
    ids=["no-worker-service", "no-services-at-all"],
)
def test_a_declared_job_with_no_worker_in_the_profile_fails_the_gate(
    tmp_path: pathlib.Path, fresh_control_plane_import: None, engines: None, profile: str
) -> None:
    """The state #181 found: a healthy API, a green gate, and a job nothing drains.

    Nothing refuses it at boot, so the failure says so rather than borrow the boot
    refusals' closing sentence, names the work, and gives the direct remedy first.
    """
    _write_control_plane(tmp_path, _READY_PLANE)
    _write_prod_profile(tmp_path, profile)
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 1, output
    assert output.startswith("docker-compose.prod.yml would not run this app as declared")
    assert "jobs: the control plane declares 1 job(s) (nightly.tick)" in output, output
    assert (
        "runs `terp jobs worker --forever`, so a job enqueued on the app's durable queue is "
        "never run, and nothing at boot says so" in output
    )
    assert 'command: ["terp", "jobs", "worker", "--forever"]' in output
    assert "an image's CMD is not read" in output
    assert "copier update" in output and "uv run terp deployment render" in output
    assert '"role": "worker"' in output
    assert "BootError" not in output, "a missing service raises nothing at any boot"
    assert "while this gate is green" not in output
    assert "Celery" not in output, "no Celery engine is installed"
    assert "schedules: " not in output, "no schedule is declared, so no scheduler is asked for"


def test_a_declared_schedule_with_no_scheduler_in_the_profile_fails_the_gate(
    tmp_path: pathlib.Path,
    fresh_control_plane_import: None,
    engines: None,
) -> None:
    _write_control_plane(tmp_path, _SCHEDULED_PLANE)
    _write_prod_profile(tmp_path, _PROFILE_WITHOUT_WORK + _WORKER)
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 1, output
    assert "schedules: the control plane declares 1 schedule(s) (nightly.run)" in output, output
    assert "runs `terp jobs scheduler`, so no declared schedule ever fires" in output
    assert 'command: ["terp", "jobs", "scheduler"]' in output and '"role": "scheduler"' in output
    assert "Celery" not in output, "one engine fires schedules (ADR 0280)"
    assert "jobs: " not in output, "the worker is there"


_FORMS = {
    "argument-list": 'command: ["terp", "jobs", "worker", "--forever"]',
    "uv-run": 'command: ["uv", "run", "terp", "jobs", "worker", "--forever"]',
    "entrypoint": 'entrypoint: ["terp"]\n    command: ["jobs", "worker", "--forever"]',
    "shell-loop": 'command: sh -c "while true; do terp jobs worker; sleep 5; done"',
    "shell-loop-list": (
        'command: ["sh", "-c", "while true; do terp jobs worker --max-cycles 5; sleep 5; done"]'
    ),
    "path-qualified": 'command: ["/srv/.venv/bin/terp", "jobs", "worker", "--forever"]',
    "restarted-drain": 'command: ["terp", "jobs", "worker"]\n    restart: unless-stopped',
    "drain-under-a-restart-policy": (
        'command: ["terp", "jobs", "worker"]\n    deploy:\n      restart_policy: {}'
    ),
    "celery-worker": 'command: ["celery", "-A", "app.celery_app", "worker"]',
}


@pytest.mark.parametrize("worker", _FORMS.values(), ids=_FORMS)
def test_a_profile_that_runs_the_declared_work_passes(
    tmp_path: pathlib.Path,
    fresh_control_plane_import: None,
    engines: Callable[..., None],
    worker: str,
) -> None:
    """Every form that runs the work counts: the generated argument list, `uv run`, an
    entrypoint, a shell loop older profiles wrapped around a single drain (read for its
    words: what a shell really runs is a residual), a path-qualified executable, a drain
    Compose restarts (`restart`, or a `restart_policy`, whose condition defaults to `any`),
    and a Celery worker, where the Celery jobs capability is installed: `terp jobs scheduler`
    fires the schedules of an app on Celery too (ADR 0280). A green over any of them says what
    it judged."""
    engines(_OUTBOX, _CELERY_JOBS, _APSCHEDULER)
    _write_control_plane(tmp_path, _SCHEDULED_PLANE)
    _write_prod_profile(
        tmp_path,
        _PROFILE_WITHOUT_WORK
        + f"  worker:\n    image: app-backend\n    {worker}\n"
        + _SCHEDULER,
    )
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 0, output
    assert output.endswith("docker-compose.prod.yml runs the worker and the scheduler"), output


@pytest.mark.parametrize(
    "worker",
    [
        'command: ["terp", "jobs", "worker", "--forever"]\n    profiles: ["jobs"]',
        'command: ["terp", "jobs", "worker", "--forever"]\n    deploy:\n      replicas: 0',
        'command: ["terp", "jobs", "worker", "--forever"]\n    scale: 0',
        'command: ["terp", "jobs", "worker"]',
        'command: ["/srv/.venv/bin/terp", "jobs", "worker"]',
        'command: ["terp", "jobs", "worker"]\n    restart: "no"',
        "command: terp jobs worker",
        'command: ["terp", "jobs", "worker"]\n    deploy:\n      restart_policy:\n'
        "        condition: on-failure",
        'command: ["terp", "jobs", "worker"]\n    restart: always\n    deploy:\n'
        "      restart_policy:\n        condition: none",
        "command: sh -c 'terp jobs worker --forever",
    ],
    ids=[
        "profiles",
        "replicas-0",
        "scale-0",
        "single-drain",
        "path-qualified-drain",
        "drain-no-restart",
        "drain-string",
        "drain-on-failure-policy",
        "restart-policy-before-restart",
        "string-compose-cannot-split",
    ],
)
def test_a_service_a_plain_up_does_not_keep_running_is_no_worker(
    tmp_path: pathlib.Path, fresh_control_plane_import: None, engines: None, worker: str
) -> None:
    """A service under `profiles`, scaled to 0, a single drain nothing restarts after a clean
    exit (`deploy.restart_policy` read before `restart`, as Compose reads them), or a string
    command Compose cannot split runs no worker under `docker compose up`, however its
    command reads."""
    _write_control_plane(tmp_path, _READY_PLANE)
    _write_prod_profile(
        tmp_path, _PROFILE_WITHOUT_WORK + f"  worker:\n    image: app-backend\n    {worker}\n"
    )
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 1, output
    assert "jobs: the control plane declares 1 job(s)" in output


@pytest.mark.parametrize("profile", [_PROFILE_WITHOUT_WORK, None], ids=["profile", "no-profile"])
def test_jobs_with_no_queue_engine_run_inline_and_need_no_worker(
    tmp_path: pathlib.Path,
    fresh_control_plane_import: None,
    engines: Callable[..., None],
    profile: str | None,
) -> None:
    """Neither terp-cap-outbox nor the Celery jobs capability installed: the default queue
    runs each job where it is enqueued, so there is nothing for a worker to do."""
    engines()
    _write_control_plane(tmp_path, _READY_PLANE)
    if profile is not None:
        _write_prod_profile(tmp_path, profile)
    assert _run_production_readiness(tmp_path) == (
        0,
        "the declared control plane boots in production (security, passwords, jobs)",
    )


_ONLY_CELERY_WORKER = [
    "runs a Celery worker, so a job",
    "Run a Celery worker as a service: `celery -A <your celery app> worker`.",
]


@pytest.mark.parametrize(
    ("installed", "services", "said", "unsaid"),
    [
        (
            (_CELERY_JOBS,),
            _WORKER,
            _ONLY_CELERY_WORKER,
            ['command: ["terp"', "copier update", "`terp jobs worker --forever`"],
        ),
        (
            (_CELERY_JOBS,),
            '  beat:\n    image: app-backend\n    command: ["celery", "-A", "worker.celery", "beat"]\n',
            _ONLY_CELERY_WORKER,
            [],
        ),
        (
            (_OUTBOX, _CELERY_JOBS),
            "",
            [
                "runs `terp jobs worker --forever` or a Celery worker, so a job",
                'command: ["terp", "jobs", "worker", "--forever"]',
                "Or run a Celery worker as a service",
            ],
            [],
        ),
    ],
    ids=["celery-only", "an-app-named-worker-runs-beat", "outbox-and-celery"],
)
def test_the_worker_asked_for_follows_the_installed_engine(
    tmp_path: pathlib.Path,
    fresh_control_plane_import: None,
    engines: Callable[..., None],
    installed: tuple[str, ...],
    services: str,
    said: list[str],
    unsaid: list[str],
) -> None:
    """With only Celery installed, a Terp worker drains nothing: a Celery worker is asked
    for, and the Terp service does not count. Nor does `celery -A worker.celery beat`: the
    subcommand is read as a whole word, past the option's value."""
    engines(*installed)
    _write_control_plane(tmp_path, _READY_PLANE)
    _write_prod_profile(tmp_path, _PROFILE_WITHOUT_WORK + services)
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 1, output
    for fragment in said:
        assert fragment in output, (fragment, output)
    for fragment in unsaid:
        assert fragment not in output, (fragment, output)


def test_a_scheduler_without_its_engine_is_a_red(
    tmp_path: pathlib.Path, fresh_control_plane_import: None, engines: Callable[..., None]
) -> None:
    """`terp jobs scheduler` with a declared schedule and no engine stops at start, and a
    restart policy makes that a loop: the service is there, the schedules never fire."""
    engines(_OUTBOX)
    _write_control_plane(tmp_path, _SCHEDULED_PLANE)
    _write_prod_profile(tmp_path, _PROFILE_WITHOUT_WORK + _WORKER + _SCHEDULER)
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 1, output
    assert (
        "schedules: docker-compose.prod.yml runs `terp jobs scheduler` for 1 declared "
        "schedule(s) (nightly.run) and terp-cap-scheduler-apscheduler is not installed"
    ) in output, output
    assert "stops at start (and, under a restart policy, restarts in a loop)" in output
    assert "`uv add terp-cap-scheduler-apscheduler`" in output
    assert "jobs: " not in output


_BEAT = """\
  beat:
    image: app-backend
    command: ["celery", "-A", "app.celery_app", "beat"]
"""


@pytest.mark.parametrize(
    ("installed", "services", "said"),
    [
        (
            (_OUTBOX,),
            _WORKER,
            "Install terp-cap-scheduler-apscheduler (`uv add terp-cap-scheduler-apscheduler`), "
            'then add a service on the backend image with `command: ["terp", "jobs", '
            '"scheduler"]`',
        ),
        (
            (_OUTBOX, _APSCHEDULER),
            _WORKER + _BEAT,
            'Add a service on the backend image with `command: ["terp", "jobs", "scheduler"]`',
        ),
        (
            (_OUTBOX, _APSCHEDULER),
            _WORKER + _BEAT.replace('"beat"]', '"worker", "-B"]'),
            'Add a service on the backend image with `command: ["terp", "jobs", "scheduler"]`',
        ),
    ],
    ids=["no-engine-and-no-scheduler", "an-app-s-own-beat", "a-worker-with-beat-inside"],
)
def test_only_terp_jobs_scheduler_fires_a_declared_schedule(
    tmp_path: pathlib.Path,
    fresh_control_plane_import: None,
    engines: Callable[..., None],
    installed: tuple[str, ...],
    services: str,
    said: str,
) -> None:
    """Without the engine, the remedy starts with installing it, so following it ends green.
    Celery beat, as a service or inside a worker, knows nothing of the control plane's schedules
    (ADR 0280), so it does not count."""
    engines(*installed)
    _write_control_plane(tmp_path, _SCHEDULED_PLANE)
    _write_prod_profile(tmp_path, _PROFILE_WITHOUT_WORK + services)
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 1, output
    assert "runs `terp jobs scheduler`, so no declared schedule ever fires" in output, output
    assert said in output, output
    assert "beat" not in output, output


def test_a_long_list_of_declared_work_is_capped(
    tmp_path: pathlib.Path, fresh_control_plane_import: None, engines: None
) -> None:
    _write_control_plane(
        tmp_path,
        _READY_PLANE.replace(
            "    jobs=JobCatalog([WORK]),\n",
            "    jobs=JobCatalog([WORK, *(JobDefinition(name=f'job.{index}', payload_schema=Tick,"
            " handler=lambda context, payload: None) for index in range(6))]),\n",
        ),
    )
    _write_prod_profile(tmp_path, _PROFILE_WITHOUT_WORK)
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 1, output
    assert "declares 7 job(s) (" in output and " and 2 more) and no service" in output, output


_OVERLAY = """\
services:
  api:
    environment:
      DB_SCHEMA_LAYOUT: per-module
  worker:
    environment:
      DB_SCHEMA_LAYOUT: per-module
  scheduler:
    environment:
      DB_SCHEMA_LAYOUT: per-module
"""


@pytest.mark.parametrize(
    ("profile", "overlay", "expected"),
    [
        (
            _PROFILE_WITHOUT_WORK,
            _OVERLAY,
            "profile: compose.runtime-role.yml names `worker`, `scheduler`, which "
            "docker-compose.prod.yml does not define, so Compose refuses the stack (service "
            '"worker" has neither an image nor a build context specified)',
        ),
        (
            _PROFILE_WITHOUT_WORK,
            "services: [unclosed\n",
            "profile: what compose.runtime-role.yml deploys cannot be established: "
            "compose.runtime-role.yml is not readable YAML",
        ),
        (
            # Compose's own override tag: the overlay drops its scheduler entry.
            _PROFILE_WITHOUT_WORK + _WORKER,
            _OVERLAY.replace(
                "  scheduler:\n    environment:\n      DB_SCHEMA_LAYOUT: per-module\n",
                "  scheduler: !reset null\n",
            ),
            None,
        ),
        (_PROFILE_WITHOUT_WORK + _WORKER + _SCHEDULER, _OVERLAY, None),
    ],
    ids=["names-what-the-profile-lacks", "unreadable", "reset-tag", "matches-the-profile"],
)
def test_the_runtime_role_overlay_names_only_services_the_profile_defines(
    tmp_path: pathlib.Path,
    fresh_control_plane_import: None,
    engines: None,
    profile: str,
    overlay: str,
    expected: str | None,
) -> None:
    """Asked whatever the plane declares: a generated build whose template update brought an
    overlay naming a `worker` its own profile has not rendered yet is a stack Compose
    refuses."""
    _write_control_plane(tmp_path, _IDLE_PLANE)
    _write_prod_profile(tmp_path, profile)
    (tmp_path / "compose.runtime-role.yml").write_text(overlay, encoding="utf-8")
    exit_code, output = _run_production_readiness(tmp_path)
    if expected is None:
        assert (exit_code, output) == (
            0,
            "the declared control plane boots in production (security, passwords, jobs)",
        )
        return
    assert exit_code == 1, output
    assert expected in output, output
    if "names" in expected:
        assert 'Under "build": "generated", declare the missing units' in output
        assert "re-render the template (`copier update`), add the services" in output
        assert (
            "or point the overlay at your own service names and remove its entries for "
            "services you do not run" in output
        )


def _declare_profile(root: pathlib.Path, file: str, *overrides: str) -> None:
    declaration = seed()
    declaration["compose"] = {"file": file, **({"overrides": list(overrides)} if overrides else {})}
    (root / "deployment.json").write_text(json.dumps(declaration), encoding="utf-8")


def test_a_worker_in_a_declared_override_counts(
    tmp_path: pathlib.Path, fresh_control_plane_import: None, engines: None
) -> None:
    """`deployment.json` says which files a deploy merges. The check read the first one only,
    and asked for a worker that runs."""
    _write_control_plane(tmp_path, _READY_PLANE)
    _write_prod_profile(tmp_path, _PROFILE_WITHOUT_WORK)
    (tmp_path / "compose.jobs.yml").write_text("services:\n" + _WORKER, encoding="utf-8")
    _declare_profile(tmp_path, "docker-compose.prod.yml", "compose.jobs.yml")
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 0, output
    assert output.endswith("docker-compose.prod.yml + compose.jobs.yml runs the worker"), output


def test_a_declared_profile_of_another_name_is_judged(
    tmp_path: pathlib.Path, fresh_control_plane_import: None, engines: None
) -> None:
    """Without the template's file it was a note that nothing was judged, over an app whose
    declaration names the file."""
    _write_control_plane(tmp_path, _READY_PLANE)
    (tmp_path / "compose.live.yml").write_text(_PROFILE_WITHOUT_WORK, encoding="utf-8")
    _declare_profile(tmp_path, "compose.live.yml")
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 1, output
    assert output.startswith("compose.live.yml would not run this app as declared")
    assert "no service in compose.live.yml runs `terp jobs worker --forever`" in output, output

    (tmp_path / "compose.live.yml").unlink()
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 1, output
    assert 'cannot be established: "compose.live.yml" does not exist' in output, output


def test_the_runtime_role_overlay_does_not_define_what_it_names(
    tmp_path: pathlib.Path, fresh_control_plane_import: None, engines: None
) -> None:
    """Also when the declaration lists it as an override, which puts it in the profile."""
    _write_control_plane(tmp_path, _IDLE_PLANE)
    _write_prod_profile(tmp_path, _PROFILE_WITHOUT_WORK)
    (tmp_path / "compose.runtime-role.yml").write_text(_OVERLAY, encoding="utf-8")
    _declare_profile(tmp_path, "docker-compose.prod.yml", "compose.runtime-role.yml")
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 1, output
    assert "compose.runtime-role.yml names `worker`, `scheduler`" in output, output


def test_no_profile_leaves_the_process_half_to_the_deploy_tool_as_a_note(
    tmp_path: pathlib.Path, fresh_control_plane_import: None, engines: None
) -> None:
    """A project with no compose profile is deployed some other way (ADR 0184): not a red,
    and not silence either, and still a verdict on the half that was judged."""
    from terp.cli.verify import _applicable

    _write_control_plane(tmp_path, _SCHEDULED_PLANE)
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 0, output
    assert output.startswith(
        "note: no docker-compose.prod.yml - whether a service runs the worker and the scheduler"
    ), "shown in text mode"
    assert "not judged" in output and "ADR 0184" in output
    assert "boots in production" in output
    assert _applicable(True, output), "the control-plane half was judged, so not 'not applicable'"


def test_a_boot_refusal_keeps_the_note_that_the_profile_was_not_judged(
    tmp_path: pathlib.Path, fresh_control_plane_import: None, engines: None
) -> None:
    _write_control_plane(
        tmp_path,
        _READY_PLANE.replace(
            '    job_system_actor_id=uuid.UUID("00000000-0000-0000-0000-00000000d0e5"),\n', ""
        ),
    )
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 1, output
    assert "refuses a production boot" in output
    assert output.endswith("deploy tool's business (ADR 0184)"), output


@pytest.mark.parametrize("profile", [_PROFILE_WITHOUT_WORK, None], ids=["profile", "no-profile"])
def test_an_app_without_jobs_or_schedules_is_not_asked_for_a_process(
    tmp_path: pathlib.Path, fresh_control_plane_import: None, profile: str | None
) -> None:
    _write_control_plane(tmp_path, _IDLE_PLANE)
    if profile is not None:
        _write_prod_profile(tmp_path, profile)
    assert _run_production_readiness(tmp_path) == (
        0,
        "the declared control plane boots in production (security, passwords, jobs)",
    )


def test_a_profile_that_does_not_parse_is_a_red(
    tmp_path: pathlib.Path, fresh_control_plane_import: None, engines: None
) -> None:
    """As in deploy-safety: nothing in it can be shown to run anything. A file that holds no
    mapping is not a compose file either."""
    _write_control_plane(tmp_path, _READY_PLANE)
    _write_prod_profile(tmp_path, "services:\n  api: [unclosed\n")
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 1, output
    assert (
        "profile: what docker-compose.prod.yml deploys cannot be established: "
        "docker-compose.prod.yml is not readable YAML" in output
    ), output
    _write_prod_profile(tmp_path, "")
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 1, output
    assert "it holds no mapping" in output, output


def test_a_boot_refusal_and_a_missing_service_each_keep_their_own_closing(
    tmp_path: pathlib.Path, fresh_control_plane_import: None, engines: None
) -> None:
    """Both kinds in one run: the BootError sentence covers only the boot refusals."""
    _write_control_plane(
        tmp_path,
        _READY_PLANE.replace(
            '    job_system_actor_id=uuid.UUID("00000000-0000-0000-0000-00000000d0e5"),\n', ""
        ),
    )
    _write_prod_profile(tmp_path, _PROFILE_WITHOUT_WORK)
    exit_code, output = _run_production_readiness(tmp_path)
    assert exit_code == 1, output
    boot, _, profile = output.partition("docker-compose.prod.yml would not run this app")
    assert "refuses a production boot" in boot and "BootError" in boot
    assert "job_system_actor_id" in boot
    assert "runs `terp jobs worker --forever`" in profile and "BootError" not in profile
    assert "nothing at boot says so" in profile


def _write_pyproject(path: pathlib.Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")


def test_a_manifest_pin_the_environment_does_not_match_fails_the_gate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """The half of the lockstep this check used to skip, and the costlier half.

    The backend verdict read the environment and compared it only against itself, so
    a manifest asking for one release over an install of another was internally
    consistent and passed — a green about packages that are not the ones that will
    run. It is the ordinary middle of an upgrade (repinned, not yet synced), and it
    is what a container does permanently when it bakes the packages into its image
    and bind-mounts the source over them.
    """
    _backend_consistent_at(monkeypatch, "0.13.0")
    _write_pyproject(
        tmp_path / "pyproject.toml",
        '''
[project]
name = "x"
dependencies = ["terp-core==0.20.0"]
''',
    )
    exit_code, output = _run_platform_install(tmp_path)
    assert exit_code == 1
    assert "terp-core is pinned ==0.20.0 but 0.13.0 is installed" in output, (
        "the failure must name the package, the version the manifest asks for and "
        f"the version actually installed; got {output!r}"
    )


def test_a_pin_in_a_dependency_group_is_policed_too(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """terp-arch lives in the dev group and it is the gate itself, so a skew there
    means the rules being enforced are not the release's rules."""
    _backend_consistent_at(monkeypatch, "0.20.0")
    _write_pyproject(
        tmp_path / "pyproject.toml",
        '''
[project]
name = "x"
dependencies = []

[dependency-groups]
dev = ["pytest>=8.0", "terp-arch==0.17.0"]
''',
    )
    exit_code, output = _run_platform_install(tmp_path)
    assert exit_code == 1
    assert "dependency-groups.dev: terp-arch is pinned ==0.17.0" in output, (
        f"the failure must say which half of the manifest carries it; got {output!r}"
    )


def test_extras_and_a_marker_do_not_hide_a_pin(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """The template writes both spellings, so a parser that choked on either would
    read the line as "no Terp dependency here" — a green over the very pin at issue."""
    _backend_consistent_at(monkeypatch, "0.20.0")
    _write_pyproject(
        tmp_path / "pyproject.toml",
        '''
[project]
name = "x"
dependencies = [
  "terp-core[secrets]==0.16.0",
  "terp-cap-files==0.18.0 ; python_version >= '3.13'",
]
''',
    )
    exit_code, output = _run_platform_install(tmp_path)
    assert exit_code == 1
    # The exact-pin wording, not merely the name and the version: the range message
    # carries both of those too, so a looser assertion passes on a parser that read
    # `[secrets]==0.16.0` as an unrecognised specifier and never saw the pin at all.
    assert "terp-core is pinned ==0.16.0" in output, f"extras hid the pin: {output!r}"
    assert "terp-cap-files is pinned ==0.18.0" in output, (
        f"the marker hid the pin: {output!r}"
    )


def test_a_range_where_a_pin_belongs_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """Terp moves in lockstep, so a range is an invitation to the resolver rather
    than a pin — the same form the frontend half already refuses."""
    _backend_consistent_at(monkeypatch, "0.20.0")
    _write_pyproject(
        tmp_path / "pyproject.toml",
        '''
[project]
name = "x"
dependencies = ["terp-core>=0.20.0"]
''',
    )
    exit_code, output = _run_platform_install(tmp_path)
    assert exit_code == 1
    assert "==0.20.0" in output, "the message states the pin to write"


def test_a_requirement_with_no_specifier_is_left_alone(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """A workspace member or an editable install keeps its version somewhere other
    than the manifest — the platform's own tree declares every one of its packages
    that way. Failing on those would redden the repository that ships the check.
    """
    _backend_consistent_at(monkeypatch, "0.20.0")
    _write_pyproject(
        tmp_path / "pyproject.toml",
        '''
[project]
name = "x"
dependencies = ["terp-core", "terp-cli"]
''',
    )
    assert _run_platform_install(tmp_path)[0] == 0


def test_the_independently_released_spec_is_not_a_missed_backend_pin(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """terp-spec is released from its own repository on its own cadence (ADR 0082),
    so its version disagreeing with the platform's is the intended state."""
    _backend_consistent_at(monkeypatch, "0.20.0")
    _write_pyproject(
        tmp_path / "pyproject.toml",
        '''
[project]
name = "x"
dependencies = ["terp-spec==0.33.0"]
''',
    )
    assert _run_platform_install(tmp_path)[0] == 0


def test_an_entry_that_is_not_a_requirement_does_not_end_the_scan(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """A dependency list is hand-edited, so it can carry an entry that is not a
    requirement at all — an empty string left by a deleted line, a fragment someone
    half-typed. TOML accepts it, and there is nothing here to police in it.

    What matters is which way the scan fails. Skipping the entry costs nothing;
    abandoning the list on it would leave every pin *after* the junk unread, and this
    check's whole verdict is a green over pins nobody looked at. So the junk goes
    first and a real skew follows it: the assertion is about the skew still being
    found, not about the junk.
    """
    _backend_consistent_at(monkeypatch, "0.20.0")
    _write_pyproject(
        tmp_path / "pyproject.toml",
        '''
[project]
name = "x"
dependencies = ["", "terp-core==0.13.0"]
''',
    )
    exit_code, output = _run_platform_install(tmp_path)
    assert exit_code == 1
    assert "terp-core is pinned ==0.13.0 but 0.20.0 is installed" in output, (
        "an unparseable entry must be stepped over, not treated as the end of the "
        f"dependency list; got {output!r}"
    )


def test_the_platform_install_check_runs_in_process(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """It reads installed metadata, so it costs no subprocess and no toolchain —
    which is why it can lead every profile, including the cheapest."""
    monkeypatch.setitem(PROFILES, "quick", (PROFILES["quick"][0],))
    with pytest.raises(SystemExit) as excinfo:
        main(["verify", "--profile", "quick", "--root", str(tmp_path), "--format", "json"])
    assert excinfo.value.code == 0
    (check,) = json.loads(capsys.readouterr().out)["checks"]
    assert check["id"] == "platform-install" and check["ok"] is True


# --------------------------------------------------------------------------- #
# the manifest — what a driving tool configures its gate from
# --------------------------------------------------------------------------- #
def test_manifest_lists_the_profile_checks() -> None:
    manifest = verify_manifest("release")
    assert manifest["terp_verify_manifest"] == 1
    entries = {entry["id"]: entry for entry in manifest["checks"]}
    assert entries["conformance"]["requires"], (
        "the conformance check must state its workbench precondition"
    )
    assert "requires" not in entries["architecture"]
    assert entries["architecture"]["scope"] == [
        "app/**",
        "control_plane/**",
        "escape-hatch-budget.json",
    ]


def test_the_manifest_publishes_the_vocabulary_it_was_written_with() -> None:
    """A consumer must be able to tell a NEW category from a CORRUPT document.

    Without the vocabulary in the document those are the same observation, and the
    safe-looking reading of "I do not know this word" is to distrust the whole
    manifest — which means falling back to whatever list the tool shipped with and
    presenting it as the project's gate. Nothing goes red; the gate just quietly
    becomes an older one. `frontend-tests` (0.23.0) is the worked example.
    """
    from terp.cli.verify import CHECK_CATEGORIES

    manifest = verify_manifest("full")
    assert manifest["categories"] == sorted(CHECK_CATEGORIES)
    assert {entry["category"] for entry in manifest["checks"]} <= set(manifest["categories"]), (
        "every emitted category must be in the published vocabulary, or publishing it "
        "is worse than useless"
    )


def test_the_checked_in_manifest_fixture_is_the_real_shape() -> None:
    """`tests/fixtures/verify-manifest.full.json` is a cross-repository pin.

    The category vocabulary was already pinned twice INSIDE this repository — the
    runtime constant and this file's independent statement of it — and both copies
    are on the same side of the boundary the seam was written for. A consuming tool
    parses this document; nothing here proved its parser met the real shape, so a
    field added or a category introduced reached that parser first at runtime.

    Refresh after an intentional manifest change with::

        python -c "import json,pathlib; from terp.cli.verify import verify_manifest; \
            pathlib.Path('tests/fixtures/verify-manifest.full.json').write_text( \
            json.dumps(verify_manifest('full'), indent=2) + chr(10), encoding='utf-8')"
    """
    fixture = pathlib.Path(__file__).resolve().parents[1] / "fixtures" / "verify-manifest.full.json"
    assert fixture.is_file(), (
        "the manifest fixture must exist — it is what a consuming repository asserts "
        "its parser against"
    )
    assert json.loads(fixture.read_text(encoding="utf-8")) == verify_manifest("full"), (
        "tests/fixtures/verify-manifest.full.json has drifted from the manifest "
        "verify_manifest('full') emits — refresh it (see this test's docstring), and "
        "tell the consumers whose parsers read it"
    )


def test_manifest_refuses_an_unknown_profile() -> None:
    with pytest.raises(SystemExit, match="unknown profile"):
        verify_manifest("nightly")


def test_cli_list_prints_the_manifest(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["verify", "--profile", "full", "--list", "--format", "json"])
    assert excinfo.value.code == 0
    manifest = json.loads(capsys.readouterr().out)
    assert manifest["profile"] == "full"
    assert [entry["id"] for entry in manifest["checks"]] == [
        check.id for check in PROFILES["full"]
    ]


# --------------------------------------------------------------------------- #
# the runner — verdicts, the terp_verify envelope, embedded check reports
# --------------------------------------------------------------------------- #
def test_verify_architecture_only_is_green_on_the_example_app(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(
            [
                "verify",
                "--profile",
                "quick",
                "--root",
                str(_EXAMPLE_ROOT),
                "--only",
                "architecture",
                "--format",
                "json",
            ]
        )
    assert excinfo.value.code == 0
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["terp_verify"] == 1
    assert envelope["ok"] is True
    (check,) = envelope["checks"]
    assert check["id"] == "architecture" and check["ok"] is True
    # The embedded machine document: the Terp Standard check report, carried
    # structurally so a consumer never re-parses the output tail.
    (report,) = check["reports"]
    assert report["terp_check_report"] == 1
    assert report["ok"] is True


def test_verify_fails_red_with_findings_on_a_violating_app(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app = tmp_path / "app"
    module = app / "modules" / "billing"
    module.mkdir(parents=True)
    (module / "module.py").write_text(
        "module = ModuleSpec(name='billing', router=router)\n", encoding="utf-8"
    )
    with pytest.raises(SystemExit) as excinfo:
        main(
            [
                "verify",
                "--profile",
                "quick",
                "--root",
                str(tmp_path),
                "--only",
                "architecture",
                "--format",
                "json",
            ]
        )
    assert excinfo.value.code == 1
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["ok"] is False
    (check,) = envelope["checks"]
    (report,) = check["reports"]
    assert {finding["rule"] for finding in report["findings"]} >= {
        "backend/modules_declare_policy"
    }


def test_verify_refuses_an_unknown_only_selection() -> None:
    with pytest.raises(SystemExit, match="names no check"):
        main(["verify", "--profile", "quick", "--only", "nonexistent"])


def test_a_missing_executable_fails_visibly() -> None:
    check = VerifyCheck(
        id="ghost",
        category="build",
        command="definitely-missing-terp-binary-xyz --flag",
        scope=("frontend/**",),
    )
    exit_code, output = _run_subprocess(check, pathlib.Path("."))
    assert exit_code == 127
    assert "not found" in output


# --- a tool the gate needs is not installed ------------------------------------
# A check whose tool is missing answers 127 and names it. The runners with a body of their
# own used to let FileNotFoundError escape instead, which ended the whole `terp verify` run
# in a traceback: every check after that one went unrun and unreported.


def _no_such_executable(argv: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
    raise FileNotFoundError(2, "No such file or directory", argv[0])


def test_a_missing_tool_is_a_result_and_not_a_raise(tmp_path: pathlib.Path) -> None:
    from terp.cli.verify import _run_argv

    completed = _run_argv(["definitely-missing-terp-binary-xyz", "--flag"], tmp_path)
    assert completed.returncode == 127
    assert completed.stdout == "definitely-missing-terp-binary-xyz: executable not found on PATH"


def test_every_spawn_goes_through_the_one_place_that_answers_a_missing_tool() -> None:
    """Three runners spawned on their own and raised; one helper is the fix only while
    nothing calls ``subprocess.run`` around it. A new runner that does is the same bug."""
    import ast

    import terp.cli.verify as verify_module

    tree = ast.parse(pathlib.Path(verify_module.__file__).read_text(encoding="utf-8"))

    def spawns(function: ast.AST) -> bool:
        return any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "run"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "subprocess"
            for node in ast.walk(function)
        )

    spawners = {
        node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and spawns(node)
    }
    assert spawners == {"_run_argv"}


def test_the_api_client_names_a_missing_npm(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    import terp.cli.openapi as openapi_module
    import terp.cli.verify as verify_module

    def only_git(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if argv[1:3] == ["ls-files", "--error-unmatch"]:
            return _contract_untracked(argv)
        return _no_such_executable(argv, **kwargs)

    _generating_frontend(tmp_path)
    monkeypatch.setattr(
        openapi_module, "export_openapi", lambda **_k: tmp_path / "openapi.json"
    )
    monkeypatch.setattr(verify_module.subprocess, "run", only_git)

    exit_code, output = verify_module._run_api_client(tmp_path)

    assert exit_code == 127
    assert "npm: executable not found on PATH" in output
    assert "frontend typecheck" in output, "the downstream warning still applies"


def test_api_docs_drift_without_git_is_red_and_not_a_skip(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """Whether the pair is tracked is git's answer. Without git, reading the silence as
    "not tracked" would skip the check green over a comparison it never made."""
    import terp.cli.verify as verify_module

    (tmp_path / "docs").mkdir()
    monkeypatch.setattr(verify_module.subprocess, "run", _no_such_executable)

    exit_code, output = verify_module._run_api_docs_drift(tmp_path)

    assert exit_code == 127
    assert output.startswith("git: executable not found on PATH")
    assert not output.startswith(verify_module.NOTE_PREFIX)


def test_json_documents_finds_indented_and_inline_docs() -> None:
    stdout = "\n".join(
        [
            "prose before",
            '{"terp_findings": 1, "rules": []}',
            "{",
            '  "terp_check_report": 1,',
            '  "ok": true',
            "}",
            "prose { not json } after",
        ]
    )
    documents = _json_documents(stdout)
    markers = [next(iter(doc)) for doc in documents]
    assert "terp_findings" in markers and "terp_check_report" in markers


# --------------------------------------------------------------------------- #
# the subprocess/api-docs runners + the human (text) surfaces
# --------------------------------------------------------------------------- #
def _python_check(check_id: str, code: str, *, category: str = "build") -> VerifyCheck:
    """A profile check running this interpreter (portable: no npm/uv spawn)."""
    return VerifyCheck(
        id=check_id,
        category=category,
        command=f'"{pathlib.Path(sys.executable).as_posix()}" -c "{code}"',
        scope=("app/**",),
    )


def test_subprocess_checks_carry_their_published_documents(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # A subprocess check's stdout documents (here a legacy terp_findings
    # envelope) are parsed out and carried structurally in the terp_verify
    # envelope — the consumer never re-derives them from the output tail.
    envelope_code = (
        "import json; print(json.dumps({'terp_findings': 1, 'rules': []}))"
    )
    monkeypatch.setitem(
        PROFILES, "quick", (_python_check("fake-lint", envelope_code),)
    )
    with pytest.raises(SystemExit) as excinfo:
        main(["verify", "--profile", "quick", "--root", str(tmp_path), "--format", "json"])
    assert excinfo.value.code == 0
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["ok"] is True
    (check,) = envelope["checks"]
    assert check["id"] == "fake-lint" and check["exit_code"] == 0
    (report,) = check["reports"]
    assert report["terp_findings"] == 1


def test_text_mode_prints_the_failing_tail_and_the_verdict(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # The human surface: a failing check's output tail lands on stderr and the
    # run ends with the profile verdict — RED here, green on a passing rerun.
    failing = "import sys; print('the build exploded'); sys.exit(3)"
    monkeypatch.setitem(PROFILES, "quick", (_python_check("fake-build", failing),))
    with pytest.raises(SystemExit) as excinfo:
        main(["verify", "--profile", "quick", "--root", str(tmp_path)])
    assert excinfo.value.code == 1
    captured = capsys.readouterr()
    assert "the build exploded" in captured.err
    assert "profile quick is RED" in captured.err

    monkeypatch.setitem(
        PROFILES, "quick", (_python_check("fake-build", "print('ok')"),)
    )
    with pytest.raises(SystemExit) as excinfo:
        main(["verify", "--profile", "quick", "--root", str(tmp_path)])
    assert excinfo.value.code == 0
    assert "profile quick is green" in capsys.readouterr().err

    # A run of some of its checks says which ones, and nothing about the profile as a whole.
    monkeypatch.setitem(
        PROFILES, "quick", (_python_check("fake-build", "print('ok')"), _python_check("fake-other", failing))
    )
    for only, code, said in (("fake-build", 0, "green"), ("fake-other", 1, "RED")):
        with pytest.raises(SystemExit) as excinfo:
            main(["verify", "--profile", "quick", "--only", only, "--root", str(tmp_path)])
        assert excinfo.value.code == code
        printed = capsys.readouterr().err
        assert f"verify: {only} is {said}" in printed and "profile quick is" not in printed


def test_cli_list_prints_the_human_manifest(capsys: pytest.CaptureFixture[str]) -> None:
    # `--list` without --format json: the same manifest for human eyes,
    # including each check's requires note — and still runs nothing.
    with pytest.raises(SystemExit) as excinfo:
        main(["verify", "--profile", "release", "--list"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert "profile release:" in out
    for check in PROFILES["release"]:
        assert check.id in out
    assert "[requires the Docker workbench" in out


def _git(root: pathlib.Path, *args: str) -> None:
    import subprocess

    subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
        cwd=root,
        check=True,
        capture_output=True,
    )


def _tracked_api_docs(root: pathlib.Path, **content: str) -> pathlib.Path:
    """A git repo whose committed ``docs/`` carries the generated pair."""
    docs = root / "docs"
    docs.mkdir(exist_ok=True)
    (docs / "platform-api.md").write_text(
        content.get("markdown", "old\n"), encoding="utf-8"
    )
    (docs / "terp_core.pyi").write_text(content.get("stub", "old\n"), encoding="utf-8")
    _git(root, "init", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "committed api reference")
    return docs


def _fake_api_docs(**content: str):
    """Stand in for the real generator, which boots the project's kernel."""

    def generate(out: str) -> list[pathlib.Path]:
        directory = pathlib.Path(out)
        markdown = directory / "platform-api.md"
        stub = directory / "terp_core.pyi"
        markdown.write_text(content.get("markdown", "old\n"), encoding="utf-8")
        stub.write_text(content.get("stub", "old\n"), encoding="utf-8")
        return [markdown, stub]

    return generate


def test_api_docs_drift_check_detects_a_stale_committed_copy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    # The release-profile drift pair: regenerate the two artifacts and fail when the
    # committed copy differs. api_docs itself boots the project's kernel — faked here;
    # the check's own contract is the tracked-ness test + chdir + regenerate + diff.
    import terp.cli

    root = tmp_path
    docs = _tracked_api_docs(root)

    monkeypatch.setattr(terp.cli, "api_docs", _fake_api_docs(markdown="regenerated\n"))
    exit_code, output = _run_api_docs_drift(root)
    assert exit_code != 0
    assert "wrote" in output and "drifted from the committed copy" in output

    # And the clean case: regenerating exactly the committed content passes.
    (docs / "platform-api.md").write_text("old\n", encoding="utf-8")
    monkeypatch.setattr(terp.cli, "api_docs", _fake_api_docs())
    exit_code, output = _run_api_docs_drift(root)
    assert exit_code == 0


def test_api_docs_drift_skips_when_the_pair_is_untracked(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """A docs/ directory is not adoption; tracking the generated pair is.

    The regression this pins: the check used to ask "does docs/ exist", then compare with
    `git diff`, which reports nothing for an untracked file. So an app with documentation
    of its own got a permanent green over a comparison that could not fail — and two
    untracked files after every run. Both halves are asserted, because writing the files
    into a project that never asked for them is the part a reader would notice first.
    """
    import terp.cli

    from terp.cli.verify import NOTE_PREFIX

    root = tmp_path
    (root / "docs").mkdir()
    (root / "docs" / "handbook.md").write_text("ours\n", encoding="utf-8")
    _git(root, "init", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "our own docs")

    monkeypatch.setattr(terp.cli, "api_docs", _fake_api_docs())
    exit_code, output = _run_api_docs_drift(root)

    assert exit_code == 0
    assert output.startswith(NOTE_PREFIX)
    assert "not tracked" in output
    assert not (root / "docs" / "platform-api.md").exists(), (
        "an unadopted project must not be littered with the artifact it did not ask for"
    )


def test_api_docs_drift_refuses_a_half_tracked_pair(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """Half-adopted is red: a diff over one of the two silently checks half the surface."""
    import terp.cli

    root = tmp_path
    docs = root / "docs"
    docs.mkdir()
    (docs / "platform-api.md").write_text("old\n", encoding="utf-8")
    _git(root, "init", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "half the pair")

    monkeypatch.setattr(terp.cli, "api_docs", _fake_api_docs())
    exit_code, output = _run_api_docs_drift(root)

    assert exit_code == 1
    assert "half-tracked" in output
    assert "terp_core.pyi" in output


def test_api_docs_drift_refuses_an_unreadable_repository(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    (tmp_path / "docs").mkdir()
    code, output = _run_api_docs_drift(tmp_path)
    assert code != 0 and "git could not say whether docs/platform-api.md" in output


@pytest.mark.parametrize("missing", ["directory", "file", "link"])
def test_api_docs_drift_refuses_to_recreate_or_write_through_tracked_files(tmp_path, missing):
    docs = _tracked_api_docs(tmp_path)
    reference = docs / "platform-api.md"
    if missing == "directory":
        docs.rename(tmp_path / "moved")
    else:
        reference.unlink()
        if missing == "link":
            reference.symlink_to(tmp_path / "outside")
    code, output = _run_api_docs_drift(tmp_path)
    assert code == 1 and "docs/platform-api.md is tracked" in output
    assert not reference.exists() and not (tmp_path / "outside").exists()


def test_api_docs_drift_ignores_the_project_own_documentation_edits(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """The diff names the two artifacts, not docs/.

    Diffing the whole directory meant an app's uncommitted edit to any of its own
    documentation was reported as API drift — a red with nothing to do with the API.
    """
    import terp.cli

    root = tmp_path
    docs = _tracked_api_docs(root)
    (docs / "handbook.md").write_text("a draft in progress\n", encoding="utf-8")

    monkeypatch.setattr(terp.cli, "api_docs", _fake_api_docs())
    exit_code, _ = _run_api_docs_drift(root)

    assert exit_code == 0


def test_optional_drift_checks_cannot_supply_a_verdict_before_adoption(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str],
) -> None:
    import terp.cli.verify as verify_module

    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend/package.json").write_text('{"scripts": {}}', encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "x"\n', encoding="utf-8")
    checks = {
        "api-contract", "authz-surface", "rules-surface", "routes-drift", "api-docs-drift",
        "package-boundaries", "dependency-hygiene", "frontend-tests", "api-client",
    }
    verify_module.run_verify_command(
        profile="release", only=sorted(checks), root=str(tmp_path), fmt="json"
    )
    captured = capsys.readouterr()
    results = {entry["id"]: entry for entry in json.loads(captured.out)["checks"]}
    assert results.keys() == checks
    for name, result in results.items():
        assert result["ok"] is True and result["applicable"] is False
        assert f"{name} ok (not applicable)" in captured.err
    assert results["authz-surface"]["authority_state"] == "not_pinned"
    assert results["rules-surface"]["rules_state"] == "not_pinned"


def test_api_docs_drift_is_a_noop_until_docs_are_committed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # No docs/ directory = the pair is not enabled yet: success with a hint,
    # exercised through the profile dispatch (the "api-docs-drift" runner).
    from terp.cli.verify import _API_DOCS_DRIFT

    monkeypatch.setitem(PROFILES, "quick", (_API_DOCS_DRIFT,))
    _git(tmp_path, "init", "-q")
    with pytest.raises(SystemExit) as excinfo:
        main(["verify", "--profile", "quick", "--root", str(tmp_path), "--format", "json"])
    assert excinfo.value.code == 0
    envelope = json.loads(capsys.readouterr().out)
    (check,) = envelope["checks"]
    assert check["ok"] is True
    assert "drift check skipped" in check["output_tail"]


# --------------------------------------------------------------------------- #
# the assurance profile — the release claim (assurance-profile.schema.json)
# --------------------------------------------------------------------------- #
def _assurance_schema() -> dict:
    from terp_spec import spec_dir

    return json.loads(
        (spec_dir() / "assurance-profile.schema.json").read_text(encoding="utf-8")
    )


#: Lanes this framework realises that the **pinned** spec release does not yet declare.
#:
#: The assurance profile is a contract in the shared package (ADR 0203), and this toolchain
#: may realise a lane before the release that declares it, while this test reads the
#: *installed*, pinned release, which is still the one before it.
#:
#: Emptying this list is a step of adopting the spec release (``docs/RELEASING.md``),
#: alongside bumping the pin. A name left here after that adoption is caught below.
#:
#: Open: nothing. ``secret-scanning`` was awaiting terp-spec 0.35.0, which the pin now
#: names, so the lane is held to the parity assertion like every other.
_AWAITING_SPEC_RELEASE: frozenset[str] = frozenset()


def _assurance_problems(document: dict) -> list[str]:
    """What the pinned ``assurance-profile.schema.json`` refuses in *document*, by a full
    Draft 2020-12 validator, over the lanes the pinned release declares.

    Since terp-spec 0.50.0 the schema states what its descriptions only said before: each of
    the seven lanes once, the checks a verdict names and none for ``not-run``, and ``ok`` true
    exactly when every required lane passed. A claim this toolchain composes is held to all of
    it, less any lane in ``_AWAITING_SPEC_RELEASE``, which the pinned release cannot know.
    """
    declared = [lane for lane in document["lanes"] if lane["id"] not in _AWAITING_SPEC_RELEASE]
    return [error.message for error in _assurance_validator().iter_errors({**document, "lanes": declared})]


@functools.cache
def _assurance_validator():
    from jsonschema import Draft202012Validator

    return Draft202012Validator(_assurance_schema())


def test_assurance_lanes_mirror_the_pinned_spec_vocabulary() -> None:
    """The lane constants are the spec's normative vocabulary, in order —
    mirrored here (with the requirement mapping from the spec README's
    assurance table) and held to the pinned schema so they cannot drift."""
    from terp.cli.verify import ASSURANCE_LANES

    schema = _assurance_schema()
    enum = schema["properties"]["lanes"]["items"]["properties"]["id"]["enum"]
    declared = [lane_id for lane_id, _requirement, _checks in ASSURANCE_LANES]
    assert [lane for lane in declared if lane not in _AWAITING_SPEC_RELEASE] == list(enum)
    assert {req for _lane, req, _checks in ASSURANCE_LANES} == {"required", "recommended"}


def test_no_lane_awaits_a_spec_release_it_already_had() -> None:
    """The allowance shrinks to nothing; it must not rot into a standing exemption.

    A name left here once the pinned spec declares it would silently exclude that lane
    from the parity assertion above — which is the one place the two vocabularies are
    held equal, so the exemption would outlive every reason for it and nothing would
    say so.
    """
    schema = _assurance_schema()
    enum = set(schema["properties"]["lanes"]["items"]["properties"]["id"]["enum"])
    assert _AWAITING_SPEC_RELEASE.isdisjoint(enum), (
        "these lanes are declared by the pinned spec release and no longer await it: "
        f"{sorted(_AWAITING_SPEC_RELEASE & enum)}"
    )


def test_assurance_lanes_compose_only_release_profile_checks() -> None:
    """Every composing check id is a member of the release profile — the run
    the claim is emitted from always carries a verdict for every realised
    lane (an absent verdict can therefore never be misread as a pass)."""
    from terp.cli.verify import ASSURANCE_LANES

    release_ids = {check.id for check in PROFILES["release"]}
    for lane_id, _requirement, check_ids in ASSURANCE_LANES:
        assert set(check_ids) <= release_ids, f"{lane_id} composes unknown checks"
    # The required lanes are realised by this toolchain; a11y is declared
    # not-run until its integration lands — never silently dropped.
    composed = {lane: checks for lane, _req, checks in ASSURANCE_LANES}
    assert composed["terp-standard"] and composed["appsec-baseline"]
    assert composed["dependency-audit"]
    assert composed["a11y"] == ()
    # test-adequacy is answered by the mutation checks on the lines a change writes (ADR 0232),
    # one per language.
    assert composed["test-adequacy"] == ("diff-mutation", "frontend-diff-mutation")


def _release_stub_profile(ok_ids: set[str], fail_ids: set[str]) -> tuple[VerifyCheck, ...]:
    """The release profile's check ids as fast interpreter stubs."""
    checks = []
    for check in PROFILES["release"]:
        code = "pass" if check.id in ok_ids else "import sys; sys.exit(1)"
        if check.id in ok_ids or check.id in fail_ids:
            checks.append(_python_check(check.id, code, category=check.category))
    return tuple(checks)


def test_assurance_emission_claims_on_required_lanes_only(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Every release check green except conformance (a recommended lane): the
    # claim HOLDS (exit 0) while the document reports the red lane honestly.
    release_ids = {check.id for check in PROFILES["release"]}
    monkeypatch.setitem(
        PROFILES,
        "release",
        _release_stub_profile(release_ids - {"conformance"}, {"conformance"}),
    )
    with pytest.raises(SystemExit) as excinfo:
        main(["verify", "--profile", "release", "--root", str(tmp_path), "--format", "assurance"])
    assert excinfo.value.code == 0
    document = json.loads(capsys.readouterr().out)
    schema = _assurance_schema()
    assert _assurance_problems(document) == []
    assert set(schema["required"]) <= set(document)
    assert set(document) <= set(schema["properties"])
    assert document["terp_assurance"] == 1
    assert document["ok"] is True
    assert document["profile"] == "release"
    lanes = {lane["id"]: lane for lane in document["lanes"]}
    # Every lane the pinned schema declares, in its order — plus any this framework
    # already realises ahead of the spec release that will declare them (see
    # ``_AWAITING_SPEC_RELEASE``). The document is emitted from the framework's own
    # vocabulary, so it leads the schema for exactly one release cycle.
    assert [
        lane["id"] for lane in document["lanes"] if lane["id"] not in _AWAITING_SPEC_RELEASE
    ] == list(schema["properties"]["lanes"]["items"]["properties"]["id"]["enum"])
    assert lanes["terp-standard"]["status"] == "passed"
    assert lanes["dependency-audit"]["status"] == "passed"
    assert lanes["dependency-audit"]["checks"] == [
        "dependency-audit-python",
        "dependency-audit-npm",
    ]
    assert lanes["blackbox-conformance"]["status"] == "failed"
    assert lanes["a11y"] == {"id": "a11y", "status": "not-run", "checks": []}
    assert lanes["test-adequacy"] == {
        "id": "test-adequacy",
        "status": "passed",
        "checks": ["diff-mutation", "frontend-diff-mutation"],
    }


def test_assurance_emission_fails_the_claim_on_a_red_required_lane(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    release_ids = {check.id for check in PROFILES["release"]}
    monkeypatch.setitem(
        PROFILES,
        "release",
        _release_stub_profile(
            release_ids - {"dependency-audit-npm"}, {"dependency-audit-npm"}
        ),
    )
    with pytest.raises(SystemExit) as excinfo:
        main(["verify", "--profile", "release", "--root", str(tmp_path), "--format", "assurance"])
    assert excinfo.value.code == 1
    document = json.loads(capsys.readouterr().out)
    assert _assurance_problems(document) == []
    assert document["ok"] is False
    lanes = {lane["id"]: lane for lane in document["lanes"]}
    # One red composing check fails the whole lane — never a partial pass.
    assert lanes["dependency-audit"]["status"] == "failed"


def test_every_claim_the_toolchain_composes_is_one_the_pinned_schema_accepts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``terp verify --format assurance`` and ``terp release gate`` compose the claim with
    ``assurance_document``, so every result it can be handed is held to the pinned schema:
    each composing check green, red, not applicable or absent from the run, in every
    combination. Many runs compose the same claim, and each claim is validated once."""
    import importlib.metadata

    from terp.cli.verify import ASSURANCE_LANES, assurance_document

    # Every claim names the same toolchain version: no need to read it once per run.
    monkeypatch.setattr(importlib.metadata, "version", lambda _name: "0")
    states: list[dict[str, object] | None] = [
        {"ok": True},
        {"ok": False},
        {"ok": True, "applicable": False},
        None,
    ]
    composing = [check for _lane, _requirement, checks in ASSURANCE_LANES for check in checks]
    claims: dict[str, dict] = {}
    for combination in itertools.product(states, repeat=len(composing)):
        results = [
            {"id": check, **state}
            for check, state in zip(composing, combination, strict=True)
            if state is not None
        ]
        document = assurance_document(results)
        claims[json.dumps(document, sort_keys=True)] = document
    for document in claims.values():
        assert _assurance_problems(document) == [], document
    # The schema those assertions read is one that refuses a claim at odds with its lanes:
    # `ok` over a red required lane, a lane left out, and `not-run` that names a check.
    document = assurance_document([])
    not_run = [
        {**lane, "checks": ["architecture"]} if lane["status"] == "not-run" else lane
        for lane in document["lanes"]
    ]
    assert _assurance_problems({**document, "ok": True})
    assert _assurance_problems({**document, "lanes": document["lanes"][1:]})
    assert _assurance_problems({**document, "lanes": not_run})


def test_assurance_refuses_partial_runs() -> None:
    """A partial run can never quietly become a release claim: any profile but
    release, an --only subset, and --list are each refused outright."""
    for argv in (
        ["verify", "--profile", "quick", "--format", "assurance"],
        ["verify", "--profile", "release", "--only", "architecture", "--format", "assurance"],
        ["verify", "--profile", "release", "--list", "--format", "assurance"],
    ):
        with pytest.raises(SystemExit, match="never become a release claim"):
            main(argv)


def test_assurance_toolchain_versions_a_source_checkout_as_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Same fallback as check_report_envelope: no installed terp-cli
    # distribution => toolchain version "0", never a crash.
    import importlib.metadata

    from terp.cli.verify import assurance_document

    def missing(name: str) -> str:
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, "version", missing)
    document = assurance_document([])
    assert document["toolchain"] == {"tool": "terp-verify", "version": "0"}
    # No results at all: every realised lane fails, the unrealised stays not-run.
    lanes = {lane["id"]: lane["status"] for lane in document["lanes"]}
    assert lanes["terp-standard"] == "failed" and lanes["a11y"] == "not-run"
    assert document["ok"] is False


def test_verify_dispatches_env_seams_through_its_own_runner(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`env-seams` is an in-process runner, not a subprocess like most checks, so the
    dispatcher has a branch of its own for it. Everything else about the check is proven
    in test_cli_env_seams.py against the function directly — this proves `terp verify`
    actually reaches that function instead of shelling out to a command that does not exist.
    """
    with pytest.raises(SystemExit) as excinfo:
        main(
            [
                "verify",
                "--profile",
                "quick",
                "--root",
                str(tmp_path),
                "--only",
                "env-seams",
                "--format",
                "json",
            ]
        )
    assert excinfo.value.code == 0
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["ok"] is True
    # The no-op success shape for an app that declares nothing, reached in-process.
    assert "not applicable" in json.dumps(envelope)


def test_verify_dispatches_workbench_through_its_own_runner(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`workbench` is an in-process runner like `env-seams`, so it needs its own
    dispatch branch. Everything about the check itself is proven in
    test_workbench_declaration.py against the function; this proves `terp verify`
    reaches that function instead of shelling out to a command that does not exist.
    """
    with pytest.raises(SystemExit) as excinfo:
        main(
            [
                "verify",
                "--profile",
                "quick",
                "--root",
                str(tmp_path),
                "--only",
                "workbench",
                "--format",
                "json",
            ]
        )
    assert excinfo.value.code == 0
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["ok"] is True
    # The no-op success shape for an app that has not adopted the file.
    assert "not declared" in json.dumps(envelope)


def test_verify_dispatches_deployment_through_its_own_runner(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`deployment` is an in-process runner, so it needs its own dispatch branch.

    The check itself is proven in test_deployment_declaration.py and
    test_deployment_truth.py; this proves `terp verify --only deployment` reaches it,
    in the cheapest profile, instead of shelling out to a command that does not exist.
    """
    with pytest.raises(SystemExit) as excinfo:
        main(
            [
                "verify",
                "--root",
                str(tmp_path),
                "--only",
                "deployment",
                "--format",
                "json",
            ]
        )
    assert excinfo.value.code == 0
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["ok"] is True
    # The no-op success shape for an app that has not declared its deployment.
    assert "deployment not declared" in json.dumps(envelope)
    assert envelope["checks"][0]["applicable"] is False


def test_verify_dispatches_deploy_safety_through_its_own_runner(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`deploy-safety` is an in-process runner, so it needs its own dispatch.

    Everything about the envelope itself is proven in test_deploy_safety.py
    against the function; this proves `terp verify` reaches that function rather
    than shelling out to a command that does not exist.
    """
    with pytest.raises(SystemExit) as excinfo:
        main(
            [
                "verify",
                "--profile",
                "quick",
                "--root",
                str(tmp_path),
                "--only",
                "deploy-safety",
                "--format",
                "json",
            ]
        )

    assert excinfo.value.code == 0
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["ok"] is True
    # The no-op success shape for an app with no deployment profile.
    assert "nothing to check" in json.dumps(envelope)


def test_verify_dispatches_production_readiness_through_its_own_runner(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`production-readiness` is an in-process runner, so it needs its own dispatch.

    The verdict itself is proven above against the function. This proves `terp verify`
    reaches that function, and the reason it needs proving is the shape of the chain:
    an unhandled runner falls into the `else`, which shells the check's own command —
    `terp verify --only production-readiness` — into a child process running the same
    unhandled code. Nothing raises. `test_every_in_process_runner_is_dispatched` reads
    the branch out of the source, which is one letter away from a branch that calls
    the wrong function, so the call is exercised here.
    """
    with pytest.raises(SystemExit) as excinfo:
        main(
            [
                "verify",
                "--profile",
                "quick",
                "--root",
                str(tmp_path),
                "--only",
                "production-readiness",
                "--format",
                "json",
            ]
        )

    assert excinfo.value.code == 0
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["ok"] is True
    # The skip note for a tree with no control plane, which is what tmp_path is.
    assert "no control_plane/ package" in json.dumps(envelope)


# --------------------------------------------------------------------------- #
# the api-client runner
#
# It generates the typed client the frontend typecheck downstream of it reads, so it
# is ordered first in every profile that type-checks — and its verdict is "can this
# be produced at all", not a drift diff, because the client is gitignored.
# --------------------------------------------------------------------------- #
def _contract_untracked(argv: list[str]) -> subprocess.CompletedProcess[str]:
    """git's answer for a contract it does not track (ADR 0194): exit 1, naming the path.

    Only this answer is "untracked"; any other failure keeps `api-client` from exporting
    over a contract that may be committed, so these tests give git's real words.
    """
    return subprocess.CompletedProcess(
        argv, 1, "", "error: pathspec 'openapi.json' did not match any file(s) known to git\n"
    )


def _generating_frontend(root: pathlib.Path) -> pathlib.Path:
    """A frontend that declares the codegen script and looks installed.

    No lockfile on purpose: `_node_modules_problem` returns None without one, which
    keeps these tests about the runner rather than about the platform diagnosis that
    has its own suite.
    """
    frontend = root / "frontend"
    (frontend / "node_modules").mkdir(parents=True)
    (frontend / "package.json").write_text(
        json.dumps({"scripts": {"generate": "openapi-typescript ../openapi.json"}}),
        encoding="utf-8",
    )
    return frontend


def test_an_app_with_no_frontend_skips_the_client_rather_than_failing(
    tmp_path: pathlib.Path,
) -> None:
    """Upgrading the framework must not fail a gate for a seam the app never wired."""
    from terp.cli.verify import _run_api_client

    exit_code, output = _run_api_client(tmp_path)

    assert exit_code == 0
    assert "not applicable" in output


@pytest.mark.parametrize("manifest", ["{not json", "null", '{"scripts":[]}', '{"scripts":{"test":1}}'])
def test_an_unreadable_frontend_manifest_is_a_red_that_says_which_file(
    tmp_path: pathlib.Path, manifest: str,
) -> None:
    from terp.cli.verify import _run_api_client, _run_frontend_tests, _run_routes_drift

    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend" / "package.json").write_text(manifest, encoding="utf-8")
    for run in (_run_api_client, _run_frontend_tests, _run_routes_drift):
        exit_code, output = run(tmp_path)
        assert exit_code == 1
        assert "frontend/package.json" in output
        assert "unreadable" in output


def test_a_frontend_without_the_generate_script_skips_with_the_adoption_hint(
    tmp_path: pathlib.Path,
) -> None:
    """The `note:` prefix, for the same reason routes-drift carries one: an opt-in
    announced only in JSON does not get adopted."""
    from terp.cli.verify import NOTE_PREFIX, _run_api_client

    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend" / "package.json").write_text('{"scripts": {}}', encoding="utf-8")

    exit_code, output = _run_api_client(tmp_path)

    assert exit_code == 0
    assert output.startswith(NOTE_PREFIX)
    assert "openapi-typescript" in output, "the hint has to name what to add"


def test_a_broken_install_is_diagnosed_before_npm_is_spawned(
    tmp_path: pathlib.Path,
) -> None:
    """Ordered ahead of the spawn deliberately: by the time npm has run, the reader is
    already looking at a module-resolution trace instead of the fix."""
    from terp.cli.verify import _run_api_client

    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend" / "package.json").write_text(
        json.dumps({"scripts": {"generate": "openapi-typescript"}}), encoding="utf-8"
    )

    exit_code, output = _run_api_client(tmp_path)

    assert exit_code == 1
    assert "npm --prefix frontend ci" in output


def test_an_app_ref_that_resolves_to_no_fastapi_app_is_a_red_not_a_crash(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """export_openapi refuses with SystemExit; the runner turns that into a verdict, or
    the profile would abort mid-run and the remaining checks would never report."""
    import terp.cli.openapi as openapi_module
    from terp.cli.verify import _run_api_client

    # A work tree with no contract in it, so git answers "not tracked" and the export runs.
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    _generating_frontend(tmp_path)

    def refuse(**_kwargs: object) -> pathlib.Path:
        raise SystemExit("no app at app.main:build")

    monkeypatch.setattr(openapi_module, "export_openapi", refuse)

    exit_code, output = _run_api_client(tmp_path)

    assert exit_code == 1
    assert "could not export the OpenAPI document" in output
    assert "no app at app.main:build" in output


def test_model_import_failure_during_client_export_keeps_the_json_envelope(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import terp.cli.openapi as openapi_module

    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    _generating_frontend(tmp_path)
    previous = pathlib.Path.cwd()

    def broken_model(*_args):
        print("loading models")
        raise ValueError("sensitive text")

    monkeypatch.setattr(openapi_module, "_load_app", broken_model)
    with pytest.raises(SystemExit) as stopped:
        main(["verify", "--root", str(tmp_path), "--only", "api-client", "--format", "json"])
    assert stopped.value.code == 1 and pathlib.Path.cwd() == previous
    stdout = capsys.readouterr().out
    report = json.loads(stdout)
    assert report["ok"] is False
    (failed,) = report["checks"]
    assert failed["id"] == "api-client" and failed["ok"] is False
    assert "ValueError" in failed["output_tail"] and "sensitive text" not in stdout
    assert not (tmp_path / "openapi.json").exists()


def _stub_generation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, *, returncode: int
) -> list[dict[str, object]]:
    """Stub the export and the npm spawn, recording how the spawn was invoked."""
    import terp.cli.openapi as openapi_module
    import terp.cli.verify as verify_module

    monkeypatch.setattr(
        openapi_module, "export_openapi", lambda **_k: tmp_path / "openapi.json"
    )
    calls: list[dict[str, object]] = []

    def fake_run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if argv[1:3] == ["ls-files", "--error-unmatch"]:
            # The contract probe (ADR 0194) answered "not tracked", so these tests stay on
            # the export path; a tracked contract has its own tests in test_api_contract.
            return _contract_untracked(argv)
        calls.append({"argv": argv, **kwargs})
        return subprocess.CompletedProcess(argv, returncode, "generated 1 file\n", "")

    monkeypatch.setattr(verify_module.subprocess, "run", fake_run)
    return calls


def test_the_client_is_generated_from_the_app_root_and_reports_what_it_wrote(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    from terp.cli.verify import _run_api_client

    _generating_frontend(tmp_path)
    calls = _stub_generation(monkeypatch, tmp_path, returncode=0)
    before = pathlib.Path.cwd()

    exit_code, output = _run_api_client(tmp_path)

    assert exit_code == 0
    assert "wrote openapi.json" in output
    assert "generated 1 file" in output, "npm's own output has to reach the reader"
    (call,) = calls
    assert call["argv"][1:] == ["--prefix", "frontend", "run", "generate"]
    assert call["shell"] is not True if "shell" in call else True
    assert pathlib.Path.cwd() == before, "the chdir must be undone even on the happy path"


def test_a_failed_generation_says_why_the_typecheck_after_it_would_mislead(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """The ordering is load-bearing, so the failure explains it: a red typecheck
    downstream of a missing client is a verdict about the client, not about the app."""
    from terp.cli.verify import _run_api_client

    _generating_frontend(tmp_path)
    _stub_generation(monkeypatch, tmp_path, returncode=2)

    exit_code, output = _run_api_client(tmp_path)

    assert exit_code == 2
    assert "frontend typecheck" in output


def test_the_profile_dispatches_the_api_client_runner_in_process(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The runner is reached by its `runner` tag, not by shelling out to its `command`
    — which is what lets the check hold a callable and still publish a command a
    reader can run by hand."""
    api_client = VerifyCheck(
        id="api-client",
        category="build",
        command="terp verify --only api-client",
        runner="api-client",
    )
    monkeypatch.setitem(PROFILES, "quick", (api_client,))

    with pytest.raises(SystemExit) as excinfo:
        main(["verify", "--profile", "quick", "--root", str(tmp_path), "--format", "json"])

    assert excinfo.value.code == 0
    (check,) = json.loads(capsys.readouterr().out)["checks"]
    assert check["id"] == "api-client"
    assert "not applicable" in check["output_tail"], "the runner ran, not its command string"


def test_the_package_graph_check_is_reachable_through_the_runner(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Through `--only`, so the dispatch wiring is exercised and not just the function.

    A runner tag that is declared on the check and missing from the dispatch falls through
    to the generic subprocess branch, which would run `lint-imports` unconditionally —
    the conditional skip is the whole point of having a runner at all, and a unit test on
    the function cannot see that the wiring reaches it.
    """
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "x"\n', encoding="utf-8")
    with pytest.raises(SystemExit) as excinfo:
        main(
            [
                "verify",
                "--profile",
                "quick",
                "--root",
                str(tmp_path),
                "--only",
                "package-boundaries",
                "--format",
                "json",
            ]
        )
    assert excinfo.value.code == 0
    envelope = json.loads(capsys.readouterr().out)
    [check] = envelope["checks"]
    assert check["id"] == "package-boundaries" and check["ok"] is True
    # The skip's note travels in the envelope, which is what makes it adoptable.
    assert "importlinter" in check["output_tail"]


def test_the_package_graph_check_on_a_tree_with_no_manifest_or_a_broken_one(
    tmp_path: pathlib.Path,
) -> None:
    """Two edges, and they answer differently on purpose.

    No `pyproject.toml` at all is *not applicable* — there is nothing to declare
    contracts in, and nothing for the reader to turn on, so it passes plainly rather than
    with an adoption hint. A manifest that exists and cannot be parsed is a RED: whether
    this app declares a package boundary is now unknowable, and answering "ok" to an
    unknowable question is the failure this check exists to remove.
    """
    from terp.cli.verify import NOTE_PREFIX, _run_package_boundaries

    exit_code, output = _run_package_boundaries(tmp_path)
    assert exit_code == 0
    assert not output.startswith(NOTE_PREFIX), (
        "no manifest is inapplicable rather than adoptable; a hint here is noise"
    )

    (tmp_path / "pyproject.toml").write_text("[project\nname = ", encoding="utf-8")
    exit_code, output = _run_package_boundaries(tmp_path)
    assert exit_code == 1
    assert "unreadable" in output


# --------------------------------------------------------------------------- #
# the app's own checks — [[tool.terp.verify.checks]]
# --------------------------------------------------------------------------- #
def _declaring(tmp_path: pathlib.Path, body: str) -> pathlib.Path:
    """A project root whose pyproject.toml carries *body*."""
    (tmp_path / "pyproject.toml").write_text(body, encoding="utf-8")
    return tmp_path


_SIDECAR = """
[[tool.terp.verify.checks]]
id = "engine-architecture"
command = "terp check --package engine"
profile = "quick"
scope = ["engine/**"]
"""


def test_the_category_vocabulary_is_the_one_a_driving_tool_files() -> None:
    """The set an app check is held to is the set this suite asserts for built-ins.

    Two copies on purpose — the runtime constant and this file's independent
    statement of the contract — so a category added on one side without the
    other is loud rather than a tab in Studio that silently never fills.
    """
    from terp.cli.verify import CHECK_CATEGORIES

    assert set(CHECK_CATEGORIES) == _KNOWN_CATEGORIES


def test_an_app_can_declare_a_check_of_its_own(tmp_path: pathlib.Path) -> None:
    """The profile is a floor, not a ceiling.

    Before this seam, an app with a check of its own — a sidecar package's
    architecture scan, a domain invariant, a generated-artifact drift test — had
    to put it in a pytest wrapper or a CI step outside the one command documented
    as what green means. Both leave the app's own gate where nothing driving the
    project through the manifest looks.
    """
    from terp.cli.verify import app_declared_checks, profile_checks

    root = _declaring(tmp_path, _SIDECAR)
    ((check, declared_profile),) = app_declared_checks(root)
    assert (check.id, declared_profile) == ("engine-architecture", "quick")
    assert check.category == "architecture", "the default category"
    assert check.command == "terp check --package engine"
    assert check.scope == ("engine/**",)

    # It rides the ratchet from the profile it names, exactly as a built-in does.
    for profile in profile_ids():
        assert profile_checks(profile, root)[-1].id == "engine-architecture"
    # ...and runs AFTER the platform's floor, so a red from Terp's own rules
    # still reports first.
    assert [check.id for check in PROFILES["quick"]] == [
        check.id for check in profile_checks("quick", root)[:-1]
    ]


def test_a_declared_check_joins_only_its_profile_and_above(
    tmp_path: pathlib.Path,
) -> None:
    from terp.cli.verify import profile_checks

    root = _declaring(
        tmp_path,
        """
[[tool.terp.verify.checks]]
id = "domain-invariants"
command = "uv run pytest tests/invariants"
profile = "release"
scope = ["app/**"]
category = "backend-tests"
requires = "a seeded database"
""",
    )
    assert "domain-invariants" not in {c.id for c in profile_checks("quick", root)}
    assert "domain-invariants" not in {c.id for c in profile_checks("full", root)}
    (declared,) = [
        c for c in profile_checks("release", root) if c.id == "domain-invariants"
    ]
    assert declared.requires == "a seeded database"


def test_the_platform_floor_is_what_the_profile_means_without_an_app(
    tmp_path: pathlib.Path,
) -> None:
    from terp.cli.verify import profile_checks

    assert profile_checks("quick") == PROFILES["quick"]
    # An app that never adopted the seam is untouched: upgrading the framework
    # must not add a check to a gate nobody declared.
    assert profile_checks("quick", _declaring(tmp_path, "[project]\nname='x'\n")) == (
        PROFILES["quick"]
    )
    # Neither does a project with no pyproject.toml at all.
    assert profile_checks("quick", tmp_path / "nowhere") == PROFILES["quick"]


def test_profile_checks_refuses_an_unknown_profile() -> None:
    from terp.cli.verify import profile_checks

    with pytest.raises(SystemExit, match="unknown profile"):
        profile_checks("nightly")


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param(
            '[[tool.terp.verify.checks]]\nid = "architecture"\n'
            'command = "true"\nprofile = "quick"\nscope = ["app/**"]\n',
            "already a Terp check",
            id="an app check may not shadow a platform check's id",
        ),
        pytest.param(
            '[[tool.terp.verify.checks]]\nid = "engine-arch"\n'
            'command = "true"\nprofil = "quick"\nscope = ["engine/**"]\n',
            "unknown key",
            id="a typo is refused, never ignored",
        ),
        pytest.param(
            '[[tool.terp.verify.checks]]\nid = "Engine_Arch"\n'
            'command = "true"\nprofile = "quick"\nscope = ["engine/**"]\n',
            "lowercase words joined by hyphens",
            id="an id that does not read like a check id",
        ),
        pytest.param(
            '[[tool.terp.verify.checks]]\nid = 3\n'
            'command = "true"\nprofile = "quick"\nscope = ["engine/**"]\n',
            "lowercase words joined by hyphens",
            id="an id that is not a string",
        ),
        pytest.param(
            '[[tool.terp.verify.checks]]\nid = "engine-arch"\n'
            'command = "   "\nprofile = "quick"\nscope = ["engine/**"]\n',
            "non-empty `command`",
            id="a command that splits to no argv",
        ),
        pytest.param(
            '[[tool.terp.verify.checks]]\nid = "engine-arch"\n'
            'command = "lint . && test ."\nprofile = "quick"\n'
            'scope = ["engine/**"]\n',
            "no shell",
            id="a command separator, which would become an argument",
        ),
        pytest.param(
            '[[tool.terp.verify.checks]]\nid = "engine-arch"\n'
            'command = 7\nprofile = "quick"\nscope = ["engine/**"]\n',
            "non-empty `command`",
            id="a command that is not a string",
        ),
        pytest.param(
            '[[tool.terp.verify.checks]]\nid = "engine-arch"\n'
            'command = "true"\nprofile = "nightly"\nscope = ["engine/**"]\n',
            "cheapest profile it joins",
            id="a profile outside the ratchet",
        ),
        pytest.param(
            '[[tool.terp.verify.checks]]\nid = "engine-arch"\ncommand = "true"\n'
            'profile = "quick"\nscope = ["engine/**"]\ncategory = "vibes"\n',
            "no driving tool can file",
            id="a category with no tab to land in",
        ),
        pytest.param(
            '[[tool.terp.verify.checks]]\nid = "engine-arch"\n'
            'command = "true"\nprofile = "quick"\nscope = "engine/**"\n',
            "list of globs",
            id="a scope that is not a list",
        ),
        pytest.param(
            '[[tool.terp.verify.checks]]\nid = "engine-arch"\n'
            'command = "true"\nprofile = "quick"\nscope = [3]\n',
            "list of globs",
            id="a scope holding something that is not a glob",
        ),
        pytest.param(
            '[[tool.terp.verify.checks]]\nid = "engine-arch"\n'
            'command = "true"\nprofile = "quick"\nscope = []\n',
            "non-empty `scope`",
            id="no declared inputs, so no safe skip",
        ),
        pytest.param(
            '[[tool.terp.verify.checks]]\nid = "engine-arch"\ncommand = "true"\n'
            'profile = "quick"\nscope = ["engine/**"]\nrequires = 1\n',
            "`requires` to be a string",
            id="a precondition that is not prose",
        ),
        pytest.param(
            '[[tool.terp.verify.checks]]\nid = "engine-arch"\ncommand = "true"\n'
            'profile = "quick"\nscope = ["engine/**"]\n\n'
            '[[tool.terp.verify.checks]]\nid = "engine-arch"\ncommand = "false"\n'
            'profile = "quick"\nscope = ["engine/**"]\n',
            "declared twice",
            id="the same id declared twice",
        ),
        pytest.param(
            '[tool.terp]\nverify = "yes"\n',
            "not a table",
            id="[tool.terp.verify] is not a table",
        ),
        pytest.param(
            '[tool.terp.verify]\nchecks = 1\n',
            "list of tables",
            id="`checks` is not a list",
        ),
        pytest.param(
            '[tool.terp.verify]\nchecks = [1]\n',
            "is not a table",
            id="an entry that is not a table",
        ),
        pytest.param(
            '[tool.terp.verify]\nprofile = "quick"\n',
            "unknown key",
            id="an unknown key on the table itself",
        ),
        pytest.param(
            "[tool.terp.verify\n",
            "unreadable",
            id="pyproject.toml does not parse",
        ),
    ],
)
def test_a_malformed_declaration_fails_closed(
    tmp_path: pathlib.Path, body: str, expected: str
) -> None:
    """Every refusal above could have been a silent skip, and must not be.

    A seam that drops what it cannot parse hands the app a gate that is green
    because its own check never ran — the precise failure this seam was opened
    to remove, and worse coming from the seam itself. So the reader fails closed
    on every branch and names the entry it refused.
    """
    from terp.cli.verify import app_declared_checks

    with pytest.raises(SystemExit, match=expected):
        app_declared_checks(_declaring(tmp_path, body))


def test_the_manifest_carries_the_apps_checks_too(tmp_path: pathlib.Path) -> None:
    """A driving tool reads the whole gate, not the platform half of it."""
    root = _declaring(tmp_path, _SIDECAR)
    manifest = verify_manifest("quick", root)
    assert manifest["checks"][-1] == {
        "id": "engine-architecture",
        "category": "architecture",
        "command": "terp check --package engine",
        "scope": ["engine/**"],
    }
    assert [entry["id"] for entry in verify_manifest("quick")["checks"]] == [
        check.id for check in PROFILES["quick"]
    ], "without a root, the manifest is the platform floor"


def test_cli_list_shows_a_declared_check(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _declaring(tmp_path, _SIDECAR)
    with pytest.raises(SystemExit) as excinfo:
        main(["verify", "--profile", "quick", "--root", str(root), "--list"])
    assert excinfo.value.code == 0
    assert "engine-architecture" in capsys.readouterr().out


def test_a_declared_check_runs_and_carries_the_verdict(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The point of the seam: the app's own check decides the exit code."""
    failing = tmp_path / "failing.py"
    failing.write_text("raise SystemExit(3)\n", encoding="utf-8")
    root = _declaring(
        tmp_path,
        f"""
[[tool.terp.verify.checks]]
id = "domain-invariants"
command = "{pathlib.Path(sys.executable).as_posix()} {failing.as_posix()}"
profile = "quick"
scope = ["app/**"]
""",
    )
    with pytest.raises(SystemExit) as excinfo:
        main(
            [
                "verify",
                "--profile",
                "quick",
                "--root",
                str(root),
                "--only",
                "domain-invariants",
                "--format",
                "json",
            ]
        )
    assert excinfo.value.code == 1, "an app's own red is the run's red"
    (result,) = json.loads(capsys.readouterr().out)["checks"]
    assert result["id"] == "domain-invariants" and result["ok"] is False
    assert result["exit_code"] == 3


def test_a_declared_check_composes_into_no_assurance_lane() -> None:
    """The lane vocabulary is normative in the spec.

    An app may extend its own gate; it may not thereby restate — or satisfy — a
    claim the Terp Standard defines. Lanes compose by the ids they NAME, so a
    declared check contributes to none of them by construction.
    """
    from terp.cli.verify import ASSURANCE_LANES, assurance_document

    named = {check_id for _lane, _req, ids in ASSURANCE_LANES for check_id in ids}
    results = [
        {"id": check.id, "ok": True} for check in PROFILES["release"]
    ] + [{"id": "domain-invariants", "ok": False}]
    document = assurance_document(results)
    assert document["ok"] is True, (
        "a red app check must not fail a lane it was never part of"
    )
    assert "domain-invariants" not in named
    for lane in document["lanes"]:
        assert "domain-invariants" not in lane["checks"]


# --------------------------------------------------------------------------- #
# dependency hygiene — delegated, and blocking
# --------------------------------------------------------------------------- #
def test_dependency_hygiene_is_blocking_and_lane_less() -> None:
    """It carries the exit code, and it claims no normative lane.

    Advisory was the status quo and is not a control: the failure this catches is
    a green gate over an undeclared import on a path no test reaches — the app
    runs where a transitive dependency happens to be installed and dies on a
    clean machine. So it lands in the merge bar.

    It joins no assurance lane on purpose. The spec's `dependency-audit` lane is
    normatively "both trees against known-vulnerability databases", which is a
    different question from "is what you import declared"; claiming it there
    would widen a normative lane from the toolchain side.
    """
    from terp.cli.verify import ASSURANCE_LANES

    for profile in ("full", "release"):
        assert "dependency-hygiene" in {check.id for check in PROFILES[profile]}
    assert "dependency-hygiene" not in {check.id for check in PROFILES["quick"]}, (
        "whether every import is declared is a question for shipping, not for every turn"
    )
    for _lane, _requirement, check_ids in ASSURANCE_LANES:
        assert "dependency-hygiene" not in check_ids


def test_dependency_hygiene_is_conditional_on_the_app_declaring_it(
    tmp_path: pathlib.Path,
) -> None:
    from terp.cli.verify import NOTE_PREFIX, _run_dependency_hygiene

    exit_code, output = _run_dependency_hygiene(tmp_path / "nowhere")
    assert (exit_code, "not applicable" in output) == (0, True)

    (tmp_path / "pyproject.toml").write_text('[project]\nname = "x"\n', encoding="utf-8")
    exit_code, output = _run_dependency_hygiene(tmp_path)
    assert exit_code == 0, "an app that never adopted deptry must not fail the gate"
    assert output.startswith(NOTE_PREFIX) and "deptry" in output


def test_frontend_tests_are_conditional_on_the_app_declaring_the_script(
    tmp_path: pathlib.Path,
) -> None:
    """An app rendered before the seam existed skips; one that declared it runs.

    The declaration read is the `test` SCRIPT, not the presence of test files. An app
    can have a suite it cannot run, and that is the state worth a red -- so presence of
    the script is what promotes this from skip to verdict.
    """
    from terp.cli.verify import NOTE_PREFIX, _run_frontend_tests

    exit_code, output = _run_frontend_tests(tmp_path / "nowhere")
    assert (exit_code, "not applicable" in output) == (0, True)

    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "package.json").write_text('{"name": "x"}', encoding="utf-8")
    exit_code, output = _run_frontend_tests(tmp_path)
    assert exit_code == 0, "an app that never wired a frontend suite must not fail"
    assert output.startswith(NOTE_PREFIX) and "test` script" in output

    # A `scripts` table without `test`, and an empty `test`, are both "not declared" --
    # the second because an empty command runs nothing while looking like adoption.
    for scripts in ('{"scripts": {"build": "vite build"}}', '{"scripts": {"test": ""}}'):
        (frontend / "package.json").write_text(scripts, encoding="utf-8")
        exit_code, output = _run_frontend_tests(tmp_path)
        assert (exit_code, output.startswith(NOTE_PREFIX)) == (0, True), scripts

    # Unreadable is a RED, not a skip: whether the app declared a suite is unknown, and
    # a skip there would be the fail-open this check exists to prevent.
    (frontend / "package.json").write_text("{not json", encoding="utf-8")
    exit_code, output = _run_frontend_tests(tmp_path)
    assert exit_code == 1 and "unreadable" in output


def test_verify_frontend_tests_only_skips_an_app_that_never_wired_a_suite(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """End to end through the real dispatch, on a real tree that has not adopted it.

    The example app declares `test:e2e` and no `test`, which is exactly the shape every
    app rendered before this seam has. Upgrading the framework must leave it green.
    """
    with pytest.raises(SystemExit) as excinfo:
        main(
            [
                "verify",
                "--profile",
                "full",
                "--root",
                str(_EXAMPLE_ROOT),
                "--only",
                "frontend-tests",
                "--format",
                "json",
            ]
        )
    assert excinfo.value.code == 0
    envelope = json.loads(capsys.readouterr().out)
    (check,) = envelope["checks"]
    assert check["id"] == "frontend-tests" and check["ok"] is True


def test_a_declared_suite_with_no_test_files_yet_is_a_note_not_a_red(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """An app from before the template came with a test declares `vitest run` and has no test
    file until its first module, and vitest answers that with exit code 1. The README called that
    checkout gate-green, so the check must too -- while keeping vitest's own words in the output."""
    import terp.cli.verify as verify_module

    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "package.json").write_text(
        '{"scripts": {"test": "vitest run"}}', encoding="utf-8"
    )
    vitest_says = (
        "No test files found, exiting with code 1\n"
        "include: src/**/*.test.ts, src/**/*.test.tsx"
    )
    monkeypatch.setattr(verify_module, "_run_subprocess", lambda check, root: (1, vitest_says))

    exit_code, output = verify_module._run_frontend_tests(tmp_path)

    assert exit_code == 0
    assert output.startswith(verify_module.NOTE_PREFIX)
    assert "terp new module" in output
    assert vitest_says in output

    # A failing suite is still a red: only the empty one is excused.
    monkeypatch.setattr(
        verify_module, "_run_subprocess", lambda check, root: (1, "1 failed | 3 passed")
    )
    assert verify_module._run_frontend_tests(tmp_path) == (1, "1 failed | 3 passed")


def test_frontend_tests_run_when_declared_and_name_a_missing_runner(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    import terp.cli.verify as verify_module

    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "package.json").write_text(
        '{"scripts": {"test": "vitest run"}}', encoding="utf-8"
    )

    reached: list[str] = []
    monkeypatch.setattr(
        verify_module,
        "_run_subprocess",
        lambda check, root: (reached.append(check.id), (0, "clean"))[1],
    )
    assert verify_module._run_frontend_tests(tmp_path) == (0, "clean")
    assert reached == ["frontend-tests"]

    # A declared suite whose runner is not installed is checked by nothing, and the
    # bare npm error does not say so. The note names the cause and the fix.
    monkeypatch.setattr(
        verify_module,
        "_run_subprocess",
        lambda check, root: (1, "sh: vitest: command not found"),
    )
    exit_code, output = verify_module._run_frontend_tests(tmp_path)
    assert exit_code == 1
    assert "run by nothing" in output and "devDependencies" in output


def test_dependency_hygiene_reads_the_table_rather_than_matching_text(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """Declaring only `[tool.deptry.per_rule_ignores]` still creates the parent
    table — and the word in a comment does not. Same reasoning as the package
    graph check next to it."""
    import terp.cli.verify as verify_module

    reached: list[str] = []
    monkeypatch.setattr(
        verify_module,
        "_run_subprocess",
        lambda check, root: (reached.append(check.id), (0, "clean"))[1],
    )
    (tmp_path / "pyproject.toml").write_text(
        '# tool.deptry in a comment\n[tool.deptry.per_rule_ignores]\nDEP003 = ["x"]\n',
        encoding="utf-8",
    )
    assert verify_module._run_dependency_hygiene(tmp_path) == (0, "clean")
    assert reached == ["dependency-hygiene"]

    reached.clear()
    (tmp_path / "pyproject.toml").write_text(
        "# nothing here declares [tool.deptry] for real\n", encoding="utf-8"
    )
    exit_code, _output = verify_module._run_dependency_hygiene(tmp_path)
    assert (exit_code, reached) == (0, []), "a comment is not a declaration"

    # An empty table is the most ordinary adoption there is — every setting left
    # at its default — and an empty table is falsy. Testing the value rather than
    # the key would skip it silently, which is the fail-open this check exists to
    # prevent, occurring inside the check itself.
    reached.clear()
    (tmp_path / "pyproject.toml").write_text("[tool.deptry]\n", encoding="utf-8")
    assert verify_module._run_dependency_hygiene(tmp_path) == (0, "clean")
    assert reached == ["dependency-hygiene"]


def test_dependency_hygiene_names_the_missing_tool(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """Declared-but-unrunnable is a RED that says what to install.

    An app that declared the hygiene and cannot run it has a broken gate;
    reporting that as a pass is the failure the check exists to remove.
    """
    import terp.cli.verify as verify_module

    monkeypatch.setattr(
        verify_module,
        "_run_subprocess",
        lambda check, root: (127, "deptry: executable not found on PATH"),
    )
    (tmp_path / "pyproject.toml").write_text("[tool.deptry]\n", encoding="utf-8")
    exit_code, output = verify_module._run_dependency_hygiene(tmp_path)
    assert exit_code == 127
    assert "checked by nothing" in output and 'add "deptry>=0.20"' in output


def test_dependency_hygiene_refuses_an_unreadable_manifest(
    tmp_path: pathlib.Path,
) -> None:
    from terp.cli.verify import _run_dependency_hygiene

    (tmp_path / "pyproject.toml").write_text("[tool.deptry\n", encoding="utf-8")
    exit_code, output = _run_dependency_hygiene(tmp_path)
    assert exit_code == 1 and "unreadable" in output


def test_dependency_hygiene_passes_a_clean_run_through(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    import terp.cli.verify as verify_module

    monkeypatch.setattr(
        verify_module, "_run_subprocess", lambda check, root: (1, "DEP001 missing: yaml")
    )
    (tmp_path / "pyproject.toml").write_text("[tool.deptry]\n", encoding="utf-8")
    assert verify_module._run_dependency_hygiene(tmp_path) == (
        1,
        "DEP001 missing: yaml",
    ), "a real finding travels unaltered; only the missing-tool case is annotated"


def test_the_separator_scan_answers_only_is_this_quoted() -> None:
    """A purpose-built scan, after three attempts to borrow a lexer produced three
    different wrong answers: ``shlex.split`` strips quotes, so a literal
    ``grep -F '&&'`` looked like composition; non-POSIX lexing raised on a quote
    that does not start its token, silently disabling the guard for everything
    after it; and matching whole argv elements missed ``a&&b``."""
    from terp.cli.verify import _shell_separators_in

    assert _shell_separators_in("lint . && test .") == ["&&"]
    assert _shell_separators_in("lint .&&test .") == ["&&"], "welding is not a hiding place"
    assert _shell_separators_in("lint . || true") == ["||"]
    assert _shell_separators_in("grep -F '&&' scripts") == [], "a quoted literal"
    assert _shell_separators_in('grep -F "&&" scripts') == []
    assert _shell_separators_in('curl --url="http://h/p?a=1&b=2"') == []
    assert _shell_separators_in("terp check --package engine") == []
    # A backslash escapes the next character OUTSIDE quotes too. Honouring it
    # inside double quotes only was a fail-OPEN: a `\\"` outside quotes opened a
    # phantom quoted region that swallowed the rest of the line.
    #
    # RAW string on purpose. The first version of this test wrote it non-raw, so
    # `\\"` collapsed to `"` and the input carried no backslash at all -- it passed
    # against the very implementation it was meant to pin.
    swallowed = r'node --eval console.log(\"hi\") && rm -rf /tmp/x'
    assert chr(92) in swallowed, "the input has to contain the character under test"
    assert _shell_separators_in(swallowed) == ["&&"]
    assert "&&" in shlex.split(swallowed), "and the real argv did carry one"

    # ...and inside double quotes, which the docstring promises and nothing else
    # covers.
    assert _shell_separators_in(r'echo "a\"&& b"') == []


def test_quoting_and_escaping_both_mean_literal() -> None:
    """The boundary this scan draws, stated so it is deliberate rather than
    incidental.

    `shlex.split` cannot help here: a quoted `'&&'` and a bare `&&` both arrive as
    the same bare argv element, so argv membership would refuse a literal anyone
    is entitled to pass. The discriminator is what the author wrote, and a command
    line has exactly two ways to say "literally this": quote it, or escape it.
    """
    from terp.cli.verify import _shell_separators_in

    assert _shell_separators_in("lint . && test .") == ["&&"], "plain: refused"
    assert _shell_separators_in("grep -F '&&' x") == [], "quoted: accepted"
    assert _shell_separators_in(r"grep -F \&\& x") == [], "escaped: accepted"
    # Both spellings reach argv as the same bare element, which is exactly why
    # this cannot be decided from argv.
    assert shlex.split("grep -F '&&' x") == shlex.split(r"grep -F \&\& x")


def test_the_separator_length_is_derived_not_assumed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The first scan hard-coded a two-character slice, so adding a one-character
    separator would have made it silently unmatchable with every test still
    green."""
    import terp.cli.verify as verify_module

    monkeypatch.setattr(
        verify_module, "_COMMAND_SEPARATORS", frozenset({"&&", "||", ";"})
    )
    assert verify_module._shell_separators_in("a ; b") == [";"]
    assert verify_module._shell_separators_in("a && b") == ["&&"], (
        "and the longer one is still read whole, not as two shorter ones"
    )


@pytest.mark.parametrize(
    ("command", "accepted"),
    [
        pytest.param("lint . && test .", False, id="the mistake this catches"),
        pytest.param("lint .&&test .", False, id="welded to its neighbours"),
        pytest.param("lint . || true", False, id="the other separator"),
        pytest.param(
            "awk -F'|' -f a.awk src && rm -rf /tmp/x",
            False,
            id="a quote that does not start its token no longer hides it",
        ),
        pytest.param("grep -F '&&' scripts", True, id="a quoted literal separator"),
        pytest.param(
            "awk -F '|' -f check.awk src", True, id="a quoted pipe is one argument"
        ),
        pytest.param(
            'curl --url="http://host/p?a=1&b=2"',
            True,
            id="an ampersand inside a URL is one argument",
        ),
        pytest.param(
            "node --eval console.log(1)", True, id="parentheses are not composition"
        ),
        pytest.param("pytest -q 2>&1", True, id="a redirection is only an argument"),
        pytest.param(
            "find . -name x -exec rm {} ;", True, id="find's own semicolon"
        ),
        pytest.param("uv run pytest -k 'not slow'", True, id="a quoted expression"),
    ],
)
def test_only_an_unquoted_separator_is_refused(command: str, accepted: bool) -> None:
    """A guard whose false positives are commands people really write is worse
    than the mistake it catches, so only an UNQUOTED ``&&`` or ``||`` is refused.
    No other shell syntax is interpreted at all; the rest fails visibly at run
    time, on the command's own output."""
    from terp.cli.verify import _app_check_from

    entry = {
        "id": "app-check",
        "command": command,
        "profile": "quick",
        "scope": ["app/**"],
    }
    if accepted:
        assert _app_check_from(entry, 0, frozenset()).command == command
    else:
        with pytest.raises(SystemExit, match="no shell"):
            _app_check_from(entry, 0, frozenset())


def test_an_unbalanced_quote_is_a_declaration_error_not_a_traceback(
    tmp_path: pathlib.Path,
) -> None:
    """`shlex.split` raises on it. Uncaught, that is a traceback out of
    `terp verify` about a file the user can fix in a second."""
    from terp.cli.verify import app_declared_checks

    (tmp_path / "pyproject.toml").write_text(
        '[[tool.terp.verify.checks]]\nid = "engine-arch"\n'
        'command = "echo \\"oops"\nprofile = "quick"\n'
        'scope = ["engine/**"]\n',
        encoding="utf-8",
    )
    with pytest.raises(SystemExit, match="cannot be read as a command line"):
        app_declared_checks(tmp_path)


def test_the_dependency_hygiene_runner_is_reached_through_the_dispatch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, capsys
) -> None:
    """The check is declared with its own runner, so the profile loop has to route
    to it — a check nothing dispatches is a check that never runs."""
    import terp.cli.verify as verify_module

    monkeypatch.setattr(
        verify_module,
        "_run_dependency_hygiene",
        lambda root: (0, "note: reached the runner"),
    )
    monkeypatch.setitem(
        PROFILES, "quick", (verify_module.DEPENDENCY_HYGIENE,)
    )
    with pytest.raises(SystemExit) as excinfo:
        main(["verify", "--profile", "quick", "--root", str(tmp_path), "--format", "json"])
    assert excinfo.value.code == 0
    (result,) = json.loads(capsys.readouterr().out)["checks"]
    assert result["id"] == "dependency-hygiene" and result["ok"] is True


# --------------------------------------------------------------------------- #
# What the gate deliberately does not check                                     #
# --------------------------------------------------------------------------- #
def test_the_manifest_states_what_is_not_checked_here() -> None:
    """A consumer reasons from what the gate checks to what the gate COVERS.

    The manifest had a slot for what runs and no slot for what deliberately does not,
    so an absence read as either "handled elsewhere" or "an oversight" with nothing to
    say which — and a decision already taken, recorded in an ADR nobody runs, was
    indistinguishable from a gap. The platform's own proposition is that insecurity
    needs an explicit, greppable opt-out; the same standard applied to the gate's own
    boundary is this list.
    """
    manifest = verify_manifest("full")
    stated = {entry["id"]: entry for entry in manifest["not_checked_here"]}
    assert {"formatting", "generic-appsec-classes", "test-efficacy"} <= set(stated)
    for entry in stated.values():
        assert entry["reason"].strip(), entry
        # Every entry has to end somewhere an author can go: what covers it, or what
        # to run instead. An omission with neither is a shrug with a schema.
        assert entry.get("delegated_to") or entry.get("instead"), entry


def test_what_is_said_of_test_efficacy_names_the_check_that_asks_it_and_its_edges() -> None:
    """The full profile asks whether a test would fail, of the lines a change writes. The entry
    said nothing did, which sent its reader to do by hand what one command does."""
    stated = {entry["id"]: entry for entry in verify_manifest("full")["not_checked_here"]}
    entry = stated["test-efficacy"]
    assert "terp verify --profile full" in entry["instead"]
    for edge in ("lines a change writes", "older code", "route handler", "wording of a text"):
        assert edge in entry["reason"], edge


def test_a_non_goal_is_never_also_a_check() -> None:
    """The two halves must not contradict each other: a profile that quietly grew a
    formatting check while the manifest still says formatting is ungated is worse than
    either state alone."""
    for profile in PROFILES:
        manifest = verify_manifest(profile)
        checked = {check["id"] for check in manifest["checks"]}
        stated = {entry["id"] for entry in manifest["not_checked_here"]}
        assert not (checked & stated), (
            f"profile {profile!r} both runs and disclaims: {sorted(checked & stated)}"
        )


def test_the_formatting_entry_names_the_command_that_solves_it() -> None:
    """`terp fmt` already shipped, `--changed` by default, with `--check` written and
    documented — and was reachable only from `--help`. The measured cost of not knowing
    it: an agent runs the whole-tree formatter, and the diff reaching review is part
    change and part churn."""
    (entry,) = [
        item
        for item in verify_manifest("full")["not_checked_here"]
        if item["id"] == "formatting"
    ]
    assert "terp fmt" in entry["instead"]
    assert "--changed" in entry["instead"]


def test_the_appsec_delegation_names_where_it_went() -> None:
    """ADR 0085 delegates the generic security classes rather than duplicating them.
    That is a decision, and a decision a consumer can only find by reading a decision
    record is indistinguishable from an oversight when they run the tool."""
    (entry,) = [
        item
        for item in verify_manifest("full")["not_checked_here"]
        if item["id"] == "generic-appsec-classes"
    ]
    assert "ruff" in entry["delegated_to"]
    assert "appsec-baseline" in entry["delegated_to"]


def test_the_human_listing_prints_the_non_goals_too(
    tmp_path: pathlib.Path, capsys
) -> None:
    """The JSON manifest serves a driving tool; a person runs `--list`. Stating it in
    only one of them leaves the other reading the check list as the coverage list."""
    with pytest.raises(SystemExit) as excinfo:
        main(["verify", "--profile", "full", "--list", "--root", str(tmp_path)])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert "not checked here (deliberately)" in out
    assert "terp fmt" in out


# --------------------------------------------------------------------------- #
# ADR 0202: a check is not applicable where its workspace does not exist          #
# --------------------------------------------------------------------------- #
def test_an_npm_check_is_not_applicable_without_its_workspace_and_runs_nothing(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every npm check runs through one seam, and that seam answers *not applicable* for
    an app that has no such workspace at all: the API-only app of ADR 0202 has no
    frontend/ and no conformance/, so there is nothing to run and nothing to fail. An
    app that HAS the workspace and cannot run it stays the red it was."""
    from terp.cli import verify as verify_module
    from terp.cli.verify import (
        _CONFORMANCE,
        _DEPENDENCY_AUDIT_NPM,
        _FRONTEND_BOUNDARIES,
        _FRONTEND_BUILD,
        _FRONTEND_TYPECHECK,
        NOT_APPLICABLE,
    )

    def never(*args: object, **kwargs: object) -> None:
        raise AssertionError("npm ran for a workspace the app does not have")

    monkeypatch.setattr(verify_module, "_run_argv", never)
    for check in (_FRONTEND_BOUNDARIES, _FRONTEND_TYPECHECK, _FRONTEND_BUILD):
        exit_code, output = _run_subprocess(check, tmp_path)
        assert exit_code == 0
        assert output == f"no frontend/ - {check.id} {NOT_APPLICABLE}"
    exit_code, output = _run_subprocess(_CONFORMANCE, tmp_path)
    assert (exit_code, output) == (0, f"no conformance/ - conformance {NOT_APPLICABLE}")
    # The npm audit runs one such command per npm lock, and is not applicable only when every
    # workspace is missing.
    from terp.cli.dependency_audit import run_dependency_audit_npm

    assert run_dependency_audit_npm(tmp_path) == (
        0, f"no frontend/package.json or site/package.json - {_DEPENDENCY_AUDIT_NPM.id} {NOT_APPLICABLE}"
    )

    # The directory decides, never one file in it: a frontend/ without its manifest is a
    # frontend that cannot be built, and the command runs and reports that as it did.
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "src").mkdir()
    ran: list[list[str]] = []

    def enoent(argv: list[str], root: pathlib.Path, *, env: dict[str, str] | None = None):
        ran.append(argv)
        return subprocess.CompletedProcess(argv, 254, "", "npm error code ENOENT")

    monkeypatch.setattr(verify_module, "_run_argv", enoent)
    exit_code, output = _run_subprocess(_FRONTEND_BUILD, tmp_path)
    assert exit_code == 254 and "ENOENT" in output and NOT_APPLICABLE not in output
    assert ran == [["npm", "--prefix", "frontend", "run", "build"]]

    # The workspace exists but was never installed: the existing red, with its fix.
    (frontend / "package.json").write_text('{"name": "x"}', encoding="utf-8")
    (frontend / "package-lock.json").write_text('{"packages": {}}', encoding="utf-8")
    exit_code, output = _run_subprocess(_FRONTEND_BUILD, tmp_path)
    assert exit_code == 1 and NOT_APPLICABLE not in output and ran[1:] == []
    # A root-level manifest command of the app's own is never skipped: the root exists.
    from terp.cli.verify import _missing_workspace

    assert _missing_workspace(tmp_path, ".", "own") is None


def _workspace(root: pathlib.Path, name: str) -> None:
    """An installed npm workspace with an empty lock, which the npm seam lets a command run in."""
    (root / name / "node_modules").mkdir(parents=True)
    (root / name / "package.json").write_text('{"name": "x"}', encoding="utf-8")
    (root / name / "package-lock.json").write_text('{"packages": {}}', encoding="utf-8")


def _audits(monkeypatch: pytest.MonkeyPatch, **failing: str) -> list[list[str]]:
    """Answer each ``npm audit`` as passing, or failing with the words given for its workspace."""
    from terp.cli import verify as verify_module

    asked: list[list[str]] = []

    def run(argv: list[str], root: pathlib.Path, *, env: dict[str, str] | None = None):
        asked.append(argv)
        said = failing.get(argv[2])
        return subprocess.CompletedProcess(argv, 1 if said else 0, said or "found 0 vulnerabilities", "")

    monkeypatch.setattr(verify_module, "_run_argv", run)
    return asked


def test_the_npm_audit_reads_every_npm_lock_the_release_reads(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A static site's image is built from site/package-lock.json, which the release jobs read
    beside the frontend's (ADR 0198); the audit read the frontend's alone. It now audits each
    lock of the release's one list, in its own workspace, and says which."""
    from terp.cli import verify as verify_module
    from terp.cli.dependency_audit import run_dependency_audit_npm
    from terp.cli.release._locks import NPM_LOCKS

    _workspace(tmp_path, "frontend")
    _workspace(tmp_path, "site")
    asked = _audits(monkeypatch)
    exit_code, output = run_dependency_audit_npm(tmp_path)
    assert asked == [["npm", "--prefix", name, "audit", "--audit-level=high"] for name in ("frontend", "site")]
    assert [argv[2] for argv in asked] == [lock.split("/")[0] for lock in NPM_LOCKS]
    assert exit_code == 0 and verify_module._applicable(True, output)
    assert output.splitlines()[0] == (
        "npm audit of every npm lock the release reads: frontend/package-lock.json passed, "
        "site/package-lock.json passed"
    )


def test_a_site_s_audit_that_fails_fails_the_check_and_its_words_come_last(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from terp.cli.dependency_audit import run_dependency_audit_npm

    _workspace(tmp_path, "frontend")
    _workspace(tmp_path, "site")
    _audits(monkeypatch, site="1 high severity vulnerability")
    exit_code, output = run_dependency_audit_npm(tmp_path)
    assert exit_code == 1
    assert output.splitlines()[0].endswith("site/package-lock.json FAILED (exit 1)")
    assert output.endswith("--- site/package-lock.json\n1 high severity vulnerability")


def test_an_app_with_a_site_and_no_frontend_is_audited_on_its_site(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing frontend/ is one workspace not applicable, never the whole check: the site's
    lock is still a verdict, and the assurance lane composes from it."""
    from terp.cli import verify as verify_module
    from terp.cli.dependency_audit import run_dependency_audit_npm

    _workspace(tmp_path, "site")
    asked = _audits(monkeypatch)
    exit_code, output = run_dependency_audit_npm(tmp_path)
    assert asked == [["npm", "--prefix", "site", "audit", "--audit-level=high"]]
    assert exit_code == 0 and verify_module._applicable(True, output)
    lines = output.splitlines()
    assert lines[0] == "npm audit of every npm lock the release reads: site/package-lock.json passed"
    assert lines[1] == f"no frontend/package.json - dependency-audit-npm {verify_module.NOT_APPLICABLE}"


def test_a_site_that_is_no_npm_workspace_has_nothing_to_audit(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A site/ of pages or Markdown with no package.json is no npm workspace: the audit decides by
    the manifest, as the locks check does, and asks npm nothing there. Deciding by the directory
    ran npm in it, whose ENOLOCK turned an API-only app's audit from not applicable to red."""
    from terp.cli import verify as verify_module
    from terp.cli.dependency_audit import run_dependency_audit_npm

    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "index.md").write_text("# home\n", encoding="utf-8")
    asked = _audits(monkeypatch)
    exit_code, output = run_dependency_audit_npm(tmp_path)
    assert (exit_code, asked) == (0, [])
    assert not verify_module._applicable(True, output), output
    _workspace(tmp_path, "frontend")
    exit_code, output = run_dependency_audit_npm(tmp_path)
    assert asked == [["npm", "--prefix", "frontend", "audit", "--audit-level=high"]]
    assert exit_code == 0 and output.splitlines()[0].endswith("frontend/package-lock.json passed")
    assert f"no site/package.json - dependency-audit-npm {verify_module.NOT_APPLICABLE}" in output


def test_a_frontend_kept_elsewhere_is_red_for_the_audit_too(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deciding by package.json keeps the seam's one red for a missing workspace: a manifest
    elsewhere that depends on react-core is a frontend the audit would never read."""
    from terp.cli.dependency_audit import run_dependency_audit_npm

    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "package.json").write_text(
        json.dumps({"dependencies": {"@terpjs/react-core": "1"}}), encoding="utf-8"
    )
    asked = _audits(monkeypatch)
    exit_code, output = run_dependency_audit_npm(tmp_path)
    assert (exit_code, asked) == (1, [])
    assert "web/package.json depends on @terpjs/react-core" in output


def test_the_audit_is_reached_by_its_own_runner(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _workspace(tmp_path, "site")
    from terp.cli import verify as verify_module

    audit = {"auditReportVersion": 2, "vulnerabilities": {}, "metadata": {"vulnerabilities": {"total": 0}}}
    monkeypatch.setattr(verify_module, "_run_argv", lambda *args: subprocess.CompletedProcess(args[0], 0, json.dumps(audit), ""))
    with pytest.raises(SystemExit) as excinfo:
        main(["verify", "--profile", "release", "--root", str(tmp_path), "--only",
              "dependency-audit-npm", "--format", "json"])
    assert excinfo.value.code == 0
    (result,) = json.loads(capsys.readouterr().out)["checks"]
    assert result["command"] == "terp verify --profile full --only dependency-audit-npm"
    assert result["applicable"] is True
    assert result["dependency_audit"]["complete"] is True
    assert "site/package-lock.json" in result["dependency_audit"]["locks"]


def _manifest(path: pathlib.Path, depends_on: str) -> None:
    path.mkdir(parents=True, exist_ok=True)
    (path / "package.json").write_text(json.dumps({"dependencies": {depends_on: "^0.39.0"}}), encoding="utf-8")


def test_a_terp_frontend_kept_elsewhere_is_red_and_never_skipped(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing frontend/ is not applicable only where the app has no Terp frontend at all. A
    frontend kept anywhere else is one these checks would never read: renaming the directory
    must not switch the security lint off, so each frontend check is red and names where it is."""
    from terp.cli import verify as verify_module
    from terp.cli.verify import (
        _FRONTEND_BOUNDARIES,
        _FRONTEND_BUILD,
        _FRONTEND_TYPECHECK,
        NOT_APPLICABLE,
        _run_api_client,
        _run_conformance,
        _run_frontend_tests,
        _run_routes_drift,
    )

    def never(*args: object, **kwargs: object) -> None:
        raise AssertionError("npm ran for a workspace the app does not have")

    monkeypatch.setattr(verify_module, "_run_argv", never)
    _manifest(tmp_path / "client", "@terpjs/react-core")
    for check_id, run in [
        (_FRONTEND_BOUNDARIES.id, lambda: _run_subprocess(_FRONTEND_BOUNDARIES, tmp_path)),
        (_FRONTEND_TYPECHECK.id, lambda: _run_subprocess(_FRONTEND_TYPECHECK, tmp_path)),
        (_FRONTEND_BUILD.id, lambda: _run_subprocess(_FRONTEND_BUILD, tmp_path)),
        ("routes-drift", lambda: _run_routes_drift(tmp_path)),
        ("frontend-tests", lambda: _run_frontend_tests(tmp_path)),
        ("api-client", lambda: _run_api_client(tmp_path)),
    ]:
        assert run() == (1, (
            f"no frontend/, but client/package.json depends on @terpjs/react-core: {check_id} reads "
            "that workspace at frontend/ only, so it would judge nothing. Move it to frontend/"
        ))
    # The suite has a mark of its own: a frontend elsewhere says nothing about a missing suite.
    exit_code, output = _run_conformance(tmp_path)
    assert (exit_code, output) == (0, f"no conformance/ - conformance {NOT_APPLICABLE}")
    _manifest(tmp_path / "e2e", "@terpjs/conformance")
    assert _run_conformance(tmp_path)[0] == 1


def test_an_app_s_own_npm_check_is_never_not_applicable(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An app's declared check names its workspace itself, so a missing one is a mistyped path,
    and a gate that turned it green would be green over a check that never ran."""
    from terp.cli import verify as verify_module

    def never(*args: object, **kwargs: object) -> None:
        raise AssertionError("npm ran for a workspace that does not exist")

    monkeypatch.setattr(verify_module, "_run_argv", never)
    own = VerifyCheck(id="own-lint", category="build", command="npm --prefix tolos run lint")
    assert _run_subprocess(own, tmp_path) == (1, (
        "own-lint runs npm in tolos/, which does not exist: correct the path in its "
        "[[tool.terp.verify.checks]] entry in pyproject.toml, or remove the entry"
    ))


def test_a_frontend_without_its_manifest_cannot_run_its_tests(tmp_path: pathlib.Path) -> None:
    from terp.cli.verify import _run_frontend_tests

    (tmp_path / "frontend").mkdir()
    assert _run_frontend_tests(tmp_path) == (
        1, "frontend/ holds no package.json, so its tests cannot run: restore the manifest"
    )


def test_the_conformance_runner_is_not_applicable_before_it_looks_for_a_stack(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from terp.cli import verify as verify_module
    from terp.cli.verify import NOT_APPLICABLE, _run_conformance

    def never(root: pathlib.Path) -> tuple[str | None, str]:
        raise AssertionError("an address was resolved for a suite that does not exist")

    monkeypatch.setattr(verify_module, "conformance_address", never)
    exit_code, output = _run_conformance(tmp_path)
    assert (exit_code, output) == (0, f"no conformance/ - conformance {NOT_APPLICABLE}")


def test_a_green_check_that_says_it_had_nothing_to_judge_is_recorded_as_not_applicable() -> None:
    from terp.cli.verify import NOTE_PREFIX, _applicable

    assert _applicable(True, "no frontend/package.json - frontend-build not applicable") is False
    assert _applicable(True, f"{NOTE_PREFIX}no frontend/ - the API client is not applicable") is False
    assert _applicable(True, "no frontend/ - route types not applicable\nmore") is False
    assert _applicable(True, "3 passed") is True
    assert _applicable(True, f"{NOTE_PREFIX}route types not adopted - drift check skipped (not applicable)") is False
    assert _applicable(True, "3 passed\noptional check not applicable") is True
    # A red check is a verdict whatever its words say.
    assert _applicable(False, "error: this rule is not applicable to that") is True


def test_an_assurance_lane_composes_from_the_checks_that_ran_and_is_not_run_from_none() -> None:
    """ADR 0202 decision 4: a not-applicable check gives no verdict. A lane whose every
    check was not applicable is `not-run` with no checks named (the schema's word for an
    unmet precondition, never a pass); a lane with one check that ran green composes
    from that check alone; the claim follows the required lanes as before."""
    from terp.cli.verify import assurance_document

    def result(check_id: str, *, ok: bool = True, applicable: bool = True) -> dict[str, object]:
        return {"id": check_id, "ok": ok, "applicable": applicable}

    api_only = [
        result("architecture"),
        result("frontend-boundaries", applicable=False),
        result("appsec-baseline"),
        result("dependency-audit-python"),
        result("dependency-audit-npm", applicable=False),
        result("secret-scanning"),
        result("conformance", applicable=False),
    ]
    document = assurance_document(api_only)
    lanes = {lane["id"]: lane for lane in document["lanes"]}
    assert document["ok"] is True
    assert lanes["terp-standard"] == {
        "id": "terp-standard", "status": "passed", "checks": ["architecture"],
    }
    assert lanes["dependency-audit"]["checks"] == ["dependency-audit-python"]
    assert lanes["blackbox-conformance"] == {
        "id": "blackbox-conformance", "status": "not-run", "checks": [],
    }
    # A required lane whose every check was not applicable is `not-run`, and not-run is
    # never a pass: the claim does not hold.
    unjudged = [item for item in api_only if item["id"] != "architecture"] + [
        result("architecture", applicable=False)
    ]
    document = assurance_document(unjudged)
    lanes = {lane["id"]: lane for lane in document["lanes"]}
    assert lanes["terp-standard"] == {"id": "terp-standard", "status": "not-run", "checks": []}
    assert document["ok"] is False
    # And a red check beside a not-applicable one still fails its lane.
    red = [item for item in api_only if item["id"] != "architecture"] + [
        result("architecture", ok=False)
    ]
    assert {lane["id"]: lane["status"] for lane in assurance_document(red)["lanes"]}[
        "terp-standard"
    ] == "failed"
    # A record without the key (a driver's own) is a verdict, as every record was.
    legacy = [{"id": item["id"], "ok": item["ok"]} for item in api_only]
    assert assurance_document(legacy)["ok"] is True


def test_the_release_claim_holds_for_an_api_only_app_and_says_which_lanes_did_not_run(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """End to end through the command: the three checks an API-only app has no workspace
    for say so and pass, the JSON record carries `applicable: false` for each, and the
    assurance document composes the required lanes from the checks that ran, reports
    the browser lane as `not-run`, and holds the claim."""
    from terp.cli.verify import NOT_APPLICABLE

    unjudged = {"frontend-boundaries", "dependency-audit-npm", "conformance"}
    checks = []
    for check in PROFILES["release"]:
        code = (
            f"print('no frontend/package.json - {check.id} {NOT_APPLICABLE}')"
            if check.id in unjudged
            else "pass"
        )
        checks.append(_python_check(check.id, code, category=check.category))
    monkeypatch.setitem(PROFILES, "release", tuple(checks))

    with pytest.raises(SystemExit) as excinfo:
        main(["verify", "--profile", "release", "--root", str(tmp_path), "--format", "json"])
    assert excinfo.value.code == 0
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["ok"] is True
    recorded = {item["id"]: item["applicable"] for item in envelope["checks"]}
    assert {name for name, applicable in recorded.items() if not applicable} == unjudged

    with pytest.raises(SystemExit) as excinfo:
        main(["verify", "--profile", "release", "--root", str(tmp_path), "--format", "assurance"])
    assert excinfo.value.code == 0
    captured = capsys.readouterr()
    document = json.loads(captured.out)
    assert _assurance_problems(document) == []
    assert document["ok"] is True
    lanes = {lane["id"]: lane for lane in document["lanes"]}
    assert lanes["terp-standard"]["checks"] == ["architecture"]
    assert lanes["dependency-audit"]["checks"] == ["dependency-audit-python"]
    assert lanes["blackbox-conformance"] == {
        "id": "blackbox-conformance", "status": "not-run", "checks": [],
    }
    assert f"verify: conformance ok ({NOT_APPLICABLE})" in captured.err


def test_manifest_checks_ignore_only_generated_directories_below_root(tmp_path):
    from terp.cli.verify import _terp_frontend_manifests, _legacy_scope_problems

    root = tmp_path / "build" / "receiver"
    manifest = root / "frontend" / "package.json"
    for path in (manifest, root / "build" / "package.json"):
        path.parent.mkdir(parents=True)
        path.write_text('{"dependencies":{"@terpjs/contract":"1","@terp/react-core":"1"}}', encoding="utf-8")
    assert _terp_frontend_manifests(root) == [manifest]
    [problem] = _legacy_scope_problems(root)
    assert "frontend/package.json" in problem
