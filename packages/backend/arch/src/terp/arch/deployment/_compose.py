"""The production profile a declaration renders to (ADR 0187 decision 5).

A plan is worked out once from a declaration that no refusal stops, then written in a fixed
key order, units and volumes in declaration order.
"""

from __future__ import annotations

from dataclasses import dataclass

from terp.arch.deployment._generator_text import (
    _HEARTBEAT_TIMING,
    _LOGGING,
    _PROFILE_INTRO,
    _TIMING,
    APP_ROOT,
    BACKEND_DOCKERFILE,
    CORS_ORIGINS,
    DEFAULT_COMMANDS,
    EXTERNAL_DATABASE_URL,
    FRONTEND_DOCKERFILE,
    HEADER,
    HEALTH_PROBE,
    HEARTBEAT_PROBE,
    KEY_SEAM,
    MIGRATION_STEP,
    MOUNT_PATH,
    NO_DATABASE_URL,
    PROBE_PYTHON,
    migration_url,
    RELEASE_TAG_SEAM,
    SITE_DOCKERFILE,
    API_PORT,
    WEB_PORT,
    heartbeat_role,
)
from terp.arch.deployment._refusals import _backend_ids, _fronts, _upstream
from terp.arch.deployment._static_site import SITE_HEALTH_PATH, SITE_PORT_DEFAULT, STATIC_SITE, site_port
from terp.arch.deployment._yaml import _flow, fixed, scalar, value
from terp.arch.deployment.reader import Declaration, Unit
from terp.arch.deployment.tables import KindRecipe, Tables


@dataclass(frozen=True)
class _Plan:
    """What the declaration renders to, worked out once before anything is written."""

    declaration: Declaration
    project: str
    tables: Tables
    kinds: dict[str, KindRecipe]
    backend: tuple[str, ...]
    builder: str | None
    upstream: str | None
    migration_step: str | None
    database: Unit | None
    frontend: bool

    def unit(self, ident: str) -> Unit:
        return next(unit for unit in self.declaration.units if unit.id == ident)

    def kind_of(self, ident: str) -> str:
        """kind | api | web | site | one-shot | worker | scheduler | other."""
        unit = self.unit(ident)
        if unit.kind is not None:
            return "kind"
        if unit.role == "web" and self.declaration.recipe(ident) == STATIC_SITE:
            return "site"
        if unit.role in ("api", "web", "one-shot", "worker", "scheduler"):
            return unit.role
        return "other"

    def command_of(self, ident: str) -> tuple[str, ...] | None:
        """The command a backend unit runs: the migration step, its own, or its role's."""
        unit = self.unit(ident)
        if ident == self.migration_step:
            return MIGRATION_STEP
        if unit.command is None:
            return DEFAULT_COMMANDS.get(self.kind_of(ident))
        return unit.command

    def heartbeat_of(self, ident: str) -> str | None:
        """The heartbeat a backend unit's command writes, which its check reads (ADR 0191)."""
        if self.kind_of(ident) in ("kind", "web", "site"):
            return None
        return heartbeat_role(self.command_of(ident))


def _plan(declaration: Declaration, project: str, tables: Tables, frontend: bool) -> _Plan:
    kinds = {
        unit.id: recipe
        for unit in declaration.units
        if unit.kind is not None and (recipe := tables.recipe(unit.kind)) is not None
    }
    backend = tuple(_backend_ids(declaration))
    apis = [ident for ident in backend if _role(declaration, ident) == "api"]
    builder = apis[0] if apis else (backend[0] if backend else None)
    web = next((unit for unit in declaration.units if _fronts(declaration, unit)), None)
    database = next(
        (unit for unit in declaration.units if unit.kind is not None and unit.role == "database"),
        None,
    )
    steps = [
        unit.id
        for unit in declaration.units
        if unit.kind is None and unit.role == "one-shot" and unit.command is None
    ]
    return _Plan(
        declaration=declaration,
        project=project,
        tables=tables,
        kinds=kinds,
        backend=backend,
        builder=builder,
        upstream=_upstream(web, apis) if web is not None else None,
        migration_step=steps[0] if steps else None,
        database=database,
        frontend=frontend,
    )


def _role(declaration: Declaration, ident: str) -> str:
    return next(unit.role for unit in declaration.units if unit.id == ident)


def _image(plan: _Plan, tier: str) -> str:
    """An image this profile builds, named after the project and tagged per release."""
    return fixed(f"{plan.project}-{tier}-prod:{RELEASE_TAG_SEAM}")


def _env_files(ident: str, indent: str) -> list[str]:
    return [
        f"{indent}env_file:",
        f"{indent}  - path: .app.env",
        f"{indent}    required: false",
        f"{indent}  - path: {scalar(f'.app.{ident}.env', leading_id=False)}",
        f"{indent}    required: false",
    ]


def _backend_block(plan: _Plan) -> list[str]:
    lines = [
        "x-backend: &backend",
        f"  image: {_image(plan, 'backend')}",
        "  # The per-release tag: required, so a release's images stay on the host beside",
        "  # the next one's and the previous release can be started again (ADR 0185).",
        "  # App-declared environment variables (environment.schema.json): the deploy",
        "  # pipeline renders exactly the declared keys into .app.env per environment.",
        "  # Optional by design -- plain `docker compose up` works without the file. Each",
        "  # backend unit lists it again, then its own .app.<id>.env.",
        "  # No healthcheck, here or in the image: only an api unit serves HTTP, and each one",
        "  # carries its own probe. A unit with none is ready once it runs, which is what",
        "  # `docker compose up --wait` waits for; a disabled check would make it refuse.",
        "  env_file:",
        "    - path: .app.env",
        "      required: false",
        "  environment: &backend-env",
    ]
    if plan.database is not None:
        lines.extend(_seam(plan.database, plan.kinds[plan.database.id]))
    elif plan.declaration.external_database:
        lines += [
            "    # Required: the database this deployment does not run (externalDatabase).",
            f"    DATABASE_URL: {EXTERNAL_DATABASE_URL}",
        ]
    else:
        lines += [
            "    # Required: no unit of this deployment runs the database.",
            f"    DATABASE_URL: {NO_DATABASE_URL}",
        ]
    lines += [
        f"    SECRET_KEY: {KEY_SEAM}",
        "    ENVIRONMENT: production",
        f"    BACKEND_CORS_ORIGINS: '{CORS_ORIGINS}'",
    ]
    for unit in plan.declaration.units:
        if unit.kind is not None and unit.role == "store" and unit.id in plan.kinds:
            lines.extend(_seam(unit, plan.kinds[unit.id]))
    return lines


def _seam(unit: Unit, recipe: KindRecipe) -> list[str]:
    url = recipe.service_url().replace("{host}", unit.id)
    return [
        f"    # Unset: the bundled `{unit.id}` service. Set: any external {recipe.title} -- the "
        "seam an",
        f"    # external-{unit.role} deployment overrides (nothing else in the profile changes).",
        f"    {recipe.variable}: {url}",
    ]


#: What a unit waits for in each unit it depends on, in Terp's words, by what that unit is.
_WAITS = {"kind": "healthy", "api": "healthy", "web": "healthy", "site": "healthy", "one-shot": "completed"}

#: Compose's word for each of Terp's conditions.
COMPOSE_CONDITIONS = {
    "started": "service_started",
    "healthy": "service_healthy",
    "completed": "service_completed_successfully",
}


def condition_of(plan: _Plan, ident: str) -> str:
    """What a unit that depends on *ident* waits for: ``started``, ``healthy`` or ``completed``.

    The profile writes it in Compose's words and the resolved deployment in Terp's, both from
    here, so the two cannot disagree on a start order.
    """
    if plan.heartbeat_of(ident) is not None:
        return "healthy"
    return _WAITS.get(plan.kind_of(ident), "started")


def _depends_on(plan: _Plan, unit: Unit) -> list[str]:
    if not unit.depends_on:
        return []
    lines = ["    depends_on:"]
    for ident in unit.depends_on:
        condition = COMPOSE_CONDITIONS[condition_of(plan, ident)]
        lines += [f"      {scalar(ident)}:", f"        condition: {condition}"]
    return lines


def _probe(test: str, timing: tuple[str, ...] = _TIMING) -> list[str]:
    return ["    healthcheck:", f"      test: {test}", *(f"      {line}" for line in timing)]


#: A probe in Compose's form: ``CMD`` and an argv, or ``CMD-SHELL`` and a script, then the
#: timing lines the profile writes under it.
Probe = tuple[tuple[str, ...], tuple[str, ...]]


def api_probe(unit: Unit) -> Probe:
    """An api unit's probe: its liveness path, asked over HTTP from inside the container."""
    return ("CMD", *PROBE_PYTHON, HEALTH_PROBE, str(unit.liveness_path)), _TIMING


def heartbeat_probe(heartbeat: str) -> Probe:
    """A loop's probe: the heartbeat file its command writes is fresh (ADR 0191)."""
    return ("CMD", *PROBE_PYTHON, HEARTBEAT_PROBE, heartbeat), _HEARTBEAT_TIMING


def probe_of(plan: _Plan, unit: Unit) -> Probe | None:
    """The one probe *unit*'s service carries, or ``None``.

    The profile writes each probe from the helpers here and the resolved deployment reads them
    into its own form, so the two carry one probe for every unit.
    """
    kind = plan.kind_of(unit.id)
    if kind == "kind":
        return plan.kinds[unit.id].healthcheck, _TIMING
    if kind == "web":
        return ("CMD-SHELL", "wget -q -O /dev/null http://127.0.0.1:8080/"), _TIMING
    if kind == "site":
        return ("CMD-SHELL", f"wget -q -O /dev/null http://127.0.0.1:8080{SITE_HEALTH_PATH}"), _TIMING
    if kind == "api":
        return api_probe(unit)
    heartbeat = plan.heartbeat_of(unit.id)
    return heartbeat_probe(heartbeat) if heartbeat is not None else None


def _kind_service(plan: _Plan, unit: Unit) -> list[str]:
    recipe = plan.kinds[unit.id]
    entry = plan.tables.datastores.find(str(unit.kind), str(unit.version))
    assert entry is not None  # refused before planning
    lines = [
        f"  {scalar(unit.id)}:",
        f"    # {recipe.title} {unit.version}, pinned by digest to the datastore table this",
        "    # framework release publishes (terp-arch's datastore-table.json, ADR 0184): a tag",
        "    # can move under a deployed app, and a declared `kind` unit must run exactly this.",
        f"    image: {entry.image}",
    ]
    if unit.command is not None:
        lines.append(f"    command: {_flow(unit.command)}")
    lines.append("    restart: unless-stopped")
    if recipe.environment:
        lines.append("    environment:")
        lines += [f"      {name}: {text}" for name, text in recipe.environment]
    lines += ["    volumes:", f"      - {scalar(f'{unit.id}-data:{recipe.data_path}')}"]
    lines += _depends_on(plan, unit)
    test, timing = _carried_probe(plan, unit)
    lines += _probe(_flow(test, fixed), timing)
    return lines


def _migration_environment(plan: _Plan) -> list[str]:
    if plan.database is None:
        default = EXTERNAL_DATABASE_URL if plan.declaration.external_database else NO_DATABASE_URL
        return ["    environment:", "      <<: *backend-env", f"      DATABASE_URL: {migration_url(default)}"]
    recipe = plan.kinds[plan.database.id]
    if recipe.runtime_url is None:
        return []
    owner = recipe.url.replace("{host}", plan.database.id)
    default = "${" + recipe.variable + ":-" + owner + "}"
    return ["    environment:", "      <<: *backend-env", f"      {recipe.variable}: {migration_url(default)}"]


def _backend_service(plan: _Plan, unit: Unit) -> list[str]:
    kind = plan.kind_of(unit.id)
    lines: list[str] = []
    command = plan.command_of(unit.id)
    if unit.id == plan.migration_step:
        lines += [
            "  # The migration step: brings every package's schema to head before the units that",
            "  # wait for it start. The boot guard of every unit that builds the app",
            "  # (PendingMigrationsError) backs it up at runtime.",
        ]
    elif unit.command is None and kind in DEFAULT_COMMANDS:
        lines.append(
            "  # Drains the durable outbox until it is stopped (`terp jobs worker --forever`)."
            if kind == "worker"
            else "  # Fires the declared schedules until it is stopped (`terp jobs scheduler`)."
        )
    lines += [f"  {scalar(unit.id)}:", "    <<: *backend"]
    if unit.id == plan.builder:
        lines += [
            "    # The one service that declares the backend build: one builder produces the",
            "    # shared tag (concurrent builds of one tag race in the exporter), and every",
            "    # other backend unit runs it.",
            "    build:",
            "      context: .",
            f"      dockerfile: {BACKEND_DOCKERFILE}",
        ]
    if command is not None:
        lines.append(f"    command: {_flow(command)}")
    if unit.id == plan.migration_step:
        lines += _migration_environment(plan)
    lines += _env_files(unit.id, "    ")
    if kind not in ("api", "one-shot"):
        lines.append("    init: true")
    lines.append('    restart: "no"' if kind == "one-shot" else "    restart: unless-stopped")
    if kind == "api" and plan.upstream is None:
        lines += [
            "    ports:",
            "      # 23200, not 8000: no web tier fronts this api, so it is the deployment's",
            "      # only way in (ADR 0202), one range step past the web tier's 23100. A",
            "      # deployment sets API_PORT explicitly -- this default only decides what a",
            "      # first `docker compose -f docker-compose.prod.yml up` grabs on a machine",
            "      # that is also running the developer's own things.",
            f"      - {fixed(API_PORT)}",
        ]
    mounts = [
        volume.id
        for volume in plan.declaration.volumes
        if volume.mount is not None and unit.id in volume.mount.units
    ]
    if mounts:
        lines += [
            "    # The files capability's storage root. The backend image makes it, owned by the",
            "    # user the image runs as, and Docker gives an empty named volume the owner of",
            "    # the directory it is mounted over, so that user can write the volume.",
            "    volumes:",
        ]
        lines += [
            f"      - {value(f'{volume}:{APP_ROOT}/{MOUNT_PATH}')}" for volume in mounts
        ]
    lines += _depends_on(plan, unit)
    if kind == "api":
        test, timing = api_probe(unit)
        lines += _probe(
            "[" + ", ".join(fixed(part) for part in test[:-1]) + f", {value(test[-1])}]", timing
        )
    heartbeat = plan.heartbeat_of(unit.id)
    if heartbeat is not None:
        lines += [
            "    # Healthy while the heartbeat its loop writes is fresh (ADR 0191). The probe",
            "    # reads a file in the container, so it needs no HTTP, no database and no app.",
        ]
        test, timing = heartbeat_probe(heartbeat)
        lines += _probe("[" + ", ".join(fixed(part) for part in test) + "]", timing)
    return lines


def _web_service(plan: _Plan, unit: Unit) -> list[str]:
    lines = [
        f"  {scalar(unit.id)}:",
        "    build:",
        "      context: .",
        f"      dockerfile: {FRONTEND_DOCKERFILE}",
        f"    image: {_image(plan, 'frontend')}",
        "    restart: unless-stopped",
    ]
    if plan.upstream != "api":
        lines += [
            "    environment:",
            "      # The api unit this tier proxies /api to; the image's default is api:8000.",
            f"      API_UPSTREAM: {scalar(f'{plan.upstream}:8000')}",
        ]
    lines += [
        "    ports:",
        "      # 23100, not 8080: the same argument as the development file, one range up.",
        "      # A deployment sets WEB_PORT explicitly -- this default only decides what a",
        "      # first `docker compose -f docker-compose.prod.yml up` grabs on a machine",
        "      # that is also running the developer's own things.",
        f"      - {fixed(WEB_PORT)}",
    ]
    lines += _depends_on(plan, unit)
    test, timing = _carried_probe(plan, unit)
    lines += _probe(_flow(test, fixed), timing)
    return lines


def _site_service(plan: _Plan, unit: Unit) -> list[str]:
    """A static site (ADR 0198): built from site/, proxying nothing, on a port of its own."""
    return [
        f"  {scalar(unit.id)}:",
        "    # A static site the static-site recipe builds from site/ (ADR 0198): it proxies",
        "    # nothing, so a page reaches nothing of the app, and its own nginx answers its probe.",
        "    build:",
        "      context: .",
        f"      dockerfile: {SITE_DOCKERFILE}",
        f"    image: {_image(plan, 'site')}",
        "    restart: unless-stopped",
        "    ports:",
        f"      # {SITE_PORT_DEFAULT}, the port after the web tier's: a deployment sets this unit's",
        "      # variable explicitly -- this default only decides what a first",
        "      # `docker compose -f docker-compose.prod.yml up` grabs.",
        f"      - {fixed(site_port(unit.id))}",
        *_depends_on(plan, unit),
        *_probe(*_flow_probe(plan, unit)),
    ]


def _carried_probe(plan: _Plan, unit: Unit) -> Probe:
    """The probe of a unit that always carries one: a ``kind`` unit, a web tier, a site."""
    probe = probe_of(plan, unit)
    assert probe is not None  # every kind, web and site unit has its probe
    return probe


def _flow_probe(plan: _Plan, unit: Unit) -> tuple[str, tuple[str, ...]]:
    test, timing = _carried_probe(plan, unit)
    return _flow(test, fixed), timing


def _profile(plan: _Plan) -> str:
    lines = [
        *HEADER.splitlines(),
        *_PROFILE_INTRO.splitlines(),
        f"name: {scalar(f'{plan.project}-prod', leading_id=False)}",
        "",
    ]
    if plan.backend:
        lines += [*_backend_block(plan), ""]
    lines += [*_LOGGING.splitlines(), "", "services:"]
    for index, unit in enumerate(plan.declaration.units):
        if index:
            lines.append("")
        kind = plan.kind_of(unit.id)
        if kind == "kind":
            lines += _kind_service(plan, unit)
        elif kind == "web":
            lines += _web_service(plan, unit)
        elif kind == "site":
            lines += _site_service(plan, unit)
        else:
            lines += _backend_service(plan, unit)
        lines.append("    logging: *container-logging")
    volumes = [f"{unit.id}-data" for unit in plan.declaration.units if unit.kind is not None]
    volumes += [volume.id for volume in plan.declaration.volumes]
    if volumes:
        lines += ["", "volumes:", *(f"  {scalar(name)}:" for name in volumes)]
    return "\n".join(lines) + "\n"
