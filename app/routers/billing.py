from __future__ import annotations

import json

import stripe
from fastapi import APIRouter, Depends, Header, HTTPException, Request

from app.config import Settings
from app.dependencies import settings_dep
from app.schemas import BillingCancelIn, CheckoutSessionIn, StripeWebhookAck
from app.services.profile_service import (
    create_profile_via_modal,
    delete_profiles_for_user,
    find_user_by_stripe_subscription,
    get_latest_subscription_for_user,
    get_onboarding_config,
    list_profiles_for_user,
    upsert_subscription,
)

router = APIRouter(prefix="/api/v1/billing", tags=["billing"])


def _price_for_plan(settings: Settings, plan: str) -> str:
    if plan == "basic":
        return settings.stripe_price_basic
    if plan == "pro":
        return settings.stripe_price_pro
    raise HTTPException(status_code=400, detail="unsupported plan")


@router.post("/checkout-session")
def create_checkout_session(payload: CheckoutSessionIn, settings: Settings = Depends(settings_dep)) -> dict:
    if not settings.is_stripe_enabled:
        raise HTTPException(status_code=400, detail="stripe is not configured")

    cfg = get_onboarding_config(payload.onboarding_config_id, require_unconsumed=True)
    if cfg["user_id"] != payload.user_id:
        raise HTTPException(status_code=400, detail="onboarding config user mismatch")

    stripe.api_key = settings.stripe_secret_key
    price_id = _price_for_plan(settings, payload.plan)
    if not price_id:
        raise HTTPException(status_code=400, detail=f"missing Stripe price for plan={payload.plan}")

    session = stripe.checkout.Session.create(
        mode="subscription",
        success_url=payload.success_url,
        cancel_url=payload.cancel_url,
        line_items=[{"price": price_id, "quantity": 1}],
        client_reference_id=payload.user_id,
        metadata={
            "user_id": payload.user_id,
            "plan": payload.plan,
            "onboarding_config_id": str(payload.onboarding_config_id),
        },
    )

    return {"ok": True, "checkout_url": session.url, "session_id": session.id}


@router.get("/status")
def billing_status(user_id: str) -> dict:
    sub = get_latest_subscription_for_user(user_id)
    profiles = list_profiles_for_user(user_id)
    return {"ok": True, "subscription": sub, "profiles": profiles}


@router.post("/cancel")
def cancel_subscription(payload: BillingCancelIn, settings: Settings = Depends(settings_dep)) -> dict:
    if not settings.is_stripe_enabled:
        raise HTTPException(status_code=400, detail="stripe is not configured")

    sub = get_latest_subscription_for_user(payload.user_id)
    if not sub or not sub.get("stripe_subscription_id"):
        raise HTTPException(status_code=404, detail="active subscription not found")

    stripe.api_key = settings.stripe_secret_key
    canceled = stripe.Subscription.cancel(sub["stripe_subscription_id"])

    upsert_subscription(
        user_id=payload.user_id,
        plan=sub.get("plan", "basic"),
        status="canceled",
        stripe_customer_id=sub.get("stripe_customer_id"),
        stripe_subscription_id=sub.get("stripe_subscription_id"),
    )
    delete_profiles_for_user(settings, payload.user_id)

    return {"ok": True, "stripe_status": canceled.get("status", "canceled")}


@router.post("/webhook", response_model=StripeWebhookAck)
async def stripe_webhook(
    request: Request,
    settings: Settings = Depends(settings_dep),
    stripe_signature: str | None = Header(default=None, alias="Stripe-Signature"),
) -> StripeWebhookAck:
    payload = await request.body()

    if settings.is_stripe_enabled and settings.stripe_webhook_secret:
        stripe.api_key = settings.stripe_secret_key
        try:
            event = stripe.Webhook.construct_event(
                payload=payload,
                sig_header=stripe_signature,
                secret=settings.stripe_webhook_secret,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"invalid stripe signature: {exc}")
    else:
        event = json.loads(payload.decode("utf-8"))

    event_type = event.get("type", "unknown")
    data = event.get("data", {}).get("object", {})
    metadata = data.get("metadata") or {}

    if event_type == "checkout.session.completed":
        user_id = data.get("client_reference_id") or metadata.get("user_id")
        plan = metadata.get("plan", "basic")
        onboarding_config_id = int(metadata.get("onboarding_config_id", "0") or "0")
        subscription_id = data.get("subscription")
        customer_id = data.get("customer")

        if not user_id or onboarding_config_id <= 0:
            raise HTTPException(status_code=400, detail="webhook missing onboarding_config_id or user_id")

        upsert_subscription(
            user_id=user_id,
            plan=plan,
            status="active",
            stripe_customer_id=customer_id,
            stripe_subscription_id=subscription_id,
        )

        # Sensitive values are fetched/decrypted from DB using onboarding_config_id.
        create_profile_via_modal(settings, user_id, onboarding_config_id)

    elif event_type in (
        "customer.subscription.deleted",
        "customer.subscription.paused",
        "customer.subscription.updated",
    ):
        status = data.get("status", "canceled")
        sub_id = data.get("id")

        user_id = metadata.get("user_id") or find_user_by_stripe_subscription(sub_id)
        plan = metadata.get("plan", "basic")

        if user_id:
            upsert_subscription(
                user_id=user_id,
                plan=plan,
                status=status,
                stripe_customer_id=data.get("customer"),
                stripe_subscription_id=sub_id,
            )

            if status in ("canceled", "unpaid", "incomplete_expired", "paused"):
                delete_profiles_for_user(settings, user_id)

    return StripeWebhookAck(ok=True, event_type=event_type)
