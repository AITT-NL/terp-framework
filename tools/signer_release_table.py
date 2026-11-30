"""Write the signer image's release table: every terp-arch wheel from the floor up (ADR 0187, 0228).

``sign`` renders an app's build files with the ``terp-arch`` the app pins, and only with a wheel
whose SHA-256 the signer's release table carries for that version
(:mod:`terp.cli.release._render`). The table ships in the signer image, at
``/etc/terp/terp-arch-releases.json``. The release pipeline writes it with this when it builds the
image, once the release's distributions are on the index (``release.yml``, ``build-signer``).

Where each hash comes from:

* **Every release from the floor up:** the index's own record, its simple API (PEP 691). That is
  the listing ``sign`` itself fetches the wheel from. Not ``/pypi/<name>/json``, whose cache can
  still miss a version just published. A yanked release stays in: it is still installable by its
  exact pin, so an app that pins it can still release.
* **This release:** the wheel this run built and uploaded. The index must list that same file with
  that same hash. The index is asked again for a while when it does not list it yet. Another hash
  is refused, since a signer that took the index's word would render with a wheel no run here
  built.

Usage::

    python tools/signer_release_table.py --wheel dist/terp_arch-<version>-py3-none-any.whl --out FILE
"""

from __future__ import annotations

import argparse
import hashlib
import pathlib
import re
import sys
import time
from collections.abc import Callable, Sequence
from typing import Any

import httpx

from terp.cli.release._common import write_document
from terp.cli.release._render import FLOOR, TABLE_DOCUMENT, version_key

#: The index's page for terp-arch, in the simple API's JSON form (PEP 691).
INDEX = "https://pypi.org/simple/terp-arch/"
ACCEPT = "application/vnd.pypi.simple.v1+json"
#: How often, and how far apart, the index is asked for a release it does not list yet.
ATTEMPTS = 10
PAUSE_SECONDS = 30.0

_WHEEL = re.compile(r"terp_arch-(?P<version>[0-9]+\.[0-9]+\.[0-9]+)-py3-none-any\.whl")
_SHA256 = re.compile(r"[0-9a-f]{64}")

Fetch = Callable[[str], dict[str, Any]]


def fetch_listing(url: str) -> dict[str, Any]:
    """The index's JSON page at *url*, refused unless it answers one with a list of files."""
    response = httpx.get(url, headers={"Accept": ACCEPT}, timeout=60.0, follow_redirects=False)
    if response.status_code != 200:
        raise SystemExit(f"the index answered {response.status_code} for {url}")
    try:
        listing = response.json()
    except ValueError:
        raise SystemExit(f"the index answered {url} with no JSON") from None
    if not isinstance(listing, dict) or not isinstance(listing.get("files"), list):
        raise SystemExit(f"the index answered {url} with no PEP 691 project page")
    return listing


def published(listing: dict[str, Any]) -> dict[str, dict[str, str]]:
    """``{version: {"wheel", "sha256"}}`` for each pure-Python terp-arch wheel from the floor up."""
    releases: dict[str, dict[str, str]] = {}
    for item in listing["files"]:
        name = item.get("filename") if isinstance(item, dict) else None
        found = _WHEEL.fullmatch(name) if isinstance(name, str) else None
        if found is None or version_key(found["version"]) < version_key(FLOOR):
            continue
        hashes = item.get("hashes")
        digest = hashes.get("sha256") if isinstance(hashes, dict) else None
        if not isinstance(digest, str) or _SHA256.fullmatch(digest) is None:
            raise SystemExit(f"the index lists {name} with no SHA-256")
        releases[found["version"]] = {"wheel": name, "sha256": digest}
    return releases


def release_table(
    wheel: pathlib.Path,
    *,
    fetch: Fetch | None = None,
    sleep: Callable[[float], None] = time.sleep,
    attempts: int = ATTEMPTS,
) -> dict[str, Any]:
    """The release table, once the index lists *wheel*, the one this release built, as built.

    *fetch* is :func:`fetch_listing` unless a test gives another.
    """
    fetch = fetch or fetch_listing
    found = _WHEEL.fullmatch(wheel.name)
    if found is None:
        raise SystemExit(f"{wheel.name} is not a terp-arch release wheel")
    version = found["version"]
    if version_key(version) < version_key(FLOOR):
        raise SystemExit(f"terp-arch {version} is below {FLOOR}, the first release the signer reads")
    built = hashlib.sha256(wheel.read_bytes()).hexdigest()
    for attempt in range(attempts):
        releases = published(fetch(INDEX))
        if version in releases:
            break
        if attempt + 1 < attempts:
            sleep(PAUSE_SECONDS)
    else:
        raise SystemExit(
            f"the index does not list terp-arch {version} yet: re-run this job once it does"
        )
    if releases[version]["sha256"] != built:
        raise SystemExit(
            f"the index lists another {wheel.name} than this release built (its SHA-256 differs): "
            "find out who uploaded it before any signer carries it"
        )
    return {TABLE_DOCUMENT: 1, "releases": releases}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--wheel", type=pathlib.Path, required=True, help="the terp-arch wheel this release built")
    parser.add_argument("--out", type=pathlib.Path, required=True, help="where the table is written")
    args = parser.parse_args(argv)
    table = release_table(args.wheel)
    write_document(args.out, table)
    sys.stdout.write(f"wrote a release table of {len(table['releases'])} terp-arch releases to {args.out}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
