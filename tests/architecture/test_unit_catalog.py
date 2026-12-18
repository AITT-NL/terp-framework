"""Catalogues have no import path or installer of their own."""

import json
from pathlib import Path
import shutil

import pytest

from terp.cli import main


def write(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")


@pytest.fixture
def catalog(tmp_path):
    inventory = tmp_path / "source-copy"
    write(
        inventory / "unit.json",
        {
            "kind": "module",
            "schemaVersion": 1,
            "name": "inventory",
            "requires": ["files"],
        },
    )
    write(inventory / "transfer.json", {"compatibility": {"terp-core": "1.0"}})
    (inventory / "module.py").write_text("raise AssertionError('Do not execute')\n")
    preset = Path(__file__).parents[2] / "presets/chat-sidebar"
    shutil.copytree(preset / "units", tmp_path / "demo/units")
    shutil.copyfile(preset / "plan.json", tmp_path / "demo/plan.json")
    (tmp_path / "unrelated").mkdir()
    return tmp_path


def test_catalog_lists_source_dependencies_and_checked_preset(catalog, capsys):
    for _ in range(2):
        main(["unit", "catalog", str(catalog)])
        entries = json.loads(capsys.readouterr().out)
        assert [row["name"] for row in entries] == ["inventory", "sidebar"]
        module, preset = entries
        assert module["kind"] == "module"
        assert module["directory"] == "source-copy"
        assert module["requires"] == ["files"]
        assert module["compatibility"] == {"terp-core": "1.0"}
        assert preset["kind"] == "preset"
        assert preset["directory"] == "demo"
        assert preset["plan"]["omitted"] == {"attachment": "missing unit files"}
        assert preset["plan"]["providers"] == {"assistant@1": "recorded"}


@pytest.mark.parametrize(
    "issue",
    ["duplicate", "stale", "mixed", "symlink", "kind", "missing", "preset", "partial"],
)
def test_catalog_does_not_report_invalid_entries_as_usable(catalog, issue):
    source = catalog / "source-copy"
    if issue == "duplicate":
        shutil.copytree(source, catalog / "copy")
        error = "Duplicate"
    elif issue == "stale":
        write(catalog / "demo/plan.json", {})
        error = "Stale"
    elif issue == "mixed":
        (source / "units").mkdir()
        error = "Ambiguous"
    elif issue == "symlink":
        (catalog / "demo/units/link.json").symlink_to(source / "unit.json")
        error = "link"
    elif issue == "kind":
        write(
            source / "unit.json",
            {"kind": "capability", "schemaVersion": 1, "name": "inventory"},
        )
        error = "module"
    elif issue == "missing":
        write(source / "transfer.json", {})
        error = "compatibility"
    elif issue == "preset":
        (catalog / "demo/units/sidebar.json").unlink()
        error = "one preset"
    else:
        (source / "unit.json").unlink()
        error = "unit.json"
    with pytest.raises(SystemExit, match=error):
        main(["unit", "catalog", str(catalog)])


def test_catalog_compares_nested_settings_as_json(catalog):
    preset = catalog / "demo/units/sidebar.json"
    unit = json.loads(preset.read_bytes())
    unit["members"]["conversation"]["levels"] = [True]
    write(preset, unit)
    plan = catalog / "demo/plan.json"
    record = json.loads(plan.read_bytes())
    record["settings"]["conversation"]["levels"] = [1]
    write(plan, record)
    with pytest.raises(SystemExit, match="Stale"):
        main(["unit", "catalog", str(catalog)])


def test_catalog_ignores_regular_files_and_rejects_malformed_version(catalog):
    (catalog / "README.md").write_text("Local catalogue")
    write(catalog / "source-copy/transfer.json", {"compatibility": {"terp-core": True}})
    with pytest.raises(SystemExit, match="compatibility"):
        main(["unit", "catalog", str(catalog)])


def test_preset_cannot_hide_a_changed_export_in_a_local_copy(catalog):
    from terp.cli.unit_catalog import catalog as discover
    from terp.cli.units import resolve

    export = catalog / "source-copy/unit.json"
    document = json.loads(export.read_bytes())
    document["requires"] = []
    write(export, document)
    preset = {
        "schemaVersion": 1,
        "kind": "preset",
        "name": "warehouse",
        "members": {"inventory": {}},
    }
    # Sort the preset before the source. Directory order must never change this check.
    root = catalog / "a-recipe"
    write(root / "units/inventory.json", document)
    write(root / "units/warehouse.json", preset)
    write(root / "plan.json", resolve([document, preset]))
    assert discover(catalog)[-1]["plan"]["order"] == ["inventory", "warehouse"]
    document["requires"] = ["stockrooms"]
    write(export, document)
    with pytest.raises(ValueError, match="Stale.*inventory"):
        discover(catalog)
