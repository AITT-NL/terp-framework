"""The process that ``terp verify --only frontend-screens`` starts: it serves one app (ADR 0257).

It makes the app ready as :mod:`terp.cli.backend_reads_child` does, on a scratch database with one
administrator, and saves the same example rows. Then it serves the app itself on a free port of
this machine, for the screens to ask. An answer that failed over something that says nothing about
the app, such as a connection this process refuses, carries the reason in a header.

It ends when its standard input closes, so it never outlives the check that started it.
"""

from __future__ import annotations

import asyncio
import contextvars
import math
import os
import pathlib
import sys
import urllib.parse
from collections.abc import Callable, MutableMapping
from typing import Any

from terp.cli.backend_reads_child import Report, Round, started
from terp.cli.backend_reads_errors import excuse
from terp.cli.backend_reads_request import caller, witnessed

#: The header that holds the reason. ``servedApi.ts`` of react-core reads it, and the next one.
EXCUSE = b"x-terp-excuse"

#: The header where no operation has this address, or none with this method. Any other 404 can be right.
NO_OPERATION = b"x-terp-no-operation"

#: The host the app is asked by, as ``backend-reads`` asks it. Nothing is served there.
_HOST = b"localhost"


def _here(pair: tuple[bytes, bytes]) -> tuple[bytes, bytes]:
    """The header *pair*, with an address of the app itself as one on the port that serves it."""
    name, value = pair
    own = name.lower() == b"location" and value.startswith(b"http://" + _HOST + b"/")
    return (name, value.removeprefix(b"http://" + _HOST)) if own else pair


class Witnessed:
    """The app, asked as ``backend-reads`` asks it, and with what is known of a failed answer."""

    def __init__(self, app: Any, root: pathlib.Path) -> None:
        self._app, self._root, self._turn = app, root, 0

    async def __call__(self, scope: MutableMapping[str, Any], receive: Any, send: Any) -> None:
        self._turn += 1
        headers = [(b"host", _HOST), *(pair for pair in scope["headers"] if pair[0] != b"host")]
        failed: list[dict[str, Any]] = []

        async def keep_a_failure(message: dict[str, Any]) -> None:
            """Hold back an answer that refuses: why it does is known when the app is done."""
            if "headers" in message:
                message = {**message, "headers": [_here(pair) for pair in message["headers"]]}
            if failed or message.get("status", 0) >= 400:
                failed.append(message)
            else:
                await send(message)

        with witnessed() as answer:
            try:
                await self._app({**scope, "headers": headers, "client": caller(self._turn)}, receive, keep_a_failure)
            except Exception as error:  # the app has answered it, and raises it again for its server
                answer.unhandled = error
        reason = excuse(answer.unhandled or answer.refusal, answer.hosts, self._root) if failed else ""
        if reason:
            failed[0]["headers"] = [*failed[0]["headers"], (EXCUSE, urllib.parse.quote(reason).encode())]
        elif failed and failed[0]["status"] in (404, 405) and not self._has(scope):
            failed[0]["headers"] = [*failed[0]["headers"], (NO_OPERATION, b"1")]
        for message in failed:
            await send(message)

    def _has(self, scope: MutableMapping[str, Any]) -> bool:
        from starlette.routing import Match

        return any(route.matches(scope)[0] is Match.FULL for route in self._app.routes)


def _keep_context(loop: asyncio.AbstractEventLoop) -> None:
    """Let a thread of the loop know its request, as when it looks up a host.

    Several requests are answered at once here. What such a thread calls would else be held against
    each of them, and a failure of the app beside it would be excused.
    """
    run = loop.run_in_executor

    def run_in_executor(executor: Any, call: Callable[..., Any], *args: Any) -> asyncio.Future[Any]:
        if executor is None:  # one of the app's own may be a process, which takes no context
            return run(None, contextvars.copy_context().run, call, *args)
        return run(executor, call, *args)

    loop.run_in_executor = run_in_executor


async def _serve(opening: Round, report: Report) -> None:
    """Serve the app until the check closes this process's standard input."""
    try:
        import uvicorn
    except ImportError:
        return report.write(stopped={
            "step": "the app could not be served", "excused": "", "line": "",
            "error": 'uvicorn is not installed, and the image runs the app with it: uv add "uvicorn[standard]"',
        })

    class Server(uvicorn.Server):
        async def startup(self, sockets: Any = None) -> None:
            """Listen, and say where: on a port that was free."""
            await super().startup(sockets)
            port = self.servers[0].sockets[0].getsockname()[1]
            report.write(port=port, token=opening.admin.token, saved=list(opening.saved.items()))

    server = Server(uvicorn.Config(
        Witnessed(opening.app, opening.root), host="127.0.0.1", port=0, log_config=None, access_log=False,
        lifespan="off", ws="none", timeout_graceful_shutdown=1,
    ))
    loop = asyncio.get_running_loop()
    _keep_context(loop)

    async def end_with_the_check() -> None:
        await loop.run_in_executor(None, os.read, 0, 1)  # nothing is written there: it returns when that closes
        server.should_exit = True

    report.end_after(math.inf)
    await asyncio.gather(server.serve(), end_with_the_check())


def main(argv: list[str] | None = None) -> None:
    """``REPORT ANSWER LIMIT``: make the app ready, save its example rows, and serve it."""
    loop, report, opening = started(argv or sys.argv[1:])
    if opening is not None:
        loop.run_until_complete(opening.save_rows())
        loop.run_until_complete(_serve(opening, report))
    report.finish()


__all__ = ["EXCUSE", "NO_OPERATION", "Witnessed", "main"]
