"""What a request may carry, judged before a route sees it (ADR 0152, ADR 0265).

The innermost layer of the security stack: it is nearest the decode it guards, and inside the
size cap that bounds what it reads.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Collection, Iterable
from typing import Final, NoReturn
from urllib.parse import parse_qsl

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from terp.core._request_size import _is_under, _send_json_error
from terp.core._storable_values import is_storable, unstorable_text

_FORM: Final = "application/x-www-form-urlencoded"
#: A JSON escape for the zero character, or for one half of a pair. Two halves are a character,
#: and the walk tells them apart.
_ESCAPED: Final = re.compile(rb"\\u(?:0000|[dD][89a-fA-F])")
#: The place is made of the caller's own names, and one can be as long as the body.
_PLACE_MAX: Final = 200


class RequestValuesMiddleware:
    """Refuse what no route can use: a number that is not finite, a text that cannot be stored.

    **A number.** There are two ways a body gets one. It can spell ``NaN``, ``Infinity`` or
    ``-Infinity``, which JSON does not have (RFC 8259 §6) and Python's decoder accepts
    anyway. Or it can write a legal JSON number too large for a double — ``1e400`` — which
    the decoder reads as infinity without a constant ever appearing. Either way everything
    above the decoder takes the value: FastAPI hands the float to pydantic, a plain
    ``float`` field takes it, and a ``dict[str, Any]`` field carries it into the service
    untouched. Three things then go wrong:

    - A value that got in defeats the comparisons business logic is written with. Under
      IEEE 754 ``NaN > limit`` and ``NaN <= limit`` are both false, so a check that refuses
      "too large" waves it through.
    - The first place the value is encoded again, the response, refuses it — so a request
      the API accepted is answered with a 500.
    - A field that *does* reject it quotes the value back in the validation error, and
      FastAPI's renderer cannot encode that either: a 500 again, where the client was owed
      a 422 saying what was wrong.

    One refusal at the boundary closes all three for every field type, because it happens
    before anything is decoded for the route. The body is parsed strictly, and one that
    carries a non-finite number in either form is answered with a typed 422 saying which.
    The overflow is caught where the decoder turns each literal into a float, so no literal
    can reach a field without passing the check. The hook costs a Python call per fractional
    literal; decoding on the C path and then re-encoding with ``allow_nan=False`` to find an
    infinity was measured as the alternative and costs more. That is one parse per JSON body more than
    FastAPI's own; the size limiter outside this middleware already bounds the body, and the
    parse needs no prefilter to get wrong — a byte scan for ``NaN`` misses a UTF-16 body,
    which the decoder accepts all the same.

    **A text no database here can keep** is refused as well (ADR 0265), wherever it stands: in a
    JSON body, a URL-encoded form, the query or the path. The body has been parsed by then, so a
    look at its bytes is enough to know that there is none, and only a body that may hold one is
    walked to find the place. A multipart form is not read here: it can be a large upload, which
    comes after the guard. Its texts are judged where the row is written. So are those of a
    URL-encoded form for a mount in *after_guard*: its routes read the body themselves, after the
    guard, and a client can give that type to a file it sends as it is.

    Nothing else about the request is judged here. Malformed JSON is FastAPI's to report, in the
    shape it already reports it; a body that is declared as something else is not read at all;
    and a request whose client went away mid-body is handed on as it arrived.
    """

    def __init__(self, app: ASGIApp, *, after_guard: Collection[str] = ()) -> None:
        self.app = app
        self._after_guard = tuple(after_guard)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if (place := _place_in_target(scope)) is not None:
            await _refuse_text(send, place)
            return
        media_type = _media_type(scope)
        if media_type == _FORM and not _is_under(scope.get("path", ""), self._after_guard):
            place_in = _place_in_form
        elif _is_json(media_type):
            place_in = _place_in_json
        else:
            await self.app(scope, receive, send)
            return
        buffered: list[Message] = []
        body = bytearray()
        complete = False
        while not complete:
            message = await receive()
            buffered.append(message)
            if message["type"] != "http.request":
                break
            body.extend(message.get("body", b"") or b"")
            complete = not message.get("more_body", False)
        try:
            place = place_in(bytes(body)) if complete else None
        except _NonFiniteNumber as found:
            await _send_json_error(
                send,
                422,
                "non_finite_number",
                f"The request body contains {found}. "
                "Send a finite number, or null where there is no value.",
            )
            return
        if place is not None:
            await _refuse_text(send, place)
            return
        await self.app(scope, _replay_receive(buffered, receive), send)


async def _refuse_text(send: Send, place: str) -> None:
    refusal = unstorable_text(place)
    await _send_json_error(
        send, 422, "value_not_storable", refusal.message, details=refusal.details
    )


def _media_type(scope: Scope) -> str:
    """The media type the request declares for its body, without its parameters."""
    for key, value in scope.get("headers", []):
        if key == b"content-type":
            return value.decode("latin-1").split(";", 1)[0].strip().lower()
    return ""


def _is_json(media_type: str) -> bool:
    """Whether FastAPI would decode a body of this type as JSON.

    The same test FastAPI applies before it calls the decoder: an ``application`` media type
    whose subtype is ``json`` or ends in ``+json``. FastAPI's strict content-type default
    (which ``create_app`` keeps) decodes nothing else as JSON, so nothing else needs refusing.
    """
    main, _, subtype = media_type.partition("/")
    return main == "application" and (subtype == "json" or subtype.endswith("+json"))


class _NonFiniteNumber(Exception):
    """Raised from the strict parse at the first number that is not finite.

    Its message is the phrase the refusal's detail completes "The request body contains"
    with, so each of the two hooks says in its own words what it found.
    """


#: How much of an overflowing literal the refusal quotes back. The body cap bounds a
#: literal only at the size of the whole body, and a detail that echoes a megabyte of
#: digits helps nobody — the leading characters are what identify the value.
_QUOTED_LITERAL_MAX = 24


def _refuse_constant(constant: str) -> NoReturn:
    raise _NonFiniteNumber(f"{constant}, which is not a JSON number")


def _refuse_overflow(literal: str) -> float:
    """Decode *literal* as the decoder would, refusing one too large for a double.

    ``parse_float`` receives every number with a fraction or an exponent, as its source
    text, and nothing else can overflow: an integer literal decodes to an exact ``int``,
    which pydantic refuses for a ``float`` field rather than rounding it to infinity. So a
    number the decoder would have turned into ``inf`` or ``-inf`` passes through here or
    nowhere.
    """
    value = float(literal)
    if math.isinf(value):
        shown = (
            literal
            if len(literal) <= _QUOTED_LITERAL_MAX
            else f"{literal[:_QUOTED_LITERAL_MAX]}…"
        )
        raise _NonFiniteNumber(f"{shown}, a number too large to represent")
    return value


def _place_in_json(body: bytes) -> str | None:
    """Where the JSON in *body* holds a text that cannot be stored, or ``None``.

    It raises at the first number that is not finite. ``parse_constant`` is the decoder's hook
    for exactly ``NaN``, ``Infinity`` and ``-Infinity``, and ``parse_float`` sees every other
    number that could overflow. A body that fails to parse for any other reason — malformed,
    undecodable, nested past the recursion limit — is not this middleware's to answer, so it
    reports nothing and FastAPI answers as it always has.
    """
    try:
        document = json.loads(body, parse_constant=_refuse_constant, parse_float=_refuse_overflow)
    except (ValueError, RecursionError):
        return None
    return _place_in(document) if _may_hold_one(body) else None


def _may_hold_one(body: bytes) -> bool:
    """Whether the bytes of a JSON body leave room for a text that cannot be stored.

    It is written as an escape or, for half a pair, as bytes that are no UTF-8. A body in UTF-16
    or UTF-32 is no UTF-8 either, or has zero bytes, and its escapes are spread over them.
    """
    if b"\x00" in body or _ESCAPED.search(body) is not None:
        return True
    try:
        body.decode()
    except UnicodeDecodeError:
        return True
    return False


def _place_in(document: object) -> str | None:
    """The place of the first text in *document* that cannot be stored, or ``None``.

    A name that cannot be stored has no place to show, so its parent is named.
    """
    if isinstance(document, str):
        return None if is_storable(document) else ""
    waiting = [("", document)]
    # The list grows while it is read, so the depth of the body costs no recursion.
    for place, value in waiting:
        for key, inner in _entries(value):
            if isinstance(key, str) and not is_storable(key):
                return place
            if isinstance(inner, dict | list):
                waiting.append((_below(place, key), inner))
            elif isinstance(inner, str) and not is_storable(inner):
                return _below(place, key)
    return None


def _entries(value: object) -> Iterable[tuple[object, object]]:
    if isinstance(value, dict):
        return value.items()
    return enumerate(value) if isinstance(value, list) else ()


def _below(place: str, key: object) -> str:
    # Cut at every step: a long name stands in the place of all that is below it.
    return (f"{place}.{key}" if place else str(key))[:_PLACE_MAX]


def _place_in_form(body: bytes) -> str | None:
    """The same for a form. It writes a zero character as ``%00``, so a body with a zero byte is
    a file that a client gave this type, for a route that reads its bytes."""
    return None if b"\x00" in body else _place_in_pairs(body)


def _place_in_pairs(encoded: bytes) -> str | None:
    """The name in URL-encoded *encoded* whose text cannot be stored, or ``None``.

    Only the zero character arrives this way: the decoder replaces what is no UTF-8.
    """
    if b"%00" not in encoded and b"\x00" not in encoded:
        return None
    pairs = parse_qsl(encoded.decode("latin-1"), keep_blank_values=True)
    places = (
        name[:_PLACE_MAX] if is_storable(name) else ""
        for name, value in pairs
        if not (is_storable(name) and is_storable(value))
    )
    return next(places, None)


def _place_in_target(scope: Scope) -> str | None:
    """The same for the path, which has no names, and for the query."""
    if "\x00" in scope.get("path", ""):
        return ""
    return _place_in_pairs(scope.get("query_string", b""))


def _replay_receive(buffered: list[Message], receive: Receive) -> Receive:
    """A receive channel that replays *buffered* messages, then delegates."""
    pending = list(buffered)

    async def replay() -> Message:
        if pending:
            return pending.pop(0)
        return await receive()

    return replay


__all__ = ["RequestValuesMiddleware"]
