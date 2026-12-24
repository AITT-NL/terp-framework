"""A text that no database here can keep is refused where the request comes in (ADR 0265).

A text copied from another program can hold a character that nobody sees and that cannot be
stored: a zero character, or half of the pair that writes an emoji. The answer names the place
it stands in, whichever way the request brought it: a JSON body, the query, the path or a form.
What only looks like such a character is an ordinary text and goes through.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import APIRouter, Form
from fastapi.testclient import TestClient
from pydantic import Field

from terp.core import BaseSchema, ControlPlane, ModuleSpec, Policy, create_app, route_policy
from terp.core import _request_values
from terp.core._request_values import RequestValuesMiddleware

from .test_structured_logs import captured

_URL = "/api/v1/letters"
_JSON = {"content-type": "application/json"}
_FORM = {"content-type": "application/x-www-form-urlencoded"}
_SENTENCE = "This text holds a character that cannot be stored. Remove it, or type the text again."
_open = route_policy(Policy.public_write(reason="a fixture that probes these routes without a token"))


class Letter(BaseSchema):
    title: str = Field(max_length=80)
    count: int = 0
    data: Any = None


@pytest.fixture
def client() -> Iterator[TestClient]:
    router = APIRouter()

    @router.post("/")
    @_open
    def write(body: Letter) -> dict[str, Any]:
        return {"title": body.title, "data": body.data}

    @router.get("/")
    @_open
    def search(q: str = "") -> dict[str, str]:
        return {"title": q}

    @router.get("/named/{name}")
    @_open
    def named(name: str) -> dict[str, str]:
        return {"title": name}

    @router.post("/form")
    @_open
    def form(title: str = Form(max_length=80)) -> dict[str, str]:
        return {"title": title}

    app = create_app(
        [ModuleSpec(name="letters", router=router, policy=Policy.public_write(reason="probe"))],
        control_plane=ControlPlane(),
    )
    yield TestClient(app, raise_server_exceptions=False)


def _place(response: Any) -> str | None:
    """The place a refusal names, or ``None`` when *response* is anything else."""
    if response.status_code != 422:
        return None
    body = response.json()
    if body.get("code") != "value_not_storable":
        return None
    ((only),) = body["details"]
    assert only["code"] == "value_not_storable"
    assert only["msg"] == _SENTENCE
    assert body["detail"] == (f"{only['loc']}: {_SENTENCE}" if only["loc"] else _SENTENCE)
    assert body["request_id"]
    return only["loc"]


# --------------------------------------------------------------------------- #
# what is refused, and the place that is named
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("body", "place"),
    [
        (rb'{"title": "a\u0000b"}', "title"),
        (rb'{"title": "a\ud83d"}', "title"),
        (rb'{"title": "a\uDE00"}', "title"),
        (b'{"title": "a\xed\xa0\x80"}', "title"),
        (rb'{"title": "a\ud83d", "count": "x"}', "title"),
        (rb'{"title": "a", "data": {"rows": [{"note": "\u0000"}]}}', "data.rows.0.note"),
        (rb'{"title": "a", "data": {"rows": [1, null, "b", ["\u0000"]]}}', "data.rows.3.0"),
        (rb'{"title": "a", "data": {"\u0000": 1}}', "data"),
        (rb'{"\ud83d": "a"}', ""),
        (rb'"\u0000"', ""),
        (rb'["\u0000"]', "0"),
        ('{"title": "a\\u0000b"}'.encode("utf-16-le"), "title"),
        ('{"title": "a\\ud83d"}'.encode("utf-16"), "title"),
        ('{"title": "a\\u0000b"}'.encode("utf-32"), "title"),
    ],
)
def test_a_json_body_is_refused_at_the_place(client: TestClient, body: bytes, place: str) -> None:
    assert _place(client.post(f"{_URL}/", content=body, headers=_JSON)) == place


@pytest.mark.parametrize(
    ("path", "place"),
    [("/?q=a%00b", "q"), ("/?page=1&q=%00", "q"), ("/?%00=a", ""), ("/named/a%00b", "")],
)
def test_the_query_and_the_path_are_refused_as_well(
    client: TestClient, path: str, place: str
) -> None:
    """A path has no names, so the answer is about the request as a whole."""
    assert _place(client.get(f"{_URL}{path}")) == place


def test_a_form_is_refused_at_its_field(client: TestClient) -> None:
    headers = {"content-type": "Application/X-WWW-Form-Urlencoded; charset=utf-8"}
    body = b"count=1&title=a%00b"
    assert _place(client.post(f"{_URL}/form", content=body, headers=headers)) == "title"


def test_the_place_is_cut_where_it_gets_long(client: TestClient) -> None:
    """It is made of the caller's own keys, and one of those can be as long as the body."""
    body = {"title": "a", "data": {"k" * 5000: {"below": ["\x00"]}}}
    place = _place(client.post(f"{_URL}/", json=body))
    assert place == ("data." + "k" * 200)[:200]


def test_a_place_far_down_is_found(client: TestClient) -> None:
    depth = 400
    body = b'{"title": "a", "data": ' + b"[" * depth + rb'"\u0000"' + b"]" * depth + b"}"
    place = _place(client.post(f"{_URL}/", content=body, headers=_JSON))
    assert place == ("data" + ".0" * depth)[:200]


def test_a_refusal_neither_logs_nor_repeats_the_value(client: TestClient) -> None:
    with captured() as lines:
        refused = client.post(f"{_URL}/", content=rb'{"title": "of-the-caller\u0000"}', headers=_JSON)
    assert _place(refused) == "title"
    assert "of-the-caller" not in refused.text
    assert "of-the-caller" not in json.dumps(lines)


# --------------------------------------------------------------------------- #
# what goes through
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("body", "title"),
    [
        (rb'{"title": "\ud83d\ude00"}', "\N{GRINNING FACE}"),
        (rb'{"title": "\\u0000 and \\ud83d"}', r"\u0000 and \ud83d"),
        ('{"title": "\N{GRINNING FACE} \u00e9"}'.encode(), "\N{GRINNING FACE} \u00e9"),
        ('{"title": "caf\u00e9"}'.encode("utf-16"), "caf\u00e9"),
        (rb'{"title": "tab\tend\u0001"}', "tab\tend\x01"),
    ],
)
def test_an_ordinary_text_is_kept(client: TestClient, body: bytes, title: str) -> None:
    answer = client.post(f"{_URL}/", content=body, headers=_JSON)
    assert (answer.status_code, answer.json().get("title")) == (200, title)


def test_a_zero_that_is_only_written_out_is_kept(client: TestClient) -> None:
    assert client.get(f"{_URL}/?q=a%2500b").json() == {"title": "a%00b"}
    answer = client.post(f"{_URL}/form", content=b"title=%C3%A9%2500", headers=_FORM)
    assert answer.json() == {"title": "\u00e9%00"}


def test_a_clean_body_is_not_walked(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    walked = []
    monkeypatch.setattr(_request_values, "_place_in", walked.append, raising=False)
    clean = {"title": "caf\u00e9 \\u00e9", "data": {"rows": ["a"] * 100}}
    assert client.post(f"{_URL}/", json=clean).status_code == 200
    assert walked == []
    client.post(f"{_URL}/", content=rb'{"title": "a\u0000"}', headers=_JSON)
    assert walked == [{"title": "a\x00"}]


# --------------------------------------------------------------------------- #
# the layer on its own
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("headers", "body"), [(_JSON, rb'{"title": "\u0000", '), (_FORM, b"title=%00&co")]
)
def test_a_client_that_leaves_halfway_is_handed_on_unjudged(
    headers: dict[str, str], body: bytes
) -> None:
    received, sent = [], []
    messages = iter(
        [{"type": "http.request", "body": body, "more_body": True}, {"type": "http.disconnect"}]
    )

    async def inner(scope: Any, receive: Any, send: Any) -> None:
        received.extend([await receive(), await receive()])

    async def receive() -> dict[str, Any]:
        return next(messages)

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "path": "/",
        "query_string": b"",
        "headers": [(name.encode(), value.encode()) for name, value in headers.items()],
    }
    asyncio.run(RequestValuesMiddleware(inner)(scope, receive, send))
    assert sent == []
    assert [message["type"] for message in received] == ["http.request", "http.disconnect"]


def test_a_zero_byte_in_the_query_is_refused_too() -> None:
    """A server refuses one in a URL itself. The layer does not count on that."""
    sent = []

    async def inner(scope: Any, receive: Any, send: Any) -> None:
        sent.append("the route ran")

    async def send(message: dict[str, Any]) -> None:
        sent.append(message.get("status"))

    scope = {"type": "http", "path": "/", "query_string": b"q=a\x00", "headers": []}
    asyncio.run(RequestValuesMiddleware(inner)(scope, inner, send))
    assert sent == [422, None]


def test_a_form_is_read_again_by_the_route_as_it_was_sent() -> None:
    """In the parts it came in, and nothing is asked of the server before the route asks."""
    parts = [
        {"type": "http.request", "body": b"title=a", "more_body": True},
        {"type": "http.request", "body": b"&count=1", "more_body": False},
    ]
    waiting, received = list(parts), []

    async def inner(scope: Any, receive: Any, send: Any) -> None:
        received.extend([await receive(), await receive()])

    async def receive() -> dict[str, Any]:
        return waiting.pop(0)

    async def send(message: dict[str, Any]) -> None:
        raise AssertionError("nothing to refuse")

    scope = {
        "type": "http",
        "path": "/",
        "query_string": b"",
        "headers": [(b"content-type", b"application/x-www-form-urlencoded")],
    }
    asyncio.run(RequestValuesMiddleware(inner)(scope, receive, send))
    assert received == parts
