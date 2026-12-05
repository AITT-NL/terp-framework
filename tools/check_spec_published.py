"""Refuse a platform release whose contracts release is not on both registries.

The contracts live in this repository at ``packages/spec/`` and are released by
their own ``spec-vX.Y.Z`` tag (ADR 0234). The framework reads them from the
workspace, so nothing in development needs the published release, and that is
exactly why a release could go out without it: ``terp-cli`` depends on
``terp-spec==X.Y.Z`` at run time, and an app that installs a ``terp-cli`` whose
contracts release was never published cannot be installed at all.

So the lockstep release asks both registries before anything is uploaded: is
the release ``packages/spec/VERSION`` names on PyPI and on npm? A tag whose
answer is "no" is refused in seconds, naming the remedy (tag ``spec-vX.Y.Z``
first), instead of publishing twenty-odd distributions nobody can install.

**It fails closed.** An unreachable or unhappy registry refuses the release
rather than assuming the contracts are there.
"""

from __future__ import annotations

import sys
from collections.abc import Callable

import httpx
import terp_spec

#: PEP 503's simple index, as ``check_pypi_projects`` reads it: authoritative and not
#: served through the JSON API's cache, which can report a fresh upload as absent.
_PYPI = "https://pypi.org/simple/terp-spec/"
#: npm's registry document for one version of the package.
_NPM = "https://registry.npmjs.org/@terpjs%2fspec/{version}"


def on_pypi(version: str, *, timeout: float = 30.0) -> bool:
    """Whether PyPI carries a wheel of ``terp-spec`` *version*. Raises if it cannot say."""
    response = httpx.get(_PYPI, timeout=timeout, follow_redirects=True)
    if response.status_code == httpx.codes.NOT_FOUND:
        return False
    response.raise_for_status()
    return f"terp_spec-{version}-py3-none-any.whl" in response.text


def on_npm(version: str, *, timeout: float = 30.0) -> bool:
    """Whether npm carries ``@terpjs/spec`` *version*. Raises if it cannot say."""
    response = httpx.get(_NPM.format(version=version), timeout=timeout, follow_redirects=True)
    if response.status_code == httpx.codes.NOT_FOUND:
        return False
    response.raise_for_status()
    return response.json().get("version") == version


def missing_registries(
    version: str,
    pypi: Callable[[str], bool] = on_pypi,
    npm: Callable[[str], bool] = on_npm,
) -> list[str]:
    """The registries that do not carry the contracts release *version*, PyPI first."""
    return [name for name, has in (("PyPI", pypi), ("npm", npm)) if not has(version)]


def _refusal(version: str, missing: list[str]) -> str:
    return "\n".join(
        [
            f"terp-spec {version}, the contracts release this platform release pins, is not on "
            f"{' or '.join(missing)}.",
            "terp-cli depends on it at run time, so an app could not install this release.",
            "",
            "Release the contracts first (ADR 0234, docs/RELEASING.md):",
            f"  1. git tag spec-v{version} <a commit on main whose packages/spec/VERSION is {version}>",
            f"  2. git push origin spec-v{version}, and let spec-release.yml publish both registries.",
            "  3. Re-run this release.",
        ]
    )


def main() -> int:
    version = terp_spec.spec_version()
    missing = missing_registries(version)
    if missing:
        print(_refusal(version, missing), file=sys.stderr)
        return 1
    print(f"terp-spec {version} is on PyPI and npm")
    return 0


if __name__ == "__main__":  # pragma: no cover - entry point
    raise SystemExit(main())
