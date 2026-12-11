"""The executor's proxy variables: the reserved names and ``NO_PROXY``'s grammar hold together.

``docs/proxy-variables.md`` states which proxy names a release never sets and how every reader
reads ``NO_PROXY``; ``proxy-variables.fixtures.json`` holds the examples every reader's tests run.
This is the spec's half: the examples parse, and a small reference reader of the grammar, written
from the page's prose alone, accepts, refuses and matches each one as the page says. A reader
that disagrees with an example disagrees with the page. The examples are read where the packages
ship them, through ``spec_dir()``, so a reader outside this repository reads the same file.
"""

from __future__ import annotations

import ipaddress
import json
import pathlib
import re

import pytest
from terp_spec import spec_dir

_PAGE = (pathlib.Path(__file__).resolve().parents[1] / "docs" / "proxy-variables.md").read_text(
    encoding="utf-8"
)
_FIXTURES = "proxy-variables.fixtures.json"
_EXAMPLES = json.loads((spec_dir() / _FIXTURES).read_text(encoding="utf-8"))
_SCHEMA = json.loads((spec_dir() / "resolved-deployment.schema.json").read_text(encoding="utf-8"))

_LABEL = r"[a-z0-9_](?:[a-z0-9_-]*[a-z0-9_])?"
_NAME = re.compile(rf"{_LABEL}(?:\.{_LABEL})*")


def _entry(raw: str) -> tuple[str, object, int | None]:
    """``(kind, value, port)`` of one entry, as the page states the grammar; ValueError if refused."""
    entry = raw.strip(" \t").lower()
    if "%" in entry:  # an IPv6 zone names an interface of one machine, no destination
        raise ValueError(raw)
    if entry == "*":
        return "every", None, None
    host, port = entry, None
    with_port = re.fullmatch(r"(\[[^\]]*\]|[^:\[\]]*):([0-9]{1,5})", entry)
    if with_port is not None:
        host, port = with_port[1], int(with_port[2])
        if not 0 < port < 65536:
            raise ValueError(raw)
    if host.startswith("[") and host.endswith("]"):
        network = ipaddress.ip_network(host[1:-1], strict=False)  # ValueError: not an address
        if network.version != 6:
            raise ValueError(raw)
        return "network", network, port
    try:
        return "network", ipaddress.ip_network(host, strict=False), port
    except ValueError:
        pass
    name = host.removeprefix("*.").removeprefix(".").removesuffix(".")
    if not _NAME.fullmatch(name) or name.rsplit(".", 1)[-1].isdigit():
        raise ValueError(raw)
    return "name", name, port


def _matches(entry: str, host: str, port: int) -> bool:
    kind, value, only = _entry(entry)
    if kind == "every":
        return True
    if only is not None and only != port:
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if kind == "network":
        return address is not None and address in value  # type: ignore[operator]
    return address is None and (host == value or host.endswith(f".{value}"))


def test_the_examples_are_lists_of_their_own_kind() -> None:
    assert set(_EXAMPLES) == {"_comment", "accepted", "refused", "matches"}
    assert _EXAMPLES["accepted"] and _EXAMPLES["refused"] and _EXAMPLES["matches"]
    assert not set(_EXAMPLES["accepted"]) & set(_EXAMPLES["refused"])
    for case in _EXAMPLES["matches"]:
        entry, host, port, matched = case
        assert isinstance(entry, str) and isinstance(host, str), case
        assert isinstance(port, int) and isinstance(matched, bool), case


@pytest.mark.parametrize("entry", _EXAMPLES["accepted"])
def test_an_accepted_entry_reads(entry: str) -> None:
    _entry(entry)


@pytest.mark.parametrize("entry", _EXAMPLES["refused"])
def test_a_refused_entry_is_refused(entry: str) -> None:
    with pytest.raises(ValueError):
        _entry(entry)


@pytest.mark.parametrize(("entry", "host", "port", "matched"), _EXAMPLES["matches"])
def test_an_entry_matches_as_the_page_says(entry: str, host: str, port: int, matched: bool) -> None:
    assert _matches(entry, host, port) is matched


def test_the_page_names_the_reserved_names_the_schema_lists() -> None:
    reserved = {
        name for name in _SCHEMA["$defs"]["refusedEnvironmentNames"]["enum"] if "proxy" in name.lower()
    }
    assert len(reserved) == 8
    for name in reserved:
        assert f"`{name}`" in _PAGE.split("## `NO_PROXY`", 1)[0], name


def test_the_page_names_the_file_that_holds_the_examples() -> None:
    assert f"`{_FIXTURES}`" in _PAGE.split("### Examples", 1)[1]
