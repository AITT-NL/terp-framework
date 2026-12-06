"""The contracts' tree ships, under a published version, the bytes that version published.

``tools/check_spec_shipped.py`` exists because a registry never replaces a release and
the contracts' release skips a version a registry already carries (ADR 0235). A change to
a shipped schema that leaves ``packages/spec/VERSION`` alone would pass every check that
asks only whether the version exists, and apps would install other bytes than the
framework was tested against.

No network: a stand-in answers as PyPI and npm do, serving archives built here from a
tree, not by the tool, so a wrong idea of what ships cannot agree with itself.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import pathlib
import runpy
import sys
import tarfile
import zipfile

import httpx
import pytest

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

sys.path.insert(0, str(_REPO_ROOT / "tools"))

import check_spec_shipped as tool

_VERSION = "1.2.3"
_WHEEL_URL = "https://files.example/terp_spec-1.2.3-py3-none-any.whl"
_TARBALL_URL = "https://registry.example/@terpjs/spec/-/spec-1.2.3.tgz"

_PYPROJECT = """\
[project]
name = "terp-spec"
version = "1.2.3"

[tool.hatch.build.targets.wheel]
packages = ["terp_spec"]

[tool.hatch.build.targets.wheel.force-include]
"VERSION" = "terp_spec/VERSION"
"a.schema.json" = "terp_spec/a.schema.json"
"a.fixtures.json" = "terp_spec/a.fixtures.json"
"""

_TREE = {
    "VERSION": f"{_VERSION}\n",
    "pyproject.toml": _PYPROJECT,
    "package.json": json.dumps(
        {"name": "@terpjs/spec", "version": _VERSION,
         "files": ["VERSION", "a.schema.json", "a.fixtures.json"]}
    ),
    "a.schema.json": '{"type": "object"}\n',
    "a.fixtures.json": '{"valid": [{}]}\n',
    "terp_spec/__init__.py": '"""The accessor."""\n',
    "tests/test_a.py": "def test_a() -> None:\n    pass\n",
    "README.md": "# The contracts\n",
    "CHANGELOG.md": f"## {_VERSION}\n",
}

#: What a release of the tree above carries, written out rather than derived: the wheel's
#: path of each file and the tree file it holds, and the tarball's, npm's own included.
_IN_WHEEL = {
    "terp_spec/__init__.py": "terp_spec/__init__.py",
    "terp_spec/VERSION": "VERSION",
    "terp_spec/a.schema.json": "a.schema.json",
    "terp_spec/a.fixtures.json": "a.fixtures.json",
}
_IN_TARBALL = {
    name: name for name in ("VERSION", "a.schema.json", "a.fixtures.json", "package.json", "README.md")
}


def _tree(tmp_path: pathlib.Path) -> pathlib.Path:
    root = tmp_path / "contracts"
    for name, text in _TREE.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


def _wheel(root: pathlib.Path) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("terp_spec/", b"")
        for name, source in _IN_WHEEL.items():
            archive.writestr(name, (root / source).read_bytes())
        # The build backend's own record: never compared, so a new backend is never a change.
        archive.writestr(f"terp_spec-{_VERSION}.dist-info/METADATA", "Generator: another\n")
    return buffer.getvalue()


def _tarball(root: pathlib.Path) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        directory = tarfile.TarInfo("package")
        directory.type = tarfile.DIRTYPE
        archive.addfile(directory)
        for name, source in _IN_TARBALL.items():
            data = (root / source).read_bytes()
            member = tarfile.TarInfo(f"package/{name}")
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
    return buffer.getvalue()


class _Registry:
    """PyPI and npm as the tool asks them. ``None`` for an archive: that registry lacks it."""

    def __init__(self, wheel: bytes | None, tarball: bytes | None, *, project: bool = True) -> None:
        self.project, self.lists_wheel = project, wheel is not None
        self.wheel_sha256 = hashlib.sha256(wheel).hexdigest() if wheel else ""
        self.integrity = (
            "sha512-" + base64.b64encode(hashlib.sha512(tarball).digest()).decode() if tarball else ""
        )
        self.serves = {_WHEEL_URL: wheel, _TARBALL_URL: tarball}
        self.asked: list[tuple[str, str]] = []

    def __call__(self, url: str, accept: str = "*/*") -> bytes | None:
        self.asked.append((url, accept))
        if url == tool.PYPI_INDEX:
            if not self.project:
                return None
            files = [{"filename": "terp_spec-1.2.2-py3-none-any.whl", "url": "https://files.example/old",
                      "hashes": {"sha256": "0" * 64}}]
            if self.lists_wheel:
                files.append({"filename": f"terp_spec-{_VERSION}-py3-none-any.whl", "url": _WHEEL_URL,
                              "hashes": {"sha256": self.wheel_sha256}})
            return json.dumps({"files": files}).encode()
        if url == tool.NPM_VERSION.format(version=_VERSION):
            if not self.integrity:
                return None
            return json.dumps(
                {"version": _VERSION, "dist": {"tarball": _TARBALL_URL, "integrity": self.integrity}}
            ).encode()
        return self.serves[url]


def _published(root: pathlib.Path) -> _Registry:
    return _Registry(_wheel(root), _tarball(root))


def test_the_bytes_that_were_published_pass(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _tree(tmp_path)
    registry = _published(root)
    assert tool.main([str(root)], fetch=registry) == 0
    assert f"ships terp-spec {_VERSION} byte for byte as PyPI and npm publish it" in capsys.readouterr().out
    assert (tool.PYPI_INDEX, tool.PYPI_JSON) in registry.asked, "the index is read in its JSON form"


@pytest.mark.parametrize(
    ("changed", "named"),
    [
        ("a.schema.json", ["PyPI wheel, terp_spec/a.schema.json", "npm tarball, a.schema.json"]),
        ("terp_spec/__init__.py", ["PyPI wheel, terp_spec/__init__.py"]),
        # Shipped as well, and compared as bytes: a trailing space is a change.
        ("VERSION", ["PyPI wheel, terp_spec/VERSION", "npm tarball, VERSION"]),
    ],
)
def test_a_changed_shipped_file_is_refused_by_name(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str], changed: str, named: list[str]
) -> None:
    root = _tree(tmp_path)
    registry = _published(root)
    with (root / changed).open("a", encoding="utf-8") as file:
        file.write(" ")
    assert tool.main([str(root)], fetch=registry) == 1
    refusal = capsys.readouterr().err
    for line in named:
        assert f"  {line}: differs from the published release" in refusal
    assert refusal.count("differs from the published release") == len(named)
    assert f"terp-spec {_VERSION} is already published" in refusal
    assert tool.REMEDY in refusal
    assert tool.REMEDY == "bump packages/spec/VERSION and add its CHANGELOG entry (docs/RELEASING.md)"


def test_a_file_no_manifest_ships_may_change(tmp_path: pathlib.Path) -> None:
    """The suite and the changelog are in neither archive, the README is in the tarball because
    npm adds one, not because the manifest ships it, and a bytecode cache is nobody's."""
    root = _tree(tmp_path)
    registry = _published(root)
    for unshipped in ("tests/test_a.py", "CHANGELOG.md", "README.md"):
        (root / unshipped).write_text("rewritten\n", encoding="utf-8")
    (root / "terp_spec" / "__pycache__").mkdir()
    (root / "terp_spec" / "__pycache__" / "__init__.cpython-312.pyc").write_bytes(b"\0")
    assert tool.compare(root, registry) == (_VERSION, ["PyPI", "npm"], [])


def test_a_file_npm_packs_on_its_own_is_compared_once_the_manifest_names_it(tmp_path: pathlib.Path) -> None:
    root = _tree(tmp_path)
    manifest = json.loads((root / "package.json").read_text(encoding="utf-8"))
    manifest["files"].append("README.md")
    (root / "package.json").write_text(json.dumps(manifest), encoding="utf-8")
    registry = _published(root)
    (root / "README.md").write_text("# Other contracts\n", encoding="utf-8")
    assert tool.compare(root, registry)[2] == [
        "npm tarball, README.md: differs from the published release"
    ]


def test_a_file_added_to_or_dropped_from_a_manifest_is_a_difference(tmp_path: pathlib.Path) -> None:
    root = _tree(tmp_path)
    registry = _published(root)
    (root / "b.schema.json").write_text("{}\n", encoding="utf-8")
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    pyproject = pyproject.replace(
        '"a.fixtures.json" = "terp_spec/a.fixtures.json"\n', '"b.schema.json" = "terp_spec/b.schema.json"\n'
    )
    (root / "pyproject.toml").write_text(pyproject, encoding="utf-8")
    manifest = json.loads((root / "package.json").read_text(encoding="utf-8"))
    manifest["files"] = ["VERSION", "a.schema.json", "b.schema.json"]
    (root / "package.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert tool.compare(root, registry)[2] == [
        "PyPI wheel, terp_spec/a.fixtures.json: in the published release, no longer shipped by the tree",
        "PyPI wheel, terp_spec/b.schema.json: shipped by the tree, absent from the published release",
        "npm tarball, a.fixtures.json: in the published release, no longer shipped by the tree",
        "npm tarball, b.schema.json: shipped by the tree, absent from the published release",
    ]


@pytest.mark.parametrize("project", [True, False], ids=["other-versions-only", "no-project"])
def test_a_version_no_registry_carries_is_not_compared(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str], project: bool
) -> None:
    """A pending release: its bytes may still move, and check_spec_published speaks for it."""
    root = _tree(tmp_path)
    (root / "a.schema.json").write_text('{"type": "array"}\n', encoding="utf-8")
    registry = _Registry(None, None, project=project)
    assert tool.main([str(root)], fetch=registry) == 0
    assert f"terp-spec {_VERSION} is on neither registry yet" in capsys.readouterr().out
    assert [url for url, _accept in registry.asked] == [
        tool.PYPI_INDEX, tool.NPM_VERSION.format(version=_VERSION)
    ], "nothing is downloaded for a version no registry lists"


def test_a_version_one_registry_carries_is_compared_there(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A release whose npm leg failed is re-run: what PyPI took must still be the tree's."""
    root = _tree(tmp_path)
    registry = _Registry(_wheel(root), None)
    assert tool.main([str(root)], fetch=registry) == 0
    assert "byte for byte as PyPI publish it" in capsys.readouterr().out
    (root / "a.fixtures.json").write_text("{}\n", encoding="utf-8")
    assert tool.compare(root, registry) == (
        _VERSION, ["PyPI"], ["PyPI wheel, terp_spec/a.fixtures.json: differs from the published release"]
    )


def test_bytes_nobody_vouches_for_are_refused(tmp_path: pathlib.Path) -> None:
    """Fail closed: a download unlike the digest its registry states proves nothing either way."""
    root = _tree(tmp_path)
    registry = _published(root)
    registry.wheel_sha256 = "0" * 64
    with pytest.raises(SystemExit, match=r"PyPI served .*\.whl with another digest"):
        tool.compare(root, registry)
    registry = _published(root)
    registry.integrity = "sha512-" + base64.b64encode(b"\0" * 64).decode()
    with pytest.raises(SystemExit, match=r"npm served .*\.tgz with another digest"):
        tool.compare(root, registry)
    registry = _published(root)
    # The right bytes under a digest npm does not state for a tarball is no digest at all.
    registry.integrity = "sha256-" + base64.b64encode(hashlib.sha256(_tarball(root)).digest()).decode()
    with pytest.raises(SystemExit, match="another digest"):
        tool.compare(root, registry)


def test_a_listed_archive_the_registry_does_not_serve_is_refused(tmp_path: pathlib.Path) -> None:
    root = _tree(tmp_path)
    registry = _published(root)
    registry.serves[_WHEEL_URL] = None
    with pytest.raises(SystemExit, match=f"PyPI lists terp_spec-{_VERSION}-py3-none-any.whl and does not serve it"):
        tool.compare(root, registry)
    registry = _published(root)
    registry.serves[_TARBALL_URL] = None
    with pytest.raises(SystemExit, match=f"npm names .* for {_VERSION} and does not serve it"):
        tool.compare(root, registry)


def test_the_registries_are_asked_over_httpx_and_an_unhappy_answer_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[tuple[str, dict]] = []

    def get(url: str, **kwargs: object) -> httpx.Response:
        asked.append((url, kwargs))
        status = {"https://a.example/ok": 200, "https://a.example/gone": 404}.get(url, 500)
        return httpx.Response(status, content=b"body", request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", get)
    assert tool.fetch("https://a.example/ok", tool.PYPI_JSON) == b"body"
    assert asked[0] == (
        "https://a.example/ok",
        {"headers": {"Accept": tool.PYPI_JSON}, "timeout": 60.0, "follow_redirects": True},
    )
    assert tool.fetch("https://a.example/gone") is None
    with pytest.raises(httpx.HTTPStatusError):
        tool.fetch("https://a.example/unhappy")


def test_the_command_line_compares_the_directory_it_is_given(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _tree(tmp_path)
    monkeypatch.setattr(
        httpx, "get", lambda url, **_kw: httpx.Response(404, request=httpx.Request("GET", url))
    )
    monkeypatch.setattr(sys, "argv", ["check_spec_shipped.py", str(root)])
    with pytest.raises(SystemExit) as exited:
        runpy.run_path(str(_REPO_ROOT / "tools" / "check_spec_shipped.py"), run_name="__main__")
    assert exited.value.code == 0
    assert f"terp-spec {_VERSION} is on neither registry yet" in capsys.readouterr().out
