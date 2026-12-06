"""The platform release refuses a contracts release neither registry carries yet.

``tools/check_spec_published.py`` exists because the contracts live in this
repository (ADR 0235): the framework reads them from the workspace, so nothing in
development needs the published release, while ``terp-cli`` depends on it at run
time and an app installs that. A platform release cut before ``spec-vX.Y.Z``
would publish distributions nobody can install.

Mostly refusals, because a gate that only answers the happy case proves nothing.
No network: the registries' answers are injected.
"""

from __future__ import annotations

import pathlib
import sys

import httpx
import pytest
import terp_spec

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

sys.path.insert(0, str(_REPO_ROOT / "tools"))

from check_spec_published import main, missing_registries, on_npm, on_pypi


def _answer(status: int, *, text: str = "", json: object | None = None):
    def get(url: str, **_kwargs: object) -> httpx.Response:
        request = httpx.Request("GET", url)
        if json is not None:
            return httpx.Response(status, json=json, request=request)
        return httpx.Response(status, text=text, request=request)

    return get


def test_a_release_on_both_registries_is_not_refused() -> None:
    assert missing_registries("1.2.3", pypi=lambda _v: True, npm=lambda _v: True) == []


def test_every_missing_registry_is_named_pypi_first() -> None:
    """Both halves are reported, so one run says everything that is missing."""
    assert missing_registries("1.2.3", pypi=lambda _v: False, npm=lambda _v: False) == [
        "PyPI",
        "npm",
    ]
    assert missing_registries("1.2.3", pypi=lambda _v: True, npm=lambda _v: False) == ["npm"]


def test_pypi_presence_is_the_wheel_of_that_version() -> None:
    """Another version's wheel on the index is not this version's."""
    index = '<a href="x">terp_spec-0.51.0-py3-none-any.whl</a>'
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "get", _answer(200, text=index))
        assert on_pypi("0.51.0") is True
        assert on_pypi("0.52.0") is False
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "get", _answer(404))
        assert on_pypi("0.51.0") is False


def test_npm_presence_is_that_version_s_document() -> None:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "get", _answer(200, json={"name": "@terpjs/spec", "version": "0.51.0"}))
        assert on_npm("0.51.0") is True
        assert on_npm("0.52.0") is False
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "get", _answer(404, text="Not Found"))
        assert on_npm("0.51.0") is False


@pytest.mark.parametrize("probe", [on_pypi, on_npm])
def test_a_registry_that_cannot_answer_refuses_rather_than_assuming_presence(probe) -> None:
    """Fail closed: a 500 or an unreachable registry is not evidence of a release."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "get", _answer(500))
        with pytest.raises(httpx.HTTPStatusError):
            probe("0.51.0")

    def unreachable(_url: str, **_kwargs: object) -> httpx.Response:
        raise httpx.ConnectError("no route to host")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "get", unreachable)
        with pytest.raises(httpx.ConnectError):
            probe("0.51.0")


def test_the_refusal_exits_nonzero_and_names_the_tag_to_push(
    capsys: pytest.CaptureFixture[str],
) -> None:
    version = terp_spec.spec_version()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "get", _answer(404))
        assert main() == 1
    stderr = capsys.readouterr().err
    assert f"terp-spec {version}" in stderr and "PyPI or npm" in stderr
    assert f"git push origin spec-v{version}" in stderr


def test_a_published_contracts_release_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    version = terp_spec.spec_version()

    def both(url: str, **_kwargs: object) -> httpx.Response:
        request = httpx.Request("GET", url)
        if "pypi.org" in url:
            return httpx.Response(200, text=f"terp_spec-{version}-py3-none-any.whl", request=request)
        return httpx.Response(200, json={"version": version}, request=request)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "get", both)
        assert main() == 0
    assert f"terp-spec {version} is on PyPI and npm" in capsys.readouterr().out
