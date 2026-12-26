"""The SSO login router + ``ModuleSpec`` builder for the OIDC capability (ADR 0058).

Two public routes per configured provider, shaped for a SPA client:

* ``GET /{provider}/authorize`` opens a flow — generates ``state`` / ``nonce`` / PKCE
  verifier into the single-use state store and returns the IdP authorize URL; and
* ``POST /{provider}/callback`` finishes it — consumes the state (single-use,
  expiring), exchanges the code (PKCE verifier + client secret), fully validates the
  ID token, resolves a principal through the app-wired identity seam, and mints a
  normal **Terp** session (the IdP's tokens are used once and discarded).

The capability owns protocol, never users: ``resolve_or_provision(session, claims)``
is the one identity seam (the ``authenticate`` analog), app-wired to the identity
capability's federated store. Token minting reuses the auth capability's machinery
unchanged — the ``tenant_resolver`` / ``token_version_resolver`` (ADR 0031) /
``refresh_issuer`` (ADR 0054) seams — so revocation, ``/refresh``, ``/me``, and
``/logout`` cover an SSO session exactly as a password one.

A sealed (``enc:v1:``) client secret requires the app-wired ``secret_resolver`` (the
app's single allowlisted decrypt site, ADR 0055); a sealed secret with no resolver is
refused at construction, and the capability itself never calls ``decrypt_config``.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, datetime
from collections.abc import Callable, Sequence

from fastapi import APIRouter, Request, Response
from sqlmodel import Session

from terp.core import (
    AppError,
    AuthenticationError,
    ModuleSpec,
    NotFoundError,
    Policy,
    Principal,
    RateLimit,
    SessionDep,
    client_ip,
    is_sealed_config,
    operation,
    no_idempotency,
    route_policy,
    settings,
    app_wide,
)

from terp.capabilities.egress import Observer, Resolver, Sender
from terp.capabilities.auth import (
    AccessToken,
    LoginTenantResolver,
    LoginThrottle,
    RefreshIssuer,
    TokenVersionResolver,
    create_access_token,
    resolve_token_version,
    set_refresh_cookie,
)

from terp.capabilities.oidc.client import OIDCClient
from terp.capabilities.oidc.config import OIDCClaims, OIDCProviderConfig
from terp.capabilities.oidc.operations import OIDC_AUTHORIZE, OIDC_CALLBACK
from terp.capabilities.oidc.schemas import AuthorizationRequest, OIDCCallbackRequest
from terp.capabilities.oidc.state import (
    InMemoryStateStore,
    OIDCStateStore,
    code_challenge_s256,
)

# The one identity seam (the ``authenticate`` analog): validated claims in, a
# principal (or a refusal) out. App-wired so OIDC never imports where users live.
IdentityResolver = Callable[[Session, OIDCClaims], Principal | None]
# Unseal a sealed client secret — app-wired to its single allowlisted decrypt site
# (ADR 0055); the capability never decrypts.
SecretResolver = Callable[[str], str]


def _state_cookie_name(state: str) -> str:
    """One host-only transaction cookie per flow, allowing independent browser tabs."""
    prefix = "__Host-terp-oidc-" if settings.refresh_cookie_secure else "terp-oidc-"
    return prefix + hashlib.sha256(state.encode()).hexdigest()[:32]


def _throttle_key(provider: str, request: Request) -> str:
    """Per-source lockout key for the callback (the login-throttle analog).

    Keys on the centrally resolved client address (``terp.core.client_ip``), so a
    deployment that declared ``SecurityConfig.trusted_proxy_hops`` throttles the
    real caller rather than collapsing everyone onto the proxy's IP.
    """
    return f"oidc:{provider}:{client_ip(request)}"


class SsoNotConfiguredError(AppError):
    """503 — the SSO routes are mounted and this deployment configures no provider."""

    status_code = 503
    code = "sso_not_configured"
    default_message = "Single sign-on is not configured for this deployment."


def build_oidc_router(
    providers: Sequence[OIDCProviderConfig],
    resolve_or_provision: IdentityResolver,
    *,
    allow_no_provider: bool = False,
    tenant_resolver: LoginTenantResolver | None = None,
    token_version_resolver: TokenVersionResolver | None = None,
    refresh_issuer: RefreshIssuer | None = None,
    throttle: LoginThrottle | None = None,
    state_store: OIDCStateStore | None = None,
    secret_resolver: SecretResolver | None = None,
    sender: Sender | None = None,
    resolve: Resolver | None = None,
    observer: Observer | None = None,
) -> APIRouter:
    """Build the per-provider ``/authorize`` + ``/callback`` router (fail-fast).

    Construction refuses an empty or name-colliding registry, and a sealed client
    secret with no *secret_resolver* — a misconfigured provider fails the boot, not
    the first login.

    *allow_no_provider* is for an app whose providers are each environment's own. Which
    modules an app mounts may not depend on a setting (ADR 0211): the routes an app serves
    are then the same in every environment, and the access check sees them wherever it
    runs. Such an app mounts this router always, and where the environment configures no
    provider both routes answer the typed ``sso_not_configured`` refusal, a 503, instead
    of the module being absent.
    """
    if not providers and not allow_no_provider:
        raise ValueError(
            "build_oidc_router requires at least one OIDCProviderConfig; an app whose "
            "providers are set per environment mounts the routes always and passes "
            "allow_no_provider=True, so they refuse where none is configured"
        )
    registry: dict[str, OIDCProviderConfig] = {}
    for config in providers:
        if config.name in registry:
            raise ValueError(f"duplicate OIDC provider name {config.name!r}")
        if is_sealed_config(config.client_secret) and secret_resolver is None:
            raise ValueError(
                f"OIDC provider {config.name!r} has a sealed client_secret but no "
                "secret_resolver is wired; the capability never decrypts (ADR 0055)"
            )
        registry[config.name] = config

    clients = {
        name: OIDCClient(config, sender=sender, resolve=resolve, observer=observer)
        for name, config in registry.items()
    }
    store = state_store if state_store is not None else InMemoryStateStore()
    active_throttle = throttle if throttle is not None else LoginThrottle()

    def _client(provider: str) -> OIDCClient:
        if not clients:
            raise SsoNotConfiguredError()
        client = clients.get(provider)
        if client is None:
            raise NotFoundError(f"Unknown SSO provider {provider!r}.")
        return client

    def _client_secret(config: OIDCProviderConfig) -> str:
        if is_sealed_config(config.client_secret):
            assert secret_resolver is not None  # enforced at construction
            return secret_resolver(config.client_secret)
        return config.client_secret

    def _mint_access_token(session: Session, principal: Principal) -> tuple[str, int]:
        tenant = tenant_resolver(session, principal) if tenant_resolver is not None else None
        token_version = resolve_token_version(session, principal, token_version_resolver)
        return create_access_token(
            subject=principal.id,
            role=principal.role,
            tenant=tenant,
            token_version=token_version,
        ), token_version

    router = APIRouter(tags=["auth"])

    @router.get("/{provider}/authorize", response_model=AuthorizationRequest)
    @route_policy(
        Policy.public_write(
            reason="an SSO flow starts before the caller has any session to gate on"
        )
    )
    @operation(OIDC_AUTHORIZE)
    def authorize(provider: str, response: Response) -> AuthorizationRequest:
        client = _client(provider)
        state, pending = store.issue(provider)
        # The URL alone is not the browser binding: a caller can transfer its own
        # valid code/state to another browser. The HttpOnly cookie proves that the
        # callback came back through the user agent that started this transaction.
        response.set_cookie(
            _state_cookie_name(state), state,
            max_age=max(1, int((pending.expires_at - datetime.now(UTC)).total_seconds())),
            path="/", secure=settings.refresh_cookie_secure, httponly=True,
            samesite="none" if settings.REFRESH_COOKIE_SAMESITE == "none" else "lax",
        )
        response.headers["Cache-Control"] = "no-store"
        return AuthorizationRequest(
            provider=provider,
            authorization_url=client.authorization_url(
                state=state,
                nonce=pending.nonce,
                code_challenge=code_challenge_s256(pending.code_verifier),
            ),
        )

    @router.post("/{provider}/callback", response_model=AccessToken)
    @no_idempotency
    @route_policy(
        Policy.public_write(
            reason="the provider redirects an unauthenticated browser here; the code "
            "and the single-use state are the credentials"
        )
    )
    @operation(OIDC_CALLBACK)
    def callback(
        provider: str,
        payload: OIDCCallbackRequest,
        session: SessionDep,
        request: Request,
        response: Response,
    ) -> AccessToken:
        client = _client(provider)
        identifier = _throttle_key(provider, request)
        active_throttle.check(identifier)
        browser_state = request.cookies.get(_state_cookie_name(payload.state))
        if browser_state is None or not hmac.compare_digest(
            browser_state.encode(), payload.state.encode()
        ):
            active_throttle.record_failure(identifier)
            raise AuthenticationError()
        pending = store.consume(payload.state, provider)
        if pending is None:
            # Unknown, expired, replayed, or cross-provider state — the uniform 401.
            active_throttle.record_failure(identifier)
            raise AuthenticationError()
        id_token = client.exchange_code(
            code=payload.code,
            code_verifier=pending.code_verifier,
            client_secret=_client_secret(client.config),
        )
        claims = client.validate_id_token(id_token, nonce=pending.nonce)
        principal = resolve_or_provision(session, claims)
        if principal is None:
            active_throttle.record_failure(identifier)
            raise AuthenticationError()
        active_throttle.record_success(identifier)
        token, token_version = _mint_access_token(session, principal)
        response.delete_cookie(
            _state_cookie_name(payload.state), path="/",
            secure=settings.refresh_cookie_secure, httponly=True,
            samesite="none" if settings.REFRESH_COOKIE_SAMESITE == "none" else "lax",
        )
        response.headers["Cache-Control"] = "no-store"
        if refresh_issuer is not None:
            # The SSO session gets the same rotating refresh cookie a password login
            # does (ADR 0054), so reloads and /refresh work identically.
            set_refresh_cookie(
                response, refresh_issuer(session, principal.id, token_version=token_version)
            )
        return AccessToken(access_token=token)

    return router


def build_oidc_module(
    providers: Sequence[OIDCProviderConfig],
    resolve_or_provision: IdentityResolver,
    *,
    name: str = "oidc",
    allow_no_provider: bool = False,
    tenant_resolver: LoginTenantResolver | None = None,
    token_version_resolver: TokenVersionResolver | None = None,
    refresh_issuer: RefreshIssuer | None = None,
    throttle: LoginThrottle | None = None,
    state_store: OIDCStateStore | None = None,
    secret_resolver: SecretResolver | None = None,
    sender: Sender | None = None,
    resolve: Resolver | None = None,
    observer: Observer | None = None,
) -> ModuleSpec:
    """Build the SSO ``ModuleSpec`` (public authorize + callback endpoints)."""
    return ModuleSpec(
        name=name,
        tenancy=app_wide(reason="somebody signs in to the app before they work in a tenant"),
        router=build_oidc_router(
            providers,
            resolve_or_provision,
            allow_no_provider=allow_no_provider,
            tenant_resolver=tenant_resolver,
            token_version_resolver=token_version_resolver,
            refresh_issuer=refresh_issuer,
            throttle=throttle,
            state_store=state_store,
            secret_resolver=secret_resolver,
            sender=sender,
            resolve=resolve,
            observer=observer,
        ),
        policy=Policy.public_write(
            reason="SSO login endpoints must be reachable without a token"
        ),
        # The same cap the password mount declares on its credential routes, for the
        # same reason (ADR 0138): the callback exchanges a code and validates an ID
        # token against the provider, so an unauthenticated caller can drive outbound
        # requests and asymmetric signature verification from here. The per-source
        # callback throttle bounds a guesser; the rate limit bounds the work.
        #
        # Keyed at "/" -- the whole mount -- rather than per route (ADR 0140), because
        # unlike the password mount this one IS one cost class: both routes are steps of
        # the same interactive sign-in and neither is called on an ordinary page load.
        rate_limit={"/": RateLimit.credentials()},
    )


__all__ = [
    "IdentityResolver",
    "SecretResolver",
    "build_oidc_module",
    "build_oidc_router",
]
