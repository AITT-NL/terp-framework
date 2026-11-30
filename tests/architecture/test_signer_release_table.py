"""The signer image's release table, as the release pipeline writes it (ADR 0187, ADR 0228).

``tools/signer_release_table.py`` reads the index's own listing of ``terp-arch`` and writes the
SHA-256 of every wheel from the floor up. This release's wheel is checked against the one the
run built. Held here: what the table carries and leaves out, that ``sign``'s own reader takes it,
that a release the index does not list yet is waited for and one it lists under another hash is
refused, and that the listing is asked for as the simple API's JSON, following no redirect.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import runpy
import sys
from typing import Any

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "tools"))
import signer_release_table as table_tool

from terp.cli.release import _render

OLD = {"filename": "terp_arch-0.34.0-py3-none-any.whl", "hashes": {"sha256": "0" * 64}}
FLOORED = {"filename": "terp_arch-0.35.0-py3-none-any.whl", "hashes": {"sha256": "1" * 64}, "yanked": "a reason"}
SDIST = {"filename": "terp_arch-0.46.0.tar.gz", "hashes": {"sha256": "2" * 64}}
SDIST_ONLY = {"filename": "terp_arch-0.40.0.tar.gz", "hashes": {"sha256": "4" * 64}}
PREVIOUS = {"filename": "terp_arch-0.46.0-py3-none-any.whl", "hashes": {"sha256": "3" * 64}}


def _wheel(tmp_path: pathlib.Path, body: bytes = b"the wheel this run built") -> tuple[pathlib.Path, dict[str, Any]]:
    wheel = tmp_path / "terp_arch-0.47.0-py3-none-any.whl"
    wheel.write_bytes(body)
    return wheel, {"filename": wheel.name, "hashes": {"sha256": hashlib.sha256(body).hexdigest()}}


def test_the_table_carries_every_wheel_from_the_floor_up_and_sign_s_own_reader_takes_it(tmp_path: pathlib.Path) -> None:
    wheel, listed = _wheel(tmp_path)
    asked: list[str] = []

    def fetch(url: str) -> dict[str, Any]:
        asked.append(url)
        return {"files": [OLD, FLOORED, PREVIOUS, SDIST, SDIST_ONLY, listed, "not a file", {"filename": 7}]}

    table = table_tool.release_table(wheel, fetch=fetch, sleep=lambda _s: pytest.fail("no wait was needed"))
    assert asked == ["https://pypi.org/simple/terp-arch/"]
    assert table == {
        "terpArchReleases": 1,
        "releases": {
            "0.35.0": {"wheel": FLOORED["filename"], "sha256": "1" * 64},
            "0.46.0": {"wheel": PREVIOUS["filename"], "sha256": "3" * 64},
            "0.47.0": {"wheel": wheel.name, "sha256": listed["hashes"]["sha256"]},
        },
    }, "below the floor, an sdist and what is no wheel stay out; a yanked release stays in"
    out = tmp_path / "table.json"
    table_tool.write_document(out, table)
    assert _render.table_entry(out, "0.47.0") == (wheel.name, listed["hashes"]["sha256"])
    assert _render.table_entry(out, "0.35.0") == (FLOORED["filename"], "1" * 64)


def test_a_release_the_index_does_not_list_yet_is_asked_for_again_then_refused(tmp_path: pathlib.Path) -> None:
    wheel, listed = _wheel(tmp_path)
    answers = [{"files": [PREVIOUS]}, {"files": [PREVIOUS]}, {"files": [PREVIOUS, listed]}]
    waits: list[float] = []
    table = table_tool.release_table(wheel, fetch=lambda _url: answers.pop(0), sleep=waits.append)
    assert "0.47.0" in table["releases"] and waits == [table_tool.PAUSE_SECONDS] * 2
    waits.clear()
    with pytest.raises(SystemExit, match="does not list terp-arch 0.47.0 yet: re-run this job"):
        table_tool.release_table(wheel, fetch=lambda _url: {"files": [PREVIOUS]}, sleep=waits.append, attempts=3)
    assert waits == [table_tool.PAUSE_SECONDS] * 2, "no wait after the last answer"


def test_a_release_the_index_lists_under_another_hash_is_refused(tmp_path: pathlib.Path) -> None:
    wheel, listed = _wheel(tmp_path)
    other = {**listed, "hashes": {"sha256": "f" * 64}}
    with pytest.raises(SystemExit, match="lists another terp_arch-0.47.0-py3-none-any.whl than this release built"):
        table_tool.release_table(wheel, fetch=lambda _url: {"files": [other]})


def test_a_wheel_that_is_no_terp_arch_release_from_the_floor_up_and_a_listing_with_no_hash_are_refused(tmp_path: pathlib.Path) -> None:
    other = tmp_path / "terp_cli-0.47.0-py3-none-any.whl"
    other.write_bytes(b"")
    with pytest.raises(SystemExit, match="is not a terp-arch release wheel"):
        table_tool.release_table(other, fetch=lambda _url: pytest.fail("the index is never asked"))
    old = tmp_path / "terp_arch-0.34.0-py3-none-any.whl"
    old.write_bytes(b"")
    with pytest.raises(SystemExit, match="below 0.35.0"):
        table_tool.release_table(old, fetch=lambda _url: pytest.fail("the index is never asked"))
    wheel, _listed = _wheel(tmp_path)
    for hashes in ({}, {"sha256": "short"}, None):
        with pytest.raises(SystemExit, match="lists terp_arch-0.47.0-py3-none-any.whl with no SHA-256"):
            table_tool.release_table(wheel, fetch=lambda _url, h=hashes: {"files": [{"filename": wheel.name, "hashes": h}]})


class _Response:
    def __init__(self, status_code: int, body: bytes) -> None:
        self.status_code, self.body = status_code, body

    def json(self) -> Any:
        return json.loads(self.body)


@pytest.mark.parametrize(("status", "body", "refusal"), [
    (404, b"{}", "the index answered 404"),
    (200, b"<html>", "with no JSON"),
    (200, b'{"files": {}}', "with no PEP 691 project page"),
    (200, b"[]", "with no PEP 691 project page"),
])
def test_the_listing_is_the_simple_api_s_json_asked_for_with_no_redirect(
    monkeypatch: pytest.MonkeyPatch, status: int, body: bytes, refusal: str
) -> None:
    asked: list[tuple[str, dict[str, Any]]] = []

    def get(url: str, **options: Any) -> _Response:
        asked.append((url, options))
        return _Response(200, b'{"files": []}') if not asked[1:] else _Response(status, body)

    monkeypatch.setattr(table_tool.httpx, "get", get)
    assert table_tool.fetch_listing(table_tool.INDEX) == {"files": []}
    url, options = asked[0]
    assert url == table_tool.INDEX
    assert options["headers"] == {"Accept": "application/vnd.pypi.simple.v1+json"}
    assert options["follow_redirects"] is False
    with pytest.raises(SystemExit, match=refusal):
        table_tool.fetch_listing(table_tool.INDEX)


def test_the_command_line_writes_the_table(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    wheel, listed = _wheel(tmp_path)
    monkeypatch.setattr(table_tool, "fetch_listing", lambda _url: {"files": [PREVIOUS, listed]})
    out = tmp_path / "table.json"
    assert table_tool.main(["--wheel", str(wheel), "--out", str(out)]) == 0
    assert "of 2 terp-arch releases" in capsys.readouterr().out
    assert json.loads(out.read_text(encoding="utf-8"))["releases"]["0.47.0"]["wheel"] == wheel.name
    monkeypatch.setattr(sys, "argv", ["signer_release_table.py"])
    with pytest.raises(SystemExit) as exited:
        runpy.run_path(str(pathlib.Path(table_tool.__file__)), run_name="__main__")
    assert exited.value.code == 2, "argparse refuses a call with no wheel"
