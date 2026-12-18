"""Conservative source transfer within one Terp release (ADR 0063)."""

from __future__ import annotations

import tomllib

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from terp.cli.units import read_document
from terp.cli.version import installed_terp_versions


def requirements(path):
    if path.is_file():
        project = tomllib.loads(path.read_text(encoding="utf-8")).get("project", {})
        for value in project.get("dependencies", []):
            requirement = Requirement(value)
            if requirement.marker is None or requirement.marker.evaluate():
                yield canonicalize_name(requirement.name), requirement


def _frontend_version(root, package):
    frontend = root / "frontend"
    for parent in (frontend, *frontend.parents):
        path = parent / "node_modules" / package / "package.json"
        if path.is_file():
            info = read_document(path)
            if info.get("name") != package:
                raise ValueError(f"Expected {package} in {path}")
            return info["version"]
    raise ValueError(f"Install {package} in {frontend} before transferring a frontend")


def compatibility(root, project, frontend, *, expected=None):
    """Check installed code and active pins. The spec has its own release train."""
    versions = installed_terp_versions()
    release = versions.get("terp-core")
    if not release:
        raise ValueError("Install terp-core before transferring modules")
    for package, version in versions.items():
        if version != release:
            raise ValueError(
                f"Installed {package} {version} conflicts with terp-core {release}"
            )
    for name, requirement in requirements(project):
        if name in {"terp-core", "terp-cli", "terp-migrations"} or name.startswith(
            "terp-cap-"
        ):
            if name not in versions:
                raise ValueError(f"Install {name} in the active environment for {root}")
            if release not in requirement.specifier:
                raise ValueError(
                    f"{root} requires {requirement}, active terp-core is {release}"
                )
    result = {"terp-core": release}
    if frontend:
        for package in ("@terpjs/contract", "@terpjs/react-core"):
            found = _frontend_version(root, package)
            if found != release:
                raise ValueError(
                    f"Installed {package} {found} in {root} requires review against terp-core {release}"
                )
            result[package] = found
    if expected is not None and expected != result:
        raise ValueError(
            f"Module requires {expected!r}, receiver has {result!r}. Align releases and re-export."
        )
    return result
