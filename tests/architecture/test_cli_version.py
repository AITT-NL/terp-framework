"""``terp --version`` — the platform must be able to say what it is.

Its absence was a real dogfood finding: an app driving an upgrade had no way to
ask which Terp it was on, so the whole bump ran on a number a human supplied.
Worse, Terp ships as a lockstep set of distributions pinned by hand across two
manifests, so a *forgotten* pin yields a mixed install that nothing detected.
These tests pin both halves: the flag answers, and a disagreeing set is named.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys

import pytest

# terp-cli is not pip-installed in the dev venv; inject its src (as test_cli_guide does).
_CLI_SRC = pathlib.Path(__file__).resolve().parents[2] / "packages" / "backend" / "cli" / "src"
sys.path.insert(0, str(_CLI_SRC))

from terp.cli import guide_deployment, main  # import after sys.path setup
from terp.cli import version as version_mod


def _fake_versions(monkeypatch: pytest.MonkeyPatch, versions: dict[str, str]) -> None:
    monkeypatch.setattr(version_mod, "installed_terp_versions", lambda: versions)


def test_version_flag_answers_instead_of_demanding_a_subcommand(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The regression this exists for: ``command`` is a required subparser, so a
    naively-added flag would still die with "the following arguments are
    required: command" — which is exactly what an app hit."""
    _fake_versions(monkeypatch, {"terp-core": "0.5.4", "terp-cli": "0.5.4"})
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code in (0, None)
    out = capsys.readouterr().out
    assert "terp 0.5.4" in out
    assert "required" not in out


def test_short_flag_works_too(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _fake_versions(monkeypatch, {"terp-core": "0.5.4"})
    with pytest.raises(SystemExit):
        main(["-V"])
    assert "terp 0.5.4" in capsys.readouterr().out


def test_a_consistent_install_says_so_quietly(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_versions(
        monkeypatch,
        {"terp-core": "0.5.4", "terp-cli": "0.5.4", "terp-cap-auth": "0.5.4"},
    )
    text = version_mod.render_version()
    assert text.strip() == "terp 0.5.4"
    assert "WARNING" not in text


def test_a_missed_pin_is_named_not_averaged_away(monkeypatch: pytest.MonkeyPatch) -> None:
    """The failure mode worth catching: one package left a release behind.

    The set still has an answer (the anchor's version), and the odd one out is
    named with the fix — "it's complicated" would help nobody.
    """
    _fake_versions(
        monkeypatch,
        {"terp-core": "0.5.4", "terp-cli": "0.5.4", "terp-cap-audit": "0.5.3"},
    )
    text = version_mod.render_version()
    assert "terp 0.5.4" in text
    assert "mixed install" in text
    assert "terp-cap-audit" in text
    assert "0.5.3" in text
    assert "uv sync --refresh" in text
    # The packages that are correct are not paraded as problems.
    assert "terp-core " not in text.split("mixed install")[1]


def test_json_is_machine_readable_for_the_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_versions(monkeypatch, {"terp-core": "0.5.4", "terp-cap-audit": "0.5.3"})
    payload = json.loads(version_mod.render_version(fmt="json"))
    assert payload["version"] == "0.5.4"
    assert payload["consistent"] is False
    assert payload["distributions"]["terp-cap-audit"] == "0.5.3"


def test_an_environment_without_terp_says_so_rather_than_guessing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_versions(monkeypatch, {})
    assert "not installed" in version_mod.render_version()
    assert json.loads(version_mod.render_version(fmt="json"))["version"] is None


def test_discovery_is_from_the_environment_not_a_hand_written_list() -> None:
    """A declared list would rot into the same drift this command diagnoses, so
    the set comes from installed metadata — including capabilities added later."""
    source = (_CLI_SRC / "terp" / "cli" / "version.py").read_text(encoding="utf-8")
    assert "metadata.distributions()" in source


def test_the_independently_released_spec_is_not_a_missed_pin() -> None:
    """``terp-spec`` shares the prefix but is released from its own repository on
    its own cadence (ADR 0082/0086). Caught live the first time this ran: it
    reported every consistent install as mixed, which is how a check earns being
    ignored."""
    assert "terp-spec" in version_mod._INDEPENDENTLY_VERSIONED
    assert "terp-spec" not in version_mod.installed_terp_versions()


def test_a_malformed_distribution_on_the_path_is_skipped_not_fatal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`terp --version` is what you reach for when an environment is already
    suspect, so a broken dist on sys.path must not be the thing that stops you
    from diagnosing it."""

    class _Nameless:
        metadata = {"Name": None}
        version = "0.0.0"

    class _Real:
        metadata = {"Name": "terp-core"}
        version = "0.5.4"

    monkeypatch.setattr(
        version_mod.metadata, "distributions", lambda: [_Nameless(), _Real()]
    )
    assert version_mod.installed_terp_versions() == {"terp-core": "0.5.4"}


def test_without_the_anchor_the_majority_answers() -> None:
    """A partial install (capabilities but no terp-core) still gets a useful
    answer rather than a shrug."""
    assert (
        version_mod.platform_version(
            {"terp-cap-auth": "0.5.4", "terp-cap-audit": "0.5.4", "terp-cli": "0.5.3"}
        )
        == "0.5.4"
    )


# --- terp upgrade --check ---------------------------------------------------


def _uv_says(monkeypatch: pytest.MonkeyPatch, packages: list[dict[str, str]]) -> None:
    monkeypatch.setattr(version_mod, "_uv_outdated", lambda: (packages, None))


def test_a_release_that_covers_the_whole_set_is_offered_with_the_recipe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_versions(monkeypatch, {"terp-core": "0.5.4", "terp-cap-auth": "0.5.4"})
    _uv_says(
        monkeypatch,
        [
            {"name": "terp-core", "version": "0.5.4", "latest_version": "0.6.0"},
            {"name": "terp-cap-auth", "version": "0.5.4", "latest_version": "0.6.0"},
        ],
    )
    text = version_mod.render_upgrade_check()
    assert "Terp 0.6.0 is available" in text
    assert "can move to 0.6.0 together" in text
    # The recipe must cover both manifests — a frontend package left behind is the
    # same mixed install by another route.
    assert "==0.6.0" in text
    assert "Pin every @terpjs/* package to 0.6.0 " in text
    # Step 1 must be executable *before* the upgrade: the installed changelog ends
    # at 0.5.4, so the recipe reaches the 0.6.0 notes through an ephemeral CLI at
    # the target version rather than pointing at a copy that cannot contain them.
    assert "uvx --from terp-cli==0.6.0 terp guide changelog" in text
    assert "the copy installed here ends at 0.5.4" in text
    # Step 3 must name every manifest that pins @terpjs/*: the template ships two,
    # and a recipe naming only frontend/package.json left conformance stale.
    assert "conformance/package.json" in text
    assert "WARNING" not in text


def test_a_partial_release_is_refused_rather_than_recommended(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The whole reason this command is Terp's and not uv's.

    uv sees fifteen independent packages and will happily bump the ones that
    have a new release. Only Terp knows they move together, and that a release
    covering some of them is a trap rather than an upgrade — mid-publish, or a
    stale index mirror.
    """
    _fake_versions(
        monkeypatch,
        {"terp-core": "0.5.4", "terp-cap-auth": "0.5.4", "terp-cap-audit": "0.5.4"},
    )
    _uv_says(
        monkeypatch,
        [
            {"name": "terp-core", "version": "0.5.4", "latest_version": "0.6.0"},
            {"name": "terp-cap-auth", "version": "0.5.4", "latest_version": "0.6.0"},
        ],
    )
    text = version_mod.render_upgrade_check()
    assert "WARNING" in text
    assert "does not cover the whole set" in text
    assert "terp-cap-audit" in text
    # It must not hand out a bump recipe for a release it just called a trap.
    assert "uv sync --refresh" not in text


def test_an_up_to_date_app_gets_one_line(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_versions(monkeypatch, {"terp-core": "0.5.4", "terp-cap-auth": "0.5.4"})
    _uv_says(monkeypatch, [{"name": "httpx", "latest_version": "9.9.9"}])
    assert version_mod.render_upgrade_check() == (
        "Up to date: all 2 terp-* distributions are on 0.5.4."
    )


def test_ten_sorts_above_nine(monkeypatch: pytest.MonkeyPatch) -> None:
    """Picked as the target by string comparison, 0.9.0 beats 0.10.0 — and the
    command would recommend a downgrade with total confidence."""
    _fake_versions(monkeypatch, {"terp-core": "0.9.0", "terp-cap-auth": "0.9.0"})
    _uv_says(
        monkeypatch,
        [
            {"name": "terp-core", "latest_version": "0.10.0"},
            {"name": "terp-cap-auth", "latest_version": "0.10.0"},
        ],
    )
    assert "Terp 0.10.0 is available" in version_mod.render_upgrade_check()


def test_an_unreachable_index_explains_itself_and_still_reports_the_local_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """You run this *because* an environment is in question, so a blocked index
    must produce a sentence, never a traceback — and the half that needs no
    network is still worth printing."""
    _fake_versions(monkeypatch, {"terp-core": "0.5.4"})
    monkeypatch.setattr(version_mod, "_uv_outdated", lambda: (None, "uv is not on PATH."))
    text = version_mod.render_upgrade_check()
    assert "Could not check" in text
    assert "uv is not on PATH." in text
    assert "on 0.5.4" in text


def test_the_check_reads_uv_rather_than_reaching_the_index_itself() -> None:
    """Deliberate: a network client inside a tool that promises deterministic,
    offline, fail-closed answers needs timeouts, proxies and index auth — every
    one a new way for `terp` to hang or lie. uv already has all of it."""
    source = (_CLI_SRC / "terp" / "cli" / "version.py").read_text(encoding="utf-8")
    assert "uv" in version_mod._UV_OUTDATED_COMMAND
    for networking in ("httpx", "urllib.request", "requests", "socket"):
        assert f"import {networking}" not in source


def _answers(
    root: pathlib.Path,
    commit: str,
    *,
    src_path: str = "/opt/terp/template",
    git: bool = True,
) -> pathlib.Path:
    """An app root whose copier answers record ``commit`` as the rendered template.

    A rendered app is a git checkout, and ``copier update`` needs one — modelling it
    without a ``.git`` made every re-render test run against a tree copier would refuse.
    ``git=False`` is for the tests that want exactly that gap.
    """
    root.mkdir(parents=True, exist_ok=True)
    if git:
        (root / ".git").mkdir(exist_ok=True)
    (root / ".copier-answers.yml").write_text(
        f"_commit: {commit}\n_src_path: {src_path}\nproject_name: Demo\n",
        encoding="utf-8",
    )
    return root


def _template_carrying(root: pathlib.Path, *tags: str) -> pathlib.Path:
    """A real local template checkout carrying exactly *tags* and nothing else."""
    template = root / "template"
    template.mkdir(parents=True)

    def git(*args: str) -> None:
        subprocess.run(("git", *args), cwd=template, capture_output=True, check=True)

    git("init", "-q")
    git("config", "user.email", "gate@example.invalid")
    git("config", "user.name", "gate")
    (template / "copier.yml").write_text("project_name: Demo\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-qm", "seed")
    for tag in tags:
        git("tag", tag)
    return template


def test_scaffolding_behind_the_packages_is_reported(tmp_path: pathlib.Path) -> None:
    """The one drift nothing else catches.

    Package drift already fails closed (``verify --only platform-install`` reads every
    ``@terpjs/*`` manifest and its installed ``node_modules``). The template ref is checked
    by nothing, so an app runs current libraries against old scaffolding and stays green —
    with a stale ``AGENTS.md`` briefing every agent from a superseded layout contract.
    """
    lines = version_mod._scaffold_lines(_answers(tmp_path / "app", "v0.5.7"), "0.6.1")
    report = "\n".join(lines)
    assert "v0.5.7" in report and "0.6.1" in report
    assert "AGENTS.md" in report
    assert "copier update" in report

    # The report must state the RULE, not three examples of it. Naming a few
    # template-owned files reads as the complete list, and a reader deciding whether a
    # re-render would carry a fix to a file not among them — docker-compose.yml, say —
    # concluded it would not. Both halves are asserted because either alone is
    # compatible with the old, misleading message.
    assert "EVERY file the template owns" in report
    assert "docker-compose.yml" in report
    for name in version_mod._APP_OWNED_SCAFFOLD_FILES:
        assert name in report, f"the report does not name the app-owned {name}"


def _offered(monkeypatch: pytest.MonkeyPatch, root: pathlib.Path) -> str:
    """The report for an app on 0.5.4 with 0.6.0 available, rooted at *root*."""
    _fake_versions(monkeypatch, {"terp-core": "0.5.4", "terp-cap-auth": "0.5.4"})
    _uv_says(
        monkeypatch,
        [
            {"name": "terp-core", "version": "0.5.4", "latest_version": "0.6.0"},
            {"name": "terp-cap-auth", "version": "0.5.4", "latest_version": "0.6.0"},
        ],
    )
    return version_mod.render_upgrade_check(root)


def test_the_recipe_re_renders_before_it_installs_anything(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """The printed order used to be impossible to follow.

    Editing the pins and running the two installers dirties the tree, and
    ``copier update`` refuses a dirty tree — so the recipe's own earlier steps made its
    last step impossible, and whoever followed it had to stash halfway through. The pin
    edits were also work the re-render does: the template owns pyproject.toml and both
    npm manifests, so a re-render writes every one of those pins itself.

    Asserted as an ORDER and not as presence. Both commands appeared in the old recipe
    too — the defect was which came first, so any assertion that merely finds them both
    passes on the version this replaced.
    """
    report = _offered(monkeypatch, _answers(tmp_path / "app", "v0.5.7"))
    rerender = report.index("copier update")
    sync = report.index("uv sync --refresh")
    npm = report.index("npm --prefix frontend install")
    assert rerender < sync, "the re-render has to come before the installs, not after"
    assert rerender < npm
    # And the hand-pinning steps are gone rather than merely reordered: they are the
    # re-render's own output, and doing both is what produced two needless installs.
    assert "Pin every terp-* dependency" not in report
    assert "Pin every @terpjs/* package" not in report


@pytest.mark.parametrize("git", [True, False], ids=["re-render", "hand-pin"])
def test_the_recipe_re_locks_the_conformance_suite_where_the_app_has_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, git: bool
) -> None:
    """The suite's lock is committed, and every release moves its @terpjs/conformance pin.

    CI installs the suite with `npm ci`, which refuses a lock the new pin left behind, so
    a recipe that installed only the frontend left the app's next CI run red. Both recipes
    install the suite once its manifest is final and say to commit its lock, and so does
    `terp guide deployment`; an app without the suite is not told to install one.
    """
    app = _answers(tmp_path / "app", "v0.5.7", git=git)
    assert "npm --prefix conformance install" not in _offered(monkeypatch, app)

    (app / "conformance").mkdir()
    (app / "conformance" / "package.json").write_text("{}", encoding="utf-8")
    report = _offered(monkeypatch, app)

    install = report.index("npm --prefix conformance install")
    assert report.index("npm --prefix frontend install") < install
    assert report.index("copier update" if git else "Pin every @terpjs/* package") < install
    assert "commit conformance/package-lock.json" in report
    guide = " ".join(guide_deployment.TOPIC.split())
    assert "`npm --prefix conformance install` where the app has the suite" in guide
    assert "conformance/package-lock.json with the other locks" in guide


def test_the_re_render_recipe_says_to_clean_the_tree_first(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """The refusal is copier's, so the recipe has to account for it rather than
    leave the reader to discover it three steps in."""
    report = _offered(monkeypatch, _answers(tmp_path / "app", "v0.5.7"))
    clean = report.index("Commit or discard what you have")
    assert clean < report.index("copier update")
    assert "dirty tree is refused" in report


def test_the_re_render_recipe_names_the_two_structural_conflicts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """Both conflicts are the template owning a file the app also writes to, so they
    arrive on every re-render rather than occasionally — and naming them is the
    difference between a step and a surprise. The operations one now has a fix
    (ADR 0130); pyproject.toml is told which side wins."""
    report = _offered(monkeypatch, _answers(tmp_path / "app", "v0.5.7"))
    assert "keep your dependencies, take the terp-* pins" in report
    assert "control_plane/app_operations.py" in report


def test_the_re_render_recipe_says_a_dry_run_shows_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """Copier's ``--pretend`` printed one line for an update that stripped a diverged
    app's dependencies and overwrote a generated file (issue #12). A destructive
    operation whose dry run discloses nothing teaches people to stop checking, so the
    recipe says where the disclosure is instead: the update's own diff, on the clean
    tree step 2 made, before anything is installed on top of it."""
    report = _offered(monkeypatch, _answers(tmp_path / "app", "v0.5.7"))
    review = report.index("--pretend lists none of")
    assert report.index("copier update") < review < report.index("uv sync --refresh")
    assert "git status, git diff" in report
    assert "a *.rej beside it" in report


def test_the_re_render_recipe_says_how_a_stack_from_before_the_tmpfs_mask_catches_up(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """A stack already up keeps its old node_modules volume where 0.30.0 declares a
    tmpfs, and serves its old packages with every container healthy (issue #136)."""
    report = _offered(monkeypatch, _answers(tmp_path / "app", "v0.5.7"))
    assert "`terp docker dev` removes it before it starts" in report
    assert "up --force-recreate --renew-anon-volumes" in report


def test_the_re_render_recipe_warns_about_a_containerised_dev_stack(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """The images bake the terp packages in while the source is bind-mounted, so
    correct new code reloads against old libraries and dies on an import nowhere near
    its cause."""
    report = _offered(monkeypatch, _answers(tmp_path / "app", "v0.5.7"))
    assert "Rebuild it rather than reloading into it" in report


def test_the_re_render_command_is_printed_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """The recipe numbers the re-render as a step, so the scaffolding report below it
    must not offer the same command again: printed twice in one report it reads as two
    different things to do, and only the recipe's copy has the tree-cleaning step in
    front of it."""
    report = _offered(monkeypatch, _answers(tmp_path / "app", "v0.5.7"))
    assert report.count("copier update") == 1, report


def test_an_app_with_no_template_answers_is_told_to_pin_by_hand(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """Without an answers file ``copier update`` has nothing to re-render from, so the
    pins the template would have written have to be written here — including the
    second npm manifest, which a recipe naming only the frontend left stale."""
    bare = tmp_path / "bare"
    bare.mkdir()
    report = _offered(monkeypatch, bare)
    assert "records no" in report and "template answers file" in report
    assert "Pin every terp-* dependency to ==0.6.0" in report
    assert "conformance/package.json" in report
    # The command is *explained* here — why it is unavailable — and must never appear
    # as a numbered step: sending an app copier cannot update to run it is how the old
    # report sent readers to check something by hand.
    assert "has nothing to re-render from" in report
    numbered = [
        line for line in report.splitlines() if re.match(r"\s+\d+\. ", line)
    ]
    assert numbered, "the hand-pin recipe must still print numbered steps"
    assert not [line for line in numbered if "copier" in line], numbered


def test_the_drift_report_does_not_claim_which_files_differ(
    tmp_path: pathlib.Path,
) -> None:
    """It compares two version numbers, and that is all it knows.

    The old wording said a release's fix to any template-owned file "is still waiting
    here" and named AGENTS.md as the example — which was reported as a false alarm on
    an app whose AGENTS.md was byte-identical to the template's. Reading the template
    and diffing it is not available: the template does not ship inside the CLI wheel,
    which is the same constraint that makes _APP_OWNED_SCAFFOLD_FILES a duplicated
    list. So the honest fix is the claim, not the mechanism.
    """
    report = "\n".join(
        version_mod._scaffold_lines(_answers(tmp_path / "app", "v0.5.7"), "0.6.1")
    )
    assert "may still be waiting" in report
    assert "is still waiting here" not in report, "that states more than it checked"
    assert "not something this can say" in report


def test_the_app_owned_scaffold_list_matches_copier() -> None:
    """The duplicated fact, held against its source.

    ``_APP_OWNED_SCAFFOLD_FILES`` restates ``_skip_if_exists`` from
    ``template/copier.yml``, because the template does not ship inside the CLI wheel and
    the report has to be answerable offline. A duplicate that can drift is worse than no
    list at all: it would state, with authority, that a file is yours when a re-render is
    about to overwrite it. Same treatment as the theme bootstrap's three duplicated facts.
    """
    import yaml

    repo_root = pathlib.Path(__file__).resolve().parents[2]
    config = yaml.safe_load(
        (repo_root / "template" / "copier.yml").read_text(encoding="utf-8")
    )
    skipped = config["_skip_if_exists"]

    assert set(skipped) == set(version_mod._APP_OWNED_SCAFFOLD_FILES), (
        "copier's _skip_if_exists and the CLI's copy of it disagree; a file moved "
        "between 'yours' and 'the template's' and the upgrade report now lies about it"
    )
    # Sorted, so the report reads deterministically and a diff here is a real change.
    assert list(version_mod._APP_OWNED_SCAFFOLD_FILES) == sorted(
        version_mod._APP_OWNED_SCAFFOLD_FILES
    )


def _generated(root: pathlib.Path) -> pathlib.Path:
    """Mark *root* an app whose deployment.json says "build": "generated" (ADR 0187)."""
    (root / "deployment.json").write_text(json.dumps({"build": "generated"}), encoding="utf-8")
    return root


def _numbered(report: str) -> list[str]:
    return [line.strip() for line in report.splitlines() if re.match(r"\s+\d+\. ", line)]


def test_a_generated_app_s_upgrade_renders_between_the_sync_and_the_gate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """ADR 0187 decision 4: copier update, the install, then the render, in that order.

    The template no longer writes a generated app's three build files, and the release just
    installed carries the generator, so the render comes after the sync and before the gate,
    where a missed render is red. An own app's recipe has no such step.
    """
    report = _offered(monkeypatch, _generated(_answers(tmp_path / "app", "v0.5.7")))
    steps = _numbered(report)
    assert [step.split(".")[0] for step in steps] == [str(n) for n in range(1, 9)]
    assert steps[5].startswith("6. uv run terp deployment render")
    assert report.index("copier update") < report.index("uv sync --refresh") < report.index(
        "uv run terp deployment render"
    ) < report.index("uv run terp --version")
    assert "a missed render is red under `terp verify --only generated`" in report
    assert steps[-1] == "8. uv run terp verify --profile full"
    own = _offered(monkeypatch, _answers(tmp_path / "own", "v0.5.7"))
    assert "terp deployment render" not in own
    assert _numbered(own)[-1] == "7. uv run terp verify --profile full"


def test_a_generated_app_that_pins_by_hand_renders_after_its_sync_too(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    bare = tmp_path / "bare"
    bare.mkdir()
    steps = _numbered(_offered(monkeypatch, _generated(bare)))
    assert steps[3].startswith("4. uv sync --refresh")
    assert steps[4].startswith("5. uv run terp deployment render")
    assert steps[-1] == "7. uv run terp verify --profile full"


def test_the_scaffolding_report_names_the_generator_s_files_for_a_generated_app(
    tmp_path: pathlib.Path,
) -> None:
    root = _answers(tmp_path / "app", "v0.5.7")
    own = "\n".join(version_mod._scaffold_lines(root, "0.6.1"))
    assert "framework\ngenerator's" not in own and "Dockerfile.prod" not in own
    report = "\n".join(version_mod._scaffold_lines(_generated(root), "0.6.1"))
    assert 'And deployment.json says "build": "generated"' in report
    for name in version_mod._GENERATOR_OWNED_FILES:
        assert f"  {name}" in report


def test_the_generator_s_files_are_the_generator_s_own_list() -> None:
    """Duplicated for the reason the scaffold list is: the report stays dependency-light."""
    from terp.arch.deployment.generator import OWNED_PATHS

    assert version_mod._GENERATOR_OWNED_FILES == OWNED_PATHS


@pytest.mark.parametrize("text", [None, "{ nope", "[]", '{"build": "own"}'])
def test_only_a_declaration_that_says_generated_is_read_as_generated(
    tmp_path: pathlib.Path, text: str | None
) -> None:
    if text is not None:
        (tmp_path / "deployment.json").write_text(text, encoding="utf-8")
    assert version_mod._is_generated(tmp_path) is False


def test_scaffolding_level_with_the_packages_says_so_and_stops(
    tmp_path: pathlib.Path,
) -> None:
    """Level is worth one line, not a recipe — an app that re-rendered wants confirmation,
    not instructions for work it already did."""
    lines = version_mod._scaffold_lines(_answers(tmp_path / "app", "v0.6.1"), "0.6.1")
    assert "level with the packages" in "\n".join(lines)
    assert "copier update" not in "\n".join(lines)


def test_a_non_release_template_ref_is_reported_without_a_comparison(
    tmp_path: pathlib.Path,
) -> None:
    """A commit sha carries no ordering, so claiming a gap would be an invention."""
    root = _answers(tmp_path / "app", "112a8c1c6918deadbeef")
    report = "\n".join(version_mod._scaffold_lines(root, "0.6.1"))
    assert "112a8c1c6918deadbeef" in report
    assert "behind" in report
    assert "copier update" not in report


def test_an_app_without_copier_answers_is_not_lectured(tmp_path: pathlib.Path) -> None:
    """An app that was never scaffolded from the template has no scaffolding to update,
    and a report about one would be noise in every run."""
    assert version_mod._scaffold_lines(tmp_path, "0.6.1") == []


def test_the_scaffolding_report_never_orders_a_downgrade(tmp_path: pathlib.Path) -> None:
    """Numeric comparison, because 0.10.0 sorts below 0.9.0 as text — the same trap
    ``_version_key`` exists for. Scaffolding *ahead* of the packages is not drift to fix."""
    lines = version_mod._scaffold_lines(_answers(tmp_path / "app", "v0.10.0"), "0.9.0")
    assert "level with the packages" in "\n".join(lines)


def test_uv_is_invoked_without_a_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fixed argv list, never a shell string: this runs in whatever directory
    the app lives in, and a shell would make that path an injection surface."""
    seen: dict[str, object] = {}

    class _Completed:
        returncode = 0
        stdout = "[]"
        stderr = ""

    def _fake_run(command, **kwargs):  # type: ignore[no-untyped-def]
        seen["command"] = command
        seen["kwargs"] = kwargs
        return _Completed()

    monkeypatch.setattr(version_mod.subprocess, "run", _fake_run)
    packages, error = version_mod._uv_outdated()
    assert (packages, error) == ([], None)
    assert isinstance(seen["command"], tuple)
    assert seen["kwargs"].get("shell") is None  # type: ignore[union-attr]
    assert seen["kwargs"].get("timeout")  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (FileNotFoundError(), "not on PATH"),
        (__import__("subprocess").TimeoutExpired(cmd="uv", timeout=1), "unreachable"),
    ],
)
def test_every_uv_failure_becomes_a_sentence(
    monkeypatch: pytest.MonkeyPatch, failure: Exception, expected: str
) -> None:
    def _raise(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise failure

    monkeypatch.setattr(version_mod.subprocess, "run", _raise)
    packages, error = version_mod._uv_outdated()
    assert packages is None
    assert error is not None and expected in error


def test_a_failing_or_garbled_uv_is_reported_not_guessed_at(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Failed:
        returncode = 2
        stdout = ""
        stderr = "error: no such index\n"

    class _Garbled:
        returncode = 0
        stdout = "not json at all"
        stderr = ""

    monkeypatch.setattr(version_mod.subprocess, "run", lambda *a, **k: _Failed())
    _, error = version_mod._uv_outdated()
    assert error is not None and "no such index" in error

    monkeypatch.setattr(version_mod.subprocess, "run", lambda *a, **k: _Garbled())
    _, error = version_mod._uv_outdated()
    assert error is not None and "could not be parsed" in error


def test_an_environment_without_terp_is_told_where_to_run_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_versions(monkeypatch, {})
    text = version_mod.render_upgrade_check()
    assert "nothing to upgrade" in text
    assert "uv run terp upgrade --check" in text


def test_the_cli_refuses_a_bare_upgrade_instead_of_bumping_anything() -> None:
    """`terp upgrade` reads like it will do the bump. It must say plainly that it
    will not, rather than silently printing a report — a lockstep bump spans two
    manifests and is a reviewed change, not a side effect of a command."""
    with pytest.raises(SystemExit) as excinfo:
        main(["upgrade"])
    assert "--check" in str(excinfo.value)
    assert "does not edit your manifests" in str(excinfo.value)


def test_the_cli_prints_the_check(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _fake_versions(monkeypatch, {"terp-core": "0.5.4"})
    _uv_says(monkeypatch, [])
    main(["upgrade", "--check"])
    assert "Up to date" in capsys.readouterr().out


def test_a_ref_the_template_no_longer_carries_routes_to_the_hand_pin_recipe(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """A recorded ``_commit`` was the whole provenance test, and it proves too little.

    It is a line scan for a key. It never asked whether the ref still resolves in the
    template the app was rendered from — and tags do get pruned, so an app can record
    ``v0.16.0`` against a template whose tags jump straight from ``v0.15.0`` to
    ``v0.19.0``. The recipe was then printed in full and died at its own step 3.

    The second-order harm is the reason this is worth a check rather than a caveat. The
    two recipes are deliberately mutually exclusive, so a false positive does not merely
    print one unrunnable step — it WITHHOLDS the hand-pin recipe, including the step that
    says to pin every npm manifest and not only the frontend's. Both halves are asserted:
    that the withheld step is now printed, and that the unrunnable one is not.
    """
    template = _template_carrying(tmp_path, "v0.15.0", "v0.19.0")
    app = _answers(tmp_path / "app", "v0.16.0", src_path=str(template))
    report = _offered(monkeypatch, app)

    assert "Pin every @terpjs/* package" in report
    assert "conformance/package.json" in report, "the withheld step is the whole point"
    assert "Pin every terp-* dependency" in report
    numbered = [line for line in report.splitlines() if re.match(r"\s+\d+\. ", line)]
    assert numbered and not [line for line in numbered if "copier" in line], numbered

    # And it says which obstacle it hit. "records no template answers file" would be a
    # lie here — the file is there and readable; it is the ref inside it that is gone.
    assert "v0.16.0" in report and str(template) in report
    assert "no longer carries" in report
    assert "records no template answers file" not in report


def test_an_app_that_is_not_a_git_checkout_routes_to_the_hand_pin_recipe(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """The second thing copier needs and the old check never asked about.

    ``copier update`` computes and applies a diff through git, so a tree with no
    repository cannot take one however good its answers file is. An app can end up here
    by being unpacked from an archive rather than cloned — the answers file rides along,
    the history does not.
    """
    app = _answers(tmp_path / "app", "v0.5.7", git=False)
    report = _offered(monkeypatch, app)

    assert "is not a git checkout" in report
    assert "Pin every terp-* dependency" in report
    numbered = [line for line in report.splitlines() if re.match(r"\s+\d+\. ", line)]
    assert not [line for line in numbered if "copier" in line], numbered


def test_a_template_that_cannot_be_checked_locally_keeps_the_re_render_recipe(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """The check is only allowed to RULE OUT a re-render, never to assume one is dead.

    A ``_src_path`` pointing at a remote is the normal case and the one that works, and
    whether it still carries the ref cannot be answered without the network. Treating
    "could not check" as "missing" would route every such app to hand-pinning on no
    evidence — trading the old false positive for a false negative and re-introducing the
    two needless installs from the other side.
    """
    app = _answers(
        tmp_path / "app", "v0.5.7", src_path="https://github.com/AITT-NL/terp-template.git"
    )
    report = _offered(monkeypatch, app)

    assert "copier update" in report
    assert "Pin every terp-* dependency" not in report


def test_a_ref_check_that_cannot_run_is_not_read_as_a_missing_ref(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """Same rule, forced through the failure path rather than the un-checkable one.

    git absent from PATH, a permission error, a repository too broken to answer: none of
    those are evidence that the ref is gone, so none of them may downgrade the recipe.
    """
    template = _template_carrying(tmp_path, "v0.5.7")
    app = _answers(tmp_path / "app", "v0.5.7", src_path=str(template))

    def _explode(*args: object, **kwargs: object) -> None:
        raise OSError("git is not on PATH")

    monkeypatch.setattr(version_mod.subprocess, "run", _explode)
    report = _offered(monkeypatch, app)

    assert "copier update" in report
    assert "Pin every terp-* dependency" not in report


def test_the_scaffolding_report_withholds_a_re_render_it_knows_is_blocked(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """The packages can be current and the scaffolding still behind — and that report
    offered ``copier update`` on its own, with no recipe above it to qualify it.

    For an app that cannot re-render, that bare offer is the whole bug in miniature: a
    command that reads as the way forward and is not. It is replaced by the reason rather
    than merely dropped, because a reader told the scaffolding is stale and given nothing
    at all will go looking for the command themselves.
    """
    template = _template_carrying(tmp_path, "v0.19.0")
    app = _answers(tmp_path / "app", "v0.16.0", src_path=str(template))
    _fake_versions(monkeypatch, {"terp-core": "0.22.0"})
    _uv_says(monkeypatch, [{"name": "terp-core", "version": "0.22.0"}])

    report = version_mod.render_upgrade_check(app)

    assert "Up to date" in report
    assert "Scaffolding: rendered from template v0.16.0" in report
    assert "copier update" not in report
    assert "A re-render is unavailable here" in report
    assert "no longer carries" in report


def test_the_recipes_count_terp_distributions_not_the_whole_lockstep_set(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """The count comes from ``installed_terp_versions()`` — Python distributions, and
    nothing else. Calling that total "packages" over a recipe whose own next steps pin
    ``@terpjs/*`` in two npm manifests describes a set the number does not cover, and the
    frontend packages are exactly the ones the hand-pin path has to edit by hand.
    """
    report = _offered(monkeypatch, _answers(tmp_path / "app", "v0.5.7"))
    assert "All 2 terp-* distributions can move to 0.6.0" in report
    assert "2 packages can move" not in report
    assert "@terpjs/* packages move with them" in report

def test_an_app_below_its_repository_root_is_still_a_git_checkout(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """Looking for a `.git` entry answers the ordinary app and mis-answers this one.

    An app vendored into a subdirectory of a larger repository has no `.git` of its own
    and `copier update` works there perfectly well. Blocking on the presence check alone
    would reproduce the very bug this command was fixed for — a confident wrong answer
    that withholds the recipe the reader actually needs — one level down.
    """
    repo = _template_carrying(tmp_path, "v0.5.7")  # any real repository will do
    app = _answers(
        repo / "app", "v0.5.7", src_path="https://example.invalid/t.git", git=False
    )
    report = _offered(monkeypatch, app)

    assert "is not a git checkout" not in report
    assert "copier update" in report
    assert "Pin every terp-* dependency" not in report


def test_a_template_directory_that_is_no_repository_is_not_a_pruned_tag(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """git answers "no such ref" and "that is not a repository" with different codes, and
    only the first is evidence.

    Collapsing them reports a local `_src_path` that is simply not a checkout as a ref the
    template "no longer carries" — naming the wrong obstacle with full confidence, which
    is precisely the failure mode this check was added to stop making. A question nobody
    answered leaves the recommendation alone.
    """
    plain = tmp_path / "plain-directory"
    plain.mkdir()
    app = _answers(tmp_path / "app", "v0.5.7", src_path=str(plain))
    report = _offered(monkeypatch, app)

    assert "no longer carries" not in report
    assert "copier update" in report
    assert "Pin every terp-* dependency" not in report


# --- the machine-readable half --------------------------------------------- #
def test_the_upgrade_answer_is_available_as_data(monkeypatch: pytest.MonkeyPatch) -> None:
    """`terp upgrade --check` was the one reporting command with no structured mode.

    Every other one has it — inspect control-plane/access/capabilities/schema,
    guide --list, check, verify — so any tool asking "is this app on a current platform?"
    had to answer it by reimplementing the question rather than by asking. The facts were
    already computed; they were spent on prose.
    """
    _fake_versions(monkeypatch, {"terp-core": "0.5.4", "terp-cap-auth": "0.5.4"})
    _uv_says(
        monkeypatch,
        [
            {"name": "terp-core", "version": "0.5.4", "latest_version": "0.6.0"},
            {"name": "terp-cap-auth", "version": "0.5.4", "latest_version": "0.6.0"},
        ],
    )
    document = json.loads(version_mod.render_upgrade_check(fmt="json"))
    assert document["current"] == "0.5.4"
    assert document["target"] == "0.6.0"
    assert document["covers_whole_set"] is True
    assert document["stragglers"] == {}
    assert document["installed"] == {"terp-cap-auth": "0.5.4", "terp-core": "0.5.4"}
    assert document["error"] is None


def test_being_level_is_distinguishable_from_being_behind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The distinction a version number cannot carry on its own.

    "Internally consistent at X" and "X, and two releases behind" are different answers,
    and a consumer comparing a pin against its own baked copy can only ever produce the
    first. `target: null` is the only honest way to say "nothing newer".
    """
    _fake_versions(monkeypatch, {"terp-core": "0.6.0"})
    _uv_says(monkeypatch, [])
    document = json.loads(version_mod.render_upgrade_check(fmt="json"))
    assert (document["current"], document["target"]) == ("0.6.0", None)
    assert document["covers_whole_set"] is True


def test_a_release_that_does_not_cover_the_set_says_so_in_the_data_too(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A straggler is a reason to WAIT, and a tool acting on this has to see it.

    Upgrading into a partial release produces exactly the mixed install
    `terp --version` warns about, so `covers_whole_set` is the field that decides.
    """
    _fake_versions(monkeypatch, {"terp-core": "0.5.4", "terp-cap-auth": "0.5.4"})
    _uv_says(
        monkeypatch,
        [
            {"name": "terp-core", "version": "0.5.4", "latest_version": "0.6.0"},
            {"name": "terp-cap-auth", "version": "0.5.4", "latest_version": "0.5.9"},
        ],
    )
    document = json.loads(version_mod.render_upgrade_check(fmt="json"))
    assert document["target"] == "0.6.0"
    assert document["covers_whole_set"] is False
    assert document["stragglers"] == {"terp-cap-auth": "0.5.9"}


def test_an_unreachable_index_is_an_error_field_not_a_guess(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A consumer must be able to tell "up to date" from "could not find out"."""
    _fake_versions(monkeypatch, {"terp-core": "0.5.4"})
    monkeypatch.setattr(version_mod, "_uv_outdated", lambda: (None, "uv is not on PATH."))
    document = json.loads(version_mod.render_upgrade_check(fmt="json"))
    assert document["error"] == "uv is not on PATH."
    assert document["target"] is None
    assert document["covers_whole_set"] is False, (
        "an unanswered question must never read as a satisfied one"
    )


def test_an_environment_without_terp_is_data_too(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_versions(monkeypatch, {})
    document = json.loads(version_mod.render_upgrade_check(fmt="json"))
    assert document["current"] is None and document["installed"] == {}
    assert "no terp-* distribution is installed" in document["error"]


def test_the_cli_dispatches_the_structured_mode(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _fake_versions(monkeypatch, {"terp-core": "0.6.0"})
    _uv_says(monkeypatch, [])
    main(["upgrade", "--check", "--format", "json"])
    assert json.loads(capsys.readouterr().out)["current"] == "0.6.0"


def test_the_recipe_hands_the_reader_a_command_that_is_already_narrowed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Step 1 holds both versions, so it should not make the reader supply one.

    Before this it printed a bare `terp guide changelog`, which returns the entire file
    — thousands of lines across dozens of releases, with no way to slice to the ones this
    reader has not seen. A document nobody reads is a channel that carries nothing.
    """
    _fake_versions(monkeypatch, {"terp-core": "0.5.4"})
    _uv_says(
        monkeypatch,
        [{"name": "terp-core", "version": "0.5.4", "latest_version": "0.6.0"}],
    )
    text = version_mod.render_upgrade_check()
    assert "terp guide changelog --since 0.5.4" in text


# --- where the re-render can run, and from which template -------------------


def _git_dir_unwritable(monkeypatch: pytest.MonkeyPatch, git_dir: pathlib.Path) -> None:
    """Answer "not writable" for *git_dir* alone: the suite may run as root, where a mode
    bit does not stop a write and only a read-only mount would."""
    from terp.cli import rerender

    real = rerender.os.access
    monkeypatch.setattr(
        rerender.os,
        "access",
        lambda path, mode, *a, **k: False
        if pathlib.Path(path) == git_dir and mode == os.W_OK
        else real(path, mode, *a, **k),
    )


def test_a_read_only_git_directory_sends_the_re_render_elsewhere_not_to_hand_pins(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """An agent's copy of a checkout can carry its git directory read-only, on purpose.

    `copier update` writes through it (it stashes, and commits the old render), so it
    cannot run there, and `git stash` fails without saying so. The app can still be
    re-rendered, only not by this process: the hand-pin recipe would move the packages and
    leave the scaffolding behind, which is the drift the re-render exists to close.
    """
    monkeypatch.delenv("TERP_TEMPLATE_VERSION", raising=False)
    app = _answers(tmp_path / "app", "v0.5.4")
    _git_dir_unwritable(monkeypatch, app / ".git")

    report = _offered(monkeypatch, app)

    assert "NOTE: this checkout's git directory" in report
    assert "read-only to this process" in report
    assert "in Terp Studio, ask the person to start Studio's upgrade" in report
    assert "Do not pin the packages by hand" in report
    # The re-render recipe, and not the hand-pin one.
    assert "copier update" in report
    assert "Pin every terp-* dependency" not in report
    # The note comes before the steps it qualifies.
    assert report.index("NOTE:") < report.index("copier update")


def test_a_git_pointer_file_is_followed_to_the_directory_it_names(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    # A worktree or a submodule has a `.git` FILE naming its git directory, and that
    # directory is the one copier writes through.
    from terp.cli.rerender import git_dir_read_only

    app = _answers(tmp_path / "app", "v0.5.4", git=False)
    real_git_dir = tmp_path / "elsewhere" / "worktrees" / "app"
    real_git_dir.mkdir(parents=True)
    (app / ".git").write_text(f"gitdir: {real_git_dir}\n", encoding="utf-8")
    assert git_dir_read_only(app) is None

    _git_dir_unwritable(monkeypatch, real_git_dir)
    assert git_dir_read_only(app) == real_git_dir

    # A relative pointer is read from the checkout.
    (app / ".git").write_text("gitdir: ../elsewhere/worktrees/app\n", encoding="utf-8")
    _git_dir_unwritable(monkeypatch, app / "../elsewhere/worktrees/app")
    assert git_dir_read_only(app) == app / "../elsewhere/worktrees/app"


def test_what_is_not_certainly_a_read_only_git_directory_claims_nothing(
    tmp_path: pathlib.Path,
) -> None:
    from terp.cli.rerender import git_dir_read_only

    app = tmp_path / "app"
    app.mkdir()
    assert git_dir_read_only(app) is None  # no .git at all
    (app / ".git").write_text("not a pointer\n", encoding="utf-8")
    assert git_dir_read_only(app) is None
    (app / ".git").write_bytes(b"\xff\xfe")
    assert git_dir_read_only(app) is None
    (app / ".git").write_text("gitdir: /nowhere/at/all\n", encoding="utf-8")
    assert git_dir_read_only(app) is None
    (app / ".git").unlink()
    (app / ".git").mkdir()
    assert git_dir_read_only(app) is None  # writable


def test_the_recipe_stops_at_the_template_the_environment_re_renders_from(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """The index publishes 0.6.0, and the environment's template is 0.5.9.

    Recommending the index's release moved the packages to 0.6.0 while the re-render could
    deliver only 0.5.9's scaffolding, and nothing reported the pair afterwards. An
    environment that re-renders from a template of its own says which release it is at.
    """
    monkeypatch.setenv("TERP_TEMPLATE_VERSION", "v0.5.9")
    app = _answers(tmp_path / "app", "v0.5.4")

    report = _offered(monkeypatch, app)

    assert "Terp 0.6.0 is available" in report
    assert "re-renders from is 0.5.9 (TERP_TEMPLATE_VERSION)" in report
    assert "packages on 0.6.0 and the scaffolding on 0.5.9" in report
    assert "the recipe below goes as far as 0.5.9" in report
    assert "can move to 0.5.9 together" in report
    assert "terp-cli==0.5.9 terp guide changelog" in report
    assert "can move to 0.6.0" not in report

    status = version_mod.upgrade_status(app)
    # The index's answer is kept, and the environment's qualifies it.
    assert status.target == "0.6.0"
    assert status.as_dict()["template_ceiling"] == "0.5.9"
    assert status.as_dict()["rerender_elsewhere"] is None


def test_an_app_already_on_the_environment_s_template_gets_no_recipe(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    monkeypatch.setenv("TERP_TEMPLATE_VERSION", "0.5.4")
    report = _offered(monkeypatch, _answers(tmp_path / "app", "v0.5.4"))

    assert "re-renders from is 0.5.4" in report
    assert "Update the environment's\ntemplate first" in report
    assert "copier update" not in report
    assert "Pin every terp-* dependency" not in report


def test_a_ceiling_at_or_above_the_release_or_unreadable_changes_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    app = _answers(tmp_path / "app", "v0.5.4")
    for ceiling in ("0.6.0", "0.7.1", "latest", ""):
        monkeypatch.setenv("TERP_TEMPLATE_VERSION", ceiling)
        report = _offered(monkeypatch, app)
        assert "can move to 0.6.0 together" in report, ceiling
        assert "TERP_TEMPLATE_VERSION" not in report, ceiling
    from terp.cli.rerender import template_ceiling

    assert template_ceiling({"TERP_TEMPLATE_VERSION": " v0.44.0 "}) == "0.44.0"
    assert template_ceiling({"TERP_TEMPLATE_VERSION": "0.44.0-rc1"}) is None
    assert template_ceiling({"TERP_TEMPLATE_VERSION": "0.6"}) is None  # compares below 0.6.0
    assert template_ceiling({}) is None


def test_an_app_that_cannot_re_render_gets_its_hand_pin_recipe_whatever_the_template(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    # The ceiling bounds a re-render; an app with no answers file pins by hand, and the
    # template it never renders from bounds nothing it does.
    monkeypatch.setenv("TERP_TEMPLATE_VERSION", "0.5.4")
    app = tmp_path / "app"
    app.mkdir()
    report = _offered(monkeypatch, app)
    assert "Pin every terp-* dependency to ==0.6.0" in report
    assert "TERP_TEMPLATE_VERSION" not in report


def test_an_up_to_date_app_is_told_where_its_re_render_can_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    # The packages are current and the scaffolding is behind: the closing offer is where an
    # app lands after pinning by hand, so it carries the read-only note too.
    monkeypatch.delenv("TERP_TEMPLATE_VERSION", raising=False)
    app = _answers(tmp_path / "app", "v0.5.4")
    _git_dir_unwritable(monkeypatch, app / ".git")
    _fake_versions(monkeypatch, {"terp-core": "0.6.0", "terp-cap-auth": "0.6.0"})
    _uv_says(monkeypatch, [])

    report = version_mod.render_upgrade_check(app)

    assert "Up to date" in report
    assert "copier update" in report
    assert report.index("copier update") < report.index("NOTE: this checkout's git directory")


def test_an_up_to_date_app_ahead_of_the_environment_s_template_is_not_offered_its_pins(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    # Packages on 0.6.0, the environment's template at 0.5.9: a re-render from it would write
    # 0.5.9's pins, so the offer says to update the environment's template first.
    monkeypatch.setenv("TERP_TEMPLATE_VERSION", "0.5.9")
    app = _answers(tmp_path / "app", "v0.5.4")
    _fake_versions(monkeypatch, {"terp-core": "0.6.0", "terp-cap-auth": "0.6.0"})
    _uv_says(monkeypatch, [])

    report = version_mod.render_upgrade_check(app)

    assert "would write the pins of template 0.5.9" in report
    assert "update the environment's template first" in report
    assert "Re-render:  copier update" not in report

