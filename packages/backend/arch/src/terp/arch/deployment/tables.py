"""The tables a framework release renders a generated app's build files from (ADR 0187).

The generator (:mod:`terp.arch.deployment.generator`) is a pure function of the declaration,
the project name and these tables, so a framework release decides what every generated app
builds from by shipping them, and moving one is a release like any other:

* **the datastore table** (``datastore-table.json``, ADR 0184): one digest per kind and
  version, the only images a ``kind`` unit runs;
* **the base-image table** (``base-images.json``): the digest of each base the generated
  Dockerfiles build from. A tag can move between two builds of one commit; a digest cannot.
  The template pins the same digests, because its Dockerfiles are the generator's render;
* **the system-package table** (``system-packages.json``): the operating-system packages a
  declaration may ask for in ``generator.systemPackages``. The interpreter comes from an image index
  and libraries from a dated Debian archive (ADR 0249);
* **a kind recipe** per datastore kind: what a ``kind`` unit's service carries beyond its
  image - where its data lives, how it says it is healthy, its own environment, and the
  variable the backend units reach it through. Framework-internal, so it is Python here
  rather than a published format.
"""

from __future__ import annotations

import functools
import json
import pathlib
import re
from dataclasses import dataclass
from typing import Any

from terp.arch.deployment.datastores import DatastoreTable, parse_image, published_table

BASE_IMAGES_FILE = "base-images.json"
SYSTEM_PACKAGES_FILE = "system-packages.json"

#: The bases the generated Dockerfiles name, each once: the backend's interpreter, the uv
#: binary its build stages mount, the frontend's build toolchain and its web server, and the
#: browsers the conformance suite runs in (ADR 0219).
BASE_IMAGE_NAMES = ("nginx", "node", "playwright", "python", "python313", "uv")

#: How the Playwright base's tag names its release, which the suite's own ``@playwright/test``
#: must be: the image holds the browsers of that release alone (ADR 0219).
PLAYWRIGHT_TAG = re.compile(r"mcr\.microsoft\.com/playwright:v(?P<version>[0-9]+\.[0-9]+\.[0-9]+)-[a-z]+")

#: Where each base digest came from, so the next release can move it the same way. Not part
#: of the table's format, which carries the image and the tag it was read from.
BASE_IMAGE_SOURCES: dict[str, str] = {
    "nginx": (
        "docker buildx imagetools inspect nginxinc/nginx-unprivileged:alpine, read "
        "2026-10-21: the OCI image index for nginx 1.31.7 on Alpine, built 2026-10-19, for "
        "linux/386, amd64, arm/v6, arm/v7, arm64, ppc64le, riscv64 and s390x"
    ),
    "node": (
        "the registry's OCI image index for node:26-slim, read 2026-12-18 from the registry "
        "(what docker buildx imagetools inspect --raw reads): Node.js 26.15.1, built "
        "2026-12-17; the index digest was recomputed from the registry response, for "
        "linux/amd64, arm64/v8, ppc64le and s390x"
    ),
    "playwright": (
        "docker buildx imagetools inspect --raw mcr.microsoft.com/playwright:v1.62.1-noble, read "
        "2026-11-23: the OCI image index for Playwright 1.62.1 on Ubuntu 24.04, its browsers "
        "installed for that release, for linux/amd64 and arm64; the index digest was recomputed "
        "from the registry response"
    ),
    "python313": (
        "the registry's OCI image index for python:3.13-slim, read 2026-12-22 from "
        "Docker Hub (library/python)"
    ),
    "python": (
        "the registry's OCI image index for python:3.15-slim, read 2026-12-10 from the "
        "registry (what docker buildx imagetools inspect --raw reads): Python 3.15.3 on "
        "Debian trixie-slim, built 2026-12-08; the index digest was recomputed from the "
        "registry response"
    ),
    "uv": (
        "the registry's OCI image index for ghcr.io/astral-sh/uv:0.13.17 (what docker buildx "
        "imagetools inspect reads), read 2026-12-18: uv 0.13.17, released 2026-12-16, for "
        "linux/amd64 and arm64; the index digest was recomputed from the registry response"
    ),
}


class TableError(ValueError):
    """A table is not in the shape the generator reads."""


@dataclass(frozen=True)
class BaseImage:
    """One base: the image by digest, and the tag the digest was read from."""

    name: str
    image: str
    tag: str


@dataclass(frozen=True)
class BaseImageTable:
    """Every base the generated Dockerfiles build from."""

    images: tuple[BaseImage, ...]

    def get(self, name: str) -> BaseImage:
        """The base called *name*; the table always carries all of them."""
        return next(image for image in self.images if image.name == name)

    @property
    def playwright_version(self) -> str:
        """The Playwright release the ``playwright`` base's browsers belong to, from its tag."""
        found = PLAYWRIGHT_TAG.fullmatch(self.get("playwright").tag)
        assert found is not None  # the reader refuses a table whose tag names none
        return found.group("version")


def read_base_images(raw: Any) -> BaseImageTable:
    """The base-image table from its parsed JSON, refused outright in any other shape."""
    images = raw.get("images") if isinstance(raw, dict) else None
    if not isinstance(images, dict) or set(raw) != {"images"}:
        raise TableError('a base-image table is {"images": {...}} and nothing else')
    if sorted(images) != sorted(BASE_IMAGE_NAMES):
        raise TableError(f"a base-image table names exactly {', '.join(BASE_IMAGE_NAMES)}")
    read: list[BaseImage] = []
    for name in BASE_IMAGE_NAMES:
        entry = images[name]
        if not isinstance(entry, dict) or set(entry) != {"image", "tag"}:
            raise TableError(f"base {name!r} needs exactly an image and the tag it came from")
        parsed = parse_image(entry["image"]) if isinstance(entry["image"], str) else None
        if parsed is None or parsed.digest is None or parsed.tag is not None:
            raise TableError(f"base {name!r} is not pinned by digest alone")
        if not isinstance(entry["tag"], str) or ":" not in entry["tag"]:
            raise TableError(f"base {name!r} names no tag it was read from")
        if name == "playwright" and PLAYWRIGHT_TAG.fullmatch(entry["tag"]) is None:
            raise TableError(
                "base 'playwright' names no Playwright release in its tag, which the suite's "
                "@playwright/test is held to (allowed: mcr.microsoft.com/playwright:v<x.y.z>-<os>)"
            )
        read.append(BaseImage(name, entry["image"], entry["tag"]))
    return BaseImageTable(tuple(read))


@dataclass(frozen=True)
class SystemPackageTable:
    """The package names a declaration may request. Only framework recipes can install them."""

    packages: tuple[str, ...]


def read_system_packages(raw: Any) -> SystemPackageTable:
    """The system-package table from its parsed JSON: ``{"packages": {name: {...}}}``."""
    packages = raw.get("packages") if isinstance(raw, dict) else None
    if not isinstance(packages, dict) or set(raw) != {"packages"}:
        raise TableError('a system-package table is {"packages": {...}} and nothing else')
    if not all(isinstance(entry, dict) for entry in packages.values()):
        raise TableError("a system package's entry is an object: its pinned source")
    return SystemPackageTable(tuple(sorted(packages)))


@dataclass(frozen=True)
class KindRecipe:
    """What a ``kind`` unit's service carries beyond its image.

    *environment* and *url* are fixed text the generator writes as they stand: the
    datastore's own variables, and the default of *variable*, the one the backend units
    reach it through, with ``{host}`` for the unit's id. *title* names the datastore in a
    comment.
    """

    kind: str
    title: str
    data_path: str
    healthcheck: tuple[str, ...]
    environment: tuple[tuple[str, str], ...]
    variable: str
    url: str
    runtime_url: str | None = None

    def service_url(self) -> str:
        """The exact Compose interpolation for this unit, before substituting its hostname."""
        return "${" + self.variable + ":-" + (self.runtime_url or self.url) + "}"


POSTGRES = KindRecipe(
    kind="postgres",
    title="PostgreSQL",
    data_path="/var/lib/postgresql/data",
    healthcheck=("CMD-SHELL", "pg_isready -U app -d app"),
    environment=(
        ("POSTGRES_USER", "app"),
        ("POSTGRES_PASSWORD", "${POSTGRES_PASSWORD:?POSTGRES_PASSWORD is required}"),
        ("POSTGRES_DB", "app"),
    ),
    variable="DATABASE_URL",
    url="postgresql+psycopg://app:${POSTGRES_PASSWORD}@{host}:5432/app",
    runtime_url="postgresql+psycopg://terp_rt:${TERP_RUNTIME_DB_PASSWORD:?TERP_RUNTIME_DB_PASSWORD is required}@{host}:5432/app",
)

#: One recipe per kind the published datastore table carries.
RECIPES = (POSTGRES,)


@dataclass(frozen=True)
class Tables:
    """Everything a framework release renders from, beside the declaration and the name."""

    datastores: DatastoreTable
    base_images: BaseImageTable
    system_packages: SystemPackageTable
    recipes: tuple[KindRecipe, ...]

    def recipe(self, kind: str) -> KindRecipe | None:
        """The recipe for *kind*, or ``None`` when this release has none."""
        return next((recipe for recipe in self.recipes if recipe.kind == kind), None)


def _load(name: str) -> Any:
    return json.loads(pathlib.Path(__file__).with_name(name).read_text(encoding="utf-8"))


@functools.cache
def published_system_packages() -> SystemPackageTable:
    """The system-package table this framework release publishes."""
    return read_system_packages(_load(SYSTEM_PACKAGES_FILE))


def load_system_packages(path: str | pathlib.Path | None = None) -> SystemPackageTable:
    """The system-package table at *path*, or the published one when there is no file there."""
    if path is None or not pathlib.Path(path).is_file():
        return published_system_packages()
    return read_system_packages(json.loads(pathlib.Path(path).read_text(encoding="utf-8")))


@functools.cache
def published_tables() -> Tables:
    """The tables this framework release publishes."""
    return Tables(
        datastores=published_table(),
        base_images=read_base_images(_load(BASE_IMAGES_FILE)),
        system_packages=published_system_packages(),
        recipes=RECIPES,
    )
