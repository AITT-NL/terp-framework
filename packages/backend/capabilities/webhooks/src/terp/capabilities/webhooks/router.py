"""Owner-scoped admin router for webhooks: subscription CRUD + a read-only delivery log.

Self-registering (``module``): the kernel's entry-point discovery mounts it at
``/api/v1/webhooks`` with no composition-root edit. Webhooks are a privileged, SSRF-sensitive
outbound-network capability, so it asks for ``terp.webhooks.read`` / ``terp.webhooks.manage`` (ADR 0283); ``WebhookSubscription`` also
composes ``OwnedMixin``, so the **per-row** write gate (an admin may edit / delete only their
*own* subscription) is enforced centrally by ``BaseService`` — the routes carry no ownership
logic. The signing ``secret`` is supplied on create / update and is **never** returned
(``WebhookSubscriptionRead`` omits it). A target URL is SSRF-validated at the boundary
(:func:`validate_webhook_target`, 422). The delivery log is append-only, exposed read-only.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter

from terp.core import WriteSessionDep, ModuleSpec, Page, PaginationDep, Policy, SessionDep, operation, app_wide

from terp.capabilities.webhooks.operations import (
    WEBHOOKS_CREATE_SUBSCRIPTION,
    WEBHOOKS_DELETE_SUBSCRIPTION,
    WEBHOOKS_GET_SUBSCRIPTION,
    WEBHOOKS_LIST_DELIVERIES,
    WEBHOOKS_LIST_SUBSCRIPTIONS,
    WEBHOOKS_UPDATE_SUBSCRIPTION,
)
from terp.capabilities.webhooks.permissions import WEBHOOKS_MANAGE, WEBHOOKS_READ
from terp.capabilities.webhooks.schemas import (
    WebhookDeliveryRead,
    WebhookSubscriptionCreate,
    WebhookSubscriptionRead,
    WebhookSubscriptionUpdate,
)
from terp.capabilities.webhooks.service import WebhookSubscriptionService, list_deliveries
from terp.capabilities.webhooks.ssrf import validate_webhook_target

router = APIRouter(tags=["webhooks"])
_service = WebhookSubscriptionService()


@router.get("/subscriptions", response_model=Page[WebhookSubscriptionRead])
@operation(WEBHOOKS_LIST_SUBSCRIPTIONS)
def list_subscriptions(
    session: SessionDep, pagination: PaginationDep
) -> Page[WebhookSubscriptionRead]:
    rows, total = _service.list(session, skip=pagination.skip, limit=pagination.limit)
    return Page[WebhookSubscriptionRead].of(
        [WebhookSubscriptionRead.model_validate(row) for row in rows], total, pagination
    )


@router.post("/subscriptions", response_model=WebhookSubscriptionRead, status_code=201)
@operation(WEBHOOKS_CREATE_SUBSCRIPTION)
def create_subscription(
    payload: WebhookSubscriptionCreate, session: WriteSessionDep
) -> WebhookSubscriptionRead:
    validate_webhook_target(payload.target_url)
    return WebhookSubscriptionRead.model_validate(_service.create(session, payload))


@router.get("/subscriptions/{subscription_id}", response_model=WebhookSubscriptionRead)
@operation(WEBHOOKS_GET_SUBSCRIPTION)
def get_subscription(
    subscription_id: uuid.UUID, session: SessionDep
) -> WebhookSubscriptionRead:
    return WebhookSubscriptionRead.model_validate(_service.get(session, subscription_id))


@router.patch("/subscriptions/{subscription_id}", response_model=WebhookSubscriptionRead)
@operation(WEBHOOKS_UPDATE_SUBSCRIPTION)
def update_subscription(
    subscription_id: uuid.UUID, payload: WebhookSubscriptionUpdate, session: WriteSessionDep
) -> WebhookSubscriptionRead:
    if payload.target_url is not None:
        validate_webhook_target(payload.target_url)
    return WebhookSubscriptionRead.model_validate(
        _service.update(session, subscription_id, payload)
    )


@router.delete("/subscriptions/{subscription_id}", status_code=204)
@operation(WEBHOOKS_DELETE_SUBSCRIPTION)
def delete_subscription(subscription_id: uuid.UUID, session: SessionDep) -> None:
    _service.delete(session, subscription_id)


@router.get("/deliveries", response_model=Page[WebhookDeliveryRead])
@operation(WEBHOOKS_LIST_DELIVERIES)
def list_webhook_deliveries(
    session: SessionDep,
    pagination: PaginationDep,
    subscription_id: uuid.UUID | None = None,
) -> Page[WebhookDeliveryRead]:
    rows, total = list_deliveries(
        session, pagination=pagination, subscription_id=subscription_id
    )
    return Page[WebhookDeliveryRead].of(
        [WebhookDeliveryRead.model_validate(row) for row in rows], total, pagination
    )


module = ModuleSpec(
    name="webhooks",
    router=router,
    tenancy=app_wide(reason="a webhook sends an event of the whole app to another system"),
    policy=Policy(read=WEBHOOKS_READ, write=WEBHOOKS_MANAGE),
)


__all__ = ["module", "router"]
