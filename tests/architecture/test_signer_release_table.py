"""The release's wheels checked against the index, and the signer's release table (ADR 0187, 0228).

``tools/signer_release_table.py`` checks that the index serves each framework wheel the signer
installs exactly as the release built it, then writes the SHA-256 of every ``terp-arch`` wheel from
the floor up to this release. Held here:
- what the table carries and leaves out, and that ``sign``'s own reader takes it;
- that a wheel the index does not serve yet, or a page it does not answer, is asked for again;
- that a wheel it serves under another hash is refused;
- that a page is asked for as the simple API's JSON, following no redirect.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import runpy
import sys
from typing import Any

import httpx
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "tools"))
import signer_context
import signer_release_table as table_tool

from terp.cli.release import _render

VERSION = signer_context._declared("packages/backend/arch", "version")
MAJOR, MINOR, _PATCH = (int(part) for part in VERSION.split("."))
NEWER = f"{MAJOR}.{MINOR + 1}.0"


def _file(name: str, digest: str, **extra: Any) -> dict[str, Any]:
    return {"filename": name, "hashes": {"sha256": digest}, **extra}


OLD = _file("terp_arch-0.34.0-py3-none-any.whl", "0" * 64)
FLOORED = _file("terp_arch-0.35.0-py3-none-any.whl", "1" * 64, yanked="a reason")
PREVIOUS = _file("terp_arch-0.36.0-py3-none-any.whl", "3" * 64)
LATER = _file(f"terp_arch-{NEWER}-py3-none-any.whl", "5" * 64)
SDISTS = [_file("terp_arch-0.36.0.tar.gz", "2" * 64), _file("terp_arch-0.40.0.tar.gz", "4" * 64)]
ODD = ["not a file", {"filename": 7}, _file("terp_arch_extra-0.36.0-py3-none-any.whl", "6" * 64)]


def _dist(tmp_path: pathlib.Path) -> pathlib.Path:
    """A release's dist/: each wheel the signer installs, at the tree's version."""
    dist = tmp_path / "dist"
    dist.mkdir()
    for package in signer_context.PACKAGES:
        name = signer_context._declared(package, "name").replace("-", "_")
        (dist / f"{name}-{VERSION}-py3-none-any.whl").write_bytes(f"{name} as this run built it".encode())
    return dist


class _Index:
    """The index's simple pages, one per project, each listing what the release built."""

    def __init__(self, dist: pathlib.Path, *, arch_extra: list[Any] | None = None) -> None:
        self.pages: dict[str, dict[str, Any]] = {}
        self.asked: list[str] = []
        for wheel in signer_context.released_wheels(dist):
            project = wheel.name.split("-")[0].replace("_", "-")
            files = [_file(wheel.name, hashlib.sha256(wheel.read_bytes()).hexdigest())]
            if project == "terp-arch":
                files = [OLD, FLOORED, PREVIOUS, *SDISTS, *(arch_extra or []), *files, LATER, *ODD]
            self.pages[table_tool.SIMPLE.format(project=project)] = {"files": files}

    def __call__(self, url: str) -> dict[str, Any]:
        self.asked.append(url)
        return self.pages[url]


def _no_wait(_seconds: float) -> None:
    pytest.fail("no wait was needed")


def test_the_table_carries_terp_arch_from_the_floor_up_to_this_release_and_sign_s_reader_takes_it(tmp_path: pathlib.Path) -> None:
    dist = _dist(tmp_path)
    index = _Index(dist)
    table = table_tool.release_table(dist, fetch=index, sleep=_no_wait)
    assert sorted(index.asked) == sorted(index.pages), "every wheel the signer installs is checked"
    arch = f"terp_arch-{VERSION}-py3-none-any.whl"
    built = hashlib.sha256((dist / arch).read_bytes()).hexdigest()
    assert table == {
        "terpArchReleases": 1,
        "releases": {
            "0.35.0": {"wheel": FLOORED["filename"], "sha256": "1" * 64},
            "0.36.0": {"wheel": PREVIOUS["filename"], "sha256": "3" * 64},
            VERSION: {"wheel": arch, "sha256": built},
        },
    }, "below the floor, above this release, sdists and other names stay out; a yanked release stays in"
    out = tmp_path / "table.json"
    table_tool.write_document(out, table)
    assert _render.table_entry(out, VERSION) == (arch, built)
    assert _render.table_entry(out, "0.35.0") == (FLOORED["filename"], "1" * 64)


def test_a_wheel_the_index_does_not_serve_yet_or_a_page_it_does_not_answer_is_asked_for_again(tmp_path: pathlib.Path) -> None:
    dist = _dist(tmp_path)
    index = _Index(dist)
    cli = table_tool.SIMPLE.format(project="terp-cli")
    answers: list[Any] = [table_tool.NotYet("the index answered 503"), {"files": []}, index.pages[cli]]

    def fetch(url: str) -> dict[str, Any]:
        if url != cli:
            return index(url)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    waits: list[float] = []
    assert VERSION in table_tool.release_table(dist, fetch=fetch, sleep=waits.append)["releases"]
    assert waits == [table_tool.PAUSE_SECONDS] * 2
    waits.clear()

    def never(url: str) -> dict[str, Any]:
        raise table_tool.NotYet("the index answered 503")

    with pytest.raises(SystemExit, match=r"does not serve terp_.*\.whl: the index answered 503. Re-run this job"):
        table_tool.release_table(dist, fetch=never, sleep=waits.append, attempts=3)
    assert waits == [table_tool.PAUSE_SECONDS] * 2, "no wait after the last answer"
    with pytest.raises(SystemExit, match="it does not list it yet"):
        table_tool.release_table(dist, fetch=lambda _url: {"files": []}, sleep=lambda _s: None, attempts=2)


@pytest.mark.parametrize("project", ["terp-arch", "terp-cli", "terp-cap-egress"])
def test_a_wheel_the_index_serves_under_another_hash_is_refused(tmp_path: pathlib.Path, project: str) -> None:
    dist = _dist(tmp_path)
    index = _Index(dist)
    page = index.pages[table_tool.SIMPLE.format(project=project)]
    page["files"] = [
        {**item, "hashes": {"sha256": "f" * 64}} if isinstance(item, dict) and str(item.get("filename")).endswith(f"-{VERSION}-py3-none-any.whl") else item
        for item in page["files"]
    ]
    with pytest.raises(SystemExit, match="serves another .* than this run built .* re-run only the failed jobs"):
        table_tool.release_table(dist, fetch=index, sleep=_no_wait)


def test_a_release_below_the_floor_a_wheel_that_is_no_release_and_a_listing_with_no_hash_are_refused(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = tmp_path / "terp_arch-0.34.0-py3-none-any.whl"
    old.write_bytes(b"")
    monkeypatch.setattr(table_tool, "released_wheels", lambda _dist: [old])
    with pytest.raises(SystemExit, match="below 0.35.0"):
        table_tool.release_table(tmp_path, fetch=lambda _url: pytest.fail("the index is never asked"))
    monkeypatch.undo()
    other = tmp_path / "terp_cli-0.47.0rc1-py3-none-any.whl"
    other.write_bytes(b"")
    with pytest.raises(SystemExit, match="is not a pure-Python release wheel"):
        table_tool.served(other, fetch=lambda _url: pytest.fail("the index is never asked"), sleep=_no_wait, attempts=1)
    dist = _dist(tmp_path)
    for hashes in ({}, {"sha256": "short"}, None):
        with pytest.raises(SystemExit, match=r"lists terp_.*\.whl with no SHA-256"):
            table_tool.release_table(
                dist, fetch=lambda _url, h=hashes: {"files": [{"filename": f"terp_core-{VERSION}-py3-none-any.whl", "hashes": h},
                                                              {"filename": f"terp_arch-{VERSION}-py3-none-any.whl", "hashes": h}]},
                sleep=_no_wait,
            )


class _Response:
    def __init__(self, status_code: int, body: bytes) -> None:
        self.status_code, self.body = status_code, body

    def json(self) -> Any:
        return json.loads(self.body)


@pytest.mark.parametrize(("answer", "refusal", "passes"), [
    (_Response(404, b"{}"), "the index answered 404", False),
    (_Response(200, b"<html>"), "with no JSON", False),
    (_Response(200, b'{"files": {}}'), "with no PEP 691 project page", False),
    (_Response(200, b"[]"), "with no PEP 691 project page", False),
    (_Response(503, b""), "the index answered 503", True),
    (_Response(429, b""), "the index answered 429", True),
    (httpx.ConnectError("refused"), "could not be reached (ConnectError)", True),
])
def test_a_page_is_the_simple_api_s_json_asked_for_with_no_redirect_and_a_passing_failure_is_asked_again(
    monkeypatch: pytest.MonkeyPatch, answer: Any, refusal: str, passes: bool
) -> None:
    asked: list[tuple[str, dict[str, Any]]] = []

    def get(url: str, **options: Any) -> _Response:
        asked.append((url, options))
        if len(asked) == 1:
            return _Response(200, b'{"files": []}')
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(table_tool.httpx, "get", get)
    url = table_tool.SIMPLE.format(project="terp-arch")
    assert table_tool.fetch_listing(url) == {"files": []}
    assert asked[0] == (url, {"headers": {"Accept": "application/vnd.pypi.simple.v1+json"}, "timeout": 60.0, "follow_redirects": False})
    with pytest.raises(table_tool.NotYet if passes else SystemExit, match=refusal.replace("(", r"\(").replace(")", r"\)")):
        table_tool.fetch_listing(url)


def test_the_command_line_writes_the_table(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    dist = _dist(tmp_path)
    monkeypatch.setattr(table_tool, "fetch_listing", _Index(dist))
    out = tmp_path / "table.json"
    assert table_tool.main(["--dist", str(dist), "--out", str(out)]) == 0
    assert "of 3 terp-arch releases" in capsys.readouterr().out
    assert json.loads(out.read_text(encoding="utf-8"))["releases"][VERSION]["wheel"] == f"terp_arch-{VERSION}-py3-none-any.whl"
    monkeypatch.setattr(sys, "argv", ["signer_release_table.py"])
    with pytest.raises(SystemExit) as exited:
        runpy.run_path(str(pathlib.Path(table_tool.__file__)), run_name="__main__")
    assert exited.value.code == 2, "argparse refuses a call with no dist"
