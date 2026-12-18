"""Refuse incomplete source and distinguish mounted specs from packages on disk."""

from __future__ import annotations

import pytest
from terp.cli import module_transfer as transfer


def test_access_accepts_positional_flags_and_qualified_constructors():
    source = "module = core.ModuleSpec(access=core.ModuleAccess('Stock',True))"
    assert transfer._wiring(source) == ["module_rank_resolver"]
    assert (
        transfer._wiring("module = ModuleSpec(access=ModuleAccess('Stock',False))")
        == []
    )


@pytest.mark.parametrize(
    "path",
    [
        "app/modules/stock/service.py",
        "tests/stock/helper",
        "frontend/src/modules/stock/foo",
    ],
)
def test_linked_source_is_not_silently_excluded(tmp_path, path):
    target = tmp_path / path
    target.parent.mkdir(parents=True)
    target.symlink_to(tmp_path / "shared")
    from terp.cli.module_source import check_owned_paths

    with pytest.raises(ValueError, match="symbolic link"):
        check_owned_paths(tmp_path, "app", "stock", [])


def test_overlapping_flat_tests_require_clear_ownership(tmp_path):
    from terp.cli.module_source import check_owned_paths

    for name in ["sales", "sales_order"]:
        source = tmp_path / "app/modules" / name / "module.py"
        source.parent.mkdir(parents=True)
        source.touch()
    for name in ["sales", "sales_order"]:
        with pytest.raises(ValueError, match="ambiguous"):
            check_owned_paths(
                tmp_path, "app", name, ["tests/test_sales_order_history.py"]
            )
    check_owned_paths(
        tmp_path,
        "app",
        "sales",
        ["tests/test_sales.py", "tests/sales/test_sales_order.py"],
    )


@pytest.mark.parametrize(
    "settings", ["", "discover_capabilities=True,capability_names=['access']"]
)
def test_filtered_or_unmounted_dependency_refuses(settings):
    from terp.cli.module_source import check_mounted

    with pytest.raises(ValueError, match="mount.*stockrooms"):
        check_mounted(
            "modules=[]\napp=create_app(modules," + settings + ")",
            "app",
            {"stockrooms"},
            {"access"},
        )


def test_unsupported_filter_is_not_guessed():
    from terp.cli.module_source import check_mounted

    with pytest.raises(ValueError, match="capability_names"):
        check_mounted(
            "modules=[]\napp=create_app(modules,discover_capabilities=True,capability_names=settings)",
            "app",
            {"groups"},
            {"groups"},
        )


def test_unfiltered_discovery_can_supply_a_declared_capability():
    from terp.cli.module_source import check_mounted

    assert check_mounted(
        "modules=[]\napp=create_app(modules,discover_capabilities=True)",
        "app",
        {"groups"},
        {"groups"},
    ) >= {"groups"}


def test_mounted_identity_and_unused_helpers(monkeypatch):
    from types import ModuleType
    import sys
    from terp.cli.module_source import check_mounted
    from terp.core import ModuleSpec, Policy

    accounts = ModuleType("custom.auth")
    accounts.me = ModuleSpec(name="me", policy=Policy.default())
    monkeypatch.setitem(sys.modules, "custom.auth", accounts)
    head = "from terp.core import create_app\nfrom custom.auth import me as account\n"
    body = "modules=[account]\napp=create_app(modules)"
    assert check_mounted(head + body, "custom", {"me"}, set()) == {"me"}
    with pytest.raises(ValueError, match="mount.*me"):
        check_mounted(
            head
            + "def unused(): return create_app([account])\nmodules=[]\napp=create_app(modules)",
            "custom",
            {"me"},
            set(),
        )


def test_export_derives_required_wiring_from_loaded_objects(monkeypatch):
    from types import SimpleNamespace
    import terp.cli
    from terp.cli.module_source import spec_wiring

    spec = SimpleNamespace(permissions=[], emits=[], access=None)
    monkeypatch.setattr(terp.cli, "_load_module_spec", lambda ref: spec)
    assert not spec_wiring("app", "stock")
    spec.access = SimpleNamespace(assignable=True)
    spec.emits = ["item"]
    spec.permissions = ["read"]
    assert spec_wiring("app", "stock") == {
        "module_rank_resolver",
        "event_dispatcher",
        "permission_enforcer",
    }


def test_explicit_template_spec_with_no_module_directory(tmp_path, monkeypatch):
    import sys
    from types import ModuleType
    from terp.cli.module_source import require_mounts
    from terp.core import ModuleSpec, Policy

    auth = ModuleType("sample.auth")
    auth.me_module = ModuleSpec(name="me", policy=Policy.default())
    monkeypatch.setitem(sys.modules, "sample.auth", auth)
    monkeypatch.syspath_prepend(str(tmp_path))
    (tmp_path / "sample").mkdir()
    (tmp_path / "sample/auth.py").touch()
    source = (
        "from terp.core import create_app\nfrom sample.auth import me_module\n"
        "modules=[me_module]\napp=create_app(modules)"
    )
    review = {
        "edges": [
            {"kind": "requires", "from": {"module": "stock"}, "to": {"module": "me"}}
        ]
    }
    installed = []
    require_mounts(tmp_path, "sample", source, review, {"name": "stock"}, installed)
    assert installed == [dict(schemaVersion=1, name="me", kind="module")]


def test_unknown_expansion_cannot_enable_a_filtered_capability():
    from terp.cli.module_source import check_mounted

    with pytest.raises(ValueError, match="expanded"):
        check_mounted(
            "modules=[]\napp=create_app(modules,discover_capabilities=True,**live_options)",
            "app",
            {"groups"},
            {"groups"},
        )


@pytest.mark.parametrize("value", ["False", "None"])
def test_wiring_alias_with_no_implementation(value):
    src = f"configured={value}\nmodules=[]\napp=create_app(modules,permission_enforcer=configured)"
    with pytest.raises(ValueError, match="permission_enforcer"):
        transfer._mount(src, "app", "inventory", ["permission_enforcer"])


def test_existing_explicit_dependency_survives_an_unrelated_install(
    tmp_path, monkeypatch
):
    from terp.cli import module_source

    monkeypatch.setattr(module_source, "check_mounted", lambda *args: {"me"})
    monkeypatch.syspath_prepend(str(tmp_path))
    installed = [
        dict(schemaVersion=1, name="inventory", kind="module", requires=["me"])
    ]
    module_source.require_mounts(
        tmp_path, "sample", "", {"edges": []}, {"name": "reports"}, installed
    )
    assert installed[-1]["name"] == "me"


def test_cannot_create_flat_test_ambiguity_by_combining_apps(tmp_path):
    from terp.cli.module_source import check_test_owners

    directory = tmp_path / "app/modules/inventory"
    directory.mkdir(parents=True)
    (directory / "module.py").touch()
    path = tmp_path / "tests/test_inventory_item.py"
    path.parent.mkdir()
    with pytest.raises(ValueError, match="ambiguous"):
        check_test_owners(
            tmp_path, "app", "inventory_item", ["tests/test_inventory_item.py"]
        )
    path.touch()
    with pytest.raises(ValueError, match="ambiguous"):
        check_test_owners(tmp_path, "app", "inventory_item", [])
    check_test_owners(tmp_path, "app", "stock", [])


@pytest.mark.parametrize(
    "issue", ["duplicate", "missing", "wrong distribution", "wrong spec"]
)
def test_profile_needs_one_matching_capability_distribution(monkeypatch, issue):
    import importlib.metadata
    from types import SimpleNamespace
    from terp.cli.module_source import check_mounted

    point = SimpleNamespace(
        name="groups",
        dist=SimpleNamespace(name="terp-cap-groups"),
        load=lambda: SimpleNamespace(
            name="other" if issue == "wrong spec" else "groups"
        ),
    )
    if issue == "missing":
        point.dist = None
    elif issue == "wrong distribution":
        point.dist.name = "terp-cap-files"
    monkeypatch.setattr(
        importlib.metadata,
        "entry_points",
        lambda **kwargs: [point, point] if issue == "duplicate" else [point],
    )
    with pytest.raises(ValueError, match="entry point|matching module"):
        check_mounted(
            "modules=[]\napp=create_app(modules,discover_capabilities=True)",
            "app",
            {"groups"},
            {"groups"},
        )


def test_entry_point_returning_unrelated_object_is_not_a_module(monkeypatch):
    import importlib.metadata
    from types import SimpleNamespace
    from terp.cli.module_source import check_mounted

    point = SimpleNamespace(
        name="groups",
        dist=SimpleNamespace(name="terp-cap-groups"),
        load=lambda: SimpleNamespace(name="groups"),
    )
    monkeypatch.setattr(importlib.metadata, "entry_points", lambda **kwargs: [point])
    with pytest.raises(ValueError, match="matching module"):
        check_mounted(
            "modules=[]\napp=create_app(modules,discover_capabilities=True)",
            "app",
            {"groups"},
            {"groups"},
        )

    def unloadable():
        raise ImportError("unavailable package")

    point.load = unloadable
    with pytest.raises(ValueError, match="load.*groups"):
        check_mounted(
            "modules=[]\napp=create_app(modules,discover_capabilities=True)",
            "app",
            {"groups"},
            {"groups"},
        )
