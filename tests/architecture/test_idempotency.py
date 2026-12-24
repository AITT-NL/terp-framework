"""Idempotency keys: replayed retries, fail-closed store, boot guard, default unchanged.

Covers the kernel side of the quadruple (shaped like the throttle-/cache-store suites,
ADR 0036 / ADR 0077): the in-memory default's claim/replay/expiry semantics, the
``IdempotencyMiddleware`` request flow end-to-end through ``create_app`` (replay,
mismatch, in-flight, invalid key, fail-closed store errors, at-least-once fallbacks),
and the ``create_app(idempotency_store=…, require_shared_idempotency_store=…)``
wiring — including the fail-closed boot refusal of an unmarked per-instance store.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from starlette.background import BackgroundTask
from starlette.responses import JSONResponse, Response
from terp.capabilities.redis import RedisIdempotencyStore
from terp.core import (
    AuditPolicy,
    BeginOutcome,
    BootError,
    ControlPlane,
    CorsPolicy,
    IdempotencyStore,
    InMemoryIdempotencyStore,
    ModuleSpec,
    Policy,
    route_policy,
    idempotent_replay,
    SecurityConfig,
    StoredResponse,
    create_app,
    is_shared_idempotency_store,
    mark_shared_idempotency_store,
)
from terp.core.config import settings
from terp.core._internal.middleware import IdempotencyMiddleware

from .test_redis_stores import _FakeRedis
from .test_request_layers import Caller
from .test_structured_logs import captured

_RESPONSE = StoredResponse(status_code=201, headers=(("content-type", "application/json"),), body=b"{}")


class _PassThrough(IdempotencyStore):
    """Exercises the abstract bodies via ``super()`` (they are no-ops/None)."""

    def begin(self, key: str, fingerprint: str, *, ttl_seconds: int) -> BeginOutcome:
        super().begin(key, fingerprint, ttl_seconds=ttl_seconds)
        return BeginOutcome(state="started", lease="lease")

    def complete(
        self, key: str, lease: str, response: StoredResponse, *, ttl_seconds: int
    ) -> None:
        super().complete(key, lease, response, ttl_seconds=ttl_seconds)

    def release(self, key: str, lease: str) -> None:
        super().release(key, lease)


# --------------------------------------------------------------------------- #
# InMemoryIdempotencyStore — the safe default
# --------------------------------------------------------------------------- #
def test_in_memory_begin_complete_replay_lifecycle() -> None:
    store = InMemoryIdempotencyStore()
    first = store.begin("k", "fp", ttl_seconds=60)
    assert first.state == "started"
    assert first.lease is not None
    # While executing, a duplicate is in-flight; a different request is a mismatch.
    assert store.begin("k", "fp", ttl_seconds=60).state == "in_flight"
    assert store.begin("k", "other-fp", ttl_seconds=60).state == "mismatch"
    store.complete("k", first.lease, _RESPONSE, ttl_seconds=60)
    replay = store.begin("k", "fp", ttl_seconds=60)
    assert replay.state == "replay"
    assert replay.response == _RESPONSE
    # A completed key under a different fingerprint is still a mismatch, never a replay.
    assert store.begin("k", "other-fp", ttl_seconds=60).state == "mismatch"


def test_in_memory_release_lets_a_retry_re_execute() -> None:
    store = InMemoryIdempotencyStore()
    first = store.begin("k", "fp", ttl_seconds=60)
    assert first.lease is not None
    store.release("k", first.lease)
    assert store.begin("k", "fp", ttl_seconds=60).state == "started"


def test_in_memory_release_and_complete_are_lease_guarded() -> None:
    store = InMemoryIdempotencyStore()
    first = store.begin("k", "fp", ttl_seconds=60)
    assert first.lease is not None
    store.release("k", "stale-lease")  # a stale release is a no-op…
    assert store.begin("k", "fp", ttl_seconds=60).state == "in_flight"
    store.complete("k", "stale-lease", _RESPONSE, ttl_seconds=60)  # …and so is a stale complete
    assert store.begin("k", "fp", ttl_seconds=60).state == "in_flight"
    store.release("absent", "lease")  # releasing an absent key never raises
    store.complete("absent", "lease", _RESPONSE, ttl_seconds=60)  # completing one neither


def test_in_memory_entries_expire_on_access() -> None:
    now = [0.0]
    store = InMemoryIdempotencyStore(clock=lambda: now[0])
    first = store.begin("k", "fp", ttl_seconds=10)
    assert first.lease is not None
    store.complete("k", first.lease, _RESPONSE, ttl_seconds=10)
    now[0] = 10  # replay TTL elapsed → the retry re-executes (at-least-once)
    assert store.begin("k", "fp", ttl_seconds=10).state == "started"


def test_in_memory_stale_lease_after_expiry_cannot_clobber_a_new_claim() -> None:
    now = [0.0]
    store = InMemoryIdempotencyStore(clock=lambda: now[0])
    first = store.begin("k", "fp", ttl_seconds=10)
    assert first.lease is not None
    now[0] = 10  # the execution claim expired mid-flight…
    second = store.begin("k", "fp", ttl_seconds=10)
    assert second.state == "started"  # …and a retry re-claimed the key
    store.complete("k", first.lease, _RESPONSE, ttl_seconds=60)  # the slow finisher is stale
    assert store.begin("k", "fp", ttl_seconds=10).state == "in_flight"  # new claim untouched


def test_in_memory_sweeps_expired_entries_interval_gated() -> None:
    now = [0.0]
    store = InMemoryIdempotencyStore(clock=lambda: now[0])
    store.begin("old", "fp", ttl_seconds=1)  # first begin sweeps; the gate closes
    now[0] = 0.5
    store.begin("young", "fp", ttl_seconds=60)  # inside the gate → no scan
    now[0] = 2  # "old" expired and the gate reopened
    store.begin("later", "fp", ttl_seconds=60)  # → sweep drops "old"
    assert "old" not in store._entries
    assert "young" in store._entries


def test_in_memory_expired_entry_is_dropped_on_access_even_inside_the_sweep_gate() -> None:
    now = [0.0]
    store = InMemoryIdempotencyStore(clock=lambda: now[0])
    store.begin("k", "fp", ttl_seconds=1)
    store._next_sweep_at = 100.0  # hold the gate closed so the sweep cannot run
    now[0] = 5  # "k" is expired…
    assert store.begin("k", "fp", ttl_seconds=60).state == "started"  # …per-key expiry drops it


def test_in_memory_overflow_evicts_the_soonest_expiring_entry() -> None:
    now = [0.0]
    store = InMemoryIdempotencyStore(max_entries=2, clock=lambda: now[0])
    store.begin("soon", "fp", ttl_seconds=10)
    store.begin("late", "fp", ttl_seconds=100)
    store.begin("new", "fp", ttl_seconds=100)  # full → "soon" is evicted
    assert "soon" not in store._entries
    assert {"late", "new"} <= set(store._entries)


def test_in_memory_reset_drops_all_entries() -> None:
    store = InMemoryIdempotencyStore()
    store.begin("k", "fp", ttl_seconds=60)
    store.reset()
    assert store.begin("k", "fp", ttl_seconds=60).state == "started"


def test_in_memory_validates_its_inputs() -> None:
    with pytest.raises(ValueError, match="positive max_entries"):
        InMemoryIdempotencyStore(max_entries=0)
    store = InMemoryIdempotencyStore()
    with pytest.raises(ValueError, match="positive ttl_seconds"):
        store.begin("k", "fp", ttl_seconds=0)
    with pytest.raises(ValueError, match="positive ttl_seconds"):
        store.complete("k", "lease", _RESPONSE, ttl_seconds=-1)


def test_abstract_bodies_are_callable() -> None:
    store = _PassThrough()
    assert store.begin("k", "fp", ttl_seconds=1).state == "started"
    store.complete("k", "lease", _RESPONSE, ttl_seconds=1)
    store.release("k", "lease")


# --------------------------------------------------------------------------- #
# The shared-store boot marker
# --------------------------------------------------------------------------- #
def test_shared_marker_roundtrip() -> None:
    store = InMemoryIdempotencyStore()
    assert is_shared_idempotency_store(store) is False
    assert is_shared_idempotency_store(None) is False
    marked = mark_shared_idempotency_store(store)
    assert marked is store
    assert is_shared_idempotency_store(store) is True


# --------------------------------------------------------------------------- #
# IdempotencyMiddleware — end-to-end through create_app
# --------------------------------------------------------------------------- #
def _authorize_public_fixture() -> None:
    """This fixture discloses only an execution counter; its public policy is complete."""


def _build_client(store: IdempotencyStore) -> tuple[TestClient, list[int]]:
    """A tiny app whose POST/DELETE handlers count their executions."""
    router = APIRouter()
    executions: list[int] = []

    @router.post("/things", response_model=dict)
    @route_policy(Policy.public_write(reason="a fixture that probes this route without a token"))
    @idempotent_replay(authorize=_authorize_public_fixture)
    def create_thing(payload: dict) -> dict:
        executions.append(1)
        return {"execution": len(executions)}

    @router.put("/things", response_model=dict)
    @route_policy(Policy.public_write(reason="a fixture that probes this route without a token"))
    @idempotent_replay(authorize=_authorize_public_fixture)
    def replace_thing(payload: dict) -> dict:
        executions.append(1)
        return {"execution": len(executions)}

    @router.patch("/things", response_model=dict)
    @route_policy(Policy.public_write(reason="a fixture that probes this route without a token"))
    @idempotent_replay(authorize=_authorize_public_fixture)
    def update_thing(payload: dict) -> dict:
        executions.append(1)
        return {"execution": len(executions)}

    @router.post("/broken", response_model=dict)
    @route_policy(Policy.public_write(reason="a fixture that probes this route without a token"))
    def broken(payload: dict) -> dict:
        executions.append(1)
        raise RuntimeError("boom")

    @router.delete("/things", response_model=dict)
    @route_policy(Policy.public_write(reason="a fixture that probes this route without a token"))
    @idempotent_replay(authorize=_authorize_public_fixture)
    def delete_thing() -> dict:
        executions.append(1)
        return {"execution": len(executions)}

    @router.post("/mailed", response_model=None)
    @route_policy(Policy.public_write(reason="a fixture that probes this route without a token"))
    @idempotent_replay(authorize=_authorize_public_fixture)
    def mailed() -> Response:
        """The first time, the work after the answer fails."""
        executions.append(1)

        def mail() -> None:
            if len(executions) == 1:
                raise RuntimeError("the mail did not go")

        return JSONResponse({"execution": len(executions)}, background=BackgroundTask(mail))

    spec = ModuleSpec(
        name="probe", router=router, policy=Policy.public_write(reason="idempotency test")
    )
    app = create_app([spec], idempotency_store=store)
    return TestClient(app, raise_server_exceptions=False), executions


def test_a_request_without_the_header_is_untouched() -> None:
    client, executions = _build_client(InMemoryIdempotencyStore())
    assert client.post("/api/v1/probe/things", json={}).json() == {"execution": 1}
    assert client.post("/api/v1/probe/things", json={}).json() == {"execution": 2}
    assert len(executions) == 2


def test_a_retry_with_the_same_key_replays_without_re_executing() -> None:
    client, executions = _build_client(InMemoryIdempotencyStore())
    headers = {"Idempotency-Key": "key-1"}
    first = client.post("/api/v1/probe/things", headers=headers, json={"a": 1})
    retry = client.post("/api/v1/probe/things", headers=headers, json={"a": 1})
    assert first.status_code == retry.status_code == 200
    assert first.json() == retry.json() == {"execution": 1}
    assert len(executions) == 1
    assert "idempotency-replayed" not in first.headers
    assert retry.headers["idempotency-replayed"] == "true"
    # The replay carries the app's own headers but a *fresh* request id.
    assert retry.headers["content-type"] == first.headers["content-type"]
    assert retry.headers["x-request-id"] != first.headers["x-request-id"]


def test_delete_requests_are_deduplicated_too() -> None:
    client, executions = _build_client(InMemoryIdempotencyStore())
    headers = {"Idempotency-Key": "key-del"}
    assert client.delete("/api/v1/probe/things", headers=headers).json() == {"execution": 1}
    assert client.delete("/api/v1/probe/things", headers=headers).json() == {"execution": 1}
    assert len(executions) == 1


@pytest.mark.parametrize("method", ["put", "patch"])
def test_all_unsafe_methods_are_deduplicated(method: str) -> None:
    client, executions = _build_client(InMemoryIdempotencyStore())
    headers = {"Idempotency-Key": f"key-{method}"}
    first = getattr(client, method)("/api/v1/probe/things", headers=headers, json={"a": 1})
    retry = getattr(client, method)("/api/v1/probe/things", headers=headers, json={"a": 1})
    assert first.json() == retry.json() == {"execution": 1}
    assert len(executions) == 1


def test_key_reuse_for_a_different_request_is_a_typed_422() -> None:
    client, _ = _build_client(InMemoryIdempotencyStore())
    headers = {"Idempotency-Key": "key-2"}
    assert client.post("/api/v1/probe/things", headers=headers, json={"a": 1}).status_code == 200
    changed_body = client.post("/api/v1/probe/things", headers=headers, json={"a": 2})
    assert changed_body.status_code == 422
    assert changed_body.json()["code"] == "idempotency_key_mismatch"
    changed_path = client.delete("/api/v1/probe/things", headers=headers)
    assert changed_path.status_code == 422
    assert changed_path.json()["code"] == "idempotency_key_mismatch"


def test_key_reuse_for_a_different_query_string_is_a_typed_422() -> None:
    client, _ = _build_client(InMemoryIdempotencyStore())
    headers = {"Idempotency-Key": "key-query"}
    first = client.post("/api/v1/probe/things?variant=a", headers=headers, json={})
    changed_query = client.post("/api/v1/probe/things?variant=b", headers=headers, json={})
    assert first.status_code == 200
    assert changed_query.status_code == 422
    assert changed_query.json()["code"] == "idempotency_key_mismatch"


def test_the_key_is_scoped_to_the_presented_credential() -> None:
    client, executions = _build_client(InMemoryIdempotencyStore())
    key = {"Idempotency-Key": "shared-key"}
    token_a = "-".join(["credential", "a"])
    token_b = "-".join(["credential", "b"])
    caller_a = {**key, "Authorization": token_a}
    caller_b = {**key, "Authorization": token_b}
    a = client.post("/api/v1/probe/things", headers=caller_a, json={})
    b = client.post("/api/v1/probe/things", headers=caller_b, json={})
    # Different callers never share a replay — caller B's identical request re-executes.
    assert a.json() == {"execution": 1}
    assert b.json() == {"execution": 2}
    assert len(executions) == 2


def test_the_key_is_scoped_to_a_cookie_credential_too() -> None:
    """A cookie-authenticated route must not share one key namespace across callers.

    The scoping used to read ``Authorization`` alone, which is correct only while every
    authenticated route is bearer-authenticated. A route that authenticates by cookie
    sends no such header, so two callers hashed to the same key — and on a route with
    no body and no query (a refresh endpoint is exactly that shape) the request
    fingerprint matched as well, so the second caller was served the first caller's
    stored response. Here that response carries an execution counter; on the route this
    models it carries an access token.

    Asserted with no ``Authorization`` at all, because that is the case that was broken:
    adding a bearer would hide the defect behind the half that already worked.
    """
    client, executions = _build_client(InMemoryIdempotencyStore())
    key = {"Idempotency-Key": "shared-key"}
    caller_a = {**key, "Cookie": "terp_refresh=session-a"}
    caller_b = {**key, "Cookie": "terp_refresh=session-b"}
    a = client.post("/api/v1/probe/things", headers=caller_a, json={})
    b = client.post("/api/v1/probe/things", headers=caller_b, json={})
    assert a.json() == {"execution": 1}
    assert b.json() == {"execution": 2}
    assert len(executions) == 2


def test_one_cookie_caller_still_replays_its_own_retry() -> None:
    """Scoping harder must not cost the guarantee: the same caller still gets a replay."""
    client, executions = _build_client(InMemoryIdempotencyStore())
    headers = {"Idempotency-Key": "same-key", "Cookie": "terp_refresh=session-a"}
    first = client.post("/api/v1/probe/things", headers=headers, json={})
    retry = client.post("/api/v1/probe/things", headers=headers, json={})
    assert first.json() == retry.json() == {"execution": 1}
    assert retry.headers["Idempotency-Replayed"] == "true"
    assert len(executions) == 1


def test_a_malformed_key_is_a_typed_400() -> None:
    client, executions = _build_client(InMemoryIdempotencyStore())
    for bad in ("bad key!", "x" * 129, ""):
        response = client.post(
            "/api/v1/probe/things", headers={"Idempotency-Key": bad}, json={}
        )
        assert response.status_code == 400
        assert response.json()["code"] == "invalid_idempotency_key"
    assert executions == []


def test_a_concurrent_duplicate_is_a_typed_409() -> None:
    class _InFlight(InMemoryIdempotencyStore):
        def begin(self, key: str, fingerprint: str, *, ttl_seconds: int) -> BeginOutcome:
            return BeginOutcome(state="in_flight")

    client, executions = _build_client(_InFlight())
    response = client.post(
        "/api/v1/probe/things", headers={"Idempotency-Key": "key-3"}, json={}
    )
    assert response.status_code == 409
    assert response.json()["code"] == "idempotency_in_flight"
    assert response.headers["retry-after"] == "1"
    assert executions == []


def test_a_failing_store_fails_closed_with_a_typed_503() -> None:
    class _Broken(InMemoryIdempotencyStore):
        def begin(self, key: str, fingerprint: str, *, ttl_seconds: int) -> BeginOutcome:
            raise RuntimeError("store down")

    client, executions = _build_client(_Broken())
    response = client.post(
        "/api/v1/probe/things", headers={"Idempotency-Key": "key-4"}, json={}
    )
    assert response.status_code == 503
    assert response.json()["code"] == "idempotency_unavailable"
    assert executions == []  # the mutation never ran without the dedup claim


def test_a_raising_handler_releases_the_key_so_a_retry_re_executes() -> None:
    client, executions = _build_client(InMemoryIdempotencyStore())
    headers = {"Idempotency-Key": "key-5"}
    first = client.post("/api/v1/probe/broken", headers=headers, json={})
    assert first.status_code == 500
    retry = client.post("/api/v1/probe/broken", headers=headers, json={})
    assert retry.status_code == 500
    assert "idempotency-replayed" not in retry.headers
    assert len(executions) == 2  # at-least-once: the failure is never replayed


# --------------------------------------------------------------------------- #
# The key is settled when the answer is complete, not when the request is over
# --------------------------------------------------------------------------- #
_STORES = pytest.mark.parametrize(
    "new_store",
    [InMemoryIdempotencyStore, lambda: RedisIdempotencyStore(_FakeRedis())],
    ids=["in-memory", "redis"],
)


class _AsksAgain(Caller):
    """A client that sends its request again in the moment the answer is complete."""

    def __init__(self, app: object, path: str, **request: object) -> None:
        super().__init__(path, **request)
        self._app, self._again = app, Caller(path, **request)
        self.retry: Caller | None = None

    async def _send(self, message: dict) -> None:
        await super()._send(message)
        if self.was_told_it_is_over:
            self.retry = await self._again.asks(self._app)


_KEYED = {
    "method": "POST",
    "headers": {"idempotency-key": "key-6", "content-type": "application/json"},
    "body": b"{}",
}


@_STORES
def test_a_retry_sent_as_soon_as_the_answer_is_complete_gets_it_again(
    new_store: Callable[[], IdempotencyStore],
) -> None:
    client, executions = _build_client(new_store())

    async def main() -> Caller:
        return await _AsksAgain(client.app, "/api/v1/probe/things", **_KEYED).asks(client.app)

    first = asyncio.run(main())
    assert (first.raised, first.status, first.body) == (None, 200, b'{"execution":1}')
    assert first.retry is not None
    assert (first.retry.status, first.retry.body) == (200, b'{"execution":1}')
    assert ("idempotency-replayed", "true") in first.retry.headers
    assert executions == [1]


@_STORES
def test_work_after_the_answer_that_fails_gives_the_key_back(
    new_store: Callable[[], IdempotencyStore],
) -> None:
    client, executions = _build_client(new_store())
    headers = {"Idempotency-Key": "key-7"}
    first = client.post("/api/v1/probe/mailed", headers=headers)
    again = client.post("/api/v1/probe/mailed", headers=headers)
    assert (first.json(), again.json()) == ({"execution": 1}, {"execution": 2})
    kept = client.post("/api/v1/probe/mailed", headers=headers)
    assert (kept.json(), kept.headers["idempotency-replayed"]) == ({"execution": 2}, "true")


def test_a_store_that_fails_when_the_answer_is_there_does_not_cost_the_client_the_answer() -> None:
    class _FailsLate(InMemoryIdempotencyStore):
        def complete(
            self, key: str, lease: str, response: StoredResponse, *, ttl_seconds: int
        ) -> None:
            raise ConnectionError("store down")

    client, executions = _build_client(_FailsLate())

    async def main() -> Caller:
        return await Caller("/api/v1/probe/things", **_KEYED).asks(client.app)

    with captured() as lines:
        got = asyncio.run(main())
    assert (got.status, got.body, got.was_told_it_is_over) == (200, b'{"execution":1}', True)
    assert isinstance(got.raised, ConnectionError), "the server is told"
    (error,) = [line for line in lines if line.get("event") == "error.unhandled"]
    assert error["error"]["type"] == "ConnectionError"


@pytest.mark.parametrize(
    ("status", "limit", "settled"),
    [(200, 100, [True]), (502, 100, []), (499, 100, []), (200, 8, [])],
    ids=["kept", "server-error", "client-left", "too-large"],
)
def test_the_key_is_settled_before_the_last_part_goes_out(
    status: int, limit: int, settled: list[bool]
) -> None:
    """An answer that is not kept gives its key back at the same moment."""
    store = InMemoryIdempotencyStore()
    middleware = IdempotencyMiddleware(
        _echo_app(status=status, body=b"chunk", chunks=2), store=store, max_stored_response_bytes=limit
    )
    states: list[list[bool]] = []

    async def receive() -> dict:
        return {"type": "http.request", "body": b"{}"}

    async def send(message: dict) -> None:
        states.append([entry.done for entry in store._entries.values()])

    asyncio.run(middleware(_http_scope(), receive, send))
    assert states == [[False], [False], settled]
    assert [entry.done for entry in store._entries.values()] == settled


# --------------------------------------------------------------------------- #
# IdempotencyMiddleware — ASGI edge cases (raw invocation)
# --------------------------------------------------------------------------- #
def _run_middleware(
    middleware: IdempotencyMiddleware,
    scope: dict,
    inbound: list[dict],
) -> list[dict]:
    """Drive *middleware* with scripted receive messages; return the sent messages."""
    sent: list[dict] = []
    pending = list(inbound)

    async def receive() -> dict:
        return pending.pop(0)

    async def send(message: dict) -> None:
        sent.append(message)

    asyncio.run(middleware(scope, receive, send))
    return sent


def _http_scope(method: str = "POST", key: bytes = b"key") -> dict:
    return {
        "type": "http",
        "method": method,
        "path": "/api/v1/probe/things",
        "headers": [(b"idempotency-key", key)],
    }


def _echo_app(
    *, status: int = 200, body: bytes = b"ok", chunks: int = 1, send_response: bool = True
) -> Callable:
    async def app(scope: dict, receive: Callable, send: Callable) -> None:
        while True:  # drain the request body like a real handler
            message = await receive()
            if message["type"] != "http.request" or not message.get("more_body", False):
                break
        if not send_response:
            return
        await send({"type": "http.response.start", "status": status, "headers": []})
        for index in range(chunks):
            await send(
                {
                    "type": "http.response.body",
                    "body": body,
                    "more_body": index < chunks - 1,
                }
            )

    return app


def test_non_http_scopes_pass_through() -> None:
    seen: list[str] = []

    async def app(scope: dict, receive: Callable, send: Callable) -> None:
        seen.append(scope["type"])

    middleware = IdempotencyMiddleware(app, store=InMemoryIdempotencyStore())
    asyncio.run(middleware({"type": "lifespan"}, None, None))
    assert seen == ["lifespan"]


def test_safe_methods_pass_through_even_with_the_header() -> None:
    store = InMemoryIdempotencyStore()
    middleware = IdempotencyMiddleware(_echo_app(), store=store)
    sent = _run_middleware(
        middleware, _http_scope(method="GET"), [{"type": "http.request", "body": b""}]
    )
    assert sent[0]["status"] == 200
    assert store._entries == {}  # no claim was made


def test_a_chunked_request_body_is_buffered_and_replayed_to_the_app() -> None:
    store = InMemoryIdempotencyStore()
    middleware = IdempotencyMiddleware(_echo_app(), store=store)
    inbound = [
        {"type": "http.request", "body": b"part-1", "more_body": True},
        {"type": "http.request", "body": b"part-2", "more_body": False},
    ]
    sent = _run_middleware(middleware, _http_scope(), inbound)
    assert sent[0]["status"] == 200
    assert len(store._entries) == 1  # claimed, executed, and completed
    entry = next(iter(store._entries.values()))
    assert entry.done is True


def test_header_matching_is_case_insensitive() -> None:
    store = InMemoryIdempotencyStore()
    middleware = IdempotencyMiddleware(_echo_app(), store=store)
    scope = _http_scope()
    scope["headers"] = [(b"Idempotency-Key", b"case-key")]
    sent = _run_middleware(middleware, scope, [{"type": "http.request", "body": b"{}"}])
    assert sent[0]["status"] == 200
    assert len(store._entries) == 1


def test_an_over_large_request_body_is_a_typed_413() -> None:
    store = InMemoryIdempotencyStore()
    middleware = IdempotencyMiddleware(_echo_app(), store=store, max_body_bytes=4)
    sent = _run_middleware(
        middleware, _http_scope(), [{"type": "http.request", "body": b"too big"}]
    )
    assert sent[0]["status"] == 413
    assert b"idempotency_body_too_large" in sent[1]["body"]
    assert store._entries == {}


def test_the_body_cap_follows_a_mount_declared_request_size() -> None:
    """A mount that declares a larger ``max_request_bytes`` raises this cap with it.

    The defect this pins: the buffer's cap was a constructor default of 1 MiB that the
    composition root never passed, so an endpoint whose declared allowance was larger
    passed the outer size limiter and was then refused one layer in — the documented
    lever appeared to work and the request still failed. Now both bounds resolve the
    same prefix map, so the declaration means one thing.
    """
    store = InMemoryIdempotencyStore()
    middleware = IdempotencyMiddleware(
        _echo_app(),
        store=store,
        max_body_bytes=4,
        overrides={"/api/v1/probe": 64},
    )

    # The mount's own allowance applies: a body over the global cap is accepted.
    sent = _run_middleware(
        middleware, _http_scope(), [{"type": "http.request", "body": b"well over four"}]
    )
    assert sent[0]["status"] == 200

    # A path outside the mount keeps the global cap, and the 413 names that cap.
    outside = _http_scope()
    outside["path"] = "/api/v1/other/things"
    sent = _run_middleware(
        middleware, outside, [{"type": "http.request", "body": b"well over four"}]
    )
    assert sent[0]["status"] == 413
    assert b"4 bytes" in sent[1]["body"]


def test_a_disconnect_mid_body_never_executes_without_a_dedup_claim() -> None:
    store = InMemoryIdempotencyStore()
    middleware = IdempotencyMiddleware(_echo_app(), store=store)
    inbound = [
        {"type": "http.request", "body": b"partial", "more_body": True},
        {"type": "http.disconnect"},
    ]
    sent = _run_middleware(middleware, _http_scope(), inbound)
    assert sent == []  # The disconnected client receives nothing; the app never ran.
    assert store._entries == {}


def test_a_5xx_response_is_released_not_replayed() -> None:
    store = InMemoryIdempotencyStore()
    middleware = IdempotencyMiddleware(_echo_app(status=502), store=store)
    _run_middleware(middleware, _http_scope(), [{"type": "http.request", "body": b"{}"}])
    assert store._entries == {}  # released → a retry re-executes


@pytest.mark.parametrize(("status", "kept"), [(422, True), (499, False)])
def test_a_refusal_answers_a_key_and_a_client_that_left_does_not(status: int, kept: bool) -> None:
    """A retry gets the same refusal again. A 499 says that the client left before anything was
    done for it, so its retry is the first execution."""
    store = InMemoryIdempotencyStore()
    middleware = IdempotencyMiddleware(_echo_app(status=status), store=store)
    _run_middleware(middleware, _http_scope(), [{"type": "http.request", "body": b"{}"}])
    assert [entry.done for entry in store._entries.values()] == ([True] if kept else [])


def test_an_over_large_response_is_released_not_replayed() -> None:
    store = InMemoryIdempotencyStore()
    middleware = IdempotencyMiddleware(
        _echo_app(body=b"chunk", chunks=3), store=store, max_stored_response_bytes=8
    )
    sent = _run_middleware(middleware, _http_scope(), [{"type": "http.request", "body": b"{}"}])
    assert [m["body"] for m in sent if m["type"] == "http.response.body"] == [b"chunk"] * 3
    assert store._entries == {}  # too large to store → at-least-once fallback


def test_a_response_that_never_completes_is_released() -> None:
    store = InMemoryIdempotencyStore()
    middleware = IdempotencyMiddleware(_echo_app(send_response=False), store=store)
    sent = _run_middleware(middleware, _http_scope(), [{"type": "http.request", "body": b"{}"}])
    assert sent == []  # the app sent nothing…
    assert store._entries == {}  # …so nothing was stored


def test_the_replayed_receive_delegates_past_the_buffered_body() -> None:
    """An app that keeps listening after the body (e.g. for a disconnect) still can."""
    seen: list[str] = []

    async def listening_app(scope: dict, receive: Callable, send: Callable) -> None:
        await receive()  # the buffered body message
        seen.append((await receive())["type"])  # delegated to the real channel
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    store = InMemoryIdempotencyStore()
    middleware = IdempotencyMiddleware(listening_app, store=store)
    inbound = [{"type": "http.request", "body": b"{}"}, {"type": "http.disconnect"}]
    _run_middleware(middleware, _http_scope(), inbound)
    assert seen == ["http.disconnect"]


# --------------------------------------------------------------------------- #
# create_app wires the seam (fail-closed guard; default unchanged)
# --------------------------------------------------------------------------- #
def _spec() -> ModuleSpec:
    router = APIRouter()

    @router.get("/ping", response_model=str)
    @route_policy(Policy.public(reason="a fixture that probes this route without a token"))
    def ping() -> str:
        return "pong"

    return ModuleSpec(
        name="probe", router=router, policy=Policy.public(reason="idempotency test")
    )


def test_create_app_uses_the_supplied_idempotency_store() -> None:
    store = InMemoryIdempotencyStore()
    client, _ = _build_client(store)
    client.post("/api/v1/probe/things", headers={"Idempotency-Key": "key-9"}, json={})
    assert len(store._entries) == 1  # the wired store holds the completed claim


def test_create_app_without_a_store_defaults_to_in_memory() -> None:
    create_app([_spec()])  # boots — the per-instance default needs no wiring


def test_boot_refuses_an_unmarked_store_when_a_shared_one_is_required() -> None:
    # Fail closed: a multi-instance promise with a per-instance backend refuses to boot…
    with pytest.raises(BootError, match="require_shared_idempotency_store"):
        create_app(
            [_spec()],
            idempotency_store=InMemoryIdempotencyStore(),
            require_shared_idempotency_store=True,
        )
    with pytest.raises(BootError, match="require_shared_idempotency_store"):
        create_app([_spec()], require_shared_idempotency_store=True)  # …and so does none at all.


class _ReachableIdempotency(InMemoryIdempotencyStore):
    """A store standing in for a shared one, which says how readiness reaches it (ADR 0191)."""

    def ping(self) -> None:
        return None


def test_boot_accepts_a_marked_shared_store() -> None:
    shared = mark_shared_idempotency_store(_ReachableIdempotency())
    create_app([_spec()], idempotency_store=shared, require_shared_idempotency_store=True)


def _prod_plane() -> ControlPlane:
    # Security/audit made explicitly production-safe so only the idempotency store
    # can produce output � isolating the control under test.
    return ControlPlane(
        security=SecurityConfig(cors=CorsPolicy.disabled(reason="api only")),
        audit=AuditPolicy.disabled(reason="trail not required for this probe"),
    )


def test_production_says_out_loud_that_dedup_is_per_worker(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The opt-in guard is right, but its absence must not be silent.

    A per-instance store is *correct* for a single production instance, so boot cannot
    refuse it outright. What it can do is state the property it is running with: scaling
    to a second replica turns "this mutation runs once" into "once per worker a retry
    lands on", and the only symptom is duplicate rows with nothing to connect them back
    to the --scale that caused them.
    """
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    with caplog.at_level("WARNING", logger="terp.core"):
        create_app([_spec()], control_plane=_prod_plane())
    message = "\n".join(record.getMessage() for record in caplog.records)
    assert "PER WORKER" in message
    # It names the way out, not just the condition.
    assert "require_shared_idempotency_store=True" in message


def test_a_shared_store_in_production_warns_about_nothing(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A deployment that already holds the guarantee must not be nagged about it.

    A warning that fires when the thing it warns about is not true is how a log line
    stops being read at all.
    """
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    shared = mark_shared_idempotency_store(InMemoryIdempotencyStore())
    with caplog.at_level("WARNING", logger="terp.core"):
        create_app([_spec()], idempotency_store=shared, control_plane=_prod_plane())
    message = "\n".join(r.getMessage() for r in caplog.records)
    # Named by its own subject rather than by the shared "PER WORKER" phrase: the
    # throttle store has the same warning and this app does not wire a shared one, so
    # matching the phrase alone would assert that the *other* seam stayed quiet too.
    assert "idempotency keys are deduplicated PER WORKER" not in message


def test_development_is_not_warned_about_a_deployment_property(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Local runs are single-process by definition; the warning would be pure noise."""
    with caplog.at_level("WARNING", logger="terp.core"):
        create_app([_spec()])
    assert "PER WORKER" not in "\n".join(r.getMessage() for r in caplog.records)


def test_bare_asgi_replay_fails_closed_without_invoking_the_app() -> None:
    store = InMemoryIdempotencyStore()
    middleware = IdempotencyMiddleware(_echo_app(), store=store)
    inbound = [{"type": "http.request", "body": b"{}"}]
    assert _run_middleware(middleware, _http_scope(), inbound)[0]["status"] == 200
    for _ in range(2):
        denied = _run_middleware(middleware, _http_scope(), inbound)
        assert denied[0]["status"] == 409
        assert b"idempotency_replay_not_authorized" in denied[1]["body"]
    assert next(iter(store._entries.values())).done


def test_async_nested_route_and_repeated_composition_keep_replay_authorization() -> None:
    nested, parent = APIRouter(), APIRouter()
    effects, authorizations = [], []

    async def authorize():
        authorizations.append(True)

    @nested.post("/effect", response_model=dict)
    @route_policy(Policy.public_write(reason="public counter fixture"))
    @idempotent_replay(authorize=authorize)
    async def effect() -> dict:
        effects.append(True)
        return {"execution": len(effects)}

    parent.include_router(nested, prefix="/nested")
    spec = ModuleSpec(name="probe", router=parent, policy=Policy.public_write(reason="public counter"))
    create_app([spec], discover_capabilities=False)
    app = create_app([spec], discover_capabilities=False)
    with TestClient(app) as client:
        headers = {"Idempotency-Key": "nested"}
        first = client.post("/api/v1/probe/nested/effect", headers=headers)
        retry = client.post("/api/v1/probe/nested/effect", headers=headers)
    assert first.json() == retry.json() == {"execution": 1}
    assert retry.headers["idempotency-replayed"] == "true"
    assert len(effects) == 1
    assert len(authorizations) == 2


def test_replay_declarations_reject_ambiguous_or_unsupported_shapes() -> None:
    from terp.core import no_idempotency
    from terp.core._internal.idempotency_replay import prepare_idempotency_route

    with pytest.raises(TypeError, match="authorization dependency"):
        idempotent_replay(authorize=None)

    def ordinary():
        return {}

    with pytest.raises(ValueError, match="mutually exclusive"):
        idempotent_replay(authorize=_authorize_public_fixture)(no_idempotency(ordinary))

    def other():
        return {}

    with pytest.raises(ValueError, match="mutually exclusive"):
        no_idempotency(idempotent_replay(authorize=_authorize_public_fixture)(other))

    @idempotent_replay(authorize=_authorize_public_fixture)
    def streaming():
        yield {}

    router = APIRouter()
    router.post("/stream", response_model=dict)(streaming)
    with pytest.raises(ValueError, match="streaming generator"):
        prepare_idempotency_route(router.routes[0])


def test_credential_endpoints_refuse_keys_before_any_credential_callback() -> None:
    import secrets
    import uuid

    from terp.capabilities.auth import AUTH_OPERATIONS, build_login_module
    from terp.capabilities.mfa import MFA_OPERATIONS, build_mfa_module
    from terp.capabilities.oidc import OIDC_OPERATIONS, OIDCProviderConfig, build_oidc_module
    from terp.capabilities.realtime import REALTIME_OPERATIONS, module as realtime_module
    from terp.core import OperationCatalog, Principal, Roles

    calls = []

    def credential_callback(*args, **kwargs):
        calls.append(True)
        raise AssertionError("credential callback must not execute with Idempotency-Key")

    module = build_login_module(
        credential_callback,
        authenticate_client=credential_callback,
        service_token_version_resolver=credential_callback,
        refresh_issuer=credential_callback,
        refresh_rotator=credential_callback,
        refresh_revoker=credential_callback,
        principal_resolver=credential_callback,
        revoke_sessions=credential_callback,
    )
    app = create_app(
        [module, build_mfa_module(), realtime_module, build_oidc_module(
            [OIDCProviderConfig(
                name="provider", issuer="https://identity.example.test",
                client_id="browser", client_secret=secrets.token_urlsafe(32),
                redirect_uri="https://application.example.test/callback",
            )], credential_callback,
        )], discover_capabilities=False,
        principal_provider=lambda: Principal(uuid.uuid4(), Roles.EDITOR),
        control_plane=ControlPlane(operations=OperationCatalog(operations=(
            *AUTH_OPERATIONS, *MFA_OPERATIONS, *OIDC_OPERATIONS, *REALTIME_OPERATIONS,
        ))),
    )
    with TestClient(app) as client:
        for path, payload in (
            ("auth/login", {"email": "credential@example.test", "password": "unused passphrase"}),
            ("auth/token", {"client_id": "integration", "client_secret": "unused secret"}),
            ("auth/refresh", None),
            ("mfa/", None),
            ("oidc/provider/callback", {"code": "unused", "state": "unused"}),
            ("realtime/tickets", {"channel": "unused", "transport": "sse"}),
        ):
            for _ in range(2):
                response = client.post(f"/api/v1/{path}", json=payload,
                                       headers={"Idempotency-Key": path.replace("/", "-")})
                assert response.status_code == 400, response.text
                assert response.json()["code"] == "idempotency_not_supported"
                assert "idempotency-replayed" not in response.headers
    assert calls == []


def test_replay_cannot_switch_a_header_selected_resource() -> None:
    from fastapi import Header
    from terp.core import PermissionDeniedError

    rights = {"record-a", "record-b"}
    effects = []
    router = APIRouter()

    def authorize(x_record: str = Header()):
        if x_record not in rights:
            raise PermissionDeniedError()

    @router.post("/detail", response_model=dict)
    @route_policy(Policy.public_write(reason="resource dependency checks access"))
    @idempotent_replay(authorize=authorize)
    def detail(x_record: str = Header()):
        effects.append(x_record)
        return {"record": x_record, "private": "authorized result"}

    app = create_app([ModuleSpec(name="records", router=router,
                                policy=Policy.public_write(reason="resource dependency checks access"))],
                     discover_capabilities=False)
    with TestClient(app) as client:
        headers = {"Idempotency-Key": "resource", "X-Record": "record-a"}
        first = client.post("/api/v1/records/detail", headers=headers)
        assert first.status_code == 200
        rights.remove("record-a")
        switched = client.post("/api/v1/records/detail", headers={**headers, "X-Record": "record-b"})
        assert switched.status_code == 422
        assert switched.json()["code"] == "idempotency_key_mismatch"
        assert client.post("/api/v1/records/detail", headers=headers).status_code == 403
        rights.add("record-a")
        retry = client.post("/api/v1/records/detail", headers=headers)
        assert retry.json() == first.json()
        assert retry.headers["idempotency-replayed"] == "true"
    assert effects == ["record-a"]


def test_fingerprint_binds_target_and_ordered_duplicate_headers_without_ambiguity() -> None:
    fingerprint = IdempotencyMiddleware._fingerprint
    scope = {**_http_scope(), "scheme": "https", "server": ("server", 443),
             "client": ("192.0.2.1", 12345), "root_path": "/tenant", "raw_path": b"/record",
             "headers": [(b"X-Record", b"a"), (b"Host", b"tenant.example.test"), (b"x-record", b"b")]}
    expected = fingerprint(scope, b"payload")
    reordered = {**scope, "headers": [(b"host", b"tenant.example.test"), (b"x-record", b"a"), (b"X-Record", b"b")]}
    assert fingerprint(reordered, b"payload") == expected
    for field, value in (
        ("scheme", "http"), ("server", ("other", 443)), ("client", ("192.0.2.2", 12345)),
        ("root_path", "/another"), ("raw_path", b"/another"),
        ("headers", [(b"host", b"tenant.example.test"), (b"x-record", b"b"), (b"x-record", b"a")]),
        ("headers", [*scope["headers"], (b"x-request-id", b"new-trace")]),
    ):
        assert fingerprint({**scope, field: value}, b"payload") != expected
    assert fingerprint({**scope, "path": "/a\nb", "query_string": b"c"}, b"payload") != fingerprint(
        {**scope, "path": "/a", "query_string": b"b\nc"}, b"payload")


def test_authorizer_can_check_original_result_after_server_default_changes() -> None:
    import json
    from fastapi import Depends
    from terp.core import PermissionDeniedError, get_idempotency_response

    assert get_idempotency_response() is None
    default, rights, effects = ["tenant-a"], {"tenant-a", "tenant-b"}, []
    router = APIRouter()

    def authorize(stored=Depends(get_idempotency_response)):
        resource = json.loads(stored.body)["tenant"] if stored is not None else default[0]
        if resource not in rights:
            raise PermissionDeniedError()

    @router.post("/snapshot", response_model=dict)
    @route_policy(Policy.public_write(reason="result dependency checks tenant access"))
    @idempotent_replay(authorize=authorize)
    def snapshot():
        effects.append(default[0])
        return {"tenant": default[0]}

    app = create_app([ModuleSpec(name="records", router=router,
                                policy=Policy.public_write(reason="result dependency checks tenant access"))],
                     discover_capabilities=False)
    with TestClient(app) as client:
        headers = {"Idempotency-Key": "server-default"}
        assert client.post("/api/v1/records/snapshot", headers=headers).json() == {"tenant": "tenant-a"}
        default[0] = "tenant-b"
        rights.remove("tenant-a")
        assert client.post("/api/v1/records/snapshot", headers=headers).status_code == 403
        rights.add("tenant-a")
        retry = client.post("/api/v1/records/snapshot", headers=headers)
        assert retry.json() == {"tenant": "tenant-a"}
        assert retry.headers["idempotency-replayed"] == "true"
    assert effects == ["tenant-a"]
    assert get_idempotency_response() is None
