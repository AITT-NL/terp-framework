"""The production profile (ADR 0062) keeps its hardening invariants.

Structure guards over ``apps/example/docker-compose.prod.yml`` + ``Dockerfile.prod`` and
their template mirrors, in the style of ``test_compose_workbench.py``: parsed as data, no
Docker required. The runtime half of the two-layer control is ``terp.core.config``'s
production fail-fast guardrails (the app refuses to boot on unsafe settings); these tests
are the build-time half — the profile cannot silently drift back to dev ergonomics
(``--reload``, seed data, a fallback SECRET_KEY, editable installs, root).
"""

from __future__ import annotations

import json
import pathlib
import re
import secrets
import tomllib

import pytest
import yaml

from tests.architecture.deployment_fixtures import seed, template_profile
from tests.architecture.nginx_config import Directive, locations, parse, where

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_PROD_COMPOSE = _REPO_ROOT / "apps" / "example" / "docker-compose.prod.yml"
_PROD_DOCKERFILE = _REPO_ROOT / "apps" / "example" / "Dockerfile.prod"
_TEMPLATE_PROD_DOCKERFILE = _REPO_ROOT / "template" / "project" / "Dockerfile.prod"
_PROD_WEB_DOCKERFILE = _REPO_ROOT / "apps" / "example" / "frontend" / "Dockerfile.prod"
_TEMPLATE_PROD_WEB_DOCKERFILE = _REPO_ROOT / "template" / "project" / "frontend" / "Dockerfile.prod"
_NGINX_CONF = _REPO_ROOT / "apps" / "example" / "frontend" / "nginx.conf"
_TEMPLATE_NGINX_CONF = _REPO_ROOT / "template" / "project" / "frontend" / "nginx.conf"
_PROD_SMOKE_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "prod-smoke.yml"

#: The two job units both production profiles always run (ADR 0227), with the command each
#: runs: present whether or not the app declares a job or a schedule, idle when it does not.
_JOB_COMMANDS = {
    "worker": ["terp", "jobs", "worker", "--forever"],
    "scheduler": ["terp", "jobs", "scheduler"],
}
_JOB_UNITS = tuple(_JOB_COMMANDS)


def _prod_compose() -> dict:
    return yaml.safe_load(_PROD_COMPOSE.read_text(encoding="utf-8"))


def _template_prod_compose(*, use_files: bool = False) -> dict:
    return yaml.safe_load(template_profile(use_files=use_files))


def _both_composes() -> list[dict]:
    """The example's profile and the template's, rendered for each answer it renders on."""
    return [_prod_compose(), _template_prod_compose(), _template_prod_compose(use_files=True)]


def test_prod_compose_is_present_and_valid_yaml() -> None:
    for data in _both_composes():
        assert isinstance(data, dict)
        assert "services" in data


@pytest.mark.parametrize(
    ("directory", "owner", "database"),
    [(_PROD_COMPOSE.parent, "terp", "terp"), (_TEMPLATE_PROD_DOCKERFILE.parent, "app", "app")],
)
def test_runtime_role_overlay_checks_the_login_before_starting_the_api(
    directory: pathlib.Path, owner: str, database: str
) -> None:
    services = yaml.safe_load((directory / "compose.runtime-role.yml").read_text())["services"]
    api = services["api"]["environment"]
    migrate = services["migrate"]
    assert api["DB_SCHEMA_LAYOUT"] == migrate["environment"]["DB_SCHEMA_LAYOUT"] == "per-module"
    url = api["DATABASE_URL"]
    assert url.startswith("postgresql+psycopg://terp_rt:${TERP_RUNTIME_DB_PASSWORD:?")
    assert url.endswith(f"@db:5432/{database}")
    assert "POSTGRES_PASSWORD" not in url
    # The job units run the app's code against the same tables as the api, so they read the
    # same layout as the runtime role: the default layout is flat, and a worker left on it
    # would look for its tables in a schema migrate never wrote.
    for name in _JOB_UNITS:
        assert services[name] == {"environment": api}, f"{name} connects as the api does"
    shell, flags, steps = migrate["command"]
    assert (shell, flags) == ("sh", "-ec")
    assert steps.splitlines() == [
        "terp migrate upgrade --app-root /srv/app",
        "terp migrate grant-runtime terp_rt --app-root /srv/app",
        f"terp migrate check-roles terp_rt --owner-role {owner} --app-root /srv/app",
    ]


def test_prod_profile_has_no_seed_service() -> None:
    """Seed data is dev/demo only; production bootstraps via `terp user create`."""
    for data in _both_composes():
        assert "seed" not in data["services"]


def test_prod_backend_runs_with_environment_production() -> None:
    """ENVIRONMENT=production arms the fail-fast config guardrails (runtime half)."""
    for data in _both_composes():
        env = data["services"]["api"]["environment"]
        assert env["ENVIRONMENT"] == "production"


def test_prod_secrets_have_no_dev_fallback() -> None:
    """SECRET_KEY / POSTGRES_PASSWORD are `:?`-required — compose fails fast unset."""
    for data in _both_composes():
        env = data["services"]["api"]["environment"]
        assert ":?" in env["SECRET_KEY"], "SECRET_KEY must be required (no dev default)"
        db_env = data["services"]["db"]["environment"]
        assert ":?" in db_env["POSTGRES_PASSWORD"], "POSTGRES_PASSWORD must be required"


@pytest.mark.parametrize("field", ["SECRET_KEY", "SECRET_KEY_FALLBACKS", "SECRET_KEY_DECRYPT_FALLBACKS"])
def test_workbench_key_is_refused_in_every_production_key_slot(field: str) -> None:
    from terp.core.config import Settings

    scaffold = _REPO_ROOT / "template" / "project"
    development = (scaffold / "docker-compose.yml.jinja").read_text()
    match = re.search(r"SECRET_KEY: \$\{SECRET_KEY:-(.+?)\}", development)
    assert match
    key = match[1]
    assert not re.search(r"^SECRET_KEY=", (scaffold / ".env.example.jinja").read_text(), re.M)
    settings = {
        "ENVIRONMENT": "production",
        "DATABASE_URL": "postgresql://db/app",
        "SECRET_KEY": secrets.token_hex(32),
    }
    for weak in (key, " " * 32):
        settings[field] = weak if field == "SECRET_KEY" else [weak]
        with pytest.raises(ValueError, match=field):
            Settings(**settings)


def test_the_template_s_images_carry_a_required_per_release_tag() -> None:
    """ADR 0185 decision 6: both image names read the per-release tag, ``:?``-required like
    the secrets, so a release's images stay beside the next one's and an unset tag stops
    compose instead of overwriting a fixed one. Every backend service inherits the backend
    name through the merge key. The example app builds from the monorepo and is released by
    no `terp release`, so its profile keeps its untagged names."""
    from terp.arch.deployment.generator import RELEASE_TAG_SEAM, RELEASE_TAG_VARIABLE

    template = _template_prod_compose()
    services = template["services"]
    assert RELEASE_TAG_SEAM == (
        "${TERP_RELEASE_TAG:?TERP_RELEASE_TAG is required, one new image tag per release}"
    )
    assert RELEASE_TAG_VARIABLE == "TERP_RELEASE_TAG"
    assert template["x-backend"]["image"] == f"app-backend-prod:{RELEASE_TAG_SEAM}"
    for name in ("migrate", "api", *_JOB_UNITS):
        assert services[name]["image"] == f"app-backend-prod:{RELEASE_TAG_SEAM}", name
    assert services["web"]["image"] == f"app-frontend-prod:{RELEASE_TAG_SEAM}"


def test_prod_database_url_reads_from_the_environment() -> None:
    """The external-database seam: the bundled `db` service is the *default*,
    and a deployment can point the app at a PostgreSQL it operates itself by
    setting DATABASE_URL. Both backend services must honour it, or an
    external-database deploy would silently keep writing to the sidecar."""
    for data in _both_composes():
        for name in ("migrate", "api"):
            url = data["services"][name]["environment"]["DATABASE_URL"]
            if name == "migrate":
                assert url.startswith("${TERP_MIGRATION_DATABASE_URL:-${DATABASE_URL:-")
                assert "${POSTGRES_PASSWORD}" in url
            else:
                assert url.startswith("${DATABASE_URL:-postgresql+psycopg://terp_rt:")
                assert "POSTGRES_PASSWORD" not in url
                assert "${TERP_RUNTIME_DB_PASSWORD:?" in url
            assert "@db:5432/" in url, f"{name} must default to the bundled db"


def test_prod_api_serves_immutable_code() -> None:
    """No --reload and no source watch: production images are immutable."""
    for data in _both_composes():
        api = data["services"]["api"]
        command = api.get("command") or []
        assert "--reload" not in command
        assert "develop" not in api


def test_prod_api_waits_for_db_and_migrate() -> None:
    """Migrate-then-serve ordering; the boot guard backs it up at runtime."""
    for data in _both_composes():
        deps = data["services"]["api"]["depends_on"]
        assert deps["db"]["condition"] == "service_healthy"
        assert deps["migrate"]["condition"] == "service_completed_successfully"


def test_both_profiles_run_a_worker_and_one_scheduler_on_the_backend_image() -> None:
    """ADR 0227: the production profile always runs a worker and a scheduler, so an app that
    declares a job or a schedule has the unit that runs it, and an app that declares neither
    has two units that idle instead of exiting.

    Each runs the backend image under an init, starts once the schema is at head, and is
    healthy while the heartbeat its loop writes is fresh (ADR 0191), probed in the profile
    itself: the example's image carries an HTTP probe for its api that a job unit must not
    inherit, and the template's image carries none. The worker may run as several replicas,
    so it pins no container name; the scheduler is exactly one, because a second fires every
    schedule twice. The template's seed declares both, with the same cardinality."""
    from terp.arch.deployment.generator import HEARTBEAT_PROBE

    for data in _both_composes():
        services = data["services"]
        backend = services["api"]["image"]
        for name, command in _JOB_COMMANDS.items():
            service = services[name]
            assert service["image"] == backend, f"{name} runs the backend image"
            assert "build" not in service, f"{name} reuses the api's build, never its own"
            assert service["command"] == command, name
            assert service["init"] is True, f"{name} forwards the stop signal through an init"
            assert service["depends_on"] == {
                "db": {"condition": "service_healthy"},
                "migrate": {"condition": "service_completed_successfully"},
            }, f"{name} starts after the schema is at head"
            assert service["logging"] == services["api"]["logging"], name
            assert service["healthcheck"] == {
                "test": ["CMD", "python", "-I", "-S", "-c", HEARTBEAT_PROBE, name],
                "interval": "15s",
                "timeout": "5s",
                "retries": 2,
                "start_period": "30s",
            }, f"{name} is healthy while its heartbeat is fresh, never by an HTTP probe"
            assert "ports" not in service, f"{name} serves nothing"
        assert "container_name" not in services["worker"], "the worker may run as replicas"
        scheduler = services["scheduler"]
        assert scheduler.get("scale", 1) == 1, "exactly one scheduler"
        assert (scheduler.get("deploy") or {}).get("replicas", 1) == 1, "exactly one scheduler"

    for use_files in (False, True):
        for frontend in (True, False):
            units = {
                entry["id"]: entry
                for entry in seed(use_files=use_files, frontend=frontend)["units"]
            }
            assert units["worker"]["role"] == "worker"
            assert units["worker"]["instances"] == "many"
            assert units["scheduler"]["role"] == "scheduler"
            assert units["scheduler"]["instances"] == "one"
            for name in _JOB_UNITS:
                assert units[name]["dependsOn"] == ["db", "migrate"], name
                assert "command" not in units[name], f"{name} runs its role's own command"


def test_both_profiles_ask_the_api_with_the_generator_s_check() -> None:
    """The example is written by hand, and carries the text and the timing the generator
    renders (ADR 0263), so what holds for one check holds for both."""
    from terp.arch.deployment.generator import HEALTH_PROBE

    for data in _both_composes():
        assert data["services"]["api"]["healthcheck"] == {
            "test": ["CMD", "python", "-I", "-S", "-c", HEALTH_PROBE, "/health/live"],
            "interval": "30s",
            "timeout": "5s",
            "retries": 3,
            "start_period": "30s",
        }


def test_the_example_s_image_ships_its_bytecode_compiled_too() -> None:
    """The example's image installs its packages into the interpreter's own library, so one step
    compiles both, and a second one the app (ADR 0263). What is measured on it is then what a
    generated app gets."""
    text = _PROD_DOCKERFILE.read_text(encoding="utf-8")
    runtime = re.sub(r"\s*\\\n\s*", " ", text.rsplit("\nFROM ", 1)[1])
    lines = [line for line in runtime.splitlines() if not line.startswith("#")]
    compiled = [line for line in lines if "compileall" in line]
    assert compiled == [
        "RUN python -m compileall -q -j 0 --invalidation-mode checked-hash "
        "-x '/(idlelib|tkinter|turtledemo)/' "
        "\"$(python -c 'import sysconfig; print(sysconfig.get_path(\"stdlib\"))')\"",
        "RUN python -m compileall -q -j 0 --invalidation-mode checked-hash app control_plane",
    ]
    (install,) = [line for line in lines if line.startswith("RUN uv pip install")]
    order = [lines.index(line) for line in (install, compiled[0], "COPY apps/example/app app")]
    assert order == sorted(order), "the packages' bytecode is reused until a package changes"
    order = [
        lines.index(line)
        for line in ("COPY apps/example/control_plane control_plane", compiled[1], "USER terp")
    ]
    assert order == sorted(order)


def test_prod_long_running_services_restart_and_healthcheck() -> None:
    for data in _both_composes():
        for name in ("db", "api", "web", *_JOB_UNITS):
            service = data["services"][name]
            assert service.get("restart") == "unless-stopped", f"{name} needs a restart policy"
            assert "healthcheck" in service, f"{name} needs a healthcheck"


def test_prod_backend_images_are_multistage_wheel_builds() -> None:
    """Wheels-only runtime: multi-stage, no editable installs, non-root, no --reload.

    The WebSocket-capable server is named in the example's Dockerfile, which installs it
    there. The template's image installs it from the committed lock as a runtime
    dependency of the app (test_template_build_inputs.py), so the name its Dockerfile
    carries is the one CMD runs.
    """
    for path in (_PROD_DOCKERFILE, _TEMPLATE_PROD_DOCKERFILE):
        text = path.read_text(encoding="utf-8")
        # By tag in the example; by digest from the base-image table in the template, whose
        # files are the generator's render (ADR 0187).
        assert len(re.findall(r"^FROM python[:@]", text, re.MULTILINE)) == 2, (
            f"{path.name} must be multi-stage"
        )
        assert "uv build --wheel" in text
        assert "-e " not in text, f"{path.name} must not install editable"
        runtime = text.rsplit("\nFROM ", 1)[1]
        assert "\nENV ENVIRONMENT=production " in runtime
        assert "USER " in text, f"{path.name} must drop root"
        code_lines = [
            line for line in text.splitlines() if line.strip() and not line.strip().startswith("#")
        ]
        assert not any("--reload" in line for line in code_lines)
        assert 'CMD ["uvicorn", "app.main:app"' in text
        # uvicorn[standard] brings uvloop on Linux, uvicorn's default loop tries it, and the
        # egress guard refuses that import (ADR 0177). test_serving_event_loop.py runs the
        # template's command with the guard installed.
        (cmd,) = [line for line in code_lines if line.startswith("CMD ")]
        assert '"--loop", "asyncio"' in cmd, f"{path.name} must serve on asyncio, not uvloop"
    # The example's image serves only its api. The template's backs every backend unit, and
    # changed on purpose (ADR 0187): no HEALTHCHECK of its own, because a worker or a
    # scheduler that inherits an HTTP probe turns unhealthy and `docker compose up --wait`
    # then refuses the deployment. Its profile probes each api unit itself.
    assert "HEALTHCHECK" in _PROD_DOCKERFILE.read_text(encoding="utf-8")
    assert not any(
        line.startswith("HEALTHCHECK")
        for line in _TEMPLATE_PROD_DOCKERFILE.read_text(encoding="utf-8").splitlines()
    )
    assert "healthcheck" in _template_prod_compose()["services"]["api"]
    example = _PROD_DOCKERFILE.read_text(encoding="utf-8")
    assert '"uvicorn[standard]"' in example, "the example image must serve WebSockets"


def _force_included_from_outside_the_package() -> dict[str, str]:
    """Every backend force-include whose SOURCE escapes its own package directory,
    mapped to the package that declares it."""
    outside: dict[str, str] = {}
    for pyproject in (_REPO_ROOT / "packages" / "backend").rglob("pyproject.toml"):
        config = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        forced = (
            config.get("tool", {})
            .get("hatch", {})
            .get("build", {})
            .get("targets", {})
            .get("wheel", {})
            .get("force-include", {})
        )
        package = pyproject.parent
        for source in forced:
            if package.resolve() not in (package / source).resolve().parents:
                outside[source] = package.relative_to(_REPO_ROOT).as_posix()
    return outside


def test_no_backend_package_force_includes_a_file_outside_itself() -> None:
    """A force-include is resolved when the WHEEL is built, and the wheel that
    reaches PyPI is built from the sdist — which contains only the package. A
    source reaching outside it therefore resolves against the unpacked sdist and
    hatchling aborts with "Forced include not found", on the publishing path
    alone: the local gate, CI's gate job and a plain editable install all build
    from the full checkout and never notice.

    So this is not a portability nicety, it is the difference between a
    releasable package and one that fails at the last step. Ship the file inside
    the package (checked in, held to its source by a test) instead.

    Cost of learning this the other way: v0.5.5, whose build-pypi job died here."""
    offenders = _force_included_from_outside_the_package()
    assert not offenders, "; ".join(
        f"{package} force-includes {source!r} from outside its own directory"
        for source, package in sorted(offenders.items())
    )


def test_prod_web_images_build_the_bundle_and_serve_nonroot() -> None:
    for path in (_PROD_WEB_DOCKERFILE, _TEMPLATE_PROD_WEB_DOCKERFILE):
        text = path.read_text(encoding="utf-8")
        assert "build" in text and "FROM nginxinc/nginx-unprivileged" in text
        assert "HEALTHCHECK" in text


def test_prod_nginx_serves_spa_fallback_and_same_origin_api() -> None:
    for path in (_NGINX_CONF, _TEMPLATE_NGINX_CONF):
        text = path.read_text(encoding="utf-8")
        assert "try_files $uri /index.html;" in text, "SPA fallback required"
        assert "proxy_pass http://${API_UPSTREAM};" in text, "same-origin /api proxy required"
        assert "proxy_set_header Upgrade $http_upgrade;" in text
        assert 'proxy_set_header Connection "upgrade";' in text


def test_prod_nginx_leaves_the_limit_on_a_body_to_the_api() -> None:
    """The api limits every request body and answers one over it with a 413 that names the
    limit (ADR 0067). A number here is a second limit, and nginx has one when nobody writes
    any: 1 MiB, answered with a page of its own, while the files capability takes 25 MiB. So
    a body of any size goes on, and it goes on while it arrives: nginx would otherwise write
    each one to its disk first, however large (ADR 0251).

    The example's file says both in ``/api/``. The template's names neither, anywhere: an app's
    web image sets them outside that file, and ``copier update`` merges the file into the app's
    own. There a line of ours would take away the number an app wrote in its server block, and
    beside a number in ``/api/`` it would be a second one, with which nginx does not start."""
    limits = ("client_max_body_size", "proxy_request_buffering")

    def everywhere(block: list[Directive]) -> list[Directive]:
        return [each for item in block for each in (item, *everywhere(item.block or []))]

    for path, expected in (
        (_NGINX_CONF, [("client_max_body_size", "0"), ("proxy_request_buffering", "off")]),
        (_TEMPLATE_NGINX_CONF, []),
    ):
        text = path.read_text(encoding="utf-8")
        (api,) = [location for location in locations(text) if where(location) == "location /api/"]
        assert api.block is not None
        assert [(item.name, *item.args) for item in api.block if item.name in limits] == expected, path
        assert sum(item.name in limits for item in everywhere(parse(text))) == len(expected), path
        # Without 1.1 nginx reads a chunked body whole before it sends the first byte on.
        assert ("proxy_http_version", "1.1") in [(item.name, *item.args) for item in api.block], path


def test_prod_nginx_upstream_is_substituted_with_a_compose_default() -> None:
    """The /api upstream is a start-up substitution, not a baked-in hostname.

    Compose reaches the API by service name; a runtime that co-locates the two
    containers in one pod (Azure Container Apps) reaches it on localhost. One image
    must serve both, so the name is an env var — with the compose default baked in so
    `docker compose up` needs no extra configuration. The envsubst filter is part of
    the contract: without it nginx's own $uri / $host / $http_upgrade would be
    replaced with empty strings and the proxy would break in a way that only shows up
    at runtime.
    """
    for path in (_PROD_WEB_DOCKERFILE, _TEMPLATE_PROD_WEB_DOCKERFILE):
        text = path.read_text(encoding="utf-8")
        assert "/etc/nginx/templates/default.conf.template" in text, (
            f"{path} must install the config as an envsubst template"
        )
        assert "API_UPSTREAM=api:8000" in text, f"{path} must default to the compose service"
        assert "NGINX_ENVSUBST_FILTER=^API_UPSTREAM$" in text, (
            f"{path} must restrict substitution to API_UPSTREAM"
        )


def test_prod_smoke_exercises_websocket_through_nginx() -> None:
    workflow = yaml.safe_load(_PROD_SMOKE_WORKFLOW.read_text(encoding="utf-8"))
    steps = workflow["jobs"]["prod-smoke"]["steps"]
    websocket_steps = [
        step for step in steps
        if step.get("name") == "WebSocket upgrade + typed frame through production nginx"
    ]
    assert len(websocket_steps) == 1
    script = websocket_steps[0]["run"]
    assert "websockets.connect" in script
    assert "asyncio.wait_for" in script
    assert "personal.updates" in script
    assert "refresh accepted" in script


def test_prod_smoke_sends_a_large_file_through_nginx() -> None:
    """Development has no nginx, so only this lane sees what nginx does to a large body: a file
    over 1 MiB comes back byte for byte, and a body over the api's own limit gets the api's
    typed answer, whether or not it names its length (ADR 0251). It runs before the step that
    replaces the api, whose old address nginx keeps."""
    steps = yaml.safe_load(_PROD_SMOKE_WORKFLOW.read_text(encoding="utf-8"))["jobs"]["prod-smoke"]["steps"]
    names = [step.get("name") for step in steps]
    large = "Send a file over 1 MiB through nginx, and a body over the API's limit"
    assert large in names
    assert names.index(large) < names.index("Store a file through the API and read it back from a new container")
    script = steps[names.index(large)]["run"]
    made = re.search(r'head -c (\d+) /dev/urandom > "\$RUNNER_TEMP/large.bin"', script)
    assert made is not None and 1024 * 1024 < int(made[1]) < 25 * 1024 * 1024
    assert '-F "file=@$RUNNER_TEMP/large.bin;type=application/octet-stream"' in script
    assert 'cmp "$RUNNER_TEMP/large.bin" "$RUNNER_TEMP/large-back.bin"' in script
    assert "http://localhost:23100/api/v1/notes/" in script, "a module that keeps the general limit"
    assert 'for framing in "Expect:" "Transfer-Encoding: chunked"; do' in script
    assert '"413 request_too_large"' in script


def test_both_prod_images_carry_the_record_and_the_smoke_holds_the_comparison() -> None:
    """ADR 0212: the app compares the routes it serves with its record before it serves.

    That happens only where the image carries the record. The template's image copies it
    with a pattern, so an app that has none builds; the example has one, and copies it by
    name. The smoke lane then holds the start to what the api logged, because a start that
    skipped the comparison would otherwise pass like one that made it.
    """
    from terp.core.authz_surface import SURFACE_ARTIFACT

    assert (_REPO_ROOT / "apps" / "example" / SURFACE_ARTIFACT).is_file()
    example = _PROD_DOCKERFILE.read_text(encoding="utf-8")
    assert f"COPY --chmod=0444 apps/example/{SURFACE_ARTIFACT} ./" in example
    template = _TEMPLATE_PROD_DOCKERFILE.read_text(encoding="utf-8")
    assert "COPY --chmod=0444 authz-surface.jso[n] ./" in template
    for text in (example, template):
        assert text.index("WORKDIR /srv") < text.index(SURFACE_ARTIFACT[:-1]), (
            "the record lands in /srv, the directory every process of the image starts in"
        )

    workflow = yaml.safe_load(_PROD_SMOKE_WORKFLOW.read_text(encoding="utf-8"))
    (step,) = [
        step for step in workflow["jobs"]["prod-smoke"]["steps"]
        if step.get("name") == "The api compared the routes it serves with its record"
    ]
    assert f"test -f /srv/{SURFACE_ARTIFACT}" in step["run"]
    assert f'grep -F "{SURFACE_ARTIFACT} matches the routes this app serves"' in step["run"]


def test_both_prod_images_carry_the_rules_record_and_the_smoke_holds_the_comparison() -> None:
    """ADR 0231: the app compares the business rules it declares with their record too.

    The template's image copies that record with a pattern, as an app that declares no rules
    has none; the example declares rules, has the record, and copies it by name. The smoke
    lane holds the start to what the api logged, as it does for the routes.
    """
    from terp.core.rules_surface import RULES_ARTIFACT

    assert (_REPO_ROOT / "apps" / "example" / RULES_ARTIFACT).is_file()
    example = _PROD_DOCKERFILE.read_text(encoding="utf-8")
    assert f"COPY --chmod=0444 apps/example/{RULES_ARTIFACT} ./" in example
    template = _TEMPLATE_PROD_DOCKERFILE.read_text(encoding="utf-8")
    assert "COPY --chmod=0444 rules-surface.jso[n] ./" in template
    for text in (example, template):
        assert text.index("WORKDIR /srv") < text.index(RULES_ARTIFACT[:-1]), (
            "the record lands in /srv, the directory every process of the image starts in"
        )

    workflow = yaml.safe_load(_PROD_SMOKE_WORKFLOW.read_text(encoding="utf-8"))
    (step,) = [
        step for step in workflow["jobs"]["prod-smoke"]["steps"]
        if step.get("name") == "The api compared the business rules it declares with their record"
    ]
    assert f"test -f /srv/{RULES_ARTIFACT}" in step["run"]
    assert f'grep -F "{RULES_ARTIFACT} matches the business rules this app declares"' in step["run"]


def test_example_and_template_prod_profiles_share_a_topology() -> None:
    """Template parity: a generated repo deploys exactly like the dogfood app."""
    example = _prod_compose()["services"]
    for use_files in (False, True):
        template = _template_prod_compose(use_files=use_files)["services"]
        assert set(example) == set(template) == {"db", "migrate", "api", "web", *_JOB_UNITS}


def test_with_files_the_api_keeps_them_in_a_volume_its_user_can_write() -> None:
    """With the files capability on, the production profile mounts a named volume at
    the capability's storage root, so stored files outlive the container. Before, only the
    development file mounted one, and production kept them in the api container's writable
    layer, gone at the next deploy.

    The volume is writable by the user the image runs as because the image makes the
    mount point and hands it to that user before it drops to it, and Docker gives an empty
    named volume the owner of the directory it is mounted over. The Docker half, a fresh
    volume written by that user and read back from a second container, runs in template
    acceptance."""
    with_files = _template_prod_compose(use_files=True)
    assert with_files["volumes"] == {"db-data": None, "files-data": None}
    # A job the worker or the scheduler runs writes a file to the same volume as the api,
    # never to its own container's layer (ADR 0227).
    for name in ("api", *_JOB_UNITS):
        assert with_files["services"][name]["volumes"] == ["files-data:/srv/var/files"], name
    for name in ("db", "migrate", "web"):
        mounts = with_files["services"][name].get("volumes") or []
        assert "files-data:/srv/var/files" not in mounts, name
    without = _template_prod_compose()
    for name in ("api", *_JOB_UNITS):
        assert "volumes" not in without["services"][name], name
    assert without["volumes"] == {"db-data": None}

    dockerfile = _TEMPLATE_PROD_DOCKERFILE.read_text(encoding="utf-8")
    runtime = dockerfile.rsplit("\nFROM ", 1)[1]
    assert "WORKDIR /srv\n" in runtime, "the storage root, var/files, is relative to /srv"
    made = runtime.index("mkdir -p /srv/var/files && chown appuser /srv/var/files")
    assert "useradd --create-home --uid 10001 appuser" in runtime
    assert made < runtime.index("\nUSER appuser\n"), "made and handed over before the drop"


def test_the_example_keeps_its_files_in_a_volume_and_the_smoke_stores_one() -> None:
    """The example mounts files in production, so its profile holds them as the template's
    does (ADR 0218): the image makes the storage root and hands it to the user it runs as,
    the api mounts a named volume there, and the declaration says so with a backup policy.

    Before, the example's image ran as a user that could not create ``/srv/var``, and the
    smoke lane stayed green because nothing in it stored a file. Now the lane stores one
    through the API, reads it back from a new api container, and holds the start to the
    storage probe the api logged. The new container is made from the job's own composition,
    and it is the last thing the lane does against the stack, because nginx keeps the
    address of the api it replaced."""
    example = _prod_compose()
    assert example["volumes"] == {"db-data": None, "files-data": None}
    for name in ("api", *_JOB_UNITS):
        assert example["services"][name]["volumes"] == ["files-data:/srv/var/files"], name
    for name in ("db", "migrate", "web"):
        assert "files-data:/srv/var/files" not in (example["services"][name].get("volumes") or [])

    runtime = _PROD_DOCKERFILE.read_text(encoding="utf-8").rsplit("\nFROM ", 1)[1]
    assert "WORKDIR /srv\n" in runtime
    made = runtime.index("mkdir -p /srv/var/files && chown terp /srv/var/files")
    assert runtime.index("useradd --create-home --uid 10001 terp") < made
    assert made < runtime.index("\nUSER terp\n"), "made and handed over before the drop"

    declared = json.loads((_REPO_ROOT / "apps" / "example" / "deployment.json").read_text("utf-8"))
    assert declared["volumes"] == [
        {
            "id": "files-data",
            "mount": {"path": "var/files", "units": ["api"]},
            "backup": {"every": "P1D", "keep": "P30D"},
        }
    ]

    workflow = yaml.safe_load(_PROD_SMOKE_WORKFLOW.read_text(encoding="utf-8"))
    ordered = workflow["jobs"]["prod-smoke"]["steps"]
    steps = {step.get("name"): step.get("run", "") for step in ordered}
    # Every call runs on the job's composition, the runtime-role overlay included: a step
    # that names a file of its own makes an api the job does not declare.
    assert "compose.runtime-role.yml" in workflow["env"]["COMPOSE_FILE"]
    assert [
        name for name, run in steps.items() if re.search(r"docker compose\s+(-f|--file)\b", run)
    ] == []
    probed = steps["The api checked that it can write its storage root"]
    assert "boot checks passed: [a-z_, ]*files_storage" in probed
    assert 'grep -F "not on a mounted volume"' in probed
    stored = steps["Store a file through the API and read it back from a new container"]
    assert "-X POST http://localhost:23100/api/v1/files/" in stored
    assert '-F "file=@$RUNNER_TEMP/upload.txt;type=text/plain"' in stored
    assert 'cmp "$RUNNER_TEMP/upload.txt" "$RUNNER_TEMP/download.txt"' in stored
    assert "--force-recreate api" in stored
    assert 'assert response.read() == b"prod-smoke stored bytes\\n"' in stored
    # nginx keeps the address of the api the step replaced, so nothing runs against the
    # stack after it: only the logs on a failure and the teardown.
    names = [step.get("name") for step in ordered]
    after = ordered[names.index("Store a file through the API and read it back from a new container") + 1 :]
    assert after and all(step.get("if") in ("failure()", "always()") for step in after), [
        step.get("name") for step in after
    ]


# ---- app-declared environment variables (plan: app-declared-environment-config) --

_APP_ENV_SEAM = [{"path": ".app.env", "required": False}]
_ENV_SCHEMA_PATHS = (
    _REPO_ROOT / "apps" / "example" / "environment.schema.json",
    _REPO_ROOT / "template" / "project" / "environment.schema.json",
)
_ENV_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_PLATFORM_OWNED_NAMES = {
    "SECRET_KEY",
    "POSTGRES_PASSWORD",
    "TERP_RUNTIME_DB_PASSWORD",
    "TERP_MIGRATION_DATABASE_URL",
    "DATABASE_URL",
    "ENVIRONMENT",
    "WEB_PORT",
    "BACKEND_CORS_ORIGINS",
    "TERP_RELEASE_TAG",
    "TERP_EDGE_HOPS",
}


def test_the_platform_owned_names_are_the_ones_the_cli_refuses() -> None:
    """One owner per variable: every name the profile interpolates for the platform, the
    per-release tag among them, is one a manifest may not declare into ``.app.env``."""
    from terp.arch.deployment.generator import RELEASE_TAG_VARIABLE
    from terp.cli.envschema import PLATFORM_OWNED_NAMES

    assert PLATFORM_OWNED_NAMES == _PLATFORM_OWNED_NAMES
    assert RELEASE_TAG_VARIABLE in PLATFORM_OWNED_NAMES


def test_prod_backend_forwards_app_declared_env() -> None:
    """The one generic seam: backend services read the optional .app.env the
    deploy pipeline renders from environment.schema.json. `required: false`
    keeps plain `docker compose up` working; the frontend (build-time vars
    only) deliberately gets no seam.

    Changed on purpose by ADR 0187: the template's profile is the generator's render, which
    lists on each backend unit `.app.env` and then that unit's own `.app.<id>.env` (where
    the manifest routes a variable scoped to it), while `x-backend` keeps `.app.env` alone,
    so a service an app added through the merge key still inherits it. The example app's
    profile is its own and keeps the single seam."""
    example, template = _prod_compose(), _template_prod_compose()
    for name in ("migrate", "api", *_JOB_UNITS):
        assert example["services"][name].get("env_file") == _APP_ENV_SEAM, (
            f"{name} must read the optional .app.env (app-declared variables)"
        )
        assert template["services"][name].get("env_file") == [
            *_APP_ENV_SEAM, {"path": f".app.{name}.env", "required": False}
        ], f"{name} reads .app.env, then its own .app.{name}.env"
    assert template["x-backend"]["env_file"] == _APP_ENV_SEAM
    for data in (example, template):
        assert "env_file" not in data["services"]["web"]


def test_environment_schema_manifest_is_present_and_well_shaped() -> None:
    """The app-declared variable manifest ships (empty) with every app: names
    are UPPER_SNAKE, platform-owned names are never shadowed, and the shape
    matches the target kinds' environment_schema dialect."""
    for path in _ENV_SCHEMA_PATHS:
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["type"] == "object", path
        properties = data["properties"]
        assert isinstance(properties, dict) and len(properties) <= 50, path
        assert isinstance(data["required"], list), path
        for name in data["required"]:
            assert name in properties, f"{path}: required key {name!r} is undeclared"
        for name in properties:
            assert _ENV_NAME_RE.fullmatch(name), f"{path}: {name!r} is not UPPER_SNAKE"
            assert name not in _PLATFORM_OWNED_NAMES, (
                f"{path}: {name!r} is platform-owned — one owner per variable"
            )


def test_rendered_app_env_is_excluded_from_every_build_context() -> None:
    root_ignore = (_REPO_ROOT / ".dockerignore").read_text(encoding="utf-8")
    template_ignore = (
        _REPO_ROOT / "template" / "project" / ".dockerignore"
    ).read_text(encoding="utf-8")
    assert "**/.app.env" in root_ignore
    assert ".app.env" in template_ignore
