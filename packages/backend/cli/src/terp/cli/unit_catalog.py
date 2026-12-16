"""Discover direct children of a local source catalogue without importing them."""

from __future__ import annotations

from terp.cli.units import read_document, resolve, same_document, validate


def _plain(path):
    if path.is_symlink():
        raise ValueError(f"Refusing a symbolic link in the catalogue: {path}")
    return path


def _source(directory):
    unit = validate(read_document(_plain(directory / "unit.json")))
    if unit["kind"] != "module":
        raise ValueError(f"Expected a source module in {directory}")
    meta = read_document(_plain(directory / "transfer.json"))
    releases = meta.get("compatibility")
    if (
        not isinstance(releases, dict)
        or "terp-core" not in releases
        or not all(isinstance(value, str) and value for value in releases.values())
    ):
        raise ValueError(f"Missing compatibility in {directory}. Re-export the module.")
    return {
        "name": unit["name"],
        "kind": "module",
        "directory": directory.name,
        "requires": unit.get("requires", []),
        "compatibility": releases,
    }


def _preset(directory):
    files = sorted(_plain(directory / "units").glob("*.json"))
    units = [read_document(_plain(path)) for path in files]
    plan = resolve(units)
    presets = [unit for unit in units if unit["kind"] == "preset"]
    if len(presets) != 1:
        raise ValueError(f"Expected one preset in {directory}")
    if not same_document(plan, read_document(_plain(directory / "plan.json"))):
        raise ValueError(f"Stale plan in {directory}. Resolve its units again.")
    return {
        "name": presets[0]["name"],
        "kind": "preset",
        "directory": directory.name,
        "plan": plan,
    }


def catalog(root):
    """Report metadata only. Compatibility and payload checks belong to module add."""
    entries = {}
    for directory in sorted(_plain(root).iterdir()):
        if not _plain(directory).is_dir():
            continue
        source = any(
            _plain(directory / key).exists() for key in ("unit.json", "transfer.json")
        )
        preset = (
            _plain(directory / "units").exists()
            or _plain(directory / "plan.json").exists()
        )
        if source and preset:
            raise ValueError(f"Ambiguous source module and preset in {directory}")
        if not (source or preset):
            continue
        entry = _source(directory) if source else _preset(directory)
        name = entry["name"]
        if name in entries:
            raise ValueError(f"Duplicate catalogue entry {name!r} in {directory}")
        entries[name] = entry
    return [entries[name] for name in sorted(entries)]
