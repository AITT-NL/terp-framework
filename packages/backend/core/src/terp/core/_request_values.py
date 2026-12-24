"""What a request may carry, judged before a route sees it.

The innermost layer of the security stack: it is nearest the decode it guards, and inside the
size cap that bounds what it reads.
"""

from __future__ import annotations

import json
import math
from typing import NoReturn

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from terp.core._request_size import _send_json_error


class RequestValuesMiddleware:
    """Refuse a JSON request body carrying a number that does not decode to a finite float.

    There are two ways a body gets one. It can spell ``NaN``, ``Infinity`` or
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

    Nothing else about the body is judged here. Malformed JSON is FastAPI's to report, in the
    shape it already reports it; a body that is not declared as JSON is not read at all; and
    a request whose client went away mid-body is handed on as it arrived.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not _declares_json(scope):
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
        found = _non_finite_number(bytes(body)) if complete else None
        if found is not None:
            await _send_json_error(
                send,
                422,
                "non_finite_number",
                f"The request body contains {found}. "
                "Send a finite number, or null where there is no value.",
            )
            return
        await self.app(scope, _replay_receive(buffered, receive), send)


def _declares_json(scope: Scope) -> bool:
    """Whether the request declares a body FastAPI would decode as JSON.

    The same test FastAPI applies before it calls the decoder: an ``application`` media type
    whose subtype is ``json`` or ends in ``+json``. FastAPI's strict content-type default
    (which ``create_app`` keeps) decodes nothing else as JSON, so nothing else needs refusing.
    """
    for key, value in scope.get("headers", []):
        if key == b"content-type":
            media_type = value.decode("latin-1").split(";", 1)[0].strip().lower()
            main, _, subtype = media_type.partition("/")
            return main == "application" and (subtype == "json" or subtype.endswith("+json"))
    return False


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


def _non_finite_number(body: bytes) -> str | None:
    """What *body* carries that is not a finite number, or ``None``.

    ``parse_constant`` is the decoder's hook for exactly ``NaN``, ``Infinity`` and
    ``-Infinity``, and ``parse_float`` sees every other number that could overflow. A body
    that fails to parse for any other reason — malformed, undecodable, nested past the
    recursion limit — is not this middleware's to answer, so it reports nothing and
    FastAPI answers as it always has.
    """
    try:
        json.loads(body, parse_constant=_refuse_constant, parse_float=_refuse_overflow)
    except _NonFiniteNumber as refused:
        return str(refused)
    except (ValueError, RecursionError):
        return None
    return None


def _replay_receive(buffered: list[Message], receive: Receive) -> Receive:
    """A receive channel that replays *buffered* messages, then delegates."""
    pending = list(buffered)

    async def replay() -> Message:
        if pending:
            return pending.pop(0)
        return await receive()

    return replay


__all__ = ["RequestValuesMiddleware"]
