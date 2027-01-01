"""Template skeleton integrity — the copier client-app template scaffolds a real app.

Validates the structure deterministically (no copier install required): the composition
root, the control plane, the home module per layout preset, and the generated
`AGENTS.md`. The template deliberately ships NO pre-built domain module — the first
module is created on demand (`terp new module <name>`), whose five-slot shape is
exercised by test_cli_scaffold.py against every architecture rule.
"""

from __future__ import annotations

import ast
import json
import pathlib
import re

_TEMPLATE = pathlib.Path(__file__).resolve().parents[2] / "template"
_PROJECT = _TEMPLATE / "project"

from terp.cli.diff_mutation import _reads_the_source
from terp.core import RateLimit
_CODEGEN = (
    pathlib.Path(__file__).resolve().parents[2]
    / "packages/frontend/contract/src/routes-codegen.js"
)
_REACT_CORE = (
    pathlib.Path(__file__).resolve().parents[2] / "packages/frontend/react-core/src"
)


def _shipped_palettes() -> list[str]:
    """Every theme react-core ships, minus ``system``.

    Read from the source of truth rather than restated here, because a list
    written twice is the defect these gates exist to catch. ``system`` is not a
    palette — it is "follow the platform" — so it is dropped: the docs may
    mention it, and must not be required to name it as one of the painted sets.
    """
    source = (_REACT_CORE / "themes.ts").read_text(encoding="utf-8")
    block = re.search(r"THEMES:\s*readonly Theme\[\]\s*=\s*\[(.*?)\]", source, re.DOTALL)
    assert block, "could not locate THEMES in react-core/src/themes.ts"
    names = re.findall(r'"([a-z]+)"', block.group(1))
    assert len(names) > 2, f"THEMES parsed to {names} — the regex stopped matching"
    return [name for name in names if name != "system"]



def test_copier_config_declares_inputs_and_subdirectory() -> None:
    config = (_TEMPLATE / "copier.yml").read_text()
    assert "_subdirectory: project" in config
    for var in ("project_name", "project_slug", "layout"):
        assert var in config
    # The template ships no pre-built domain module: the first module is created
    # on demand (`terp new module <name>`), named after the actual domain — so
    # nothing generic exists to rename or delete.
    assert "module_name" not in config


def test_copier_declares_the_layout_presets_and_capability_toggles() -> None:
    # The create wizard's deterministic surface: four layout presets (all
    # module-less home shapes; blank is the default) and the capability
    # toggles whose wiring the template renders end-to-end. Every toggle here
    # must stay provably green in the template-acceptance matrix.
    config = (_TEMPLATE / "copier.yml").read_text()
    for choice in ("blank", "hub", "process", "portal"):
        assert f": {choice}" in config
    assert "default: blank" in config
    # `list` survives only as a LEGACY answers-file alias (copier update
    # validates recorded answers against the choices), never as an offering.
    assert "(legacy) Single-list" in config
    for toggle in ("use_files", "use_sso", "use_events", "use_realtime"):
        assert toggle in config


def test_copier_asks_whether_the_app_has_a_frontend_and_excludes_both_workspaces_without() -> None:
    """ADR 0202: one boolean, yes by default; no renders an API-only app, with the two Node
    workspaces excluded whole and the layout question, a frontend's shape, not asked."""
    import yaml

    config = yaml.safe_load((_TEMPLATE / "copier.yml").read_text(encoding="utf-8"))
    question = config["frontend"]
    assert question["type"] == "bool" and question["default"] is True
    assert "API-only" in question["help"]
    assert config["layout"]["when"] == "{{ frontend }}"
    assert config["_exclude"][1:3] == [
        "{% if not frontend %}/frontend{% endif %}",
        "{% if not frontend %}/conformance{% endif %}",
    ]
    # Every file the negative answer leaves out of a rendered file says so with the same
    # conditional the toggles use, and the web service goes with it in both profiles.
    for name in ("docker-compose.yml.jinja", "docker-compose.prod.yml.jinja"):
        text = (_PROJECT / name).read_text(encoding="utf-8")
        web = text.split("\n  web:\n", 1)[0]
        assert web.rstrip().endswith("{%- if frontend %}"), f"{name}: the web service is unconditional"
    for name in ("workbench.json.jinja", "deployment.json.jinja", ".github/dependabot.yml.jinja"):
        assert "{%- if frontend %}" in (_PROJECT / name).read_text(encoding="utf-8"), name


def test_runnable_app_skeleton_present() -> None:
    main = (_PROJECT / "app" / "main.py.jinja").read_text()
    assert "create_app(" in main
    assert (_PROJECT / "control_plane" / "__init__.py.jinja").exists()
    assert (_PROJECT / "pyproject.toml.jinja").exists()
    assert (_PROJECT / "AGENTS.md.jinja").exists()


def test_generated_app_refuses_to_serve_against_a_wrong_schema() -> None:
    # Every generated app installs the fail-closed migration boot guard in
    # production, not just the example app: behind, missing, or holding a revision
    # the code no longer defines all fail at boot rather than at the first request
    # that touches the affected table.
    main = (_PROJECT / "app" / "main.py.jinja").read_text()
    assert "migration_check=" in main
    assert "assert_migrations_current" in main
    assert "app_root=pathlib.Path(__file__).resolve().parent" in main
    # Production only: elsewhere the app starts on a behind schema and readiness says so
    # (ADR 0221; test_readiness_schema runs this file to hold both seams).
    assert "get_settings().is_production" in main


def test_project_records_copier_answers_for_upgrades() -> None:
    # The answers file is what makes `copier update` — and the Studio's upgrade
    # flow plus its template-version stamping — possible: without it, a rendered
    # project cannot be re-rendered against a newer template.
    answers = _PROJECT / "{{ _copier_conf.answers_file }}.jinja"
    assert answers.exists()
    assert "_copier_answers" in answers.read_text()
    # It must be committed (never git-ignored) so `copier update` can read it.
    assert ".copier-answers" not in (_PROJECT / ".gitignore").read_text()


def test_project_routes_claude_code_to_the_shared_agent_instructions() -> None:
    # AGENTS.md is the single source of agent instructions; Claude Code reads
    # CLAUDE.md, so the template ships one that imports AGENTS.md (`@path` is
    # Claude Code's memory-import syntax) instead of forking the content.
    claude = _PROJECT / "CLAUDE.md"
    assert claude.exists()
    assert "@AGENTS.md" in claude.read_text()


def test_project_ships_ci_and_hatch_packaging() -> None:
    # The generated repo claims `terp verify` == CI, so a CI workflow must ship and it
    # must DELEGATE (test_cli_verify.py holds what the profile then owes it); and the
    # hatchling build backend needs an explicit `app` package to build.
    ci = (_PROJECT / ".github" / "workflows" / "ci.yml.jinja").read_text()
    assert "terp verify --profile full" in ci
    # The api-docs drift gate is a release-profile check the merge bar opts into, so a
    # committed docs/ contract cannot silently fall behind the installed kernel.
    assert "--only api-docs-drift" in ci
    pyproject = (_PROJECT / "pyproject.toml.jinja").read_text()
    assert 'packages = ["app", "control_plane"]' in pyproject


def test_a_new_app_pins_who_can_reach_what() -> None:
    """ADR 0209: every app the template makes pins its authority surface.

    The pin makes a missing baseline red, so it is held with what writes the baseline: the
    README's setup, which writes it from the composed app (the template ships no copy of its
    own, which would describe the surface instead of deriving it), the agents' rule never to
    write it again to go green, and template acceptance, which writes it on every variant and
    then holds the render to it.
    """
    pyproject = (_PROJECT / "pyproject.toml.jinja").read_text(encoding="utf-8")
    assert '[tool.terp.verify]\npinned = ["authz-surface"]\n' in pyproject
    write = "uv run terp inspect access --app app.main:build --format surface > authz-surface.json"
    assert write in (_PROJECT / "README.md.jinja").read_text(encoding="utf-8")
    assert not (_PROJECT / "authz-surface.json").exists()
    agents = " ".join((_PROJECT / "AGENTS.md.jinja").read_text(encoding="utf-8").split())
    assert "Never write it again to turn `uv run terp verify` green" in agents
    assert "that is the owner's call, never a way to clear a refusal" in agents
    acceptance = (_TEMPLATE.parent / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert write in acceptance
    # Held to the check's own command, not to a copy of it: `authz-surface` is a check of
    # the full profile, and `--only authz-surface` under the default quick profile is
    # refused before anything runs, which is how this step first reached CI.
    from terp.cli.verify import PROFILES

    (check,) = [check for check in PROFILES["full"] if check.id == "authz-surface"]
    assert f"uv run {check.command}\n" in acceptance


def test_template_ships_no_prebuilt_domain_module() -> None:
    # The whole point of the retirement: no `{{ module_name }}` trees, backend or
    # frontend — an app is born with the platform surface only, and its first
    # module arrives via `terp new module <name>` with the right domain name.
    app_modules = [p.name for p in (_PROJECT / "app" / "modules").iterdir()]
    assert app_modules == ["__init__.py"]
    frontend_modules = sorted(
        p.name for p in (_PROJECT / "frontend" / "src" / "modules").iterdir()
    )
    assert frontend_modules == ["home"]


def test_layout_presets_render_a_home_module() -> None:
    # Every layout gets the frontend-only `home` module owning "/": hub/process/
    # portal a HubPage of PLACEHOLDER cards (no module exists yet, so they point
    # at "/" until the first module lands), blank a permission-filtered directory.
    home = _PROJECT / "frontend" / "src" / "modules" / "home"
    manifest = (home / "module.tsx.jinja").read_text()
    assert "defineModuleManifest(" in manifest
    assert 'path: "/"' in manifest
    view = (home / "Home.tsx.jinja").read_text()
    # Process/portal: a HubPage of cards, linking through the stack's router Link. Hub: a
    # dashboard (ADR 0169) -- its key figures in the summary band, which is what the Studio
    # wizard sells it for, and the area cards in a templated section below.
    assert "HubPage" in view
    assert "HubCard" in view
    assert "DashboardPage" in view
    assert "summary={" in view and "<StatGroup>" in view
    assert 'template="1:1:1"' in view
    assert 'import { Link } from "@tanstack/react-router"' in view
    assert "renderLink=" in view
    assert "Werkvoorraad" in view
    assert "Mijn overzicht" in view
    # Sidebar label and rendered page title share the same layout-dependent source.
    assert "Werkvoorraad" in manifest
    assert "Mijn overzicht" in manifest
    assert "{{ project_name }}" in manifest
    assert 'label: "Home"' not in manifest
    # The placeholder cards must not reference a module that does not exist.
    assert "module_name" not in view
    # The blank directory follows the same visibility decision as the shell.
    blank = view.split("import { EmptyState, HubCard", 1)[1]
    assert "useVisibleNav()" in blank and 'item.to !== "/"' in blank
    assert "to={item.to}" in blank and "<EmptyState" in blank
    assert "terp new module" not in blank
    assert "style={{" not in view


def test_the_blank_start_page_comes_with_its_test_and_no_other_layout_gets_it() -> None:
    """The full check asks for a test on every line a change writes, and `copier update` writes
    the start page of an app that kept it. Template acceptance runs that check over the page;
    here is that the test goes where the page goes, and with every text the page shows."""
    import yaml

    config = yaml.safe_load((_TEMPLATE / "copier.yml").read_text(encoding="utf-8"))
    test = "frontend/src/modules/home/Home.test.tsx"
    assert config["_exclude"][3] == f"{{% if layout not in ['blank', 'list'] %}}/{test}{{% endif %}}"
    home = _PROJECT / "frontend" / "src" / "modules" / "home"
    page = (home / "Home.tsx.jinja").read_text(encoding="utf-8")
    blank = page.split("import { EmptyState, HubCard", 1)[1]
    shown = re.findall(r'\{ id: "([^"]+)", message: "([^"]+)" \}', blank)
    held = (home / "Home.test.tsx").read_text(encoding="utf-8")
    assert len(shown) == 4 and [text for text in shown if "=".join(text) not in held] == []


def test_every_layout_comes_with_a_test_that_opens_the_app() -> None:
    """No other check of the full profile opens the app: one that stopped with an error before its first
    page passed them all. Template acceptance runs this test in every layout, and in three apps that do
    not open."""
    import yaml

    test = "frontend/src/main.test.tsx"
    assert 'await import("./main")' in (_PROJECT / test).read_text(encoding="utf-8")
    config = yaml.safe_load((_TEMPLATE / "copier.yml").read_text(encoding="utf-8"))
    assert [left_out for left_out in config["_exclude"] if test in left_out] == []


def test_frontend_template_ships_checked_complete_app_locales() -> None:
    declaration = json.loads(
        (_PROJECT / "frontend" / "i18n.json.jinja").read_text(encoding="utf-8")
    )
    assert declaration["sourceLocale"] == "nl"
    assert set(declaration["locales"]) == {"nl", "en"}
    english = declaration["locales"]["en"]["messages"]
    assert english and all(value.strip() for value in english.values())

    main = (_PROJECT / "frontend" / "src" / "main.tsx.jinja").read_text(
        encoding="utf-8"
    )
    assert 'import i18n from "../i18n.json"' in main
    assert "defineAppLocales(i18n" in main
    assert "sourceLocale: i18n.sourceLocale" in main
    assert 'const APP_TITLE = "{{ project_name }}"' in main
    assert "title: APP_TITLE" in main
    assert 'title: "{{ project_name }}"' not in main

    home = (_PROJECT / "frontend" / "src" / "modules" / "home")
    authored = "\n".join(
        (home / filename).read_text(encoding="utf-8")
        for filename in ("Home.tsx.jinja", "module.tsx.jinja")
    )
    ids = set(re.findall(r'id:\s*"([^"]+)"|id="([^"]+)"', authored))
    flattened = {left or right for left, right in ids}
    assert flattened <= set(english), "starter UiText ids missing from the English target"

    agents = (_PROJECT / "AGENTS.md.jinja").read_text(encoding="utf-8")
    assert "frontend/i18n.json" in agents
    assert "<Trans id message />" in agents
    assert "every non-source locale" in agents


def test_capability_toggles_wire_the_composition_root() -> None:
    # A toggled capability is a dependency AND its composition-root wiring — never a
    # half-mounted dep. Files rides discovery; SSO/events need explicit seams.
    pyproject = (_PROJECT / "pyproject.toml.jinja").read_text()
    for dep in (
        "terp-cap-files",
        "terp-cap-oidc",
        "terp-cap-eventbus",
        "terp-cap-realtime",
    ):
        assert dep in pyproject
    main = (_PROJECT / "app" / "main.py.jinja").read_text()
    assert "if use_events %}" in main
    assert "event_dispatcher=dispatch_in_process" in main
    assert "if use_sso %}" in main
    assert "oidc_module" in main
    auth = (_PROJECT / "app" / "auth.py.jinja").read_text()
    assert "build_oidc_module" in auth
    # SSO is configuration-enabled: unset OIDC_* leaves the module None (app boots SSO-off);
    # the compose workbench forwards the same variables into the api container.
    assert 'os.environ.get("OIDC_ISSUER", "")' in auth
    main_tsx = (_PROJECT / "frontend" / "src" / "main.tsx.jinja").read_text()
    assert 'label: { id: "auth.sso.label", message: "SSO" }' in main_tsx
    env_example = (_PROJECT / ".env.example.jinja").read_text()
    assert "OIDC_ISSUER" in env_example
    compose = (_PROJECT / "docker-compose.yml.jinja").read_text()
    assert "OIDC_ISSUER: ${OIDC_ISSUER:-}" in compose
    # Uploads survive container rebuilds (the files cap's default local profile).
    assert "files-data:/app/var/files" in compose
    # The generated AGENTS.md tells the agent what was selected and wired.
    agents = (_PROJECT / "AGENTS.md.jinja").read_text()
    assert "This project's selections" in agents


def test_docs_teach_venv_correct_commands() -> None:
    # Agents copy literal commands, and a fresh checkout has `terp`/`python` only in
    # the project `.venv` — never on PATH. A bare `terp ...` therefore fails (and on
    # Windows a bare `python` hits the Store stub), which a coding agent misreads as
    # "Python is not installed". Every command the generated docs teach must run
    # through `uv run`, which resolves the project venv from anywhere.
    bare_terp = re.compile(
        r"(?<!uv run )\bterp (?:guide|check|dev|new|inspect|migrate|openapi|routes|docker|user)\b"
    )
    for doc in ("AGENTS.md.jinja", "README.md.jinja"):
        text = (_PROJECT / doc).read_text()
        assert not bare_terp.findall(text), f"{doc} teaches bare `terp` commands"
    agents = (_PROJECT / "AGENTS.md.jinja").read_text()
    assert "uv run terp check" in agents
    # ...and the definition of done spans BOTH halves of the gate — mirroring
    # exactly what the generated CI runs: an agent that only runs `terp check`
    # can ship a frontend that fails typecheck (a blank page at runtime) or a
    # module that is never mounted (only pytest catches that) while declaring
    # success.
    assert "Definition of done" in agents
    assert "uv run pytest" in agents
    assert "npm --prefix frontend run typecheck" in agents
    assert "npm --prefix frontend run lint" in agents
    assert "npm --prefix frontend run build" in agents
    assert "Runtime environment variables" in agents
    assert "environment.schema.json" in agents
    assert '"format": "secret"' in agents
    assert "Do not create/edit `.app.env`" in agents
    # The boundary whole: the ban, its one exception and its limits, and who approves the line.
    assert "- Never add an opt-out marker or raise an escape-hatch budget. Fix the underlying" in agents
    assert "The one exception is a marker a\n  `uv run terp guide` recipe prescribes for one site" in agents
    assert "keep it with its reason. Its budget line is a\n  proposal that a person approves, never you" in agents
    assert "in Terp Studio the project's owner, under\n  Controles; elsewhere the reviewer of the change" in agents
    assert "leave the check red" in agents
    assert "no sanctioned construct exists" in agents
    assert "static/local replacement" in agents


def test_every_gate_run_the_readme_teaches_passes_the_budget() -> None:
    # An app's governed escape hatches are counted in its escape-hatch-budget.json, and
    # `terp check` without `--budget` reports every marker as ungoverned. A README step
    # that runs the gate without the budget goes red the first time the app holds a
    # marker, with nothing in the step to say why.
    readme = (_PROJECT / "README.md.jinja").read_text(encoding="utf-8")
    runs = re.findall(r"\bterp check\b[^\n]*", readme)
    assert len(runs) >= 2, "the README teaches the gate in setup and when a module is added"
    unbudgeted = [run for run in runs if "--budget escape-hatch-budget.json" not in run]
    assert not unbudgeted, f"README.md.jinja runs terp check without the app's budget: {unbudgeted}"


def test_frontend_skeleton_present() -> None:
    # A runnable full-stack repo ships a Vite React app whose whole wiring is renderTerpApp
    # discovering the module slots — no per-module registration.
    frontend = _PROJECT / "frontend"
    for artifact in ("package.json.jinja", "index.html.jinja", "tsconfig.json", "vite.config.ts"):
        assert (frontend / artifact).exists()
    main = (frontend / "src" / "main.tsx.jinja").read_text()
    assert "renderTerpApp(" in main
    assert 'import.meta.glob("./modules/*/module.tsx"' in main
    # `vite/client`, because react-core's own source reads `import.meta.env.DEV` — the build
    # flag that decides whether the preview bridge exists at all (ADR 0101 §1). react-core
    # compiles with `types: []` and declares that shape for itself, and its ambient file is not
    # part of a consumer's program, so an app whose tsconfig omits this fails to typecheck on a
    # line in a dependency it never wrote. Found exactly that way: apps/workbench had diverged
    # from this file and from the example, and was the only frontend in the repo that broke.
    tsconfig = json.loads((frontend / "tsconfig.json").read_text(encoding="utf-8"))
    assert "vite/client" in tsconfig["compilerOptions"]["types"], (
        "a scaffolded app compiles react-core's source, which reads import.meta.env"
    )


def test_frontend_ships_a_favicon_that_index_html_actually_links() -> None:
    # Both halves, because either one alone is silently useless: a file nothing references is
    # never fetched, and a link to a missing file leaves the tab on the browser default with
    # no error anywhere. A single-page app makes that worse than a 404 — the unrouted request
    # for /favicon.ico returns index.html, so the browser gets HTML where it asked for an icon
    # and simply gives up.
    frontend = _PROJECT / "frontend"
    favicon = frontend / "public" / "favicon.svg"
    assert favicon.exists(), "the template ships no default tab mark"
    index = (frontend / "index.html.jinja").read_text(encoding="utf-8")
    assert 'href="/favicon.svg"' in index
    # A browser tab follows the OS. An in-app mark must follow the actual
    # navigation surface, including a dark rail in a light application.
    from jinja2 import Template

    declaration = Template((frontend / "layout-contract.json.jinja").read_text(encoding="utf-8"))
    for layout in ("blank", "list", "process", "portal", "hub"):
        rendered = json.loads(declaration.render(layout=layout))
        placement = "header" if layout in ("blank", "list") else "sidebar"
        assert rendered == {"contract": "standard", "shell": {"navPlacement": placement}}
    assert 'rel="icon"' in index
    # And it carries both appearances itself. A favicon is a separate document that never sees
    # the page's tokens, so this is the only place its dark variant can live.
    assert "prefers-color-scheme: dark" in favicon.read_text(encoding="utf-8")


def test_index_html_declares_the_language_the_app_opens_in() -> None:
    # The template's document said `lang="en"` while its i18n.json put `nl` first, and the first
    # locale is the one LocaleProvider opens in when no `defaultLocale` is passed — so a freshly
    # generated app served a Dutch interface that a screen reader was told was English, and read
    # it aloud with English pronunciation (WCAG 3.1.1). LocaleProvider now keeps the attribute on
    # the active locale from mount, but the static value is what a reader meets before the bundle
    # runs, and it is the one place a stale language can survive.
    #
    # Held for the example app too, whose declaration puts `en` first: two documents written the
    # same way, so the check that covers one must cover the other.
    root = pathlib.Path(__file__).resolve().parents[2]
    apps = {
        "template": (
            _PROJECT / "frontend" / "index.html.jinja",
            _PROJECT / "frontend" / "i18n.json.jinja",
            _PROJECT / "frontend" / "src" / "main.tsx.jinja",
        ),
        "example": (
            root / "apps/example/frontend/index.html",
            root / "apps/example/frontend/i18n.json",
            root / "apps/example/frontend/src/main.tsx",
        ),
    }
    for name, (index, declaration, main) in apps.items():
        # The premise first: with a `defaultLocale` the first key is no longer the default, and
        # this check would be comparing the document against the wrong locale.
        assert "defaultLocale" not in main.read_text(encoding="utf-8"), (
            f"{name}: main passes defaultLocale, so the app no longer opens in i18n.json's first "
            "locale — compare index.html's lang against that option instead"
        )
        opens_in = next(iter(json.loads(declaration.read_text(encoding="utf-8"))["locales"]))
        declared = re.search(r'<html\b[^>]*\blang="([^"]+)"', index.read_text(encoding="utf-8"))
        assert declared, f"{name}: {index.name} declares no language on <html>"
        assert declared.group(1) == opens_in, (
            f"{name}: {index.name} says lang=\"{declared.group(1)}\" but the app opens in "
            f"\"{opens_in}\", the first locale {declaration.name} declares. Set <html lang> to "
            "the locale the app opens in."
        )


def test_frontend_templates_have_no_unescaped_jsx_double_braces() -> None:
    # In a copier .jinja file `{{ ... }}` is a Jinja expression, so a JSX inline-style
    # object (`style={{ ... }}`) would be mis-parsed. The frontend starter must avoid it.
    home = _PROJECT / "frontend" / "src" / "modules" / "home"
    for tsx in ("module.tsx.jinja", "Home.tsx.jinja"):
        assert "style={{" not in (home / tsx).read_text()


def test_frontend_ships_escape_hatch_budget() -> None:
    # The governed boundary opt-out: the checked-in budget starts empty, and the lint
    # command runs the ratchet in the same invocation as the boundary rules (a failing
    # lint can never skip it — a `terp-allow-*` marker count must match it exactly).
    assert (_PROJECT / "frontend" / "escape-hatch-budget.json").read_text().strip() == "{}"
    package = (_PROJECT / "frontend" / "package.json.jinja").read_text()
    assert "terp-boundaries-lint" in package


def test_project_ships_frontend_ci() -> None:
    # The generated repo is full-stack, so its CI has to be able to run the frontend half
    # of the gate: the boundary lint, the typecheck and the build all live in the `full`
    # profile, and all of them shell out to npm. What CI owes them is node and an
    # installed frontend/node_modules — naming the checks is the profile's job
    # (test_cli_verify.py::test_the_full_profile_is_the_template_ci_surface). Installed
    # from the committed lock, as the production image installs it
    # (test_template_build_inputs.py).
    ci = (_PROJECT / ".github" / "workflows" / "ci.yml.jinja").read_text()
    assert "actions/setup-node" in ci
    assert "npm --prefix frontend ci" in ci
    assert "terp verify --profile full" in ci


def test_frontend_ships_typed_client_codegen() -> None:
    # A generated repo types calls to its OWN endpoints: openapi-typescript turns the app's
    # OpenAPI into a `paths` type, passed to useTerpClient<paths>(). The generated schema is
    # a build artifact, so it is git-ignored.
    package = (_PROJECT / "frontend" / "package.json.jinja").read_text()
    assert "openapi-typescript" in package
    assert '"generate"' in package
    # The routes half of the codegen pair (ADR 0092): the script that extracts the
    # module manifests, plus the committed table a fresh app's gate checks against —
    # without the checked-in file the generated app's own CI would fail on step one.
    assert '"routes": "terp-routes --require-params"' in package
    committed_table = _PROJECT / "frontend" / "src" / "routes.gen.d.ts.jinja"
    assert committed_table.is_file(), "a generated app must ship its route table committed"
    table = committed_table.read_text(encoding="utf-8")
    assert 'declare module "@terpjs/react-core"' in table
    assert '"/": Record<never, never>;' in table, "the home module's route must be keyed"
    assert "frontend/src/api/" in (_PROJECT / ".gitignore").read_text()


def test_project_ci_generates_the_typed_client_before_type_checking() -> None:
    """CI must produce the client it git-ignores, or the frontend gate is theatre.

    The two rules above are individually right and jointly a trap: the typed client is a
    build artifact (git-ignored), so a fresh checkout does not have one. Vite erases
    type-only imports, so `npm run build` passes regardless and only `tsc` fails — which
    means the omission is invisible on the blank scaffold and becomes a permanent CI
    failure the moment a module first imports the client. Generating it is what makes
    the frontend half of the gate a check rather than a formality.

    Wiring that into CI as a pair of steps was right and still not enough: the workflow
    is SCAFFOLDED, so a fielded app's copy freezes at the version it was rendered from.
    An app that never re-renders keeps a `frontend` job with no codegen in it, and the
    trap springs exactly as described above — against a workflow this repo believes it
    fixed. So generating the client is now the profile's `api-client` check, ordered
    ahead of `frontend-typecheck` (test_cli_verify.py::
    test_every_profile_that_typechecks_the_frontend_generates_its_client), and CI only
    has to invoke the profile. Codegen steps of its own are the defect, not the fix.
    """
    ci = (_PROJECT / ".github" / "workflows" / "ci.yml.jinja").read_text()
    assert "terp verify --profile full" in ci, (
        "the client is generated by the profile's api-client check, so CI must invoke "
        "the profile rather than carry codegen steps of its own"
    )
    assert "npm run generate" not in ci, (
        "codegen as a CI step is the failure this test documents: it froze at the "
        "template version each app was rendered from and quietly stopped running"
    )


def test_project_ships_a_docker_workbench() -> None:
    # The generated repo runs the "right way": a Postgres-backed Compose workbench that seeds
    # itself and live-reloads, mirroring the (live-proven) apps/example workbench.
    assert (_PROJECT / "Dockerfile").exists()
    assert (_PROJECT / "frontend" / "Dockerfile").exists()
    assert (_PROJECT / ".dockerignore").exists()
    assert (_PROJECT / ".env.example.jinja").exists()
    compose = (_PROJECT / "docker-compose.yml.jinja").read_text()
    for service in ("db:", "migrate:", "seed:", "api:", "web:"):
        assert service in compose
    # Health-gated ordering: api waits for a healthy db and a completed migrate.
    assert "service_healthy" in compose
    assert "service_completed_successfully" in compose
    # `docker compose watch` live-sync + the same-origin API proxy target.
    assert "watch:" in compose
    assert "TERP_API_PROXY" in compose
    # ...and the vite config actually honors it: inside the web container the compose-set
    # TERP_API_PROXY must win over the localhost default (localhost:8000 inside the web
    # container is the web container itself — proxying there 502s every sign-in).
    vite_config = (_PROJECT / "frontend" / "vite.config.ts").read_text()
    assert "process.env.TERP_API_PROXY" in vite_config
    # The README teaches the one-command workbench.
    assert "terp docker dev" in (_PROJECT / "README.md.jinja").read_text()


def test_both_images_hand_the_file_storage_root_to_the_user_they_run_as() -> None:
    """A volume mounted on the files capability's storage root has to be writable.

    Both images run as `appuser`, and `var/files` (the default profile's root, relative to
    the working directory) did not exist in either. Docker creates a named volume's mount
    point owned by root when the image has no directory there, so with `use_files` on, the
    first upload in the development stack failed with a permission error; the reference
    app's worker, which stores every snapshot there, is what found it.
    """
    dev = (_PROJECT / "Dockerfile").read_text(encoding="utf-8")
    # Created before the recursive chown that hands /app to the user, so it is included.
    assert "mkdir -p /app/var/files && chown -R appuser /app" in dev
    prod = (_PROJECT / "Dockerfile.prod").read_text(encoding="utf-8")
    assert "mkdir -p /srv/var/files && chown appuser /srv/var/files" in prod
    assert "WORKDIR /srv" in prod, "the storage root is relative to the working directory"


def test_the_app_declares_its_own_operations_outside_the_template_owned_catalog() -> None:
    """The app's half of the operation catalog is a file the template never rewrites.

    `control_plane/operations.py` is template-owned, which is what lets a release
    correct the folding rule or add a capability and have it arrive by re-render. While
    the app's own operations lived in that same file — and the template's docstring
    told authors to put them there — every `copier update` conflicted in it for any app
    with routes of its own, which is every app. That is a conflict in the one file
    ADR 0126 set out to stop making people edit.

    So the app's half is `control_plane/app_operations.py`, seeded once
    (`_skip_if_exists`) and splatted by the catalog. Measured with copier rather than
    reasoned about: on a re-render of a rendered app carrying an edit in each half,
    copier reports `skip` for app_operations.py and `overwrite` for operations.py.

    Asserted structurally here because rendering needs copier and a network. The
    seeded file must not be a `.jinja`: it carries no substitutions, and a template
    suffix on it would leave a rendered app importing a name that does not exist.
    """
    package = _PROJECT / "control_plane"
    seeded = package / "app_operations.py"
    assert seeded.is_file(), (
        "the template must seed control_plane/app_operations.py — the catalog imports "
        "APP_OPERATIONS from it, so a rendered app without it does not boot"
    )
    assert not (package / "app_operations.py.jinja").exists(), (
        "app_operations.py carries no substitutions; a .jinja suffix would render it "
        "to a different name and break the import"
    )
    app_half = seeded.read_text(encoding="utf-8")
    assert "APP_OPERATIONS: tuple[OperationDefinition, ...] = ()" in app_half, (
        "the seeded tuple is empty and typed: an app adds to it, and the type is what "
        "makes a wrong entry a type error rather than a boot refusal"
    )

    catalog = (package / "operations.py.jinja").read_text(encoding="utf-8")
    assert "from control_plane.app_operations import APP_OPERATIONS" in catalog
    # The splat, not a mention: naming the import without folding it in would leave
    # every app-declared operation out of the catalog its routes are checked against,
    # and a STRICT catalog then refuses the boot of the app's own routes.
    operations_tuple = catalog.split("operations=(", 1)[1].split(")", 1)[0]
    assert "*APP_OPERATIONS," in operations_tuple, (
        "control_plane/operations.py must splat *APP_OPERATIONS into the catalog; "
        f"the tuple is {operations_tuple!r}"
    )

    # And copier has to know it is the app's, or the next re-render takes it back.
    copier_config = (_TEMPLATE / "copier.yml").read_text(encoding="utf-8")
    skip = copier_config.split("_skip_if_exists:", 1)[1].split("\n\n", 1)[0]
    assert "control_plane/app_operations.py" in skip, (
        "app_operations.py must be in copier's _skip_if_exists, or an upgrade "
        "un-declares every operation the app has"
    )


#: A snake_case identifier — a settings key, a control-plane field.
_SNAKE_IDENTIFIER = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+){1,}\b")
#: A sanctioned constructor named in a refusal, e.g. ``CorsPolicy.disabled``.
_SANCTIONED_CALL = re.compile(r"\b[A-Z][A-Za-z0-9]*\.[a-z][A-Za-z0-9_]*")


def _production_refusal_messages() -> list[str]:
    """Every production boot refusal that is decided by a declaration, as text.

    Called rather than pattern-matched out of the source: the messages are what the
    platform actually says, and a source scan of the same functions picked up
    unrelated identifiers from the rest of each module.
    """
    from pydantic import BaseModel

    from terp.core import (
        ControlPlane,
        JobCatalog,
        JobDefinition,
        PasswordPolicy,
        RateLimit,
        SecurityConfig,
    )

    class _Payload(BaseModel):
        pass

    job = JobDefinition(
        name="rulebook.tick", payload_schema=_Payload, handler=lambda context, payload: None
    )
    return [
        *ControlPlane(jobs=JobCatalog([job])).production_problems(),
        *SecurityConfig().production_problems(),
        *SecurityConfig(rate_limit=RateLimit.disabled()).production_problems(),
        *PasswordPolicy.relaxed(reason="a fixture").production_problems(),
        *PasswordPolicy(min_length=4).production_problems(),
    ]


def test_the_template_rulebook_names_every_production_boot_refusal() -> None:
    """The generated AGENTS.md must teach what refuses a production boot.

    This is the control for a failure that already happened: the template's AGENTS.md
    went seven releases without a line about the operations catalog or the job actor —
    the two things that would refuse an upgraded app's boot — and nothing noticed,
    because it was byte-identical to the template's own copy the whole time. Staleness
    relative to the template is checked; staleness relative to the platform's rules was
    not checked by anything.

    Derived from the refusals themselves rather than from a hand-kept list, so a
    release that adds a production refusal naming a new field fails here until the
    rulebook says so. What it asks is narrow and deliberately mechanical — that every
    identifier and sanctioned constructor the platform names in a refusal appears
    somewhere in the rulebook. It cannot judge whether the surrounding sentence is any
    good; it can only refuse a rulebook that has never heard of the field.
    """
    rulebook = (_PROJECT / "AGENTS.md.jinja").read_text(encoding="utf-8")
    named: set[str] = set()
    for message in _production_refusal_messages():
        named |= set(_SNAKE_IDENTIFIER.findall(message))
        named |= set(_SANCTIONED_CALL.findall(message))
    assert named, "no refusal messages were produced, so this test checked nothing"
    missing = sorted(token for token in named if token not in rulebook)
    assert not missing, (
        f"the generated AGENTS.md never mentions {missing}, and each is named in a "
        "message the platform prints while refusing a production boot. An agent works "
        "from that file: a rule it does not carry is a rule the next change will break."
    )


def test_the_template_rulebook_lists_every_guide_topic() -> None:
    """The topic list in the generated AGENTS.md is the index an agent reads.

    A release that adds a guide topic and leaves this list alone makes the new topic
    undiscoverable to the one reader the file exists for — which is the same failure as
    a stale rule, one level less severe. Compared against the CLI's live registry, so
    the list cannot be stale by more than the commit that changed it.
    """
    from terp.cli import guide_topics

    rulebook = (_PROJECT / "AGENTS.md.jinja").read_text(encoding="utf-8")
    listed_block = rulebook.split("Topics:", 1)[1].split(".\n", 1)[0]
    listed = {topic.strip() for topic in re.split(r"[,\s]+", listed_block) if topic.strip()}
    expected = set(guide_topics())
    assert listed == expected, (
        f"the rulebook lists {sorted(listed - expected)} that the CLI does not have, "
        f"and omits {sorted(expected - listed)} that it does"
    )


def test_the_rulebook_begins_with_where_a_rule_and_a_right_belong() -> None:
    """The action first, then where to look it up: an agent acts on the first words of a point."""
    rulebook = (_PROJECT / "AGENTS.md.jinja").read_text(encoding="utf-8")
    points = [" ".join(point.split()) for point in re.split(r"^- ", rulebook, flags=re.MULTILINE)]
    rule = "A rule about a row goes on its table, not in the service: look it up in the table at the top of"
    assert any(point.startswith(f"{rule} `uv run terp guide business-rules`.") for point in points)
    right = "- Do not offer what a person may not do (`uv run terp guide frontend`)"
    assert rulebook.count(right) == 1
    # An app without a frontend has no screen to offer it on.
    before = rulebook[: rulebook.index(right)]
    assert before.rindex("{%- if frontend %}") > before.rindex("{%- endif %}")
    entry = " ".join((_TEMPLATE / "AGENTS.md").read_text(encoding="utf-8").split())
    assert f"{rule} `uv run terp guide business-rules`." in entry


def test_project_ships_a_seed() -> None:
    # `terp seed` runs app.seed:seed; the template provisions a first admin (so the app is
    # loginnable) plus demo rows through the audited services.
    seed = (_PROJECT / "app" / "seed.py.jinja").read_text()
    assert "def seed(session" in seed
    assert "UsersService" in seed
    assert "ensure_demo_user" in seed
    assert "Roles.ADMIN" in seed


def test_the_seed_holds_no_credential_and_the_budget_counts_nothing() -> None:
    # The seed is the template's and reaches an app on every update; the budget is the
    # app's and never does (`_skip_if_exists`). A marker in the seed therefore reached
    # every app rendered before it existed without the count that pays for it, and each
    # upgraded app needed a person to approve an exception for a line the framework wrote.
    # The seed asks for the framework's demo login (UsersService.ensure_demo_user), whose
    # password is counted once in terp-cap-auth's own budget and is not public API, so a
    # fresh render has no exception to count and no credential to import.
    from terp.capabilities.auth._demo import DEMO_PASSWORD
    from terp.core import PasswordPolicy

    seed = (_PROJECT / "app" / "seed.py.jinja").read_text(encoding="utf-8")
    assert "users.ensure_demo_user(session, email=_ADMIN_EMAIL" in seed
    assert "password=" not in seed
    assert "arch-allow-" not in seed
    assert DEMO_PASSWORD not in seed
    budget = json.loads((_PROJECT / "escape-hatch-budget.json").read_text(encoding="utf-8"))
    assert budget == {}
    # The seed's user is provisioned through the same policy a real sign-up meets.
    assert PasswordPolicy.default().violations(DEMO_PASSWORD) == []


def test_frontend_offers_the_seeded_dev_sign_in() -> None:
    # The login screen can one-click-fill the seeded dev credentials, but only in dev
    # builds: import.meta.env.DEV is statically false in production bundles, so the
    # credentials never ship. The email must match what app/seed.py provisions.
    main = (_PROJECT / "frontend" / "src" / "main.tsx.jinja").read_text()
    assert "devCredentials" in main
    assert "import.meta.env.DEV" in main
    seed = (_PROJECT / "app" / "seed.py.jinja").read_text()
    assert 'admin@example.test' in main
    assert 'admin@example.test' in seed
    # ...and the password the screen fills in is the one the seed provisions.
    from terp.capabilities.auth._demo import DEMO_PASSWORD

    assert f'password: "{DEMO_PASSWORD}"' in main


def test_project_ships_a_migration_drift_gate() -> None:
    # The generated repo's own suite runs the reusable drift check (upgrade a scratch
    # database, then alembic-check every history): a model edited without
    # `terp migrate make` fails the project's CI, not production. The consumer complement
    # of the monorepo's test_migrations_conformance drift test — without it, the
    # tables_have_migrations rule (a history exists) and the boot guard (nothing pending)
    # both pass while the live schema silently diverges from the model.
    gate = (_PROJECT / "tests" / "test_architecture.py.jinja").read_text()
    assert "assert_migrations_match_models" in gate
    assert "upgrade(" in gate


def test_project_gate_refuses_unmounted_modules() -> None:
    # App modules are mounted explicitly in app/main.py — a scaffolded module that
    # never gets added to the `modules` list serves zero routes while every other
    # check stays green (seen live: an agent-built module 404'd and was absent
    # from the exported contract). The generated suite must fail closed on it.
    composed = _PROJECT / "tests" / "test_composition.py"
    assert "def test_every_module_is_mounted" in composed.read_text()
    assert "add it to the `modules` list" in composed.read_text()
    # diff-mutation leaves out a module that runs the architecture gate. This test has to be in the
    # run: nothing else a fresh app has notices a change to the line that mounts a module.
    assert not _reads_the_source(composed)


def test_project_ships_frontend_boundary_lint() -> None:
    # The generated repo enforces frontend module boundaries (the analog of `terp check`): no
    # cross-module imports, no package internals, tokens-only styling, generated client only.
    assert (_PROJECT / "frontend" / "eslint.config.js").exists()
    package = (_PROJECT / "frontend" / "package.json.jinja").read_text()
    assert "@terpjs/eslint-boundaries" in package
    assert '"lint"' in package
    assert '"eslint"' in package


def test_project_ships_conformance_e2e() -> None:
    # The generated repo ships a Playwright conformance project (the base-profile auth/logout flows
    # from @terpjs/conformance) + a CI job that boots the workbench and runs it — the browser-level
    # complement to the type/build checks, ready to grow with the app's own module specs.
    conformance = _PROJECT / "conformance"
    assert (conformance / "playwright.config.ts").exists()
    assert (conformance / "tsconfig.json").exists()
    package = (conformance / "package.json.jinja").read_text()
    assert "@terpjs/conformance" in package
    assert "@playwright/test" in package
    spec = (conformance / "tests" / "auth.spec.ts").read_text()
    assert "@terpjs/conformance" in spec
    assert "logout" in spec
    # CI boots the workbench and runs the suite (the browser-level gate).
    ci = (_PROJECT / ".github" / "workflows" / "ci.yml.jinja").read_text()
    assert "playwright install" in ci
    assert "docker compose up" in ci


def test_template_route_table_matches_what_the_generator_emits() -> None:
    """The template ships a COMMITTED copy of a generated file, and a scaffolded app
    runs `terp routes --check` against it in its own CI — so a reworded generator and
    a stale template copy fail the app rather than the framework.

    That is exactly what happened: ADR 0096 added declared query-string keys and
    reworded the generator's header to name `useRouteSearch`, the template's copy kept
    the old wording, and three of the four layout presets went red in
    template-acceptance while every gate in this suite stayed green. The search table
    itself was never the problem — the generator omits it when no route declares keys,
    which is precisely so this file stays valid.

    Compared as the generator's own header literals rather than as a pasted copy, so
    the next rewording fails here, in seconds, instead of in a scaffolded app's CI.
    """
    codegen = _CODEGEN.read_text(encoding="utf-8")
    start = codegen.index("const HEADER = [")
    block = codegen[start : codegen.index("];", start)]
    literal = re.compile(r"""^\s*("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'),?\s*$""", re.M)
    header = [
        match.group(1)[1:-1].replace('\\"', '"').replace("\\'", "'")
        for match in literal.finditer(block)
    ]
    assert header, "could not read HEADER out of routes-codegen.js"
    assert header[-1].strip() == "interface TerpRouteTable {", (
        f"HEADER no longer ends by opening the route table: {header[-1]!r}"
    )

    table = (
        _PROJECT / "frontend/src/routes.gen.d.ts.jinja"
    ).read_text(encoding="utf-8").splitlines()
    assert table[: len(header)] == header, (
        "template/project/frontend/src/routes.gen.d.ts.jinja is stale against "
        "routes-codegen.js — re-render its header from the generator's HEADER"
    )
    # The module-less presets declare exactly one route and no search keys, so the
    # generator emits one entry and the two closes. `hub-all-capabilities` mounts more
    # and is excluded from the acceptance check for that reason.
    assert table[len(header) :] == [
        '    "/": Record<never, never>;',
        "  }",
        "}",
    ], f"unexpected route-table body: {table[len(header):]!r}"


# --------------------------------------------------------------------------- #
# The generated app's own documentation describes the app it actually is.
#
# This is the class of defect nothing else here can see. A scaffolded app carries
# prose about itself, and that prose is what an agent — or a developer who never
# installs any tool beyond this framework — reads to answer "how do I change the
# way this looks?". It rotted exactly that way: the framework grew from two
# palettes to five and three files kept saying two, while a fourth file in the
# same template said "this app ships three dark themes" four lines further down.
# --------------------------------------------------------------------------- #


def test_the_scaffolded_app_names_every_palette_it_actually_ships() -> None:
    """Both places a person looks: the entry point they open, and their AGENTS.md.

    Asserted against react-core's own THEMES rather than a list written here, so
    a sixth palette fails this instead of quietly making the docs wrong again.
    """
    palettes = _shipped_palettes()
    for name, path in (
        ("main.tsx.jinja", _PROJECT / "frontend" / "src" / "main.tsx.jinja"),
        ("AGENTS.md.jinja", _PROJECT / "AGENTS.md.jinja"),
    ):
        text = path.read_text(encoding="utf-8")
        missing = [palette for palette in palettes if palette not in text]
        assert not missing, (
            f"{name} does not name {missing}; a scaffolded app whose own docs list "
            f"fewer palettes than it ships sends its reader looking for a theme "
            f"switcher that is already there"
        )


def test_the_scaffolded_app_does_not_describe_itself_as_two_themed() -> None:
    """The specific sentences that were wrong, refused by shape.

    A positive check that every palette is NAMED does not catch a sentence that
    names them all and then says "both palettes" two lines later — the file would
    contain each name and still tell the reader there are two. So the phrasings
    that carried the claim are refused outright.
    """
    banned = (
        "both palettes",
        "both the light and dark",
        "light and dark palettes",
        "Dark/light theme",
        "(light / dark / system)",
        "(light/dark/system)",
    )
    for path in sorted(_PROJECT.rglob("*")):
        if not path.is_file() or path.suffix not in {".jinja", ".css", ".md", ".tsx", ".ts"}:
            continue
        content = path.read_text(encoding="utf-8", errors="ignore")
        for phrase in banned:
            assert phrase not in content, (
                f"{path.relative_to(_PROJECT)} says {phrase!r}; this framework ships "
                f"{len(_shipped_palettes())} palettes"
            )


def test_the_scaffold_documents_preferences_in_account_settings() -> None:
    shell = (_REACT_CORE / "AppShell.tsx").read_text(encoding="utf-8")
    menu = (_REACT_CORE / "UserMenu.tsx").read_text(encoding="utf-8")
    profile = (_REACT_CORE / "ProfileView.tsx").read_text(encoding="utf-8")
    for control in ("<ThemeToggle", "<LanguageSwitcher"):
        assert control in profile
        assert control not in shell and control not in menu
    agents = (_PROJECT / "AGENTS.md.jinja").read_text(encoding="utf-8")
    assert "account Settings" in agents and "/profile" in agents


def test_the_scaffolded_theme_overlay_belongs_to_the_app() -> None:
    """`theme.css` is the app's styling seam, and must read as one.

    It shipped titled "Studio-managed theme overlay" and explained itself entirely
    in terms of a product the developer may never install — so the one file that
    answers "where do I change the colours?" answered "somewhere else". A tool
    that generates it is a fact worth stating, and it is stated; it is not the
    file's identity.
    """
    overlay = (_PROJECT / "frontend" / "src" / "theme.css").read_text(encoding="utf-8")
    first_line = overlay.splitlines()[0]
    assert "Studio" not in first_line, (
        f"theme.css introduces itself as {first_line!r} — a developer with no such "
        f"tool must still read this as their own file"
    )
    assert "terp guide theming" in overlay, (
        "theme.css should point at the recipe that is always available"
    )
    # ADR 0225: it holds tokens, and says so before an author writes a rule the lint refuses.
    # The prose is one comment, so a sentence that wraps carries the next line's " * " with it.
    flat = " ".join(word for word in overlay.split() if word != "*")
    assert "It declares tokens and nothing else" in flat, "theme.css should say what it may hold"
    assert "The boundary lint reads this file" in flat, "theme.css should say the lint reads it"
    # ADR 0239: the lint measures its colours, and the examples are held to a corpus case it
    # measures (below). The prose says where each selector is shown, the state an app opens in
    # included, since that is where a colour under a palette's selector alone paints nothing.
    assert "measures the colours set here against every pairing the framework paints" in flat, (
        "theme.css should say the lint measures the colours it sets"
    )
    assert (
        "A token under :root is shown in every palette chosen by name, the high-contrast one "
        "included, so a colour there must reach its 7:1"
    ) in flat, "theme.css should say what a colour under :root has to reach"
    assert "It is also what the app shows on a light system before anyone picks a palette" in flat, (
        "theme.css should say where the app opens"
    )


_OVERLAY_EXAMPLES = (
    _TEMPLATE.parent / "packages/frontend/eslint-boundaries/corpus/frontend/token-contrast/compliant-03/src/theme.css"
)


def test_the_scaffolded_theme_overlay_shows_only_examples_the_lint_measured() -> None:
    """ADR 0239: the examples in the overlay's comment are what an agent copies into the file
    beneath it. They once showed a dark palette's brand colour that leaves the primary button's
    white label at 2.54:1, then only palettes' selectors, which paint nothing where a generated app
    opens: on "system", with no data-theme on <html>. So they are, exactly, the boundary lint's
    corpus case compliant-03, which the lint measures against the real palettes and
    tokenContrast.test.js holds to paint where an app opens. Mutation: change an example here or
    there, and this fails."""
    overlay = (_PROJECT / "frontend" / "src" / "theme.css").read_text(encoding="utf-8")
    examples = "".join(f"{line[5:]}\n" for line in overlay.splitlines() if line.startswith(" *   "))
    assert examples == _OVERLAY_EXAMPLES.read_text(encoding="utf-8"), (
        "theme.css's examples and the corpus case the lint measures them in "
        f"({_OVERLAY_EXAMPLES.relative_to(_TEMPLATE.parent)}) have drifted apart: change both"
    )


def _document_location_block(config: str) -> str:
    """The ``location /`` block that serves index.html (the SPA fallback).

    Sliced textually because the assertion below is specifically about *where* in
    the file the headers sit: nginx applies ``add_header`` from an outer level only
    when the block declares none of its own, so a header on the ``server`` block is
    not a header on this response.
    """
    start = config.index("location / {")
    return config[start : config.index("}", start)]


def test_frontend_serves_document_security_headers() -> None:
    # The SPA document, not the API, is where these decide anything: a CSP on a JSON
    # response governs subresources a JSON body never loads and framing it cannot
    # suffer, while the header on the HTML document decides whether a third-party
    # script may execute, whether the app may be framed, and where it may connect.
    # nginx serves that document, and shipped no security headers on it at all.
    #
    # Asserted *inside* the document location on purpose. Hoisting these to the
    # server block is the obvious DRY refactor and it silently breaks the control —
    # measured against a real nginx, the document then carries Cache-Control alone,
    # because both content locations declare add_header of their own and nginx drops
    # every inherited one. This test is what stops that refactor landing.
    for config in (
        _PROJECT / "frontend" / "nginx.conf",
        pathlib.Path(__file__).resolve().parents[2] / "apps/example/frontend/nginx.conf",
    ):
        document = _document_location_block(config.read_text(encoding="utf-8"))
        for header, expected in (
            ("Content-Security-Policy", "frame-ancestors 'none'"),
            ("X-Content-Type-Options", "nosniff"),
            ("Referrer-Policy", "no-referrer"),
            ("Cross-Origin-Opener-Policy", "same-origin"),
        ):
            assert header in document, f"{config.name}: no {header} on the document"
            assert expected in document, f"{config.name}: {header} lost {expected!r}"
        # No 'unsafe-inline' anywhere. react-core delivers its token stylesheet
        # through adoptedStyleSheets, which CSP does not govern, so nothing on the
        # page needs the keyword — and it cannot be reintroduced for styles without
        # also permitting any other inline stylesheet an injection may add.
        csp = document[document.index("Content-Security-Policy") :]
        csp = csp[: csp.index("always;")]
        assert "script-src 'self';" in csp, f"{config.name}: script-src is not exactly 'self'"
        assert "style-src 'self';" in csp, f"{config.name}: style-src is not exactly 'self'"
        assert "'unsafe-inline'" not in csp, (
            f"{config.name}: 'unsafe-inline' is back in the policy — react-core's "
            "adopted stylesheet means no part of the page requires it"
        )


def test_every_location_that_serves_a_file_carries_the_policy() -> None:
    """The document location is not the only one that answers with a document. ``/assets/``
    declares ``Cache-Control``, so nginx drops every header it would have inherited, and an
    SVG under it, opened on its own, runs the script it holds with no policy at all. So each
    location that serves a file carries the document headers itself, read as nginx reads the
    file; ``/api/`` proxies, and the API sets its own."""
    from tests.architecture import nginx_config

    for config in (
        _PROJECT / "frontend" / "nginx.conf",
        pathlib.Path(__file__).resolve().parents[2] / "apps/example/frontend/nginx.conf",
    ):
        lacking = nginx_config.unheaded_file_locations(config.read_text(encoding="utf-8"))
        assert lacking == {"location /assets/": [], "location /": []}, (config, lacking)


def test_dev_server_holds_the_same_origin_rules_as_production() -> None:
    # Production serves a strict policy; a dev server with none means a
    # CSP-incompatible pattern — an agent reaching for a CDN chart library is the
    # motivating case — works all the way to deploy before anything objects. The
    # dev policy therefore keeps production's *origin* rules exactly, and relaxes
    # only what Vite's own machinery forces: the Fast Refresh preamble is an
    # inline script and imported CSS arrives as an injected <style>.
    #
    # Measured against a running dev server rather than assumed: a CDN script, an
    # external stylesheet and a cross-origin fetch are each refused, and HMR still
    # reports "[vite] connected." under `connect-src 'self'` with no `ws:`.
    for config in (
        _PROJECT / "frontend" / "vite.config.ts",
        pathlib.Path(__file__).resolve().parents[2] / "apps/example/frontend/vite.config.ts",
    ):
        source = config.read_text(encoding="utf-8")
        assert "Content-Security-Policy" in source, f"{config}: dev server sets no policy"
        policy = source[source.index("devContentSecurityPolicy = [") :]
        policy = policy[: policy.index("].join")]

        for directive in (
            '"default-src \'self\'"',
            '"connect-src \'self\'"',
            '"object-src \'none\'"',
        ):
            assert directive in policy, f"{config}: dev policy is missing {directive}"

        # `frame-ancestors` is the one directive that is not a literal here, because
        # it is the one a preview workbench may be granted (ADR 0107). It still has
        # to arrive through the validating helper rather than from a literal or a
        # raw read — test_the_dev_server_is_framed_only_by_declared_origins is
        # where that is held.
        assert "frame-ancestors ${declaredFrameAncestors(" in policy, (
            f"{config}: frame-ancestors is not the declared-origins form"
        )

        # `connect-src` must not widen to a scheme: 'self' already covers the HMR
        # socket, and `ws:` would allow a socket to any host.
        assert "ws:" not in policy, f"{config}: connect-src widened to ws: — 'self' suffices"

        # No third-party origin, and no wildcard, anywhere in the dev policy: the
        # whole point is that dev refuses what production refuses.
        assert "http://" not in policy and "https://" not in policy, (
            f"{config}: a third-party origin is allowed in dev but not in production"
        )
        assert "*" not in policy, f"{config}: a wildcard origin defeats the parity"

        # The two dev-only relaxations, and *only* those two.
        relaxed = [
            line.split('"')[1]
            for line in policy.splitlines()
            if "'unsafe-inline'" in line and line.strip().startswith('"')
        ]
        assert sorted(relaxed) == [
            "script-src 'self' 'unsafe-inline'",
            "style-src 'self' 'unsafe-inline'",
        ], f"{config}: 'unsafe-inline' reaches directives beyond script/style: {relaxed}"
        assert "'unsafe-eval'" not in policy, f"{config}: 'unsafe-eval' is never needed here"


#: The two renderings of one dev-server decision. Kept in lockstep by
#: test_both_dev_server_policies_are_the_same_bytes.
_VITE_CONFIGS = (
    _PROJECT / "frontend" / "vite.config.ts",
    pathlib.Path(__file__).resolve().parents[2] / "apps/example/frontend/vite.config.ts",
)


def _framing_region(source: str) -> str:
    """The framing helper plus the policy array — everything that decides the header."""
    start = source.index("const FRAME_ANCESTOR_ORIGIN")
    end = source.index('].join("; ");') + len('].join("; ");')
    return source[start:end]


def _headers_region(source: str) -> str:
    """The dev server's response headers: the policy, and the rule that stops a
    browser reusing it after it changes."""
    start = source.index("headers: {")
    return source[start : source.index("}", start) + 1]


def test_the_dev_server_is_framed_only_by_declared_origins() -> None:
    # A Terp app is not framed: production says `frame-ancestors 'none'` and so
    # does this dev server, until a workbench DECLARES the origins that preview it
    # (ADR 0107). They can never be literals in a template — they are deployment
    # facts, a laptop's http://localhost:8420, a client's proxied HTTPS name — and
    # a hardcoded 'none' locks every workbench out with a blank pane, which is the
    # regression that put this test here.
    #
    # A LIST, deliberately, and that is a revision: this shipped accepting one
    # origin, on the reasoning that a preview has one embedder. One WORKBENCH has
    # several names — the same machine is `localhost`, `127.0.0.1`, its hostname
    # and a LAN address — and a browser compares exact strings, so a correctly
    # configured app still refused whoever's address bar said another spelling.
    #
    # Chromium's half was MEASURED, not reasoned about: with two of three embedder
    # origins listed, both listed ones frame and the third is still blocked; unset
    # gives ERR_BLOCKED_BY_RESPONSE. ADR 0107 records the runs.
    for config in _VITE_CONFIGS:
        source = config.read_text(encoding="utf-8")
        region = _framing_region(source)

        # Fails closed on nothing at all...
        assert 'if (!value) return "\'none\'";' in region, (
            f"{config}: an unset TERP_DEV_FRAME_ANCESTORS no longer defaults to 'none'"
        )
        # ...and refuses the WHOLE value when any single element is bad. Dropping
        # the bad one and applying the rest is the failure that looks fine until
        # the origin you needed is the one silently skipped.
        assert "const bad = origins.find(" in region and "if (bad !== undefined)" in region, (
            f"{config}: a bad element no longer refuses the whole value"
        )
        assert "refuse(" in region, f"{config}: the refusal path is gone"

        # Bounded, so a runaway value cannot become a page of origins.
        assert "FRAME_ANCESTOR_LIMIT" in region, f"{config}: the list is unbounded"
        assert "origins.length > FRAME_ANCESTOR_LIMIT" in region, (
            f"{config}: nothing enforces the cap"
        )

        # Each element anchored at both ends. Unanchored, an element carrying a
        # trailing "; script-src *" would match and be forwarded into a header
        # this file assembles by joining on "; " — the directive would land whole.
        pattern = region[region.index("/^") : region.index("$/") + 2]
        assert pattern.startswith("/^") and pattern.endswith("$/"), (
            f"{config}: the origin pattern is not anchored: {pattern}"
        )
        # The pattern matches ONE origin; the split is what makes a list. A space
        # or a wildcard inside the pattern would let one element be several, or
        # any origin at all.
        for forbidden in (" ", "*", ";"):
            assert forbidden not in pattern, (
                f"{config}: the per-element pattern admits {forbidden!r}, so one "
                f"element could be a list, a wildcard or a directive: {pattern}"
            )

        # The raw variable reaches the header ONLY through the helper. A second,
        # unvalidated read is how this gets bypassed while everything above passes.
        assert source.count("process.env.TERP_DEV_FRAME_ANCESTORS") == 1, (
            f"{config}: TERP_DEV_FRAME_ANCESTORS is read more than once — one of "
            "those reads does not go through the validating helper"
        )
        assert "declaredFrameAncestors(process.env.TERP_DEV_FRAME_ANCESTORS)" in source, (
            f"{config}: the variable does not pass through declaredFrameAncestors"
        )


def test_both_dev_server_policies_are_the_same_bytes() -> None:
    # Two renderings of one decision, and only one of them can be measured in a
    # browser: the example app is a workspace member with vite installed, while the
    # template is a copier source whose imports do not resolve. Byte identity is
    # what turns the measurement of the one into an assertion about the other —
    # without it the template could drift back to a hardcoded 'none' and every
    # other test here would still pass on the example.
    # Both regions that decide what a browser enforces: the policy itself, and the
    # header block that carries it plus the cache rule. The cache rule was outside
    # this check when it landed, and a mutation that changed it in ONE copy passed —
    # which is the whole failure this test exists to prevent, one directive over.
    for region in (_framing_region, _headers_region):
        template, example = (
            region(config.read_text(encoding="utf-8")) for config in _VITE_CONFIGS
        )
        assert template == example, (
            f"the template and example dev-server configs have drifted in "
            f"{region.__name__}; they must stay byte-identical so one measured run "
            "covers both"
        )


def test_the_dev_policy_is_never_served_from_cache() -> None:
    # `no-store`, and specifically not `no-cache`. This was a live defect, not a
    # theoretical one: `no-cache` means "revalidate before reusing", so the browser
    # stores the response, Vite answers the revalidation with a bare 304, and RFC
    # 9111 keeps the headers a 304 omits — so the browser keeps enforcing the CSP
    # it saved earlier. The ETag comes from the document body, which does not change
    # when the policy does, so the stale policy is reused indefinitely.
    #
    # MEASURED, both ways, against a server reproducing Vite's shape (body-derived
    # ETag, bare 304) with the policy flipped from deny to allow while the body
    # stayed identical:
    #
    #   Cache-Control: no-cache  -> after the change, STILL BLOCKED
    #   Cache-Control: no-store  -> after the change, framed
    #
    # That first row is a person having upgraded their app and still being told the
    # preview cannot be embedded, in one browser and not another. A security header
    # whose cache key does not include the header must not be cacheable at all.
    for config in _VITE_CONFIGS:
        source = config.read_text(encoding="utf-8")
        headers = source[source.index("headers: {") :]
        headers = headers[: headers.index("}")]
        assert '"Cache-Control": "no-store"' in headers, (
            f"{config}: the dev server must send Cache-Control: no-store, or a "
            "policy change is not seen by a browser that visited before it"
        )
        assert "no-cache" not in headers, (
            f"{config}: no-cache still stores the response — that is the defect, "
            "not the fix"
        )
        # Same header block carries the policy, so neither can be moved out from
        # under the other without this failing.
        assert '"Content-Security-Policy": devContentSecurityPolicy' in headers, (
            f"{config}: the policy left the header block the cache rule guards"
        )


def test_the_style_cascade_is_three_layers_in_one_order() -> None:
    """tokens.css, then the house style, then the app's own — and the order IS the design.

    The middle layer exists so a styling tool has an address of its own. Before it, such a
    tool had to write `theme.css`, the file the template hands the app as "simply yours" —
    so an organisation-wide rollout and an app's own tweak were the same bytes, and one of
    them always lost. With three layers the house can restyle every app it manages without
    touching a file the app owns, and an app departs from the house style by declaring the
    token in `theme.css`, which nothing takes back.
    """
    main = (_PROJECT / "frontend/src/main.tsx.jinja").read_text(encoding="utf-8")
    order = [
        main.index('import "@terpjs/contract/tokens.css"'),
        main.index('import "./house-style.css"'),
        main.index('import "./theme.css"'),
    ]
    assert order == sorted(order), "the cascade order decides which layer wins"
    assert (_PROJECT / "frontend/src/house-style.css").is_file()


def test_the_template_never_restores_a_file_that_carries_the_app_s_own_content() -> None:
    """`copier recopy --overwrite` runs on the Studio's legacy-migration path.

    Every file listed here would otherwise be replaced by the template's empty version:
    the two stylesheets revert every token the app or its house style set, and the layout
    contract un-declares the palette, the shell shape and the navigation groups at once —
    silently, with nothing in the diff that explains why the app went back to defaults.
    """
    config = (_TEMPLATE / "copier.yml").read_text(encoding="utf-8")
    skipped = {
        line.strip().removeprefix("- ").strip()
        for line in config.splitlines()
        if line.strip().startswith("- ")
    }
    for owned in (
        "frontend/src/theme.css",
        "frontend/src/house-style.css",
        "frontend/layout-contract.json",
    ):
        assert owned in skipped, f"{owned} would be restored over the app's own content"


def test_the_agent_rulebook_sends_edits_to_the_app_s_own_layer() -> None:
    """The agent writes most of the code, and its rulebook is the primary interface.

    It must name house-style.css as off limits: an agent that "fixes" a colour there has
    its work deleted by the next rollout, with no error and nothing to learn from.
    """
    rulebook = (_PROJECT / "AGENTS.md.jinja").read_text(encoding="utf-8")
    assert "Never edit `frontend/src/house-style.css`" in rulebook
    assert "theme.css" in rulebook


def test_both_rulebooks_say_the_lint_measures_the_colours_an_app_sets() -> None:
    """ADR 0239: an agent that moves a colour meets the contrast refusal in its lint run, and the
    rulebook it reads first is where it learns that the colour is measured in every palette, that
    a colour under :root reaches all of them and the light system an app opens on, and where the
    dark one takes its colour. Mutation: drop either copy's sentence, and this fails."""
    app = " ".join((_PROJECT / "AGENTS.md.jinja").read_text(encoding="utf-8").split())
    assert "the lint measures that: it refuses a colour in `theme.css` or `house-style.css`" in app
    assert (
        "A colour under `:root` is shown in every palette chosen by name, the high-contrast one's 7:1 "
        "included, and on a light system before anyone picks one"
    ) in app
    assert "`:root:not([data-theme])` inside `@media (prefers-color-scheme: dark)`" in app
    template = " ".join((_PROJECT.parent / "AGENTS.md").read_text(encoding="utf-8").split())
    assert "measures each colour it sets against every pairing the palettes paint" in template


# --------------------------------------------------------------------------- #
# the workspace and the template share one TypeScript
# --------------------------------------------------------------------------- #
def _typescript_ranges() -> dict[str, str]:
    """Every ``typescript`` devDependency range in the repo, by manifest path.

    Reads both spellings: the workspace's plain ``package.json`` files and the
    template's ``.jinja`` ones. The jinja manifests are ordinary JSON in the places
    that matter here (the dependency blocks carry no template expressions), so the
    range is read with the same regex rather than by rendering the template.
    """
    root = pathlib.Path(__file__).resolve().parents[2]
    manifests = [
        root / "apps" / "example" / "frontend" / "package.json",
        root / "apps" / "workbench" / "package.json",
        *sorted((root / "packages" / "frontend").glob("*/package.json")),
        *sorted((root / "template" / "project").rglob("package.json.jinja")),
    ]
    found: dict[str, str] = {}
    for path in manifests:
        match = re.search(r'"typescript":\s*"([^"]+)"', path.read_text(encoding="utf-8"))
        if match:
            found[str(path.relative_to(root).as_posix())] = match.group(1)
    return found


def test_the_workspace_and_the_template_pin_one_typescript() -> None:
    """One TypeScript across the workspace and the generated app, or neither is tested.

    ``@terpjs/contract`` ships the ``terp routes`` generator, and that generator reads an
    app's module manifests through the **TypeScript compiler API** —
    ``ts.createSourceFile``, ``ts.ScriptTarget``, ``ts.ScriptKind``. A major TypeScript
    bump is therefore a breaking change to a shipped tool, not a devDependency detail.

    The gap this closes is specific and was not hypothetical. Dependabot groups the
    frontend dependencies and raises the ranges in every ``package.json`` it can see; it
    cannot see ``package.json.jinja``, because that is not a manifest. So a major bump
    moved the whole workspace while the template — the thing a generated app actually
    installs — stayed behind, and the two disagreed with nothing to say so. The break
    surfaced as fifteen red tests in a job the Python gate does not run, on ``main``,
    after the merge.

    Equality across both spellings is the assertion because the template is what a
    generated app gets: a workspace that has moved ahead of it is testing a toolchain no
    user has, and a template ahead of the workspace ships an untested one.
    """
    ranges = _typescript_ranges()
    assert len(ranges) >= 6, (
        f"expected the workspace and template manifests to declare typescript; found "
        f"{sorted(ranges)} — if a manifest was renamed, this list must follow it"
    )
    assert len(set(ranges.values())) == 1, (
        "the workspace and the generated app must install one TypeScript, because "
        "`terp routes` is written against the compiler API and a major bump breaks it: "
        f"{json.dumps(ranges, indent=2, sort_keys=True)}"
    )


# --------------------------------------------------------------------------- #
# the openapi-typescript override lasts exactly as long as its reason
# --------------------------------------------------------------------------- #
#: The TypeScript peer range openapi-typescript declared when the override went in.
#: It does not admit 6, so without the override a generated app's ``npm install``
#: fails with ERESOLVE before anything runs.
_OPENAPI_TYPESCRIPT_PEER_WITHOUT_6 = "^5.x"


def test_the_openapi_typescript_override_lasts_only_as_long_as_its_reason() -> None:
    """The override is held to the peer range that made it necessary, in both directions.

    Every generated app runs ``openapi-typescript`` as its ``generate`` script, and the
    release the workspace locks declares ``typescript: ^5.x``. Its output does not
    depend on the compiler being 5: on 6.0 it writes the same ``schema.d.ts`` byte for
    byte. So both manifests tell npm to give it the project's own TypeScript, scoped to
    that one package rather than ``legacy-peer-deps`` for the whole tree.

    Without the override the two manifests fail differently, and only one of them
    loudly. The generated app's install refuses outright. The workspace installs, but
    it hoists a second TypeScript at the root for openapi-typescript, and
    typescript-eslint resolves that one instead of the workspace's own: the boundary
    linter then parses a different TypeScript from the one the build compiles, and
    nothing says so. That is why the lockfile has to resolve exactly one.

    The override is a debt with a known end. When the locked openapi-typescript
    declares anything other than the recorded range, this fails and says what to delete,
    so the override cannot outlive its reason unnoticed.
    """
    root = pathlib.Path(__file__).resolve().parents[2]
    lock = json.loads((root / "package-lock.json").read_text(encoding="utf-8"))["packages"]
    peer = lock["node_modules/openapi-typescript"]["peerDependencies"]["typescript"]
    assert peer == _OPENAPI_TYPESCRIPT_PEER_WITHOUT_6, (
        f"openapi-typescript now declares `typescript: {peer}`. If that admits the "
        "workspace's TypeScript, the override has outlived its reason: delete the "
        "`openapi-typescript` entry from `overrides` in package.json and in "
        "template/project/frontend/package.json.jinja, and this test with it. If it does "
        "not, record the new range in _OPENAPI_TYPESCRIPT_PEER_WITHOUT_6."
    )

    (typescript,) = set(_typescript_ranges().values())
    workspace = json.loads((root / "package.json").read_text(encoding="utf-8"))
    template = json.loads(
        (_PROJECT / "frontend" / "package.json.jinja").read_text(encoding="utf-8")
    )
    # The workspace root declares no TypeScript of its own, so `$typescript` has nothing
    # to resolve there; it names the range the workspaces share instead.
    assert workspace["overrides"].get("openapi-typescript") == {"typescript": typescript}, (
        "the workspace root must give openapi-typescript the workspaces' own TypeScript "
        f"({typescript}), or npm hoists a second one that typescript-eslint picks up"
    )
    assert template["overrides"].get("openapi-typescript") == {"typescript": "$typescript"}, (
        "a generated app must give openapi-typescript its own TypeScript, or its "
        "`npm install` fails with ERESOLVE"
    )

    resolved = {
        entry["version"]
        for path, entry in lock.items()
        if path == "node_modules/typescript" or path.endswith("/node_modules/typescript")
    }
    assert len(resolved) == 1, (
        f"the workspace lockfile resolves more than one TypeScript ({sorted(resolved)}), "
        "so the linter and the build are not reading the same compiler"
    )


# --------------------------------------------------------------------------- #
# a default that is right for production is not automatically right for the dev
# stack the template also ships (ADR 0143)
# --------------------------------------------------------------------------- #
#: The frontend answer's blocks in the control plane seed (ADR 0202): the one place the
#: seed is Jinja, resolved here the way copier resolves it so the rest parses as Python.
_FRONTEND_BLOCK = re.compile(
    r"\s*\{%- if (?P<negated>not )?frontend %\}(?P<body>.*?)\s*\{%- endif %\}", re.DOTALL
)


def _control_plane_source(*, frontend: bool = True) -> str:
    """The template's control plane as copier renders it for the *frontend* answer."""
    text = (_PROJECT / "control_plane" / "__init__.py.jinja").read_text(encoding="utf-8")
    resolved = _FRONTEND_BLOCK.sub(
        lambda m: m.group("body") if frontend != bool(m.group("negated")) else "", text
    )
    assert "{%" not in resolved, "a Jinja construct other than a frontend block"
    return resolved


def _control_plane_security_kwarg(name: str, *, frontend: bool = True) -> ast.expr:
    """The `SecurityConfig(...)` keyword *name* as declared by the template, as an AST."""
    import ast as _ast

    source = _control_plane_source(frontend=frontend)
    found = [
        keyword.value
        for node in _ast.walk(_ast.parse(source))
        if isinstance(node, _ast.Call)
        for keyword in node.keywords
        if keyword.arg == name
    ]
    assert len(found) == 1, f"expected one {name} declaration, found {len(found)}"
    return found[0]


def test_template_trusts_a_proxy_hop_only_where_a_proxy_is_the_only_way_in() -> None:
    """`trusted_proxy_hops` follows the stack, because the two stacks differ.

    Production publishes only `web`; `api` has no port, so nginx is the only way in and
    one hop must be trusted or every caller collapses onto the proxy's address. The DEV
    compose publishes `api` directly on `${API_PORT}` *as well as* running `web`, so a
    request can arrive having passed no proxy at all — and a trusted hop there lets that
    caller write their own `X-Forwarded-For`. That is not only an escape from their own
    rate-limit bucket: it attributes their requests to somebody else's address, which
    poisons the login lockout and the OIDC callback throttle with it.

    This shipped as a flat `trusted_proxy_hops=1` whose comment reasoned only about
    `docker-compose.prod.yml` and offered "set it to 0 if you remove `web` and expose the
    API directly" as the escape — a condition that does not describe the dev stack, where
    `web` is present AND the API is exposed directly. Asserted on the shape rather than by
    substring: the same conditional spelling appears elsewhere in this file, so a
    substring assertion here is satisfied by the wrong line (that mistake was made once
    already, in a consumer, and found by mutating the source and watching the test pass).
    """
    import ast as _ast

    hops = _control_plane_security_kwarg("trusted_proxy_hops")
    assert isinstance(hops, _ast.IfExp), (
        "trusted_proxy_hops must follow the environment; a flat number trusts a hop in "
        "the dev stack, which publishes the API directly alongside the proxy"
    )
    assert "is_production" in _ast.unparse(hops.test)
    assert _ast.unparse(hops.body) == "1", "production is behind exactly one proxy"
    assert _ast.unparse(hops.orelse) == "0", (
        "everywhere else must take the platform default of 0 — an undeclared forwarding "
        "header is attacker-supplied"
    )

    # The premise the production side rests on: `api` really does publish no port there.
    # Read through the frontend answer (ADR 0202): the api-only render publishes it, and
    # that render trusts no hop at all, which the next test holds.
    from tests.architecture.deployment_fixtures import template_profile

    prod = template_profile()
    api_block = prod.split("\n  api:", 1)[1].split("\n  web:", 1)[0]
    assert "ports:" not in api_block, (
        "docker-compose.prod.yml now publishes the API directly, so nginx is no longer "
        "the only way in and trusted_proxy_hops=1 is no longer safe there"
    )
    # ...and the premise the dev side rests on.
    dev = (_PROJECT / "docker-compose.yml.jinja").read_text(encoding="utf-8")
    dev_api = dev.split("\n  api:", 1)[1].split("\n  web:", 1)[0]
    assert "ports:" in dev_api, (
        "the dev stack no longer publishes the API directly; if that is deliberate, the "
        "hop count can be simplified — but check the reasoning above first"
    )



def test_an_api_only_app_trusts_no_proxy_hop_because_nothing_in_its_profile_proxies() -> None:
    """ADR 0202 decision 3: the api-only render publishes `api` directly in production too,
    so a trusted hop there would let any caller write their own `X-Forwarded-For`."""
    import ast as _ast

    from tests.architecture.deployment_fixtures import template_profile

    hops = _control_plane_security_kwarg("trusted_proxy_hops", frontend=False)
    assert _ast.unparse(hops) == "0", "an api-only app has no proxy of its own to trust"
    prod = template_profile(frontend=False)
    assert "\n  web:" not in prod
    api_block = prod.split("\n  api:", 1)[1].split("\nvolumes:", 1)[0]
    assert '- "${TERP_BIND_ADDRESS:-127.0.0.1}:${API_PORT:-23200}:8000"' in api_block, "the api is the only way in"

def test_template_gives_the_credential_family_a_bucket_its_own_suite_can_finish_in() -> None:
    """The shipped conformance helper signs in for real, once per spec.

    `@terpjs/conformance`'s `login()` drives the real login screen, so a growing suite
    means a growing number of real `POST /auth/login` calls from one CI address — against
    `RateLimit.credentials()`, thirty a minute, in its own bucket (ADR 0138/0140). Thirty
    is the right production number and is entirely about cost: both credential routes run
    a memory-hard Argon2 on the miss path, making them the cheapest place on the surface
    to spend CPU. It is the wrong number for the suite this template ships the harness for.

    The app's general `rate_limit` cannot absorb it — an override-matched path is counted
    in that override's own bucket (ADR 0115), which is the whole point of the design. So
    the credential family needs its own non-production number, and production must declare
    none so it keeps tracking whatever the platform sets.

    This is the consumer-visible half of audit finding H3, whose recommendation was
    literally "ship `rate_limit_overrides` defaults for the auth mount — the mechanism
    exists and nothing currently uses it". It went unnoticed because this repository's own
    example app ships ONE auth spec: too small a suite to trip its own limit, where a real
    consumer's is not.
    """
    import ast as _ast

    overrides = _control_plane_security_kwarg("rate_limit_overrides")
    assert isinstance(overrides, _ast.IfExp), (
        "rate_limit_overrides must be conditional; an unconditional value hands the "
        "development credential limit to production"
    )
    assert "is_production" in _ast.unparse(overrides.test)
    assert isinstance(overrides.body, _ast.Tuple) and not overrides.body.elts, (
        "production must declare NO override, so the auth mount keeps the platform's "
        "RateLimit.credentials() instead of a number pinned in a generated app"
    )
    rendered = _ast.unparse(overrides.orelse)
    for route in ("/api/v1/auth/login", "/api/v1/auth/token"):
        assert route in rendered, f"the override must name {route} exactly"
    assert "'/api/v1/auth'" not in rendered and '"/api/v1/auth"' not in rendered, (
        "keyed per route, not on the mount: a mount key would also cover /refresh, which "
        "ADR 0140 exempts on purpose — it rotates a cookie for the price of a query and "
        "TerpProvider posts to it on every mount, so its volume tracks page loads"
    )
    assert "NON_PRODUCTION_CREDENTIAL_RATE_LIMIT" in rendered

    source = _control_plane_source()
    limit = [
        node
        for node in _ast.walk(_ast.parse(source))
        if isinstance(node, _ast.Assign)
        and any(
            isinstance(t, _ast.Name) and t.id == "NON_PRODUCTION_CREDENTIAL_RATE_LIMIT"
            for t in node.targets
        )
    ]
    assert len(limit) == 1
    requests = [
        keyword.value
        for keyword in limit[0].value.keywords  # type: ignore[union-attr]
        if keyword.arg == "requests"
    ]
    assert requests and _ast.literal_eval(requests[0]) > RateLimit.credentials().requests, (
        "the non-production credential limit must be looser than the platform's, or it "
        "buys the generated app nothing"
    )


# --------------------------------------------------------------------------- #
# The workflow every generated app inherits                                     #
# --------------------------------------------------------------------------- #
#
# This file is the single artifact that reaches every consumer, so a weakness in it
# scales in the wrong direction: the more apps, the more copies, each already checked
# in and rarely re-read again. The framework's own CI verifies its gitleaks download
# against a pinned SHA256 and SHA-pins every action; the template shipped neither, so
# the mandate this platform sells was inverted in the one place it travels furthest —
# the unsafe path was the default, it was not greppable, and it carried no budget entry.

_FRAMEWORK_CI = pathlib.Path(__file__).resolve().parents[2] / ".github/workflows/ci.yml"
_TEMPLATE_CI = _PROJECT / ".github/workflows/ci.yml.jinja"

#: `uses: owner/repo@<40 hex>` — a tag is a pointer its owner can move, and moving it
#: changes what runs inside a client's CI with the client's repository checked out.
_PINNED_USES = re.compile(r"uses:\s*\S+@[0-9a-f]{40}\b")
_ANY_USES = re.compile(r"^\s*(?:-\s*)?uses:\s*(\S+)", re.M)


def _gitleaks_literals(text: str) -> tuple[str | None, str | None]:
    version = re.search(r'GITLEAKS_VERSION:\s*"([^"]+)"', text)
    digest = re.search(r'GITLEAKS_SHA256:\s*"([0-9a-f]{64})"', text)
    return (version.group(1) if version else None, digest.group(1) if digest else None)


def test_the_generated_workflow_pins_every_action_by_digest() -> None:
    floating = [
        f"{number}: {match.group(1)}"
        for number, line in enumerate(_TEMPLATE_CI.read_text(encoding="utf-8").splitlines(), 1)
        if (match := _ANY_USES.match(line)) and not _PINNED_USES.search(line)
    ]
    assert floating == [], (
        "the workflow every generated app inherits references these actions by a movable "
        f"tag: {floating} — pin as `owner/repo@<sha> # vX.Y.Z`. This is the one artifact "
        "that scales with the number of clients, so it gets the posture this repository "
        "applies to itself, not a weaker one"
    )


def test_the_generated_app_ships_an_updater_for_those_pins() -> None:
    """Pinning without an updater trades a live supply-chain risk for a stale one, and
    a generated app is long-lived by definition — nobody hand-bumps a digest they have
    never looked at."""
    config = _PROJECT / ".github/dependabot.yml.jinja"
    assert config.is_file(), (
        "the template pins every action by digest and ships nothing to move those pins "
        "forward — every generated app would freeze its actions at the day it was rendered"
    )
    text = config.read_text(encoding="utf-8")
    for ecosystem in ("github-actions", "pip", "npm"):
        assert f"package-ecosystem: {ecosystem}" in text, (
            f"a generated app ships a {ecosystem} surface that nothing updates"
        )
    # Changed on purpose by ADR 0187 decision 4: the production images' bases are pinned by
    # digest from terp-arch's base-image table and moved by a framework release, so under
    # "build": "generated" a Dependabot pull request against them would edit a generated
    # file, which `terp verify --only generated` refuses. Removed for every app, never
    # conditionally: an adoption does not re-render this file until the next update.
    assert "package-ecosystem: docker" not in text
    assert "There is no `docker` entry, on purpose (ADR 0187)" in text


def test_the_generated_app_s_updater_holds_back_the_typescript_major_the_framework_does() -> None:
    """A TypeScript major the framework cannot take is one the generated app cannot take.

    The app's frontend updates arrive as one grouped pull request, and a group is
    all-or-nothing: a TypeScript major outside typescript-eslint's peer range fails the
    whole install, so every routine update in the group fails with it, every week. This
    repository ignores that major for exactly that reason; the app it generates runs the
    same linter on the same TypeScript, so it carries the same ignore.
    """
    root = pathlib.Path(__file__).resolve().parents[2]
    ignore = (
        "      - dependency-name: typescript\n"
        '        update-types: ["version-update:semver-major"]\n'
    )
    assert ignore in (root / ".github" / "dependabot.yml").read_text(encoding="utf-8"), (
        "this test mirrors the framework's own TypeScript ignore; if that was lifted, "
        "lift the template's with it and retire this test"
    )
    assert ignore in (_PROJECT / ".github" / "dependabot.yml.jinja").read_text(encoding="utf-8"), (
        "a generated app's grouped frontend update would carry a TypeScript major its "
        "boundary linter cannot install, and fail every week with everything in it"
    )


#: The updater's Playwright ignore, line for line as apps that pinned Playwright by hand
#: already carry it: `copier update` merges a change both sides made alike.
_PLAYWRIGHT_IGNORE = (
    "    ignore:\n"
    '      - dependency-name: "@playwright/test"\n'
    "      - dependency-name: playwright\n"
    "      - dependency-name: playwright-core\n"
)


def test_the_conformance_suite_pins_the_playwright_whose_browser_its_runner_carries() -> None:
    """The suite runs with a browser it did not download, so it asks for one Playwright release.

    Playwright looks for the browser build its own release names, and a test run downloads
    none. Terp Studio runs the suite with the Chromium of exactly one release, baked into its
    image, so the range this manifest used to carry resolved to the newest release npm had,
    whose browser was not there, and every test failed. Studio's image follows this pin;
    the two move together, this one first.

    Dependabot would lift the pin above the image within a week, so the app's updater leaves
    Playwright alone, and its comment names the pinned version, held to it here so a bump
    cannot leave the comment behind.
    """
    package = json.loads((_PROJECT / "conformance" / "package.json.jinja").read_text(encoding="utf-8"))
    pin = package["devDependencies"]["@playwright/test"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", pin), (
        f'conformance/package.json asks for "@playwright/test": "{pin}". A range resolves to '
        "the newest release, whose browser a runner that bakes one release does not have; pin "
        "the one Terp Studio bakes, exactly"
    )
    updater = (_PROJECT / ".github" / "dependabot.yml.jinja").read_text(encoding="utf-8")
    # The /conformance entry alone: from its directory to the next entry, or to the end.
    after = updater.split("directory: /conformance\n", 1)[1]
    conformance = after.split("\n  - package-ecosystem:", 1)[0]
    assert _PLAYWRIGHT_IGNORE in conformance, (
        "the generated app's updater would lift Playwright above the browser its runner carries"
    )
    comment = " ".join(
        line.strip().lstrip("#").strip()
        for line in conformance.splitlines()
        if line.strip().startswith("#")
    )
    assert f"pins that release exactly ({pin})" in comment, (
        f"the updater's comment names another Playwright than the pin ({pin}); move them together"
    )


#: How every job of the generated CI installs the conformance suite: from its committed
#: lock, the way Terp Studio does, or, in an app that has none yet, without writing one.
_CONFORMANCE_INSTALL = (
    "      - run: |\n"
    "          if [ -f conformance/package-lock.json ]; then npm --prefix conformance ci\n"
    "          else npm --prefix conformance install --no-package-lock; fi\n"
)


def test_the_conformance_suite_is_installed_from_its_committed_lock() -> None:
    """The suite's lock is committed like the frontend's, and a release builds its image from it.

    Terp Studio installs the suite with `npm ci` from that lock, and without one installs
    what conformance/package.json names and writes no lock. The generated CI does the same
    in every job that installs it, so a run cannot resolve the suite afresh or leave a lock
    behind, and the workflow's comment and the README say the lock is committed. The
    README's upgrade block re-locks the suite as well: every release moves its
    @terpjs/conformance pin, and `npm ci` refuses the lock that pin left behind.
    """
    workflow = (_PROJECT / ".github" / "workflows" / "ci.yml.jinja").read_text(encoding="utf-8")
    # Every npm install of the suite, `ci` or `install`, sits in the step: one of each.
    commands = re.findall(r"npm --prefix conformance (?:ci|install)\b", workflow)
    assert commands and len(commands) == 2 * workflow.count(_CONFORMANCE_INSTALL), (
        "a job of the generated CI installs the conformance suite another way; install it "
        "with `npm ci` from conformance/package-lock.json, else `npm install --no-package-lock`"
    )
    assert "its lock is committed like the frontend's" in workflow, (
        "the generated CI's comment no longer says the conformance suite's lock is committed"
    )
    readme = (_PROJECT / "README.md.jinja").read_text(encoding="utf-8")
    assert "**Commit `conformance/package-lock.json` too.**" in readme, (
        "the generated README no longer tells the app to commit the conformance suite's lock"
    )
    upgrading = readme.split("## Upgrading Terp", 1)[1].split("\n## ", 1)[0]
    assert "npm --prefix conformance install" in upgrading, (
        "the README's upgrade leaves the conformance suite's lock on the old pin"
    )
    assert "`conformance/package-lock.json`); commit them" in " ".join(upgrading.split()), (
        "the README's upgrade no longer says to commit the conformance suite's lock"
    )


def test_the_generated_workflow_verifies_the_binary_it_downloads() -> None:
    """It fetches a binary over the network and runs it against a full-depth checkout.
    An unverified fetch is the supply-chain hole the tool it installs exists to find,
    one layer down."""
    text = _TEMPLATE_CI.read_text(encoding="utf-8")
    assert "GITLEAKS_SHA256" in text and "sha256sum -c -" in text, (
        "the generated workflow downloads gitleaks and runs it without checking what "
        "arrived — verify it against a pinned SHA256 first, as .github/workflows/ci.yml "
        "does in this repository"
    )


def test_the_two_gitleaks_pins_never_drift_apart() -> None:
    """Two copies of a version-plus-digest pair, in two files, bumped by hand. The
    failure mode is not that the template's is wrong — it is that it is a year old,
    silently, while this repository's moved on."""
    framework = _gitleaks_literals(_FRAMEWORK_CI.read_text(encoding="utf-8"))
    template = _gitleaks_literals(_TEMPLATE_CI.read_text(encoding="utf-8"))
    assert all(framework), f".github/workflows/ci.yml no longer pins gitleaks: {framework}"
    assert framework == template, (
        f"this repository pins gitleaks {framework} and the template ships {template} — "
        "bump both together, or the workflow every client runs verifies a different "
        "binary from the one this repository proved"
    )


def test_the_generated_workflow_declares_read_only_permissions() -> None:
    """Without the block a job inherits the repository default, which on many
    repositories is write: a compromised dependency in any step could then push."""
    text = _TEMPLATE_CI.read_text(encoding="utf-8")
    assert re.search(r"^permissions:\n\s+contents: read", text, re.M), (
        "the generated workflow inherits whatever the client's repository defaults to — "
        "declare `permissions: contents: read` at the top; nothing in it writes"
    )


def test_the_generated_workflow_leaves_no_credential_in_the_checkout() -> None:
    checkouts = _TEMPLATE_CI.read_text(encoding="utf-8").count("uses: actions/checkout@")
    persisted = _TEMPLATE_CI.read_text(encoding="utf-8").count("persist-credentials: false")
    assert checkouts and persisted == checkouts, (
        f"{checkouts} checkout(s) and {persisted} `persist-credentials: false` — a "
        "persisted token stays readable in .git/config by every later step, including "
        "anything a dependency brought along, and nothing here pushes"
    )


def test_the_acceptance_lane_audits_the_rendered_workflow() -> None:
    """The template's own posture is only as good as what actually renders. Checking
    the .jinja source cannot see what copier produces from it."""
    text = _FRAMEWORK_CI.read_text(encoding="utf-8")
    assert "zizmor /tmp/acceptance-app/.github/workflows" in text, (
        "template-acceptance renders the project and never audits the workflow it "
        "rendered — add the zizmor step, so the artifact a client receives meets the "
        "same bar as the one this repository runs"
    )


def test_the_deploy_declaration_is_seeded_by_copy_and_never_by_update() -> None:
    """ADR 0184 decision 1: a fresh render is declared; an existing app stays as it was.

    `_skip_if_exists` keeps copier from overwriting the app's own file, and does not stop
    an update from CREATING one in an app that never had it -- the route by which a seed
    reaches existing apps (ADR 0130). So the template also excludes the file whenever the
    operation is an update. Both halves are structural here; template acceptance renders
    an update of a pre-seed app and finds no declaration afterwards.
    """
    import yaml

    from tests.architecture.deployment_fixtures import seed

    config = yaml.safe_load((_TEMPLATE / "copier.yml").read_text(encoding="utf-8"))
    assert "deployment.json" in config["_skip_if_exists"]
    # The entry matches the path the seed RENDERS to: it is deployment.json.jinja since ADR
    # 0187 takes build from the answer, and an exclusion is matched after the suffix goes.
    assert config["_exclude"][0] == "{% if _copier_operation == 'update' %}deployment.json{% endif %}"
    assert not (_PROJECT / "deployment.json").exists()
    assert (_PROJECT / "deployment.json.jinja").is_file()
    for build in ("own", "generated"):
        seeded = seed(build)
        assert seeded["build"] == build and [unit["id"] for unit in seeded["units"]] == [
            "db",
            "migrate",
            "api",
            "web",
            "worker",
            "scheduler",
        ]
    workflow = yaml.safe_load(
        (_TEMPLATE.parent / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    )
    [step] = [
        step
        for step in workflow["jobs"]["template-acceptance"]["steps"]
        if step.get("name", "").startswith("An update never creates the deploy declaration")
    ]
    assert "copier update" in step["run"] and "test ! -e app/deployment.json" in step["run"]
    assert "test -f fresh/deployment.json" in step["run"]
    assert "mv project/deployment.json.jinja" in step["run"], "the step moves the seed it has"


def test_the_template_asks_who_writes_the_build_files() -> None:
    """ADR 0187 decision 4: one recorded answer decides whether the template renders them.

    `deploy_build` defaults to own and has no validator: copier runs validators on the
    RECORDED answers during every update, so one would cut an app off from every template
    fix (measured on copier 9.16, where `_copier_operation` is empty inside a validator).
    The same reason keeps a validator off project_slug, whose refusal lives in `terp
    deployment adopt` and `terp verify --only generated`. Under `generated` the template
    excludes exactly the generator's files, anchored at the root so `Dockerfile.prod` cannot
    also match `frontend/Dockerfile.prod`; `tools/copier_round_trip.py` runs it for real.
    """
    import yaml

    from terp.arch.deployment.generator import OWNED_PATHS

    config = yaml.safe_load((_TEMPLATE / "copier.yml").read_text(encoding="utf-8"))
    question = config["deploy_build"]
    assert question["default"] == "own" and question["type"] == "str"
    assert sorted(question["choices"].values()) == ["generated", "own"]
    assert "validator" not in question and "validator" not in config["project_slug"]
    assert config["_exclude"][4:] == [
        f"{{% if deploy_build == 'generated' %}}/{path}{{% endif %}}" for path in OWNED_PATHS
    ]
    seed = (_PROJECT / "deployment.json.jinja").read_text(encoding="utf-8")
    assert seed.count('"build": "{{ deploy_build }}"') == 1
    answers = (_PROJECT / "{{ _copier_conf.answers_file }}.jinja").read_text(encoding="utf-8")
    assert "`terp deployment adopt` writes" in answers, "the answers file names its one writer"


def test_the_agent_rulebook_and_readme_carry_the_generated_upgrade() -> None:
    """A generated app's framework update is copier update, the install, then the render;
    a missed render is red under `terp verify --only generated`. Both documents an app reads
    say so, and the rulebook lists the check among the ones a test failure cannot explain."""
    rulebook = (_PROJECT / "AGENTS.md.jinja").read_text(encoding="utf-8")
    assert "Nine of the profile's checks ask questions the test suite cannot" in rulebook
    assert "- `backend-calls` — does a call leave out what its function needs?" in rulebook
    assert "- `backend-reads` — does every read of this app open?" in rulebook
    assert "- `diff-mutation` — would a test notice each line this change writes going wrong?" in rulebook
    assert "`frontend-diff-mutation` asks the same of the lines a change writes under `frontend/src`" in rulebook
    assert "`// Stryker disable next-line` comment stands only beside a\n  counted" in rulebook
    assert "- `generated` — are the production build files the framework's render?" in rulebook
    recipe = rulebook.index("the upgrade is `copier update`, then the install")
    assert recipe < rulebook.index("**`uv run terp deployment render`**", recipe)
    assert "uv run terp deployment adopt --build generated" in rulebook
    readme = (_PROJECT / "README.md.jinja").read_text(encoding="utf-8")
    assert "{% if deploy_build == 'generated' %}uv run terp deployment render" in readme
    assert "A missed render turns `uv run terp verify --only generated` red." in readme


def test_the_template_seeds_a_design_brief_the_agent_writes_first() -> None:
    """ADR 0224: a frontend starts from frontend/DESIGN.md.

    The template ships the brief with its five sections and the line that says it is not
    written yet, says how that line goes, and says the look's values are never copied into it
    (ADR 0240: a token block there is a second copy of the look that nothing applies); copier seeds it once and never overwrites it,
    because after the first render it is the app's own account of its screens and its look
    (a brief that is missing, in an older app or a deleted one, comes back unwritten on the
    next update); and both copies of the app's AGENTS.md open their frontend section with it,
    including what an app that already has screens of its own does. The opening is the point: the
    instruction an agent meets first is the one it follows, and the brief used to come 73
    lines in. Mutation: drop the file, the skip entry, the instruction or the existing-app
    clause, the Voice section, the line against a copied token block or a sheet it names as
    setting the look, or move the paragraph down the section, and this fails."""
    brief = (_PROJECT / "frontend" / "DESIGN.md").read_text(encoding="utf-8")
    assert "Status: not written yet" in brief
    for heading in ("## Who uses it", "## Screens", "## Direction", "## Voice", "## Not this"):
        assert heading in brief, f"the template's brief has no {heading!r} section"
    assert "uv run terp guide design" in brief
    flat_brief = " ".join(brief.split())
    assert "replace the status line" in flat_brief, "the brief must say how it stops reading as unwritten"
    assert "never copy their values into this file (as a YAML or JSON token block, say)" in flat_brief, (
        "the brief must say the look lives in the sheets that set it, not in a copy here"
    )
    for source in ("`tokens.css`", "`frontend/src/house-style.css`", "`frontend/src/theme.css`", "`frontend/layout-contract.json`"):
        assert source in flat_brief.split("never copy their values")[0], (
            f"the brief must name {source} among what sets the look, or a copy of it reads as allowed"
        )
    assert "the template's start page at `/` does not count" in flat_brief, (
        "the brief must say the template's own page is not a screen the app has"
    )

    import yaml

    config = yaml.safe_load((_TEMPLATE / "copier.yml").read_text(encoding="utf-8"))
    assert "frontend/DESIGN.md" in config["_skip_if_exists"]

    for copy in (_PROJECT / "AGENTS.md.jinja", _TEMPLATE / "AGENTS.md"):
        text = copy.read_text(encoding="utf-8")
        section = text.split("## Frontend golden rules", 1)[1].split("\n## ", 1)[0]
        opening = " ".join(section.split("\n\n", 2)[1].split())
        assert opening.startswith("Start a frontend from its design brief, `frontend/DESIGN.md`"), (
            f"{copy.name}: the frontend section must open with the design brief, not {opening[:60]!r}"
        )
        for clause in (
            "While it still says \"Status: not written yet\", write it before you build or restyle a screen",
            # A direction the person chose when a tool created the app is recorded, not offered
            # again; and every generated app has a start page, so the branch must not count it,
            # or no new app would ever be offered a choice.
            "If the person already chose a direction (a tool that created the app may name it in your "
            "first task), record that one",
            "and the app has no screens of its own yet (the template's start page at `/` does not count), "
            "offer the person a short choice between two or three directions",
            "if it has, write down the direction its screens already have and ask the person before changing it",
            "replace the status line with the date",
            # ADR 0240: how the app speaks is part of the brief, named where the agent starts.
            "and the voice its labels and messages speak in",
        ):
            assert clause in opening, f"{copy.name}: the brief paragraph lost {clause!r}"
    agents = " ".join((_PROJECT / "AGENTS.md.jinja").read_text(encoding="utf-8").split())
    assert "`uv run terp guide design` / `uv run terp guide frontend`" in agents, (
        "the frontend section's recipes must start with the design topic"
    )

