"""``terp guide`` — the deterministic, agent-readable authoring guide surface.

An agent in a consumer repo can run ``terp guide`` (no third-party reading needed),
learn the canonical module shape + the golden rules the architecture gate enforces,
then ``terp guide <topic>`` for a copy-pasteable recipe.
"""

from __future__ import annotations

import json
import pathlib
import re
import runpy
import subprocess
import sys
import textwrap

import pytest
from pydantic import ValidationError

from terp.core import RateLimit
from terp.core._request_rate import _RateLimits
from terp.core.app import _rate_limit_override_map

# terp-cli is not pip-installed in the dev venv; inject its src (as test_cli_inspect does).
_CLI_SRC = pathlib.Path(__file__).resolve().parents[2] / "packages" / "backend" / "cli" / "src"
sys.path.insert(0, str(_CLI_SRC))

from terp.cli import guide, guide_choices, guide_topics, main  # import after sys.path setup

# Derived from the live CLI registry — not hand-duplicated — so a new topic is covered
# automatically (and the rules topic is generated; see test_docs_parity.py).
_TOPICS = guide_topics()

#: The topics whose text is WRITTEN here, as opposed to generated from another artifact.
#:
#: `changelog` prints the shipped release notes, `rules` prints the live rule registry and
#: `api` prints the installed objects' signatures and docstrings.
#: A release note legitimately counts things — it records one moment, and "ships five themes"
#: was true of the release it describes and stays true of it forever. The rule against a
#: rotting count is about standing prose, so it is applied to standing prose.
_AUTHORED_TOPICS = tuple(topic for topic in _TOPICS if topic not in {"api", "changelog", "rules"})


def test_overview_lists_the_shape_and_golden_rules() -> None:
    text = guide()
    assert "Canonical module shape" in text
    assert "Golden rules" in text
    assert "business_filters" in text
    # The overview advertises every available topic.
    for topic in _TOPICS:
        assert topic in text


@pytest.mark.parametrize("topic", _TOPICS)
def test_each_topic_returns_a_nonempty_recipe(topic: str) -> None:
    assert guide(topic).strip()


def test_migrations_topic_carries_the_autogenerate_recipe() -> None:
    """The wall an author hits twice must be answered once, in the guide.

    ``terp migrate make`` on a fresh checkout fails on the in-memory default, then
    on "not at head". Both errors now print the fix, but an author who reads the
    guide first should never meet either.
    """
    text = guide("migrations")
    assert "sqlite:///./.migrate-scratch.db" in text
    assert "terp migrate upgrade" in text
    assert "$env:DATABASE_URL" in text  # the Windows spelling is not left as an exercise


def test_service_topic_shows_how_a_validator_reaches_another_module_s_fact() -> None:
    """Purity has a cost; the guide prices it instead of leaving it to be rediscovered.

    A validator that needs a published vocabulary from a sibling table is the
    common case. Without the pattern written down, the tempting answer is to hand
    the validator a session — which puts a read outside the chokepoint and makes it
    untestable without a database.
    """
    text = guide("service")
    assert "another module" in text.lower()
    assert "ModuleSpec(requires=...)" in text


@pytest.mark.parametrize("rule", sorted(set(guide_choices()) - set(_TOPICS)))
def test_each_rule_returns_an_exact_nonempty_recipe(rule: str) -> None:
    text = guide(rule)
    assert text.startswith(f"Rule: {rule}\n")
    assert "Related authoring pattern" in text


def test_recipes_carry_their_key_markers() -> None:
    assert "BaseService" in guide("service")
    assert "Permission" in guide("policy")
    assert "TenantScopedMixin" in guide("tenancy")
    assert "terp migrate" in guide("migrations")
    assert "OwnedMixin" in guide("ownership")
    # The frontend recipes teach the boundary-lint-compliant surface.
    assert "DataView" in guide("frontend")
    assert "useTerpClient" in guide("frontend")
    assert "InMemoryDataViewRepository" in guide("dataview")
    assert "ConfirmDialog" in guide("forms")
    # The rules topic is generated from the live terp-arch registry.
    assert "no_manual_ownership_checks" in guide("rules")


def test_changelog_topic_reports_the_release_notes_and_the_current_version() -> None:
    """An app cannot judge an upgrade it cannot read about.

    Before this, the only pointer the platform gave an app was the template's
    "see the platform CHANGELOG" — a dead reference to a document that shipped
    nowhere. The notes are now answered in the app's own checkout, headed by the
    version that checkout is actually on.

    The header must also say where the notes *end*: the shipped copy cannot
    describe a release newer than itself, and a reader weighing an upgrade who
    is not told that reads 0.5.x notes as if they covered 0.6.0 — or goes
    hunting for the repository. The escape hatch (an ephemeral CLI at the
    target version) is printed right there.
    """
    text = guide("changelog")
    assert "Terp release notes" in text
    assert "in lockstep" in text
    assert "Changelog" in text
    assert "These notes end at" in text
    assert "uvx --from terp-cli==<version> terp guide changelog" in text


def test_the_changelog_can_be_sliced_to_what_the_reader_has_not_seen() -> None:
    """The whole file is a channel that carries nothing.

    The notes are thousands of lines across dozens of releases, and the topic returned
    all of them with no version argument at all — so the tool whose job is "read this
    before you upgrade" handed back a document nobody reads. `--since` renders only what
    is newer than the version the reader is on.
    """
    from terp.cli import _changelog_sections, _read_release_notes

    import terp.core

    text = _read_release_notes(
        pathlib.Path(terp.core.__file__).parent, _CLI_SRC / "terp" / "cli"
    )
    assert text is not None
    releases = [release for release, _ in _changelog_sections(text)]
    assert len(releases) > 2, "this test needs a few releases to slice between"

    sliced = guide("changelog", since=releases[2])
    assert f"## {releases[0]}" in sliced and f"## {releases[1]}" in sliced
    assert f"## {releases[2]}" not in sliced, "the reader's own version is not news"
    assert f"## {releases[3]}" not in sliced
    assert "2 release(s) after" in sliced


def test_the_slice_leads_with_what_cannot_be_missed() -> None:
    """Ordering, not filtering.

    A reader running this is deciding whether to upgrade. The two subsections that
    answer "am I exposed right now" and "will this refuse the posture I hold" must not
    sit below a long Added block — those are the two kinds of release where the cost of
    not reading the notes is unbounded, and they were the two the channel could not mark.
    """
    from terp.cli import _lead_with_what_cannot_be_missed

    body = (
        "\n\n### Added\n\n- a thing\n\n### Security\n\n- a hole\n\n"
        "### Fixed\n\n- a bug\n\n### Upgrade notes\n\n- a refusal\n"
    )
    led = _lead_with_what_cannot_be_missed(body)
    order = [
        line for line in led.splitlines() if line.startswith("### ")
    ]
    assert order == ["### Security", "### Upgrade notes", "### Added", "### Fixed"]
    for heading in ("Added", "Fixed", "Security", "Upgrade notes"):
        assert f"### {heading}" in led, "everything the release said is still here"


def test_a_section_with_no_load_bearing_subsection_is_left_alone() -> None:
    from terp.cli import _lead_with_what_cannot_be_missed

    body = "\n\n### Added\n\n- a thing\n\n### Fixed\n\n- a bug\n"
    assert _lead_with_what_cannot_be_missed(body) == body


def test_a_section_with_no_subsections_at_all_is_left_alone() -> None:
    from terp.cli import _lead_with_what_cannot_be_missed

    body = "\n\nJust prose, no subsections.\n"
    assert _lead_with_what_cannot_be_missed(body) == body


def test_asking_for_a_version_these_notes_do_not_have_says_so() -> None:
    """Silently rendering everything would be the worst answer: the reader asked for a
    slice precisely because they do not want the whole file."""
    with pytest.raises(SystemExit, match="no release '9.9.9'"):
        guide("changelog", since="9.9.9")


def test_asking_from_the_newest_release_says_there_is_nothing_newer() -> None:
    from terp.cli import _changelog_sections, _read_release_notes

    import terp.core

    text = _read_release_notes(
        pathlib.Path(terp.core.__file__).parent, _CLI_SRC / "terp" / "cli"
    )
    assert text is not None
    newest = _changelog_sections(text)[0][0]
    answer = guide("changelog", since=newest)
    assert "Nothing in these notes is newer" in answer
    assert "uvx --from terp-cli==" in answer, (
        "and it says where a newer release's notes live, since they ship with it"
    )


def test_since_is_refused_on_a_topic_that_has_no_history() -> None:
    """Accepting and ignoring a flag is worse than refusing it: the reader believes
    they narrowed something."""
    with pytest.raises(SystemExit, match="--since applies to the changelog topic only"):
        main(["guide", "module", "--since", "0.1.0"])


def test_the_shipped_release_notes_match_the_repository_changelog() -> None:
    """The notes ship as a checked-in copy inside terp-core, because a
    force-include reaching outside the package cannot survive the sdist round-trip
    the PyPI wheel is built from (see test_prod_profile). A copy can drift, so it
    is held to its source here — the objection to a mirror is answerable with a
    test; the objection to the force-include was not answerable at all.

    Refresh with: Copy-Item CHANGELOG.md packages/backend/core/src/terp/core/
    """
    root = pathlib.Path(__file__).resolve().parents[2]
    shipped = root / "packages" / "backend" / "core" / "src" / "terp" / "core" / "CHANGELOG.md"
    assert shipped.is_file(), (
        "terp-core must ship the release notes — `terp guide changelog` is the "
        "only way an installed app can read what changed"
    )
    assert shipped.read_text(encoding="utf-8") == (root / "CHANGELOG.md").read_text(
        encoding="utf-8"
    ), (
        "the release notes shipped in terp-core have drifted from CHANGELOG.md — "
        "copy the root file over packages/backend/core/src/terp/core/CHANGELOG.md"
    )


def test_the_shipped_copy_wins_over_the_checkout_walk(tmp_path: pathlib.Path) -> None:
    """The wheel copy is the delivery path for every consumer; the upward walk is
    only a convenience for the platform's own checkout. If the walk could win, a
    developer would be reading notes the installed platform does not carry."""
    from terp.cli import _read_release_notes

    shipped = tmp_path / "shipped"
    shipped.mkdir()
    (shipped / "CHANGELOG.md").write_text("from the wheel", encoding="utf-8")
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    (checkout / "CHANGELOG.md").write_text("from the checkout", encoding="utf-8")

    assert _read_release_notes(shipped, checkout) == "from the wheel"
    empty = tmp_path / "no-wheel-copy"
    empty.mkdir()
    assert _read_release_notes(empty, checkout) == "from the checkout"


def test_absent_release_notes_say_so_instead_of_failing(tmp_path: pathlib.Path) -> None:
    from terp.cli import _read_release_notes

    assert _read_release_notes(tmp_path, tmp_path) is None


def test_a_partial_install_without_notes_names_the_cause(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The guide must degrade to an explanation, never to a traceback — an
    editable or partial install is exactly when someone is already debugging."""
    import terp.cli

    monkeypatch.setattr(terp.cli, "_read_release_notes", lambda *_: None)
    text = guide("changelog")
    assert "not available" in text
    assert "terp-core wheel" in text


def test_the_release_notes_travel_inside_the_wheel() -> None:
    """The fallback for the platform's own checkout must not become the delivery
    mechanism: an installed app has no repository to walk up into, so terp-core
    force-includes the notes. Pinned here because losing that line would leave
    the topic silently working for us and broken for every consumer."""
    pyproject = (
        pathlib.Path(__file__).resolve().parents[2]
        / "packages"
        / "backend"
        / "core"
        / "pyproject.toml"
    ).read_text(encoding="utf-8")
    assert "force-include" in pyproject
    assert "terp/core/CHANGELOG.md" in pyproject


def test_outbound_http_rule_guide_is_truthful_and_preserves_the_feature() -> None:
    text = guide("no_raw_outbound_http")
    assert "SSRF protection, allowlists, egress auditing, and timeout" in text
    # Each outbound shape is sent to the capability that exists for it, and the one
    # shape with no compliant path is named as such rather than implied to exist.
    assert "terp-cap-egress" in text
    assert "terp-cap-mail" in text
    assert "never smtplib" in text
    assert "no sanctioned path to an ARBITRARY host" in text
    assert "returning static/local data" in text
    assert "stop and report the missing capability" in text
    assert "Do not create an app-local helper package" in text
    assert "terp-cap-webhooks" in text
    assert "no_raw_outbound_http" in guide_choices()


def test_escape_hatch_budget_guide_names_who_approves_the_line_and_where() -> None:
    """The budget finding's own `fix` is `terp guide escape_hatch_budget`. It must say what
    each finding means and that the line is a person's decision, with the route in Terp
    Studio, instead of only the rule's name and the generic "do not add an opt-out"."""
    text = guide("escape_hatch_budget")
    head = " ".join(text.split("Related authoring pattern")[0].split())  # wrapping aside
    # The rule itself, from the standalone check's docstring rather than its bare name.
    assert "must match the checked-in budget" in head
    assert "is not in the budget" in head and "rose to N (budget M)" in head
    assert "unbudgeted marker '<marker>' used N time(s)" in head  # the frontend's wording
    assert "is a proposal: a person approves it, never its author" in head
    # The check alone keeps no history, so the guide never promises it stays red.
    assert "passes once the line matches, whoever wrote it" in head
    assert "stays red until that person" not in head
    assert "In Terp Studio, the project's owner, under Controles" in head
    assert "writes the line once the owner approves" in head
    assert "Studio's own check stays red until the owner has approved that count" in head
    assert "Elsewhere, the reviewer of the change approves the line in the diff" in head
    assert "dropped to N (budget M)" in head and "needs no approval" in head
    assert "terp guide secrets" in head
    assert "do not add an opt-out merely to turn it green" not in head


def test_secrets_guide_shows_the_decrypt_marker_and_who_budgets_it() -> None:
    text = " ".join(guide("secrets").split())  # wrapping aside
    assert "# arch-allow-no-adhoc-config-decrypt: the one registered decrypt site" in text
    assert "is a person's to approve, never its author's" in text
    assert "elsewhere the reviewer of the change (`terp guide escape_hatch_budget`)" in text
    assert "stays red" not in text.split("ROTATING")[0]


def test_the_decrypt_rule_guide_sends_its_reader_to_the_secrets_recipe() -> None:
    """The rule's own `fix` is `terp guide no_adhoc_config_decrypt`; its topic is the broad
    capability guide, so the rule names the recipe that prescribes its one marker."""
    head = " ".join(guide("no_adhoc_config_decrypt").split("Related authoring pattern")[0].split())
    assert "@register_decrypt_call_site" in head and "`terp guide secrets`" in head
    assert "# arch-allow-no-adhoc-config-decrypt: <reason>" in head
    assert "It is the only marker this rule takes" in head
    assert "terp guide escape_hatch_budget" in head


def test_jobs_guide_refuses_to_trade_ownership_for_scheduled_maintenance() -> None:
    text = guide("jobs")
    assert "CANNOT update or delete a user's OwnedMixin row" in text
    assert "Predicates can narrow authority but never grant" in text
    assert "Cross-owner maintenance requires a reviewed maintenance-authority" in text
    assert "remove OwnedMixin or author a destructive owner-column migration" in text


def test_cli_guide_prints_overview(capsys: pytest.CaptureFixture[str]) -> None:
    main(["guide"])
    out = capsys.readouterr().out
    assert "authoring guide" in out
    assert "Golden rules" in out


def test_cli_guide_topic_prints_recipe(capsys: pytest.CaptureFixture[str]) -> None:
    main(["guide", "service"])
    out = capsys.readouterr().out
    assert "BaseService" in out
    assert "business_filters" in out


def test_cli_guide_rule_prints_exact_remediation(
    capsys: pytest.CaptureFixture[str],
) -> None:
    main(["guide", "no_raw_outbound_http"])
    out = capsys.readouterr().out
    assert "Compliant decision path for outbound HTTP" in out
    assert "missing capability" in out


def test_cli_guide_refuses_an_unknown_topic_or_rule() -> None:
    # Validated on dispatch (not argparse choices), so the rule registry stays
    # off the common CLI path — and the refusal names both discovery commands.
    with pytest.raises(SystemExit, match=r"unknown topic or rule 'made_up'") as excinfo:
        main(["guide", "made_up"])
    assert "terp guide rules" in str(excinfo.value)


def test_cli_migrate_delegates_to_the_runner(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # `terp migrate` forwards to terp.migrations; caps-only status on a fresh DB lists
    # each installed capability's history (no --app-root -> app modules are skipped).
    main(["migrate", "status", "--database-url", f"sqlite:///{tmp_path / 'cli.db'}"])
    assert "audit" in capsys.readouterr().out


# --------------------------------------------------------------------------- #
# Appearance: the one thing the guide said nothing about, and the counts that rot.
# --------------------------------------------------------------------------- #

_REACT_CORE = pathlib.Path(__file__).resolve().parents[2] / "packages" / "frontend" / "react-core"

#: A spelled-out or numeric count immediately in front of a set that grows.
#:
#: "five palettes" was true when it was written and false one release later, in five
#: files at once. The list of names is the useful content and it is checked positively
#: below; the number in front of it is only a second copy of `len(THEMES)` with no way
#: to notice when it stops matching.
_COUNTED_SET = re.compile(
    # "one" is left out: in English "restyling one palette to imitate another" is an
    # indefinite article, not a tally, and a set of one is not the thing that grows.
    r"\b(?:two|three|four|five|six|seven|eight|nine|ten|\d+)\s+"
    r"(?:\w+\s+)?(?:palettes?|themes)\b",
    re.IGNORECASE,
)


def _shipped_palettes() -> list[str]:
    """Every palette react-core ships, read from its own source, minus ``system``."""
    source = (_REACT_CORE / "src" / "themes.ts").read_text(encoding="utf-8")
    block = re.search(r"THEMES:\s*readonly Theme\[\]\s*=\s*\[(.*?)\]", source, re.DOTALL)
    assert block, "could not locate THEMES in react-core/src/themes.ts"
    names = re.findall(r'"([a-z]+)"', block.group(1))
    assert len(names) > 2, f"THEMES parsed to {names} — the regex stopped matching"
    return [name for name in names if name != "system"]


def test_a_theming_topic_exists_at_all() -> None:
    """The CLI is a Terp app's always-available documentation, and it was silent here.

    The framework ships a token contract, several palettes, a theme provider, a
    declared `defaultTheme` and a declared brand mark — and `terp guide` mentioned
    none of it. "How do I change how my app looks?" is among the first questions
    anyone asks, and the only place that answered it was a separate product.
    """
    assert "theming" in guide_topics()
    text = guide("theming")
    assert "theme.css" in text, "the topic must name the file to edit"
    assert "defaultTheme" in text, "the topic must name how an app ships on a palette"
    assert "shell.brand" in text or '"brand"' in text, "the topic must cover the brand mark"


def test_the_theming_topic_says_the_backgrounds_move_as_a_set() -> None:
    """A token in theme.css does not recompute another, and --color-bg-subtle is the midpoint
    of canvas and surface only in the palettes that ship. An app that moves either one without
    it keeps containers in a tone between two rungs it no longer has, so the recipe has to say
    so where an app author looks. Mutation: drop the paragraph, and this fails."""
    text = guide("theming")
    for token in ("--color-bg-canvas", "--color-bg-subtle", "--color-bg-surface"):
        assert token in text, f"terp guide theming must name {token} with its neighbours"


def test_the_design_topic_teaches_the_brief_before_the_first_screen() -> None:
    """ADR 0224: a frontend starts from a design brief, and this topic is its recipe.

    An agent reaches it from the app's AGENTS.md, so the parts it has to act on are held
    here: where the brief lives and the line that says it is not written yet, its five
    sections (Voice joined them in ADR 0240), an archetype for every job (read from the layout contract, so the table cannot
    lose a row or stay a release behind), what an app that already has screens does instead
    of offering fresh directions, the theming and layouts topics it leans on, and that the
    review against the brief is advice rather than a gate. Mutation: drop any of those from
    the topic, and this fails."""
    from tests.architecture.test_layout_archetypes import _shipped_archetypes

    text = guide("design")
    assert "frontend/DESIGN.md" in text, "the topic must say where the brief lives"
    assert "Status: not written yet" in text, "the topic must name the line a new brief carries"
    for section in ("Who uses it", "Screens", "Direction", "Voice", "Not this"):
        assert section in text, f"terp guide design must name the brief's {section!r} section"
    # "Voice" alone is also in the line about an older brief, so its row is held by its words.
    assert "Voice how the app speaks to its people" in " ".join(text.split()), (
        "the brief's table must say what the Voice section holds"
    )
    missing = sorted(name for name in _shipped_archetypes() if name not in text)
    assert not missing, f"terp guide design must say which job each archetype serves; it omits {missing}"
    flat = " ".join(text.split())
    assert "An app that already has screens of its own (the template's start page at / does not count)" in flat, (
        "the topic must say what an app with screens does, and that the template's start page is not one"
    )
    assert "Replace the status line" in flat, "the topic must say how a written brief stops reading as unwritten"
    assert "If the person already chose a direction" in flat, (
        "the topic must say a direction chosen when the app was created is recorded, not offered again"
    )
    for topic in ("terp guide theming", "terp guide layouts"):
        assert topic in text, f"terp guide design must point at {topic}"
    assert "advice, not a gate" in text, "the review must say it is advice, not a control"


def test_the_design_topic_teaches_the_voice_and_names_the_habits_to_leave_out() -> None:
    """ADR 0240: the words are part of the design, and the defaults every agent reaches for
    are named where it reads the recipe.

    The brief's Voice section is only useful if the topic says what it governs: headings in
    the words of the work, buttons that say what pressing them does, empty and failed states
    that say what to do, labels written in sentence case. The habits are a list because an
    agent cannot avoid what nobody named, and each is held by the words an agent would look
    for. The review checks both, and the brief is prose that never copies the tokens' values,
    which live in every sheet that sets them. A brief written before Voice existed gains it when
    it next changes, or an older app's agent is never told to write it. None of it is a gate,
    and the topic says so. The Card habit names the boxed variant: a plain Card is how a
    section owns its heading, and an agent told to drop every Card inside a surface would
    leave a bare heading the layout contract refuses. Mutation: drop the words paragraph, any
    habit, the review's line, the line against a copied token block, a sheet it names, or the
    line about an older brief, and this fails."""
    flat = " ".join(guide("design").split())
    for words in (
        "THE WORDS ARE PART OF THE DESIGN",
        "a heading says what the screen holds",
        "a button says what pressing it does",
        "Labels and column headings are written in sentence case",
        "where the framework shows a label in capitals, its stylesheet does that",
    ):
        assert words in flat, f"terp guide design must teach the voice: it lost {words!r}"
    for habit in (
        "a small label set above a heading, or a Badge that is not a status",
        "numbers before headings (01, 02) where the sections are not steps in an order",
        "a second, quieter button beside every primary action",
        "a welcome banner or a hero above the work on a screen people use daily",
        "a boxed Card inside a boxed Card, or a boxed Card around every group (a titled "
        'section that needs no frame is a Card with variant="plain")',
        "decoration that looks like state",
    ):
        assert habit in flat, f"terp guide design must name the habit {habit!r}"
    assert "No check refuses them, so look for them yourself" in flat, (
        "the habits are advice, and the topic must not let them read as a control"
    )
    assert "the words speak in the brief's voice, and none of the habits above shows" in flat, (
        "the review against the brief must check the voice and the habits"
    )
    assert "never copies their values: a YAML or JSON token block in DESIGN.md" in flat, (
        "the topic must say the brief names tokens and never holds a copy of them"
    )
    for sheet in ("tokens.css", "house-style.css", "theme.css", "layout-contract.json"):
        assert sheet in flat.split("never copies their values")[1].split("If the person")[0], (
            f"the line against a copied token block must name {sheet} among what sets the look"
        )
    assert "A brief written before it had a Voice section gains one the next time the brief changes" in flat, (
        "an older app's brief is never re-seeded, so the topic must tell its agent to add Voice"
    )


def test_the_theming_topic_says_the_token_sheets_hold_tokens_and_names_the_escape() -> None:
    """ADR 0225: theme.css and house-style.css are read as token sheets. An author who meets the
    refusal needs the guide to say what the sheets are for and where a rule no token can express
    goes, or the refusal reads as a dead end and the marker as a secret. Mutation: drop either
    sentence from the topic, and this fails."""
    text = " ".join(guide("theming").split())
    assert "DECLARE TOKENS AND NOTHING ELSE" in text, "the guide must say what the two sheets hold"
    assert "// terp-allow-no-style-imports: <reason>" in text, "the guide must name the counted escape"


_GUIDE_COLOUR_EXAMPLES = (
    _CLI_SRC.parents[3]
    / "packages/frontend/eslint-boundaries/corpus/frontend/token-contrast/compliant-04/src/theme.css"
)


def _colour_examples(topic: str) -> str:
    """The topic's indented CSS examples that set a colour, as one sheet, in the order shown."""
    blocks: list[list[str]] = [[]]
    for line in topic.splitlines():
        if line.startswith("      ") and line.strip():
            blocks[-1].append(line[6:])
        elif blocks[-1]:
            blocks.append([])
    return "".join(f"{line}\n" for block in blocks if any("--color-" in line for line in block) for line in block)


def test_the_theming_topic_says_the_lint_measures_the_colours_and_shows_ones_that_pass() -> None:
    """ADR 0239: the boundary lint measures every colour the two sheets set, in every palette. The
    guide is where an author meets the refusal's cause, so it says what is measured, what cannot
    be, and the counted escape. Its colour examples are what an agent copies. They once showed a
    dark palette's brand colour that leaves the primary button's white label at 2.54:1, then only
    palettes' selectors, which paint nothing where a generated app opens: on "system", with no
    data-theme on <html>. So they are held, exactly, to the boundary lint's corpus case
    compliant-04, which the lint measures against the real palettes and tokenContrast.test.js
    holds to paint where an app opens. Mutation: drop the paragraph, the escape, the :root or the
    "system" sentence, or change an example, and this fails."""
    topic = guide("theming")
    text = " ".join(topic.split())
    assert "THE BOUNDARY LINT MEASURES YOUR COLOURS (ADR 0239)" in text, "the guide must say the lint measures"
    assert "A value the lint cannot measure is refused too" in text, "the guide must say what cannot be measured"
    assert "// terp-allow-token-contrast: <reason>" in text, "the guide must name the counted escape"
    assert "A colour there is the high-contrast palette's too, so it must reach that palette's 7:1" in text, (
        "the guide must say what a colour under :root has to reach"
    )
    assert '"system" is also where an app opens until someone picks' in text, (
        "the guide must say where an app opens, which is where its examples have to paint"
    )
    corpus = _GUIDE_COLOUR_EXAMPLES.read_text(encoding="utf-8")
    assert _colour_examples(topic) == corpus, (
        "terp guide theming's colour examples and the corpus case the lint measures them in "
        f"({_GUIDE_COLOUR_EXAMPLES.relative_to(_CLI_SRC.parents[3])}) have drifted apart: change both"
    )


def test_the_theming_topic_names_the_type_and_shape_roles() -> None:
    """ADR 0223's roles are only a capability if the copy an agent reads says they exist.

    The token manifest lists them, but nothing tells an author that a heading face or a
    control's corner is a role rather than a step, and the guide is where an agent looks
    when asked to make an app look like its organisation. The font recipe is held too: the
    policy refuses a font from another origin, so the one route that works has to be the one
    written down. Mutation: drop the paragraph, and this fails."""
    text = guide("theming")
    for token in (
        "--font-family-heading",
        "--font-weight-heading",
        "--radius-control",
        "--radius-container",
        "--page-title-size",
        "--page-section-gap",
    ):
        assert token in text, f"terp guide theming must name the role {token}"
    assert "frontend/public/fonts/" in text, "the guide must say where an app's own face lives"
    assert "font-src 'self'" in text, "the guide must say why a font service's URL is refused"


def test_the_theming_topic_names_every_palette_that_ships() -> None:
    """Asserted against THEMES, so a new palette is a failing test rather than a
    recipe that quietly stops listing it."""
    text = guide("theming")
    missing = [name for name in _shipped_palettes() if name not in text]
    assert not missing, f"terp guide theming does not name {missing}"


def test_the_testing_topic_says_a_test_that_writes_files_makes_its_own_folder() -> None:
    """Stryker plays several copies of the tests at the same time in one copy of the front end."""
    _, _, frontend = " ".join(guide("testing").split()).partition("THE FRONTEND HALF")
    assert (
        "A test that writes files makes a folder of its own (`mkdtempSync`): the check runs several copies of the "
        "tests at the same time, and in one shared folder they change each other's files and the answer."
    ) in frontend


def test_the_guide_never_counts_a_set_that_grows() -> None:
    """No "five palettes" anywhere in the guide's own text.

    Every topic, because the phrasing spreads by copy: the same sentence was in the
    template, the app's AGENTS.md, react-core's README and this guide. The names are
    the content; the count is a duplicate of `len(THEMES)` that nothing keeps honest.
    """
    for topic in (None, *_AUTHORED_TOPICS):
        text = guide(topic)
        found = _COUNTED_SET.search(text)
        assert not found, (
            f"terp guide {topic or '(overview)'} says {found.group(0)!r} — name them "
            f"instead, or cite where the list lives"
        )


def test_the_module_recipe_says_to_mount_the_module() -> None:
    """A module nobody mounts serves no routes, and NOTHING fails.

    The recipe walked the five slots and ended "Then run `terp check`" — and the gate is
    happy with an unmounted module, because an unmounted module breaks no architecture
    rule. So an agent could follow the canonical "how do I add an endpoint" recipe to the
    letter, see green, and have built nothing reachable. The generated app's AGENTS.md
    said it in bold; the CLI, which is the copy an agent has when it has nothing else,
    did not.
    """
    text = guide("module")
    assert "app/main.py" in text, "the recipe must name the composition root"
    assert "create_app" in text, "the recipe must show the module being registered"
    assert "serves no routes" in text, "the recipe must say what happens if you skip it"


def test_the_module_recipe_updates_a_required_column_and_one_that_may_be_emptied(tmp_path: pathlib.Path) -> None:
    """The printed update schema refuses ``null`` for a column the row requires, and takes it for ``note``.

    A field typed ``int | None`` tells the client that ``null`` is fine, and the row then refuses it
    (ADR 0253). The recipe prints the two forms side by side, so an author copies the right one.
    """
    text = guide("module")
    printed = re.search(r"^     class InvoiceUpdate\(BaseUpdateSchema\):.*?(?=^     class )", text, re.MULTILINE | re.DOTALL)
    assert printed, "the recipe prints no update schema"
    schemas = tmp_path / "schemas.py"
    schemas.write_text(
        "from sqlmodel import Field\nfrom terp.core import BaseUpdateSchema\n\n" + textwrap.dedent(printed[0]),
        encoding="utf-8",
    )
    update = runpy.run_path(str(schemas))["InvoiceUpdate"]
    assert set(update.model_fields) == {"version", "amount_cents", "note"}
    assert update(version=1).model_dump(exclude_unset=True) == {"version": 1}
    assert update(version=1, amount_cents=5, note=None).note is None
    with pytest.raises(ValidationError):
        update(version=1, amount_cents=None)
    with pytest.raises(ValidationError):
        update(version=1, note="x" * 81)


def test_the_service_recipe_saves_with_every_argument_and_names_the_import() -> None:
    text = guide("service")
    assert "self._save(session, row, AuditAction.UPDATED)" in text
    assert "AuditAction from terp.core" in " ".join(text.split())
    assert "an empty list of ids" in " ".join(text.split())


def test_the_frontend_guide_says_not_to_offer_what_a_person_may_not_do() -> None:
    """The code itself is compiled: see test_guide_snippets.py."""
    heading = "What a person may not do is not offered"
    text = guide("frontend")
    assert heading in text.splitlines()
    part = text.split(f"{heading}\n", 1)[1]
    for named in ("Authorized", 'role: "editor"', "useCan(", 'permission="invoices.approve"', "ResourceList", "Link", "Button"):
        assert named in part, f"terp guide frontend does not name {named}"
    said = " ".join(part.split())
    assert 'ResourceList asks the same for its create form and its row actions: give it module="invoices"' in said
    assert "action or permission where the Policy asks more" in said
    for topic in ("forms", "permissions"):
        assert f'"{heading}"' in guide(topic) and "terp guide frontend" in guide(topic)


def test_the_frontend_guide_declares_the_kind_of_a_route_parameter() -> None:
    """A new app's route table is refused without it, so the guide's own example has it."""
    text = " ".join(guide("frontend").split())
    assert '{ path: "/records/:recordId", view: "RecordDetail", params: { recordId: "uuid" } }' in text
    assert 'params: { recordId: routeParam("uuid", row.id) }' in text
    for kind in ("uuid", "integer", "slug", "string"):
        assert f"{kind}" in text.split("ADR 0277", 1)[1][:600]


def test_the_frontend_guide_types_a_client_call_instead_of_casting_it(tmp_path: pathlib.Path) -> None:
    """Each printed call has the address and the parameters of a route a new module has.

    The typed client refuses any other, and the guide says so on the line below the calls.
    """
    from terp.cli import new_module

    text = guide("frontend")
    assert "Never write `as any` on a client call" in " ".join(text.split())
    new_module("invoices", root=tmp_path, frontend=False)
    script = (
        "import json; from app.modules.invoices.module import module; from terp.core import create_app; "
        "print(json.dumps(create_app([module]).openapi()['paths']))"
    )
    result = subprocess.run([sys.executable, "-c", script], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    paths = json.loads(result.stdout.splitlines()[-1])
    calls = re.findall(r'client\.GET\("([^"]+)",\s*\{ params: \{ (.*) \} \}\)', text)
    assert {address for address, _ in calls} == {"/api/v1/invoices/", "/api/v1/invoices/{item_id}"}
    for address, params in calls:
        sent = {(place, name) for place, names in re.findall(r"(\w+): \{ ([^}]*) \}", params)
                for name in re.findall(r"(\w+):", names)}
        known = {(row["in"], row["name"]) for row in paths[address]["get"]["parameters"]}
        assert sent and sent <= known, f"terp guide frontend sends {address} what it does not take"
        assert {(row["in"], row["name"]) for row in paths[address]["get"]["parameters"] if row["required"]} <= sent


def test_the_module_recipe_carries_the_codegen_chain_in_order() -> None:
    """Each generator reads what the one before it wrote, so the order is the recipe.

    `terp openapi` writes the contract the client is generated from; `terp routes` reads
    the manifests. A recipe that named them out of order, or omitted one, leaves an agent
    with a typed client that does not know about the endpoint it just added.
    """
    text = guide("module")
    chain = ["terp migrate make", "terp openapi", "run generate", "terp routes", "terp check"]
    positions = [text.find(step) for step in chain]
    assert all(position >= 0 for position in positions), (
        f"terp guide module is missing {[s for s, p in zip(chain, positions) if p < 0]}"
    )
    assert positions == sorted(positions), (
        f"the codegen steps are out of order in terp guide module: "
        f"{sorted(zip(positions, chain))}"
    )


def test_the_rotation_guide_waits_out_every_signature_a_fallback_keeps_alive() -> None:
    """A mailed self-service link is found by a digest under the key it was sent under, so
    ``SECRET_KEY_FALLBACKS`` keeps it alive. Step 4 left it out, and following the guide on an
    app without refresh sessions dropped the list after fifteen minutes, killing every link
    mailed before the rotation. The fields it names are the declaration's own."""
    import dataclasses

    from terp.capabilities.users.self_service import SelfService

    fields = {field.name for field in dataclasses.fields(SelfService)}
    step_four = guide("secrets").split("  4. Drop SECRET_KEY_FALLBACKS", 1)[1].split("\n\n", 1)[0]
    for lifetime in ("REFRESH_TOKEN_TTL_SECONDS", "sign_up_ttl", "reset_ttl", "15 minutes"):
        assert lifetime in step_four, lifetime
    assert {"sign_up_ttl", "reset_ttl"} <= fields


def test_the_security_topic_limits_a_route_and_leaves_every_page_load_alone(
    tmp_path: pathlib.Path,
) -> None:
    """The printed override runs as a reader pastes it, and holds what it names and no more.

    It named the whole sign-in mount. That holds ``/auth/refresh`` to a sign-in's thirty a
    minute too, and every page load asks that route: an office behind one address would be
    refused far below the general limit (ADR 0140, ADR 0252).
    """
    printed = [line.strip() for line in guide("security").splitlines()]
    (imports,) = [line for line in printed if line.startswith("from terp.core import")]
    (override,) = [line for line in printed if "rate_limit_overrides={" in line]
    recipe = tmp_path / "security.py"
    recipe.write_text(f"{imports}\nsecurity = {override}\n", encoding="utf-8")
    security = runpy.run_path(str(recipe))["security"]

    general = RateLimit()
    limits = _RateLimits(
        general.requests, general.window_seconds, _rate_limit_override_map([], security)
    )
    unnamed = ("", general.requests, general.window_seconds)
    assert limits.for_path("/api/v1/auth/refresh") == unnamed
    assert limits.for_path("/api/v1/auth/native/refresh") == unnamed
    ((route, limit),) = security.rate_limit_overrides
    assert limits.for_path(route) == (route, limit.requests, limit.window_seconds)


def test_the_security_topic_names_the_general_limit_an_app_really_has() -> None:
    general = RateLimit()
    assert general.window_seconds == 60
    assert f"{general.requests:,} requests a minute by default" in guide("security")
