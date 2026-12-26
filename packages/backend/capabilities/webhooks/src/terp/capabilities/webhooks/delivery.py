"""The ``WEBHOOK_DELIVER`` job: sign + POST one delivery, record the attempt, retry on failure.

This is the worker half of the webhook seam (the jobs design's §6 / §7): the external HTTP
call lives **here**, in a job handler that runs **post-commit, on a worker**, drained from
the durable outbox — never in an ``_after_write`` hook (which would dual-write the business
row and a remote call). The trigger (an event subscriber) only *enqueues* this job, atomically
with the business write; this handler delivers it off-request, and a failure **propagates** so
the :class:`~terp.core.RetryPolicy` + outbox worker retry with exponential backoff and
dead-letter after the attempt budget is spent.

Security controls applied on every attempt:

* an **SSRF re-check** of the target immediately before the request (DNS-rebinding defense,
  :mod:`terp.capabilities.webhooks.ssrf`);
* a versioned **HMAC-SHA256** signature over the timestamp, event, delivery id and exact
  JSON body, keyed by the subscription's stored ``secret`` — which never leaves the server;
* a strict outbound **timeout**, a bounded outbound **payload size**, a bounded **read** of
  whatever the subscriber answers with, and **no redirect following** (a 3xx is recorded as
  a failure, never chased to a possibly-disallowed host).

The outbound call is the injectable :data:`WebhookSender` seam, so tests drive the handler
with no real network I/O. Its default is the egress capability's transport rather than a
client of this capability's own: no HTTP client is imported here at all, and the platform
constructs exactly one, in ``terp.capabilities.egress``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

from sqlmodel import Field

from terp.core import (
    AppError,
    BaseSchema,
    JobContext,
    JobDefinition,
    JobVisibility,
    NotFoundError,
    RetryPolicy,
)

from terp.capabilities.egress import send_pinned
from terp.capabilities.webhooks.models import (
    OUTCOME_BLOCKED,
    OUTCOME_DELIVERED,
    OUTCOME_FAILED,
    OUTCOME_SKIPPED,
)
from terp.capabilities.webhooks.sealing import WebhookSecretError, unseal_secret
from terp.capabilities.webhooks.service import WebhookSubscriptionService
from terp.capabilities.webhooks.ssrf import (
    PinnedTarget,
    WebhookTargetError,
    resolve_pinned_target,
)
from terp.capabilities.webhooks.store import record_delivery

# Conservative secure outbound limits (Tier-B-style knobs with safe defaults).
_TIMEOUT_SECONDS: Final[float] = 10.0
_MAX_PAYLOAD_BYTES: Final[int] = 256 * 1024  # 256 KiB cap on the signed body
# What a subscriber may answer *with*. Nothing reads that body for meaning — only the status
# code decides the outcome — so this is not a protocol limit but a bound on how much one
# endpoint can make a worker allocate. The local transport this replaced read the reply whole
# and had no bound at all, which a receiver could turn into the worker's memory.
_MAX_RESPONSE_BYTES: Final[int] = 1024 * 1024
_SIGNATURE_HEADER: Final[str] = "X-Terp-Signature"
_TIMESTAMP_HEADER: Final[str] = "X-Terp-Webhook-Timestamp"
_EVENT_HEADER: Final[str] = "X-Terp-Event"
_DELIVERY_HEADER: Final[str] = "X-Terp-Delivery-Id"


def _utc_now() -> datetime:
    """UTC ``now`` provider for the signature timestamp (private so tests can patch it)."""
    return datetime.now(UTC)


class WebhookDeliveryError(AppError):
    """502 — a webhook delivery attempt failed; propagated so the outbox retries / dead-letters."""

    status_code = 502
    code = "webhook_delivery_failed"
    default_message = "The webhook endpoint did not accept the delivery."


class WebhookDeliveryPayload(BaseSchema):
    """The JSON-serializable payload carried by a ``WEBHOOK_DELIVER`` job (ids, not entities).

    It carries the subscription id (the handler re-loads the live row to read the current
    target / secret — neither rides the wire), a per-attempt-stable ``delivery_id`` the
    subscriber can dedupe on, the originating event name, and the event's public ``data``.
    *withheld* marks an event that is not declared public: it carries no ``data``, and the
    attempt is recorded as blocked instead of sent.
    """

    subscription_id: uuid.UUID
    delivery_id: uuid.UUID
    event: str = Field(max_length=128)
    data: dict[str, Any] = Field(default_factory=dict)
    withheld: bool = False


@dataclass(frozen=True)
class WebhookResponse:
    """The minimal result the handler needs from an outbound POST (the status code)."""

    status_code: int


# A sender performs the actual POST and returns a :class:`WebhookResponse`. It is injectable
# so tests drive the handler without real network I/O (mirroring the audit-sink / throttle-
# store seams); the default implementation calls the egress capability's transport.
WebhookSender = Callable[[PinnedTarget, bytes, dict[str, str]], WebhookResponse]


def _egress_sender(
    target: PinnedTarget, body: bytes, headers: dict[str, str]
) -> WebhookResponse:
    """Default sender: POST to *target* through the platform's one outbound transport.

    Everything that makes the request safe is the egress capability's and no longer this
    module's: the socket is repointed to the address :func:`resolve_pinned_target` just
    validated (so a DNS-rebinding attacker cannot land it on a private address after the
    check — the TOCTOU), TLS is still verified against the hostname via the
    ``sni_hostname`` extension, the timeout bounds the request, the read is bounded, and
    a redirect is never followed.

    What is left here is the webhook-shaped part, and it is one line: a delivery is
    judged by its status code alone.
    """
    response = send_pinned(
        target, "POST", body, headers, _TIMEOUT_SECONDS, _MAX_RESPONSE_BYTES
    )
    return WebhookResponse(status_code=response.status_code)


_active_sender: WebhookSender = _egress_sender


def set_webhook_sender(sender: WebhookSender) -> None:
    """Install the outbound HTTP *sender* (the seam tests replace with a fake)."""
    global _active_sender
    _active_sender = sender


def reset_webhook_sender() -> None:
    """Restore the default egress-backed sender (the test-isolation reset)."""
    global _active_sender
    _active_sender = _egress_sender


def active_webhook_sender() -> WebhookSender:
    """The sender the delivery handler currently posts through."""
    return _active_sender


def _sign(
    secret: str, timestamp: str, body: bytes, *, event: str, delivery_id: str
) -> str:
    """Authenticate routing and replay metadata as well as the unchanged body.

    v2 signs a domain prefix, a compact JSON array of the three header values, a
    newline, and the raw body. JSON escaping makes the boundary unambiguous even
    for unusual event names. Receivers must require v2; see docs/webhook-signatures.md.
    """
    metadata = json.dumps(
        [timestamp, delivery_id, event], separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    signed = b"terp-webhook-v2\n" + metadata + b"\n" + body
    digest = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return f"v2={digest}"


_service = WebhookSubscriptionService()


def deliver_webhook(ctx: JobContext, payload: WebhookDeliveryPayload) -> None:
    """Deliver one webhook: load the subscription, sign, POST, record the attempt.

    Runs in its own audited unit on a worker (``run_job``). A non-2xx response or a network
    error records a ``failed`` attempt and then **raises** :class:`WebhookDeliveryError`, so
    the outbox retries with backoff and dead-letters after the job's ``RetryPolicy`` budget.
    A removed / inactive subscription, an event that is not public, an SSRF-blocked target, or
    an oversized payload records a terminal attempt and returns without raising (a retry could
    not help).
    """
    try:
        subscription = _service.get(ctx.session, payload.subscription_id)
    except NotFoundError:
        record_delivery(
            ctx.session,
            subscription_id=payload.subscription_id,
            event=payload.event,
            outcome=OUTCOME_SKIPPED,
            attempt=ctx.attempt,
            last_error="subscription no longer exists",
        )
        return
    if not subscription.active:
        record_delivery(
            ctx.session,
            subscription_id=subscription.id,
            event=payload.event,
            outcome=OUTCOME_SKIPPED,
            attempt=ctx.attempt,
            last_error="subscription is inactive",
        )
        return
    if payload.withheld:
        record_delivery(
            ctx.session,
            subscription_id=subscription.id,
            event=payload.event,
            outcome=OUTCOME_BLOCKED,
            attempt=ctx.attempt,
            last_error=(
                "not sent: the event is not declared public. A webhook sends only an event "
                "declared with visibility=EventVisibility.PUBLIC"
            ),
        )
        return  # what the app declared does not change between attempts

    body = json.dumps(payload.data, separators=(",", ":"), sort_keys=True).encode("utf-8")
    if len(body) > _MAX_PAYLOAD_BYTES:
        record_delivery(
            ctx.session,
            subscription_id=subscription.id,
            event=payload.event,
            outcome=OUTCOME_FAILED,
            attempt=ctx.attempt,
            last_error=f"payload exceeds the {_MAX_PAYLOAD_BYTES}-byte cap",
        )
        return  # an oversized payload is deterministic — do not waste retries on it

    try:
        pinned = resolve_pinned_target(subscription.target_url)
    except WebhookTargetError as exc:
        record_delivery(
            ctx.session,
            subscription_id=subscription.id,
            event=payload.event,
            outcome=OUTCOME_BLOCKED,
            attempt=ctx.attempt,
            last_error=exc.message,
        )
        return  # an SSRF-blocked target is deterministic — do not retry it

    try:
        # Sealed at rest (ADR 0076): the plaintext exists only here, at signing time.
        signing_secret = unseal_secret(subscription.secret)
    except WebhookSecretError as exc:
        record_delivery(
            ctx.session,
            subscription_id=subscription.id,
            event=payload.event,
            outcome=OUTCOME_FAILED,
            attempt=ctx.attempt,
            last_error=exc.message,
        )
        return  # a secret that no longer unseals is deterministic — do not retry it

    timestamp = str(int(_utc_now().timestamp()))
    headers = {
        "Content-Type": "application/json",
        _TIMESTAMP_HEADER: timestamp,
        _SIGNATURE_HEADER: _sign(
            signing_secret, timestamp, body,
            event=payload.event, delivery_id=str(payload.delivery_id),
        ),
        _EVENT_HEADER: payload.event,
        _DELIVERY_HEADER: str(payload.delivery_id),
    }
    try:
        response = active_webhook_sender()(pinned, body, headers)
    except Exception as exc:  # any transport error becomes a recorded, retried failure
        record_delivery(
            ctx.session,
            subscription_id=subscription.id,
            event=payload.event,
            outcome=OUTCOME_FAILED,
            response_code=None,
            attempt=ctx.attempt,
            last_error=f"request error: {exc}",
        )
        raise WebhookDeliveryError(
            f"webhook request to subscription {subscription.id} failed"
        ) from exc

    if 200 <= response.status_code < 300:
        record_delivery(
            ctx.session,
            subscription_id=subscription.id,
            event=payload.event,
            outcome=OUTCOME_DELIVERED,
            response_code=response.status_code,
            attempt=ctx.attempt,
        )
        return
    record_delivery(
        ctx.session,
        subscription_id=subscription.id,
        event=payload.event,
        outcome=OUTCOME_FAILED,
        response_code=response.status_code,
        attempt=ctx.attempt,
        last_error=f"endpoint returned HTTP {response.status_code}",
    )
    raise WebhookDeliveryError(
        f"webhook delivery to subscription {subscription.id} failed with "
        f"HTTP {response.status_code}"
    )


# The typed job contract a consumer wires into its control-plane ``JobCatalog`` so the
# trigger can enqueue it (and the outbox worker resolve its handler by name). Retries lean
# on the outbox: five attempts with exponential backoff, then dead-letter.
WEBHOOK_DELIVER = JobDefinition(
    name="webhooks.delivery.send",
    payload_schema=WebhookDeliveryPayload,
    handler=deliver_webhook,
    retry=RetryPolicy(max_attempts=5, backoff_seconds=10.0),
    queue="webhooks",
    visibility=JobVisibility.INTERNAL,
)


__all__ = [
    "WEBHOOK_DELIVER",
    "WebhookDeliveryError",
    "WebhookDeliveryPayload",
    "WebhookResponse",
    "WebhookSender",
    "active_webhook_sender",
    "deliver_webhook",
    "reset_webhook_sender",
    "set_webhook_sender",
]
