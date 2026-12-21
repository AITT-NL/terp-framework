"""The example Docker workbench topology (apps/example/docker-compose.yml) stays intact.

A structure guard that parses the Compose file as data: the workbench services exist, the API
waits for a healthy database and a completed migrate, seeding follows migrate, and both app and
frontend source reach the running containers live (bind mounts + polling reloaders — compose
watch's inotify never fires across Docker Desktop / volume mounts, ADR: the Studio dev loop) —
so the "one command to a seeded, running app" contract cannot silently rot. Docker is not
required (this parses the file, it does not run it).
"""

from __future__ import annotations

import json
import pathlib
import re
import tomllib

import yaml

from terp.arch.deployment.tables import published_tables

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_COMPOSE = _REPO_ROOT / "apps" / "example" / "docker-compose.yml"
_TEMPLATE_COMPOSE = _REPO_ROOT / "template" / "project" / "docker-compose.yml.jinja"
_TEMPLATE_PROD_COMPOSE = _REPO_ROOT / "template" / "project" / "docker-compose.prod.yml.jinja"
_REFERENCE_COMPOSE = _REPO_ROOT / "apps" / "reference" / "overlay" / "docker-compose.yml"
_EXAMPLE_DOCKERFILE = _REPO_ROOT / "apps" / "example" / "Dockerfile"
_TEMPLATE_DOCKERFILE = _REPO_ROOT / "template" / "project" / "Dockerfile"
_EXAMPLE_PROD_DOCKERFILE = _REPO_ROOT / "apps" / "example" / "Dockerfile.prod"
_TEMPLATE_PROD_DOCKERFILE = _REPO_ROOT / "template" / "project" / "Dockerfile.prod"
_TEMPLATE_FRONTEND_DOCKERFILE = _REPO_ROOT / "template" / "project" / "frontend" / "Dockerfile"
_WORKBENCH_SERVICES = {"db", "migrate", "seed", "api", "web"}

#: The interpreters the distributions support (`requires-python = ">=3.13"`), and so
#: the only bases a deployable may pin. Naming a set rather than one literal is what
#: lets the supported range move without this file being the thing that refuses it;
#: what the tests below hold is that every image agrees on ONE member of the set.
_SUPPORTED_PYTHON_BASES = frozenset({"python:3.13-slim", "python:3.14-slim", "python:3.15-slim"})
_BACKEND_DOCKERFILES = (
    _EXAMPLE_DOCKERFILE,
    _EXAMPLE_PROD_DOCKERFILE,
    _TEMPLATE_DOCKERFILE,
    _TEMPLATE_PROD_DOCKERFILE,
)


def _python_bases(dockerfile: pathlib.Path) -> set[str]:
    """Every `python:<tag>` this Dockerfile builds a stage on.

    Written on the FROM line, or - for a base pinned by digest, as the template's production
    image is (ADR 0187) - in the comment above it, which names the tag the digest was read
    from; that digest must then be the base-image table's.
    """
    lines = dockerfile.read_text(encoding="utf-8").splitlines()
    bases: set[str] = set()
    for index, line in enumerate(lines):
        match = re.match(r"FROM\s+(python[:@]\S+)", line)
        if match is None:
            continue
        reference = match.group(1)
        if reference.startswith("python@"):
            table = published_tables().base_images.get("python")
            assert reference == table.image, f"{dockerfile}: {reference} is not the table's"
            assert lines[index - 1] == f"# {table.tag}", f"{dockerfile}: no tag above {line}"
            reference = table.tag
        bases.add(reference)
    return bases


def _compose() -> dict:
    return yaml.safe_load(_COMPOSE.read_text(encoding="utf-8"))


#: A non-nested `{% if ... %}...{% endif %}` Jinja block (the create wizard's optional
#: capability wiring). Dropping the blocks yields the template's default render.
#: The frontend answer (ADR 0202), resolved as copier resolves it before the other blocks
#: are stripped: the default render HAS a web service, and a strip that removed it would
#: judge an API-only app's compose as the default's.
_FRONTEND_BLOCK = re.compile(
    r"\s*\{%- if (?P<negated>not )?frontend %\}(?P<body>.*?)\s*\{%- endif %\}", re.DOTALL
)


def _with_frontend(text: str) -> str:
    return _FRONTEND_BLOCK.sub(lambda m: "" if m.group("negated") else m.group("body"), text)


_JINJA_IF_BLOCK = re.compile(r"\{%-?\s*if\b.*?%\}.*?\{%-?\s*endif\s*-?%\}", re.DOTALL)


def _template_compose() -> dict:
    # Substituting the one interpolation ({{ project_slug }}) and stripping the wizard's
    # conditional blocks (their default render — every capability toggle off) lets the file
    # parse as YAML without a Jinja engine (mirrors test_template.py's no-render checks).
    # The toggled-on renders are proven by the template-acceptance CI matrix.
    text = _TEMPLATE_COMPOSE.read_text(encoding="utf-8").replace("{{ project_slug }}", "app")
    text = _JINJA_IF_BLOCK.sub("", _with_frontend(text))
    assert "{%" not in text, "unstripped Jinja block in the template compose"
    return yaml.safe_load(text)


def _reference_compose() -> dict:
    """The reference app's workbench: the template's, grown by a worker, a scheduler and a
    companion on the backend image (apps/reference/README.md)."""
    return yaml.safe_load(_REFERENCE_COMPOSE.read_text(encoding="utf-8"))


def _template_prod_compose() -> dict:
    text = _TEMPLATE_PROD_COMPOSE.read_text(encoding="utf-8")
    text = text.replace("{{ project_slug }}", "app").replace("{{ project_name }}", "App")
    return yaml.safe_load(_JINJA_IF_BLOCK.sub("", _with_frontend(text)))


def _bind_sources(service: dict) -> set[str]:
    """The host half of every short-form ``host:container`` mount."""
    return {
        volume.rsplit(":", 1)[0]
        for volume in service.get("volumes", [])
        if isinstance(volume, str) and ":" in volume
    }


def _masks(service: dict) -> dict[str, str]:
    """``{container path: mount type}`` for every mount with no host source.

    A short-form entry without a colon is an anonymous volume; a long-form entry
    without a ``source`` is whatever its ``type`` says (here, a tmpfs).
    """
    masks: dict[str, str] = {}
    for volume in service.get("volumes", []):
        if isinstance(volume, str):
            if ":" not in volume:
                masks[volume] = "volume"
        elif not volume.get("source"):
            masks[volume["target"]] = volume.get("type", "volume")
    return masks


def _depends_conditions(service: dict) -> dict:
    """The ``depends_on`` name->condition map (list form -> None condition; absent -> {})."""
    deps = service.get("depends_on", {})
    if isinstance(deps, list):
        return {name: None for name in deps}
    return {name: spec.get("condition") for name, spec in deps.items()}


def test_compose_file_is_present_and_valid_yaml() -> None:
    data = _compose()
    assert isinstance(data, dict)
    assert "services" in data


def test_compose_declares_the_workbench_services() -> None:
    services = _compose()["services"]
    assert {"db", "migrate", "seed", "api", "web"} <= set(services)


def test_database_has_a_healthcheck() -> None:
    assert "healthcheck" in _compose()["services"]["db"]


def test_every_long_running_service_has_a_healthcheck() -> None:
    """`db` and `api` had one; `web` did not, and nothing said so.

    Without it `docker compose up --wait` returns before the frontend is
    listening and `depends_on: service_healthy` cannot name it — so the one
    service a person actually looks at was the one compose could say nothing
    about. The one-shots are excluded on purpose: `migrate` and `seed` are
    finished when they exit, and health is not a question about them.
    """
    services = _compose()["services"]
    long_running = {"db", "api", "web"}

    missing = [name for name in sorted(long_running) if "healthcheck" not in services[name]]

    assert missing == []


def test_the_frontend_healthcheck_uses_a_binary_its_image_actually_has() -> None:
    """`node:24-slim` ships neither wget nor curl.

    A healthcheck naming one of them does not fail loudly — the probe just
    never succeeds, and the service sits permanently unhealthy while serving
    perfectly well. Node is the runtime the image is built on, so it is the one
    thing guaranteed to be there.
    """
    for compose in (_compose(), _template_compose()):
        command = compose["services"]["web"]["healthcheck"]["test"]

        assert command[0] == "CMD"
        assert command[1] == "node"
        assert not any(part in ("wget", "curl") for part in command)


def test_a_workbench_never_pulls_the_backend_tag_it_builds_itself() -> None:
    """The services that do not build name a tag only `migrate` builds, so they must not pull it.

    Compose's default for a missing image is to pull, and a first `docker compose
    watch` did exactly that for the services that reuse the tag: "pull access denied" for
    a tag no registry holds. Some compose versions go on to build it, some stop — so the
    documented one command to a running workbench worked or not by compose version.
    Every service sharing the tag says `never`, and one of them is the builder, so the
    tag still has exactly one way to come into existence.
    """
    for compose in (_compose(), _template_compose(), _reference_compose()):
        services = compose["services"]
        tag = services["api"]["image"]
        sharing = {name: s for name, s in services.items() if s.get("image") == tag}

        assert {"migrate", "seed", "api"} <= set(sharing)
        assert [name for name, s in sharing.items() if "build" in s] == ["migrate"]
        pulling = [name for name, s in sharing.items() if s.get("pull_policy") != "never"]
        assert pulling == [], f"{sorted(pulling)} would pull {tag!r}, which only `migrate` builds"


def _rebuild_rules(service: dict) -> list[str]:
    """The paths a service's `develop.watch` rebuilds on."""
    rules = (service.get("develop") or {}).get("watch") or []
    return [rule["path"] for rule in rules if rule.get("action") == "rebuild"]


def _started_after_rebuilding(services: dict, rebuilt: str) -> set[str]:
    """What `watch` starts after it rebuilds *rebuilt*: that service and its dependents.

    Compose's own rule, read from its source (`pkg/compose/watch.go`, `rebuild`, in both
    v2.40.3 and v5.5.1): the image is built, the WHOLE project is converged (every
    container whose image changed is recreated, and a recreated container is created,
    not started), and then `start` runs on
    `project.WithSelectedServices([rebuilt], types.IncludeDependents)` -- the rebuilt
    service plus, transitively, every service whose `depends_on` names one of them.
    """
    started = {rebuilt}
    grown = True
    while grown:
        grown = False
        for name, service in services.items():
            if name not in started and set(_depends_conditions(service)) & started:
                started.add(name)
                grown = True
    return started


def test_a_dependency_rebuild_starts_every_service_on_the_rebuilt_image() -> None:
    """After `uv add`, the worker beside the API stayed stopped, with no error anywhere.

    The backend image used to be built (and watched) from `api`. A rebuild recreated
    every service on that image -- migrate, seed and the reference app's worker,
    scheduler and companion -- and then started `api` and its dependents only, so the
    rest sat in `Created` until somebody ran `docker compose up -d` by hand (measured on
    the reference app, Compose v2.40.3, every time). Built from `migrate`, which every
    backend service waits for, the start reaches all of them.

    Holds for every rebuild rule in every shipped workbench: whatever shares the image a
    rule rebuilds must be started by that rule's rebuild, or it is left stopped.
    """
    for label, compose in (
        ("example", _compose()),
        ("template", _template_compose()),
        ("reference", _reference_compose()),
    ):
        services = compose["services"]
        builders = [name for name, s in services.items() if _rebuild_rules(s)]
        assert builders, f"the {label} workbench rebuilds nothing on a dependency change"
        for builder in builders:
            image = services[builder]["image"]
            on_image = {name for name, s in services.items() if s.get("image") == image}
            left_stopped = sorted(on_image - _started_after_rebuilding(services, builder))
            assert left_stopped == [], (
                f"{label}: a rebuild of {builder!r} recreates {left_stopped} on the new "
                f"image and never starts them; they must depend on {builder!r}"
            )


def test_the_backend_rebuild_follows_the_lock_not_the_manifest() -> None:
    """One `uv add`, one rebuild.

    `uv add` writes pyproject.toml twice, before and after it resolves (up to 1.3 s
    apart, measured), and `watch` batches only what lands within its 500 ms quiet
    period. With the rule on pyproject.toml the second write was queued behind the first
    rebuild and fired a second one -- a second full recreate of every backend service.
    uv.lock is written after the resolution (twice, about 50-75 ms apart), so the rule
    on it fires once.
    """
    for compose in (_template_compose(), _reference_compose()):
        rules = _rebuild_rules(compose["services"]["migrate"])
        assert rules == ["uv.lock"], f"the backend rebuild watches {rules}"
        assert all("pyproject.toml" not in _rebuild_rules(s) for s in compose["services"].values())


def test_api_waits_for_a_healthy_db_and_a_completed_migrate() -> None:
    deps = _compose()["services"]["api"]["depends_on"]
    assert deps["db"]["condition"] == "service_healthy"
    assert deps["migrate"]["condition"] == "service_completed_successfully"


def test_e2e_seeds_only_after_readiness_without_restarting_migrations() -> None:
    for compose in (_compose(), _template_compose(), _reference_compose()):
        deps = compose["services"]["api"]["depends_on"]
        assert deps["migrate"]["condition"] == "service_completed_successfully"
    for workflow in (
        ".github/workflows/conformance.yml",
        "template/project/.github/workflows/ci.yml.jinja",
        "template/project/.github/workflows/release.yml",
    ):
        lines = (_REPO_ROOT / workflow).read_text().splitlines()
        [seed] = [i for i,line in enumerate(lines) if "docker compose" in line and line.endswith(" seed")]
        assert lines[seed].endswith(" run --rm --no-deps seed")
        assert any(line.endswith(" up -d --wait api web") for line in lines[:seed])


def test_seed_follows_a_completed_migrate() -> None:
    deps = _compose()["services"]["seed"]["depends_on"]
    assert deps["migrate"]["condition"] == "service_completed_successfully"


def test_api_mounts_live_app_source_with_a_polling_reloader() -> None:
    """Every backend process sees live app source; uvicorn additionally polls.

    Sharing only with ``api`` is insufficient: a newly-authored migration would
    hot-reload into the model while the one-shot ``migrate`` container still ran
    the stale image copy.
    """
    services = _compose()["services"]
    for name in ("migrate", "seed", "api"):
        sources = {
            volume.rsplit(":", 1)[0]
            for volume in services[name].get("volumes", [])
        }
        assert "./app" in sources
        assert "./control_plane" in sources
    assert services["api"]["environment"]["WATCHFILES_FORCE_POLLING"] == "true"


def test_web_mounts_live_frontend_source_and_proxies_to_the_api() -> None:
    web = _compose()["services"]["web"]
    # The whole frontend, not just src/: the entry point imports declarations that live
    # one level above it, and with only src/ mounted Vite served the copies baked into
    # the image -- silently, which is why
    # `test_dev_mounts_reach_what_is_imported` now holds the general rule.
    assert "./frontend" in _bind_sources(web)
    # And the mask, without which the host's node_modules shadows the image's and a
    # Linux container is handed a dependency built for the developer's own platform.
    assert "/workspace/apps/example/frontend/node_modules" in _masks(web)
    assert web["environment"]["TERP_DEV_FORCE_POLLING"] == "true"
    assert web["environment"]["TERP_API_PROXY"] == "http://api:8000"


def test_template_workbench_mounts_live_source_through_the_host_root_seam() -> None:
    """The template's bind sources interpolate TERP_DEV_HOST_ROOT (the checkout
    as the DAEMON sees it — a containerized Studio passes it; default `.` is
    the manual layout), so the Studio dev loop hot-reloads too."""
    services = _template_compose()["services"]
    for name in ("migrate", "seed", "api"):
        backend_sources = {
            volume.rsplit(":", 1)[0]
            for volume in services[name].get("volumes", [])
        }
        assert "${TERP_DEV_HOST_ROOT:-.}/app" in backend_sources
        assert "${TERP_DEV_HOST_ROOT:-.}/control_plane" in backend_sources
    # See the example's note: the whole frontend, plus the node_modules mask.
    assert "${TERP_DEV_HOST_ROOT:-.}/frontend" in _bind_sources(services["web"])
    assert "/app/frontend/node_modules" in _masks(services["web"])
    assert services["api"]["environment"]["WATCHFILES_FORCE_POLLING"] == "true"
    assert services["web"]["environment"]["TERP_DEV_FORCE_POLLING"] == "true"


def test_a_frontend_rebuild_reaches_the_running_dev_server() -> None:
    """A mask over a bind-mounted `node_modules` must not persist between containers.

    The mask exists to hide a host `node_modules` from a Linux container. As an
    anonymous volume it did that and one thing more: Docker seeds such a volume from
    the image on first use and compose reuses it on every recreate, so the dependency
    tree of the FIRST boot survived every rebuild after it. A dependency bump rebuilt
    an image with the new tree and restarted a container running the old one — with no
    error, and with `watch`'s rebuild on `frontend/package.json` appearing to cover it.

    So every mask is a tmpfs, empty on each start, and the template image installs
    its dependencies where no mount reaches (`/app/node_modules`, one level above the
    mounted `/app/frontend`), so there is nothing under the mask the app needs.
    """
    for compose in (_compose(), _template_compose()):
        masks = _masks(compose["services"]["web"])

        assert masks, "the web service must still mask the host's node_modules"
        persisted = sorted(path for path, kind in masks.items() if kind != "tmpfs")
        assert persisted == [], f"{persisted} would carry a stale dependency tree across rebuilds"

    dockerfile = _TEMPLATE_FRONTEND_DOCKERFILE.read_text(encoding="utf-8")
    assert re.search(r"^RUN npm install && mv node_modules /app/node_modules$", dockerfile, re.M), (
        "the template frontend image must install its dependencies outside the mounted "
        "/app/frontend, or the tmpfs mask hides the only copy"
    )


def test_workbench_backend_forwards_app_declared_env() -> None:
    """Inner-loop parity with the production profile: backend services read the
    optional .app.env (app-declared variables, environment.schema.json), so a
    declared variable behaves identically in `Mijn app` and in a deploy."""
    seam = [{"path": ".app.env", "required": False}]
    for data in (_compose(), _template_compose()):
        for name in ("migrate", "seed", "api"):
            assert data["services"][name].get("env_file") == seam, (
                f"{name} must read the optional .app.env (app-declared variables)"
            )


def test_no_declared_variable_is_also_forwarded_through_compose() -> None:
    """The seam Studio owns must not be overridden by the one it does not.

    Compose resolves `environment:` over `env_file:`, so a variable named in BOTH is
    supplied by the developer's `.env` and the rendered `.app.env` is discarded — and not
    only when `.env` sets it: with no `.env` at all, `${VAR:-}` still wins with an empty
    string, so there is no configuration in which the declared value arrives.

    This is the template's own regression test for that; `terp verify --only env-seams`
    is the same verdict for an app. Both read files, so CI needs no Docker daemon.
    """
    declared = set(
        json.loads(
            (_REPO_ROOT / "template" / "project" / "environment.schema.json").read_text(
                encoding="utf-8"
            )
        )["properties"]
    )
    for label, services in (
        ("workbench", _template_compose()["services"]),
        ("production", _template_prod_compose()["services"]),
    ):
        for name, service in services.items():
            forwarded = set(service.get("environment") or {}) & declared
            assert not forwarded, (
                f"{label} service {name!r} sets {sorted(forwarded)} in `environment:`, "
                "which overrides the .app.env value Studio renders for it"
            )


def test_the_workbench_ships_an_app_env_example_so_the_seam_is_exercised_locally() -> None:
    """`.app.env` does not exist in a fresh checkout and `env_file` is `required: false`,
    so its absence is invisible: all of local development ran on `.env` plus compose
    defaults, and the first time a value actually diverged was in a Studio-managed
    environment — the worst place to meet the precedence rule. Shipping an example makes
    the production seam the one the inner loop uses."""
    example = _REPO_ROOT / "template" / "project" / ".app.env.example"
    assert example.is_file(), "the template must ship .app.env.example"
    text = example.read_text(encoding="utf-8")
    assert "cp .app.env.example .app.env" in text
    # It has to explain the precedence, because that is the thing nobody could see.
    assert "environment:" in text and "env_file:" in text
    for party in ("container", "host", "browser"):
        assert party in text, f"the example must name the {party}-resolved class"


# --------------------------------------------------------------------------- #
# Drift guard: the example (monorepo) and the template (standalone) workbenches
# legitimately differ in build context, but their *topology* is the contract and
# must not drift — the same anti-drift discipline as the vendored core / OpenAPI gates.
# --------------------------------------------------------------------------- #
def test_example_and_template_workbenches_share_a_topology() -> None:
    example = _compose()["services"]
    template = _template_compose()["services"]
    assert set(example) == set(template) == _WORKBENCH_SERVICES
    # Identical health-gated ordering across every service (db -> migrate -> seed -> api + web).
    for service in _WORKBENCH_SERVICES:
        assert _depends_conditions(example[service]) == _depends_conditions(template[service])
    # Identical backend config contract, live-mounted source, same-origin proxy, and
    # configurable host ports.
    assert (
        set(example["api"]["environment"])
        == set(template["api"]["environment"])
        == {"DATABASE_URL", "SECRET_KEY", "ENVIRONMENT", "WATCHFILES_FORCE_POLLING"}
    )
    assert "watch" in example["migrate"]["develop"] and "watch" in template["migrate"]["develop"]
    assert (
        example["web"]["environment"]["TERP_API_PROXY"]
        == template["web"]["environment"]["TERP_API_PROXY"]
        == "http://api:8000"
    )
    assert any("${API_PORT" in port for port in example["api"]["ports"])
    assert any("${API_PORT" in port for port in template["api"]["ports"])
    assert any("${WEB_PORT" in port for port in example["web"]["ports"])
    assert any("${WEB_PORT" in port for port in template["web"]["ports"])
    # Same health signal on both sides: a probe added to one workbench and not
    # the other is exactly the drift this parity test exists to catch.
    assert (
        example["web"]["healthcheck"]["test"]
        == template["web"]["healthcheck"]["test"]
    )


def test_example_and_template_backend_images_share_the_security_invariants() -> None:
    for dockerfile in (_EXAMPLE_DOCKERFILE, _TEMPLATE_DOCKERFILE):
        text = dockerfile.read_text(encoding="utf-8")
        assert _python_bases(dockerfile) <= _SUPPORTED_PYTHON_BASES  # pinned slim base
        assert "\nUSER " in text  # drops root
        assert "psycopg" in text  # the production database driver
        assert '"uvicorn[standard]"' in text and "app.main:app" in text


def test_every_backend_image_pins_the_same_supported_interpreter() -> None:
    # Both workbenches, dev and prod, on ONE interpreter. Two things go wrong without
    # this. A bump can land half-applied — the dev image on a version the prod image
    # is not, or the example ahead of the template — and each file on its own still
    # looks fine. And a stage can drift inside one file: Dockerfile.prod builds wheels
    # on one base and runs them on another, which is an ABI mismatch that only shows
    # up when the image runs. Neither is reachable by reading a single FROM line.
    declared = {dockerfile: _python_bases(dockerfile) for dockerfile in _BACKEND_DOCKERFILES}
    for dockerfile, bases in declared.items():
        assert bases, f"{dockerfile} builds on no python base"
        unsupported = bases - _SUPPORTED_PYTHON_BASES
        assert not unsupported, f"{dockerfile} pins {sorted(unsupported)}, outside the supported set"

    pinned = set().union(*declared.values())
    assert len(pinned) == 1, f"backend images disagree on the interpreter: {sorted(pinned)}"


def test_local_dev_environments_install_websocket_server_support() -> None:
    root = tomllib.loads((_REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    root_dev = root["dependency-groups"]["dev"]
    assert any(dependency.startswith("uvicorn[standard]") for dependency in root_dev)

    template = (
        _REPO_ROOT / "template" / "project" / "pyproject.toml.jinja"
    ).read_text(encoding="utf-8")
    assert '"uvicorn[standard]>=0.30"' in template


def test_example_and_template_dev_proxies_forward_websocket_upgrades() -> None:
    for vite_config in (
        _REPO_ROOT / "apps" / "example" / "frontend" / "vite.config.ts",
        _REPO_ROOT / "template" / "project" / "frontend" / "vite.config.ts",
    ):
        text = vite_config.read_text(encoding="utf-8")
        assert "ws: true" in text, f"{vite_config} must proxy WebSocket upgrades"


def test_example_and_template_dev_proxies_forward_the_health_endpoints() -> None:
    """A readiness probe against the dev server must reach the API, not the SPA.

    Vite serves ``index.html`` for any path it does not proxy, and serves it with a
    200. So while ``/api`` was the only proxied prefix, ``GET /health/ready`` on the
    web origin answered *success* with a page body while the backend was dead — and a
    liveness probe that reports healthy for a stopped API is worse than none, because
    it retires the first hypothesis anyone forms. Whoever checks readiness checks it
    on the address in their browser, which is this server and not the API's.

    Reads the proxy table's keys rather than the file text: an assertion that
    ``"/health"`` appears somewhere in the config would pass on a comment naming it.
    """
    for vite_config in (
        _REPO_ROOT / "apps" / "example" / "frontend" / "vite.config.ts",
        _REPO_ROOT / "template" / "project" / "frontend" / "vite.config.ts",
    ):
        text = vite_config.read_text(encoding="utf-8")
        table = text.split("proxy: {", 1)[1]
        keys = set(re.findall(r'^\s{6}"(/[^"]+)":', table, re.MULTILINE))
        assert {"/api", "/health"} <= keys, (
            f"{vite_config} proxies {sorted(keys)}; an unproxied prefix is answered "
            "with index.html and a 200, so every path the backend owns is listed here"
        )


def test_the_template_declaration_tells_the_truth_about_the_template_compose() -> None:
    """The seeded `workbench.json` is audited against the compose it describes.

    `terp verify --only workbench` cannot be run against `template/project`:
    the compose file there is Jinja and does not parse as YAML, so the one
    declaration every new app starts from was the one nobody checked. That is
    not hypothetical — the same gap let `apps/example` ship a declaration
    naming a `sourceRoot` seam its compose file does not use. This audits the
    template's declaration against the template's own default render, which is
    the only place the pairing can be verified before an app exists.
    """
    from terp.cli.workbench import Declaration, audit

    from tests.architecture.test_workbench_declaration import template_workbench

    declared = json.loads(template_workbench())

    findings = audit(
        Declaration(
            compose_file="docker-compose.yml",
            services=tuple(declared["services"]),
            env=declared.get("env", {}),
        ),
        _template_compose(),
    )

    assert [f.message for f in findings] == []
