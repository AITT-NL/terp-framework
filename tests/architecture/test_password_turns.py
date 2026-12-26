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
from collections.abc import Callable, Iterator, Sequence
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
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware

import terp.capabilities.auth as auth
from terp.capabilities.auth import AUTH_OPERATIONS, NativeClients, build_login_module, create_access_token, hashing
from terp.capabilities.identity import IdentityService, RefreshTokenService, ServiceAccountService, User
from terp.capabilities.identity.schemas import ServiceAccountCreate
from terp.capabilities.mail import MAIL_SEND, CapturingMailTransport, MailSettings, configure_mail, reset_mail
from terp.capabilities.users import USERS_OPERATIONS, SelfService, UsersService, build_accounts_module
from terp.capabilities.users import module as users_module
from terp.core import (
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

from .test_structured_logs import captured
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
    administrator: uuid.UUID
    machine: tuple[str, str]

    @property
    def bearer(self) -> dict[str, str]:
        return _bearer(self.member, Roles.VIEWER)


def _bearer(person: uuid.UUID, role: Roles) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(subject=person, role=role)}"}


def _members_router() -> APIRouter:
    """An ordinary read: for anyone signed in, and answered from the database."""
    router = APIRouter()

    @router.get("/", response_model=int)
    def count_members(session: SessionDep) -> int:
        return session.exec(select(func.count()).select_from(User)).one()

    return router


@contextlib.contextmanager
def _composed(url: str, *, middleware: Sequence[Middleware] = ()) -> Iterator[_Stack]:
    """Every route that checks or sets a password and an ordinary read, over the app's own session.

    *middleware* is what an app adds of its own.
    """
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
                    users_module,
                    ModuleSpec(name="members", router=_members_router(), policy=Policy.default()),
                ],
                middleware=middleware,
                principal_provider=identity.principal_provider(),
                job_queue=InProcessJobQueue(session_factory=lambda: WriteGuardedSession(engine)),
                control_plane=ControlPlane(
                    operations=OperationCatalog(operations=(*AUTH_OPERATIONS, *USERS_OPERATIONS)),
                    jobs=JobCatalog([MAIL_SEND]),
                ),
            )
            with Session(engine) as session:
                people = [
                    User(email=email, hashed_password=f"hashed:{_PASSWORD}", role=int(role))
                    for email, role in ((_MEMBER, Roles.VIEWER), ("administrator@example.test", Roles.ADMIN))
                ]
                for person in people:
                    seed_row(session, person)
                session.commit()
                member, administrator = (person.id for person in people)
                account, secret = machines.provision(session, ServiceAccountCreate(name="sync", role_rank=int(Roles.VIEWER)))
                machine = (account.client_id, secret)
            yield _Stack(app, engine, mail, member, administrator, machine)
    finally:
        reset_mail()


@pytest.fixture
def stack(hasher: _Hasher, tmp_path: Path) -> Iterator[_Stack]:
    with _composed(f"sqlite:///{tmp_path / 'turns.db'}") as composed:
        hasher.runs = hasher.most = 0
        yield composed


async def _call(
    app: FastAPI, path: str, body: Any = None, *, address: str = "192.0.2.1",
    headers: dict[str, str] | None = None, method: str = "POST", content: bytes | None = None,
) -> httpx.Response:
    """One request on this event loop, from *address*: these routes' request limit counts by address."""
    transport = httpx.ASGITransport(app=app, client=(address, 40000), raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.request(method, path, json=body, content=content, headers=headers)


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
    path: str = _LOGIN,
    headers: dict[str, str] | None = None,
    content_type: bytes = b"application/json",
    reads: asyncio.Event | None = None,
) -> tuple[int, bytes]:
    """A request spoken message by message, for what a client library cannot be made to do.

    With *reads*, the caller takes nothing of the answer until that is set.
    """
    said: list[dict[str, Any]] = []

    async def hear(message: Any) -> None:
        said.append(message)
        if reads is not None:
            await reads.wait()

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
        "path": path, "raw_path": path.encode(), "root_path": "", "query_string": b"",
        "headers": [
            (b"host", b"testserver"), (b"content-type", content_type),
            *((name.lower().encode(), value.encode()) for name, value in (headers or {}).items()),
        ],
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


def _reasons(lines: list[dict[str, Any]]) -> list[object]:
    """What the log says about each refusal, which its answer does not."""
    return [line.get("context") for line in lines if line.get("event") == "error.app"]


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

    with captured() as lines:
        refused, served = asyncio.run(main())
    _assert_told_to_come_back(refused)
    assert _reasons(lines) == [{"waiting": 1}], "the log says how long the line was"
    assert served == [200, 200, 200], "the two in front were served, and then there was room again"


def test_a_process_lets_512_wait_and_none_longer_than_30_seconds() -> None:
    """The bounds of the process's own line, where the tests around this one choose theirs."""
    queue = auth.turns._line

    async def stand() -> None:
        async with queue.turn(_quiet_request()):
            await asyncio.Event().wait()

    async def main() -> tuple[int, set[str]]:
        people = [asyncio.create_task(stand()) for _ in range(600)]
        refused, _ = await asyncio.wait(people, timeout=0.2)
        waiting = len(queue._waiting)
        for person in people:
            person.cancel()
        await asyncio.wait(people)
        return waiting, {person.exception().code for person in refused}

    assert asyncio.run(main()) == (512, {"password_checks_busy"})
    assert queue._longest_wait == 30
    assert not queue._having and not queue._waiting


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

    with captured() as lines:
        refused, still_waiting, served = asyncio.run(main())
    _assert_told_to_come_back(refused)
    assert _reasons(lines) == [{"waited_seconds": 0.1}], "the log says how long it waited"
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


def test_a_request_that_has_its_turn_no_longer_listens_for_its_client(line: Callable[..., Any]) -> None:
    """The listener is a task of its own. Left alone, one would stay for everybody who ever waited."""
    queue = line()

    async def tasks_in_a_turn() -> int:
        async with queue.turn(_quiet_request()):
            await asyncio.sleep(0.01)
            return len(asyncio.all_tasks())

    async def main() -> tuple[int, int]:
        async with queue.turn(_quiet_request()):
            waiting = asyncio.create_task(tasks_in_a_turn())
            await _until(lambda: len(queue._waiting) == 1)
            while_it_waits = len(asyncio.all_tasks())
        return while_it_waits, await waiting

    assert asyncio.run(main()) == (3, 2), "this one, the request, and its listener only while it waits"


@pytest.mark.parametrize(("route", "done"), [("/verify", 201), ("/password-reset/confirm", 204), ("/me/close", 204)])
def test_a_client_that_hung_up_in_the_line_can_retry_with_the_same_key(
    stack: _Stack, hasher: _Hasher, line: Callable[..., Any], route: str, done: int
) -> None:
    """Nothing was done for it, so the answer that nobody read is not the answer to its key."""
    queue = line()

    async def main() -> tuple[int, int, int]:
        path, body, headers = await _asked(stack, route)
        said, keyed = _body(json.dumps(body).encode()), {**headers, "Idempotency-Key": "one-intention"}
        first: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        first.put_nowait(said)
        async with queue.turn(_quiet_request()), asyncio.timeout(_PATIENCE):
            leaving = asyncio.create_task(_spoken(stack.app, first, path=path, headers=keyed))
            await _until(lambda: len(queue._waiting) == 1)
            first.put_nowait({"type": "http.disconnect"})
            left, _ = await leaving
        again: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        again.put_nowait(said)
        async with asyncio.timeout(_PATIENCE):
            retried, _ = await _spoken(stack.app, again, path=path, headers=keyed)
        return left, retried, hasher.runs

    assert asyncio.run(main()) == (499, done, 1)


class _HandsOutTheBodyAgain:
    """A middleware an app may have, for example to log bodies: it answers every question with the body."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        body, asked = await Request(scope, receive).body(), 0

        async def again() -> dict[str, Any]:
            nonlocal asked
            asked += 1
            # It never waits, so a line that kept asking would stop the event loop. This ends that.
            return _body(body) if asked < 1000 else {"type": "http.disconnect"}

        await self.app(scope, again, send)


async def _hands_out_the_body_again(request: Request, call_next: Any) -> Any:
    """The same in the form of a function. The framework that calls it raises at the second question."""
    body = await request.body()

    async def again() -> dict[str, Any]:
        return _body(body)

    request._receive = again
    return await call_next(request)


@pytest.mark.parametrize(
    "middleware",
    [Middleware(_HandsOutTheBodyAgain), Middleware(BaseHTTPMiddleware, dispatch=_hands_out_the_body_again)],
    ids=["another message", "an error"],
)
def test_only_a_disconnect_says_that_the_client_left(
    hasher: _Hasher, line: Callable[..., Any], tmp_path: Path, middleware: Middleware
) -> None:
    queue = line()

    async def main(stack: _Stack) -> tuple[bool, int]:
        async with queue.turn(_quiet_request()):
            waiting = asyncio.create_task(_sign_in(stack, "192.0.2.1"))
            await _until(lambda: waiting.done() or len(queue._waiting) == 1)
            answered, _ = await asyncio.wait({waiting}, timeout=0.2)
        async with asyncio.timeout(_PATIENCE):
            return bool(answered), (await waiting).status_code

    with _composed(f"sqlite:///{tmp_path / 'turns.db'}", middleware=[middleware]) as stack:
        assert asyncio.run(main(stack)) == (False, 200), "its client is still there, so it waits for its turn and gets it"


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


def test_a_body_that_is_cut_off_is_answered_and_takes_no_turn(stack: _Stack, line: Callable[..., Any]) -> None:
    """The size limit cuts an undeclared body off as if its client had gone, while the client waits."""
    queue = line(longest_wait=0.1)

    async def main() -> int:
        messages: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        messages.put_nowait(_body(b"[" + b" " * (1024 * 1024)))
        async with queue.turn(_quiet_request()), asyncio.timeout(_PATIENCE):
            status, _ = await _spoken(stack.app, messages)
        return status

    assert asyncio.run(main()) in (400, 413), "a request that wanted a turn would get a 503 here"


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


#: Every route that checks or sets a password, but for the administrator's, and its answer when all is well.
_WAITING = [
    ("/login", 200), ("/native/login", 200), ("/token", 200),
    ("/verify", 201), ("/password-reset/confirm", 204), ("/me/close", 204),
]


@pytest.mark.parametrize(("route", "done"), _WAITING)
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


@pytest.mark.parametrize(("route", "done"), _WAITING)
def test_a_route_that_waits_takes_a_body_of_at_most_64_kib(stack: _Stack, hasher: _Hasher, route: str, done: int) -> None:
    """A request keeps its body while it waits, so the memory of a full line is bounded by this number too."""

    async def main() -> tuple[httpx.Response, int, httpx.Response]:
        path, body, headers = await _asked(stack, route)
        said, headers = json.dumps(body).encode(), {**headers, "Content-Type": "application/json"}
        over = await _call(stack.app, path, content=said.ljust(64 * 1024 + 1), headers=headers)
        return over, hasher.runs, await _call(stack.app, path, content=said.ljust(64 * 1024), headers=headers)

    over, runs, most = asyncio.run(main())
    assert (over.status_code, runs) == (413, 0), over.text
    assert over.json()["code"] == "request_too_large"
    assert most.status_code == done, most.text


def test_the_longest_request_to_any_route_of_these_modules_fits_in_64_kib(stack: _Stack) -> None:
    """Each field as long as it may be. JSON takes at most twelve bytes for a character, as two escapes."""
    document = stack.app.openapi()
    longest = {}
    for path, operations in document["paths"].items():
        if path.startswith(("/api/v1/auth/", "/api/v1/accounts/")) and "requestBody" in operations["post"]:
            schema = operations["post"]["requestBody"]["content"]["application/json"]["schema"]["$ref"].split("/")[-1]
            fields = document["components"]["schemas"][schema]["properties"]
            longest[path] = json.dumps(
                {name: "\U0001f511" * (field.get("maxLength") or field["anyOf"][0]["maxLength"]) for name, field in fields.items()}
            )
    assert len(longest) == 10, sorted(longest)
    assert max(map(len, longest.values())) < 64 * 1024


def test_an_administrator_who_sets_a_password_does_not_stand_in_the_line(stack: _Stack, line: Callable[..., Any]) -> None:
    """A rush of sign-ins may not make the app refuse its administrator."""
    queue = line(longest_wait=0.1)
    headers = _bearer(stack.administrator, Roles.ADMIN)

    async def main() -> list[int]:
        async with queue.turn(_quiet_request()), asyncio.timeout(_PATIENCE):
            opened = await _call(stack.app, "/api/v1/users/", {"email": "new@example.test", "password": _PASSWORD}, headers=headers)
            reset = await _call(stack.app, f"/api/v1/users/{stack.member}/reset-password", {"password": _PASSWORD}, headers=headers)
        return [opened.status_code, reset.status_code]

    assert asyncio.run(main()) == [201, 200]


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
