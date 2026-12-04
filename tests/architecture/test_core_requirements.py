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
lock, and the manifest read here is the one its published metadata is built from. Every
line in it that names the package counts, however it is spelled: ``opentelemetry_api`` and
``OpenTelemetry.API`` are the same distribution to a resolver, and a ceiling written that
way caps apps just the same.

The requirement is held from both sides. It refuses 1.46.0 and nothing an app should be able
to resolve: not 1.46.1, and not a later release, because a ceiling would stop the next
security fix reaching apps. And it refuses everything below 1.45.2: naming the package makes
it a direct dependency, which the minimum-runtime lane resolves at its floor, and releases
before 1.45.2 carry GHSA-xcq7-p3pf-p88h and GHSA-mf5v-w3w3-f6cg.

Either exit the pyproject comment names, a fastapi floor that passes keywords or a floor there
past 1.46.0, drops the exclusion and this test in the same change. A floor raised for a new
advisory changes this test in the same change too: the release it leaves behind moves from
``_WORKING_BELOW`` into ``_ADVISED``, with that advisory.
"""

from __future__ import annotations

import pathlib
import tomllib

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import Version

_CORE_PYPROJECT = (
    pathlib.Path(__file__).resolve().parents[2]
    / "packages"
    / "backend"
    / "core"
    / "pyproject.toml"
)

#: The release on which fastapi's positional call fails every request.
_BROKEN = "1.46.0"
#: Releases below it an app must still resolve: the floor and the newest before the break.
_WORKING_BELOW = ("1.45.2", "1.45.3")
#: Releases above it an app must still resolve: the one that took positional arguments
#: again, and one past it, which a ceiling would refuse.
_WORKING_ABOVE = ("1.46.1", "1.47.0")
#: Releases below the floor, by the advisories each carries.
_ADVISED = {
    "1.45.1": "GHSA-mf5v-w3w3-f6cg",
    "1.44.0": "GHSA-xcq7-p3pf-p88h, GHSA-mf5v-w3w3-f6cg",
}
#: The operators that put an upper limit on what resolves, and those that put a lower one.
_CEILINGS = frozenset({"<", "<=", "~=", "==", "==="})
_FLOORS = frozenset({">", ">="})


def _lowest_working() -> str:
    """The floor: the lowest release below the exclusion an app must still resolve."""
    return min(_WORKING_BELOW, key=Version)


def _opentelemetry_api() -> SpecifierSet:
    """What terp-core's unconditional requirements allow of opentelemetry-api."""
    project = tomllib.loads(_CORE_PYPROJECT.read_text(encoding="utf-8"))["project"]
    named = [
        requirement
        for requirement in map(Requirement, project["dependencies"])
        if canonicalize_name(requirement.name) == "opentelemetry-api"
    ]
    assert named, (
        "terp-core's dependencies no longer name opentelemetry-api, so an app can resolve "
        f"{_BROKEN} beside fastapi and answer every request with a 500. Keep "
        f'"opentelemetry-api>={_lowest_working()},!={_BROKEN}" in [project] dependencies of '
        "packages/backend/core/pyproject.toml: an extra reaches only the apps that ask for it"
    )
    allowed = SpecifierSet()
    for requirement in named:
        assert requirement.marker is None, (
            f"{requirement} must hold on every interpreter and platform an app installs on"
        )
        allowed &= requirement.specifier
    return allowed


def _remedy_below(allowed: SpecifierSet, version: str) -> str:
    """Why a working release below the exclusion is refused, and what to do in this change."""
    floors = [
        spec
        for spec in allowed
        if spec.operator in _FLOORS and not spec.contains(version)
    ]
    if not floors:
        return f"exclude {_BROKEN} alone"
    floor = ",".join(sorted(str(spec) for spec in floors))
    if not SpecifierSet(floor).contains(_BROKEN):
        return (
            f"the floor ({floor}) is past {_BROKEN}, so the exclusion has nothing left to refuse: "
            "drop it and this test in the same change"
        )
    return (
        f"if the floor ({floor}) rose for an advisory against {version}, move {version} from "
        "_WORKING_BELOW into _ADVISED, with that advisory, in this test in the same change; "
        f"otherwise keep the floor at {_lowest_working()}"
    )


def test_terp_core_refuses_only_the_release_fastapi_cannot_call() -> None:
    allowed = _opentelemetry_api()
    assert not allowed.contains(_BROKEN), (
        f"opentelemetry-api{allowed} admits {_BROKEN}, on which every request answers 500"
    )
    for version in _WORKING_BELOW:
        assert allowed.contains(version), (
            f"opentelemetry-api{allowed} refuses {version}, which fastapi works with: "
            f"{_remedy_below(allowed, version)}"
        )
    for version in _WORKING_ABOVE:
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
    for version, advisories in _ADVISED.items():
        assert not allowed.contains(version), (
            f"opentelemetry-api{allowed} admits {version}, which carries {advisories}; the "
            "minimum-runtime lane resolves it and its audit fails. Keep the floor at "
            f"{_lowest_working()}"
        )
