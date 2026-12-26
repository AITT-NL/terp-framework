"""``SecurityConfig`` — the application's central security control plane.

One typed, validated object declares every HTTP cross-cutting security control:
response headers, CORS (deny-by-default), the request body-size cap, the
rate-limit, and the request-id header name. The composition root installs the
matching middleware from this single declaration, so two modules can never ship
divergent security postures (no drift), and a module cannot hand-roll its own
(enforced by the ``terp.arch`` ``no_adhoc_middleware`` rule).

Secure-by-default, with one deliberately *explicit* control: CORS denies all
cross-origin access by default, and a production boot **refuses** until the app
makes a conscious choice — declare an allowlist with :meth:`CorsPolicy.allow`, or
opt out with a reason via :meth:`CorsPolicy.disabled`. A control may be absent
only on purpose, never by accident.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from terp.core.tenants import TENANT_HEADER

if TYPE_CHECKING:  # pragma: no cover - typing only
    from starlette.requests import Request

_DEFAULT_PERMISSIONS_POLICY: Final[str] = (
    "accelerometer=(), camera=(), geolocation=(), gyroscope=(), "
    "magnetometer=(), microphone=(), payment=(), usb=()"
)
_DEFAULT_CSP: Final[str] = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
#: ``no-store`` rather than ``no-cache``: the latter permits a cache to *hold* the
#: response and merely revalidate it, which for a token response is the part that
#: matters. ``private`` is implied and omitted.
_DEFAULT_CACHE_CONTROL: Final[str] = "no-store"
_DEFAULT_HSTS: Final[str] = "max-age=63072000; includeSubDomains; preload"
#: An origin as a browser serialises it: scheme, host (a name, an IPv4 address or a bracketed
#: IPv6 one) and an optional port, lower-case, with nothing after.
_ORIGIN: Final = re.compile(
    r"https?://(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*"
    r"|\[[0-9a-f:.]+\])(?::[0-9]{1,5})?"
)

_DEFAULT_CORS_METHODS: Final[tuple[str, ...]] = (
    "GET",
    "POST",
    "PUT",
    "PATCH",
    "DELETE",
    "OPTIONS",
)
_DEFAULT_CORS_HEADERS: Final[tuple[str, ...]] = (
    "Authorization",
    "Content-Type",
    "X-Request-ID",
    TENANT_HEADER,
)


@dataclass(frozen=True)
class SecurityHeaders:
    """The security-relevant response headers applied to every response.

    ``hsts`` is applied only outside local development (a plain-HTTP localhost
    must not be pinned to HTTPS); set it to ``None`` to disable entirely.

    ``cache_control`` defaults to ``no-store`` and is the newest of them. An API
    that mints bearer tokens and serves per-caller data was saying nothing at all
    about caching, which leaves the decision to every intermediary's heuristics:
    a shared proxy, a CDN in front of the origin, or the browser's own
    back-forward cache may retain a login response — a body whose entire content
    is a credential — and hand it to the next reader of that URL. ``no-store`` is
    the right default for the whole surface rather than for the token routes
    alone, because the same argument covers every authenticated read. A route
    that is genuinely public and cacheable sets its own ``Cache-Control`` and
    keeps it: these headers are applied with ``setdefault``, so a handler that
    has already answered the question wins.
    """

    x_content_type_options: str = "nosniff"
    x_frame_options: str = "DENY"
    referrer_policy: str = "strict-origin-when-cross-origin"
    permissions_policy: str = _DEFAULT_PERMISSIONS_POLICY
    content_security_policy: str = _DEFAULT_CSP
    cache_control: str | None = _DEFAULT_CACHE_CONTROL
    hsts: str | None = _DEFAULT_HSTS

    def as_headers(self, *, include_hsts: bool) -> dict[str, str]:
        """Render the configured headers (HSTS included only when *include_hsts*)."""
        headers = {
            "X-Content-Type-Options": self.x_content_type_options,
            "X-Frame-Options": self.x_frame_options,
            "Referrer-Policy": self.referrer_policy,
            "Permissions-Policy": self.permissions_policy,
            "Content-Security-Policy": self.content_security_policy,
        }
        if self.cache_control:
            headers["Cache-Control"] = self.cache_control
        if include_hsts and self.hsts:
            headers["Strict-Transport-Security"] = self.hsts
        return headers


@dataclass(frozen=True)
class CorsPolicy:
    """Cross-origin browser access — deny-by-default.

    The default (:meth:`deny_all`) blocks all cross-origin access *and* is marked
    unconfigured, so a production boot refuses until the app makes an explicit
    choice. ``allow_origins`` is never ``"*"`` together with credentials (a
    browser-rejected, dangerous combination) — that is a construction error.
    """

    allow_origins: tuple[str, ...] = ()
    allow_credentials: bool = False
    allow_methods: tuple[str, ...] = _DEFAULT_CORS_METHODS
    allow_headers: tuple[str, ...] = _DEFAULT_CORS_HEADERS
    expose_headers: tuple[str, ...] = ("X-Request-ID",)
    configured: bool = False
    disabled_reason: str | None = None
    #: The allowlist is each environment's own, read from ``BACKEND_CORS_ORIGINS`` when the
    #: app is composed (:meth:`from_environment`). ``allow_origins`` is empty until then.
    origins_from_environment: bool = False

    def __post_init__(self) -> None:
        if self.is_wildcard and self.allow_credentials:
            raise ValueError(
                "CORS cannot combine a '*' origin with credentials; name explicit origins"
            )

    @classmethod
    def deny_all(cls) -> CorsPolicy:
        """The unset, secure default: no cross-origin access, not yet acknowledged."""
        return cls()

    @classmethod
    def disabled(cls, *, reason: str) -> CorsPolicy:
        """Run with no cross-origin access as a conscious, greppable opt-out."""
        if not reason or not reason.strip():
            raise ValueError("CorsPolicy.disabled(reason=...) requires a non-empty justification")
        return cls(configured=True, disabled_reason=reason.strip())

    @classmethod
    def allow(
        cls,
        origins: Iterable[str],
        *,
        allow_credentials: bool = False,
        allow_methods: Iterable[str] = _DEFAULT_CORS_METHODS,
        allow_headers: Iterable[str] = _DEFAULT_CORS_HEADERS,
        expose_headers: Iterable[str] = ("X-Request-ID",),
    ) -> CorsPolicy:
        """Allow a fixed allowlist of cross-origin browser origins."""
        normalized = tuple(origins)
        if not normalized:
            raise ValueError(
                "CorsPolicy.allow(origins) needs at least one origin; "
                "use CorsPolicy.disabled(reason=...) to run with no CORS"
            )
        return cls(
            allow_origins=normalized,
            allow_credentials=allow_credentials,
            allow_methods=tuple(allow_methods),
            allow_headers=tuple(allow_headers),
            expose_headers=tuple(expose_headers),
            configured=True,
        )

    @classmethod
    def from_environment(
        cls,
        *,
        allow_credentials: bool = False,
        allow_methods: Iterable[str] = _DEFAULT_CORS_METHODS,
        allow_headers: Iterable[str] = _DEFAULT_CORS_HEADERS,
        expose_headers: Iterable[str] = ("X-Request-ID",),
    ) -> CorsPolicy:
        """Allow the browser origins the environment names in ``BACKEND_CORS_ORIGINS``.

        Which origins may call an API from a browser is a fact of where it is deployed: the
        same build runs on a test address and a production one. Declared this way, the
        allowlist is read from the environment when the app is composed, and an environment
        that names none serves no cross-origin access at all, which is the state
        :meth:`disabled` declares. ``*`` and an entry that is not an origin are refused at
        boot, in every environment (ADR 0210).
        """
        return cls(
            allow_credentials=allow_credentials,
            allow_methods=tuple(allow_methods),
            allow_headers=tuple(allow_headers),
            expose_headers=tuple(expose_headers),
            configured=True,
            origins_from_environment=True,
        )

    def with_environment_origins(self, origins: Iterable[str]) -> CorsPolicy | str:
        """This policy with the allowlist *origins*, or why one of them cannot be taken.

        A browser sends ``Origin`` as scheme, host and port, lower-case, with no path and no
        trailing slash, and the comparison is exact: an entry in another form never matches,
        so it is refused with the form it should take instead of silently opening nothing.
        """
        named = tuple(origins)
        for origin in named:
            if not isinstance(origin, str) or _ORIGIN.fullmatch(origin) is None:
                return (
                    f"BACKEND_CORS_ORIGINS names {origin!r}, which is not a browser origin "
                    "(allowed: scheme, host and optional port in lower case, with no path "
                    "and no trailing slash, such as https://app.example.com; never '*')"
                )
        return dataclasses.replace(self, allow_origins=named)

    @property
    def is_wildcard(self) -> bool:
        return "*" in self.allow_origins

    @property
    def enabled(self) -> bool:
        """True when an allowlist should actually be served by the CORS middleware."""
        return bool(self.allow_origins) and self.disabled_reason is None


@dataclass(frozen=True)
class RateLimit:
    """A fixed-window request-rate cap for one client address; ``requests <= 0`` disables it.

    The default is the application's general limit, and it is sized for an office rather than
    a person: everybody behind one connection to the internet has one address (ADR 0252).

    :meth:`general` is a declaration rather than a number: the application's general limit,
    counted in a bucket of its own (ADR 0138). It is read where a module's declarations and an
    application's overrides are merged, so it follows whatever the application sets.
    """

    requests: int = 1_200
    window_seconds: int = 60
    #: Read as the application's general limit where it is declared: :meth:`general`.
    follows_general: bool = False

    def __post_init__(self) -> None:
        if self.window_seconds <= 0:
            raise ValueError("RateLimit.window_seconds must be positive")

    @classmethod
    def general(cls) -> RateLimit:
        """The application's general limit, counted in a bucket of its own (ADR 0138).

        For a route whose requests cost what ordinary ones do, but which should not spend
        the rest of the API's allowance: a media link a player reads with many range
        requests. A number written instead holds the route to the framework's default even
        where the application set its general limit tighter.
        """
        return cls(follows_general=True)

    def resolved(self, general: RateLimit) -> RateLimit:
        """This limit, with :meth:`general` read as the application's *general* limit."""
        return general if self.follows_general else self

    @property
    def enabled(self) -> bool:
        return self.requests > 0

    @classmethod
    def disabled(cls) -> RateLimit:
        """An explicitly disabled rate limit (rejected by production guardrails)."""
        return cls(requests=0)

    @classmethod
    def credentials(cls) -> RateLimit:
        """The tighter cap a credential-verifying mount declares for itself.

        The general limit is sized for an application's ordinary traffic, where a
        request costs a query. A credential endpoint is not ordinary traffic: every
        attempt runs a **deliberately expensive** password hash — Argon2, memory-hard
        by design — and runs it on the miss paths too, because an unknown subject must
        cost the same as a wrong secret or the timing difference enumerates accounts.
        So the property that makes the credential check safe against a guesser is the
        same property that makes the endpoint the cheapest way to spend the server's
        CPU, and the general allowance was never chosen with that in mind.

        Thirty per minute per caller: one attempt every two seconds sustained, which no
        person reaches and no honest client needs, against a fortieth of the attempts the
        general limit would have allowed a single address to make. It is a ceiling on
        one address rather than a defence against many — a distributed guesser is what
        the per-account lockout is for — and the two are deliberately different
        controls, because a per-address lockout cannot exist (it would let anyone take
        an office offline) and a per-account one cannot bound CPU (the attempt is paid
        for before the account is known).
        """
        return cls(requests=30, window_seconds=60)


@dataclass(frozen=True)
class SecurityConfig:
    """The single security declaration consumed by ``create_app``.

    A safe default is provided so existing apps boot unchanged; the one control
    that cannot be defaulted safely — *which* cross-origins to trust — must be
    declared before production (see :meth:`production_problems`).

    ``trusted_proxy_hops`` declares how many reverse-proxy hops the app's own code puts
    in front of it, each trusted to append an ``X-Forwarded-For`` entry. It defaults to
    ``0`` (the direct TCP peer identifies the caller — forwarding headers are
    attacker-supplied and ignored). A deployment behind one trusted proxy (e.g. the
    shipped nginx same-origin profile) sets ``1`` so per-caller controls — the rate
    limit, the OIDC callback throttle — key on the *real* client address instead of
    collapsing every caller onto the proxy's IP. A deploy tool's own edge is not counted
    here: that tool sets ``TERP_EDGE_HOPS``, and ``create_app`` adds it (ADR 0220).
    """

    headers: SecurityHeaders = field(default_factory=SecurityHeaders)
    cors: CorsPolicy = field(default_factory=CorsPolicy.deny_all)
    rate_limit: RateLimit = field(default_factory=RateLimit)
    #: Per-path-prefix rate limits, longest prefix wins (ADR 0115). A path that
    #: matches an entry is counted in that entry's OWN bucket, so exhausting one
    #: family cannot 429 another: a credential endpoint and an asset read share a
    #: process, not a counter. Everything unmatched keeps ``rate_limit``. The shape
    #: deliberately mirrors the per-mount ``max_request_bytes`` map (ADR 0067) --
    #: one way to scope a limit to a path, not two.
    #:
    #: Declared as a mapping and normalised to a tuple of pairs, because every other
    #: field on this frozen config is hashable and a dict field would quietly take
    #: that away -- the same reason ``CorsPolicy`` keeps its origins in a tuple.
    rate_limit_overrides: tuple[tuple[str, RateLimit], ...] = ()
    max_request_bytes: int = 1024 * 1024
    request_id_header: str = "X-Request-ID"
    trusted_proxy_hops: int = 0
    #: Serve the FastAPI docs endpoints (``/docs`` / ``/redoc`` / ``/openapi.json``)
    #: in PRODUCTION. Off by default (secure-by-default: a production API's full
    #: schema is not public information); development always serves them. The
    #: openapi document itself stays exportable via ``terp openapi`` either way.
    expose_api_docs: bool = False

    def __post_init__(self) -> None:
        if isinstance(self.rate_limit_overrides, Mapping):
            object.__setattr__(
                self, "rate_limit_overrides", tuple(self.rate_limit_overrides.items())
            )
        if self.max_request_bytes <= 0:
            raise ValueError("SecurityConfig.max_request_bytes must be positive")
        if not self.request_id_header.strip():
            raise ValueError("SecurityConfig.request_id_header must be a non-empty header name")
        if self.trusted_proxy_hops < 0:
            raise ValueError("SecurityConfig.trusted_proxy_hops must be zero or positive")
        if self.rate_limit.follows_general:
            raise ValueError(
                "SecurityConfig.rate_limit is the general limit itself; give it numbers "
                "(RateLimit(requests=..., window_seconds=...)), not RateLimit.general()"
            )
        for prefix, _limit in self.rate_limit_overrides:
            if not prefix.startswith("/"):
                raise ValueError(
                    "SecurityConfig.rate_limit_overrides keys are path prefixes and must "
                    f"start with '/': {prefix!r}"
                )

    @classmethod
    def default(cls) -> SecurityConfig:
        """The compatibility security config: safe headers/limits, CORS unset."""
        return cls()

    def production_problems(self) -> list[str]:
        """Every reason this config is unsafe to boot in production (fail-fast).

        Returns an empty list when the config is production-safe. The composition
        root raises ``BootError`` when this is non-empty under
        ``ENVIRONMENT == "production"``.
        """
        problems: list[str] = []
        if not self.cors.configured:
            problems.append(
                "CORS is unset; declare CorsPolicy.from_environment(), "
                "CorsPolicy.allow([...]) or CorsPolicy.disabled(reason=...) before production"
            )
        if self.cors.is_wildcard:
            problems.append("CORS must not allow '*' in production")
        if not self.rate_limit.enabled:
            problems.append("rate limiting must be enabled in production")
        # A disabled override is the same hole as a disabled global limit, one path
        # family wide -- and a quieter one, because the global limit still reads as
        # enabled. It is named by prefix so the reason is actionable.
        for prefix, limit in sorted(self.rate_limit_overrides):
            if not limit.enabled:
                problems.append(
                    f"rate limiting is disabled for {prefix!r}; a per-prefix override "
                    "may lower or raise a limit, not remove it, in production"
                )
        return problems


__all__ = [
    "CorsPolicy",
    "RateLimit",
    "SecurityConfig",
    "SecurityHeaders",
    "client_ip",
]


def client_ip(request: Request) -> str:
    """The caller's client address, honouring the app's trusted-proxy declaration.

    The one sanctioned way to identify a caller by network address (per-caller
    throttles, lockout keys, access logs). It reads the address the central
    ``ClientIpMiddleware`` resolved from ``SecurityConfig.trusted_proxy_hops`` —
    so behind a declared proxy it is the real client, never the proxy — and falls
    back to the direct TCP peer (or ``"anonymous"``) when the stack has not run
    (e.g. a bare test app). A module must never parse ``X-Forwarded-For`` itself:
    with no trust declaration the header is attacker-supplied.
    """
    resolved = getattr(request.state, "client_ip", None)
    if resolved:
        return str(resolved)
    if request.client is not None:
        return request.client.host
    return "anonymous"
