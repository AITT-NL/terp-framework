"""Check a release's wheels against the index, and write the signer image's release table (ADR 0187, 0228).

The signer image installs the framework's wheels from the release's own ``dist/``
(``tools/signer_context.py --wheels``). This checks first that the index serves each of those
wheels as the release built it, so the image holds exactly the bytes ``pip install`` gets.

``sign`` renders an app's build files with the ``terp-arch`` the app pins, and only with a wheel
whose SHA-256 the signer's release table carries for that version
(:mod:`terp.cli.release._render`). The table ships in the signer image, at
``/etc/terp/terp-arch-releases.json``, and this writes it. The release pipeline runs it once the
release's distributions are on the index (``release.yml``, ``build-signer``).

Where each hash comes from:

* **This release's wheels:** the ones the run built, checked against each project's listing on
  the index. A wheel the index serves under another hash is refused. Most often a re-run of every
  job rebuilt it, while the index kept the first upload. Re-run only the failed jobs instead.
* **Every earlier terp-arch from the floor up:** the index's own record, its simple API
  (PEP 691). That is the listing ``sign`` itself fetches the wheel from. A release newer than this
  one is left out, since no run that built this signer built it. A yanked release stays in: it is
  still installable by its exact pin, so an app that pins it can still release. These earlier
  hashes are the index's word, not this run's (ADR 0228, Open).

The index's pages are served through a cache. One that does not list this release yet, or does
not answer, is asked again for a while.

Usage::

    python tools/signer_release_table.py --dist dist --out FILE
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

from signer_context import released_wheels
from terp.cli.release._common import write_document
from terp.cli.release._render import FLOOR, TABLE_DOCUMENT, version_key

#: A project's page on the index, in the simple API's JSON form (PEP 691).
SIMPLE = "https://pypi.org/simple/{project}/"
ACCEPT = "application/vnd.pypi.simple.v1+json"
#: How often, and how far apart, the index is asked again: past the simple page's ten-minute cache.
ATTEMPTS = 24
PAUSE_SECONDS = 30.0

_WHEEL = re.compile(r"(?P<name>[a-z0-9_]+)-(?P<version>[0-9]+\.[0-9]+\.[0-9]+)-py3-none-any\.whl")
_SHA256 = re.compile(r"[0-9a-f]{64}")

Fetch = Callable[[str], dict[str, Any]]


class NotYet(Exception):
    """The index did not answer this time; asking again may do better."""


def fetch_listing(url: str) -> dict[str, Any]:
    """The index's JSON page at *url*. A refusal that may pass is :class:`NotYet`; one that will
    not, a page that is not one, is refused outright."""
    try:
        response = httpx.get(url, headers={"Accept": ACCEPT}, timeout=60.0, follow_redirects=False)
    except httpx.HTTPError as exc:
        raise NotYet(f"the index could not be reached ({type(exc).__name__})") from exc
    if response.status_code == 429 or response.status_code >= 500:
        raise NotYet(f"the index answered {response.status_code}")
    if response.status_code != 200:
        raise SystemExit(f"the index answered {response.status_code} for {url}")
    try:
        listing = response.json()
    except ValueError:
        raise SystemExit(f"the index answered {url} with no JSON") from None
    if not isinstance(listing, dict) or not isinstance(listing.get("files"), list):
        raise SystemExit(f"the index answered {url} with no PEP 691 project page")
    return listing


def listed(listing: dict[str, Any], name: str) -> dict[str, Any]:
    """The pure-Python wheels the listing carries, ``{file name: version, SHA-256}``, refused when one
    carries no SHA-256; only those whose distribution is *name*."""
    found: dict[str, Any] = {}
    for item in listing["files"]:
        filename = item.get("filename") if isinstance(item, dict) else None
        wheel = _WHEEL.fullmatch(filename) if isinstance(filename, str) else None
        if wheel is None or wheel["name"] != name:
            continue
        hashes = item.get("hashes")
        digest = hashes.get("sha256") if isinstance(hashes, dict) else None
        if not isinstance(digest, str) or _SHA256.fullmatch(digest) is None:
            raise SystemExit(f"the index lists {filename} with no SHA-256")
        found[filename] = (wheel["version"], digest)
    return found


def _release_wheel(name: str) -> re.Match[str]:
    found = _WHEEL.fullmatch(name)
    if found is None:
        raise SystemExit(f"{name} is not a pure-Python release wheel")
    return found


def served(
    wheel: pathlib.Path, *, fetch: Fetch, sleep: Callable[[float], None], attempts: int
) -> dict[str, Any]:
    """The listing of *wheel*'s project, once it lists *wheel* as this run built it."""
    found = _release_wheel(wheel.name)
    url = SIMPLE.format(project=found["name"].replace("_", "-"))
    built = hashlib.sha256(wheel.read_bytes()).hexdigest()
    reason = "it does not list it yet"
    for attempt in range(attempts):
        try:
            listing = fetch(url)
        except NotYet as exc:
            reason = str(exc)
        else:
            entry = listed(listing, found["name"]).get(wheel.name)
            if entry is not None:
                if entry[1] != built:
                    raise SystemExit(
                        f"the index serves another {wheel.name} than this run built (its SHA-256 differs). "
                        "A re-run of every job rebuilt it while the index kept the first upload: re-run only "
                        "the failed jobs. If no job rebuilt it, find out who uploaded it before any signer "
                        "carries it."
                    )
                return listing
            reason = "it does not list it yet"
        if attempt + 1 < attempts:
            sleep(PAUSE_SECONDS)
    raise SystemExit(f"the index does not serve {wheel.name}: {reason}. Re-run this job once it does")


def release_table(
    dist: pathlib.Path,
    *,
    fetch: Fetch | None = None,
    sleep: Callable[[float], None] = time.sleep,
    attempts: int = ATTEMPTS,
) -> dict[str, Any]:
    """The release table, once the index serves each of the release's wheels in *dist* as built.

    *fetch* is :func:`fetch_listing` unless a test gives another.
    """
    fetch = fetch or fetch_listing
    wheels = released_wheels(dist)
    arch = next(wheel for wheel in wheels if wheel.name.startswith("terp_arch-"))
    version = _release_wheel(arch.name)["version"]
    if version_key(version) < version_key(FLOOR):
        raise SystemExit(f"terp-arch {version} is below {FLOOR}, the first release the signer reads")
    listings = {wheel.name: served(wheel, fetch=fetch, sleep=sleep, attempts=attempts) for wheel in wheels}
    releases = {
        found: {"wheel": filename, "sha256": digest}
        for filename, (found, digest) in listed(listings[arch.name], "terp_arch").items()
        if version_key(FLOOR) <= version_key(found) <= version_key(version)
    }
    return {TABLE_DOCUMENT: 1, "releases": releases}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dist", type=pathlib.Path, required=True, help="the distributions this release built")
    parser.add_argument("--out", type=pathlib.Path, required=True, help="where the table is written")
    args = parser.parse_args(argv)
    table = release_table(args.dist)
    write_document(args.out, table)
    sys.stdout.write(f"wrote a release table of {len(table['releases'])} terp-arch releases to {args.out}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
