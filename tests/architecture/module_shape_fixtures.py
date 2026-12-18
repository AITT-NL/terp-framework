"""The two stock shapes `terp new module` writes: unregistered, and registered by the app."""

import shutil
from pathlib import Path

from terp.cli import scaffold
from terp.cli.profiles import PROFILES
from terp.core.decisions import DecisionLevel

TEMPLATE = Path(__file__).parents[2] / "template/project/control_plane"
ACTIONS = ("LIST", "CREATE", "GET", "UPDATE", "DELETE")


def control_plane():
    """The template's control plane, which makes `terp new module` register a module."""
    Path("control_plane/modules").mkdir(parents=True)
    Path("control_plane/__init__.py").touch()
    Path("control_plane/modules/__init__.py").touch()
    shutil.copyfile(TEMPLATE / "app_modules.py", "control_plane/app_modules.py")


def other_shape(file, registered, name, profile):
    """The stock file the scaffold writes for the other shape of the same module."""
    model, chosen, flag = scaffold._model_name(name), PROFILES[profile], not registered
    level = DecisionLevel.DECLARATION_FIRST
    return {
        "router.py": lambda: scaffold._router_py(model, name, "app", flag),
        "models.py": lambda: scaffold._models_py(model, name, chosen, flag),
        "module.py": lambda: scaffold._module_py(name, "app", chosen, level, flag),
    }[file]()


def assert_registry_kept(name, registered):
    """A router keeps every registered operation marker and its registry import."""
    router = Path("app/modules", name, "router.py").read_text()
    markers = [line for line in router.splitlines() if line.startswith("@operation(")]
    prefix = name.upper()
    expected = [f"@operation(registry.{prefix}_{action})" for action in ACTIONS]
    assert markers == (expected if registered else [])
    imported = f"from control_plane.modules import {name} as registry\n" in router
    assert imported == registered


def registered_app(source, name):
    """Compose a registered module with the operations its registry declares."""
    prefix = name.upper()
    return source.replace(
        "from terp.core import ",
        f"from control_plane.modules.{name} import {prefix}_OPERATIONS\n"
        "from terp.core import ControlPlane, OperationCatalog, ",
    ).replace(
        "[module], ",
        "[module], control_plane=ControlPlane("
        f"operations=OperationCatalog({prefix}_OPERATIONS)), ",
    )
