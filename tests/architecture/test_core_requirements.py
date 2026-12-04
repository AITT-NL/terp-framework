"""terp-core keeps every app off a dependency pair that answers each request with a 500.

Every fastapi from 0.162 builds its request telemetry with
``_logs.get_logger("fastapi", __version__, config["logger_provider"], schema_url=...)``
(``fastapi/telemetry/_asgi.py``): the version and the provider by position. It asks for
``opentelemetry-api>=1.44.0`` with no ceiling. opentelemetry-api 1.46.0 made everything
after the name keyword-only, and moved the default logger provider fastapi reads as
"nothing is configured", so an app with no telemetry at all takes that path too: every
request, a health check included, raises ``TypeError: get_logger() takes 1 positional
argument but 3 positional arguments (and 1 keyword-only argument) were given``.

A generated app declares neither fastapi nor opentelemetry-api; it takes both through
terp-core. So terp-core's requirements are the one place a bound reaches every app's lock,
and the manifest read here is the one its published metadata is built from.

The bound goes when terp-core's fastapi floor names a release that passes those
parameters by keyword. Raising the floor is the condition, not a newer fastapi existing:
a floor that still admits 0.162 lets a resolver pair it with any opentelemetry-api. This
test goes in the same change.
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


def test_terp_core_keeps_apps_below_the_opentelemetry_api_fastapi_calls_wrongly() -> (
    None
):
    dependencies = tomllib.loads(_CORE_PYPROJECT.read_text(encoding="utf-8"))[
        "project"
    ]["dependencies"]
    bounds = [
        requirement
        for requirement in map(Requirement, dependencies)
        if requirement.name == "opentelemetry-api"
    ]
    assert bounds, (
        "terp-core no longer bounds opentelemetry-api, so an app resolved today gets fastapi "
        "with opentelemetry-api 1.46 and answers every request with a 500. Keep "
        "opentelemetry-api below 1.46 in packages/backend/core/pyproject.toml until the "
        "fastapi floor there names a release that calls get_logger by keyword"
    )
    allowed = SpecifierSet()
    for requirement in bounds:
        # A marker would leave the pair resolvable on some interpreter or platform.
        assert requirement.marker is None, f"{requirement} must hold everywhere"
        allowed &= requirement.specifier
    assert not allowed.contains("1.46.0"), (
        f"{allowed} admits the release that breaks every request"
    )
    # Narrow, not merely closed: the newest release fastapi's call works on stays resolvable.
    # The floor is the minimum-runtime lane's to hold, by auditing what it resolves.
    assert allowed.contains("1.45.3"), (
        f"{allowed} refuses the newest release fastapi works with; the bound is only meant "
        "to stop 1.46"
    )
