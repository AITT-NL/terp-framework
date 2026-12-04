"""terp-core refuses the one opentelemetry-api release on which every request answers 500.

opentelemetry-api 1.46.0 made every argument of ``get_logger`` after the name keyword-only.
Every fastapi from 0.162 to 0.165.1 builds its request telemetry with
``_logs.get_logger("fastapi", __version__, config["logger_provider"], schema_url=...)``, the
version and the provider by position (``fastapi/telemetry/_asgi.py``), and asks for
``opentelemetry-api>=1.44.0`` with no ceiling. 1.46.0 also moved the default logger provider
that fastapi reads as "nothing configured", so every request makes that call, and an app on
the pair answers each one, its health check included, with ``TypeError: get_logger() takes 1
positional argument but 3 positional arguments (and 1 keyword-only argument) were given``.
1.46.1 takes the arguments by position again.

A generated app declares neither fastapi nor opentelemetry-api; it takes both through
terp-core. So terp-core's requirements are the one place an exclusion reaches every app's
lock, and the manifest read here is the one its published metadata is built from.

The requirement is held from both sides. It refuses 1.46.0 and nothing an app should be able
to resolve: not 1.46.1, and not a later release, because a ceiling would stop the next
security fix reaching apps. And it refuses everything below 1.45.2: naming the package makes
it a direct dependency, which the minimum-runtime lane resolves at its floor, and releases
before 1.45.2 carry GHSA-xcq7-p3pf-p88h and GHSA-mf5v-w3w3-f6cg.
"""

from __future__ import annotations

import pathlib
import tomllib

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet

_CORE_PYPROJECT = (
    pathlib.Path(__file__).resolve().parents[2]
    / "packages"
    / "backend"
    / "core"
    / "pyproject.toml"
)

#: The release on which fastapi's positional call fails every request.
_BROKEN = "1.46.0"
#: Releases an app must still resolve: the floor, the newest before the break, the release
#: that took positional arguments again, and one past it, which a ceiling would refuse.
_WORKING = ("1.45.2", "1.45.3", "1.46.1", "1.47.0")
#: Releases below the floor, each carrying at least one of the two parsing advisories.
_ADVISED = ("1.45.1", "1.44.0")
#: The operators that put an upper limit on what resolves.
_CEILINGS = frozenset({"<", "<=", "~=", "==", "==="})


def _opentelemetry_api() -> SpecifierSet:
    """What terp-core's unconditional requirements allow of opentelemetry-api."""
    project = tomllib.loads(_CORE_PYPROJECT.read_text(encoding="utf-8"))["project"]
    named = [
        requirement
        for requirement in map(Requirement, project["dependencies"])
        if requirement.name == "opentelemetry-api"
    ]
    assert named, (
        "terp-core's dependencies no longer name opentelemetry-api, so an app can resolve "
        f"{_BROKEN} beside fastapi and answer every request with a 500. Keep "
        '"opentelemetry-api>=1.45.2,!=1.46.0" in [project] dependencies of '
        "packages/backend/core/pyproject.toml: an extra reaches only the apps that ask for it"
    )
    allowed = SpecifierSet()
    for requirement in named:
        assert requirement.marker is None, (
            f"{requirement} must hold on every interpreter and platform an app installs on"
        )
        allowed &= requirement.specifier
    return allowed


def test_terp_core_refuses_only_the_release_fastapi_cannot_call() -> None:
    allowed = _opentelemetry_api()
    assert not allowed.contains(_BROKEN), (
        f"opentelemetry-api{allowed} admits {_BROKEN}, on which every request answers 500"
    )
    for version in _WORKING:
        assert allowed.contains(version), (
            f"opentelemetry-api{allowed} refuses {version}, which fastapi works with; exclude "
            f"{_BROKEN} alone"
        )
    ceilings = sorted(str(spec) for spec in allowed if spec.operator in _CEILINGS)
    assert not ceilings, (
        f"opentelemetry-api{allowed} has a ceiling ({', '.join(ceilings)}): the next "
        "security fix would not reach apps until terp-core released again"
    )


def test_terp_core_keeps_opentelemetry_api_above_the_parsing_advisories() -> None:
    allowed = _opentelemetry_api()
    for version in _ADVISED:
        assert not allowed.contains(version), (
            f"opentelemetry-api{allowed} admits {version}, which carries a trace-context "
            "parsing advisory (GHSA-xcq7-p3pf-p88h, GHSA-mf5v-w3w3-f6cg); the minimum-runtime "
            "lane resolves it and its audit fails. Keep the floor at 1.45.2"
        )
