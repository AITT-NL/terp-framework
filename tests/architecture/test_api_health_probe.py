"""The check of an api unit, run as its container runs it (ADR 0187, ADR 0263).

The generated profile asks an api unit's declared liveness path from inside the container with
a fixed ``python -c`` text. Each case here starts that command in a process of its own against a
small server that answers as an API in that state would, and holds what Docker reads: the exit
code, which decides healthy or unhealthy, and the last line, which is the reason in the
container's health log. The one change to the text is the port, so that two runs of this file
never ask each other's server.
"""

from __future__ import annotations

import contextlib
import os
import socket
import subprocess
import sys
import threading
import time
import types
from collections.abc import Iterator, Mapping

import pytest

from terp.arch.deployment._compose import api_probe

#: How long Docker lets one check run before it kills it, which the profile's timing says.
DOCKER_TIMEOUT = 5.0


class _Api:
    """Answers each request with the bytes its path has, and remembers what was asked.

    ``None`` is an API that accepts a request and stays silent. ``*`` answers any other path.
    *held* answers and then keeps the connection open, as a stream does.
    """

    def __init__(self, replies: Mapping[str, bytes | None], *, held: bool = False) -> None:
        self.replies, self.held = replies, held
        self.requests: list[str] = []
        self._open: list[socket.socket] = []
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.port: int = self._listener.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        while True:
            try:
                connection, _address = self._listener.accept()
            except OSError:
                return
            request = b""
            while b"\r\n\r\n" not in request:
                piece = connection.recv(4096)
                if not piece:
                    break
                request += piece
            text = request.decode("latin-1")
            self.requests.append(text)
            path = text.split(" ")[1] if " " in text else ""
            reply = self.replies.get(path, self.replies.get("*"))
            if reply:
                connection.sendall(reply)
            if reply is None or self.held:
                self._open.append(connection)
            else:
                connection.close()

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self._listener.shutdown(socket.SHUT_RDWR)
        self._listener.close()
        self._thread.join(5)
        for connection in self._open:
            connection.close()


@contextlib.contextmanager
def _api(replies: Mapping[str, bytes | None], *, held: bool = False) -> Iterator[_Api]:
    api = _Api(replies, held=held)
    try:
        yield api
    finally:
        api.close()


def _check(port: int, path: str = "/health/live", **variables: str) -> tuple[int | None, str, float]:
    """The rendered check against *port*: its exit code (``None``: killed), its reason, its seconds."""
    test, _timing = api_probe(types.SimpleNamespace(liveness_path=path))
    assert test[:2] == ("CMD", "python")
    command = [part.replace("8000", str(port)) for part in test[2:-1]]
    inherited = {name: value for name, value in os.environ.items() if not name.lower().endswith("_proxy")}
    started = time.monotonic()
    try:
        done = subprocess.run(
            [sys.executable, *command, test[-1]],
            env={**inherited, **variables},
            capture_output=True,
            text=True,
            timeout=DOCKER_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return None, "", time.monotonic() - started
    lines = (done.stdout + done.stderr).strip().splitlines()
    return done.returncode, lines[-1] if lines else "", time.monotonic() - started


def _answer(status: str, *headers: str) -> bytes:
    return "".join(f"{line}\r\n" for line in (f"HTTP/1.1 {status}", *headers, "")).encode()


_OK = _answer("200 OK", "Content-Length: 2") + b"ok"


@pytest.mark.parametrize(
    "replies",
    [
        {"/health/live": _OK},
        {"/health/live": _answer("204 No Content")},
        {"/health/live": b"HTTP/1.0 200 OK\r\n\r\nok"},
        {"/health/live": _answer("302 Found", "Location: /live"), "/live": _OK},
        {"/health/live": _answer("307 Temporary Redirect", "Location: /health/live/"), "/health/live/": _OK},
    ],
    ids=["200", "204", "http-1.0", "302-to-200", "307-to-200"],
)
def test_an_api_that_answers_its_liveness_path_is_healthy(replies: dict[str, bytes | None]) -> None:
    with _api(replies) as api:
        code, reason, _seconds = _check(api.port)
    assert (code, reason) == (0, "")


def test_an_answer_whose_body_does_not_end_is_an_answer() -> None:
    with _api({"/health/live": _answer("200 OK")}, held=True) as api:
        code, reason, seconds = _check(api.port)
    assert (code, reason) == (0, ""), seconds


@pytest.mark.parametrize(
    ("replies", "says"),
    [
        ({"*": _answer("404 Not Found")}, "404"),
        ({"*": _answer("400 Bad Request")}, "400"),
        ({"*": _answer("500 Internal Server Error")}, "500"),
        ({"*": _answer("503 Service Unavailable")}, "503"),
        ({"*": _answer("302 Found", "Location: /gone"), "/gone": _answer("404 Not Found")}, "404"),
        ({"*": _answer("302 Found", "Location: /health/live")}, "Found"),
        ({"*": _answer("302 Found")}, "Found"),
        ({"*": _answer("304 Not Modified")}, "Not Modified"),
        ({"*": b""}, ""),
        ({"*": b"hello\r\n"}, "hello"),
        ({"*": b"RTSP/1.0 200 OK\r\n"}, "RTSP"),
        ({"*": b"SSH-2.0-OpenSSH_9.6\r\n"}, "SSH"),
    ],
    ids=[
        "404", "400", "500", "503", "302-to-404", "302-to-itself", "302-to-nowhere", "304",
        "nothing", "not-http", "not-http-with-200", "another-protocol",
    ],
)
def test_an_api_that_answers_anything_else_is_unhealthy_and_the_log_says_why(
    replies: dict[str, bytes | None], says: str
) -> None:
    with _api(replies) as api:
        code, reason, _seconds = _check(api.port)
    assert code == 1, reason
    assert reason and says in reason, reason


def test_a_closed_port_is_unhealthy() -> None:
    with _api({}) as api:
        port = api.port
    code, reason, _seconds = _check(port)
    assert code == 1 and "refused" in reason, reason


def test_an_api_that_accepts_and_stays_silent_is_unhealthy_with_a_reason() -> None:
    """Docker kills a check at its timeout and its log then says only that. The check ends
    before that by itself, so the log says what the API did."""
    with _api({"*": None}) as api:
        code, reason, seconds = _check(api.port)
        assert api.requests, "it accepted the request"
    assert code == 1, f"killed after {seconds:.1f} s" if code is None else reason
    assert "timed out" in reason and seconds < DOCKER_TIMEOUT


@pytest.mark.parametrize("path", ["/live/$HOME/%20/$$", "/health/live?deep=1&of=(a)", "/it's"])
def test_the_path_is_asked_as_it_is_declared(path: str) -> None:
    with _api({path: _OK, "*": _answer("404 Not Found")}) as api:
        code, reason, _seconds = _check(api.port, path)
        (request,) = api.requests
        port = api.port
    assert (code, reason) == (0, "")
    head = request.split("\r\n")
    assert head[0] == f"GET {path} HTTP/1.1"
    assert f"Host: 127.0.0.1:{port}" in head and "Connection: close" in head


def test_the_check_asks_the_container_itself_and_not_its_proxy() -> None:
    """An app that reaches the outside through a proxy names it in its environment, and the
    proxy cannot answer for the container's own 127.0.0.1."""
    with _api({}) as gone:
        dead = f"http://127.0.0.1:{gone.port}"
    with _api({"/health/live": _OK}) as api:
        code, reason, _seconds = _check(api.port, HTTP_PROXY=dead, http_proxy=dead)
    assert (code, reason) == (0, "")


def test_the_check_reads_no_python_setting_of_the_app() -> None:
    with _api({"/health/live": _OK}) as api:
        code, reason, _seconds = _check(api.port, PYTHONHOME="/nowhere", PYTHONPATH="/nowhere")
    assert (code, reason) == (0, "")
