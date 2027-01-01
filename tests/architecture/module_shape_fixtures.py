"""The two stock shapes `terp new module` writes: unregistered, and registered by the app."""

import hashlib
import re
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


#: What `terp new module` 0.54.0 wrote for these modules, unregistered: name, decision level, file.
RELEASE_054 = {
    ("bookings", "declaration-first", "models.py"): "a0c301d850be54c1f720020c0d39a0e6c17c86a0b703c11bc4df4bb9304e067b",
    ("bookings", "declaration-first", "service.py"): "2c50c22678146e5ab7465f4f5847dff17a1770357bcf710d5ed6a99c84b9cdf1",
    ("bookings", "declaration-first", "module.py"): "02e5e610951d869d033dba28ba8fed8aa3ee81e279ca5f130a65b00ca6625af8",
    ("tickets", "declaration-first", "models.py"): "55418519b02e47d43c300b9b017d88f1f8f56454a13a1975c6cb934dda8b4079",
    ("tickets", "declaration-first", "service.py"): "35b72ffb1cc0b263949842fef658c27327beaef059ed11da139fc2b952786240",
    ("tickets", "declaration-first", "module.py"): "d343a68c85365db705023c0eac755e472e0ddd70a5f2086e1a0f308d003b45aa",
    ("tickets", "selective", "models.py"): "55418519b02e47d43c300b9b017d88f1f8f56454a13a1975c6cb934dda8b4079",
    ("tickets", "selective", "service.py"): "35b72ffb1cc0b263949842fef658c27327beaef059ed11da139fc2b952786240",
    ("tickets", "code-only", "service.py"): "35b72ffb1cc0b263949842fef658c27327beaef059ed11da139fc2b952786240",
    ("tickets", "selective", "module.py"): "7ffd5d8a2f3d9151124a5b2ef31dd68a528103cd95477dd03cb7d1147f1dc946",
    ("tickets", "code-only", "module.py"): "1022a09311ea5c1021923891d85240f62a3f8b60dd24a0214882640708357599",
}
#: The list 0.54.0 wrote for `tickets`: a new one, and the ones the two list commands made of it.
LISTS_054 = {
    "new": "96f9b822b696a109e84c02f253c210ef1e701dd0b55a6cd9b8502dc73945d73c",
    "exact-filter": "81837ca244c35372042d7ccea24414d4b383b7e5b859c23a46501aba3ee2b209",
    "order-number": "894ae2df02d19b86e98e1c83a3e892c67ccc77866423789ee6fb9d2f195a4d36",
}
LIST = Path("frontend/src/modules/tickets/TicketsList.tsx")
_BATCH_054 = "For an atomic batch, see ``write_transaction(session)`` in ``terp guide service``.\n"
_MANIFEST_054 = '''\
    # Declaration-first (`terp guide business-rules`). For example, on a table with
    # a decimal discount_pct, import Invariant, Rules and col from terp.core in models.py.
    # rules: ClassVar[Rules] = Rules(
    #     Invariant("quotes.discount", col("discount_pct") <= 25, says="Discounts cannot exceed 25%."),
    # )
    # List each rule ID here as in Decisions("quotes.discount"). Use Custom(...) for code decisions.
'''


def as_release_054(name, *files, level="declaration-first"):
    """Give these files of a new module the text 0.54.0 wrote, and hold it to that release's output."""
    for file in files:
        path = Path("app/modules", name, file)
        source = re.sub(r"^    # A rule about one row.*\n(?:    # .*\n)*", "", path.read_text(), flags=re.MULTILINE)
        source = re.sub(r"^Use ``create_many``.*\n.*\n", _BATCH_054, source, flags=re.MULTILINE)
        source = re.sub(r"^    # Name the id of each rule.*\n", lambda _: _MANIFEST_054, source, flags=re.MULTILINE)
        source = source.replace("PER_TENANT, ", "").replace("    tenancy=PER_TENANT,\n", "")
        assert hashlib.sha256(source.encode()).hexdigest() == RELEASE_054[name, level, file], file
        path.write_text(source)


def list_before_initials():
    """Give the list and its sibling form their pre-identity shape."""
    form = LIST.with_name("TicketsCreateForm.tsx")
    label = '<Field label={nameLabel} icon="tag">'
    assert form.read_text().count(label) == 1
    form.write_text(form.read_text().replace(label, "<Field label={nameLabel}>"))
    prop = " itemLabel={(item) => item.name}"
    source = LIST.read_text()
    assert source.count(prop) == 1
    LIST.write_text(source.replace(prop, ""))


def list_as_release_054(kind="new"):
    """Give the list the text 0.54.0 wrote, which did not name its module."""
    list_before_initials()
    LIST.write_text(re.sub(r'<ResourceList module="tickets"( action="admin")?', "<ResourceList", LIST.read_text()))
    assert_list_of_release_054(kind)


def assert_list_of_release_054(kind):
    assert hashlib.sha256(LIST.read_bytes()).hexdigest() == LISTS_054[kind], kind


def assert_only_added(before, after, *added):
    """*after* is *before* with these lines more, and nothing else is changed or gone."""
    left = after.splitlines()
    for line in added:
        assert left.count(line) == 1, line
        left.remove(line)
    assert left == before.splitlines()


def other_shape(file, registered, name, profile):
    """The stock file the scaffold writes for the other shape of the same module."""
    model, chosen, flag = scaffold._model_name(name), PROFILES[profile], not registered
    level = DecisionLevel.DECLARATION_FIRST
    return {
        "router.py": lambda: scaffold._router_py(model, name, "app", flag),
        "models.py": lambda: scaffold._models_py(model, name, chosen, level, flag),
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
