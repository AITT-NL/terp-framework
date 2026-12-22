"""Password checks take turns (ADR 0250).

One Argon2 run needs 64 MiB, so a process lets ``PASSWORD_HASH_CONCURRENCY`` of them run at once
and no more, whoever asks. A request that is going to need one waits for its turn before it takes
anything else: no database connection and no worker thread. Both halves are held here against the
composed sign-in and self-service routes, on one event loop and on two, and against the real
connection pool on both dialects. A hasher the test can hold stands in for Argon2, so what is
running at any moment is decided by the test and not by timing.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest
from anyio import to_thread
from fastapi import APIRouter, FastAPI, Request
from pydantic import ValidationError
from sqlalchemy import Engine
from sqlmodel import Session, SQLModel, func, select

import terp.capabilities.auth as auth
from terp.capabilities.auth import AUTH_OPERATIONS, NativeClients, build_login_module, create_access_token, hashing
from terp.capabilities.identity import IdentityService, RefreshTokenService, ServiceAccountService, User
from terp.capabilities.identity.schemas import ServiceAccountCreate
from terp.capabilities.mail import MAIL_SEND, CapturingMailTransport, MailSettings, configure_mail, reset_mail
from terp.capabilities.users import USERS_OPERATIONS, SelfService, UsersService, build_accounts_module
from terp.core import (
    AppError,
    ControlPlane,
    InMemoryThrottleStore,
    InProcessJobQueue,
    JobCatalog,
    ModuleSpec,
    OperationCatalog,
    Policy,
    Roles,
    SessionDep,
    create_app,
)
from terp.core._internal.session_guard import WriteGuardedSession
from terp.core.config import Settings
from terp.core.db import _isolated_test_engine

from .write_fixtures import seed_row

_PASSWORD = "a long and unremarkable passphrase"
_MEMBER = "member@example.test"
_LOGIN = "/api/v1/auth/login"
_MEMBERS = "/api/v1/members/"

#: Longer than anything here takes, so a test of a wait that never ends fails instead of hanging.
_PATIENCE = 10


class _Hasher:
    """In Argon2's place: counts its runs, and keeps each one going while the test holds it."""

    def __init__(self) -> None:
        self.runs = self.inside = self.most = 0
        self.broken = False
        self.go = threading.Event()
        self.go.set()
        self._lock = threading.Lock()

    def _run(self) -> None:
        with self._lock:
            self.runs += 1
            self.inside += 1
            self.most = max(self.most, self.inside)
        time.sleep(0.01)  # long enough to meet every other caller that is let in
        released = self.go.wait(2 * _PATIENCE)
        with self._lock:
            self.inside -= 1
        assert released, "the test never let the hasher go"
        if self.broken:
            raise RuntimeError("the hasher broke")

    def hash(self, password: str) -> str:
        self._run()
        return f"hashed:{password}"

    def verify(self, password: str, hashed: str) -> bool:
        self._run()
        return hashed == f"hashed:{password}"


@pytest.fixture
def hasher(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Hasher]:
    stand_in = _Hasher()
    monkeypatch.setattr(hashing, "_password_hash", stand_in)
    monkeypatch.setattr(hashing, "_dummy_hash", None)
    yield stand_in
    stand_in.go.set()


@pytest.fixture
def line(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Any]:
    """Puts a line of the test's own in place of the process's: one turn, and bounds where it names them."""

    def put(*, turns: int = 1, **bounds: float) -> Any:
        module = getattr(auth, "turns", None)
        assert module is not None, "a request has no line to wait in for its password check"
        made = module._Line(turns, **bounds)
        monkeypatch.setattr(module, "_line", made)
        return made

    return put


@dataclass(frozen=True)
class _Stack:
    app: FastAPI
    engine: Engine
    mail: CapturingMailTransport
    member: uuid.UUID
    machine: tuple[str, str]

    @property
    def bearer(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {create_access_token(subject=self.member, role=Roles.VIEWER)}"}


def _members_router() -> APIRouter:
    """An ordinary read: for anyone signed in, and answered from the database."""
    router = APIRouter()

    @router.get("/", response_model=int)
    def count_members(session: SessionDep) -> int:
        return session.exec(select(func.count()).select_from(User)).one()

    return router


@contextlib.contextmanager
def _composed(url: str) -> Iterator[_Stack]:
    """Every route that checks or sets a password and an ordinary read, over the app's own session."""
    identity, refresh, machines = IdentityService(), RefreshTokenService(), ServiceAccountService()
    users = UsersService(refresh_revoker=refresh.revoke_all_for_user)
    mail = CapturingMailTransport()
    configure_mail(MailSettings(sender="Accounts <noreply@example.test>", host="smtp.example.test"), transport=mail)
    try:
        with _isolated_test_engine(url) as engine:
            tables = [table for table in SQLModel.metadata.sorted_tables if table.name.startswith("identity_")]
            SQLModel.metadata.create_all(engine, tables=tables)
            app = create_app(
                [
                    build_login_module(
                        identity.authenticate,
                        token_version_resolver=identity.token_version_for,
                        revoke_sessions=users.revoke_sessions,
                        refresh_issuer=refresh.issue,
                        refresh_rotator=refresh.rotate,
                        refresh_revoker=refresh.revoke_presented,
                        principal_resolver=identity.principal_for_id,
                        authenticate_client=machines.authenticate_client,
                        service_token_version_resolver=machines.token_version_for,
                        native_clients=NativeClients(reason="a mobile app keeps its refresh token in the keychain"),
                    ),
                    build_accounts_module(
                        SelfService(
                            reason="members open their own accounts",
                            users=users,
                            throttle_store=InMemoryThrottleStore(),
                            link_base="https://app.example.test",
                        )
                    ),
                    ModuleSpec(name="members", router=_members_router(), policy=Policy.default()),
                ],
                principal_provider=identity.principal_provider(),
                job_queue=InProcessJobQueue(session_factory=lambda: WriteGuardedSession(engine)),
                control_plane=ControlPlane(
                    operations=OperationCatalog(operations=(*AUTH_OPERATIONS, *USERS_OPERATIONS)),
                    jobs=JobCatalog([MAIL_SEND]),
                ),
            )
            with Session(engine) as session:
                person = User(email=_MEMBER, hashed_password=f"hashed:{_PASSWORD}", role=int(Roles.VIEWER))
                seed_row(session, person)
                session.commit()
                member = person.id
                account, secret = machines.provision(session, ServiceAccountCreate(name="sync", role_rank=int(Roles.VIEWER)))
                machine = (account.client_id, secret)
            yield _Stack(app, engine, mail, member, machine)
    finally:
        reset_mail()


@pytest.fixture
def stack(hasher: _Hasher, tmp_path: Path) -> Iterator[_Stack]:
    with _composed(f"sqlite:///{tmp_path / 'turns.db'}") as composed:
        hasher.runs = hasher.most = 0
        yield composed


async def _call(
    app: FastAPI, path: str, body: Any = None, *, address: str = "192.0.2.1",
    headers: dict[str, str] | None = None, method: str = "POST",
) -> httpx.Response:
    """One request on this event loop, from *address*: these routes' request limit counts by address."""
    transport = httpx.ASGITransport(app=app, client=(address, 40000), raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.request(method, path, json=body, headers=headers)


async def _sign_in(
    stack: _Stack, address: str, *, email: str = _MEMBER, password: str = _PASSWORD, headers: dict[str, str] | None = None
) -> httpx.Response:
    return await _call(stack.app, _LOGIN, {"email": email, "password": password}, address=address, headers=headers)


async def _until(it_is_so: Callable[[], bool]) -> None:
    async with asyncio.timeout(_PATIENCE):
        while not it_is_so():
            await asyncio.sleep(0.005)


async def _spoken(
    app: FastAPI,
    messages: asyncio.Queue[dict[str, Any]],
    *,
    content_type: bytes = b"application/json",
    reads: asyncio.Event | None = None,
) -> tuple[int, bytes]:
    """A sign-in spoken message by message, for what a client library cannot be made to do.

    With *reads*, the caller takes nothing of the answer until that is set.
    """
    said: list[dict[str, Any]] = []

    async def hear(message: Any) -> None:
        said.append(message)
        if reads is not None:
            await reads.wait()

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
        "path": _LOGIN, "raw_path": _LOGIN.encode(), "root_path": "", "query_string": b"",
        "headers": [(b"host", b"testserver"), (b"content-type", content_type)],
        "client": ("192.0.2.99", 40000), "server": ("testserver", 80),
    }
    await app(scope, messages.get, hear)
    return said[0]["status"], b"".join(message.get("body", b"") for message in said[1:])


def _body(content: bytes, *, more: bool = False) -> dict[str, Any]:
    return {"type": "http.request", "body": content, "more_body": more}


_CREDENTIALS = json.dumps({"email": _MEMBER, "password": _PASSWORD}).encode()


def _assert_told_to_come_back(answer: httpx.Response) -> None:
    assert answer.status_code == 503, answer.text
    refusal = answer.json()
    assert set(refusal) == {"code", "detail", "request_id"}
    assert refusal["code"] == "password_checks_busy"
    assert refusal["request_id"] == answer.headers["x-request-id"]
    assert answer.headers["retry-after"] == "30"


# --------------------------------------------------------------------------- #
# The limit itself: hashing.py, whoever calls it
# --------------------------------------------------------------------------- #

_CALLS: dict[str, Callable[[], object]] = {
    "hash_password": lambda: auth.hash_password(_PASSWORD),
    "verify_password": lambda: auth.verify_password(_PASSWORD, f"hashed:{_PASSWORD}"),
    # Its first caller also builds the hash it checks against, which is a run like any other.
    "verify_password_dummy": lambda: auth.verify_password_dummy(),
}


@pytest.mark.parametrize("name", [*_CALLS, "all of them"])
def test_two_password_runs_at_once_and_never_more(hasher: _Hasher, name: str) -> None:
    calls = [_CALLS[name]] * 9 if name in _CALLS else [*_CALLS.values()] * 3
    threads = [threading.Thread(target=call) for call in calls]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(_PATIENCE)
    assert hasher.runs >= len(calls)
    assert hasher.most == 2


def test_a_run_that_fails_leaves_room_for_the_next(hasher: _Hasher) -> None:
    failures: list[str] = []

    def fail_three_times_each_and_then_succeed() -> None:
        hasher.broken = True
        for call in [*_CALLS.values()] * 3:
            try:
                call()
            except RuntimeError as error:
                failures.append(str(error))
        hasher.broken = False
        for call in _CALLS.values():
            call()

    caller = threading.Thread(target=fail_three_times_each_and_then_succeed, daemon=True)
    caller.start()
    caller.join(_PATIENCE)
    assert not caller.is_alive(), "a failed run kept its place, so nobody can check a password any more"
    assert failures == ["the hasher broke"] * 9
    assert hasher.most == 1


def test_the_setting_is_two_unless_a_deployment_says_otherwise_and_never_below_one() -> None:
    assert getattr(Settings(_env_file=None), "PASSWORD_HASH_CONCURRENCY", None) == 2
    for refused in ("0", "-1"):
        with pytest.raises(ValidationError, match="PASSWORD_HASH_CONCURRENCY"):
            Settings(_env_file=None, PASSWORD_HASH_CONCURRENCY=refused)


_MEASURED = """
import asyncio, threading
from terp.capabilities import auth
from terp.capabilities.auth import hashing
from tests.architecture.test_password_turns import _Hasher, _quiet_request

stand_in = hashing._password_hash = _Hasher()
threads = [threading.Thread(target=auth.verify_password, args=("a", "b")) for _ in range(9)]
[thread.start() for thread in threads], [thread.join() for thread in threads]

async def turns_at_once():
    held = []
    while True:
        held.append(auth.turns._line.turn(_quiet_request()))
        try:
            await asyncio.wait_for(held[-1].__aenter__(), 0.2)
        except TimeoutError:
            return len(held) - 1

print(stand_in.most, asyncio.run(turns_at_once()) if hasattr(auth, "turns") else "no line")
"""


def test_the_setting_decides_both_how_many_run_and_how_many_have_a_turn() -> None:
    """A process reads it once, when it starts, so this starts one."""
    environment = {**os.environ, "PASSWORD_HASH_CONCURRENCY": "3"}
    ran = subprocess.run(
        [sys.executable, "-c", _MEASURED], cwd=Path(__file__).parents[2], env=environment, capture_output=True, text=True,
    )
    assert ran.stdout.split() == ["3", "3"], ran.stderr


# --------------------------------------------------------------------------- #
# The line: a request waits before it takes anything
# --------------------------------------------------------------------------- #


def test_a_rush_of_sign_ins_leaves_connections_and_threads_to_everyone_else(hasher: _Hasher, terp_db_url: str) -> None:
    """45 at once: more than the pool's 15 connections, and more than an event loop's 40 threads.

    Each sends a token as well, which is the harder case. The guard in front of every module then
    reads the database for that caller, before anything a route declares about itself has run.
    """

    async def rush(stack: _Stack) -> tuple[int, int, int | None, set[int]]:
        hasher.go.clear()
        sign_ins = [asyncio.create_task(_sign_in(stack, f"192.0.2.{n}", headers=stack.bearer)) for n in range(1, 46)]
        await _until(lambda: hasher.inside >= 2)
        await asyncio.sleep(0.5)  # everyone else gets as far as they are going to
        connections = stack.engine.pool.checkedout()
        threads = to_thread.current_default_thread_limiter().borrowed_tokens
        try:
            async with asyncio.timeout(5):
                read = (await _call(stack.app, _MEMBERS, headers=stack.bearer, method="GET")).status_code
        except TimeoutError:
            read = None
        hasher.go.set()
        return connections, threads, read, {answer.status_code for answer in await asyncio.gather(*sign_ins)}

    with _composed(terp_db_url) as stack:
        connections, threads, read, answers = asyncio.run(rush(stack))
    assert read == 200, f"an ordinary read got no answer: sign-ins held {connections} connections and {threads} threads"
    assert (connections, threads) == (2, 2), "only a sign-in whose turn it is holds anything"
    assert answers == {200}
    assert hasher.most == 2


def test_a_full_line_refuses_at_once_and_says_when_to_come_back(stack: _Stack, hasher: _Hasher, line: Callable[..., Any]) -> None:
    queue = line(places=1)
    hasher.go.clear()

    async def main() -> tuple[httpx.Response, list[int]]:
        first = asyncio.create_task(_sign_in(stack, "192.0.2.1"))
        await _until(lambda: hasher.inside == 1)
        second = asyncio.create_task(_sign_in(stack, "192.0.2.2"))
        await _until(lambda: len(queue._waiting) == 1)
        async with asyncio.timeout(_PATIENCE):
            refused = await _sign_in(stack, "192.0.2.3")
        hasher.go.set()
        served = [await first, await second, await _sign_in(stack, "192.0.2.3")]
        return refused, [answer.status_code for answer in served]

    refused, served = asyncio.run(main())
    _assert_told_to_come_back(refused)
    assert served == [200, 200, 200], "the two in front were served, and then there was room again"


def test_sixty_four_may_wait_and_the_next_is_refused(line: Callable[..., Any]) -> None:
    """The bounds a process has, where the tests around this one choose their own."""
    queue = line(turns=2)

    async def stand() -> None:
        async with queue.turn(_quiet_request()):
            await asyncio.Event().wait()

    async def main() -> str:
        people = [asyncio.create_task(stand()) for _ in range(66)]
        await _until(lambda: len(queue._waiting) == 64)
        try:
            async with asyncio.timeout(_PATIENCE), queue.turn(_quiet_request()):
                return "the 67th got in"
        except AppError as refused:
            return refused.code
        finally:
            for person in people:
                person.cancel()
            await asyncio.wait(people)

    assert asyncio.run(main()) == "password_checks_busy"


def test_nobody_waits_longer_than_the_limit(stack: _Stack, hasher: _Hasher, line: Callable[..., Any]) -> None:
    queue = line(longest_wait=0.1)
    hasher.go.clear()

    async def main() -> tuple[httpx.Response, int, list[int]]:
        first = asyncio.create_task(_sign_in(stack, "192.0.2.1"))
        await _until(lambda: hasher.inside == 1)
        async with asyncio.timeout(_PATIENCE):
            refused = await _sign_in(stack, "192.0.2.2")
        still_waiting = len(queue._waiting)
        hasher.go.set()
        served = [await first, await _sign_in(stack, "192.0.2.2")]
        return refused, still_waiting, [answer.status_code for answer in served]

    refused, still_waiting, served = asyncio.run(main())
    _assert_told_to_come_back(refused)
    assert still_waiting == 0, "whoever is refused leaves the line"
    assert served == [200, 200]


def test_turns_are_given_in_the_order_people_came(line: Callable[..., Any]) -> None:
    queue = line()
    served: list[int] = []

    async def person(number: int) -> None:
        async with queue.turn(_quiet_request()):
            served.append(number)

    async def main() -> None:
        async with queue.turn(_quiet_request()):
            people = []
            for number in range(5):
                people.append(asyncio.create_task(person(number)))
                await _until(lambda: len(queue._waiting) == len(people))
        await asyncio.gather(*people)

    asyncio.run(main())
    assert served == [0, 1, 2, 3, 4]
    assert not queue._having


def _quiet_request() -> Request:
    """A request whose client stays: nothing more is ever heard from it."""

    async def silence() -> Any:
        await asyncio.Event().wait()

    return Request({"type": "http"}, silence)


# --------------------------------------------------------------------------- #
# Nothing is lost on the way out
# --------------------------------------------------------------------------- #


def test_the_turn_comes_back_however_the_request_ends(stack: _Stack, hasher: _Hasher, line: Callable[..., Any]) -> None:
    queue = line()

    async def main() -> dict[str, tuple[int, int, int]]:
        ended: dict[str, tuple[int, int, int]] = {}

        async def note(what: str, answer: httpx.Response) -> None:
            async with asyncio.timeout(_PATIENCE):
                following = await _sign_in(stack, f"198.51.100.{len(ended) + 1}")
            ended[what] = (answer.status_code, following.status_code, len(queue._having))

        await note("a wrong password", await _sign_in(stack, "192.0.2.1", password="not it"))
        await note("a body that says nothing", await _call(stack.app, _LOGIN, {}, address="192.0.2.2"))
        for _ in range(2):
            await _sign_in(stack, "192.0.2.1", email="other@example.test", password="not it")
        await _sign_in(stack, "192.0.2.1", email="other@example.test", password="not it")
        runs = hasher.runs
        await note("a caller in backoff", await _sign_in(stack, "192.0.2.1", email="other@example.test"))
        assert hasher.runs == runs + 1, "only the sign-in that followed was checked"
        hasher.broken = True
        broken = await _sign_in(stack, "192.0.2.3")
        hasher.broken = False
        await note("an error in the check", broken)
        return ended

    assert asyncio.run(main()) == {
        "a wrong password": (401, 200, 0),
        "a body that says nothing": (422, 200, 0),
        "a caller in backoff": (429, 200, 0),
        "an error in the check": (500, 200, 0),
    }


def test_a_client_that_hangs_up_gives_up_its_place(stack: _Stack, hasher: _Hasher, line: Callable[..., Any]) -> None:
    """The server cancels nothing when a client leaves: it says so, to whoever is listening."""
    queue = line()
    hasher.go.clear()

    async def main() -> tuple[int, int, int]:
        first = asyncio.create_task(_sign_in(stack, "192.0.2.1"))
        await _until(lambda: hasher.inside == 1)
        messages: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        messages.put_nowait(_body(_CREDENTIALS))
        leaving = asyncio.create_task(_spoken(stack.app, messages))
        await _until(lambda: len(queue._waiting) == 1)
        messages.put_nowait({"type": "http.disconnect"})
        async with asyncio.timeout(_PATIENCE):
            status, _ = await leaving
        still_waiting = len(queue._waiting)
        hasher.go.set()
        await first
        return status, still_waiting, hasher.runs

    assert asyncio.run(main()) == (499, 0, 1), "its place is free at once, and no password is checked for nobody"


def test_a_request_that_is_cancelled_gives_up_its_place_or_its_turn(line: Callable[..., Any]) -> None:
    queue = line()

    async def wait_for_a_turn() -> None:
        async with queue.turn(_quiet_request()):
            await asyncio.Event().wait()

    async def main() -> tuple[int, int]:
        async with queue.turn(_quiet_request()):
            waiting = asyncio.create_task(wait_for_a_turn())
            await _until(lambda: len(queue._waiting) == 1)
            waiting.cancel()
            await asyncio.wait({waiting})
            still_waiting = len(queue._waiting)
            unlucky = asyncio.create_task(wait_for_a_turn())
            await _until(lambda: len(queue._waiting) == 1)
        # The turn is the second one's from here, and it is cancelled before it has heard so.
        unlucky.cancel()
        await asyncio.wait({unlucky})
        return still_waiting, len(queue._having)

    assert asyncio.run(main()) == (0, 0)


def test_a_caller_who_sends_slowly_holds_no_turn(stack: _Stack, line: Callable[..., Any]) -> None:
    """A body that is not JSON is the one that reaches the route unread."""
    line()

    async def main() -> tuple[int, int]:
        messages: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        messages.put_nowait(_body(b"half of", more=True))
        slow = asyncio.create_task(_spoken(stack.app, messages, content_type=b"text/plain"))
        await _until(messages.empty)
        await asyncio.sleep(0.05)
        async with asyncio.timeout(_PATIENCE):
            meanwhile = await _sign_in(stack, "192.0.2.1")
        messages.put_nowait(_body(b" a body"))
        async with asyncio.timeout(_PATIENCE):
            status, _ = await slow
        return meanwhile.status_code, status

    assert asyncio.run(main()) == (200, 422)


def test_a_caller_who_reads_slowly_holds_no_turn(stack: _Stack, line: Callable[..., Any]) -> None:
    line()

    async def main() -> tuple[int, int]:
        messages: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        messages.put_nowait(_body(_CREDENTIALS))
        reads = asyncio.Event()
        slow = asyncio.create_task(_spoken(stack.app, messages, reads=reads))
        await asyncio.sleep(0.2)
        async with asyncio.timeout(_PATIENCE):
            meanwhile = await _sign_in(stack, "192.0.2.1")
        assert not slow.done()
        reads.set()
        async with asyncio.timeout(_PATIENCE):
            status, _ = await slow
        return meanwhile.status_code, status

    assert asyncio.run(main()) == (200, 200)


def test_a_body_that_never_arrives_whole_is_answered_as_it_always_was(stack: _Stack) -> None:
    """The size limit cuts an undeclared body off as if its client had gone, while the client waits."""

    async def main() -> tuple[int, bytes]:
        messages: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        messages.put_nowait(_body(b"[" + b" " * (1024 * 1024)))
        async with asyncio.timeout(_PATIENCE):
            return await _spoken(stack.app, messages)

    assert asyncio.run(main()) == (400, b'{"detail":"There was an error parsing the body"}')


# --------------------------------------------------------------------------- #
# Which routes wait
# --------------------------------------------------------------------------- #


async def _mailed_token(stack: _Stack, path: str, email: str) -> str:
    assert (await _call(stack.app, path, {"email": email}, address="203.0.113.1")).status_code == 202
    found = re.search(r"#token=(\S+)", stack.mail.sent[-1].get_content())
    assert found is not None
    return found.group(1)


async def _asked(stack: _Stack, route: str) -> tuple[str, dict[str, Any], dict[str, str]]:
    credentials = {"email": _MEMBER, "password": _PASSWORD}
    if route == "/token":
        return "/api/v1/auth/token", dict(zip(("client_id", "client_secret"), stack.machine, strict=True)), {}
    if route == "/verify":
        token = await _mailed_token(stack, "/api/v1/accounts/sign-up", "new@example.test")
        return "/api/v1/accounts/verify", {"token": token, "password": _PASSWORD}, {}
    if route == "/password-reset/confirm":
        token = await _mailed_token(stack, "/api/v1/accounts/password-reset", _MEMBER)
        return "/api/v1/accounts/password-reset/confirm", {"token": token, "password": _PASSWORD}, {}
    if route == "/me/close":
        return "/api/v1/accounts/me/close", {"password": _PASSWORD}, stack.bearer
    return f"/api/v1/auth{route}", credentials, {}


@pytest.mark.parametrize(
    ("route", "done"),
    [("/login", 200), ("/native/login", 200), ("/token", 200), ("/verify", 201), ("/password-reset/confirm", 204), ("/me/close", 204)],
)
def test_a_route_that_checks_or_sets_a_password_waits_and_needs_one_turn(
    stack: _Stack, hasher: _Hasher, line: Callable[..., Any], monkeypatch: pytest.MonkeyPatch, route: str, done: int
) -> None:
    """With one turn and one run in the whole process: it waits for that turn, and it needs no second."""
    queue = line(turns=1, longest_wait=0.1)
    monkeypatch.setattr(hashing, "_running", threading.BoundedSemaphore(1), raising=False)

    async def main() -> tuple[httpx.Response, int, httpx.Response]:
        path, body, headers = await _asked(stack, route)
        async with queue.turn(_quiet_request()), asyncio.timeout(_PATIENCE):
            waited = await _call(stack.app, path, body, headers=headers)
        runs = hasher.runs
        async with asyncio.timeout(_PATIENCE):
            return waited, runs, await _call(stack.app, path, body, headers=headers)

    waited, runs, answer = asyncio.run(main())
    _assert_told_to_come_back(waited)
    assert runs == 0
    assert (answer.status_code, hasher.runs) == (done, 1), answer.text


@pytest.mark.parametrize(
    ("path", "body", "done"),
    [
        ("/api/v1/auth/refresh", None, 401),
        ("/api/v1/auth/logout", None, 204),
        ("/api/v1/auth/native/refresh", {"refresh_token": "unknown"}, 401),
        ("/api/v1/auth/native/logout", {"refresh_token": "unknown"}, 204),
        ("/api/v1/accounts/sign-up", {"email": "new@example.test"}, 202),
        ("/api/v1/accounts/password-reset", {"email": _MEMBER}, 202),
    ],
)
def test_a_route_that_checks_no_password_does_not_wait(
    stack: _Stack, line: Callable[..., Any], path: str, body: dict[str, str] | None, done: int
) -> None:
    """A page load restores its session through ``/refresh``, so a rush of sign-ins may not hold it up."""
    queue = line(turns=1, longest_wait=0.1)

    async def main() -> httpx.Response:
        async with queue.turn(_quiet_request()):
            return await _call(stack.app, path, body)

    answer = asyncio.run(main())
    assert answer.status_code == done, answer.text


def test_an_account_that_does_not_exist_takes_the_same_turn_as_one_that_does(
    stack: _Stack, hasher: _Hasher, line: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    queue = line()
    counted = {"turns": 0, "runs": 0}
    turn = queue.turn

    def counted_turn(request: Request) -> Any:
        counted["turns"] += 1
        return turn(request)

    class CountedRuns(threading.BoundedSemaphore):
        def __enter__(self) -> bool:
            counted["runs"] += 1
            return super().__enter__()

    monkeypatch.setattr(queue, "turn", counted_turn)
    monkeypatch.setattr(hashing, "_running", CountedRuns(1), raising=False)
    with Session(stack.engine) as session:
        seed_row(session, User(email="inactive@example.test", hashed_password=f"hashed:{_PASSWORD}", role=int(Roles.VIEWER), is_active=False))
        seed_row(session, User(email="sso@example.test", hashed_password=None, role=int(Roles.VIEWER)))
        session.commit()

    async def main() -> dict[str, tuple[int, str, int, int]]:
        seen = {}
        for number, email in enumerate(("unknown@example.test", "inactive@example.test", "sso@example.test", _MEMBER), 1):
            counted.update(dict.fromkeys(counted, 0))
            answer = await _sign_in(stack, f"192.0.2.{number}", email=email, password="not it")
            seen[email] = (answer.status_code, answer.json()["code"], *counted.values())
        return seen

    seen = asyncio.run(main())
    assert set(seen.values()) == {(401, "authentication_required", 1, 1)}, seen


# --------------------------------------------------------------------------- #
# One line for the process, whatever its event loops do
# --------------------------------------------------------------------------- #


def test_requests_on_two_event_loops_share_one_line(stack: _Stack, hasher: _Hasher, line: Callable[..., Any]) -> None:
    """Two clients, each on a loop of its own, as the framework's test client gives them."""
    queue = line()
    hasher.go.clear()
    answers: dict[str, int] = {}

    def person(address: str) -> None:
        answers[address] = asyncio.run(_sign_in(stack, address)).status_code

    people = [threading.Thread(target=person, args=(address,), daemon=True) for address in ("192.0.2.1", "192.0.2.2")]
    people[0].start()
    asyncio.run(_until(lambda: hasher.inside == 1))
    people[1].start()
    asyncio.run(_until(lambda: len(queue._waiting) == 1))
    assert hasher.inside == 1
    hasher.go.set()
    for thread in people:
        thread.join(_PATIENCE)
    assert answers == {"192.0.2.1": 200, "192.0.2.2": 200}
    assert (hasher.most, len(queue._having)) == (1, 0)


def test_a_turn_passes_over_someone_whose_event_loop_has_closed(line: Callable[..., Any]) -> None:
    """And that someone, cleaned up later, gives back no turn it never had."""
    queue = line()

    async def wait_for_a_turn() -> None:
        async with queue.turn(_quiet_request()):
            await asyncio.Event().wait()

    async def main() -> tuple[int, int]:
        async with queue.turn(_quiet_request()):
            closed = asyncio.new_event_loop()
            closed.set_exception_handler(lambda loop, context: None)  # what it leaves unfinished is the point
            stranded = wait_for_a_turn()
            closed.create_task(stranded)
            await asyncio.to_thread(closed.run_until_complete, asyncio.sleep(0.01))
            closed.close()
            present = [asyncio.create_task(wait_for_a_turn()) for _ in range(2)]
            await _until(lambda: len(queue._waiting) == 3)
        await asyncio.sleep(0.01)
        before = len(queue._having), len(queue._waiting)
        with contextlib.suppress(RuntimeError):  # its loop is closed, which its own clean-up meets first
            stranded.close()
        assert (len(queue._having), len(queue._waiting)) == before
        for task in present:
            task.cancel()
        await asyncio.wait(present)
        return before

    assert asyncio.run(main()) == (1, 1), "the turn went to the first one still there, and to one only"
