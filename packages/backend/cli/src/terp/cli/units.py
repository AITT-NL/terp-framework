"""One data-only composition graph for all six kinds of unit (ADR 0243)."""

from __future__ import annotations

import json
from functools import cache
from graphlib import CycleError, TopologicalSorter


@cache
def _validator():
    from jsonschema import Draft202012Validator
    from terp_spec import spec_dir

    schema = json.loads(
        (spec_dir() / "unit-manifest.schema.json").read_text(encoding="utf-8")
    )
    return Draft202012Validator(schema)


def read_document(path):
    """Do not silently replace a declaration, setting or file in a JSON object."""

    def unique(pairs):
        values = {}
        for key, value in pairs:
            if key in values:
                raise ValueError(f"Duplicate key {key!r} in {path}")
            values[key] = value
        return values

    document = json.loads(path.read_bytes(), object_pairs_hook=unique)
    if not isinstance(document, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    # Python's parser also accepts non-standard constants and overflowing exponents.
    json.dumps(document, allow_nan=False)
    return document


def same_document(left, right):
    """Object order is irrelevant, but booleans and numbers must stay distinct."""
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(
        right, sort_keys=True, allow_nan=False
    )


def validate(unit):
    """Check one unit independently before comparing it with its neighbours."""
    error = next(_validator().iter_errors(unit), None)
    if error:
        raise ValueError(f"Invalid unit at {error.json_path}: {error.message}")
    name = unit["name"]
    if set(unit.get("requiredKinds", ())) - set(unit.get("requires", ())):
        raise ValueError(f"{name!r} must list every typed dependency in requires")
    for field in ("suite", "contract"):
        if field in unit and not unit[field].startswith(
            name + ("." if field == "suite" else "@")
        ):
            raise ValueError(f"Interface {name!r} must own {field} {unit[field]!r}")
    for point in unit.get("points", ()):
        if not point.startswith(name + "."):
            raise ValueError(f"Unit {name!r} must prefix its extension point {point!r}")
    legacy = set(unit.get("legacyTables", ()))
    for table in unit.get("tables", ()):
        if table in legacy:
            legacy.remove(table)
        elif table.rpartition("__")[0] != name or table.endswith("__"):
            raise ValueError(
                f"Unit {name!r} needs a table named {name}__<table>, got {table!r}"
            )
    if legacy:
        raise ValueError(f"Remove stale legacy tables from {name!r}: {sorted(legacy)}")
    return unit


def _index(units):
    known = {}
    for unit in units:
        name = validate(unit)["name"]
        if name in known:
            raise ValueError(f"Duplicate unit {name!r}")
        known[name] = unit
    return dict(sorted(known.items()))


def _bind(known):
    """Compare every table, including exceptions, irrespective of input order."""
    tables, providers, contracts = {}, {}, {}
    for name, unit in known.items():
        for table in unit.get("tables", ()):
            if table in tables:
                raise ValueError(
                    f"Table {table!r} belongs to both {tables[table]!r} and {name!r}"
                )
            tables[table] = name
        if unit["kind"] == "interface":
            contracts[unit["contract"]] = name
        for contract in unit.get("provides", ()):
            if contract in providers:
                raise ValueError(
                    f"Choose one provider of {contract}: {providers[contract]}, {name}"
                )
            providers[contract] = name
    return contracts, providers


def _links(unit, known, contracts, providers):
    """Return concrete edges and the named requirements which cannot be resolved."""
    links, missing = set(), []
    for name in sorted(set(unit.get("requires", ())) | set(unit.get("members", ()))):
        expected = unit.get("requiredKinds", {}).get(name)
        if name not in known:
            missing.append(f"unit {name}")
        elif expected and known[name]["kind"] != expected:
            missing.append(f"{expected} {name} (found {known[name]['kind']})")
        else:
            links.add(name)
    for contract in unit.get("provides", ()):
        if contract not in contracts:
            missing.append(f"interface {contract}")
        else:
            links.add(contracts[contract])
    for contract in unit.get("needs", ()):
        if contract not in providers:
            missing.append(f"provider of {contract}")
        else:
            links.add(providers[contract])
    for point in unit.get("fills", ()):
        owner = point.partition(".")[0]
        if point not in known.get(owner, {}).get("points", ()):
            missing.append(f"extension point {point}")
        else:
            links.add(owner)
    return links, missing


def resolve(units, *, cut=()):
    """Merge a set of manifests. Report each omitted extension and its reason."""
    known = _index(units)
    contracts, providers = _bind(known)
    edges, omitted, problems = {}, {}, {}
    for name, unit in known.items():
        edges[name], missing = _links(unit, known, contracts, providers)
        if missing:
            problems[name] = sorted(missing)
    # Propagate omissions before ordering, including when a required unit needs
    # an unavailable optional extension. A preset can select optional members.
    while problems:
        name = min(problems)
        reason = "missing " + ", ".join(problems.pop(name))
        if not known[name].get("optional"):
            raise ValueError(f"Unit {name!r}: {reason}")
        omitted[name] = reason
        del edges[name]
        for other, links in edges.items():
            if name in links:
                links.remove(name)
                if name not in known[other].get("members", {}) or name in known[
                    other
                ].get("requires", ()):
                    problems.setdefault(other, []).append(f"unit {name}")
    try:
        order = list(
            TopologicalSorter({k: sorted(v) for k, v in edges.items()}).static_order()
        )
    except CycleError as error:
        raise ValueError(
            "Unit dependency cycle: " + " -> ".join(error.args[1])
        ) from None
    selected = set(cut)
    if selected - edges.keys():
        raise ValueError(
            f"Unknown or unavailable units for cut: {sorted(selected - edges.keys())}"
        )
    settings = {}
    for name in order:
        for member, values in known[name].get("members", {}).items():
            if member in omitted:
                continue
            # Python treats True and 1 as equal, even inside containers. Preset
            # settings must agree in both type and value, independent of key order.
            previous = settings.setdefault(member, values)
            if not same_document(previous, values):
                raise ValueError(f"Conflicting preset settings for {member!r}")
    placements = {}
    for name in order:
        for point in known[name].get("fills", ()):
            placements.setdefault(point, []).append(name)
    links = [[a, b] for a, dependencies in edges.items() for b in sorted(dependencies)]
    return {
        "order": order,
        "providers": providers,
        "settings": settings,
        "placements": placements,
        "omitted": omitted,
        "edges": links,
        "crossing": [[a, b] for a, b in links if (a in selected) != (b in selected)],
    }


def swap(units, previous, replacement, run_suite):
    """Verify both implementations using the caller's trusted conformance runner."""
    known = _index(units)
    resolve(known.values())
    original = known.get(previous)
    validate(replacement)
    if (
        not original
        or original["kind"] != "provider"
        or set(original["provides"]) != set(replacement.get("provides", ()))
    ):
        raise ValueError(
            f"Replacement must provide the same interfaces as {previous!r}"
        )
    result = resolve(
        [*(u for name, u in known.items() if name != previous), replacement]
    )
    for contract in sorted(original["provides"]):
        suite = known[contract.partition("@")[0]]["suite"]
        for provider in (original, replacement):
            if run_suite(suite, provider) is not True:
                raise ValueError(f"Provider {provider['name']!r} failed {suite!r}")
    return result
