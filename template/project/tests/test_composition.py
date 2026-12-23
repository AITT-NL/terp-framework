"""The app as ``app/main.py`` composes it.

A module of its own, beside ``test_architecture.py``: `terp verify --only diff-mutation` leaves
out a module that runs the architecture gate, and the line that mounts a module in
``app/main.py`` is one a test has to answer for.
"""

from __future__ import annotations

import importlib
import pathlib

_APP_ROOT = pathlib.Path(__file__).resolve().parents[1] / "app"


def test_every_module_is_mounted(terp_app) -> None:
    # App modules are mounted explicitly in app/main.py. A scaffolded module that
    # never gets added to the `modules` list ships zero routes — every request
    # 404s and the module is absent from the OpenAPI contract — while the rest of
    # the gate stays green. Fail closed instead: every app/modules/<name> package
    # that declares a ModuleSpec must be reachable in the built app.
    manifests = sorted((_APP_ROOT / "modules").glob("*/module.py"))
    if not manifests:
        return  # nothing scaffolded yet (blank layout)
    paths = terp_app.openapi()["paths"]
    for manifest in manifests:
        package = manifest.parent.name
        spec = importlib.import_module(f"app.modules.{package}.module").module
        prefix = f"/api/v1/{spec.name}"
        assert any(p == prefix or p.startswith(prefix + "/") for p in paths), (
            f"app/modules/{package} declares module {spec.name!r} but no {prefix} route is "
            "mounted — import it in app/main.py and add it to the `modules` list."
        )
