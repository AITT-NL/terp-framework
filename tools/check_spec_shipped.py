"""Refuse a contracts tree that ships other bytes under a version already published.

The contracts live in this repository at ``packages/spec/`` and are released by their
own ``spec-vX.Y.Z`` tag (ADR 0235). Both registries are immutable, and the release's
publish legs are idempotent: a version a registry already carries is skipped, not
replaced. So nothing ties the tree to what was published. A pull request can change a
shipped schema and leave ``VERSION`` alone, every check that asks whether the version
*exists* still passes, the release skips it, and every app installs the registry's
bytes while the framework is tested against the tree's.

This holds the tree to the release its ``VERSION`` names. When a registry carries that
version, every file it ships must equal the tree's file, byte for byte: the wheel on
PyPI (the accessor package and every file ``force-include`` puts in it) and the
tarball on npm (every entry of ``package.json``'s ``files``), in both directions, so a
file added to or dropped from a manifest is a difference too. It compares contents,
not archive hashes: a wheel's bytes depend on the build backend that made it. What no
manifest ships is not compared: the suite and the changelog are in neither archive, and
the README and license npm packs on its own are npm's, not the manifest's. A version no
registry carries yet has nothing to compare: that is a pending release, which
``check_spec_published.py`` speaks for.

**It fails closed.** A registry that cannot answer, a download whose digest is not the
one the registry states, or an archive that cannot be read refuses rather than passes.

    python tools/check_spec_shipped.py packages/spec
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import pathlib
import re
import sys
import tarfile
import tomllib
import zipfile
from collections.abc import Callable

import httpx

#: PEP 691's JSON form of the simple index, as ``signer_release_table.py`` reads it: every
#: file of every version with its URL and digest, not served through the JSON API's cache.
PYPI_INDEX = "https://pypi.org/simple/terp-spec/"
PYPI_JSON = "application/vnd.pypi.simple.v1+json"
#: npm's registry document for one version of the package: its tarball and integrity.
NPM_VERSION = "https://registry.npmjs.org/@terpjs%2fspec/{version}"

#: Files npm packs whether or not ``files`` names them. They are compared where the
#: manifest names one, and otherwise left alone: npm put them there, not the manifest.
_NPM_OWN = re.compile(r"(?i)package\.json|(?:readme|licen[cs]e)(?:\.[^/]*)?")

REMEDY = "bump packages/spec/VERSION and add its CHANGELOG entry (docs/RELEASING.md)"

#: How the tool reads a URL: its body, or ``None`` where the registry answers that nothing
#: is there. ``fetch`` below asks the registries; a test passes a stand-in instead.
Fetch = Callable[..., bytes | None]


def fetch(url: str, accept: str = "*/*", *, timeout: float = 60.0) -> bytes | None:
    """The body at *url*, or ``None`` on a 404. Any other unhappy answer raises."""
    response = httpx.get(url, headers={"Accept": accept}, timeout=timeout, follow_redirects=True)
    if response.status_code == httpx.codes.NOT_FOUND:
        return None
    response.raise_for_status()
    return response.content


def _files_under(source: pathlib.Path, target: str) -> dict[str, bytes]:
    """Each file *source* holds, keyed by where an archive puts it, below *target*.

    A file is itself; a directory is every file in it, bytecode caches aside. A source
    that does not exist ships nothing, so a manifest naming one is a difference wherever
    the published release carries the file.
    """
    if source.is_file():
        return {target: source.read_bytes()}
    return {
        f"{target}/{path.relative_to(source).as_posix()}": path.read_bytes()
        for path in sorted(source.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }


def shipped_by_the_tree(root: pathlib.Path) -> tuple[dict[str, bytes], dict[str, bytes]]:
    """What the tree's two manifests ship: the wheel's files and the tarball's, by path."""
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    wheel = project["tool"]["hatch"]["build"]["targets"]["wheel"]
    in_wheel: dict[str, bytes] = {}
    for package in wheel.get("packages", []):
        in_wheel |= _files_under(root / package, pathlib.PurePosixPath(package).name)
    for source, target in wheel.get("force-include", {}).items():
        in_wheel |= _files_under(root / source, target)
    manifest = json.loads((root / "package.json").read_text(encoding="utf-8"))
    in_tarball: dict[str, bytes] = {}
    for entry in manifest.get("files", []):
        in_tarball |= _files_under(root / entry, entry)
    return in_wheel, in_tarball


def _digest_refusal(registry: str, url: str) -> SystemExit:
    return SystemExit(
        f"{registry} served {url} with another digest than it states for it: refusing to "
        "compare bytes nobody can vouch for"
    )


def published_wheel(version: str, fetch: Fetch = fetch) -> dict[str, bytes] | None:
    """The files of the wheel PyPI carries for *version*, or ``None`` if it carries none."""
    index = fetch(PYPI_INDEX, PYPI_JSON)
    if index is None:
        return None
    name = f"terp_spec-{version}-py3-none-any.whl"
    entry = next((file for file in json.loads(index)["files"] if file["filename"] == name), None)
    if entry is None:
        return None
    body = fetch(entry["url"])
    if body is None:
        raise SystemExit(f"PyPI lists {name} and does not serve it ({entry['url']})")
    if hashlib.sha256(body).hexdigest() != entry["hashes"]["sha256"]:
        raise _digest_refusal("PyPI", entry["url"])
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        return {
            info.filename: archive.read(info)
            for info in archive.infolist()
            if not info.is_dir() and not info.filename.split("/")[0].endswith(".dist-info")
        }


def published_tarball(version: str, fetch: Fetch = fetch) -> dict[str, bytes] | None:
    """The files of the tarball npm carries for *version*, below its top directory."""
    document = fetch(NPM_VERSION.format(version=version))
    if document is None:
        return None
    dist = json.loads(document)["dist"]
    body = fetch(dist["tarball"])
    if body is None:
        raise SystemExit(f"npm names {dist['tarball']} for {version} and does not serve it")
    if dist["integrity"] != "sha512-" + base64.b64encode(hashlib.sha512(body).digest()).decode():
        raise _digest_refusal("npm", dist["tarball"])
    files: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(body), mode="r:gz") as archive:
        for member in archive.getmembers():
            if member.isfile():
                files[member.name.partition("/")[2]] = archive.extractfile(member).read()
    return files


def differences(tree: dict[str, bytes], published: dict[str, bytes]) -> list[str]:
    """Each path the two disagree on, with how: changed, added, or no longer shipped."""
    found = []
    for path in sorted(tree.keys() | published.keys()):
        if path not in published:
            found.append(f"{path}: shipped by the tree, absent from the published release")
        elif path not in tree:
            found.append(f"{path}: in the published release, no longer shipped by the tree")
        elif tree[path] != published[path]:
            found.append(f"{path}: differs from the published release")
    return found


def compare(root: pathlib.Path, fetch: Fetch = fetch) -> tuple[str, list[str], list[str]]:
    """``(version, registries compared, differences)`` for the contracts at *root*."""
    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    in_wheel, in_tarball = shipped_by_the_tree(root)
    compared: list[str] = []
    found: list[str] = []
    wheel = published_wheel(version, fetch)
    if wheel is not None:
        compared.append("PyPI")
        found += [f"PyPI wheel, {line}" for line in differences(in_wheel, wheel)]
    tarball = published_tarball(version, fetch)
    if tarball is not None:
        compared.append("npm")
        own = {path for path in tarball if path not in in_tarball and _NPM_OWN.fullmatch(path)}
        kept = {path: body for path, body in tarball.items() if path not in own}
        found += [f"npm tarball, {line}" for line in differences(in_tarball, kept)]
    return version, compared, found


def _refusal(version: str, found: list[str]) -> str:
    return "\n".join(
        [
            f"terp-spec {version} is already published, and the tree ships other bytes under "
            "that version:",
            *(f"  {line}" for line in found),
            "",
            "A published release never changes: every app installs the registry's bytes, and the",
            "contracts' release skips a version a registry already carries. To ship this change,",
            f"{REMEDY}.",
        ]
    )


def main(argv: list[str] | None = None, *, fetch: Fetch = fetch) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("root", type=pathlib.Path, help="the contracts' directory (packages/spec)")
    root = parser.parse_args(argv).root
    version, compared, found = compare(root, fetch)
    if found:
        print(_refusal(version, found), file=sys.stderr)
        return 1
    if not compared:
        print(f"terp-spec {version} is on neither registry yet: a pending release, nothing to compare")
        return 0
    print(f"the tree ships terp-spec {version} byte for byte as {' and '.join(compared)} publish it")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
