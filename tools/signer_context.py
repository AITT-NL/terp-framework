"""Write the signer image's build context: the framework's wheels, hash-locked (ADR 0187).

The signer image (``packages/backend/cli/signer/Dockerfile``) installs ``terp-cli[release]``
and nothing else, every distribution by its hash: the third-party ones as uv's lock pins them
(``uv export``, with their hashes), and the framework's own as built here, each pinned by the
SHA-256 of the wheel this run built. So the image holds exactly what this commit is, and an
index serving another file under one of those names is refused by pip itself.

Usage::

    python tools/signer_context.py DEST    # DEST must not exist yet
    python tools/signer_context.py --wheels dist --table table.json DEST

DEST then holds ``Dockerfile``, ``terp-arch-releases.json``, ``requirements.txt`` and
``wheels/``; ``docker build DEST`` builds the image. CI does exactly that, and runs it.

The release pipeline publishes the image (ADR 0228 decision 6), and builds it from what the
release published rather than from a second build: ``--wheels`` takes the framework's wheels
from the release's own distributions, the bytes the index now serves, and ``--table`` puts the
release table ``tools/signer_release_table.py`` wrote in place of the empty one committed here.

The contracts ``terp-cli`` reads at run time (``terp-spec``, ADR 0235) are built from this commit
either way. They are a workspace member, so ``uv export`` leaves them out with the framework's
own, and no lockstep release publishes them beside its wheels: they have a release of their own,
at the ``VERSION`` the release has already found published (``tools/check_spec_published.py``).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SIGNER = REPO_ROOT / "packages" / "backend" / "cli" / "signer"

#: The distributions terp-cli[release] needs from this repository.
PACKAGES = (
    "packages/backend/core",
    "packages/backend/arch",
    "packages/backend/migrations",
    "packages/backend/cli",
    "packages/backend/capabilities/egress",
)

#: The contracts terp-cli reads (ADR 0235): built from this commit even for a release, which
#: publishes no wheel of them.
CONTRACTS = "packages/spec"

#: Everything terp-cli[release] needs from the index, with its hashes and no framework package.
EXPORT = (
    "uv", "export", "--package", "terp-cli", "--extra", "release", "--no-dev",
    "--no-emit-workspace", "--no-header", "--no-annotate", "--format", "requirements-txt",
)

_WHEEL = re.compile(r"(?P<name>[A-Za-z0-9_.]+)-(?P<version>[^-]+)-py3-none-any\.whl")

Runner = Callable[[Sequence[str]], str]


def _run(argv: Sequence[str]) -> str:
    return subprocess.run(  # noqa: S603 - a fixed argument list
        list(argv), cwd=REPO_ROOT, capture_output=True, text=True, check=True
    ).stdout


#: Where the image's build finds the wheels this context holds.
WHEELS_IN_IMAGE = "/wheels"


def pinned_wheels(wheels: pathlib.Path) -> list[str]:
    """One ``name @ file:///wheels/<wheel> --hash=sha256:...`` line per wheel built under *wheels*.

    By its file, never by ``name==version``: between two releases the tree carries the version
    last published, and pip then finds that name on the index too and may take the published
    wheel, whose hash is not this build's. The signer image's first real build failed so.
    """
    lines: list[str] = []
    for wheel in sorted(wheels.glob("*.whl")):
        found = _WHEEL.fullmatch(wheel.name)
        if found is None:
            raise SystemExit(f"{wheel.name} is not a pure-Python wheel this context pins")
        name = found.group("name").replace("_", "-")
        digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
        lines.append(f"{name} @ file://{WHEELS_IN_IMAGE}/{wheel.name} --hash=sha256:{digest}")
    return lines


def _declared(package: str, field: str) -> str:
    found = re.search(
        rf'^{field} = "([^"]+)"', (REPO_ROOT / package / "pyproject.toml").read_text(encoding="utf-8"), re.MULTILINE
    )
    if found is None:
        raise SystemExit(f"{package}/pyproject.toml declares no {field}")
    return found.group(1)


def released_wheels(source: pathlib.Path) -> list[pathlib.Path]:
    """The wheel of each of :data:`PACKAGES` at the tree's version, as *source* holds it.

    Named by the distribution and the version the tree declares, so a release's ``dist/`` gives
    exactly the wheels it published, and one it lacks is refused rather than built again here.
    """
    wheels = []
    for package in PACKAGES:
        name = _declared(package, "name").replace("-", "_")
        wheel = source / f"{name}-{_declared(package, 'version')}-py3-none-any.whl"
        if not wheel.is_file():
            raise SystemExit(f"{source} holds no {wheel.name}, which the signer installs")
        wheels.append(wheel)
    return wheels


def _release_table(path: pathlib.Path) -> None:
    """Refuse a table that is not one, or carries no release: that signer would sign nothing."""
    try:
        table = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise SystemExit(f"{path} is not a readable release table") from None
    if not isinstance(table, dict) or table.get("terpArchReleases") != 1 or not table.get("releases"):
        raise SystemExit(f"{path} is no release table with a release in it")


def write_context(
    destination: pathlib.Path,
    run: Runner = _run,
    *,
    wheels_from: pathlib.Path | None = None,
    table: pathlib.Path | None = None,
) -> None:
    """Write the build context into *destination*: the framework's wheels, built here or taken
    from *wheels_from*, the contracts' wheel, built here, and the release table, the committed
    empty one or *table*."""
    if destination.exists():
        raise SystemExit(f"{destination} exists; the context is written into a new directory")
    if table is not None:
        _release_table(table)
    taken = None if wheels_from is None else released_wheels(wheels_from)
    wheels = destination / "wheels"
    wheels.mkdir(parents=True)
    if taken is None:
        for package in PACKAGES:
            run(("uv", "build", "--wheel", "--out-dir", str(wheels), package))
    else:
        for wheel in taken:
            shutil.copyfile(wheel, wheels / wheel.name)
    run(("uv", "build", "--wheel", "--out-dir", str(wheels), CONTRACTS))
    exported = run(EXPORT).strip()
    if "--hash=sha256:" not in exported:
        raise SystemExit("uv export answered no hashes; the signer installs nothing unhashed")
    (destination / "requirements.txt").write_text(
        "\n".join([exported, *pinned_wheels(wheels)]) + "\n", encoding="utf-8"
    )
    shutil.copyfile(SIGNER / "Dockerfile", destination / "Dockerfile")
    shutil.copyfile(table or SIGNER / "terp-arch-releases.json", destination / "terp-arch-releases.json")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("destination", type=pathlib.Path)
    parser.add_argument("--wheels", type=pathlib.Path, help="take the framework's wheels from here, as a release built them")
    parser.add_argument("--table", type=pathlib.Path, help="the release table to ship, in place of the empty one")
    args = parser.parse_args(argv)
    write_context(args.destination, wheels_from=args.wheels, table=args.table)
    sys.stdout.write(f"wrote the signer's build context to {args.destination}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
