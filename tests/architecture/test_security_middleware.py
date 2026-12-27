"""Phase C gate (runtime): the security middleware stack + structured logging.

Pairs with the build-time layer in ``test_arch_harness.py`` (the
``no_adhoc_middleware`` / ``no_adhoc_logging_config`` rules). These tests prove
each control is a *fail-closed runtime control*: security headers/CORS/limits/
request-id are installed by ``create_app``, the production guardrails refuse an
unsafe security config, and the logging layer redacts secrets and carries a
request-id.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import sys
import uuid
from collections.abc import Mapping, Sequence

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response
from starlette.routing import Route
from starlette.types import Message

from terp.capabilities.audit import persist_audit
from terp.core import (
    AuditPolicy,
    BootError,
    ControlPlane,
    CorsPolicy,
    InMemoryThrottleStore,
    ModuleSpec,
    NotFoundError,
    Policy,
    route_policy,
    RateLimit,
    SecurityConfig,
    SecurityHeaders,
    create_app,
    get_request_id,
    request_id_ctx,
    settings,
)
from terp.core.app import (
    _rate_limit_override_map,
    _warn_loosened_capability_limit_in_production,
    register_error_handlers,
)
from terp.core._redaction import REDACTED as _REDACTED
from terp.core._request_rate import _rate_limit_key, _RateLimits
from terp.core._request_size import _declared_length
from terp.core.logging import (
    RedactingFilter,
    RequestContextFilter,
    StructuredFormatter,
    configure_logging,
)
from terp.core._internal.middleware import (
    ClientIpMiddleware,
    RateLimitMiddleware,
    RequestIdMiddleware,
    RequestSizeLimitMiddleware,
    SecurityHeadersMiddleware,
    _forwarded_client_ip,
)


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
async def _ok(_request: Request) -> PlainTextResponse:
    return PlainTextResponse("ok")


def _starlette_app() -> Starlette:
    return Starlette(routes=[Route("/", _ok, methods=["GET", "POST"])])


def _probe_app(security: SecurityConfig) -> FastAPI:
    router = APIRouter()

    @router.get("/ping")
    @route_policy(Policy.public(reason="a fixture that probes this route without a token"))
    def ping() -> dict:
        return {"ok": True}

    return create_app(
        [ModuleSpec(name="probe", router=router, policy=Policy.public(reason="probe route"))],
        control_plane=ControlPlane(security=security),
    )


# --------------------------------------------------------------------------- #
# SecurityHeaders / CorsPolicy / RateLimit / SecurityConfig (declarations)
# --------------------------------------------------------------------------- #
def test_security_headers_render_with_and_without_hsts() -> None:
    with_hsts = SecurityHeaders().as_headers(include_hsts=True)
    assert with_hsts["Strict-Transport-Security"]
    assert with_hsts["X-Frame-Options"] == "DENY"
    assert with_hsts["X-Content-Type-Options"] == "nosniff"
    assert "Strict-Transport-Security" not in SecurityHeaders().as_headers(include_hsts=False)
    # An explicitly-disabled HSTS never emits, even when included.
    assert "Strict-Transport-Security" not in SecurityHeaders(hsts=None).as_headers(
        include_hsts=True
    )


def test_security_headers_declare_a_cache_directive() -> None:
    """An API that mints bearer tokens must not leave caching to a heuristic.

    Saying nothing lets every intermediary decide: a shared proxy, a CDN, or the
    browser's own back-forward cache may retain a login response — a body whose whole
    content is a credential. ``no-store`` rather than ``no-cache``, because the latter
    permits a cache to *hold* the response and merely revalidate it, which is the part
    that matters here.
    """
    headers = SecurityHeaders().as_headers(include_hsts=False)
    assert headers["Cache-Control"] == "no-store"
    # An app that genuinely serves a cacheable public surface can turn it off, the same
    # way HSTS can be — the control is a default, not a fixture.
    assert "Cache-Control" not in SecurityHeaders(cache_control=None).as_headers(
        include_hsts=False
    )


def test_a_handler_that_already_answered_the_cache_question_keeps_its_answer() -> None:
    """The stack applies headers with ``setdefault``, so a route can still opt out.

    Asserted rather than assumed: a security default that overwrote a deliberate
    per-route ``Cache-Control`` would make an ordinary cacheable endpoint unserveable
    and leave the author no way to say so.
    """

    async def cacheable(_request: Request) -> PlainTextResponse:
        return PlainTextResponse("ok", headers={"Cache-Control": "public, max-age=60"})

    app = Starlette(routes=[Route("/", cacheable, methods=["GET"])])
    app.add_middleware(
        SecurityHeadersMiddleware, headers=SecurityHeaders(), include_hsts=False
    )
    response = TestClient(app).get("/")
    assert response.headers["Cache-Control"] == "public, max-age=60"
    # The rest of the set still lands — the route answered one question, not all of them.
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_cors_deny_all_is_unconfigured_and_closed() -> None:
    cors = CorsPolicy.deny_all()
    assert cors.configured is False
    assert cors.enabled is False
    assert cors.is_wildcard is False


def test_cors_disabled_is_an_explicit_optout() -> None:
    cors = CorsPolicy.disabled(reason="server-to-server only")
    assert cors.configured is True
    assert cors.enabled is False
    assert cors.disabled_reason == "server-to-server only"
    for bad in ("", "   "):
        with pytest.raises(ValueError, match="justification"):
            CorsPolicy.disabled(reason=bad)


def test_cors_allow_builds_an_enabled_allowlist() -> None:
    cors = CorsPolicy.allow(["http://a"], allow_credentials=True)
    assert cors.configured is True
    assert cors.enabled is True
    assert cors.allow_origins == ("http://a",)
    with pytest.raises(ValueError, match="at least one origin"):
        CorsPolicy.allow([])


def test_cors_wildcard_is_flagged_and_credentials_forbidden() -> None:
    wildcard = CorsPolicy.allow(["*"])
    assert wildcard.is_wildcard is True
    assert wildcard.enabled is True
    with pytest.raises(ValueError, match="credentials"):
        CorsPolicy.allow(["*"], allow_credentials=True)


def test_rate_limit_enable_disable_and_window() -> None:
    assert RateLimit().enabled is True
    assert RateLimit.disabled().enabled is False
    with pytest.raises(ValueError, match="window"):
        RateLimit(window_seconds=0)


def test_security_config_validates_construction() -> None:
    with pytest.raises(ValueError, match="max_request_bytes"):
        SecurityConfig(max_request_bytes=0)
    with pytest.raises(ValueError, match="request_id_header"):
        SecurityConfig(request_id_header="   ")
    with pytest.raises(ValueError, match="trusted_proxy_hops"):
        SecurityConfig(trusted_proxy_hops=-1)
    # A rate-limit override is keyed on a path prefix. A key that is not one would
    # match nothing and read as a limit that had been applied, which is the worst
    # failure a security declaration can have: silent and reassuring.
    with pytest.raises(ValueError, match="rate_limit_overrides"):
        SecurityConfig(rate_limit_overrides={"api/v1/auth": RateLimit(requests=5)})


def test_production_problems_flags_unset_cors() -> None:
    problems = SecurityConfig.default().production_problems()
    assert len(problems) == 1
    assert "CORS is unset" in problems[0]


def test_production_problems_flags_wildcard_and_disabled_rate_limit() -> None:
    config = SecurityConfig(cors=CorsPolicy.allow(["*"]), rate_limit=RateLimit.disabled())
    joined = " ".join(config.production_problems())
    assert "must not allow '*'" in joined
    assert "rate limiting must be enabled" in joined


def test_security_config_stays_hashable_with_overrides() -> None:
    """A frozen value object that quietly stops being hashable is a real break.

    Every other field here is hashable, and the config is a frozen dataclass, so
    `hash(config)` works and a consumer may rely on it. A mapping field would have
    taken that away without changing a signature -- which is why the declaration is
    normalised to a tuple of pairs on the way in, and why this asserts it.
    """
    plain = SecurityConfig.default()
    scoped = SecurityConfig(
        rate_limit_overrides={"/api/v1/auth": RateLimit(requests=5, window_seconds=60)}
    )
    assert hash(plain) == hash(SecurityConfig.default())
    assert isinstance(hash(scoped), int)
    # The ergonomic mapping form is what an app writes; a tuple of pairs is what it
    # becomes, and both spellings mean the same config.
    assert scoped.rate_limit_overrides == (
        ("/api/v1/auth", RateLimit(requests=5, window_seconds=60)),
    )
    assert scoped == SecurityConfig(
        rate_limit_overrides=(("/api/v1/auth", RateLimit(requests=5, window_seconds=60)),)
    )


def test_production_problems_flags_a_disabled_rate_limit_override() -> None:
    """One path family exempted is the same hole, and a quieter one.

    The global limit still reads as enabled, so nothing else in the config says
    that a family of paths is uncounted. The problem names the prefix, because a
    reason a reader cannot act on is not a reason.
    """
    config = SecurityConfig(
        cors=CorsPolicy.disabled(reason="api only"),
        rate_limit_overrides={"/api/v1/assets": RateLimit.disabled()},
    )
    problems = config.production_problems()
    assert len(problems) == 1
    assert "/api/v1/assets" in problems[0]


def test_production_problems_empty_when_safe() -> None:
    config = SecurityConfig(cors=CorsPolicy.disabled(reason="api only"))
    assert config.production_problems() == []
    # A declared override that lowers (or raises) a limit is the sanctioned shape and
    # must not read as a problem, or the feature is unusable in production.
    scoped = SecurityConfig(
        cors=CorsPolicy.disabled(reason="api only"),
        rate_limit_overrides={
            "/api/v1/auth": RateLimit(requests=5, window_seconds=60),
            "/api/v1/files": RateLimit(requests=2000, window_seconds=60),
        },
    )
    assert scoped.production_problems() == []


# --------------------------------------------------------------------------- #
# structured logging: request-id context + secret redaction
# --------------------------------------------------------------------------- #
def test_get_request_id_reflects_context() -> None:
    assert get_request_id() is None
    token = request_id_ctx.set("abc-123")
    try:
        assert get_request_id() == "abc-123"
    finally:
        request_id_ctx.reset(token)


def test_redacting_filter_scrubs_message_and_args() -> None:
    filt = RedactingFilter()
    record = logging.LogRecord(
        "svc", logging.INFO, "p", 1,
        "called with Authorization: sk_live_abcDEF and Bearer tok.en.123",
        None, None,
    )
    filt.filter(record)
    assert "sk_live_abcDEF" not in record.msg
    assert "tok.en.123" not in record.msg
    assert record.msg.count("[REDACTED]") == 2

    dict_record = logging.LogRecord(
        "svc", logging.INFO, "p", 1, "m", {"password": "p", "ok": "v"}, None
    )
    filt.filter(dict_record)
    assert dict_record.args == {"password": "[REDACTED]", "ok": "v"}

    tuple_record = logging.LogRecord(
        "svc", logging.INFO, "p", 1, "m",
        ("Bearer xyz", {"token": "t"}, ["plain-cookie-value"], 42, ("nested",)),
        None,
    )
    filt.filter(tuple_record)
    assert tuple_record.args[0] == "Bearer [REDACTED]"
    assert tuple_record.args[1] == {"token": "[REDACTED]"}
    assert tuple_record.args[2] == ["plain-cookie-value"]
    assert tuple_record.args[3] == 42
    assert tuple_record.args[4] == ("nested",)


def test_redacting_filter_scrubs_extra_fields() -> None:
    filt = RedactingFilter()
    record = logging.LogRecord("svc", logging.INFO, "p", 1, "m", None, None)
    record.token = "sk_live_secret"  # sensitive key name -> redacted wholesale
    record.note = "Bearer abc.def"  # benign key, sensitive value -> scrubbed
    record.count = 7  # non-string, untouched
    filt.filter(record)
    assert record.token == "[REDACTED]"
    assert record.note == "Bearer [REDACTED]"
    assert record.count == 7


def test_request_context_filter_injects_request_id() -> None:
    filt = RequestContextFilter()
    record = logging.LogRecord("svc", logging.INFO, "p", 1, "m", None, None)
    filt.filter(record)
    assert record.request_id == "-"
    token = request_id_ctx.set("req-9")
    try:
        filt.filter(record)
        assert record.request_id == "req-9"
    finally:
        request_id_ctx.reset(token)


def test_structured_formatter_emits_json() -> None:
    record = logging.LogRecord("svc", logging.INFO, "p", 1, "hello %s", ("world",), None)
    record.request_id = "req-1"
    payload = json.loads(StructuredFormatter().format(record))
    # ``time`` and ``schema`` joined the four keys this line always had (ADR 0188); the
    # four kept their names and meanings, which is what a reader of both relies on.
    assert payload.pop("time").endswith("Z")
    assert payload == {
        "schema": "terp-log/1",
        "level": "INFO",
        "logger": "svc",
        "request_id": "req-1",
        "message": "hello world",
    }


def test_structured_formatter_includes_exception_and_defaults_request_id() -> None:
    try:
        raise ValueError("boom")
    except ValueError:
        record = logging.LogRecord("svc", logging.ERROR, "p", 1, "oops", None, sys.exc_info())
    payload = json.loads(StructuredFormatter().format(record))
    assert payload["request_id"] == "-"
    assert "ValueError" in payload["exc_info"]


def test_structured_formatter_emits_extra_fields() -> None:
    # Application ``extra=`` context (e.g. the audit log-only sink's fields) must
    # survive to the JSON line instead of being silently dropped.
    record = logging.LogRecord("svc", logging.INFO, "p", 1, "audit_event", None, None)
    record.request_id = "req-2"
    record.audit_action = "deleted"
    record.audit_target_type = "Note"
    payload = json.loads(StructuredFormatter().format(record))
    assert payload["extra"] == {"audit_action": "deleted", "audit_target_type": "Note"}


def test_structured_formatter_extra_stays_redacted() -> None:
    # The formatter renders whatever survives the handler's RedactingFilter, so a
    # secret-bearing extra is masked before it ever reaches the log line.
    record = logging.LogRecord("svc", logging.INFO, "p", 1, "login", None, None)
    record.password = "hunter2"  # deliberately fake secret under test
    RedactingFilter().filter(record)
    rendered = StructuredFormatter().format(record)
    assert "hunter2" not in rendered
    assert json.loads(rendered)["extra"] == {"password": _REDACTED}


def test_configure_logging_installs_filters_and_handler_when_none() -> None:
    logger = logging.getLogger("terp.test.logging.fresh")
    logger.handlers.clear()
    logger.filters.clear()
    configure_logging(logger=logger)
    assert any(isinstance(f, RedactingFilter) for f in logger.filters)
    assert any(isinstance(f, RequestContextFilter) for f in logger.filters)
    assert len(logger.handlers) == 1
    # Idempotent: a second call duplicates nothing.
    configure_logging(logger=logger)
    assert sum(isinstance(f, RedactingFilter) for f in logger.filters) == 1
    assert sum(isinstance(f, RequestContextFilter) for f in logger.filters) == 1
    assert len(logger.handlers) == 1


def test_configure_logging_attaches_to_existing_handler() -> None:
    logger = logging.getLogger("terp.test.logging.existing")
    logger.handlers.clear()
    logger.filters.clear()
    handler = logging.StreamHandler()
    logger.addHandler(handler)
    configure_logging(logger=logger)
    assert len(logger.handlers) == 1  # no extra handler added
    # Redaction + request-context + structured rendering land on the handler, so a
    # child logger's records cannot bypass redaction through it.
    assert any(isinstance(f, RequestContextFilter) for f in handler.filters)
    assert any(isinstance(f, RedactingFilter) for f in handler.filters)
    assert isinstance(handler.formatter, StructuredFormatter)
    configure_logging(logger=logger)  # idempotent
    assert sum(isinstance(f, RequestContextFilter) for f in handler.filters) == 1
    assert sum(isinstance(f, RedactingFilter) for f in handler.filters) == 1


def test_configure_logging_redacts_child_logger_through_handler() -> None:
    logger = logging.getLogger("terp.test.logging.redact")
    logger.handlers.clear()
    logger.filters.clear()
    logger.propagate = False
    stream = io.StringIO()
    logger.addHandler(logging.StreamHandler(stream))
    configure_logging(logger=logger)
    # A *child* logger (no handlers of its own) propagates to the protected handler.
    logging.getLogger("terp.test.logging.redact.child").error("auth=%s", "Bearer sk_live_leak")
    output = stream.getvalue()
    assert "sk_live_leak" not in output
    assert "[REDACTED]" in output


# --------------------------------------------------------------------------- #
# middleware units
# --------------------------------------------------------------------------- #
def test_security_headers_middleware_sets_headers() -> None:
    app = _starlette_app()
    app.add_middleware(SecurityHeadersMiddleware, headers=SecurityHeaders(), include_hsts=False)
    response = TestClient(app).get("/")
    assert response.headers["X-Frame-Options"] == "DENY"
    assert "Strict-Transport-Security" not in response.headers

    hsts_app = _starlette_app()
    hsts_app.add_middleware(
        SecurityHeadersMiddleware, headers=SecurityHeaders(), include_hsts=True
    )
    assert "Strict-Transport-Security" in TestClient(hsts_app).get("/").headers


def test_request_id_middleware_generates_and_honours_inbound() -> None:
    app = _starlette_app()
    app.add_middleware(RequestIdMiddleware, header_name="X-Request-ID")
    client = TestClient(app)
    generated = client.get("/")
    assert generated.headers["X-Request-ID"]
    echoed = client.get("/", headers={"X-Request-ID": "abc-123"})
    assert echoed.headers["X-Request-ID"] == "abc-123"


def test_request_id_middleware_replaces_a_malformed_inbound_id() -> None:
    # An inbound id outside the strict length/charset shape is never echoed —
    # it would otherwise flow verbatim into logs and headers (log injection).
    app = _starlette_app()
    app.add_middleware(RequestIdMiddleware, header_name="X-Request-ID")
    client = TestClient(app)
    injected = client.get("/", headers={"X-Request-ID": "evil\ninjected: header"})
    assert injected.headers["X-Request-ID"] != "evil\ninjected: header"
    too_long = client.get("/", headers={"X-Request-ID": "a" * 200})
    assert too_long.headers["X-Request-ID"] != "a" * 200
    assert len(too_long.headers["X-Request-ID"]) == 32  # a fresh uuid4 hex


def test_rate_limit_key_uses_client_host_or_anonymous() -> None:
    with_client = Request({"type": "http", "client": ("1.2.3.4", 5), "headers": []})
    assert _rate_limit_key(with_client) == "1.2.3.4"
    no_client = Request({"type": "http", "client": None, "headers": []})
    assert _rate_limit_key(no_client) == "anonymous"


def test_rate_limit_key_prefers_the_resolved_client_ip() -> None:
    # ClientIpMiddleware stashes the trusted-proxy-resolved address on
    # request.state; the rate-limit key must use it, so a proxied deployment
    # limits the real caller instead of collapsing everyone onto the proxy IP.
    request = Request(
        {
            "type": "http",
            "client": ("10.0.0.1", 5),
            "headers": [],
            "state": {"client_ip": "203.0.113.7"},
        }
    )
    assert _rate_limit_key(request) == "203.0.113.7"


def test_forwarded_client_ip_takes_the_trusted_hop_and_fails_toward_the_peer() -> None:
    def _req(xff: str | None) -> Request:
        headers = [] if xff is None else [(b"x-forwarded-for", xff.encode())]
        return Request({"type": "http", "client": ("10.0.0.1", 5), "headers": headers})

    # One trusted hop: the last entry is the address our proxy saw.
    assert _forwarded_client_ip(_req("198.51.100.9"), trusted_hops=1) == "198.51.100.9"
    # A client-prefixed chain: only the trusted tail counts, never the client's spoof.
    assert _forwarded_client_ip(_req("6.6.6.6, 198.51.100.9"), trusted_hops=1) == "198.51.100.9"
    assert (
        _forwarded_client_ip(_req("6.6.6.6, 198.51.100.9"), trusted_hops=2) == "6.6.6.6"
    )
    # Unresolvable shapes fall back (None → the direct peer): absent header,
    # fewer entries than trusted hops, or a non-IP entry.
    assert _forwarded_client_ip(_req(None), trusted_hops=1) is None
    assert _forwarded_client_ip(_req("198.51.100.9"), trusted_hops=2) is None
    assert _forwarded_client_ip(_req("not-an-ip"), trusted_hops=1) is None


def test_client_ip_middleware_ignores_forwarding_without_a_trust_declaration() -> None:
    # hops=0 (the default): X-Forwarded-For is attacker-supplied and ignored.
    seen: list[str] = []

    async def _record(request: Request) -> PlainTextResponse:
        from terp.core import client_ip

        seen.append(client_ip(request))
        return PlainTextResponse("ok")

    app = Starlette(routes=[Route("/", _record)])
    app.add_middleware(ClientIpMiddleware, trusted_proxy_hops=0)
    TestClient(app).get("/", headers={"X-Forwarded-For": "6.6.6.6"})
    assert seen == ["testclient"]


def test_client_ip_middleware_resolves_through_declared_proxy_hops() -> None:
    seen: list[str] = []

    async def _record(request: Request) -> PlainTextResponse:
        from terp.core import client_ip

        seen.append(client_ip(request))
        return PlainTextResponse("ok")

    app = Starlette(routes=[Route("/", _record)])
    app.add_middleware(ClientIpMiddleware, trusted_proxy_hops=1)
    client = TestClient(app)
    client.get("/", headers={"X-Forwarded-For": "203.0.113.7"})
    client.get("/", headers={"X-Forwarded-For": "spoofed-junk"})  # unresolvable → peer
    client.get("/")  # no header → peer
    assert seen == ["203.0.113.7", "testclient", "testclient"]


def test_an_undeclared_proxy_is_named_once_when_a_forwarded_header_arrives(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Zero hops is the safe default; behind a real proxy it is a silent outage.

    Every caller then resolves to the proxy's own address, so the rate limit — and
    every other per-caller control — is one bucket for the whole deployment, which one
    visitor can exhaust for everybody. The symptom is intermittent 429s under ordinary
    load, which reads as a limit set too low rather than as a trust declaration that
    was never made.

    Evidence-based rather than advisory: it fires only when a request actually carried
    the header while no hops were declared, so a directly-exposed app never sees it.
    """
    app = Starlette(routes=[Route("/", _ok)])
    app.add_middleware(ClientIpMiddleware, trusted_proxy_hops=0)
    client = TestClient(app)
    with caplog.at_level("WARNING", logger="terp.core"):
        client.get("/", headers={"X-Forwarded-For": "203.0.113.7"})
        client.get("/", headers={"X-Forwarded-For": "203.0.113.8"})
    warnings = [r for r in caplog.records if "trusted_proxy_hops=0" in r.getMessage()]
    # Once per process: the header is one anyone may send, so repeating would hand a
    # caller a log-flooding primitive.
    assert len(warnings) == 1
    assert "SecurityConfig(trusted_proxy_hops=1)" in warnings[0].getMessage()


def test_no_proxy_warning_without_a_forwarded_header(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A directly-exposed app is correctly configured and must not be nagged."""
    app = Starlette(routes=[Route("/", _ok)])
    app.add_middleware(ClientIpMiddleware, trusted_proxy_hops=0)
    with caplog.at_level("WARNING", logger="terp.core"):
        TestClient(app).get("/")
    assert not [r for r in caplog.records if "trusted_proxy_hops=0" in r.getMessage()]


def test_no_proxy_warning_once_the_hops_are_declared(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A declared deployment has answered the question; the line has nothing to add."""
    app = Starlette(routes=[Route("/", _ok)])
    app.add_middleware(ClientIpMiddleware, trusted_proxy_hops=1)
    with caplog.at_level("WARNING", logger="terp.core"):
        TestClient(app).get("/", headers={"X-Forwarded-For": "203.0.113.7"})
    assert not [r for r in caplog.records if "trusted_proxy_hops=0" in r.getMessage()]


def test_client_ip_helper_falls_back_without_the_middleware() -> None:
    from terp.core import client_ip

    bare = Request({"type": "http", "client": ("1.2.3.4", 5), "headers": []})
    assert client_ip(bare) == "1.2.3.4"
    no_client = Request({"type": "http", "client": None, "headers": []})
    assert client_ip(no_client) == "anonymous"


def test_client_ip_middleware_handles_a_missing_peer() -> None:
    async def _asgi_ok(scope, receive, send):  # type: ignore[no-untyped-def]
        response = PlainTextResponse("ok")
        await response(scope, receive, send)

    middleware = ClientIpMiddleware(_asgi_ok, trusted_proxy_hops=0)

    async def _receive():  # type: ignore[no-untyped-def]
        return {"type": "http.request", "body": b""}

    sent: list[dict] = []

    async def _send(message):  # type: ignore[no-untyped-def]
        sent.append(message)

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [],
        "client": None,
        "state": {},
    }
    asyncio.run(middleware(scope, _receive, _send))
    assert scope["state"]["client_ip"] == "anonymous"


def test_fixed_window_counter_blocks_then_resets() -> None:
    ticks = iter([0.0, 0.0, 100.0])
    store = InMemoryThrottleStore(clock=lambda: next(ticks))
    count, _ = store.hit("k", 60)
    assert count == 1
    blocked, reset = store.hit("k", 60)
    assert blocked == 2 and reset >= 1  # same window
    recovered, _ = store.hit("k", 60)
    assert recovered == 1  # the window elapsed → the bucket reset


def test_rate_limit_middleware_blocks_after_limit() -> None:
    app = _starlette_app()
    app.add_middleware(RateLimitMiddleware, limit=1, window=60)
    client = TestClient(app)
    first = client.get("/")
    assert first.status_code == 200
    assert first.headers["X-RateLimit-Remaining"] == "0"
    blocked = client.get("/")
    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"]
    assert blocked.json()["code"] == "rate_limited"


def _scoped_app() -> Starlette:
    """An app with a path under a declared prefix and one outside it."""
    return Starlette(
        routes=[
            Route("/", _ok, methods=["GET"]),
            Route("/scoped", _ok, methods=["GET"]),
        ]
    )


def test_rate_limits_resolve_the_longest_matching_prefix() -> None:
    limits = _RateLimits(
        240,
        60,
        {
            "/api/v1/auth": (5, 60),
            "/api/v1/auth/refresh": (60, 60),
            "/api/v1/files": (1000, 300),
        },
    )
    # The most specific declaration decides, not the first one written.
    assert limits.for_path("/api/v1/auth/login") == ("/api/v1/auth", 5, 60)
    assert limits.for_path("/api/v1/auth/refresh") == ("/api/v1/auth/refresh", 60, 60)
    # The prefix itself matches, and so does the window it carries.
    assert limits.for_path("/api/v1/auth") == ("/api/v1/auth", 5, 60)
    assert limits.for_path("/api/v1/files/x") == ("/api/v1/files", 1000, 300)
    # Unmatched paths keep the global limit, in the global bucket.
    assert limits.for_path("/api/v1/notes") == ("", 240, 60)
    # A prefix is a PATH prefix, not a string prefix: /api/v1/authorised is not under
    # /api/v1/auth, and a limit meant for credentials must not land on it.
    assert limits.for_path("/api/v1/authorised") == ("", 240, 60)


def test_a_scoped_limit_has_its_own_counter() -> None:
    """The point of the feature: exhausting one family must not 429 another.

    A scoped limit sharing the global counter would be a second ceiling on one
    tally rather than a separate allowance, so a burst of asset reads would still
    lock out a login. This is the test that would go red if the bucket were dropped
    from the counter key.
    """
    app = _scoped_app()
    app.add_middleware(
        RateLimitMiddleware, limit=5, window=60, overrides={"/scoped": (1, 60)}
    )
    client = TestClient(app)

    assert client.get("/scoped").status_code == 200
    assert client.get("/scoped").status_code == 429

    # The global bucket is untouched by the scoped one's exhaustion.
    unscoped = client.get("/")
    assert unscoped.status_code == 200
    assert unscoped.headers["X-RateLimit-Limit"] == "5"
    assert unscoped.headers["X-RateLimit-Remaining"] == "4"


def test_rate_limit_headers_name_the_limit_that_applied() -> None:
    """A scoped limit a client cannot see is invisible until it fires."""
    app = _scoped_app()
    app.add_middleware(
        RateLimitMiddleware, limit=240, window=60, overrides={"/scoped": (3, 60)}
    )
    client = TestClient(app)

    first = client.get("/scoped")
    assert first.headers["X-RateLimit-Limit"] == "3"
    assert first.headers["X-RateLimit-Remaining"] == "2"

    assert client.get("/scoped").headers["X-RateLimit-Remaining"] == "1"
    assert client.get("/scoped").headers["X-RateLimit-Remaining"] == "0"

    refused = client.get("/scoped")
    assert refused.status_code == 429
    assert refused.headers["X-RateLimit-Limit"] == "3"

    # The global limit is what an unscoped path reports, on the same app.
    assert client.get("/").headers["X-RateLimit-Limit"] == "240"


# --------------------------------------------------------------------------- #
# The general limit is one address's, and an office is one address (ADR 0252)
# --------------------------------------------------------------------------- #
def _answers(
    requests: Sequence[tuple[float, str]], config: SecurityConfig, address: str = "203.0.113.7"
) -> list[Response]:
    """What the limiter of *config* answers one address for *requests*, each at its second."""
    now = [0.0]
    limiter = RateLimitMiddleware(
        PlainTextResponse("ok"),
        limit=config.rate_limit.requests,
        window=config.rate_limit.window_seconds,
        overrides=_rate_limit_override_map([], config),
        store=InMemoryThrottleStore(clock=lambda: now[0]),
    )

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def in_turn() -> list[Response]:
        answers = []

        async def send(message: Message) -> None:
            if message["type"] == "http.response.start":
                answers.append(Response(status_code=message["status"]))
                answers[-1].raw_headers = list(message["headers"])

        for at, path in requests:
            now[0] = at
            await limiter({"type": "http", "path": path, "headers": [], "client": (address, 5)}, receive, send)
        return answers

    return asyncio.run(in_turn())


def test_one_address_has_twenty_requests_a_second_and_is_told_when_to_return() -> None:
    answers = _answers(
        [*[(0.0, "/api/v1/notes")] * 1_201, (60.0, "/api/v1/notes")], SecurityConfig.default()
    )
    assert [answer.status_code for answer in answers[:1_200]] == [200] * 1_200
    assert answers[1_199].headers["X-RateLimit-Limit"] == "1200"
    assert answers[1_199].headers["X-RateLimit-Remaining"] == "0"
    refused = answers[1_200]
    assert refused.status_code == 429
    assert refused.headers["X-RateLimit-Limit"] == "1200"
    assert refused.headers["Retry-After"] == refused.headers["X-RateLimit-Reset"] == "60"
    # The next minute is a new one.
    assert answers[1_201].status_code == 200


def test_an_office_behind_one_address_works_on_and_guesses_no_password_faster() -> None:
    """In a load test, 25 people who each open a page every six seconds made 887 requests a minute.

    All of them go to the limiter here. That is more than it counted in the test, because a web
    server answered 204 of them and 25 were sign-ins. A sign-in keeps the thirty a minute it had.
    It is counted by itself, so neither spends what the other has.
    """
    login = "/api/v1/auth/login"
    config = SecurityConfig(rate_limit_overrides={login: RateLimit.credentials()})
    pages = [(number * 60 / 887, "/api/v1/notes") for number in range(887)]
    sign_ins = [(59.0 + number / 100, login) for number in range(31)]
    answers = _answers(sorted([*pages, *sign_ins]), config)
    refused = [answer for answer in answers if answer.status_code == 429]
    assert len(answers) == 918
    assert [answer.headers["X-RateLimit-Limit"] for answer in refused] == ["30"]


def test_an_override_may_declare_a_path_family_unlimited() -> None:
    app = _scoped_app()
    app.add_middleware(
        RateLimitMiddleware, limit=1, window=60, overrides={"/scoped": (0, 60)}
    )
    client = TestClient(app)
    for _ in range(3):
        assert client.get("/scoped").status_code == 200
    # ... and the global limit still applies everywhere else.
    assert client.get("/").status_code == 200
    assert client.get("/").status_code == 429


def test_declared_length_parses_header() -> None:
    assert _declared_length({"headers": [(b"content-length", b"42")]}) == 42
    assert _declared_length({"headers": [(b"content-length", b"abc")]}) is None
    assert _declared_length({"headers": []}) is None


def test_request_size_limit_rejects_large_declared_body() -> None:
    app = _starlette_app()
    app.add_middleware(RequestSizeLimitMiddleware, max_bytes=10)
    response = TestClient(app).post("/", content=b"x" * 50)
    assert response.status_code == 413
    assert response.json()["code"] == "request_too_large"


def test_request_size_limit_allows_small_body() -> None:
    app = _starlette_app()
    app.add_middleware(RequestSizeLimitMiddleware, max_bytes=100)
    assert TestClient(app).post("/", content=b"hi").status_code == 200


def _override_probe_app() -> Starlette:
    """A two-path app for the per-prefix override tests (ADR 0067)."""
    return Starlette(
        routes=[
            Route("/api/v1/files/", _ok, methods=["POST"]),
            Route("/api/v1/notes/", _ok, methods=["POST"]),
        ]
    )


def test_request_size_override_lifts_the_cap_for_its_prefix_only() -> None:
    app = _override_probe_app()
    app.add_middleware(
        RequestSizeLimitMiddleware, max_bytes=10, overrides={"/api/v1/files": 100}
    )
    client = TestClient(app)
    body = b"x" * 50  # over the global cap, under the files allowance
    assert client.post("/api/v1/files/", content=body).status_code == 200
    refused = client.post("/api/v1/notes/", content=body)
    assert refused.status_code == 413  # every other prefix keeps the global cap
    assert refused.json()["code"] == "request_too_large"


def test_request_size_override_matches_whole_path_segments_only() -> None:
    """A prefix must not leak its allowance to a lookalike sibling (/files-evil)."""
    app = Starlette(routes=[Route("/api/v1/files-evil/", _ok, methods=["POST"])])
    app.add_middleware(
        RequestSizeLimitMiddleware, max_bytes=10, overrides={"/api/v1/files": 100}
    )
    response = TestClient(app).post("/api/v1/files-evil/", content=b"x" * 50)
    assert response.status_code == 413


def test_request_size_override_longest_prefix_wins() -> None:
    middleware = RequestSizeLimitMiddleware(
        _starlette_app(),
        max_bytes=10,
        overrides={"/api/v1/files": 100, "/api/v1/files/bulk": 200},
    )
    assert middleware._cap_for("/api/v1/files/bulk/upload") == 200
    assert middleware._cap_for("/api/v1/files/abc") == 100
    assert middleware._cap_for("/api/v1/files") == 100
    assert middleware._cap_for("/api/v1/notes/") == 10


def test_request_size_limit_passes_through_non_http_scope() -> None:
    seen: list[str] = []

    async def inner(scope: dict, receive: object, send: object) -> None:
        seen.append(scope["type"])

    middleware = RequestSizeLimitMiddleware(inner, max_bytes=10)

    async def drive() -> None:
        async def receive() -> dict:
            return {"type": "lifespan.startup"}

        async def send(_message: dict) -> None:
            return None

        await middleware({"type": "lifespan"}, receive, send)

    asyncio.run(drive())
    assert seen == ["lifespan"]


def test_request_size_limit_drops_unbounded_stream() -> None:
    received: list[dict] = []

    async def inner(scope: dict, receive, send) -> None:  # type: ignore[no-untyped-def]
        message = await receive()
        received.append(message)

    middleware = RequestSizeLimitMiddleware(inner, max_bytes=4)
    chunks = iter([{"type": "http.request", "body": b"xxxxx", "more_body": False}])

    async def drive() -> None:
        async def receive() -> dict:
            try:
                return next(chunks)
            except StopIteration:
                return {"type": "http.disconnect"}

        async def send(_message: dict) -> None:
            return None

        # No content-length header → streaming path → over-limit → disconnect.
        await middleware({"type": "http", "headers": []}, receive, send)

    asyncio.run(drive())
    assert received[-1]["type"] == "http.disconnect"


# --------------------------------------------------------------------------- #
# create_app: installs the stack, refuses unsafe production config
# --------------------------------------------------------------------------- #
def test_create_app_installs_the_security_stack() -> None:
    client = TestClient(_probe_app(SecurityConfig.default()))
    response = client.get("/api/v1/probe/ping")
    assert response.status_code == 200
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Request-ID"]
    assert response.headers["X-RateLimit-Limit"] == "1200"


def test_create_app_installs_the_stack_in_its_documented_order() -> None:
    """The order the middleware module states, outermost first, read off the composed app.

    It was prose until the installer became one declared list; now the list is what this
    reads, so the two cannot disagree. The body-level layers must sit inside the size cap
    that bounds what they buffer.
    """
    app = _probe_app(SecurityConfig(cors=CorsPolicy.allow(["http://example.com"])))
    assert [layer.cls.__name__ for layer in app.user_middleware] == [
        "RequestIdMiddleware",
        "AccessLogMiddleware",
        "SecurityHeadersMiddleware",
        "CORSMiddleware",
        "ServerErrorMiddleware",
        "ClientIpMiddleware",
        "RateLimitMiddleware",
        "RequestSizeLimitMiddleware",
        "IdempotencyMiddleware",
        "RequestValuesMiddleware",
    ]


def test_create_app_adds_cors_when_configured() -> None:
    client = TestClient(_probe_app(SecurityConfig(cors=CorsPolicy.allow(["http://example.com"]))))
    preflight = client.options(
        "/api/v1/probe/ping",
        headers={
            "Origin": "http://example.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert preflight.headers.get("access-control-allow-origin") == "http://example.com"
    # Request-id + security headers wrap CORS, so even the preflight carries them.
    assert preflight.headers["X-Request-ID"]
    assert preflight.headers["X-Frame-Options"] == "DENY"


def test_create_app_omits_cors_and_rate_limit_when_unconfigured() -> None:
    security = SecurityConfig(
        cors=CorsPolicy.disabled(reason="api only"), rate_limit=RateLimit.disabled()
    )
    response = TestClient(_probe_app(security)).get(
        "/api/v1/probe/ping", headers={"Origin": "http://example.com"}
    )
    assert "access-control-allow-origin" not in response.headers
    assert "X-RateLimit-Limit" not in response.headers


def test_create_app_refuses_unset_cors_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    plane = ControlPlane(security=SecurityConfig.default())
    with pytest.raises(BootError, match="CORS is unset"):
        create_app([ModuleSpec(name="ok", policy=Policy.default())], control_plane=plane)


class _AppCorsMiddleware(CORSMiddleware):
    """An app's own variant of the CORS layer."""


@pytest.mark.parametrize("environment", ["local", "production"])
@pytest.mark.parametrize("layer", [CORSMiddleware, _AppCorsMiddleware])
def test_create_app_refuses_a_cors_layer_beside_the_declared_policy(
    monkeypatch: pytest.MonkeyPatch, layer: type[CORSMiddleware], environment: str
) -> None:
    """The control plane refuses a ``*`` origin in production and never read this layer, so an
    app that declared no cross-origin access started and let every website in."""
    monkeypatch.setattr(settings, "ENVIRONMENT", environment)
    plane = ControlPlane(
        security=SecurityConfig(cors=CorsPolicy.disabled(reason="api only")),
        audit=AuditPolicy.disabled(reason="not required here"),
    )
    with pytest.raises(BootError, match="was given a CORS layer") as refused:
        create_app(
            [ModuleSpec(name="ok", policy=Policy.default())],
            control_plane=plane,
            middleware=[Middleware(layer, allow_origins=["*"], allow_credentials=True)],
        )
    assert "SecurityConfig(cors=CorsPolicy.from_environment())" in str(refused.value)
    assert "BACKEND_CORS_ORIGINS" in str(refused.value)


# --------------------------------------------------------------------------- #
# CorsPolicy.from_environment (ADR 0210)
# --------------------------------------------------------------------------- #
_FROM_ENVIRONMENT = SecurityConfig(cors=CorsPolicy.from_environment())


def test_cors_from_environment_is_a_declaration_with_no_origin_of_its_own() -> None:
    cors = CorsPolicy.from_environment()
    assert cors.configured and cors.origins_from_environment
    assert cors.allow_origins == () and not cors.enabled
    assert SecurityConfig(cors=cors).production_problems() == []


def test_the_origins_an_environment_names_are_the_ones_served(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The variable opened nothing: it was read only to refuse ``*``, so an origin a deploy
    tool wrote there was refused by the browser. A plane that declares it reads its
    origins from the environment serves exactly the ones named."""
    monkeypatch.setattr(settings, "BACKEND_CORS_ORIGINS", ["https://site.example.com"])
    client = TestClient(_probe_app(_FROM_ENVIRONMENT))
    named = client.get("/api/v1/probe/ping", headers={"Origin": "https://site.example.com"})
    assert named.headers["access-control-allow-origin"] == "https://site.example.com"
    other = client.get("/api/v1/probe/ping", headers={"Origin": "https://other.example.com"})
    assert "access-control-allow-origin" not in other.headers


def test_an_environment_that_names_no_origin_serves_no_cross_origin_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "BACKEND_CORS_ORIGINS", [])
    response = TestClient(_probe_app(_FROM_ENVIRONMENT)).get(
        "/api/v1/probe/ping", headers={"Origin": "https://site.example.com"}
    )
    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers


@pytest.mark.parametrize(
    "origin",
    [
        "*",
        "https://site.example.com/",
        "https://site.example.com/app",
        "https://Site.example.com",
        "site.example.com",
        "ftp://site.example.com",
        "https://user@site.example.com",
        "https://site.example.com:port",
        "",
    ],
)
def test_an_entry_that_is_not_an_origin_refuses_the_boot_in_every_environment(
    monkeypatch: pytest.MonkeyPatch, origin: str
) -> None:
    """The comparison with a browser's ``Origin`` is exact, so an entry in another form
    never matches. It refuses the boot and names the form, where it used to open nothing
    with nothing in any log."""
    monkeypatch.setattr(settings, "BACKEND_CORS_ORIGINS", ["https://ok.example.com", origin])
    with pytest.raises(BootError, match="is not a browser origin") as refused:
        _probe_app(_FROM_ENVIRONMENT)
    assert repr(origin) in str(refused.value)
    assert "such as https://app.example.com" in str(refused.value)


@pytest.mark.parametrize(
    "origin",
    ["https://site.example.com", "http://localhost:5173", "https://10.0.0.5:8443", "http://[::1]:3000"],
)
def test_an_origin_as_a_browser_sends_it_is_taken(
    monkeypatch: pytest.MonkeyPatch, origin: str
) -> None:
    monkeypatch.setattr(settings, "BACKEND_CORS_ORIGINS", [origin])
    response = TestClient(_probe_app(_FROM_ENVIRONMENT)).get(
        "/api/v1/probe/ping", headers={"Origin": origin}
    )
    assert response.headers["access-control-allow-origin"] == origin


def test_a_plane_that_does_not_read_the_variable_says_so_when_it_is_set(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A setting that silently does nothing is how the gap went unnoticed: the origins are
    still not served, and the boot says the control plane does not read them."""
    monkeypatch.setattr(settings, "BACKEND_CORS_ORIGINS", ["https://site.example.com"])
    security = SecurityConfig(cors=CorsPolicy.disabled(reason="api only"))
    with caplog.at_level("WARNING", logger="terp.core"):
        client = TestClient(_probe_app(security))
    assert "BACKEND_CORS_ORIGINS names 1 origin(s) and the control plane does not read" in caplog.text
    assert "CorsPolicy.from_environment()" in caplog.text
    response = client.get("/api/v1/probe/ping", headers={"Origin": "https://site.example.com"})
    assert "access-control-allow-origin" not in response.headers

    caplog.clear()
    monkeypatch.setattr(settings, "BACKEND_CORS_ORIGINS", [])
    with caplog.at_level("WARNING", logger="terp.core"):
        _probe_app(security)
    assert "BACKEND_CORS_ORIGINS" not in caplog.text


def _docs_paths(app) -> set[str]:
    return {getattr(route, "path", "") for route in app.routes} & {
        "/docs",
        "/redoc",
        "/openapi.json",
    }


def test_production_hides_the_docs_endpoints_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Secure by default: a production API's full schema is not public information.
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    plane = ControlPlane(
        security=SecurityConfig(cors=CorsPolicy.disabled(reason="api only")),
        audit=AuditPolicy.disabled(reason="not required here"),
    )
    app = create_app([ModuleSpec(name="ok", policy=Policy.default())], control_plane=plane)
    assert _docs_paths(app) == set()
    # The document itself stays exportable (terp openapi / the access graph).
    assert app.openapi()["info"]["title"] == "Terp app"


def test_production_serves_docs_only_with_explicit_opt_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    plane = ControlPlane(
        security=SecurityConfig(
            cors=CorsPolicy.disabled(reason="api only"), expose_api_docs=True
        ),
        audit=AuditPolicy.disabled(reason="not required here"),
    )
    app = create_app([ModuleSpec(name="ok", policy=Policy.default())], control_plane=plane)
    assert _docs_paths(app) == {"/docs", "/redoc", "/openapi.json"}


def test_development_always_serves_the_docs_endpoints() -> None:
    app = create_app([ModuleSpec(name="ok", policy=Policy.default())])
    assert _docs_paths(app) == {"/docs", "/redoc", "/openapi.json"}


def test_create_app_boots_in_production_with_explicit_security(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    plane = ControlPlane(
        security=SecurityConfig(cors=CorsPolicy.disabled(reason="api only")),
        audit=AuditPolicy.disabled(reason="trail not required for this service"),
    )
    app = create_app([ModuleSpec(name="ok", policy=Policy.default())], control_plane=plane)
    assert app.title == "Terp app"


def test_create_app_refuses_enabled_audit_without_a_sink_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Security is explicitly safe, but audit is on with only the log-only fallback:
    # production must persist its trail, so boot fails closed.
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    plane = ControlPlane(security=SecurityConfig(cors=CorsPolicy.disabled(reason="api only")))
    with pytest.raises(BootError, match="durable audit sink"):
        create_app([ModuleSpec(name="ok", policy=Policy.default())], control_plane=plane)


def test_create_app_boots_in_production_with_a_durable_audit_sink(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    plane = ControlPlane(security=SecurityConfig(cors=CorsPolicy.disabled(reason="api only")))
    app = create_app(
        [ModuleSpec(name="ok", policy=Policy.default())],
        control_plane=plane,
        audit_sink=persist_audit,
    )
    assert app.title == "Terp app"


def test_create_app_refuses_an_unmarked_audit_sink_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    plane = ControlPlane(security=SecurityConfig(cors=CorsPolicy.disabled(reason="api only")))
    with pytest.raises(BootError, match="marked durable audit sink"):
        create_app(
            [ModuleSpec(name="ok", policy=Policy.default())],
            control_plane=plane,
            audit_sink=lambda _session, _record, _policy: None,
        )


def test_error_handler_falls_back_to_a_request_id_without_middleware() -> None:
    # A bare app (no request-id middleware) still gets a request_id in the envelope,
    # exercising the get_request_id()/uuid fallback in register_error_handlers.
    app = FastAPI()
    register_error_handlers(app)

    @app.get("/boom")
    def boom() -> None:
        raise NotFoundError("nope")

    response = TestClient(app).get("/boom")
    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "not_found"
    # Of its own, so that one line of the log belongs to one answer.
    again = TestClient(app).get("/boom").json()
    assert uuid.UUID(body["request_id"]) != uuid.UUID(again["request_id"])


def test_an_error_that_passed_every_layer_keeps_the_id_of_its_request() -> None:
    """The outermost layer answers it, where the context variable has been put back already."""
    app = FastAPI()
    register_error_handlers(app)
    app.add_middleware(RequestIdMiddleware, header_name="X-Request-ID")

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("nobody caught this")

    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/boom", headers={"X-Request-ID": "sent-by-the-client"})
    assert (response.status_code, response.json()["request_id"]) == (500, "sent-by-the-client")


def test_unexpected_exception_renders_a_500_envelope() -> None:
    router = APIRouter()

    @router.get("/kaboom")
    @route_policy(Policy.public(reason="a fixture that probes this route without a token"))
    def kaboom() -> dict:
        raise RuntimeError("secret-internal-detail")

    app = create_app(
        [ModuleSpec(name="probe", router=router, policy=Policy.public(reason="probe route"))],
        control_plane=ControlPlane(security=SecurityConfig.default()),
    )
    response = TestClient(app, raise_server_exceptions=False).get("/api/v1/probe/kaboom")
    assert response.status_code == 500
    body = response.json()
    assert body["code"] == "internal_error"
    assert body["detail"] == "An unexpected error occurred."
    assert body["request_id"]
    # The raw exception detail must never leak to the client.
    assert "secret-internal-detail" not in response.text


# --------------------------------------------------------------------------- #
# a mount declares its own rate limit (ADR 0138)
# --------------------------------------------------------------------------- #
def _rate_limited_spec(
    name: str, rate_limit: Mapping[str, RateLimit] | tuple[()] = ()
) -> ModuleSpec:
    """A two-route mount: ``/ping`` and ``/cheap``, so a route-scoped cap is visible.

    One route is not enough to observe scoping — a mount-wide cap and a cap on the only
    route it serves produce identical headers, and a test that cannot tell them apart
    would keep passing if the scoping were dropped.
    """
    router = APIRouter()

    @router.get("/ping")
    @route_policy(Policy.public(reason="a fixture that probes this route without a token"))
    def ping() -> dict:
        return {"ok": True}

    @router.get("/cheap")
    @route_policy(Policy.public(reason="a fixture that probes this route without a token"))
    def cheap() -> dict:
        return {"ok": True}

    return ModuleSpec(
        name=name,
        router=router,
        policy=Policy.public(reason="probe route"),
        rate_limit=rate_limit,
    )


def test_a_mounted_spec_declares_the_limit_for_its_own_prefix() -> None:
    """Installing the capability is the whole wiring — there is no root line to forget.

    The mount that verifies credentials is the one that knows its attempts are
    memory-hard; the application's general limit was sized against ordinary traffic and
    cannot know that. So the declaration travels with the module, exactly as a file
    capability's upload allowance does.
    """
    app = create_app(
        [
            _rate_limited_spec("creds", {"/ping": RateLimit.credentials()}),
            _rate_limited_spec("open"),
        ],
        control_plane=ControlPlane(
            security=SecurityConfig(cors=CorsPolicy.disabled(reason="probe"))
        ),
    )
    client = TestClient(app)
    assert client.get("/api/v1/creds/ping").headers["X-RateLimit-Limit"] == "30"
    # The sibling route on the SAME mount keeps the general allowance: the declaration
    # is keyed by route, not by mount (ADR 0140). This is the assertion that fails if
    # the cap is ever widened back to the whole prefix.
    assert client.get("/api/v1/creds/cheap").headers["X-RateLimit-Limit"] == "1200"
    # An undeclared mount keeps the global allowance — the scoped cap is a bucket of
    # its own, not a second ceiling on everyone.
    assert client.get("/api/v1/open/ping").headers["X-RateLimit-Limit"] == "1200"


def test_a_mount_may_still_cap_itself_whole() -> None:
    """``"/"`` is the mount, for a module that really is one cost class (the SSO mount).

    Route keying must not cost a module the mount-wide declaration; it only stops the
    mount being the *only* thing a module can say.
    """
    app = create_app(
        [_rate_limited_spec("sso", {"/": RateLimit.credentials()})],
        control_plane=ControlPlane(
            security=SecurityConfig(cors=CorsPolicy.disabled(reason="probe"))
        ),
    )
    client = TestClient(app)
    assert client.get("/api/v1/sso/ping").headers["X-RateLimit-Limit"] == "30"
    assert client.get("/api/v1/sso/cheap").headers["X-RateLimit-Limit"] == "30"


def test_an_explicit_override_beats_a_spec_declaration() -> None:
    """Root overrides package, as at every other composition seam.

    It matters more here than elsewhere: a deployment that has measured its own login
    traffic must be able to say so, and a capability's default is a floor it may move
    rather than a decision taken away from it.
    """
    app = create_app(
        [_rate_limited_spec("creds", {"/ping": RateLimit.credentials()})],
        control_plane=ControlPlane(
            security=SecurityConfig(
                cors=CorsPolicy.disabled(reason="probe"),
                rate_limit_overrides={
                    "/api/v1/creds/ping": RateLimit(requests=7, window_seconds=60)
                },
            )
        ),
    )
    assert TestClient(app).get("/api/v1/creds/ping").headers["X-RateLimit-Limit"] == "7"


def test_an_unrouted_spec_contributes_no_prefix() -> None:
    """A prefix nothing serves must not acquire an allowance — it has nothing to limit."""
    overrides = _rate_limit_override_map(
        [ModuleSpec(name="library", rate_limit={"/": RateLimit.credentials()})],
        SecurityConfig(cors=CorsPolicy.disabled(reason="probe")),
    )
    assert overrides == {}


def test_a_module_may_tighten_its_mount_but_never_exempt_it() -> None:
    """An unlimited declaration would be a hole one prefix wide.

    And a quieter one than a disabled global limit, because the global limit still
    reads as enabled — which is exactly why production already refuses the same shape
    in ``SecurityConfig.rate_limit_overrides``. Refused here at construction instead,
    since a module's declaration is compiled into the package rather than configured
    per deployment.
    """
    with pytest.raises(ValueError, match="not remove it"):
        ModuleSpec(name="creds", rate_limit={"/login": RateLimit.disabled()})
    # Raising the allowance is a legitimate declaration; only removal is refused.
    assert ModuleSpec(name="creds", rate_limit={"/login": RateLimit(requests=1000)}).rate_limit


def test_a_route_key_must_be_a_path_prefix() -> None:
    """A key that is not a path silently never matches, so it is refused at construction.

    ``"login"`` composes to ``/api/v1/authlogin``, a prefix no request can have: the cap
    would read as declared and protect nothing.
    """
    with pytest.raises(ValueError, match="must start with '/'"):
        ModuleSpec(name="creds", rate_limit={"login": RateLimit.credentials()})


def test_the_credential_limit_is_tighter_than_the_general_one() -> None:
    """The point of the named constructor, asserted rather than left to the reader."""
    credentials = RateLimit.credentials()
    assert credentials.enabled
    assert credentials.requests < RateLimit().requests
    assert credentials.window_seconds == RateLimit().window_seconds


# --------------------------------------------------------------------------- #
# an application's rate-limit override outranks a capability's, at any depth
# (ADR 0143 — the guarantee ADR 0140 broke without either ADR noticing)
# --------------------------------------------------------------------------- #
def _spec_declaring(name: str, routes: dict[str, RateLimit]) -> ModuleSpec:
    """A mounted spec that declares *routes*, for the override-precedence tests."""
    return ModuleSpec(
        name=name,
        router=APIRouter(),
        policy=Policy.default(),
        rate_limit=routes,
    )


def test_an_application_override_outranks_a_capability_route_declaration() -> None:
    """The documented precedence, pinned against the resolution that actually runs.

    `_rate_limit_override_map` has always promised that
    `SecurityConfig.rate_limit_overrides` wins — "the root overrides the package … a
    capability's default is a floor it may move rather than a decision taken away from
    it". That held only while a capability keyed its declaration on the MOUNT, because
    then the application's entry was the same dict key and replaced it.

    ADR 0140 re-keyed the auth capability by route (`/login` and `/token` capped,
    `/refresh` not). The limiter resolves by LONGEST matching prefix, so from that
    moment the capability's key was the longer one and an application override on the
    mount stopped applying — silently: declared, inert, nothing logged, nothing red. The
    promise in the docstring had become false for exactly the case it names, and no test
    noticed because no test asserted the promise. This is that test.
    """
    spec = _spec_declaring(
        "auth",
        {"/login": RateLimit.credentials(), "/token": RateLimit.credentials()},
    )
    loose = RateLimit(requests=1_000, window_seconds=60)
    resolved = _rate_limit_override_map(
        [spec], SecurityConfig(rate_limit_overrides=(("/api/v1/auth", loose),))
    )

    # Resolved the way the middleware resolves it: longest matching prefix wins.
    def effective(path: str) -> tuple[int, int] | None:
        matches = [p for p in resolved if path == p or path.startswith(p + "/")]
        return resolved[max(matches, key=len)] if matches else None

    assert effective("/api/v1/auth/login") == (1_000, 60), (
        "the application declared a limit covering /login and must get it; a capability "
        "key beneath the override may not outrank it"
    )
    assert effective("/api/v1/auth/token") == (1_000, 60)


def test_a_route_declared_at_the_general_limit_follows_the_application_s_own() -> None:
    """``RateLimit.general()`` is the application's general limit, in a bucket of its own.

    A capability that wanted that for a route wrote ``RateLimit()``: the framework's default,
    which stayed what it was where the application set its general limit to 60 a minute, so
    the one public route of the files capability ignored the application's tighter cap
    while the comment beside it said it followed it.
    """
    spec = _spec_declaring("media", {"/link": RateLimit.general()})
    tight = SecurityConfig(rate_limit=RateLimit(requests=60, window_seconds=60))
    assert _rate_limit_override_map([spec], tight) == {"/api/v1/media/link": (60, 60)}
    assert _rate_limit_override_map([spec], SecurityConfig()) == {"/api/v1/media/link": (1_200, 60)}
    # An application override may name the general limit too, and the notice reads both
    # sides as the numbers they resolve to: following the general limit raises nothing.
    loose = SecurityConfig(
        rate_limit=RateLimit(requests=600, window_seconds=60),
        rate_limit_overrides=(("/api/v1/media", RateLimit.general()),),
    )
    assert _rate_limit_override_map([spec], loose) == {"/api/v1/media": (600, 60)}
    with pytest.raises(ValueError, match="the general limit itself"):
        SecurityConfig(rate_limit=RateLimit.general())


def test_following_the_general_limit_is_read_as_its_numbers_by_the_production_notice(
    caplog: pytest.LogCaptureFixture,
) -> None:
    spec = _spec_declaring("media", {"/link": RateLimit.general()})
    config = SecurityConfig(
        rate_limit=RateLimit(requests=60, window_seconds=60),
        rate_limit_overrides=(("/api/v1/media", RateLimit(requests=120, window_seconds=60)),),
    )
    with caplog.at_level(logging.WARNING):
        _warn_loosened_capability_limit_in_production([spec], config)
    assert "/api/v1/media/link" in caplog.text and "120/60s" in caplog.text
    caplog.clear()
    following = SecurityConfig(
        rate_limit=RateLimit(requests=60, window_seconds=60),
        rate_limit_overrides=(("/api/v1/media", RateLimit.general()),),
    )
    with caplog.at_level(logging.WARNING):
        _warn_loosened_capability_limit_in_production([spec], following)
    assert caplog.records == []


def test_a_capability_route_declaration_stands_when_the_app_says_nothing() -> None:
    """The other half: absent an override, the capability's own split is untouched.

    The fix above removes capability keys *beneath an override*. With no override there
    is nothing to remove, and `/refresh` must still fall through to the general limit —
    which is the whole point of ADR 0140 and the thing a careless fix would undo.
    """
    spec = _spec_declaring(
        "auth",
        {"/login": RateLimit.credentials(), "/token": RateLimit.credentials()},
    )
    resolved = _rate_limit_override_map([spec], SecurityConfig())
    assert resolved == {
        "/api/v1/auth/login": (RateLimit.credentials().requests, 60),
        "/api/v1/auth/token": (RateLimit.credentials().requests, 60),
    }
    assert "/api/v1/auth" not in resolved, (
        "the mount itself is not capped, so /refresh keeps the application's general "
        "limit (ADR 0140)"
    )


def test_an_override_only_displaces_the_keys_it_actually_covers() -> None:
    """Dropping is scoped to the prefix, not to the capability or to a shared stem.

    Two traps a looser implementation falls into: removing every key the capability
    declared rather than only the covered ones, and treating a string prefix as covering
    a sibling whose name merely starts with the same characters (`/api/v1/authority`
    is not under `/api/v1/auth`).
    """
    auth = _spec_declaring(
        "auth", {"/login": RateLimit.credentials(), "/token": RateLimit.credentials()}
    )
    other = _spec_declaring("authority", {"/": RateLimit(requests=7, window_seconds=60)})
    loose = RateLimit(requests=1_000, window_seconds=60)

    # (a) A route-level override displaces that route and no other.
    per_route = _rate_limit_override_map(
        [auth, other],
        SecurityConfig(rate_limit_overrides=(("/api/v1/auth/login", loose),)),
    )
    assert per_route["/api/v1/auth/login"] == (1_000, 60)
    assert per_route["/api/v1/auth/token"] == (RateLimit.credentials().requests, 60), (
        "only the covered key is displaced; dropping everything the capability declared "
        "would take /token's cap away as a side effect"
    )

    # (b) A MOUNT-level override displaces the routes beneath it -- and must not touch a
    # sibling mount whose name merely starts with the same characters. `/api/v1/authority`
    # is not under `/api/v1/auth`, and the difference is the separator: a `startswith`
    # without it silently uncaps an unrelated capability. This case needs the mount-level
    # prefix to exist at all; asserted with `/api/v1/auth/login` as the override it proves
    # nothing, because no sibling starts with that.
    per_mount = _rate_limit_override_map(
        [auth, other],
        SecurityConfig(rate_limit_overrides=(("/api/v1/auth", loose),)),
    )
    assert per_mount["/api/v1/auth"] == (1_000, 60)
    assert "/api/v1/auth/login" not in per_mount and "/api/v1/auth/token" not in per_mount
    assert per_mount["/api/v1/authority"] == (7, 60), (
        "a sibling mount sharing a name stem is not covered by the override; the "
        "separator is what distinguishes /api/v1/auth/... from /api/v1/authority"
    )


def test_an_application_override_never_displaces_another_one() -> None:
    """Dropping covers the CAPABILITY's keys, and must not reach the app's own.

    The fix removes keys an override covers, and the obvious way to write it -- delete
    out of the map while layering the application's entries into that same map -- makes
    a later, broader override delete an earlier, narrower one. Declaring
    `(("/api/v1/auth/login", tight), ("/api/v1/auth", loose))` then loses the `/login`
    cap entirely, while writing the same two lines in the other order keeps it.

    That is the exact defect this whole change exists to remove -- a declared limit that
    silently does nothing -- reappearing on the recovery path ADR 0143 prescribes, which
    is to re-declare the routes you care about. And it fails in the dangerous direction:
    the route that quietly loosens is the credential route.
    """
    spec = _spec_declaring(
        "auth",
        {"/login": RateLimit.credentials(), "/token": RateLimit.credentials()},
    )
    tight = RateLimit(requests=3, window_seconds=60)
    loose = RateLimit(requests=1_000, window_seconds=60)

    for order in (
        (("/api/v1/auth/login", tight), ("/api/v1/auth", loose)),
        (("/api/v1/auth", loose), ("/api/v1/auth/login", tight)),
    ):
        resolved = _rate_limit_override_map(
            [spec], SecurityConfig(rate_limit_overrides=order)
        )
        assert resolved["/api/v1/auth/login"] == (3, 60), (
            "both of the application's own declarations survive, whichever order they "
            f"are written in; lost /login with {order}"
        )
        assert resolved["/api/v1/auth"] == (1_000, 60)
        assert "/api/v1/auth/token" not in resolved, (
            "the capability key beneath the mount override is still displaced"
        )


def test_a_shorter_window_is_a_loosening_even_at_the_same_count(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A rate is a count OVER a window, and the notice has to compare the pair.

    Both sides carry their own `window_seconds` and the two need not match, so comparing
    counts alone reads 30-per-second as no change against a capability's 30-per-minute --
    a sixtyfold loosening of a credential route, silent in the one place that exists to
    speak about it. It is wrong in the other direction too: 100-per-hour is a twelfth of
    30-per-minute and would be announced as a raise, which is the false alarm that
    teaches a reader to stop reading the line.
    """
    spec = _spec_declaring("auth", {"/login": RateLimit(requests=30, window_seconds=60)})

    with caplog.at_level(logging.WARNING):
        _warn_loosened_capability_limit_in_production(
            [spec],
            SecurityConfig(
                rate_limit_overrides=(
                    ("/api/v1/auth", RateLimit(requests=30, window_seconds=1)),
                )
            ),
        )
    assert any("is raised to 30/1s" in record.getMessage() for record in caplog.records), (
        "same count, one sixtieth of the window: a raise the count comparison cannot see"
    )

    caplog.clear()
    with caplog.at_level(logging.WARNING):
        _warn_loosened_capability_limit_in_production(
            [spec],
            SecurityConfig(
                rate_limit_overrides=(
                    ("/api/v1/auth", RateLimit(requests=100, window_seconds=3600)),
                )
            ),
        )
    assert caplog.records == [], (
        "100/3600s is tighter per second than 30/60s; announcing it as a raise is the "
        "false alarm that makes the real one unreadable"
    )


def test_production_states_a_capability_limit_this_app_has_raised(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Raising a capability's credential limit is legal, and is said out loud.

    Restoring the precedence turns a dead lever into a live one, and the lever points at
    the routes that run a memory-hard hash on the miss path. `production_problems`
    already refuses the one move that is never right (disabling a limit); this is the
    move that is sometimes right, so it is stated rather than refused — the same bargain
    `_warn_unshared_idempotency_in_production` strikes.
    """
    spec = _spec_declaring("auth", {"/login": RateLimit.credentials()})
    config = SecurityConfig(
        rate_limit_overrides=(("/api/v1/auth", RateLimit(requests=1_000, window_seconds=60)),)
    )
    with caplog.at_level(logging.WARNING):
        _warn_loosened_capability_limit_in_production([spec], config)
    assert "/api/v1/auth/login" in caplog.text
    assert "1000" in caplog.text

    # A sibling mount sharing a name stem is not covered, so it is not reported. Same
    # separator bug as the map itself, and a false report here teaches the reader to
    # stop reading the line.
    caplog.clear()
    sibling = _spec_declaring("authority", {"/": RateLimit(requests=5, window_seconds=60)})
    with caplog.at_level(logging.WARNING):
        _warn_loosened_capability_limit_in_production([sibling], config)
    assert caplog.text == "", (
        "/api/v1/authority is not under the /api/v1/auth override; reporting it would be "
        "a false alarm about a capability nobody touched"
    )

    # Tightening is not loosening, and says nothing.
    caplog.clear()
    tighter = SecurityConfig(
        rate_limit_overrides=(("/api/v1/auth", RateLimit(requests=5, window_seconds=60)),)
    )
    with caplog.at_level(logging.WARNING):
        _warn_loosened_capability_limit_in_production([spec], tighter)
    assert caplog.text == ""
