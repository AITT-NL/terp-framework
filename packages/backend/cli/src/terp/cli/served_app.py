"""The process that ``terp verify --only frontend-screens`` starts: it serves one app (ADR 0257).

It makes the app ready as :mod:`terp.cli.backend_reads_child` does, on a scratch database with one
administrator, and saves the same example rows. Then it serves the app itself on a free port of
this machine, for the screens to ask. An answer that failed over something that says nothing about
the app, such as a connection this process refuses, carries the reason in a header.

A second person has the lowest role of the app and no permission, for the round that presses its
buttons (ADR 0272). The app tells the two apart by their token, and a refusal by the guard of a
module carries what the guard asked for in a header.

It ends when its standard input closes, also where the check that started it was killed: as soon as
the app is composed and its event loop is free. Where the app's own code never lets go of that, the
clock of this process ends it, a few seconds after the time of the check.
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

from terp.cli.backend_reads_child import Report, Round, sign_in, started
from terp.cli.backend_reads_errors import described, excuse
from terp.cli.backend_reads_request import caller, witnessed
from terp.core._request_log import ACCESS_SCOPE_KEY

#: The header that holds the reason. ``servedApi.ts`` of react-core reads it, and the next one.
EXCUSE = b"x-terp-excuse"

#: The header where no operation has this address, or none with this method. Any other 404 can be right.
NO_OPERATION = b"x-terp-no-operation"

#: The header of a refusal by the guard of a module: the right it asks for, and the module. A 403 without
#: it is about one row or one move, and says nothing about the button that asked.
GUARD = b"x-terp-guard"

#: The host the app is asked by, as ``backend-reads`` asks it. Nothing is served there.
_HOST = b"localhost"


def _here(pair: tuple[bytes, bytes]) -> tuple[bytes, bytes]:
    """The header *pair*, with an address of the app itself as one on the port that serves it."""
    name, value = pair
    own = name.lower() == b"location" and value.startswith(b"http://" + _HOST + b"/")
    return (name, value.removeprefix(b"http://" + _HOST)) if own else pair


def _refusal_of_a_guard(asked: MutableMapping[str, Any]) -> str:
    """What the guard of a module asked for where it refused the request *asked*, and the module."""
    guard = asked.get(ACCESS_SCOPE_KEY, {}).get("guard", {})
    return f"{guard['rule']} {guard.get('module', '')}".strip() if guard.get("outcome") == "deny" else ""


class Witnessed:
    """The app, asked as ``backend-reads`` asks it, and with what is known of a failed answer."""

    def __init__(self, app: Any, root: pathlib.Path) -> None:
        self._app, self._root, self._turn = app, root, 0

    async def __call__(self, scope: MutableMapping[str, Any], receive: Any, send: Any) -> None:
        self._turn += 1
        headers = [(b"host", _HOST), *(pair for pair in scope["headers"] if pair[0] != b"host")]
        asked: dict[str, Any] = {**scope, "headers": headers, "client": caller(self._turn)}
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
                await self._app(asked, receive, keep_a_failure)
            except Exception as error:  # the app has answered it, and raises it again for its server
                answer.unhandled = error
        reason = excuse(answer.unhandled or answer.refusal, answer.hosts, self._root) if failed else ""
        if reason:
            failed[0]["headers"] = [*failed[0]["headers"], (EXCUSE, urllib.parse.quote(reason).encode())]
        elif failed and failed[0]["status"] in (404, 405) and not self._has(scope):
            failed[0]["headers"] = [*failed[0]["headers"], (NO_OPERATION, b"1")]
        elif failed and failed[0]["status"] == 403 and (refusal := _refusal_of_a_guard(asked)):
            failed[0]["headers"] = [*failed[0]["headers"], (GUARD, urllib.parse.quote(refusal).encode())]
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


def lowest(opening: Round) -> dict[str, str]:
    """Somebody with the lowest role of the app, or why there is nobody. Nothing where all have one role."""
    if len(opening.app.state.terp_control_plane.permissions.roles) < 2:
        return {}
    if opening.admin.token is None:
        return {"without": "the app does not use terp.capabilities.auth, so its people are not told apart here"}
    try:
        person = sign_in(opening.app, beside=opening.admin)
    except Exception as error:  # as for the administrator, a limit of the check
        return {"without": f"the check could not sign in somebody with the lowest role: {described(error)}"}
    return {"token": str(person.token), "role": person.role}


async def _serve(opening: Round, report: Report, check: int = 0) -> None:
    """Serve the app until the check closes *check*, the standard input that this process had."""

    def stopped(error: object, excused: str = "") -> None:
        report.write(stopped={
            "step": "the app could not be served", "excused": excused, "line": "", "error": str(error),
        })

    try:
        import uvicorn
    except ImportError:
        return stopped('uvicorn is not installed, and the image runs the app with it: uv add "uvicorn[standard]"')

    class Server(uvicorn.Server):
        async def startup(self, sockets: Any = None) -> None:
            """Listen on a port that is free, say which, and stop when the check lets go."""
            await super().startup(sockets)
            port = self.servers[0].sockets[0].getsockname()[1]
            report.write(
                port=port, token=opening.admin.token, saved=list(opening.saved.items()), lowest=lowest(opening)
            )
            # Nothing is ever written there, so this returns when it closes.
            asyncio.get_running_loop().run_in_executor(None, os.read, check, 1).add_done_callback(self.let_go)

        def let_go(self, _: object) -> None:
            self.should_exit = True

    server = Server(uvicorn.Config(
        Witnessed(opening.app, opening.root), host="127.0.0.1", port=0, log_config=None, access_log=False,
        lifespan="off", ws="none", timeout_graceful_shutdown=1,
    ))
    _keep_context(asyncio.get_running_loop())
    report.end_after(math.inf)
    try:
        await server.serve()
    except SystemExit as ended:  # uvicorn has only logged what held it back
        stopped(ended.__context__, "nothing may listen on 127.0.0.1 here, where the screens ask the app")


def main(argv: list[str] | None = None) -> None:
    """``REPORT ANSWER LIMIT``: make the app ready, save its example rows, and serve it."""
    check = os.dup(0)  # the app may close its standard input, or put something else there
    loop, report, opening = started(argv or sys.argv[1:])
    if opening is not None:
        loop.run_until_complete(opening.save_rows())
        loop.run_until_complete(_serve(opening, report, check))
    report.finish()


__all__ = ["EXCUSE", "GUARD", "NO_OPERATION", "Witnessed", "lowest", "main"]
