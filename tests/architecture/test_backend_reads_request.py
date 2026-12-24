"""One request of ``backend-reads``, handed to an app as a server hands it (ADR 0257)."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from tests.architecture.backend_reads_apps import part


def asked(app: Any) -> Any:
    return asyncio.run(part("backend_reads_request").ask(app, "GET", "/", token=None, seconds=5))


async def _start(send: Any) -> None:
    await send({"type": "http.response.start", "status": 200, "headers": []})


def test_an_answer_that_is_long_is_not_kept():
    async def app(_scope, _receive, send):
        await _start(send)
        for number in range(10):
            await send({"type": "http.response.body", "body": b"x" * 500_000, "more_body": number < 9})

    assert 0 < len(asked(app).body) < 2_000_000


def test_what_an_app_does_after_its_answer_has_the_whole_time():
    async def app(_scope, _receive, send):
        await _start(send)
        await send({"type": "http.response.body", "body": b"{}"})
        await asyncio.sleep(1.5)
        raise RuntimeError("the letter was not sent")

    assert isinstance(asked(app).unhandled, RuntimeError)


def test_an_answer_that_never_waits_does_not_hold_the_loop():
    stop = time.monotonic() + 20  # so that this test fails, and does not hang, where the loop is held

    async def app(_scope, _receive, send):
        await _start(send)
        while time.monotonic() < stop:
            await send({"type": "http.response.body", "body": b"x", "more_body": True})

    assert asked(app).status == 200
    assert time.monotonic() < stop


def test_an_app_hears_that_the_caller_left():
    heard = []

    async def app(_scope, receive, send):
        await receive()
        await _start(send)
        heard.append((await receive())["type"])

    asked(app)
    assert heard == ["http.disconnect"]


def test_an_answer_without_an_end_is_ended_soon_after_it_began():
    ended = []

    async def app(_scope, _receive, send):
        await _start(send)
        try:
            await asyncio.Event().wait()
        finally:
            ended.append("ended")

    async def one() -> list[str]:
        await part("backend_reads_request").ask(app, "GET", "/", token=None, seconds=60)
        return list(ended)

    started = time.monotonic()
    assert asyncio.run(one()) == ["ended"]
    assert time.monotonic() - started < 30
