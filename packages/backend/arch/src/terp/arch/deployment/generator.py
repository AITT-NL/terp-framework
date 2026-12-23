"""The generator: a generated app's build files, rendered from its declaration (ADR 0187).

Where ``deployment.json`` says ``"build": "generated"`` the production build files are the
framework's to write: ``Dockerfile.prod`` when a unit runs the backend image,
``frontend/Dockerfile.prod`` when a ``web`` unit names no recipe, ``site/Dockerfile.prod``
when one names ``static-site`` (ADR 0198), and ``docker-compose.prod.yml`` always. The
template's own three files are this function's render of the seed, held byte for byte by a
test, so the two cannot drift and a hardening change is made once.

:func:`generate` is a **pure function** of the typed declaration, the project name, whether
the checkout holds ``frontend/package-lock.json`` and ``site/package-lock.json``, and the
framework release's tables
(:mod:`terp.arch.deployment.tables`). It imports the standard library and the reader's own
modules only, does no I/O, and returns every file or none: a map of path to bytes, or the
refusals in the reader's finding shape. It refuses what it cannot render faithfully and never
what it would rather not, and each refusal names ``own`` as the way out.

**One encoder per grammar.** The output is UTF-8 and ASCII-only, LF, one final newline, no
trailing whitespace, a fixed key order, units and volumes in declaration order, and no
timestamp, path or version in a file. Every fragment is typed as fixed text or a value, and
quoting is decided on the finished scalar: a command element, a health path and a mount path
are always double-quoted with every ``$`` doubled, so compose never interpolates them; a
scalar built only from ids and fixed text stands plain when both YAML 1.1 and 1.2 read it as
a string (and, for one that starts with an id, when that id does not start with a digit). The
Dockerfiles take no declaration value in this version. The backend image carries no
``HEALTHCHECK``: an ``api`` unit is probed on its liveness path, a unit running ``terp jobs
worker --forever`` or ``terp jobs scheduler`` on the heartbeat that command writes (ADR 0191),
and any other unit that serves no request gets no check, because Compose's ``up --wait``
refuses both an unhealthy container and a disabled check, and ready-once-running is the truth
for such a unit.

Its parts are modules of their own: the refusals (:mod:`._refusals`), the profile
(:mod:`._compose`), the one YAML encoder (:mod:`._yaml`) and the fixed text, the Dockerfiles
among it (:mod:`._generator_text`).

:func:`escape_findings` is the audit an executor runs over a carried profile without
rendering it: every ``$`` in a parsed scalar or key is half of a ``$$`` or opens one of the
fixed interpolations this module writes, at the place it writes it.
"""

from __future__ import annotations

import re

from terp.arch.deployment._compose import _plan, _profile
from terp.arch.deployment._generator_text import (
    _BACKEND_DOCKERFILE,
    _FRONTEND_DOCKERFILE,
    APP_ROOT,
    BACKEND_DOCKERFILE,
    CORS_ORIGINS,
    DEFAULT_COMMANDS,
    EXTERNAL_DATABASE_URL,
    FRONTEND_DOCKERFILE,
    FRONTEND_LOCK,
    HEADER,
    HEALTH_PROBE,
    HEARTBEAT_PROBE,
    KEY_SEAM,
    MIGRATION_STEP,
    MOUNT_PATH,
    NO_DATABASE_URL,
    migration_url,
    OWN_REMEDY,
    OWNED_PATHS,
    PROFILE,
    PROFILE_FILE,
    RELEASE_TAG_SEAM,
    RELEASE_TAG_VARIABLE,
    SITE_DOCKERFILE,
    SITE_LOCK,
    SUITE_DOCKERFILE,
    SUITE_LOCK,
    API_PORT,
    PUBLISH_ADDRESS,
    WEB_PORT,
    heartbeat_role,
)
from terp.arch.deployment._refusals import RUNTIME_PACKAGES, refusals
from terp.arch.deployment._conformance_suite import (
    HTTPS_COMMAND,
    HTTPS_MARKER,
    SUITE_COMMAND,
    SUITE_READS,
    suite_dockerfile,
    suite_image,
)
from terp.arch.deployment._static_site import (
    _SITE_DOCKERFILE,
    SITE_PORT_PATTERN,
    STATIC_SITE,
    site_port,
)
from terp.arch.deployment._yaml import fixed, plain_safe, scalar, value
from terp.arch.deployment.reader import Declaration, Finding
from terp.arch.deployment.tables import Tables


def _dockerfile(template: str, tables: Tables, names: tuple[str, ...]) -> str:
    text = template
    for name in names:
        base = tables.base_images.get(name)
        text = text.replace(f"@@{name.upper()}_TAG@@", base.tag).replace(
            f"@@{name.upper()}@@", base.image
        )
    return text


_NATIVE = r"""RUN --mount=type=tmpfs,target=/var/lib/apt/lists \
    printf '%s\n' 'deb [check-valid-until=no signed-by=/usr/share/keyrings/debian-archive-keyring.gpg] https://snapshot.debian.org/archive/debian/20261212T000000Z/ trixie main' > /tmp/terp.list \
    && export APT_CONFIG=/tmp/terp.conf \
    && printf '%s\n' 'Dir::Etc::sourcelist "/tmp/terp.list";' 'Dir::Etc::sourceparts "-";' > "$APT_CONFIG" \
    && apt-get update --error-on=any \
    && apt-get install -y --no-install-recommends @@LIBRARIES@@ \
    && rm -f /tmp/terp.list /tmp/terp.conf
"""


def _backend_dockerfile(packages: tuple[str, ...], tables: Tables) -> str:
    python = "python313" if "python3.13" in packages else "python"
    template = _BACKEND_DOCKERFILE.replace("@@PYTHON", "@@" + python.upper())
    libraries = [p for p in RUNTIME_PACKAGES if p != "python3.13" and p in packages]
    if libraries:
        install = _NATIVE.replace("@@LIBRARIES@@", " ".join(libraries))
        template = template.replace("WORKDIR /srv\n", "WORKDIR /srv\n\n" + install)
    return _dockerfile(template, tables, ("uv", python))


def generate(
    declaration: Declaration,
    project: str,
    *,
    tables: Tables,
    frontend_lock: bool,
    site_lock: bool = False,
    conformance_lock: bool = False,
    conformance_https: bool = False,
) -> tuple[dict[str, bytes], list[Finding]]:
    """The generator-owned files *declaration* renders to, or every reason it cannot.

    *project* is ``[project].name`` from ``pyproject.toml``, used verbatim; *frontend_lock*,
    *site_lock* and *conformance_lock* say whether the checkout holds
    ``frontend/package-lock.json``, ``site/package-lock.json`` and
    ``conformance/package-lock.json`` (a caller that does not say is answered as for one
    without). The last renders the conformance suite's image (ADR 0219).
    *conformance_https* selects its isolated HTTPS launcher (ADR 0249).
    *tables* are the framework release's
    (:func:`terp.arch.deployment.tables.published_tables`). Returns ``(files, [])`` - a path
    the declaration renders nothing for is absent from *files* - or ``({}, findings)``. Two
    calls with the same inputs return the same bytes, in any process.
    """
    found = refusals(
        declaration, project, tables=tables, frontend_lock=frontend_lock, site_lock=site_lock
    )
    if found:
        return {}, found
    plan = _plan(declaration, project, tables, frontend_lock)
    files = {PROFILE: _profile(plan)}
    if plan.backend:
        files[BACKEND_DOCKERFILE] = _backend_dockerfile(declaration.system_packages, tables)
    if plan.upstream is not None:
        files[FRONTEND_DOCKERFILE] = _dockerfile(_FRONTEND_DOCKERFILE, tables, ("node", "nginx"))
    if any(plan.kind_of(unit.id) == "site" for unit in declaration.units):
        files[SITE_DOCKERFILE] = _dockerfile(_SITE_DOCKERFILE, tables, ("node", "nginx"))
    if conformance_lock:
        base = tables.base_images.get("playwright")
        version = tables.base_images.playwright_version
        files[SUITE_DOCKERFILE] = suite_dockerfile(base.image, base.tag, version, https=conformance_https)
    return {path: files[path].encode("ascii") for path in OWNED_PATHS if path in files}, []


_ID = r"[a-z0-9][a-z0-9_.-]{0,62}"

#: A project name as an image name starts with it: the characters compose and Docker both
#: accept, which never include a ``$``.
_PROJECT = r"[a-z0-9][a-z0-9_.-]*"


def fixed_interpolations(tables: Tables) -> tuple[tuple[str, re.Pattern[str]], ...]:
    """Every interpolation the generator writes, as (place, the exact scalar it may be).

    A place is the last two steps of the path to a mapping value - its key and the key
    above it, ``environment.SECRET_KEY`` - or, for an item of a list, the list's own key,
    ``ports[]``; ``*.image`` is an ``image`` under any key, a service or ``x-backend``. The
    closed list an executor carries, which a framework release only extends: 0.35 added
    the per-release tag of ADR 0185 on the two image names, 0.36.1 the api unit's own host
    port, published when no web tier fronts it (ADR 0202), and 0.40.0 a static site's own
    host port and its image name (ADR 0198).
    """
    # Also accept the exact port forms in releases signed before the loopback default.
    address = f"(?:{re.escape(PUBLISH_ADDRESS)})?"
    places = [
        ("environment.DATABASE_URL", re.escape(EXTERNAL_DATABASE_URL)),
        ("environment.DATABASE_URL", re.escape(NO_DATABASE_URL)),
        ("environment.DATABASE_URL", re.escape(migration_url(EXTERNAL_DATABASE_URL))),
        ("environment.DATABASE_URL", re.escape(migration_url(NO_DATABASE_URL))),
        ("environment.SECRET_KEY", re.escape(KEY_SEAM)),
        ("environment.BACKEND_CORS_ORIGINS", re.escape(CORS_ORIGINS)),
        ("ports[]", address + re.escape(WEB_PORT.removeprefix(PUBLISH_ADDRESS))),
        ("ports[]", address + re.escape(API_PORT.removeprefix(PUBLISH_ADDRESS))),
        ("ports[]", address + SITE_PORT_PATTERN),
        ("*.image", rf"{_PROJECT}-(?:backend|frontend)-prod:{re.escape(RELEASE_TAG_SEAM)}"),
        ("*.image", rf"{_PROJECT}-site-prod:{re.escape(RELEASE_TAG_SEAM)}"),
    ]
    for recipe in tables.recipes:
        url = re.escape(recipe.url).replace(re.escape("{host}"), _ID)
        places.append(
            (f"environment.{recipe.variable}", rf"\$\{{{recipe.variable}:-{url}\}}")
        )
        if recipe.runtime_url is not None:
            owner = "${" + recipe.variable + ":-" + recipe.url + "}"
            for seam in (recipe.service_url(), migration_url(owner)):
                places.append((f"environment.{recipe.variable}", re.escape(seam).replace(re.escape("{host}"), _ID)))
        for name, text in recipe.environment:
            if "$" in text:
                places.append((f"environment.{name}", re.escape(text)))
    return tuple((place, re.compile(pattern)) for place, pattern in places)


def _literal(text: str) -> bool:
    """Whether every ``$`` in *text* is half of a ``$$``."""
    return "$" not in text.replace("$$", "")


def _at(where: str, place: str) -> bool:
    """Whether a fixed interpolation's *where* names *place* (``*.`` is any key above)."""
    if where.startswith("*."):
        return "." in place and place.rsplit(".", 1)[1] == where[2:]
    return where == place


_SITE_PORT = re.compile(SITE_PORT_PATTERN)


def escape_findings(
    profile: object, tables: Tables, *, sites: tuple[str, ...] | list[str] = ()
) -> list[str]:
    """Every scalar or key of a parsed profile through which compose would interpolate.

    Over the parsed values, never the text: each ``$`` is half of a ``$$`` or the scalar
    is exactly one of :func:`fixed_interpolations` at its place.

    A site's port is bound further (ADR 0198 decision 4). The list names its shape,
    ``${WEB_PORT_<UNIT>:-23101}:8080``, which any service could carry any number of times
    and so publish itself on a variable a deploy sets for another unit. It is taken only
    on the service of a unit in *sites*, the declared units a static-site recipe builds,
    as that unit's own variable, once.
    """
    allowed = fixed_interpolations(tables)
    found: list[str] = []
    published: set[str] = set()

    def site_port_refusal(node: str, path: tuple[str, ...]) -> str | None:
        unit = path[1] if len(path) == 3 and path[0] == "services" else None
        if unit not in sites or node.removeprefix(PUBLISH_ADDRESS) != site_port(unit).removeprefix(PUBLISH_ADDRESS):
            return (
                f"{'.'.join(path)}: {node!r} is a static site's port, which only the service "
                "of a unit the static-site recipe builds may publish, on that unit's own "
                "variable"
            )
        if unit in published:
            return f"{'.'.join(path)}: {node!r} publishes the site {unit} a second time"
        published.add(unit)
        return None

    def walk(node: object, path: tuple[str, ...]) -> None:
        if isinstance(node, dict):
            for key, item in node.items():
                if isinstance(key, str) and not _literal(key):
                    found.append(f"{'.'.join(path) or '(top)'}: the key {key!r} interpolates")
                walk(item, (*path, str(key)))
        elif isinstance(node, list):
            for item in node:
                walk(item, (*path[:-1], f"{path[-1]}[]") if path else ("[]",))
        elif isinstance(node, str) and not _literal(node):
            place = path[-1] if path[-1].endswith("[]") else ".".join(path[-2:])
            if not any(_at(where, place) and pattern.fullmatch(node) for where, pattern in allowed):
                found.append(f"{'.'.join(path)}: {node!r} interpolates outside the fixed list")
            elif place == "ports[]" and _SITE_PORT.fullmatch(node.removeprefix(PUBLISH_ADDRESS)):
                refusal = site_port_refusal(node, path)
                if refusal is not None:
                    found.append(refusal)

    walk(profile, ())
    return found


__all__ = [
    "APP_ROOT",
    "BACKEND_DOCKERFILE",
    "CORS_ORIGINS",
    "DEFAULT_COMMANDS",
    "EXTERNAL_DATABASE_URL",
    "FRONTEND_DOCKERFILE",
    "FRONTEND_LOCK",
    "HEADER",
    "HEALTH_PROBE",
    "HEARTBEAT_PROBE",
    "KEY_SEAM",
    "MIGRATION_STEP",
    "MOUNT_PATH",
    "NO_DATABASE_URL",
    "OWNED_PATHS",
    "OWN_REMEDY",
    "PROFILE",
    "PROFILE_FILE",
    "RELEASE_TAG_SEAM",
    "RELEASE_TAG_VARIABLE",
    "SITE_DOCKERFILE",
    "SITE_LOCK",
    "STATIC_SITE",
    "HTTPS_COMMAND",
    "HTTPS_MARKER",
    "SUITE_COMMAND",
    "SUITE_DOCKERFILE",
    "SUITE_LOCK",
    "SUITE_READS",
    "WEB_PORT",
    "escape_findings",
    "fixed",
    "fixed_interpolations",
    "generate",
    "heartbeat_role",
    "plain_safe",
    "refusals",
    "scalar",
    "suite_image",
    "value",
]
